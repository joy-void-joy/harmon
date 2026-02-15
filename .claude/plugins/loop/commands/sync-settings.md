---
allowed-tools: Bash, Read, Edit, Write, Glob, Grep, AskUserQuestion
description: Merge local settings overrides and unify permission patterns with hooks
---

# Sync Settings

Merge local settings overrides into tracked settings and ensure permission patterns are managed in the right place.

## Two Jobs

### 1. Merge settings.local.json → settings.json

`.claude/settings.local.json` is gitignored and holds personal overrides (extra plugins, permission tweaks, etc.). This step promotes selected local settings into the tracked `settings.json`.

**Process:**
1. Read `.claude/settings.json` (tracked)
2. Read `.claude/settings.local.json` (gitignored) — if it doesn't exist, skip this step
3. Diff the two: show what local adds or overrides
4. Use AskUserQuestion to confirm which changes to merge
5. Deep-merge approved changes into `settings.json`

**Merge rules:**
- `permissions.allow/deny/ask`: union the arrays (no duplicates)
- `enabledPlugins`: local values override tracked
- Other keys: local values override tracked
- Never remove entries from tracked that aren't in local — only add

### 2. Unify permission patterns with hooks

`settings.json` permissions and hook scripts both control tool permissions. The convention is:

- **settings.json** → simple glob patterns that don't need regex (e.g., `WebSearch`, `Read(./**/*.local*)`)
- **Hook scripts** → regex patterns for Bash, WebFetch, and Edit

If `settings.json` has Bash or WebFetch permission entries, they should be migrated to the corresponding hook script for consistency.

**Process:**
1. Read `settings.json` permissions (allow, deny, ask arrays)
2. Identify entries that target Bash or WebFetch/Fetch (e.g., `Bash(git pull)`, `WebFetch(https://example.com/*)`)
3. If found, show the entries and propose migrating them:
   - `allow` entries → add to ALLOW_PATTERNS in the corresponding hook script
   - `deny` entries → add to DENY_PATTERNS in the corresponding hook script
   - Convert glob patterns to regex (e.g., `*` → `.*`, escape dots)
4. Use AskUserQuestion to confirm the migration
5. Add patterns to hook scripts, remove from `settings.json`

**Skip entries that belong in settings.json:**
- Tool-level allows without patterns (e.g., `WebSearch`)
- Read/Edit permissions (these use different hook logic)
- Plugin configuration, coauthorship, etc.

## Output

After running, report:
- What was merged from local (if anything)
- What patterns were migrated to hooks (if any)
- Current state of `settings.json` permissions

## If Nothing To Do

If there's no `settings.local.json` and no Bash/Fetch patterns in `settings.json`, just report that everything is already in sync.
