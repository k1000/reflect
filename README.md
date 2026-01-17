# Reflect

A Claude Code plugin that automatically analyzes your coding sessions and proposes improvements.

## What It Does

After each Claude Code session ends, Reflect:

1. **Logs the session** - Parses the transcript to extract stats (tools used, message count, etc.)
2. **Analyzes patterns** - Uses Claude to identify potential improvements
3. **Proposes changes** - Categorizes improvements into:
   - **Process**: Agentic behaviors (skills, commands, agent scripts)
   - **Automation**: Non-agentic user tooling (scripts, git hooks)
   - **Knowledge**: Documentation (READMEs)
4. **Notifies you** - Sends a notification with a link to review improvements
5. **Web UI** - Review, apply, reject, or postpone improvements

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

Reflection runs automatically when you end a Claude Code session. If improvements are found, you'll get a notification.

### Manual

Use the `/reflect` command in Claude Code, or run directly:

```bash
# Analyze all unreflected sessions
python3 ~/Development/reflect/scripts/reflection.py reflect --all

# List pending improvements
python3 ~/Development/reflect/scripts/reflection.py list --status pending

# Start web UI
python3 ~/Development/reflect/scripts/reflection.py serve
```

### Web UI

Open http://localhost:9823 to review improvements:

- **Apply** - Write the improvement to its target file
- **Reject** - Mark as rejected (with optional reason)
- **Postpone** - Save for later review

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
  reject <id>      Reject an improvement
  postpone <id>    Postpone an improvement
  serve            Start web UI server (port 9823)
```

## Improvement Types

### Process (Agentic AI)

Changes to Claude's behavior:

| Target | Location | Use Case |
|--------|----------|----------|
| `module` | `<project>/<module>/AGENTS.md` | Module-specific rules |
| `project_skill` | `<project>/.claude/skills/*.md` | Behavior patterns |
| `project_command` | `<project>/.claude/commands/*.md` | User-invoked workflows |
| `agent_script` | `<project>/scripts/*` | Agent helper scripts |
| `project_agents` | `<project>/AGENTS.md` | Project-wide rules (use sparingly) |

### Knowledge (Documentation)

| Target | Location | Use Case |
|--------|----------|----------|
| `module_readme` | `<project>/<module>/README.md` | Module details |
| `project_readme` | `<project>/README.md` | Architecture docs |

### Automation (Non-Agentic)

User tooling that doesn't affect Claude:

| Target | Location | Use Case |
|--------|----------|----------|
| `user_script` | `<project>/scripts/*` | User-triggered scripts |
| `hook` | `<project>/.git/hooks/*` | Git hooks |

## Configuration

### Data Location

All data is stored in `~/.claude/data/`:

- `claude.db` - SQLite database
- `reflection.lock` - Lock file for concurrency
- `reflection.log` - Log file

### Plugin Files

```
~/.claude/plugins/local/reflect/
├── .claude-plugin/plugin.json
├── commands/reflect.md
├── hooks/
│   ├── hooks.json
│   └── session-end.sh
└── scripts/reflection.py
```

## Architecture

```
Session End
    │
    ▼
hook-entry ─────► log (sync) ─────► reflect (background)
                     │                    │
                     ▼                    ▼
              sessions table      Claude CLI analysis
                                         │
                                         ▼
                               improvements table
                                         │
                                         ▼
                                   Notification
                                         │
                                         ▼
                                    Web UI (9823)
```

## Troubleshooting

### Plugin not loading

1. Check `~/.claude/settings.json` has `"reflect@local": true` in `enabledPlugins`
2. Restart Claude Code

### No improvements appearing

1. Check if sessions are being logged: `python3 reflection.py list`
2. Check logs: `cat ~/.claude/data/reflection.log`
3. Run reflection manually: `python3 reflection.py reflect --all`

### Web UI not starting

1. Check if port 9823 is available
2. Run with different port: `python3 reflection.py serve --port 9824`

## License

MIT
