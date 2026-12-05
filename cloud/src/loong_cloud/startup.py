"""云端服务启动入口，不提供用户交互 CLI。"""
import argparse
import json
from typing import Any

import click
import uvicorn

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9527
DEFAULT_WORKERS = 1
DEFAULT_LOG_LEVEL = "info"

class CloudApplication:
    """
     uv run app, support uvicorn args
    """

    def __init__(self, uvicorn_args: list[str] | None = None) -> None:
        self.uvicorn_args = list(uvicorn_args) if uvicorn_args else []
        parsed_cli = self._parse_uvicorn_cli_options()

        # 优先使用启动命令传入的 Uvicorn 参数；未传入时使用默认值
        self.host: str = parsed_cli.get("host", DEFAULT_HOST)
        self.port: int = parsed_cli.get("port", DEFAULT_PORT)
        self.workers: int = parsed_cli.get("workers", DEFAULT_WORKERS)
        self.log_level: str = parsed_cli.get("log_level", DEFAULT_LOG_LEVEL)
        self._extra_uvicorn_kwargs: dict[str, Any] = {
            k: v
            for k, v in parsed_cli.items()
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
            "reload": False,
            **self._extra_uvicorn_kwargs,
        }

        formatted_kwargs = json.dumps(base_kwargs, indent=2, ensure_ascii=False, default=str)
        print(f"Starting loong-cloud with uvicorn kwargs:\n{formatted_kwargs}", flush=True)

        if self.workers > 1:
            uvicorn.run(
                "loong_cloud.app:create_app",
                workers=self.workers,
                factory=True,
                **base_kwargs,
            )
            return

        from loong_cloud.app import create_app

        uvicorn.run(
            create_app(),
            workers=1,
            factory=False,
            **base_kwargs,
        )

def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    _, unknown = parser.parse_known_args()
    CloudApplication(uvicorn_args=unknown).run()
