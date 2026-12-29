"""Anthropic Messages API (/v1/messages) 原生流式适配器（Adaptive Thinking + Effort 参数版）。"""

import copy
import json
import time
from contextlib import aclosing
from enum import Enum
from typing import Any, List

from loguru import logger
from loong_contracts.agent.models import Message, ModelRequest
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils.datetime_util import now_mills
from loong_contracts.utils.uuid_util import uuid_str

from loong_cloud.agent.adapters import ModelAdapter, ModelError
from loong_cloud.config.config_model import ModelConfig


class ClaudeCodeResponseEvent(str, Enum):
    """Anthropic Messages API SSE 事件类型"""

    MESSAGE_START = "message_start"
    CONTENT_BLOCK_START = "content_block_start"
    CONTENT_BLOCK_DELTA = "content_block_delta"
    CONTENT_BLOCK_STOP = "content_block_stop"
    PING = "ping"
    MESSAGE_DELTA = "message_delta"
    MESSAGE_STOP = "message_stop"
    ERROR = "error"


_VALID_EFFORT_LEVELS = {"default", "low", "medium", "high", "xhigh", "max"}


class ClaudeCodeAdapter(ModelAdapter):
    def _prepare(self, request: ModelRequest, config: ModelConfig | None = None):
        config = config or self.config
        if not config.api_key or not config.api_key.get_secret_value().strip():
            raise ValueError("ClaudeCode 需要配置 api_key")

        raw_level = (request.thinking_level or "").strip().lower()
        effort = raw_level if raw_level in _VALID_EFFORT_LEVELS else "default"

        system_prompts: list[str] = []
        messages: list[dict[str, Any]] = []

        for index, message in enumerate(request.messages):
            if message.role == GlobalMessageRole.SYSTEM:
                if message.content:
                    system_prompts.append(message.content)
                continue

            if message.role == GlobalMessageRole.USER:
                messages.append({"role": "user", "content": message.content})
                continue

            provider = message.provider
            if provider == "anthropic":
                if message.role == GlobalMessageRole.ASSISTANT:
                    # 若上一条已是 assistant（同一轮的 THINKING_END + TOOL_CALLING/STOP），直接复用合并
                    if messages and messages[-1]["role"] == "assistant":
                        item = messages[-1]
                    else:
                        item = {"role": "assistant", "content": []}
                        messages.append(item)

                    if message.status == GlobalMessageStatus.THINKING_END:
                        raw_data = message.raw if isinstance(message.raw, dict) else {}

                        # 检查当前消息之后是否还有新的 USER 消息（工具结果回传不属于新 USER 消息）
                        has_subsequent_user_msg = any(msg.role == GlobalMessageRole.USER for msg in request.messages[index + 1 :])

                        # 仅在当前助手轮次属于最新交互链（尚未开启下一轮用户提问）时，保留思考块并置于最前
                        if not has_subsequent_user_msg:
                            thinking_blocks = raw_data.get("thinking_blocks") or []
                            for thinking in thinking_blocks:
                                item["content"].append(
                                    {
                                        "type": "thinking",
                                        "thinking": thinking["thinking"],
                                        "signature": thinking["signature"],
                                    }
                                )

                    elif message.status == GlobalMessageStatus.TOOL_CALLING:
                        for call in message.tool_calls or []:
                            args = call.arguments
                            item["content"].append(
                                {
                                    "type": "tool_use",
                                    "id": call.id,
                                    "name": call.name,
                                    "input": args or {},
                                }
                            )

                        item["content"].append({"type": "text", "text": message.content})

                    elif message.status == GlobalMessageStatus.STOP:
                        item.get("content").append({"type": "text", "text": message.content})

                elif message.role == GlobalMessageRole.TOOL:
                    tool_result_block = {
                        "type": "tool_result",
                        "tool_use_id": message.tool_call_id,
                        "content": message.content,
                    }
                    item = {"role": "user", "content": [tool_result_block]}
                    messages.append(item)

            # adapter other provider
            else:
                if message.role == GlobalMessageRole.ASSISTANT:
                    messages.append({"role": "assistant", "content": message.content})

                elif message.role == GlobalMessageRole.TOOL:
                    messages.append({"role": "user", "content": message.content})

        body: dict[str, Any] = {
            "model": config.model,
            "messages": messages,
            "max_tokens": request.max_tokens or 4096,
        }

        if system_prompts:
            body["system"] = "\n\n".join(system_prompts)

        # 使用 adaptive + output_config.effort 配置思考强度
        body["thinking"] = {"type": "adaptive", "display": "summarized"}

        if effort != "default":
            body["output_config"] = {"effort": effort}

        if request.tools:
            body["tools"] = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": {
                        "type": "object",
                        "properties": {},
                        **tool.parameters,
                    },
                }
                for tool in request.tools
            ]

        api_key = config.api_key.get_secret_value().strip()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "anthropic-version": config.anthropic_version,
            "Content-Type": "application/json",
        }
        return body, headers

    def _handler_event(
        self,
        data: Any,
        text: list[str],
        active_blocks: dict[int, dict[str, Any]],
        completed_tool_uses: list[dict[str, Any]],
        completed_thinking_blocks: list[dict[str, Any]],
        model: str,
        request: ModelRequest,
        response_id: str,
        first_created: int,
    ) -> List[Message] | None:

        provider = "anthropic"
        event = data.get("type")
        parent_message_id = request.parent_message_id

        idx = data.get("index", 0)
        created = first_created + idx

        if event == ClaudeCodeResponseEvent.MESSAGE_START.value:
            return [
                Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=created - 1,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.START,
                    finish_reason=event,
                    content="",
                    raw=data,
                )
            ]

        # start event, include thinking text tool
        elif event == ClaudeCodeResponseEvent.CONTENT_BLOCK_START:
            block = data.get("content_block") or {}
            b_type = block.get("type")

            if b_type == "thinking":
                initial_thinking = block.get("thinking") or ""
                thinking_id = uuid_str()
                active_blocks[idx] = {
                    "category": "thinking",
                    "id": thinking_id,
                    "parts": [initial_thinking] if initial_thinking else [],
                    "signature": block.get("signature") or "",
                }

                thinking_start = Message(
                    id=thinking_id,
                    parent_message_id=parent_message_id or response_id,
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_START,
                    finish_reason=event,
                    content="",
                )

                thinking_item_start = copy.deepcopy(thinking_start)
                thinking_item_start.status = GlobalMessageStatus.THINKING_ITEM_START
                thinking_item_start.content = initial_thinking
                thinking_item_start.raw = data

                return [thinking_start, thinking_item_start]

            elif b_type == "tool_use":
                tool_id = block.get("id", uuid_str())
                active_blocks[idx] = {
                    "category": "tool_use",
                    "id": tool_id,
                    "name": block.get("name", ""),
                    "input_json": "",
                    "initial_input": block.get("input"),
                }

            elif b_type == "text":
                active_blocks[idx] = {"category": "text", "id": response_id}

                delta_msg = Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_START,
                    finish_reason=event,
                    content="",
                    raw=data,
                )

                return [delta_msg]

        # delta event, include thinking text tool
        elif event == ClaudeCodeResponseEvent.CONTENT_BLOCK_DELTA:
            delta = data.get("delta") or {}
            d_type = delta.get("type")

            block_state = active_blocks.get(idx)
            category = block_state.get("category")

            if category == "thinking":
                if d_type == "thinking_delta":
                    thinking_text = delta.get("thinking") or ""
                    block_state["parts"].append(thinking_text)
                    return [
                        Message(
                            id=block_state["id"],
                            parent_message_id=parent_message_id or response_id,
                            created=created,
                            provider=provider,
                            model=model,
                            role=GlobalMessageRole.ASSISTANT,
                            status=GlobalMessageStatus.THINKING_ITEM_DELTA,
                            finish_reason=event,
                            content=thinking_text,
                            raw=data,
                        )
                    ]

                elif d_type == "signature_delta":
                    sig = delta.get("signature") or ""
                    block_state["signature"] += sig

                    return [
                        Message(
                            id=block_state["id"],
                            parent_message_id=parent_message_id or response_id,
                            created=created,
                            provider=provider,
                            model=model,
                            role=GlobalMessageRole.ASSISTANT,
                            status=GlobalMessageStatus.THINKING_ITEM_END,
                            finish_reason=event,
                            content="\n",
                            raw=data,
                        )
                    ]

            # tool params
            elif category == "tool_use":
                if d_type == "input_json_delta":
                    partial = delta.get("partial_json") or ""
                    block_state["input_json"] += partial

            elif category == "text":
                content = delta.get("text") or ""
                if not self._stop:
                    text.append(content)
                return [
                    Message(
                        id=response_id,
                        parent_message_id=parent_message_id,
                        created=created,
                        provider=provider,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.MESSAGE_DELTA,
                        finish_reason=event,
                        content=content,
                        raw=data,
                    )
                ]

        # thinking tool block end event
        elif event == ClaudeCodeResponseEvent.CONTENT_BLOCK_STOP:
            block_state = active_blocks.get(idx, None)
            if not block_state:
                return None

            category = block_state.get("category")

            if category == "thinking":
                full_thinking = "".join(block_state["parts"])
                completed_thinking_blocks.append(
                    {
                        "thinking": full_thinking,
                        "signature": block_state["signature"],
                    }
                )

                thinking_item_end = Message(
                    id=block_state["id"],
                    parent_message_id=parent_message_id or response_id,
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_END,
                    finish_reason=event,
                    content=full_thinking,
                    raw={"thinking_blocks": completed_thinking_blocks},
                )

                return [thinking_item_end]

            elif category == "tool_use":
                raw_json = block_state["input_json"].strip()
                parsed_args = json.loads(raw_json) if raw_json else (block_state.get("initial_input") or {})
                completed_tool_uses.append(
                    {
                        "id": block_state["id"],
                        "name": block_state["name"],
                        "arguments": parsed_args,
                    }
                )

            elif category == "text":
                merge_text = "".join(text)
                return [
                    Message(
                        id=response_id,
                        parent_message_id=parent_message_id,
                        created=created,
                        provider=provider,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.MESSAGE_END,
                        finish_reason=event,
                        content=merge_text,
                        tool_calls=None,
                        raw=data,
                    )
                ]

        # stop event
        elif event == ClaudeCodeResponseEvent.MESSAGE_DELTA:
            delta = data.get("delta") or {}
            stop_reason = delta.get("stop_reason")
            usage = data.get("usage") or {}

            # TODO cache token, thinking token
            token_usage = {
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "total_tokens": usage.get(
                    "total_tokens",
                    usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
                ),
            }

            final_created = created + len(active_blocks)
            if stop_reason == "end_turn":
                merge_text = "".join(text)

                return [
                    Message(
                        id=response_id,
                        parent_message_id=parent_message_id,
                        created=final_created,
                        provider=provider,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.STOP,
                        finish_reason=stop_reason,
                        content=merge_text,
                        tool_calls=None,
                        raw=data,
                        **token_usage,
                    )
                ]

            elif stop_reason == "tool_use":
                calls = []
                for item in completed_tool_uses:
                    call = ModelAdapter._tool_call(request, item["id"], item["name"],
                                                   (item["arguments"] or {}))
                    if call:
                        calls.append(call)

                tool_msg = "" if len(text) < 1 else "".join(text)

                return [
                    Message(
                        id=response_id,
                        parent_message_id=parent_message_id,
                        created=final_created,
                        provider=provider,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.TOOL_CALLING,
                        finish_reason=stop_reason,
                        content=tool_msg,
                        tool_calls=calls,
                        raw=data,
                        **token_usage,
                    )
                ]

        elif event in [ClaudeCodeResponseEvent.PING,
                       ClaudeCodeResponseEvent.MESSAGE_STOP,
                       ]:
            logger.info("unhandled event:{}, data:{}", event, json.dumps(data,ensure_ascii=False))

        else:
            logger.warning("Unknown event:{}, data:{}", event, json.dumps(data,ensure_ascii=False))

        return None

    async def stream(self, request: ModelRequest, config: ModelConfig | None = None):
        config = config or self.config
        body, headers = self._prepare(request, config)
        body["stream"] = True

        config_model = config.model

        text_parts: list[str] = []
        active_blocks: dict[int, dict[str, Any]] = {}
        completed_thinking_blocks: list[dict[str, str]] = []  # the struct see _prepare
        completed_tool_uses: list[dict[str, Any]] = []

        response_id = uuid_str()
        first_created = now_mills()

        logger.debug(f"anthropic_msg:\n{json.dumps(body, ensure_ascii=False)}")

        try:
            async with aclosing(self._stream_post("v1/messages", body, headers)) as events:
                async for data in events:
                    event_type = data.get("type")

                    if event_type == ClaudeCodeResponseEvent.ERROR:
                        raise ModelError(f"Claude 流式返回错误: {data}")

                    # init data
                    if event_type == ClaudeCodeResponseEvent.MESSAGE_START.value:
                        response = data.get("message") or {}
                        response_id = response.get("id", response_id)

                    messages = self._handler_event(
                        data=data,
                        text=text_parts,
                        active_blocks=active_blocks,
                        completed_tool_uses=completed_tool_uses,
                        completed_thinking_blocks=completed_thinking_blocks,
                        model=config_model,
                        request=request,
                        response_id=response_id,
                        first_created=first_created,
                    )

                    if messages:
                        for message in messages:
                            if message.status == GlobalMessageStatus.ERROR:
                                logger.warning("sse error. data:{}",request.model_dump_json(ensure_ascii=False))

                            if self._stop:
                                if message.status in [GlobalMessageStatus.STOP,
                                                      GlobalMessageStatus.TOOL_CALLING]:
                                    message.status = GlobalMessageStatus.STOP
                                    message.tool_calls = None
                                    message.content = "".join(text_parts) if len(text_parts) else "user stop"
                                    yield message
                                elif message.status == GlobalMessageStatus.THINKING_END:
                                    yield message
                                else:
                                    continue

                            else:
                                yield message


        except Exception as e:
            logger.exception(
                "claude stream unexpected error. response_id={}, event_type={}",
                response_id,
                event_type,
            )
            raise ModelError(f"Claude 流式解析异常: {e}") from e

    async def complete(self, request: ModelRequest, config: ModelConfig | None = None) -> Message:
        raise ModelError("Not supported")
