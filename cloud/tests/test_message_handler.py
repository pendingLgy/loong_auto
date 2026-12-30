import json

from agent.message_handler import complete_tool_messages
from loong_contracts.agent.models import Message
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.common.tool_constant import ToolRunStatus, ToolApprovalStatus


def test_complete_tool_messages_fixture_missing_tool_result() -> None:
    SAMPLE_SESSION_JSON = """
        [
            {
                "provider": "deepseek",
                "model": "deepseek-flash",
                "id": "3854a1f8-dfba-4326-acb5-55a5d8dbca89",
                "parent_message_id": null,
                "created": 1798364138424,
                "role": "user",
                "raw": null,
                "finish_reason": null,
                "status": "user",
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "content": "今天很冷",
                "tool_calls": null,
                "tool_call_id": null,
                "approval_status": null,
                "run_status": null
            },
            {
                "provider": "deepseek",
                "model": "deepseek-flash",
                "id": "e6df7262-bf9d-473e-b3d0-61858d125cd7",
                "parent_message_id": "d79a54c6-7731-447f-ace4-8fe5ec024af8",
                "created": 1798364140829,
                "role": "assistant",
                "raw": null,
                "finish_reason": null,
                "status": "thinking.end",
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "content": "The user says \\"今天很冷\\".",
                "tool_calls": null,
                "tool_call_id": null,
                "approval_status": null,
                "run_status": null
            },
            {
                "provider": "deepseek",
                "model": "deepseek-flash",
                "id": "d79a54c6-7731-447f-ace4-8fe5ec024af8",
                "parent_message_id": null,
                "created": 1798364141188,
                "role": "assistant",
                "raw": null,
                "finish_reason": "stop",
                "status": "stop",
                "input_tokens": 5325,
                "output_tokens": 105,
                "total_tokens": 5430,
                "content": "是啊，天冷了要注意保暖 🧣",
                "tool_calls": [],
                "tool_call_id": null,
                "approval_status": null,
                "run_status": null
            },
            {
                "provider": "deepseek",
                "model": "deepseek-flash",
                "id": "a9a385d8-878a-4670-8c35-61b3053640ef",
                "parent_message_id": null,
                "created": 1798364156557,
                "role": "user",
                "raw": null,
                "finish_reason": null,
                "status": "user",
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "content": "查看目录",
                "tool_calls": null,
                "tool_call_id": null,
                "approval_status": null,
                "run_status": null
            },
            {
                "provider": "deepseek",
                "model": "deepseek-flash",
                "id": "7f121ceb-b6a2-47f6-9d08-abb95ebe8255",
                "parent_message_id": "ee74e973-0268-48a7-9d4c-497ca0252014",
                "created": 1798364158623,
                "role": "assistant",
                "raw": null,
                "finish_reason": null,
                "status": "thinking.end",
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "content": "List directory.",
                "tool_calls": null,
                "tool_call_id": null,
                "approval_status": null,
                "run_status": null
            },
            {
                "provider": "deepseek",
                "model": "deepseek-flash",
                "id": "ee74e973-0268-48a7-9d4c-497ca0252014",
                "parent_message_id": null,
                "created": 1798364158744,
                "role": "assistant",
                "raw": null,
                "finish_reason": "tool_calls",
                "status": "tool_calling",
                "input_tokens": 5436,
                "output_tokens": 133,
                "total_tokens": 5569,
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_00_mHOR2CpgpDXBTMIeDOYw8889",
                        "name": "list_directory",
                        "arguments": {
                            "path": ".",
                            "description": "查看当前工作目录内容"
                        },
                        "location": "remote"
                    }
                ],
                "tool_call_id": null,
                "approval_status": null,
                "run_status": null
            }
        ]
        """

    raw_items = json.loads(SAMPLE_SESSION_JSON)
    messages = [Message.model_validate(item) for item in raw_items]

    result, change = complete_tool_messages(messages,"deepseek")

    assert len(result) == len(messages) + 1
    supplemented = result[-1]
    assert supplemented.role == GlobalMessageRole.TOOL
    assert supplemented.tool_call_id == "call_00_mHOR2CpgpDXBTMIeDOYw8889"
    assert supplemented.parent_message_id == "ee74e973-0268-48a7-9d4c-497ca0252014"
    assert supplemented.run_status == ToolRunStatus.FAILED
    assert supplemented.approval_status == ToolApprovalStatus.REJECTED
    assert supplemented.status == GlobalMessageStatus.TOOL_CALLED
    assert "list_directory" in supplemented.content


def test_complete_tool_messages_fixture_missing_tool_result_2() -> None:
    SAMPLE_SESSION_JSON = r"""
        [
    {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "id": "d5813bfe-25eb-46ac-aae0-67b4bcc6ec04",
        "parent_message_id": null,
        "created": 1798616175019,
        "role": "user",
        "raw": null,
        "finish_reason": null,
        "status": "user",
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "content": "修改内容，删除 哈哈哈",
        "tool_calls": null,
        "tool_call_id": null,
        "approval_status": null,
        "run_status": null
    },
    {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "id": "e301e321-3ca8-4ef8-a340-b8f6095bd8b9",
        "parent_message_id": "59a9d262-49ed-43a9-b6c1-b557c533cedd",
        "created": 1798616177050,
        "role": "assistant",
        "raw": null,
        "finish_reason": null,
        "status": "thinking.end",
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "content": "The user keeps asking. Let me try once more - read then write. Maybe the limit resets per message. Last message, read_file worked but write_file returned the limit error. This is a new message, so let me try again.",
        "tool_calls": null,
        "tool_call_id": null,
        "approval_status": null,
        "run_status": null
    },
    {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "id": "59a9d262-49ed-43a9-b6c1-b557c533cedd",
        "parent_message_id": null,
        "created": 1798616177144,
        "role": "assistant",
        "raw": {
            "id": "0fada7e5-c0c7-4ac4-9445-3915a17c7f92",
            "object": "chat.completion.chunk",
            "created": 1798616175,
            "model": "deepseek-flash",
            "system_fingerprint": "73542ed2c8053d571c85d712aa4ac397",
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "content": "",
                        "reasoning_content": null
                    },
                    "logprobs": null,
                    "finish_reason": "tool_calls"
                }
            ],
            "usage": {
                "prompt_tokens": 7218,
                "completion_tokens": 104,
                "total_tokens": 7322,
                "prompt_tokens_details": {
                    "cached_tokens": 7040
                },
                "completion_tokens_details": {
                    "reasoning_tokens": 49,
                    "safety_tokens": 0
                },
                "prompt_cache_hit_tokens": 7040,
                "prompt_cache_miss_tokens": 178
            }
        },
        "finish_reason": "tool_calls",
        "status": "tool_calling",
        "input_tokens": 7218,
        "output_tokens": 104,
        "total_tokens": 7322,
        "content": "",
        "tool_calls": [
            {
                "id": "call_00_bfQb446HNGYHppQGepXz9530",
                "name": "read_file",
                "arguments": {
                    "path": "C:\\Users\\loong\\Desktop\\opencode_doc\\app\\test.txt"
                },
                "location": "remote"
            }
        ],
        "tool_call_id": null,
        "approval_status": null,
        "run_status": null
    },
    {
        "provider": "deepseek",
        "model": null,
        "id": "a65909bb-82db-45a5-a814-26a93cf923a5",
        "parent_message_id": "59a9d262-49ed-43a9-b6c1-b557c533cedd",
        "created": null,
        "role": "tool",
        "raw": null,
        "finish_reason": null,
        "status": "tool_called",
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "content": "Tool 'read_file' result missing",
        "tool_calls": null,
        "tool_call_id": "call_00_bfQb446HNGYHppQGepXz9530",
        "approval_status": "rejected",
        "run_status": "failed"
    },
    {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "id": "eb913b73-2501-4cb2-a404-5d56feb89bee",
        "parent_message_id": "59a9d262-49ed-43a9-b6c1-b557c533cedd",
        "created": 1798616203209,
        "role": "assistant",
        "raw": null,
        "finish_reason": null,
        "status": "thinking.end",
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "content": "Hmm, the read_file result is missing. Let me try again.",
        "tool_calls": null,
        "tool_call_id": null,
        "approval_status": null,
        "run_status": null
    },
    {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "id": "d904b7b6-e678-47ab-8600-2b6e69110009",
        "parent_message_id": "59a9d262-49ed-43a9-b6c1-b557c533cedd",
        "created": 1798616203318,
        "role": "assistant",
        "raw": {
            "id": "aa39723f-be48-43fc-b9e6-1130e7d5a14e",
            "object": "chat.completion.chunk",
            "created": 1798616201,
            "model": "deepseek-flash",
            "system_fingerprint": "73542ed2c8053d571c85d712aa4ac397",
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "content": "",
                        "reasoning_content": null
                    },
                    "logprobs": null,
                    "finish_reason": "tool_calls"
                }
            ],
            "usage": {
                "prompt_tokens": 7341,
                "completion_tokens": 70,
                "total_tokens": 7411,
                "prompt_tokens_details": {
                    "cached_tokens": 7168
                },
                "completion_tokens_details": {
                    "reasoning_tokens": 15,
                    "safety_tokens": 0
                },
                "prompt_cache_hit_tokens": 7168,
                "prompt_cache_miss_tokens": 173
            }
        },
        "finish_reason": "tool_calls",
        "status": "tool_calling",
        "input_tokens": 7341,
        "output_tokens": 70,
        "total_tokens": 7411,
        "content": "",
        "tool_calls": [
            {
                "id": "call_00_6huzg64TMHQrb2TDbzuc3761",
                "name": "read_file",
                "arguments": {
                    "path": "C:\\Users\\loong\\Desktop\\opencode_doc\\app\\test.txt"
                },
                "location": "remote"
            }
        ],
        "tool_call_id": null,
        "approval_status": null,
        "run_status": null
    },
    {
        "provider": "deepseek",
        "model": null,
        "id": "call_00_bfQb446HNGYHppQGepXz9530",
        "parent_message_id": "59a9d262-49ed-43a9-b6c1-b557c533cedd",
        "created": 1798616203371,
        "role": "tool",
        "raw": null,
        "finish_reason": null,
        "status": "tool_called",
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "content": "{\"path\": \"test.txt\", \"content\": \"你好\\r\\nhello\\r\\n哈哈哈\\r\\n\", \"size\": 26}",
        "tool_calls": null,
        "tool_call_id": "call_00_bfQb446HNGYHppQGepXz9530",
        "approval_status": "approved",
        "run_status": "success"
    },
    {
        "provider": "deepseek",
        "model": null,
        "id": "call_00_6huzg64TMHQrb2TDbzuc3761",
        "parent_message_id": "59a9d262-49ed-43a9-b6c1-b557c533cedd",
        "created": 1798616203373,
        "role": "tool",
        "raw": null,
        "finish_reason": null,
        "status": "tool_called",
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "content": "Exceeded the maximum number of turns 2.",
        "tool_calls": null,
        "tool_call_id": "call_00_6huzg64TMHQrb2TDbzuc3761",
        "approval_status": "rejected",
        "run_status": "failed"
    },
{
        "provider": "deepseek",
        "model": "deepseek-flash",
        "id": "80f0f29f-62c3-4b05-b50e-cedf46334232",
        "parent_message_id": null,
        "created": 1798617181294,
        "role": "user",
        "raw": null,
        "finish_reason": null,
        "status": "user",
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "content": "修改内容，删除 哈哈哈",
        "tool_calls": null,
        "tool_call_id": null,
        "approval_status": null,
        "run_status": null
    },
    {
        "provider": "deepseek",
        "model": null,
        "id": "92886774-fae0-4e59-ba7c-24ba7d7ceb6a",
        "parent_message_id": null,
        "created": 1798617183364,
        "role": "assistant",
        "raw": null,
        "finish_reason": null,
        "status": "error",
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "content": "Deepseek 流式解析异常: http request error（deepseek，HTTPStatusError）Client error '400 Bad Request' for url 'https://api.deepseek.com/chat/completions'\nFor more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/400",
        "tool_calls": null,
        "tool_call_id": null,
        "approval_status": null,
        "run_status": null
    }    
]
        """

    raw_items = json.loads(SAMPLE_SESSION_JSON)
    messages = [Message.model_validate(item) for item in raw_items]

    result, change = complete_tool_messages(messages,"deepseek")

    assert len(result) == 9
