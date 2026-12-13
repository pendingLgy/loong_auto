"""Anthropic Messages API (/v1/messages) 原生流式适配器（Adaptive Thinking + Effort 参数版）。"""
import copy
import json
import time
from contextlib import aclosing
from enum import Enum
from typing import Any, List

from loguru import logger

from loong_cloud.agent.adapters import ModelAdapter, ModelError
from loong_cloud.config.config_model import ModelConfig
from loong_contracts.agent.models import Message, ModelRequest
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils.uuid_util import uuid_str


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


_VALID_EFFORT_LEVELS = {"default", "none", "low", "medium", "high", "xhigh", "max"}


class ClaudeCodeAdapter(ModelAdapter):
    def _prepare(
        self, request: ModelRequest, config: ModelConfig | None = None
    ) -> tuple[dict[str, Any], dict[str, str]]:
        config = config or self.config
        if not config.api_key or not config.api_key.get_secret_value().strip():
            raise ValueError("ClaudeCode 需要配置 api_key")

        raw_level = (request.thinking_level or "").strip().lower()
        effort = raw_level if raw_level in _VALID_EFFORT_LEVELS else "none"

        system_prompts: list[str] = []
        messages: list[dict[str, Any]] = []

        for message in request.messages:
            if message.role == GlobalMessageRole.SYSTEM:
                if message.content:
                    system_prompts.append(message.content)
                continue

            if message.role == GlobalMessageRole.USER:
                messages.append({"role": "user", "content": message.content})

            elif message.role == GlobalMessageRole.ASSISTANT:

                blocks: list[dict[str, Any]] = []

                # 多轮对话/工具调用恢复时，原样还原 thinking + signature 块
                raw_data = message.raw if isinstance(message.raw, dict) else {}
                thinking_blocks = raw_data.get("thinking_blocks") or []
                for tb in thinking_blocks:
                    if tb.get("thinking") and tb.get("signature"):
                        blocks.append(
                            {
                                "type": "thinking",
                                "thinking": tb["thinking"],
                                "signature": tb["signature"],
                            }
                        )

                if message.content:
                    blocks.append({"type": "text", "text": message.content})

                for call in message.tool_calls or []:
                    args = call.arguments
                    if isinstance(args, str):
                        args = json.loads(args) if args.strip() else {}
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": call.id,
                            "name": call.name,
                            "input": args or {},
                        }
                    )
                if blocks:
                    messages.append({"role": "assistant", "content": blocks})

            elif message.role == GlobalMessageRole.TOOL:
                tool_result_block = {
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id,
                    "content": (
                        message.content
                        if isinstance(message.content, str)
                        else json.dumps(message.content, ensure_ascii=False)
                    ),
                }
                if (
                    messages
                    and messages[-1]["role"] == "user"
                    and isinstance(messages[-1]["content"], list)
                ):
                    messages[-1]["content"].append(tool_result_block)
                else:
                    messages.append({"role": "user", "content": [tool_result_block]})

        body: dict[str, Any] = {
            "model": config.model,
            "messages": messages,
            "max_tokens": request.max_tokens or 4096,
        }

        if system_prompts:
            body["system"] = "\n\n".join(system_prompts)

        # 使用 adaptive / disabled + output_config.effort 配置思考强度
        if effort == "default":
            body["thinking"] = {"type": "adaptive"}
        elif effort == "none":
            body["thinking"] = {"type": "disabled"}
        else:
            body["thinking"] = {"type": "adaptive"}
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
            "content-type": "application/json",
        }
        return body, headers

    @staticmethod
    def _handler_event(data: Any,
                       text: list[str],
                       active_blocks: dict[int, dict[str, Any]],
                       completed_tool_uses: list[dict[str, Any]],
                       completed_thinking_blocks: list[dict[str, Any]],
                       model: str,
                       request: ModelRequest,
                       response_id: str,
                       last_created: int,
                       thinking_end_flag: dict[str, Any],
                       ) -> List[Message] | None:

        event = data.get("type")
        parent_message_id = request.parent_message_id

        idx = data.get("index", 0)
        created = last_created + idx

        if event == ClaudeCodeResponseEvent.MESSAGE_START.value:
            response = data.get("message") or {}
            response_id = response.get("id", response_id)

            return [Message(
                id=response_id,
                parent_message_id=parent_message_id,
                created=last_created,
                model=model,
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.START,
                finish_reason=event,
                content="",
                raw=data,
            )]

        # start event, include thinking text tool
        elif event == ClaudeCodeResponseEvent.CONTENT_BLOCK_START:
            block = data.get("content_block") or {}
            b_type = block.get("type")

            if b_type == "thinking":
                initial_thinking = block.get("thinking") or ""
                thinking_id = uuid_str()
                active_blocks[idx] = {
                    "type": "thinking",
                    "id": thinking_id,
                    "parts": [initial_thinking] if initial_thinking else [],
                    "signature": block.get("signature") or "",
                }

                thinking_start = Message(
                    id=thinking_id,
                    parent_message_id=parent_message_id or response_id,
                    created=created,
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

                return [thinking_start,thinking_item_start]

            elif b_type == "tool_use" or b_type == "text":

                # send thinking end event
                msgs = []

                if not thinking_end_flag.get("send",False) :
                    thinking_text = ""
                    for cache_block in completed_thinking_blocks:
                        thinking_text += cache_block.get("thinking", "") + "\n"

                    thinking_end = Message(
                            id=uuid_str(),
                            parent_message_id=parent_message_id,
                            created=created,
                            model=model,
                            role=GlobalMessageRole.ASSISTANT,
                            status=GlobalMessageStatus.THINKING_END,
                            finish_reason="",
                            content=thinking_text,
                            raw={"thinking_blocks":completed_thinking_blocks},
                        )
                    thinking_end_flag.setdefault("send",True)

                    msgs.append(thinking_end)

                if b_type == "tool_use":
                    tool_id = block.get("id", uuid_str())
                    active_blocks[idx] = {
                        "type": "tool_use",
                        "id": tool_id,
                        "name": block.get("name", ""),
                        "input_json": "",
                        "initial_input": block.get("input"),
                    }

                elif b_type == "text":

                    active_blocks[idx] = {"type": "text", "id": response_id}

                    delta_msg = Message(
                        id=response_id,
                        parent_message_id=parent_message_id,
                        created=created,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.MESSAGE_START,
                        finish_reason=event,
                        content="",
                        raw=data,
                    )

                    msgs.append(delta_msg)

                if len(msgs) > 0:
                    return msgs


        # delta event, include thinking text tool
        elif event == ClaudeCodeResponseEvent.CONTENT_BLOCK_DELTA:
            delta = data.get("delta") or {}
            d_type = delta.get("type")

            block_state = active_blocks.get(idx)

            if d_type == "thinking_delta":
                thinking_text = delta.get("thinking") or ""

                if thinking_text and block_state and block_state["type"] == "thinking":
                    block_state["parts"].append(thinking_text)
                    return [Message(
                        id=block_state["id"],
                        parent_message_id=parent_message_id or response_id,
                        created=created,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.THINKING_ITEM_DELTA,
                        finish_reason=event,
                        content=thinking_text,
                        raw=data,
                    )]

            elif d_type == "signature_delta":
                sig = delta.get("signature") or ""
                if sig and block_state and block_state["type"] == "thinking":
                    block_state["signature"] += sig

            # tool params
            elif d_type == "input_json_delta":
                partial = delta.get("partial_json") or ""
                if block_state and block_state["type"] == "tool_use":
                    block_state["input_json"] += partial

            elif d_type == "text_delta":
                content = delta.get("text") or ""

                text.append(content)
                return [Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_DELTA,
                    finish_reason=event,
                    content=content,
                    raw=data,
                )]

        # thinking tool block end event
        elif event == ClaudeCodeResponseEvent.CONTENT_BLOCK_STOP:
            block_state = active_blocks.get(idx, None)
            if not block_state:
                return None

            block_type = block_state["type"]

            if block_type == "thinking":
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
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_ITEM_END,
                    finish_reason=event,
                    content="\n",
                    raw=data,
                )

                return [thinking_item_end]

            elif block_type == "tool_use":

                raw_json = block_state["input_json"].strip()
                parsed_args = (
                    json.loads(raw_json)
                    if raw_json
                    else (block_state.get("initial_input") or {})
                )
                completed_tool_uses.append(
                    {
                        "id": block_state["id"],
                        "name": block_state["name"],
                        "arguments": parsed_args,
                    }
                )

            elif block_type == "text":

                merge_text = "".join(text)
                return [Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_END,
                    finish_reason=event,
                    content=merge_text,
                    tool_calls=None,
                    raw=data,
                )]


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

            merge_text = "".join(text)

            if stop_reason == 'end_turn':
                merge_text = "".join(text)
                return [Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.STOP,
                    finish_reason=stop_reason,
                    content=merge_text,
                    tool_calls=None,
                    raw=data,
                    **token_usage,
                )]

            elif stop_reason == 'tool_use':

                calls = [
                    ModelAdapter._tool_call(request, item["id"], item["name"], item["arguments"])
                    for item in completed_tool_uses
                ]

                tool_msg = "Run Tools" if not merge_text else merge_text

                return [Message(
                    id=uuid_str(),
                    parent_message_id=parent_message_id or response_id,
                    created=created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.TOOL_CALLING,
                    finish_reason=stop_reason,
                    content=tool_msg,
                    tool_calls=calls,
                    raw=data,
                    **token_usage,
                )]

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
        last_created = int(time.time())
        thinking_end_flag = {}

        try:
            async with aclosing(self._stream_post("messages", body, headers)) as events:
                async for data in events:
                    event_type = data.get("type")

                    if event_type == ClaudeCodeResponseEvent.ERROR:
                        err_info = data.get("error") or {}
                        raise ModelError(f"Claude 流式返回错误: {err_info.get('message', data)}")


                    # init data
                    if event_type == ClaudeCodeResponseEvent.MESSAGE_START.value:
                        response = data.get("message") or {}
                        response_id = response.get("id", response_id)

                    messages = self._handler_event(data=data,
                                        text=text_parts,
                                        active_blocks=active_blocks,
                                        completed_tool_uses=completed_tool_uses,
                                        completed_thinking_blocks=completed_thinking_blocks,
                                        model=config_model,
                                        request=request,
                                        response_id=response_id,
                                        last_created=last_created,
                                        thinking_end_flag=thinking_end_flag)

                    if messages:
                        for message in message:
                            yield message

        except ModelError:
            logger.exception("claude sse error")
            raise
        except Exception as e:
            logger.exception("claude stream unexpected error: {}", e)
            raise ModelError(f"Claude 流式解析异常: {e}") from e

    async def complete(self, request: ModelRequest, config: ModelConfig | None = None) -> Message:
        raise ModelError("Not supported")
