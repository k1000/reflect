"""
Memory Persistence Module for Reflect

Stores and retrieves session context for continuity between sessions.
Integrates with the existing reflect database.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Optional
import sqlite3

from .config import DB_PATH
from .database import get_connection, get_or_create_project

# Memory table schema - added during init
MEMORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory (
    id INTEGER PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    session_id TEXT,
    context_type TEXT NOT NULL CHECK(context_type IN ('files', 'todos', 'decisions', 'patterns', 'summary')),
    content TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_memory_project ON memory(project_id);
CREATE INDEX IF NOT EXISTS idx_memory_type ON memory(context_type);
"""


def init_memory_schema(conn: sqlite3.Connection):
    """Initialize memory table if not exists."""
    conn.executescript(MEMORY_SCHEMA)
    conn.commit()


def save_context(project_path: str, session_id: str, context_type: str, content: dict) -> bool:
    """Save context to memory table."""
    conn = get_connection()
    init_memory_schema(conn)

    project_id = get_or_create_project(conn, project_path)

    conn.execute("""
        INSERT INTO memory (project_id, session_id, context_type, content)
        VALUES (?, ?, ?, ?)
    """, (project_id, session_id, context_type, json.dumps(content)))
    conn.commit()
    conn.close()
    return True


def load_context(project_path: str, context_type: str = None, limit: int = 1) -> list:
    """Load most recent context for a project."""
    conn = get_connection()
    init_memory_schema(conn)

    project_id = get_or_create_project(conn, project_path)

    if context_type:
        cursor = conn.execute("""
            SELECT * FROM memory
            WHERE project_id = ? AND context_type = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (project_id, context_type, limit))
    else:
        cursor = conn.execute("""
            SELECT * FROM memory
            WHERE project_id = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (project_id, limit))

    results = []
    for row in cursor.fetchall():
        item = dict(row)
        item['content'] = json.loads(item['content'])
        results.append(item)

    conn.close()
    return results


def get_session_context(project_path: str) -> dict:
    """Get aggregated context for a project session start."""
    conn = get_connection()
    init_memory_schema(conn)

    project_id = get_or_create_project(conn, project_path)

    context = {
        "last_session": None,
        "recent_files": [],
        "open_todos": [],
        "patterns": [],
        "summary": None
    }

    # Get last session info
    cursor = conn.execute("""
        SELECT s.id, s.ended_at, s.message_count, s.tool_count
        FROM sessions s
        WHERE s.project_id = ?
        ORDER BY s.ended_at DESC
        LIMIT 1
    """, (project_id,))
    row = cursor.fetchone()
    if row:
        context["last_session"] = {
            "id": row["id"],
            "ended_at": row["ended_at"],
            "message_count": row["message_count"],
            "tool_count": row["tool_count"]
        }

    # Get recent files worked on
    files_ctx = load_context(project_path, "files", limit=1)
    if files_ctx:
        context["recent_files"] = files_ctx[0]["content"].get("files", [])[:10]

    # Get open todos
    todos_ctx = load_context(project_path, "todos", limit=1)
    if todos_ctx:
        context["open_todos"] = todos_ctx[0]["content"].get("todos", [])

    # Get discovered patterns
    patterns_ctx = load_context(project_path, "patterns", limit=3)
    for p in patterns_ctx:
        context["patterns"].extend(p["content"].get("patterns", []))
    context["patterns"] = context["patterns"][:5]  # Limit to 5

    # Get last summary
    summary_ctx = load_context(project_path, "summary", limit=1)
    if summary_ctx:
        context["summary"] = summary_ctx[0]["content"].get("summary", "")

    conn.close()
    return context


def save_session_end_context(project_path: str, session_id: str,
                              files: list = None, todos: list = None,
                              summary: str = None) -> None:
    """Save context at session end."""
    if files:
        save_context(project_path, session_id, "files", {"files": files})

    if todos:
        save_context(project_path, session_id, "todos", {"todos": todos})

    if summary:
        save_context(project_path, session_id, "summary", {"summary": summary})


def save_pattern(project_path: str, session_id: str, pattern: dict) -> None:
    """Save a discovered pattern."""
    save_context(project_path, session_id, "patterns", {"patterns": [pattern]})


def format_context_for_display(context: dict) -> str:
    """Format context dict as markdown for injection into conversation."""
    lines = ["## Session Context\n"]

    if context.get("last_session"):
        ls = context["last_session"]
        lines.append(f"**Last session:** {ls['ended_at']}")
        lines.append(f"- {ls['message_count']} messages, {ls['tool_count']} tool calls\n")

    if context.get("recent_files"):
        lines.append("**Recent files:**")
        for f in context["recent_files"][:5]:
            lines.append(f"- `{f}`")
        lines.append("")

    if context.get("open_todos"):
        lines.append("**Open todos:**")
        for t in context["open_todos"]:
            status = t.get("status", "pending")
            icon = "[ ]" if status == "pending" else "[x]"
            lines.append(f"- {icon} {t.get('content', t)}")
        lines.append("")

    if context.get("patterns"):
        lines.append("**Discovered patterns:**")
        for p in context["patterns"]:
            lines.append(f"- {p.get('description', p)}")
        lines.append("")

    if context.get("summary"):
        lines.append(f"**Last session summary:** {context['summary']}")

    return "\n".join(lines)


def cleanup_old_memory(project_path: str, days: int = 30) -> int:
    """Remove memory entries older than specified days."""
    conn = get_connection()
    init_memory_schema(conn)

    project_id = get_or_create_project(conn, project_path)

    cursor = conn.execute("""
        DELETE FROM memory
        WHERE project_id = ?
        AND created_at < datetime('now', ?)
    """, (project_id, f'-{days} days'))

    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted
