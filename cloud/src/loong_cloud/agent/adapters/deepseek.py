"""DeepSeek 的 OpenAI 兼容 Chat Completions 接口。"""
import json
import time
from contextlib import aclosing
from copy import copy
from typing import Any

from loguru import logger

from loong_cloud.agent.adapters import ModelError, ModelAdapter
from loong_cloud.config.config_model import ModelConfig
from loong_contracts.agent.models import Message, ModelRequest
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils.uuid_util import uuid_str


class DeepSeekAdapter(ModelAdapter):

    def _prepare(self, request: ModelRequest, config: ModelConfig | None = None):
        config = config or self.config
        if not config.api_key or not config.api_key.get_secret_value().strip():
            raise ValueError("DeepSeek 需要配置 api_key")

        config = config or self.config
        temperature = request.temperature if request.temperature is not None else config.temperature
        # none, low, high, max
        thinking_level = request.thinking_level if request.thinking_level and request.thinking_level != 'default' else 'none'
        if thinking_level not in ['none', 'low', 'high', 'max']:
            thinking_level = 'none'

        messages = []
        for index, message in enumerate(request.messages):

            if message.role == GlobalMessageRole.SYSTEM:
                messages.append({"role": "system", "content": message.content})
                continue

            if message.role == GlobalMessageRole.USER:
                messages.append({"role": "user", "content": message.content})
                continue

            provider = message.provider

            if provider == "deepseek":
                if message.role == GlobalMessageRole.ASSISTANT:

                    if message.status == GlobalMessageStatus.TOOL_CALLING and message.tool_calls:
                        item = {"role": "assistant", "content": message.content}

                        thinking_msg = request.messages[index-1]
                        if thinking_msg.status == GlobalMessageStatus.THINKING_END:
                            item['reasoning_content'] = thinking_msg.content

                        item["tool_calls"] = [
                            {
                                "id": call.id,
                                "type": "function",
                                "function": {
                                    "name": call.name,
                                    "arguments": json.dumps(call.arguments, ensure_ascii=False),
                                }
                            } for call in message.tool_calls
                        ]

                        messages.append(item)

                    elif message.status == GlobalMessageStatus.STOP:
                        item = {"role": "assistant", "content": message.content}
                        thinking_msg = request.messages[index - 1]
                        if thinking_msg.status == GlobalMessageStatus.THINKING_END:
                            item['reasoning_content'] = thinking_msg.content

                        messages.append(item)

                elif message.role == GlobalMessageRole.TOOL:
                    messages.append({
                        "role": "tool",
                        "tool_call_id":message.tool_call_id,
                        "content": message.content
                    })

            else:
                if message.role == GlobalMessageRole.ASSISTANT:
                    messages.append({
                        "role": "assistant",
                        "content": message.content
                    })

                elif message.role == GlobalMessageRole.TOOL:
                    messages.append({
                        "role": "user",
                        "content": message.content
                    })


        body = {"model": config.model, "messages": messages, "max_tokens": request.max_tokens,
                "reasoning_effort": thinking_level}
        if temperature is not None:
            body["temperature"] = temperature
        if request.tools:
            body["tools"] = [{"type": "function", "function": tool.model_dump(exclude={"location"})}
                             for tool in request.tools]
        headers = {}
        if config.api_key:
            headers["Authorization"] = f"Bearer {config.api_key.get_secret_value()}"
        return body, headers

    @classmethod
    def _handler_event(cls,
                       data:Any,
                       text: list[str],
                       reasonings: list[str],
                       completed_tool_uses: dict[int,Any],
                       model: str,
                       request: ModelRequest,
                       response_id: str,
                       thinking_msg_id: str,
                       first_created: int,
                       node_status: dict[str,bool],
                      ) -> list[Message] | None:

        provider = "deepseek"
        parent_message_id = request.parent_message_id

        sse_msg = []
        if not node_status.get("start"):
            node_status["start"] = True

            start_msg = Message(id=thinking_msg_id,
                                parent_message_id=parent_message_id or response_id,
                                created=first_created,
                                provider=provider,
                                model=model,
                                role=GlobalMessageRole.ASSISTANT,
                                status=GlobalMessageStatus.START,
                                finish_reason=None,
                                content="",
                                raw=None)

            sse_msg.append(start_msg)

        for choice in data.get("choices", []):
            finish_reason = choice.get("finish_reason","")
            delta = choice.get("delta") or {}
            content = delta.get("content", None)
            reasoning_content = delta.get("reasoning_content",None)

            tool_calls = delta.get("tool_calls", [])

            # build tool
            if tool_calls:
                for part in delta.get("tool_calls", []):
                    index = part.get("index", 0)
                    call = completed_tool_uses.setdefault(index,
                                              {"id": "", "name": "", "arguments": ""})
                    call["id"] += part.get("id") or ""
                    function = part.get("function") or {}
                    call["name"] += function.get("name") or ""
                    call["arguments"] += function.get("arguments") or ""

            # thinking end event
            if node_status["thinking_start"] and not node_status.get("thinking_end") and (content or len(completed_tool_uses) > 0):
                node_status["thinking_end"] = True

                thinking_item_end = Message(id=thinking_msg_id,
                                            parent_message_id=parent_message_id or response_id,
                                            created=first_created,
                                            provider=provider,
                                            model=model,
                                            role=GlobalMessageRole.ASSISTANT,
                                            status=GlobalMessageStatus.THINKING_ITEM_END,
                                            finish_reason=finish_reason,
                                            content="\n",
                                            raw=None)

                thinking_end = copy(thinking_item_end)
                thinking_end.content = "".join(reasonings)
                thinking_end.status = GlobalMessageStatus.THINKING_END

                sse_msg.append(thinking_item_end)
                sse_msg.append(thinking_end)

            # start event
            if not node_status.get("thinking_start") or not node_status.get("message_start"):

                if not node_status.get("thinking_start") and reasoning_content:
                    node_status["thinking_start"] = True

                    thinking_start_msg = Message(id=thinking_msg_id,
                                        parent_message_id=parent_message_id or response_id,
                                        created=first_created,
                                        provider=provider,
                                        model=model,
                                        role=GlobalMessageRole.ASSISTANT,
                                        status=GlobalMessageStatus.THINKING_START,
                                        finish_reason=finish_reason,
                                        content="",
                                        raw=None)

                    thinking_item_start_msg = copy(thinking_start_msg)
                    thinking_item_start_msg.status=GlobalMessageStatus.THINKING_ITEM_START

                    sse_msg.append(thinking_start_msg)
                    sse_msg.append(thinking_item_start_msg)

                if not node_status.get("message_start") and content:
                    node_status["message_start"] = True

                    message_start_msg = Message(id=response_id,
                                                 parent_message_id=parent_message_id,
                                                 created=first_created,
                                                 provider=provider,
                                                 model=model,
                                                 role=GlobalMessageRole.ASSISTANT,
                                                 status=GlobalMessageStatus.MESSAGE_START,
                                                 finish_reason=finish_reason,
                                                 content="",
                                                 raw=None)

                    sse_msg.append(message_start_msg)


            # delta event
            if reasoning_content or content:

                if reasoning_content:
                    reasonings.append(reasoning_content)
                    thinking_delta = Message(id=thinking_msg_id,
                                             parent_message_id=parent_message_id or response_id,
                                             created=first_created,
                                             provider=provider,
                                             model=model,
                                             role=GlobalMessageRole.ASSISTANT,
                                             status=GlobalMessageStatus.THINKING_ITEM_DELTA,
                                             finish_reason=finish_reason,
                                             content=reasoning_content,
                                             raw=data)

                    sse_msg.append(thinking_delta)

                if content:
                    text.append(content)
                    message_delta = Message(id=response_id,
                                            parent_message_id=parent_message_id,
                                            created=first_created,
                                            provider=provider,
                                            model=model,
                                            role=GlobalMessageRole.ASSISTANT,
                                            status=GlobalMessageStatus.MESSAGE_DELTA,
                                            finish_reason=finish_reason,
                                            content=content,
                                            raw=data)
                    sse_msg.append(message_delta)


            # stop event
            if finish_reason:

                # note start message,not return
                if node_status["message_start"]:
                    message_end = Message(id=response_id,
                                          parent_message_id=parent_message_id,
                                          created=first_created,
                                          provider=provider,
                                          model=model,
                                          role=GlobalMessageRole.ASSISTANT,
                                          status=GlobalMessageStatus.MESSAGE_END,
                                          finish_reason=finish_reason,
                                          content="".join(text),
                                          raw=data)
                    sse_msg.append(message_end)


                calls = [cls._tool_call(request, item["id"], item["name"],
                                         json.loads(item["arguments"] or "{}"))
                         for _, item in sorted(completed_tool_uses.items())]

                usage = data.get("usage",{})
                token_usage = {
                    "input_tokens": usage.get("prompt_tokens", 0),
                    "output_tokens": usage.get("completion_tokens", 0),
                    "total_tokens": usage.get("total_tokens",
                                              usage.get("prompt_tokens", 0) + usage.get(
                                                  "completion_tokens", 0)),
                }

                merge_text = "".join(text)
                final_msg = "Run Tools" if len(merge_text) < 1 else merge_text
                stop_msg = Message(id=response_id,
                                   parent_message_id=parent_message_id,
                                   created=first_created,
                                   provider=provider,
                                   model=model,
                                   role=GlobalMessageRole.ASSISTANT,
                                   status=GlobalMessageStatus.TOOL_CALLING if calls and len(calls) else GlobalMessageStatus.STOP,
                                   finish_reason=finish_reason,
                                   content=final_msg,
                                   tool_calls=calls,
                                   raw=data,
                                   **token_usage)

                sse_msg.append(stop_msg)


        return sse_msg

    async def stream(self, request: ModelRequest, config: ModelConfig | None = None):
        config = config or self.config
        body, headers = self._prepare(request, config)
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}

        config_model = config.model
        text, completed_tool_uses, reasonings = [], {}, []

        response_id = None
        thinking_msg_id = uuid_str()
        first_created = int(time.time())

        node_status = {
            "start": False,
            "message_start": False,
            "thinking_start": False,
            "thinking_end": False,
        }

        # print(f"deepseek_msg:\n{json.dumps(body, ensure_ascii=False)}")

        try:
            async with aclosing(self._stream_post("chat/completions", body, headers)) as events:
                async for data in events:

                    # print(f"deepseek: {json.dumps(data, ensure_ascii=False)}")

                    # init
                    if response_id is None:
                        response_id = data.get("id")
                        first_created = data.get("created",first_created)

                    messages = self._handler_event(data=data,
                                        text=text,
                                        reasonings=reasonings,
                                        completed_tool_uses=completed_tool_uses,
                                        model=config_model,
                                        request=request,
                                        response_id=response_id,
                                        thinking_msg_id=thinking_msg_id,
                                        first_created=first_created,
                                        node_status=node_status,
                                        )

                    if messages:
                        for message in messages:
                            yield message

        except ModelError as e:
            logger.exception("sse error: {}", e)
            raise e

    async def complete(self, request: ModelRequest, config: ModelConfig | None = None) -> Message:
        config = config or self.config
        if not config.api_key or not config.api_key.get_secret_value().strip():
            raise ValueError("DeepSeek 需要配置 api_key")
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
