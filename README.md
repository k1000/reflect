# Reflect

A Claude Code plugin that automatically analyzes your coding sessions and proposes improvements.

Reflect helps you capture knowledge, automate repetitive tasks, and refine your agentic workflows by analyzing what you actually do, not just what you say.

## What It Does

After each Claude Code session ends, Reflect:

1. **Logs the session**: Parses the transcript to extract stats (tools used, message count, etc.)
2. **Analyzes patterns**: Uses Claude to identify potential improvements
3. **Proposes changes**: Categorizes improvements into:
   - **Process**: Agentic behaviors (skills, commands, agent scripts)
   - **Automation**: Non-agentic user tooling (scripts, git hooks)
   - **Knowledge**: Documentation (READMEs)
4. **Stores improvements**: Saves proposals to a local SQLite database for review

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

- `module`: `<project>/<module>/AGENTS.md` (Module-specific rules)
- `project_skill`: `<project>/.claude/skills/*.md` (Behavior patterns)
- `project_command`: `<project>/.claude/commands/*.md` (User-invoked workflows)
- `agent_script`: `<project>/scripts/*` (Agent helper scripts)
- `project_agents`: `<project>/AGENTS.md` (Project-wide rules - **Use sparingly!**)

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
```

## Data & Configuration

All data is stored in `~/.claude/data/`:

- `claude.db`: SQLite database containing projects, sessions, and improvements.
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
  "target_type": "module|project_skill|project_command|...",
  "target_path": "/absolute/path/to/file.md",
  "content": "The actual content to write",
  "rationale": "Why this improvement matters",
  "action": "create|append|replace_section|replace_file",
  "verification": "How to verify the improvement works"
}
```

**Action types:**

- `create` - Create a new file (fail if exists)
- `append` - Add content to end of existing file
- `replace_section` - Replace a specific section (use markers)
- `replace_file` - Overwrite entire file

## Troubleshooting

- **No improvements?** Run `reflection.py reflect --all` to force analysis.
- **Logs**: Check `~/.claude/data/reflection.log` for errors.

## License

MIT
