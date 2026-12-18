"""PC 文件浏览接口（仅扫描目录）。

提供本机盘符/根目录浏览，默认返回三级目录树，也支持指定子目录继续展开。
仅返回目录条目（跳过普通文件），适用于目录选择器与目录树浏览。
"""
from __future__ import annotations

import csv
import io
import base64
import logging
import os
import string
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Query, Request
from loong_contracts.response import BaseResponse
from loong_contracts.utils import Response
from starlette.concurrency import run_in_threadpool

from loong_local.schema.model import (
    DirectoryListing,
    FileBrowserEntry,
    FileBrowserListing,
    FileContent,
    FileEntry,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/files", tags=["目录文件"])

DEFAULT_DEPTH = 3
MAX_DEPTH = 5
DEFAULT_MAX_ENTRIES = 200
MAX_ENTRIES = 1000
MAX_TREE_NODES = 100000


@dataclass
class _ScanState:
    remaining_nodes: int
    truncated: bool = False

    def consume_node(self) -> bool:
        """消耗一个目录展开配额；若已耗尽则返回 False 并标记截断。"""
        if self.remaining_nodes <= 0:
            self.truncated = True
            return False
        self.remaining_nodes -= 1
        return True


def _pc_roots() -> list[Path]:
    """返回本机可浏览的根目录：Windows 为盘符，其他系统为 /。"""
    if os.name != "nt":
        return [Path("/")]

    drives: list[str] = []
    listdrives = getattr(os, "listdrives", None)
    if callable(listdrives):
        try:
            drives = [str(d) for d in listdrives() if d]
        except OSError as exc:
            logger.debug("os.listdrives failed, fallback to drive letters: %s", exc)

    if not drives:
        for letter in string.ascii_uppercase:
            candidate = f"{letter}:\\"
            if os.path.exists(candidate):
                drives.append(candidate)

    return [Path(drive) for drive in drives]


def _read_dir_info(path: Path, is_link: bool) -> tuple[str, bool, datetime | None]:
    """获取目录类型标识、是否可展开及修改时间；若不是目录则返回 can_expand=False。"""
    modified_at: datetime | None = None
    try:
        st = path.lstat()
        modified_at = datetime.fromtimestamp(st.st_mtime, tz=UTC)
    except OSError:
        pass

    if is_link:
        try:
            if path.is_dir():
                return "symlink", True, modified_at
        except OSError:
            pass
        return "symlink", False, modified_at

    try:
        if path.is_dir():
            return "dir", True, modified_at
    except OSError:
        pass

    return "other", False, modified_at


def _sorted_subdirs(
    dir_path: Path,
    *,
    max_entries: int,
    state: _ScanState,
) -> list[tuple[Path, str, datetime | None]]:
    """仅筛选目录子项，按名称排序并按 max_entries 截断。"""
    subdirs: list[tuple[Path, str, datetime | None]] = []
    try:
        with os.scandir(dir_path) as it:
            for entry in it:
                try:
                    is_link = entry.is_symlink()
                    if is_link:
                        is_dir = entry.is_dir(follow_symlinks=True)
                        entry_type = "symlink"
                    else:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        entry_type = "dir"
                except OSError:
                    continue

                if not is_dir:
                    continue

                modified_at: datetime | None = None
                try:
                    st = entry.stat(follow_symlinks=False)
                    modified_at = datetime.fromtimestamp(st.st_mtime, tz=UTC)
                except OSError:
                    pass

                subdirs.append((Path(entry.path), entry_type, modified_at))
    except OSError as exc:
        logger.debug("scandir failed for %s: %s", dir_path, exc)
        return []

    subdirs.sort(key=lambda item: item[0].name.lower())

    if len(subdirs) > max_entries:
        state.truncated = True
        subdirs = subdirs[:max_entries]

    return subdirs


def _build_dir_entry(
    path: Path,
    *,
    entry_type: str,
    modified_at: datetime | None,
    depth: int,
    max_entries: int,
    state: _ScanState,
) -> FileEntry:
    """构建目录节点，并在允许深度与预算内递归展开子目录。"""
    entry = FileEntry(
        name=path.name or str(path),
        path=str(path),
        type=entry_type,
        size=None,
        modified_at=modified_at,
    )

    if depth <= 0:
        entry.children = None
        return entry

    if not state.consume_node():
        entry.children = []
        return entry

    child_dirs = _sorted_subdirs(path, max_entries=max_entries, state=state)
    children: list[FileEntry] = []
    for idx, (child_path, child_type, child_mtime) in enumerate(child_dirs):
        if state.remaining_nodes <= 0 and depth > 1:
            if idx < len(child_dirs):
                state.truncated = True
            break
        children.append(
            _build_dir_entry(
                child_path,
                entry_type=child_type,
                modified_at=child_mtime,
                depth=depth - 1,
                max_entries=max_entries,
                state=state,
            )
        )

    entry.children = children
    return entry


def _normalize_target_dir(raw_path: str) -> Path:
    """校验并规范化用户传入的目标目录路径。"""
    target = Path(raw_path.strip()).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    resolved = target.resolve(strict=False)

    if not resolved.exists():
        raise FileNotFoundError(f"目录不存在：{resolved}")
    if not resolved.is_dir():
        raise NotADirectoryError(f"目标不是目录：{resolved}")
    return resolved


def _build_listing(
    raw_path: str | None,
    *,
    max_entries: int,
) -> DirectoryListing:
    """只列出当前层目录，供工作区目录选择器逐级导航。"""
    state = _ScanState(remaining_nodes=max_entries)

    if raw_path is not None and raw_path.strip() != "":
        target = _normalize_target_dir(raw_path)
        subdirs = _sorted_subdirs(target, max_entries=max_entries, state=state)
        entries = [
            FileEntry(
                name=child_path.name or str(child_path),
                path=str(child_path),
                type=child_type,
                modified_at=child_mtime,
            )
            for child_path, child_type, child_mtime in subdirs
        ]
        parent = target.parent
        return DirectoryListing(
            path=str(target),
            parent=str(parent) if parent != target else None,
            entries=entries,
            truncated=state.truncated,
        )

    roots = _pc_roots()
    if len(roots) > max_entries:
        state.truncated = True
        roots = roots[:max_entries]
    entries = []
    for root in roots:
        entry_type, can_expand, modified_at = _read_dir_info(root, is_link=os.path.islink(root))
        if not can_expand:
            continue
        entries.append(FileEntry(
            name=root.name or str(root),
            path=str(root),
            type=entry_type,
            modified_at=modified_at,
        ))
    return DirectoryListing(
        path="",
        parent=None,
        entries=entries,
        truncated=state.truncated,
    )


def _browse_entry(
    path: Path,
    *,
    depth: int | None,
    max_entries: int,
    state: _ScanState,
) -> FileBrowserEntry:
    """构建目录/文件节点；depth 为 None 时递归全部子目录。"""
    try:
        is_link = path.is_symlink()
        stat = path.lstat()
        modified_at = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
    except OSError:
        is_link = False
        stat = None
        modified_at = None

    if is_link:
        entry_type = "symlink"
        can_expand = False
    else:
        try:
            can_expand = path.is_dir()
        except OSError:
            can_expand = False
        if can_expand:
            entry_type = "dir"
        else:
            try:
                entry_type = "file" if path.is_file() else "other"
            except OSError:
                entry_type = "other"

    entry = FileBrowserEntry(
        name=path.name or str(path),
        path=str(path),
        type=entry_type,
        size=stat.st_size if entry_type == "file" and stat is not None else None,
        modified_at=modified_at,
    )

    if not can_expand or depth == 0:
        entry.children = None
        return entry

    if not state.consume_node():
        entry.children = []
        return entry

    try:
        children = sorted(path.iterdir(), key=lambda item: (item.is_symlink(), item.name.lower()))
    except OSError:
        entry.children = []
        return entry

    if max_entries > 0 and len(children) > max_entries:
        state.truncated = True
        children = children[:max_entries]

    entry.children = [
        _browse_entry(
            child,
            depth=None if depth is None else depth - 1,
            max_entries=max_entries,
            state=state,
        )
        for child in children
        if state.remaining_nodes > 0
    ]
    if state.remaining_nodes <= 0:
        state.truncated = True
    return entry


def _build_file_listing(
    raw_path: str | None,
    *,
    depth: int | None,
    max_entries: int,
) -> FileBrowserListing:
    """构建包含文件的目录树；depth 为 None 时返回全部文件。"""
    state = _ScanState(remaining_nodes=MAX_TREE_NODES)

    if raw_path is not None and raw_path.strip() != "":
        target = _normalize_target_dir(raw_path)
        children = sorted(target.iterdir(), key=lambda item: (item.is_symlink(), item.name.lower()))
        if max_entries > 0 and len(children) > max_entries:
            state.truncated = True
            children = children[:max_entries]
        entries = [
            _browse_entry(
                child,
                depth=None if depth is None else depth - 1,
                max_entries=max_entries,
                state=state,
            )
            for child in children
            if state.remaining_nodes > 0
        ]
        return FileBrowserListing(
            path=str(target),
            entries=entries,
            depth=0 if depth is None else depth,
            truncated=state.truncated,
        )

    roots = _pc_roots()
    if max_entries > 0 and len(roots) > max_entries:
        state.truncated = True
        roots = roots[:max_entries]

    entries = [
        _browse_entry(
            root,
            depth=depth,
            max_entries=max_entries,
            state=state,
        )
        for root in roots
    ]
    return FileBrowserListing(
        path="",
        entries=entries,
        depth=0 if depth is None else depth,
        truncated=state.truncated,
    )




_LANG_BY_SUFFIX = {
    ".py": "python", ".pyw": "python",
    ".js": "javascript", ".jsx": "jsx", ".mjs": "javascript",
    ".ts": "typescript", ".tsx": "tsx",
    ".json": "json", ".yaml": "yaml", ".yml": "yaml",
    ".md": "markdown", ".mdx": "mdx",
    ".html": "html", ".htm": "html", ".css": "css", ".scss": "scss",
    ".sql": "sql", ".sh": "bash", ".ps1": "powershell",
    ".java": "java", ".c": "c", ".h": "c", ".cpp": "cpp", ".hpp": "cpp",
    ".go": "go", ".rs": "rust", ".rb": "ruby", ".php": "php",
    ".xml": "xml", ".toml": "toml", ".ini": "ini", ".csv": "csv",
    ".xlsx": "csv", ".xls": "csv",
    ".txt": "text", ".log": "text", ".env": "dotenv",
}

_IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".svg": "image/svg+xml",
}


def _docx_text(target: Path) -> str:
    from docx import Document

    document = Document(str(target))
    parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text]
    for table in document.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _xlsx_text(target: Path) -> str:
    from openpyxl import load_workbook

    workbook = load_workbook(str(target), read_only=True, data_only=True)
    output = io.StringIO()
    writer = csv.writer(output)
    try:
        for sheet in workbook.worksheets:
            output.write(f"# {sheet.title}\n")
            for row in sheet.iter_rows(values_only=True):
                writer.writerow(["" if value is None else value for value in row])
    finally:
        workbook.close()
    return output.getvalue()


@router.get("/content", response_model=BaseResponse[FileContent], summary="读取文件内容")
async def read_file_content(
    request: Request,
    path: str = Query(min_length=1, description="文件绝对路径"),
    max_bytes: int = Query(default=500_000, ge=1, le=10_000_000, description="最多读取字节数"),
) -> BaseResponse[FileContent]:
    try:
        target = Path(path).expanduser()
        if not target.is_absolute():
            target = Path.cwd() / target
        target = target.resolve(strict=True)
        if not target.is_file():
            return Response.fail(request, code=400, msg=f"目标不是文件：{target}")

        size = target.stat().st_size
        suffix = target.suffix.lower()
        language = _LANG_BY_SUFFIX.get(suffix, "text")

        if suffix in _IMAGE_MIME:
            with target.open("rb") as stream:
                data = stream.read(max_bytes + 1)
            truncated = len(data) > max_bytes
            content = base64.b64encode(data[:max_bytes]).decode("ascii")
            return Response.ok(request, FileContent(
                path=str(target),
                suffix=suffix,
                content=content,
                language="image",
                size=size,
                truncated=truncated,
            ))

        if suffix == ".docx":
            content = _docx_text(target)
        elif suffix == ".xlsx":
            content = _xlsx_text(target)
        elif suffix in {".doc", ".xls"}:
            return Response.fail(
                request,
                code=400,
                msg=f"暂不支持旧版 Office 二进制格式：{suffix}",
            )
        else:
            with target.open("rb") as stream:
                data = stream.read(max_bytes + 1)
            if b"\x00" in data[:max_bytes]:
                return Response.fail(request, code=400, msg="二进制文件不支持预览")
            truncated = len(data) > max_bytes
            content = data[:max_bytes].decode("utf-8", errors="replace")
            return Response.ok(request, FileContent(
                path=str(target),
                suffix=suffix,
                content=content,
                language=language,
                size=size,
                truncated=truncated,
            ))

        truncated = len(content) > max_bytes
        content = content[:max_bytes]
    except (OSError, ValueError) as exc:
        return Response.fail(request, code=400, msg=str(exc))

    return Response.ok(request, FileContent(
        path=str(target),
        suffix=suffix,
        content=content,
        language=language,
        size=size,
        truncated=truncated,
    ))

@router.get("/browse", response_model=BaseResponse[FileBrowserListing], summary="浏览目录与文件")
async def browse_files(
    request: Request,
    path: str | None = Query(default=None, description="目录绝对路径；为空时返回盘符/根目录"),
    depth: int | None = Query(
        default=DEFAULT_DEPTH,
        ge=1,
        le=MAX_DEPTH,
        description="展开层级；为空时递归全部目录",
    ),
    max_entries: int = Query(
        default=0,
        ge=0,
        le=MAX_ENTRIES,
        description="每级最多条目数；0 表示不限制",
    ),
) -> BaseResponse[FileBrowserListing]:
    try:
        listing = await run_in_threadpool(
            _build_file_listing,
            path,
            depth=depth,
            max_entries=max_entries,
        )
    except (FileNotFoundError, NotADirectoryError, PermissionError, OSError, ValueError) as exc:
        return Response.fail(request, code=400, msg=str(exc))

    return Response.ok(request, listing)

@router.get("", response_model=BaseResponse[DirectoryListing], summary="浏览本机目录")
async def list_directory(
    request: Request,
    path: str | None = Query(default=None, description="目录绝对路径；为空时返回盘符/根目录"),
    max_entries: int = Query(
        default=DEFAULT_MAX_ENTRIES,
        ge=1,
        le=MAX_ENTRIES,
        description="最多返回目录数",
    ),
) -> BaseResponse[DirectoryListing]:
    try:
        listing = await run_in_threadpool(
            _build_listing,
            path,
            max_entries=max_entries,
        )
    except (FileNotFoundError, NotADirectoryError, PermissionError, OSError, ValueError) as exc:
        return Response.fail(request, code=400, msg=str(exc))

    return Response.ok(request, listing)
