"""在工作区内移动或重命名文件。"""
import shutil
from typing import Any

from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, PathArgument, ToolContext, ToolExecutionError
from loong_local.tools.security import PathPermission


class MoveFileParameters(BaseToolParameters):
    source: str = Field(min_length=1,
                        description="Absolute path of the file to move within the workspace.")
    destination: str = Field(min_length=1,
                             description="Target file path within the workspace; parent directory must already exist")
    overwrite: bool = Field(default=False,
                            description="Must be explicitly set to true if the target file already exists")


class MoveFileResult(BaseModel):
    source: str
    destination: str


class MoveFileTool(ABSTool[MoveFileParameters, MoveFileResult]):
    tool_name = "move_file"
    request_model = MoveFileParameters
    requires_approval = True
    summary_fields = ("source", "destination")

    def path_arguments(self, request: MoveFileParameters) -> dict[str, PathArgument]:
        return {
            "source": PathArgument(request.source, PathPermission.DELETE),
            "destination": PathArgument(request.destination, PathPermission.WRITE),
        }

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述；子类必须实现。"""
        return "Move or rename a file within the workspace; do not move directories."

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return cls.request_model.model_json_schema()

    async def execute(self, session_id:str, context: ToolContext, request: MoveFileParameters) -> MoveFileResult:
        source = context.path("source")
        destination = context.path("destination")

        if source.is_symlink():
            raise ToolExecutionError(f"Moving symlinks is not supported: {source}")
        if source.is_dir():
            raise ToolExecutionError("Refusing to move a directory; process files one by one")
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
                    "Source and destination paths are identical; refusing to move")
        except OSError as exc:
            raise ToolExecutionError(f"Failed to resolve paths: {exc}") from exc

        if destination.exists() and not request.overwrite:
            raise ToolExecutionError(
                "Destination file already exists; set overwrite=true to overwrite")

        try:
            shutil.move(str(source), str(destination))
        except OSError as exc:
            raise ToolExecutionError(f"Failed to move file: {exc}") from exc

        return MoveFileResult(source=context.display_path(source),
                              destination=context.display_path(destination))
