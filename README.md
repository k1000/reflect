# Reflect

A Claude Code plugin that automatically analyzes your coding sessions and proposes improvements.

Reflect helps you capture knowledge, automate repetitive tasks, and refine your agentic workflows by analyzing what you actually do, not just what you say.

## What It Does

### Session End Analysis

After each Claude Code session ends, Reflect:

1. **Logs the session**: Parses the transcript to extract stats (tools used, message count, etc.)
2. **Extracts patterns**: Identifies successful workflows for continuous learning
3. **Analyzes patterns**: Uses Claude to identify potential improvements
4. **Proposes changes**: Categorizes improvements into:
   - **Process**: Agentic behaviors (skills, commands, agent scripts)
   - **Automation**: Non-agentic user tooling (scripts, git hooks)
   - **Knowledge**: Documentation (READMEs)
5. **Stores improvements**: Saves proposals to a local SQLite database for review

### Code Validation (PreToolUse Hooks)

Before code changes are applied, Reflect validates:

- **Debug statements**: Warns about `console.log`, `print()`, `debugger`
- **Debug imports**: Catches `import pdb`, `breakpoint()`
- **Hardcoded secrets**: Detects potential API keys and passwords

### Memory Persistence

Reflect maintains session context across sessions:

- **Files worked on**: Tracks which files were modified
- **Discovered patterns**: Stores successful workflow patterns
- **Session summaries**: Preserves key context between sessions

At session start, previous context is loaded to provide continuity.

## Installation

```bash
git clone https://github.com/kamil/reflect ~/Development/reflect
cd ~/Development/reflect
./install.sh
```

The install script will:

- Link the plugin to `~/.claude/plugins/local/reflect`
- Initialize the SQLite database

Then add to `~/.claude/settings.json`:

```json
{
  "enabledPlugins": {
    "reflect@local": true
  }
}
```

Restart Claude Code to load the plugin.

## Usage

### Automatic (Default)

Reflection runs automatically in the background when you end a Claude Code session via the session-end hook.

### Manual CLI

```bash
# Analyze all unreflected sessions
python3 ~/Development/reflect/scripts/reflection.py reflect --all

# Analyze a specific session
python3 ~/Development/reflect/scripts/reflection.py reflect --session-id <id>

# List pending improvements
python3 ~/Development/reflect/scripts/reflection.py list --status pending

# Show improvement details
python3 ~/Development/reflect/scripts/reflection.py show <id>

# Apply an improvement (writes to target file)
python3 ~/Development/reflect/scripts/reflection.py apply <id>

# Export an improvement to markdown
python3 ~/Development/reflect/scripts/reflection.py export <id>

# Reject an improvement
python3 ~/Development/reflect/scripts/reflection.py reject <id> [reason]

# Postpone an improvement
python3 ~/Development/reflect/scripts/reflection.py postpone <id>

# View improvement statistics
python3 ~/Development/reflect/scripts/reflection.py stats

# View session memory/context for a project
python3 ~/Development/reflect/scripts/reflection.py memory /path/to/project

# Save context manually
python3 ~/Development/reflect/scripts/reflection.py memory-save /path/to/project --files "file1.py,file2.py" --summary "Session summary"

# Clear memory for a project
python3 ~/Development/reflect/scripts/reflection.py memory /path/to/project --clear

# Cleanup old memory entries (older than N days)
python3 ~/Development/reflect/scripts/reflection.py memory /path/to/project --cleanup 30
```

## Philosophy & Architecture

### Agent Architecture

Reflect uses a **classifier + specialist** pattern for analysis:

1. **Classifier**: Reads full session transcript, detects symptoms (improvement opportunities), and delegates to specialists via Task tool
2. **Specialists**: Receive symptoms + session context, analyze and produce remedies written directly to `{project}/reflect/` directory

```
Session ──▶ Classifier ──▶ ┬── Knowledge Specialist  ───┐
                           ├── Automation Specialist ────┼──▶ {project}/reflect/*.md
                           └── Process Specialist ──────┘
```

Each specialist receives:

- Symptom (type, description, evidence, severity, locations)
- Session context (project path, session ID)

Specialists write their remedies as markdown files to the project's `reflect/` directory for later review.

### Session Lifecycle

```
  User works with Claude
           │
           ▼
  ┌─────────────────┐
  │  Session Ends   │
  └────────┬────────┘
           │
           ▼
  ┌─────────────────┐      ┌──────────────────┐
  │ session-end-    │─────▶│ reflection.py    │
  │ hook.sh         │      │ log              │
  └────────┬────────┘      └────────┬─────────┘
           │                        │
           ▼                        ▼
  ┌─────────────────┐      ┌──────────────────┐
  │ Trigger reflect │      │   claude.db      │
  │ in background   │      │                  │
  └─────────────────┘      └──────────────────┘
```

## Targeting Philosophy

Reflect operates on the principle of **Context Saturation Prevention**. We want to improve the agent's behavior without polluting the global context with rules that don't apply everywhere.

**Critical Rule: Most Specific Wins.**

### Targeting Decision Matrix

| Scope                 | Target                  | Context Impact    | Example                              |
| --------------------- | ----------------------- | ----------------- | ------------------------------------ |
| Single module         | `module`                | Minimal           | "API endpoints must validate input"  |
| Specific behavior     | `project_skill`         | On-demand         | "Run tests after editing test files" |
| User-invoked workflow | `project_command`       | On-demand         | "Interactive release checklist"      |
| Agent helper          | `agent_script`          | On-demand         | "Script to parse test output"        |
| User tooling          | `user_script` or `hook` | On-demand         | "Pre-commit formatting"              |
| Cross-module pattern  | `project_agents`        | **Every session** | "Use TypeScript strict mode"         |

### Improvement Types

#### 1. Process (Agentic AI)

Changes to Claude's behavior. We strive to keep these scoped to the project or module.

- `module`: `<project>/<module>/AGENT.md` (Module-specific rules)
- `project_skill`: `<project>/.claude/skills/*.md` (Behavior patterns)
- `project_command`: `<project>/.claude/commands/*.md` (User-invoked workflows)
- `agent_script`: `<project>/scripts/*` (Agent helper scripts)
- `project_agents`: `<project>/AGENT.md` (Project-wide rules - **Use sparingly!**)

#### 2. Knowledge (Documentation)

Captures non-obvious context.

- `module_readme`: `<project>/<module>/README.md`
- `project_readme`: `<project>/README.md`

#### 3. Automation (Non-Agentic)

User tooling that doesn't affect Claude directly.

- `user_script`: `<project>/scripts/*`
- `hook`: `<project>/.git/hooks/*`

## CLI Reference

```
reflection.py <command> [options]

Commands:
  install          Initialize database and directories
  log              Log a session from transcript
  reflect          Analyze session(s) and propose improvements
  hook-entry       Entry point for session-end hook
  add              Add improvements from JSON
  list             List improvements
  show <id>        Show improvement details
  apply <id>       Apply an improvement
  export <id>      Export an improvement to markdown
  reject <id>      Reject an improvement
  postpone <id>    Postpone an improvement
  stats            Show improvement statistics
  memory <project> View or manage session memory
  memory-save      Save context to memory manually
```

## Hooks

Reflect provides several hooks that integrate with Claude Code:

### PreToolUse Hook

Validates code before Edit/Write operations:

```json
{
  "PreToolUse": [
    {
      "matcher": "Edit",
      "command": "python3 ${CLAUDE_PLUGIN_ROOT}/hooks/pre-tool-use.py",
      "timeout": 5
    },
    {
      "matcher": "Write",
      "command": "python3 ${CLAUDE_PLUGIN_ROOT}/hooks/pre-tool-use.py",
      "timeout": 5
    }
  ]
}
```

### Notification Hook (Session Start)

Loads previous session context when a new session begins:

```json
{
  "Notification": [
    {
      "command": "python3 ${CLAUDE_PLUGIN_ROOT}/hooks/session-start.py",
      "timeout": 10
    }
  ]
}
```

### SessionEnd Hook

Triggers reflection analysis when session ends:

```json
{
  "SessionEnd": [
    {
      "command": "bash ${CLAUDE_PLUGIN_ROOT}/hooks/session-end.sh",
      "timeout": 30
    }
  ]
}
```

## Continuous Learning

Reflect automatically extracts patterns from successful sessions:

### Pattern Types

- **Workflow patterns**: Successful tool combinations (e.g., "Edit → Bash → Edit")
- **Error resolution patterns**: How bugs were debugged and fixed

### Success Indicators

Patterns are extracted when transcripts contain:
- "completed successfully"
- "all tests pass"
- "build succeeded"
- "fixed the", "implemented", "resolved"

### Memory Storage

Patterns are stored in the `memory` table and surfaced at session start:

```
## Session Context

**Last session:** 2024-01-28T10:30:00Z
- 15 messages, 23 tool calls

**Recent files:**
- `src/components/App.tsx`
- `src/utils/helpers.ts`

**Discovered patterns:**
- Successful session using: Edit, Bash, Read, Grep
```

## Data & Configuration

All data is stored in `~/.claude/data/`:

- `claude.db`: SQLite database containing projects, sessions, improvements, and memory.
- `reflection.log`: Log file.

## Transcript Format

Reflect parses the JSONL session transcripts generated by Claude Code (`~/.claude/transcripts/ses_<id>.jsonl`).

The parser extracts a **chronological interleaved transcript** preserving the causal relationship between user messages, tool calls, and errors:

```
[USER 1] Fix the bug in the login form
  → Edit: src/components/LoginForm.tsx
  → Bash: npm test
  ✗ ERROR: Test failed: expected true, got false
[USER 2] Try a different approach
  → Read: src/utils/auth.ts
  → Edit: src/utils/auth.ts
```

This format allows the classifier to understand context: which tools were triggered by which user request, and what errors occurred.

## Improvement Schema

Each improvement generated by specialist agents includes:

```json
{
  "type": "process|automation|knowledge",
  "title": "Short descriptive title",
  "description": "What this improves and why",
  "confidence": "high|medium|low",
  "mode": "execute|plan",
  "target_type": "module|project_skill|project_command|...",
  "target_path": "/absolute/path/to/file.md",
  "content": "The actual content to write",
  "rationale": "Why this improvement matters"
}
```

**Mode types:**

- `execute` - High confidence, auto-apply if confidence is high
- `plan` - Needs discussion or has potential side effects

## Troubleshooting

- **No improvements?** Run `reflection.py reflect --all` to force analysis.
- **Logs**: Check `~/.claude/data/reflection.log` for errors.

## License

MIT
