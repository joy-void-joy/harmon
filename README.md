# Harmon

A persistent conversational agent that lives in Discord. Built with the [Claude Agent SDK](https://docs.claude.com/en/agent-sdk) and a self-improving feedback loop.

Harmon maintains long-running conversations through DMs — it sleeps between messages, wakes on events, and builds context over time. The system prompt is assembled from modular parts and per-user profiles, so personality and capabilities can be customized without touching code.

## Architecture

```
src/harmon/
├── agent/              # Core agent (improved via feedback loop)
│   ├── core.py         # Session manager — streaming input, sleep/wake lifecycle
│   ├── prompts.py      # Modular prompt assembly from parts and profiles
│   ├── config.py       # Settings via pydantic-settings
│   ├── models.py       # Conversation, message, and session models
│   ├── subagents.py    # Specialized subagents
│   ├── tool_policy.py  # Conditional tool availability
│   └── tools/          # MCP tools the agent can call
├── lib/                # Reusable abstractions
│   ├── realtime.py     # Scheduler (sleep/wake, debounce, reminders)
│   ├── hooks.py        # Hook utilities and composition
│   ├── trace.py        # Trace logging and console display
│   ├── scoring.py      # CSV result tracking
│   └── ...
├── environment/
│   └── discord/        # Discord bot environment
│       ├── bot.py      # Bot setup and extension loading
│       ├── storage.py  # Session and profile persistence
│       └── cogs/       # Message routing, profiles, sessions, parts
└── devtools/           # Development CLI (lup-devtools)
```

### Prompt System

System prompts are assembled from **parts** (markdown files) organized into **profiles** (JSON lists of which parts to load). Parts live in `settings/parts/` (shared) and `notes/users/{user_id}/parts/` (per-user overrides). Users can switch profiles and customize their agent's personality through Discord commands.

### Persistent Agent Pattern

Harmon doesn't follow request-response. It sleeps when idle, wakes on user messages, debounces rapid input, and schedules follow-ups. The agent controls its own attention — it decides when to respond, when to wait, and when to circle back.

## Setup

```bash
# Install dependencies
uv sync

# Configure (copy and fill in your token)
cp .env .env.local
# Edit .env.local: set DISCORD_BOT_TOKEN

# Run the bot
uv run harmon
```

### Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DISCORD_BOT_TOKEN` | Yes | — | Discord bot token |
| `AGENT_MODEL` | No | `claude-opus-4-6` | Claude model to use |
| `AGENT_MAX_THINKING_TOKENS` | No | `127999` | Max thinking tokens |
| `AGENT_MAX_BUDGET_USD` | No | unlimited | Budget cap per session |
| `AGENT_NOTES_PATH` | No | `./notes` | Path for notes and sessions |
| `AGENT_LOGS_PATH` | No | `./logs` | Path for trace logs |

## Development

```bash
# Format and lint
uv run ruff format .
uv run ruff check .
uv run pyright

# Run tests
uv run pytest

# Development CLI
uv run lup-devtools --help
```

### Feedback Loop

Every session produces traces, metrics, and scores. The feedback loop reviews these to improve the agent over time.

```bash
# Collect feedback from sessions
uv run lup-devtools feedback collect --all-time

# Inspect traces
uv run lup-devtools trace list
uv run lup-devtools trace show <session_id>

# Aggregate metrics
uv run lup-devtools metrics summary
```

## Requirements

- Python 3.13+
- [uv](https://docs.astral.sh/uv/)
- A Discord bot token

## License

MIT
