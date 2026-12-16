# Loong Auto

云端推理，本地执行的 Vibe Coding 平台。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-%3E%3D3.12-3776AB?logo=python&logoColor=white)](pyproject.toml)

Loong Auto 采用 Monorepo 组织云端服务、本地网关与用户界面。云端负责 LLM 调用与任务编排，本地网关负责授权、工具执行、日志和本地状态，Web / TUI / Electron 负责交互。

> 项目处于分模块实现阶段。云端、本地网关与 Web 聊天链路已有可运行代码；TUI、Electron、完整任务编排和多端协同仍在建设中。

## 演示

![Loong Auto 演示](docs/ezgif-7108f08d556f4ef6.gif)

## 功能进展

| 模块 | 当前情况 |
| --- | --- |
| 云端 API | 认证、用户、会话、工作区、供应商配置、消息与事件接口 |
| 认证与配置 | JWT、密码哈希、认证白名单、环境变量及 YAML 配置 |
| 基础设施 | 异步数据库、SQLite 缓存、依赖注入、请求上下文日志 |
| 本地网关 | HTTP / SSE 代理、工具审批、本地工具执行、SQLite 状态存储 |
| 工具 Loop | Web 端自动/人工审批、结果保存、父子消息合并、云端续跑 |
| Web | SolidJS 2 界面、登录、会话列表、SSE 聊天、thinking/工具执行、右侧插件面板、工作区目录与文件浏览 |
| TUI / Electron | 工程骨架，持续建设中 |
| LLM 与任务编排 | OpenAI Responses、DeepSeek reasoning、Claude Messages 适配器；thinking 与工具调用链路持续完善 |

## 整体架构

```text
TUI / Web / Electron
          |
          v
    Python 本地网关
      |           |
      |           +--> 权限审批 --> 本地工具 --> 用户工作区
      |           +--> 本地日志与状态
      |
      | HTTP / HTTPS + SSE
      v
    Python 云端服务
      +--> 任务与上下文编排 --> LLM 供应商
      +--> 用户认证 / 数据库 / 缓存
```

Web 端还负责组织工具执行 Loop：

```text
Cloud SSE tool_calling
  -> Web 保存工具调用
  -> 自动执行 / 人工审批
  -> 本地网关执行工具
  -> 保存执行结果
  -> 全部工具完成
  -> 提交云端续跑
```

所有用户端业务请求经过本地网关访问云端。云端不直接操作用户工作区，本地保留工具执行的最终授权权力。通信采用 HTTP / HTTPS 与 SSE。

## Web 插件与右侧栏

Web 右侧栏默认显示插件面板，不自动打开目录或文件。当前提供工作区目录浏览插件：

```text
插件面板
  -> 选择工作区
  -> 打开工作区目录 Tab
  -> 浏览目录并打开文件 Tab
```

- 支持同时打开多个工作区 Tab；
- 每个工作区独立加载目录树；
- 文件内容在右侧文件 Tab 中查看，支持行号、语法高亮、复制与刷新；
- 插件动作通过应用内事件总线传递，右侧栏状态由 `RightPanelContext` 管理；
- 已打开的工作区与文件 Tab 持久化到浏览器本地存储，退出登录或退出客户端时清空。

## 模型与 SSE

云端模型适配层当前支持：

- OpenAI Responses API；
- DeepSeek Chat Completions，支持 `thinking_level` 与 reasoning；
- Claude Messages API，支持 thinking 与工具调用。

SSE 流使用 `LoopEvent.last_message_event` 表示事件类型，包含：

```text
start
message.start / message.delta / message.end
thinking.start / thinking.item.* / thinking.end
tool_calling / tool_called
stop / all_messages / error
```

详见 [LLM SSE 事件状态流转](cloud/LLM_SSE_EVENT_FLOW.md)。

## 技术栈

| 模块 | 技术 |
| --- | --- |
| 云端 | Python、uv、FastAPI、SQLAlchemy、SQLite、Loguru、dependency-injector、PyJWT |
| 本地网关 | Python、asyncio、FastAPI、HTTP / SSE、SQLite |
| Web | TypeScript、SolidJS 2、Solid Router、Kobalte、Tailwind CSS 4、Effect、Vite、Bun |
| TUI | TypeScript、SolidJS、@opentui/solid、Bun |
| 桌面 | Electron，共享 Web 界面 |
| 共享契约 | Pydantic、OpenAPI |

## 快速开始

以下命令在仓库根目录的 PowerShell 中执行。

### 1. 准备 Python 环境

需要 Python 3.12+ 和 [uv](https://docs.astral.sh/uv/)。

```powershell
uv sync --package loong-cloud
uv sync --package loong-local
```

### 2. 配置并启动云端

```powershell
Copy-Item cloud/.env.example cloud/.env
```

编辑 `cloud/.env`，设置 JWT 签名密钥：

```dotenv
LOONG_TOKEN_CONFIG__SECRET=replace-with-your-own-random-secret-at-least-32-characters
```

启动：

```powershell
uv run --package loong-cloud python -m loong_cloud --path cloud/.env --supplier cloud/default_models.yaml
```

也可以使用 YAML：

```powershell
uv run --package loong-cloud python -m loong_cloud --path cloud/config.example.yaml --supplier cloud/default_models.yaml
```

### 3. 配置并启动本地网关

源码运行通过环境变量指定 YAML 配置：

```powershell
$env:LOONG_LOCAL_CONFIG_PATH = "local/config.example.yaml"
uv run --package loong-local python -m loong_local --run-mode uv
```

本地网关默认只监听本机，cloud 需要单独启动。

### 4. Windows 安装包

Windows 安装向导使用 Inno Setup 构建，安装时选择工作目录，并释放：

```text
config.yaml
uvicorn.yaml
```

安装程序会把 exe 和配置分离安装。启动快捷方式以工作目录为当前目录，exe 直接读取其中的 `config.yaml` 和 `uvicorn.yaml`。

构建方式见 [本地网关安装包](local/INSTALLER.md)。

### 5. 启动 Web

需要 [Bun](https://bun.sh/)。

```powershell
bun install
bun run dev:web
```

`dev:web` 会先构建 `@loong/web-api`，再启动 Vite 开发服务器。

生产构建由同源 Node 静态服务器托管 Web 产物，并把 `/api` 转发到本地网关：

```powershell
npm run build:serve
powershell -ExecutionPolicy Bypass -File web/app/scripts/serve-app.ps1
```

或使用内置启动脚本：

```powershell
npm run serve:app
```

说明见 [Web 同源静态服务](web/app/STATIC_SERVER.md)。

### 6. 测试

```powershell
uv run --package loong-cloud python -m pytest cloud/tests -v
```

本地网关部分测试仍依赖旧消息契约，需要先完成迁移；真实云端、本地网关和工具联调需要启动服务并配置测试环境。

模型 API 集成测试位于：

```text
cloud/tests/test_openai_api.py
cloud/tests/test_deepseek_api.py
cloud/tests/test_claude_api.py
```

运行前需启动 cloud 服务，并在 `cloud/.env.api_key` 中配置对应供应商密钥。

## 配置

云端配置入口为 `GlobalConfig`，支持 `.env`、`.yaml` 和 `.yml`。环境变量使用 `LOONG_` 前缀，双下划线 `__` 表示嵌套层级。

```dotenv
LOONG_LOG_LEVEL=INFO
LOONG_CACHE_CONFIG__CACHE_TYPE=sqlite
LOONG_CACHE_CONFIG__PREFIX=loong
LOONG_CACHE_CONFIG__SQLITE__DATABASE=loong-cache.db
LOONG_TOKEN_CONFIG__ACCESS_TTL=3600
LOONG_TOKEN_CONFIG__REFRESH_TTL=604800
```

本地网关使用 YAML 配置。exe 模式从当前工作目录读取 `config.yaml` 和 `uvicorn.yaml`，不需要额外参数；`uv` 模式读取 `LOONG_LOCAL_CONFIG_PATH`。具体字段见 [本地网关构建与运行](local/BUILD.md)。

进程环境变量可覆盖文件配置。真实密钥、运行日志及数据库文件不应提交到仓库。

## 工程结构

```text
loong_auto/
├── cloud/          # Python 云端服务
├── local/          # Python 本地网关与工具
├── web/            # SolidJS Web 界面
│   ├── app/        # @loong/web
│   ├── api/        # @loong/web-api
│   └── ui/         # @loong/ui
├── tui/            # 终端界面
├── desktop/        # Electron 桌面端
├── shared/         # 共享契约与客户端
├── dsh-plugins/    # DeepSeek Harness 插件
├── engineering/    # 工程与交付配置
└── docs/           # 架构与设计文档
```

Python 使用 uv workspace 管理，根 `pyproject.toml` 统一约束版本，各子包声明实际依赖，共用 `uv.lock`。前端使用 Bun workspace，依赖版本统一在根 `package.json` 的 `catalog` 中维护。

## 文档与参与开发

- [整体架构](docs/architecture-design.md)
- [技术栈](docs/technology-stack.md)
- [工程模块结构](docs/project-structure.md)
- [云端构建与运行](cloud/BUILD.md)
- [Docker 部署](DOCKER.md)
- [本地网关构建与运行](local/BUILD.md)
- [本地网关 Windows 安装包](local/INSTALLER.md)
- [Web 聊天执行器](web/chat-executor.md)
- [Web 消息加载与增量同步](web/message-sync.md)
- [Web 工具调用 Loop](web/tool-loop.md)
- [Web UI 规范](web/UI_Spec.md)
- [LLM SSE 事件状态流转](cloud/LLM_SSE_EVENT_FLOW.md)
- [项目协作规范](AGENTS.md)
- [Web 协作规范](web/AGENTS.md)

欢迎通过 Issue 讨论需求或问题，通过 Pull Request 提交改进。开发前请阅读对应模块规范，保持改动范围清晰，并说明验证结果。

## 许可证

本项目使用 [MIT License](LICENSE)。
