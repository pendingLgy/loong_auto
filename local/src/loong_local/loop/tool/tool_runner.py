"""工具执行器：负责准入检查、异步执行调度、去重、状态回写与完成回调。

整体执行流程：
    1. 读取任务与终态短路：
       按 (session_id, tool_id) 查询持久化任务；若不存在返回 None；若已处于终态
       (SUCCESS / FAILED) 或审批已拒绝 (REJECTED)，直接返回对应快照。
    2. 加载会话配置与准入检查 (inspect)：
       获取 SessionConfigModel，推导 policy 与 workspaces，调用 executor.inspect
       评估工具请求及风险等级。
    3. 人工审核分流：
       若当前未 APPROVED，且命中危险操作且工作区非全托管 (workspace_mode != FULL)，
       将状态更新为 PENDING/PENDING 并直接返回，不启动后台执行。
    4. 放行与异步派发：
       将状态更新为 APPROVED/RUNNING，通过 submit() 按 (session_id, tool_id)
       去重提交后台任务，并立即返回 RUNNING 状态快照。
    5. 后台执行与回调回传：
       _run_and_notify() 在后台执行工具、回写 SUCCESS/FAILED 状态，并通过
       on_completed Callable 将最终结果通知给上层 (Loop / SSE 扇出)。
"""

from __future__ import annotations

import asyncio
import inspect as py_inspect
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loguru import logger

from loong_contracts.common.tool_constant import (
    ToolApprovalStatus,
    ToolRunStatus,
)
from loong_local.core.logging import log_exception
from loong_local.schema.model import PendingToolTaskModel, SessionConfigModel, WorkspaceModelType
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService
from loong_local.tools import ToolExecutionError
from loong_local.tools.tool_executor import ToolCallRequest, ToolExecutor


@dataclass(frozen=True)
class ToolExecutionResult:
    """工具调用状态/结果通知（可用于返回准入结果、运行中快照或完成回调）。"""

    session_id: str
    parent_message_id: str
    tool_id: str
    tool_name: str
    approval_status: ToolApprovalStatus
    run_status: ToolRunStatus
    content: str


OnToolCompleted = Callable[[str,ToolExecutionResult], Awaitable[None] | None]


class ToolRunner:
    """工具执行器：inspect 决定审核或入队；放行后立即返回 RUNNING，后台任务完成后通过 Callable 回传。"""

    def __init__(
        self,
        client_id: str,
        executor: ToolExecutor,
        pending_tool_task_service: PendingToolTaskService,
        session_config_service: SessionConfigService,
        on_completed: OnToolCompleted | None = None,
    ) -> None:
        self.client_id = client_id
        self._executor = executor
        self._pending_tool_task_service = pending_tool_task_service
        self._session_config_service = session_config_service
        self._on_completed = on_completed
        self._running_tasks: dict[tuple[str, str], asyncio.Task[ToolExecutionResult]] = {}

    def is_running(self, session_id: str, tool_id: str) -> bool:
        task = self._running_tasks.get((session_id, tool_id))
        return task is not None and not task.done()

    def get_running_task(
        self,
        session_id: str,
        tool_id: str,
    ) -> asyncio.Task[ToolExecutionResult] | None:
        return self._running_tasks.get((session_id, tool_id))

    async def _emit_completed(self, sub_id: str, result: ToolExecutionResult) -> None:
        if self._on_completed is None:
            logger.error("not hook _on_completed")
            return
        try:
            output = self._on_completed(sub_id,result)
            if py_inspect.isawaitable(output):
                await output
        except Exception as exc:
            log_exception(exc, f"工具执行完成回调失败 tool_id={result.tool_id}")

    @staticmethod
    def _needs_review(inspection: Any, session_config: SessionConfigModel) -> bool:
        """判断会话工作区是否为全托管模式（WorkspaceModelType.FULL）。"""

        is_dangerous = bool(
            getattr(inspection, "dangerous", getattr(inspection, "needs_approval", False))
        )
        if not is_dangerous:
            return False

        return session_config.workspace_mode != WorkspaceModelType.FULL

    def _to_workspace_paths(self,session_config: SessionConfigModel) -> tuple[Path, ...]:
        return tuple(Path(w) for w in session_config.workspaces)

    async def execute_by_id(
        self,
        session_id: str,
        tool_id: str,
        *,
        sub_id: str,
        user_token: str,
    ) -> ToolExecutionResult | None:
        """
        入口方法：按任务 ID 推进工具生命周期（准入 -> 审核分流 / 异步执行）。

        流程步骤：
        1. 查询持久化任务；不存在返回 None，已结束/已拒绝直接返回终态快照。
        2. 读取会话配置并执行 executor.inspect()，得到规范化请求与风险评估。
        3. 若未审批且命中危险 + 非全托管，回写 PENDING/PENDING 并直接返回，等待人工审核。
        4. 否则回写 APPROVED/RUNNING，提交后台异步任务（自动去重），立即返回 RUNNING 快照。
        5. 后台任务完成后通过 on_completed Callable 回传最终结果，不在此处阻塞等待。
        """
        # Step 1: 读取持久化任务并处理终态/拒绝短路
        pending_task = await self._pending_tool_task_service.get_task(
            session_id=session_id,
            tool_id=tool_id,
            user_token=user_token,
        )
        if pending_task is None:
            return None

        parent_message_id = pending_task.parent_message_id or ""

        if pending_task.run_status in {ToolRunStatus.SUCCESS, ToolRunStatus.FAILED}:
            return ToolExecutionResult(
                session_id=pending_task.session_id,
                parent_message_id=parent_message_id,
                tool_id=pending_task.tool_id,
                tool_name=pending_task.tool_name,
                approval_status=pending_task.approval_status,
                run_status=pending_task.run_status,
                content=pending_task.result_content or "",
            )

        if pending_task.approval_status == ToolApprovalStatus.REJECTED:
            return ToolExecutionResult(
                session_id=pending_task.session_id,
                parent_message_id=parent_message_id,
                tool_id=pending_task.tool_id,
                tool_name=pending_task.tool_name,
                approval_status=ToolApprovalStatus.REJECTED,
                run_status=ToolRunStatus.FAILED,
                content=pending_task.result_content or "Tool rejected",
            )

        # Step 2: 加载会话配置并执行准入检查
        session_config: SessionConfigModel | None = await self._session_config_service.get(
            session_id,
            user_token=user_token,
        )
        if session_config is None:
            log_exception(
                RuntimeError(f"会话配置不存在 session_id={session_id}"),
                "读取会话配置失败",
            )
            return None

        policy = self._session_config_service.to_policy(session_config)
        workspaces = self._to_workspace_paths(session_config)

        arguments: dict[str, Any] = (
            pending_task.request_data if isinstance(pending_task.request_data, dict) else {}
        )
        inspection = self._executor.inspect(
            pending_task.tool_name,
            arguments,
            policy=policy,
            workspaces=workspaces,
        )

        # Step 3: 危险操作且非全托管 -> 落库 PENDING 并直接返回，交由人工审核
        if pending_task.approval_status != ToolApprovalStatus.APPROVED and self._needs_review(
            inspection, session_config
        ):
            reason = inspection.risk_reason or pending_task.risk_reason or "工具需要审核"
            await self._pending_tool_task_service.update_status(
                session_id,
                tool_id,
                approval_status=ToolApprovalStatus.PENDING,
                run_status=ToolRunStatus.PENDING,
                user_token=user_token,
                result=reason,
            )
            return ToolExecutionResult(
                session_id=pending_task.session_id,
                parent_message_id=parent_message_id,
                tool_id=pending_task.tool_id,
                tool_name=pending_task.tool_name,
                approval_status=ToolApprovalStatus.PENDING,
                run_status=ToolRunStatus.PENDING,
                content=reason,
            )

        # Step 4: 准入通过 -> 标记 RUNNING、派发异步任务并立即返回运行中状态
        if pending_task.run_status != ToolRunStatus.RUNNING:
            await self._pending_tool_task_service.update_status(
                session_id,
                tool_id,
                approval_status=ToolApprovalStatus.APPROVED,
                run_status=ToolRunStatus.RUNNING,
                user_token=user_token,
                result=None,
            )

        request_data = inspection.request.model_dump(mode="json")
        self.run_tool(
            pending_task=pending_task,
            request_data=request_data,
            policy=policy,
            workspaces=workspaces,
            sub_id=sub_id,
            user_token=user_token,
        )

        return ToolExecutionResult(
            session_id=pending_task.session_id,
            parent_message_id=parent_message_id,
            tool_id=pending_task.tool_id,
            tool_name=pending_task.tool_name,
            approval_status=ToolApprovalStatus.APPROVED,
            run_status=ToolRunStatus.RUNNING,
            content="Tool running",
        )
    async def execute_skip_by_id(
        self,
        session_id: str,
        tool_id: str,
        *,
        sub_id: str,
        user_token: str,
        reason:str,
    ) -> ToolExecutionResult | None:
        """
            跳过方法执行
        """
        pending_task = await self._pending_tool_task_service.get_task(
            session_id=session_id,
            tool_id=tool_id,
            user_token=user_token,
        )
        if pending_task is None:
            return None

        parent_message_id = pending_task.parent_message_id or ""

        await self._pending_tool_task_service.update_status(
            session_id,
            tool_id,
            approval_status=ToolApprovalStatus.REJECTED,
            run_status=ToolRunStatus.FAILED,
            user_token=user_token,
            result=reason,
        )

        skipToolExecutionResult = ToolExecutionResult(
            session_id=pending_task.session_id,
            parent_message_id=parent_message_id,
            tool_id=pending_task.tool_id,
            tool_name=pending_task.tool_name,
            approval_status=ToolApprovalStatus.REJECTED,
            run_status=ToolRunStatus.FAILED,
            content=reason,
        )

        await self._emit_completed(sub_id, skipToolExecutionResult)

        return skipToolExecutionResult

    def run_tool(
        self,
        *,
        pending_task: PendingToolTaskModel,
        request_data: dict[str, Any] | None = None,
        policy,
        workspaces,
        sub_id: str,
        user_token: str,
    ) -> asyncio.Task[ToolExecutionResult] | None:
        """提交异步执行任务（按 (session_id, tool_id) 去重，结束自动清理登记）。"""
        key = (pending_task.session_id, pending_task.tool_id)
        existing = self._running_tasks.get(key)
        if existing is not None and not existing.done():
            return None

        effective_args = (
            request_data
            if request_data is not None
            else (pending_task.request_data if isinstance(pending_task.request_data, dict) else {})
        )

        task: asyncio.Task[ToolExecutionResult] = asyncio.create_task(
            self._run_and_notify(
                pending_task=pending_task,
                request_data=effective_args,
                policy=policy,
                workspaces=workspaces,
                sub_id=sub_id,
                user_token=user_token,
            )
        )
        self._running_tasks[key] = task

        def cleanup(done: asyncio.Task[ToolExecutionResult]) -> None:
            if self._running_tasks.get(key) is done:
                self._running_tasks.pop(key, None)

        task.add_done_callback(cleanup)
        return task

    async def _run_and_notify(
        self,
        *,
        pending_task: PendingToolTaskModel,
        request_data: dict[str, Any],
        policy,
        workspaces,
        sub_id: str,
        user_token: str,
    ) -> ToolExecutionResult:
        """后台执行链路：执行工具 -> 回写终态 -> 触发 on_completed Callable。"""
        exec_result = await self._execute_once(
            pending_task=pending_task,
            request_data=request_data,
            policy=policy,
            workspaces=workspaces,
            user_token=user_token,
        )
        await self._emit_completed(sub_id,exec_result)
        return exec_result

    async def _execute_once(
        self,
        *,
        pending_task: PendingToolTaskModel,
        request_data: dict[str, Any],
        policy,
        workspaces,
        user_token: str,
    ) -> ToolExecutionResult:
        """单次执行底层工具并将成功/取消/异常统一落库为终态结果。"""
        parent_message_id = pending_task.parent_message_id or ""
        try:
            result = await self._executor.execute(
                session_id=pending_task.session_id,
                call=ToolCallRequest(
                    tool_id=pending_task.tool_id,
                    tool_name=pending_task.tool_name,
                    arguments=request_data,
                ),
                approved=True,
                policy=policy,
                workspaces=tuple(workspaces),
            )
            content = json.dumps(result.model_dump(), ensure_ascii=False)
            await self._pending_tool_task_service.update_status(
                pending_task.session_id,
                pending_task.tool_id,
                run_status=ToolRunStatus.SUCCESS,
                user_token=user_token,
                result=content,
            )
            return ToolExecutionResult(
                session_id=pending_task.session_id,
                parent_message_id=parent_message_id,
                tool_id=pending_task.tool_id,
                tool_name=pending_task.tool_name,
                approval_status=ToolApprovalStatus.APPROVED,
                run_status=ToolRunStatus.SUCCESS,
                content=content,
            )
        except asyncio.CancelledError:
            content = "Run tool cancelled"
            try:
                await self._pending_tool_task_service.update_status(
                    pending_task.session_id,
                    pending_task.tool_id,
                    run_status=ToolRunStatus.FAILED,
                    user_token=user_token,
                    result=content,
                )
            except Exception as update_exc:
                log_exception(update_exc, "更新取消状态失败")
            return ToolExecutionResult(
                session_id=pending_task.session_id,
                parent_message_id=parent_message_id,
                tool_id=pending_task.tool_id,
                tool_name=pending_task.tool_name,
                approval_status=ToolApprovalStatus.APPROVED,
                run_status=ToolRunStatus.FAILED,
                content=content,
            )
        except Exception as exc:
            log_exception(exc, "工具执行失败")
            content = str(exc) if isinstance(exc,ToolExecutionError) else "Run tool failed"
            try:
                await self._pending_tool_task_service.update_status(
                    pending_task.session_id,
                    pending_task.tool_id,
                    run_status=ToolRunStatus.FAILED,
                    user_token=user_token,
                    result=content,
                )
            except Exception as update_exc:
                log_exception(update_exc, "更新工具执行状态失败")
            return ToolExecutionResult(
                session_id=pending_task.session_id,
                parent_message_id=parent_message_id,
                tool_id=pending_task.tool_id,
                tool_name=pending_task.tool_name,
                approval_status=ToolApprovalStatus.APPROVED,
                run_status=ToolRunStatus.FAILED,
                content=content,
            )

    async def cancel_all(self) -> None:
        """取消当前所有正在执行的工具任务，并等待回收完成。"""
        tasks = [t for t in self._running_tasks.values() if not t.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
