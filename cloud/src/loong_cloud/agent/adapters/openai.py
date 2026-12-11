"""OpenAI Chat Completions 协议及兼容供应商。"""

import json
import time
from contextlib import aclosing
from enum import Enum

from loguru import logger

from loong_cloud.agent.adapters.base import ModelAdapter, ModelError
from loong_cloud.config.config_model import ModelConfig
from loong_contracts.agent.models import Message, ModelRequest
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus


class OpenAIResponseEvent(str, Enum):
    """
        openai response sse event
    """

    RESPONSE_CREATED = "response.created"
    RESPONSE_IN_PROGRESS = "response.in_progress"
    RESPONSE_OUTPUT_ITEM_ADDED = "response.output_item.added"

    # text event
    RESPONSE_CONTENT_PART_ADDED = "response.content_part.added"
    RESPONSE_OUTPUT_TEXT_DELTA = "response.output_text.delta"
    RESPONSE_OUTPUT_TEXT_DONE = "response.output_text.done"
    RESPONSE_CONTENT_PART_DONE = "response.content_part.done"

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
        if thinking_level and thinking_level not in ['none', 'low', 'medium', 'high', 'xhigh', 'max']:
            thinking_level = None

        messages = []
        for message in request.messages:

            if message.role == GlobalMessageRole.USER.value:
                item = {"role": message.role, "type": "message",
                        "content": [{"type": "input_text", "text": message.content}]}
                messages.append(item)

            elif message.role == GlobalMessageRole.ASSISTANT.value:
                item = { "role": message.role,"type": "message",
                         "content": [{"type": "output_text", "text": message.content}]}
                messages.append(item)
                if message.tool_calls:
                    item_tools = [{
                        "type": "function_call",
                        "call_id": call.id,
                        "name":  call.name,
                        "arguments": json.dumps(call.arguments, ensure_ascii=False),

                    }
                    for call in message.tool_calls]

                    messages.extend(item_tools)

            elif message.role == GlobalMessageRole.TOOL.value:
                item = {
                    "type": "function_call_output",
                    "call_id": message.tool_call_id,
                    "output": message.content,
                }

                messages.append(item)
            else:
              continue



        body = {
            "model": config.model,
            "input": messages,
            "max_output_tokens": request.max_tokens,
        }

        if temperature is not None:
            body["temperature"] = temperature
        if thinking_level:
            body["reasoning"] = {"effort": thinking_level}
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

    async def stream(self, request: ModelRequest, config: ModelConfig | None = None):
        config = config or self.config
        parent_message_id = request.parent_message_id
        body, headers = self._prepare(request, config)
        body["stream"] = True
        config_model = config.model
        text, final_tool_calls, chunks = [], {}, []
        response_id = None
        last_created = 0

        # print(f"msg:{json.dumps(body,ensure_ascii=False)}")
        try:
            async with aclosing(self._stream_post("v1/responses", body, headers)) as events:
                async for data in events:

                    # print(f"openai_data: {json.dumps(data, ensure_ascii=False)}")

                    chunks.append(data)

                    type = data.get("type")
                    sequence_number: int = data.get("sequence_number")

                    if type == OpenAIResponseEvent.RESPONSE_CREATED.value:
                        response = data.get("response", None)
                        model = response.get("model", config_model)

                        # not message id, the message id different with response_id
                        response_id = response.get("id", response_id)
                        last_created = response.get("created_at", last_created) + sequence_number

                        yield Message(id=response_id,
                                      parent_message_id=parent_message_id,
                                      created=last_created,
                                      model=model,
                                      role=GlobalMessageRole.ASSISTANT,
                                      status=GlobalMessageStatus.START, finish_reason=type,
                                      content="", raw=data)

                    elif type == OpenAIResponseEvent.RESPONSE_OUTPUT_TEXT_DELTA.value:
                        content = data.get("delta", "")
                        text.append(content)
                        yield Message(id=response_id,
                                      parent_message_id=parent_message_id,
                                      created=last_created,
                                      model=model,
                                      role=GlobalMessageRole.ASSISTANT,
                                      status=GlobalMessageStatus.RUNNING, finish_reason=type,
                                      content=content, raw=data)

                    elif type == OpenAIResponseEvent.RESPONSE_OUTPUT_ITEM_ADDED:
                        item = data.get("item",{})
                        output_index = data.get("output_index")
                        item_type = item.get("type",None)
                        if item_type == "function_call":
                            final_tool_calls[output_index] = {"id": item.get("call_id"), "name": item.get("name"), "arguments": ""}

                    elif type == OpenAIResponseEvent.RESPONSE_FUNCTION_CALL_ARGUMENTS_DELTA.value:
                        content = data.get("delta", "")
                        output_index = data.get("output_index")
                        call = final_tool_calls[output_index]
                        if call:
                            call["arguments"] += content


                    elif type == OpenAIResponseEvent.RESPONSE_FUNCTION_CALL_ARGUMENTS_DONE.value:
                        # 每一个工具调用参数处理完成都会触发一次，如果存在多个工具调用。这里无法返回多个工具的数据
                        continue

                    elif type == OpenAIResponseEvent.RESPONSE_COMPLETED.value:

                        response = data.get("response", None)
                        usage = response.get("usage", {}) if response else {}
                        token_usage = {
                            "input_tokens": usage.get("input_tokens", 0),
                            "output_tokens": usage.get("output_tokens", 0),
                            "total_tokens": usage.get("total_tokens",
                                                      usage.get("input_tokens", 0) + usage.get(
                                                          "output_tokens", 0)),
                        }

                        if len(final_tool_calls) > 0:
                            calls = [self._tool_call(request, item["id"], item["name"],
                                                     json.loads(item["arguments"] or "{}"))
                                     for _, item in sorted(final_tool_calls.items())]

                            merge_text = "".join(text)
                            tool_msg = "Run Tools" if len(merge_text) < 1 else merge_text

                            yield Message(id=response_id,
                                          parent_message_id=parent_message_id,
                                          created=last_created,
                                          model=model,
                                          role=GlobalMessageRole.ASSISTANT,
                                          status=GlobalMessageStatus.TOOL_CALLING,
                                          finish_reason=type,
                                          content=tool_msg,
                                          tool_calls=calls,
                                          **token_usage)
                        else:

                            yield Message(id=response_id,
                                          parent_message_id=parent_message_id,
                                          created=int(time.time()),
                                          model=model,
                                          role=GlobalMessageRole.ASSISTANT,
                                          status=GlobalMessageStatus.STOP,
                                          finish_reason=type, content="".join(text), tool_calls=None,
                                          **token_usage)

        except ModelError as e:
            logger.exception("sse error:")
            raise e

    async def complete(self, request: ModelRequest, config: ModelConfig | None = None) -> Message:
        config = config or self.config
        body, headers = self._prepare(request, config)
        data = await self._post("chat/completions", body, headers)
        try:
            choice = data["choices"][0]
            message = choice["message"]
            calls = [self._tool_call(request, call_id=call["id"], name=call["function"]["name"],
                                     arguments=json.loads(call["function"]["arguments"]))
                     for call in message.get("tool_calls", [])]
            usage = data.get("usage") or {}
            token_usage = dict(
                input_tokens=usage.get("prompt_tokens", 0),
                output_tokens=usage.get("completion_tokens", 0),
                total_tokens=usage.get("total_tokens",
                                       usage.get("prompt_tokens", 0) + usage.get(
                                           "completion_tokens", 0)),
            )

            return Message(model=data.get("model", config.model),
                           id=data.get("id"),
                           created=data.get("created"),
                           role=GlobalMessageRole.ASSISTANT,
                           content=message.get("content") or "",
                           tool_calls=calls,
                           raw=data,
                           finish_reason=choice.get("finish_reason"),
                           status=GlobalMessageStatus.STOP, **token_usage)

        except (KeyError, IndexError, TypeError, ValueError):
            raise ModelError("OpenAI 兼容接口返回了无效响应") from None
