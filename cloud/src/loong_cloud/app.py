import os
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from fastapi import FastAPI
from loguru import logger

from agent import sse_channel_manager
from agent.sse_channel_manager import SSEChannelManager
from loong_contracts.utils.ant_url import CompiledUrlMatcher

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


def _parse_cli_args() -> tuple[str, str]:
    env_config_path = os.getenv("LOONG_CLOUD_CONFIG_PATH")
    env_supplier_path = os.getenv("LOONG_CLOUD_SUPPLIER_PATH")

    if not env_config_path:
        print("错误: 未设置环境变量 LOONG_CLOUD_CONFIG_PATH", file=sys.stderr, flush=True)
        raise SystemExit(1)
    if not env_supplier_path:
        print("错误: 未设置环境变量 LOONG_CLOUD_SUPPLIER_PATH", file=sys.stderr, flush=True)
        raise SystemExit(1)

    config_path = Path(env_config_path).expanduser()
    if not config_path.exists():
        print(f"错误: 配置文件路径不存在 -> {config_path.resolve()}", file=sys.stderr, flush=True)
        raise SystemExit(1)

    supplier_path = Path(env_supplier_path).expanduser()
    if not supplier_path.exists():
        print(f"错误: 配置文件路径不存在 -> {supplier_path.resolve()}", file=sys.stderr, flush=True)
        raise SystemExit(1)

    return str(config_path.resolve()), str(supplier_path.resolve())


def create_app() -> FastAPI:
    config_path, supplier_path = _parse_cli_args()
    global_config = GlobalConfig.load(config_path)

    configure_logging(global_config.log_level, global_config.log_dir)
    logger.info("loading env:{} supplier:{}", config_path, supplier_path)

    supplier: ModelSupplier = load_supplier(supplier_path)
    if not supplier.providers:
        print("错误: 模型供应商为空")
        SystemExit(1)

    load_tables(global_config.db_config.table_prefix)

    db_proxy = AsyncDatabaseProxy(global_config.db_config)
    cache_proxy = CacheProxy(global_config.cache_config)

    container = ApplicationContainer(global_config=global_config, cache_proxy=cache_proxy,
                                     db_proxy=db_proxy, service_targets=SERVICE_TARGETS,
                                     wire_targets=WIRE_TARGETS)

    sse_channel_manager = SSEChannelManager()

    def mark_started(app: FastAPI) -> None:
        app.state.started_at = datetime.now(timezone.utc)
        app.state.started_monotonic = monotonic()

    @asynccontextmanager
    async def lifespan(app):
        try:
            mark_started(app)
            await db_proxy.start_proxy()
            await cache_proxy.start_proxy()
            await sse_channel_manager.start()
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

    app = FastAPI(
        title="Loong Cloud",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        swagger_ui_oauth2_redirect_url="/api/docs/oauth2-redirect",
    )

    app.state.white_url_matcher = CompiledUrlMatcher(global_config.white_list_urls)
    app.state.supplier = supplier
    app.state.container = container
    app.state.sse_channel_manager = sse_channel_manager

    app.include_router(router)

    loading_middleware(app)

    register_exception_handlers(app)
    return app
