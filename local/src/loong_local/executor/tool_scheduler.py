"""工具执行调度器：一次只调度一个已审批的工具调用。"""

import asyncio
import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Iterable

from loong_contracts.common.tool_constant import (
    ToolApprovalStatus,
    ToolRunStatus,
)
from loong_contracts.agent.models import LoopEvent, Message
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils.uuid_util import uuid_str

from loong_local.core.logging import log_exception
from loong_local.schema.model import PendingToolTaskModel
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService
from loong_local.tools.tool_executor import ToolCallRequest, ToolExecutor


@dataclass(frozen=True)
class ToolExecutionResult:
    """一次工具调用执行完成后的结果通知。"""

    session_id: str
    parent_message_id: str
    tool_id: str
    tool_name: str
    approval_status: ToolApprovalStatus
    run_status: ToolRunStatus
    content: str

CompletionHook = Callable[[LoopEvent], Any]
class ToolExecutionScheduler:
    """管理已审批工具调用的单步执行与去重。"""

    def __init__(self,
                 client_id: str,
                 executor: ToolExecutor,
                 pending_tool_task_service: PendingToolTaskService,
                 session_config_service: SessionConfigService,
                 completion_hooks: list[CompletionHook] | None = None,) -> None:

        self._running_tool_tasks: dict[tuple[str, str], asyncio.Task[None]] = {}
        self._completion_hooks: list[CompletionHook] = completion_hooks or []
        self.client_id = client_id
        self._pending_tool_task_service: PendingToolTaskService | None = None
        self._session_config_service = None
        self._executor = executor

        self._pending_tool_task_service = pending_tool_task_service
        self._session_config_service = session_config_service


    async def _notify_completion(self, sub_id:str, result: ToolExecutionResult) -> None:
        loop_event = LoopEvent(
            client_id=self.client_id,
            sub_id=sub_id,
            session_id=result.session_id,
            messages=[Message(
                id=uuid_str(),
                parent_message_id=result.parent_message_id,
                role=GlobalMessageRole.TOOL,
                status=GlobalMessageStatus.TOOL_CALLED,
                tool_call_id=result.tool_id,
                content=result.content,
                approval_status=result.approval_status,
                run_status=result.run_status,
            )],
            last_message_event=GlobalMessageStatus.TOOL_CALLED,
        )
        await self._dispatch_hooks(loop_event)

    async def _notify_waiting_approved(self, sub_id:str, pending_task: PendingToolTaskModel) -> None:
        loop_event = LoopEvent(
            client_id=self.client_id,
            sub_id=sub_id,
            session_id=pending_task.session_id,
            messages=[Message(
                id=uuid_str(),
                parent_message_id=pending_task.parent_message_id,
                role=GlobalMessageRole.TOOL,
                status=GlobalMessageStatus.TOOL_WAITING_APPROVED,
                tool_call_id=pending_task.tool_id,
                content=pending_task.risk_reason or "",
                approval_status=ToolApprovalStatus.PENDING,
                run_status=ToolRunStatus.PENDING,
            )],
            last_message_event=GlobalMessageStatus.TOOL_WAITING_APPROVED,
        )
        await self._dispatch_hooks(loop_event)

    async def _dispatch_hooks(self, loop_event: LoopEvent) -> None:
        for hook in list(self._completion_hooks):
            try:
                output = hook(loop_event)
                if inspect.isawaitable(output):
                    await output
            except Exception as hook_exc:
                log_exception(hook_exc, "工具执行完成钩子调用失败")

    def has_running_task(self, session_id: str, tool_id: str) -> bool:
        task = self._running_tool_tasks.get((session_id, tool_id))
        return task is not None and not task.done()

    async def run(self, session_id: str, tool_id: str, *, user_token: str) -> bool:
        """按 session_id 和 tool_id 读取持久化任务后启动单步执行。"""
        if (
            self._pending_tool_task_service is None
            or self._session_config_service is None
            or self._executor is None
        ):
            raise RuntimeError("Tool Run Error")

        pending_task = await self._pending_tool_task_service.get_task(
            session_id=session_id,
            tool_id=tool_id,
            user_token=user_token,
        )
        if pending_task is None:
            return False
        if pending_task.run_status in {ToolRunStatus.SUCCESS, ToolRunStatus.FAILED}:
            return False
        if pending_task.approval_status == ToolApprovalStatus.REJECTED:
            return False
        if pending_task.approval_status == ToolApprovalStatus.PENDING:
            if pending_task.dangerous:
                await self._notify_waiting_approved(user_token, pending_task)
                return False
            await self._pending_tool_task_service.update_status(
                session_id,
                tool_id,
                approval_status=ToolApprovalStatus.APPROVED,
                run_status=ToolRunStatus.RUNNING,
                user_token=user_token,
                result=None,
            )
        elif pending_task.run_status == ToolRunStatus.PENDING:
            await self._pending_tool_task_service.update_status(
                session_id,
                tool_id,
                run_status=ToolRunStatus.RUNNING,
                user_token=user_token,
                result=None,
            )

        session_config = await self._session_config_service.get(
            session_id,
            user_token=user_token,
        )
        if session_config is None:
            log_exception(
                RuntimeError(f"会话配置不存在 session_id={session_id}"),
                "读取会话配置失败",
            )
            return False
        policy = self._session_config_service.to_policy(session_config)
        workspaces = self._session_config_service.to_workspaces(session_config)

        return self.start(
            pending_tool_task_service=self._pending_tool_task_service,
            executor=self._executor,
            pending_task=pending_task,
            policy=policy,
            workspaces=workspaces,
            user_token=user_token,
        )

    def start(
        self,
        *,
        pending_tool_task_service: PendingToolTaskService,
        executor,
        pending_task: PendingToolTaskModel,
        policy,
        workspaces,
        user_token: str,
    ) -> bool:
        """启动一个工具调用；同一 session/tool 已有任务时返回 False。"""
        key = (pending_task.session_id, pending_task.tool_id)
        existing = self._running_tool_tasks.get(key)
        if existing is not None and not existing.done():
            return False
        task = asyncio.create_task(self.execute_once(
            pending_tool_task_service=pending_tool_task_service,
            executor=executor,
            pending_task=pending_task,
            policy=policy,
            workspaces=workspaces,
            user_token=user_token,
        ))
        self._running_tool_tasks[key] = task

        def cleanup(done: asyncio.Task[None]) -> None:
            if self._running_tool_tasks.get(key) is done:
                self._running_tool_tasks.pop(key, None)

        task.add_done_callback(cleanup)
        return True

    async def execute_once(
        self,
        *,
        pending_tool_task_service: PendingToolTaskService,
        executor,
        pending_task: PendingToolTaskModel,
        policy,
        workspaces,
        user_token: str,
    ) -> None:
        """执行一次已审批的工具调用并回写工具状态。"""
        try:
            result = await executor.execute(
                ToolCallRequest(
                    tool_id=pending_task.tool_id,
                    tool_name=pending_task.tool_name,
                    arguments=pending_task.request_data,
                ),
                approved=True,
                policy=policy,
                workspaces=tuple(workspaces),
            )
            content = json.dumps(result.model_dump(), ensure_ascii=False)
            await pending_tool_task_service.update_status(
                pending_task.session_id,
                pending_task.tool_id,
                run_status=ToolRunStatus.SUCCESS,
                user_token=user_token,
                result=content,
            )
            await self._notify_completion(sub_id=user_token,result=ToolExecutionResult(
                session_id=pending_task.session_id,
                parent_message_id=pending_task.parent_message_id or "",
                tool_id=pending_task.tool_id,
                tool_name=pending_task.tool_name,
                approval_status=ToolApprovalStatus.APPROVED,
                run_status=ToolRunStatus.SUCCESS,
                content=content,
            ))
        except asyncio.CancelledError:
            try:
                await pending_tool_task_service.update_status(
                    pending_task.session_id,
                    pending_task.tool_id,
                    run_status=ToolRunStatus.FAILED,
                    user_token=user_token,
                    result="Run tool cancelled",
                )
            except Exception as update_exc:
                log_exception(update_exc, "更新取消状态失败")

            await self._notify_completion(sub_id=user_token,result=ToolExecutionResult(
                session_id=pending_task.session_id,
                parent_message_id=pending_task.parent_message_id or "",
                tool_id=pending_task.tool_id,
                tool_name=pending_task.tool_name,
                approval_status=ToolApprovalStatus.APPROVED,
                run_status=ToolRunStatus.FAILED,
                content="Run tool cancelled",
            ))

            raise
        except Exception as exc:
            log_exception(exc, "工具执行失败")
            try:
                await pending_tool_task_service.update_status(
                    pending_task.session_id,
                    pending_task.tool_id,
                    run_status=ToolRunStatus.FAILED,
                    user_token=user_token,
                    result="Run tool failed",
                )
            except Exception as update_exc:
                log_exception(update_exc, "更新工具执行状态失败")
            await self._notify_completion(sub_id=user_token,result=ToolExecutionResult(
                session_id=pending_task.session_id,
                parent_message_id=pending_task.parent_message_id or "",
                tool_id=pending_task.tool_id,
                tool_name=pending_task.tool_name,
                approval_status=ToolApprovalStatus.APPROVED,
                run_status=ToolRunStatus.FAILED,
                content="Run tool failed",
            ))

    async def recover_running_tasks(
        self,
        *,
        pending_tool_task_service: PendingToolTaskService,
        session_config_service,
        session_id: str,
        results: list[PendingToolTaskModel],
        executor,
        user_token: str,
    ) -> None:
        """服务重启后，为数据库仍处于 running 但内存无任务的记录重新提交执行。"""
        recoverable = [
            task for task in results
            if task.approval_status == ToolApprovalStatus.APPROVED
            and task.run_status in {ToolRunStatus.PENDING, ToolRunStatus.RUNNING}
            and not self.has_running_task(task.session_id, task.tool_id)
        ]
        if not recoverable:
            return
        session_config = await session_config_service.get(
            session_id,
            user_token=user_token,
        )
        if session_config is None:
            return
        policy = session_config_service.to_policy(session_config)
        workspaces = session_config_service.to_workspaces(session_config)

        for pending_task in recoverable:
            if self.has_running_task(pending_task.session_id, pending_task.tool_id):
                continue
            # 重新读取一次数据库，避免和刚刚完成的后台任务产生竞态。
            latest = await pending_tool_task_service.get_task(
                session_id=pending_task.session_id,
                tool_id=pending_task.tool_id,
                user_token=user_token,
            )
            if latest is None or latest.approval_status != ToolApprovalStatus.APPROVED:
                continue
            if latest.run_status not in {ToolRunStatus.PENDING, ToolRunStatus.RUNNING}:
                continue
            if latest.run_status == ToolRunStatus.PENDING:
                await pending_tool_task_service.update_status(
                    latest.session_id,
                    latest.tool_id,
                    run_status=ToolRunStatus.RUNNING,
                    user_token=user_token,
                    result=None,
                )
            self.start(
                pending_tool_task_service=pending_tool_task_service,
                executor=executor,
                pending_task=latest,
                policy=policy,
                workspaces=workspaces,
                user_token=user_token,
            )
