"""Orchestrator - main loop engine with Live UI, git, parallel exec, interactive, budget."""

import asyncio
import difflib
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import Config
from .llm.router import LLMRouter
from .models import (
    AgentRole,
    Artifact,
    InteractionMode,
    ProjectState,
    ReviewResult,
    ReviewVerdict,
    Task,
    TaskStatus,
    UserDecision,
)
from .agents.supervisor import SupervisorAgent
from .agents.coder import CoderAgent
from .agents.tester import TesterAgent
from .agents.researcher import ResearcherAgent
from .state import StateManager
from .tools.base import ToolRegistry
from .tools.filesystem import ReadFileTool, WriteFileTool, ListFilesTool
from .tools.shell import ShellExecTool
from .tools.git_tool import GitCommitTool, GitDiffTool
from .tools.linter import LinterTool
from .tools.search import CodeSearchTool
from .tools.web_search import WebSearchTool
from .tools.test_runner import RunTestsTool
from .ui.terminal import TerminalUI

logger = logging.getLogger(__name__)


class Orchestrator:
    def __init__(
        self,
        config: Config,
        unsafe_mode: bool = False,
        safe_mode: bool = False,
        interaction_mode: InteractionMode = InteractionMode.AUTO,
        dry_run: bool = False,
        max_budget: float = 0.0,
    ):
        self.config = config
        self.safe_mode = safe_mode
        self.state = ProjectState(
            project_root=config.project.root,
            project_name=config.project.name,
            quality_threshold=config.quality_threshold,
            max_iterations=config.max_iterations,
            interaction_mode=interaction_mode,
            is_dry_run=dry_run,
        )
        self.state.cost_tracker.max_budget_usd = max_budget if max_budget > 0 else config.max_budget_usd
        self.state_manager = StateManager(config.project.root)
        self.llm_router = LLMRouter(config)
        self.tools = self._build_tool_registry(unsafe_mode, safe_mode)
        self.ui = TerminalUI(ui_config=config.ui)
        self.supervisor: Optional[SupervisorAgent] = None
        self.workers: Dict[str, Any] = {}
        self._build_agents()

    def _build_tool_registry(self, unsafe_mode: bool, safe_mode: bool = False) -> ToolRegistry:
        registry = ToolRegistry()
        root = self.config.project.root

        registry.register(ReadFileTool(root))
        if not safe_mode:
            registry.register(WriteFileTool(root))
        registry.register(ListFilesTool(root))
        registry.register(ShellExecTool(root, unsafe_mode=unsafe_mode, safe_mode=safe_mode))
        registry.register(GitCommitTool(root))
        registry.register(GitDiffTool(root))
        registry.register(LinterTool(root, language=self.config.project.language))
        registry.register(CodeSearchTool(root))
        registry.register(RunTestsTool(root, language=self.config.project.language))
        registry.register(WebSearchTool(search_engine="duckduckgo"))

        return registry

    def _build_agents(self) -> None:
        ui_callbacks = {
            "agent_thinking": self.ui.show_agent_thinking,
            "tool_call": self.ui.show_tool_call,
            "file_change": self.ui.show_file_change,
            "confirm_tool": self._confirm_tool_callback,
            "stream_text": self.ui.show_stream_token,
            "streaming_enabled": self.config.ui.streaming,
        }

        supervisor_config = self.config.supervisor
        supervisor_llm = self.llm_router.get_provider_for_agent(supervisor_config)

        worker_agents: Dict[str, Any] = {}
        for worker_id, worker_config in self.config.workers.items():
            worker_llm = self.llm_router.get_provider_for_agent(worker_config)

            if worker_config.role == AgentRole.CODER:
                agent = CoderAgent(
                    worker_config, worker_llm, self.tools,
                    cost_tracker=self.state.cost_tracker,
                    ui_callbacks=ui_callbacks,
                    interaction_mode=self.state.interaction_mode,
                )
            elif worker_config.role == AgentRole.TESTER:
                agent = TesterAgent(
                    worker_config, worker_llm, self.tools,
                    cost_tracker=self.state.cost_tracker,
                    ui_callbacks=ui_callbacks,
                    interaction_mode=self.state.interaction_mode,
                )
            elif worker_config.role == AgentRole.RESEARCHER:
                agent = ResearcherAgent(
                    worker_config, worker_llm, self.tools,
                    cost_tracker=self.state.cost_tracker,
                    ui_callbacks=ui_callbacks,
                    interaction_mode=self.state.interaction_mode,
                )
            else:
                agent = CoderAgent(
                    worker_config, worker_llm, self.tools,
                    cost_tracker=self.state.cost_tracker,
                    ui_callbacks=ui_callbacks,
                    interaction_mode=self.state.interaction_mode,
                )

            worker_agents[worker_id] = agent
            self.workers[worker_id] = agent

        self.supervisor = SupervisorAgent(
            supervisor_config,
            supervisor_llm,
            self.tools,
            workers=worker_agents,
            cost_tracker=self.state.cost_tracker,
            ui_callbacks=ui_callbacks,
            interaction_mode=self.state.interaction_mode,
        )

    async def _confirm_tool_callback(self, tool_name: str, arguments: Dict) -> Optional[UserDecision]:
        if tool_name == "WriteFile":
            path = arguments.get("path", "unknown")
            content = arguments.get("content", "")
            old_content = self._read_current_file(path)
            if old_content is not None:
                diff_text = self._generate_diff(old_content, content, path)
                approved = self.ui.confirm_file_write(path, diff_text)
            else:
                approved = self.ui.confirm_file_write(path, "(new file)")
            if not approved:
                return UserDecision(approved=False, feedback="User rejected this file write")
            self._backup_file(path)
        elif tool_name == "ShellExec":
            command = arguments.get("command", "")
            approved = self.ui.confirm_shell_command(command)
            if not approved:
                return UserDecision(approved=False, feedback="User rejected this command")
        return None

    def _read_current_file(self, rel_path: str) -> Optional[str]:
        full = os.path.join(self.config.project.root, rel_path)
        if os.path.isfile(full):
            try:
                with open(full, "r", encoding="utf-8", errors="replace") as f:
                    return f.read()
            except OSError:
                pass
        return None

    def _generate_diff(self, old: str, new: str, path: str) -> str:
        old_lines = old.splitlines(keepends=True)
        new_lines = new.splitlines(keepends=True)
        diff = difflib.unified_diff(old_lines, new_lines, fromfile=f"a/{path}", tofile=f"b/{path}")
        return "".join(diff)

    def _backup_file(self, rel_path: str) -> None:
        full = os.path.join(self.config.project.root, rel_path)
        if os.path.isfile(full):
            bak = full + ".bak"
            try:
                shutil.copy2(full, bak)
            except OSError:
                pass

    def _auto_git_init(self) -> None:
        root = self.config.project.root
        git_dir = os.path.join(root, ".git")
        if not os.path.isdir(git_dir):
            try:
                subprocess.run(["git", "init"], cwd=root, capture_output=True, text=True, timeout=10)
                logger.info("Initialized git repository")
            except Exception as e:
                logger.warning(f"Failed to git init: {e}")

    async def _auto_git_commit(self, task: Task) -> None:
        if not self.config.auto_git:
            return
        try:
            subprocess.run(["git", "add", "-A"], cwd=self.config.project.root, capture_output=True, timeout=10)
            git_tool = self.tools.get("GitCommit")
            if git_tool:
                result = await git_tool.execute(
                    message=f"[agentforge] task {task.id}: {task.description[:60]}",
                    files=self._get_changed_files() or ["-A"],
                )
                if result.success:
                    self.state.git_history.append(result.output)
                    self.ui.log_activity(f"Git commit: {task.id}")
        except Exception as e:
            logger.warning(f"Auto git commit failed: {e}")

    def _get_changed_files(self) -> List[str]:
        try:
            result = subprocess.run(
                ["git", "diff", "--name-only"],
                cwd=self.config.project.root,
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip().split("\n")
            result2 = subprocess.run(
                ["git", "diff", "--name-only", "--cached"],
                cwd=self.config.project.root,
                capture_output=True, text=True, timeout=10,
            )
            if result2.returncode == 0 and result2.stdout.strip():
                return result2.stdout.strip().split("\n")
        except Exception:
            pass
        return []

    def _assign_worker(self, task: Task):
        desc_lower = task.description.lower()
        best_role = AgentRole.CODER
        if any(kw in desc_lower for kw in ["test", "spec", "qa", "coverage", "assert"]):
            best_role = AgentRole.TESTER
        elif any(kw in desc_lower for kw in ["research", "search", "investigate", "find", "look up", "explore"]):
            best_role = AgentRole.RESEARCHER

        for worker in self.workers.values():
            if worker.config.role == best_role:
                return worker

        role_priority = [AgentRole.CODER, AgentRole.TESTER, AgentRole.RESEARCHER]
        for role in role_priority:
            for worker in self.workers.values():
                if worker.config.role == role:
                    return worker

        for w in self.workers.values():
            return w
        return None

    async def run(self, user_prompt: str) -> ProjectState:
        self.state.user_prompt = user_prompt
        self.state_manager.initialize(self.state)

        mode = self.state.interaction_mode
        dry_run = self.state.is_dry_run

        logger.info(f"Starting project: {user_prompt}")
        self.ui.show_header(user_prompt, self.state.max_iterations, self.state.quality_threshold, mode, dry_run)

        if self.config.auto_git:
            self._auto_git_init()

        # Phase 1: PLANNING
        self.ui.start_live(self.state, phase="Planning")
        self.ui.log_activity("Starting planning phase")
        plan = await self.supervisor.plan(self.state)
        self.state.plan = plan
        self._topological_sort()
        self.state_manager.save(self.state)

        if not self.state.plan:
            self.ui.log_activity("Plan was empty - retrying")
            plan = await self.supervisor.plan(self.state)
            self.state.plan = plan
            self._topological_sort()
            self.state_manager.save(self.state)

        if not self.state.plan:
            self.ui.stop_live()
            self.ui.log_activity("Failed to generate a plan")
            return self.state

        self.ui.stop_live()
        self.ui.show_plan(self.state)

        if not self.ui.confirm_plan(self.state):
            self.ui.stop_live()
            return self.state

        if dry_run:
            self.ui.log_activity("Dry run: stopping after plan")
            print("\n[dry-run] Plan generated. No code was executed.")
            return self.state

        # Phase 2: EXECUTION
        self.ui.start_live(self.state, phase="Executing")
        await self._execution_loop()

        # Phase 3: FINAL REVIEW
        self.ui.update_live(self.state, phase="Final Review")
        final_result = await self.supervisor.final_review(self.state)

        self.state_manager.save(self.state)
        self._sync_file_tree()
        self.ui.stop_live()

        self.ui.show_final_result(self.state, final_result.verdict)
        self.ui.notify_completion()

        return self.state

    async def _execution_loop(self) -> None:
        max_parallel = self.config.max_parallel_workers

        while not self.state.all_tasks_done() and self.state.iteration < self.state.max_iterations:
            if self.state.cost_tracker.is_over_budget():
                self.ui.log_activity("BUDGET EXCEEDED - stopping")
                break

            self.state.iteration += 1
            ready_tasks = self.state.get_ready_tasks()

            if not ready_tasks:
                blocked = [t for t in self.state.plan if t.status == TaskStatus.PENDING and t.dependencies]
                if blocked:
                    self.ui.log_activity("Deadlock detected - re-planning")
                    new_tasks = await self.supervisor.handle_deadlock(self.state)
                    self._merge_updated_tasks(new_tasks)
                    self.state_manager.save(self.state)
                    continue
                else:
                    break

            tasks_to_run = ready_tasks[:max_parallel]

            if len(tasks_to_run) == 1:
                await self._execute_single_task(tasks_to_run[0])
            else:
                await self._execute_parallel_tasks(tasks_to_run)

            self._sync_file_tree()
            self.state_manager.save(self.state)

        if self.state.iteration >= self.state.max_iterations:
            self.ui.log_activity(f"Max iterations ({self.state.max_iterations}) reached")

    async def _execute_single_task(self, task: Task) -> None:
        worker = self._assign_worker(task)
        if not worker:
            logger.error(f"No worker available for task {task.id}")
            task.status = TaskStatus.BLOCKED
            return

        self.ui.update_live(self.state, current_task_id=task.id, current_agent=worker.name, phase=f"Task {task.id}")
        self.ui.show_task_start(self.state.iteration, task.id, task.description, worker.name)

        delegation_prompt = await self.supervisor.delegate(task, worker, self.state)
        self.ui.log_activity(f"Delegated {task.id} -> {worker.name}")

        artifact = await worker.execute_task(delegation_prompt)
        artifact.task_id = task.id

        self._merge_artifact_files(artifact)

        review = await self.supervisor.review(task, artifact, self.state)
        self.ui.show_review_result(review.verdict, review.feedback)

        await self._handle_review(task, review, artifact)

    async def _execute_parallel_tasks(self, tasks: List[Task]) -> None:
        for i in range(0, len(tasks), self.config.max_parallel_workers):
            batch = tasks[i:i + self.config.max_parallel_workers]
            coros = []
            for task in batch:
                worker = self._assign_worker(task)
                if not worker:
                    task.status = TaskStatus.BLOCKED
                    continue
                self.ui.show_task_start(self.state.iteration, task.id, task.description, worker.name)
                self.ui.update_live(self.state, current_task_id=task.id, current_agent=worker.name, phase="Parallel")
                coros.append(self._execute_single_task(task))

            results = await asyncio.gather(*coros, return_exceptions=True)
            for task, result in zip(batch, results):
                if isinstance(result, Exception):
                    logger.error(f"Parallel task {task.id} failed: {result}")
                    task.status = TaskStatus.ESCALATED
                    self.ui.log_activity(f"Parallel task {task.id} failed: {str(result)[:60]}")

    async def _handle_review(self, task: Task, review: ReviewResult, artifact: Artifact) -> None:
        if review.verdict == ReviewVerdict.APPROVED:
            task.mark_approved()
            task.output = artifact
            self.state.completed_tasks[task.id] = artifact
            self.ui.log_activity(f"Task {task.id} APPROVED")
            self.state_manager.checkpoint(self.state, task.id)
            await self._auto_git_commit(task)
            await self._run_integration_check()
        elif review.verdict == ReviewVerdict.REJECTED:
            task.mark_rejected(review.feedback)
            self.ui.log_activity(f"Task {task.id} REJECTED: {review.feedback[:60]}")
            if len(task.feedback) >= self.config.max_task_retries:
                self.ui.log_activity(f"Task {task.id} ESCALATED (max retries)")
                task.status = TaskStatus.ESCALATED
        elif review.verdict == ReviewVerdict.PARTIAL:
            task.mark_approved()
            task.output = artifact
            self.state.completed_tasks[task.id] = artifact
            self.ui.log_activity(f"Task {task.id} PARTIALLY APPROVED")
            followup = Task(
                description=f"Fix remaining issues for: {task.description} - {review.feedback[:100]}",
                priority=2,
                dependencies=[],
            )
            self.state.plan.append(followup)
            self.state_manager.checkpoint(self.state, task.id)

    def _merge_artifact_files(self, artifact: Artifact) -> None:
        for path, content in artifact.files.items():
            if content and len(content) > 30:
                self.state.file_tree[path] = content

    def _sync_file_tree(self) -> None:
        root = Path(self.config.project.root)
        for root_dir, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", "node_modules", ".agentforge", ".venv", "venv"}]
            for fname in files:
                fpath = os.path.join(root_dir, fname)
                rel = os.path.relpath(fpath, root)
                try:
                    with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                        self.state.file_tree[rel] = f.read()
                except (OSError, UnicodeDecodeError):
                    pass

    async def _run_integration_check(self) -> None:
        if self.tools.has_tool("RunTests"):
            result = await self.tools.execute_tool("RunTests", {"path": ""})
            if not result.success:
                self.ui.log_activity("Integration test failure")

    def _merge_updated_tasks(self, new_tasks: List[Task]) -> None:
        existing_ids = {t.id for t in self.state.plan}
        for task in new_tasks:
            if task.id not in existing_ids:
                self.state.plan.append(task)

    def _topological_sort(self) -> None:
        tasks = self.state.plan
        task_map = {t.id: t for t in tasks}
        visited = set()
        in_stack = set()
        order = []

        def visit(task_id: str):
            if task_id in visited:
                return
            if task_id in in_stack:
                cycle_task = task_map.get(task_id)
                if cycle_task:
                    cycle_task.dependencies = []
                    logger.warning(f"Removed circular dependency on task {task_id}")
                return
            in_stack.add(task_id)
            if task_id in task_map:
                for dep in task_map[task_id].dependencies:
                    if dep in task_map:
                        visit(dep)
            in_stack.discard(task_id)
            visited.add(task_id)
            if task_id in task_map:
                order.append(task_map[task_id])

        for task in tasks:
            visit(task.id)

        self.state.plan = order