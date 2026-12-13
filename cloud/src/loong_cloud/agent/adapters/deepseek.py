"""DeepSeek 的 OpenAI 兼容 Chat Completions 接口。"""
import json
from contextlib import aclosing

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
        for message in request.messages:
            item = {"role": message.role, "content": message.content}
            if message.tool_calls:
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

            if message.role == "tool":
                item["tool_call_id"] = message.tool_call_id

            messages.append(item)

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

    async def stream(self, request: ModelRequest, config: ModelConfig | None = None):
        config = config or self.config
        parent_message_id = request.parent_message_id
        body, headers = self._prepare(request, config)
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}
        config_model, finish, usage = config.model, None, {}
        text, pending, reasonings = [], {}, []

        thinking_msg_id = uuid_str()

        start_flag = True
        message_start_flag = True
        try:
            async with aclosing(self._stream_post("chat/completions", body, headers)) as events:
                async for data in events:

                    # print(f"deepseek: {json.dumps(data, ensure_ascii=False)}")

                    response_id = data.get("id")
                    created = data.get("created")
                    model = data.get("model", config_model)
                    usage = data.get("usage") or usage

                    if start_flag:
                        yield Message(id=thinking_msg_id,
                                      parent_message_id=parent_message_id if parent_message_id else response_id,
                                      created=created,
                                      model=model,
                                      role=GlobalMessageRole.ASSISTANT,
                                      status=GlobalMessageStatus.START,
                                      finish_reason=None,
                                      content="",
                                      raw=None)
                        start_flag = False

                    for choice in data.get("choices", []):

                        if message_start_flag:
                            yield Message(id=thinking_msg_id,
                                          parent_message_id=parent_message_id if parent_message_id else response_id,
                                          created=created,
                                          model=model,
                                          role=GlobalMessageRole.ASSISTANT,
                                          status=GlobalMessageStatus.MESSAGE_START,
                                          finish_reason=None,
                                          content="",
                                          raw=None)

                            message_start_flag = False


                        if choice.get("index", 0) != 0:
                            continue

                        finish = choice.get("finish_reason") or finish
                        delta = choice.get("delta") or {}
                        content = delta.get("content") or ""
                        reasoning_content = delta.get("reasoning_content") or None

                        text.append(content)

                        if reasoning_content:
                            reasonings.append(reasoning_content)
                            yield Message(id=thinking_msg_id,
                                          parent_message_id=parent_message_id if parent_message_id else response_id,
                                          created=created,
                                          model=model,
                                          role=GlobalMessageRole.ASSISTANT,
                                          status=GlobalMessageStatus.THINKING_ITEM_DELTA,
                                          finish_reason=finish,
                                          content=str(reasoning_content),
                                          raw=data)
                        else:
                            if len(reasonings) > 0 and reasoning_content is None:
                                yield Message(id=thinking_msg_id,
                                              parent_message_id=parent_message_id if parent_message_id else response_id,
                                              created=created,
                                              model=model,
                                              role=GlobalMessageRole.ASSISTANT,
                                              status=GlobalMessageStatus.THINKING_ITEM_END,
                                              finish_reason=finish,
                                              content="\n")

                                yield Message(id=thinking_msg_id,
                                              parent_message_id=parent_message_id if parent_message_id else response_id,
                                              created=created,
                                              model=model,
                                              role=GlobalMessageRole.ASSISTANT,
                                              status=GlobalMessageStatus.THINKING_END,
                                              finish_reason=finish,
                                              content="".join(reasonings), )
                                reasonings.clear()


                        if content:
                            yield Message(id=response_id,
                                          parent_message_id=parent_message_id,
                                          created=created,
                                          model=model,
                                          role=GlobalMessageRole.ASSISTANT,
                                          status=GlobalMessageStatus.MESSAGE_DELTA,
                                          finish_reason=finish,
                                          content=content,
                                          raw=data)

                        for part in delta.get("tool_calls", []):
                            index = part.get("index", 0)
                            call = pending.setdefault(index,
                                                      {"id": "", "name": "", "arguments": ""})
                            call["id"] += part.get("id") or ""
                            function = part.get("function") or {}
                            call["name"] += function.get("name") or ""
                            call["arguments"] += function.get("arguments") or ""

                    if finish:

                        yield Message(id=thinking_msg_id,
                                      parent_message_id=parent_message_id if parent_message_id else response_id,
                                      created=created,
                                      model=model,
                                      role=GlobalMessageRole.ASSISTANT,
                                      status=GlobalMessageStatus.MESSAGE_END,
                                      finish_reason=None,
                                      content="",
                                      raw=None)

                        calls = [self._tool_call(request, item["id"], item["name"],
                                                 json.loads(item["arguments"] or "{}"))
                                 for _, item in sorted(pending.items())]

                        token_usage = {
                            "input_tokens": usage.get("prompt_tokens", 0),
                            "output_tokens": usage.get("completion_tokens", 0),
                            "total_tokens": usage.get("total_tokens",
                                                      usage.get("prompt_tokens", 0) + usage.get(
                                                          "completion_tokens", 0)),
                        }

                        # send tool msg
                        if calls and len(calls) > 0:

                            merge_text = "".join(text)
                            tool_msg = "Run Tools" if len(merge_text) < 1 else merge_text
                            yield Message(id=response_id,
                                          parent_message_id=parent_message_id,
                                          created=created,
                                          model=model,
                                          role=GlobalMessageRole.ASSISTANT,
                                          status=GlobalMessageStatus.TOOL_CALLING,
                                          finish_reason=finish,
                                          content=tool_msg,
                                          tool_calls=calls,
                                          raw=data,
                                          **token_usage)
                        else:

                            yield Message(id=response_id,
                                          parent_message_id=parent_message_id,
                                          created=created,
                                          model=model,
                                          role=GlobalMessageRole.ASSISTANT,
                                          status=GlobalMessageStatus.STOP,
                                          finish_reason=finish, content="".join(text),
                                          tool_calls=None,
                                          raw=data,
                                          **token_usage)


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
