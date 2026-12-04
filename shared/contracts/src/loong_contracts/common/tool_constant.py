from enum import Enum


class ToolTaskStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    FAILED = "failed"


class GlobalToolCallStatus(str, Enum):

    SUCCESS = "success"
    FAIL = "fail"
