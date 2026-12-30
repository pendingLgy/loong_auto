"""提交对话消息，通过独立的 SSE 长连接推送执行结果。"""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import List

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from loguru import logger

from agent.adapters import ModelError
from agent.message_check import complete_tool_messages
from core.sse_connection_manager import (
    HEARTBEAT_INTERVAL_SECONDS,
    SAVE_TRIGGER_EVENTS,
    EventSession,
    HeartbeatStreamingResponse,
    MessageSaveContext,
    _session_key,
    _sessions,
)
from loong_cloud.agent import AgentLoop, ModelExecutor
from loong_cloud.agent.supply.supplier import ModelSupplier
from loong_cloud.agent.tools import DEFAULT_LOCAL_TOOLS
from loong_cloud.config.config_model import ModelConfig
from loong_cloud.core.exceptions import StorageError
from loong_cloud.core.logging import log_exception
from loong_cloud.prompt.sys_prompt import file_markdown_prompt, exception_handle_prompt, role_prompt
from loong_cloud.storage.message_store import MessageStore
from loong_cloud.storage.session_store import SessionStore
from loong_contracts.agent.models import LoopEvent, Message, ModelRequest, ToolDetail
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from loong_contracts.utils import Response
from loong_contracts.utils.datetime_util import utcnow
from loong_contracts.utils.uuid_util import uuid_str

router = APIRouter(prefix="/events", tags=["对话事件"])


@router.get("/chat/sse_sub")
@inject
async def sse_sub(
    request: Request,
    message_store: MessageStore = Depends(Provide["MessageStore"]),
    session_store: SessionStore = Depends(Provide["SessionStore"]),
) -> StreamingResponse:
    """先建立订阅；对话完成后保持连接，空闲时每 15 秒发送心跳。"""

    client_id = request.headers.get("x-client-id")
    if not client_id:
        raise HTTPException(status_code=500, detail="Request param error")

    sessions = _sessions(request)
    key = _session_key(request, client_id)
    if key in sessions:
        raise HTTPException(status_code=409, detail="SSE Connect exist")

    tenant_id = request.state.identity.tenant_id
    user_id = request.state.identity.id

    channel = EventSession(client_id=client_id)
    sessions[key] = channel

    async def close_connect() -> None:
        channel.connected = False
        if sessions.get(key) is channel:
            logger.info("remove event session: {}", key)
            sessions.pop(key, None)

        tasks = list(channel.session_tasks.values())
        try:
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            channel.clean()

    async def save_stop_message(event: LoopEvent) -> None:
        if not event.session_id:
            logger.warning("收到缺少 session_id 的 SSE 事件，跳过保存: {}", event.last_message_event)
            return

        context = channel.session_contexts.get(event.session_id)
        if context is None:
            logger.error("session:{} can not get session context.", event.session_id)
            return

        if event.last_message_event not in SAVE_TRIGGER_EVENTS:
            return

        if not event.messages:
            logger.warning("session:{} 事件 {} 的 messages 为空，跳过保存", event.session_id, event.last_message_event)
            return

        final_message = event.messages[-1]

        tool_detail: ToolDetail | None = None
        if event.last_message_event == GlobalMessageStatus.TOOL_CALLING:
            tool_detail = ToolDetail(
                tool_calls=event.tool_calls,
                tool_call_messages=event.tool_call_messages,
                remote_tool_calls=event.remote_tool_calls,
            )

        try:
            exist_session = await session_store.get_by_session_id(
                tenant_id=tenant_id,
                user_id=user_id,
                session_id=event.session_id,
            )
            if exist_session is None:
                raise StorageError(f"workspace not exist for session_id={event.session_id}")

            saved = AddMessageRequest(
                tenant_id=tenant_id,
                user_id=user_id,
                workspace_id=exist_session.workspace_id,
                session_id=event.session_id,
                session_title=context.session_title,
                llm=LLMParamRequest(provider=context.provider, model=context.model),
                tools=[],
                messages=[final_message],
                parent_message_id=final_message.parent_message_id,
            )
            await message_store.add_message(saved, tool_detail=tool_detail)
        except Exception:
            logger.exception("保存 SSE 结束消息失败，session_id={}", event.session_id)
            raise

    async def events() -> AsyncIterator[str]:
        # 立即发出首帧，客户端收到后即可提交消息。
        connected_event = LoopEvent(
            last_message_event=GlobalMessageStatus.CONNECTED,
            client_id=client_id,
            time=utcnow().isoformat(),
        )
        yield connected_event.to_sse()

        # receive 由响应层独占监听；断连由发送重试流程统一结束。
        while channel.connected:
            try:
                frame = await channel.next_frame(timeout=HEARTBEAT_INTERVAL_SECONDS)
            except asyncio.TimeoutError:
                heartbeat_event = LoopEvent(
                    last_message_event=GlobalMessageStatus.HEARTBEAT,
                    client_id=client_id,
                    time=utcnow().isoformat(),
                )
                yield heartbeat_event.to_sse()
            else:
                yield frame

    return HeartbeatStreamingResponse(
        events(),
        client_id=client_id,
        on_stop=save_stop_message,
        on_close=close_connect,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/chat/{sub_id}/messages/{session_id}")
@inject
async def submit_message(
    request: Request,
    sub_id: str,
    session_id: str,
    body: AddMessageRequest,
    message_store: MessageStore = Depends(Provide["MessageStore"]),
):
    """保存消息后启动对话任务，结果通过已建立的 SSE 连接推送。"""
    client_id = request.headers.get("x-client-id")
    if not client_id:
        return Response.fail(request, msg="Request param error")

    supplier = request.app.state.supplier
    if not body.llm:
        return Response.fail(request, msg="Please select model")

    channel = _sessions(request).get(_session_key(request, client_id))
    if channel is None or not channel.connected:
        return Response.fail(request, msg="connection fail, Please refresh window")
    if channel.session_busy.get(session_id, False):
        raise Response.fail(request, msg="Chat is running, Please waiting")

    llm: LLMParamRequest = body.llm

    # 在首次 await 前占用会话并注册队列与上下文，避免并发请求重复启动任务。
    channel.session_busy[session_id] = True
    channel.session_stop[session_id] = False
    channel.get_or_create_queue(session_id, maxsize=128)
    channel.session_contexts[session_id] = MessageSaveContext(
        session_title=body.session_title or "",
        provider=llm.provider,
        model=llm.model,
    )

    try:
        body.tenant_id = request.state.identity.tenant_id
        body.user_id = request.state.identity.id

        config = ModelConfig(
            provider=llm.provider,
            model=llm.model,
            temperature=llm.temperature,
            url=llm.url,
            api_key=llm.api_key,
        )
        tools = body.tools
        messages:List[Message] | None = await message_store.add_message(body)
        if messages is None:
            channel.session_busy[session_id] = False
            return Response.fail(request, code=409, msg="not new message")

        new_messages, supplemented = complete_tool_messages(messages, provider=llm.provider)

        load_sys_prompt(new_messages)

        model_request = ModelRequest(
            client_id=client_id,
            sub_id=sub_id,
            session_id=session_id,
            parent_message_id=body.parent_message_id,
            messages=new_messages,
            tools=tools,
            enable_summary=body.enable_summary,
            thinking_level=body.llm.thinking_level,
        )

        task = asyncio.create_task(
            _run_dialogue(
                channel=channel,
                supplier=supplier,
                config=config,
                request=model_request,
            ),
            name=f"dialogue:{client_id}:{session_id}",
        )
        channel.session_tasks[session_id] = task
    except BaseException:
        raise
    finally:
        channel.session_busy[session_id] = False

    return Response.ok(request, msg="消息已提交")


@router.post("/chat/{sub_id}/messages/{session_id}/retry")
@inject
async def retry_message(
    request: Request,
    sub_id: str,
    session_id: str,
    body: AddMessageRequest,
    message_store: MessageStore = Depends(Provide["MessageStore"]),
):
    """保存消息后启动对话任务，结果通过已建立的 SSE 连接推送。"""
    client_id = request.headers.get("x-client-id")
    if not client_id:
        return Response.fail(request, msg="Request param error")

    supplier = request.app.state.supplier
    if not body.llm:
        return Response.fail(request, msg="请求模型未配置")

    channel = _sessions(request).get(_session_key(request, client_id))
    if channel is None or not channel.connected:
        return Response.fail(request, msg="请先建立当前会话的 SSE 连接")
    if channel.session_busy.get(session_id, False):
        return Response.fail(request, msg="当前会话正在执行，请等待完成后再提交")

    llm: LLMParamRequest = body.llm

    # 在首次 await 前占用会话并注册队列与上下文，避免并发请求重复启动任务。
    channel.session_busy[session_id] = True
    channel.session_stop[session_id] = False
    channel.get_or_create_queue(session_id, maxsize=128)
    channel.session_contexts[session_id] = MessageSaveContext(
        session_title=body.session_title or "",
        provider=llm.provider,
        model=llm.model,
    )

    try:
        body.tenant_id = request.state.identity.tenant_id
        body.user_id = request.state.identity.id

        config = ModelConfig(
            provider=llm.provider,
            model=llm.model,
            temperature=llm.temperature,
            url=llm.url,
            api_key=llm.api_key,
        )
        tools = body.tools

        messages = await message_store.add_message(body)

        if messages is None:
            messages = await message_store.load_history_message(session_id=session_id,
                                                                tenant_id=body.tenant_id,
                                                                user_id=body.user_id,
                                                                workspace_id=body.workspace_id,
                                                                provider=llm.provider)

        if not messages:
            return Response.fail(request, msg="Not found message")

        load_sys_prompt(messages)

        model_request = ModelRequest(
            client_id=client_id,
            sub_id=sub_id,
            session_id=session_id,
            parent_message_id=body.parent_message_id,
            messages=messages,
            tools=tools,
            enable_summary=body.enable_summary,
            thinking_level=body.llm.thinking_level,
        )

        task = asyncio.create_task(
            _run_dialogue(
                channel=channel,
                supplier=supplier,
                config=config,
                request=model_request,
            ),
            name=f"dialogue:{client_id}:{session_id}",
        )
        channel.session_tasks[session_id] = task
    except BaseException:
        raise
    finally:
        channel.session_busy[session_id] = False

    return Response.ok(request, msg="消息已提交")


@router.post("/chat/{session_id}/stop")
@inject
async def stop_session(
    request: Request,
    session_id: str,
):
    client_id = request.headers.get("x-client-id")
    if not client_id:
        return Response.fail(request, msg="Request param error")

    channel = _sessions(request).get(_session_key(request, client_id))
    if channel is None or not channel.connected:
        return Response.fail(request, msg="请先建立当前会话的 SSE 连接")

    channel.session_stop[session_id] = True

    return Response.ok(request, msg="停止中")


async def _run_dialogue(
    channel: EventSession,
    supplier: ModelSupplier,
    config: ModelConfig,
    request: ModelRequest,
) -> None:
    client_id = request.client_id
    sub_id = request.sub_id
    session_id = request.session_id or ""
    parent_message_id = request.parent_message_id

    try:
        async with ModelExecutor(supplier=supplier) as executor:
            loop = AgentLoop(
                executor=executor,
                config=config,
                local_executor=DEFAULT_LOCAL_TOOLS,
                request=request,
            )

            async with aclosing(loop.run_sse()) as stream:
                async for frame in stream:
                    if not channel.connected:
                        break

                    if channel.session_stop[session_id]:
                        executor.stop_sse()

                    await channel.put_frame(session_id, frame)

    except asyncio.CancelledError:
        logger.info("对话 SSE 任务被取消，client_id={}, session_id={}", client_id, session_id)
        raise
    except Exception as e:
        log_exception(e, f"对话 SSE 执行失败，session_id={session_id}")

        error_content = str(e) if isinstance(e, ModelError) else "system error"

        if channel.connected:
            await channel.put_frame(
                session_id,
                LoopEvent(
                    last_message_event=GlobalMessageStatus.ERROR,
                    client_id=client_id,
                    sub_id=sub_id,
                    session_id=session_id,
                    error=False,
                    messages=[
                        Message(
                            id=uuid_str(),
                            parent_message_id=parent_message_id,
                            status=GlobalMessageStatus.ERROR,
                            role=GlobalMessageRole.ASSISTANT,
                            content=error_content,
                        )
                    ],
                ).to_sse(),
            )

            await channel.put_frame(
                session_id,
                LoopEvent(
                    last_message_event=GlobalMessageStatus.STOP,
                    client_id=client_id,
                    sub_id=sub_id,
                    session_id=session_id,
                    error=True,
                    messages=[
                        Message(
                            id=uuid_str(),
                            parent_message_id=parent_message_id,
                            status=GlobalMessageStatus.STOP,
                            role=GlobalMessageRole.ASSISTANT,
                            content=error_content,
                        )
                    ],
                ).to_sse(),
            )
    finally:
        channel.session_busy[session_id] = False
        channel.session_tasks.pop(session_id, None)


def load_sys_prompt(messages: list[Message]):
    messages.insert(
        0,
        Message(
            id=f"cloud_sys_{uuid_str()}",
            role=GlobalMessageRole.SYSTEM,
            content=role_prompt(),
        ),
    )
    messages.insert(
        1,
        Message(
            id=f"cloud_sys_{uuid_str()}",
            role=GlobalMessageRole.SYSTEM,
            content=file_markdown_prompt(),
        ),
    )
    messages.insert(
        2,
        Message(
            id=f"cloud_sys_{uuid_str()}",
            role=GlobalMessageRole.SYSTEM,
            content=exception_handle_prompt(),
        ),
    )
