"""聊天与消息查询接口。"""

import warnings

warnings.warn(
    "use events_api.py replace",
    category=DeprecationWarning,
    stacklevel=2,
)

import time

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from loong_contracts.agent.models import LoopEvent, Message, ToolDefinition
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.request.message import AddMessageRequest
from loong_contracts.response.base import BasePageResponse
from loong_contracts.response.message import RawMessageResponse
from loong_contracts.utils import Response, uuid_util
from loong_contracts.utils.response import PageResponse

from loong_cloud.agent import AgentLoop, ModelExecutor
from loong_cloud.agent.tools import DEFAULT_LOCAL_TOOLS
from loong_cloud.config.config_model import ModelConfig
from loong_cloud.storage.message_store import MessageStore

router = APIRouter(prefix="/messages", tags=["消息与聊天"])


@router.get("", response_model=BasePageResponse[list[RawMessageResponse]])
@inject
async def list_messages(
        request: Request,
        session_id: str = Query(min_length=1),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        message_store: MessageStore = Depends(Provide["MessageStore"]),
):
    """分页查询指定会话的消息。"""
    result = await message_store.list_messages(
        request.state.tenant_id,
        request.state.identity.id,
        session_id,
        page,
        page_size,
    )
    return PageResponse.ok(request, page=result, msg=result.msg)


@router.post("/chat/{client_id}/complete/{session_id}")
@inject
async def chat_complete(request: Request,
                        client_id: str,
                        session_id: str,
                        body: AddMessageRequest,
                        message_store: MessageStore = Depends(Provide["MessageStore"])
                        ):
    supplier = request.app.state.supplier

    body.session_id = session_id
    body.tenant_id = request.state.tenant_id
    body.user_id = request.state.identity.id

    llm_messages: list[Message] | None = await message_store.add_message(body)

    if llm_messages is None:
        return Response.fail(request, msg="nmessage is not new")

    llm = body.llm
    config = ModelConfig(provider=llm.provider, model=llm.model, temperature=llm.temperature,
                         api_key=llm.api_key)

    param_tools = body.tools
    tools: list[ToolDefinition] = [
        ToolDefinition(
            name=tool.name,
            description=tool.description,
            parameters=tool.parameters,
            location=tool.location,
        )
        for tool in param_tools
    ]

    async with ModelExecutor(supplier=supplier) as executor:
        event: LoopEvent = await AgentLoop(executor, config, tools, DEFAULT_LOCAL_TOOLS,
                                           session_id=session_id, client_id=client_id).run(
            llm_messages)

    return Response.ok(request, event)


@router.post("/chat/{client_id}/sse/{session_id}")
@inject
async def chat_sse(request: Request,
                   client_id: str,
                   session_id: str, body: AddMessageRequest,
                   message_store: MessageStore = Depends(Provide["MessageStore"])):
    supplier = request.app.state.supplier

    body.session_id = session_id
    body.tenant_id = request.state.tenant_id
    body.user_id = request.state.identity.id

    llm_messages: list[Message] | None = await message_store.add_message(body)
    llm = body.llm

    config = ModelConfig(provider=llm.provider, model=llm.model, temperature=llm.temperature,
                         api_key=llm.api_key)

    tools = body.tools

    async def events():

        if llm_messages is None:
            # 以标准的 SSE 事件格式向前端推送错误信息
            error_event: LoopEvent = LoopEvent(error=True,
                                               client_id=client_id,
                                               session_id=session_id,
                                               messages=[
                                                   Message(
                                                       id=uuid_util.uuid_str(),
                                                       status=GlobalMessageStatus.STOP,
                                                       created=int(time.time()),
                                                       role=GlobalMessageRole.ASSISTANT,
                                                       content="not new message"
                                                   )
                                               ])

            yield error_event.to_sse()
            return

        async with ModelExecutor(supplier=supplier) as executor:
            async for frame in AgentLoop(executor, config, tools, DEFAULT_LOCAL_TOOLS,
                                         session_id=session_id, client_id=client_id).run_sse(
                llm_messages):
                print(f"{frame}")
                yield f"{frame}"

    return StreamingResponse(events(), media_type="text/event-stream")
