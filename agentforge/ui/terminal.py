"""Rich terminal UI for AgentForge with Live dashboard, streaming, and diff preview."""

import difflib
import time
from typing import List, Optional

from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ..config import UIConfig
from ..models import (
    InteractionMode,
    ProjectState,
    ReviewVerdict,
    TaskStatus,
)

console = Console()

STATUS_ICONS = {
    TaskStatus.PENDING: Text("PENDING", style="dim"),
    TaskStatus.IN_PROGRESS: Text("WORKING", style="bold cyan"),
    TaskStatus.REVIEW: Text("REVIEW", style="yellow"),
    TaskStatus.APPROVED: Text("APPROVED", style="bold green"),
    TaskStatus.REJECTED: Text("REJECTED", style="bold red"),
    TaskStatus.BLOCKED: Text("BLOCKED", style="red"),
    TaskStatus.ESCALATED: Text("ESCALATED", style="bold magenta"),
}

VERDICT_STYLES = {
    ReviewVerdict.APPROVED: ("bold green", "+"),
    ReviewVerdict.REJECTED: ("bold red", "x"),
    ReviewVerdict.PARTIAL: ("bold yellow", "~"),
}


class TerminalUI:
    def __init__(self, ui_config: Optional[UIConfig] = None):
        self.start_time = time.time()
        self.ui_config = ui_config or UIConfig()
        self._live: Optional[Live] = None
        self._status_text: str = "Initializing..."
        self._activity_log: List[str] = []
        self._max_log = 12

    def _elapsed(self) -> str:
        elapsed = time.time() - self.start_time
        return f"{int(elapsed // 60)}m {int(elapsed % 60)}s"

    def _progress_bar(self, pct: float, width: int = 25) -> str:
        filled = int(pct / 100 * width)
        return "=" * filled + "-" * (width - filled)

    def _build_dashboard(
        self,
        state: ProjectState,
        current_task_id: str = "",
        current_agent: str = "",
        phase: str = "",
    ) -> Panel:
        pct = state.progress_pct()
        approved = len(state.get_approved_tasks())
        total = len(state.plan)
        cost = state.cost_tracker

        header = Text()
        header.append("AgentForge", style="bold green")
        header.append(f"  |  Phase: {phase or 'Idle'}", style="bold")
        header.append(f"  |  Iter: {state.iteration}/{state.max_iterations}", style="dim")
        header.append(f"  |  {self._elapsed()}", style="dim")

        progress = Text()
        progress.append("  Progress: [")
        progress.append(self._progress_bar(pct), style="cyan")
        progress.append(f"] {pct:.0f}% ({approved}/{total})")
        progress.append(f"\n  Cost: ${cost.total_cost_usd:.4f}", style="yellow")
        if cost.max_budget_usd > 0:
            remaining = max(0, cost.max_budget_usd - cost.total_cost_usd)
            progress.append(f" / ${cost.max_budget_usd:.2f} (${remaining:.2f} left)")
            if cost.is_over_budget():
                progress.append(" [BUDGET EXCEEDED]", style="bold red")

        current = Text()
        if current_task_id and current_agent:
            current.append("\n  Active: ", style="dim")
            current.append(f"Task {current_task_id}", style="bold cyan")
            current.append(f" -> {current_agent}", style="magenta")

        if self._activity_log:
            current.append("\n\n  ", style="dim")
            current.append("Activity:", style="bold dim")
            for entry in self._activity_log[-self._max_log:]:
                current.append(f"\n  {entry}", style="dim")

        body = Group(header, progress, current)
        return Panel(body, title="AgentForge", border_style="green", padding=(1, 2))

    def start_live(self, state: ProjectState, phase: str = "") -> None:
        self._live = Live(
            self._build_dashboard(state, phase=phase),
            console=console,
            refresh_per_second=2,
        )
        self._live.start()

    def update_live(
        self,
        state: ProjectState,
        current_task_id: str = "",
        current_agent: str = "",
        phase: str = "",
    ) -> None:
        if self._live:
            self._live.update(
                self._build_dashboard(state, current_task_id, current_agent, phase)
            )

    def stop_live(self) -> None:
        if self._live:
            self._live.stop()
            self._live = None

    def log_activity(self, message: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        self._activity_log.append(f"[{timestamp}] {message}")
        if len(self._activity_log) > self._max_log * 2:
            self._activity_log = self._activity_log[-self._max_log:]

    def show_header(self, prompt: str, max_iterations: int, quality: float, mode: InteractionMode, dry_run: bool) -> None:
        mode_str = mode.value if isinstance(mode, InteractionMode) else mode
        extras = []
        if dry_run:
            extras.append("[bold red]DRY RUN (plan only)[/]")
        if mode != InteractionMode.AUTO:
            extras.append(f"[yellow]Mode: {mode_str}[/]")

        content = "[bold green]AgentForge[/bold green] - Autonomous Coding System\n\n"
        content += f"Prompt: {prompt[:120]}{'...' if len(prompt) > 120 else ''}\n"
        content += f"Mode: {mode_str}"
        if dry_run:
            content += " (DRY RUN)"
        content += f"\nMax Iterations: {max_iterations}\nQuality Threshold: {quality}"
        if extras:
            content += "\n" + " | ".join(extras)

        console.print(Panel.fit(content, title="Project Started", border_style="green"))

    def show_plan(self, state: ProjectState) -> None:
        table = Table(title="Task Plan", show_lines=True)
        table.add_column("#", style="dim", width=4)
        table.add_column("Task ID", style="cyan", width=8)
        table.add_column("Description", style="white")
        table.add_column("Deps", style="yellow", width=12)

        for i, task in enumerate(state.plan, 1):
            deps = ", ".join(task.dependencies) if task.dependencies else "-"
            table.add_row(str(i), task.id, task.description[:60], deps)

        console.print(table)

    def confirm_plan(self, state: ProjectState) -> bool:
        console.print("\n[yellow]Plan generated. Review the tasks above.[/]")
        resp = console.input("[bold]Proceed with execution? [Y/n]: [/]")
        if resp.strip().lower() in ("n", "no"):
            console.print("[red]Aborted by user.[/]")
            return False
        return True

    def show_task_start(self, iteration: int, task_id: str, description: str, worker: str) -> None:
        self.log_activity(f"Task {task_id} -> {worker}: {description[:50]}")

    def show_stream_token(self, agent_name: str, token: str) -> None:
        if self._live and self._live.is_started:
            pass
        else:
            console.print(token, end="", highlight=False)

    def show_review_result(self, verdict: ReviewVerdict, feedback: str) -> None:
        style, symbol = VERDICT_STYLES.get(verdict, ("bold white", "?"))
        self.log_activity(f"Review: {symbol} {verdict.value}")
        console.print(f"    [{style}]{symbol} {verdict.value}[/]")
        if feedback and verdict != ReviewVerdict.APPROVED:
            console.print(f"    [dim]{feedback[:120]}[/dim]")

    def show_progress(self, state: ProjectState) -> None:
        pct = state.progress_pct()
        approved = len(state.get_approved_tasks())
        total = len(state.plan)
        console.print(f"    [dim]Progress: [{self._progress_bar(pct)}] {pct:.0f}% ({approved}/{total})[/dim]")

    def show_agent_thinking(self, agent_name: str, content: str) -> None:
        if self.ui_config.show_agent_thinking:
            self.log_activity(f"{agent_name} thinking: {content[:80]}")
            console.print(f"    [dim italic]{agent_name}: {content[:150]}[/dim italic]")

    def show_tool_call(self, agent_name: str, tool_name: str, args: dict) -> None:
        if self.ui_config.show_tool_calls:
            args_str = str(args)[:60]
            self.log_activity(f"{agent_name} called {tool_name}")
            console.print(f"    [dim cyan]{agent_name} -> {tool_name}({args_str})[/dim cyan]")

    def show_file_change(self, path: str, action: str, diff: str = "") -> None:
        if self.ui_config.show_file_changes:
            self.log_activity(f"{action} {path}")
            if diff:
                console.print(Panel(diff, title=f"{action}: {path}", border_style="blue", expand=False))
            else:
                console.print(f"    [blue]{action}: {path}[/blue]")

    def show_diff(self, old_content: str, new_content: str, path: str) -> str:
        old_lines = old_content.splitlines(keepends=True)
        new_lines = new_content.splitlines(keepends=True)
        diff = difflib.unified_diff(old_lines, new_lines, fromfile=f"a/{path}", tofile=f"b/{path}")
        diff_text = "".join(diff)
        if diff_text:
            console.print(Panel(diff_text[:3000], title=f"Diff: {path}", border_style="yellow", expand=False))
        return diff_text

    def confirm_file_write(self, path: str, diff_text: str) -> bool:
        console.print(f"\n[yellow]Agent wants to write: {path}[/]")
        if diff_text:
            console.print(Panel(diff_text[:2000], title="Proposed changes", border_style="yellow", expand=False))
        resp = console.input("[bold]Approve this write? [Y/n/e(edit)]: [/]")
        val = resp.strip().lower()
        if val in ("n", "no"):
            return False
        return True

    def confirm_shell_command(self, command: str) -> bool:
        console.print(f"\n[yellow]Agent wants to run: {command}[/]")
        resp = console.input("[bold]Approve this command? [Y/n]: [/]")
        return resp.strip().lower() not in ("n", "no")

    def confirm_action(self, message: str) -> bool:
        resp = console.input(f"[bold yellow]{message} [Y/n]: [/]")
        return resp.strip().lower() not in ("n", "no")

    def show_final_result(self, state: ProjectState, review_verdict: ReviewVerdict) -> None:
        cost = state.cost_tracker
        status = "COMPLETE" if review_verdict == ReviewVerdict.APPROVED else "NEEDS WORK"
        style = "bold green" if status == "COMPLETE" else "bold yellow"
        approved = len(state.get_approved_tasks())

        content = f"[{style}]{status}[/]\n\n"
        content += f"Iterations: {state.iteration}/{state.max_iterations}\n"
        content += f"Tasks Approved: {approved}/{len(state.plan)}\n"
        content += f"Progress: {state.progress_pct():.0f}%\n"
        content += f"Time: {self._elapsed()}\n"
        content += f"Files: {len(state.file_tree)}\n"
        content += "\n[bold]Cost Summary:[/]\n"
        content += f"  Total tokens: {cost.total_input_tokens + cost.total_output_tokens:,}\n"
        content += f"  Total cost: ${cost.total_cost_usd:.4f}\n"

        per_agent = cost.per_agent_summary()
        if per_agent:
            content += "\n  Per-agent:\n"
            for aid, info in per_agent.items():
                content += f"    {info['name']} ({info['model']}): {info['tokens']:,} tokens, {info['calls']} calls, ${info['cost']:.4f}\n"

        if cost.is_over_budget():
            content += "\n[bold red]BUDGET EXCEEDED[/]"

        border = "green" if status == "COMPLETE" else "yellow"
        console.print(Panel.fit(content, title="Project Result", border_style=border))

    def notify_completion(self) -> None:
        console.print("\a", end="")
        try:
            from plyer import notification
            notification.notify(title="AgentForge", message="Project session complete!", timeout=5)
        except Exception:
            pass