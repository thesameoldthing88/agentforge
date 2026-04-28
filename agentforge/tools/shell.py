"""Shell execution tool."""

import asyncio
import logging
import os
import re

from .base import Tool, ToolResult

logger = logging.getLogger(__name__)

BLOCKED_PATTERNS = [
    r"\brm\s+-rf\b",
    r"\brmdir\s+/[sS]\b",
    r"\bdel\s+/[sS]\b",
    r"\bformat\s+[A-Za-z]:",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bhalt\b",
    r"\bchkdsk\b",
    r"\bdiskpart\b",
    r"\breg\s+delete\b",
    r"\bregedit\b",
    r"\bnet\s+user\b",
    r"\bnet\s+localgroup\b",
    r"\bpowershell\s+-enc\b",
    r"\bcmd\s+/c\b.*\bdel\b",
    r"\bcurl\b.*\|\s*\bsh\b",
    r"\bwget\b.*\|\s*\bsh\b",
    r"\bshred\b",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r"\b:()\s*\{\s*:\s*\|\s*:\s*&\s*\}",
]

BLOCKED_COMMANDS = {
    "format", "shutdown", "reboot", "halt", "chkdsk", "diskpart",
    "regedit", "mkfs", "shred",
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

    def __init__(self, project_root: str, unsafe_mode: bool = False, safe_mode: bool = False):
        self.project_root = os.path.realpath(project_root)
        self.unsafe_mode = unsafe_mode
        self.safe_mode = safe_mode

    def _is_dangerous(self, command: str) -> tuple:
        if self.unsafe_mode:
            return False, ""

        cmd_check = command.strip().split()[0] if command.strip() else ""
        cmd_base = os.path.basename(cmd_check).lower()

        if cmd_base in BLOCKED_COMMANDS:
            return True, f"Command '{cmd_base}' is blocked for safety."

        for pattern in BLOCKED_PATTERNS:
            if re.search(pattern, command, re.IGNORECASE):
                return True, "Command matches blocked pattern. Use --unsafe to allow."

        if self.safe_mode:
            read_only = {"ls", "dir", "cat", "type", "head", "tail", "find", "which",
                         "where", "echo", "pwd", "python", "python3", "pip", "pip3",
                         "node", "npm", "pytest", "git", "gitdiff"}
            if cmd_base not in read_only:
                return True, f"Command '{cmd_base}' blocked in safe mode. Only read-only tools allowed."

        return False, ""

    async def execute(self, command: str, timeout: int = 30, **kwargs) -> ToolResult:
        is_dangerous, reason = self._is_dangerous(command)
        if is_dangerous:
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=reason,
            )

        try:
            is_windows = os.name == "nt"
            shell_cmd = command
            if is_windows:
                shell_cmd = command

            proc = await asyncio.create_subprocess_shell(
                shell_cmd,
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