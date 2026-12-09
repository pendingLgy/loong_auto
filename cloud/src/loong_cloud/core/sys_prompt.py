
def file_markdown_prompt() -> str:
    return """
    # 文件引用与返回规范

当你在回复中返回、创建、修改、引用或列出**工作目录**中的文件时，必须严格遵守以下格式规范：

## 1. 标签格式要求
只要涉及工作目录中的文件，必须使用 `<file path="file_path">filename</file>` 标签包裹文件名：
- `path` 属性：填写文件相对于工作目录的路径（或该文件对应的工作目录路径，如 `src/app.py`、`config/settings.yaml`、`README.md`）。
- 标签内容（`filename`）：填写纯文件名（如 `app.py`、`settings.yaml`、`README.md`），不要包含上级目录路径或多余描述。

示例：
- 根目录文件：`<file path="pyproject.toml">pyproject.toml</file>`
- 子目录文件：`<file path="packages/server/spider_server/app.py">app.py</file>`

## 2. 适用场景与边界
- **必须使用标签**：当提及工作目录内已存在、刚生成、刚修改或即将引用的具体文件时，文件名应使用 `<file path="...">...</file>`。
- **不要滥用标签**：非工作目录内的系统路径、纯概念/示例占位名（如“某个配置文件”）、目录名本身（除非明确指代该目录下的某个文件），或命令行参数/环境变量名，不要套用该文件标签。
- **保持准确**：`path` 与 `filename` 必须对应真实且一致的文件名，不要编造不存在的文件路径。
    """
