"""工具审批恢复接口：确认后通过统一执行入口真正执行工具。"""
import json

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from loong_contracts.common.llm_message_constant import (
    GlobalMessageRole,
    GlobalMessageStatus,
)
from loong_contracts.common.tool_constant import GlobalToolCallStatus, ToolTaskStatus
from loong_contracts.response import BaseResponse
from loong_contracts.utils import Response
from loong_contracts.utils.uuid_util import uuid_str

from loong_local.core.context import SSEContext
from loong_local.core.logging import log_exception
from loong_local.schema.model import ToolCalledResponse
from loong_local.schema.request import ApprovalDecisionRequest
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService
from loong_local.tools.tool_executor import ToolCallRequest

router = APIRouter(prefix="/tools", tags=["工具审批"])


def _tool_message(tool_id: str, parent_message_id: str, tool_call_satus: GlobalToolCallStatus,
                  content: str) -> ToolCalledResponse:
    return ToolCalledResponse(id=uuid_str(), parent_message_id=parent_message_id, role=GlobalMessageRole.TOOL,
                   status=GlobalMessageStatus.TOOL_CALLED, tool_call_status=tool_call_satus, tool_call_id=tool_id, content=content)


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

    session_config = await session_config_service.get(session_id, user_token=request.state.user_token)
    if session_config is None:
        return Response.fail(request,data="Workspace not exist")

    policy = SessionConfigService.to_policy(session_config)
    # 工作目录只做解析前的传递，存在性校验延迟到工具执行时处理，减少中间件耗时。
    workspaces = SessionConfigService.to_workspaces(session_config)

    pending_task = await pending_tool_task_service.get_task(
        session_id=session_id, tool_id=tool_id, user_token=request.state.user_token)
    if not pending_task:
        # 客户端可能在 tool_calling 帧到达后立即审批，此时后台任务可能尚未落库；
        # 返回 404 让客户端按统一重试逻辑等待，而不是把“任务不存在”当成成功。
        raise HTTPException(status_code=404, detail="待审批工具任务不存在")

    if pending_task.status != ToolTaskStatus.PENDING:
        return Response.ok(request, _tool_message(tool_id, pending_task.parent_message_id, GlobalToolCallStatus.FAIL,
                                                  pending_task.result_content if pending_task.result_content else "Tool run exception"))

    # 用户拒绝：更新状态、清理任务，不执行工具。
    if not decision.approved:
        await pending_tool_task_service.update_status(
            session_id, tool_id, status=ToolTaskStatus.REJECTED,
            user_token=request.state.user_token, result="User rejected the tool")

        return Response.ok(request, _tool_message(tool_id, pending_task.parent_message_id, GlobalToolCallStatus.SUCCESS, "User rejected the tool"))

    # 用户同意：用单例执行器执行，执行时传入本会话的策略与工作目录。
    executor = context.tool_executor or request.app.state.tool_executor

    try:
        result = await executor.execute(
            ToolCallRequest(tool_id=tool_id, tool_name=pending_task.tool_name,
                            arguments=pending_task.request_data),
            approved=True,
            policy=policy,
            workspaces=tuple(workspaces),
        )
    except Exception as exc:
        log_exception(exc, "工具执行失败")
        await pending_tool_task_service.update_status(
            session_id, tool_id, status=ToolTaskStatus.FAILED,
            user_token=request.state.user_token, result="Run tool failed")
        return Response.ok(request, _tool_message(tool_id, pending_task.parent_message_id, GlobalToolCallStatus.FAIL, "Run tool failed"))

    content = json.dumps(result.model_dump(), ensure_ascii=False)

    await pending_tool_task_service.update_status(
        session_id, tool_id, status=ToolTaskStatus.APPROVED,
        user_token=request.state.user_token, result=content)

    return Response.ok(request, _tool_message(tool_id, pending_task.parent_message_id, GlobalToolCallStatus.SUCCESS, content))

@router.get("/{session_id}/results", response_model=BaseResponse[list[ToolCalledResponse]])
@inject
async def list_tool_results(
        request: Request,
        session_id: str,
        parent_message_id: str = Query(default=None),
        pending_tool_task_service: PendingToolTaskService = Depends(Provide["PendingToolTaskService"]),
):
    """查询父消息下已执行的工具结果，供工具 Loop 回传云端。"""
    results = await pending_tool_task_service.list_results(
        session_id,
        parent_message_id=parent_message_id,
        user_token=request.state.user_token,
    )
    if not request:
        return Response.fail(request,msg="暂无数据")

    data = [
        _tool_message(result.tool_id, parent_message_id, result.tool_call_status, (result.result_content or "Tool run exception"))
        for result in results
    ]

    return Response.ok(request, data)
