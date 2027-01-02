"""当前系统 Shell 工具：只负责构造命令并通过沙箱执行。

安全判定、路径校验与进程隔离都由 ToolExecutor / SandboxExecutor 负责；
Shell 命令一律按高危处理（``requires_approval = True``）。
"""
import os
import platform
from typing import Any

from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, ToolContext


class ShellParameters(BaseToolParameters):
    """Shell 命令工具参数定义"""

    command: str = Field(
        min_length=1,
        description=(
            "Complete shell command to execute. Provide only one simple command per call; do not use pipes, "
            "redirections, variables, wildcards, or chained commands. Any file paths operated on must stay "
            "within the allowed workspace, and file operations must return absolute file paths."
        ),
    )

    timeout: float = Field(default=30, gt=0, le=300,
                           description="Command execution timeout in seconds")


class ShellResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False


class ShellTool(ABSTool[ShellParameters, ShellResult]):
    tool_name = "shell_command"

    request_model = ShellParameters
    requires_approval = True
    uses_sandbox = True
    summary_fields = ("command",)
    command_field = "command"

    def __init__(self) -> None:
        self.shell = default_shell()

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述；子类必须实现。"""
        return (
            f"Host OS: {platform.system()} {platform.release()}; Shell: {default_shell()}. "
            "Use native system commands; do not use Python to manipulate files. Use UTF-8 for text. "
            "Execute only one simple command per call; do not use pipes, redirections, variables, wildcards, or cd. "
            "Explain the command purpose and scope of impact in risk_reason. "
            "Do not self-declare authorization. Operate only within the user-specified scope."
        )

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return cls.request_model.model_json_schema()


    async def execute(self, session_id:str, context: ToolContext, request: ShellParameters) -> ShellResult:
        command = request.command
        arguments = ["-c"]
        if os.name == "nt":
            arguments = ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command"]
            command = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; " + command

        result = await context.run([self.shell, *arguments, command], timeout=request.timeout)

        return ShellResult(
            exit_code=result.exit_code,
            stdout=result.stdout,
            stderr=result.stderr,
            timed_out=result.timed_out,
        )

def default_shell() -> str:
    """当前平台的默认 Shell 可执行文件。"""
    import shutil

    shell = ((shutil.which("pwsh") or shutil.which("powershell")) if os.name == "nt"
             else (shutil.which("bash") or shutil.which("sh")))
    if not shell:
        raise RuntimeError("Not found Shell")
    return shell
