"""列出工作区内目录内容。"""
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, PathArgument, ToolContext, ToolExecutionError
from loong_local.tools.security import PathPermission


class ListDirectoryParameters(BaseToolParameters):
    path: str = Field(
        default=".",
        min_length=1,
        description="Directory path within the workspace (returns absolute paths of the directory and its entries).",
    )
    max_entries: int = Field(default=200, gt=0, le=2000,
                             description="Maximum number of entries to return")


class DirectoryEntry(BaseModel):
    name: str
    path: str
    type: str
    size: int | None = None


class ListDirectoryResult(BaseModel):
    path: str
    entries: list[DirectoryEntry]


class ListDirectoryTool(ABSTool[ListDirectoryParameters, ListDirectoryResult]):
    tool_name = "list_directory"
    request_model = ListDirectoryParameters
    summary_fields = ("path",)

    def path_arguments(self, request: ListDirectoryParameters) -> dict[str, PathArgument]:
        return {"path": PathArgument(request.path, PathPermission.READ)}

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述；子类必须实现。"""
        return "List files and subdirectories in a directory within the workspace without following symlinks."

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return cls.request_model.model_json_schema()

    @staticmethod
    def _entry_abs_path(target_abs: Path, child: Path) -> str:
        # 不跟随符号链接：保留链接自身在目录中的绝对路径
        if child.is_symlink():
            return str(target_abs / child.name)
        return str(child.resolve())

    async def execute(self,session_id:str, context: ToolContext,
                      request: ListDirectoryParameters) -> ListDirectoryResult:
        target = context.path("path")
        if not target.is_dir():
            raise ToolExecutionError(f"Target is not a directory: {target}")

        target_abs = target.resolve()

        try:
            children = sorted(target.iterdir(), key=lambda item: (item.is_symlink(), item.name))
        except OSError as exc:
            raise ToolExecutionError(f"Failed to read directory: {exc}") from exc

        entries: list[DirectoryEntry] = []
        for child in children[:request.max_entries]:
            entry_path = self._entry_abs_path(target_abs, child)
            if child.is_symlink():
                entries.append(DirectoryEntry(name=child.name, path=entry_path, type="symlink"))
            elif child.is_dir():
                entries.append(DirectoryEntry(name=child.name, path=entry_path, type="dir"))
            elif child.is_file():
                entries.append(
                    DirectoryEntry(
                        name=child.name,
                        path=entry_path,
                        type="file",
                        size=child.lstat().st_size,
                    )
                )
            else:
                entries.append(DirectoryEntry(name=child.name, path=entry_path, type="other"))

        return ListDirectoryResult(path=str(target_abs), entries=entries)
