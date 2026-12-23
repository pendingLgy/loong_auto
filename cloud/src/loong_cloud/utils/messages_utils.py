"""消息查询通用工具。"""
import copy
from typing import Callable, Any

from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.response.message import RawMessageResponse

_THINKING_STATUSES = {
    GlobalMessageStatus.THINKING_START.value,
    GlobalMessageStatus.THINKING_ITEM_START.value,
    GlobalMessageStatus.THINKING_ITEM_DELTA.value,
    GlobalMessageStatus.THINKING_ITEM_END.value,
    GlobalMessageStatus.THINKING_END.value,
}


def _message_id(message: RawMessageResponse) -> str:
    value = message.message_id or message.id
    return str(value) if value is not None else ""


def _merge_objects_by_key(
    current: list[Any] | None,
    incoming: list[Any] | None,
    key_of: Callable[[Any, int], str],
) -> list[Any] | None:
    if not current:
        return list(incoming) if incoming is not None else None
    if not incoming:
        return list(current)
    merged: dict[str, Any] = {}
    for index, item in enumerate(current):
        merged[key_of(item, index)] = item
    for index, item in enumerate(incoming):
        merged[key_of(item, index)] = item
    return list(merged.values())


def _merge_tool_calls(current: list[Any] | None, incoming: list[Any] | None) -> list[Any] | None:
    return _merge_objects_by_key(
        current,
        incoming,
        lambda item, index: str(getattr(item, "id", None) or index),
    )


def _merge_tool_messages(
    current: list[RawMessageResponse] | None,
    incoming: list[RawMessageResponse] | None,
) -> list[RawMessageResponse] | None:
    return _merge_objects_by_key(
        current,
        incoming,
        lambda item, index: str(
            getattr(item, "id", None)
            or getattr(item, "tool_call_id", None)
            or index
        ),
    )


def _append_tool_result(parent: RawMessageResponse, child: RawMessageResponse) -> None:
    results = list(parent.tool_call_messages or [])
    index = next((
        i for i, existing in enumerate(results)
        if (child.id is not None and existing.id is not None and str(existing.id) == str(child.id))
        or (child.tool_call_id and existing.tool_call_id == child.tool_call_id)
    ), -1)
    if index >= 0:
        results[index] = child
    else:
        results.append(child)
    parent.tool_call_messages = results


def _append_thinking_message(parent: RawMessageResponse, child: RawMessageResponse) -> None:
    thinking_by_id: dict[str, RawMessageResponse] = {}
    for item in list(parent.thinking_messages or []):
        thinking_by_id[_message_id(item)] = item
    thinking_by_id[_message_id(child)] = child
    parent.thinking_messages = list(thinking_by_id.values())


def assemble_messages_by_parent(
    rows: list[RawMessageResponse] | None,
    child: list[RawMessageResponse] | None = None,
) -> list[RawMessageResponse]:
    """按前端 assembleMessagesByParent 的规则把子消息合并到顶层消息。

    rows/child 来自 BasePageResponse。返回只包含顶层消息的列表，
    thinking、工具结果以及 assistant 后续消息均已合并到父消息。
    """
    source = [*list(rows or []), *list(child or [])]
    messages = [copy.deepcopy(message) for message in source]
    top_level: list[RawMessageResponse] = []
    children_by_parent: dict[str, list[RawMessageResponse]] = {}
    for message in messages:
        parent_message_id = message.parent_message_id
        if parent_message_id:
            children_by_parent.setdefault(str(parent_message_id), []).append(message)
        else:
            top_level.append(message)

    def merge_children(
        parent: RawMessageResponse,
        visiting: set[int] | None = None,
    ) -> None:
        visiting = visiting if visiting is not None else set()
        parent_key = id(parent)
        if parent_key in visiting:
            return
        visiting.add(parent_key)
        parent_id = _message_id(parent)
        for candidate in children_by_parent.get(parent_id, []):
            if candidate is parent:
                continue
            merge_children(candidate, visiting)
            child_message = candidate
            if child_message.status in _THINKING_STATUSES:
                _append_thinking_message(parent, child_message)
                continue

            role = child_message.role
            if role == GlobalMessageRole.TOOL.value:
                _append_tool_result(parent, child_message)
            elif role == GlobalMessageRole.ASSISTANT.value:
                if not child_message.tool_calls:
                    if child_message.status == GlobalMessageStatus.STOP.value:
                        parent.stop_flag = True
                    if child_message.content:
                        parent.content = child_message.content
                    if child_message.thinking_messages:
                        parent.thinking_messages = [
                            *list(parent.thinking_messages or []),
                            *list(child_message.thinking_messages),
                        ]
                else:
                    parent.tool_calls = _merge_tool_calls(
                        parent.tool_calls,
                        child_message.tool_calls,
                    )
                    parent.remote_tool_calls = _merge_tool_calls(
                        parent.remote_tool_calls,
                        child_message.remote_tool_calls,
                    )
                    parent.tool_call_messages = _merge_tool_messages(
                        parent.tool_call_messages,
                        child_message.tool_call_messages,
                    )
                    if child_message.thinking_messages:
                        parent.thinking_messages = [
                            *list(parent.thinking_messages or []),
                            *list(child_message.thinking_messages),
                        ]
        visiting.remove(parent_key)

    for message in top_level:
        merge_children(message)
    return top_level
