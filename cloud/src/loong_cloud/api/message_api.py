"""聊天与消息查询接口。"""

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Query, Request
from fastapi.params import Path

from core.context import RequestContext
from loong_contracts.response.base import BasePageResponse
from loong_contracts.response.message import RawMessageResponse
from loong_contracts.utils.response import PageResponse

from loong_cloud.storage.message_store import MessageStore

router = APIRouter(prefix="/messages", tags=["消息与聊天"])


@router.get("{session_id}", response_model=BasePageResponse[list[RawMessageResponse]])
@inject
async def list_messages(
    request: Request,
    session_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    message_store: MessageStore = Depends(Provide["MessageStore"]),
):
    """分页查询指定会话的消息。"""

    request_context: RequestContext = request.state.request_context

    result = await message_store.list_messages(
        request_context.tenant_id,
        request_context.user_id,
        session_id,
        page,
        page_size,
    )
    return PageResponse.ok(request, page=result, msg=result.msg)


@router.get("/{session_id}/tree", response_model=BasePageResponse[list[RawMessageResponse]])
@inject
async def list_tree_messages(
    request: Request,
    session_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    message_store: MessageStore = Depends(Provide["MessageStore"]),
):
    """分页查询消息，并返回按父消息组装后的结果。"""

    request_context: RequestContext = request.state.request_context

    result = await message_store.list_tree_message(
        request_context.tenant_id,
        request_context.user_id,
        session_id,
        page,
        page_size,
    )
    return PageResponse.ok(request, page=result, msg=result.msg)
