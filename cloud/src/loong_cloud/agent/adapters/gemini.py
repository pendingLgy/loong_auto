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

_THINKING_LEVEL_BUDGET_MAP = ["minimal", "low", "medium", "high", "xhigh"]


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

        for index, message in enumerate(request.messages):

            if message.role == GlobalMessageRole.SYSTEM.value:
                system_texts.append(message.content)
                continue

            if message.role == GlobalMessageRole.USER.value:
                contents.append({
                    "type": "user_input",
                    "content": [
                        {
                            "type": "text",
                            "text": message.content or ""
                        }
                    ]
                })
                continue

            if message.provider == "gemini":

                if message.role == GlobalMessageRole.ASSISTANT.value:
                    if message.status == GlobalMessageStatus.THINKING_END:
                        raw_data = message.raw if isinstance(message.raw, dict) else {}
                        thinking_blocks = raw_data.get("thinking_blocks",[])

                        for block in thinking_blocks:
                            raw_parts = block.get("parts",[])
                            signature = block.get("signature",None)
                            contents.append({
                                "type": "thought",
                                "signature": signature,
                                "summary": [
                                    {
                                        "type": "text",
                                        "text": part.get("text","")
                                    }
                                    for part in raw_parts
                                ]
                            })

                    elif message.status == GlobalMessageStatus.STOP:
                        contents.append({
                            "type": "model_output",
                            "content": [
                                {
                                    "type": "text",
                                    "text": message.content or ""
                                }
                            ]
                        })

                    elif message.status == GlobalMessageStatus.TOOL_CALLING:

                        if message.tool_calls:
                            for call in message.tool_calls:
                                args = (
                                    json.loads(call.arguments)
                                    if isinstance(call.arguments, str)
                                    else (call.arguments or {})
                                )

                                contents.append({
                                    "name": call.name,
                                    "type": "function_call",
                                    "arguments": args,
                                    "id": call.id
                                })

                elif message.role == GlobalMessageRole.TOOL.value:
                    # find tool call info
                    prev_tool_call_msg = next(
                        (
                            msg
                            for msg in reversed(request.messages[:index])
                            if msg.status == GlobalMessageStatus.TOOL_CALLING
                        ),
                        None,
                    )

                    if prev_tool_call_msg:

                        tool_calling = prev_tool_call_msg.tool_calls or []
                        tool_name = next(
                            (tool.name for tool in tool_calling if tool.id == message.tool_call_id),
                            None,
                        )

                        if tool_name:
                            contents.append({
                                "type": "function_result",
                                "name": tool_name,
                                "call_id": message.tool_call_id,
                                "result": [
                                    {
                                        "type": "text",
                                        "text": message.content or ""
                                    }
                                ]
                            })

            # adapter other provider
            else:
                if message.role == GlobalMessageRole.ASSISTANT.value:
                    contents.append({
                        "type": "model_output",
                        "content": [
                            {
                                "type": "text",
                                "text": message.content or ""
                            }
                        ]
                    })

                elif message.role == GlobalMessageRole.TOOL.value:
                    contents.append({
                        "type": "user_input",
                        "content": [
                            {
                                "type": "text",
                                "text": message.content or ""
                            }
                        ]
                    })

        generation_config: dict[str, Any] = {
            "max_output_tokens": request.max_tokens
        }

        if thinking_level is not None:
            generation_config["thinking_level"] = thinking_level
            generation_config["thinking_summaries"] = "auto"

        body: dict[str, Any] = {
            "model": config.model,
            "input": contents,
        }

        if system_texts:
            body["system_instruction"] = "\n\n".join(system_texts)

        if generation_config:
            body["generation_config"] = generation_config

        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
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


        headers: dict[str, str] = {
            "Content-Type": "application/json"
        }
        if config.api_key:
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
        first_created: int,
    ) -> list[Message] | None:
        """处理单帧 Gemini SSE 数据块，返回按顺序产生的事件消息列表。"""

        provider = "gemini"
        event_type = data.get("event_type")
        parent_message_id = request.parent_message_id

        # some event have not index
        created = first_created + data.get("index", 0)

        if event_type == GeminiResponseEvent.INTERACTION_CREATED.value:
            # have not index, so created minus one for different other event
            return [Message(
                id=response_id,
                parent_message_id=parent_message_id,
                created=first_created - 1,
                provider=provider,
                model=model,
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.START,
                finish_reason=None,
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
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_START,
                    finish_reason=None,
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
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_START,
                    finish_reason=None,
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
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_DELTA,
                    finish_reason=None,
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
                    block_state["parts"].append(content)

                    return [Message(
                        id=block_state["id"],
                        parent_message_id=parent_message_id or response_id,
                        created=created,
                        provider=provider,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.THINKING_ITEM_DELTA,
                        finish_reason=None,
                        content=thinking_text,
                        raw=data,
                    )]

                elif b_type == "thought_signature":

                    thought_signature = delta.get("signature","")
                    block_state["signature"] = thought_signature

                    return [Message(
                        id=block_state["id"],
                        parent_message_id=parent_message_id or response_id,
                        created=created,
                        provider=provider,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.THINKING_ITEM_END,
                        finish_reason=None,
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
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_END,
                    finish_reason=None,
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
                parts = block_state.get("parts",[])

                full_thinking = ""
                for part in parts:
                    full_thinking += part.get("text","") + "\n"

                completed_thinking_blocks.append(
                    {
                        "parts":parts,
                        "signature": block_state["signature"],
                    }
                )

                thinking_end = Message(
                    id=block_state["id"],
                    parent_message_id=parent_message_id or response_id,
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_END,
                    finish_reason=None,
                    content=full_thinking,
                    raw={
                        "thinking_blocks": completed_thinking_blocks
                    },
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
                created=created + len(active_blocks),
                provider=provider,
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
        first_created = int(time.time())

        # print(f"gemini_msg:\n{json.dumps(body, ensure_ascii=False)}")

        try:
            async with aclosing(self._stream_post("v1beta/interactions", body, headers)) as events:
                async for data in events:

                    event_type = data.get("event_type")

                    if event_type == GeminiResponseEvent.ERROR:
                        raise ModelError(f"Gemini 流式返回错误: {data}")

                    if event_type == GeminiResponseEvent.INTERACTION_CREATED.value:
                        interaction = data.get("interaction",{})
                        response_id = interaction.get("id",uuid_str())


                    messages = self._handler_event(data=data,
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
                            yield message

        except ModelError as e:
            logger.exception("gemini sse error:")
            raise e
        except Exception as e:
            logger.exception("gemini stream unexpected error: {}", e)
            raise ModelError(f"Gemini 流式解析异常: {e}") from e

    async def complete(self, request: ModelRequest, config: ModelConfig | None = None) -> Message:
        raise ModelError("Not supported")
