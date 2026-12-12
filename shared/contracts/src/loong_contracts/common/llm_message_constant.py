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
    THINKING_ITEM_END = "thinking.item.end"
    THINKING_END = "thinking.end"

    TOOL_CALLING = "tool_calling"
    TOOL_CALLED = "tool_called"

    STOP = "stop"
    ALL_MESSAGES = "all_messages"
    ERROR = "error"


