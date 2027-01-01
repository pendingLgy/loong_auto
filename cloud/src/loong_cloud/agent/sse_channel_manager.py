from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass, field

from loguru import logger

from agent import AgentLoop, ModelExecutor
from agent.supply.supplier import ModelSupplier
from config.config_model import ModelConfig
from loong_contracts.agent.models import ModelRequest, ToolCall, LoopEvent
from loong_contracts.common.llm_message_constant import GlobalMessageStatus
from loong_contracts.utils.datetime_util import utcnow

HEARTBEAT_INTERVAL_SECONDS = 5

@dataclass(slots=True)
class MessageSaveContext:
    """保存结束消息的轻量元数据，不缓存消息、工具或 API 密钥。"""

    session_title: str
    provider: str
    model: str


@dataclass
class ClientSSEChannel:
    """单 client_id 的 SSE 通道：维护 sub_id -> session_id 映射、client 级帧队列与会话状态。"""

    client_id: str
    connected: bool = True
    queue_maxsize: int = 1024

    # 1. client_id 维度内存帧队列（超上限时剔除最前面的旧帧，保留最新 queue_maxsize 条）
    frame_queue: deque[str] = field(init=False)
    dropped_frames: int = 0

    # 2. 层级映射：sub_id -> 关联的 session_id 集合
    sub_sessions: dict[str, set[str]] = field(default_factory=dict)
    session_to_sub: dict[str, str] = field(default_factory=dict)

    # 3. session_id 维度状态
    session_tasks: dict[str, asyncio.Task[None]] = field(default_factory=dict)
    session_busy: dict[str, bool] = field(default_factory=dict)
    session_stop: dict[str, bool] = field(default_factory=dict)
    session_contexts: dict[str, MessageSaveContext] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.frame_queue = deque()

    def register_session(self, sub_id: str, session_id: str) -> None:
        if sub_id:
            self.sub_sessions.setdefault(sub_id, set()).add(session_id)
            self.session_to_sub[session_id] = sub_id
        self.session_busy.setdefault(session_id, False)
        self.session_stop.setdefault(session_id, False)

    def set_busy(self, session_id: str, busy: bool) -> None:
        self.session_busy[session_id] = busy

    def is_busy(self, session_id: str) -> bool:
        return self.session_busy.get(session_id, False)

    def request_stop(self, session_id: str) -> None:
        self.session_stop[session_id] = True

    def should_stop(self, session_id: str) -> bool:
        return self.session_stop.get(session_id, False)

    def put_frame(self, frame: str) -> None:
        """按 client_id 写入帧；超过 queue_maxsize 时直接移除最前面的旧帧。"""
        if not self.connected:
            return
        limit = self.queue_maxsize
        if limit > 0:
            while len(self.frame_queue) >= limit:
                self.frame_queue.popleft()
                self.dropped_frames += 1
                logger.warning("dorp channel queue, client_id:{}", self.client_id)

        self.frame_queue.append(frame)

    def get_frame(self) -> str | None:
        """非阻塞从队首弹出下一帧；为空时直接返回 None。"""
        return self.frame_queue.popleft() if self.frame_queue else None

    def drain_frames(self, limit: int | None = None) -> list[str]:
        """非阻塞批量取出当前队列中的帧。"""
        items: list[str] = []
        while self.frame_queue and (limit is None or len(items) < limit):
            items.append(self.frame_queue.popleft())
        return items

    def clean_session(self, session_id: str) -> None:
        sub_id = self.session_to_sub.pop(session_id, None)
        if sub_id and sub_id in self.sub_sessions:
            self.sub_sessions[sub_id].discard(session_id)
            if not self.sub_sessions[sub_id]:
                del self.sub_sessions[sub_id]
        self.session_tasks.pop(session_id, None)
        self.session_busy.pop(session_id, None)
        self.session_stop.pop(session_id, None)
        self.session_contexts.pop(session_id, None)

    def clean(self) -> None:
        self.connected = False
        self.frame_queue.clear()
        for task in list(self.session_tasks.values()):
            if not task.done():
                task.cancel()
        self.sub_sessions.clear()
        self.session_to_sub.clear()
        self.session_tasks.clear()
        self.session_busy.clear()
        self.session_stop.clear()
        self.session_contexts.clear()


class SSEChannelManager:
    """管理多 client_id 的 SSE 通道、流消费任务、帧队列与 session_id 忙碌状态。"""

    def __init__(
        self,
        *,
        queue_maxsize: int = 1024,
    ) -> None:
        self._queue_maxsize = queue_maxsize
        self._channels: dict[str, ClientSSEChannel] = {}
        self._lock = asyncio.Lock()
        self._heartbeat_task = None

    async def start(self):
        logger.info("start sse channel manager, queue_maxsize:{}",self._queue_maxsize)

    async def get_or_create_channel(self, client_id: str) -> ClientSSEChannel:
        async with self._lock:
            channel = self._channels.get(client_id)
            if channel is None or not channel.connected:
                channel = ClientSSEChannel(client_id=client_id, queue_maxsize=self._queue_maxsize)
                self._channels[client_id] = channel
                logger.info("start sse channel, client_id:{} queue_maxsize:{}",client_id,self._queue_maxsize)

            await self.heartbeat_loop()
            return channel

    def get_channel(self, client_id: str) -> ClientSSEChannel | None:
        return self._channels.get(client_id)

    # 4. 清空指定 client_id 的数据
    async def clear_client(self, client_id: str) -> None:
        async with self._lock:
            channel = self._channels.pop(client_id, None)
        if channel is not None:
            channel.clean()

        logger.info("clean sse channel, client_id:{}", client_id)

    # 5. 通过 client_id 获取 frame 队列数据（非阻塞直返）
    def get_frame(self, client_id: str) -> str | None:
        channel = self._channels.get(client_id)
        if channel is None:
            return None
        return channel.get_frame()

    def drain_frames(self, client_id: str, limit: int | None = None) -> list[str]:
        channel = self._channels.get(client_id)
        if channel is None:
            return []
        return channel.drain_frames(limit=limit)

    async def iter_frames(
        self,
        client_id: str,
        idle_sleep: float = 0.01,
        batch_size: int = 64,
    ) -> AsyncIterator[str]:
        """优先批量吐出内存积压帧；空队列时仅在通道仍连接时轻量让出事件循环。"""
        while True:
            channel = self._channels.get(client_id)
            if channel is None:
                return

            frames = channel.drain_frames(limit=batch_size)
            if frames:
                for frame in frames:
                    yield frame
                continue

            if not channel.connected:
                return

            await asyncio.sleep(idle_sleep)

    # 6. 按 session_id 查询/设置 busy
    def is_session_busy(self, client_id: str, session_id: str) -> bool:
        channel = self._channels.get(client_id)
        return channel.is_busy(session_id) if channel else False

    def list_sessions(self, client_id: str, sub_id: str | None = None) -> set[str]:
        channel = self._channels.get(client_id)
        if channel is None:
            return set()
        if sub_id is not None:
            return set(channel.sub_sessions.get(sub_id, ()))
        result: set[str] = set()
        for sessions in channel.sub_sessions.values():
            result.update(sessions)
        return result

    async def broadcast_heartbeat(
        self,
        interval: float = HEARTBEAT_INTERVAL_SECONDS,
        include_disconnected: bool = False,
    ):
        """向所有 client_id 通道写入心跳帧，返回实际收到心跳的 client_id 列表。"""
        logger.info("start heartbeat task")
        while self._heartbeat_task:
            try:
                await asyncio.sleep(interval)
                for client_id, channel in list(self._channels.items()):
                    if not channel.connected and not include_disconnected:
                        continue
                    # 临时绕过 connected 判断仅在明确要求 include_disconnected 时使用；默认只发在线通道
                    if not channel.connected:
                        continue

                    heartbeat_event = LoopEvent(
                        last_message_event=GlobalMessageStatus.HEARTBEAT,
                        client_id=client_id,
                        time=utcnow().isoformat(),
                    )

                    channel.put_frame(heartbeat_event.to_sse())
            except:
                logger.exception("broadcast_heartbeat failed")
                pass

    async def heartbeat_loop(self) -> None:
        """后台定时向所有在线 client 广播心跳（配合 asyncio.create_task 使用）。"""
        if self._heartbeat_task:
            return

        self._heartbeat_task = asyncio.create_task(
            self.broadcast_heartbeat(),
            name=f"heartbeat-task",
        )

    async def run_sse_stream(
        self,
        *,
        supplier: ModelSupplier,
        config: ModelConfig,
        request: ModelRequest,
        local_tool_executor: dict[str, Callable[[ToolCall], Awaitable[str]]] | None = None,
        save_context: MessageSaveContext | None = None,
    ) -> asyncio.Task[None]:
        """启动后台流消费任务：将 AgentLoop 输出的 frame 写入对应 client_id 队列。"""
        client_id: str = request.client_id
        sub_id: str = request.sub_id
        session_id: str = request.session_id or ""
        effective_local_tool_executor = local_tool_executor or {}

        channel = await self.get_or_create_channel(client_id)
        channel.register_session(sub_id, session_id)
        if save_context is not None:
            channel.session_contexts[session_id] = save_context

        # 不 await old_task，避免旧流收尾阻塞当前发起方
        old_task = channel.session_tasks.get(session_id)
        if old_task is not None and not old_task.done():
            old_task.cancel()

        channel.set_busy(session_id, True)

        async def _runner() -> None:
            try:
                async with ModelExecutor(supplier) as executor:
                    loop = AgentLoop(
                        executor=executor,
                        config=config,
                        local_executor=effective_local_tool_executor,
                        request=request,
                    )
                    async with aclosing(loop.run_sse()) as stream:
                        async for frame in stream:
                            if not channel.connected:
                                break
                            if channel.should_stop(session_id):
                                executor.stop_sse()
                                break
                            channel.put_frame(frame)
            finally:
                channel.set_busy(session_id, False)
                if channel.session_tasks.get(session_id) is asyncio.current_task():
                    channel.session_tasks.pop(session_id, None)

        task = asyncio.create_task(
            _runner(),
            name=f"sse-run:{client_id}:{sub_id}:{session_id}",
        )
        channel.session_tasks[session_id] = task
        return task
