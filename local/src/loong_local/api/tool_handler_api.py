"""工具审批恢复接口：确认后异步执行工具，并保存执行结果供轮询。"""
from copy import copy, deepcopy

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Query, Request
from pydantic import SecretStr

from loong_contracts.common.llm_message_constant import (
    GlobalMessageRole,
    GlobalMessageStatus,
)
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.request.message import LLMParamRequest
from loong_contracts.response import BaseResponse
from loong_contracts.utils import Response
from loong_contracts.utils.uuid_util import uuid_str
from loong_local.config.config_global import GlobalConfig
from loong_local.core.context import SessionContext
from loong_local.core.logging import log_exception
from loong_local.loop.agent_loop import AgentLoop, SubLoopSessionConfig, SubLoopConfig
from loong_local.schema.model import PendingToolTaskModel, ToolCalledResponse, SessionConfigModel
from loong_local.schema.request import ApprovalDecisionRequest
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.session_config_service import SessionConfigService
from loong_local.service.supplier_config_service import SupplierConfigService
from loong_local.tools import GLOBAL_TOOL_REGISTRY

router = APIRouter(prefix="/tools", tags=["工具审批"])


@router.post("/{session_id}/approved/{tool_id}", response_model=BaseResponse[ToolCalledResponse])
@inject
async def resume_tool_endpoint(
    request: Request,
    session_id: str,
    tool_id: str,
    decision: ApprovalDecisionRequest,
    pending_tool_task_service: PendingToolTaskService = Depends(Provide["PendingToolTaskService"]),
    session_config_service: SessionConfigService = Depends(Provide["SessionConfigService"]),
    supplier_config_service: SupplierConfigService = Depends(Provide["SupplierConfigService"])
):
    session_context: SessionContext = request.state.session_context
    agent_loop: AgentLoop = session_context.agent_loop
    global_config: GlobalConfig = request.app.state.global_config

    sub_id = session_context.sub_id
    user_token = session_context.user_token

    local_session_config:SessionConfigModel | None = await session_config_service.get(session_id,
                                                      user_token=user_token)
    if local_session_config is None:
        return Response.fail(request, msg="Workspace not exist")

    pending_task = await pending_tool_task_service.get_task(session_id=session_id, tool_id=tool_id,
                                                            user_token=user_token)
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
            user_token=user_token,
            result=content,
        )

        approval_status = ToolApprovalStatus.REJECTED
        run_status = ToolRunStatus.FAILED

    else:

        approval_status = ToolApprovalStatus.APPROVED
        run_status = ToolRunStatus.RUNNING
        content = "Tool is running"

        await pending_tool_task_service.update_status(
            session_id,
            tool_id,
            approval_status=approval_status,
            run_status=ToolRunStatus.RUNNING,
            user_token=user_token,
            result=None,
        )

    try:

        llm: LLMParamRequest = deepcopy(decision.llm)
        provider_config = await supplier_config_service.get_config(llm.provider,
                                                                   user_token=user_token)
        if provider_config is None:
            return Response.fail(request, msg="未配置供应商")
        if not provider_config.api_key:
            return Response.fail(request, msg="未配置api_key")

        if provider_config.base_url:
            llm.url = provider_config.base_url.strip()

        llm.api_key = SecretStr(provider_config.api_key)

        tenant_id = int(session_context.tenant_id) if session_context.tenant_id else 0
        user_id = int(session_context.user_id) if session_context.user_id else 0

        loop_config = SubLoopConfig(
            sub_id=sub_id,
            user_token=user_token,
            headers=session_context.build_headers(),
            pause_on_approval=True,
            max_turn_count=global_config.max_turn_count
        )

        session_config = SubLoopSessionConfig(
            tenant_id=tenant_id,
            user_id=user_id,
            session_id=session_id,
            workspace_id=local_session_config.workspace_id,
            parent_message_id=pending_task.parent_message_id,
            provider=llm.provider,
            model=llm.model,
            temperature=llm.temperature,
            url=llm.url,
            api_key=SecretStr(provider_config.api_key),
            thinking_level=llm.thinking_level,
            enable_summary=request.app.state.global_config.enable_summary,
            tools=GLOBAL_TOOL_REGISTRY.get_all_definitions(),
        )

        await agent_loop.on_process_tool(session_id=session_id, tool_id=tool_id,
                                                    loop_config=loop_config,
                                                    session_config=session_config)

    except Exception as exc:
        log_exception(exc, "启动工具执行失败")
        await pending_tool_task_service.update_status(
            session_id,
            tool_id,
            run_status=ToolRunStatus.FAILED,
            user_token=user_token,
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
        tool_call_status=run_status,
        content=content,
        approval_status=approval_status,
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

    session_context: SessionContext = request.state.session_context
    user_token = session_context.user_token

    results = await pending_tool_task_service.list_results(
        session_id,
        parent_message_id=parent_message_id,
        user_token=user_token,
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
