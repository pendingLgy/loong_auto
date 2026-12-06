# app 构建与运行

`web/app` 对应包：

```text
@loong/web
```

技术栈：

- SolidJS 2
- Vite 8
- TypeScript
- Tailwind CSS 4
- Kobalte
- `@loong/web-api`
- `@solid-primitives/event-listener`

## 环境

- Bun
- Node.js 22.12+
- 依赖版本由根 `package.json` catalog 管理

## 安装

在仓库根目录执行：

```powershell
bun install
```

## 开发

```powershell
bun run build:api
bun run dev:web
```

或在 `web/app` 内：

```powershell
bun run dev
```

地址：

```text
http://127.0.0.1:5173
```

代理：

```text
/api -> http://127.0.0.1:9528
```

代理目标可通过环境变量覆盖：

```powershell
$env:VITE_API_PROXY_TARGET = "http://127.0.0.1:9528"
```

前端统一请求相对路径 `/api/...`，不再保存固定网关地址。

## 构建

```powershell
bun run build:api
bun run build:web
```

产物：

```text
web/app/dist
```

## 生产运行

先构建 App 静态产物：

```powershell
npm run build:serve
```

`build:serve` 是 `build:app` 的别名，用于明确构建静态服务所需产物。也可以直接执行：

```powershell
npm run build:app
```

启动同源静态服务：

```powershell
powershell -ExecutionPolicy Bypass -File web/app/scripts/serve-app.ps1
```

或：

```powershell
npm run serve:app
```

`build:app` 构建到 `web/app/dist`，启动脚本直接托管该目录。

启动参数：

```text
-ApiTarget  本地网关地址，默认 http://127.0.0.1:9528
-Port       静态服务端口，默认 4173
-Dist       静态文件目录，默认 web/app/dist
-Server     server.mjs 路径，默认 web/app/server.mjs
```

相对路径以 `web/app` 为基准。

也可以手动构建 API 和 Web：

```powershell
bun run build:api
bun run build:web
```

启动同源静态服务器：

```powershell
cd web/app
$env:API_TARGET = "http://127.0.0.1:9528"
$env:PORT = "4173"
node server.mjs
```

或：

```powershell
bun run --filter '@loong/web' serve
```

访问：

```text
http://127.0.0.1:4173
```

静态服务器负责：

- 托管 `dist/`；
- SPA 路由回退 `index.html`；
- 将 `/api/*` 流式转发到本地网关；
- 去除浏览器 Origin/Referer，避免生产端口触发网关跨域限制。

完整说明见 [STATIC_SERVER.md](STATIC_SERVER.md)。

## 类型检查

```powershell
bun run typecheck
```

`web/app` 单包：

```powershell
bun run --filter '@loong/web' typecheck
```

## 启动配置

[index.html](index.html)

```html
<script type="module" src="/src/main.tsx"></script>
```

[vite.config.ts](vite.config.ts)

```ts
plugins: [solid(), tailwindcss()]
server: {
  host: "127.0.0.1",
  port: 5173,
  strictPort: true,
  proxy: {
    "/api": {
      target: process.env.VITE_API_PROXY_TARGET ?? "http://127.0.0.1:9528"
    }
  }
}
```

## 目录

```text
web/app/
├── package.json
├── index.html
├── vite.config.ts
├── tsconfig.json
└── src/
    ├── App.tsx
    ├── main.tsx
    ├── styles.css
    ├── assets/icons/
    │   ├── GlobeIcon.tsx
    │   ├── PanelIcon.tsx
    │   ├── ServerIcon.tsx
    │   └── ThemeIcon.tsx
    ├── context/
    │   ├── GlobalContext.tsx
    │   ├── LayoutContext.tsx
    │   ├── LocaleContext.tsx
    │   └── ServerContext.tsx
    ├── page/
    ├── runtime/
    │   ├── http/
    │   │   ├── index.ts
    │   │   └── request.ts
    │   └── i18n/
    │       └── en-US.ts
    ├── store/
    │   ├── layout.ts
    │   ├── locale.ts
    │   ├── server.ts
    │   └── theme.ts
    └── view/
        ├── IndexView.tsx
        ├── setting/
        │   ├── AppearanceSettings.tsx
        │   ├── ClientSettings.tsx
        │   ├── LanguageSettings.tsx
        │   ├── SettingsDialog.tsx
        │   └── classes.ts
        └── layout/
            ├── MainLayout.tsx
            └── SideNav.tsx
```

## 关键模块

### MainLayout

- 左、中、右三栏；
- 左右折叠；
- 拖动调整宽度；
- 左侧服务器信息下拉；
- 语言与主题控制。

### Context

```text
GlobalContext   主题
ServerContext   同源检查与访问令牌
LoginContext    登录会话
LocaleContext   国际化
LayoutContext   布局状态与拖动
```

### Store

```text
loong.web.theme
loong.web.layout
loong.web.locale
loong.web.server-config
loong.web.auth
```

### HTTP

`runtime/http/request.ts` 提供：

```ts
createHttpClient({
  baseUrl: "",
  timeoutMs,
  translate: t,
})
```

`baseUrl` 为空时直接请求相对路径 `/api/...`。

## 手工验证

1. 清空 `localStorage` 后打开应用，网关不需要令牌时直接进入登录；
2. 网关启用令牌时，健康检查失败并打开访问令牌弹窗；
3. 输入错误令牌时显示连接错误；
4. 保存正确令牌后关闭弹窗；
5. 左侧服务器图标可查看当前 origin 与令牌状态；
6. 左右折叠按钮控制对应区域；
7. 拖动分隔条调整宽度，刷新后保持；
8. 小屏时左右区域自动隐藏；
9. 语言切换与主题切换生效。

## 常见问题

### 找不到 `@loong/web-api`

先执行：

```powershell
bun run build:api
```

### 类型找不到 API 最新定义

重新构建 API 包并重启 Vite：

```powershell
bun run build:api
bun run dev:web
```
