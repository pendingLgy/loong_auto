"""读取工作区内文本文件。"""
from typing import Any

from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, PathArgument, ToolContext, ToolExecutionError
from loong_local.tools.security import PathPermission


class ReadFileParameters(BaseToolParameters):
    path: str = Field(min_length=1, description="Absolute path of the file within the workspace")
    max_bytes: int = Field(default=256 * 1024, gt=0, le=4 * 1024 * 1024,
                           description="Maximum number of bytes to read")


class ReadFileResult(BaseModel):
    path: str
    content: str
    size: int


class ReadFileTool(ABSTool[ReadFileParameters, ReadFileResult]):
    tool_name = "read_file"
    request_model = ReadFileParameters
    summary_fields = ("path",)

    def path_arguments(self, request: ReadFileParameters) -> dict[str, PathArgument]:
        return {"path": PathArgument(request.path, PathPermission.READ)}

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述；子类必须实现。"""
        return "Read a text file within the workspace."

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return cls.request_model.model_json_schema()

    async def execute(self, session_id:str,  context: ToolContext, request: ReadFileParameters) -> ReadFileResult:
        target = context.path("path")
        if target.is_symlink():
            raise ToolExecutionError(f"Reading symlinks is not supported: {target}")
        if not target.is_file():
            raise ToolExecutionError(f"Target is not a regular file: {target}")

        try:
            data = target.read_bytes()
        except OSError as exc:
            raise ToolExecutionError(f"Failed to read file: {exc}") from exc
        if b"\x00" in data:
            raise ToolExecutionError("Target appears to be a binary file; refusing to read as text")
        if len(data) > request.max_bytes:
            raise ToolExecutionError(f"File exceeds maximum read size of {request.max_bytes} bytes")

        return ReadFileResult(path=context.display_path(target),
                              content=data.decode("utf-8", errors="replace"),
                              size=len(data))
