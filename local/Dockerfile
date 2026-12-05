# ---------------- 阶段 1：安装依赖 ----------------
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY shared ./shared
COPY local ./local
COPY cloud ./cloud

# 只安装 loong-local 及其依赖，非 editable，便于复制到运行镜像。
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package loong-local

# ---------------- 阶段 2：运行本地网关 ----------------
FROM python:3.12-slim-bookworm

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/local/src /app/local/src
COPY --from=builder /app/local/config.example.yaml /data/config/config.example.yaml

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:${PATH}" \
    PYTHONPATH="/app/cloud/src/loong_local:/app/local/src" \
    UVICORN_HOST=0.0.0.0 \
    UVICORN_PORT=8000 \
    UVICORN_WORKERS=1 \
    UVICORN_LOG_LEVEL=info \
    UVICORN_LOG_DIR=/data/logs \
    LOONG_LOCAL_CONFIG_PATH=/data/config/config.example.yaml

# replace root, because this client run shell
#RUN groupadd --system --gid 10001 loong \
#    && useradd --system --uid 10001 --gid loong --no-create-home loong \
#    && mkdir -p /data /workspace \
#    && chown -R loong:loong /data /workspace

USER root

WORKDIR /data

EXPOSE 8000

CMD ["sh", "-c", "mkdir -p \"${UVICORN_LOG_DIR}\" && \
exec /app/.venv/bin/python -m loong_local \
  --host \"${UVICORN_HOST}\" \
  --port \"${UVICORN_PORT}\" \
  --workers \"${UVICORN_WORKERS}\" \
  --log-level \"${UVICORN_LOG_LEVEL}\" \
  >> \"${UVICORN_LOG_DIR}/uvicorn.log\" 2>&1"]

