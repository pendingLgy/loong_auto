"""提交对话消息，通过独立的 SSE 长连接推送执行结果。"""

import asyncio
from collections.abc import AsyncIterator
from typing import List

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from loguru import logger

from loong_cloud.agent.message_check import complete_tool_messages
from loong_cloud.agent.sse_channel_manager import SSEChannelManager, ClientSSEChannel, \
    MessageSaveContext
from loong_cloud.agent.sse_response import HeartbeatStreamingResponse
from loong_cloud.api.base import load_sys_prompt
from loong_cloud.config.config_model import ModelConfig
from loong_cloud.core.context import RequestContext
from loong_cloud.core.exceptions import StorageError
from loong_cloud.storage.message_store import MessageStore
from loong_cloud.storage.session_store import SessionStore
from loong_contracts.agent.models import LoopEvent, Message, ModelRequest, ToolDetail
from loong_contracts.common.llm_message_constant import GlobalMessageStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from loong_contracts.utils import Response
from loong_contracts.utils.datetime_util import utcnow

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

    request_context: RequestContext = request.state.request_context
    sse_channel_manager: SSEChannelManager = request.app.state.sse_channel_manager
    channel: ClientSSEChannel = await sse_channel_manager.get_or_create_channel(client_id=client_id)

    tenant_id = request_context.tenant_id
    user_id = request_context.user_id

    async def close_connect() -> None:
        try:
            await sse_channel_manager.clear_client(client_id=client_id)
        except Exception:
            logger.exception("clear channel error, client_id:{}", client_id)

    async def save_stop_message(event: LoopEvent) -> None:
        if not event.session_id:
            logger.warning("sub_id:{}, session_id is none", event.sub_id)
            return
        if not event.messages:
            logger.warning("session:{} 事件 {} 的 messages 为空，跳过保存", event.session_id,
                           event.last_message_event)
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
            if not exist_session or not exist_session.workspace_id:
                raise StorageError(f"workspace not exist for session_id={event.session_id}")

            saved = AddMessageRequest(
                tenant_id=tenant_id,
                user_id=user_id,
                workspace_id=exist_session.workspace_id,
                session_id=event.session_id,
                session_title="",
                llm=LLMParamRequest(provider=final_message.provider or "",
                                    model=final_message.model or ""),
                tools=[],
                messages=[final_message],
                parent_message_id=final_message.parent_message_id,
            )
            await message_store.add_message(saved, tool_detail=tool_detail)
        except Exception:
            logger.exception("保存 SSE 结束消息失败，session_id={}", event.session_id)
            pass

    async def events() -> AsyncIterator[str]:
        # 立即发出首帧，客户端收到后即可提交消息。
        connected_event = LoopEvent(
            last_message_event=GlobalMessageStatus.CONNECTED,
            client_id=client_id,
            time=utcnow().isoformat(),
        )
        yield connected_event.to_sse()

        while channel.connected:
            try:
                frame = channel.get_frame()
                if not frame:
                    await asyncio.sleep(0.5)
                else:
                    yield frame
            except Exception:
                logger.exception("get {} frame error", client_id)
                pass

    return HeartbeatStreamingResponse(
        events(),
        client_id=client_id,
        on_save_event=save_stop_message,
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
    if not body.llm:
        return Response.fail(request, msg="Please select model")

    request_context: RequestContext = request.state.request_context
    sse_channel_manager: SSEChannelManager = request.app.state.sse_channel_manager
    channel: ClientSSEChannel | None = sse_channel_manager.get_channel(client_id=client_id)

    if channel is None or not channel.connected:
        return Response.fail(request, msg="connection fail, Please refresh window")
    if sse_channel_manager.is_session_busy(client_id, session_id):
        raise Response.fail(request, msg="Chat is running, Please waiting")

    body.tenant_id = request_context.tenant_id
    body.user_id = request_context.user_id
    supplier = request_context.supplier
    llm: LLMParamRequest = body.llm

    try:
        messages: List[Message] | None = await message_store.add_message(body)
        if messages is None:
            return Response.fail(request, msg="Not new message")

        new_messages, supplemented = complete_tool_messages(messages, provider=llm.provider)
        load_sys_prompt(new_messages)

    except:
        logger.exception("add message error")
        return Response.fail(request, msg="Submit Message error")

    try:
        config = ModelConfig(
            provider=llm.provider,
            model=llm.model,
            temperature=llm.temperature,
            url=llm.url,
            api_key=llm.api_key,
        )

        model_request = ModelRequest(
            client_id=client_id,
            sub_id=sub_id,
            session_id=session_id,
            parent_message_id=body.parent_message_id,
            messages=new_messages,
            tools=body.tools,
            enable_summary=body.enable_summary,
            thinking_level=body.llm.thinking_level,
        )

        save_context = MessageSaveContext(
            session_title=body.session_title or "",
            provider=llm.provider,
            model=llm.model,
        )

        await sse_channel_manager.run_sse_stream(supplier=supplier, config=config,
                                                 request=model_request, save_context=save_context)

    except Exception:
        logger.exception("Submit run_sse_stream error")
        return Response.fail(request, msg="Retry Message error")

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

    if not body.llm:
        return Response.fail(request, msg="Please select model")

    request_context: RequestContext = request.state.request_context
    sse_channel_manager: SSEChannelManager = request.app.state.sse_channel_manager
    channel: ClientSSEChannel | None = sse_channel_manager.get_channel(client_id=client_id)

    if channel is None or not channel.connected:
        return Response.fail(request, msg="connection fail, Please refresh window")
    if sse_channel_manager.is_session_busy(client_id, session_id):
        raise Response.fail(request, msg="Chat is running, Please waiting")

    body.tenant_id = request_context.tenant_id
    body.user_id = request_context.user_id
    supplier = request.app.state.supplier
    llm: LLMParamRequest = body.llm

    try:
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

    except:
        logger.exception("find history message error")
        return Response.fail(request, msg="Retry Message error")

    try:
        config = ModelConfig(
            provider=llm.provider,
            model=llm.model,
            temperature=llm.temperature,
            url=llm.url,
            api_key=llm.api_key,
        )

        model_request = ModelRequest(
            client_id=client_id,
            sub_id=sub_id,
            session_id=session_id,
            parent_message_id=body.parent_message_id,
            messages=messages,
            tools=body.tools,
            enable_summary=body.enable_summary,
            thinking_level=body.llm.thinking_level,
        )

        save_context = MessageSaveContext(
            session_title=body.session_title or "",
            provider=llm.provider,
            model=llm.model,
        )

        await sse_channel_manager.run_sse_stream(supplier=supplier, config=config,
                                                 request=model_request, save_context=save_context)
    except Exception:
        logger.exception("Retry run_sse_stream error")
        return Response.fail(request, msg="Retry Message error")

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

    sse_channel_manager: SSEChannelManager = request.app.state.sse_channel_manager
    channel: ClientSSEChannel | None = sse_channel_manager.get_channel(client_id=client_id)

    if channel is None or not channel.connected:
        return Response.fail(request, msg="connection fail, Please refresh window")

    channel.request_stop(session_id)

    return Response.ok(request, msg="停止中")
