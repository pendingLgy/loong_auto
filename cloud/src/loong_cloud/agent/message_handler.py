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

def _pick_preferred_tool_message(candidates: list[Message]) -> Message | None:
    """从同一 tool_call_id 的多条候选 TOOL 消息中挑选最合适的一条：
    1. 最后一条终态且非失败（成功）
    2. 最后一条终态失败
    3. 最后一条（兜底）
    """
    if not candidates:
        return None

    for msg in reversed(candidates):
        if msg.run_status in _TERMINAL_TOOL_STATUSES and msg.run_status != ToolRunStatus.FAILED:
            return msg

    for msg in reversed(candidates):
        if msg.run_status in _TERMINAL_TOOL_STATUSES:
            return msg

    return candidates[-1]


def complete_tool_messages(
    messages: Sequence[Message],
    provider: str,
) -> tuple[list[Message], bool]:
    """检查并修复所有工具调用消息的完整性、数量与顺序。

    规则：
    1. 每条 TOOL 消息必须能归属到某个前置 ASSISTANT(TOOL_CALLING) 的 tool_calls；
       无归属的孤立/越界 TOOL 消息直接移除。
    2. 对每个 ASSISTANT(TOOL_CALLING)，按其 tool_calls 顺序对齐后续 TOOL 消息：
       - 重复同 tool_call_id：去重并保留最优终态（优先最后一条成功，否则最后一条失败）；
       - 缺失或未达终态：补齐失败态 TOOL 消息；
       - 乱序/延迟到达的同 id 结果：统一重排到对应 ASSISTANT 之后，保证数量与顺序严格一致。

    Returns:
        (completed_messages, changed): 修复后的消息列表；若发生移除、去重、补齐或重排，changed 为 True。
    """
    if not messages:
        return [], False

    n = len(messages)

    # 1. 记录所有 ASSISTANT(TOOL_CALLING) 索引及其有序 tool_call_id 列表
    assistant_indices: list[int] = []
    # tid -> 最近声明该 tool_call_id 的 ASSISTANT 下标
    tid_to_assistant_idx: dict[str, int] = {}
    # assistant_idx -> {tid -> [候选 TOOL 消息]}
    candidates_by_assistant: dict[int, dict[str, list[Message]]] = {}

    for idx, msg in enumerate(messages):
        if msg.role == GlobalMessageRole.ASSISTANT and msg.status == GlobalMessageStatus.TOOL_CALLING:
            assistant_indices.append(idx)
            candidates_by_assistant[idx] = {}
            for tc in msg.tool_calls or ():
                tid = (tc.id or "").strip()
                if tid:
                    tid_to_assistant_idx[tid] = idx

    assistant_index_set = set(assistant_indices)

    # 2. 全局收集归属合法的 TOOL 消息；标记孤立/失配 TOOL 以便移除
    consumed_tool_indices: set[int] = set()
    orphan_tool_count = 0

    for idx, msg in enumerate(messages):
        if msg.role != GlobalMessageRole.TOOL:
            continue
        tid = (msg.tool_call_id or "").strip()
        owner_idx = tid_to_assistant_idx.get(tid) if tid else None
        if owner_idx is None:
            orphan_tool_count += 1
            logger.warning(
                "remove orphan tool message without TOOL_CALLING assistant, msg_id:{}, tool_call_id:{}",
                msg.id,
                msg.tool_call_id,
            )
            continue
        candidates_by_assistant[owner_idx].setdefault(tid, []).append(msg)
        consumed_tool_indices.add(idx)

    # 3. 重建消息流：非 TOOL 消息原位保留；ASSISTANT(TOOL_CALLING) 后紧跟对齐后的 TOOL 序列
    result: list[Message] = []
    changed = orphan_tool_count > 0

    for idx, msg in enumerate(messages):
        if msg.role == GlobalMessageRole.TOOL:
            # 所有合法 TOOL 都会在对应 ASSISTANT 后统一重排输出；孤立 TOOL 已丢弃
            continue

        result.append(msg)

        if idx not in assistant_index_set:
            continue

        tool_calls = msg.tool_calls or ()
        tid_candidates = candidates_by_assistant[idx]
        seen_ids: set[str] = set()
        ordered_tool_msgs: list[Message] = []

        for tc in tool_calls:
            tid = (tc.id or "").strip()
            if not tid or tid in seen_ids:
                continue
            seen_ids.add(tid)

            candidates = tid_candidates.get(tid, [])
            chosen = _pick_preferred_tool_message(candidates)

            if chosen is not None and chosen.run_status in _TERMINAL_TOOL_STATUSES:
                if len(candidates) > 1:
                    changed = True
                    logger.warning(
                        "duplicate tool messages deduplicated, msg_id:{}, tool_id:{}, count:{}",
                        msg.id,
                        tid,
                        len(candidates),
                    )
                ordered_tool_msgs.append(chosen)
            else:
                changed = True
                logger.warning(
                    "complete missing/incomplete tool message, msg_id:{}, tool_id:{}, prev_status:{}",
                    msg.id,
                    tid,
                    chosen.run_status if chosen is not None else None,
                )
                reason = (
                    f"Tool '{tc.name}' result missing"
                    if chosen is None
                    else f"Tool '{tc.name}' incomplete status: {chosen.run_status}"
                )
                ordered_tool_msgs.append(
                    Message(
                        id=uuid_str(),
                        provider=provider,
                        parent_message_id=(chosen.parent_message_id if chosen else None) or msg.id,
                        role=GlobalMessageRole.TOOL,
                        status=GlobalMessageStatus.TOOL_CALLED,
                        tool_call_id=tid,
                        content=reason,
                        approval_status=ToolApprovalStatus.REJECTED,
                        run_status=ToolRunStatus.FAILED,
                    )
                )

        result.extend(ordered_tool_msgs)

    # 4. 检测是否发生顺序调整（例如延迟到达的 TOOL 被重排到了 ASSISTANT 之后）
    if not changed:
        original_non_orphan = [m for i, m in enumerate(messages) if not (m.role == GlobalMessageRole.TOOL and i not in consumed_tool_indices)]
        if len(result) != len(original_non_orphan) or any(
            a is not b for a, b in zip(result, original_non_orphan)
        ):
            changed = True

    return result, changed
