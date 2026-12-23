import asyncio
import json

import pytest
from loong_contracts.agent.models import LoopEvent

from loong_local.brige import CloudSSEBridge, SSEEventStore, SSEMessage, iter_sse_messages


class _FakeResponse:
    status_code = 200

    def __init__(self, lines):
        self._lines = lines
        self.closed = False

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    def raise_for_status(self):
        return None

    async def aclose(self):
        self.closed = True


class _PersistentResponse(_FakeResponse):
    def __init__(self, lines):
        super().__init__(lines)
        self._closed_event = asyncio.Event()

    async def aiter_lines(self):
        for line in self._lines:
            yield line
        await self._closed_event.wait()

    async def aclose(self):
        await super().aclose()
        self._closed_event.set()


class _FakeEvents:
    def __init__(self, response_cls=_FakeResponse):
        self.responses = []
        self._response_cls = response_cls

    async def subscribe(self, client_id):
        response = self._response_cls(self._lines)
        self.responses.append(response)
        return response


class _FakeCloudClient:
    def __init__(self, lines, response_cls=_FakeResponse):
        self.events = _FakeEvents(response_cls)
        self.events._lines = lines


class _FailingEvents:
    def __init__(self):
        self.calls = 0

    async def subscribe(self, client_id):
        self.calls += 1
        raise RuntimeError("cloud sse unavailable")


class _FailingCloudClient:
    def __init__(self):
        self.events = _FailingEvents()


@pytest.mark.asyncio
async def test_iter_sse_messages_parses_event_and_data():
    event = {
        "last_message_event": "connected",
        "client_id": "client-1",
    }
    response = _FakeResponse([
        ": comment",
        "event: connected",
        "data: " + json.dumps(event),
        "",
    ])

    messages = [message async for message in iter_sse_messages(response)]

    assert len(messages) == 1
    assert messages[0].loop_event.client_id == "client-1"


@pytest.mark.asyncio
async def test_cloud_sse_bridge_stores_events_in_memory():
    events = [
        "event: connected",
        'data: {"last_message_event":"connected","client_id":"client-1"}',
        "",
        "event: heartbeat",
        'data: {"last_message_event":"heartbeat","session_id":"session-1"}',
        "",
    ]
    cloud = _FakeCloudClient(events)
    store = SSEEventStore(max_events=10)
    bridge = CloudSSEBridge(cloud, "client-1", store=store, reconnect_delay=60)

    await bridge.start()
    try:
        for _ in range(100):
            if len(store) >= 2:
                break
            await asyncio.sleep(0.01)
        assert len(store) == 2
        assert bridge.latest().loop_event.last_message_event == "heartbeat"
    finally:
        await bridge.stop()

    assert not bridge.running
    assert cloud.events.responses


@pytest.mark.asyncio
async def test_cloud_sse_bridge_sends_heartbeats_after_cloud_connection_closes():
    lines = [
        "event: stop",
        'data: {"last_message_event":"stop","session_id":"session-1"}',
        "",
    ]
    cloud = _FakeCloudClient(lines, _PersistentResponse)
    bridge = CloudSSEBridge(
        cloud,
        "client-1",
        reconnect_delay=60,
        close_delay=0.05,
        heartbeat_interval=0.02,
    )

    await bridge.start()
    for _ in range(100):
        if cloud.events.responses and cloud.events.responses[0].closed and bridge.history(event="heartbeat"):
            break
        await asyncio.sleep(0.02)

    assert bridge.running
    assert len(cloud.events.responses) == 1
    assert cloud.events.responses[0].closed
    heartbeat = bridge.latest(event="heartbeat")
    assert heartbeat is not None
    assert heartbeat.loop_event.last_message_event == "heartbeat"
    await bridge.stop()
    assert not bridge.running


@pytest.mark.asyncio
async def test_cloud_sse_bridge_ensure_connected_waits_for_subscription():
    lines = [
        "event: connected",
        'data: {"last_message_event":"connected","client_id":"client-1"}',
        "",
    ]
    cloud = _FakeCloudClient(lines, _PersistentResponse)
    bridge = CloudSSEBridge(cloud, "client-1", reconnect_delay=60)

    await bridge.ensure_connected(timeout=1)

    assert bridge.connected
    assert len(cloud.events.responses) == 1
    await bridge.stop()


@pytest.mark.asyncio
async def test_cloud_sse_bridge_publishes_error_after_three_reconnect_failures():
    cloud = _FailingCloudClient()
    bridge = CloudSSEBridge(
        cloud,
        "client-1",
        reconnect_delay=0.01,
        max_reconnect_delay=0.01,
        max_reconnect_attempts=3,
    )

    await bridge.start()
    for _ in range(100):
        if bridge.latest(event="error"):
            break
        await asyncio.sleep(0.01)

    assert cloud.events.calls == 4
    event = bridge.latest(event="error")
    assert event is not None
    assert event.loop_event.error is True
    assert event.loop_event.last_message_event == "error"
    assert not bridge.running


@pytest.mark.asyncio
async def test_event_store_subscription_replays_history_and_receives_live_events():
    store = SSEEventStore()
    cached = SSEMessage(
        loop_event=LoopEvent(last_message_event="stop", session_id="session-1"),
    )
    store.append(cached)

    subscription = store.subscribe()
    assert subscription.history == [cached]

    live_1 = SSEMessage(
        loop_event=LoopEvent(last_message_event="stop", session_id="session-2"),
    )
    live_2 = SSEMessage(
        loop_event=LoopEvent(last_message_event="stop", session_id="session-1"),
    )
    store.append(live_1)
    store.append(live_2)

    assert await subscription.get() is live_1
    assert await subscription.get() is live_2
    subscription.close()
