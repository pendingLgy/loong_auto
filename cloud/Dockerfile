# ---------------- 阶段 1：安装依赖 ----------------
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY shared ./shared
COPY local ./local
COPY cloud ./cloud

# 只安装 loong-cloud 及其依赖，非 editable，便于复制到运行镜像。
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package loong-cloud

# ---------------- 阶段 2：运行 FastAPI 服务 ----------------
FROM python:3.12-slim-bookworm

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/cloud/src /app/cloud/src
COPY --from=builder /app/cloud/.env /app/cloud/.env
COPY --from=builder /app/cloud/config.example.yaml /app/cloud/config.example.yaml
COPY --from=builder /app/cloud/default_models.yaml /app/cloud/default_models.yaml

ENV PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:${PATH}" \
    PYTHONPATH="/app/cloud/src/loong_cloud" \
    UVICORN_HOST=0.0.0.0 \
    UVICORN_PORT=8000 \
    UVICORN_WORKERS=1 \
    UVICORN_LOG_LEVEL=info \
    UVICORN_LOG_DIR=/data/logs \
    CLOUD_CONFIG_PATH=/app/cloud/config.example.yaml \
    CLOUD_SUPPLIER_PATH=/app/cloud/default_models.yaml

RUN groupadd --system --gid 10001 loong \
    && useradd --system --uid 10001 --gid loong --no-create-home loong \
    && mkdir -p /data \
    && chown -R loong:loong /app /data

USER loong

# .env 中的相对数据库、缓存和日志路径以 /data 为基准。
WORKDIR /data

EXPOSE 8000

CMD ["sh", "-c", "mkdir -p ${UVICORN_LOG_DIR} && \
exec uvicorn loong_cloud.app:create_app \
  --factory \
  --host ${UVICORN_HOST} \
  --port ${UVICORN_PORT} \
  --workers ${UVICORN_WORKERS} \
  --log-level ${UVICORN_LOG_LEVEL} \
  >> ${UVICORN_LOG_DIR}/uvicorn.log 2>&1"]
