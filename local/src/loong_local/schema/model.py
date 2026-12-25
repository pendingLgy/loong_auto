# 任务状态字面量类型约束
import json
from datetime import datetime
from typing import Any

from loong_contracts.agent.models import Message
from loong_contracts.common.tool_constant import (
    ToolApprovalStatus,
    ToolRunStatus,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator

from loong_local.commons.constant import WorkspaceModelType
from loong_local.schema.request import BigIntId


class ToolCalledResponse(Message):
    model_config = ConfigDict(from_attributes=True)

    run_status: ToolRunStatus | None = Field(default=None, description="工具运行状态")
    approval_status: ToolApprovalStatus | None = Field(default=None, description="工具审核状态")

class PendingToolTaskModel(BaseModel):
    """
    接收 pending_tool_tasks 表记录的数据模型
    """
    model_config = ConfigDict(from_attributes=True)

    id: int | None = Field(default=None, description="数据库自增主键 ID")
    tool_id: str = Field(description="工具调用唯一ID (LLM tool_call_id)")
    parent_message_id: str | None = Field(default=None, description="parent message id")
    session_id: str = Field(description="会话ID，用于关联聊天上下文")
    tool_name: str = Field(description="工具名称，如 execute_command")

    # 数据库存储为 JSON Text，模型中自动解析为字典供业务直接使用
    request_data: dict[str, Any] | None = Field(default=None, description="工具请求参数字典")

    summary: str | None = Field(default=None, description="操作摘要（如具体的 Shell 命令）")
    risk_reason: str | None = Field(default=None, description="高风险原因说明")
    dangerous: bool | None = Field(default=False, description="是否危险操作")
    approval_status: ToolApprovalStatus = Field(default=ToolApprovalStatus.PENDING, description="审核状态")
    run_status: ToolRunStatus = Field(default=ToolRunStatus.PENDING, description="运行状态")
    result_content: str | None = Field(default=None, description="工具执行结果内容")
    tool_call_status: ToolRunStatus = Field(default=ToolRunStatus.PENDING, description="工具运行状态")

    created_at: datetime = Field(description="挂起创建时间")
    updated_at: datetime | None = Field(default=None, description="状态更新时间")

    @field_validator("request_data", mode="before")
    @classmethod
    def _parse_request_data(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None
            return json.loads(value)
        return value

class SessionConfigModel(BaseModel):
    """接收 session_configs 表记录的数据模型。"""

    model_config = ConfigDict(from_attributes=True)

    session_id: str = Field(description="业务会话ID")
    workspace_id: BigIntId = Field(description="工作目录id")
    workspace_mode: WorkspaceModelType = Field(default=WorkspaceModelType.READ_ONLY, description="放行模式")
    workspaces: list[str] = Field(default_factory=list, description="允许的工作目录列表")
    created_at: datetime | None = Field(default=None, description="创建时间")
    updated_at: datetime | None = Field(default=None, description="更新时间")


class SupplierConfigModel(BaseModel):
    """supplier_config 表记录（包含内部使用的原始 API Key）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int | None = Field(default=None, description="数据库自增主键")
    provider: str = Field(description="模型供应商")
    alias: str | None = Field(default=None, description="供应商显示名称")
    base_url: str | None = Field(default=None, description="供应商 API Base URL")
    api_key: str = Field(description="供应商 API Key")
    created_at: datetime | None = Field(default=None, description="创建时间")
    updated_at: datetime | None = Field(default=None, description="更新时间")


class SupplierConfigResponse(BaseModel):
    """返回给客户端的供应商配置，仅标识是否已配置 API Key。"""

    id: int = Field(description="配置 ID")
    provider: str = Field(description="模型供应商")
    alias: str | None = Field(default=None, description="供应商显示名称")
    base_url: str | None = Field(default=None, description="供应商 API Base URL")
    popular: bool = Field(default=False, description="热门供应商")
    description: str = Field(default="", description="供应商描述")
    config_flag: bool = Field(default=False, description="是否配置api_key")
    created_at: datetime | None = Field(default=None, description="创建时间")
    updated_at: datetime | None = Field(default=None, description="更新时间")


class SupplierModelOptionModel(BaseModel):
    """supplier_model_option 表记录。"""

    model_config = ConfigDict(from_attributes=True)

    id: int | None = Field(default=None, description="数据库自增主键")
    provider: str = Field(description="模型供应商")
    model: str = Field(description="模型名称")
    enabled: bool = Field(default=True, description="模型是否启用")
    created_at: datetime | None = Field(default=None, description="创建时间")
    updated_at: datetime | None = Field(default=None, description="更新时间")


class SupplierModelOptionResponse(BaseModel):
    """返回给客户端的模型启用配置。"""

    id: int = Field(description="配置 ID")
    provider: str = Field(description="模型供应商")
    model: str = Field(description="模型名称")
    enabled: bool = Field(default=True, description="模型是否启用")
    created_at: datetime | None = Field(default=None, description="创建时间")
    updated_at: datetime | None = Field(default=None, description="更新时间")


class SupplierModelItemResponse(BaseModel):
    """供应商下单个模型的启用状态与推理强度。"""

    model: str = Field(description="模型名称")
    enabled: bool = Field(default=True, description="模型是否启用")
    reasoning_effort: list[str] = Field(default_factory=list, description="支持的推理强度")


class SupplierProviderModelsResponse(BaseModel):
    """已配置供应商及其模型列表。"""

    provider: str = Field(description="模型供应商")
    alias: str | None = Field(default=None, description="供应商显示名称")
    base_url: str | None = Field(default=None, description="供应商 API Base URL")
    models: list[SupplierModelItemResponse] = Field(default_factory=list, description="模型列表")

class FileEntry(BaseModel):
    """文件浏览器中的一个条目。"""

    name: str = Field(description="目录名")
    path: str = Field(description="绝对路径")
    type: str = Field(description="dir / symlink")
    modified_at: datetime | None = Field(default=None, description="最后修改时间")
    children: list["FileEntry"] | None = Field(
        default=None,
        description="目录子项；达到展开深度时为 null",
    )


class DirectoryListing(BaseModel):
    """目录浏览结果；仅返回当前层目录，供目录导航使用。"""

    path: str = Field(description="当前浏览目录；盘符列表时为空字符串")
    parent: str | None = Field(default=None, description="上级目录；根目录或盘符列表时为 null")
    entries: list[FileEntry] = Field(default_factory=list, description="当前层目录/盘符")
    depth: int = Field(default=1, description="固定为 1，保持字段兼容")
    truncated: bool = Field(default=False, description="是否因数量限制被截断")

class FileBrowserEntry(BaseModel):
    """目录文件浏览条目，包含普通文件。"""

    name: str = Field(description="文件或目录名")
    path: str = Field(description="绝对路径")
    type: str = Field(description="file / dir / symlink / other")
    size: int | None = Field(default=None, description="文件大小（字节）")
    modified_at: datetime | None = Field(default=None, description="最后修改时间")
    children: list["FileBrowserEntry"] | None = Field(
        default=None,
        description="目录子项；达到展开深度时为 null",
    )


class FileBrowserListing(BaseModel):
    """目录文件浏览结果。"""

    path: str = Field(description="当前浏览目录；盘符列表时为空字符串")
    entries: list[FileBrowserEntry] = Field(default_factory=list, description="目录与文件条目")
    depth: int = Field(description="本次展开深度")
    truncated: bool = Field(default=False, description="是否因数量限制被截断")

class FileContent(BaseModel):
    """目录文件浏览中打开的文件内容。"""

    path: str = Field(description="文件绝对路径")
    suffix: str = Field(description="文件后缀，例如 .csv")
    content: str = Field(description="文件文本内容")
    language: str = Field(default="text", description="前端高亮语言")
    size: int = Field(description="文件实际大小（字节）")
    truncated: bool = Field(default=False, description="是否因读取上限被截断")
