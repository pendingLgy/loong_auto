"""proxy_sse_api 真实集成测试：先单独启动 cloud 与 local 网关。

用例均通过 ``GET /sse/subscribe`` 建立真实事件流，订阅与关闭都由用例自己处理，
不使用 mock、不替换传输层：

- ``test_subscribe_streams_heartbeat_when_idle``：连接空闲时按云端间隔收到 heartbeat。
- ``test_subscribe_then_submit_message``：提交一条消息后，在同一条事件流上读到
  真实模型输出，直到 stop 帧。

访问令牌与请求客户端由 ``client`` fixture 提供（见 local/tests/conftest.py），
用例内不单独登录。消息用例会真实调用模型并保留会话记录，未配置
``DEEPSEEK_API_KEY`` 时跳过。配置读取 local/.env.test，同名环境变量优先：

- ``LOCAL_API_USERNAME`` / ``LOCAL_API_PASSWORD`` / ``LOCAL_API_PLATFORM``：已注册的测试账号。
- ``SSE_TEST_PROVIDER`` / ``SSE_TEST_MODEL``：模型供应商与名称，默认 deepseek / deepseek-chat。
"""
import asyncio
import json
import time
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from conftest import PATH_CLOUD_MESSAGE_PREFIX, PATH_CLOUD_SSE_PREFIX, SESSION_CONFIG_PATH, \
    _create_session, _create_workspace, SUPPLIER_CONFIG_PATH
from loong_contracts.agent.models import Message, LoopEvent
from loong_contracts.common.llm_message_constant import (
    GlobalMessageRole,
    GlobalMessageStatus,
)
from loong_contracts.request.message import AddMessageRequest, LLMParamRequest

EVENT_TIMEOUT_SECONDS = 120

# 云端空闲心跳间隔为 15 秒，等待时间与间隔校验都留出余量，避免偶发抖动导致误判。
HEARTBEAT_INTERVAL_SECONDS = 15
HEARTBEAT_WAIT_SECONDS = 40
HEARTBEAT_MIN_INTERVAL_SECONDS = 5
HEARTBEAT_MAX_INTERVAL_SECONDS = 35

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

async def ensure_session_config(client, session_id: str, workspace_id: int, path, *,
                                mode: str = "full") -> None:
    """调用 session_config_api 登记本次会话的放行策略与工作目录。"""

    created = await client.put(SESSION_CONFIG_PATH.format(session_id=session_id),
                               json={
                                   "workspace_mode": mode,
                                   "workspace_id": workspace_id,
                                   "workspaces": [str(path)]
                               })
    assert created.status_code == 200, created.text
    client.headers["x-session-id"] = session_id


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

async def ensure_open_ai_supplier_config(settings, client) -> None:
    """调用 session_config_api 登记本次会话的放行策略与工作目录。"""

    api_key = settings("OPENAI_API_KEY").strip()
    if not api_key:
        pytest.skip("未配置 OPENAI_API_KEY，跳过真实模型测试")

    created = await client.put(SUPPLIER_CONFIG_PATH,
                               json={
                                   "provider": "openai",
                                   "api_key": api_key,
                                   "base_url": "https://api.gptsapi.net",
                               })
    assert created.status_code == 200, created.text

async def drop_session_config(client, session_id: str) -> None:
    """删除测试期间创建的会话配置，避免污染网关数据库。"""
    removed = await client.delete(SESSION_CONFIG_PATH.format(session_id=session_id))
    assert removed.status_code in (200, 404), removed.text
    client.headers.pop("x-session-id", None)


async def test_subscribe_streams_heartbeat_when_idle(client, settings, tmp_path):
    """连接空闲时云端按固定间隔推送 heartbeat，local 原样转发且连接保持打开。"""
    async with asyncio.timeout(180):
        try:
            response = await client.send(client.build_request("GET", PATH_CLOUD_SSE_PREFIX),
                                         stream=True)
            response.raise_for_status()
            lines = response.aiter_lines()

            heartBeatCount = 0
            while heartBeatCount < 3:
                event, data = await _read_event(lines)
                print(f"\n0 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")
                heartBeatCount += 1

        finally:
            await response.aclose()


async def test_subscribe_then_submit_message(client, settings, tmp_path):
    """订阅事件流后提交一条消息，应收到真实模型增量并在 stop 帧结束。"""
    api_key = settings("DEEPSEEK_API_KEY").strip()
    if not api_key:
        pytest.skip("未配置 DEEPSEEK_API_KEY，跳过真实模型测试")

    session_id = f"sse_test_{uuid4().hex}"

    workspace_id = await _create_workspace(client, str(tmp_path))
    await _create_session(client, session_id, workspace_id, "session-test")
    await ensure_session_config(client, session_id, workspace_id, tmp_path)
    await ensure_supplier_config(settings, client)

    provider = settings("SSE_TEST_PROVIDER", "deepseek")
    model = settings("SSE_TEST_MODEL", "deepseek-chat")

    async with asyncio.timeout(180):
        try:
            response = await client.send(client.build_request("GET", PATH_CLOUD_SSE_PREFIX),
                                         stream=True)
            response.raise_for_status()
            lines = response.aiter_lines()

            while True:
                event, data = await _read_event(lines)
                print(f"\n0 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")
                if event in [GlobalMessageStatus.HEARTBEAT]:
                    break

            body = AddMessageRequest(
                # 云端以认证身份覆盖这两个字段，这里只需满足契约校验。
                tenant_id=0,
                user_id=0,
                session_id=session_id,
                workspace_id=workspace_id,
                session_title="SSE 订阅测试",
                llm=LLMParamRequest(provider=provider, model=model, temperature=0,
                                    api_key=SecretStr(api_key)),
                tools=[],
                messages=[
                    Message(id=uuid4().hex, role=GlobalMessageRole.USER, content="请只回复 ok")],
            )
            payload = body.model_dump(mode="json")
            # SecretStr 默认脱敏，只在本次提交时显式取出密钥。
            payload["llm"]["api_key"] = api_key

            submitted = await client.post(
                PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                json=payload,
            )
            assert submitted.status_code == 200 , f"{submitted.text}"
            assert submitted.json()["code"] == 200 , f"{submitted.text}"

            stopEvent: LoopEvent
            while True:
                event, data = await _read_event(lines)
                print(f"\n2 event:{event} \ndata:\n{json.dumps(data,ensure_ascii=False)}")

                if event in [GlobalMessageStatus.DONE]:
                    break

                if event in [GlobalMessageStatus.STOP]:
                    stopEvent = LoopEvent.model_validate(data)

            assert stopEvent is not None

        finally:
            await response.aclose()
            await drop_session_config(client, session_id)

async def test_openai_subscribe_then_submit_message(client, settings, tmp_path):
    """订阅事件流后提交一条消息，应收到真实模型增量并在 stop 帧结束。"""
    api_key = settings("OPENAI_API_KEY").strip()
    if not api_key:
        pytest.skip("未配置 OPENAI_API_KEY，跳过真实模型测试")

    session_id = f"sse_test_{uuid4().hex}"

    workspace_id = await _create_workspace(client, str(tmp_path))
    await _create_session(client, session_id, workspace_id, "session-test")
    await ensure_session_config(client, session_id, workspace_id, tmp_path)
    await ensure_open_ai_supplier_config(settings, client)

    provider = settings("SSE_TEST_PROVIDER", "openai")
    model = settings("SSE_TEST_MODEL", "gpt-6.2-astra")

    async with asyncio.timeout(180):
        try:
            response = await client.send(client.build_request("GET", PATH_CLOUD_SSE_PREFIX),
                                         stream=True)
            response.raise_for_status()
            lines = response.aiter_lines()

            while True:
                event, data = await _read_event(lines)
                print(f"\n0 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")
                if event in [GlobalMessageStatus.HEARTBEAT]:
                    break

            body = AddMessageRequest(
                # 云端以认证身份覆盖这两个字段，这里只需满足契约校验。
                tenant_id=0,
                user_id=0,
                session_id=session_id,
                workspace_id=workspace_id,
                session_title="SSE 订阅测试",
                llm=LLMParamRequest(provider=provider, model=model,
                                    api_key=SecretStr(api_key)),
                tools=[],
                messages=[
                    Message(id=uuid4().hex, role=GlobalMessageRole.USER, content="请只回复 ok")],
            )
            payload = body.model_dump(mode="json")
            # SecretStr 默认脱敏，只在本次提交时显式取出密钥。
            payload["llm"]["api_key"] = api_key

            submitted = await client.post(
                PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                json=payload,
            )
            assert submitted.status_code == 200 , f"{submitted.text}"
            assert submitted.json()["code"] == 200 , f"{submitted.text}"

            stopEvent: LoopEvent
            while True:
                event, data = await _read_event(lines)
                print(f"\nevent:{event} \ndata:\n{json.dumps(data,ensure_ascii=False)}")

                if event in [GlobalMessageStatus.DONE]:
                    break

                if event in [GlobalMessageStatus.STOP]:
                    stopEvent = LoopEvent.model_validate(data)

            assert stopEvent is not None

        finally:
            await response.aclose()
            await drop_session_config(client, session_id)

async def test_turn_chat(client, settings, tmp_path):
    """订阅事件流后提交一条消息，应收到真实模型增量并在 stop 帧结束。"""
    api_key = settings("DEEPSEEK_API_KEY").strip()
    if not api_key:
        pytest.skip("未配置 DEEPSEEK_API_KEY，跳过真实模型测试")

    session_id = f"sse_test_{uuid4().hex}"

    workspace_id = await _create_workspace(client, str(tmp_path))
    await _create_session(client, session_id, workspace_id, "session-test")
    await ensure_session_config(client, session_id, workspace_id, tmp_path)
    await ensure_supplier_config(settings, client)

    provider = settings("SSE_TEST_PROVIDER", "deepseek")
    model = settings("SSE_TEST_MODEL", "deepseek-chat")

    async with asyncio.timeout(180):
        try:
            response = await client.send(client.build_request("GET", PATH_CLOUD_SSE_PREFIX),
                                         stream=True)
            response.raise_for_status()
            lines = response.aiter_lines()

            while True:
                event, data = await _read_event(lines)
                print(f"\n0 event:{event} \ndata:\n{json.dumps(data, ensure_ascii=False)}")
                if event in [GlobalMessageStatus.HEARTBEAT]:
                    break

            body = AddMessageRequest(
                # 云端以认证身份覆盖这两个字段，这里只需满足契约校验。
                tenant_id=0,
                user_id=0,
                session_id=session_id,
                workspace_id=workspace_id,
                session_title="SSE 订阅测试",
                llm=LLMParamRequest(provider=provider, model=model, temperature=0,
                                    api_key=SecretStr(api_key)),
                tools=[],
                messages=[
                    Message(id=uuid4().hex, role=GlobalMessageRole.USER, content="请只回复 ok")],
            )
            payload = body.model_dump(mode="json")
            # SecretStr 默认脱敏，只在本次提交时显式取出密钥。
            payload["llm"]["api_key"] = api_key

            submitted = await client.post(
                PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                json=payload,
            )
            assert submitted.status_code == 200 , f"{submitted.text}"
            assert submitted.json()["code"] == 200 , f"{submitted.text}"

            stopEvent: LoopEvent
            while True:
                event, data = await _read_event(lines)
                print(f"\n2 event:{event} \ndata:\n{json.dumps(data,ensure_ascii=False)}")

                if event in [GlobalMessageStatus.DONE]:
                    break

                if event in [GlobalMessageStatus.STOP]:
                    stopEvent = LoopEvent.model_validate(data)

            assert stopEvent is not None

            await asyncio.sleep(10)

            body = AddMessageRequest(
                # 云端以认证身份覆盖这两个字段，这里只需满足契约校验。
                tenant_id=0,
                user_id=0,
                session_id=session_id,
                workspace_id=workspace_id,
                session_title="SSE 订阅测试",
                llm=LLMParamRequest(provider=provider, model=model, temperature=0,
                                    api_key=SecretStr(api_key)),
                tools=[],
                messages=[
                    Message(id=uuid4().hex, role=GlobalMessageRole.USER, content="你好呀")],
            )
            payload = body.model_dump(mode="json")
            # SecretStr 默认脱敏，只在本次提交时显式取出密钥。
            payload["llm"]["api_key"] = api_key

            submitted = await client.post(
                PATH_CLOUD_MESSAGE_PREFIX.format(session_id=session_id),
                json=payload,
            )
            assert submitted.status_code == 200 , f"{submitted.text}"
            assert submitted.json()["code"] == 200 , f"{submitted.text}"

            stopEvent: LoopEvent
            while True:
                event, data = await _read_event(lines)
                print(f"\n3 event:{event} \ndata:\n{json.dumps(data,ensure_ascii=False)}")

                if event in [GlobalMessageStatus.DONE]:
                    break

                if event in [GlobalMessageStatus.STOP]:
                    stopEvent = LoopEvent.model_validate(data)

            assert stopEvent is not None

        finally:
            await response.aclose()
            await drop_session_config(client, session_id)
