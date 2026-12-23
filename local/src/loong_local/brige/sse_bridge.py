"""Cloud SSE 连接桥接。

桥接器负责建立并维护上行的 Cloud SSE 连接，把收到的原始事件解析后写入
内存事件存储；后续 HTTP 消费者可以直接从存储读取，不再各自占用一条上游连接。
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress

import httpx
from loguru import logger
from loong_contracts.agent.models import LoopEvent, Message
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils.uuid_util import uuid_str

from loong_local.brige.sse_event import SSEEventStore, SSEMessage

SSE_CLOSE_DELAY_SECONDS = 10.0
SSE_HEARTBEAT_INTERVAL_SECONDS = 5.0
SSE_RECONNECT_MAX_ATTEMPTS = 3


class CloudSSEConnectionError(RuntimeError):
    """Cloud SSE 订阅尚未建立或建立失败。"""


def _build_message(data: str) -> SSEMessage | None:
    try:
        loop_event = LoopEvent.model_validate_json(data)
    except Exception:
        return None
    return SSEMessage(loop_event=loop_event)


async def iter_sse_messages(response: httpx.Response) -> AsyncIterator[SSEMessage]:
    """逐条解析 SSE 响应，支持跨 chunk 的事件行。"""
    event = "message"
    data_lines: list[str] = []
    async for line in response.aiter_lines():
        if not line:
            if data_lines:
                message = _build_message("\n".join(data_lines))
                if message is not None:
                    yield message
            event = "message"
            data_lines = []
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event = line[6:].strip() or "message"
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if data_lines:
        message = _build_message("\n".join(data_lines))
        if message is not None:
            yield message


class CloudSSEBridge:
    """维护一条 Cloud SSE 连接并把事件保存到内存。"""

    def __init__(
        self,
        cloud_client,
        client_id: str,
        *,
        store: SSEEventStore | None = None,
        reconnect_delay: float = 1.0,
        max_reconnect_delay: float = 10.0,
        close_delay: float = SSE_CLOSE_DELAY_SECONDS,
        heartbeat_interval: float = SSE_HEARTBEAT_INTERVAL_SECONDS,
        max_reconnect_attempts: int = SSE_RECONNECT_MAX_ATTEMPTS,
    ):
        self.cloud_client = cloud_client
        self.client_id = client_id
        self.store = store if store is not None else SSEEventStore()
        self.reconnect_delay = reconnect_delay
        self.max_reconnect_delay = max_reconnect_delay
        self.close_delay = close_delay
        self.heartbeat_interval = heartbeat_interval
        self.max_reconnect_attempts = max_reconnect_attempts
        self._task: asyncio.Task | None = None
        self._response: httpx.Response | None = None
        self._running = False
        self._cloud_closed = False
        self._connected = False
        self._connection_error: Exception | None = None
        self._connected_event = asyncio.Event()

    @property
    def running(self) -> bool:
        return self._running and self._task is not None and not self._task.done()

    @property
    def connected(self) -> bool:
        return self.running and self._connected and not self._cloud_closed

    @property
    def response_headers(self) -> httpx.Headers:
        return self._response.headers if self._response is not None else httpx.Headers()

    async def start(self) -> None:
        """启动后台桥接任务；重复调用不会创建第二条连接。"""
        if self.running:
            if not self._cloud_closed:
                return
            await self.stop()
        self._cloud_closed = False
        self._connected = False
        self._connection_error = None
        self._connected_event.clear()
        self._running = True
        self._task = asyncio.create_task(
            self._run(),
            name=f"cloud-sse-bridge:{self.client_id}",
        )

    async def ensure_connected(self, timeout: float = 5.0) -> None:
        """确保 Cloud SSE 已订阅；连接失败或超时抛出 CloudSSEConnectionError。"""
        if self.connected:
            return
        if self.running and self._cloud_closed:
            await self.stop()
        if not self.running:
            await self.start()
        try:
            await asyncio.wait_for(self._connected_event.wait(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise CloudSSEConnectionError("Cloud SSE 订阅超时") from exc
        if not self.connected:
            raise CloudSSEConnectionError("Cloud SSE 订阅失败") from self._connection_error

    async def stop(self) -> None:
        """停止桥接并关闭上游 SSE 响应。"""
        self._running = False
        task = self._task
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        self._task = None

    async def _run(self) -> None:
        delay = self.reconnect_delay
        attempts = 0
        while self._running:
            close_task: asyncio.Task | None = None
            self._connected = False
            self._connection_error = None
            self._connected_event.clear()
            try:
                response = await self.cloud_client.events.subscribe(self.client_id)
                self._response = response
                response.raise_for_status()
                self._connected = True
                self._connected_event.set()
                attempts = 0
                async for message in iter_sse_messages(response):
                    if not self._running:
                        break
                    self.store.append(message)
                    if message.loop_event.last_message_event in {
                        GlobalMessageStatus.STOP,
                        GlobalMessageStatus.ERROR,
                        GlobalMessageStatus.TOOL_CALLING,
                        GlobalMessageStatus.ALL_MESSAGES,
                        GlobalMessageStatus.HEARTBEAT,
                    }:
                        if close_task is None:
                            close_task = asyncio.create_task(
                                self._close_response_after(response),
                                name=f"cloud-sse-close:{self.client_id}",
                            )
                delay = self.reconnect_delay
                if self._running:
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
                if close_task is not None:
                    if not close_task.done():
                        close_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await close_task
                response = self._response
                self._response = None
                if response is not None:
                    with suppress(Exception):
                        await response.aclose()
            if not self._running or self._cloud_closed:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, self.max_reconnect_delay)

        if self._running and self._cloud_closed:
            await self._heartbeat_loop()

    def _publish_error_event(self, error: Exception) -> None:
        self.publish(LoopEvent(
            client_id=self.client_id,
            error=True,
            last_message_event=GlobalMessageStatus.ERROR,
            messages=[Message(
                id=uuid_str(),
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.ERROR,
                content=f"SSE 连接失败: {error}",
            )],
        ))

    async def _close_response_after(self, response: httpx.Response) -> None:
        await asyncio.sleep(self.close_delay)
        self._cloud_closed = True
        self._connected = False
        logger.info("close cloud sse")
        with suppress(Exception):
            await response.aclose()

    async def _heartbeat_loop(self) -> None:
        while self._running:
            await asyncio.sleep(self.heartbeat_interval)
            if not self._running:
                break
            self.publish(LoopEvent(
                client_id=self.client_id,
                last_message_event=GlobalMessageStatus.HEARTBEAT,
            ))

    def history(
        self,
        *,
        event: str | None = None,
    ) -> list[SSEMessage]:
        return self.store.history(event=event)

    def latest(
        self,
        *,
        event: str | None = None,
    ) -> SSEMessage | None:
        return self.store.latest(event=event)

    def subscribe(self):
        return self.store.subscribe()

    def publish(self, loop_event: LoopEvent) -> None:
        """向内存事件存储发布一条本地桥接事件。"""
        self.store.append(SSEMessage(loop_event=loop_event))
