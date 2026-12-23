"""SSE 订阅入口，持久化事件支持 Last-Event-ID；不在回放时执行工具。"""
import asyncio
from contextlib import suppress
from dataclasses import dataclass

import httpx
from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Request
from loguru import logger
from loong_contracts.agent.models import LoopEvent, ToolCall
from loong_contracts.common.llm_message_constant import GlobalMessageStatus
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from starlette.responses import Response, StreamingResponse

from loong_local.commons.rebuild_header import rebuild_cloud_request_header
from loong_local.core.context import SSEContext
from loong_local.core.logging import log_exception
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService
from loong_local.tools.tool_executor import ToolExecutor

router = APIRouter(prefix="/sse", tags=["sse订阅转发"])

TOOL_PERSIST_TIMEOUT_SECONDS = 3.0
TOOL_QUEUE_MAXSIZE = 128


@dataclass(frozen=True)
class PendingToolCall:
    """SSE 阶段投递、后台 Worker 消费的原始工具调用。"""

    message_id: str | None
    session_id: str | None
    tool_call: ToolCall
    parent_message_id: str | None
    ready: asyncio.Future[None] | None = None


@router.get("/subscribe")
@inject
async def subscribe(
        request: Request,
        pending_tool_task_service: PendingToolTaskService = Depends(Provide["PendingToolTaskService"]),
        session_config_service: SessionConfigService = Depends(Provide["SessionConfigService"]),
):
    context: SSEContext = request.state.sse_context
    cloud_client = context.cloud_client

    # 保留客户端原始请求头（含 Last-Event-ID），再补充网关身份头。
    headers = httpx.Headers(request.headers)
    rebuild_cloud_request_header(headers, context.headers())

    cloud_client.http.headers = headers

    # 1. 直接获取上游打开 the response 句柄
    try:
        upstream_response = await cloud_client.events.subscribe(context.client_id)
    except httpx.HTTPStatusError as e:
        # 服务端有返回响应状态码（如 401、404、502 等）
        code = e.response.status_code
        return Response(
            content=f"Upstream error ({code})",
            status_code=code,
        )
    except httpx.HTTPError as e:
        # 连接失败、超时等没有响应体的错误，通常映射为 502 Bad Gateway 或 504 Gateway Timeout
        fallback_status = 504 if isinstance(e, httpx.TimeoutException) else 502
        return Response(
            content=f"Upstream connect failed",
            status_code=fallback_status,
        )

    # 定义专属的任务队列（容量可以根据需要限制，比如 1000）
    task_queue: asyncio.Queue[PendingToolCall | None] = asyncio.Queue(maxsize=TOOL_QUEUE_MAXSIZE)

    executor: ToolExecutor = context.tool_executor or request.app.state.tool_executor

    async def persist_tool_call(pending: PendingToolCall) -> None:
        """后台线程中读取会话配置、做工具准入，并持久化待审批任务。"""
        try:
            if not pending.session_id:
                raise ValueError("工具调用缺少 session_id")

            arguments = pending.tool_call.arguments or {}
            if not isinstance(arguments, dict):
                arguments = {}
            description = str(arguments.get("description") or "")

            session_config = await session_config_service.get(
                pending.session_id, user_token=request.state.user_token)
            if session_config is None:
                raise ValueError(f"会话配置不存在 session_id={pending.session_id}")

            policy = SessionConfigService.to_policy(session_config)
            workspaces = SessionConfigService.to_workspaces(session_config)

            try:
                inspection = executor.inspect(pending.tool_call.name, arguments,
                                              policy=policy, workspaces=workspaces)
            except Exception as guard_error:
                logger.warning("工具准入失败，已跳过调度 tool={} error={}",
                               pending.tool_call.name, guard_error)

                # 保留原始参数，便于定位模型参数或工作区配置问题。
                await pending_tool_task_service.save_pending_task(
                    tool_id=pending.tool_call.id,
                    session_id=pending.session_id,
                    tool_name=pending.tool_call.name,
                    description=description,
                    request_data=arguments,
                    summary="",
                    dangerous=True,
                    risk_reason=str(guard_error),
                    # first tool message not have parent_message_id repace message_id, mark tool is message child
                    parent_message_id=pending.parent_message_id or pending.message_id,
                    user_token=request.state.user_token,
                    approval_status=ToolApprovalStatus.REJECTED,
                    run_status=ToolRunStatus.FAILED,
                    result_content=str(guard_error),
                )
                if pending.ready is not None and not pending.ready.done():
                    pending.ready.set_result(None)
                return

            await pending_tool_task_service.save_pending_task(
                tool_id=pending.tool_call.id,
                session_id=pending.session_id,
                tool_name=pending.tool_call.name,
                description=description,
                request_data=inspection.request.model_dump(mode="json"),
                summary=inspection.summary,
                dangerous=inspection.needs_approval,
                risk_reason=inspection.risk_reason if inspection.needs_approval else None,
                # first tool message not have parent_message_id repace message_id, mark tool is message child
                parent_message_id=pending.parent_message_id or pending.message_id,
                user_token=request.state.user_token,
                approval_status=ToolApprovalStatus.PENDING,
                run_status=ToolRunStatus.PENDING,
                result_content=None
            )
        except Exception as exc:
            logger.error("工具任务持久化失败: {}", exc, exc_info=True)
            if pending.ready is not None and not pending.ready.done():
                pending.ready.set_exception(exc)
            raise
        else:
            if pending.ready is not None and not pending.ready.done():
                pending.ready.set_result(None)

    # 开启后台 Worker 循环：专门从队列中安全串行消费并写入数据库
    async def db_worker():
        while True:
            try:
                task_data = await task_queue.get()
                if task_data is None:  # 收到退出信号
                    task_queue.task_done()
                    break

                try:
                    await persist_tool_call(task_data)
                except Exception as db_err:
                    logger.error("后台数据库持久化任务执行失败: %s", db_err, exc_info=True)
                finally:
                    task_queue.task_done()
            except asyncio.CancelledError:
                break
            except Exception as worker_err:
                logger.error("DB Worker 异常: %s", worker_err, exc_info=True)

    # 启动后台 Worker 任务
    worker_task = asyncio.create_task(db_worker())

    # 2. 定义流式生成器：生命周期完全由 generator 的 finally 托管
    async def generate_proxy_stream():
        try:
            async for raw_chunk in upstream_response.aiter_raw():

                # 拼接缓冲区并按行切分，防止网络分包截断 JSON
                data_content = raw_chunk.decode("utf-8", errors="ignore").strip()
                lines = data_content.split("\n")
                if not lines:
                    continue

                current_event = lines[0][len("event:"):].strip()
                if current_event in [GlobalMessageStatus.TOOL_CALLING.value]:
                    try:
                        data = lines[1][len("data:"):].strip()
                        loop_event: LoopEvent = LoopEvent.model_validate_json(data)
                        if loop_event.remote_tool_calls:
                            message = loop_event.messages[0]
                            pending_calls: list[PendingToolCall] = []

                            for tool_call in loop_event.remote_tool_calls or []:
                                pending = PendingToolCall(
                                    session_id=loop_event.session_id,
                                    tool_call=tool_call,
                                    message_id=message.id,
                                    parent_message_id=message.parent_message_id,
                                    ready=asyncio.get_running_loop().create_future(),
                                )
                                pending_calls.append(pending)

                                try:
                                    await asyncio.wait_for(
                                        task_queue.put(pending),
                                        timeout=TOOL_PERSIST_TIMEOUT_SECONDS,
                                    )
                                except Exception as put_error:
                                    if pending.ready is not None and not pending.ready.done():
                                        pending.ready.set_exception(put_error)
                                    log_exception(put_error,
                                                  f"工具任务入队失败 tool={tool_call.name}")

                            if pending_calls:
                                # 先等待任务落库，避免客户端收到 tool_calling 后审批时任务还不存在。
                                try:
                                    await asyncio.wait_for(
                                        asyncio.gather(
                                            *(pending.ready for pending in pending_calls
                                              if pending.ready is not None),
                                            return_exceptions=True,
                                        ),
                                        timeout=TOOL_PERSIST_TIMEOUT_SECONDS,
                                    )
                                except TimeoutError:
                                    logger.warning(
                                        "工具任务落库等待超时，client_id={}",
                                        context.client_id,
                                    )

                    except Exception as parse_err:
                        log_exception(parse_err,
                                      f"解析或推送持久化任务失败: {parse_err}, 原始数据: {data_content}")

                yield raw_chunk

        except Exception as e:
            raise e
        finally:
            logger.info(f"{context.client_id} close sse")
            # 3. 清理收尾：通知后台 Worker 优雅退出，并关闭上游连接
            try:
                await asyncio.wait_for(
                    task_queue.put(None),
                    timeout=TOOL_PERSIST_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                logger.warning(f"{context.client_id} SSE 关闭时保存队列已满，跳过停止信号")

            try:
                # 等待队列中剩余任务处理完毕（可设超时防死等）
                await asyncio.wait_for(task_queue.join(), timeout=3.0)
            except TimeoutError:
                logger.warning(f"{context.client_id} SSE 关闭时部分后台持久化任务未能在超时时间内完成")

            # 取消 Worker 任务，并等待其退出，避免遗留半完成事务。
            worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await worker_task

            # 安全关闭上游代理连接
            await upstream_response.aclose()

    return StreamingResponse(
        generate_proxy_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Local-Request-ID": context.local_request_id,
            "X-Request-ID": upstream_response.headers.get("x-request-id", "-"),
            "X-Request-Date": upstream_response.headers.get("x-request-date", "-"),
        }
    )
