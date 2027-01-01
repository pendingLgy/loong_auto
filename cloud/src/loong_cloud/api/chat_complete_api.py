"""非流式聊天补全接口。"""
from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Request

from core.context import RequestContext
from loong_cloud.agent import AgentLoop, ModelExecutor
from loong_cloud.agent.tools import DEFAULT_LOCAL_TOOLS
from loong_cloud.config.config_model import ModelConfig
from loong_cloud.prompt.sys_prompt import file_markdown_prompt
from loong_cloud.storage.message_store import MessageStore
from loong_contracts.agent.models import LoopEvent, Message, ModelRequest
from loong_contracts.common.llm_message_constant import GlobalMessageRole
from loong_contracts.request.message import AddMessageRequest
from loong_contracts.utils import Response, uuid_util

router = APIRouter(prefix="/complete", tags=["消息与聊天"])


@router.post("/chat/{client_id}/complete/{session_id}")
@inject
async def chat_complete(
    request: Request,
    client_id: str,
    session_id: str,
    body: AddMessageRequest,
    message_store: MessageStore = Depends(Provide["MessageStore"]),
):
    """保存本轮消息并同步执行一轮模型对话。"""
    supplier = request.app.state.supplier
    if not body.llm:
        return Response.fail(request, msg="请求模型供应商未配置")

    request_context: RequestContext = request.state.request_context

    body.session_id = session_id
    body.tenant_id = request_context.tenant_id
    body.user_id = request_context.user_id

    llm_messages: list[Message] | None = await message_store.add_message(body)
    if llm_messages is None:
        return Response.fail(request, code=409, msg="not new message")

    llm = body.llm
    config = ModelConfig(
        provider=llm.provider,
        model=llm.model,
        temperature=llm.temperature,
        url=llm.url,
        api_key=llm.api_key,
    )
    tools = list(body.tools or [])

    llm_messages.insert(
        0,
        Message(
            id=f"cloud_sys_{uuid_util.uuid_str()}",
            role=GlobalMessageRole.SYSTEM,
            content=file_markdown_prompt(),
        ),
    )
    model_request = ModelRequest(
        client_id=client_id,
        session_id=session_id,
        parent_message_id=body.parent_message_id,
        messages=llm_messages,
        tools=tools,
        enable_summary=body.enable_summary,
        thinking_level=llm.thinking_level,
    )

    async with ModelExecutor(supplier=supplier) as executor:
        loop = AgentLoop(
            executor=executor,
            config=config,
            local_executor=DEFAULT_LOCAL_TOOLS,
            request=model_request,
        )
        event: LoopEvent = await loop.run(llm_messages)

    return Response.ok(request, event)
