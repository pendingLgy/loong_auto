"""单 client_id 下 CloudSSEBridge 连接管理骨架（按功能分块组织）。"""

from __future__ import annotations

import asyncio
from contextlib import suppress

from httpx import Headers
from loguru import logger

from loong_cloud_client import CloudClient
from loong_contracts.agent.models import LoopEvent, Message
from loong_contracts.common.llm_message_constant import GlobalMessageStatus, GlobalMessageRole
from loong_contracts.common.tool_constant import ToolRunStatus, ToolApprovalStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from loong_contracts.response import BaseResponse
from loong_contracts.utils.datetime_util import utcnow
from loong_local.loop.brige.cloud_sse_bridge import CloudSSEBridge
from loong_local.loop.brige.sse_event import SSESubscription
from loong_local.loop.sub_loop_worker import (
    WORKER_HEARTBEAT_INTERVAL_SECONDS,
    SubLoopConfig,
    SubLoopSessionConfig,
    SubLoopWorker,
)
from loong_local.loop.tool import ToolRunner
from loong_local.loop.tool.tool_runner import ToolExecutionResult
from loong_local.schema.model import PendingToolTaskModel
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService
from loong_local.tools.tool_executor import ToolExecutor

DEFAULT_HEARTBEAT_CLOSE_THRESHOLD = 10
DEFAULT_BRIDGE_CLOSE_DELAY_SECONDS = 60.0

class AgentLoop:
    """单 client_id 下的 bridge 连接、SubLoopWorker 绑定、心跳保活与消息提交管理器。"""

    def __init__(
        self,
        *,
        client_id: str,
        cloud_client: CloudClient,
        executor: ToolExecutor,
        runner: ToolRunner | None = None,
        pending_tool_task_service: PendingToolTaskService,
        session_config_service: SessionConfigService,
        heartbeat_interval: float = WORKER_HEARTBEAT_INTERVAL_SECONDS,
        stream_poll_timeout: float = 1.0,
        heartbeat_close_threshold: int = DEFAULT_HEARTBEAT_CLOSE_THRESHOLD,
    ) -> None:
        self.client_id = client_id
        self.cloud_client = cloud_client
        self.runner = runner or ToolRunner(
            client_id=client_id,
            executor=executor,
            pending_tool_task_service=pending_tool_task_service,
            session_config_service=session_config_service,
            on_completed=self._route_tool_completed,
        )
        self.pending_tool_task_service = pending_tool_task_service
        self.session_config_service = session_config_service

        # 1. Loop 生命周期状态
        self._stop_event = asyncio.Event()

        # 2. Worker 绑定状态
        self._workers: dict[str, SubLoopWorker] = {}
        self._worker_lock = asyncio.Lock()

        # 3. Bridge 连接与自动关连状态
        self.bridge = CloudSSEBridge(cloud_client, client_id)
        self.heartbeat_close_threshold = max(1, heartbeat_close_threshold)
        self._consecutive_heartbeats: int = 0
        self._bridge_close_task: asyncio.Task | None = None

        # 4. SSE Stream 绑定与分发状态
        self.stream_poll_timeout = stream_poll_timeout
        self._bridge_stream: SSESubscription | None = None
        self._stream_task: asyncio.Task | None = None

        # 5. 心跳保活状态
        self.heartbeat_interval = heartbeat_interval
        self._heartbeat_task: asyncio.Task | None = None

    # =========================================================================
    # Loop 生命周期
    # =========================================================================

    @property
    def is_stopped(self) -> bool:
        return self._stop_event.is_set()

    async def start(self) -> None:
        """启动 AgentLoop（不主动连接 bridge）。"""
        self._stop_event.clear()
        logger.info("start agent loop client_id={}", self.client_id)

    async def stop(self) -> None:
        """停止整个 AgentLoop、清理各模块任务与绑定关系并关闭 bridge 连接。"""
        self._stop_event.set()
        await self._cancel_bridge_close_task()
        await self._stop_heartbeat_task()
        await self.runner.cancel_all()
        self._workers.clear()
        await self._close_bridge()
        logger.info("stop agent loop client_id={}", self.client_id)

    # =========================================================================
    #  Worker 绑定管理
    # =========================================================================

    async def bind_worker(
        self,
        *,
        config: SubLoopConfig,
        session_config: SubLoopSessionConfig | None = None,
    ) -> SubLoopWorker:
        """建立 SubLoopWorker 绑定；已存在则直接返回，不存在则创建。"""
        sub_id = config.sub_id
        if not sub_id:
            raise ValueError("sub_id must not be empty")

        async with self._worker_lock:
            existing = self._workers.get(sub_id)
            if existing is not None:
                existing.mark_connected()
                # update http header, on token expired and web auto refresh
                existing.config.headers = config.headers
                if session_config is not None:
                    existing.set_session_config(session_config)
                return existing

            worker = SubLoopWorker(
                client_id=self.client_id,
                runner=self.runner,
                config=config,
                session_config=session_config,
                pending_tool_task_service=self.pending_tool_task_service,
            )
            worker.mark_connected()
            self._workers[sub_id] = worker
            logger.info("bind worker client_id={} sub_id={}", self.client_id, sub_id)
            await self._ensure_heartbeat_task()
            return worker

    async def unbind_worker(self, sub_id: str) -> SubLoopWorker | None:
        """解除 sub_id 与当前 AgentLoop 的绑定关系；无存活 worker 时停止心跳 task。"""
        async with self._worker_lock:
            worker = self._workers.pop(sub_id, None)
            if worker is not None:
                logger.info("unbind worker client_id={} sub_id={}", self.client_id, sub_id)
            if not self._has_active_workers():
                self._cancel_heartbeat_task()
            return worker

    def _has_active_workers(self) -> bool:
        return any(not worker._closed for worker in self._workers.values())

    # =========================================================================
    # Bridge 连接与自动关连
    # =========================================================================

    @property
    def bridge_connected(self) -> bool:
        return self.bridge.connected

    async def _start_bridge(self, headers: Headers) -> None:
        """启动 bridge SSE 连接，并将 AgentLoop 与 bridge 的 SSE stream 绑定消费。"""
        if self._stop_event.is_set():
            raise RuntimeError(
                f"AgentLoop is stopped; cannot start bridge for client_id={self.client_id}"
            )
        await self._cancel_bridge_close_task()
        self._consecutive_heartbeats = 0
        await self.bridge.start(headers=headers)
        await self._bind_bridge_stream()
        logger.info("start bridge client_id={}", self.client_id)


    async def _close_bridge(self) -> None:
        """解绑并关闭 bridge SSE 连接（不影响整个 AgentLoop 的 _stop_event）。"""
        self._consecutive_heartbeats = 0
        await self._cancel_bridge_close_task()
        logger.info("close bridge client_id={}", self.client_id)
        await self._unbind_bridge_stream()
        with suppress(Exception):
            await self.bridge.close()

    async def _on_bridge_event(self, event: LoopEvent) -> None:
        """收到 DONE 或 ERROR 事件时触发自动关闭 bridge 的 task；其他事件则取消待关闭任务。"""
        status = event.last_message_event
        if status == GlobalMessageStatus.HEARTBEAT:
            return

        if status in (GlobalMessageStatus.DONE, GlobalMessageStatus.ERROR):
            await self._schedule_close_bridge_task()
            return

        task = self._bridge_close_task
        self._bridge_close_task = None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            logger.info("cancel agent-loop-auto-close-bridge task")

    async def _schedule_close_bridge_task(self) -> None:
        """触发自动关闭 bridge 的异步 task（幂等，避免重复创建）。"""
        if self._stop_event.is_set() or not self.bridge_connected:
            return
        if self._bridge_close_task is not None and not self._bridge_close_task.done():
            return

        self._bridge_close_task = asyncio.create_task(
            self._auto_close_bridge_task(),
            name=f"agent-loop-auto-close-bridge:{self.client_id}",
        )

    async def _auto_close_bridge_task(
        self,
        delay_seconds: float = DEFAULT_BRIDGE_CLOSE_DELAY_SECONDS,
    ) -> None:
        """延迟指定秒数后关闭 bridge；若期间收到新事件被取消则中止关闭。"""

        logger.info("ready auto close bridge client_id={}, delay_s={}", self.client_id,
                    delay_seconds)
        try:
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
            if self._stop_event.is_set() or not self.bridge_connected:
                return
            logger.info(
                "auto closing bridge after {}s delay client_id={}",
                delay_seconds,
                self.client_id,
            )
            await self._close_bridge()
        except asyncio.CancelledError:
            raise
        finally:
            if self._bridge_close_task is asyncio.current_task():
                self._bridge_close_task = None

    async def _cancel_bridge_close_task(self) -> None:
        task = self._bridge_close_task
        self._bridge_close_task = None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    # =========================================================================
    # SSE Stream 绑定与分发
    # =========================================================================

    async def _bind_bridge_stream(self) -> None:
        """订阅 bridge SSE stream 并启动消费任务。"""
        stream = self.bridge.subscribe()
        self._bridge_stream = stream
        if self._stream_task is None or self._stream_task.done():
            self._stream_task = asyncio.create_task(
                self._pump_bridge_stream(),
                name=f"agent-loop-stream:{self.client_id}",
            )

    async def _unbind_bridge_stream(self) -> None:
        """取消 stream 消费任务并清理当前绑定的订阅引用。"""
        task = self._stream_task
        self._stream_task = None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        self._bridge_stream = None

    async def _pump_bridge_stream(self) -> None:
        """从已绑定的 bridge SSE stream 拉取事件并按 sub_id 分发给对应 worker。"""

        logger.info("listener bridge stream")

        try:
            while not self._stop_event.is_set() and self.bridge_connected:

                try:
                    raw = await asyncio.wait_for(self._bridge_stream.get(), timeout=self.stream_poll_timeout)
                except asyncio.TimeoutError:
                    continue

                if raw is None:
                    continue

                event = getattr(raw, "loop_event", raw)
                try:
                    if isinstance(event, LoopEvent):
                        await self._on_bridge_event(event)
                        await self._dispatch_event(event)
                finally:
                    with suppress(ValueError, RuntimeError):
                        self._bridge_stream.task_done()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("AgentLoop 消费 bridge stream 异常 client_id={}", self.client_id)
        finally:
            if self._stream_task is asyncio.current_task():
                self._stream_task = None

            self._bridge_stream = None

    async def _dispatch_event(self, event: LoopEvent) -> None:
        """将 SSE 事件按 sub_id 路由到绑定的 SubLoopWorker。"""
        if event.sub_id:
            worker = self._workers.get(event.sub_id)
            if worker is not None and not worker._closed:
                await worker.handle_event(event)
            return

        for worker in list(self._workers.values()):
            if not worker._closed:
                await worker.handle_event(event)

    # =========================================================================
    # 心跳保活
    # =========================================================================

    async def _ensure_heartbeat_task(self) -> None:
        if self.heartbeat_interval <= 0 or self._stop_event.is_set():
            return
        if not self._has_active_workers():
            return
        if self._heartbeat_task is not None and not self._heartbeat_task.done():
            return
        self._heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(),
            name=f"agent-loop-heartbeat:{self.client_id}",
        )

    def _cancel_heartbeat_task(self) -> None:
        task = self._heartbeat_task
        self._heartbeat_task = None
        if task is not None and not task.done():
            task.cancel()

    async def _stop_heartbeat_task(self) -> None:
        task = self._heartbeat_task
        self._heartbeat_task = None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def _heartbeat_loop(self) -> None:
        """只要存在未关闭的 worker 且 AgentLoop 未停止，就定时发送心跳包保活；若已绑定 bridge stream 则暂停发送。"""
        logger.info("start heartbeat")
        try:
            while not self._stop_event.is_set():
                await asyncio.sleep(self.heartbeat_interval)

                if self._bridge_stream is not None:
                    continue

                active_workers = [
                    (sub_id, worker)
                    for sub_id, worker in list(self._workers.items())
                    if not worker._closed
                ]
                if not active_workers:
                    break

                now_iso = utcnow().isoformat()
                for sub_id, worker in active_workers:
                    if worker._closed:
                        continue
                    hb = LoopEvent(
                        client_id=self.client_id,
                        sub_id=sub_id,
                        time=now_iso,
                        last_message_event=GlobalMessageStatus.HEARTBEAT,
                    )
                    await worker._enqueue_downstream(hb)
        except asyncio.CancelledError:
            raise
        finally:
            if self._heartbeat_task is asyncio.current_task():
                self._heartbeat_task = None

    # =========================================================================
    # 消息提交与工具回传
    # =========================================================================

    async def submit_message(
        self,
        *,
        sub_id: str,
        session_config: SubLoopSessionConfig,
        messages: list[Message],
        retry_flag: bool = False,
    ) -> BaseResponse:
        """通过已绑定的 worker 获取 loop_config，并向云端提交消息。"""
        if self._stop_event.is_set():
            raise RuntimeError(
                f"AgentLoop is stopped; cannot submit message for client_id={self.client_id}"
            )

        worker = self._workers.get(sub_id)
        if worker is None:
            raise ValueError(f"worker not bound: client_id={self.client_id} sub_id={sub_id}")

        loop_config = worker.config
        if not self.bridge_connected:
            await self._start_bridge(headers=loop_config.headers)

        body = AddMessageRequest(
            tenant_id=session_config.tenant_id,
            user_id=session_config.user_id,
            parent_message_id=session_config.parent_message_id,
            session_id=session_config.session_id,
            workspace_id=session_config.workspace_id,
            llm=LLMParamRequest(
                provider=session_config.provider,
                model=session_config.model,
                temperature=session_config.temperature,
                url=session_config.url,
                api_key=session_config.api_key,
                thinking_level=session_config.thinking_level,
            ),
            tools=session_config.tools or [],
            messages=messages,
        )

        session_id = session_config.session_id
        headers = loop_config.headers

        if retry_flag:
            return await self.cloud_client.events.retry(sub_id, session_id, body, headers=headers)
        return await self.cloud_client.events.submit(sub_id, session_id, body, headers=headers)


    async def stop_sub_event(self, sub_id: str, session_id:str) -> BaseResponse | None:
        """停止并移除指定 sub_id 的 worker 及关联的 session 映射。"""
        logger.info("stop sub event:{}", sub_id)

        worker = self._workers.get(sub_id)
        if not worker:
            raise ValueError("work not start")

        return await self.cloud_client.events.stop(session_id,headers=worker.config.headers)

    # =========================================================================
    # 工具调用代码块
    # =========================================================================

    async def _try_send_tool_done_message(self, sub_id:str, result: ToolExecutionResult):

        worker = self._workers.get(sub_id)
        if not worker:
            raise ValueError(f"{sub_id} worker not find")
        if worker.closed:
            raise ValueError(f"{sub_id} worker is closed")
        if worker.session_config is None:
            raise ValueError(f"{worker.config.sub_id} worker not config session_config")
        if result.parent_message_id is None:
            raise ValueError(f"session:{worker.session_config.session_id} tool:{result.tool_id} result not find parent_message_id")

        session_id = result.session_id
        parent_message_id = result.parent_message_id

        loop_config: SubLoopConfig = worker.config
        session_config: SubLoopSessionConfig = worker.session_config
        session_config.parent_message_id = parent_message_id

        tool_results: list[PendingToolTaskModel] = await self.pending_tool_task_service.list_results(
            session_id,
            parent_message_id=parent_message_id,
            user_token=loop_config.user_token,
        )

        all_done = bool(tool_results) and all(
            tool.run_status in [ToolRunStatus.FAILED,ToolRunStatus.SUCCESS]
            for tool in tool_results
        )

        if not all_done:
            return

        tool_messages: list[Message] = [
            Message(
                id=tool_result.tool_id,
                parent_message_id=tool_result.parent_message_id,
                role=GlobalMessageRole.TOOL,
                status=GlobalMessageStatus.TOOL_CALLED,
                content=tool_result.result_content or "",
                tool_call_id=tool_result.tool_id,
                approval_status=tool_result.approval_status,
                run_status=tool_result.run_status,
            )
            for tool_result in tool_results
        ]

        await self.submit_message(sub_id=sub_id,session_config=session_config,messages=tool_messages)

    async def _route_tool_completed(self, sub_id:str, result: ToolExecutionResult) -> None:
        """工具执行完成后，将结果回路由给对应 worker 或直接提交到云端。"""
        worker = self._workers.get(sub_id)
        if not worker:
            raise ValueError(f"{sub_id} worker not find")
        if worker.closed:
            raise ValueError(f"{sub_id} worker is closed")
        if worker.session_config is None:
            raise ValueError(f"{worker.config.sub_id} worker not config session_config")
        
        await worker.on_publish_tool_event(result)
        await self._try_send_tool_done_message(sub_id=sub_id, result=result)

    async def on_process_tool(
        self,
        *,
        session_id: str,
        tool_id: str,
        loop_config: SubLoopConfig,
        session_config: SubLoopSessionConfig,
    ) -> None:
        """工具审批完成后异步触发执行，后续状态更新与事件推送交由 Loop / 回调统一处理。"""

        worker = await self.bind_worker(config=loop_config,session_config=session_config)
        if not self.bridge_connected:
            await self._start_bridge(headers=loop_config.headers)

        sub_id = worker.config.sub_id
        user_token = worker.config.user_token

        result = await self.runner.execute_by_id(
            session_id,
            tool_id,
            sub_id=sub_id,
            user_token=user_token,
        )

        if result is not None:
            await worker.on_publish_tool_event(result)
            if result.approval_status == ToolApprovalStatus.REJECTED:
                await self._try_send_tool_done_message(sub_id=sub_id, result=result)

    async def on_tool_miss(
        self,
        *,
        loop_config: SubLoopConfig,
        session_config: SubLoopSessionConfig,
        tool_results: list[ToolExecutionResult]
    ) -> None:
        """工具审批完成后异步触发执行，后续状态更新与事件推送交由 Loop / 回调统一处理。"""

        worker = await self.bind_worker(config=loop_config, session_config=session_config)
        if not self.bridge_connected:
            await self._start_bridge(headers=loop_config.headers)

        for result in tool_results:
            await worker.on_publish_tool_event(result)

