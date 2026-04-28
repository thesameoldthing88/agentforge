"""Tester agent - writes and runs tests."""

from typing import Callable, Dict, Optional

from .base import Agent
from ..config import AgentConfig
from ..llm.base import LLMProvider
from ..models import Artifact, InteractionMode, SessionCostTracker
from ..prompts.worker_systems import TESTER_SYSTEM
from ..tools.base import ToolRegistry


class TesterAgent(Agent):
    def __init__(
        self,
        config: AgentConfig,
        llm: LLMProvider,
        tools: ToolRegistry,
        cost_tracker: Optional[SessionCostTracker] = None,
        ui_callbacks: Optional[Dict[str, Callable]] = None,
        interaction_mode: InteractionMode = InteractionMode.AUTO,
    ):
        config.system_prompt = config.system_prompt or TESTER_SYSTEM
        super().__init__(config, llm, tools, cost_tracker, ui_callbacks, interaction_mode)

    async def execute_task(self, delegation_prompt: str) -> Artifact:
        response = await self.think(delegation_prompt)

        files = {}
        test_output = ""

        if self.tools.has_tool("RunTests"):
            result = await self.tools.execute_tool("RunTests", {"path": ""})
            test_output = result.output

        if self.tools.has_tool("ListFiles"):
            list_result = await self.tools.execute_tool("ListFiles", {"path": "."})
            if list_result.success:
                for line in list_result.output.split("\n"):
                    line = line.strip()
                    if line and "test" in line.lower() and not line.startswith("Project") and not line.startswith("="):
                        path = line.strip()
                        read_result = await self.tools.execute_tool("ReadFile", {"path": path})
                        if read_result.success:
                            files[path] = read_result.output

        summary = response[:300] if response else "Test execution completed"
        if test_output:
            summary += f"\n\nTest output:\n{test_output[:500]}"

        return Artifact(
            task_id="",
            files=files,
            summary=summary,
            confidence=0.6,
        )