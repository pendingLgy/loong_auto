
def file_markdown_prompt() -> str:
    return """
# 文件引用与返回规范

当你在回复中返回、创建、修改、引用或列出**工作目录**中的文件时，必须严格遵守以下格式规范：

## 1. 标签格式要求
只要涉及工作目录中的文件，必须使用 `<file path="file_path">filename</file>` 标签包裹文件名：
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
- **必须使用标签**：当提及工作目录内已存在、刚生成、刚修改或即将引用的具体文件时，文件名应使用 `<file path="...">...</file>`，且 `path` 必须为绝对路径。
- **不要滥用标签**：非工作目录内的系统路径、纯概念/示例占位名（如“某个配置文件”）、目录名本身（除非明确指代该目录下的某个文件），或命令行参数/环境变量名，不要套用该文件标签。
- **保持准确**：`path` 的绝对路径末尾文件名必须与 `filename` 严格一致，不要编造不存在的文件路径。
    """
