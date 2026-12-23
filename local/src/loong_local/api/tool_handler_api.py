"""工具审批恢复接口：确认后异步执行工具，并保存执行结果供轮询。"""
import asyncio
import json

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Query, Request

from loong_contracts.common.llm_message_constant import (
    GlobalMessageRole,
    GlobalMessageStatus,
)
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.response import BaseResponse
from loong_contracts.utils import Response
from loong_contracts.utils.uuid_util import uuid_str
from loong_local.core.context import SSEContext
from loong_local.core.logging import log_exception
from loong_local.schema.model import PendingToolTaskModel, ToolCalledResponse
from loong_local.schema.request import ApprovalDecisionRequest
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService
from loong_local.tools.tool_executor import ToolCallRequest

router = APIRouter(prefix="/tools", tags=["工具审批"])

_running_tool_tasks: dict[tuple[str, str], asyncio.Task[None]] = {}


def _tool_message(
    tool_id: str,
    parent_message_id: str,
    tool_call_status: ToolRunStatus | None,
    content: str,
    *,
    approval_status: ToolApprovalStatus | None = None,
) -> ToolCalledResponse:
    return ToolCalledResponse(
        id=uuid_str(),
        parent_message_id=parent_message_id,
        role=GlobalMessageRole.TOOL,
        status=GlobalMessageStatus.TOOL_CALLED,
        tool_call_status=tool_call_status,
        tool_call_id=tool_id,
        content=content,
        approval_status=approval_status,
    )


def _task_response(
    task: PendingToolTaskModel,
    *,
    parent_message_id: str | None = None,
) -> ToolCalledResponse:
    parent_id = parent_message_id or task.parent_message_id
    if task.approval_status == ToolApprovalStatus.PENDING:
        return _tool_message(
            task.tool_id,
            parent_id,
            ToolRunStatus.PENDING,
            "",
            approval_status=task.approval_status,
        )
    if (
        task.approval_status == ToolApprovalStatus.APPROVED
        and task.run_status in {ToolRunStatus.PENDING, ToolRunStatus.RUNNING}
    ):
        return _tool_message(
            task.tool_id,
            parent_id,
            ToolRunStatus.RUNNING,
            "Tool is running",
            approval_status=task.approval_status,
        )
    if task.approval_status == ToolApprovalStatus.REJECTED:
        return _tool_message(
            task.tool_id,
            parent_id,
            ToolRunStatus.SUCCESS,
            task.result_content or "User rejected the tool",
            approval_status=task.approval_status,
        )
    if task.run_status == ToolRunStatus.SUCCESS:
        return _tool_message(
            task.tool_id,
            parent_id,
            ToolRunStatus.SUCCESS,
            task.result_content or "",
            approval_status=task.approval_status,
        )
    return _tool_message(
        task.tool_id,
        parent_id,
        ToolRunStatus.FAILED,
        task.result_content or "Run tool failed",
        approval_status=task.approval_status,
    )


async def _execute_approved_tool(
    *,
    pending_tool_task_service: PendingToolTaskService,
    executor,
    pending_task: PendingToolTaskModel,
    policy,
    workspaces,
    user_token: str,
) -> None:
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
    except asyncio.CancelledError:
        try:
            await pending_tool_task_service.update_status(
                pending_task.session_id,
                pending_task.tool_id,
                run_status=ToolRunStatus.FAILED,
                user_token=user_token,
                result="Run tool cancelled",
            )
        except Exception:
            log_exception(Exception("更新取消状态失败"), "工具执行取消")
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


def _has_running_task(session_id: str, tool_id: str) -> bool:
    task = _running_tool_tasks.get((session_id, tool_id))
    return task is not None and not task.done()


def _start_tool_execution(
    *,
    pending_tool_task_service: PendingToolTaskService,
    executor,
    pending_task: PendingToolTaskModel,
    policy,
    workspaces,
    user_token: str,
) -> bool:
    """启动后台执行；已有活跃任务时返回 False，避免重复执行。"""
    key = (pending_task.session_id, pending_task.tool_id)
    existing = _running_tool_tasks.get(key)
    if existing is not None and not existing.done():
        return False
    task = asyncio.create_task(_execute_approved_tool(
        pending_tool_task_service=pending_tool_task_service,
        executor=executor,
        pending_task=pending_task,
        policy=policy,
        workspaces=workspaces,
        user_token=user_token,
    ))
    _running_tool_tasks[key] = task

    def cleanup(done: asyncio.Task[None]) -> None:
        if _running_tool_tasks.get(key) is done:
            _running_tool_tasks.pop(key, None)

    task.add_done_callback(cleanup)
    return True


async def _recover_running_tasks(
    *,
    request: Request,
    pending_tool_task_service: PendingToolTaskService,
    session_config_service: SessionConfigService,
    session_id: str,
    results: list[PendingToolTaskModel],
) -> None:
    """服务重启后，为数据库仍处于 running 但内存无任务的记录重新提交执行。"""
    recoverable = [
        task for task in results
        if task.approval_status == ToolApprovalStatus.APPROVED
           and task.run_status in {ToolRunStatus.PENDING, ToolRunStatus.RUNNING}
           and not _has_running_task(task.session_id, task.tool_id)
    ]
    if not recoverable:
        return
    session_config = await session_config_service.get(
        session_id,
        user_token=request.state.user_token,
    )
    if session_config is None:
        return
    policy = SessionConfigService.to_policy(session_config)
    workspaces = SessionConfigService.to_workspaces(session_config)
    sse_context = getattr(request.state, "sse_context", None)
    executor = getattr(sse_context, "tool_executor", None) or request.app.state.tool_executor

    for pending_task in recoverable:
        if _has_running_task(pending_task.session_id, pending_task.tool_id):
            continue
        # 重新读取一次数据库，避免和刚刚完成的后台任务产生竞态。
        latest = await pending_tool_task_service.get_task(
            session_id=pending_task.session_id,
            tool_id=pending_task.tool_id,
            user_token=request.state.user_token,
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
                user_token=request.state.user_token,
                result=None,
            )
        _start_tool_execution(
            pending_tool_task_service=pending_tool_task_service,
            executor=executor,
            pending_task=latest,
            policy=policy,
            workspaces=workspaces,
            user_token=request.state.user_token,
        )


@router.post("/{session_id}/approved/{tool_id}", response_model=BaseResponse[ToolCalledResponse])
@inject
async def resume_tool_endpoint(
    request: Request,
    session_id: str,
    tool_id: str,
    decision: ApprovalDecisionRequest,
    pending_tool_task_service: PendingToolTaskService = Depends(Provide["PendingToolTaskService"]),
    session_config_service: SessionConfigService = Depends(Provide["SessionConfigService"])
):
    context: SSEContext = request.state.sse_context

    session_config = await session_config_service.get(session_id,
                                                      user_token=request.state.user_token)
    if session_config is None:
        return Response.fail(request, data="Workspace not exist")

    policy = SessionConfigService.to_policy(session_config)
    # 工作目录只做解析前的传递，存在性校验延迟到工具执行时处理，减少中间件耗时。
    workspaces = SessionConfigService.to_workspaces(session_config)

    pending_task = await pending_tool_task_service.get_task(
        session_id=session_id, tool_id=tool_id, user_token=request.state.user_token)
    if not pending_task:
        # 客户端可能在 tool_calling 帧到达后立即审批，此时后台任务可能尚未落库；
        # 返回 404 让客户端按统一重试逻辑等待，而不是把“任务不存在”当成成功。
        return Response.fail(request, code=404, data="Tool not exist")

    if pending_task.approval_status != ToolApprovalStatus.PENDING:
        if (
            pending_task.approval_status == ToolApprovalStatus.APPROVED
            and pending_task.run_status in {ToolRunStatus.PENDING, ToolRunStatus.RUNNING}
            and not _has_running_task(pending_task.session_id, pending_task.tool_id)
        ):
            # 服务重启后内存任务表为空，但数据库仍是 running；重新提交执行。
            latest = await pending_tool_task_service.get_task(
                session_id=session_id,
                tool_id=tool_id,
                user_token=request.state.user_token,
            ) or pending_task
            if (
                latest.approval_status == ToolApprovalStatus.APPROVED
                and latest.run_status in {ToolRunStatus.PENDING, ToolRunStatus.RUNNING}
            ):
                if latest.run_status == ToolRunStatus.PENDING:
                    await pending_tool_task_service.update_status(
                        session_id,
                        tool_id,
                        run_status=ToolRunStatus.RUNNING,
                        user_token=request.state.user_token,
                        result=None,
                    )
                executor = context.tool_executor or request.app.state.tool_executor
                _start_tool_execution(
                    pending_tool_task_service=pending_tool_task_service,
                    executor=executor,
                    pending_task=latest,
                    policy=policy,
                    workspaces=workspaces,
                    user_token=request.state.user_token,
                )
                pending_task = latest
        return Response.ok(request, _task_response(pending_task))

    # 用户拒绝：标记审核拒绝和任务完成，不执行工具。
    if not decision.approved:
        content = "User rejected the tool"
        await pending_tool_task_service.update_status(
            session_id,
            tool_id,
            approval_status=ToolApprovalStatus.REJECTED,
            run_status=ToolRunStatus.SUCCESS,
            user_token=request.state.user_token,
            result=content,
        )
        return Response.ok(request, _tool_message(
            tool_id,
            pending_task.parent_message_id,
            ToolRunStatus.SUCCESS,
            content,
            approval_status=ToolApprovalStatus.REJECTED,
        ))

    # 用户同意：先标记审核通过和任务运行中，再在后台执行工具。
    executor = context.tool_executor or request.app.state.tool_executor
    try:
        await pending_tool_task_service.update_status(
            session_id,
            tool_id,
            approval_status=ToolApprovalStatus.APPROVED,
            run_status=ToolRunStatus.RUNNING,
            user_token=request.state.user_token,
            result=None,
        )
        _start_tool_execution(
            pending_tool_task_service=pending_tool_task_service,
            executor=executor,
            pending_task=pending_task,
            policy=policy,
            workspaces=workspaces,
            user_token=request.state.user_token,
        )
    except Exception as exc:
        log_exception(exc, "启动工具执行失败")
        await pending_tool_task_service.update_status(
            session_id,
            tool_id,
            run_status=ToolRunStatus.FAILED,
            user_token=request.state.user_token,
            result="Run tool failed",
        )
        return Response.ok(request, _tool_message(
            tool_id,
            pending_task.parent_message_id,
            ToolRunStatus.FAILED,
            "Run tool failed",
            approval_status=ToolApprovalStatus.APPROVED,
        ))

    return Response.ok(request, _tool_message(
        tool_id,
        pending_task.parent_message_id,
        ToolRunStatus.RUNNING,
        "Tool is running",
        approval_status=ToolApprovalStatus.APPROVED,
    ))


@router.get("/{session_id}/results", response_model=BaseResponse[list[ToolCalledResponse]])
@inject
async def list_tool_results(
    request: Request,
    session_id: str,
    parent_message_id: str = Query(default=None),
    pending_tool_task_service: PendingToolTaskService = Depends(Provide["PendingToolTaskService"]),
    session_config_service: SessionConfigService = Depends(Provide["SessionConfigService"]),
):
    """查询父消息下已保存的工具执行结果，供工具 Loop 回传云端。"""
    results = await pending_tool_task_service.list_results(
        session_id,
        parent_message_id=parent_message_id,
        user_token=request.state.user_token,
    )
    await _recover_running_tasks(
        request=request,
        pending_tool_task_service=pending_tool_task_service,
        session_config_service=session_config_service,
        session_id=session_id,
        results=results,
    )
    data = [
        _task_response(result, parent_message_id=parent_message_id)
        for result in results
    ]
    return Response.ok(request, data)
