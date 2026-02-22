---
allowed-tools: Read, Grep, Glob, AskUserQuestion
description: Something feels off
argument-hint: <console log> <what feels off>
---

# Vibe Check

The user is sharing a console log and describing something that feels off. This could be tone, timing, workflow friction, a subtle bug, a broken flow — anything where the experience doesn't feel right. Pay special attention to the agent's tone and voice — how it sounds to the user matters as much as what it does.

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

Read the log through the lens of the user's description. Don't jump to mechanics — sit with what they're describing and see if you feel it too. This might be a tone issue, a workflow that feels clunky, a bug that only shows under certain conditions, or a flow that breaks expectations.

### 2. Ask if needed

If the description is vague or you're not sure what specifically feels off, use `AskUserQuestion` to explore. Good questions:

- "Is it more about what the agent says, or when/how it does things?"
- "Does it feel like a bug, a workflow issue, or more of a tone thing?"
- "Is there a specific moment where it went wrong, or is it the whole flow?"

Don't ask more than you need. One good question is better than three.

### 3. Reconstruct the experience

Separate what the user experienced (their messages + reply tool calls) from the agent's inner world (thinking, notes, reflections). For workflow issues, trace the steps: what did the user do, what happened, what should have happened? The gap between expectation and reality is where the vibe goes wrong.

### 4. Read the source

Read the source code driving the behavior. Start with the most relevant files:
- `src/harmon/agent/prompts.py` — System prompt (tone, personality)
- `src/harmon/agent/core.py` — Agent orchestration (flow, logic)
- `src/harmon/agent/tools/` — Tool implementations (bugs, edge cases)
- `src/harmon/environment/` — Environment code (workflow, user-facing behavior)

Follow the thread — if the issue is in a tool, read the tool. If it's in how a cog handles events, read the cog.

### 5. Propose changes

Show what to change — prompt wording, tool behavior, timing defaults — with before/after edits. Use `AskUserQuestion` to check direction before making big changes.

## Anti-patterns

- Don't lecture about what "good listening" looks like. The user knows; that's why they noticed something is off.
- Don't list ten possible causes. Find the one that matches the feeling.
- Don't hedge. If you see it, name it.
