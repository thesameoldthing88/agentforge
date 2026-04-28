# AgentForge

A hierarchical multi-agent autonomous coding system where a **Supervisor AI** plans, delegates, and reviews work performed by **Worker AIs** (Coder, Tester, Researcher), looping until your project meets your standards.

## Features

- **Supervisor-Worker Architecture** — Supervisor breaks your prompt into tasks, delegates to specialized workers, reviews their output, and iterates until quality is met
- **Role-Based Agent Routing** — Test tasks go to the Tester, research tasks to the Researcher, coding tasks to the Coder
- **Multi-LLM Support** — Use OpenAI (GPT-4o), Anthropic (Claude), or local LLMs (Ollama/Llama). Mix providers per agent
- **Human-in-the-Loop** — `--interactive confirm-writes` to approve file changes, `--interactive confirm-all` for all actions
- **Cost Tracking** — Real-time token/cost tracking per agent with `--max-budget` flag to cap spending
- **Git Integration** — Auto `git init`, auto-commit after each approved task, with rollback support
- **Plan-Only Mode** — `--dry-run` generates a plan without executing
- **Rich Live Dashboard** — Animated progress, agent thinking, tool calls, and file diffs in terminal
- **Parallel Execution** — `max_parallel_workers: 3` to run independent tasks concurrently
- **Context Management** — Auto-summarization when approaching context limits
- **Smart Error Recovery** — User-friendly error messages with fix instructions
- **Undo/Rollback** — `agentforge rollback` to revert to any checkpoint

## Quick Start

```bash
# Install
pip install -e .

# Set your API key
set OPENAI_API_KEY=your-key-here

# Or run the setup wizard
agentforge setup

# Run
agentforge run "Build a CLI todo app with SQLite"

# With options
agentforge run "Build a REST API" --interactive confirm-writes --max-budget 5.00
agentforge run "Build a game" --dry-run
agentforge run "Refactor auth" --config configs/multi_model.yaml
```

## CLI Commands

| Command | Description |
|---------|-------------|
| `agentforge run "prompt"` | Start autonomous session |
| `agentforge run --dry-run` | Plan only, don't execute |
| `agentforge run --interactive confirm-writes` | Approve file writes |
| `agentforge run --max-budget 5.00` | Cap spending at $5 |
| `agentforge resume` | Resume interrupted session |
| `agentforge rollback` | Undo to last checkpoint |
| `agentforge rollback --list` | List checkpoints |
| `agentforge status` | Show project status |
| `agentforge agents` | List configured agents |
| `agentforge setup` | Interactive setup wizard |
| `agentforge history` | Conversation log |
| `agentforge config-show` | Display settings |
| `agentforge version` | Show version |

## Configuration

Configs are YAML files in `configs/`:

- `default.yaml` — OpenAI GPT-4o supervisor + workers
- `local_llama.yaml` — All local via Ollama
- `multi_model.yaml` — GPT-4o supervisor, Claude coder, local tester

```yaml
supervisor:
  model: "gpt-4o"
  provider: "openai"
  temperature: 0.3

workers:
  coder:
    model: "claude-3-5-sonnet-20241022"
    provider: "anthropic"
    temperature: 0.2

max_iterations: 50
max_budget_usd: 10.00
auto_git: true
interaction_mode: "auto"  # auto | confirm-writes | confirm-all
```

## Architecture

```
User Prompt
     │
     ▼
┌─────────────┐
│  Supervisor   │ ← Plans, delegates, reviews, decides "done?"
│  (Planner)    │
└──────┬───────┘
       │ dispatches tasks
       ▼
┌──────────┬──────────┬──────────┐
│  Coder   │  Tester   │Researcher│
│ (writes  │ (tests & │(searches │
│  code)   │  QA)     │& reports)│
└──────────┴──────────┴──────────┘
       │
       ▼
┌──────────────┐
│  Tool Layer   │ ← FileSystem, Shell, Git, Linter, Tests, Search
└──────────────┘
       │
       ▼
┌──────────────┐
│  LLM Layer   │ ← OpenAI, Anthropic, Ollama (pluggable)
└──────────────┘
```

The loop: **Plan → Delegate → Execute → Review → Iterate** until the Supervisor approves or max iterations hit.

## Development

```bash
pip install -e ".[dev]"
pytest tests/ -v
ruff check agentforge/
```

## License

MIT