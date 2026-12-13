"""OpenAI Responses API (/v1/responses) 协议适配器。"""

import json
import time
from contextlib import aclosing
from enum import Enum
from typing import Any

from loguru import logger

from loong_cloud.agent.adapters.base import ModelAdapter, ModelError
from loong_cloud.config.config_model import ModelConfig
from loong_contracts.agent.models import Message, ModelRequest
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils.uuid_util import uuid_str


class OpenAIResponseEvent(str, Enum):
    """OpenAI Responses SSE event"""

    RESPONSE_CREATED = "response.created"
    RESPONSE_IN_PROGRESS = "response.in_progress"
    RESPONSE_OUTPUT_ITEM_ADDED = "response.output_item.added"

    # text event
    RESPONSE_CONTENT_PART_ADDED = "response.content_part.added"
    RESPONSE_OUTPUT_TEXT_DELTA = "response.output_text.delta"
    RESPONSE_OUTPUT_TEXT_DONE = "response.output_text.done"
    RESPONSE_CONTENT_PART_DONE = "response.content_part.done"

    # reasoning event
    RESPONSE_REASONING_SUMMARY_PART_ADDED = "response.reasoning_summary_part.added"
    RESPONSE_REASONING_SUMMARY_TEXT_DELTA = "response.reasoning_summary_text.delta"
    RESPONSE_REASONING_SUMMARY_TEXT_DONE = "response.reasoning_summary_text.done"
    RESPONSE_REASONING_SUMMARY_PART_DONE = "response.reasoning_summary_part.done"

    # function call event
    RESPONSE_FUNCTION_CALL_ARGUMENTS_DELTA = "response.function_call_arguments.delta"
    RESPONSE_FUNCTION_CALL_ARGUMENTS_DONE = "response.function_call_arguments.done"

    RESPONSE_OUTPUT_ITEM_DONE = "response.output_item.done"
    RESPONSE_METADATA = "response.metadata"
    RESPONSE_COMPLETED = "response.completed"


class OpenAIAdapter(ModelAdapter):

    def _prepare(self, request: ModelRequest, config: ModelConfig | None = None):
        config = config or self.config
        temperature = request.temperature if request.temperature is not None else config.temperature

        thinking_level = request.thinking_level if request.thinking_level else None
        if thinking_level and thinking_level not in ["none", "low", "medium", "high", "xhigh", "max"]:
            thinking_level = None

        messages: list[dict[str, Any]] = []
        for message in request.messages:
            if message.role == GlobalMessageRole.SYSTEM.value:
                if message.content:
                    messages.append({
                        "role": "system",
                        "type": "message",
                        "content": [{"type": "input_text", "text": message.content}],
                    })

            elif message.role == GlobalMessageRole.USER.value:
                messages.append({
                    "role": message.role,
                    "type": "message",
                    "content": [{"type": "input_text", "text": message.content}],
                })

            elif message.role == GlobalMessageRole.ASSISTANT.value:

                # 同源协议校验：原样还原 Responses API 的 reasoning 推理项
                raw_data = message.raw if isinstance(message.raw, dict) else {}
                if raw_data.get("provider") == "openai":
                    data = raw_data.get("data") or {}
                    response = data.get("response") or {}
                    output = response.get("output") or []
                    for r_item in output:
                        if isinstance(r_item, dict) and r_item.get("type") == "reasoning":
                            messages.append(r_item)

                messages.append({
                    "role": message.role,
                    "type": "message",
                    "content": [{"type": "output_text", "text": message.content}],
                })

                if message.tool_calls:
                    item_tools = [
                        {
                            "type": "function_call",
                            "call_id": call.id,
                            "name": call.name,
                            "arguments": (
                                call.arguments
                                if isinstance(call.arguments, str)
                                else json.dumps(call.arguments, ensure_ascii=False)
                            ),
                        }
                        for call in message.tool_calls
                    ]
                    messages.extend(item_tools)

            elif message.role == GlobalMessageRole.TOOL.value:
                output_str = (
                    message.content
                    if isinstance(message.content, str)
                    else json.dumps(message.content, ensure_ascii=False)
                )
                messages.append({
                    "type": "function_call_output",
                    "call_id": message.tool_call_id,
                    "output": output_str,
                })

        body: dict[str, Any] = {
            "model": config.model,
            "input": messages,
            "max_output_tokens": request.max_tokens,
        }

        if temperature is not None:
            body["temperature"] = temperature
        if thinking_level:
            body["reasoning"] = {
                "summary": "detailed",
                "effort": thinking_level
            }
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "name": tool.name,
                    "description": tool.description,
                    "strict": True,
                    "parameters": {
                        "type": "object",
                        "properties": (props := tool.parameters.get("properties", {})),
                        "required": list(props.keys()),
                        "additionalProperties": False,
                    },
                }
                for tool in request.tools
            ]

        headers = {}
        if config.api_key:
            headers["Authorization"] = f"Bearer {config.api_key.get_secret_value()}"
        return body, headers

    @staticmethod
    def _handler_event(data:Any,
                       text: list[str],
                       final_tool_calls: dict[int, dict[str, Any]],
                       done_reasoning_items: list[dict[str, Any]],
                       model: str,
                       request: ModelRequest,
                       response_id: str,
                       last_created: int,
                      ) -> Message | None:

        event = data.get("type")
        parent_message_id = request.parent_message_id

        if event == OpenAIResponseEvent.RESPONSE_CREATED.value:
            return Message(
                id=response_id,
                parent_message_id=parent_message_id,
                created=last_created,
                model=model,
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.START,
                finish_reason=event,
                content="",
                raw=data,
            )

        elif event == OpenAIResponseEvent.RESPONSE_OUTPUT_ITEM_ADDED.value:
            item = data.get("item") or {}
            type = item.get("type")
            output_index = data.get("output_index")

            # thinking start
            if type == "reasoning":
                item_id = item.get("id")
                final_parent_id = parent_message_id if parent_message_id else response_id
                return Message(
                    id=item_id,
                    parent_message_id=final_parent_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_START,
                    finish_reason=event,
                    content="",
                    raw=data,
                )
            elif type == "message":
                item_id = item.get("id")
                final_parent_id = parent_message_id if parent_message_id else response_id
                return Message(
                    id=item_id,
                    parent_message_id=final_parent_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_START,
                    finish_reason=event,
                    content="",
                    raw=data,
                )
            # 接收工具调用信息，参数获取 RESPONSE_FUNCTION_CALL_ARGUMENTS_DELTA 事件
            elif item.get("type") == "function_call" and output_index is not None:
                final_tool_calls[output_index] = {
                    "id": item.get("call_id"),
                    "name": item.get("name"),
                    "arguments": "",
                }

        # thinking event
        elif event in [OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_PART_ADDED.value,
                       OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_TEXT_DELTA.value,
                       OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_TEXT_DONE.value,
                       OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_PART_DONE.value,
                       ]:

            # 优先使用传递过来的parent_id，解决多轮思考调用消息绑定关系。只绑定到根父节点形成两级，因为thinking消息数据assistants的子消息
            final_parent_id = parent_message_id if parent_message_id else response_id
            if event == OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_PART_ADDED.value:
                item_id = data.get("item_id", response_id)
                return Message(
                    id=item_id,
                    parent_message_id=final_parent_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_ITEM_START,
                    finish_reason=event,
                    content="",
                    raw=data,
                )
            elif event == OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_TEXT_DELTA.value:
                content = data.get("delta", "")
                item_id = data.get("item_id", response_id)
                if content:
                    return Message(
                        id=item_id,
                        parent_message_id=final_parent_id,
                        created=last_created,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.THINKING_ITEM_DELTA,
                        finish_reason=event,
                        content=content,
                        raw=data,
                    )
            elif event == OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_TEXT_DONE.value:
                item_id = data.get("item_id", response_id)
                return Message(
                    id=item_id,
                    parent_message_id=final_parent_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_ITEM_END,
                    finish_reason=event,
                    content="\n",
                    raw=data,
                )

        # answer event
        elif event in [OpenAIResponseEvent.RESPONSE_OUTPUT_TEXT_DELTA.value]:
            content = data.get("delta", "")
            text.append(content)
            return Message(
                id=response_id,
                parent_message_id=parent_message_id,
                created=last_created,
                model=model,
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.MESSAGE_DELTA,
                finish_reason=event,
                content=content,
                raw=data,
            )

        # tool event arguments，工具参数增量返回
        elif event == OpenAIResponseEvent.RESPONSE_FUNCTION_CALL_ARGUMENTS_DELTA.value:
            content = data.get("delta", "")
            output_index = data.get("output_index")
            call = final_tool_calls.get(output_index)
            if call:
                call["arguments"] += content

        # 单块结束，包含消息，thinking
        elif event == OpenAIResponseEvent.RESPONSE_OUTPUT_ITEM_DONE.value:
            # 实时记录已完成的 reasoning 项作为兜底
            item = data.get("item") or {}

            # 获取thinking 完整内容，包含所有thinking与加密内容
            if item.get("type") == "reasoning":
                done_reasoning_items.append(item)
                item_id = item.get("id")

                content = ''
                for reasoning in done_reasoning_items:
                    summary = reasoning.get("summary", [])
                    for summary_item in summary:
                        content += "\n"+summary_item.get("text","")

                # thinking 存在多轮。这里出来单个thinking多轮的结束状态
                final_parent_id = parent_message_id if parent_message_id else response_id
                return Message(
                    id=item_id,
                    parent_message_id=final_parent_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_END,
                    finish_reason=event,
                    content=content,
                    raw=data,
                )
            elif item.get("type") == "message":
                item_id = item.get("id",{})
                content = item.get("content",None)
                text = content[0].get('text') if content else ""
                # thinking 存在多轮。这里出来单个thinking多轮的结束状态
                final_parent_id = parent_message_id if parent_message_id else response_id
                return Message(
                    id=item_id,
                    parent_message_id=final_parent_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_END,
                    finish_reason=event,
                    content=text,
                    raw=data
                )

        elif event == OpenAIResponseEvent.RESPONSE_COMPLETED.value:
            response = data.get("response") or {}
            usage = response.get("usage") or {}
            token_usage = {
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "total_tokens": usage.get(
                    "total_tokens",
                    usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
                ),
            }

            merge_text = "".join(text)

            final_raw = {
                "provider":"openai",
                "data":data
            }
            if len(final_tool_calls) > 0:
                calls = [
                    ModelAdapter._tool_call(
                        request,
                        item["id"],
                        item["name"],
                        json.loads(item["arguments"] or "{}"),
                    )
                    for _, item in sorted(final_tool_calls.items())
                ]
                tool_msg = "Run Tools" if len(merge_text) < 1 else merge_text

                return Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=last_created,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.TOOL_CALLING,
                    finish_reason=event,
                    content=tool_msg,
                    tool_calls=calls,
                    raw=final_raw,
                    **token_usage,
                )
            else:
                return Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=int(time.time()),
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.STOP,
                    finish_reason=event,
                    content=merge_text,
                    tool_calls=None,
                    raw=final_raw,
                    **token_usage,
                )

    async def stream(self, request: ModelRequest, config: ModelConfig | None = None):
        config = config or self.config
        body, headers = self._prepare(request, config)
        body["stream"] = True

        config_model = config.model

        text: list[str] = [] # delta message
        final_tool_calls: dict[int, dict[str, Any]] = {} # tool data
        done_reasoning_items: list[dict[str, Any]] = [] # thinking data

        response_id = uuid_str()
        last_created = int(time.time())

        # print(f"msg:{json.dumps(body,ensure_ascii=False)}")

        try:
            async with aclosing(self._stream_post("v1/responses", body, headers)) as events:
                async for data in events:
                    event_type = data.get("type")
                    sequence_number: int = data.get("sequence_number") or 0

                    # init data
                    if event_type == OpenAIResponseEvent.RESPONSE_CREATED.value:
                        response = data.get("response") or {}
                        response_id = response.get("id", response_id)
                        last_created = response.get("created_at", last_created)

                    new_created = last_created + sequence_number
                    message = self._handler_event(data=data,
                                        text=text,
                                        final_tool_calls=final_tool_calls,
                                        done_reasoning_items=done_reasoning_items,
                                        model=config_model,
                                        request=request,
                                        response_id=response_id,
                                        last_created=new_created)
                    if message:
                        yield message

        except ModelError as e:
            logger.exception("sse error:")
            raise e

    async def complete(self, request: ModelRequest, config: ModelConfig | None = None) -> Message:
        raise ModelError("Not supported")
