import json
from typing import Sequence

from loguru import logger

from loong_contracts.agent.models import Message
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.common.tool_constant import ToolApprovalStatus, ToolRunStatus
from loong_contracts.utils.uuid_util import uuid_str

_TERMINAL_TOOL_STATUSES = frozenset({
    ToolRunStatus.SUCCESS,
    ToolRunStatus.FAILED,
})


def _deduplicate_and_filter_messages(
    messages: Sequence[Message],
) -> tuple[list[Message], dict[int, dict[str, Message]], set[int], bool]:
    """步骤 1：按顺序过滤孤立 TOOL，并对同 tool_call_id 保留第一条、丢弃后续重复。"""
    tid_to_assistant_idx: dict[str, int] = {}
    assistant_tool_ids: dict[int, list[str]] = {}
    changed = False

    for idx, msg in enumerate(messages):
        if msg.role == GlobalMessageRole.ASSISTANT and msg.status == GlobalMessageStatus.TOOL_CALLING:
            ordered_ids: list[str] = []
            seen_ids: set[str] = set()
            for tc in msg.tool_calls or ():
                tid = (tc.id or "").strip()
                if not tid or tid in seen_ids:
                    continue
                seen_ids.add(tid)
                ordered_ids.append(tid)
                if tid in tid_to_assistant_idx:
                    logger.warning(
                        "duplicate tool_call_id across assistant messages, keep first owner, tool_id:{}, first_idx:{}, dup_idx:{}",
                        tid,
                        tid_to_assistant_idx[tid],
                        idx,
                    )
                    continue
                tid_to_assistant_idx[tid] = idx
            assistant_tool_ids[idx] = ordered_ids

    kept_by_assistant: dict[int, dict[str, Message]] = {idx: {} for idx in assistant_tool_ids}
    filtered_messages: list[Message] = []
    dropped_dup_count = 0

    for msg in messages:
        if msg.role != GlobalMessageRole.TOOL:
            filtered_messages.append(msg)
            continue

        tid = (msg.tool_call_id or "").strip()
        owner_idx = tid_to_assistant_idx.get(tid) if tid else None
        if owner_idx is None:
            changed = True
            logger.warning(
                "remove orphan tool message without TOOL_CALLING assistant, msg_id:{}, tool_call_id:{}",
                msg.id,
                msg.tool_call_id,
            )
            continue

        owner_map = kept_by_assistant[owner_idx]
        if tid in owner_map:
            changed = True
            dropped_dup_count += 1
            logger.warning(
                "duplicate tool message dropped (keep first), owner_assistant_idx:{}, tool_id:{}, kept_msg_id:{}, dropped_msg_id:{}",
                owner_idx,
                tid,
                owner_map[tid].id,
                msg.id,
            )
            continue

        owner_map[tid] = msg
        filtered_messages.append(msg)

    if dropped_dup_count > 0:
        logger.info("total duplicate tool messages dropped: {}", dropped_dup_count)

    return filtered_messages, kept_by_assistant, set(assistant_tool_ids.keys()), changed


def _ensure_tool_call_completeness(
    assistant_msg: Message,
    kept_tools: dict[str, Message],
    provider: str,
) -> tuple[dict[str, Message], bool]:
    """步骤 2：检查单个 ASSISTANT 的工具调用完整性，缺失或未达终态则补齐失败态 TOOL。"""
    completed_map: dict[str, Message] = {}
    changed = False
    seen_ids: set[str] = set()

    for tc in assistant_msg.tool_calls or ():
        tid = (tc.id or "").strip()
        if not tid or tid in seen_ids:
            continue
        seen_ids.add(tid)

        existing = kept_tools.get(tid)
        if existing is not None and existing.run_status in _TERMINAL_TOOL_STATUSES:
            completed_map[tid] = existing
            continue

        changed = True
        tool_name = (tc.name or "").strip() or "unknown"
        reason = (
            f"Tool '{tool_name}' result missing"
            if existing is None
            else f"Tool '{tool_name}' incomplete status: {existing.run_status}"
        )
        logger.warning(
            "complete missing/incomplete tool message, assistant_msg_id:{}, tool_id:{}, prev_status:{}",
            assistant_msg.id,
            tid,
            existing.run_status if existing is not None else None,
        )
        completed_map[tid] = Message(
            id=uuid_str(),
            provider=provider,
            parent_message_id=(
                                  existing.parent_message_id if existing else None) or assistant_msg.id,
            role=GlobalMessageRole.TOOL,
            status=GlobalMessageStatus.TOOL_CALLED,
            tool_call_id=tid,
            content=reason,
            approval_status=ToolApprovalStatus.REJECTED,
            run_status=ToolRunStatus.FAILED,
        )

    return completed_map, changed


def _align_tool_call_order(
    messages: Sequence[Message],
    assistant_indices: set[int],
    completed_by_assistant: dict[int, dict[str, Message]],
    baseline_messages: Sequence[Message],
    already_changed: bool,
) -> tuple[list[Message], bool]:
    """步骤 3：按 ASSISTANT.tool_calls 声明顺序重建 TOOL 序列，并校验是否发生重排。"""
    aligned: list[Message] = []

    for idx, msg in enumerate(messages):
        if msg.role == GlobalMessageRole.TOOL:
            continue

        aligned.append(msg)
        if idx not in assistant_indices:
            continue

        assistant_msg = msg
        completed_map = completed_by_assistant.get(idx, {})
        seen_ids: set[str] = set()
        for tc in assistant_msg.tool_calls or ():
            tid = (tc.id or "").strip()
            if not tid or tid in seen_ids:
                continue
            seen_ids.add(tid)
            if tid in completed_map:
                aligned.append(completed_map[tid])

    changed = already_changed
    if not changed:
        baseline_keys = [
            (m.role, m.id, (m.tool_call_id or "").strip()) for m in baseline_messages
        ]
        aligned_keys = [
            (m.role, m.id, (m.tool_call_id or "").strip()) for m in aligned
        ]
        if baseline_keys != aligned_keys:
            changed = True

    return aligned, changed


def complete_tool_messages(
    messages: Sequence[Message],
    provider: str,
) -> tuple[list[Message], bool]:
    """检查并修复工具调用链完整性：去重/剔除孤立 -> 补齐缺失/未终态 -> 按声明顺序对齐。"""
    if not messages:
        return [], False

    logger.debug("check messages\n{}", json.dumps([m.model_dump(mode="json") for m in messages], ensure_ascii=False),)

    # 1. 按顺序移除孤立与重复 TOOL 消息
    filtered_messages, kept_by_assistant, assistant_indices, changed_dedup = (
        _deduplicate_and_filter_messages(messages)
    )

    # 2. 工具调用完整性检查并补齐缺失/未终态消息
    completed_by_assistant: dict[int, dict[str, Message]] = {}
    changed_complete = False
    for idx in assistant_indices:
        assistant_msg = messages[idx]
        completed_map, step_changed = _ensure_tool_call_completeness(
            assistant_msg=assistant_msg,
            kept_tools=kept_by_assistant.get(idx, {}),
            provider=provider,
        )
        completed_by_assistant[idx] = completed_map
        if step_changed:
            changed_complete = True

    # 3. 工具调用顺序检查与对齐
    return _align_tool_call_order(
        messages=messages,
        assistant_indices=assistant_indices,
        completed_by_assistant=completed_by_assistant,
        baseline_messages=filtered_messages,
        already_changed=(changed_dedup or changed_complete),
    )
