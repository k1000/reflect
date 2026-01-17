# Reflect

A Claude Code plugin that automatically analyzes your coding sessions and proposes improvements.

Reflect helps you capture knowledge, automate repetitive tasks, and refine your agentic workflows by analyzing what you actually do, not just what you say.

## What It Does

After each Claude Code session ends, Reflect:

1.  **Logs the session**: Parses the transcript to extract stats (tools used, message count, etc.)
2.  **Analyzes patterns**: Uses Claude to identify potential improvements
3.  **Proposes changes**: Categorizes improvements into:
    -   **Process**: Agentic behaviors (skills, commands, agent scripts)
    -   **Automation**: Non-agentic user tooling (scripts, git hooks)
    -   **Knowledge**: Documentation (READMEs)
4.  **Notifies you**: Sends a notification with a link to review improvements
5.  **Web UI**: Review, apply, reject, postpone, or export improvements

## Installation

### Option 1: Claude Code Plugin (Recommended)

```bash
# In Claude Code
/plugin marketplace add kamil/reflect
```

### Option 2: Manual Installation

```bash
git clone https://github.com/kamil/reflect ~/Development/reflect
cd ~/Development/reflect
./install.sh
```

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

Reflection runs automatically in the background when you end a Claude Code session. If improvements are found, you will receive a system notification.

### Manual CLI

Use the `/reflect` command in Claude Code, or run directly:

```bash
# Analyze all unreflected sessions
python3 ~/Development/reflect/scripts/reflection.py reflect --all

# List pending improvements
python3 ~/Development/reflect/scripts/reflection.py list --status pending

# Export an improvement to a markdown file
python3 ~/Development/reflect/scripts/reflection.py export <id>

# Start web UI
python3 ~/Development/reflect/scripts/reflection.py serve
```

### Web UI

Open `http://localhost:9823` to review improvements:

-   **Apply**: Write the improvement to its target file.
-   **Export**: Save the improvement as a markdown file (`improvement-<id>.md`) in your project root for manual processing.
-   **Reject**: Mark as rejected (with optional reason).
-   **Postpone**: Save for later review.

## Philosophy & Architecture

### Agent Architecture

Reflect uses a **classifier + specialist** pattern for analysis:

1. **Classifier** (thick agent): Reads full session transcript, identifies improvement opportunities, creates draft recommendations with category assignments
2. **Specialists** (thin agents): Receive drafts + session context, refine into actionable improvements with execution details
3. **Executor** (optional): Receives high-confidence improvements and applies them automatically

```
Session ──▶ Classifier ──▶ Drafts ──▶ ┬── Process Specialist ───┐
                                      ├── Automation Specialist ──┼──▶ Improvements
                                      └── Knowledge Specialist ──┘        │
                                                                          ▼
                                                              (high confidence only)
                                                                          │
                                                                          ▼
                                                                     Executor
```

Each specialist receives:
- Draft recommendation (title, summary, evidence, suggested content)
- Session context (project path, session ID)

This allows specialists to generate accurate file paths and project-specific improvements.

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

| Scope | Target | Context Impact | Example |
|-------|--------|----------------|---------|
| Single module | `module` | Minimal | "API endpoints must validate input" |
| Specific behavior | `project_skill` | On-demand | "Run tests after editing test files" |
| User-invoked workflow | `project_command` | On-demand | "Interactive release checklist" |
| Agent helper | `agent_script` | On-demand | "Script to parse test output" |
| User tooling | `user_script` or `hook` | On-demand | "Pre-commit formatting" |
| Cross-module pattern | `project_agents` | **Every session** | "Use TypeScript strict mode" |

### Improvement Types

#### 1. Process (Agentic AI)
Changes to Claude's behavior. We strive to keep these scoped to the project or module.

-   `module`: `<project>/<module>/AGENTS.md` (Module-specific rules)
-   `project_skill`: `<project>/.claude/skills/*.md` (Behavior patterns)
-   `project_command`: `<project>/.claude/commands/*.md` (User-invoked workflows)
-   `agent_script`: `<project>/scripts/*` (Agent helper scripts)
-   `project_agents`: `<project>/AGENTS.md` (Project-wide rules - **Use sparingly!**)

#### 2. Knowledge (Documentation)
Captures non-obvious context.

-   `module_readme`: `<project>/<module>/README.md`
-   `project_readme`: `<project>/README.md`

#### 3. Automation (Non-Agentic)
User tooling that doesn't affect Claude directly.

-   `user_script`: `<project>/scripts/*`
-   `hook`: `<project>/.git/hooks/*`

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
  serve            Start web UI server (port 9823)
```

## Data & Configuration

All data is stored in `~/.claude/data/`:
-   `claude.db`: SQLite database containing projects, sessions, and improvements.
-   `reflection.lock`: Lock file for concurrency.
-   `reflection.log`: Log file.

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

-   **No improvements?** Run `reflection.py reflect --all` to force analysis.
-   **Web UI not starting?** Check if port 9823 is used: `lsof -i :9823`.
-   **Logs**: Check `~/.claude/data/reflection.log` for errors.

## License

MIT
