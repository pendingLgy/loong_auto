"""供应商配置与模型启用配置接口。"""
import httpx
from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Query, Request
from loguru import logger
from loong_contracts.response import BaseResponse
from loong_contracts.response.supplier import SupplierProviderResponse
from loong_contracts.utils import Response

from loong_local.commons.rebuild_header import rebuild_cloud_request_header
from loong_local.core.context import SessionContext
from loong_local.core.exceptions import CloudHttpError
from loong_local.schema.model import (
    SupplierConfigModel,
    SupplierConfigResponse,
    SupplierModelItemResponse,
    SupplierModelOptionModel,
    SupplierModelOptionResponse,
    SupplierProviderModelsResponse,
)
from loong_local.schema.request import (
    SupplierConfigApiKeyRequest,
    SupplierConfigDeleteRequest,
    SupplierConfigRenameRequest,
    SupplierConfigSaveRequest,
    SupplierModelOptionDeleteRequest,
    SupplierModelOptionSaveRequest,
)
from loong_local.service.supplier_config_service import SupplierConfigService

router = APIRouter(prefix="/supplier-configs", tags=["供应商配置"])


@router.get("", response_model=BaseResponse[list[SupplierConfigResponse]])
@inject
async def list_supplier_configs(
        request: Request,
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):
    """未配置的供应商列表。"""
    items, error = await _supplier_config_items(request, store)
    if items is None:
        return Response.fail(request, msg=error)
    return Response.ok(request, [item for item in items if not item.config_flag])


@router.get("/configured", response_model=BaseResponse[list[SupplierConfigResponse]])
@inject
async def list_configured_supplier_configs(
        request: Request,
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):
    """已配置的供应商列表。"""
    items, error = await _supplier_config_items(request, store)
    if items is None:
        return Response.fail(request, msg=error)
    return Response.ok(request, [item for item in items if item.config_flag])


@router.put("", response_model=BaseResponse[SupplierConfigResponse])
@inject
async def save_supplier_config(
        request: Request,
        body: SupplierConfigSaveRequest,
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):

    session_context: SessionContext = request.state.session_context
    user_token = session_context.user_token

    item = await store.save_config(
        body.provider, body.api_key, body.base_url,
        user_token=user_token)
    return Response.ok(request, _to_config_response(item.provider, False, "", item.base_url or "", item))


@router.put("/api-key", response_model=BaseResponse[SupplierConfigResponse])
@inject
async def update_supplier_api_key(
        request: Request,
        body: SupplierConfigApiKeyRequest,
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):

    session_context: SessionContext = request.state.session_context
    user_token = session_context.user_token

    item = await store.update_api_key(
        body.provider, body.api_key, user_token=user_token)
    if item is None:
        return Response.fail(request, code=404, msg=f"供应商配置不存在：{body.provider}")
    return Response.ok(request, _to_config_response(item.provider, False, "", item.base_url or "", item))


@router.put("/alias", response_model=BaseResponse[SupplierConfigResponse])
@inject
async def rename_supplier(
        request: Request,
        body: SupplierConfigRenameRequest,
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):
    session_context: SessionContext = request.state.session_context
    user_token = session_context.user_token

    item = await store.rename_config(
        body.provider, body.alias, user_token=user_token)
    if item is None:
        return Response.fail(request, code=404, msg=f"供应商配置不存在：{body.provider}")
    return Response.ok(request, _to_config_response(item.provider, False, "", item.base_url or "", item))


@router.delete("", response_model=BaseResponse[bool])
@inject
async def delete_supplier_config(
        request: Request,
        body: SupplierConfigDeleteRequest,
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):
    session_context: SessionContext = request.state.session_context
    user_token = session_context.user_token

    deleted = await store.delete_config(body.provider, user_token=user_token)
    if not deleted:
        return Response.fail(request, code=404, msg=f"供应商配置不存在：{body.provider}")
    return Response.ok(request, True)


@router.get("/models", response_model=BaseResponse[list[SupplierProviderModelsResponse]])
@inject
async def list_configured_supplier_models(
        request: Request,
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):
    """已配置供应商及其模型列表。"""
    session_context: SessionContext = request.state.session_context
    cloud_client = session_context.cloud_client
    try:
        result: BaseResponse = await cloud_client.supplier.get(headers=session_context.build_headers())
        logger.info("path={} status={}", request.url.path, result.code,
                    request_id=result.request_id,
                    request_date=result.request_date)
        if result.code != 200:
            return Response.fail(request, msg="获取供应商失败")
        if result.data is None or result.data.providers is None:
            return Response.fail(request, msg="暂无供应商提供")
    except httpx.HTTPStatusError as e:
        raise CloudHttpError(status=e.response.status_code, message=e.response.text,
                             headers=e.response.headers)

    user_token = session_context.user_token

    configs = await store.list_configs(user_token=user_token)
    configured = {item.provider: item for item in configs if item.api_key}
    options = await store.list_options(user_token=user_token)
    option_map = {(item.provider, item.model): item.enabled for item in options}

    response: list[SupplierProviderModelsResponse] = []
    for provider, info in result.data.providers.items():
        config = configured.get(provider)
        if config is None:
            continue
        models = [
            SupplierModelItemResponse(
                model=model_name,
                enabled=option_map.get((provider, model_name), model.enable),
                reasoning_effort=model.reasoning_effort,
            )
            for model_name, model in info.models.items()
        ]
        if not models:
            continue
        response.append(SupplierProviderModelsResponse(
            provider=provider,
            alias=config.alias,
            base_url=config.base_url or info.base_url,
            models=models,
        ))

    return Response.ok(request, response)


@router.get("/options", response_model=BaseResponse[list[SupplierModelOptionResponse]])
@inject
async def list_model_options(
        request: Request,
        provider: str | None = Query(default=None),
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):
    session_context: SessionContext = request.state.session_context
    user_token = session_context.user_token
    return Response.ok(request, [_to_option_response(item) for item in await store.list_options(provider, user_token=user_token)])


@router.put("/options", response_model=BaseResponse[SupplierModelOptionResponse])
@inject
async def save_model_option(
        request: Request,
        body: SupplierModelOptionSaveRequest,
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):
    session_context: SessionContext = request.state.session_context
    user_token = session_context.user_token

    item = await store.set_option(
        body.provider, body.model, body.enabled,
        user_token=user_token)
    return Response.ok(request, _to_option_response(item))


@router.delete("/options", response_model=BaseResponse[bool])
@inject
async def delete_model_option(
        request: Request,
        body: SupplierModelOptionDeleteRequest,
        store: SupplierConfigService = Depends(Provide["SupplierConfigService"]),
):
    session_context: SessionContext = request.state.session_context
    user_token = session_context.user_token

    deleted = await store.delete_option(
        body.provider, body.model, user_token=user_token)
    if not deleted:
        return Response.fail(request, code=404, msg=f"模型配置不存在：{body.provider}/{body.model}")
    return Response.ok(request, True)


def _to_config_response(provider: str, popular: bool, description: str, cloud_base_url: str,
                        config: SupplierConfigModel | None) -> SupplierConfigResponse:
    return SupplierConfigResponse(
        id=config.id if config is not None and config.id is not None else 0,
        provider=provider,
        alias=config.alias if config is not None else None,
        base_url=config.base_url if config is not None and config.base_url else cloud_base_url,
        popular=popular,
        description=description,
        config_flag=config is not None,
        created_at=config.created_at if config is not None else None,
        updated_at=config.updated_at if config is not None else None,
    )


def _to_option_response(option: SupplierModelOptionModel) -> SupplierModelOptionResponse:
    return SupplierModelOptionResponse(
        id=option.id or 0,
        provider=option.provider,
        model=option.model,
        enabled=option.enabled,
        created_at=option.created_at,
        updated_at=option.updated_at,
    )


async def _supplier_config_items(
        request: Request,
        store: SupplierConfigService,
) -> tuple[list[SupplierConfigResponse] | None, str | None]:
    session_context: SessionContext = request.state.session_context
    cloud_client = session_context.cloud_client
    user_token = session_context.user_token
    try:
        result: BaseResponse = await cloud_client.supplier.get(headers=session_context.build_headers())
        logger.info("path={} status={}", request.url.path, result.code,
                    request_id=result.request_id,
                    request_date=result.request_date)
        if result.code != 200:
            return None, "获取供应商失败"
        if result.data is None or result.data.providers is None:
            return None, "暂无供应商提供"
    except httpx.HTTPStatusError as e:
        raise CloudHttpError(status=e.response.status_code, message=e.response.text,
                             headers=e.response.headers)

    cloud_supplier_dict: dict[str, SupplierProviderResponse] = result.data.providers
    configs = await store.list_configs(user_token=user_token)
    config_by_provider = {item.provider: item for item in configs}

    return [
        _to_config_response(
            provider,
            info.popular,
            info.description,
            info.base_url,
            config_by_provider.get(provider),
        )
        for provider, info in cloud_supplier_dict.items()
    ], None
