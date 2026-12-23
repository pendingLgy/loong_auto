"""SSE 事件的内存存储。"""

import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock

from loong_contracts.agent.models import LoopEvent


@dataclass(frozen=True, slots=True)
class SSEMessage:
    """一条已解析的 Cloud SSE 事件。"""

    loop_event: LoopEvent


class SSEEventStore:
    """按到达顺序在内存中保存 SSE 事件。"""

    def __init__(self, max_events: int = 1000):
        if max_events < 1:
            raise ValueError("max_events must be greater than 0")
        self._events: deque[SSEMessage] = deque(maxlen=max_events)
        self._listeners: set[Callable[[SSEMessage], None]] = set()
        self._lock = Lock()

    def append(self, message: SSEMessage) -> None:
        with self._lock:
            self._events.append(message)
            listeners = list(self._listeners)
        for listener in listeners:
            listener(message)

    def history(
        self,
        *,
        event: str | None = None,
    ) -> list[SSEMessage]:
        """返回事件快照，可按事件名过滤。"""
        with self._lock:
            events = list(self._events)
        if event is not None:
            events = [
                item for item in events
                if (
                    item.loop_event.last_message_event.value
                    if hasattr(item.loop_event.last_message_event, "value")
                    else item.loop_event.last_message_event
                ) == event
            ]
        return events

    def latest(
        self,
        *,
        event: str | None = None,
    ) -> SSEMessage | None:
        events = self.history(event=event)
        return events[-1] if events else None

    def clear(self) -> None:
        with self._lock:
            self._events.clear()

    def add_listener(self, listener: Callable[[SSEMessage], None]) -> None:
        with self._lock:
            self._listeners.add(listener)

    def remove_listener(self, listener: Callable[[SSEMessage], None]) -> None:
        with self._lock:
            self._listeners.discard(listener)

    def __len__(self) -> int:
        with self._lock:
            return len(self._events)

    def subscribe(self) -> "SSESubscription":
        """创建订阅，先返回当前缓存，再继续接收后续事件。"""
        return SSESubscription(self)


class SSESubscription:
    """SSE 事件订阅器；创建时原子地记录历史并注册实时监听。"""

    def __init__(self, store: SSEEventStore):
        self._store = store
        self._queue: asyncio.Queue[SSEMessage] = asyncio.Queue()
        self._closed = False

        def listener(message: SSEMessage) -> None:
            if self._closed:
                return
            self._queue.put_nowait(message)

        self._listener = listener
        with store._lock:
            self.history = list(store._events)
            store._listeners.add(listener)

    async def get(self) -> SSEMessage:
        return await self._queue.get()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with self._store._lock:
            self._store._listeners.discard(self._listener)
