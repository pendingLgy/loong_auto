import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field

import anyio
from loguru import logger
from starlette.requests import Request
from starlette.responses import StreamingResponse
from starlette.types import Message as ASGIMessage
from starlette.types import Receive, Scope, Send

from loong_cloud.core.logging import log_exception
from loong_contracts.agent.models import LoopEvent
from loong_contracts.common.llm_message_constant import GlobalMessageStatus

HEARTBEAT_INTERVAL_SECONDS = 5
HEARTBEAT_SEND_TIMEOUT_SECONDS = 5
HEARTBEAT_MAX_FAILURES = 5
HEARTBEAT_BACKOFF_SECONDS = 1
DEFAULT_SESSION_QUEUE_MAXSIZE = 128

SAVE_TRIGGER_EVENTS: frozenset[str] = frozenset(
    {
        GlobalMessageStatus.STOP.value,
        GlobalMessageStatus.TOOL_CALLING.value,
        GlobalMessageStatus.THINKING_END.value,
        GlobalMessageStatus.ERROR.value,
    }
)


def _parse_sse_event_and_data(frame: str) -> tuple[str | None, str | None]:
    """安全解析单帧 SSE 中的 event 与 data 字段，兼容心跳注释或空帧。"""
    event_name: str | None = None
    data_lines: list[str] = []

    for line in frame.splitlines():
        if not line or line.startswith(":"):
            continue
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip(" "))

    data_str = "\n".join(data_lines) if data_lines else None
    return event_name, data_str


class HeartbeatStreamingResponse(StreamingResponse):
    """在实际 ASGI 发送阶段检查心跳失败，并确保连接资源释放。"""

    def __init__(
        self,
        *args,
        client_id: str,
        on_save_event: Callable[[LoopEvent], Awaitable[None]],
        on_close: Callable[[], Awaitable[None]],
        disconnect_drain_timeout: float | None = 10.0,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.on_close = on_close
        self.client_id = client_id
        self.on_save_event = on_save_event
        self.disconnect_drain_timeout = disconnect_drain_timeout

    async def _save_if_needed(self, loop_event: LoopEvent) -> None:
        """按需解析关键生命周期事件并同步串行落盘，尽量避免无关帧解码与重复反序列化。"""
        if loop_event.last_message_event not in SAVE_TRIGGER_EVENTS:
            return
        try:
            await self.on_save_event(loop_event)
        except Exception as e:
            log_exception(
                e,
                f"SSE on_stop 保存失败，client_id={self.client_id}, event={loop_event.model_dump_json(ensure_ascii=False)}",
            )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        disconnected = asyncio.Event()
        terminal_reached = asyncio.Event()

        async def watch_disconnect() -> None:
            while True:
                try:
                    message = await receive()
                except Exception:
                    disconnected.set()
                    logger.info("SSE receive 结束，转为后台继续消费直至终态，client_id={}", self.client_id)
                    return
                if message["type"] == "http.disconnect":
                    disconnected.set()
                    logger.info(
                        "SSE 客户端已断开，保留流继续消费直至 DONE/ERROR，client_id={}",
                        self.client_id,
                    )
                    return

        async def wait_terminal_after_disconnect() -> None:
            await disconnected.wait()
            await terminal_reached.wait()
            logger.info("SSE 客户端已断连且收到终态事件，准备释放连接，client_id={}", self.client_id)

        async def send_with_retry(message: ASGIMessage) -> None:
            msg_type = message["type"]
            if msg_type != "http.response.body" or not message.get("more_body", False):
                if not disconnected.is_set():
                    with suppress(OSError, ConnectionError):
                        await send(message)
                return

            raw_body = message.get("body", b"")
            frame = raw_body.decode(self.charset, errors="replace")
            _, data_str = _parse_sse_event_and_data(frame)
            if not data_str:
                if not disconnected.is_set():
                    with suppress(OSError, ConnectionError):
                        await send(message)
                return

            loop_event = LoopEvent.model_validate_json(data_str)

            # 1. 无论是否断连，都先走落盘 / token 统计
            await self._save_if_needed(loop_event)

            # 2. 标记终态，供断连后的释放等待器唤醒
            if loop_event.last_message_event in [ GlobalMessageStatus.DONE.value,GlobalMessageStatus.ERROR.value]:
                terminal_reached.set()

            # 3. 客户端已断连：不再向 ASGI 写回
            if disconnected.is_set():
                return

            if loop_event.messages:
                if loop_event.last_message_event == GlobalMessageStatus.ALL_MESSAGES:
                    for loop_event_msg in loop_event.messages:
                        loop_event_msg.raw = None
                else:
                    last_message = loop_event.messages[-1]
                    last_message.raw = None

            sse_payload = loop_event.to_sse()
            body_bytes = (
                sse_payload
                if isinstance(sse_payload, (bytes, bytearray))
                else str(sse_payload).encode(self.charset)
            )

            for attempt in range(1, HEARTBEAT_MAX_FAILURES + 1):
                if disconnected.is_set():
                    return
                try:
                    await asyncio.wait_for(
                        send({**message, "body": body_bytes}),
                        timeout=HEARTBEAT_SEND_TIMEOUT_SECONDS,
                    )
                    return
                except (OSError, asyncio.TimeoutError):
                    if disconnected.is_set():
                        return
                    logger.opt(exception=True).warning(
                        "SSE 消息发送失败，client_id={}，第 {}/{} 次",
                        self.client_id,
                        attempt,
                        HEARTBEAT_MAX_FAILURES,
                    )
                    if attempt == HEARTBEAT_MAX_FAILURES:
                        disconnected.set()
                        logger.warning(
                            "SSE 连续发送失败，转为静默消费直至 DONE/ERROR，client_id={}",
                            self.client_id,
                        )
                        return
                    delay = HEARTBEAT_BACKOFF_SECONDS * (2 ** (attempt - 1))
                    await asyncio.sleep(delay)

        watcher = asyncio.create_task(watch_disconnect(), name=f"sse-watch:{self.client_id}")
        stream_task = asyncio.create_task(
            self.stream_response(send_with_retry),
            name=f"sse-stream:{self.client_id}",
        )
        disconnect_release_task = asyncio.create_task(
            wait_terminal_after_disconnect(),
            name=f"sse-disconnect-release:{self.client_id}",
        )

        try:
            wait_set = {stream_task, disconnect_release_task}
            done, _ = await asyncio.wait(
                wait_set,
                return_when=asyncio.FIRST_COMPLETED,
                timeout=self.disconnect_drain_timeout if disconnected.is_set() else None,
            )
            if not done and disconnected.is_set():
                logger.warning(
                    "SSE 断连后等待终态超时，强制释放连接，client_id={}",
                    self.client_id,
                )
            for completed_task in done:
                if completed_task is stream_task:
                    await completed_task
        except Exception as e:
            log_exception(e, f"SSE 流消费异常结束，client_id={self.client_id}")
        finally:
            with anyio.CancelScope(shield=True):
                for t in (watcher, disconnect_release_task, stream_task):
                    if not t.done():
                        t.cancel()
                await asyncio.gather(
                    watcher,
                    disconnect_release_task,
                    stream_task,
                    return_exceptions=True,
                )
                try:
                    await self.on_close()
                finally:
                    await self.body_iterator.aclose()

        if self.background is not None:
            await self.background()
