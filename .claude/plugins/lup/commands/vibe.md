---
allowed-tools: Read, Grep, Glob, Agent
description: Something feels off
argument-hint: <console log> <what feels off>
---

# Vibe Check

The user is sharing a console log and describing something that feels off. This could be tone, timing, workflow friction, a subtle bug, a broken flow — anything where the experience doesn't feel right.

## Input

**Console log:**

$0

**What feels off:**

$1

## Reading the log

The console log has these entry types:

- `👤 Name: ...` — What the user said (Discord messages)
- `💭 ...` — Agent thinking (private, not visible to user)
- `💬 ...` — Agent text output (also private)
- `🔧 reply [id]` — Reply tool call — this IS what gets sent to the user
- `🔧 sleep/schedule_message/notes/ideas/reflect [id]` — Other tool calls
- `📋 Result [id]` — Tool results

**Only `🔧 reply` messages reach the user.** `💬` text is private.

## Process

### 1. Feel it first

Read the log through the lens of the user's description. Don't jump to mechanics — sit with what they're describing and see if you feel it too.

### 2. Reconstruct the experience

Separate what the user experienced (their messages + reply tool calls) from the agent's inner world (thinking, notes, reflections). The gap between expectation and reality is where the vibe goes wrong.

### 3. Name what you see

Present your reading concisely, pointing at specific moments in the trace. This is the start of a conversation — not a final diagnosis, not a fix proposal. Name the pattern you see, then stop and let the user react.

### 4. Brainstorm

**Do not jump to fixes.** Talk it through with the user first. Share hypotheses, ask what resonates, dig into source code together as questions arise. Build a shared understanding of the root cause before touching anything.

Read source code as the conversation calls for it — don't front-load research. Start from what the trace tells you.

Key source files when needed:
- `settings/parts/` — Prompt parts (personality, engagement, skills)
- `src/harmon/agent/core.py` — Agent orchestration
- `src/harmon/agent/tools/` — Tool implementations
- `src/harmon/environment/` — Environment code

### 5. Converge

Only after agreement on what's wrong, propose specific changes. Wait for the user to greenlight before editing.

## Anti-patterns

- Don't jump to code fixes before the user confirms the diagnosis.
- Don't front-load massive research. Start from the trace, dig into source as needed.
- Don't hedge. If you see it, name it.
