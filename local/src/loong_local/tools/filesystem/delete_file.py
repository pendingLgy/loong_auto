"""删除工作区内普通文件。"""
from typing import Any

from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, PathArgument, ToolContext, ToolExecutionError
from loong_local.tools.security import PathPermission


class DeleteFileParameters(BaseToolParameters):
    path: str = Field(min_length=1,
                      description="Absolute path of the regular file to delete within the workspace")

class DeleteFileResult(BaseModel):
    path: str


class DeleteFileTool(ABSTool[DeleteFileParameters, DeleteFileResult]):
    tool_name = "delete_file"
    request_model = DeleteFileParameters
    requires_approval = True
    summary_fields = ("path",)

    def path_arguments(self, request: DeleteFileParameters) -> dict[str, PathArgument]:
        return {"path": PathArgument(request.path, PathPermission.DELETE)}

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述；子类必须实现。"""
        return "Delete a regular file within the workspace; do not delete directories."

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return cls.request_model.model_json_schema()

    async def execute(self, session_id:str, context: ToolContext, request: DeleteFileParameters) -> DeleteFileResult:
        target = context.path("path")
        if target.is_dir():
            raise ToolExecutionError(
                "Refusing to delete a directory; handle files inside the directory first")

        try:
            target.unlink()
        except OSError as exc:
            raise ToolExecutionError(f"Failed to delete file: {exc}") from exc

        return DeleteFileResult(path=context.display_path(target))
