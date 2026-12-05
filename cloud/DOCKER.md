# 云端 Docker 部署

## 文件

- 根目录 `docker-compose.yml`：单服务 Docker Compose 部署。
- `cloud/Dockerfile`：构建 `loong-cloud` 镜像。
- 根目录 `.dockerignore`：限制构建上下文。

## 准备配置

```powershell
Copy-Item cloud/.env.example cloud/.env
```

编辑 `cloud/.env`，至少配置 JWT 密钥：

```dotenv
LOONG_TOKEN_CONFIG__SECRET=replace-with-at-least-32-characters
```

`cloud/.env` 会在构建镜像时复制到 `/app/cloud/.env`，容器启动直接读取该文件，不需要在运行时额外注入环境变量。修改配置后需要重新构建镜像。

## 构建与启动

修改 `cloud/.env` 后重新构建。在仓库根目录执行：

```powershell
docker compose up -d --build
```

查看状态：

```powershell
docker compose ps
docker compose logs -f cloud
```

访问接口（使用默认端口）：

```text
http://localhost:9527/api/docs
http://localhost:9527/api/status/health
```

## 停止与重建

```powershell
docker compose down
# 强制重新构建image再重启
docker compose up -d --build --force-recreate loong_cloud
# 强制重启
docker compose up -d --force-recreate loong_cloud
```

保留数据卷的情况下重新构建：

```powershell
docker compose up -d --build
```

删除数据卷：

```powershell
docker compose down -v
```

## 数据持久化

根目录 Compose 使用命名卷：

```text
loong-cloud_cloud-data -> /data
```

包含：

```text
/data/loong-cloud.db
/data/loong-cache.db
/data/logs/loong-cloud.log
```

容器重建不会删除该卷。

## 启动命令

容器直接使用 `app.py` 中的 `create_app()` factory：

```text
uvicorn loong_cloud.app:create_app --factory --host ${UVICORN_HOST} --port ${UVICORN_PORT} --workers ${UVICORN_WORKERS} --log-level ${UVICORN_LOG_LEVEL}
```

对应 Dockerfile：

```dockerfile
CMD ["sh", "-c", "uvicorn loong_cloud.app:create_app --factory --host ${UVICORN_HOST} --port ${UVICORN_PORT} --workers ${UVICORN_WORKERS} --log-level ${UVICORN_LOG_LEVEL}"]
```

## Uvicorn 环境变量

| 环境变量 | 默认值 |
| --- | --- |
| `UVICORN_HOST` | `0.0.0.0` |
| `UVICORN_PORT` | `8000` |
| `UVICORN_WORKERS` | `1` |
| `UVICORN_LOG_LEVEL` | `info` |
| `UVICORN_LOG_DIR` | `/data/logs` |

## 应用配置环境变量

`create_app()` 优先读取：

| 环境变量 | 默认值 |
| --- | --- |
| `CLOUD_CONFIG_PATH` | `/app/cloud/.env` |
| `CLOUD_SUPPLIER_PATH` | `/app/cloud/default_models.yaml` |

没有设置时，才回退到原来的 `--path` / `--supplier` 命令行解析。

`.env` 中的相对路径以 `/data` 为工作目录：

```text
loong-cloud.db
loong-cache.db
logs/
```

分别对应：

```text
/data/loong-cloud.db
/data/loong-cache.db
/data/logs/loong-cloud.log
/data/logs/uvicorn.log
```

其中 `uvicorn.log` 保存 Uvicorn 启动和访问日志，`loong-cloud.log` 保存应用日志。

当前 SSE 使用进程内 EventSession，建议保持 `UVICORN_WORKERS=1`。

## 注意

- `cloud/.env` 已复制进镜像，修改配置后必须重新构建镜像。
- 镜像中包含配置密钥，禁止将镜像推送到公共仓库；生产环境应使用私有镜像仓库和受控构建环境。
- 镜像以非 root 用户运行，数据目录为 `/data`。
- 当前配置示例使用 4 个 worker；如果 SSE 会话出现跨 worker 问题，应降为单个 worker。
