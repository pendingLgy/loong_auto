from httpx import Headers

from loong_contracts.request.message import LLMParamRequest
from loong_local.core.context import SessionContext
from loong_local.loop.sub_loop_worker import SubLoopConfig, SubLoopSessionConfig
from loong_local.tools import GLOBAL_TOOL_REGISTRY


def user_info_check(tenantId: str | None, userId: str | None):
    if tenantId is None:
        raise TypeError("tenantId is required")
    if userId is None:
        raise TypeError("userId is required")

def build_subLoopConfig(session_context: SessionContext,
                        max_turn_count: int) -> SubLoopConfig:
    return SubLoopConfig(
        sub_id=session_context.sub_id,
        user_token=session_context.user_token,
        headers=session_context.build_headers(),
        max_turn_count=max_turn_count
    )


def build_subLoopSessionConfig(session_id: str,
                               workspace_id: int,
                               session_context: SessionContext,
                               llm: LLMParamRequest,
                               parent_message_id: str | None = None,
                               enable_summary: bool = True,
                               ) -> SubLoopSessionConfig:
    tenant_id = int(session_context.tenant_id)
    user_id = int(session_context.user_id)

    return SubLoopSessionConfig(
        tenant_id=tenant_id,
        user_id=user_id,
        session_id=session_id,
        workspace_id=workspace_id,
        parent_message_id=parent_message_id,
        provider=llm.provider,
        model=llm.model,
        temperature=llm.temperature,
        url=llm.url,
        api_key=llm.api_key,
        thinking_level=llm.thinking_level,
        enable_summary=enable_summary,
        tools=GLOBAL_TOOL_REGISTRY.get_all_definitions(),
    )
