"""Git tools: commit and diff."""

import logging
import os

from .base import Tool, ToolResult

logger = logging.getLogger(__name__)


class GitCommitTool(Tool):
    name = "GitCommit"
    description = "Commit changes to git. Stages specified files and creates a commit."
    parameters = {
        "type": "object",
        "properties": {
            "message": {
                "type": "string",
                "description": "Commit message",
            },
            "files": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of file paths to stage and commit",
            },
        },
        "required": ["message", "files"],
    }

    def __init__(self, project_root: str):
        self.project_root = os.path.realpath(project_root)

    async def execute(self, message: str, files: list, **kwargs) -> ToolResult:
        try:
            import subprocess

            for f in files:
                subprocess.run(
                    ["git", "add", f],
                    cwd=self.project_root,
                    capture_output=True,
                    text=True,
                )

            result = subprocess.run(
                ["git", "commit", "-m", message],
                cwd=self.project_root,
                capture_output=True,
                text=True,
            )

            if result.returncode != 0:
                return ToolResult(
                    tool_name=self.name,
                    success=False,
                    error=f"git commit failed: {result.stderr}",
                )

            hash_result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=self.project_root,
                capture_output=True,
                text=True,
            )
            commit_hash = hash_result.stdout.strip()[:8]

            return ToolResult(
                tool_name=self.name,
                success=True,
                output=f"Committed {len(files)} file(s). Hash: {commit_hash}",
            )
        except Exception as e:
            return ToolResult(tool_name=self.name, success=False, error=str(e))


class GitDiffTool(Tool):
    name = "GitDiff"
    description = "Show git diff of changes. Use to review what has changed before committing."
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "File or directory path to diff (default: all changes)",
            },
        },
        "required": [],
    }

    def __init__(self, project_root: str):
        self.project_root = os.path.realpath(project_root)

    async def execute(self, path: str = "", **kwargs) -> ToolResult:
        try:
            import subprocess

            cmd = ["git", "diff"]
            if path:
                cmd.append(path)

            result = subprocess.run(
                cmd,
                cwd=self.project_root,
                capture_output=True,
                text=True,
            )

            if not result.stdout:
                return ToolResult(
                    tool_name=self.name,
                    success=True,
                    output="No changes detected.",
                )

            return ToolResult(
                tool_name=self.name,
                success=True,
                output=result.stdout[:10000],
            )
        except Exception as e:
            return ToolResult(tool_name=self.name, success=False, error=str(e))