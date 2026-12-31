"""单个 sub_id 的上游 SSE 事件接收与处理 Worker（不依赖 CloudSSEBridge，不托管接收 Task）。"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
from enum import Enum

from httpx import Headers
from loguru import logger
from pydantic import SecretStr

from loong_contracts.agent.models import LoopEvent, Message, ToolCall, ToolDefinition
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.utils.uuid_util import uuid_str
from loong_local.core.logging import log_exception
from loong_local.loop.tool.tool_runner import ToolExecutionResult, ToolRunner
from loong_local.service.pending_tool_task_service import PendingToolTaskService

WORKER_HEARTBEAT_INTERVAL_SECONDS = 5.0
DEFAULT_MAX_TURN_COUNT = 10

TERMINAL_TOOL_STATUSES = frozenset({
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
    max_turn_count: int = DEFAULT_MAX_TURN_COUNT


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

    enable_summary: bool = True


@dataclass
class SubLoopState:
    client_id: str
    sub_id: str
    connected: bool = True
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
    """将 ToolRunner 执行结果转换为 LoopEvent。"""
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


class SubLoopWorker:
    """职责：暴露上游事件接收接口，处理 SSE 事件并写入下游内存队列，暴露单一拉取接口。"""

    def __init__(
        self,
        *,
        client_id: str,
        runner: ToolRunner,
        config: SubLoopConfig,
        session_config: SubLoopSessionConfig | None,
        pending_tool_task_service: PendingToolTaskService,
        downstream_maxsize: int = 500,
    ) -> None:
        self.client_id = client_id
        self.runner = runner
        self.config = config
        self.session_config = session_config
        self.pending_tool_task_service = pending_tool_task_service

        self.state = SubLoopState(client_id=client_id, sub_id=config.sub_id)
        self._downstream_queue: asyncio.Queue[LoopEvent | None] = asyncio.Queue(
            maxsize=downstream_maxsize
        )
        self._closed = False
        self._bg_tasks: set[asyncio.Task] = set()
        self._message_turns: dict[str, int] = {}

    def set_session_config(self, session_config: SubLoopSessionConfig) -> None:
        """更新会话配置（支持切模型等场景）。"""
        self.session_config = session_config

    def add_background_task(self, task: asyncio.Task) -> None:
        """托管外部创建的关联后台任务（如审批后执行），在 stop() 时统一取消。"""
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def stop(self) -> None:
        """取消关联的后台工具任务、收口状态并向队列投递结束哨兵。"""
        bg_tasks = list(self._bg_tasks)
        for task in bg_tasks:
            task.cancel()
        if bg_tasks:
            await asyncio.gather(*bg_tasks, return_exceptions=True)
            self._bg_tasks.clear()

        if self.state.phase == LoopPhase.RUNNING:
            self.state.phase = LoopPhase.DONE

        self._closed = True
        with suppress(asyncio.QueueFull):
            self._downstream_queue.put_nowait(None)

    # --- 对外暴露的接收上游事件接口 ---

    async def handle_event(self, event: LoopEvent | None) -> None:
        """接收并处理单条上游 SSE 事件。"""
        if event is None or self._closed:
            return
        if event.sub_id and event.sub_id != self.config.sub_id:
            return

        await self._enqueue_downstream(event)

        if self.state.phase == LoopPhase.IDLE:
            self.state.phase = LoopPhase.RUNNING

        event_type = event.last_message_event
        self.state.last_event = str(event_type) if event_type is not None else None

        if event_type == GlobalMessageStatus.TOOL_CALLING:
            if await self._persist_tool_calls(event):
                self._spawn_tool_dispatch(event)
            return

        if event_type == GlobalMessageStatus.DONE:
            self.state.phase = LoopPhase.DONE
        elif event_type == GlobalMessageStatus.ERROR:
            self.state.phase = LoopPhase.ERROR
            self.state.error = event.messages[-1].content if event.messages else "SSE ERROR"

    async def feed_events(self, events: list[LoopEvent]) -> None:
        """批量投递上游 SSE 事件。"""
        for event in events:
            await self.handle_event(event)

    # --- 对外暴露的唯一拉取下游队列接口 ---

    async def pull_event(self, timeout: float = 1.0) -> LoopEvent | None:
        """从下游队列拉取一条事件并自动确认；超时返回 None（不抛 TimeoutError），流结束返回 None。"""
        if timeout <= 0:
            raise ValueError("timeout must be greater than 0")
        try:
            event = await asyncio.wait_for(self._downstream_queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None
        self._downstream_queue.task_done()
        return event

    # --- 下游入队与工具结果处理 ---

    async def _enqueue_downstream(self, event: LoopEvent) -> None:
        if self._closed:
            return
        await self._downstream_queue.put(event)

    async def on_publish_tool_event(self, result: ToolExecutionResult | None) -> None:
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
            self.state.phase = LoopPhase.WAITING_APPROVAL
        elif result.run_status == ToolRunStatus.RUNNING:
            if self.state.phase == LoopPhase.WAITING_APPROVAL:
                self.state.phase = LoopPhase.RUNNING
        elif result.run_status in TERMINAL_TOOL_STATUSES:
            if result.tool_id in self.state.pending_tool_ids:
                self.state.pending_tool_ids.remove(result.tool_id)
            if self.state.phase == LoopPhase.WAITING_APPROVAL and not self.state.pending_tool_ids:
                self.state.phase = LoopPhase.RUNNING

        event = build_tool_result_event(
            client_id=self.client_id,
            sub_id=self.config.sub_id,
            result=result,
        )
        await self._enqueue_downstream(event)

    def _spawn_tool_dispatch(self, event: LoopEvent) -> None:
        """在后台任务中派发 TOOL_CALLING，避免阻塞调用方。"""
        task = asyncio.create_task(
            self._dispatch_tool_calls(event),
            name=f"tool-runner:{self.client_id}:{self.config.sub_id}",
        )
        self.add_background_task(task)

    async def _dispatch_tool_calls(self, event: LoopEvent) -> None:
        """直接通过 ToolRunner 逐个推进工具调用（审核分流 / 异步执行触发）。"""
        session_id = event.session_id
        tool_calls: list[ToolCall] = list(event.remote_tool_calls or ())
        if not session_id or not tool_calls or not event.messages:
            logger.error("invalid TOOL_CALLING event:{}", event.to_sse())
            return

        logger.debug("session:{} \n tool data:\n{}", session_id, event.model_dump_json(ensure_ascii=False))

        last_message = event.messages[-1]
        if not last_message.parent_message_id:
            self._message_turns.clear()
            current_turn = 1
            self._message_turns[last_message.id] = current_turn
        else:
            previous_turn = self._message_turns.get(last_message.parent_message_id, 1)
            current_turn = previous_turn + 1
            self._message_turns[last_message.parent_message_id] = current_turn

        logger.debug(
            "session:{} max_turn_count:{} turn:{}",
            session_id,
            self.config.max_turn_count,
            current_turn,
        )
        exceeded = current_turn > self.config.max_turn_count
        if exceeded:
            self.state.phase = LoopPhase.ERROR
            self.state.error = "Exceeded the maximum number of turns."

        try:
            for tool_call in tool_calls:
                if exceeded:
                    result = await self.runner.execute_skip_by_id(
                        session_id,
                        tool_call.id,
                        sub_id=self.config.sub_id,
                        user_token=self.config.user_token,
                        reason=f"Exceeded the maximum number of turns {self.config.max_turn_count}.",
                    )
                else:
                    result = await self.runner.execute_by_id(
                        session_id,
                        tool_call.id,
                        sub_id=self.config.sub_id,
                        user_token=self.config.user_token,
                    )

                if result is not None:
                    await self.on_publish_tool_event(result)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log_exception(
                exc,
                f"工具执行失败 client_id={self.client_id} sub_id={self.config.sub_id}",
            )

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
                arguments = tool_call.arguments if isinstance(tool_call.arguments, dict) else {}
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
                (
                    f"持久化工具调用失败 client_id={self.client_id} "
                    f"sub_id={self.config.sub_id} session_id={session_id}"
                ),
            )
            return False



    async def handle_tool_completed(self,result: ToolExecutionResult | None) -> None:
        """接收工具执行完成回调结果，更新状态并投递到下游队列。"""
        if result is None or self._closed:
            return

        await self.on_publish_tool_event(result)

    def mark_connected(self) -> None:
        """标记上游/代理流连接已建立。"""
        if self._closed:
            return
        self.state.connected = True
        self.state.error = None

    def mark_disconnected(self, reason: str | None = None) -> None:
        """标记连接失败/断开。"""
        self.state.connected = False
        if reason:
            self.state.error = reason

    @property
    def closed(self):
        return self._closed
