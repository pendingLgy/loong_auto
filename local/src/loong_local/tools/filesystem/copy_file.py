"""在工作区内复制文件。"""
import shutil
from typing import Any

from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, PathArgument, ToolContext, ToolExecutionError
from loong_local.tools.security import PathPermission


class CopyFileParameters(BaseToolParameters):
    source: str = Field(min_length=1,
                        description="Absolute path of the file to copy within the workspace")
    destination: str = Field(min_length=1,
                             description="Target file path within the workspace; parent directory must already exist")
    overwrite: bool = Field(default=False,
                            description="Must be explicitly set to true if the target file already exists")


class CopyFileResult(BaseModel):
    source: str
    destination: str
    size: int


class CopyFileTool(ABSTool[CopyFileParameters, CopyFileResult]):
    tool_name = "copy_file"
    request_model = CopyFileParameters
    requires_approval = True
    summary_fields = ("source", "destination")

    def path_arguments(self, request: CopyFileParameters) -> dict[str, PathArgument]:
        return {
            "source": PathArgument(request.source, PathPermission.READ),
            "destination": PathArgument(request.destination, PathPermission.WRITE),
        }

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述；子类必须实现。"""
        return (
            "Copy files within the workspace only, not directories. "
            "Use native OS commands; do not use Python for file operations. Use UTF-8 text. "
            "Run only one simple command per call; do not use pipes, redirections, variables, wildcards, or cd. "
            "Explain the purpose and impact scope in risk_reason. "
            "Do not self-declare authorization. Operate strictly within the user-specified scope."
        )

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return cls.request_model.model_json_schema()

    async def execute(self, session_id:str, context: ToolContext, request: CopyFileParameters) -> CopyFileResult:
        source = context.path("source")
        destination = context.path("destination")

        if source.is_symlink():
            raise ToolExecutionError(f"Copying symlinks is not supported: {source}")
        if not source.is_file():
            raise ToolExecutionError(f"Source path is not a regular file: {source}")
        if destination.is_dir():
            raise ToolExecutionError(
                "Destination path is a directory; please specify a full file path")
        if not destination.parent.is_dir():
            raise ToolExecutionError(
                f"Destination parent directory does not exist: {destination.parent}")

        try:
            if source.resolve() == destination.resolve():
                raise ToolExecutionError(
                    "Source and destination paths are identical; refusing to overwrite")
        except OSError as exc:
            raise ToolExecutionError(f"Failed to resolve paths: {exc}") from exc

        if destination.exists() and not request.overwrite:
            raise ToolExecutionError(
                "Destination file already exists; set overwrite=true to overwrite")

        try:
            shutil.copyfile(str(source), str(destination))
        except OSError as exc:
            raise ToolExecutionError(f"Failed to copy file: {exc}") from exc

        return CopyFileResult(source=context.display_path(source),
                              destination=context.display_path(destination),
                              size=destination.stat().st_size)
