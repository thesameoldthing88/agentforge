"""Code search tool for searching the codebase."""

import fnmatch
import logging
import os
import re
from typing import List

from .base import Tool, ToolResult

logger = logging.getLogger(__name__)


class CodeSearchTool(Tool):
    name = "CodeSearch"
    description = "Search the codebase for code matching a pattern or query. Returns matching file paths and line numbers with context."
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query - can be a regex pattern or plain text",
            },
            "file_pattern": {
                "type": "string",
                "description": "Glob pattern to filter files (e.g. '*.py', '*.js'). Default: all files.",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of results to return (default: 20)",
            },
        },
        "required": ["query"],
    }

    def __init__(self, project_root: str):
        self.project_root = os.path.realpath(project_root)

    def _should_skip(self, dirpath: str) -> bool:
        skip = {".git", "__pycache__", "node_modules", ".agentforge", ".venv", "venv", ".mypy_cache"}
        return os.path.basename(dirpath) in skip

    async def execute(self, query: str, file_pattern: str = "**/*", max_results: int = 20, **kwargs) -> ToolResult:
        try:
            pattern = re.compile(query, re.IGNORECASE)
        except re.error:
            pattern = re.compile(re.escape(query), re.IGNORECASE)

        results: List[str] = []
        count = 0

        for root, dirs, files in os.walk(self.project_root):
            dirs[:] = [d for d in dirs if not self._should_skip(os.path.join(root, d))]

            for filename in sorted(files):
                if not fnmatch.fnmatch(filename, file_pattern.replace("**/*", "*")):
                    if file_pattern != "**/*":
                        continue

                filepath = os.path.join(root, filename)
                rel_path = os.path.relpath(filepath, self.project_root)

                try:
                    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                        for line_num, line in enumerate(f, 1):
                            if pattern.search(line):
                                results.append(f"{rel_path}:{line_num}: {line.rstrip()}")
                                count += 1
                                if count >= max_results:
                                    break
                except (OSError, UnicodeDecodeError):
                    continue

                if count >= max_results:
                    break

        if results:
            output = f"Found {count} match(es) for '{query}':\n"
            output += "=" * 60 + "\n"
            output += "\n".join(results)
        else:
            output = f"No matches found for '{query}'"

        return ToolResult(tool_name=self.name, success=True, output=output)