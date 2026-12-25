"""消息提交入口；认证、自动拒绝及上下文补齐交由应用服务。"""

import httpx
from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Path, Query, Request
from loguru import logger
from pydantic import SecretStr
from sqlalchemy import select
from starlette import status
from starlette.exceptions import HTTPException

from loong_contracts.agent.models import ToolDefinition
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from loong_contracts.response import BaseResponse
from loong_contracts.response.base import BasePageResponse
from loong_contracts.utils import Response
from loong_local.brige import CloudSSEConnectionError
from loong_local.commons.rebuild_header import rebuild_cloud_request_header
from loong_local.core.context import SSEContext
from loong_local.core.exceptions import CloudHttpError
from loong_local import schema
from loong_local.schema.model import PendingToolTaskModel
from loong_local.service.supplier_config_service import SupplierConfigService
from loong_local.tools import GLOBAL_TOOL_REGISTRY

router = APIRouter(prefix="/session", tags=["消息提交接口转发"])


async def _attach_pending_tool_tasks(request: Request, result: BasePageResponse,
                                     session_id: str) -> BasePageResponse:
    """给 assistant tool_calling 消息附加对应的本地待处理工具任务。"""
    rows = [
        row for row in (result.rows or [])
        if row.role == GlobalMessageRole.ASSISTANT.value
        and row.status == GlobalMessageStatus.TOOL_CALLING.value
        and row.message_id
    ]
    if not rows:
        return result

    parent_ids = {str(row.message_id) for row in rows}
    table = schema.GLOBAL_TABLES.pending_tool_tasks_table
    async with request.app.state.container.db.session() as db_session:
        task_rows = (
            await db_session.execute(
                select(table).where(
                    table.c.session_id == session_id,
                    table.c.user_token == request.state.user_token,
                    table.c.parent_message_id.in_(parent_ids),
                ).order_by(table.c.id.asc())
            )
        ).mappings().all()

    tasks_by_parent: dict[str, list[dict]] = {}
    for row in task_rows:
        data = dict(row)
        data["tool_call_status"] = data.get("run_status")
        try:
            task = PendingToolTaskModel.model_validate(data).model_dump(mode="json")
        except Exception:
            task = data
        tasks_by_parent.setdefault(str(row["parent_message_id"]), []).append(task)

    for row in rows:
        row.tool_tasks = tasks_by_parent.get(str(row.message_id), [])
    return result


@router.post("/{session_id}/message")
@inject
async def submit_message(request: Request, session_id: str, body: AddMessageRequest,
                         supplier_config_service: SupplierConfigService = Depends(
                             Provide["SupplierConfigService"])):
    context: SSEContext = request.state.sse_context

    cloud_client = context.cloud_client

    headers = httpx.Headers(request.headers)
    rebuild_cloud_request_header(headers, context.headers())
    cloud_client.http.headers = headers

    user_token = request.state.user_token
    if not user_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required header: x-user-token")

    try:
        await request.app.state.cloud_sse_bridge.ensure_connected(user_token)
    except CloudSSEConnectionError as exc:
        logger.warning("SSE 订阅失败 session_id={} error={}", session_id, exc)
        return Response.fail(request, msg="SSE连接失败")

    if not body.llm:
        return Response.fail(request, msg="请求选择模型")

    # 请求体会被重新序列化（SecretStr 脱敏字段还原、字段补全），长度与原请求不同，
    # 不能透传 content-length，否则云端按旧长度截断请求体，报 "There was an error parsing the body"。
    llm: LLMParamRequest = body.llm

    provider_config = await supplier_config_service.get_config(llm.provider,
                                                               user_token=request.state.user_token)
    if provider_config is None or not provider_config.api_key:
        return Response.fail(request, msg="未配置供应商")

    if not provider_config.api_key:
        return Response.fail(request, msg="未配置api_key")

    llm.api_key = SecretStr(provider_config.api_key)

    if provider_config.base_url and len(provider_config.base_url.strip()):
        llm.url = provider_config.base_url.strip()

    all_tools: list[ToolDefinition] = GLOBAL_TOOL_REGISTRY.get_all_definitions()
    # print(json.dumps([tool.model_dump() for tool in all_tools],ensure_ascii=False,))

    body.tools = all_tools
    body.enable_summary = request.app.state.global_config.enable_summary
    try:
        result: BaseResponse = await cloud_client.events.submit(
            request.state.user_token, session_id, body=body, headers=headers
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
                        supplier_config_service: SupplierConfigService = Depends(
                            Provide["SupplierConfigService"])):
    context: SSEContext = request.state.sse_context

    cloud_client = context.cloud_client

    headers = httpx.Headers(request.headers)
    rebuild_cloud_request_header(headers, context.headers())
    cloud_client.http.headers = headers

    user_token = request.state.user_token
    if not user_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required header: x-user-token")

    try:
        await request.app.state.cloud_sse_bridge.ensure_connected(user_token)
    except CloudSSEConnectionError as exc:
        logger.warning("SSE 订阅失败 session_id={} error={}", session_id, exc)
        return Response.fail(request, msg="SSE连接失败")

    if not body.llm:
        return Response.fail(request, msg="请求选择模型")

    # 请求体会被重新序列化（SecretStr 脱敏字段还原、字段补全），长度与原请求不同，
    # 不能透传 content-length，否则云端按旧长度截断请求体，报 "There was an error parsing the body"。
    llm: LLMParamRequest = body.llm

    provider_config = await supplier_config_service.get_config(llm.provider,
                                                               user_token=request.state.user_token)
    if provider_config is None or not provider_config.api_key:
        return Response.fail(request, msg="未配置供应商")

    if not provider_config.api_key:
        return Response.fail(request, msg="未配置api_key")

    llm.api_key = SecretStr(provider_config.api_key)

    if provider_config.base_url and len(provider_config.base_url.strip()):
        llm.url = provider_config.base_url.strip()

    all_tools: list[ToolDefinition] = GLOBAL_TOOL_REGISTRY.get_all_definitions()

    body.tools = all_tools
    body.enable_summary = request.app.state.global_config.enable_summary
    try:
        result: BaseResponse = await cloud_client.events.retry(
            request.state.user_token, session_id, body=body, headers=headers
        )
        logger.info("path={} status={}", request.url.path, result.code,
                    request_id=result.request_id,
                    request_date=result.request_date)

    except httpx.HTTPStatusError as e:
        raise CloudHttpError(status=e.response.status_code, message=e.response.text,
                             headers=e.response.headers)

    return result


@router.post("/{session_id}/message/tree")
@inject
async def list_tree(request: Request,
                    session_id: str = Path(min_length=1),
                    page: int = Query(default=1, ge=1),
                    page_size: int = Query(default=20, ge=1, le=100),
                    ):
    context: SSEContext = request.state.sse_context

    cloud_client = context.cloud_client

    try:
        result: BasePageResponse = await cloud_client.messages.list_tree(session_id, page=page,
                                                                         page_size=page_size)
        result = await _attach_pending_tool_tasks(request, result, session_id)
        logger.info("path={} status={}", request.url.path, result.code,
                    request_id=result.request_id,
                    request_date=result.request_date)

    except httpx.HTTPStatusError as e:
        raise CloudHttpError(status=e.response.status_code, message=e.response.text,
                             headers=e.response.headers)

    return result
