"""PC 文件浏览接口（仅扫描目录）。

提供本机盘符/根目录浏览，默认返回三级目录树，也支持指定子目录继续展开。
仅返回目录条目（跳过普通文件），适用于目录选择器与目录树浏览。
"""
from __future__ import annotations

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

from loong_local.schema.model import DirectoryListing, FileEntry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/files", tags=["目录文件"])

DEFAULT_DEPTH = 3
MAX_DEPTH = 5
DEFAULT_MAX_ENTRIES = 200
MAX_ENTRIES = 1000
MAX_TREE_NODES = 5000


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
    depth: int,
    max_entries: int,
) -> DirectoryListing:
    """在线程池中构建目录树（仅包含目录），避免阻塞 FastAPI 事件循环。"""
    state = _ScanState(remaining_nodes=MAX_TREE_NODES)

    if raw_path is not None and raw_path.strip() != "":
        target = _normalize_target_dir(raw_path)
        child_dirs = _sorted_subdirs(target, max_entries=max_entries, state=state)
        entries: list[FileEntry] = []
        for idx, (child_path, child_type, child_mtime) in enumerate(child_dirs):
            if state.remaining_nodes <= 0 and depth > 1:
                if idx < len(child_dirs):
                    state.truncated = True
                break
            entries.append(
                _build_dir_entry(
                    child_path,
                    entry_type=child_type,
                    modified_at=child_mtime,
                    depth=depth - 1,
                    max_entries=max_entries,
                    state=state,
                )
            )
        return DirectoryListing(
            path=str(target),
            entries=entries,
            depth=depth,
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
        entries.append(
            _build_dir_entry(
                root,
                entry_type=entry_type,
                modified_at=modified_at,
                depth=depth,
                max_entries=max_entries,
                state=state,
            )
        )

    return DirectoryListing(
        path="",
        entries=entries,
        depth=depth,
        truncated=state.truncated,
    )


@router.get("", response_model=BaseResponse[DirectoryListing], summary="浏览本机目录")
async def list_directory(
    request: Request,
    path: str | None = Query(default=None, description="目录绝对路径；为空时返回盘符/根目录"),
    depth: int = Query(default=DEFAULT_DEPTH, ge=1, le=MAX_DEPTH, description="展开层级"),
    max_entries: int = Query(
        default=DEFAULT_MAX_ENTRIES,
        ge=1,
        le=MAX_ENTRIES,
        description="每级最多返回目录数",
    ),
) -> BaseResponse[DirectoryListing]:
    try:
        listing = await run_in_threadpool(
            _build_listing,
            path,
            depth=depth,
            max_entries=max_entries,
        )
    except (FileNotFoundError, NotADirectoryError, PermissionError, OSError, ValueError) as exc:
        return Response.fail(request, code=400, msg=str(exc))

    return Response.ok(request, listing)
