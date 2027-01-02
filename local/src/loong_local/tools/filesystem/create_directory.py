"""在工作区内创建目录。"""
from typing import Any

from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, PathArgument, ToolContext, ToolExecutionError
from loong_local.tools.security import PathPermission


class CreateDirectoryParameters(BaseToolParameters):
    path: str = Field(min_length=1,
                      description="Absolute path of the directory to create within the workspace")
    parents: bool = Field(default=False,
                          description="Whether to recursively create parent directories if they do not exist")


class CreateDirectoryResult(BaseModel):
    path: str


class CreateDirectoryTool(ABSTool[CreateDirectoryParameters, CreateDirectoryResult]):
    tool_name = "create_directory"
    request_model = CreateDirectoryParameters
    requires_approval = True
    summary_fields = ("path",)

    def path_arguments(self, request: CreateDirectoryParameters) -> dict[str, PathArgument]:
        # parents=True 时目标目录可能尚不存在，只校验归属与最近祖先的可写性。
        return {"path": PathArgument(request.path, PathPermission.WRITE,
                                     allow_missing=request.parents)}

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述；子类必须实现。"""
        return "Create a directory within the workspace; return an error if it already exists."

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return cls.request_model.model_json_schema()


    async def execute(self, session_id:str,  context: ToolContext,
                      request: CreateDirectoryParameters) -> CreateDirectoryResult:
        target = context.path("path")
        if target.exists():
            raise ToolExecutionError(f"Directory already exists: {target}")

        try:
            target.mkdir(parents=request.parents, exist_ok=False)
        except OSError as exc:
            raise ToolExecutionError(f"Failed to create directory: {exc}") from exc

        return CreateDirectoryResult(path=context.display_path(target))
