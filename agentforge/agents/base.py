"""Base agent class with conversation memory, streaming, summarization, and cost tracking."""

import logging
from abc import ABC
from typing import Callable, Dict, List, Optional

from ..config import AgentConfig
from ..llm.base import LLMProvider
from ..models import InteractionMode, SessionCostTracker, UserDecision
from ..prompts.supervisor_system import SUPERVISOR_SYSTEM
from ..prompts.worker_systems import CODER_SYSTEM, TESTER_SYSTEM, RESEARCHER_SYSTEM
from ..tools.base import ToolRegistry

logger = logging.getLogger(__name__)

SYSTEM_PROMPTS = {
    "supervisor": SUPERVISOR_SYSTEM,
    "coder": CODER_SYSTEM,
    "tester": TESTER_SYSTEM,
    "researcher": RESEARCHER_SYSTEM,
}

MAX_TOOL_ROUNDS = 10


class ConversationMemory:
    def __init__(self, max_messages: int = 50, context_window: int = 128000):
        self.messages: List[Dict[str, str]] = []
        self.max_messages = max_messages
        self.context_window = context_window
        self._summarized_prefix: str = ""

    def add(self, role: str, content: str) -> None:
        self.messages.append({"role": role, "content": content})
        self._enforce_limit()

    def add_system(self, content: str) -> None:
        existing = [m for m in self.messages if m["role"] == "system"]
        if existing:
            existing[0]["content"] = content
        else:
            self.messages.insert(0, {"role": "system", "content": content})

    def get_messages(self) -> List[Dict[str, str]]:
        return list(self.messages)

    def clear(self) -> None:
        self.messages.clear()
        self._summarized_prefix = ""

    def get_token_estimate(self) -> int:
        total = self._summarized_prefix_len()
        for m in self.messages:
            total += len(m["content"]) // 4
        return total

    def _summarized_prefix_len(self) -> int:
        return len(self._summarized_prefix) // 4

    def _enforce_limit(self) -> None:
        token_est = self.get_token_estimate()
        threshold = int(self.context_window * 0.75)
        if token_est < threshold:
            return

        while len(self.messages) > 6 and self.get_token_estimate() > threshold * 0.6:
            system_msgs = [m for m in self.messages if m["role"] == "system"]
            non_system = [m for m in self.messages if m["role"] != "system"]
            dropped = non_system[:max(1, len(non_system) // 3)]
            for msg in dropped:
                self._summarized_prefix += msg["content"][:200] + " "
            self.messages = system_msgs + non_system[len(dropped):]

        if self._summarized_prefix and not any(
            m["role"] == "system" and "Previous context summary" in m["content"]
            for m in self.messages
        ):
            summary_msg = {
                "role": "system",
                "content": f"Previous context summary (compressed): {self._summarized_prefix[:2000]}",
            }
            self.messages.insert(1 if self.messages and self.messages[0]["role"] == "system" else 0, summary_msg)


class Agent(ABC):
    def __init__(
        self,
        config: AgentConfig,
        llm: LLMProvider,
        tools: ToolRegistry,
        cost_tracker: Optional[SessionCostTracker] = None,
        ui_callbacks: Optional[Dict[str, Callable]] = None,
        interaction_mode: InteractionMode = InteractionMode.AUTO,
    ):
        self.config = config
        self.llm = llm
        self.tools = tools
        self.memory = ConversationMemory(context_window=config.context_window)
        self.cost_tracker = cost_tracker or SessionCostTracker()
        self.ui_callbacks = ui_callbacks or {}
        self.interaction_mode = interaction_mode

        system_prompt = config.system_prompt or SYSTEM_PROMPTS.get(config.role.value, "You are a helpful AI assistant.")
        self.memory.add_system(system_prompt)

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def agent_id(self) -> str:
        return self.config.agent_id

    def _record_cost(self, tokens_used: int) -> None:
        if tokens_used > 0:
            self.cost_tracker.record_usage(
                agent_id=self.agent_id,
                agent_name=self.name,
                model=self.config.model,
                provider=self.config.provider,
                tokens_used=tokens_used,
            )

    async def _maybe_confirm_tool(self, tool_name: str, arguments: Dict) -> Optional[UserDecision]:
        if self.interaction_mode == InteractionMode.AUTO:
            return None

        needs_confirm = False
        if self.interaction_mode == InteractionMode.CONFIRM_WRITES and tool_name in ("WriteFile",):
            needs_confirm = True
        elif self.interaction_mode == InteractionMode.CONFIRM_ALL and tool_name in ("WriteFile", "ShellExec"):
            needs_confirm = True

        if not needs_confirm:
            return None

        confirm_fn = self.ui_callbacks.get("confirm_tool")
        if confirm_fn:
            return await confirm_fn(tool_name, arguments)
        return None

    async def think(self, prompt: str, max_tool_rounds: int = MAX_TOOL_ROUNDS) -> str:
        self.memory.add("user", prompt)

        think_fn = self.ui_callbacks.get("agent_thinking")
        if think_fn:
            think_fn(self.name, prompt[:100])

        for round_num in range(max_tool_rounds):
            response = await self.llm.complete_with_retry(
                messages=self.memory.get_messages(),
                tools=self.tools.get_schemas(self.config.tools) if self.config.tools else None,
                temperature=self.config.temperature,
                max_tokens=self.config.max_tokens,
                model=self.config.model,
            )

            self._record_cost(response.tokens_used)

            if response.content:
                self.memory.add("assistant", response.content)
                think_fn = self.ui_callbacks.get("agent_thinking")
                if think_fn:
                    think_fn(self.name, response.content[:200])

            if response.tool_calls:
                for tc in response.tool_calls:
                    tool_data = tc if isinstance(tc, dict) else tc
                    tool_name = tool_data.get("tool_name", "") if isinstance(tool_data, dict) else getattr(tool_data, "tool_name", "")
                    arguments = tool_data.get("arguments", {}) if isinstance(tool_data, dict) else getattr(tool_data, "arguments", {})

                    logger.info(f"[{self.name}] Tool call: {tool_name}({arguments})")
                    tool_fn = self.ui_callbacks.get("tool_call")
                    if tool_fn:
                        tool_fn(self.name, tool_name, arguments)

                    user_decision = await self._maybe_confirm_tool(tool_name, arguments)
                    if user_decision and not user_decision.approved:
                        self.memory.add("user", f"Tool {tool_name} was REJECTED by user: {user_decision.feedback}")
                        continue

                    result = await self.tools.execute_tool(tool_name, arguments)

                    file_fn = self.ui_callbacks.get("file_change")
                    if file_fn and tool_name == "WriteFile" and result.success:
                        file_fn(arguments.get("path", ""), "WRITE", result.output)

                    result_msg = f"Tool {tool_name} result: {'SUCCESS' if result.success else 'FAILED'}\n{result.output}"
                    if result.error:
                        result_msg += f"\nError: {result.error}"
                    self.memory.add("user", result_msg)

                continue

            return response.content

        return response.content if response.content else "Maximum tool rounds reached without a final response."

    async def think_simple(self, prompt: str) -> str:
        self.memory.add("user", prompt)
        response = await self.llm.complete_with_retry(
            messages=self.memory.get_messages(),
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            model=self.config.model,
        )
        self._record_cost(response.tokens_used)
        self.memory.add("assistant", response.content)
        return response.content

    def reset_memory(self) -> None:
        system_prompt = self.config.system_prompt or SYSTEM_PROMPTS.get(self.config.role.value, "")
        self.memory.clear()
        if system_prompt:
            self.memory.add_system(system_prompt)