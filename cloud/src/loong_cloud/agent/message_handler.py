"""消息历史组装辅助函数。"""
from typing import Sequence

from loguru import logger

from loong_contracts.agent.models import Message, ToolCall

from loong_cloud.core.exceptions import DataError
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.utils.uuid_util import uuid_str

_TERMINAL_TOOL_STATUSES = frozenset({
    ToolRunStatus.SUCCESS,
    ToolRunStatus.FAILED,
})

def build_tool_call_message(
    origin_msgs: list[Message],
    tool_call_messages: list[Message] | None = None,
    tool_calls: list[ToolCall] | None = None,
) -> list[Message]:
    """按 LLM 返回的工具调用顺序追加工具结果消息。

    ``tool_call_messages`` 可能来自本地执行或客户端远程执行，
    因此不能直接按结果到达顺序拼接，必须使用 ``tool_call_id``
    与 ``tool_calls`` 建立对应关系。函数返回新的列表，不修改原始消息。
    """
    messages = list(origin_msgs)
    if not tool_calls or not tool_call_messages:
        return messages

    if len(tool_call_messages) != len(tool_calls):
        raise DataError("tool message not match")

    tool_message_dict = {message.tool_call_id: message for message in tool_call_messages if message.tool_call_id}

    for call in tool_calls:
        tool_msg = tool_message_dict.get(call.id)
        if not tool_msg:
            raise DataError("tool message not find")

        messages.append(tool_msg)

    return messages


def complete_tool_messages(
    messages: Sequence[Message],
    provider: str,
) -> tuple[list[Message], bool]:
    """检查最后一条 TOOL_CALLING 的 ASSISTANT 消息的 tool_calls，按顺序对齐并补齐缺失/未完成的 TOOL 消息。

    Returns:
        (completed_messages, supplemented): 完整消息数组；若发生了补齐，supplemented 为 True。
    """
    last_idx = -1
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if msg.role == GlobalMessageRole.ASSISTANT and msg.status == GlobalMessageStatus.TOOL_CALLING:
            last_idx = i
            break

    if last_idx < 0:
        return list(messages), False

    last_msg = messages[last_idx]
    tool_calls = last_msg.tool_calls or ()
    if not tool_calls:
        return list(messages), False

    tail = messages[last_idx + 1 :]

    # 1. 收集后续已存在的 TOOL 消息（按 tool_call_id 去重保留首条），同时保留非 TOOL 尾随消息
    existing_tools: dict[str, Message] = {}
    non_tool_tail: list[Message] = []
    for msg in tail:
        if msg.role == GlobalMessageRole.TOOL and msg.tool_call_id:
            tid = msg.tool_call_id.strip()
            if tid and tid not in existing_tools:
                existing_tools[tid] = msg
        else:
            non_tool_tail.append(msg)

    # 2. 按 tool_calls 顺序组装 TOOL 消息：已有终态直接复用，缺失或未完成则补齐失败态
    ordered_tool_msgs: list[Message] = []
    seen_ids: set[str] = set()
    supplemented = False

    for tc in tool_calls:
        tid = (tc.id or "").strip()
        if not tid or tid in seen_ids:
            continue
        seen_ids.add(tid)

        existing = existing_tools.get(tid)
        if existing is not None and existing.run_status in _TERMINAL_TOOL_STATUSES:
            ordered_tool_msgs.append(existing)
            continue

        supplemented = True
        logger.warning("find error tool message, msg_id:{}, tool_id:{}", last_msg.id, tid)
        reason = (
            f"Tool '{tc.name}' result missing"
            if existing is None
            else f"Tool '{tc.name}' incomplete status: {existing.run_status}"
        )
        ordered_tool_msgs.append(
            Message(
                id=uuid_str(),
                provider=provider,
                parent_message_id=(existing.parent_message_id if existing else None) or last_msg.id,
                role=GlobalMessageRole.TOOL,
                status=GlobalMessageStatus.TOOL_CALLED,
                tool_call_id=tid,
                content=reason,
                approval_status=ToolApprovalStatus.REJECTED,
                run_status=ToolRunStatus.FAILED,
            )
        )

    return [*messages[: last_idx + 1], *ordered_tool_msgs, *non_tool_tail], supplemented
