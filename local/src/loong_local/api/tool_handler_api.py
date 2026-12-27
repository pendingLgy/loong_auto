"""工具审批恢复接口：确认后异步执行工具，并保存执行结果供轮询。"""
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
from loong_local.core.context import SessionContext
from loong_local.core.logging import log_exception
from loong_local.loop.agent_loop import AgentLoop
from loong_local.schema.model import PendingToolTaskModel, ToolCalledResponse
from loong_local.schema.request import ApprovalDecisionRequest
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService

router = APIRouter(prefix="/tools", tags=["工具审批"])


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
    session_context: SessionContext = request.state.session_context
    agent_loop: AgentLoop = session_context.agent_loop
    user_token = request.state.user_token

    session_config = await session_config_service.get(session_id,
                                                      user_token=request.state.user_token)
    if session_config is None:
        return Response.fail(request, msg="Workspace not exist")

    pending_task = await pending_tool_task_service.get_task(session_id=session_id, tool_id=tool_id,
                                                            user_token=request.state.user_token)
    if not pending_task:
        # 客户端可能在 tool_calling 帧到达后立即审批，此时后台任务可能尚未落库；
        # 返回 404 让客户端按统一重试逻辑等待，而不是把“任务不存在”当成成功。
        return Response.fail(request, code=404, data="Tool not exist")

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

    try:
        await pending_tool_task_service.update_status(
            session_id,
            tool_id,
            approval_status=ToolApprovalStatus.APPROVED,
            run_status=ToolRunStatus.RUNNING,
            user_token=request.state.user_token,
            result=None,
        )

        agent_loop.on_tool_approval_completed(session_id=session_id, tool_id=tool_id,
                                        user_token=user_token)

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
):
    """查询父消息下已保存的工具执行结果，供工具 Loop 回传云端。"""
    results = await pending_tool_task_service.list_results(
        session_id,
        parent_message_id=parent_message_id,
        user_token=request.state.user_token,
    )

    data = [
        _task_response(result, parent_message_id=parent_message_id)
        for result in results
    ]
    return Response.ok(request, data)


def _tool_message(
    tool_id: str,
    parent_message_id: str | None,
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
        run_status=tool_call_status,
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
