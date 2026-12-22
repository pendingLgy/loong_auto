from enum import Enum


class ToolApprovalStatus(str, Enum):
    """待审批工具任务的审核状态。"""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ToolRunStatus(str, Enum):
    """工具任务的实际运行状态。"""

    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


class GlobalToolCallStatus(str, Enum):
    SUCCESS = "success"
    FAIL = "fail"
