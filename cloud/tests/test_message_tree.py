"""消息树接口 HTTP 测试。

参考 test_deepseek_two_tools_execution，通过真实 cloud HTTP 服务执行一轮
双工具调用并提交工具结果，然后调用 GET /api/messages/tree 验证消息树组装。
"""

import asyncio
import json
import time
from uuid import uuid4

import pytest
from conftest import _cloud
from loong_cloud_client import CloudClient
from loong_contracts.agent.models import LoopEvent, Message, ToolDefinition
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from loong_contracts.request.session import CreateSessionRequest
from loong_contracts.request.working_directory import CreateWorkingDirectoryRequest
from loong_contracts.response import BaseResponse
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


@pytest.mark.asyncio
async def test_list_tree_message_http_returns_assembled_rows(client, settings, tmp_path):
    key = settings("DEEPSEEK_API_KEY")
    if not key:
        pytest.skip("HTTP 集成测试需要配置 DEEPSEEK_API_KEY 并启动 cloud 服务")

    cloud = _cloud(client)
    name = "tree-message-test-" + uuid4().hex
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
    marker_a = "DEEPSEEK_TOOL_A_OK"
    marker_b = "DEEPSEEK_TOOL_B_OK"
    tool_results = {
        "read_file": json.dumps({"content": marker_a}, ensure_ascii=False),
        "get_client_info": json.dumps({"marker": marker_b}, ensure_ascii=False),
    }

    async with asyncio.timeout(300):
        response = await cloud.events.subscribe(client_id)
        assert response.status_code == 200
        try:
            lines = response.aiter_lines()
            event, connected = await _read_event(lines)
            assert event == "connected"
            assert connected["client_id"] == client_id

            submitted: BaseResponse = await cloud.events.submit(client_id, session_id, body)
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
            assert {call.name for call in calls} == {"read_file", "get_client_info"}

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

            submitted = await cloud.events.submit(client_id, session_id, body)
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

    assistant = None
    for _ in range(30):
        tree = await cloud.messages.list_tree(session_id, page=1, page_size=20)

        print(f"\n{tree.model_dump_json(ensure_ascii=False)}")
        assistant = next((
            row for row in tree.rows or []
            if row.role == GlobalMessageRole.ASSISTANT.value
            and marker_a in (row.content or "")
            and marker_b in (row.content or "")
        ), None)
        if assistant is not None:
            break
        await asyncio.sleep(0.1)

    assert tree.code == 200, f"messages/tree 返回失败: {tree.msg}"
    assert tree.child == [], "tree 接口应返回已组装结果，child 应为空"
    assert assistant is not None, "未查询到包含最终回答的 assistant 消息"
    assert {call.name for call in assistant.tool_calls or []} == {"read_file", "get_client_info"}
    assert len(assistant.tool_call_messages or []) == 2, "两条工具结果应合并到 assistant.tool_call_messages"
    assert {item.tool_call_id for item in assistant.tool_call_messages} == {call.id for call in calls}
    assert all(item.approval_status == "approved" for item in assistant.tool_call_messages)
    assert all(item.run_status == "success" for item in assistant.tool_call_messages)
    assert assistant.stop_flag is True
    assert assistant.thinking_messages, "thinking 子消息应已合并到 assistant.thinking_messages"
