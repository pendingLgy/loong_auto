"""Cloud SSE 连接桥接。

桥接器维护一条 Cloud SSE 连接，按 sub_id 将事件分发到对应的内存订阅器。
"""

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
from loong_local.brige.sse_event import SSESubscription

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
    """维护一条 Cloud SSE 连接并把事件分发到内存订阅器。"""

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
        self._response: httpx.Response | None = None
        self._running = False
        self._cloud_closed = False
        self._connected = False
        self._connection_error: Exception | None = None
        self._connected_event = asyncio.Event()
        self._subscriptions: dict[str, SSESubscription] = {}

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

    def publish_tool_msg(self, loopEvent:LoopEvent, sub_id:str):
        self._broadcast(loopEvent,[sub_id])

    async def start(self, headers: Headers) -> None:
        """启动后台桥接任务；重复调用不会创建第二条连接。"""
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

    async def ensure_connected(self,sub_id:str, headers: Headers, timeout: float = 5.0) -> None:
        """确保 Cloud SSE 已订阅；连接失败或超时抛出 CloudSSEConnectionError。"""

        if self._subscriptions.get(sub_id,None) is None:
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
        """停止桥接、心跳与上游 SSE 响应。"""
        self._running = False
        await self._cancel_task(self._heartbeat_task)
        self._heartbeat_task = None
        await self._cancel_task(self._task)
        self._task = None

        if close_subscriptions:
            subs = list(self._subscriptions.values())
            self._subscriptions.clear()
            await asyncio.gather(*(sub.close() for sub in subs), return_exceptions=True)

    @staticmethod
    async def _cancel_task(task: asyncio.Task | None) -> None:
        if task is None:
            return
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    def _broadcast(self, event: LoopEvent, target_sub_ids: Iterable[str] | None = None) -> None:
        items = list(self._subscriptions.items())
        if target_sub_ids is None:
            for _, sub in items:
                sub.enqueue(event)
            return
        targets = set(target_sub_ids)
        for key, sub in items:
            if key in targets:
                sub.enqueue(event)

    async def _run(self, headers: Headers) -> None:
        delay = self.reconnect_delay
        attempts = 0

        try:
            while self._running and not self._cloud_closed:
                close_task: asyncio.Task | None = None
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
                        self._handle_event(event, response, close_task_holder := [])
                        if close_task_holder:
                            close_task = close_task_holder[0]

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
                    if close_task is not None and not self._cloud_closed:
                        await self._cancel_task(close_task)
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
        """按 SSE `data:` 行解析事件流；若上游非流式返回单条 JSON 也做兼容。"""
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

    def _handle_event(
        self,
        loop_event: LoopEvent,
        response: httpx.Response,
        close_task_holder: list[asyncio.Task],
    ) -> None:
        event_type = loop_event.last_message_event
        if event_type in (GlobalMessageStatus.CONNECTED, GlobalMessageStatus.HEARTBEAT):
            self._broadcast(loop_event)
        elif loop_event.sub_id:
            self._broadcast(loop_event, target_sub_ids=(loop_event.sub_id,))

        if event_type in _TERMINAL_OR_CLOSE_EVENTS and not close_task_holder:
            close_task_holder.append(
                asyncio.create_task(
                    self._close_response_after(response),
                    name=f"cloud-sse-close:{self.client_id}",
                )
            )

    def _publish_error_event(self, error: Exception) -> None:
        self._broadcast(
            LoopEvent(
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
        )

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
            self._broadcast(
                LoopEvent(
                    client_id=self.client_id,
                    sub_id=None,
                    time=utcnow().isoformat(),
                    last_message_event=GlobalMessageStatus.HEARTBEAT,
                )
            )
