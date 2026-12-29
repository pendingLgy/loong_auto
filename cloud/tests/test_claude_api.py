"""Claude API 集成测试。

通过真实 cloud HTTP 接口通过真实 cloud HTTP 接口验证普通消息、工具调用与工具执行。
运行前需启动 cloud 服务并配置 ANTHROPIC_API_KEY。

运行：python -m pytest cloud/tests/test_claude_api.py -v -s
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


async def test_claude_normal_message(client, settings, tmp_path):
    key = settings("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 ANTHROPIC_API_KEY")

    cloud = _cloud(client)
    name = "claude-api-test-" + uuid4().hex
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
            provider="anthropic",
            model="claude-fable-5-2",
            temperature=1,
            url="https://api.gptsapi.net",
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

    async with asyncio.timeout(45):
        response = await cloud.events.subscribe(headers=headers)
        assert response.status_code == 200
        try:
            lines = response.aiter_lines()
            event, connected = await _read_event(lines)
            assert event == "connected"
            assert connected["client_id"] == client_id

            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            events: list[tuple[str, dict]] = []
            async with asyncio.timeout(180):
                while True:
                    event, payload = await _read_event(lines)
                    print(f"\nevent:{event} data:\n{json.dumps(payload, ensure_ascii=False)}")
                    events.append((event, payload))
                    if event == GlobalMessageStatus.ALL_MESSAGES.value:
                        break
        finally:
            await response.aclose()

        assert all(not payload.get("error") for _, payload in events), "对话执行失败"
        messages = [message for _, payload in events for message in payload.get("messages") or [] if isinstance(message, dict)]
        assert any(message.get("role") == "assistant" and (message.get("content") or "").strip() for message in messages), "没有收到最终 assistant 文本"


async def test_claude_thinking_normal_message(client, settings, tmp_path):
    key = settings("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 ANTHROPIC_API_KEY")

    cloud = _cloud(client)
    name = "claude-api-test-" + uuid4().hex
    workspace = await _create_workspace(cloud, name, str(tmp_path))
    session_id = "session-" + uuid4().hex
    await _create_session(cloud, workspace.id, session_id, name)

    body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        workspace_id=workspace.id,
        session_id=session_id,
        session_title=name,
        llm=LLMParamRequest(provider="anthropic", model="claude-fable-5-2", temperature=1, url="https://api.gptsapi.net", api_key=key, thinking_level="high"),
        tools=[],
        messages=[
            Message(
                id=str(time.time_ns() // 1000),
                role=GlobalMessageRole.USER,
                content="请解决以下约束规划问题，并在给出最终答案前逐条核验所有条件：\n甲、乙、丙、丁、戊五人分别来自北京、上海、广州、深圳、杭州（顺序打乱），且各自从事工程师、医生、教师、律师、设计师五种不同职业。\n已知：\n1. 甲既不是北京人，也不是工程师，且不与设计师同城；\n2. 乙的职业既不是医生也不是律师，来自上海或广州，且不是杭州人；\n3. 丙来自深圳，既不是教师也不是设计师；\n4. 丁是律师，但不是北京人，也不是广州人；\n5. 来自杭州的人不是教师；\n6. 工程师来自北京或上海；\n7. 如果乙来自上海，那么戊必须是医生。\n请推出每个人对应的城市与职业。",
            )
        ],
    )

    client_id = "client-" + uuid4().hex
    sub_id = "sub-" + uuid4().hex
    headers = {"X-Client-ID": client_id}

    async with asyncio.timeout(180):
        response = await cloud.events.subscribe(headers=headers)
        assert response.status_code == 200
        try:
            lines = response.aiter_lines()
            event, connected = await _read_event(lines)
            assert event == "connected"
            assert connected["client_id"] == client_id

            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            events: list[tuple[str, dict]] = []
            while True:
                event, payload = await _read_event(lines)
                print(f"\nevent:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
                events.append((event, payload))
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

            body.messages.append(
                Message(
                    id=str(time.time_ns() // 1000),
                    role=GlobalMessageRole.USER,
                    content="收到了",
                )
            )

            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200
            while True:
                event, payload = await _read_event(lines)
                print(f"\n2 event:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
                events.append((event, payload))
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

            body.messages.append(
                Message(
                    id=str(time.time_ns() // 1000),
                    role=GlobalMessageRole.USER,
                    content="休息吧",
                )
            )

            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200
            while True:
                event, payload = await _read_event(lines)
                print(f"\n3 event:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
                events.append((event, payload))
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

        finally:
            await response.aclose()

        assert all(not payload.get("error") for _, payload in events), "对话执行失败"
        messages = [message for _, payload in events for message in payload.get("messages") or [] if isinstance(message, dict)]
        assert any(message.get("role") == "assistant" and (message.get("content") or "").strip() for message in messages), "没有收到最终 assistant 文本"


async def test_claude_tool_call_message(client, settings, tmp_path):
    key = settings("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 ANTHROPIC_API_KEY")

    cloud = _cloud(client)
    name = "claude-tool-api-test-" + uuid4().hex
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
            provider="anthropic",
            model="claude-fable-5-2",
            temperature=1,
            url="https://api.gptsapi.net",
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

    async with asyncio.timeout(45):
        response = await cloud.events.subscribe(headers=headers)
        assert response.status_code == 200
        try:
            lines = response.aiter_lines()
            event, connected = await _read_event(lines)
            assert event == "connected"
            assert connected["client_id"] == client_id

            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            events: list[tuple[str, dict]] = []
            async with asyncio.timeout(180):
                while True:
                    event, payload = await _read_event(lines)
                    events.append((event, payload))
                    print(f"\nevent:{event} \n data:\n{json.dumps(payload, ensure_ascii=False)}")
                    if event == GlobalMessageStatus.ALL_MESSAGES.value:
                        break
        finally:
            await response.aclose()

        assert all(not payload.get("error") for _, payload in events), "对话执行失败"
        messages = [message for _, payload in events for message in payload.get("messages") or [] if isinstance(message, dict)]
        tool_messages = [message for message in messages if message.get("status") == "tool_calling" and message.get("tool_calls")]
        assert tool_messages, "没有收到工具调用消息"
        calls = [call for message in tool_messages for call in (message.get("tool_calls") or [])]
        assert any(call.get("name") == "read_file" for call in calls)


async def test_claude_tool_execution(client, settings, tmp_path):
    """工具调用后提交执行结果，验证第二轮 SSE 返回最终回答。"""
    key = settings("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 ANTHROPIC_API_KEY")

    cloud = _cloud(client)
    name = "claude-tool-exec-test-" + uuid4().hex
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
            provider="anthropic",
            model="claude-fable-5-2",
            temperature=1,
            url="https://api.gptsapi.net",
            api_key=key,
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

    tool_result = json.dumps({"content": "CLAUDE_TOOL_EXECUTED_OK"}, ensure_ascii=False)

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
                print(f"\nevent:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")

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
                print(f"\n2 event:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
                loop_event = LoopEvent.model_validate(payload)
                assert not loop_event.error, "工具结果提交失败"
                for message in loop_event.messages or []:
                    if message.role == GlobalMessageRole.ASSISTANT and message.content:
                        final_content = message.content
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

            assert "CLAUDE_TOOL_EXECUTED_OK" in final_content
        finally:
            await response.aclose()


async def test_claude_multiple_turn_execution(client, settings, tmp_path):
    """多轮的对话，保留最后一次thinking 消息"""
    key = settings("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 ANTHROPIC_API_KEY")

    cloud = _cloud(client)
    name = "claude-tool-exec-test-" + uuid4().hex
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
            provider="anthropic",
            model="claude-fable-5-2",
            temperature=1,
            url="https://api.gptsapi.net",
            api_key=key,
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

    tool_result = json.dumps({"content": "CLAUDE_TOOL_EXECUTED_OK"}, ensure_ascii=False)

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
                print(f"\nevent:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")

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
                print(f"\n2 event:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
                loop_event = LoopEvent.model_validate(payload)
                assert not loop_event.error, "工具结果提交失败"
                for message in loop_event.messages or []:
                    if message.role == GlobalMessageRole.ASSISTANT and message.content:
                        final_content = message.content
                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

            assert "CLAUDE_TOOL_EXECUTED_OK" in final_content

            body.messages = [
                Message(
                    id=str(time.time_ns() // 1000 + 1),
                    role=GlobalMessageRole.USER,
                    status=GlobalMessageStatus.START,
                    content="你好厉害啊",
                )
            ]
            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            while True:
                event, payload = await _read_event(lines)
                if event == "heartbeat":
                    continue
                print(f"\n3 event:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
                loop_event = LoopEvent.model_validate(payload)
                assert not loop_event.error, "消息提交失败"

                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

        finally:
            await response.aclose()


async def test_claude_two_tools_execution(client, settings, tmp_path):
    """同一轮工具调用中并行调用两个工具，提交两条结果后返回最终回答。"""
    key = settings("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 ANTHROPIC_API_KEY")

    cloud = _cloud(client)
    name = "claude-two-tools-test-" + uuid4().hex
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
            provider="anthropic",
            model="claude-fable-5-2",
            temperature=1,
            url="https://api.gptsapi.net",
            api_key=key,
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

    marker_a = "CLAUDE_TOOL_A_OK"
    marker_b = "CLAUDE_TOOL_B_OK"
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
                print(f"\nevent:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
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
                )
                for index, call in enumerate(calls)
            ]
            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200

            final_content = ""
            while True:
                event, payload = await _read_event(lines)
                print(f"\n2 event:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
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



async def test_claude_stop_normal_message(client, settings, tmp_path):
    key = settings("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 ANTHROPIC_API_KEY")

    cloud = _cloud(client)
    name = "claude-api-test-" + uuid4().hex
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
            provider="anthropic",
            model="claude-fable-5-2",
            temperature=1,
            url="https://api.gptsapi.net",
            api_key=key,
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

    async with asyncio.timeout(45):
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

            # easy question, claude response too fast
            await cloud.events.stop(session_id, headers=headers)

            stop_event: LoopEvent | None = None
            # count = 0
            async with asyncio.timeout(180):
                while True:
                    event, payload = await _read_event(lines)
                    if event == "heartbeat":
                        continue

                    # count += 1
                    # if count == 50:
                    #     await cloud.events.stop(session_id, headers=headers)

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



async def test_claude_stop_tool_call_message(client, settings, tmp_path):
    key = settings("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 ANTHROPIC_API_KEY")

    cloud = _cloud(client)
    name = "claude-tool-api-test-" + uuid4().hex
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
            provider="anthropic",
            model="claude-fable-5-2",
            temperature=1,
            url="https://api.gptsapi.net",
            api_key=key,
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

    async with asyncio.timeout(45):
        response = await cloud.events.subscribe(headers=headers)
        assert response.status_code == 200
        try:
            lines = response.aiter_lines()
            event, connected = await _read_event(lines)
            assert event == "connected"
            assert connected["client_id"] == client_id

            submitted = await cloud.events.submit(sub_id, session_id, body, headers=headers)
            assert submitted.code == 200
            await cloud.events.stop(session_id, headers=headers)
            stop_event: LoopEvent | None = None
            async with asyncio.timeout(180):
                while True:
                    event, payload = await _read_event(lines)
                    print(f"\n1 event:{event} \n data:\n{json.dumps(payload, ensure_ascii=False)}")

                    current = LoopEvent.model_validate(payload)

                    assert current.error is False

                    if event == GlobalMessageStatus.STOP.value:
                        stop_event = current

                    if event == GlobalMessageStatus.DONE.value:
                        break

                assert stop_event
                assert stop_event.tool_calls is None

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

                    print(f"\n2 event:{event} \ndata:\n{json.dumps(payload, ensure_ascii=False)}")
                    current = LoopEvent.model_validate(payload)
                    if event == GlobalMessageStatus.TOOL_CALLING.value:
                        tool_event2 = current

                    if event == GlobalMessageStatus.DONE.value:
                        break

                assert tool_event2
                assert tool_event2.tool_calls

        finally:
            await response.aclose()

