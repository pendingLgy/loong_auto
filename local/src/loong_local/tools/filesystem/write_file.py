"""写入工作区内文本文件。"""
from typing import Any

from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, PathArgument, ToolContext, ToolExecutionError
from loong_local.tools.security import PathPermission


class WriteFileParameters(BaseToolParameters):
    path: str = Field(min_length=1,
                      description="Target file path within the workspace; parent directory must already exist")
    content: str = Field(description="Text content to write, UTF-8 encoded")
    overwrite: bool = Field(default=False,
                            description="Must be explicitly set to true if the target file already exists")


class WriteFileResult(BaseModel):
    path: str
    size: int


class WriteFileTool(ABSTool[WriteFileParameters, WriteFileResult]):
    tool_name = "write_file"
    request_model = WriteFileParameters
    requires_approval = True
    summary_fields = ("path",)

    def path_arguments(self, request: WriteFileParameters) -> dict[str, PathArgument]:
        return {"path": PathArgument(request.path, PathPermission.WRITE)}

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述；子类必须实现。"""
        return "Write a text file within the workspace; overwriting an existing file must be explicitly declared."

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return cls.request_model.model_json_schema()


    async def execute(self, session_id:str, context: ToolContext, request: WriteFileParameters) -> WriteFileResult:
        target = context.path("path")
        if target.is_symlink():
            raise ToolExecutionError(f"Writing to symlinks is not supported: {target}")
        if target.is_dir():
            raise ToolExecutionError(
                f"Target path is a directory; please specify a full file path: {target}")
        if not target.parent.is_dir():
            raise ToolExecutionError(f"Target parent directory does not exist: {target.parent}")
        if target.exists() and not request.overwrite:
            raise ToolExecutionError("Target file already exists; set overwrite=true to overwrite")

        try:
            target.write_text(request.content, encoding="utf-8")
        except OSError as exc:
            raise ToolExecutionError(f"Failed to write file: {exc}") from exc

        return WriteFileResult(path=context.display_path(target),
                               size=len(request.content.encode("utf-8")))
