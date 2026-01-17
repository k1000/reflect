# Reflection System - Simplified Implementation Plan

## Overview

Build a Claude Code reflection system with **minimal complexity**:
- Single Python module for all CLI operations
- Minimal web server for approvals (stdlib only, zero dependencies)
- Unified database schema (3 tables: projects, sessions, improvements)
- URL in notifications for quick access
- **High confidence** improvements auto-applied immediately (no project context needed)
- **Medium/Low confidence** written to `<project>/reflect/YYYY-MM-DD__title__.md` for review

---

## Transcript Format

Claude Code outputs session transcripts as JSONL (JSON Lines) at `~/.claude/transcripts/ses_<id>.jsonl`.

Each line is a JSON object:
```json
{"type":"user","timestamp":"2025-12-24T21:07:25.387Z","content":"user message here"}
{"type":"tool_use","timestamp":"...","tool_name":"bash","tool_input":{...}}
{"type":"tool_result","timestamp":"...","tool_name":"bash","tool_input":{...},"tool_output":{...}}
```

**Fields:**
| Type | Fields |
|------|--------|
| `user` | `type`, `timestamp`, `content` |
| `tool_use` | `type`, `timestamp`, `tool_name`, `tool_input` |
| `tool_result` | `type`, `timestamp`, `tool_name`, `tool_input`, `tool_output` |

---

## Reflection Flow

### Session Lifecycle

```mermaid
flowchart TD
    subgraph lifecycle["SESSION LIFECYCLE"]
        A[User works with Claude] --> B[Session Ends]
        B --> C[session-end-hook.sh]
        C --> D[reflection.py log]
        D --> E[(claude.db)]
        E --> F[sessions<br/>projects<br/>improvements]
        C --> G[Trigger reflect<br/>in background]
        G -.->|nohup| H[runs in background<br/>doesn't block session exit]
    end
```

### Reflection Flow (Auto)

```mermaid
flowchart TD
    subgraph reflect["REFLECTION FLOW - AUTO"]
        A[Triggered automatically<br/>after session log] --> B[Read sessions from DB]
        B -.->|sqlite3| C[(SELECT unreflected sessions)]
        B --> D[Claude analyzes patterns:<br/>• repeated ops<br/>• manual steps<br/>• conventions]
        D --> E[Categorize by type]
        E --> F[Assign confidence]

        F --> G{Confidence level?}

        G -->|HIGH| H[Auto-apply immediately<br/>no project context needed]
        H --> I[Write file + mark applied]

        G -->|MEDIUM/LOW| J[Write to project/reflect/<br/>YYYY-MM-DD__title__.md]
        J --> K[Insert into DB as pending]

        I --> L[(claude.db)]
        K --> L
        K --> M[Notification with URL]
        M -->|link| N[http://localhost:9823]
    end
```

### Approval Flow

```mermaid
flowchart TD
    subgraph approval["APPROVAL FLOW"]
        A[User clicks notification<br/>or opens URL] --> B[Web UI shows<br/>pending items]
        B --> C[User reviews recommendation<br/>in project/reflect/*.md]

        C --> D{Decision}
        D -->|Apply| E[Mark as applied]
        D -->|Postpone| F[Keep for later]
        D -->|Reject| G[Reject with reason]

        E --> H[Update DB: status=applied]
        F --> I[Update DB: status=postponed]
        G --> J[Update DB: status=rejected]

        H --> K[User/Claude implements<br/>in future session<br/>with full project context]
    end
```

---

## Directory Structure

```
~/.claude/
├── scripts/
│   ├── reflection.py        # Unified CLI (init, log, apply, reject, list, show)
│   └── reflection-server.py # Web UI for approvals
├── hooks/
│   └── session-end-hook.sh  # Hook entry point
└── data/
    ├── claude.db            # SQLite database
    ├── reflection.lock      # Lock file for concurrent access
    └── reflection.token     # Optional auth token
```

---

## Database Schema

```sql
CREATE TABLE projects (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    name TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    transcript_path TEXT,
    started_at TIMESTAMP,
    ended_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    duration_seconds INTEGER,
    message_count INTEGER DEFAULT 0,
    tool_count INTEGER DEFAULT 0,
    summary TEXT,
    tools_used TEXT,  -- JSON array
    reflected BOOLEAN DEFAULT FALSE
);

CREATE TABLE improvements (
    id INTEGER PRIMARY KEY,
    session_id TEXT REFERENCES sessions(id),
    project_id INTEGER REFERENCES projects(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    type TEXT NOT NULL CHECK(type IN ('automation', 'knowledge', 'process')),
    title TEXT NOT NULL,
    description TEXT,
    content TEXT NOT NULL,  -- The recommendation content (markdown)
    confidence TEXT CHECK(confidence IN ('high', 'medium', 'low')) NOT NULL,
    status TEXT DEFAULT 'pending' CHECK(status IN ('pending', 'postponed', 'applied', 'rejected')),
    file_path TEXT,         -- <project>/reflect/YYYY-MM-DD__title__.md
    rationale TEXT,
    content_hash TEXT,      -- For deduplication
    resolved_at TIMESTAMP,
    rejection_reason TEXT
);

CREATE INDEX idx_improvements_status ON improvements(status);
CREATE UNIQUE INDEX idx_improvements_dedupe ON improvements(content_hash, file_path);
CREATE INDEX idx_sessions_project ON sessions(project_id);
CREATE INDEX idx_sessions_reflected ON sessions(reflected);
```

---

## Type Definitions

### Type Selection

- **process:** improve agentic AI behavior (prompts, skills, commands, agent-run scripts)
- **automation:** non-agentic user tooling (scripts, git hooks) that users or git trigger
- **knowledge:** documentation and context capture

If an improvement changes Claude's behavior or embeds an LLM workflow, classify it as **process** even if the artifact is a script.

### Output Location

**High confidence** (no project context needed) → auto-applied immediately
**Medium/Low confidence** (needs project context) → written to `<project>/reflect/YYYY-MM-DD__title__.md` for review

```mermaid
flowchart TD
    subgraph output["UNIFIED OUTPUT"]
        A[Claude identifies improvement] --> B[Categorize type]
        B --> C[Assess confidence]
        C --> D{Needs project context?}

        D -->|NO = HIGH confidence| E[Auto-apply immediately]
        E --> F[Write directly to target<br/>e.g. .git/hooks/pre-commit]

        D -->|YES = MEDIUM/LOW| G[Write to project/reflect/]
        G --> H[YYYY-MM-DD__title__.md]
        H --> I[User reviews in context]
        I --> J{Apply?}
        J -->|YES| K[User/Claude implements<br/>with full project context]
        J -->|NO| L[Reject with reason]
    end
```

**Why project-local `reflect/` directory (for medium/low confidence):**
- Resolution requires project context (code, conventions, dependencies)
- User can review recommendations alongside the codebase
- Git-trackable history of what was suggested vs applied
- No risk of polluting global Claude config
- Easy to share recommendations with team via PR

---

## Agent Output Schema (JSON)

```json
{
  "improvements": [
    {
      "type": "process",
      "title": "API input validation",
      "description": "Pattern: all API endpoints should validate request body",
      "confidence": "high",
      "content": "# API Input Validation\n\n## Problem\nAPI endpoints lack consistent input validation...\n\n## Recommendation\nAdd validation middleware to all endpoints in src/api/...\n\n## Implementation\n```typescript\n// Example validation\n```",
      "rationale": "Observed 3 instances of unvalidated input causing errors"
    },
    {
      "type": "automation",
      "title": "Pre-commit format hook",
      "description": "User manually runs formatter before each commit",
      "confidence": "medium",
      "content": "# Pre-commit Format Hook\n\n## Problem\nManual formatting step before commits...\n\n## Recommendation\nAdd git pre-commit hook:\n```bash\n#!/usr/bin/env bash\nnpm run format\n```",
      "rationale": "User ran 'npm run format' 5 times before commits in this session"
    },
    {
      "type": "knowledge",
      "title": "Database migration ordering",
      "description": "Non-obvious migration dependency requirements",
      "confidence": "high",
      "content": "# Database Migration Ordering\n\n## Context\nMigrations in src/db/migrations/ have implicit dependencies...\n\n## Key Insight\nAlways run user table migrations before permission migrations...",
      "rationale": "User hit this issue and spent 20 minutes debugging"
    }
  ]
}
```

**File naming:** Each improvement is written to `<project>/reflect/YYYY-MM-DD__<slugified-title>__.md`

Example: `myproject/reflect/2025-01-17__api-input-validation__.md`

---

## Reflection Prompt Structure

```markdown
Analyze this session and identify improvements across process, automation, and knowledge.

Session: {session_id}
Project: {project_path}
Tools used: {tools_json}
Transcript summary: {summary}

Classify each improvement by type:
- process: agentic AI behavior (skills, commands, agent-run scripts, instructions)
- automation: non-agentic user tooling (user scripts, git hooks)
- knowledge: documentation, gotchas, non-obvious patterns

For each improvement, provide:
- type: process | automation | knowledge
- title: short descriptive title (will be slugified for filename)
- description: one-line summary
- confidence: high | medium | low (see below)
- content: full markdown recommendation with Problem, Recommendation, Implementation sections
- rationale: why this was identified (observed behavior, frequency, time spent)

Confidence levels:
- **high**: Can be implemented immediately WITHOUT project context. Self-contained, no risk of breaking existing code. Examples: standalone git hook, simple shell script, generic documentation.
- **medium**: Likely correct but needs project context to verify. May affect existing code patterns. Requires user review before implementation.
- **low**: Uncertain or speculative. Needs significant project understanding to validate. Always requires review.

Output JSON only. No markdown wrapping.
```

---

## Operational Details

### Transcript Parsing

The `log` command parses JSONL transcripts:

```python
def parse_transcript(path: str) -> dict:
    messages = []
    tools = set()
    tool_count = 0
    message_count = 0
    started_at = None
    ended_at = None

    with open(path) as f:
        for line in f:
            entry = json.loads(line)
            ts = entry.get("timestamp")

            if started_at is None:
                started_at = ts
            ended_at = ts

            if entry["type"] == "user":
                message_count += 1
            elif entry["type"] == "tool_use":
                tool_count += 1
                tools.add(entry["tool_name"])

    return {
        "message_count": message_count,
        "tool_count": tool_count,
        "tools_used": list(tools),
        "started_at": started_at,
        "ended_at": ended_at,
    }
```

### Deduplication

Before inserting, check:
1. Similar title in last 7 days → skip
2. Same file_path already exists → skip
3. Content hash match → skip

### Concurrency & Locking

- Use a lock file (`~/.claude/data/reflection.lock`) to avoid parallel `reflect` runs.
- Set SQLite `busy_timeout=5000` to handle short overlaps from concurrent hooks.
- Lock acquisition timeout: 10 seconds, then skip (another reflect is running).

### Error Handling

| Error | Handling |
|-------|----------|
| Claude API fails | Log error, mark session as NOT reflected, retry on next session end |
| File write fails | Log error, keep improvement as `pending`, show error in web UI |
| DB locked | Retry with backoff (up to 5 attempts), then skip |
| Target path outside allowed | Reject with reason "path not allowed" |

### Notification

Platform-specific notification with URL:

```python
def notify(title: str, message: str, url: str):
    import platform
    import subprocess

    system = platform.system()

    if system == "Darwin":
        # macOS - use osascript
        script = f'display notification "{message}" with title "{title}"'
        subprocess.run(["osascript", "-e", script], capture_output=True)
    elif system == "Linux":
        # Linux - use notify-send if available
        subprocess.run(["notify-send", title, message], capture_output=True)

    # Always log URL as fallback
    log_file = Path.home() / ".claude/data/reflection.log"
    with open(log_file, "a") as f:
        f.write(f"{datetime.now().isoformat()} - {title}: {url}\n")
```

### Apply Semantics & Safety

- All recommendations written to `<project>/reflect/YYYY-MM-DD__title__.md`
- Ensure `reflect/` directory exists (create if needed)
- Reject paths outside `{project}/reflect/`
- On write: set `status='pending'` and store `file_path`
- On user approval: set `status='applied'` and `resolved_at`
- On rejection: set `status='rejected'`, `rejection_reason`, and optionally delete the file

**Note:** The recommendation file contains the *suggestion* - actual implementation is done by the user or Claude in a future session with full project context.

---

## Files to Create

### 1. `scripts/reflection.py` - Unified Tool

A single Python script handling all aspects of the system.

**Subcommands:**
- `install` - Set up database, symlink hooks, check dependencies.
- `log --transcript --session-id --project` - Log session metadata (fast).
- `reflect --session-id` - Run Main Reflection Logic (background).
- `hook-entry` - Reads JSON from stdin, parses, runs `log` then `reflect`.
- `add --json <json>` - Add improvement(s) manually.
- `list [--status]` - List improvements.
- `show <id>` - Show details.
- `apply <id>` - Apply improvement.
- `reject <id> [reason]` - Reject.
- `postpone <id>` - Postpone.
- `serve [--port 9823]` - Start the Web UI server.

**Web UI (served via `serve` command):**
- **Architecture**: `http.server` with custom `do_GET` and `do_POST`.
- **Routes**:
  - `GET /` - List pending improvements.
  - `GET /api/list?status=X` - JSON API.
  - `POST /api/apply/:id` - API Action.
  - `POST /api/reject/:id` - API Action.
- **Features**: Dark mode, zero dependencies.

The `reflect` subcommand:
1. Acquires lock file.
2. Reads session data/transcript.
3. Calls Claude CLI with structured prompt.
4. Parses JSON output.
5. Inserts improvements.
6. **Checks if server is running** (e.g. via port check or lockfile).
   - If YES: Sends OS notification with URL.
   - If NO: Logs message "New suggestions available. Run 'python reflection.py serve' to view."

### 2. `hooks/session-end-hook.sh` - Entry Point

Simplified to just delegate to Python.

```bash
#!/usr/bin/env bash
# Minimal wrapper to pass stdin to python logic
# We use nohup/setsid to ensure the background reflection 
# survives after the shell exits, if we spawn it.

exec python3 ~/.claude/scripts/reflection.py hook-entry
```

*Note: The `hook-entry` command in Python will handle: parsing stdin JSON, finding the transcript, detecting the project root robustly, logging the session synchronously, and then spawning the `reflect` subprocess.*

### 4. `commands/reflect.md` - Manual Reflection Command (Optional)

User can invoke `/reflect` manually to re-analyze sessions or force reflection.
**Note:** Reflection runs automatically on session end, so this is optional.

```markdown
Analyze recent session(s) and propose improvements (process, automation, knowledge).

## Instructions

1. Get recent session data from DB:
   ```bash
   sqlite3 ~/.claude/data/claude.db "SELECT id, project_id, tools_used, summary FROM sessions WHERE reflected=0 ORDER BY ended_at DESC LIMIT 3"
   ```

2. For each session, identify patterns:
   - Agentic behavior patterns → process
   - User-triggered non-agentic tooling → automation
   - Non-obvious knowledge/gotchas → knowledge

3. Output improvements as JSON, then insert via:
   ```bash
   python3 ~/.claude/scripts/reflection.py add --json '<json>'
   ```

4. Mark sessions as reflected:
   ```bash
   sqlite3 ~/.claude/data/claude.db "UPDATE sessions SET reflected=1 WHERE id IN (...)"
   ```

All recommendations are written to `<project>/reflect/YYYY-MM-DD__title__.md` for review with full project context.
```

---

## TODO

- [ ] Create `scripts/reflection.py` with all CLI commands
- [ ] Create `scripts/reflection-server.py` with web UI
- [ ] Create `hooks/session-end-hook.sh`
- [ ] Create `commands/reflect.md` - Manual reflection trigger
- [ ] Update `settings.json` with hook config
- [ ] Test end-to-end flow

---

## Verification

1. Initialize: `python3 ~/.claude/scripts/reflection.py init`
2. Start server: `python3 ~/.claude/scripts/reflection-server.py &`
3. Open browser: `http://localhost:9823`
4. Insert test improvement:
   ```sql
   INSERT INTO improvements (type, title, description, content, confidence, file_path, content_hash)
   VALUES ('automation', 'Test Script', 'A test', '# Test\n\nThis is a test recommendation.', 'high', '/path/to/project/reflect/2025-01-17__test-script__.md', 'test123');
   ```
5. Verify it appears in web UI
6. Test apply/reject/postpone buttons
7. End a Claude session and verify hook triggers notification
