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
docker compose up -d --build loong_cloud
# 强制重新构建image再重启
docker compose up -d --build --force-recreate loong_cloud
# 强制重启
docker compose up -d --force-recreate loong_cloud
```

当前 SSE 使用进程内 EventSession，建议保持 `UVICORN_WORKERS=1`。

## 注意

- `cloud/.env` 已复制进镜像，修改配置后必须重新构建镜像。
- 镜像中包含配置密钥，禁止将镜像推送到公共仓库；生产环境应使用私有镜像仓库和受控构建环境。
- 镜像以非 root 用户运行，数据目录为 `/data`。
- 当前配置示例使用 4 个 worker；如果 SSE 会话出现跨 worker 问题，应降为单个 worker。
