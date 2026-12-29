"""DeepSeek 集成测试。

使用真实 DeepSeek API 验证开启 thinking 后，SSE 会返回 reason 增量消息，
并且最终仍返回正常 assistant 文本；同时覆盖非流式 chat_complete 接口。

运行：python -m pytest cloud/tests/test_deepseek_api.py -v -s
"""

import asyncio
import json
import time
from uuid import uuid4

import pytest
from conftest import _cloud
from loong_cloud_client.client import CloudClient
from loong_contracts.agent.models import LoopEvent, Message, ToolDefinition
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from loong_contracts.request.session import CreateSessionRequest
from loong_contracts.request.working_directory import CreateWorkingDirectoryRequest
from loong_contracts.response import BaseResponse
from loong_contracts.response.session import SessionSimpleResponse
from loong_contracts.utils.uuid_util import uuid_str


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
    sub_id = "sub-" + uuid4().hex
    headers = {"X-Client-ID":client_id}

    messages: list[dict] = []
    response = await cloud.events.subscribe(headers=headers)
    assert response.status_code == 200
    try:
        async with asyncio.timeout(180):
            lines = response.aiter_lines()
            event, connected = await _read_event(lines)
            assert event == "connected"
            assert connected["client_id"] == client_id

            submitted = await cloud.events.submit(sub_id, session_id, body,headers=headers)
            assert submitted.code == 200

            while True:
                event, payload = await _read_event(lines)
                print(f"\nevent:{event}\ndata:\n{json.dumps(payload, ensure_ascii=False)}")

                if event == "heartbeat":
                    continue
                assert not payload["error"], "对话执行失败"
                messages.extend(message for message in payload.get("messages") or [] if isinstance(message, dict))
                if payload.get("summary"):
                    break

            body.messages.append(
                Message(
                    id=str(time.time_ns() // 1000),
                    role=GlobalMessageRole.USER,
                    content="你好厉害啊",
                )
            )

            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            while True:
                event, payload = await _read_event(lines)
                print(f"\n2 event:{event}\ndata:\n{json.dumps(payload, ensure_ascii=False)}")

                if event == "heartbeat":
                    continue
                assert not payload["error"], "对话执行失败"
                messages.extend(message for message in payload.get("messages") or [] if isinstance(message, dict))
                if payload.get("summary"):
                    break
    finally:
        await response.aclose()

    reason_messages = [message for message in messages if message.get("status") == GlobalMessageStatus.THINKING_END]
    chat_messages = [message for message in messages if message.get("role") == "assistant" and message.get("status") == GlobalMessageStatus.STOP and (message.get("content") or "").strip()]

    assert reason_messages, "开启 thinking 后未收到 reason 消息"
    assert any((message.get("content") or "").strip() for message in reason_messages)
    assert chat_messages, "未收到最终 assistant 文本"
    assert any((message.get("content") or "").strip() for message in chat_messages)


async def test_deepseek_normal_message(client, settings, tmp_path):
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "deepseek-normal-test-" + uuid4().hex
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
            model="deepseek-chat",
            temperature=0,
            api_key=key,
        ),
        tools=[],
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content="请只回复 收到",
            )
        ],
    )

    client_id = "client-" + uuid4().hex
    sub_id = "sub-" + uuid4().hex
    headers = {"X-Client-ID": client_id}

    messages: list[dict] = []
    response = await cloud.events.subscribe(headers=headers)
    assert response.status_code == 200
    try:
        lines = response.aiter_lines()
        event, connected = await _read_event(lines)
        assert event == "connected"
        assert connected["client_id"] == client_id

        submitted: BaseResponse = await cloud.events.submit(sub_id, session_id, body,headers=headers)
        assert submitted.code == 200

        async with asyncio.timeout(180):
            while True:
                event, payload = await _read_event(lines)
                if event == "heartbeat":
                    continue

                print(f"\nevent:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
                assert not payload.get("error"), "对话执行失败"
                messages.extend(message for message in payload.get("messages") or [] if isinstance(message, dict))
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break
    finally:
        await response.aclose()

    assert any(message.get("role") == "assistant" and (message.get("content") or "").strip() for message in messages), "没有收到最终 assistant 文本"


async def test_deepseek_single_tool_call(client, settings, tmp_path):
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "deepseek-single-tool-test-" + uuid4().hex
    workspace = await _create_workspace(cloud, name, str(tmp_path))
    session_id = "session-" + uuid4().hex
    await _create_session(cloud, workspace.id, session_id, name)

    tools = [
        ToolDefinition(
            name="read_file",
            location="remote",
            description="读取工作区文件",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
    ]
    body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        workspace_id=workspace.id,
        session_id=session_id,
        session_title=name,
        llm=LLMParamRequest(
            provider="deepseek",
            model="deepseek-flash",
            temperature=1,
            api_key=key,
        ),
        tools=tools,
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content="必须调用 read_file 读取 hello.txt，path 参数使用 hello.txt，不要直接回答。",
            )
        ],
    )

    client_id = "client-" + uuid4().hex
    sub_id = "sub-" + uuid4().hex
    headers = {"X-Client-ID": client_id}

    tool_event: LoopEvent | None = None
    response = await cloud.events.subscribe(headers=headers)
    assert response.status_code == 200
    try:
        lines = response.aiter_lines()
        event, connected = await _read_event(lines)
        assert event == "connected"
        assert connected["client_id"] == client_id

        submitted: BaseResponse = await cloud.events.submit(sub_id, session_id, body, headers=headers)
        assert submitted.code == 200

        async with asyncio.timeout(180):
            while True:
                event, payload = await _read_event(lines)
                if event == "heartbeat":
                    continue

                print(f"\nevent:{event} \ndata:{json.dumps(payload, ensure_ascii=False)}")
                current = LoopEvent.model_validate(payload)
                assert not current.error, "工具调用执行失败"
                if event == GlobalMessageStatus.TOOL_CALLING.value:
                    tool_event = current
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break
    finally:
        await response.aclose()

    assert tool_event is not None, "没有收到工具调用消息"
    calls = tool_event.remote_tool_calls or []
    assert len(calls) == 1, f"期望单个工具调用，实际 {len(calls)} 个"
    assert calls[0].name == "read_file"
    assert calls[0].arguments.get("path") == "hello.txt"


async def test_deepseek_multiple_tool_calls(client, settings, tmp_path):
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "deepseek-multi-tool-test-" + uuid4().hex
    workspace = await _create_workspace(cloud, name, str(tmp_path))
    session_id = "session-" + uuid4().hex
    await _create_session(cloud, workspace.id, session_id, name)

    tools = [
        ToolDefinition(
            name="read_file",
            location="remote",
            description="读取工作区文件",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
        ToolDefinition(
            name="get_client_info",
            location="remote",
            description="获取客户端信息",
            parameters={
                "type": "object",
                "properties": {},
                "required": [],
            },
        ),
    ]
    body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        workspace_id=workspace.id,
        session_id=session_id,
        session_title=name,
        llm=LLMParamRequest(
            provider="deepseek",
            model="deepseek-flash",
            temperature=1,
            api_key=key,
            thinking_level="high",
        ),
        tools=tools,
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content=("必须同时调用 read_file 和 get_client_info，且必须在同一轮调用：read_file 的 path 使用 hello.txt，get_client_info 无参数。不要分轮，不要只调用其中一个。"),
            )
        ],
    )

    client_id = "client-" + uuid4().hex
    sub_id = "sub-" + uuid4().hex
    headers = {"X-Client-ID": client_id}

    tool_event: LoopEvent | None = None
    response = await cloud.events.subscribe(headers=headers)
    assert response.status_code == 200
    try:
        lines = response.aiter_lines()
        event, connected = await _read_event(lines)
        assert event == "connected"
        assert connected["client_id"] == client_id

        submitted: BaseResponse = await cloud.events.submit(sub_id, session_id, body, headers=headers)
        assert submitted.code == 200

        async with asyncio.timeout(180):
            while True:
                event, payload = await _read_event(lines)
                if event == "heartbeat":
                    continue
                print(f"\nevent:{event} \ndata:{json.dumps(payload, ensure_ascii=False)}")
                current = LoopEvent.model_validate(payload)
                assert not current.error, "工具调用执行失败"
                if event == GlobalMessageStatus.TOOL_CALLING.value:
                    tool_event = current
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break
    finally:
        await response.aclose()

    assert tool_event is not None, "没有收到工具调用消息"
    calls = tool_event.remote_tool_calls or []
    assert len(calls) == 2, f"期望同一轮调用两个工具，实际 {len(calls)} 个"
    assert {call.name for call in calls} == {"read_file", "get_client_info"}


async def test_deepseek_tool_execution(client, settings, tmp_path):
    """工具调用后提交执行结果，验证第二轮 SSE 返回最终回答。"""
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "deepseek-tool-exec-test-" + uuid4().hex
    workspace = await _create_workspace(cloud, name, str(tmp_path))
    session_id = "session-" + uuid4().hex
    await _create_session(cloud, workspace.id, session_id, name)

    tools = [
        ToolDefinition(
            name="read_file",
            location="remote",
            description="读取工作区文件",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
    ]
    body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        workspace_id=workspace.id,
        session_id=session_id,
        session_title=name,
        llm=LLMParamRequest(
            provider="deepseek",
            model="deepseek-flash",
            temperature=1,
            api_key=key,
            thinking_level="high",
        ),
        tools=tools,
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content="必须调用 read_file 读取 hello.txt，path 参数使用 hello.txt；收到结果后原样返回文件内容中的标记。",
            )
        ],
    )

    client_id = "client-" + uuid4().hex
    sub_id = "sub-" + uuid4().hex
    headers = {"X-Client-ID": client_id}

    tool_result = json.dumps({"content": "DEEPSEEK_TOOL_EXECUTED_OK"}, ensure_ascii=False)

    async with asyncio.timeout(300):
        response = await cloud.events.subscribe(headers=headers)
        assert response.status_code == 200
        try:
            lines = response.aiter_lines()
            event, connected = await _read_event(lines)
            assert event == "connected"
            assert connected["client_id"] == client_id

            submitted: BaseResponse = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            tool_event: LoopEvent | None = None
            while True:
                event, payload = await _read_event(lines)
                if event == "heartbeat":
                    continue
                print(f"\nevent:{event}\ndata:\n{json.dumps(payload, ensure_ascii=False)}")

                current = LoopEvent.model_validate(payload)
                assert not current.error, "工具调用执行失败"

                if event == GlobalMessageStatus.TOOL_CALLING.value:
                    tool_event = current

                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

            assert tool_event is not None
            calls = tool_event.remote_tool_calls or []
            assert calls, "没有返回 remote_tool_calls"
            call = calls[0]
            assert call.name == "read_file"
            assert call.arguments.get("path") == "hello.txt"

            body.messages = [
                Message(
                    id=str(time.time_ns() // 1000 + 1),
                    role=GlobalMessageRole.TOOL,
                    status=GlobalMessageStatus.TOOL_CALLED,
                    tool_call_id=call.id,
                    content=tool_result,
                )
            ]
            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            final_content = ""
            while True:
                event, payload = await _read_event(lines)
                if event == "heartbeat":
                    continue
                print(f"\n2 event:{event}\ndata:\n{json.dumps(payload, ensure_ascii=False)}")
                loop_event = LoopEvent.model_validate(payload)
                assert not loop_event.error, "工具结果提交失败"
                for message in loop_event.messages or []:
                    if message.role == GlobalMessageRole.ASSISTANT and message.content:
                        final_content = message.content
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

            assert "DEEPSEEK_TOOL_EXECUTED_OK" in final_content
        finally:
            await response.aclose()


async def test_deepseek_two_tools_execution(client, settings, tmp_path):
    """同一轮工具调用中并行调用两个工具，提交两条结果后返回最终回答。"""
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "openai-two-tools-test-" + uuid4().hex
    workspace = await _create_workspace(cloud, name, str(tmp_path))
    session_id = "session-" + uuid4().hex
    await _create_session(cloud, workspace.id, session_id, name)

    tools = [
        ToolDefinition(
            name="read_file",
            location="remote",
            description="读取工作区文件",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
        ToolDefinition(
            name="get_client_info",
            location="remote",
            description="获取客户端信息",
            parameters={
                "type": "object",
                "properties": {},
                "required": [],
            },
        ),
    ]
    body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        workspace_id=workspace.id,
        session_id=session_id,
        session_title=name,
        llm=LLMParamRequest(
            provider="deepseek",
            model="deepseek-flash",
            temperature=1,
            api_key=key,
            thinking_level="high",
        ),
        tools=tools,
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content=(
                    "必须同时调用 read_file 和 get_client_info 两个工具："
                    "read_file 的 path 使用 hello.txt；get_client_info 无参数。"
                    "两个工具必须在同一轮调用，不要分轮，不要只调用其中一个。"
                    "收到两个结果后原样返回两个标记，不要省略。"
                ),
            )
        ],
    )

    client_id = "client-" + uuid4().hex
    sub_id = "sub-" + uuid4().hex
    headers = {"X-Client-ID": client_id}

    marker_a = "DEEPSEEK_TOOL_A_OK"
    marker_b = "DEEPSEEK_TOOL_B_OK"
    tool_results = {
        "read_file": json.dumps({"content": marker_a}, ensure_ascii=False),
        "get_client_info": json.dumps({"marker": marker_b}, ensure_ascii=False),
    }

    async with asyncio.timeout(300):
        response = await cloud.events.subscribe(headers=headers)
        assert response.status_code == 200
        try:
            lines = response.aiter_lines()
            event, connected = await _read_event(lines)
            assert event == "connected"
            assert connected["client_id"] == client_id

            submitted: BaseResponse = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            tool_event: LoopEvent | None = None
            while True:
                event, payload = await _read_event(lines)
                print(f"\nevent:{event}\ndata:{json.dumps(payload, ensure_ascii=False)}")
                if event == "heartbeat":
                    continue
                current = LoopEvent.model_validate(payload)
                assert not current.error, "工具调用执行失败"
                if event == GlobalMessageStatus.TOOL_CALLING.value:
                    tool_event = current
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

            assert tool_event is not None
            calls = tool_event.remote_tool_calls or []
            assert len(calls) == 2, f"期望同一轮调用两个工具，实际 {len(calls)} 个"
            names = {call.name for call in calls}
            assert names == {"read_file", "get_client_info"}

            body.messages = [
                Message(
                    id=str(time.time_ns() // 1000 + index),
                    role=GlobalMessageRole.TOOL,
                    status=GlobalMessageStatus.TOOL_CALLED,
                    tool_call_id=call.id,
                    content=tool_results[call.name],
                    parent_message_id=tool_event.messages[-1].id,
                )
                for index, call in enumerate(calls)
            ]

            body.parent_message_id = tool_event.messages[-1].id

            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            final_content = ""
            while True:
                event, payload = await _read_event(lines)
                print(f"\n2 event:{event}\ndata:{json.dumps(payload, ensure_ascii=False)}")
                if event == "heartbeat":
                    continue
                loop_event = LoopEvent.model_validate(payload)
                assert not loop_event.error, "工具结果提交失败"
                for message in loop_event.messages or []:
                    if message.role == GlobalMessageRole.ASSISTANT and message.content:
                        final_content = message.content
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

            assert marker_a in final_content
            assert marker_b in final_content
        finally:
            await response.aclose()


async def test_deepseek_stop_message(client, settings, tmp_path):
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "deepseek-normal-test-" + uuid4().hex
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
            model="deepseek-chat",
            temperature=0,
            api_key=key,
            thinking_level="low"
        ),
        tools=[],
        messages=[
            Message(
                id=uuid_str(),
                role=GlobalMessageRole.USER,
                content="请从1数数100",
            )
        ],
    )

    client_id = "client-" + uuid4().hex
    sub_id = "sub-" + uuid4().hex
    headers = {"X-Client-ID": client_id}

    response = await cloud.events.subscribe(headers=headers)
    assert response.status_code == 200
    try:
        lines = response.aiter_lines()
        event, connected = await _read_event(lines)
        assert event == "connected"
        assert connected["client_id"] == client_id

        submitted: BaseResponse = await cloud.events.submit(sub_id, session_id, body,
                                                            headers=headers)
        assert submitted.code == 200

        stop_event: LoopEvent | None = None
        count = 0
        async with asyncio.timeout(180):
            while True:
                event, payload = await _read_event(lines)
                if event == "heartbeat":
                    continue

                count += 1
                if count == 50:
                    await cloud.events.stop(session_id, headers=headers)

                print(f"\nevent:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")

                current = LoopEvent.model_validate(payload)

                if event == GlobalMessageStatus.STOP.value:
                    stop_event = current

                if event == GlobalMessageStatus.DONE.value:
                    break

        assert stop_event
        assert "100" not in (stop_event.messages[-1].content or "")
    finally:
        await response.aclose()


async def test_deepseek_stop_tool(client, settings, tmp_path):
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "deepseek-single-tool-test-" + uuid4().hex
    workspace = await _create_workspace(cloud, name, str(tmp_path))
    session_id = "session-" + uuid4().hex
    await _create_session(cloud, workspace.id, session_id, name)

    tools = [
        ToolDefinition(
            name="read_file",
            location="remote",
            description="读取工作区文件",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
    ]
    body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        workspace_id=workspace.id,
        session_id=session_id,
        session_title=name,
        llm=LLMParamRequest(
            provider="deepseek",
            model="deepseek-flash",
            temperature=1,
            api_key=key,
            thinking_level="low"
        ),
        tools=tools,
        messages=[
            Message(
                id=uuid_str(),
                role=GlobalMessageRole.USER,
                content="必须调用 read_file 读取 hello.txt，path 参数使用 hello.txt，不要直接回答。",
            )
        ],
    )

    client_id = "client-" + uuid4().hex
    sub_id = "sub-" + uuid4().hex
    headers = {"X-Client-ID": client_id}

    response = await cloud.events.subscribe(headers=headers)
    assert response.status_code == 200
    try:
        lines = response.aiter_lines()
        event, connected = await _read_event(lines)
        assert event == "connected"
        assert connected["client_id"] == client_id

        submitted: BaseResponse = await cloud.events.submit(sub_id, session_id, body, headers=headers)
        assert submitted.code == 200

        await cloud.events.stop(session_id, headers=headers)

        tool_event: LoopEvent | None = None
        async with asyncio.timeout(180):
            while True:
                event, payload = await _read_event(lines)

                if event == "heartbeat":
                    continue

                print(f"\nevent:{event} \ndata:{json.dumps(payload, ensure_ascii=False)}")
                current = LoopEvent.model_validate(payload)
                if event == GlobalMessageStatus.STOP.value:
                    tool_event = current

                if event == GlobalMessageStatus.DONE.value:
                    break

            assert tool_event
            assert tool_event.tool_calls is None

            body.messages = [Message(
                id=uuid_str(),
                role=GlobalMessageRole.USER,
                content="重新调用 read_file 读取 hello.txt，path 参数使用 hello.txt，不要直接回答。",
            )]

            submitted2: BaseResponse = await cloud.events.submit(sub_id, session_id, body,
                                                                headers=headers)
            assert submitted2.code == 200

            tool_event2: LoopEvent | None = None
            while True:
                event, payload = await _read_event(lines)

                if event == "heartbeat":
                    continue

                print(f"\n2 event:{event} \ndata:{json.dumps(payload, ensure_ascii=False)}")
                current = LoopEvent.model_validate(payload)
                if event == GlobalMessageStatus.TOOL_CALLING.value:
                    tool_event2 = current

                if event == GlobalMessageStatus.DONE.value:
                    break

            assert tool_event2
            assert tool_event2.tool_calls

    finally:
        await response.aclose()




async def test_deepseek_chat_complete_normal_message(client, settings, tmp_path):
    """非流式 chat_complete 应同步返回完整的 assistant 消息。"""
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "deepseek-complete-normal-test-" + uuid4().hex
    workspace = await _create_workspace(cloud, name, str(tmp_path))
    session_id = "session-" + uuid4().hex
    await _create_session(cloud, workspace.id, session_id, name)

    prompt = "请只回复 收到"
    body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        workspace_id=workspace.id,
        session_id=session_id,
        session_title=name,
        llm=LLMParamRequest(
            provider="deepseek",
            model="deepseek-chat",
            temperature=0,
            api_key=key,
        ),
        tools=[],
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content=prompt,
            )
        ],
    )

    response = await cloud.complete.chat_complete(
        "client-" + uuid4().hex,
        session_id,
        body,
    )

    print(f"\ndata:\n{response.model_dump_json(ensure_ascii=False)}")

    assert response.code == 200, f"chat_complete 返回失败: {response.msg}"
    assert isinstance(response.data, LoopEvent)
    event = response.data
    assert not event.error, "chat_complete 返回错误事件"
    assert event.summary is True, "非流式完成事件应包含汇总消息"
    assert event.session_id == session_id
    assert event.messages, "未返回消息列表"

    user_messages = [message for message in event.messages if message.role == GlobalMessageRole.USER]
    assistant_messages = [message for message in event.messages if message.role == GlobalMessageRole.ASSISTANT]
    assert any(message.content == prompt for message in user_messages)
    assert assistant_messages, "未返回 assistant 消息"
    final_message = assistant_messages[-1]
    assert final_message.status == GlobalMessageStatus.STOP
    assert (final_message.content or "").strip(), "未收到最终 assistant 文本"
    assert event.last_message_event == GlobalMessageStatus.STOP


async def test_deepseek_chat_complete_tool_call(client, settings, tmp_path):
    """非流式 chat_complete 在模型调用远程工具时应返回待执行的工具调用。"""
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "deepseek-complete-tool-test-" + uuid4().hex
    workspace = await _create_workspace(cloud, name, str(tmp_path))
    session_id = "session-" + uuid4().hex
    await _create_session(cloud, workspace.id, session_id, name)

    tools = [
        ToolDefinition(
            name="read_file",
            location="remote",
            description="读取工作区文件",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
    ]
    body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        workspace_id=workspace.id,
        session_id=session_id,
        session_title=name,
        llm=LLMParamRequest(
            provider="deepseek",
            model="deepseek-flash",
            temperature=1,
            api_key=key,
        ),
        tools=tools,
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content="必须调用 read_file 读取 hello.txt，path 参数使用 hello.txt，不要直接回答。",
            )
        ],
    )

    response = await cloud.complete.chat_complete(
        "client-" + uuid4().hex,
        session_id,
        body,
    )

    print(f"\ndata:\n{response.model_dump_json(ensure_ascii=False)}")

    assert response.code == 200, f"chat_complete 返回失败: {response.msg}"
    assert isinstance(response.data, LoopEvent)
    event = response.data
    assert not event.error, "chat_complete 返回错误事件"
    assert event.session_id == session_id
    assert event.last_message_event == GlobalMessageStatus.STOP

    calls = event.remote_tool_calls or []
    assert len(calls) == 1, f"期望单个远程工具调用，实际 {len(calls)} 个"
    assert calls[0].name == "read_file"
    assert calls[0].arguments.get("path") == "hello.txt"
    assert event.tool_calls, "返回事件缺少 tool_calls"


async def test_deepseek_chat_complete_duplicate_message(client, settings, tmp_path):
    """重复提交同一消息 ID 时，chat_complete 应返回 not new 失败响应。"""
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")

    cloud = _cloud(client)
    name = "deepseek-complete-duplicate-test-" + uuid4().hex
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
            model="deepseek-chat",
            temperature=0,
            api_key=key,
        ),
        tools=[],
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content="请只回复 收到",
            )
        ],
    )

    first = await cloud.complete.chat_complete(
        "client-" + uuid4().hex,
        session_id,
        body,
    )

    print(f"\ndata:\n{first.model_dump_json(ensure_ascii=False)}")
    assert first.code == 200, f"首次 chat_complete 失败: {first.msg}"

    duplicate = await cloud.complete.chat_complete(
        "client-" + uuid4().hex,
        session_id,
        body,
    )
    print(f"\n2 data:\n{duplicate.model_dump_json(ensure_ascii=False)}")
    assert duplicate.code != 200
    assert duplicate.data is None
    assert "not new" in (duplicate.msg or "")
