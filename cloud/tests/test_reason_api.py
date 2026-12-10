"""DeepSeek reasoning 集成测试。

使用真实 DeepSeek API 验证开启 thinking 后，SSE 会返回 reason 增量消息，
并且最终仍返回正常 assistant 文本。

运行：python -m pytest cloud/tests/test_reason_api.py -v -s
"""
import asyncio
import json
import time
from uuid import uuid4

import pytest
from conftest import _cloud
from loong_cloud_client.client import CloudClient
from loong_contracts.agent.models import Message
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from loong_contracts.request.session import CreateSessionRequest
from loong_contracts.request.working_directory import CreateWorkingDirectoryRequest
from loong_contracts.response.session import SessionSimpleResponse


async def _create_workspace(cloud: CloudClient, name: str, path: str):
    await cloud.workspaces.create(
        CreateWorkingDirectoryRequest(name=name, path=[path]),
    )
    page = await cloud.workspaces.list(page=1, page_size=100)
    workspace = next((row for row in page.rows or [] if row.name == name), None)
    assert workspace is not None, "工作目录创建后未查询到"
    return workspace


async def _create_session(cloud: CloudClient, workspace_id: int, session_id: str, title: str):
    await cloud.sessions.create(
        CreateSessionRequest(
            session_id=session_id,
            session_title=title,
            workspace_id=workspace_id,
        ),
    )
    detail = await cloud.sessions.get(session_id, workspace_id)
    assert isinstance(detail.data, SessionSimpleResponse)
    return detail.data


async def _read_event(lines):
    """读取一个完整 SSE 帧。"""
    event = "message"
    data: list[str] = []
    async for line in lines:
        if not line:
            if data:
                return event, json.loads("\n".join(data))
            event = "message"
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    raise AssertionError("SSE 连接在完整事件到达前关闭")


async def test_deepseek_thinking_mode_returns_reason(client, settings, tmp_path):
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("推理集成测试需要配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "reason-api-test-" + uuid4().hex
    workspace = await _create_workspace(cloud, name, str(tmp_path))
    session_id = "session-" + uuid4().hex
    await _create_session(cloud, workspace.id, session_id, name)

    body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        workspace_id=workspace.id,
        session_id=session_id,
        session_title=name,
        llm=LLMParamRequest(
            provider="deepseek",
            model="deepseek-flash",
            temperature=0,
            api_key=key,
            thinking_level="high",
        ),
        tools=[],
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content="请先认真思考，再简要说明 17 × 23 的计算过程，最后给出结果。",
            ),
        ],
    )

    client_id = "client-" + uuid4().hex
    messages: list[dict] = []
    response = await cloud.events.subscribe(client_id)
    assert response.status_code == 200
    try:
        async with asyncio.timeout(180):
            lines = response.aiter_lines()
            event, connected = await _read_event(lines)
            assert event == "connected"
            assert connected["client_id"] == client_id

            submitted = await cloud.events.submit(client_id, session_id, body)
            assert submitted.code == 200

            while True:
                event, payload = await _read_event(lines)
                print(f"\nSSE event: {event}\n{json.dumps(payload, ensure_ascii=False)}")

                if event == "heartbeat":
                    continue
                assert not payload["error"], "对话执行失败"
                messages.extend(
                    message for message in payload.get("messages") or []
                    if isinstance(message, dict)
                )
                if payload.get("summary"):
                    break
    finally:
        await response.aclose()

    reason_messages = [
        message for message in messages
        if message.get("status") == GlobalMessageStatus.THINKING and (message.get("content") or "").strip()
    ]
    chat_messages = [
        message for message in messages
        if message.get("role") == "assistant"
        and message.get("status") == GlobalMessageStatus.RUNNING
        and (message.get("content") or "").strip()
    ]

    assert reason_messages, "开启 thinking 后未收到 reason 消息"
    assert any((message.get("content") or "").strip() for message in reason_messages)
    assert chat_messages, "未收到最终 assistant 文本"
    assert any((message.get("content") or "").strip() for message in chat_messages)
