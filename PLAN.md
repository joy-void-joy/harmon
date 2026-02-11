# Harmon - Discord Coaching Bot

## Overview

A Discord DM bot focused on coaching, psychology, and active listening. Users interact through direct messages, with `/profile` to customize the system prompt and `/session` to manage conversation sessions.

Built on the self-improving agent template with the Claude Agent SDK.

## Architecture

```
User (Discord DM)
  │
  ├── /profile → Update system prompt preferences
  ├── /session → Create or switch sessions
  └── (message) → AgentSession (streaming input mode)
        │
        ├── Async generator message queue
        ├── Agent SDK with MCP tools (reply, sleep, schedule_message, ...)
        ├── TraceLogger captures thinking/tools/reflections
        └── on_send callback → Discord DM
```

### Agent SDK Streaming Mode

Each user gets a long-lived `AgentSession` that wraps `ClaudeSDKClient` with an async generator message queue. The agent communicates ONLY through tools — text output and thinking are private, captured by `TraceLogger` for the feedback loop.

### Tools

| Tool | Blocking | Description |
|------|----------|-------------|
| `reply` | No | Send messages to user (supports delayed sends) |
| `schedule_message` | Yes | Send after delay; cancelled on user message |
| `sleep` | Yes | Pause execution; wakes on user message |
| `notes` | No | Private session notes (write/read/list/delete) |
| `ideas` | No | Track threads to explore later (add/list/remove) |
| `reflect` | No | Private reflection logged to trace |
| `read_transcript` | No | Read conversation history (supports slicing) |
| `read_trace` | No | Read full session trace |

### Storage (JSON files)

```
notes/
├── users/{user_id}/profile.json         # User profile + preferences
├── sessions/{user_id}/{session_id}/
│   ├── conversation.json                # Message history
│   └── meta.json                        # Session metadata + feedback
├── traces/{user_id}/{session_id}/       # Reasoning traces for feedback loop
└── scores.csv                           # Unified session tracking
```

### Key Decisions

- **Agent SDK streaming mode** with MCP tools for real-time async conversation
- **Opus 4.6** with extended thinking (128K - 1 tokens)
- **No safety boundaries** for now — will add later
- **Active listening** as default coaching style — user will layer own techniques via prompts
- **JSON files** for storage — one file per session, no concurrency concern

## Implementation Status

### Phase 1: Core Bot
- [x] PLAN.md
- [x] Agent models (Message, Conversation, UserProfile, SessionResult, tool inputs)
- [x] Active listening system prompt (lean, no tool descriptions)
- [x] Discord config (token in settings, Opus 4.6 defaults)
- [x] AgentSession with streaming input mode + all tools
- [x] Discord bot with AgentSession integration
- [x] Conversation storage (JSON per session)
- [x] Conversation persistence via on_persist callback
- [x] Feedback collection customization

### Phase 2: Polish
- [ ] Session auto-naming based on first few messages
- [ ] `/feedback` command for explicit user feedback
- [ ] Self-assessment after every N messages
- [ ] Typing indicator on agent activity
- [ ] Message batching (combine rapid user messages)

### Phase 3: Self-Improvement Loop
- [ ] Run feedback collection on coaching sessions
- [ ] Trace analysis for conversation quality patterns
- [ ] A/B test different system prompts
- [ ] Track user retention / return rate as engagement metric
