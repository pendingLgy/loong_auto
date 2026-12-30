"""单 client_id 下多 sub_id 的 Agent Loop 管理器。

整体执行流程：
1. 启动与连接：
       AgentLoop.start_sub() 为每个 sub_id 创建独立的 _SubLoopWorker，订阅上游 SSE
       队列并启动消费协程（不主动调用 ensure_connected）；
       AgentLoop.submit() 负责调用 bridge.ensure_connected() 建立与服务端的 SSE 连接
       （并在必要时自动拉起 sub_id 对应的 worker）。
2. 上游消费、心跳保活与状态机推进：
       _SubLoopWorker._run() 循环拉取上游 LoopEvent（超时则按需发送下游 HEARTBEAT
       保活），更新 SubLoopState (session_id / last_event / phase)，并在遇到 DONE /
       ERROR 时终止循环。
3. 工具调用派发（TOOL_CALLING）：
       收到 TOOL_CALLING 事件后，先持久化到 PendingToolTaskService，再通过
       _spawn_tool_dispatch() 在后台调用 ToolRunner.execute_by_id() 处理准入、
       审核分流与异步执行触发，并同步处理返回的快照（PENDING 审核 / RUNNING）。
4. 后台执行完成回调：
       ToolRunner 后台任务完成后触发 on_completed -> _route_tool_completed()，
       按 session_id 反查 sub_id，检查同批次工具是否全部完成（防重提交云端），
       并交由 worker.on_execution_result() 清理 pending_tool_ids、恢复 phase 并
       推送 TOOL_WAITING_APPROVED / TOOL_RUNNING / TOOL_CALLED。
5. 连接关闭判定与停止回收：
       CloudSSEBridge 仅暴露 all_subscriptions_terminated；由 AgentLoop 在
       后台检查循环中判断（无活跃 worker、无未完成工具且
       bridge.all_subscriptions_terminated 为 True）后，显式调用
       bridge.close_connection() 关闭底层 SSE 连接。
       stop_sub() 停止单个 worker 并清理映射；stop_all() 先调用
       runner.cancel_all() 取消运行中工具任务，再并发停止所有 worker 并关闭连接。
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
from enum import Enum

from httpx import Headers
from loguru import logger
from pydantic import SecretStr

from loong_cloud_client import CloudClient
from loong_contracts.agent.models import LoopEvent, Message, ToolCall, ToolDefinition
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from loong_contracts.response import BaseResponse
from loong_contracts.utils.datetime_util import utcnow, now_mills
from loong_contracts.utils.uuid_util import uuid_str
from loong_local.core.logging import log_exception
from loong_local.loop.brige.cloud_sse_bridge import CloudSSEBridge
from loong_local.loop.brige.sse_event import SSESubscription
from loong_local.loop.tool.tool_runner import ToolExecutionResult, ToolRunner
from loong_local.schema.model import PendingToolTaskModel
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService
from loong_local.tools.tool_executor import ToolExecutor

WORKER_HEARTBEAT_INTERVAL_SECONDS = 5.0
BRIDGE_CLOSE_CHECK_INTERVAL_SECONDS = 3.0
BRIDGE_CLOSE_GRACE_SECONDS = 10.0
DEFAULT_MAX_TURN_COUNT = 10

_TERMINAL_TOOL_STATUSES = frozenset({
    ToolRunStatus.SUCCESS,
    ToolRunStatus.FAILED,
})


class LoopPhase(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    DONE = "done"
    ERROR = "error"


@dataclass
class SubLoopConfig:
    sub_id: str
    user_token: str
    headers: Headers
    connect_timeout: float = 5.0
    poll_timeout: float = 1.0
    heartbeat_interval: float = WORKER_HEARTBEAT_INTERVAL_SECONDS
    pause_on_approval: bool = False
    max_turn_count: int = DEFAULT_MAX_TURN_COUNT #允许最大对话轮次

@dataclass
class SubLoopSessionConfig:
    tenant_id: int
    user_id: int
    session_id: str
    workspace_id: int
    parent_message_id: str | None

    provider: str
    model: str
    url: str | None = None
    api_key: SecretStr | None = field(default=None, repr=False)
    thinking_level: str | None = None
    temperature: float | None = 1.0
    tools: list[ToolDefinition] | None = None

    enable_summary: bool= True


@dataclass
class SubLoopState:
    client_id: str
    sub_id: str
    phase: LoopPhase = LoopPhase.IDLE
    pending_tool_ids: list[str] = field(default_factory=list)
    last_event: str | None = None
    error: str | None = None


def build_tool_result_event(
    *,
    client_id: str,
    sub_id: str,
    result: ToolExecutionResult,
) -> LoopEvent:
    """根据 ToolApprovalStatus / ToolRunStatus 将 ToolRunner 结果转换为 LoopEvent。"""
    is_waiting_approval = (
        result.approval_status == ToolApprovalStatus.PENDING
        and result.run_status == ToolRunStatus.PENDING
    )
    if is_waiting_approval:
        event_status = GlobalMessageStatus.TOOL_WAITING_APPROVED
        is_error = False
    elif result.approval_status == ToolApprovalStatus.REJECTED:
        event_status = GlobalMessageStatus.TOOL_CALLED
        is_error = result.run_status == ToolRunStatus.FAILED
    elif result.run_status == ToolRunStatus.RUNNING:
        event_status = GlobalMessageStatus.TOOL_RUNNING
        is_error = False
    else:
        event_status = GlobalMessageStatus.TOOL_CALLED
        is_error = False

    return LoopEvent(
        client_id=client_id,
        sub_id=sub_id,
        session_id=result.session_id,
        error=is_error,
        messages=[
            Message(
                id=uuid_str(),
                parent_message_id=result.parent_message_id,
                role=GlobalMessageRole.TOOL,
                status=event_status,
                tool_call_id=result.tool_id,
                content=result.content,
                approval_status=result.approval_status,
                run_status=result.run_status,
            )
        ],
        last_message_event=event_status,
    )


class _SubLoopWorker:
    """单个 sub_id 的独立消费、工具执行与结果回传任务。"""

    def __init__(
        self,
        *,
        bridge: CloudSSEBridge,
        runner: ToolRunner,
        config: SubLoopConfig,
        session_config: SubLoopSessionConfig | None,
        pending_tool_task_service: PendingToolTaskService,
    ) -> None:
        self.bridge = bridge
        self.runner = runner
        self.config = config
        self.session_config = session_config
        self.pending_tool_task_service: PendingToolTaskService = pending_tool_task_service

        self.state = SubLoopState(client_id=bridge.client_id, sub_id=config.sub_id)
        self._upstream: SSESubscription | None = None
        self._task: asyncio.Task | None = None
        self._bg_tasks: set[asyncio.Task] = set()
        self._stop_event = asyncio.Event()
        self._message_turns: dict[str, int] = {}

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def set_session_config(self, session_config: SubLoopSessionConfig):
        """update session config, for support change model"""
        self.session_config = session_config

    async def start(self) -> None:
        """订阅上游队列并启动消费协程（不主动建立 SSE 连接）。"""
        if self.is_running:
            return
        self._stop_event.clear()
        self._upstream = self.bridge.subscribe(self.config.sub_id)
        self.state.phase = LoopPhase.RUNNING
        self.state.error = None
        self._task = asyncio.create_task(
            self._run(),
            name=f"agent-loop:{self.bridge.client_id}:{self.config.sub_id}",
        )

    async def stop(self) -> None:
        """取消后台派发与主循环，并退订该 sub_id 的上游订阅。"""
        logger.info("start stop loop {}", self.config.sub_id)
        self._stop_event.set()
        for t in list(self._bg_tasks):
            t.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)
            self._bg_tasks.clear()

        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

        await self.bridge.unsubscribe(self.config.sub_id)
        self._upstream = None
        self.state.phase = LoopPhase.DONE
        logger.info("stop loop {}", self.config.sub_id)

    async def _on_publish_tool_result(self, result: ToolExecutionResult | None) -> None:
        """处理 ToolRunner 返回的准入快照、RUNNING 状态或后台完成回调结果。"""
        if result is None:
            return

        if result.approval_status == ToolApprovalStatus.REJECTED:
            if result.tool_id in self.state.pending_tool_ids:
                self.state.pending_tool_ids.remove(result.tool_id)

        elif (
            result.approval_status == ToolApprovalStatus.PENDING
            and result.run_status == ToolRunStatus.PENDING
        ):
            if result.tool_id not in self.state.pending_tool_ids:
                self.state.pending_tool_ids.append(result.tool_id)
            if self.config.pause_on_approval:
                self.state.phase = LoopPhase.WAITING_APPROVAL

        elif result.run_status == ToolRunStatus.RUNNING:
            if self.state.phase == LoopPhase.WAITING_APPROVAL:
                self.state.phase = LoopPhase.RUNNING
        elif result.run_status in _TERMINAL_TOOL_STATUSES:
            if result.tool_id in self.state.pending_tool_ids:
                self.state.pending_tool_ids.remove(result.tool_id)
            if self.state.phase == LoopPhase.WAITING_APPROVAL and not self.state.pending_tool_ids:
                self.state.phase = LoopPhase.RUNNING

        event = build_tool_result_event(
            client_id=self.bridge.client_id,
            sub_id=self.config.sub_id,
            result=result,
        )
        self.bridge.publish_downstream(self.config.sub_id, event)

    async def resume_running(self) -> None:
        """重新提交或恢复连接时，将 worker 切回运行态并确保消费循环在跑。"""
        self.state.error = None
        self.state.phase = LoopPhase.RUNNING
        if not self.is_running:
            await self.start()

    def _spawn_tool_dispatch(self, event: LoopEvent) -> None:
        """在后台任务中派发 TOOL_CALLING，避免阻塞上游 SSE 主循环。"""
        task = asyncio.create_task(
            self._dispatch_tool_calls(event),
            name=f"tool-runner:{self.bridge.client_id}:{self.config.sub_id}",
        )
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def _dispatch_tool_calls(self, event: LoopEvent) -> None:
        """直接通过 ToolRunner 逐个推进工具调用（审核分流 / 异步执行触发）。"""
        session_id = event.session_id
        tool_calls: list[ToolCall] = list(event.remote_tool_calls or ())
        if not session_id or not tool_calls or not event.messages:
            logger.error("not event:{}",event.to_sse())
            return

        logger.debug("session:{} \n tool data:\n{}",session_id,event.model_dump_json(ensure_ascii=False))

        last_message = event.messages[-1]
        # new message, reset turn count
        if not last_message.parent_message_id:
            # _message_turns keep one message turn count
            self._message_turns.clear()
            current_turn = 1
            self._message_turns[last_message.id] = current_turn
        else:
            previous_turn = self._message_turns.get(last_message.parent_message_id, 1)
            current_turn = previous_turn + 1
            self._message_turns[last_message.parent_message_id] = current_turn

        logger.debug("session:{} max_turn_count:{} turn:{}",session_id, self.config.max_turn_count, current_turn)
        if current_turn > self.config.max_turn_count:
            self.state.phase = LoopPhase.ERROR
            self.state.error = "Exceeded the maximum number of turns."

        try:
            for tool_call in tool_calls:
                if current_turn > self.config.max_turn_count:
                    result = await self.runner.execute_skip_by_id(
                        session_id,
                        tool_call.id,
                        sub_id=self.config.sub_id,
                        user_token=self.config.user_token,
                        reason=f"Exceeded the maximum number of turns {self.config.max_turn_count}."
                    )
                else:
                    result = await self.runner.execute_by_id(
                        session_id,
                        tool_call.id,
                        sub_id=self.config.sub_id,
                        user_token=self.config.user_token,
                    )

                if result is not None:
                    await self._on_publish_tool_result(result)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log_exception(
                exc,
                f"工具执行失败 client_id={self.bridge.client_id} sub_id={self.config.sub_id}",
            )

    def _publish_heartbeat(self) -> None:
        """向当前 sub_id 的下游订阅推送心跳包。"""
        hb = LoopEvent(
            client_id=self.bridge.client_id,
            sub_id=self.config.sub_id,
            time=utcnow().isoformat(),
            last_message_event=GlobalMessageStatus.HEARTBEAT,
        )
        self.bridge.publish_downstream(self.config.sub_id, hb)

    async def _run(self) -> None:
        """上游事件消费主循环：拉取 -> 超时补发心跳 -> 处理 -> task_done。"""
        upstream = self._upstream
        if upstream is None:
            self.state.phase = LoopPhase.ERROR
            self.state.error = "Upstream SSESubscription is not initialized"
            return

        loop = asyncio.get_running_loop()
        heartbeat_interval = self.config.heartbeat_interval
        last_heartbeat = loop.time()

        try:
            while not self._stop_event.is_set():
                now = loop.time()
                remaining = (
                    heartbeat_interval - (now - last_heartbeat)
                    if heartbeat_interval > 0
                    else self.config.poll_timeout
                )
                wait_timeout = (
                    min(self.config.poll_timeout, max(remaining, 0.05))
                    if heartbeat_interval > 0
                    else self.config.poll_timeout
                )

                try:
                    raw = await asyncio.wait_for(upstream.get(), timeout=wait_timeout)
                except asyncio.TimeoutError:
                    if heartbeat_interval > 0 and (
                        loop.time() - last_heartbeat) >= heartbeat_interval:
                        self._publish_heartbeat()
                        last_heartbeat = loop.time()
                    continue

                if raw is None:
                    break

                event = getattr(raw, "loop_event", raw)
                try:
                    if event is None:
                        continue
                    await self._handle_event(event)
                    if self.state.phase in (LoopPhase.DONE, LoopPhase.ERROR):
                        await asyncio.sleep(0)
                        break
                finally:
                    upstream.task_done()

        except asyncio.CancelledError:
            self.state.phase = LoopPhase.DONE
            raise
        except Exception as exc:
            self.state.phase = LoopPhase.ERROR
            self.state.error = str(exc)
            log_exception(exc, f"_SubLoopWorker 异常 sub_id={self.config.sub_id}")

    async def _persist_tool_calls(self, event: LoopEvent) -> bool:
        """在派发工具执行前，将 TOOL_CALLING 中的工具任务持久化到数据库。"""
        session_id = event.session_id
        tool_calls: list[ToolCall] = list(event.remote_tool_calls or ())
        if not session_id or not tool_calls:
            return True

        pending = event.messages[-1] if event.messages else None
        if not pending:
            return False

        service: PendingToolTaskService = self.pending_tool_task_service
        try:
            for tool_call in tool_calls:
                arguments = tool_call.arguments or {}
                if not isinstance(arguments, dict):
                    arguments = {}
                description = str(arguments.get("description") or "")

                await service.save_pending_task(
                    tool_id=tool_call.id,
                    session_id=session_id,
                    tool_name=tool_call.name,
                    description=description,
                    request_data=arguments,
                    summary="",
                    dangerous=True,
                    risk_reason="",
                    parent_message_id=pending.parent_message_id or pending.id,
                    user_token=self.config.user_token,
                    approval_status=ToolApprovalStatus.PENDING,
                    run_status=ToolRunStatus.PENDING,
                    result_content=None,
                )
            return True
        except Exception as exc:
            log_exception(
                exc,
                f"持久化工具调用失败 client_id={self.bridge.client_id} sub_id={self.config.sub_id} session_id={session_id}",
            )
            return False

    async def _handle_event(self, event: LoopEvent) -> None:
        """单条事件分流：记录会话/事件状态、先落库再派发工具调用、处理终止状态并透传终态。"""
        event_type = event.last_message_event
        self.state.last_event = str(event_type) if event_type is not None else None

        if event_type == GlobalMessageStatus.TOOL_CALLING:
            persisted = await self._persist_tool_calls(event)
            if persisted:
                self._spawn_tool_dispatch(event)

        if event_type == GlobalMessageStatus.DONE:
            self.state.phase = LoopPhase.DONE
            self.bridge.publish_downstream(self.config.sub_id, event)
        elif event_type == GlobalMessageStatus.ERROR:
            self.state.phase = LoopPhase.ERROR
            self.state.error = event.messages[-1].content if event.messages else "SSE ERROR"
            self.bridge.publish_downstream(self.config.sub_id, event)


class AgentLoop:
    """单 client_id 下的多 sub_id Agent Loop 管理器。"""

    def __init__(
        self,
        *,
        bridge: CloudSSEBridge,
        executor: ToolExecutor,
        pending_tool_task_service: PendingToolTaskService,
        session_config_service: SessionConfigService,
        cloud_client: CloudClient,
        runner: ToolRunner | None = None,
        max_concurrent_subs: int | None = None,
        close_grace_seconds: float = BRIDGE_CLOSE_GRACE_SECONDS,
        close_check_interval: float = BRIDGE_CLOSE_CHECK_INTERVAL_SECONDS,
    ) -> None:
        self.bridge = bridge
        self.executor = executor
        self.pending_tool_task_service = pending_tool_task_service
        self.session_config_service = session_config_service
        self.cloud_client = cloud_client

        self.runner = runner or ToolRunner(
            client_id=bridge.client_id,
            executor=executor,
            pending_tool_task_service=pending_tool_task_service,
            session_config_service=session_config_service,
            on_completed=self._route_tool_completed,
        )

        self.close_grace_seconds = close_grace_seconds
        self.close_check_interval = close_check_interval
        self._semaphore = (
            asyncio.Semaphore(max_concurrent_subs)
            if max_concurrent_subs is not None
            else None
        )
        self._workers: dict[str, _SubLoopWorker] = {}
        self._submitting_tool_batches: set[tuple[str, str]] = set()
        self._lock = asyncio.Lock()
        self._terminated_since: float | None = None
        self._close_monitor_task: asyncio.Task | None = None

    def _ensure_close_monitor(self) -> None:
        if self._close_monitor_task is None or self._close_monitor_task.done():
            self._close_monitor_task = asyncio.create_task(
                self._monitor_bridge_close(),
                name=f"agent-loop-close-monitor:{self.bridge.client_id}",
            )

    def _can_close_bridge_connection(self) -> bool:
        """由 Loop 判断是否满足关闭底层 Cloud SSE 连接的条件。"""
        if not self.bridge.all_subscriptions_terminated:
            return False
        if any(w.is_running for w in self._workers.values()):
            return False
        if any(w.state.pending_tool_ids for w in self._workers.values()):
            return False
        return True

    async def _monitor_bridge_close(self) -> None:
        """轮询检查 bridge.all_subscriptions_terminated，满足条件且过宽限期后关闭连接。"""
        loop = asyncio.get_running_loop()
        try:
            while True:
                await asyncio.sleep(self.close_check_interval)
                if not self.bridge.running or not self.bridge.connected:
                    self._terminated_since = None
                    continue

                if self._can_close_bridge_connection():
                    now = loop.time()
                    if self._terminated_since is None:
                        self._terminated_since = now
                    elif (now - self._terminated_since) >= self.close_grace_seconds:
                        logger.info(
                            "agent loop close bridge connection client_id={} terminated_subs={}",
                            self.bridge.client_id,
                            sorted(self.bridge.terminated_sub_ids),
                        )
                        await self.bridge.close_connection()
                        self._terminated_since = None
                else:
                    self._terminated_since = None
        except asyncio.CancelledError:
            raise

    async def _route_tool_completed(self, sub_id: str, result: ToolExecutionResult) -> None:
        """接收 ToolRunner 后台任务完成回调，按 session_id 反查 sub_id、回传批次并推下游 SSE。"""
        session_id = result.session_id

        worker = self._workers.get(sub_id)
        if worker is None:
            logger.error("not found work:{}", sub_id)
            return

        await self._try_send_tool_done_message(result, session_id, worker)

        await worker._on_publish_tool_result(result)


    async def _try_send_tool_done_message(self, result: ToolExecutionResult, session_id: str,
                                          worker: _SubLoopWorker):

        if worker.session_config is None:
            logger.error("not found work session_config:{}", worker.config.sub_id)
            return

        parent_message_id = result.parent_message_id

        loop_config: SubLoopConfig = worker.config
        session_config: SubLoopSessionConfig= worker.session_config
        session_config.parent_message_id = parent_message_id

        tool_results: list[PendingToolTaskModel] = await self.pending_tool_task_service.list_results(
            session_id,
            parent_message_id=parent_message_id,
            user_token=loop_config.user_token,
        )

        all_done = bool(tool_results) and all(
            tool.run_status in _TERMINAL_TOOL_STATUSES
            for tool in tool_results
        )

        if not all_done or not parent_message_id:
            return

        batch_key = (loop_config.sub_id, parent_message_id)

        try:
            should_submit = False
            async with self._lock:
                if (batch_key not in self._submitting_tool_batches
                ):
                    self._submitting_tool_batches.add(batch_key)
                    should_submit = True

            if should_submit is False:
                logger.warning("submit exist:{}", batch_key)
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

            await self.on_send_messages(loop_config=loop_config,session_config=session_config,messages=tool_messages)

        finally:
            async with self._lock:
                self._submitting_tool_batches.discard(batch_key)

    async def _run_approval_completed(
        self,
        *,
        sub_id: str,
        session_id: str,
        tool_id: str,
        user_token: str,
    ) -> None:
        try:

            result = await self.runner.execute_by_id(
                session_id,
                tool_id,
                sub_id=sub_id,
                user_token=user_token,
            )

            if result is not None:
                await self._route_tool_completed(sub_id, result)

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log_exception(
                exc,
                f"审批后工具执行失败 client_id={self.bridge.client_id} session_id={session_id} tool_id={tool_id}",
            )

    async def _stop_close_monitor(self) -> None:
        """停止后台关连监控任务，防止新提交或停止过程中误关连接。"""
        logger.info("cancel stop close task")
        monitor = self._close_monitor_task
        self._close_monitor_task = None
        if monitor is not None and not monitor.done():
            monitor.cancel()
            with suppress(asyncio.CancelledError):
                await monitor

    async def _get_sub_worker(self, config: SubLoopConfig, session_config: SubLoopSessionConfig) -> _SubLoopWorker:
        """建立与服务端的 SSE 连接，停止待触发的关连监控，并确保 worker 处于运行中。"""
        await self._stop_close_monitor()
        self._terminated_since = None

        state = await self.start_sub(config,session_config)
        worker = self._workers.get(config.sub_id)
        if not worker:
            raise ValueError("work not start")

        await self.bridge.ensure_connected(
            sub_id=config.sub_id,
            headers=config.headers,
            timeout=config.connect_timeout,
        )

        worker.set_session_config(session_config)

        return worker

    async def start_sub(self, config: SubLoopConfig,
                        session_config: SubLoopSessionConfig | None = None) -> SubLoopState:
        """启动指定 sub_id 的 worker（已运行则幂等返回当前状态），并登记会话映射。"""
        logger.info("start sub:{}", config.sub_id)
        await self._stop_close_monitor()
        self._terminated_since = None
        self._ensure_close_monitor()

        async with self._lock:
            existing = self._workers.get(config.sub_id)
            if existing is not None and existing.is_running:
                return existing.state
            worker = _SubLoopWorker(
                bridge=self.bridge,
                runner=self.runner,
                config=config,
                session_config=session_config,
                pending_tool_task_service=self.pending_tool_task_service,
            )
            self._workers[config.sub_id] = worker

        if self._semaphore is not None:
            async with self._semaphore:
                await worker.start()
        else:
            await worker.start()

        logger.info("started sub:{}", config.sub_id)
        return worker.state

    def get_work_state(self, sub_id: str) -> SubLoopState | None:
        """查询指定 sub_id 当前的运行时状态快照。"""
        worker = self._workers.get(sub_id)
        return worker.state if worker is not None else None

    async def stop_sub_event(self, sub_id: str, session_id:str) -> BaseResponse | None:
        """停止并移除指定 sub_id 的 worker 及关联的 session 映射。"""
        logger.info("stop sub event:{}", sub_id)

        worker = self._workers.get(sub_id)
        if not worker:
            raise ValueError("work not start")

        return await self.cloud_client.events.stop(session_id,headers=worker.config.headers)


    async def stop_sub(self, sub_id: str) -> None:
        """停止并移除指定 sub_id 的 worker 及关联的 session 映射。"""
        logger.info("stop sub:{}", sub_id)

        async with self._lock:
            worker = self._workers.pop(sub_id, None)
            if worker is not None:
                self._submitting_tool_batches = {
                    k for k in self._submitting_tool_batches if k[0] != worker.config.sub_id
                }

        if worker is not None:
            await worker.stop()

    async def stop_all(self) -> None:
        """先取消关连监控与运行中工具任务，再并发停止全部 worker 并关闭连接。"""
        await self._stop_close_monitor()

        async with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
            self._submitting_tool_batches.clear()
        self._terminated_since = None

        await self.runner.cancel_all()
        await asyncio.gather(*(w.stop() for w in workers), return_exceptions=True)
        await self.bridge.close_connection()

    async def on_send_messages(
        self,
        *,
        loop_config: SubLoopConfig,
        session_config: SubLoopSessionConfig,
        messages: list[Message],
        retry_flag: bool = False,
    ) -> BaseResponse:
        """发送消息"""
        await self._get_sub_worker(loop_config, session_config)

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

        sub_id = loop_config.sub_id
        headers = loop_config.headers

        session_id = session_config.session_id

        if retry_flag:
            response: BaseResponse = await self.cloud_client.events.retry(sub_id, session_id, body,headers=headers)
        else:
            response: BaseResponse = await self.cloud_client.events.submit(sub_id, session_id, body,headers=headers)

        return response

    async def on_process_tool(
        self,
        *,
        session_id: str,
        tool_id: str,
        loop_config: SubLoopConfig,
        session_config: SubLoopSessionConfig,
    ) -> None:
        """工具审批完成后异步触发执行，后续状态更新与事件推送交由 Loop / 回调统一处理。"""

        worker = await self._get_sub_worker(loop_config,session_config)

        task = asyncio.create_task(
            self._run_approval_completed(
                sub_id=loop_config.sub_id,
                session_id=session_id,
                tool_id=tool_id,
                user_token=loop_config.user_token,
            ),
            name=f"tool-approval:{self.bridge.client_id}:{tool_id}",
        )

        worker._bg_tasks.add(task)
        task.add_done_callback(worker._bg_tasks.discard)

    async def on_tool_miss(
        self,
        *,
        loop_config: SubLoopConfig,
        session_config: SubLoopSessionConfig,
        tool_results: list[ToolExecutionResult]
    ) -> None:
        """工具审批完成后异步触发执行，后续状态更新与事件推送交由 Loop / 回调统一处理。"""

        worker = await self._get_sub_worker(loop_config,session_config)

        for result in tool_results:
            await worker._on_publish_tool_result(result)

