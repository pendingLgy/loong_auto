from enum import Enum


class GlobalMessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class GlobalMessageStatus(str, Enum):
    CONNECTED = "connected"
    HEARTBEAT = "heartbeat"

    USER = "user"

    START = "start"

    MESSAGE_START = "message.start"
    MESSAGE_DELTA = "message.delta"
    MESSAGE_END = "message.end"

    THINKING_START = "thinking.start"
    THINKING_ITEM_START = "thinking.item.start"
    THINKING_ITEM_DELTA = "thinking.item.delta"
    THINKING_ITEM_END = "thinking.item.end"  # return content is \n
    THINKING_END = "thinking.end"  # return completed thinking content

    TOOL_CALLING = "tool_calling"  # return completed tool data
    TOOL_WAITING_APPROVED = "tool_waiting_approved"
    TOOL_RUNNING = "tool_running"
    TOOL_CALLED = "tool_called"

    STOP = "stop"  # return usage data
    ALL_MESSAGES = "all_messages"  # return all message, not include usage data

    # end status
    ERROR = "error"
    DONE = "done"
