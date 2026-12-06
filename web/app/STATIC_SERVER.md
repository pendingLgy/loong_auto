# Web 同源静态服务改造说明

## 目标

Vite 构建的 SolidJS 应用统一通过当前页面的 `/api/...` 访问本地网关：

```text
浏览器
  ├── GET /                  -> 静态 index.html
  ├── GET /assets/...        -> 静态资源
  └── GET /api/...           -> 本地网关
```

前端不再保存或请求固定的：

```text
http://127.0.0.1:9528
```

## 改造前

```text
浏览器 -- http://127.0.0.1:9528/api/... --> 本地网关
```

问题：

- 生产页面与 API 不同源，需要 CORS；
- 客户端需要配置网关地址；
- HTTPS 页面请求 HTTP API 会被浏览器拦截；
- SSE、Cookie、认证头需要额外跨域处理；
- 部署地址变化需要重新配置前端。

## 改造后

### 开发期

```text
浏览器 -> Vite 5173
          ├── /api/* -> http://127.0.0.1:9528
          └── 其他    -> Vite 开发资源
```

Vite 代理：

```ts
server: {
  proxy: {
    "/api": {
      target: process.env.VITE_API_PROXY_TARGET ?? "http://127.0.0.1:9528",
      changeOrigin: false,
    },
  },
}
```

可覆盖代理目标：

```powershell
$env:VITE_API_PROXY_TARGET = "http://127.0.0.1:9528"
bun run dev:web
```

### 生产期

```text
浏览器 -> Node 静态服务器 4173
            ├── /api/* -> 本地网关 9528
            ├── 静态文件 -> web/app/dist
            └── 其他路径 -> dist/index.html
```

静态服务器：

```text
web/app/server.mjs
```

## 前端请求规则

### API 客户端

`DEFAULT_API_CONFIG.baseUrl` 为空：

```ts
export const DEFAULT_API_CONFIG: ApiConfig = {
  baseUrl: "",
  timeoutMs: 5_000,
};
```

`runtime/http/request.ts` 对空 baseUrl 返回相对路径：

```text
/api/cloud/common/api/sessions?...
```

不再拼接固定主机。

### SSE

`runtime/session/executor.ts` 使用：

```ts
const query = new URLSearchParams({clientId});
const url = `/api/cloud/sse/subscribe?${query.toString()}`;
```

SSE 与普通请求走同一个同源入口。

### 客户端配置

`ServerContext` 不再配置网关 URL：

- 服务地址固定为当前页面 origin；
- 只保留本地网关访问令牌；
- 健康检查自动执行；
- 令牌通过 `X-Security-Token` 发送；
- 登录态仍通过 `Authorization` 发送。

## 构建与启动

构建 API 与 Web：

```powershell
npm run build:serve
```

启动：

```powershell
powershell -ExecutionPolicy Bypass -File web/app/scripts/serve-app.ps1
```

或：

```powershell
npm run serve:app
```

## 静态服务器

[server.mjs](server.mjs) 使用 Node.js 内置模块，无额外运行时依赖。

### 启动

```powershell
cd web/app
$env:PORT = "4173"
$env:API_TARGET = "http://127.0.0.1:9528"
node server.mjs
```

或：

```powershell
bun run --filter '@loong/web' serve
```

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `HOST` | `0.0.0.0` | 监听地址 |
| `PORT` | `4173` | 静态服务端口 |
| `API_TARGET` | `http://127.0.0.1:9528` | 本地网关地址 |

### 行为

- `/api`、`/api/*` 转发到 `API_TARGET`；
- 转发保留方法、请求头与请求体；
- 去除浏览器 `Origin` / `Referer`，网关按服务端请求处理，不再依赖生产端口加入 CORS 白名单；
- SSE 响应使用 `pipe` 流式写回，不缓冲；
- 静态文件从 `dist/` 读取；
- 不存在的静态路径回退 `dist/index.html`，支持 Solid Router；
- `index.html` 不缓存，带 hash 的资源使用长期缓存；
- 拒绝越出 `dist/` 的路径。

### 部署示例

```powershell
bun run build:api
bun run build:web

cd web/app
$env:API_TARGET = "http://127.0.0.1:9528"
$env:PORT = "4173"
node server.mjs
```

生产环境可在 Node 静态服务器前增加 Nginx、Caddy 或云负载均衡，整个站点只需要暴露一个端口。

## 目录

```text
web/app/
├── server.mjs          # 生产静态服务器 + /api 代理
├── vite.config.ts      # 开发代理
├── package.json        # serve 脚本
└── dist/               # Vite 构建产物
```

## 验证

```powershell
bun run typecheck
bun run build:api
bun run build:web
```

启动本地网关和静态服务器后检查：

```text
http://127.0.0.1:4173/
http://127.0.0.1:4173/assets/...
http://127.0.0.1:4173/api/status/health
```

## 注意事项

- 不要再把 API 地址写入前端构建产物；
- 静态服务器与网关必须在同一可访问网络；
- SSE 不能被中间层压缩或缓冲；
- 如果部署在子路径，需要同步设置 Vite `base` 和代理前缀；
- 生产 HTTPS 由反向代理终止时，转发到 `API_TARGET` 的内部地址保持 HTTP 即可。
