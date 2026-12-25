"""SSE 事件的内存存储。"""

from __future__ import annotations

import asyncio
from typing import Optional

from loong_contracts.agent.models import LoopEvent


class SSESubscription:
    """SSE 事件订阅器；支持缓冲消费、排空等待与安全关闭。"""

    def __init__(self, sub_id: str, maxsize: int = 0) -> None:
        self.sub_id = sub_id
        self._queue: asyncio.Queue[Optional[LoopEvent]] = asyncio.Queue(maxsize=maxsize)
        self._closed = False
        self._drained = asyncio.Event()
        self._drained.set()

    @property
    def closed(self) -> bool:
        return self._closed

    def enqueue(self, message: LoopEvent) -> None:
        if self._closed:
            return
        try:
            self._queue.put_nowait(message)
        except asyncio.QueueFull:
            # 队列满时丢弃最旧事件，防止慢消费者拖垮桥接器
            try:
                self._queue.get_nowait()
                self._queue.put_nowait(message)
            except asyncio.QueueEmpty:
                pass
        self._drained.clear()

    async def get(self) -> Optional[LoopEvent]:
        msg = await self._queue.get()
        if self._queue.empty():
            self._drained.set()
        return msg

    def task_done(self) -> None:
        self._queue.task_done()

    async def close(self, timeout: Optional[float] = 5.0) -> None:
        if self._closed:
            return
        self._closed = True

        if not self._queue.empty():
            try:
                await asyncio.wait_for(self._drained.wait(), timeout=timeout)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                while not self._queue.empty():
                    try:
                        self._queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                self._drained.set()

        # 哨兵值唤醒可能阻塞在 get() 上的消费者
        try:
            self._queue.put_nowait(None)
        except asyncio.QueueFull:
            pass
