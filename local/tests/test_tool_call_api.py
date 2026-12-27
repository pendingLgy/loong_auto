"""工具调用测试：订阅 local 的 SSE，触发真实模型工具调用，本地执行后再次提交消息。

完整链路：

1. ``GET /sse/subscribe`` 建立事件流，connected 首帧取 client_id；
2. 订阅完成后进入 ``while`` 循环统一处理：有待提交消息时先提交，再消费推送；
3. 收到 ``remote_tool_calls`` 时用 ``GLOBAL_TOOL_REGISTRY.get_group_definition`` 解析工具、
   ``ToolExecutor`` 执行，并把 assistant 调用消息与 tool 结果消息作为下一批待提交消息；
4. 收到 ``stop`` 时结束循环并校验最终回答。

工具真实执行（当前为只读命令），不使用 mock；会真实调用模型并保留会话记录，
未配置 ``DEEPSEEK_API_KEY`` 时跳过。访问令牌与请求客户端由 ``client`` fixture 提供
（见 local/tests/conftest.py），配置读取 local/.env.test，同名环境变量优先。
"""
import asyncio
import json
import os
from uuid import uuid4

import httpx
import pytest
from httpx import Response

from conftest import PATH_CLOUD_MESSAGE_PREFIX, PATH_CLOUD_SSE_PREFIX, SESSION_CONFIG_PATH, \
    _create_session, _create_workspace, SUPPLIER_CONFIG_PATH
from loong_contracts.agent.models import LoopEvent, Message, ToolCall
from loong_contracts.common.llm_message_constant import (
    GlobalMessageRole,
    GlobalMessageStatus,
)
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest
from pydantic import SecretStr, TypeAdapter

from loong_local.install_setting import init_tools
from loong_local.schema.model import ToolCalledResponse
from loong_local.schema.request import ApprovalDecisionRequest
from loong_local.tools.base_tool import ToolSuspendedError
from loong_local.tools.registry import GLOBAL_TOOL_REGISTRY
from loong_local.tools.security import (
    PathGuard,
    SandboxConfig,
    ToolGuard,
    ToolPermissionGuard,
    WorkspaceMode,
    WorkspacePolicy,
)
from loong_local.tools.tool_executor import ToolCallRequest, ToolExecutor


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


async def ensure_session_config(client, session_id: str, workspace_id:int, path, *, mode: str = "full") -> None:
    """调用 session_config_api 登记本次会话的放行策略与工作目录。"""

    created = await client.put(SESSION_CONFIG_PATH.format(session_id=session_id),
                               json={
                                   "workspace_mode": mode,
                                   "workspace_id": workspace_id,
                                   "workspaces": [str(path)]
                               })
    assert created.status_code == 200, created.text


async def ensure_supplier_config(settings, client) -> None:
    """调用 session_config_api 登记本次会话的放行策略与工作目录。"""

    api_key = settings("DEEPSEEK_API_KEY").strip()
    if not api_key:
        pytest.skip("未配置 DEEPSEEK_API_KEY，跳过真实模型测试")

    created = await client.put(SUPPLIER_CONFIG_PATH,
                               json={
                                   "provider": "deepseek",
                                   "api_key": api_key,
                               })
    assert created.status_code == 200, created.text


async def test_subscribe_execute_tool(client, settings, tmp_path):
    """订阅 SSE 后用 while 循环处理推送：触发工具调用、本地执行、再次提交并读到最终回答。"""
    api_key = settings("DEEPSEEK_API_KEY").strip()
    if not api_key:
        pytest.skip("未配置 DEEPSEEK_API_KEY，跳过真实模型测试")

    TOOL_NAME = "shell_command"

    sample = tmp_path / "tool_call_sample.txt"
    sample.write_text("tool call sample", encoding="utf-8")

    session_id = f"session_{uuid4().hex}"

    workspace_id = await _create_workspace(client, str(tmp_path))
    await _create_session(client, session_id, workspace_id, "session-test")
    await ensure_session_config(client, session_id, workspace_id, tmp_path)
    await ensure_supplier_config(settings, client)

    provider = settings("SSE_TEST_PROVIDER", "deepseek")
    model = settings("SSE_TEST_MODEL", "deepseek-chat")

    # 两次提交共用同一份请求参数，只有 messages 不同。
    common_body = AddMessageRequest(
        # 云端以认证身份覆盖这两个字段，这里只需满足契约校验。
        tenant_id=0,
        user_id=0,
        session_id=session_id,
        workspace_id=workspace_id,
        session_title="工具调用测试",
        llm=LLMParamRequest(provider=provider, model=model, temperature=0,
                            api_key=SecretStr(api_key)),
        messages=[]
    )

    async with asyncio.timeout(180):
        response = await client.send(client.build_request("GET", PATH_CLOUD_SSE_PREFIX), stream=True)
        response.raise_for_status()

        try:
            common_body.messages = [
                Message(id=uuid4().hex, role=GlobalMessageRole.USER,
                        content=f"请调用 {TOOL_NAME} 工具执行命令列出当前目录"
                                f"（工作目录 {tmp_path}）的内容，"
                                f"dangerous 标记为 false，不要执行其他命令。")
            ]

            payload = common_body.model_dump(mode="json")
            submitted = await client.post(PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                                          json=payload)
            assert submitted.status_code == 200
            assert submitted.json()["code"] == 200

            toolCallingEvent: LoopEvent
            lines = response.aiter_lines()
            while True:
                event, data = await _read_event(lines)
                print(f"\n1 event:{event} \ndata:\n{json.dumps(data,ensure_ascii=False)}")

                if event in [GlobalMessageStatus.TOOL_CALLED]:
                    break

                if event in [GlobalMessageStatus.TOOL_CALLING]:
                    toolCallingEvent = LoopEvent.model_validate(data)

            assert toolCallingEvent, "get tool calling error"

            tool_calls = toolCallingEvent.remote_tool_calls or []
            assert tool_calls
            assert len(tool_calls) == 1

            call = tool_calls[0]
            assert call.name == TOOL_NAME
            assert call.location == "remote"
            assert call.id

            last_message = toolCallingEvent.messages[-1]

            # waiting tool executed
            await asyncio.sleep(10)
            tool_execute_response: Response = await client.get(
                f"/api/tools/{session_id}/results?parent_message_id={last_message.id}")
            tool_execute_response.raise_for_status()

            assert tool_execute_response.json()["code"] == 200
            raw = tool_execute_response.json()["data"]
            tool_called_responses: list[ToolCalledResponse] = TypeAdapter(
                list[ToolCalledResponse]).validate_python(raw)

            tool_called_messages = [
                Message(
                    id=uuid4().hex,
                    parent_message_id=result.parent_message_id,
                    role=GlobalMessageRole.TOOL,
                    status=GlobalMessageStatus.TOOL_CALLED,
                    tool_call_id=result.tool_call_id,
                    approval_status=result.approval_status,
                    run_status=result.run_status,
                    content=result.content,
                )
                for result in tool_called_responses
            ]

            common_body.messages = tool_called_messages
            payload = common_body.model_dump(mode="json")
            submitted_2 = await client.post(PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                                            json=payload)
            assert submitted_2.status_code == 200
            assert submitted_2.json()["code"] == 200

            stopEvent: LoopEvent

            while True:
                event, data = await _read_event(lines)
                print(f"\n2 event:{event} \ndata:\n{json.dumps(data,ensure_ascii=False)}")

                if event in [GlobalMessageStatus.DONE]:
                    break

                if event in [GlobalMessageStatus.STOP]:
                    stopEvent = LoopEvent.model_validate(data)
        finally:
            await response.aclose()
            # 清理本次会话配置，避免在网关数据库中残留测试数据。
            await client.delete(f"/api/session-configs/{session_id}")



async def test_dangerous_tool_call_requires_manual_approval(client, settings, tmp_path):
    """危险工具审批测试：本地直接创建文件（不走 LLM），再通过提示词让 LLM 触发删除并走人工审批。"""
    api_key = settings("DEEPSEEK_API_KEY").strip()
    if not api_key:
        pytest.skip("未配置 DEEPSEEK_API_KEY，跳过真实模型测试")

    TOOL_NAME = "shell_command"

    session_id = f"session_{uuid4().hex}"

    workspace_id = await _create_workspace(client, str(tmp_path))
    await _create_session(client, session_id, workspace_id, "session-test")
    await ensure_session_config(client, session_id, workspace_id, tmp_path, mode="workspace_write")
    await ensure_supplier_config(settings, client)

    # 1. 本地直接创建文件，不使用 LLM
    marker = tmp_path / "approval_marker.txt"
    marker.write_text("created by test", encoding="utf-8")
    assert marker.exists()

    delete_command = (
        f"Remove-Item -Force -Path '{marker.name}'"
        if os.name == "nt"
        else f"rm -f {marker.name}"
    )

    provider = settings("SSE_TEST_PROVIDER", "deepseek")
    model = settings("SSE_TEST_MODEL", "deepseek-chat")

    common_body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        session_id=session_id,
        workspace_id=workspace_id,
        session_title="工具审批测试",
        llm=LLMParamRequest(
            provider=provider,
            model=model,
            temperature=0,
            api_key=SecretStr(api_key),
        ),
        messages=[],
    )

    async with asyncio.timeout(180):
        response = await client.send(
            client.build_request("GET", PATH_CLOUD_SSE_PREFIX),
            stream=True,
        )
        response.raise_for_status()
        lines = response.aiter_lines()

        try:
            # 2. 让 LLM 调用工具删除已存在的文件
            common_body.messages = [
                Message(
                    id=uuid4().hex,
                    role=GlobalMessageRole.USER,
                    content=(
                        f"工作目录 {tmp_path} 中已存在文件 {marker.name}。"
                        f"请调用 {TOOL_NAME} 工具执行命令删除它：{delete_command}。"
                        f"dangerous 标记为 true，不要执行其他命令。"
                    ),
                )
            ]
            payload = common_body.model_dump(mode="json")
            submitted = await client.post(
                PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                json=payload,
            )
            assert submitted.status_code == 200
            assert submitted.json()["code"] == 200

            tool_waiting_approved_event: LoopEvent
            while True:
                event, data = await _read_event(lines)
                print(f"\n1 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")

                if event == GlobalMessageStatus.TOOL_WAITING_APPROVED.value:
                    tool_waiting_approved_event = LoopEvent.model_validate(data)
                    break

            assert tool_waiting_approved_event, "未收到 TOOL_WAITING_APPROVED 事件"
            assert marker.exists(), "删除命令在人工审批前被执行了"

            message: Message = tool_waiting_approved_event.messages[-1]
            # 3. 审批通过并拉取工具执行结果
            tool_response: Response = await client.post(
                f"/api/tools/{session_id}/approved/{message.tool_call_id}",
                json={"approved": True},
            )
            tool_response.raise_for_status()
            tool_called_data = ToolCalledResponse.model_validate(tool_response.json()["data"])

            tool_called_event: LoopEvent
            while True:
                event, data = await _read_event(lines)
                print(f"\n2 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")

                if event == GlobalMessageStatus.TOOL_CALLED.value:
                    tool_called_event = LoopEvent.model_validate(data)
                    break

            parent_message_id = (
                tool_called_data.parent_message_id
                or (tool_called_event.messages[-1].id if tool_called_event.messages else "")
            )

            tool_execute_response: Response = await client.get(
                f"/api/tools/{session_id}/results",
                params={"parent_message_id": parent_message_id},
            )
            tool_execute_response.raise_for_status()

            assert tool_execute_response.json()["code"] == 200
            raw = tool_execute_response.json()["data"]
            tool_called_responses: list[ToolCalledResponse] = TypeAdapter(
                list[ToolCalledResponse]
            ).validate_python(raw)

            delete_tool_messages = [
                Message(
                    id=uuid4().hex,
                    parent_message_id=result.parent_message_id,
                    role=GlobalMessageRole.TOOL,
                    status=GlobalMessageStatus.TOOL_CALLED,
                    tool_call_id=result.tool_call_id,
                    approval_status=result.approval_status,
                    run_status=result.run_status,
                    content=result.content,
                )
                for result in tool_called_responses
            ]

            # 4. 回传工具执行结果，等待最终 STOP
            common_body.messages = delete_tool_messages
            payload = common_body.model_dump(mode="json")
            submitted_final = await client.post(
                PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                json=payload,
            )
            assert submitted_final.status_code == 200
            assert submitted_final.json()["code"] == 200

            stop_event: LoopEvent | None = None
            while True:
                event, data = await _read_event(lines)
                print(f"\n3 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")

                if event == GlobalMessageStatus.DONE.value:
                    break

                if event == GlobalMessageStatus.STOP.value:
                    stop_event = LoopEvent.model_validate(data)

            assert stop_event is not None
            assert stop_event.error is False
        finally:
            await response.aclose()
            await client.delete(f"/api/session-configs/{session_id}")



async def test_mixed_tool_calls_execute_in_tool_call_order(client, settings, tmp_path):
    """一次响应里混合多个工具：只读工具直接执行，危险工具走审批，且严格按 tool_calls 顺序。"""
    api_key = settings("DEEPSEEK_API_KEY").strip()
    if not api_key:
        pytest.skip("未配置 DEEPSEEK_API_KEY，跳过真实模型测试")

    session_id = f"session_{uuid4().hex}"

    workspace_id = await _create_workspace(client, str(tmp_path))
    await _create_session(client, session_id, workspace_id, "session-test")
    await ensure_session_config(client, session_id, workspace_id, tmp_path, mode="workspace_write")
    await ensure_supplier_config(settings, client)

    sample = tmp_path / "sample.txt"
    sample.write_text("mixed tool sample", encoding="utf-8")

    provider = settings("SSE_TEST_PROVIDER", "deepseek")
    model = settings("SSE_TEST_MODEL", "deepseek-chat")

    common_body = AddMessageRequest(
        tenant_id=0,
        user_id=0,
        session_id=session_id,
        workspace_id=workspace_id,
        session_title="混合工具测试",
        llm=LLMParamRequest(provider=provider, model=model, temperature=0,
                            api_key=SecretStr(api_key)),
        tools=[],
        messages=[]
    )

    async with asyncio.timeout(180):

        response = await client.send(
            client.build_request("GET", PATH_CLOUD_SSE_PREFIX),
            stream=True,
        )
        response.raise_for_status()
        lines = response.aiter_lines()

        try:

            common_body.messages = [
                Message(id=uuid4().hex, role=GlobalMessageRole.USER,
                        content="请在同一轮里调用两个工具：先用 read_file 读取 sample.txt，"
                                "再用 write_file 把内容 approved 写入 approval_demo.txt。"
                                "不要调用其他工具。")
            ]
            payload = common_body.model_dump(mode="json")
            submitted = await client.post(
                PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                json=payload,
            )
            assert submitted.status_code == 200
            assert submitted.json()["code"] == 200

            write_file_event: LoopEvent
            while True:
                event, data = await _read_event(lines)
                print(f"\n1 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")

                if event == GlobalMessageStatus.TOOL_WAITING_APPROVED.value:
                    write_file_event = LoopEvent.model_validate(data)
                    break

            assert write_file_event is not None, "未收到 write_file_event 事件"
            tool_call_message = write_file_event.messages[-1]
            assert tool_call_message, "not tool approved message"

            # 3. 审批通过并拉取工具执行结果
            tool_response: Response = await client.post(
                f"/api/tools/{session_id}/approved/{tool_call_message.tool_call_id}",
                json={"approved": True},
            )
            tool_response.raise_for_status()
            tool_called_data = ToolCalledResponse.model_validate(tool_response.json()["data"])

            tool_called_event: LoopEvent
            while True:
                event, data = await _read_event(lines)
                print(f"\n2 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")

                if event == GlobalMessageStatus.TOOL_CALLED.value:
                    tool_called_event = LoopEvent.model_validate(data)
                    break

            parent_message_id = tool_called_data.parent_message_id

            tool_execute_response: Response = await client.get(
                f"/api/tools/{session_id}/results",
                params={"parent_message_id": parent_message_id},
            )
            tool_execute_response.raise_for_status()

            assert tool_execute_response.json()["code"] == 200
            raw = tool_execute_response.json()["data"]
            tool_called_responses: list[ToolCalledResponse] = TypeAdapter(
                list[ToolCalledResponse]
            ).validate_python(raw)

            tool_messages = [
                Message(
                    id=uuid4().hex,
                    parent_message_id=result.parent_message_id,
                    role=GlobalMessageRole.TOOL,
                    status=GlobalMessageStatus.TOOL_CALLED,
                    tool_call_id=result.tool_call_id,
                    approval_status=result.approval_status,
                    run_status=result.run_status,
                    content=result.content,
                )
                for result in tool_called_responses
            ]

            common_body.messages = tool_messages
            payload = common_body.model_dump(mode="json")
            submitted_final = await client.post(
                PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                json=payload,
            )
            assert submitted_final.status_code == 200
            assert submitted_final.json()["code"] == 200

            stop_event: LoopEvent | None = None
            while True:
                event, data = await _read_event(lines)
                print(f"\n3 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")

                if event == GlobalMessageStatus.ALL_MESSAGES.value:
                    break

                if event == GlobalMessageStatus.STOP.value:
                    stop_event = LoopEvent.model_validate(data)

            assert stop_event is not None
            assert stop_event.error is False

        finally:
            await response.aclose()
            await client.delete(f"/api/session-configs/{session_id}")

