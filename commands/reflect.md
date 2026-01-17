---
name: reflect
description: Manually analyze recent sessions and propose improvements
---

Run the reflection analysis on recent sessions to identify patterns and propose improvements.

## What This Does

Analyzes your Claude Code session transcripts to identify:
- **Process improvements**: Agentic behavior patterns (skills, commands, agent scripts)
- **Automation opportunities**: Non-agentic user tooling (scripts, git hooks)
- **Knowledge capture**: Documentation for READMEs

## Instructions

1. Run reflection analysis on unreflected sessions:
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/reflection.py" reflect --all
   ```

2. List pending improvements:
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/reflection.py" list --status pending
   ```

3. Start the web UI to review and apply improvements:
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/reflection.py" serve &
   ```

4. Open http://localhost:9823 in your browser to review improvements.

## Quick Actions

- **Apply an improvement**: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/reflection.py" apply <id>`
- **Reject an improvement**: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/reflection.py" reject <id> "reason"`
- **Postpone for later**: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/reflection.py" postpone <id>`
