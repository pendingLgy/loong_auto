from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import Headers
from pydantic import SecretStr

from loong_contracts.agent.models import LoopEvent, Message, ToolCall
from loong_contracts.common.llm_message_constant import (
    GlobalMessageRole,
    GlobalMessageStatus,
)
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.response import BaseResponse
from loong_contracts.utils.datetime_util import utcnow
from loong_local.commons.constant import WorkspaceModelType
from loong_local.loop.agent_loop import AgentLoop
from loong_local.loop.brige.sse_event import SSESubscription
from loong_local.loop.sub_loop_worker import SubLoopConfig, SubLoopSessionConfig
from loong_local.loop.tool.tool_runner import ToolExecutionResult, ToolRunner
from loong_local.schema.model import PendingToolTaskModel, SessionConfigModel


def _make_base_response(code: int = 0) -> BaseResponse:
    return BaseResponse(
        code=code,
        request_id="req-test-1",
        request_date=utcnow(),
    )


class FakeBridge:
    """用于 Mock SSE 订阅与事件推送的轻量桥接替身。"""

    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.connected = False
        self.stream = SSESubscription(client_id)
        self.start = AsyncMock(side_effect=self._on_start)
        self.close = AsyncMock(side_effect=self._on_close)

    async def _on_start(self, headers=None) -> None:
        self.connected = True

    async def _on_close(self) -> None:
        self.connected = False
        await self.stream.close()

    def subscribe(self) -> SSESubscription:
        if self.stream.closed:
            self.stream = SSESubscription(self.client_id)
        return self.stream

    def push_event(self, event: LoopEvent) -> None:
        self.stream.enqueue(event)


def _make_loop_config(sub_id: str = "sub-1") -> SubLoopConfig:
    return SubLoopConfig(
        sub_id=sub_id,
        user_token="token-1",
        headers=Headers({
            "x": "x"
        }),
        max_turn_count=5,
    )


def _make_session_config(
    session_id: str = "sess-1",
    parent_message_id: str | None = "msg-0",
) -> SubLoopSessionConfig:
    return SubLoopSessionConfig(
        tenant_id=1,
        user_id=1,
        session_id=session_id,
        workspace_id=1,
        parent_message_id=parent_message_id,
        provider="openai",
        model="gpt-4o",
        temperature=0.2,
        url="https://example.invalid/v1",
        api_key=SecretStr("sk-test"),
        thinking_level="low",
        tools=[],
    )


def _make_events_api() -> SimpleNamespace:
    return SimpleNamespace(
        submit=AsyncMock(return_value=_make_base_response(0)),
        retry=AsyncMock(return_value=_make_base_response(0)),
        stop=AsyncMock(return_value=_make_base_response(0)),
    )


def _make_mock_runner(
    *,
    execute_by_id_return: ToolExecutionResult | None = None,
    execute_skip_by_id_return: ToolExecutionResult | None = None,
    execute_once_return: ToolExecutionResult | None = None,
    run_tool_return: asyncio.Task[ToolExecutionResult] | None = None,
    is_running_return: bool = False,
    running_task_return: asyncio.Task[ToolExecutionResult] | None = None,
) -> SimpleNamespace:
    running_tasks: dict[tuple[str, str], asyncio.Task[ToolExecutionResult]] = {}
    return SimpleNamespace(
        _on_completed=None,
        _running_tasks=running_tasks,
        is_running=MagicMock(return_value=is_running_return),
        get_running_task=MagicMock(return_value=running_task_return),
        execute_by_id=AsyncMock(return_value=execute_by_id_return),
        execute_skip_by_id=AsyncMock(return_value=execute_skip_by_id_return),
        run_tool=MagicMock(return_value=run_tool_return),
        cancel_all=AsyncMock(return_value=None),
        _emit_completed=AsyncMock(return_value=None),
        _run_and_notify=AsyncMock(return_value=execute_once_return),
        _execute_once=AsyncMock(return_value=execute_once_return),
    )


def _build_loop(
    monkeypatch: pytest.MonkeyPatch,
    *,
    client_id: str = "client-1",
    events_api: SimpleNamespace | None = None,
    runner: SimpleNamespace | None = None,
    pending_tool_task_service: SimpleNamespace | None = None,
    session_config_service: MagicMock | None = None,
    executor: MagicMock | None = None,
) -> tuple[AgentLoop, FakeBridge, SimpleNamespace]:
    bridge = FakeBridge(client_id)
    monkeypatch.setattr(
        "loong_local.loop.agent_loop.CloudSSEBridge",
        lambda cloud_client, cid: bridge,
    )

    events = events_api or _make_events_api()
    cloud_client = SimpleNamespace(events=events)
    tool_runner = runner or _make_mock_runner()
    pending_service = pending_tool_task_service or SimpleNamespace(
        list_results=AsyncMock(return_value=[])
    )
    session_service = session_config_service or MagicMock()
    tool_executor = executor or MagicMock()

    loop = AgentLoop(
        client_id=client_id,
        cloud_client=cloud_client,
        executor=tool_executor,
        runner=tool_runner,
        pending_tool_task_service=pending_service,
        session_config_service=session_service,
        heartbeat_interval=60.0,
        stream_poll_timeout=0.05,
    )

    loop.runner._on_completed = loop._route_tool_completed
    return loop, bridge, events


@pytest.mark.asyncio
async def test_start_clears_stop_event(monkeypatch: pytest.MonkeyPatch) -> None:
    loop, fake_bridge, _ = _build_loop(monkeypatch, client_id="client-start")
    loop._stop_event.set()
    assert loop.is_stopped is True

    await loop.start()

    assert loop.is_stopped is False
    assert loop.bridge_connected is False
    fake_bridge.start.assert_not_awaited()


@pytest.mark.asyncio
async def test_stop_cleans_workers_and_closes_bridge(monkeypatch: pytest.MonkeyPatch) -> None:
    loop, fake_bridge, _ = _build_loop(monkeypatch, client_id="client-stop")
    await loop.start()
    worker = await loop.bind_worker(config=_make_loop_config("sub-stop"))
    fake_bridge.connected = True

    await loop.stop()

    assert loop.is_stopped is True
    assert loop._workers == {}
    assert worker._closed is False
    fake_bridge.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_bind_worker_new_and_reuse_existing(monkeypatch: pytest.MonkeyPatch) -> None:
    loop, _, _ = _build_loop(monkeypatch, client_id="client-bind")
    await loop.start()

    with pytest.raises(ValueError, match="sub_id must not be empty"):
        await loop.bind_worker(config=_make_loop_config(""))

    cfg1 = _make_loop_config("sub-1")
    sess1 = _make_session_config("sess-1")
    worker = await loop.bind_worker(config=cfg1, session_config=sess1)
    worker.mark_disconnected("temp drop")
    assert worker.state.connected is False

    sess2 = _make_session_config("sess-2")
    reused = await loop.bind_worker(config=cfg1, session_config=sess2)

    assert reused is worker
    assert reused.state.connected is True
    assert reused.session_config is sess2
    await loop.stop()


@pytest.mark.asyncio
async def test_unbind_worker_removes_and_returns_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    loop, _, _ = _build_loop(monkeypatch, client_id="client-unbind")
    await loop.start()
    worker = await loop.bind_worker(config=_make_loop_config("sub-1"))

    removed = await loop.unbind_worker("sub-1")
    missing = await loop.unbind_worker("sub-1")

    assert removed is worker
    assert missing is None
    assert "sub-1" not in loop._workers
    await loop.stop()


@pytest.mark.asyncio
async def test_bridge_connected_reflects_bridge_state(monkeypatch: pytest.MonkeyPatch) -> None:
    loop, fake_bridge, _ = _build_loop(monkeypatch, client_id="client-conn")
    assert loop.bridge_connected is False

    fake_bridge.connected = True
    assert loop.bridge_connected is True
    await loop.stop()


@pytest.mark.asyncio
async def test_submit_message_subscribes_and_consumes_sse_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events_api = _make_events_api()
    loop, fake_bridge, _ = _build_loop(
        monkeypatch,
        client_id="client-sse",
        events_api=events_api,
    )
    await loop.start()

    session_cfg = _make_session_config("sess-sse")
    worker = await loop.bind_worker(config=_make_loop_config("sub-sse"), session_config=session_cfg)

    async def _record_event(event: LoopEvent) -> None:
        print(f"\n{event.to_sse()}")

    worker.handle_event = AsyncMock(side_effect=_record_event)

    msg = Message(
        id="m-1",
        role=GlobalMessageRole.USER,
        status=GlobalMessageStatus.STOP,
        content="hello",
    )

    resp = await loop.submit_message(
        sub_id="sub-sse",
        session_config=session_cfg,
        messages=[msg],
        retry_flag=False,
    )
    assert resp.code == 0
    events_api.submit.assert_awaited_once()
    fake_bridge.start.assert_awaited_once()

    ev_msg = LoopEvent(
        client_id="client-sse",
        sub_id="sub-sse",
        time=utcnow().isoformat(),
        last_message_event=GlobalMessageStatus.STOP,
    )
    ev_done = LoopEvent(
        client_id="client-sse",
        sub_id="sub-sse",
        time=utcnow().isoformat(),
        last_message_event=GlobalMessageStatus.DONE,
    )
    fake_bridge.push_event(ev_msg)
    fake_bridge.push_event(ev_done)

    await asyncio.sleep(0.1)
    assert worker.handle_event.await_count >= 2

    await loop.submit_message(
        sub_id="sub-sse",
        session_config=session_cfg,
        messages=[msg],
        retry_flag=True,
    )
    events_api.retry.assert_awaited_once()

    await loop.stop()


@pytest.mark.asyncio
async def test_submit_message_errors_when_stopped_or_unbound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop, _, _ = _build_loop(monkeypatch, client_id="client-err")
    session_cfg = _make_session_config("sess-err")

    with pytest.raises(ValueError, match="worker not bound"):
        await loop.submit_message(sub_id="missing", session_config=session_cfg, messages=[])

    await loop.stop()
    with pytest.raises(RuntimeError, match="AgentLoop is stopped"):
        await loop.submit_message(sub_id="missing", session_config=session_cfg, messages=[])


@pytest.mark.asyncio
async def test_stop_sub_event_calls_cloud_stop_and_errors_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events_api = _make_events_api()
    loop, _, _ = _build_loop(monkeypatch, client_id="client-stop-sub", events_api=events_api)
    await loop.start()

    with pytest.raises(ValueError, match="work not start"):
        await loop.stop_sub_event("sub-1", "sess-1")

    await loop.bind_worker(config=_make_loop_config("sub-1"))
    resp = await loop.stop_sub_event("sub-1", "sess-1")

    assert resp is not None
    assert resp.code == 0
    events_api.stop.assert_awaited_once()
    await loop.stop()


@pytest.mark.asyncio
async def test_worker_handle_event_receives_single_tool_calling_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client_id = "client-tool"
    sub_id = "sub-1"
    session_id = "sess-1"
    tool_id = "tool-1"
    tool_name = "tool-1-name"
    parent_message_id = "parent-1"

    pending_service = SimpleNamespace(
        get_task=AsyncMock(return_value=PendingToolTaskModel(parent_message_id=parent_message_id,
                                                             tool_id=tool_id,
                                                             tool_name=tool_name,
                                                             session_id=session_id,
                                                             run_status=ToolRunStatus.RUNNING,
                                                             approval_status=ToolApprovalStatus.APPROVED,
                                                             tool_call_status=ToolRunStatus.RUNNING,
                                                             created_at=utcnow()
                                                             )),
        update_status=AsyncMock(return_value=None),
        list_results=AsyncMock(return_value=[]),
    )

    session_service = SimpleNamespace(
        get=AsyncMock(return_value=SessionConfigModel(session_id=session_id, workspace_id=1,
                                                      workspace_mode=WorkspaceModelType.FULL,
                                                      workspaces=["path"]
                                                      )),
        to_policy=MagicMock(return_value={}),
    )

    executor = MagicMock()
    events_api = _make_events_api()

    tool_runner = ToolRunner(
            client_id=client_id,
            executor=executor,
            pending_tool_task_service=pending_service,
            session_config_service=session_service,
            on_completed=None,
        )

    tool_runner._execute_once = AsyncMock(return_value=ToolExecutionResult(session_id=session_id,
                                                parent_message_id=parent_message_id,
                                                tool_id=tool_id,
                                                tool_name=tool_name,
                                                approval_status=ToolApprovalStatus.APPROVED,
                                                run_status=ToolRunStatus.SUCCESS,
                                                content="hello",
                                                ))
    loop, fake_bridge, _ = _build_loop(
        monkeypatch,
        client_id=client_id,
        events_api=events_api,
        runner=tool_runner,
        pending_tool_task_service=pending_service,
        session_config_service=session_service,
        executor=executor,
    )
    await loop.start()

    session_cfg = _make_session_config(session_id, parent_message_id="msg-0")
    worker = await loop.bind_worker(config=_make_loop_config(sub_id), session_config=session_cfg)
    worker._persist_tool_calls = AsyncMock(return_value=True)

    tool_call = ToolCall(
        id=tool_id,
        name=tool_name,
        arguments={"cmd": "echo hi"},
        location="remote"
    )

    tool_call_msg = Message(
        id="msg-tool-call-1",
        parent_message_id=parent_message_id,
        role=GlobalMessageRole.ASSISTANT,
        status=GlobalMessageStatus.TOOL_CALLING,
        content="hi",
        tool_calls=[tool_call],
    )
    tool_calling_event = LoopEvent(
        client_id=client_id,
        sub_id=sub_id,
        session_id=session_id,
        messages=[tool_call_msg],
        tool_call_messages=[tool_call_msg],
        tool_calls=[tool_call],
        remote_tool_calls=[tool_call],
        last_message_event=GlobalMessageStatus.TOOL_CALLING,
        time=utcnow().isoformat(),
    )

    captured_events: list[LoopEvent] = []
    async def _capture_handle_event(event: LoopEvent) -> None:
        print(f"\n{event.to_sse()}")
        captured_events.append(event)

    worker._enqueue_downstream = AsyncMock(side_effect=_capture_handle_event)
    await worker.handle_event(tool_calling_event)

    # waiting tool done
    await asyncio.sleep(5)

    assert len(captured_events) == 3
    await loop.stop()


@pytest.mark.asyncio
async def test_on_tool_miss_binds_and_publishes_results(monkeypatch: pytest.MonkeyPatch) -> None:
    loop, fake_bridge, _ = _build_loop(monkeypatch, client_id="client-miss")
    await loop.start()

    results = [
        ToolExecutionResult(
            tool_id="tool-miss-1",
            tool_name="tool-miss-1",
            session_id="sess-1",
            parent_message_id="msg-0",
            approval_status=ToolApprovalStatus.REJECTED,
            run_status=ToolRunStatus.FAILED,
            content="not found",
        )
    ]
    await loop.on_tool_miss(
        loop_config=_make_loop_config("sub-1"),
        session_config=_make_session_config("sess-1"),
        tool_results=results,
    )

    assert "sub-1" in loop._workers
    assert fake_bridge.connected is True
    await loop.stop()
