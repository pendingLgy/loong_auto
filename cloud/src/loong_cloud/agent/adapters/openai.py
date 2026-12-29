"""OpenAI Responses API (/v1/responses) 协议适配器。"""

import json
import time
from contextlib import aclosing
from enum import Enum
from typing import Any

from loguru import logger
from loong_contracts.agent.models import Message, ModelRequest
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils.datetime_util import now_mills
from loong_contracts.utils.uuid_util import uuid_str

from loong_cloud.agent.adapters.base import ModelAdapter, ModelError
from loong_cloud.config.config_model import ModelConfig


class OpenAIResponseEvent(str, Enum):
    """OpenAI Responses SSE event"""

    RESPONSE_FAILED = "response.failed"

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
        for index, message in enumerate(request.messages):
            if message.role == GlobalMessageRole.SYSTEM.value:
                messages.append(
                    {
                        "role": "system",
                        "type": "message",
                        "content": [{"type": "input_text", "text": message.content}],
                    }
                )
                continue

            if message.role == GlobalMessageRole.USER.value:
                messages.append(
                    {
                        "role": message.role,
                        "type": "message",
                        "content": [{"type": "input_text", "text": message.content}],
                    }
                )
                continue

            provider = message.provider

            if provider == "openai":
                if message.role == GlobalMessageRole.ASSISTANT.value:
                    raw_data = message.raw if isinstance(message.raw, dict) else {}

                    if message.status == GlobalMessageStatus.STOP:
                        response = raw_data.get("response", {})
                        output = response.get("output", [])
                        first_text_item = next(
                            (item for item in output if isinstance(item, dict) and item.get("type") == "message"),
                            None,
                        )

                        messages.append(
                            {
                                "id": first_text_item.get("id") if first_text_item else message.id,
                                "role": message.role,
                                "type": "message",
                                "content": [
                                    {
                                        "type": "output_text",
                                        "text": message.content,
                                        "status": message.finish_reason,
                                    }
                                ],
                            }
                        )

                    elif message.status == GlobalMessageStatus.TOOL_CALLING:
                        if message.tool_calls:
                            item_tools = [
                                {
                                    "type": "function_call",
                                    "call_id": call.id,
                                    "name": call.name,
                                    "arguments": (call.arguments if isinstance(call.arguments, str) else json.dumps(call.arguments, ensure_ascii=False)),
                                }
                                for call in message.tool_calls
                            ]
                            messages.extend(item_tools)

                    elif message.status == GlobalMessageStatus.THINKING_END:

                        # 检查当前消息之后是否还有新的 USER 消息（工具结果回传不属于新 USER 消息）
                        has_subsequent_user_msg = any(msg.role == GlobalMessageRole.USER for msg in
                                                      request.messages[index + 1:])

                        # 仅在当前助手轮次属于最新交互链（尚未开启下一轮用户提问）时，保留思考块并置于最前
                        if not has_subsequent_user_msg:
                            item = raw_data.get("item")
                            if item and item.get("id"):
                                reason = {
                                    "id": item.get("id"),
                                    "type": "reasoning",
                                    "summary": [
                                        {
                                            "text": sm.get("text"),
                                            "type": "summary_text",
                                        }
                                        for sm in item.get("summary", [])
                                    ],
                                    "encrypted_content": item.get("encrypted_content"),
                                }

                                messages.append(reason)

                elif message.role == GlobalMessageRole.TOOL.value:
                    output_str = message.content if isinstance(message.content, str) else json.dumps(message.content, ensure_ascii=False)
                    messages.append(
                        {
                            "type": "function_call_output",
                            "call_id": message.tool_call_id,
                            "output": output_str,
                        }
                    )

            else:
                if message.role == GlobalMessageRole.ASSISTANT.value:
                    messages.append(
                        {
                            "role": GlobalMessageRole.ASSISTANT,
                            "type": "message",
                            "content": [{"type": "output_text", "text": message.content}],
                        }
                    )

                elif message.role == GlobalMessageRole.TOOL.value:
                    messages.append(
                        {
                            "role": GlobalMessageRole.USER,
                            "type": "message",
                            "content": [{"type": "input_text", "text": message.content}],
                        }
                    )

        body: dict[str, Any] = {
            "model": config.model,
            "input": messages,
            "max_output_tokens": request.max_tokens,
        }

        if temperature is not None:
            body["temperature"] = temperature
        if thinking_level:
            body["reasoning"] = {"summary": "detailed", "effort": thinking_level}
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
    ) -> Message | None:

        provider = "openai"
        event = data.get("type")
        parent_message_id = request.parent_message_id

        created = first_created + data.get("output_index", 0)

        if event == OpenAIResponseEvent.RESPONSE_CREATED.value:
            return Message(
                id=response_id,
                parent_message_id=parent_message_id,
                created=created,
                provider=provider,
                model=model,
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.START,
                finish_reason=event,
                content="",
                raw=data,
            )

        elif event == OpenAIResponseEvent.RESPONSE_OUTPUT_ITEM_ADDED.value:
            item = data.get("item") or {}
            item_id = item.get("id")
            category = item.get("type")
            output_index = data.get("output_index")

            # thinking start
            if category == "reasoning":
                active_blocks[output_index] = {
                    "category": category,
                    "id": item_id,
                }

                return Message(
                    id=item_id,
                    parent_message_id=parent_message_id or response_id,
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_START,
                    finish_reason=event,
                    content="",
                    raw=data,
                )

            elif category == "message":
                active_blocks[output_index] = {
                    "category": category,
                    "id": item_id,
                }

                return Message(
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
            # 接收工具调用信息，参数获取 RESPONSE_FUNCTION_CALL_ARGUMENTS_DELTA 事件
            elif category == "function_call":
                active_blocks[output_index] = {
                    "category": category,
                    "id": item.get("call_id"),
                    "name": item.get("name"),
                    "arguments": "",
                }

        # thinking event
        elif event in [
            OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_PART_ADDED.value,
            OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_TEXT_DELTA.value,
            OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_TEXT_DONE.value,
            OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_PART_DONE.value,
        ]:
            item_id = data.get("item_id")
            summary_index = data.get("summary_index")

            final_created = created + summary_index
            # 优先使用传递过来的parent_id，解决多轮思考调用消息绑定关系。只绑定到根父节点形成两级，因为thinking消息数据assistants的子消息
            final_parent_id = parent_message_id or response_id
            if event == OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_PART_ADDED.value:
                return Message(
                    id=item_id,
                    parent_message_id=final_parent_id,
                    created=final_created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_ITEM_START,
                    finish_reason="",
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
                        created=final_created,
                        provider=provider,
                        model=model,
                        role=GlobalMessageRole.ASSISTANT,
                        status=GlobalMessageStatus.THINKING_ITEM_DELTA,
                        finish_reason="",
                        content=content,
                        raw=data,
                    )

            elif event == OpenAIResponseEvent.RESPONSE_REASONING_SUMMARY_TEXT_DONE.value:
                item_id = data.get("item_id", response_id)
                return Message(
                    id=item_id,
                    parent_message_id=final_parent_id,
                    created=final_created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_ITEM_END,
                    finish_reason="",
                    content="\n",
                    raw=data,
                )

        # answer event
        elif event in [OpenAIResponseEvent.RESPONSE_OUTPUT_TEXT_DELTA.value]:
            content = data.get("delta", "")
            if not self._stop:
                text.append(content)

            return Message(
                id=response_id,
                parent_message_id=parent_message_id,
                created=created,
                provider=provider,
                model=model,
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.MESSAGE_DELTA,
                finish_reason="",
                content=content,
                raw=data,
            )

        # tool event arguments，工具参数增量返回
        elif event == OpenAIResponseEvent.RESPONSE_FUNCTION_CALL_ARGUMENTS_DELTA.value:
            content = data.get("delta", "")
            output_index = data.get("output_index")

            block_state = active_blocks.get(output_index)
            block_state["arguments"] += content

        # 单块结束
        elif event == OpenAIResponseEvent.RESPONSE_OUTPUT_ITEM_DONE.value:
            item = data.get("item") or {}
            finish_reason = item.get("status", "")
            output_index = data.get("output_index")

            block_state = active_blocks.get(output_index)

            item_id = block_state.get("id")
            category = block_state.get("category")

            if category == "reasoning":

                thinking_blocks = {
                    "type": item.get("type"),
                    "id": item.get("id"),
                    "summary": item.get("summary", []),  # key: type and text
                    "content": item.get("content", []),
                    "encrypted_content": item.get("encrypted_content"),
                }

                # include all thinking data
                completed_thinking_blocks.append(thinking_blocks)

                content = ""
                summary = item.get("summary", [])
                for summary_item in summary:
                    content += "\n" + summary_item.get("text", "")

                return Message(
                    id=item_id,
                    parent_message_id=parent_message_id or response_id,
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.THINKING_END,
                    finish_reason=finish_reason,
                    content=content,
                    raw=data,
                )

            elif category == "function_call":
                raw_json = block_state["arguments"].strip()
                parsed_args = json.loads(raw_json) if raw_json else {}
                completed_tool_uses.append(
                    {
                        "id": block_state["id"],
                        "name": block_state["name"],
                        "arguments": parsed_args,
                    }
                )

            elif category == "message":
                item_id = item.get("id", {})
                content = item.get("content", None)
                text = content[0].get("text") if content else ""

                return Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.MESSAGE_END,
                    finish_reason=finish_reason,
                    content=text,
                    raw=data,
                )

        elif event == OpenAIResponseEvent.RESPONSE_COMPLETED.value:
            response = data.get("response") or {}
            finish_reason = response.get("status", "")
            usage = response.get("usage") or {}
            token_usage = {
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "total_tokens": usage.get(
                    "total_tokens",
                    usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
                ),
            }

            if len(completed_tool_uses) > 0:
                calls = []
                for item in completed_tool_uses:
                    call = ModelAdapter._tool_call(request, item["id"], item["name"],(item["arguments"] or {}))
                    if call:
                        calls.append(call)

                tool_msg = "" if len(text) < 1 else "".join(text)

                return Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.TOOL_CALLING,
                    finish_reason=finish_reason,
                    content=tool_msg,
                    tool_calls=calls,
                    raw=data,
                    **token_usage,
                )
            else:
                return Message(
                    id=response_id,
                    parent_message_id=parent_message_id,
                    created=created,
                    provider=provider,
                    model=model,
                    role=GlobalMessageRole.ASSISTANT,
                    status=GlobalMessageStatus.STOP,
                    finish_reason=finish_reason,
                    content="".join(text),
                    tool_calls=None,
                    raw=data,
                    **token_usage,
                )

        elif event == OpenAIResponseEvent.RESPONSE_FAILED.value:
            return Message(
                id=response_id,
                parent_message_id=parent_message_id,
                created=created,
                provider=provider,
                model=model,
                role=GlobalMessageRole.ASSISTANT,
                status=GlobalMessageStatus.STOP,
                finish_reason=event,
                content="",
                raw=data,
            )

        elif event in [OpenAIResponseEvent.RESPONSE_IN_PROGRESS,
                       OpenAIResponseEvent.RESPONSE_CONTENT_PART_ADDED,
                       OpenAIResponseEvent.RESPONSE_METADATA,
                       OpenAIResponseEvent.RESPONSE_OUTPUT_TEXT_DONE,
                       OpenAIResponseEvent.RESPONSE_CONTENT_PART_DONE,
                       OpenAIResponseEvent.RESPONSE_FUNCTION_CALL_ARGUMENTS_DONE
                       ]:

            logger.info("UnHandle event:{}, data:{}", event,
                           json.dumps(data, ensure_ascii=False))


        else:
            logger.warning("Unknown event:{}, data:{}", event, json.dumps(data, ensure_ascii=False))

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

        logger.debug(f"openai_msg:\n{json.dumps(body,ensure_ascii=False)}")

        try:
            async with aclosing(self._stream_post("v1/responses", body, headers)) as events:
                async for data in events:
                    event_type = data.get("type")

                    # init data
                    if event_type == OpenAIResponseEvent.RESPONSE_CREATED.value:
                        response = data.get("response") or {}
                        response_id = response.get("id", response_id)

                    message = self._handler_event(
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
                    if message:

                        if message.status == GlobalMessageStatus.ERROR:
                            logger.warning("sse error. data:{}",
                                           request.model_dump_json(ensure_ascii=False))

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
                "openai stream unexpected error. response_id={}, event_type={}",
                response_id,
                event_type,
            )
            raise ModelError(f"OpenAI 流式解析异常: {e}") from e

    async def complete(self, request: ModelRequest, config: ModelConfig | None = None) -> Message:
        raise ModelError("Not supported")
