"""Core data models for AgentForge."""

import uuid
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    APPROVED = "approved"
    REJECTED = "rejected"
    BLOCKED = "blocked"
    ESCALATED = "escalated"


class AgentRole(str, Enum):
    SUPERVISOR = "supervisor"
    CODER = "coder"
    TESTER = "tester"
    RESEARCHER = "researcher"


class ReviewVerdict(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PARTIAL = "PARTIAL"


class InteractionMode(str, Enum):
    AUTO = "auto"
    CONFIRM_WRITES = "confirm-writes"
    CONFIRM_ALL = "confirm-all"


class TestResult(BaseModel):
    test_name: str
    passed: bool
    output: str = ""
    coverage_pct: Optional[float] = None


class Artifact(BaseModel):
    task_id: str
    files: Dict[str, str] = Field(default_factory=dict)
    tests: List[TestResult] = Field(default_factory=list)
    summary: str = ""
    confidence: float = 0.5


class ReviewResult(BaseModel):
    verdict: ReviewVerdict
    feedback: str = ""
    score: float = 0.0
    issues: List[str] = Field(default_factory=list)


class Task(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    description: str = ""
    parent_task_id: Optional[str] = None
    status: TaskStatus = TaskStatus.PENDING
    assigned_to: Optional[str] = None
    priority: int = 3
    dependencies: List[str] = Field(default_factory=list)
    feedback: List[str] = Field(default_factory=list)
    output: Optional[Artifact] = None
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())

    def mark_review(self) -> None:
        self.status = TaskStatus.REVIEW
        self.updated_at = datetime.now().isoformat()

    def mark_approved(self) -> None:
        self.status = TaskStatus.APPROVED
        self.updated_at = datetime.now().isoformat()

    def mark_rejected(self, reason: str) -> None:
        self.status = TaskStatus.REJECTED
        self.feedback.append(reason)
        self.updated_at = datetime.now().isoformat()

    def mark_in_progress(self, agent_id: str) -> None:
        self.status = TaskStatus.IN_PROGRESS
        self.assigned_to = agent_id
        self.updated_at = datetime.now().isoformat()


class Message(BaseModel):
    sender: str
    recipient: str
    role: str = "user"
    content: str = ""
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())
    metadata: Dict = Field(default_factory=dict)


MODEL_PRICING = {
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4-turbo": {"input": 10.00, "output": 30.00},
    "gpt-3.5-turbo": {"input": 0.50, "output": 1.50},
    "claude-3-5-sonnet-20241022": {"input": 3.00, "output": 15.00},
    "claude-3-haiku-20240307": {"input": 0.25, "output": 1.25},
    "claude-3-opus-20240229": {"input": 15.00, "output": 75.00},
    "llama3": {"input": 0.0, "output": 0.0},
    "llama3.1": {"input": 0.0, "output": 0.0},
    "codellama": {"input": 0.0, "output": 0.0},
    "mistral": {"input": 0.0, "output": 0.0},
}

DEFAULT_PRICING = {"input": 1.00, "output": 4.00}


class TokenUsageRecord(BaseModel):
    agent_id: str = ""
    agent_name: str = ""
    model: str = ""
    provider: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class SessionCostTracker(BaseModel):
    records: List[TokenUsageRecord] = Field(default_factory=list)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    max_budget_usd: float = 0.0

    def record_usage(self, agent_id: str, agent_name: str, model: str, provider: str, tokens_used: int) -> None:
        pricing = MODEL_PRICING.get(model, DEFAULT_PRICING)
        estimated_input = int(tokens_used * 0.7)
        estimated_output = int(tokens_used * 0.3)
        cost = (estimated_input / 1_000_000 * pricing["input"]) + (estimated_output / 1_000_000 * pricing["output"])

        rec = TokenUsageRecord(
            agent_id=agent_id,
            agent_name=agent_name,
            model=model,
            provider=provider,
            input_tokens=estimated_input,
            output_tokens=estimated_output,
            cost_usd=cost,
        )
        self.records.append(rec)
        self.total_input_tokens += estimated_input
        self.total_output_tokens += estimated_output
        self.total_cost_usd += cost

    def is_over_budget(self) -> bool:
        if self.max_budget_usd <= 0:
            return False
        return self.total_cost_usd >= self.max_budget_usd

    def per_agent_summary(self) -> Dict[str, Dict]:
        summary: Dict[str, Dict] = {}
        for rec in self.records:
            if rec.agent_id not in summary:
                summary[rec.agent_id] = {
                    "name": rec.agent_name,
                    "model": rec.model,
                    "tokens": 0,
                    "cost": 0.0,
                    "calls": 0,
                }
            summary[rec.agent_id]["tokens"] += rec.input_tokens + rec.output_tokens
            summary[rec.agent_id]["cost"] += rec.cost_usd
            summary[rec.agent_id]["calls"] += 1
        return summary


class ProjectState(BaseModel):
    user_prompt: str = ""
    plan: List[Task] = Field(default_factory=list)
    completed_tasks: Dict[str, Artifact] = Field(default_factory=dict)
    file_tree: Dict[str, str] = Field(default_factory=dict)
    git_history: List[str] = Field(default_factory=list)
    iteration: int = 0
    max_iterations: int = 50
    quality_threshold: float = 0.8
    conversation_log: List[Message] = Field(default_factory=list)
    project_root: str = "."
    project_name: str = "agentforge_project"
    cost_tracker: SessionCostTracker = Field(default_factory=SessionCostTracker)
    interaction_mode: InteractionMode = InteractionMode.AUTO
    is_dry_run: bool = False

    def get_task_by_id(self, task_id: str) -> Optional[Task]:
        for t in self.plan:
            if t.id == task_id:
                return t
        return None

    def get_pending_tasks(self) -> List[Task]:
        return [t for t in self.plan if t.status == TaskStatus.PENDING]

    def get_approved_tasks(self) -> List[Task]:
        return [t for t in self.plan if t.status == TaskStatus.APPROVED]

    def get_ready_tasks(self) -> List[Task]:
        ready = []
        for task in self.plan:
            if task.status != TaskStatus.PENDING:
                continue
            deps_met = all(
                self.get_task_by_id(dep_id) is not None
                and self.get_task_by_id(dep_id).status == TaskStatus.APPROVED
                for dep_id in task.dependencies
            )
            if deps_met:
                ready.append(task)
        return ready

    def all_tasks_done(self) -> bool:
        return all(
            t.status in (TaskStatus.APPROVED, TaskStatus.ESCALATED)
            for t in self.plan
        )

    def progress_pct(self) -> float:
        if not self.plan:
            return 0.0
        approved = len(self.get_approved_tasks())
        return approved / len(self.plan) * 100

    def to_json(self) -> str:
        return self.model_dump_json(indent=2)

    @classmethod
    def from_json(cls, data: str) -> "ProjectState":
        return cls.model_validate_json(data)


class ToolCall(BaseModel):
    tool_name: str
    arguments: Dict = Field(default_factory=dict)


class ToolResult(BaseModel):
    tool_name: str
    success: bool
    output: str = ""
    error: str = ""


class LLMResponse(BaseModel):
    content: str = ""
    tool_calls: List[ToolCall] = Field(default_factory=list)
    finish_reason: str = "stop"
    tokens_used: int = 0


class UserDecision(BaseModel):
    approved: bool = True
    feedback: str = ""