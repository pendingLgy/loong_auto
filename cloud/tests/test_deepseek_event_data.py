import json
import re
import time
from typing import Any

from agent.adapters import ClaudeCodeAdapter, DeepSeekAdapter
from config.config_model import ModelConfig
from loong_contracts.agent.models import ModelRequest, ToolDefinition
from loong_contracts.utils.uuid_util import uuid_str


def parse_sse_multiline(raw_text: str) -> list[dict[str, Any]]:
    """
    从多行 SSE 响应字符串中无损提取所有 JSON 事件字典。
    不破坏内部的 \"、\\n、\\\\ 等转义字符。
    """
    events: list[dict[str, Any]] = []

    # 1. 按行首的 `event:` 切分每一帧（避免正文出现 \n\n 或 "event" 单词被误切）
    frames = re.split(r"(?:^|\r?\n)\s*", raw_text.strip())

    for frame in frames:
        start = frame.find("{")
        end = frame.rfind("}")

        if start == -1 or end == -1 or start >= end:
            continue

        # 2. 原样截取第一个 { 到最后一个 }，不做任何字符替换
        json_str = frame[start: end + 1]

        # 3. 直接用标准库解析（strict=False 允许存在未转义的换行符）
        parsed = json.loads(json_str, strict=False)
        if isinstance(parsed, dict):
            events.append(parsed)

    return events


def test_deepseek_thinking_message():
    origin_data = r"""
    data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"role":"assistant","content":null,"reasoning_content":""},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"The"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" user"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" just"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" says"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" \""},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"Say"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" hello"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":".\""},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" That"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"'s"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" a"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" simple"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" request"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"."},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" I"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" should"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" respond"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" with"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" a"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" greeting"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"."},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" Keep"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" it"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" brief"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" and"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" friendly"},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"."},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":"Hello","reasoning_content":null},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":"!","reasoning_content":null},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":" 👋","reasoning_content":null},"logprobs":null,"finish_reason":null}]}

data: {"id":"eb6e5438-bf51-425a-99c7-b6a7c7e27715","object":"chat.completion.chunk","created":1796870943,"model":"deepseek-flash","system_fingerprint":"bc19ba97cbe016479903222bb1578db6","choices":[{"index":0,"delta":{"content":"","reasoning_content":null},"logprobs":null,"finish_reason":"length"}],"usage":{"prompt_tokens":33,"completion_tokens":32,"total_tokens":65,"prompt_tokens_details":{"cached_tokens":0},"completion_tokens_details":{"reasoning_tokens":27},"prompt_cache_hit_tokens":0,"prompt_cache_miss_tokens":33}}

data: [DONE]
    """

    event_data = parse_sse_multiline(origin_data)

    config = ModelConfig(provider="deepseek", model="test")
    request = ModelRequest()

    config_model = config.model
    text, completed_tool_uses, reasonings = [], {}, []

    response_id = uuid_str()
    thinking_msg_id = uuid_str()
    first_created = int(time.time())

    node_status = {
        "start": False,
        "message_start": False,
        "thinking_start": False,
        "thinking_end": False,
    }

    for data in event_data:
        messages = DeepSeekAdapter._handler_event(data=data,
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
                print(f"\nevent:{message.status}\n{message.model_dump_json(ensure_ascii=False)}")



def test_deepseek_tools_message():
    origin_data = r'''
data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"role":"assistant","content":null,"reasoning_content":""},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"The"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" user"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" asks"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" about"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" weather"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" in"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" Hang"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"zhou"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":","},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" Zhe"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"jiang"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"."},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" I"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" should"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" call"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":" get"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"_"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"weather"},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":null,"reasoning_content":"."},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call_00_ctlVboXYwzpbxFeUuNkW2733","type":"function","function":{"name":"get_weather","arguments":""}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{\""}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"location"}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\""}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":": \""}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"H"}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"ang"}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"zhou"}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":","}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":" Zhe"}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"jiang"}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\""}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"}"}}]},"logprobs":null,"finish_reason":null}]}

data: {"id":"66b24149-dec8-4cc3-ba14-18c3c859481f","object":"chat.completion.chunk","created":1797254019,"model":"deepseek-flash","system_fingerprint":"73542ed2c8053d571c85d712aa4ac397","choices":[{"index":0,"delta":{"content":"","reasoning_content":null},"logprobs":null,"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":324,"completion_tokens":63,"total_tokens":387,"prompt_tokens_details":{"cached_tokens":128},"completion_tokens_details":{"reasoning_tokens":19},"prompt_cache_hit_tokens":128,"prompt_cache_miss_tokens":196}}

data: [DONE]


'''

    event_data = parse_sse_multiline(origin_data)
    config = ModelConfig(provider="deepseek", model="test")
    request = ModelRequest(
        tools=[
            ToolDefinition(
                name="get_weather",
                location="remote",
                description="读取工作区文件",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            ),
        ])

    config_model = config.model
    text, completed_tool_uses, reasonings = [], {}, []

    response_id = uuid_str()
    thinking_msg_id = uuid_str()
    first_created = int(time.time())

    node_status = {
        "start": False,
        "message_start": False,
        "thinking_start": False,
        "thinking_end": False,
    }

    for data in event_data:
        messages = DeepSeekAdapter._handler_event(data=data,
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
                print(f"\nevent:{message.status}\n{message.model_dump_json(ensure_ascii=False)}")

