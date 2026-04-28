"""Docker-based sandbox for isolated code execution."""

import asyncio
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)


class DockerSandbox:
    def __init__(
        self,
        project_root: str,
        image: str = "agentforge-sandbox:latest",
        memory_limit: str = "2g",
        cpu_limit: float = 1.0,
        network: str = "restricted",
    ):
        self.project_root = os.path.realpath(project_root)
        self.image = image
        self.memory_limit = memory_limit
        self.cpu_limit = cpu_limit
        self.network = network
        self.container_id: Optional[str] = None

    async def start(self) -> None:
        try:
            import docker
            client = docker.from_env()

            network_mode = "none" if self.network == "restricted" else "bridge"

            container = client.containers.run(
                self.image,
                command="tail -f /dev/null",
                detach=True,
                volumes={self.project_root: {"bind": "/project", "mode": "rw"}},
                working_dir="/project",
                mem_limit=self.memory_limit,
                nano_cpus=int(self.cpu_limit * 1e9),
                network_mode=network_mode,
            )
            self.container_id = container.id
            logger.info(f"Docker sandbox started: {self.container_id[:12]}")
        except Exception as e:
            logger.warning(f"Failed to start Docker sandbox: {e}. Falling back to local execution.")
            self.container_id = None

    async def execute(self, command: str, timeout: int = 30) -> dict:
        if not self.container_id:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.project_root,
            )
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
                return {
                    "stdout": stdout.decode("utf-8", errors="replace"),
                    "stderr": stderr.decode("utf-8", errors="replace"),
                    "exit_code": proc.returncode or 0,
                }
            except asyncio.TimeoutError:
                proc.kill()
                return {"stdout": "", "stderr": f"Timeout after {timeout}s", "exit_code": -1}

        try:
            import docker
            client = docker.from_env()
            container = client.containers.get(self.container_id)
            exit_code, output = container.exec_run(
                cmd=f"bash -c '{command}'",
                workdir="/project",
            )
            stdout = output.decode("utf-8", errors="replace")
            return {"stdout": stdout, "stderr": "", "exit_code": exit_code}
        except Exception as e:
            return {"stdout": "", "stderr": str(e), "exit_code": -1}

    async def stop(self) -> None:
        if self.container_id:
            try:
                import docker
                client = docker.from_env()
                container = client.containers.get(self.container_id)
                container.stop()
                container.remove()
                logger.info(f"Docker sandbox stopped: {self.container_id[:12]}")
            except Exception as e:
                logger.warning(f"Failed to stop Docker container: {e}")
            self.container_id = None