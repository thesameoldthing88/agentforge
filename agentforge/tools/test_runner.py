"""Test runner tool."""

import asyncio
import logging
import os

from .base import Tool, ToolResult

logger = logging.getLogger(__name__)

TEST_COMMANDS = {
    "python": "python -m pytest {path} -v --tb=short 2>&1",
    "javascript": "npx jest {path} --no-coverage 2>&1",
    "typescript": "npx jest {path} --no-coverage 2>&1",
    "go": "go test {path} -v 2>&1",
    "rust": "cargo test 2>&1",
}


class RunTestsTool(Tool):
    name = "RunTests"
    description = "Run the project's test suite. Returns pass/fail results with output."
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to test file or directory (default: project test directory)",
            },
            "framework": {
                "type": "string",
                "description": "Test framework to use (auto-detected if not specified)",
            },
        },
        "required": [],
    }

    def __init__(self, project_root: str, language: str = "python"):
        self.project_root = os.path.realpath(project_root)
        self.language = language

    async def execute(self, path: str = "", framework: str = "", **kwargs) -> ToolResult:
        try:
            cmd_template = TEST_COMMANDS.get(self.language, TEST_COMMANDS["python"])

            if not path:
                test_dirs = ["tests", "test", "spec"]
                found = False
                for d in test_dirs:
                    if os.path.isdir(os.path.join(self.project_root, d)):
                        path = d
                        found = True
                        break
                if not found:
                    path = "."

            cmd = cmd_template.format(path=path)

            proc = await asyncio.create_subprocess_shell(
                cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.project_root,
            )

            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
            except asyncio.TimeoutError:
                proc.kill()
                return ToolResult(
                    tool_name=self.name,
                    success=False,
                    error="Test execution timed out after 120s",
                )

            out = stdout.decode("utf-8", errors="replace")
            err = stderr.decode("utf-8", errors="replace")
            combined = out + err

            success = proc.returncode == 0

            summary = "ALL TESTS PASSED" if success else "TESTS FAILED"
            output = f"Command: {cmd}\n{summary}\n\n{combined[-8000:]}"

            return ToolResult(
                tool_name=self.name,
                success=success,
                output=output,
                error="" if success else combined[-2000:],
            )
        except Exception as e:
            return ToolResult(tool_name=self.name, success=False, error=str(e))