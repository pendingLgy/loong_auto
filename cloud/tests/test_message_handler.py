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
