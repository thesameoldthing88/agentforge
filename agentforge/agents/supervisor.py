"""Supervisor agent - the brain that plans, delegates, and reviews."""

import logging
import re
from typing import Any, Callable, Dict, List, Optional

from .base import Agent
from ..config import AgentConfig
from ..llm.base import LLMProvider
from ..models import (
    Artifact,
    InteractionMode,
    ProjectState,
    ReviewResult,
    ReviewVerdict,
    SessionCostTracker,
    Task,
    TaskStatus,
)
from ..prompts.supervisor_system import (
    SUPERVISOR_DELEGATE_PROMPT,
    SUPERVISOR_PLAN_PROMPT,
    SUPERVISOR_REVIEW_PROMPT,
    SUPERVISOR_SYSTEM,
)
from ..tools.base import ToolRegistry

logger = logging.getLogger(__name__)


class SupervisorAgent(Agent):
    def __init__(
        self,
        config: AgentConfig,
        llm: LLMProvider,
        tools: ToolRegistry,
        workers: Optional[Dict[str, Any]] = None,
        cost_tracker: Optional[SessionCostTracker] = None,
        ui_callbacks: Optional[Dict[str, Callable]] = None,
        interaction_mode: InteractionMode = InteractionMode.AUTO,
    ):
        worker_descriptions = ""
        if workers:
            descs = []
            for wid, worker in workers.items():
                descs.append(f"- {worker.name} (ID: {wid}): {worker.config.role.value}")
            worker_descriptions = "\n".join(descs)

        config.system_prompt = config.system_prompt or SUPERVISOR_SYSTEM.format(
            worker_descriptions=worker_descriptions or "- No workers registered"
        )
        super().__init__(config, llm, tools, cost_tracker, ui_callbacks, interaction_mode)
        self.workers = workers or {}

    async def plan(self, state: ProjectState) -> List[Task]:
        if not self.tools.has_tool("ListFiles"):
            existing_files = "Unable to list files"
        else:
            result = await self.tools.execute_tool("ListFiles", {"path": "."})
            existing_files = result.output if result.success else "Unable to list files"

        prompt = SUPERVISOR_PLAN_PROMPT.format(
            user_prompt=state.user_prompt,
            language="python",
            existing_files=existing_files,
        )

        response = await self.think_simple(prompt)
        return self._parse_plan(response)

    def _parse_plan(self, response: str) -> List[Task]:
        tasks = []
        task_counter = 0
        lines = response.strip().split("\n")

        current_task = None

        for line in lines:
            line = line.strip()
            if not line:
                continue

            task_match = re.match(r"(?:\d+\.?\s*)?TASK:\s*(.+)", line, re.IGNORECASE)
            if task_match:
                if current_task:
                    tasks.append(current_task)
                task_counter += 1
                current_task = Task(
                    id=f"t{task_counter:03d}",
                    description=task_match.group(1).strip(),
                    priority=3,
                )
                continue

            deps_match = re.match(r"DEPS:\s*(.+)", line, re.IGNORECASE)
            if deps_match and current_task:
                deps_str = deps_match.group(1).strip()
                if deps_str.upper() != "NONE":
                    deps = [d.strip() for d in deps_str.split(",")]
                    resolved = []
                    for d in deps:
                        d = d.strip()
                        if d.isdigit():
                            resolved.append(f"t{int(d):03d}")
                        else:
                            resolved.append(d)
                    current_task.dependencies = resolved
                continue

            prio_match = re.match(r"PRIORITY:\s*(\d)", line, re.IGNORECASE)
            if prio_match and current_task:
                current_task.priority = int(prio_match.group(1))
                continue

            if current_task and not any(kw in line.upper() for kw in ["TASK:", "DEPS:", "PRIORITY:"]):
                if line.startswith("-") or line.startswith("*") or re.match(r"^\d+\.", line):
                    current_task.description += " " + line.lstrip("-*0123456789. ")

        if current_task:
            tasks.append(current_task)

        if not tasks:
            task_counter = 0
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                match = re.match(r"^\s*(\d+)[.\)]\s*(.+)", line)
                if match:
                    task_counter += 1
                    tasks.append(Task(
                        id=f"t{task_counter:03d}",
                        description=match.group(2).strip(),
                        priority=3,
                    ))
                elif re.match(r"^\s*[-*]\s*(.+)", line) and task_counter < 1:
                    task_counter += 1
                    tasks.append(Task(
                        id=f"t{task_counter:03d}",
                        description=re.match(r"^\s*[-*]\s*(.+)", line).group(1).strip(),
                        priority=3,
                    ))

        return tasks

    async def delegate(
        self, task: Task, worker: Any, state: ProjectState
    ) -> str:
        relevant_files = self._get_relevant_files(task, state)
        completed_summary = self._get_completed_summary(state)
        prior_feedback = "\n".join(task.feedback) if task.feedback else "None"

        acceptance = self._generate_acceptance_criteria(task)

        prompt = SUPERVISOR_DELEGATE_PROMPT.format(
            task_description=task.description,
            acceptance_criteria=acceptance,
            relevant_files=relevant_files,
            completed_summary=completed_summary,
            prior_feedback=prior_feedback,
        )

        task.mark_in_progress(worker.agent_id)
        return prompt

    async def review(
        self, task: Task, artifact: Artifact, state: ProjectState
    ) -> ReviewResult:
        artifact_files = "\n\n".join(
            f"--- {path} ---\n{content}"
            for path, content in artifact.files.items()
        )

        acceptance = self._generate_acceptance_criteria(task)

        prompt = SUPERVISOR_REVIEW_PROMPT.format(
            task_description=task.description,
            acceptance_criteria=acceptance,
            artifact_files=artifact_files or "No files produced",
            artifact_summary=artifact.summary,
        )

        response = await self.think_simple(prompt)
        return self._parse_review(response)

    def _parse_review(self, response: str) -> ReviewResult:
        response_upper = response.strip().upper()

        if response_upper.startswith("APPROVED"):
            return ReviewResult(
                verdict=ReviewVerdict.APPROVED,
                feedback=response,
                score=1.0,
            )
        elif response_upper.startswith("REJECTED"):
            feedback = response[len("REJECTED"):].strip().lstrip(":").strip()
            return ReviewResult(
                verdict=ReviewVerdict.REJECTED,
                feedback=feedback,
                score=0.2,
            )
        elif response_upper.startswith("PARTIAL"):
            feedback = response[len("PARTIAL"):].strip().lstrip(":").strip()
            return ReviewResult(
                verdict=ReviewVerdict.PARTIAL,
                feedback=feedback,
                score=0.5,
            )
        else:
            if "APPROVED" in response_upper and "REJECTED" not in response_upper:
                return ReviewResult(verdict=ReviewVerdict.APPROVED, feedback=response, score=0.8)
            if "REJECTED" in response_upper:
                return ReviewResult(verdict=ReviewVerdict.REJECTED, feedback=response, score=0.2)
            return ReviewResult(verdict=ReviewVerdict.PARTIAL, feedback=response, score=0.5)

    async def final_review(self, state: ProjectState) -> ReviewResult:
        file_listing = "\n".join(
            f"{path} ({len(content)} chars)" for path, content in state.file_tree.items()
        )
        completed = len(state.get_approved_tasks())
        total = len(state.plan)

        prompt = f"""Perform a FINAL REVIEW of the completed project:

User's Original Request: {state.user_prompt}
Total Tasks: {total} ({completed} approved)

Project Files:
{file_listing}

Does the project fully satisfy the user's request? Are there any gaps, missing features, or quality issues?
Respond APPROVED if the project is complete and meets the user's standards.
Respond REJECTED: [reason] if there are significant issues."""

        response = await self.think_simple(prompt)
        return self._parse_review(response)

    async def handle_deadlock(self, state: ProjectState) -> List[Task]:
        prompt = f"""There is a deadlock in the task plan. The following tasks are blocked:

{self._format_blocked_tasks(state)}

Modify the plan to break the deadlock. You can:
- Remove unnecessary dependencies
- Reorder tasks
- Merge tasks
- Split tasks differently

Provide updated tasks in the same TASK/DEPS/PRIORITY format."""

        response = await self.think_simple(prompt)
        new_tasks = self._parse_plan(response)
        return new_tasks

    def _generate_acceptance_criteria(self, task: Task) -> str:
        return f"Implementation of: {task.description}. Code must be functional, follow project conventions, and handle edge cases."

    def _get_relevant_files(self, task: Task, state: ProjectState) -> str:
        files = state.file_tree
        if not files:
            return "No existing project files"
        listing = "\n".join(f"  - {path}" for path in sorted(files.keys()))
        return f"Current project files:\n{listing}"

    def _get_completed_summary(self, state: ProjectState) -> str:
        if not state.completed_tasks:
            return "No tasks completed yet"
        summaries = []
        for tid, artifact in state.completed_tasks.items():
            task = state.get_task_by_id(tid)
            desc = task.description if task else tid
            summaries.append(f"- [DONE] {desc}: {artifact.summary}")
        return "\n".join(summaries)

    def _format_blocked_tasks(self, state: ProjectState) -> str:
        blocked = []
        for task in state.plan:
            if task.status == TaskStatus.PENDING and task.dependencies:
                unmet = [
                    d for d in task.dependencies
                    if state.get_task_by_id(d) is None
                    or state.get_task_by_id(d).status != TaskStatus.APPROVED
                ]
                if unmet:
                    blocked.append(f"Task {task.id}: {task.description} (waiting on: {unmet})")
        return "\n".join(blocked) if blocked else "No blocked tasks"