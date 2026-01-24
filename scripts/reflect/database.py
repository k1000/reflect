import sqlite3
import json
import hashlib
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    name TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    transcript_path TEXT,
    started_at TIMESTAMP,
    ended_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    duration_seconds INTEGER,
    message_count INTEGER DEFAULT 0,
    tool_count INTEGER DEFAULT 0,
    summary TEXT,
    tools_used TEXT,
    reflect_status TEXT DEFAULT 'pending' CHECK(reflect_status IN ('pending', 'processing', 'reflected')),
    context_chars INTEGER DEFAULT 0,
    estimated_tokens INTEGER DEFAULT 0,
    error_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS improvements (
    id INTEGER PRIMARY KEY,
    session_id TEXT REFERENCES sessions(id),
    project_id INTEGER REFERENCES projects(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    type TEXT NOT NULL CHECK(type IN ('automation', 'knowledge', 'process')),
    title TEXT NOT NULL,
    description TEXT,
    content TEXT NOT NULL,
    confidence TEXT CHECK(confidence IN ('high', 'medium', 'low')) NOT NULL,
    mode TEXT CHECK(mode IN ('execute', 'plan')),
    status TEXT DEFAULT 'pending' CHECK(status IN ('pending', 'postponed', 'applied', 'rejected')),
    target_type TEXT CHECK(target_type IN (
        'module', 'project_agents', 'project_skill', 'project_command',
        'agent_script', 'skill', 'command', 'global_script',
        'module_readme', 'project_readme',
        'user_script', 'hook'
    )),
    target_path TEXT,
    rationale TEXT,
    content_hash TEXT,
    resolved_at TIMESTAMP,
    rejection_reason TEXT
);

CREATE INDEX IF NOT EXISTS idx_improvements_status ON improvements(status);
CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_id);
CREATE INDEX IF NOT EXISTS idx_sessions_reflect_status ON sessions(reflect_status);
"""

# Create unique index separately (IF NOT EXISTS doesn't work well with UNIQUE)
UNIQUE_INDEX = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_improvements_dedupe
ON improvements(content_hash, target_path);
"""

def get_connection() -> sqlite3.Connection:
    """Get database connection with proper settings."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(config.DB_PATH), timeout=config.SQLITE_TIMEOUT / 1000)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_connection():
    """Context manager for database connections."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


def _migrate_sessions_schema(conn: sqlite3.Connection):
    """Migrate sessions table from reflected BOOLEAN to reflect_status TEXT."""
    # Check if old schema exists
    cursor = conn.execute("PRAGMA table_info(sessions)")
    columns = {row[1]: row for row in cursor.fetchall()}

    if 'reflected' in columns and 'reflect_status' not in columns:
        # Old schema detected - migrate
        # Disable foreign keys during migration
        conn.executescript("""
            PRAGMA foreign_keys = OFF;
            ALTER TABLE sessions RENAME TO sessions_old;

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
                tools_used TEXT,
                reflect_status TEXT DEFAULT 'pending' CHECK(reflect_status IN ('pending', 'processing', 'reflected'))
            );

            INSERT INTO sessions (id, project_id, transcript_path, started_at, ended_at,
                                  duration_seconds, message_count, tool_count, summary, tools_used, reflect_status)
            SELECT id, project_id, transcript_path, started_at, ended_at,
                   duration_seconds, message_count, tool_count, summary, tools_used,
                   CASE WHEN reflected = 1 THEN 'reflected' ELSE 'pending' END
            FROM sessions_old;

            DROP TABLE sessions_old;

            CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_id);
            CREATE INDEX IF NOT EXISTS idx_sessions_reflect_status ON sessions(reflect_status);

            PRAGMA foreign_keys = ON;
        """)
        conn.commit()


def _add_columns_if_missing(conn: sqlite3.Connection, table: str, columns: list[tuple[str, str]]):
    """Add columns to table if they don't exist.

    Args:
        conn: Database connection
        table: Table name
        columns: List of (column_name, column_definition) tuples
    """
    cursor = conn.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cursor.fetchall()}

    for column_name, definition in columns:
        if column_name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column_name} {definition}")
    conn.commit()


def _migrate_improvements_add_mode(conn: sqlite3.Connection):
    """Add mode column to improvements table if missing."""
    _add_columns_if_missing(conn, 'improvements', [
        ('mode', "TEXT CHECK(mode IN ('execute', 'plan'))")
    ])


def _migrate_sessions_add_metrics(conn: sqlite3.Connection):
    """Add context_chars, estimated_tokens, error_count columns if missing."""
    _add_columns_if_missing(conn, 'sessions', [
        ('context_chars', 'INTEGER DEFAULT 0'),
        ('estimated_tokens', 'INTEGER DEFAULT 0'),
        ('error_count', 'INTEGER DEFAULT 0'),
    ])


def init_db():
    """Initialize database schema."""
    conn = get_connection()

    # Run migration if needed (before schema creation)
    try:
        _migrate_sessions_schema(conn)
    except sqlite3.OperationalError:
        pass  # Table doesn't exist yet, will be created below

    conn.executescript(SCHEMA)
    try:
        conn.executescript(UNIQUE_INDEX)
    except sqlite3.OperationalError:
        pass  # Index already exists

    # Run improvements migration
    try:
        _migrate_improvements_add_mode(conn)
    except sqlite3.OperationalError:
        pass  # Table doesn't exist yet

    # Run sessions metrics migration
    try:
        _migrate_sessions_add_metrics(conn)
    except sqlite3.OperationalError:
        pass  # Table doesn't exist yet

    conn.commit()
    conn.close()


def get_or_create_project(conn: sqlite3.Connection, path: str) -> int:
    """Get or create project, return project_id."""
    path = str(Path(path).resolve())
    name = Path(path).name

    cursor = conn.execute("SELECT id FROM projects WHERE path = ?", (path,))
    row = cursor.fetchone()
    if row:
        return row["id"]

    cursor = conn.execute(
        "INSERT INTO projects (path, name) VALUES (?, ?)",
        (path, name)
    )
    conn.commit()
    return cursor.lastrowid


def insert_session(conn: sqlite3.Connection, session_id: str, project_id: int,
                   transcript_path: str, stats: dict) -> None:
    """Insert or update session record."""
    conn.execute("""
        INSERT INTO sessions (id, project_id, transcript_path, started_at, ended_at,
                            message_count, tool_count, tools_used,
                            context_chars, estimated_tokens, error_count)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            transcript_path = excluded.transcript_path,
            message_count = excluded.message_count,
            tool_count = excluded.tool_count,
            tools_used = excluded.tools_used,
            context_chars = excluded.context_chars,
            estimated_tokens = excluded.estimated_tokens,
            error_count = excluded.error_count
    """, (
        session_id,
        project_id,
        transcript_path,
        stats.get("started_at"),
        stats.get("ended_at"),
        stats.get("message_count", 0),
        stats.get("tool_count", 0),
        json.dumps(stats.get("tools_used", [])),
        stats.get("context_chars", 0),
        stats.get("estimated_tokens", 0),
        stats.get("error_count", 0)
    ))
    conn.commit()


def insert_improvement(conn: sqlite3.Connection, improvement: dict,
                       session_id: str = None, project_id: int = None) -> int:
    """Insert improvement, return id. Returns -1 if duplicate."""
    content_hash = hashlib.sha256(
        (improvement.get("content", "") + improvement.get("target_path", "")).encode()
    ).hexdigest()[:16]

    try:
        cursor = conn.execute("""
            INSERT INTO improvements (
                session_id, project_id, type, title, description, content,
                confidence, mode, target_type, target_path, rationale, content_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            session_id,
            project_id,
            improvement["type"],
            improvement["title"],
            improvement.get("description"),
            improvement["content"],
            improvement["confidence"],
            improvement.get("mode"),
            improvement.get("target_type"),
            improvement.get("target_path"),
            improvement.get("rationale"),
            content_hash
        ))
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return -1  # Duplicate


def get_improvements(conn: sqlite3.Connection, status: str = None,
                     limit: int = 100) -> list:
    """Get improvements, optionally filtered by status."""
    if status:
        cursor = conn.execute(
            "SELECT * FROM improvements WHERE status = ? ORDER BY created_at DESC LIMIT ?",
            (status, limit)
        )
    else:
        cursor = conn.execute(
            "SELECT * FROM improvements ORDER BY created_at DESC LIMIT ?",
            (limit,)
        )
    return [dict(row) for row in cursor.fetchall()]


def get_improvement(conn: sqlite3.Connection, improvement_id: int) -> dict:
    """Get single improvement by id, including project path."""
    cursor = conn.execute("""
        SELECT i.*, p.path as project_path
        FROM improvements i
        LEFT JOIN projects p ON i.project_id = p.id
        WHERE i.id = ?
    """, (improvement_id,))
    row = cursor.fetchone()
    return dict(row) if row else None


def update_improvement_status(conn: sqlite3.Connection, improvement_id: int,
                              status: str, reason: str = None) -> bool:
    """Update improvement status."""
    if status == "rejected":
        conn.execute(
            "UPDATE improvements SET status = ?, rejection_reason = ?, resolved_at = ? WHERE id = ?",
            (status, reason, datetime.now().isoformat(), improvement_id)
        )
    else:
        resolved_at = datetime.now().isoformat() if status in ("applied", "rejected") else None
        conn.execute(
            "UPDATE improvements SET status = ?, resolved_at = ? WHERE id = ?",
            (status, resolved_at, improvement_id)
        )
    conn.commit()
    return conn.total_changes > 0


def get_unreflected_sessions(conn: sqlite3.Connection, limit: int = 5) -> list:
    """Get sessions that are pending reflection."""
    cursor = conn.execute("""
        SELECT s.*, p.path as project_path, p.name as project_name
        FROM sessions s
        LEFT JOIN projects p ON s.project_id = p.id
        WHERE s.reflect_status = 'pending'
        ORDER BY s.ended_at DESC
        LIMIT ?
    """, (limit,))
    return [dict(row) for row in cursor.fetchall()]


def claim_session_for_processing(conn: sqlite3.Connection, session_id: str) -> bool:
    """Atomically claim a session for processing. Returns True if claimed."""
    cursor = conn.execute(
        "UPDATE sessions SET reflect_status = 'processing' WHERE id = ? AND reflect_status = 'pending'",
        (session_id,)
    )
    conn.commit()
    return cursor.rowcount > 0


def mark_session_reflected(conn: sqlite3.Connection, session_id: str) -> None:
    """Mark session as reflected."""
    conn.execute("UPDATE sessions SET reflect_status = 'reflected' WHERE id = ?", (session_id,))
    conn.commit()


def get_all_session_ids(conn: sqlite3.Connection, status: str = None) -> set:
    """Get session IDs, optionally filtered by reflect_status."""
    if status:
        cursor = conn.execute("SELECT id FROM sessions WHERE reflect_status = ?", (status,))
    else:
        cursor = conn.execute("SELECT id FROM sessions")
    return {row["id"] for row in cursor.fetchall()}
