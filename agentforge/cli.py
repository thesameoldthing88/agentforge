"""CLI interface for AgentForge."""

import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .config import Config
from .models import InteractionMode
from .orchestrator import Orchestrator
from .state import StateManager
from .errors import format_user_error, format_detailed_error, validate_api_keys
from . import __version__

def _load_dotenv() -> None:
    for env_file in [Path(".env"), Path(".env.local")]:
        if env_file.exists():
            with open(env_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if "=" in line:
                        key, _, value = line.partition("=")
                        key = key.strip()
                        value = value.strip().strip('"').strip("'")
                        if key and key not in os.environ:
                            os.environ[key] = value


app = typer.Typer(
    name="agentforge",
    help="AgentForge - Hierarchical multi-agent autonomous coding system",
    no_args_is_help=True,
)

console = Console()


def _setup_logging(level: str = "INFO", log_file: str = "") -> None:
    log_level = getattr(logging, level.upper(), logging.INFO)
    handlers = [logging.StreamHandler(sys.stderr)]

    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        handlers.append(logging.FileHandler(log_file))

    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        handlers=handlers,
    )


def _load_config(config_path: Optional[str] = None) -> Config:
    if config_path and os.path.exists(config_path):
        return Config.from_yaml(config_path)

    local_config = Path("agentforge.yaml")
    if local_config.exists():
        return Config.from_yaml(str(local_config))

    return Config()


def _resolve_interaction_mode(mode_str: str) -> InteractionMode:
    mapping = {
        "auto": InteractionMode.AUTO,
        "confirm-writes": InteractionMode.CONFIRM_WRITES,
        "confirm-all": InteractionMode.CONFIRM_ALL,
    }
    return mapping.get(mode_str.lower(), InteractionMode.AUTO)


@app.command()
def run(
    prompt: Optional[str] = typer.Argument(None, help="The coding task prompt"),
    config: Optional[str] = typer.Option(None, "--config", "-c", help="Path to config YAML file"),
    file: Optional[str] = typer.Option(None, "--file", "-f", help="Read prompt from file"),
    unsafe: bool = typer.Option(False, "--unsafe", help="Allow all shell commands"),
    safe: bool = typer.Option(False, "--safe", help="Read-only mode: no file writes or shell commands"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose logging"),
    iterations: Optional[int] = typer.Option(None, "--iterations", "-i", help="Max iterations"),
    interactive: str = typer.Option("auto", "--interactive", help="auto | confirm-writes | confirm-all"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan only, don't execute"),
    max_budget: float = typer.Option(0.0, "--max-budget", help="Max USD budget (0=unlimited)"),
):
    """Start an autonomous coding session."""
    _setup_logging("DEBUG" if verbose else "INFO")
    _load_dotenv()

    if file:
        with open(file, "r") as f:
            prompt = f.read().strip()

    if not prompt:
        console.print("[red]Error: Provide a prompt argument or use --file[/red]")
        raise typer.Exit(1)

    cfg = _load_config(config)
    if iterations:
        cfg.max_iterations = iterations

    interaction_mode = _resolve_interaction_mode(interactive)
    if dry_run:
        interaction_mode = InteractionMode.AUTO

    issues = validate_api_keys(cfg.model_dump())
    if issues and not dry_run:
        for issue in issues:
            console.print(f"[red bold]BLOCKED: {issue}[/red bold]")
        console.print("\n[yellow]Run [bold]agentforge setup[/bold] to configure your API keys, or use [bold]--config configs/local_llama.yaml[/bold] for local LLMs.[/yellow]")
        raise typer.Exit(1)

    orchestrator = Orchestrator(
        cfg,
        unsafe_mode=unsafe,
        safe_mode=safe,
        interaction_mode=interaction_mode,
        dry_run=dry_run,
        max_budget=max_budget if max_budget > 0 else cfg.max_budget_usd,
    )

    try:
        asyncio.run(orchestrator.run(prompt))
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted. State saved. Use 'agentforge resume' to continue.[/yellow]")
        raise typer.Exit(0)
    except Exception as e:
        if verbose:
            console.print(format_detailed_error(e))
            console.print_exception()
        else:
            console.print(format_user_error(e))
        raise typer.Exit(1)


@app.command()
def resume(
    config: Optional[str] = typer.Option(None, "--config", "-c", help="Path to config YAML file"),
    unsafe: bool = typer.Option(False, "--unsafe", help="Allow unrestricted shell commands"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose logging"),
    interactive: str = typer.Option("auto", "--interactive", help="auto | confirm-writes | confirm-all"),
):
    """Resume a previous interrupted session."""
    _setup_logging("DEBUG" if verbose else "INFO")
    _load_dotenv()

    cfg = _load_config(config)
    state_manager = StateManager(cfg.project.root)
    state = state_manager.load()

    if not state:
        console.print("[red]No previous session found in this directory.[/red]")
        raise typer.Exit(1)

    console.print(Panel.fit(
        f"[bold green]Resuming Session[/bold green]\n\n"
        f"Prompt: {state.user_prompt[:100]}\n"
        f"Iterations: {state.iteration}/{state.max_iterations}\n"
        f"Progress: {state.progress_pct():.0f}%",
    ))

    interaction_mode = _resolve_interaction_mode(interactive)

    orchestrator = Orchestrator(cfg, unsafe_mode=unsafe, interaction_mode=interaction_mode)
    orchestrator.state = state

    try:
        asyncio.run(orchestrator.run(state.user_prompt))
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted again. State saved.[/yellow]")
        raise typer.Exit(0)
    except Exception as e:
        console.print(format_user_error(e))
        raise typer.Exit(1)


@app.command()
def rollback(
    task_id: Optional[str] = typer.Argument(None, help="Task ID to rollback to (omit for latest)"),
    list_checkpoints: bool = typer.Option(False, "--list", "-l", help="List available checkpoints"),
    config: Optional[str] = typer.Option(None, "--config", "-c", help="Path to config YAML file"),
):
    """Rollback to a previous checkpoint."""
    cfg = _load_config(config)
    state_manager = StateManager(cfg.project.root)

    if list_checkpoints:
        cp_dir = state_manager.checkpoints_dir
        if not cp_dir.exists():
            console.print("[yellow]No checkpoints found.[/yellow]")
            return
        checkpoints = sorted(cp_dir.glob("task_*.json"))
        if not checkpoints:
            console.print("[yellow]No checkpoints found.[/yellow]")
            return

        table = Table(title="Available Checkpoints")
        table.add_column("File", style="cyan")
        table.add_column("Task ID", style="green")
        table.add_column("Timestamp", style="yellow")

        for cp in checkpoints:
            name = cp.stem
            parts = name.split("_")
            tid = parts[1] if len(parts) > 1 else "?"
            timestamp = "_".join(parts[2:]) if len(parts) > 2 else "?"
            table.add_row(cp.name, tid, timestamp)

        console.print(table)
        return

    state = state_manager.load()
    if not state:
        console.print("[red]No current session to rollback.[/red]")
        raise typer.Exit(1)

    if task_id:
        cp_dir = state_manager.checkpoints_dir
        candidates = sorted(cp_dir.glob(f"task_{task_id}_*.json")) if cp_dir.exists() else []
        if not candidates:
            console.print(f"[red]No checkpoint found for task {task_id}[/red]")
            raise typer.Exit(1)
        cp_path = candidates[-1]
        with open(cp_path, "r", encoding="utf-8") as f:
            cp_data = f.read()
        from .models import ProjectState
        cp_state = ProjectState.from_json(cp_data)
    else:
        cp_state = state_manager.get_latest_checkpoint()
        if not cp_state:
            console.print("[red]No checkpoints available.[/red]")
            raise typer.Exit(1)

    state_manager.save(cp_state)

    file_tree = cp_state.file_tree
    if file_tree:
        for rel_path, content in file_tree.items():
            full_path = os.path.join(cfg.project.root, rel_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
        console.print(f"[green]Restored {len(file_tree)} files from checkpoint.[/green]")
    else:
        try:
            import subprocess
            result = subprocess.run(
                ["git", "log", "--oneline", "-5"],
                cwd=cfg.project.root, capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0 and result.stdout.strip():
                commit_hash = result.stdout.strip().split("\n")[0].split()[0]
                subprocess.run(
                    ["git", "checkout", commit_hash, "--", "."],
                    cwd=cfg.project.root, capture_output=True, timeout=10,
                )
                console.print(f"[green]Restored files from git commit {commit_hash}.[/green]")
            else:
                console.print("[yellow]No file snapshots or git history available for rollback.[/yellow]")
        except Exception:
            console.print("[yellow]Git not available for file rollback.[/yellow]")

    target_id = task_id or "latest"
    console.print(f"[green]Rolled back to checkpoint {target_id}.[/green]")


@app.command()
def status(
    config: Optional[str] = typer.Option(None, "--config", "-c", help="Path to config YAML file"),
):
    """Show current project status."""
    cfg = _load_config(config)
    state_manager = StateManager(cfg.project.root)
    state = state_manager.load()

    if not state:
        console.print("[yellow]No AgentForge project found in this directory.[/yellow]")
        raise typer.Exit(0)

    table = Table(title="Project Status")
    table.add_column("Task", style="cyan")
    table.add_column("Status", style="green")
    table.add_column("Dependencies", style="yellow")
    table.add_column("Feedback", style="red", max_width=40)

    for task in state.plan:
        status_str = task.status.value
        deps = ", ".join(task.dependencies) if task.dependencies else "-"
        feedback = task.feedback[-1][:40] if task.feedback else "-"
        table.add_row(
            f"[{task.id}] {task.description[:50]}",
            status_str,
            deps,
            feedback,
        )

    console.print(table)
    cost = state.cost_tracker
    console.print(
        f"\nProgress: {state.progress_pct():.0f}% | "
        f"Iterations: {state.iteration}/{state.max_iterations} | "
        f"Cost: ${cost.total_cost_usd:.4f} | "
        f"Tokens: {cost.total_input_tokens + cost.total_output_tokens:,}"
    )


@app.command()
def agents(
    config: Optional[str] = typer.Option(None, "--config", "-c", help="Path to config YAML file"),
):
    """List configured agents."""
    cfg = _load_config(config)

    table = Table(title="Configured Agents")
    table.add_column("ID", style="cyan")
    table.add_column("Name", style="green")
    table.add_column("Role", style="yellow")
    table.add_column("Model", style="magenta")
    table.add_column("Provider", style="blue")
    table.add_column("Context", style="dim")

    table.add_row(
        cfg.supervisor.agent_id,
        cfg.supervisor.name,
        cfg.supervisor.role.value,
        cfg.supervisor.model,
        cfg.supervisor.provider,
        f"{cfg.supervisor.context_window // 1000}k",
    )

    for wid, w in cfg.workers.items():
        table.add_row(w.agent_id, w.name, w.role.value, w.model, w.provider, f"{w.context_window // 1000}k")

    console.print(table)


@app.command()
def init(
    name: str = typer.Option("my-project", "--name", "-n", help="Project name"),
    language: str = typer.Option("python", "--language", "-l", help="Programming language"),
    skip_setup: bool = typer.Option(False, "--skip-setup", help="Skip the setup wizard"),
):
    """Initialize a new AgentForge project."""
    project_dir = Path(name)
    project_dir.mkdir(exist_ok=True)

    state_dir = project_dir / ".agentforge"
    state_dir.mkdir(exist_ok=True)

    env_file = project_dir / ".env.example"
    env_file.write_text(
        "# AgentForge Environment Variables\n"
        "OPENAI_API_KEY=your-openai-key-here\n"
        "ANTHROPIC_API_KEY=your-anthropic-key-here\n"
        "OLLAMA_BASE_URL=http://localhost:11434\n"
    )

    default_config_src = Path(__file__).parent.parent / "configs" / "default.yaml"
    config_dest = project_dir / "agentforge.yaml"
    if default_config_src.exists() and not config_dest.exists():
        import shutil
        shutil.copy2(str(default_config_src), str(config_dest))

    gitignore = project_dir / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(
            "__pycache__/\n*.py[cod]\n*.egg-info/\ndist/\nbuild/\n"
            ".pytest_cache/\n.ruff_cache/\n.agentforge/\n*.bak\n"
            ".env\n.venv/\nvenv/\nnode_modules/\n"
        )

    try:
        import subprocess
        subprocess.run(["git", "init"], cwd=str(project_dir), capture_output=True, timeout=10)
    except Exception:
        pass

    console.print(f"[green]Project '{name}' initialized![/green]")
    console.print(f"  Directory: {project_dir.resolve()}")
    console.print(f"  Language: {language}")
    console.print(f"  Config: {config_dest.name}")

    if not skip_setup:
        console.print("\n[bold]Running setup wizard...[/bold]")
        setup(config_path=str(config_dest))
    else:
        console.print("\nNext steps:")
        console.print(f"  cd {name}")
        console.print('  agentforge run "Build a web server"')


@app.command()
def setup(
    config_path: Optional[str] = typer.Option("agentforge.yaml", "--config", "-c", help="Config file to create"),
):
    """Interactive setup wizard for first-time configuration."""
    console.print(Panel.fit(
        "[bold green]AgentForge Setup Wizard[/bold green]\n\n"
        "This will guide you through configuring your AI providers.",
        title="Welcome",
    ))

    provider = console.input("\n[bold]1. Which LLM provider do you want to use?[/] [openai/anthropic/ollama] (default: openai): ")
    provider = provider.strip().lower() or "openai"

    if provider == "openai":
        api_key = console.input("[bold]2. Enter your OpenAI API key:[/] ").strip()
        model = console.input("[bold]3. Which model?[/] (default: gpt-4o): ").strip() or "gpt-4o"
    elif provider == "anthropic":
        api_key = console.input("[bold]2. Enter your Anthropic API key:[/] ").strip()
        model = console.input("[bold]3. Which model?[/] (default: claude-3-5-sonnet-20241022): ").strip() or "claude-3-5-sonnet-20241022"
    else:
        api_key = ""
        base_url = console.input("[bold]2. Ollama base URL?[/] (default: http://localhost:11434): ").strip() or "http://localhost:11434"
        model = console.input("[bold]3. Which model?[/] (default: llama3): ").strip() or "llama3"

    language = console.input("[bold]4. Project language?[/] (default: python): ").strip() or "python"

    config_data = {
        "project": {"name": "My Project", "root": ".", "language": language},
        "supervisor": {
            "agent_id": "supervisor", "name": "Supervisor", "role": "supervisor",
            "model": model, "provider": provider, "temperature": 0.3, "max_tokens": 4096,
            "tools": ["ReadFile", "ListFiles", "ShellExec", "GitDiff", "RunTests", "Linter", "CodeSearch"],
        },
        "workers": {
            "coder": {
                "agent_id": "coder", "name": "Coder", "role": "coder",
                "model": model, "provider": provider, "temperature": 0.2, "max_tokens": 4096,
                "tools": ["ReadFile", "WriteFile", "ShellExec", "Linter", "CodeSearch"],
            },
            "tester": {
                "agent_id": "tester", "name": "Tester", "role": "tester",
                "model": f"{model}-mini" if provider == "openai" else model,
                "provider": provider, "temperature": 0.1, "max_tokens": 2048,
                "tools": ["ReadFile", "WriteFile", "ShellExec", "RunTests"],
            },
        },
        "max_iterations": 50,
        "max_task_retries": 3,
        "quality_threshold": 0.8,
        "auto_git": True,
    }

    if provider in ("openai", "anthropic"):
        env_var = f"{'OPENAI' if provider == 'openai' else 'ANTHROPIC'}_API_KEY"
        if api_key:
            os.environ[env_var] = api_key
        config_data["providers"] = {provider: {"api_key": api_key or f"${{{env_var}}}"}}

    if provider == "ollama":
        config_data["providers"] = {"ollama": {"base_url": base_url if "base_url" in locals() else "http://localhost:11434"}}

    import yaml
    with open(config_path, "w") as f:
        yaml.dump(config_data, f, default_flow_style=False, sort_keys=False)

    console.print(f"\n[green]Config saved to {config_path}[/green]")

    console.print("\n[bold]Validating API connection...[/]")
    try:
        if provider == "openai" and api_key:
            import openai
            client = openai.Client(api_key=api_key)
            client.models.list()
            console.print("[green]OpenAI connection successful![/green]")
        elif provider == "anthropic" and api_key:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            client.messages.create(model=model, max_tokens=10, messages=[{"role": "user", "content": "Hi"}])
            console.print("[green]Anthropic connection successful![/green]")
        elif provider == "ollama":
            import httpx
            base = config_data["providers"]["ollama"]["base_url"]
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(f"{base}/api/tags")
                if resp.status_code == 200:
                    console.print("[green]Ollama connection successful![/green]")
    except Exception as e:
        console.print(f"[yellow]Connection test failed: {e}[/yellow]")
        console.print("[yellow]You can still use AgentForge - the key will be validated on first call.[/yellow]")

    console.print("\n[bold]Setup complete![/] Run:")
    console.print('  agentforge run "Build a todo app"')


@app.command()
def version():
    """Show AgentForge version."""
    console.print(f"[bold green]AgentForge[/bold green] v{__version__}")


@app.command()
def history(
    config: Optional[str] = typer.Option(None, "--config", "-c", help="Path to config YAML file"),
    limit: int = typer.Option(20, "--limit", "-n", help="Max messages to show"),
):
    """Show conversation log from the current or last session."""
    cfg = _load_config(config)
    state_manager = StateManager(cfg.project.root)
    state = state_manager.load()

    if not state or not state.conversation_log:
        console.print("[yellow]No conversation history found.[/yellow]")
        return

    table = Table(title="Conversation History")
    table.add_column("#", style="dim", width=5)
    table.add_column("Sender", style="cyan", width=15)
    table.add_column("Role", style="green", width=10)
    table.add_column("Content", style="white", max_width=80)

    for i, msg in enumerate(state.conversation_log[-limit:], 1):
        table.add_row(
            str(i),
            msg.sender[:15],
            msg.role,
            msg.content[:80].replace("\n", " "),
        )

    console.print(table)
    console.print(f"\nShowing last {min(limit, len(state.conversation_log))} of {len(state.conversation_log)} messages")


@app.command()
def config_show(
    config: Optional[str] = typer.Option(None, "--config", "-c", help="Path to config YAML file"),
):
    """Display current effective configuration."""
    cfg = _load_config(config)

    table = Table(title="Current Configuration")
    table.add_column("Setting", style="cyan")
    table.add_column("Value", style="green")

    settings = [
        ("Project Name", cfg.project.name),
        ("Project Root", cfg.project.root),
        ("Language", cfg.project.language),
        ("Supervisor Model", f"{cfg.supervisor.model} ({cfg.supervisor.provider})"),
        ("Max Iterations", str(cfg.max_iterations)),
        ("Max Task Retries", str(cfg.max_task_retries)),
        ("Quality Threshold", str(cfg.quality_threshold)),
        ("Interaction Mode", cfg.interaction_mode.value),
        ("Max Budget", f"${cfg.max_budget_usd:.2f}" if cfg.max_budget_usd > 0 else "Unlimited"),
        ("Max Parallel Workers", str(cfg.max_parallel_workers)),
        ("Auto Git", str(cfg.auto_git)),
        ("Streaming", str(cfg.ui.streaming)),
        ("Show Agent Thinking", str(cfg.ui.show_agent_thinking)),
        ("Show Tool Calls", str(cfg.ui.show_tool_calls)),
        ("Show File Changes", str(cfg.ui.show_file_changes)),
    ]

    for setting, value in settings:
        table.add_row(setting, value)

    console.print(table)

    console.print("\n[bold]Workers:[/]")
    for wid, w in cfg.workers.items():
        console.print(f"  {w.name}: {w.model} ({w.provider}) - tools: {', '.join(w.tools)}")


if __name__ == "__main__":
    app()