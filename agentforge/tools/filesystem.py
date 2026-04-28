"""Filesystem tools: ReadFile, WriteFile, ListFiles."""

import os
import logging
from typing import Optional

from .base import Tool, ToolResult

logger = logging.getLogger(__name__)


class ReadFileTool(Tool):
    name = "ReadFile"
    description = "Read the contents of a file from the project directory. Use this to examine existing code before making changes."
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path to the file from the project root",
            },
            "offset": {
                "type": "integer",
                "description": "Line number to start reading from (1-indexed, optional)",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum number of lines to read",
            },
        },
        "required": ["path"],
    }

    def __init__(self, project_root: str):
        self.project_root = os.path.realpath(project_root)

    async def execute(self, path: str, offset: Optional[int] = None, limit: Optional[int] = None, **kwargs) -> ToolResult:
        try:
            resolved = self.validate_path(path, self.project_root)
            if not os.path.isfile(resolved):
                return ToolResult(tool_name=self.name, success=False, error=f"File not found: {path}")

            file_size = os.path.getsize(resolved)
            if file_size > 1024 * 1024:
                return ToolResult(tool_name=self.name, success=False, error=f"File too large ({file_size // 1024}KB). Use offset/limit to read in chunks.")

            with open(resolved, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()

            total_lines = len(lines)
            start = (offset or 1) - 1
            end = start + (limit or total_lines)
            selected = lines[start:end]

            result = f"File: {path} ({total_lines} lines)\n"
            result += "=" * 60 + "\n"
            for i, line in enumerate(selected, start=start + 1):
                result += f"{i:4d}: {line}"

            return ToolResult(tool_name=self.name, success=True, output=result)
        except Exception as e:
            return ToolResult(tool_name=self.name, success=False, error=str(e))


class WriteFileTool(Tool):
    name = "WriteFile"
    description = "Write content to a file in the project directory. Creates parent directories if needed. Use this to create or update code files."
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path to the file from the project root",
            },
            "content": {
                "type": "string",
                "description": "The content to write to the file",
            },
        },
        "required": ["path", "content"],
    }

    def __init__(self, project_root: str):
        self.project_root = os.path.realpath(project_root)

    MAX_FILE_SIZE = 100 * 1024
    MAX_READ_SIZE = 1024 * 1024

    async def execute(self, path: str, content: str, backup: bool = True, **kwargs) -> ToolResult:
        try:
            if len(content) > self.MAX_FILE_SIZE:
                return ToolResult(
                    tool_name=self.name,
                    success=False,
                    error=f"File content exceeds {self.MAX_FILE_SIZE // 1024}KB limit. Split into smaller files.",
                )

            resolved = self.validate_path(path, self.project_root)
            os.makedirs(os.path.dirname(resolved), exist_ok=True)

            if backup and os.path.isfile(resolved):
                import shutil
                bak_path = resolved + ".bak"
                try:
                    shutil.copy2(resolved, bak_path)
                except OSError:
                    pass

            with open(resolved, "w", encoding="utf-8") as f:
                f.write(content)

            line_count = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
            return ToolResult(
                tool_name=self.name,
                success=True,
                output=f"Written {line_count} lines to {path}",
            )
        except Exception as e:
            return ToolResult(tool_name=self.name, success=False, error=str(e))


class ListFilesTool(Tool):
    name = "ListFiles"
    description = "List all files in the project directory tree. Use this to understand the project structure."
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative directory path to list (default: project root)",
            },
            "pattern": {
                "type": "string",
                "description": "Glob pattern to filter files (e.g. '*.py', '**/*.js')",
            },
        },
        "required": [],
    }

    def __init__(self, project_root: str):
        self.project_root = os.path.realpath(project_root)

    async def execute(self, path: str = ".", pattern: str = "**/*", **kwargs) -> ToolResult:
        try:
            target = self.validate_path(path, self.project_root)
            if not os.path.isdir(target):
                return ToolResult(tool_name=self.name, success=False, error=f"Not a directory: {path}")

            results = []
            for root, dirs, files in os.walk(target):
                dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules", ".agentforge", ".venv", "venv")]
                for f in files:
                    full = os.path.join(root, f)
                    rel = os.path.relpath(full, self.project_root)
                    results.append(rel)

            import fnmatch
            if pattern != "**/*":
                results = [r for r in results if fnmatch.fnmatch(r, pattern)]

            results.sort()
            output = f"Project files ({len(results)} total)\n"
            output += "=" * 60 + "\n"
            for r in results:
                output += f"  {r}\n"

            return ToolResult(tool_name=self.name, success=True, output=output)
        except Exception as e:
            return ToolResult(tool_name=self.name, success=False, error=str(e))