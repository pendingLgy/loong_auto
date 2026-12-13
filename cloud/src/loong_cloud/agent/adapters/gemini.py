"""Gemini API 协议适配器（兼容思考链、thought_signature 多轮透传与工具调用）。"""
import copy
import json
import time
from contextlib import aclosing
from enum import Enum
from typing import Any

from loguru import logger
from pygments.lexers import data

from loong_cloud.agent.adapters.base import ModelAdapter, ModelError
from loong_cloud.config.config_model import ModelConfig
from loong_contracts.agent.models import Message, ModelRequest
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils.uuid_util import uuid_str

_THINKING_LEVEL_BUDGET_MAP = ["none", "minimal", "low", "medium", "high", "xhigh"]


class GeminiResponseEvent(str, Enum):

    INTERACTION_CREATED = "interaction.created"
    INTERACTION_STATUS_UPDATE = "interaction.status_update"

    STEP_START = "step.start"
    STEP_DELTA = "step.delta"
    STEP_STOP = "step.stop"

    INTERACTION_COMPLETED = "interaction.completed"
    ERROR = "error"

class GeminiAdapter(ModelAdapter):

    def _prepare(self, request: ModelRequest, config: ModelConfig | None = None) -> tuple[dict[str, Any], dict[str, str]]:
        config = config or self.config
        temperature = request.temperature if request.temperature is not None else config.temperature

        thinking_level = request.thinking_level.lower() if request.thinking_level else None
        if thinking_level and thinking_level not in _THINKING_LEVEL_BUDGET_MAP:
            thinking_level = None

        system_texts: list[str] = []
        contents: list[dict[str, Any]] = []

        for message in request.messages:
            if message.role == GlobalMessageRole.SYSTEM.value:
                if message.content:
                    system_texts.append(message.content)

            elif message.role == GlobalMessageRole.USER.value:
                contents.append({
                    "role": "user",
                    "parts": [{"text": message.content or ""}],
                })

            elif message.role == GlobalMessageRole.ASSISTANT.value:
                raw_data = message.raw if isinstance(message.raw, dict) else {}
                raw_parts = raw_data.get("parts") if raw_data.get("provider") == "gemini" else None

                # 同源协议校验：原样还原包含 thought 与 thought_signature 的完整 parts
                if isinstance(raw_parts, list) and len(raw_parts) > 0:
                    contents.append({
                        "role": "model",
                        "parts": raw_parts,
                    })
                else:
                    parts: list[dict[str, Any]] = []
                    if message.content:
                        parts.append({"text": message.content})
                    if message.tool_calls:
                        for call in message.tool_calls:
                            args = (
                                json.loads(call.arguments)
                                if isinstance(call.arguments, str)
                                else (call.arguments or {})
                            )
                            parts.append({
                                "function_call": {
                                    "name": call.name,
                                    "args": args,
                                }
                            })
                    if parts:
                        contents.append({
                            "role": "model",
                            "parts": parts,
                        })

            elif message.role == GlobalMessageRole.TOOL.value:
                # 解析工具执行结果（Gemini function_response.response 必须是 dict 对象）
                if isinstance(message.content, dict):
                    resp_obj = message.content
                elif isinstance(message.content, str):
                    try:
                        parsed = json.loads(message.content)
                        resp_obj = parsed if isinstance(parsed, dict) else {"result": parsed}
                    except json.JSONDecodeError:
                        resp_obj = {"result": message.content}
                else:
                    resp_obj = {"result": message.content}

                tool_name = getattr(message, "name", None) or getattr(message, "tool_name", None) or message.tool_call_id or "tool"
                contents.append({
                    "role": "user",
                    "parts": [
                        {
                            "function_response": {
                                "name": tool_name,
                                "response": resp_obj,
                            }
                        }
                    ],
                })

        generation_config: dict[str, Any] = {}
        if request.max_tokens is not None:
            generation_config["max_output_tokens"] = request.max_tokens
        if temperature is not None:
            generation_config["temperature"] = temperature

        if thinking_level is not None:
            budget = _THINKING_LEVEL_BUDGET_MAP[thinking_level]
            if budget == 0:
                generation_config["thinking_config"] = {
                    "include_thoughts": False,
                    "thinking_budget": 0,
                }
            else:
                generation_config["thinking_config"] = {
                    "include_thoughts": True,
                    "thinking_budget": budget,
                }

        body: dict[str, Any] = {
            "model": config.model,
            "contents": contents,
        }

        if system_texts:
            body["system_instruction"] = {
                "parts": [{"text": "\n\n".join(system_texts)}]
            }

        if generation_config:
            body["generation_config"] = generation_config

        if request.tools:
            body["tools"] = [
                {
                    "function_declarations": [
                        {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": {
                                "type": "object",
                                "properties": (props := tool.parameters.get("properties", {})),
                                "required": list(props.keys()),
                            },
                        }
                        for tool in request.tools
                    ]
                }
            ]

        headers: dict[str, str] = {}
        if config.api_key:
            headers["Authorization"] = f"Bearer {config.api_key.get_secret_value()}"
            # 若上游为 Google 原生网关，同时兼容 x-goog-api-key
            headers["x-goog-api-key"] = config.api_key.get_secret_value()

        return body, headers

    @staticmethod
    def _extract_usage(usage: dict[str, Any], token_usage: dict[str, int]) -> None:
        """提取并更新 token 用量（兼容 snake_case 与 camelCase）。"""

        if not usage:
            return

        total_tokens = usage.get("total_tokens", 0)

        total_input_tokens = usage.get("total_input_tokens", 0)

        total_output_tokens = usage.get("total_output_tokens", 0)
        total_thought_tokens = usage.get("total_thought_tokens", 0)

        token_usage["input_tokens"] = total_input_tokens
        token_usage["output_tokens"] = total_output_tokens + total_thought_tokens
        token_usage["total_tokens"] = total_tokens

    @classmethod
    def _handler_event(
        cls,
        data: Any,
        text: list[str],
        active_blocks: dict[int, dict[str, Any]],
        completed_tool_uses: list[dict[str, Any]],
        completed_thinking_blocks: list[dict[str, Any]],
        model: str,
        request: ModelRequest,
        response_id: str,
        last_created: int,
    ) -> list[Message] | None:
        """处理单帧 Gemini SSE 数据块，返回按顺序产生的事件消息列表。"""

        event_type = data.get("event_type")
        parent_message_id = request.parent_message_id

        if event_type == GeminiResponseEvent.INTERACTION_CREATED.value:
            return [Message(
                id=response_id,
                parent_message_id=parent_message_id,
                created=last_created,
                model=model,
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.START,
                finish_reason=event_type,
                content="",
                raw=data,
            )]

        elif event_type == GeminiResponseEvent.STEP_START.value:
            step = data.get("step")
            category = step.get("type")
            idx = data.get("index", 0)

            # category: model_output, thought, function_call, Server-side tools
            if category == "thought":

                thinking_id = uuid_str()
                active_blocks[idx] = {
                    "category": category,
                    "id": thinking_id,
                    "parts": [],
                    "signature": "",
                }

                thinking_start = Message(
                    id=thinking_id,
                    parent_message_id=parent_message_id or response_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_START,
                    finish_reason=event_type,
                    content="",
                )

                thinking_item_start = copy.deepcopy(thinking_start)
                thinking_item_start.status = GlobalMessageStatus.THINKING_ITEM_START
                thinking_item_start.content = ""
                thinking_item_start.raw = data

                return [thinking_start, thinking_item_start]

            elif category == "function_call":
                tool_id = step.get("id",uuid_str())
                active_blocks[idx] = {
                    "category": category,
                    "id": tool_id,
                    "name": step.get("name",""),
                    "arguments": "",
                }

            elif category == "model_output":
                active_blocks[idx] = {
                    "category": category,
                    "id": response_id,
                }

                delta_msg = Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_START,
                    finish_reason=event_type,
                    content="",
                    raw=data,
                )

                return [delta_msg]


        elif event_type == GeminiResponseEvent.STEP_DELTA.value:
            delta = data.get("delta")
            b_type = delta.get("type","")
            idx = data.get("index", 0)

            block_state = active_blocks.get(idx)

            category = block_state.get("category")

            if category == 'model_output':
                content = delta.get("text") or ""
                text.append(content)

                return [Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_DELTA,
                    finish_reason=event_type,
                    content=content,
                    raw=data,
                )]

            elif category == "function_call":
                arguments = delta.get("arguments","")
                block_state["arguments"] += arguments

            elif category == "thought":

                if b_type == "thought_summary":
                    content = delta.get("content",{})
                    thinking_text = content.get("text")
                    block_state["parts"].append(thinking_text)

                    return [Message(
                        id=block_state["id"],
                        parent_message_id=parent_message_id or response_id,
                        created=last_created,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.THINKING_ITEM_DELTA,
                        finish_reason=event_type,
                        content=thinking_text,
                        raw=data,
                    )]

                elif b_type == "thought_signature":

                    thought_signature = delta.get("signature","")
                    block_state["signature"] = thought_signature

                    return [Message(
                        id=block_state["id"],
                        parent_message_id=parent_message_id or response_id,
                        created=last_created,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.THINKING_ITEM_END,
                        finish_reason=event_type,
                        content="\n",
                        raw=data,
                    )]


        elif event_type == GeminiResponseEvent.STEP_STOP.value:
            idx = data.get("index", 0)
            block_state = active_blocks.get(idx)
            category = block_state.get("category")

            if category == 'model_output':
                merge_text = "".join(text)
                return [Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_END,
                    finish_reason=event_type,
                    content=merge_text,
                    tool_calls=None,
                    raw=data,
                )]

            elif category == "function_call":

                raw_json = block_state["arguments"].strip()
                parsed_args = (json.loads(raw_json) if raw_json else {})

                completed_tool_uses.append(
                    {
                        "id": block_state["id"],
                        "name": block_state["name"],
                        "arguments": parsed_args,
                    }
                )

            elif category == "thought":
                full_thinking = "\n".join(block_state["parts"])
                completed_thinking_blocks.append(
                    {
                        "thinking": full_thinking,
                        "signature": block_state["signature"],
                    }
                )

                thinking_end = Message(
                    id=uuid_str(),
                    parent_message_id=parent_message_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_END,
                    finish_reason=event_type,
                    content=full_thinking,
                    raw={"thinking_blocks": completed_thinking_blocks},
                )

                return [thinking_end]


        elif event_type == GeminiResponseEvent.INTERACTION_COMPLETED.value:
            interaction = data.get("interaction",{})
            usage = interaction.get("usage") or {}
            stop_reason = interaction.get("status")

            token_usage = {
                "input_tokens":0,
                "output_tokens":0,
                "total_tokens":0,
            }
            cls._extract_usage(usage,token_usage)

            calls = [
                ModelAdapter._tool_call(request, item["id"], item["name"], item["arguments"])
                for item in completed_tool_uses
            ]

            if len(calls) > 0:
                merge_text = "Run Tools" if len(text) > 0 else "".join(text)
            else:
                merge_text = "".join(text)

            return [Message(
                id=response_id,
                parent_message_id=parent_message_id,
                created=last_created,
                model=model,
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.STOP if len(calls) < 1 else GlobalMessageStatus.TOOL_CALLING,
                finish_reason=stop_reason,
                content=merge_text,
                tool_calls=calls if len(calls) > 0 else None,
                raw=data,
                **token_usage,
            )]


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
        last_created = int(time.time())

        try:
            async with aclosing(self._stream_post("v1beta/interactions", body, headers)) as events:
                async for data in events:

                    event_type = data.get("event_type")
                    if event_type == GeminiResponseEvent.INTERACTION_CREATED.value:
                        response_id = data.get("interaction",uuid_str())


                    messages = self._handler_event(data=data,
                                                   text=text_parts,
                                                   active_blocks=active_blocks,
                                                   completed_tool_uses=completed_tool_uses,
                                                   completed_thinking_blocks=completed_thinking_blocks,
                                                   model=config_model,
                                                   request=request,
                                                   response_id=response_id,
                                                   last_created=last_created,
                                                   )
                    last_created += 1

                    if messages:
                        for message in message:
                            yield message

        except ModelError as e:
            logger.exception("gemini sse error:")
            raise e
        except Exception as e:
            logger.exception("gemini stream unexpected error: {}", e)
            raise ModelError(f"Gemini 流式解析异常: {e}") from e

    async def complete(self, request: ModelRequest, config: ModelConfig | None = None) -> Message:
        raise ModelError("Not supported")
