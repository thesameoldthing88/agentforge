"""Linter tool for running static analysis."""

import asyncio
import logging
import os

from .base import Tool, ToolResult

logger = logging.getLogger(__name__)

LINTER_COMMANDS = {
    "python": {"ruff": "ruff check {path}", "mypy": "mypy {path}", "flake8": "flake8 {path}"},
    "javascript": {"eslint": "npx eslint {path}"},
    "typescript": {"eslint": "npx eslint {path}", "tsc": "npx tsc --noEmit"},
    "go": {"golint": "golint {path}", "vet": "go vet {path}"},
}


class LinterTool(Tool):
    name = "Linter"
    description = "Run a linter or type checker on code. Returns violations and errors."
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "File or directory to lint",
            },
            "linter": {
                "type": "string",
                "description": "Specific linter to use (e.g. 'ruff', 'mypy', 'eslint'). Auto-detected if not specified.",
            },
        },
        "required": ["path"],
    }

    def __init__(self, project_root: str, language: str = "python"):
        self.project_root = os.path.realpath(project_root)
        self.language = language

    async def execute(self, path: str, linter: str = "", **kwargs) -> ToolResult:
        try:
            resolved = self.validate_path(path, self.project_root)
            if not os.path.exists(resolved):
                return ToolResult(tool_name=self.name, success=False, error=f"Path not found: {path}")

            linters = LINTER_COMMANDS.get(self.language, {})

            if linter and linter in linters:
                commands = [linter]
            elif linters:
                commands = list(linters.keys())[:2]
            else:
                return ToolResult(
                    tool_name=self.name,
                    success=False,
                    error=f"No linters configured for language: {self.language}",
                )

            all_output = ""
            has_errors = False

            for cmd_name in commands:
                cmd_template = linters[cmd_name]
                cmd = cmd_template.format(path=resolved)

                proc = await asyncio.create_subprocess_shell(
                    cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=self.project_root,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60)

                out = stdout.decode("utf-8", errors="replace")
                err = stderr.decode("utf-8", errors="replace")
                combined = out + err

                if combined.strip():
                    all_output += f"\n--- {cmd_name} ---\n{combined}\n"
                if proc.returncode != 0:
                    has_errors = True

            if not all_output.strip():
                all_output = "No linting issues found."

            return ToolResult(
                tool_name=self.name,
                success=not has_errors,
                output=all_output,
            )
        except Exception as e:
            return ToolResult(tool_name=self.name, success=False, error=str(e))