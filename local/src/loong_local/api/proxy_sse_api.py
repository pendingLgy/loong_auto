"""SSE 订阅出口：仅消费 BridgeManager 的下游队列并转发。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from loong_contracts.agent.models import LoopEvent
from loong_contracts.common.llm_message_constant import GlobalMessageStatus
from loong_contracts.utils import Response
from loong_contracts.utils.datetime_util import utcnow
from loong_local.config.config_global import GlobalConfig
from loong_local.core.context import SessionContext
from loong_local.loop.agent_loop import AgentLoop, SubLoopConfig

router = APIRouter(prefix="/sse", tags=["sse订阅转发"])


@router.get("/subscribe")
async def subscribe(
    request: Request,
):
    session_context: SessionContext = request.state.session_context
    global_config: GlobalConfig = request.app.state.global_config

    user_token =session_context.user_token
    sub_id =session_context.sub_id

    client_id = session_context.client_id

    agent_loop: AgentLoop = session_context.agent_loop

    await agent_loop.start_sub(config=SubLoopConfig(
        sub_id=sub_id,
        user_token=user_token,
        headers=session_context.build_headers(),
        pause_on_approval=True,
        max_turn_count=global_config.max_turn_count
    ))

    downstream = agent_loop.bridge.subscribe_downstream(sub_id)

    async def generate_proxy_stream():
        try:
            yield LoopEvent(
                client_id=client_id,
                time=utcnow().isoformat(),
                last_message_event=GlobalMessageStatus.CONNECTED,
            ).to_sse()

            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(downstream.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue

                if event is None:
                    continue

                yield event.to_sse()
        finally:
            await agent_loop.stop_sub(sub_id)

    return StreamingResponse(
        generate_proxy_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Local-Request-ID": session_context.local_request_id,
        },
    )


@router.post("/{session_id}/stop")
async def stop(
    request: Request,
    session_id:str
):
    session_context: SessionContext = request.state.session_context
    sub_id =session_context.sub_id
    agent_loop: AgentLoop = session_context.agent_loop

    result = await agent_loop.stop_sub_event(sub_id,session_id)
    if result is None:
        return Response.fail(request,msg="Request fail")

    return result
