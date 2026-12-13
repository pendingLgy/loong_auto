from enum import Enum


class GlobalMessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class GlobalMessageStatus(str, Enum):
    CONNECTED = "connected"
    HEARTBEAT = "heartbeat"

    START = "start"

    MESSAGE_START = "message.start"
    MESSAGE_DELTA = "message.delta"
    MESSAGE_END = "message.end"

    THINKING_START = "thinking.start"
    THINKING_ITEM_START = "thinking.item.start"
    THINKING_ITEM_DELTA = "thinking.item.delta"
    THINKING_ITEM_END = "thinking.item.end" # return completed delta
    THINKING_END = "thinking.end"  # return content is ""

    TOOL_CALLING = "tool_calling" # return completed tool data
    TOOL_CALLED = "tool_called"

    STOP = "stop"  # return usage data
    ALL_MESSAGES = "all_messages" # return all message, not include usage data
    ERROR = "error"


