"""SSE 订阅入口，仅转发实时事件并持久化工具任务；不在连接时执行回放。"""

from __future__ import annotations

import asyncio
import time

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from loguru import logger

from loong_contracts.agent.models import LoopEvent, ToolCall
from loong_contracts.common.llm_message_constant import GlobalMessageStatus
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.utils.datetime_util import utcnow
from loong_local.brige import CloudSSEBridge
from loong_local.brige.sse_bridge import SSE_HEARTBEAT_INTERVAL_SECONDS
from loong_local.core.context import SessionContext
from loong_local.core.logging import log_exception
from loong_local.executor import ToolExecutionScheduler
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService
from loong_local.tools.tool_executor import ToolExecutor

router = APIRouter(prefix="/sse", tags=["sse订阅转发"])


@router.get("/subscribe")
@inject
async def subscribe(
    request: Request,
    pending_tool_task_service: PendingToolTaskService = Depends(Provide["PendingToolTaskService"]),
    session_config_service: SessionConfigService = Depends(Provide["SessionConfigService"]),
):
    session_context: SessionContext = request.state.session_context
    user_token = request.state.user_token
    if not user_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required header: x-user-token",
        )

    bridge: CloudSSEBridge = session_context.cloud_sse_bridge
    subscription = bridge.subscribe(user_token)

    executor: ToolExecutor = session_context.tool_executor
    scheduler: ToolExecutionScheduler = session_context.tool_execution_scheduler

    async def persist_tool_call(
        session_id: str,
        tool_call: ToolCall,
        message_id: str,
        parent_message_id: str | None,
    ) -> None:
        """读取会话配置、执行工具准入，并同步持久化待审批任务。"""
        if not session_id:
            raise ValueError("工具调用缺少 session_id")

        arguments = tool_call.arguments if isinstance(tool_call.arguments, dict) else {}
        description = str(arguments.get("description") or "")
        # 单次消息存在多轮工具调用，优先绑定存在parent_message_id的消息
        parent_id = parent_message_id or message_id

        session_config = await session_config_service.get(session_id, user_token=user_token)
        if session_config is None:
            raise ValueError(f"会话配置不存在 session_id={session_id}")

        policy = SessionConfigService.to_policy(session_config)
        workspaces = SessionConfigService.to_workspaces(session_config)

        try:
            inspection = executor.inspect(tool_call.name,arguments,policy=policy,workspaces=workspaces)
        except Exception as guard_error:
            logger.warning("工具准入失败，已跳过调度 tool={} error={}", tool_call.name, guard_error)
            await pending_tool_task_service.save_pending_task(
                tool_id=tool_call.id,
                session_id=session_id,
                tool_name=tool_call.name,
                description=description,
                request_data=arguments,
                summary="",
                dangerous=True,
                risk_reason=str(guard_error),
                parent_message_id=parent_id,
                user_token=user_token,
                approval_status=ToolApprovalStatus.REJECTED,
                run_status=ToolRunStatus.FAILED,
                result_content=str(guard_error),
            )
            return

        await pending_tool_task_service.save_pending_task(
            tool_id=tool_call.id,
            session_id=session_id,
            tool_name=tool_call.name,
            description=description,
            request_data=inspection.request.model_dump(mode="json"),
            summary=inspection.summary,
            dangerous=inspection.needs_approval,
            risk_reason=inspection.risk_reason if inspection.needs_approval else None,
            parent_message_id=parent_id,
            user_token=user_token,
            approval_status=ToolApprovalStatus.PENDING,
            run_status=ToolRunStatus.PENDING,
            result_content=None,
        )
        await scheduler.run(session_id, tool_call.id, user_token=user_token)

    async def persist_remote_tool_calls(loop_event: LoopEvent) -> None:
        if loop_event.last_message_event != GlobalMessageStatus.TOOL_CALLING:
            return
        if not loop_event.remote_tool_calls or not loop_event.messages:
            return
        message = loop_event.messages[0]
        for tool_call in loop_event.remote_tool_calls:
            if loop_event.session_id is None or message.id is None:
                continue

            try:
                await persist_tool_call(
                    session_id=loop_event.session_id,
                    tool_call=tool_call,
                    message_id=message.id,
                    parent_message_id=message.parent_message_id,
                )
            except Exception as exc:
                log_exception(exc, f"工具任务持久化失败 tool={tool_call.name}")

    async def emit_event(loop_event: LoopEvent) -> str:
        if loop_event.last_message_event == GlobalMessageStatus.TOOL_CALLING:
            try:
                await persist_remote_tool_calls(loop_event)
            except Exception as tool_error:
                log_exception(
                    tool_error,
                    f"工具任务持久化失败 session_id={loop_event.session_id}",
                )
        return loop_event.to_sse()

    async def generate_proxy_stream():
        try:
            connected = LoopEvent(
                client_id=session_context.client_id,
                time=utcnow().isoformat(),
                last_message_event=GlobalMessageStatus.CONNECTED,
            )
            yield connected.to_sse()
            last_sent_at = time.monotonic()

            while True:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(subscription.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    if time.monotonic() - last_sent_at >= SSE_HEARTBEAT_INTERVAL_SECONDS:
                        heartbeat = LoopEvent(
                            client_id=session_context.client_id,
                            time=utcnow().isoformat(),
                            last_message_event=GlobalMessageStatus.HEARTBEAT,
                        )
                        yield heartbeat.to_sse()
                        last_sent_at = time.monotonic()
                    continue

                if message is None:
                    break

                loop_event = getattr(message, "loop_event", message)
                if loop_event is None:
                    continue

                yield await emit_event(loop_event)
                last_sent_at = time.monotonic()
        finally:
            await subscription.close()
            logger.info("{} close sse", session_context.client_id)

    resp_headers = bridge.response_headers_for()
    return StreamingResponse(
        generate_proxy_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Local-Request-ID": session_context.local_request_id,
            "X-Request-ID": resp_headers.get("x-request-id", "-"),
            "X-Request-Date": resp_headers.get("x-request-date", "-"),
        },
    )
