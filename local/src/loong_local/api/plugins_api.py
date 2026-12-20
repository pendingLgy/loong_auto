"""本地插件数据保存接口。

按 Web 自动化插件约定的 plugins/<plugin_id>/ 目录结构，将项目数据写入
工作目录。未传 workspace_path 时使用当前工作目录（可用环境变量
LOONG_PLUGIN_WORKSPACE_PATH 覆盖默认路径）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from loong_contracts.response import BaseResponse
from loong_contracts.utils import Response
from pydantic import BaseModel, Field

router = APIRouter(prefix="/plugins", tags=["插件数据"])

_PLUGIN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")


class PluginDataSaveRequest(BaseModel):
    plugin_id: str = Field(min_length=1, max_length=80, description="插件/流程 ID")
    workspace_path: str | None = Field(default=None, description="工作目录路径；为空时使用默认工作目录")
    data: dict[str, Any] = Field(description="完整插件项目数据")


class PluginDataSaveResponse(BaseModel):
    plugin_id: str
    workspace_path: str
    plugin_path: str
    files: list[str]
    saved_at: str


class PluginDataDeleteResponse(BaseModel):
    plugin_id: str
    workspace_path: str
    plugin_path: str
    deleted: bool


class PluginListResponse(BaseModel):
    workspace_path: str
    plugins: list[dict[str, Any]]


def _default_workspace_path() -> Path:
    configured = os.getenv("LOONG_PLUGIN_WORKSPACE_PATH", "").strip()
    return Path(configured or Path.cwd()).expanduser().resolve()


def _resolve_workspace_path(workspace_path: str | None) -> Path:
    root = Path(workspace_path).expanduser() if workspace_path and workspace_path.strip() else _default_workspace_path()
    root = root.resolve()
    if not root.exists():
        raise ValueError(f"工作目录不存在: {root}")
    if not root.is_dir():
        raise ValueError(f"工作目录不是目录: {root}")
    return root


def _resolve_plugin_root(workspace: Path, plugin_id: str) -> Path:
    if not _PLUGIN_ID.fullmatch(plugin_id):
        raise ValueError("plugin_id 不合法")
    root = (workspace / "plugins" / plugin_id).resolve()
    if not root.is_relative_to(workspace):
        raise ValueError("插件目录超出工作目录")
    return root


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.parent / f".{path.name}.tmp.{os.getpid()}"
    with temp.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _read_json_file(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, json.JSONDecodeError):
        return None


def _read_project_directory(plugin_root: Path) -> dict[str, Any] | None:
    """从 manifest/draft/versions/runs 目录重建前端项目数据。"""
    manifest = _read_json_file(plugin_root / "manifest.json")
    if isinstance(manifest, dict):
        current = _read_json_file(plugin_root / "current.json")
        draft_root = plugin_root / "draft"
        draft = {
            "meta": _read_json_file(draft_root / "meta.json") or {},
            "flow": _read_json_file(draft_root / "flow.draft.json") or {},
            "canvas": _read_json_file(draft_root / "canvas.json") or {},
        }

        versions: dict[str, Any] = {}
        versions_root = plugin_root / "versions"
        if versions_root.is_dir():
            for version_dir in sorted(versions_root.iterdir(), key=lambda path: path.name):
                if not version_dir.is_dir():
                    continue
                version = version_dir.name[1:] if version_dir.name.startswith("v") else version_dir.name
                if not version:
                    continue
                checksum_file = version_dir / "checksum.sha256"
                checksum = ""
                if checksum_file.is_file():
                    try:
                        checksum = checksum_file.read_text(encoding="utf-8").strip()
                    except OSError:
                        checksum = ""
                versions[version] = {
                    "manifest": _read_json_file(version_dir / "manifest.json") or manifest,
                    "flow": _read_json_file(version_dir / "flow.json") or {},
                    "checksum": checksum,
                }

        runs: list[dict[str, Any]] = []
        runs_root = plugin_root / "runs"
        if runs_root.is_dir():
            for run_dir in sorted(runs_root.iterdir(), key=lambda path: path.name):
                if not run_dir.is_dir():
                    continue
                receipt = _read_json_file(run_dir / "receipt.json")
                if not isinstance(receipt, dict):
                    continue
                steps: list[Any] = []
                steps_file = run_dir / "steps.jsonl"
                if steps_file.is_file():
                    try:
                        for line in steps_file.read_text(encoding="utf-8").splitlines():
                            if not line.strip():
                                continue
                            try:
                                steps.append(json.loads(line))
                            except json.JSONDecodeError:
                                continue
                    except OSError:
                        pass
                runs.append({"receipt": receipt, "steps": steps})

        return {
            "manifest": manifest,
            "current": current,
            "draft": draft,
            "versions": versions,
            "runs": runs,
        }

    return None


@router.post("/save", response_model=BaseResponse[PluginDataSaveResponse], summary="保存插件项目数据")
async def save_plugin_data(request: Request, body: PluginDataSaveRequest) -> BaseResponse[PluginDataSaveResponse]:
    try:
        workspace = _resolve_workspace_path(body.workspace_path)
        plugin_root = _resolve_plugin_root(workspace, body.plugin_id.strip())
        plugin_root.mkdir(parents=True, exist_ok=True)
        files: list[str] = []
        data = body.data

        def write(relative_path: str, value: Any, *, raw: bool = False) -> None:
            target = (plugin_root / relative_path).resolve()
            if not target.is_relative_to(plugin_root):
                raise ValueError("保存路径超出插件目录")
            _atomic_write(target, value if raw else _json(value))
            files.append(relative_path)

        manifest = data.get("manifest")
        if isinstance(manifest, dict):
            write("manifest.json", manifest)

        current = data.get("current")
        if current is not None:
            write("current.json", current)
        else:
            current_file = plugin_root / "current.json"
            if current_file.is_file():
                current_file.unlink()

        draft = data.get("draft")
        if isinstance(draft, dict):
            meta = draft.get("meta")
            if isinstance(meta, dict):
                write("draft/meta.json", meta)
            flow = draft.get("flow")
            if isinstance(flow, dict):
                write("draft/flow.draft.json", flow)
            canvas = draft.get("canvas")
            if isinstance(canvas, dict):
                write("draft/canvas.json", canvas)

        versions = data.get("versions")
        if isinstance(versions, dict):
            for version, snapshot in versions.items():
                if not isinstance(version, str) or not _VERSION.fullmatch(version):
                    raise ValueError(f"版本号不合法: {version}")
                if not isinstance(snapshot, dict):
                    continue
                write(f"versions/v{version}/manifest.json", snapshot.get("manifest", {}))
                write(f"versions/v{version}/flow.json", snapshot.get("flow", {}))
                checksum = snapshot.get("checksum", "")
                write(f"versions/v{version}/checksum.sha256", f"{checksum}\n", raw=True)

        runs = data.get("runs")
        if isinstance(runs, list):
            for run in runs:
                if not isinstance(run, dict):
                    continue
                receipt = run.get("receipt")
                if not isinstance(receipt, dict):
                    continue
                run_id = str(receipt.get("run_id") or "")
                if not _RUN_ID.fullmatch(run_id):
                    raise ValueError(f"run_id 不合法: {run_id}")
                write(f"runs/{run_id}/receipt.json", receipt)
                steps = run.get("steps") if isinstance(run.get("steps"), list) else []
                step_lines = "\n".join(json.dumps(step, ensure_ascii=False) for step in steps)
                if step_lines:
                    step_lines += "\n"
                write(f"runs/{run_id}/steps.jsonl", step_lines, raw=True)

        result = PluginDataSaveResponse(
            plugin_id=body.plugin_id.strip(),
            workspace_path=str(workspace),
            plugin_path=str(plugin_root),
            files=files,
            saved_at=datetime.now(UTC).isoformat(),
        )
        return Response.ok(request, result)
    except (OSError, ValueError, TypeError) as exc:
        return Response.fail(request, code=400, msg=str(exc))


@router.get("", response_model=BaseResponse[PluginListResponse], summary="列出工作目录中的插件项目")
async def list_plugin_data(
    request: Request,
    workspace_path: str | None = Query(default=None, description="工作目录路径；为空时使用默认工作目录"),
) -> BaseResponse[PluginListResponse]:
    try:
        workspace = _resolve_workspace_path(workspace_path)
        plugins_root = (workspace / "plugins").resolve()
        plugins: list[dict[str, Any]] = []
        if plugins_root.is_dir():
            for child in sorted(plugins_root.iterdir(), key=lambda path: path.name):
                if not child.is_dir() or not _PLUGIN_ID.fullmatch(child.name):
                    continue
                project = _read_project_directory(child)
                if isinstance(project, dict):
                    plugins.append(project)
        return Response.ok(request, PluginListResponse(workspace_path=str(workspace), plugins=plugins))
    except (OSError, ValueError) as exc:
        return Response.fail(request, code=400, msg=str(exc))


@router.get("/{plugin_id}", response_model=BaseResponse[dict[str, Any]], summary="读取插件项目数据")
async def load_plugin_data(
    request: Request,
    plugin_id: str,
    workspace_path: str | None = Query(default=None, description="工作目录路径；为空时使用默认工作目录"),
) -> BaseResponse[dict[str, Any]]:
    try:
        workspace = _resolve_workspace_path(workspace_path)
        plugin_root = _resolve_plugin_root(workspace, plugin_id)
        project = _read_project_directory(plugin_root)
        if project is None:
            return Response.fail(request, code=404, msg="插件数据不存在")
        return Response.ok(request, project)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return Response.fail(request, code=400, msg=str(exc))


@router.delete("/{plugin_id}", response_model=BaseResponse[PluginDataDeleteResponse], summary="删除插件项目数据")
async def delete_plugin_data(
    request: Request,
    plugin_id: str,
    workspace_path: str | None = Query(default=None, description="工作目录路径；为空时使用默认工作目录"),
) -> BaseResponse[PluginDataDeleteResponse]:
    try:
        workspace = _resolve_workspace_path(workspace_path)
        plugin_root = _resolve_plugin_root(workspace, plugin_id)
        deleted = plugin_root.exists()
        if deleted:
            shutil.rmtree(plugin_root)
        return Response.ok(request, PluginDataDeleteResponse(
            plugin_id=plugin_id,
            workspace_path=str(workspace),
            plugin_path=str(plugin_root),
            deleted=deleted,
        ))
    except (OSError, ValueError) as exc:
        return Response.fail(request, code=400, msg=str(exc))
