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

HEARTBEAT_INTERVAL_SECONDS = 15
HEARTBEAT_SEND_TIMEOUT_SECONDS = 5
HEARTBEAT_MAX_FAILURES = 5
HEARTBEAT_BACKOFF_SECONDS = 1
HEARTBEAT_SAVE_DRAIN_TIMEOUT_SECONDS = 10
DEFAULT_SESSION_QUEUE_MAXSIZE = 128

SAVE_TRIGGER_EVENTS: frozenset[str] = frozenset({
    GlobalMessageStatus.STOP.value,
    GlobalMessageStatus.TOOL_CALLING.value,
    GlobalMessageStatus.THINKING_END.value,
})


@dataclass(slots=True)
class MessageSaveContext:
    """保存结束消息的轻量元数据，不缓存消息、工具或 API 密钥。"""
    session_title: str
    provider: str
    model: str


@dataclass
class EventSession:
    """一个客户端连接的队列及当前执行任务；支持多 session_id 多路复用。"""
    client_id: str
    connected: bool = True

    # session_id -> 独立队列、任务、忙碌状态与上下文
    sse_msg_queue: dict[str, asyncio.Queue[str]] = field(default_factory=dict)
    session_tasks: dict[str, asyncio.Task[None]] = field(default_factory=dict)
    session_busy: dict[str, bool] = field(default_factory=dict)
    session_contexts: dict[str, MessageSaveContext] = field(default_factory=dict)
    _notify_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def get_or_create_queue(self, session_id: str, maxsize: int = 128) -> asyncio.Queue[str]:
        q = self.sse_msg_queue.get(session_id)
        if q is None:
            q = asyncio.Queue(maxsize=maxsize)
            self.sse_msg_queue[session_id] = q
        return q

    async def put_frame(self, session_id: str, frame: str) -> None:
        """向指定 session 队列写入帧（队列满时背压等待），并唤醒 SSE 消费循环。"""
        if not self.connected:
            return
        q = self.get_or_create_queue(session_id)
        await q.put(frame)
        self._notify_event.set()

    async def next_frame(self, timeout: float) -> str:
        """轮询所有 session 队列取出下一帧；若全空则挂起等待直至超时。"""
        while True:
            for q in list(self.sse_msg_queue.values()):
                if not q.empty():
                    try:
                        frame = q.get_nowait()
                        q.task_done()
                        return frame
                    except asyncio.QueueEmpty:
                        continue

            self._notify_event.clear()
            # 清除后二次检查，防止 clear 与 put_frame 之间的竞态窗口丢失唤醒
            if any(not q.empty() for q in self.sse_msg_queue.values()):
                continue

            await asyncio.wait_for(self._notify_event.wait(), timeout=timeout)

    @staticmethod
    def _drain_queue(q: asyncio.Queue[str]) -> None:
        while not q.empty():
            try:
                q.get_nowait()
                q.task_done()
            except asyncio.QueueEmpty:
                break

    def clean_session(self, session_id: str) -> None:
        q = self.sse_msg_queue.pop(session_id, None)
        if q is not None:
            self._drain_queue(q)
        self.session_tasks.pop(session_id, None)
        self.session_busy.pop(session_id, None)
        self.session_contexts.pop(session_id, None)

    def clean(self) -> None:
        self.connected = False
        for q in list(self.sse_msg_queue.values()):
            self._drain_queue(q)
        self.sse_msg_queue.clear()
        self.session_tasks.clear()
        self.session_busy.clear()
        self.session_contexts.clear()


def _sessions(request: Request) -> dict[tuple[str, str, str], EventSession]:
    # 状态属于应用实例，不在不同应用或测试之间共享；仅支持单 worker。
    if not hasattr(request.app.state, "event_sessions"):
        request.app.state.event_sessions = {}
    return request.app.state.event_sessions


def _session_key(request: Request, client_id: str) -> tuple[str, str, str]:
    identity = request.state.identity
    return str(identity.tenant_id), str(identity.id), client_id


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
        on_stop: Callable[[LoopEvent], Awaitable[None]],
        on_close: Callable[[], Awaitable[None]],
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.on_close = on_close
        self.client_id = client_id
        self.on_stop = on_stop
        self.save_queue: asyncio.Queue[LoopEvent | None] = asyncio.Queue()
        self.save_task: asyncio.Task[None] | None = None

    async def _save_worker(self) -> None:
        """串行保存结束消息，避免与 SSE 发送和心跳互相等待。"""
        while True:
            event = await self.save_queue.get()
            try:
                if event is None:
                    return
                await self.on_stop(event)
            except Exception as e:
                log_exception(e, f"SSE on_stop 后台任务失败，client_id={self.client_id}")
            finally:
                self.save_queue.task_done()

    def _enqueue_save_if_needed(self, raw_body: bytes) -> None:
        """解析关键生命周期事件并异步入队落盘，不阻塞主发送链路。"""
        if not raw_body:
            return
        frame = raw_body.decode(self.charset, errors="replace")
        event_name, data_str = _parse_sse_event_and_data(frame)
        if event_name in SAVE_TRIGGER_EVENTS and data_str:
            try:
                loop_event = LoopEvent.model_validate_json(data_str)
                self.save_queue.put_nowait(loop_event)
            except Exception as e:
                log_exception(
                    e,
                    f"SSE 生命周期事件解析失败，client_id={self.client_id}, event={event_name}",
                )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        disconnected = asyncio.Event()

        async def watch_disconnect() -> None:
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    disconnected.set()
                    logger.info("SSE 客户端已断开，直接释放会话，client_id={}", self.client_id)
                    return

        async def send_with_retry(message: ASGIMessage) -> None:
            if message["type"] != "http.response.body" or not message.get("more_body", False):
                await send(message)
                return

            # 每个队列元素是一帧 SSE；保存操作在发送重试循环外只执行一次。
            self._enqueue_save_if_needed(message.get("body", b""))

            for attempt in range(1, HEARTBEAT_MAX_FAILURES + 1):
                try:
                    # 部分 ASGI 服务端在断连后 send 会静默返回，不能只依赖 OSError。
                    if disconnected.is_set():
                        raise ConnectionError("客户端连接已经断开")
                    await asyncio.wait_for(send(message), timeout=HEARTBEAT_SEND_TIMEOUT_SECONDS)
                    if disconnected.is_set():
                        raise ConnectionError("发送期间客户端连接断开")
                    return
                except (OSError, asyncio.TimeoutError):
                    logger.opt(exception=True).warning(
                        "SSE 消息发送失败，client_id={}，第 {}/{} 次",
                        self.client_id,
                        attempt,
                        HEARTBEAT_MAX_FAILURES,
                    )
                    if attempt == HEARTBEAT_MAX_FAILURES:
                        raise OSError(
                            f"SSE 消息连续 {HEARTBEAT_MAX_FAILURES} 次发送失败，关闭连接"
                        ) from None
                    delay = HEARTBEAT_BACKOFF_SECONDS * (2 ** (attempt - 1))
                    logger.info("SSE 发送退避 {} 秒，client_id={}", delay, self.client_id)
                    await asyncio.sleep(delay)

        watcher = asyncio.create_task(watch_disconnect(), name=f"sse-watch:{self.client_id}")
        self.save_task = asyncio.create_task(
            self._save_worker(), name=f"sse-done-messages:{self.client_id}"
        )
        stream_task = asyncio.create_task(
            self.stream_response(send_with_retry), name=f"sse-stream:{self.client_id}"
        )

        try:
            # 收到明确断连事件时直接取消流，包括正在等待消息或退避的任务。
            done, _ = await asyncio.wait(
                {watcher, stream_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for completed_task in done:
                await completed_task
        except (OSError, ConnectionError):
            logger.info("SSE 连接结束，释放会话，client_id={}", self.client_id)
        finally:
            with anyio.CancelScope(shield=True):
                watcher.cancel()
                stream_task.cancel()
                try:
                    await asyncio.gather(watcher, stream_task, return_exceptions=True)
                finally:
                    try:
                        # 保存队列不随 SSE 断连取消；等待时间受限，避免保存卡住时永不释放连接。
                        if self.save_task is not None:
                            self.save_queue.put_nowait(None)
                            try:
                                await asyncio.wait_for(
                                    self.save_task,
                                    timeout=HEARTBEAT_SAVE_DRAIN_TIMEOUT_SECONDS,
                                )
                            except asyncio.TimeoutError:
                                logger.warning(
                                    "SSE 保存任务超时，取消剩余保存，client_id={}",
                                    self.client_id,
                                )
                                self.save_task.cancel()
                                with suppress(asyncio.CancelledError):
                                    await self.save_task
                    finally:
                        try:
                            await self.on_close()
                        finally:
                            await self.body_iterator.aclose()

        if self.background is not None:
            await self.background()
