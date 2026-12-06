"""组装依赖；后台工具任务与客户端界面生命周期分离。"""
import argparse
import inspect
import os
import shutil
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic

import httpx
from fastapi import FastAPI
from loguru import logger
from loong_cloud_client import CloudClient
from loong_contracts.utils.ant_url import CompiledUrlMatcher
from loong_contracts.utils.ip_matcher import IpMatcher
from loong_contracts.utils.origin_matcher import OriginMatcher
from loong_contracts.utils.uuid_util import identifier

from loong_local.api import router
from loong_local.config.config_global import GlobalConfig
from loong_local.core.container import ApplicationContainer
from loong_local.core.logging import configure_logging, log_exception
from loong_local.db.sqlite_db import AsyncSqliteDB
from loong_local.exception_handlers import register_exception_handlers
from loong_local.install_setting import SERVICE_TARGETS, WIRE_TARGETS, init_tools
from loong_local.middleware.loading_middleware import loading_middleware
from loong_local.schema import load_tables
from loong_local.tools.registry import GLOBAL_TOOL_REGISTRY
from loong_local.tools.security import PathGuard, SandboxConfig, ToolGuard, ToolPermissionGuard
from loong_local.tools.tool_executor import ToolExecutor


def resolve_server_token(configured: str) -> tuple[str, str]:
    """配置了令牌就沿用，否则生成随机令牌；返回 (token, source)。"""
    token = (configured or "").strip()
    if token:
        return token, "config"
    return token_urlsafe(32), "generated"


def _get_path() -> str:
    """非 exe 模式通过 LOONG_LOCAL_CONFIG_PATH 读取配置。"""
    config_path = os.getenv("LOONG_LOCAL_CONFIG_PATH")
    if not config_path:
        print("错误: 未设置环境变量 LOONG_LOCAL_CONFIG_PATH", file=sys.stderr, flush=True)
        raise SystemExit(1)

    path = Path(config_path).expanduser()
    if not path.is_file():
        print(f"错误: 配置文件路径不存在 -> {path.resolve()}", file=sys.stderr, flush=True)
        raise SystemExit(1)

    return str(path.resolve())


def _get_exe_config_path() -> str:
    """exe 模式使用用户目录配置，首次运行时从内置配置复制。"""
    data_root = Path.home() / "loong_local"
    data_root.mkdir(parents=True, exist_ok=True)
    user_config = data_root / "config.yaml"

    if user_config.is_file():
        os.environ["LOONG_LOCAL_CONFIG_PATH"] = str(user_config)
        return str(user_config)

    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        bundled = Path(bundle_dir) / "config.example.yaml"
        if bundled.is_file():
            shutil.copyfile(bundled, user_config)
            os.environ["LOONG_LOCAL_CONFIG_PATH"] = str(user_config)
            return str(user_config)

    print("错误: exe 模式未找到内置配置或用户配置", file=sys.stderr, flush=True)
    raise SystemExit(1)


def _apply_runtime_data_dir(config: GlobalConfig) -> GlobalConfig:
    """把数据库和日志放到用户目录下的 loong_local。"""
    data_root = Path.home() / "loong_local"
    data_root.mkdir(parents=True, exist_ok=True)

    db_config = config.db_config
    sqlite_config = db_config.sqlite
    database = sqlite_config.database
    if database and not Path(database).is_absolute():
        sqlite_config = sqlite_config.model_copy(update={"database": str(data_root / database)})
        db_config = db_config.model_copy(update={"sqlite": sqlite_config})

    log_dir = config.log_dir or "logs"
    if not Path(log_dir).is_absolute():
        log_dir = str(data_root / log_dir)

    return config.model_copy(update={"db_config": db_config, "log_dir": log_dir})


def create_app() -> FastAPI:
    if os.getenv("LOCAL_RUN_MODE", "").strip().lower() == "exe":
        config_path = _get_exe_config_path()
        global_config = GlobalConfig.load(config_path)
        global_config = _apply_runtime_data_dir(global_config)
    else:
        config_path = _get_path()
        global_config = GlobalConfig.load(config_path)

    configure_logging(global_config.log_level, global_config.log_dir)
    logger.info("loading env:{}", config_path)

    security_token, server_token_source = resolve_server_token(global_config.security_token)

    load_tables(global_config.db_config.table_prefix)

    sqlite_db = AsyncSqliteDB(sqlite_config=global_config.db_config)

    def mark_started(app: FastAPI) -> None:
        app.state.started_at = datetime.now(UTC)
        app.state.started_monotonic = monotonic()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            mark_started(app)
            await sqlite_db.start()

            logger.info(
                f"本地网关已启动 | security_token={security_token} | source={server_token_source}")

            yield
        except Exception as exc:
            log_exception(exc, "云端服务生命周期异常")
            raise
        finally:
            try:
                if sqlite_db.status:
                    await sqlite_db.close()
            except Exception as exc:
                log_exception(exc, "关闭数据库失败")

    app = FastAPI(title="Loong Local Gateway", version="0.1.0", lifespan=lifespan,
                  docs_url="/api/docs", redoc_url="/api/redoc", openapi_url="/api/openapi.json",
                  swagger_ui_oauth2_redirect_url="/api/docs/oauth2-redirect")

    app.state.white_url_matcher = CompiledUrlMatcher(global_config.white_list_urls)
    app.state.ip_matcher = IpMatcher(global_config.allowed_hosts)

    app.state.client_id = identifier()  # init client_id for start
    app.state.global_config = global_config
    app.state.security_token = security_token
    app.state.enable_security_token = global_config.enable_security_token

    app.state.container = ApplicationContainer(
        db=sqlite_db,
        global_config=global_config,
        service_targets=SERVICE_TARGETS,
        wire_targets=WIRE_TARGETS)

    # 工具执行器随应用启动创建；先把当前提供的工具全部注册进注册表，
    # 白名单直接取注册表里的工具名，保证"注册了什么就只允许什么"。
    init_tools()

    app.state.tool_executor = ToolExecutor(
        registry=GLOBAL_TOOL_REGISTRY,
        tool_guard=ToolGuard(allowed_tools=GLOBAL_TOOL_REGISTRY.list_tool_names()),
        permission_guard=ToolPermissionGuard(),
        path_guard=PathGuard(),
        sandbox_config=SandboxConfig(),
    )

    app.state.cloud_client = CloudClient(httpx.AsyncClient(
        base_url=global_config.cloud_url,
        timeout=global_config.timeout,
        follow_redirects=False, trust_env=False,
    ))

    loading_middleware(app)

    app.include_router(router)

    register_exception_handlers(app)

    return app
