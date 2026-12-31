"""SSE 订阅出口：仅消费 BridgeManager 的下游队列并转发。"""

from __future__ import annotations

import asyncio
from contextlib import suppress

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from loguru import logger

from loong_contracts.agent.models import LoopEvent
from loong_contracts.common.llm_message_constant import GlobalMessageStatus
from loong_contracts.utils import Response
from loong_contracts.utils.datetime_util import utcnow
from loong_local.api.base import build_subLoopConfig
from loong_local.config.config_global import GlobalConfig
from loong_local.core.context import SessionContext
from loong_local.loop.agent_loop import AgentLoop, SubLoopConfig
from loong_local.loop.sub_loop_worker import SubLoopWorker

router = APIRouter(prefix="/sse", tags=["sse订阅转发"])


@router.get("/subscribe")
async def subscribe(
    request: Request,
):
    session_context: SessionContext = request.state.session_context
    global_config: GlobalConfig = request.app.state.global_config

    sub_id = session_context.sub_id
    client_id = session_context.client_id
    agent_loop: AgentLoop = session_context.agent_loop

    loop_config = build_subLoopConfig(session_context, global_config.max_turn_count)
    worker:SubLoopWorker = await agent_loop.bind_worker(config=loop_config)

    async def _unbind_after_delay() -> None:
        await asyncio.sleep(10)
        current = agent_loop._workers.get(sub_id)
        if current is worker and not worker.state.connected:
            await agent_loop.unbind_worker(sub_id)
            with suppress(Exception):
                await worker.stop()

    async def generate_proxy_stream():
        try:
            yield LoopEvent(
                client_id=client_id,
                sub_id=sub_id,
                time=utcnow().isoformat(),
                last_message_event=GlobalMessageStatus.CONNECTED,
            ).to_sse()

            while True:
                if await request.is_disconnected():
                    worker.mark_disconnected("client disconnected")
                    logger.info(
                        "client disconnected client_id={} sub_id={}",
                        client_id,
                        sub_id,
                    )
                    break

                try:
                    event = await worker.pull_event()
                except asyncio.TimeoutError:
                    continue

                if event is None:
                    continue

                yield event.to_sse()

        except Exception as exc:
            worker.mark_disconnected(str(exc) or "proxy stream error")
            logger.exception(
                "proxy stream error client_id={} sub_id={}",
                client_id,
                sub_id,
            )
        finally:
            logger.info("client close client_id={} sub_id={}", client_id, sub_id)
            worker.mark_disconnected("stream closed")
            asyncio.create_task(_unbind_after_delay())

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
