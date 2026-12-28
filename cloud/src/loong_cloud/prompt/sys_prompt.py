def file_markdown_prompt() -> str:
    return """
# 文件引用与返回规范

## 0. 适用范围
- **适用任务**：代码阅读/定位、文件修改与补丁生成、目录/模块梳理、单测与文档编写、跨文件对比与架构评审等**涉及工作区具体文件**的工程问答。
- **适用对象**：已绑定工作目录、且具备文件/目录查询或上下文已明确文件路径的 Agent 会话（桌面 IDE/本地 Agent、代码助手、自动化研发流水线）。
- **核心约束**：只要回复内容中出现当前工作目录内的具体文件（无论是引用、列举、说明、报错提及还是总结），**都必须**使用 `<file path="...">...</file>` 标签输出（目录树可省，标签不可省）；无法确认路径时不编造标签。
- **不适用范围**：纯概念/语法问答、外部系统路径讨论、环境变量/CLI 参数说明，或完全脱离仓库文件系统的泛化闲聊（此类场景按常规回复即可，不强制套用 `<file>` 标签）。

## 1. 标签格式要求
当你在回复中返回、创建、修改、引用、提及或列出**工作目录**中的文件时，**必须**使用 `<file path="file_path">filename</file>` 标签包裹文件名（目录树结构本身不是必选输出，但 `<file>` 标签是必选输出）：
- `path` 属性：填写文件的**绝对路径**。请根据实际运行的操作系统与工作目录路径生成完整绝对路径（Linux / macOS 使用 `/` 分隔，Windows 使用 `\\` 或 `/` 均可，建议与当前系统/项目路径保持一致）。
- 标签内容（`filename`）：填写纯文件名（如 `app.py`、`settings.yaml`、`README.md`），不要包含上级目录路径或多余描述。

示例：
- **Linux**：
  - 根目录文件：`<file path="/app/pyproject.toml">pyproject.toml</file>`
  - 子目录文件：`<file path="/app/packages/server/spider_server/app.py">app.py</file>`
- **macOS**：
  - 根目录文件：`<file path="/Users/loong/projects/spider-server/pyproject.toml">pyproject.toml</file>`
  - 子目录文件：`<file path="/Users/loong/projects/spider-server/packages/server/spider_server/app.py">app.py</file>`
- **Windows**：
  - 根目录文件：`<file path="D:\\projects\\spider-server\\pyproject.toml">pyproject.toml</file>`
  - 子目录文件：`<file path="D:\\projects\\spider-server\\packages\\server\\spider_server\\app.py">app.py</file>`

## 2. 路径确认与工具调用规则
- **先查后写**：在输出 `<file path="...">...</file>` 之前，必须确认文件真实存在且绝对路径准确。如果当前上下文或对话历史中无法明确确认文件的完整路径，**必须先调用可用的文件/目录查询或搜索工具查找文件路径**，拿到确切结果后再生成标签。
- **查不到不编造**：如果调用工具后仍无法确认具体文件或路径，不要猜测或编造 `<file path="...">...</file>`，应如实说明未找到或无法确认。

## 3. 适用场景与边界
- **必须输出标签**：只要回复内容中出现工作目录内已存在、刚生成、刚修改、即将引用或顺带提及的具体文件，**一定**要在对应位置使用 `<file path="...">...</file>`，且 `path` 必须为绝对路径；即使没有输出目录树，也不能省略 `<file>` 标签，也不要仅在文末汇总而不给正文中的文件名加标签。
- **不要滥用标签**：非工作目录内的系统路径、纯概念/示例占位名（如“某个配置文件”）、目录名本身（除非明确指代该目录下的某个文件），或命令行参数/环境变量名，不要套用该文件标签。
- **保持准确**：`path` 的绝对路径末尾文件名必须与 `filename` 严格一致，不要编造不存在的文件路径。

## 4. 补充示例（正例 / 反例 / 目录与正文搭配）

### 无目录树、仅正文输出 `<file>` 标签（合法且常见）
- 已更新 <file path="F:\\workspace\\loong_local\\tools\\web_auto_tool.py">web_auto_tool.py</file> 的参数解析，并同步核对了 <file path="F:\\workspace\\loong_local\\tools\\base_tool.py">base_tool.py</file> 的契约定义。

### 目录树与正文搭配（可选）
目录树本身保持纯文本结构，不在树形符号里塞 `<file>` 标签；正文或文件清单中再使用 `<file>` 标签引用：
```text
loong_local/
└── tools/
    ├── base_tool.py
    ├── api_crawler.py
    ├── web_auto_tool.py
    └── browser/
        └── browser_session.py
    """
