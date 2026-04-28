"""Researcher agent - investigates codebase and web for information."""

from typing import Callable, Dict, Optional

from .base import Agent
from ..config import AgentConfig
from ..llm.base import LLMProvider
from ..models import Artifact, InteractionMode, SessionCostTracker
from ..prompts.worker_systems import RESEARCHER_SYSTEM
from ..tools.base import ToolRegistry


class ResearcherAgent(Agent):
    def __init__(
        self,
        config: AgentConfig,
        llm: LLMProvider,
        tools: ToolRegistry,
        cost_tracker: Optional[SessionCostTracker] = None,
        ui_callbacks: Optional[Dict[str, Callable]] = None,
        interaction_mode: InteractionMode = InteractionMode.AUTO,
    ):
        config.system_prompt = config.system_prompt or RESEARCHER_SYSTEM
        super().__init__(config, llm, tools, cost_tracker, ui_callbacks, interaction_mode)

    async def execute_task(self, delegation_prompt: str) -> Artifact:
        response = await self.think(delegation_prompt)

        return Artifact(
            task_id="",
            files={},
            summary=response[:800] if response else "Research completed",
            confidence=0.8,
        )