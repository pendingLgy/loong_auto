import argparse
import inspect
import os
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from fastapi import FastAPI
from loguru import logger

from loong_cloud.agent.supply.supplier import ModelSupplier, load_supplier
from loong_cloud.api import router
from loong_cloud.cache import CacheProxy
from loong_cloud.config.config_global import GlobalConfig
from loong_cloud.core.container import ApplicationContainer
from loong_cloud.core.logging import configure_logging, log_exception
from loong_cloud.db.db_proxy import AsyncDatabaseProxy
from loong_cloud.exception_handler import register_exception_handlers
from loong_cloud.install_setting import SERVICE_TARGETS, WIRE_TARGETS
from loong_cloud.middleware.loading_middleware import loading_middleware
from loong_cloud.schema import load_tables


def _print_startup_env() -> None:
    keys = [
        "CLOUD_CONFIG_PATH",
        "CLOUD_SUPPLIER_PATH",
        "UVICORN_HOST",
        "UVICORN_PORT",
        "UVICORN_WORKERS",
        "UVICORN_LOG_LEVEL",
        "UVICORN_LOG_DIR",
        "PYTHONPATH",
        "PYTHONUNBUFFERED",
    ]
    env_snapshot = {k: os.getenv(k) for k in keys if os.getenv(k) is not None}

    print("=== Startup Environment ===", flush=True)
    print(f"cwd: {Path.cwd()}", flush=True)
    print(f"python: {sys.executable} ({sys.version.split()[0]})", flush=True)
    print(f"argv: {sys.argv}", flush=True)
    for k, v in env_snapshot.items():
        print(f"env.{k}={v}", flush=True)
    print("===========================", flush=True)

def _is_uvicorn_cli() -> bool:
    # 1. 检查命令行入口或参数中是否包含 uvicorn
    argv0_name = Path(sys.argv[0]).name.lower() if sys.argv else ""
    if "uvicorn" in argv0_name:
        return True

    # 2. 检查当前调用栈是否来自 uvicorn
    for frame in inspect.stack():
        module_name = frame.frame.f_globals.get("__name__", "")
        if module_name == "uvicorn" or module_name.startswith("uvicorn."):
            return True

    return False

def _parse_cli_args() -> tuple[str, str]:

    # 通过命令行 uvicorn 启动：严格读取环境变量，缺失或路径不存在则报错退出
    if _is_uvicorn_cli():

        print("uvicorn start")

        env_config_path = os.getenv("CLOUD_CONFIG_PATH")
        env_supplier_path = os.getenv("CLOUD_SUPPLIER_PATH")

        if not env_config_path or not env_supplier_path:
            print(
                "错误: 通过 uvicorn 启动时必须同时设置环境变量 CLOUD_CONFIG_PATH 和 CLOUD_SUPPLIER_PATH",
                file=sys.stderr,
            )
            raise SystemExit(1)

        config_path = Path(env_config_path)
        supplier_path = Path(env_supplier_path)

        if not config_path.exists():
            print(f"错误: 配置文件路径不存在 -> {config_path.resolve()}", file=sys.stderr)
            raise SystemExit(1)

        if not supplier_path.exists():
            print(f"错误: 模型供应商文件路径不存在 -> {supplier_path.resolve()}", file=sys.stderr)
            raise SystemExit(1)

        return str(config_path.resolve()), str(supplier_path.resolve())

    print("python start")

    parser = argparse.ArgumentParser(description="Loong Cloud 服务启动工具")

    parser.add_argument(
        "-p",
        "--path",
        type=Path,
        required=True,
        help="指定全局配置文件的路径",
    )
    parser.add_argument(
        "--supplier",  # 建议用 --supplier 或 --supplier-path；若用 -sp，argparse 会按 -s -p 拆成两个单字母短选项
        type=Path,
        required=True,
        help="指定模型供应商文件的路径",
    )

    args = parser.parse_args()

    if not args.path.exists():
        print(f"错误: 配置文件路径不存在 -> {args.path.resolve()}", file=sys.stderr)
        SystemExit(1)

    if not args.supplier.exists():
        print(f"错误: 模型供应商文件路径不存在 -> {args.supplier.resolve()}", file=sys.stderr)
        SystemExit(1)

    return str(args.path.resolve()), str(args.supplier.resolve())


def create_app() -> FastAPI:
    _print_startup_env()
    config_path, supplier_path = _parse_cli_args()

    supplier: ModelSupplier = load_supplier(supplier_path)
    if not supplier.providers:
        print("错误: 模型供应商为空")
        SystemExit(1)

    global_config = GlobalConfig.load(config_path)

    configure_logging(global_config.log_level, global_config.log_dir)
    load_tables(global_config.db_config.table_prefix)

    logger.info("loading env:{} supplier:{}",config_path, supplier_path)

    db_proxy = AsyncDatabaseProxy(global_config.db_config)
    cache_proxy = CacheProxy(global_config.cache_config)

    def mark_started(app: FastAPI) -> None:
        app.state.started_at = datetime.now(timezone.utc)
        app.state.started_monotonic = monotonic()

    @asynccontextmanager
    async def lifespan(app):
        try:
            mark_started(app)
            await db_proxy.start_proxy()
            await cache_proxy.start_proxy()
            yield
        except Exception as exc:
            log_exception(exc, "云端服务生命周期异常")
            raise
        finally:
            try:
                await cache_proxy.close()
            except Exception as exc:
                log_exception(exc, "关闭缓存失败")

            try:
                if db_proxy.status:
                    await db_proxy.close_db()
            except Exception as exc:
                log_exception(exc, "关闭数据库失败")

    app = FastAPI(title="Loong Cloud", version="0.1.0", lifespan=lifespan,
                  docs_url="/api/docs", redoc_url="/api/redoc", openapi_url="/api/openapi.json",
                  swagger_ui_oauth2_redirect_url="/api/docs/oauth2-redirect")

    app.state.supplier = supplier

    container = ApplicationContainer(
        global_config=global_config,
        cache_proxy=cache_proxy,
        db_proxy=db_proxy,
        service_targets=SERVICE_TARGETS,
        wire_targets=WIRE_TARGETS)

    app.state.container = container
    app.include_router(router)

    loading_middleware(app)

    register_exception_handlers(app)
    return app
