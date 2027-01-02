"""在工作区内按文件名模式搜索文件。"""
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, PathArgument, ToolContext, ToolExecutionError
from loong_local.tools.security import PathPermission


class SearchFilesParameters(BaseToolParameters):
    pattern: str = Field(min_length=1,
                         description="Filename matching pattern, e.g., *.py or sub/*.txt")
    path: str = Field(default=".", min_length=1,
                      description="Search starting directory; must be a directory within the workspace and returns absolute paths.")
    max_results: int = Field(default=100, gt=0, le=1000,
                             description="Maximum number of matching results to return")


class FileMatch(BaseModel):
    path: str
    size: int


class SearchFilesResult(BaseModel):
    root: str
    pattern: str
    matches: list[FileMatch]
    truncated: bool = False


class SearchFilesTool(ABSTool[SearchFilesParameters, SearchFilesResult]):
    tool_name = "search_files"
    request_model = SearchFilesParameters
    summary_fields = ("pattern", "path")

    def path_arguments(self, request: SearchFilesParameters) -> dict[str, PathArgument]:
        return {"path": PathArgument(request.path, PathPermission.READ)}

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述；子类必须实现。"""
        return "Search files within the workspace by filename pattern without following symlinks."

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return cls.request_model.model_json_schema()

    async def execute(self, session_id:str,  context: ToolContext,
                      request: SearchFilesParameters) -> SearchFilesResult:
        root = context.path("path")
        if not root.is_dir():
            raise ToolExecutionError(f"Target is not a directory: {root}")

        root_abs = root.resolve()
        matches: list[FileMatch] = []
        truncated = False

        for current, dirs, files in os.walk(root, followlinks=False):
            # 不进入符号链接目录，避免搜索越出工作区。
            dirs[:] = [name for name in dirs if not Path(current, name).is_symlink()]
            for name in files:
                child = Path(current, name)
                if child.is_symlink():
                    continue

                relative = child.relative_to(root)
                try:
                    if not relative.match(request.pattern):
                        continue
                except ValueError as exc:
                    raise ToolExecutionError(f"Invalid matching pattern: {request.pattern}") from exc

                if len(matches) >= request.max_results:
                    truncated = True
                    break
                try:
                    size = child.lstat().st_size
                except OSError:
                    size = 0
                abs_path = str(root_abs / relative)
                matches.append(FileMatch(path=abs_path, size=size))
            if truncated:
                break

        matches.sort(key=lambda match: match.path)
        return SearchFilesResult(
            root=str(root_abs),
            pattern=request.pattern,
            matches=matches,
            truncated=truncated,
        )
