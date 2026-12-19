"""使用真实模型执行器验证 AgentLoop.run 的实测用例。"""

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from loong_contracts.agent.models import Message, ModelRequest, ToolDefinition
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils import uuid_util

from loong_cloud.agent import AgentLoop, LoopEvent, ModelExecutor
from loong_cloud.agent.message_handler import build_tool_call_message
from loong_cloud.agent.supply.supplier import load_supplier
from loong_cloud.config.config_model import ModelConfig


@pytest.fixture(scope="module")
def deepseek_api_key():
    path = Path(__file__).resolve().parents[1] / ".env.api_key"
    values = dotenv_values(path, interpolate=False) if path.is_file() else {}
    key = (values.get("DEEPSEEK_API_KEY") or "").strip()
    if not key:
        pytest.skip("请在 cloud/.env.api_key 中配置 DEEPSEEK_API_KEY")
    return key


@pytest.fixture
def config(deepseek_api_key):
    return ModelConfig(provider="deepseek", model="deepseek-chat", temperature=0, api_key=deepseek_api_key)


@pytest.fixture(scope="module")
def supplier_model(settings):
    supplier_path = settings("SUPPLIER_CONFIG_PATH")
    return load_supplier(supplier_path)


def _user_message(content: str) -> Message:
    return Message(
        id=uuid_util.uuid_str(),
        role=GlobalMessageRole.USER,
        content=content,
    )


def _request(
    client_id: str,
    session_id: str,
    messages: list[Message],
    tools: list[ToolDefinition] | None = None,
) -> ModelRequest:
    return ModelRequest(
        client_id=client_id,
        session_id=session_id,
        messages=messages,
        tools=tools or [],
    )


async def _run_turn(
    executor: ModelExecutor,
    config: ModelConfig,
    local_executor: dict,
    client_id: str,
    session_id: str,
    messages: list[Message],
    tools: list[ToolDefinition] | None = None,
):
    request = _request(client_id, session_id, messages, tools)
    loop = AgentLoop(executor, config, local_executor, request)
    event = await loop.run(messages)
    print("\n")
    print(json.dumps(event.model_dump(mode="json", exclude_none=True), ensure_ascii=False))
    return event


def _assistant_content(event) -> str:
    messages = [
        message for message in event.messages or []
        if message.role == GlobalMessageRole.ASSISTANT and (message.content or "").strip()
    ]
    assert messages, "assistant 未返回有效文本"
    return messages[-1].content


async def _run_sse_turn(
    executor: ModelExecutor,
    config: ModelConfig,
    local_executor: dict,
    client_id: str,
    session_id: str,
    messages: list[Message],
    tools: list[ToolDefinition] | None = None,
) -> list[LoopEvent]:
    request = _request(client_id, session_id, messages, tools)
    loop = AgentLoop(executor, config, local_executor, request)
    events: list[LoopEvent] = []
    async for frame in loop.run_sse():
        event_line, data_line, ending = frame.split("\n", 2)
        data = json.loads(data_line.removeprefix("data:").strip())
        event = LoopEvent.model_validate(data)
        assert event.error is False, "SSE 返回 error=True"
        print(f"\nSSE event:{event_line}\n{json.dumps(data, ensure_ascii=False)}", flush=True)
        events.append(event)
    return events


def _sse_summary(events: list[LoopEvent]) -> LoopEvent:
    summaries = [event for event in events if event.summary]
    assert summaries, "SSE 未返回 summary 事件"
    return summaries[-1]


class TestLoopSSE:
    async def test_live_sse_normal_conversation(self, config, supplier_model):
        """SSE 普通对话：单轮请求返回完整汇总消息。"""
        client_id = "client-" + uuid4().hex
        session_id = "session-" + uuid4().hex
        messages = [_user_message("请只回复 OK")]

        async with ModelExecutor(supplier=supplier_model) as executor:
            async with asyncio.timeout(120):
                events = await _run_sse_turn(executor, config, {}, client_id, session_id, messages)

        assert events, "SSE 未返回任何事件"
        summary = _sse_summary(events)
        assert summary.error is False
        assert summary.last_message_event == GlobalMessageStatus.ALL_MESSAGES
        assert _assistant_content(summary)

    async def test_live_sse_two_turn_conversation(self, config, supplier_model):
        """SSE 两轮对话：第二轮携带第一轮返回的 assistant 消息。"""
        client_id = "client-" + uuid4().hex
        session_id = "session-" + uuid4().hex
        messages = [_user_message("请记住数字 42，这是第一轮，只需回复“已记住”。")]

        async with ModelExecutor(supplier=supplier_model) as executor:
            async with asyncio.timeout(180):
                first_events = await _run_sse_turn(executor, config, {}, client_id, session_id, messages)
                first_summary = _sse_summary(first_events)
                assert first_summary.error is False
                first_assistant = [
                    message for message in first_summary.messages or []
                    if message.role == GlobalMessageRole.ASSISTANT and (message.content or "").strip()
                ][-1]

                messages.append(first_assistant)
                messages.append(_user_message("刚才我说的数字是多少？请只回复这个数字。"))
                second_events = await _run_sse_turn(executor, config, {}, client_id, session_id, messages)

        second_summary = _sse_summary(second_events)
        assert second_summary.error is False
        assert second_summary.last_message_event == GlobalMessageStatus.ALL_MESSAGES
        assert "42" in _assistant_content(second_summary)

    async def test_live_sse_tool_call(self, config, tmp_path, supplier_model):
        """SSE 工具调用：返回本地工具调用事件及工具执行结果。"""
        path = tmp_path / "loop-sse-tool.txt"
        path.write_text("LOONG_SSE_LOCAL_OK", encoding="utf-8")
        executed = []

        async def execute_local(call):
            assert call.name == "read_test_file"
            assert call.location == "local"
            executed.append(call.id)
            return path.read_text(encoding="utf-8")

        tools = [ToolDefinition(name="read_test_file", location="local", description="读取测试文件")]
        messages = [_user_message("必须调用 read_test_file，然后返回读到的内容，不要重复调用。")]
        client_id = "client-" + uuid4().hex
        session_id = "session-" + uuid4().hex

        async with ModelExecutor(supplier=supplier_model) as executor:
            async with asyncio.timeout(120):
                events = await _run_sse_turn(
                    executor,
                    config,
                    {"read_test_file": execute_local},
                    client_id,
                    session_id,
                    messages,
                    tools,
                )

        tool_event = next((event for event in events if event.last_message_event == GlobalMessageStatus.TOOL_CALLING), None)
        assert tool_event is not None, "SSE 未返回工具调用事件"
        assert tool_event.messages and tool_event.messages[0].tool_calls
        assert tool_event.messages[0].tool_calls[0].name == "read_test_file"
        assert executed

        summary = _sse_summary(events)
        assert any(
            message.role == GlobalMessageRole.TOOL and message.content == "LOONG_SSE_LOCAL_OK"
            for message in summary.messages or []
        )

    async def test_live_sse_tool_call_multi_turn_conversation(self, config, supplier_model):
        """SSE 工具调用多轮对话：远程工具结果提交后返回最终回答。"""
        executed = []

        async def execute_local(call):
            pytest.fail("远程工具不应进入本地执行函数")

        async def execute_remote(call):
            assert call.location == "remote"
            assert call.name == "get_client_info"
            await asyncio.sleep(0)
            executed.append(call.id)
            return {"marker": "LOONG_SSE_REMOTE_OK", "client": "test-client"}

        tools = [ToolDefinition(name="get_client_info", location="remote", description="获取客户端提供的信息")]
        messages = [_user_message("必须调用 get_client_info，拿到结果后返回其中的标记，不要重复调用。")]
        client_id = "client-" + uuid4().hex
        session_id = "session-" + uuid4().hex

        async with ModelExecutor(supplier=supplier_model) as executor:
            async with asyncio.timeout(180):
                first_events = await _run_sse_turn(
                    executor,
                    config,
                    {"read_test_file": execute_local},
                    client_id,
                    session_id,
                    messages,
                    tools,
                )
                tool_event = next(
                    (event for event in first_events if event.last_message_event == GlobalMessageStatus.TOOL_CALLING),
                    None,
                )
                assert tool_event is not None, "第一轮 SSE 未返回工具调用事件"
                assert tool_event.remote_tool_calls, "第一轮 SSE 未返回远程工具调用"

                messages.extend(tool_event.messages or [])
                tool_call_messages = list(tool_event.tool_call_messages or [])
                for call in tool_event.remote_tool_calls:
                    result = await execute_remote(call)
                    tool_call_messages.append(
                        Message(
                            id=uuid_util.uuid_str(),
                            provider="deepseek",
                            role=GlobalMessageRole.TOOL,
                            status=GlobalMessageStatus.TOOL_CALLED,
                            tool_call_id=call.id,
                            content=json.dumps(result, ensure_ascii=False),
                        )
                    )

                next_messages = build_tool_call_message(messages, tool_call_messages, tool_event.tool_calls)
                second_events = await _run_sse_turn(
                    executor,
                    config,
                    {"read_test_file": execute_local},
                    client_id,
                    session_id,
                    next_messages,
                    tools,
                )

        second_summary = _sse_summary(second_events)
        assert second_summary.error is False
        assert executed
        assert "LOONG_SSE_REMOTE_OK" in _assistant_content(second_summary)


class TestLoopRun:
    async def test_live_normal_conversation(self, config, supplier_model):
        """普通对话：单轮用户消息直接返回 assistant 回复。"""
        client_id = "client-" + uuid4().hex
        session_id = "session-" + uuid4().hex
        messages = [_user_message("请只回复 OK")]

        async with ModelExecutor(supplier=supplier_model) as executor:
            async with asyncio.timeout(120):
                event = await _run_turn(executor, config, {}, client_id, session_id, messages)

        assert event.error is False
        assert event.summary is True
        assert event.last_message_event == GlobalMessageStatus.STOP
        assert _assistant_content(event)

    async def test_live_two_turn_conversation(self, config, supplier_model):
        """两轮对话：第二轮请求携带第一轮 USER 和 ASSISTANT 消息历史。"""
        client_id = "client-" + uuid4().hex
        session_id = "session-" + uuid4().hex
        messages = [_user_message("请记住数字 42，这是第一轮，只需回复“已记住”。")]

        async with ModelExecutor(supplier=supplier_model) as executor:
            async with asyncio.timeout(180):
                first = await _run_turn(executor, config, {}, client_id, session_id, messages)
                assert first.error is False
                assert first.summary is True
                assert _assistant_content(first)

                messages.append(first.messages[-1])
                messages.append(_user_message("刚才我说的数字是多少？请只回复这个数字。"))

                second = await _run_turn(executor, config, {}, client_id, session_id, messages)

        assert second.error is False
        assert second.summary is True
        assert second.last_message_event == GlobalMessageStatus.STOP
        assert "42" in _assistant_content(second)

    async def test_live_tool_call(self, config, tmp_path, supplier_model):
        """工具调用：模型触发本地工具，AgentLoop.run 返回执行结果。"""
        path = tmp_path / "loop-tool.txt"
        path.write_text("LOONG_LOOP_LOCAL_OK", encoding="utf-8")
        executed = []

        async def execute_local(call):
            assert call.name == "read_test_file"
            assert call.location == "local"
            executed.append(call.id)
            return path.read_text(encoding="utf-8")

        tools = [ToolDefinition(name="read_test_file", location="local", description="读取测试文件")]
        messages = [_user_message("必须调用 read_test_file，然后返回读到的内容，不要重复调用。")]
        client_id = "client-" + uuid4().hex
        session_id = "session-" + uuid4().hex

        async with ModelExecutor(supplier=supplier_model) as executor:
            async with asyncio.timeout(120):
                event = await _run_turn(
                    executor,
                    config,
                    {"read_test_file": execute_local},
                    client_id,
                    session_id,
                    messages,
                    tools,
                )

        assert event.error is False
        assert event.summary is True
        assert event.tool_calls, "模型未触发工具调用"
        assert event.tool_call_messages, "未返回工具执行结果"
        assert event.tool_call_messages[0].content == "LOONG_LOOP_LOCAL_OK"
        assert executed

    async def test_live_tool_call_multi_turn_conversation(self, config, supplier_model):
        """工具调用多轮对话：执行远程工具后把结果提交给下一轮模型。"""
        executed = []

        async def execute_local(call):
            pytest.fail("远程工具不应进入本地执行函数")

        async def execute_remote(call):
            assert call.location == "remote"
            assert call.name == "get_client_info"
            await asyncio.sleep(0)
            executed.append(call.id)
            return {"marker": "LOONG_LOOP_REMOTE_OK", "client": "test-client"}

        tools = [ToolDefinition(name="get_client_info", location="remote", description="获取客户端提供的信息")]
        messages = [_user_message("必须调用 get_client_info，拿到结果后返回其中的标记，不要重复调用。")]
        client_id = "client-" + uuid4().hex
        session_id = "session-" + uuid4().hex

        async with ModelExecutor(supplier=supplier_model) as executor:
            async with asyncio.timeout(180):
                first = await _run_turn(
                    executor,
                    config,
                    {"read_test_file": execute_local},
                    client_id,
                    session_id,
                    messages,
                    tools,
                )
                assert first.error is False
                assert first.remote_tool_calls, "第一轮未返回远程工具调用"

                tool_call_messages = list(first.tool_call_messages or [])
                for call in first.remote_tool_calls:
                    result = await execute_remote(call)
                    tool_call_messages.append(
                        Message(
                            id=uuid_util.uuid_str(),
                            role=GlobalMessageRole.TOOL,
                            status=GlobalMessageStatus.TOOL_CALLED,
                            tool_call_id=call.id,
                            content=json.dumps(result, ensure_ascii=False),
                        )
                    )

                first.tool_call_messages = tool_call_messages
                next_messages = build_tool_call_message(first.messages or [], first.tool_call_messages, first.tool_calls)
                second = await _run_turn(
                    executor,
                    config,
                    {"read_test_file": execute_local},
                    client_id,
                    session_id,
                    next_messages,
                    tools,
                )

        assert second.error is False
        assert second.summary is True
        assert second.last_message_event == GlobalMessageStatus.STOP
        assert executed
        assert "LOONG_LOOP_REMOTE_OK" in _assistant_content(second)
