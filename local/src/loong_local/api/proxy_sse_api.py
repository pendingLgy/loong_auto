"""SSE 订阅出口：仅消费 BridgeManager 的下游队列并转发。"""

from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from loguru import logger

from loong_contracts.agent.models import LoopEvent
from loong_contracts.common.llm_message_constant import GlobalMessageStatus
from loong_contracts.utils.datetime_util import utcnow
from loong_local.core.context import SessionContext
from loong_local.loop.agent_loop import AgentLoop, SubLoopConfig
from loong_local.loop.brige.cloud_sse_bridge import SSE_HEARTBEAT_INTERVAL_SECONDS

router = APIRouter(prefix="/sse", tags=["sse订阅转发"])


@router.get("/subscribe")
async def subscribe(
    request: Request,
):
    session_context: SessionContext = request.state.session_context
    user_token = request.state.user_token
    if not user_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required header: x-user-token",
        )

    client_id = session_context.client_id

    agent_loop: AgentLoop = session_context.agent_loop

    await agent_loop.start_sub(SubLoopConfig(
        sub_id=user_token,
        user_token=user_token,
        headers=session_context.build_headers(),
        pause_on_approval=True
    ))

    downstream = agent_loop.bridge.subscribe_downstream(user_token)

    async def generate_proxy_stream():
        try:
            yield LoopEvent(
                client_id=client_id,
                time=utcnow().isoformat(),
                last_message_event=GlobalMessageStatus.CONNECTED,
            ).to_sse()
            last_sent_at = time.monotonic()

            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(downstream.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    if time.monotonic() - last_sent_at >= SSE_HEARTBEAT_INTERVAL_SECONDS:
                        yield LoopEvent(
                            client_id=client_id,
                            time=utcnow().isoformat(),
                            last_message_event=GlobalMessageStatus.HEARTBEAT,
                        ).to_sse()
                        last_sent_at = time.monotonic()
                    continue

                if event is None:
                    break

                yield event.to_sse()
                last_sent_at = time.monotonic()
        finally:
            await agent_loop.stop_sub(user_token)
            logger.info("{} close sse sub_id={}", client_id, user_token)

    return StreamingResponse(
        generate_proxy_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Local-Request-ID": session_context.local_request_id,
        },
    )
