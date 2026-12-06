"""本地服务启动类。"""
import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import click
import uvicorn
import yaml

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9528
DEFAULT_WORKERS = 1
DEFAULT_LOG_LEVEL = "info"
RUN_MODES = ("exe", "uv")

UVICORN_CONFIG_NAME = "uvicorn.yaml"


def _uvicorn_config_path() -> Path:
    configured = os.getenv("LOONG_LOCAL_CONFIG_PATH")
    if not configured:
        print("错误: exe 模式必须通过 --config 指定配置文件", file=sys.stderr, flush=True)
        raise SystemExit(1)
    return Path(configured).expanduser().parent / UVICORN_CONFIG_NAME


def _load_uvicorn_config(defaults: dict[str, Any]) -> dict[str, Any]:
    """读取或创建用户级 Uvicorn 参数文件。"""
    path = _uvicorn_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    if not path.is_file():
        print(f"错误: Uvicorn 配置文件不存在 -> {path}", file=sys.stderr, flush=True)
        raise SystemExit(1)

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError) as exc:
        print(f"警告: Uvicorn 配置读取失败，使用启动参数: {exc}", file=sys.stderr, flush=True)
        return defaults

    if not isinstance(raw, dict):
        print("警告: Uvicorn 配置必须是 YAML 对象，使用启动参数", file=sys.stderr, flush=True)
        return defaults

    return {**defaults, **raw}


def _resolve_run_mode(value: str | None) -> str:
    if value:
        if value not in RUN_MODES:
            raise ValueError(f"未知运行模式：{value}")
        return value
    return "exe" if getattr(sys, "frozen", False) else "uv"

class LocalApplication:
    """
     uv run app, support uvicorn args
    """

    def __init__(self, uvicorn_args: list[str] | None = None, run_mode: str = "uv") -> None:
        self.uvicorn_args = list(uvicorn_args) if uvicorn_args else []
        self.run_mode = run_mode
        parsed_cli = self._parse_uvicorn_cli_options()

        defaults = {
            "host": parsed_cli.get("host", DEFAULT_HOST),
            "port": parsed_cli.get("port", DEFAULT_PORT),
            "workers": parsed_cli.get("workers", DEFAULT_WORKERS),
            "log_level": parsed_cli.get("log_level", DEFAULT_LOG_LEVEL),
        }
        # exe 模式读取工作目录 uvicorn.yaml。
        if self.run_mode == "exe":
            config = _load_uvicorn_config(defaults)
        else:
            config = defaults

        self.host: str = str(config["host"])
        self.port: int = int(config["port"])
        self.workers: int = int(config["workers"])
        self.log_level: str = str(config["log_level"])

        # 除核心字段外的 Uvicorn 参数全部透传，例如 timeout_keep_alive、
        # proxy_headers、limit_concurrency、ssl_* 等。
        self._extra_uvicorn_kwargs: dict[str, Any] = {
            k: v
            for k, v in config.items()
            if k not in {"app", "host", "port", "workers", "log_level", "reload", "factory"}
        }

    def _parse_uvicorn_cli_options(self) -> dict[str, Any]:
        from uvicorn.main import main as uvicorn_cli  # noqa: F401

        ctx = uvicorn_cli.make_context("uvicorn", self.uvicorn_args, resilient_parsing=True)
        parsed: dict[str, Any] = {}
        for param in uvicorn_cli.params:
            if isinstance(param, click.Option) and param.name in ctx.params:
                source = ctx.get_parameter_source(param.name)
                if source is not None and source.name != "DEFAULT":
                    parsed[param.name] = ctx.params[param.name]
        return parsed

    def run(self) -> None:
        base_kwargs: dict[str, Any] = {
            "host": self.host,
            "port": self.port,
            "log_level": self.log_level,
            **self._extra_uvicorn_kwargs,
        }

        formatted_kwargs = json.dumps(base_kwargs, indent=2, ensure_ascii=False, default=str)
        print(f"Starting loong-local with uvicorn kwargs:\n{formatted_kwargs}", flush=True)
        print(f"Run mode: {self.run_mode}", flush=True)

        if self.workers > 1:
            uvicorn.run(
                "loong_local.app:create_app",
                workers=self.workers,
                factory=True,
                **base_kwargs,
            )
            return

        from loong_local.app import create_app

        uvicorn.run(
            create_app(),
            workers=1,
            factory=False,
            **base_kwargs,
        )


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    # exe 默认显式使用 exe 模式；源码/uv 启动默认 uv 模式。
    default_run_mode = "exe" if getattr(sys, "frozen", False) else "uv"
    parser.add_argument("--run-mode", choices=RUN_MODES, default=default_run_mode)
    parser.add_argument("--config", default=None, help="配置文件路径")
    args, unknown = parser.parse_known_args()
    run_mode = _resolve_run_mode(args.run_mode)
    os.environ["LOCAL_RUN_MODE"] = run_mode

    if args.config:
        os.environ["LOONG_LOCAL_CONFIG_PATH"] = str(Path(args.config).expanduser())

    LocalApplication(uvicorn_args=unknown, run_mode=run_mode).run()
