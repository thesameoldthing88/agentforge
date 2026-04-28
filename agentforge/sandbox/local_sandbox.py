"""Local sandbox - runs commands directly on the host (less safe, simpler)."""

import asyncio
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)


class CommandResult:
    def __init__(self, stdout: str, stderr: str, exit_code: int):
        self.stdout = stdout
        self.stderr = stderr
        self.exit_code = exit_code

    @property
    def success(self) -> bool:
        return self.exit_code == 0


class LocalSandbox:
    def __init__(self, project_root: str, timeout: int = 30):
        self.project_root = os.path.realpath(project_root)
        self.timeout = timeout

    async def start(self) -> None:
        pass

    async def execute(self, command: str, timeout: Optional[int] = None) -> CommandResult:
        actual_timeout = timeout or self.timeout

        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self.project_root,
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=actual_timeout
            )
            return CommandResult(
                stdout=stdout.decode("utf-8", errors="replace"),
                stderr=stderr.decode("utf-8", errors="replace"),
                exit_code=proc.returncode or 0,
            )
        except asyncio.TimeoutError:
            proc.kill()
            return CommandResult(
                stdout="",
                stderr=f"Command timed out after {actual_timeout}s",
                exit_code=-1,
            )

    async def stop(self) -> None:
        pass