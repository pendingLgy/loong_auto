# app 协作规范

作用于 `web/app`，补充 [web/AGENTS.md](../AGENTS.md)。

## 职责

- 负责 Web 页面、布局、交互、运行时请求与应用状态。
- 接口契约来自 `@loong/web-api`，HTTP 调用统一走 `runtime/http`，禁止页面直接 `fetch`。
- 不实现工具执行、审批或云端编排。
- 交互组件优先 Kobalte。

## 目录

```text
src/
├── assets/
├── context/
├── event/
├── page/
├── runtime/
│   ├── http/
│   └── i18n/
├── store/
└── view/
    ├── chat/
    ├── layout/
    │   └── side_nav/
    ├── login/
    ├── server/
    ├── session/
    ├── setting/
    └── user/
```

- `store/` 只做持久化，不含 `createSignal`、JSX 或请求逻辑。
- `context/` 管理运行时状态与业务组合。
- `event/` 统一维护事件总线、事件名常量与事件类型。
- `view/` 按页面、布局、聊天、登录、服务端弹窗、设置、用户拆分。
- `runtime/http/` 提供请求、endpoint 绑定与错误类型。
- `runtime/i18n/` 提供英文词典，中文通过 `t(key, fallback)` 提供。

## 布局与上下文

- `MainLayout`：左、中、右三栏、拖动与折叠。
- `SideNav`：客户端信息、语言 / 主题、用户菜单、设置入口。
- Provider 顺序：

```text
Locale → HttpClient → Global → IndexView → Server → Login → Layout → MainLayout → SideNav
```

- `LoginContext` 只管理会话与持久化，不直接调用 API。
- 登录 / 注册调用在 `LoginDialog`，退出调用在 `SideNav`。
- 会话保存到 `loong.web.auth`，`user_token = sha256(id + ":" + username)`。

## 持久化

- `store` 中写入浏览器的对象字段统一使用下划线命名。
- `loong.web.layout`：`left_width`、`right_width`、`left_open`、`right_open`。
- `loong.web.auth`：`access_token`、`refresh_token`、`token_type`、`expires_in`、`user`、`user_token`。
- `loong.web.server-config`：`security_token`；网关地址固定为同源。
- 旧版驼峰字段数据不兼容，不做迁移；缺失字段使用默认值。

## 请求与国际化

- `request.ts` 只发送请求并返回 `Response`。
- `HttpClientContext` 提供统一的 `apiClient()`，负责 endpoint 绑定、错误捕获与全局错误提示。
- `GlobalContext` 只管理主题。
- 自动携带 `Authorization`、`X-Security-Token`、`X-User-Token`、`Accept-Language`。
- `HttpClientContext` 使用 Effect 处理接口错误；401 时用 `refresh_token` 刷新并重试一次。
- 刷新接口仍返回 401 时清除会话，提示登录过期，3 秒后刷新页面。
- 捕获 `HttpRequestError` 时优先使用其 `message`。
- 中文使用 fallback：`t(key, "中文")`。

## 表单

- 字段使用纵向布局：标签在上，输入框在下，间距 `gap-1.5`。
- 输入框统一 `h-10`、`rounded-lg`、边框与 focus ring；不要用 placeholder 代替标签。
- 必填字段在标签右侧显示红色 `*`，星号使用 `aria-hidden="true"`，不进入无障碍名称。
- 必填状态使用 `aria-required="true"`，不使用原生 `required` 或浏览器默认必填样式。
- 必填与格式校验使用组件内自定义校验，`form` 加 `novalidate`，不依赖浏览器原生提示。
- 校验失败时输入框使用红色边框与红色 focus ring，并设置 `aria-invalid="true"`。
- 字段错误信息显示在对应输入框下方，使用 `text-[12px]` 红色文字与 `role="alert"`。
- 错误区域预留固定高度，错误出现或消失不得改变表单高度。
- 错误信息通过 `id` 与输入框的 `aria-describedby` 关联。
- 用户修改字段时清除该字段错误；提交时重新执行完整校验。
- 密码使用 `type="password"`，最少 8 位；注册时确认密码必须与密码一致。
- 提交期间禁用提交按钮并显示 loading，使用 `try/finally` 恢复状态。
- 非字段级接口错误显示在表单底部，不伪装成某个输入框的错误。

# SolidJS 2.0 Context 与 UI 组件功能定义规范

## 1. 状态与通信分层原则

* **持久化与共享领域状态**：使用 Context 结合 Signal 或 Store 维护跨多级组件共享的单一事实源，如布局开关、面板尺寸、服务连接配置与国际化状态。
* **服务端数据与缓存**：交由 `@tanstack/solid-query` 管理查询缓存、请求状态与失效重取，不在 Context 或全局 Signal 中重复维护接口状态。
* **瞬时跨组件动作**：使用事件总线处理一次性触发指令与广播，如新建对话、打开特定弹框、快捷键命令与全局提示。禁止使用布尔 Signal 配合副作用监听来模拟事件触发。
* **局部组件状态**：仅作用于单个组件实例的临时交互态或未提交表单草稿，保留在组件局部作用域内，不提升到 Context。

### 1.1 事件总线使用边界

* **仅用于非父子通信**：事件总线只处理没有直接父子关系的跨分支组件动作，如侧边栏触发顶层弹窗、快捷键广播。父子组件必须通过 Props、Context 状态或语义化方法直接通信。
* **禁止父子事件绕行**：父组件不得通过事件总线通知直接子组件；子组件不得通过事件总线请求直接父组件变更状态。
* **禁止事件模拟状态**：不得用布尔 Signal 配合副作用监听模拟事件触发；一次性动作使用事件总线，持续状态由 Context 或局部状态表达。
* **监听生命周期**：事件监听必须注册在常驻节点或组件作用域内，并在 `onCleanup` 中注销，避免重复订阅与泄漏。

### 1.2 事件目录与命名

* **统一目录**：所有事件总线定义放在 `src/event/`，按业务域拆分文件，通过 `src/event/index.ts` 统一导出。
* **名称集中维护**：事件名字符串集中定义在 `src/event/names.ts` 的 `EVENT_NAMES` 常量中，禁止在业务代码中硬编码事件名。
* **类型与常量关联**：事件 payload 类型使用 `EVENT_NAMES` 的常量作为计算属性键，确保事件名与类型定义同步。
* **发布与监听一致**：发布和监听都必须使用 `EVENT_NAMES`，不得直接传字符串字面量。

---

## 2. Context 功能定义规范

* **职责边界**：只承载跨层级共享且长期存在的领域状态与语义化操作方法；不存放单组件私有状态、临时交互态或未经确认的编辑草稿。
* **读取契约**：暴露的状态读取项统一采用无参访问器函数形式，确保读取发生在响应式追踪作用域内，防止在 Provider 或消费端解构出静态快照。
* **写入契约**：对外提供语义明确的操作方法收口状态变更逻辑，避免外部组件直接拼装深层状态路径或随意覆盖全局配置。
* **装配校验**：自定义 Context 钩子在缺少对应 Provider 时必须明确抛出错误，及早暴露组件树装配遗漏。

### 2.1 ContextValue 命名规范

* **变量加所属 Context 前缀**：ContextValue 中的状态与派生变量必须使用所属 Context 的小驼峰前缀，如 `ServerContext` 使用 `serverReady`、`serverUrl`、`serverSecurityToken`、`serverConfigured`、`serverConnected`、`serverChecking`、`serverConnectionFailed`、`serverSessionExpired`、`serverApiClient`。
* **状态与派生值使用名词**：Accessor 字段在前缀后使用名词或名词短语，如 `serverUrl`、`serverConfigured`、`serverConnectionFailed`、`serverApiClient`，读取时通过函数调用获取最新值。
* **方法与动作使用动词并带 Func 后缀**：对外方法统一使用动词开头的短语并以 `Func` 结尾，如 `checkConnectionFunc`、`testConnectionFunc`、`saveAndConnectFunc`、`disconnectServerFunc`、`openConfigFunc`、`clearConnectionFailedFunc`。
* **状态与方法不得同名**：禁止用同一个字段既表示状态又表示动作；需要同时暴露时，状态用 Context 前缀加名词，动作用动词加 `Func` 后缀，如 `serverConfigOpen` 与 `openConfigFunc`。
* **布尔状态语义明确**：布尔 Accessor 使用 `serverReady`、`serverConnected`、`serverConfigured`、`serverChecking`、`serverConnectionFailed` 等可读状态名，避免 `flag`、`status` 等模糊命名。
* **避免 getter 前缀**：状态读取项直接使用名词命名，不使用 `getServerUrl` 形式；方法也不使用 `getXxx` 伪装成状态。
* **Setter 仅用于受控写入**：优先暴露语义化动作方法；只有纯状态赋值且语义足够清晰时才使用 `setXxx`，不得用 Setter 替代业务流程方法。
* **命名与响应式契约一致**：名称必须体现其为 Accessor、动作方法或普通值，调用方据此决定是否调用，避免把函数当值传递或把值当函数调用。

---

## 3. UI 组件功能定义与分层规范

* **布局与壳层组件**：保持常驻挂载，负责组织路由出口、侧边栏、常驻事件监听以及顶层弹框宿主；不承载具体业务表单校验与提交细节。
* **业务容器与弹框组件**：负责衔接 Context 或服务端查询编排业务流程；涉及表单编辑时，必须在内部维护独立草稿副本，仅在确认提交时写回外部状态或触发回调，取消操作不得污染外部数据。
* **基础与展示组件**：优先通过属性接收数据与事件回调，减少对特定业务 Context 的隐式依赖，提高复用性与可测试性。

---

## 4. Props 与细粒度响应式规范

* **禁止顶层解构属性对象**：在组件函数体顶层解构属性对象会破坏细粒度追踪或过早求值，所有属性访问必须保留在响应式作用域中。
* **禁止非追踪作用域提前取值**：信号、派生访问器与状态字段必须在渲染表达式、条件渲染、派生计算或副作用回调中读取，避免在组件初始化阶段一次性取值变成静态值。
* **传参与调用方式严格一致**：向子组件传递访问器函数时，子组件需按函数调用获取最新值；在渲染表达式中传入当前值时，子组件按对应值类型读取，避免混用导致类型不匹配或响应性丢失。
* **事件回调命名与流向**：组件向外部上报用户动作或请求外部流转时，统一采用事件回调属性，由调用方或宿主层决定后续状态变更与业务跳转。

---

## 5. 跨组件弹框与嵌套路由规范

* **弹框挂载与生命周期**：跨组件弹框与抽屉应由常驻顶层宿主统一控制显隐，并挂载到文档顶层节点以避免父级裁剪或层级遮挡；事件监听需注册在常驻节点上并在销毁时清理。
* **弹框数据交互**：一次性选择或表单确认场景采用异步结果闭环回传；编辑全局或服务端实体时传递目标标识，由弹框内部读取最新数据源并在保存后触发刷新。
* **嵌套路由隔离**：共享布局应置于父级路由并渲染子路由出口，子页面只关注自身视图，避免在子页面内重复包裹布局导致切换时连带重建。

## 样式

- 只用 Tailwind 工具类。
- 禁止 `<style>`、`style={...}` 和组件级 CSS。
- 主题使用 `.dark`，遵循 [UI_Spec.md](../UI_Spec.md)。

## 验证

```powershell
bun run typecheck
bun run build:api
bun run build:web
```

手工检查：客户端配置、登录注册、会话恢复、左右折叠拖动、设置 Tabs、语言与主题切换。
