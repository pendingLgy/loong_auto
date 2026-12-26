"""Cloud SSE 连接桥接：单 client_id 上游连接 + 多 sub_id 上下游 SSE 订阅管理。"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Iterable

import httpx
from httpx import Headers
from loguru import logger

from loong_contracts.agent.models import LoopEvent, Message
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils.datetime_util import utcnow
from loong_contracts.utils.uuid_util import uuid_str
from loong_local.loop.brige.sse_event import SSESubscription

SSE_CLOSE_DELAY_SECONDS = 10.0
SSE_HEARTBEAT_INTERVAL_SECONDS = 5.0
SSE_RECONNECT_MAX_ATTEMPTS = 3

_TERMINAL_OR_CLOSE_EVENTS = frozenset({
    GlobalMessageStatus.STOP,
    GlobalMessageStatus.ERROR,
    GlobalMessageStatus.TOOL_CALLING,
    GlobalMessageStatus.ALL_MESSAGES,
    GlobalMessageStatus.HEARTBEAT,
})


class CloudSSEConnectionError(RuntimeError):
    """Cloud SSE 订阅尚未建立或建立失败。"""


class CloudSSEBridge:
    """维护一条 Cloud SSE 连接，按 sub_id 管理上游 Loop 订阅与下游客户端扇出订阅。"""

    def __init__(
        self,
        cloud_client,
        client_id: str,
        *,
        reconnect_delay: float = 1.0,
        max_reconnect_delay: float = 10.0,
        close_delay: float = SSE_CLOSE_DELAY_SECONDS,
        heartbeat_interval: float = SSE_HEARTBEAT_INTERVAL_SECONDS,
        max_reconnect_attempts: int = SSE_RECONNECT_MAX_ATTEMPTS,
    ) -> None:
        self.cloud_client = cloud_client
        self.client_id = client_id
        self.reconnect_delay = reconnect_delay
        self.max_reconnect_delay = max_reconnect_delay
        self.close_delay = close_delay
        self.heartbeat_interval = heartbeat_interval
        self.max_reconnect_attempts = max_reconnect_attempts

        self._task: asyncio.Task | None = None
        self._heartbeat_task: asyncio.Task | None = None
        self._close_task: asyncio.Task | None = None
        self._response: httpx.Response | None = None
        self._running = False
        self._cloud_closed = False
        self._connected = False
        self._connection_error: Exception | None = None
        self._connected_event = asyncio.Event()

        self._subscriptions: dict[str, SSESubscription] = {}
        self._downstream_subs: dict[str, set[SSESubscription]] = {}

    @property
    def running(self) -> bool:
        return self._running and self._task is not None and not self._task.done()

    @property
    def connected(self) -> bool:
        return self.running and self._connected and not self._cloud_closed

    @property
    def response_headers(self) -> httpx.Headers:
        return self._response.headers if self._response is not None else httpx.Headers()

    def response_headers_for(self) -> httpx.Headers:
        return self.response_headers

    # --- 上游订阅（Loop 侧） ---

    def subscribe(self, sub_id: str) -> SSESubscription:
        if not sub_id:
            raise ValueError("sub_id must not be empty")
        sub = self._subscriptions.get(sub_id)
        if sub is None or sub.closed:
            sub = SSESubscription(sub_id)
            self._subscriptions[sub_id] = sub
        return sub

    async def unsubscribe(self, sub_id: str) -> None:
        sub = self._subscriptions.pop(sub_id, None)
        if sub is not None:
            await sub.close()

    # --- 下游订阅（客户端 SSE 侧） ---

    def subscribe_downstream(self, sub_id: str) -> SSESubscription:
        if not sub_id:
            raise ValueError("sub_id must not be empty")
        sub = SSESubscription(f"{sub_id}:downstream")
        self._downstream_subs.setdefault(sub_id, set()).add(sub)
        return sub

    async def unsubscribe_downstream(self, sub_id: str, sub: SSESubscription) -> None:
        subs = self._downstream_subs.get(sub_id)
        if subs is not None:
            subs.discard(sub)
            if not subs:
                self._downstream_subs.pop(sub_id, None)
        with suppress(Exception):
            await sub.close()

    def publish_downstream(self, sub_id: str, event: LoopEvent) -> None:
        """推送普通 SSE 事件或工具状态事件到指定 sub_id 的所有下游客户端。"""
        targets = list(self._downstream_subs.get(sub_id, ()))
        for sub in targets:
            if not sub.closed:
                sub.enqueue(event)

    def publish_tool_msg(self, loop_event: LoopEvent, sub_id: str) -> None:
        self.publish_downstream(sub_id, loop_event)

    async def close_sub_all(self, sub_id: str) -> None:
        """关闭指定 sub_id 的上游订阅与全部下游订阅。"""
        await self.unsubscribe(sub_id)
        subs = list(self._downstream_subs.pop(sub_id, ()))
        if subs:
            await asyncio.gather(*(s.close() for s in subs), return_exceptions=True)

    # --- 连接生命周期 ---

    async def start(self, headers: Headers) -> None:
        if self.running:
            if not self._cloud_closed:
                return
            await self.stop(close_subscriptions=False)

        self._cloud_closed = False
        self._connected = False
        self._connection_error = None
        self._connected_event.clear()
        self._running = True
        self._task = asyncio.create_task(
            self._run(headers),
            name=f"cloud-sse-bridge:{self.client_id}",
        )

    async def ensure_connected(self, sub_id: str, headers: Headers, timeout: float = 5.0) -> None:
        if self._subscriptions.get(sub_id) is None:
            self.subscribe(sub_id)

        if self.connected:
            return
        if self.running and self._cloud_closed:
            await self.stop(close_subscriptions=False)
        if not self.running:
            await self.start(headers)

        try:
            await asyncio.wait_for(self._connected_event.wait(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise CloudSSEConnectionError("Cloud SSE 订阅超时") from exc

        if not self.connected:
            raise CloudSSEConnectionError("Cloud SSE 订阅失败") from self._connection_error

    async def stop(self, *, close_subscriptions: bool = True) -> None:
        self._running = False
        await self._cancel_task(self._close_task)
        self._close_task = None
        await self._cancel_task(self._heartbeat_task)
        self._heartbeat_task = None
        await self._cancel_task(self._task)
        self._task = None

        if close_subscriptions:
            up_subs = list(self._subscriptions.values())
            self._subscriptions.clear()
            down_subs = [s for group in self._downstream_subs.values() for s in group]
            self._downstream_subs.clear()
            await asyncio.gather(
                *(sub.close() for sub in (*up_subs, *down_subs)),
                return_exceptions=True,
            )

    @staticmethod
    async def _cancel_task(task: asyncio.Task | None) -> None:
        if task is None:
            return
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    def _broadcast_upstream(self, event: LoopEvent, target_sub_ids: Iterable[str] | None = None) -> None:
        items = list(self._subscriptions.items())
        if target_sub_ids is None:
            for _, sub in items:
                sub.enqueue(event)
            return
        targets = set(target_sub_ids)
        for key, sub in items:
            if key in targets:
                sub.enqueue(event)

    def _broadcast_downstream(self, event: LoopEvent) -> None:
        for subs in list(self._downstream_subs.values()):
            for sub in list(subs):
                if not sub.closed:
                    sub.enqueue(event)

    async def _run(self, headers: Headers) -> None:
        delay = self.reconnect_delay
        attempts = 0

        try:
            while self._running and not self._cloud_closed:
                self._connected = False
                self._connection_error = None
                self._connected_event.clear()

                try:
                    response = await self.cloud_client.events.subscribe(headers=headers)
                    self._response = response
                    response.raise_for_status()

                    self._connected = True
                    self._connected_event.set()
                    attempts = 0
                    delay = self.reconnect_delay

                    async for event in self._iter_events(response):
                        if not self._running or self._cloud_closed:
                            break
                        self._handle_event(event, response)

                    if self._running and not self._cloud_closed:
                        logger.warning("cloud sse 连接已结束，准备重连 client_id={}", self.client_id)

                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if not self._running or self._cloud_closed:
                        break
                    attempts += 1
                    self._connection_error = exc
                    if attempts > self.max_reconnect_attempts:
                        logger.error(
                            "cloud sse 重连 {} 次失败，推送 error 事件 client_id={} error={}",
                            self.max_reconnect_attempts,
                            self.client_id,
                            exc,
                        )
                        self._publish_error_event(exc)
                        self._running = False
                        self._connected_event.set()
                        break
                    logger.warning(
                        "cloud sse 连接异常，第 {} 次重连 client_id={} error={}",
                        attempts,
                        self.client_id,
                        exc,
                    )
                finally:
                    self._connected = False
                    if self._close_task is not None and not self._cloud_closed:
                        await self._cancel_task(self._close_task)
                        self._close_task = None
                    response = self._response
                    self._response = None
                    if response is not None:
                        with suppress(Exception):
                            await response.aclose()

                if not self._running or self._cloud_closed:
                    break
                await asyncio.sleep(delay)
                delay = min(delay * 2, self.max_reconnect_delay)

            if self._running and self._cloud_closed and self._heartbeat_task is None:
                self._heartbeat_task = asyncio.create_task(
                    self._heartbeat_loop(),
                    name=f"cloud-sse-heartbeat:{self.client_id}",
                )
                with suppress(asyncio.CancelledError):
                    await self._heartbeat_task
        finally:
            self._connected = False

    async def _iter_events(self, response: httpx.Response):
        aiter_lines = getattr(response, "aiter_lines", None)
        if callable(aiter_lines):
            data_lines: list[str] = []
            async for raw_line in aiter_lines():
                line = raw_line.strip()
                if not line:
                    if data_lines:
                        yield LoopEvent.model_validate_json("\n".join(data_lines))
                        data_lines.clear()
                    continue
                if line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
            if data_lines:
                yield LoopEvent.model_validate_json("\n".join(data_lines))
            return

        text = response.text if hasattr(response, "text") else str(response)
        if text:
            yield LoopEvent.model_validate_json(text)

    def _handle_event(self, loop_event: LoopEvent, response: httpx.Response) -> None:
        event_type = loop_event.last_message_event
        if event_type in (GlobalMessageStatus.CONNECTED, GlobalMessageStatus.HEARTBEAT):
            self._broadcast_upstream(loop_event)
            self._broadcast_downstream(loop_event)
        elif loop_event.sub_id:
            self._broadcast_upstream(loop_event, target_sub_ids=(loop_event.sub_id,))
            self.publish_downstream(loop_event.sub_id, loop_event)

        if event_type in _TERMINAL_OR_CLOSE_EVENTS and (
            self._close_task is None or self._close_task.done()
        ):
            self._close_task = asyncio.create_task(
                self._close_response_after(response),
                name=f"cloud-sse-close:{self.client_id}",
            )

    def _publish_error_event(self, error: Exception) -> None:
        err_event = LoopEvent(
            client_id=self.client_id,
            sub_id=None,
            error=True,
            last_message_event=GlobalMessageStatus.ERROR,
            time=utcnow().isoformat(),
            messages=[
                Message(
                    id=uuid_str(),
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.ERROR,
                    content=f"SSE 连接失败: {error}",
                )
            ],
        )
        self._broadcast_upstream(err_event)
        self._broadcast_downstream(err_event)

    async def _close_response_after(self, response: httpx.Response) -> None:
        await asyncio.sleep(self.close_delay)
        self._cloud_closed = True
        self._connected = False
        logger.info("close cloud sse client_id={}", self.client_id)
        with suppress(Exception):
            await response.aclose()

    async def _heartbeat_loop(self) -> None:
        while self._running:
            await asyncio.sleep(self.heartbeat_interval)
            if not self._running:
                break
            hb = LoopEvent(
                client_id=self.client_id,
                sub_id=None,
                time=utcnow().isoformat(),
                last_message_event=GlobalMessageStatus.HEARTBEAT,
            )
            self._broadcast_upstream(hb)
            self._broadcast_downstream(hb)
