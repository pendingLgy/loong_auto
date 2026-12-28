"""消息提交入口；认证、自动拒绝及上下文补齐交由应用服务。"""
from copy import copy

import httpx
from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Path, Query, Request
from loguru import logger
from pydantic import SecretStr
from sqlalchemy import select

from loong_contracts.agent.models import Message
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from loong_contracts.response import BaseResponse
from loong_contracts.response.base import BasePageResponse
from loong_contracts.response.message import RawMessageResponse
from loong_contracts.utils import Response
from loong_contracts.utils.datetime_util import to_millis
from loong_contracts.utils.uuid_util import uuid_str
from loong_local import schema
from loong_local.core.context import SessionContext
from loong_local.core.exceptions import CloudHttpError
from loong_local.loop.agent_loop import SubLoopConfig, SubLoopState, SubLoopModelConfig
from loong_local.loop.brige import CloudSSEConnectionError
from loong_local.loop.tool.tool_runner import ToolExecutionResult
from loong_local.schema.model import PendingToolTaskModel
from loong_local.service.pending_tool_task_service import PendingToolTaskService
from loong_local.service.supplier_config_service import SupplierConfigService
from loong_local.tools import GLOBAL_TOOL_REGISTRY

router = APIRouter(prefix="/session", tags=["消息提交接口转发"])


@router.post("/{session_id}/message")
@inject
async def submit_message(request: Request, session_id: str, body: AddMessageRequest,
                         supplier_config_service: SupplierConfigService = Depends(Provide["SupplierConfigService"])
                         ):
    session_context: SessionContext = request.state.session_context
    cloud_client = session_context.cloud_client
    agent_loop = session_context.agent_loop

    user_token = session_context.user_token
    sub_id = session_context.sub_id

    if not body.llm:
        return Response.fail(request, msg="请求选择模型")

    llm: LLMParamRequest = copy(body.llm)

    provider_config = await supplier_config_service.get_config(llm.provider,user_token=user_token)
    if provider_config is None:
        return Response.fail(request, msg="未配置供应商")
    if not provider_config.api_key:
        return Response.fail(request, msg="未配置api_key")

    if provider_config.base_url:
        llm.url = provider_config.base_url.strip()

    llm.api_key = SecretStr(provider_config.api_key)
    llm.temperature = 1

    body.tools = GLOBAL_TOOL_REGISTRY.get_all_definitions()
    body.enable_summary = request.app.state.global_config.enable_summary
    body.llm = llm

    try:
        tenant_id = int(session_context.tenant_id) if session_context.tenant_id else 0
        user_id = int(session_context.user_id) if session_context.user_id else 0

        loop_config = SubLoopConfig(
            sub_id=sub_id,
            user_token=user_token,
            headers=session_context.build_headers(),
            pause_on_approval=True,
        )

        model_config = SubLoopModelConfig(
            tenant_id=tenant_id,
            user_id=user_id,
            workspace_id=body.workspace_id,
            provider=llm.provider,
            model=llm.model,
            temperature=llm.temperature,
            url=llm.url,
            api_key=SecretStr(provider_config.api_key),
            thinking_level=llm.thinking_level,
        )

        sub_loop_status: SubLoopState = await agent_loop.submit(config=loop_config,
                                                                model_config=model_config)

        if sub_loop_status.error:
            raise CloudSSEConnectionError(sub_loop_status.error)

    except Exception as exc:
        logger.warning("SSE 订阅失败 session_id={} error={}", session_id, exc)
        return Response.fail(request, msg="SSE连接失败")

    try:

        result: BaseResponse = await cloud_client.events.submit(
            sub_id, session_id, body=body, headers=session_context.build_headers()
        )
        logger.info("path={} status={}", request.url.path, result.code,
                    request_id=result.request_id,
                    request_date=result.request_date)

    except httpx.HTTPStatusError as e:
        raise CloudHttpError(status=e.response.status_code, message=e.response.text,
                             headers=e.response.headers)

    return result


@router.post("/{session_id}/message/retry")
@inject
async def retry_message(request: Request, session_id: str, body: AddMessageRequest,
                        supplier_config_service: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
                        pending_tool_task_service: PendingToolTaskService = Depends(Provide["PendingToolTaskService"]),
                        ):
    session_context: SessionContext = request.state.session_context
    cloud_client = session_context.cloud_client
    agent_loop = session_context.agent_loop
    sub_id = session_context.sub_id
    user_token = session_context.user_token

    if not body.llm:
        return Response.fail(request, msg="请求选择模型")

    llm: LLMParamRequest = body.llm

    provider_config = await supplier_config_service.get_config(llm.provider,
                                                               user_token=user_token)
    if provider_config is None:
        return Response.fail(request, msg="未配置供应商")
    if not provider_config.api_key:
        return Response.fail(request, msg="未配置api_key")

    llm.api_key = SecretStr(provider_config.api_key)
    if provider_config.base_url and len(provider_config.base_url.strip()):
        llm.url = provider_config.base_url.strip()

    body.tools = GLOBAL_TOOL_REGISTRY.get_all_definitions()
    body.enable_summary = request.app.state.global_config.enable_summary

    try:
        tenant_id = int(session_context.tenant_id) if session_context.tenant_id else 0
        user_id = int(session_context.user_id) if session_context.user_id else 0

        loop_config = SubLoopConfig(
            sub_id=sub_id,
            user_token=user_token,
            headers=session_context.build_headers(),
            pause_on_approval=True,
        )

        model_config = SubLoopModelConfig(
            tenant_id=tenant_id,
            user_id=user_id,
            workspace_id=body.workspace_id,
            provider=llm.provider,
            model=llm.model,
            temperature=llm.temperature,
            url=llm.url,
            api_key=SecretStr(provider_config.api_key),
            thinking_level=llm.thinking_level,
        )

        sub_loop_status: SubLoopState = await agent_loop.submit(config=loop_config,model_config=model_config)
        if sub_loop_status.error:
            raise CloudSSEConnectionError(sub_loop_status.error)
    except CloudSSEConnectionError as exc:
        logger.warning("SSE 订阅失败 session_id={} error={}", session_id, exc)
        return Response.fail(request, msg="SSE连接失败")

    try:

        if body.parent_message_id:
            tool_results = await pending_tool_task_service.list_results(
                session_id,
                parent_message_id=body.parent_message_id,
                user_token=user_token,
            )

            if tool_results:

                tool_execution_results: list[ToolExecutionResult] = []
                tool_messages: list[Message] = []
                for tool_result in tool_results:
                    if tool_result.approval_status == ToolApprovalStatus.PENDING or tool_result.run_status == ToolRunStatus.PENDING:
                        result_content = "Tool not running"

                        await pending_tool_task_service.update_status(session_id=tool_result.session_id,
                                                                tool_id=tool_result.tool_id,
                                                                user_token=user_token,
                                                                result=result_content,
                                                                approval_status=ToolApprovalStatus.APPROVED,
                                                                run_status=ToolRunStatus.FAILED,
                                                                )

                        tool_messages.append(
                            Message(
                                id=tool_result.tool_id,
                                parent_message_id=tool_result.parent_message_id,
                                role=GlobalMessageRole.TOOL,
                                status=GlobalMessageStatus.TOOL_CALLED,
                                content=result_content,
                                tool_call_id=tool_result.tool_id,
                                approval_status=ToolApprovalStatus.APPROVED,
                                run_status=ToolRunStatus.FAILED,
                            )
                        )

                        tool_execution_results.append(ToolExecutionResult(
                            session_id=tool_result.session_id,
                            parent_message_id=tool_result.parent_message_id,
                            tool_id=tool_result.tool_id,
                            tool_name=tool_result.tool_name,
                            approval_status=ToolApprovalStatus.APPROVED,
                            run_status=ToolRunStatus.FAILED,
                            content=result_content,
                        ))

                await agent_loop.on_tool_miss(loop_config=loop_config, model_config=model_config,
                                              tool_results=tool_execution_results)

                body.messages = tool_messages


        result: BaseResponse = await cloud_client.events.retry(
            sub_id, session_id, body=body, headers=session_context.build_headers()
        )
        logger.info("path={} status={}", request.url.path, result.code,
                    request_id=result.request_id,
                    request_date=result.request_date)

    except httpx.HTTPStatusError as e:
        raise CloudHttpError(status=e.response.status_code, message=e.response.text,
                             headers=e.response.headers)

    return result


@router.get("/{session_id}/message/tree")
@inject
async def list_tree(request: Request,
                    session_id: str = Path(min_length=1),
                    page: int = Query(default=1, ge=1),
                    page_size: int = Query(default=20, ge=1, le=100),
                    ):
    session_context: SessionContext = request.state.session_context
    cloud_client = session_context.cloud_client

    try:
        result: BasePageResponse = await cloud_client.messages.list_tree(session_id, page=page,
                                                                         page_size=page_size, headers=session_context.build_headers())
        result = await _attach_pending_tool_tasks(request, result, session_id)
        logger.info("path={} status={}", request.url.path, result.code,
                    request_id=result.request_id,
                    request_date=result.request_date)

    except httpx.HTTPStatusError as e:
        raise CloudHttpError(status=e.response.status_code, message=e.response.text,
                             headers=e.response.headers)

    return result


async def _attach_pending_tool_tasks(request: Request, result: BasePageResponse,
                                     session_id: str) -> BasePageResponse:
    """给 assistant tool_calling 消息附加对应的本地待处理工具任务。"""
    rows: list[RawMessageResponse] = [
        row for row in (result.rows or [])
        if row.role == GlobalMessageRole.ASSISTANT.value
        and row.status == GlobalMessageStatus.TOOL_CALLING.value
        and row.message_id
    ]
    if not rows:
        return result

    session_context: SessionContext = request.state.session_context
    user_token = session_context.user_token

    parent_ids = {str(row.message_id) for row in rows}
    table = schema.GLOBAL_TABLES.pending_tool_tasks_table
    async with request.app.state.container.db.session() as db_session:
        task_rows = (
            await db_session.execute(
                select(table).where(
                    table.c.session_id == session_id,
                    table.c.user_token == user_token,
                    table.c.parent_message_id.in_(parent_ids),
                ).order_by(table.c.id.asc())
            )
        ).mappings().all()

    tasks_by_parent: dict[str, list[PendingToolTaskModel]] = {}
    for row in task_rows:
        data = dict(row)
        data["tool_call_status"] = data.get("run_status")
        try:
            task = PendingToolTaskModel.model_validate(data)
            tasks_by_parent.setdefault(str(row["parent_message_id"]), []).append(task)
        except Exception as e:
            logger.exception(e)
            pass

    for row in rows:
        tool_call_messages: list[RawMessageResponse] = row.tool_call_messages or []
        tool_tasks_by_id: dict[str, RawMessageResponse] = {}

        tool_tasks:list[PendingToolTaskModel] = tasks_by_parent.get(str(row.message_id), [])
        for task in tool_tasks:
            tool_tasks_by_id[task.tool_id] = RawMessageResponse(
                id=0,
                tenant_id=0,
                user_id=0,
                session_id=task.session_id,
                message_id=uuid_str(),
                parent_message_id=task.parent_message_id,
                created=to_millis(task.created_at),
                role=GlobalMessageRole.TOOL,
                status=GlobalMessageStatus.TOOL_CALLED,
                content=task.result_content or "",
                tool_call_id=task.tool_id,
                approval_status=task.approval_status,
                run_status=task.run_status,
                created_at=task.created_at
            )

        # 以 tool_call_messages 为主：已存在覆盖，不存在新增
        merged_by_id: dict[str, RawMessageResponse] = dict(tool_tasks_by_id)
        order: list[str] = list(tool_tasks_by_id.keys())
        unnamed_messages: list[RawMessageResponse] = []

        for msg in tool_call_messages:
            tool_id = getattr(msg, "tool_call_id", None)
            if not tool_id:
                unnamed_messages.append(msg)
                continue
            if tool_id not in merged_by_id:
                order.append(tool_id)
            merged_by_id[tool_id] = msg

        merged_tool_messages: list[RawMessageResponse] = [
            *[merged_by_id[tid] for tid in order],
            *unnamed_messages,
        ]

        row.tool_call_messages = merged_tool_messages

    return result

