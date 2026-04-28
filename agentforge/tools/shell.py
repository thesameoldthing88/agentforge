"""Shell execution tool."""

import asyncio
import logging
import os

from .base import Tool, ToolResult

logger = logging.getLogger(__name__)

SAFE_COMMANDS = {
    "python", "python3", "pip", "pip3", "node", "npm", "npx",
    "pytest", "pylint", "ruff", "mypy", "flake8", "black",
    "cargo", "go", "make", "cmake",
    "ls", "dir", "cat", "head", "tail", "find", "which", "where",
    "echo", "pwd", "type",
}


class ShellExecTool(Tool):
    name = "ShellExec"
    description = "Execute a shell command in the project directory. Use for running tests, installing packages, or build commands."
    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The shell command to execute",
            },
            "timeout": {
                "type": "integer",
                "description": "Timeout in seconds (default: 30)",
            },
        },
        "required": ["command"],
    }

    def __init__(self, project_root: str, unsafe_mode: bool = False):
        self.project_root = os.path.realpath(project_root)
        self.unsafe_mode = unsafe_mode

    def _is_safe_command(self, command: str) -> bool:
        if self.unsafe_mode:
            return True
        cmd_base = command.strip().split()[0] if command.strip() else ""
        cmd_base = os.path.basename(cmd_base)
        return cmd_base in SAFE_COMMANDS

    async def execute(self, command: str, timeout: int = 30, **kwargs) -> ToolResult:
        if not self._is_safe_command(command):
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=f"Command not in allowlist: {command.strip().split()[0]}. Use --unsafe flag to allow all commands.",
            )

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.project_root,
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                proc.kill()
                return ToolResult(
                    tool_name=self.name,
                    success=False,
                    error=f"Command timed out after {timeout}s",
                )

            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")

            output = f"$ {command}\n"
            if stdout:
                output += f"STDOUT:\n{stdout}\n"
            if stderr:
                output += f"STDERR:\n{stderr}\n"
            output += f"Exit code: {proc.returncode}"

            return ToolResult(
                tool_name=self.name,
                success=proc.returncode == 0,
                output=output,
                error=stderr if proc.returncode != 0 else "",
            )
        except Exception as e:
            return ToolResult(tool_name=self.name, success=False, error=str(e))