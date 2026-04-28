"""Tests for the orchestrator and integration."""

import asyncio
import os
import pytest

from agentforge.config import Config
from agentforge.models import (
    InteractionMode,
    ProjectState,
    ReviewVerdict,
    SessionCostTracker,
    Task,
    TaskStatus,
)
from agentforge.state import StateManager
from agentforge.tools.base import ToolRegistry
from agentforge.tools.filesystem import ReadFileTool, WriteFileTool, ListFilesTool
from agentforge.errors import classify_error


@pytest.fixture
def tmp_project(tmp_path):
    return str(tmp_path)


@pytest.fixture
def config(tmp_project):
    return Config(project={"root": tmp_project, "name": "test", "language": "python"})


class TestStateManager:
    def test_save_and_load(self, tmp_project):
        sm = StateManager(tmp_project)
        state = ProjectState(project_root=tmp_project, user_prompt="test prompt")
        sm.initialize(state)
        loaded = sm.load()
        assert loaded is not None
        assert loaded.user_prompt == "test prompt"

    def test_checkpoint(self, tmp_project):
        sm = StateManager(tmp_project)
        state = ProjectState(project_root=tmp_project)
        sm.initialize(state)
        sm.checkpoint(state, "t001")
        cp = sm.get_latest_checkpoint()
        assert cp is not None

    def test_project_exists(self, tmp_project):
        sm = StateManager(tmp_project)
        assert not sm.project_exists()
        state = ProjectState(project_root=tmp_project)
        sm.initialize(state)
        assert sm.project_exists()

    def test_list_checkpoints(self, tmp_project):
        sm = StateManager(tmp_project)
        state = ProjectState(project_root=tmp_project)
        sm.initialize(state)
        sm.checkpoint(state, "t001")
        sm.checkpoint(state, "t002")
        cps = sm.list_checkpoints()
        assert len(cps) == 2


class TestProjectState:
    def test_get_ready_tasks_no_deps(self):
        state = ProjectState()
        state.plan = [
            Task(id="t1", description="First"),
            Task(id="t2", description="Second"),
        ]
        ready = state.get_ready_tasks()
        assert len(ready) == 2

    def test_get_ready_tasks_with_deps(self):
        state = ProjectState()
        t1 = Task(id="t1", description="First")
        t2 = Task(id="t2", description="Second", dependencies=["t1"])
        state.plan = [t1, t2]
        ready = state.get_ready_tasks()
        assert len(ready) == 1
        assert ready[0].id == "t1"

    def test_deps_met_after_approval(self):
        state = ProjectState()
        t1 = Task(id="t1", description="First")
        t2 = Task(id="t2", description="Second", dependencies=["t1"])
        state.plan = [t1, t2]
        ready = state.get_ready_tasks()
        assert len(ready) == 1
        assert ready[0].id == "t1"
        t1.mark_approved()
        ready = state.get_ready_tasks()
        assert len(ready) == 1
        assert ready[0].id == "t2"

    def test_all_tasks_done(self):
        state = ProjectState()
        t1 = Task(id="t1", description="First")
        t2 = Task(id="t2", description="Second")
        state.plan = [t1, t2]
        assert not state.all_tasks_done()
        t1.mark_approved()
        t2.mark_approved()
        assert state.all_tasks_done()

    def test_progress_pct(self):
        state = ProjectState()
        state.plan = [Task(id=f"t{i}", description=f"Task {i}") for i in range(4)]
        assert state.progress_pct() == 0.0
        state.plan[0].mark_approved()
        state.plan[1].mark_approved()
        assert state.progress_pct() == 50.0

    def test_interaction_mode(self):
        state = ProjectState(interaction_mode=InteractionMode.CONFIRM_WRITES)
        assert state.interaction_mode == InteractionMode.CONFIRM_WRITES

    def test_dry_run_flag(self):
        state = ProjectState(is_dry_run=True)
        assert state.is_dry_run is True


class TestFilesystemTools:
    @pytest.mark.asyncio
    async def test_write_and_read(self, tmp_project):
        write_tool = WriteFileTool(tmp_project)
        read_tool = ReadFileTool(tmp_project)

        result = await write_tool.execute(path="test.txt", content="Hello World")
        assert result.success

        result = await read_tool.execute(path="test.txt")
        assert result.success
        assert "Hello World" in result.output

    @pytest.mark.asyncio
    async def test_list_files(self, tmp_project):
        write_tool = WriteFileTool(tmp_project)
        list_tool = ListFilesTool(tmp_project)

        await write_tool.execute(path="src/main.py", content="print('hi')")
        result = await list_tool.execute(path=".")
        assert result.success
        assert "main.py" in result.output

    @pytest.mark.asyncio
    async def test_path_traversal_blocked(self, tmp_project):
        write_tool = WriteFileTool(tmp_project)
        result = await write_tool.execute(path="../../../etc/passwd", content="hack")
        assert not result.success

    @pytest.mark.asyncio
    async def test_backup_on_overwrite(self, tmp_project):
        write_tool = WriteFileTool(tmp_project)
        await write_tool.execute(path="file.py", content="original", backup=True)
        await write_tool.execute(path="file.py", content="modified", backup=True)
        bak_path = os.path.join(tmp_project, "file.py.bak")
        assert os.path.isfile(bak_path)
        with open(bak_path, "r") as f:
            assert "original" in f.read()


class TestToolRegistry:
    @pytest.mark.asyncio
    async def test_register_and_execute(self, tmp_project):
        registry = ToolRegistry()
        registry.register(WriteFileTool(tmp_project))
        registry.register(ReadFileTool(tmp_project))

        assert registry.has_tool("WriteFile")
        assert not registry.has_tool("NonExistent")

        schemas = registry.get_schemas(["WriteFile"])
        assert len(schemas) == 1
        assert schemas[0]["name"] == "WriteFile"

        result = await registry.execute_tool("WriteFile", {"path": "hello.py", "content": "x=1"})
        assert result.success

        result = await registry.execute_tool("NonExistent", {})
        assert not result.success


class TestTaskModel:
    def test_status_transitions(self):
        t = Task(id="t1", description="Test")
        assert t.status == TaskStatus.PENDING

        t.mark_in_progress("agent-1")
        assert t.status == TaskStatus.IN_PROGRESS
        assert t.assigned_to == "agent-1"

        t.mark_approved()
        assert t.status == TaskStatus.APPROVED

    def test_rejection_adds_feedback(self):
        t = Task(id="t1", description="Test")
        t.mark_rejected("Missing tests")
        assert t.status == TaskStatus.REJECTED
        assert "Missing tests" in t.feedback


class TestSessionCostTracker:
    def test_record_usage(self):
        tracker = SessionCostTracker()
        tracker.record_usage("supervisor", "Supervisor", "gpt-4o", "openai", 1000)
        assert tracker.total_input_tokens + tracker.total_output_tokens > 0
        assert tracker.total_cost_usd > 0
        assert len(tracker.records) == 1

    def test_budget_limit(self):
        tracker = SessionCostTracker(max_budget_usd=0.01)
        tracker.record_usage("supervisor", "Supervisor", "gpt-4o", "openai", 1000000)
        assert tracker.is_over_budget()

    def test_per_agent_summary(self):
        tracker = SessionCostTracker()
        tracker.record_usage("supervisor", "Supervisor", "gpt-4o", "openai", 1000)
        tracker.record_usage("coder", "Coder", "gpt-4o", "openai", 500)
        summary = tracker.per_agent_summary()
        assert "supervisor" in summary
        assert "coder" in summary

    def test_local_model_zero_cost(self):
        tracker = SessionCostTracker()
        tracker.record_usage("coder", "Coder", "llama3", "ollama", 10000)
        assert tracker.total_cost_usd == 0.0


class TestSmartErrors:
    def test_classify_auth_error(self):
        try:
            raise Exception("Invalid API Key provided: invalid_api_key")
        except Exception as e:
            msg, recovery, category = classify_error(e)
            assert "API key" in msg
            assert category in ("openai_auth", "anthropic_auth")

    def test_classify_rate_limit(self):
        try:
            raise Exception("Rate limit reached: 429 Too Many Requests")
        except Exception as e:
            msg, recovery, category = classify_error(e)
            assert "rate limit" in msg.lower() or "Rate" in msg

    def test_classify_unknown_error(self):
        try:
            raise Exception("Something weird happened")
        except Exception as e:
            msg, recovery, category = classify_error(e)
            assert category == "unknown"