"""Configuration loading and management."""

import os
from typing import Any, Dict, List, Optional

import yaml
from pydantic import BaseModel, Field

from .models import AgentRole, InteractionMode


class ProviderConfig(BaseModel):
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    default_model: Optional[str] = None


class AgentConfig(BaseModel):
    agent_id: str = ""
    name: str = ""
    role: AgentRole = AgentRole.CODER
    model: str = "gpt-4o"
    provider: str = "openai"
    temperature: float = 0.3
    max_tokens: int = 4096
    system_prompt: str = ""
    tools: List[str] = Field(default_factory=list)
    max_retries: int = 3
    context_window: int = 128000


class SandboxConfig(BaseModel):
    type: str = "local"
    image: str = "agentforge-sandbox:latest"
    memory_limit: str = "2g"
    cpu_limit: float = 1.0
    network: str = "restricted"


class UIConfig(BaseModel):
    type: str = "terminal"
    show_agent_thinking: bool = True
    show_tool_calls: bool = True
    show_file_changes: bool = True
    streaming: bool = True


class ProjectConfig(BaseModel):
    name: str = "AgentForge Project"
    root: str = "."
    language: str = "python"


class Config(BaseModel):
    project: ProjectConfig = Field(default_factory=ProjectConfig)
    supervisor: AgentConfig = Field(default_factory=lambda: AgentConfig(
        agent_id="supervisor",
        name="Supervisor",
        role=AgentRole.SUPERVISOR,
        model="gpt-4o",
        provider="openai",
        temperature=0.3,
        max_tokens=4096,
        context_window=128000,
        tools=["ReadFile", "ListFiles", "ShellExec", "GitDiff", "RunTests", "Linter", "CodeSearch"],
    ))
    workers: Dict[str, AgentConfig] = Field(default_factory=lambda: {
        "coder": AgentConfig(
            agent_id="coder",
            name="Coder",
            role=AgentRole.CODER,
            model="gpt-4o",
            provider="openai",
            temperature=0.2,
            max_tokens=4096,
            context_window=128000,
            tools=["ReadFile", "WriteFile", "ShellExec", "Linter", "CodeSearch"],
        ),
        "tester": AgentConfig(
            agent_id="tester",
            name="Tester",
            role=AgentRole.TESTER,
            model="gpt-4o-mini",
            provider="openai",
            temperature=0.1,
            max_tokens=2048,
            context_window=128000,
            tools=["ReadFile", "WriteFile", "ShellExec", "RunTests"],
        ),
        "researcher": AgentConfig(
            agent_id="researcher",
            name="Researcher",
            role=AgentRole.RESEARCHER,
            model="gpt-4o-mini",
            provider="openai",
            temperature=0.5,
            max_tokens=2048,
            context_window=128000,
            tools=["CodeSearch", "WebSearch", "ReadFile"],
        ),
    })
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    max_iterations: int = 50
    max_task_retries: int = 3
    quality_threshold: float = 0.8
    logging_level: str = "INFO"
    logging_file: str = ".agentforge/agentforge.log"
    providers: Dict[str, ProviderConfig] = Field(default_factory=dict)
    interaction_mode: InteractionMode = InteractionMode.AUTO
    max_budget_usd: float = 0.0
    max_parallel_workers: int = 1
    auto_git: bool = True

    @classmethod
    def from_yaml(cls, path: str) -> "Config":
        with open(path, "r") as f:
            data = yaml.safe_load(f) or {}
        data = cls._resolve_env_vars(data)
        return cls.model_validate(data)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Config":
        data = cls._resolve_env_vars(data)
        return cls.model_validate(data)

    @staticmethod
    def _resolve_env_vars(data: Any) -> Any:
        if isinstance(data, str):
            if data.startswith("${") and data.endswith("}"):
                env_var = data[2:-1]
                default_sep = env_var.find(":")
                if default_sep != -1:
                    var_name = env_var[:default_sep]
                    default_val = env_var[default_sep + 1:]
                    return os.environ.get(var_name, default_val)
                return os.environ.get(env_var, data)
            return data
        elif isinstance(data, dict):
            return {k: Config._resolve_env_vars(v) for k, v in data.items()}
        elif isinstance(data, list):
            return [Config._resolve_env_vars(item) for item in data]
        return data