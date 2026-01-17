#!/usr/bin/env python3
"""
Reflect - Claude Code Session Reflection System

A plugin for Claude Code that analyzes session transcripts and proposes
improvements across process, automation, and knowledge domains.

Usage:
    python3 reflection.py <command> [options]

Commands:
    install     Initialize database and create directories
    log         Log a session from transcript (fast, sync)
    reflect     Analyze session and propose improvements
    hook-entry  Entry point for session-end hook (reads stdin)
    add         Add improvements from JSON
    list        List improvements
    show        Show improvement details
    apply       Apply an improvement
    reject      Reject an improvement
    postpone    Postpone an improvement
    serve       Start web UI server
"""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# ==============================================================================
# Constants & Configuration
# ==============================================================================

VERSION = "1.0.0"
DEFAULT_PORT = 9823

# Paths
DATA_DIR = Path.home() / ".claude" / "data"
DB_PATH = DATA_DIR / "claude.db"
LOCK_PATH = DATA_DIR / "reflection.lock"
LOG_PATH = DATA_DIR / "reflection.log"

# Timeouts
LOCK_TIMEOUT = 10  # seconds
SQLITE_TIMEOUT = 5000  # milliseconds


def get_plugin_root() -> Path:
    """Get plugin root from env or script location."""
    if "CLAUDE_PLUGIN_ROOT" in os.environ:
        return Path(os.environ["CLAUDE_PLUGIN_ROOT"])
    # Fallback: script is in scripts/, so parent is plugin root
    return Path(__file__).parent.parent


PLUGIN_ROOT = get_plugin_root()


# ==============================================================================
# Database Schema
# ==============================================================================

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
    reflected BOOLEAN DEFAULT FALSE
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
CREATE INDEX IF NOT EXISTS idx_sessions_reflected ON sessions(reflected);
"""

# Create unique index separately (IF NOT EXISTS doesn't work well with UNIQUE)
UNIQUE_INDEX = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_improvements_dedupe
ON improvements(content_hash, target_path);
"""


# ==============================================================================
# Database Functions
# ==============================================================================

def get_connection() -> sqlite3.Connection:
    """Get database connection with proper settings."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=SQLITE_TIMEOUT / 1000)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Initialize database schema."""
    conn = get_connection()
    conn.executescript(SCHEMA)
    try:
        conn.executescript(UNIQUE_INDEX)
    except sqlite3.OperationalError:
        pass  # Index already exists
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
                            message_count, tool_count, tools_used)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            transcript_path = excluded.transcript_path,
            message_count = excluded.message_count,
            tool_count = excluded.tool_count,
            tools_used = excluded.tools_used
    """, (
        session_id,
        project_id,
        transcript_path,
        stats.get("started_at"),
        stats.get("ended_at"),
        stats.get("message_count", 0),
        stats.get("tool_count", 0),
        json.dumps(stats.get("tools_used", []))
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
                confidence, target_type, target_path, rationale, content_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            session_id,
            project_id,
            improvement["type"],
            improvement["title"],
            improvement.get("description"),
            improvement["content"],
            improvement["confidence"],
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
    """Get single improvement by id."""
    cursor = conn.execute("SELECT * FROM improvements WHERE id = ?", (improvement_id,))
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
    """Get sessions that haven't been reflected yet."""
    cursor = conn.execute("""
        SELECT s.*, p.path as project_path, p.name as project_name
        FROM sessions s
        LEFT JOIN projects p ON s.project_id = p.id
        WHERE s.reflected = 0
        ORDER BY s.ended_at DESC
        LIMIT ?
    """, (limit,))
    return [dict(row) for row in cursor.fetchall()]


def mark_session_reflected(conn: sqlite3.Connection, session_id: str) -> None:
    """Mark session as reflected."""
    conn.execute("UPDATE sessions SET reflected = 1 WHERE id = ?", (session_id,))
    conn.commit()


# ==============================================================================
# Transcript Parsing
# ==============================================================================

def parse_transcript(path: str) -> dict:
    """Parse JSONL transcript and extract stats."""
    tools = set()
    tool_count = 0
    message_count = 0
    started_at = None
    ended_at = None

    try:
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                ts = entry.get("timestamp")
                if started_at is None:
                    started_at = ts
                ended_at = ts

                entry_type = entry.get("type")
                if entry_type == "user":
                    message_count += 1
                elif entry_type == "tool_use":
                    tool_count += 1
                    tool_name = entry.get("tool_name")
                    if tool_name:
                        tools.add(tool_name)
    except FileNotFoundError:
        pass

    return {
        "message_count": message_count,
        "tool_count": tool_count,
        "tools_used": sorted(tools),
        "started_at": started_at,
        "ended_at": ended_at,
    }


# ==============================================================================
# Lock File Management
# ==============================================================================

def acquire_lock(timeout: int = LOCK_TIMEOUT) -> bool:
    """Try to acquire lock file. Returns True if successful."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    start = time.time()

    while time.time() - start < timeout:
        try:
            # Try to create lock file exclusively
            fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            # Check if lock is stale (older than 5 minutes)
            try:
                mtime = LOCK_PATH.stat().st_mtime
                if time.time() - mtime > 300:  # 5 minutes
                    LOCK_PATH.unlink()
                    continue
            except FileNotFoundError:
                continue
            time.sleep(0.5)

    return False


def release_lock():
    """Release lock file."""
    try:
        LOCK_PATH.unlink()
    except FileNotFoundError:
        pass


# ==============================================================================
# Notification
# ==============================================================================

def notify(title: str, message: str, url: str = None):
    """Send platform-specific notification."""
    system = platform.system()

    try:
        if system == "Darwin":
            script = f'display notification "{message}" with title "{title}"'
            subprocess.run(["osascript", "-e", script], capture_output=True, timeout=5)
        elif system == "Linux":
            subprocess.run(["notify-send", title, message], capture_output=True, timeout=5)
    except Exception:
        pass

    # Always log as fallback
    log_message(f"{title}: {message}" + (f" - {url}" if url else ""))


def log_message(message: str):
    """Log message to reflection log file."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a") as f:
        f.write(f"{datetime.now().isoformat()} - {message}\n")


# ==============================================================================
# Apply Logic
# ==============================================================================

def validate_target_path(path: str, project_path: str = None) -> bool:
    """Ensure path is within allowed locations."""
    try:
        resolved = Path(path).expanduser().resolve()
        allowed = [Path.home() / ".claude"]
        if project_path:
            allowed.append(Path(project_path).resolve())

        return any(
            resolved == a or str(resolved).startswith(str(a) + os.sep)
            for a in allowed
        )
    except Exception:
        return False


def backup_file(path: Path) -> Path:
    """Backup file before modification. Returns backup path."""
    if not path.exists():
        return None

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = path.with_suffix(f".bak.{timestamp}{path.suffix}")
    shutil.copy2(path, backup_path)
    return backup_path


def apply_improvement(conn: sqlite3.Connection, improvement_id: int) -> tuple:
    """
    Apply improvement to target file.
    Returns (success: bool, message: str)
    """
    imp = get_improvement(conn, improvement_id)
    if not imp:
        return False, "Improvement not found"

    if imp["status"] != "pending":
        return False, f"Improvement is already {imp['status']}"

    target_path = imp.get("target_path")
    if not target_path:
        return False, "No target path specified"

    # Expand and validate path
    target = Path(target_path).expanduser()

    # Get project path from session if available
    project_path = None
    if imp.get("session_id"):
        cursor = conn.execute("""
            SELECT p.path FROM sessions s
            JOIN projects p ON s.project_id = p.id
            WHERE s.id = ?
        """, (imp["session_id"],))
        row = cursor.fetchone()
        if row:
            project_path = row["path"]

    if not validate_target_path(str(target), project_path):
        return False, f"Target path not allowed: {target}"

    content = imp["content"]
    target_type = imp.get("target_type", "")

    try:
        # Create parent directories
        target.parent.mkdir(parents=True, exist_ok=True)

        # Different handling based on target type
        if target_type in ("module", "project_agents", "module_readme", "project_readme"):
            # Append with idempotent marker
            marker = f"<!-- reflection:{improvement_id} -->"

            if target.exists():
                existing = target.read_text()
                if marker in existing:
                    return False, "Already applied (marker found)"
                backup_file(target)
                new_content = existing.rstrip() + f"\n\n{marker}\n{content}\n"
            else:
                new_content = f"{marker}\n{content}\n"

            target.write_text(new_content)

        elif target_type == "hook":
            # Hooks: append or wrap to preserve existing
            marker = f"# reflection:{improvement_id}"

            if target.exists():
                existing = target.read_text()
                if marker in existing:
                    return False, "Already applied (marker found)"
                backup_file(target)
                new_content = existing.rstrip() + f"\n\n{marker}\n{content}\n"
            else:
                new_content = f"#!/usr/bin/env bash\n{marker}\n{content}\n"

            target.write_text(new_content)
            target.chmod(0o755)

        else:
            # Skills, commands, scripts: overwrite (with backup)
            if target.exists():
                backup_file(target)

            target.write_text(content)

            # Make scripts executable
            if target_type in ("agent_script", "user_script", "global_script"):
                target.chmod(0o755)

        # Update status
        update_improvement_status(conn, improvement_id, "applied")
        return True, f"Applied to {target}"

    except Exception as e:
        return False, f"Error applying: {e}"


# ==============================================================================
# Reflection Prompt
# ==============================================================================

REFLECTION_PROMPT = """Analyze this Claude Code session and identify improvements.

Session ID: {session_id}
Project: {project_path}
Tools used: {tools_json}
Messages: {message_count}
Tool calls: {tool_count}

Classify improvements as:
- process: agentic AI behavior (skills, commands, agent scripts, instructions)
- automation: non-agentic user tooling (user scripts, git hooks)
- knowledge: documentation (READMEs only)

For each improvement, choose the most specific target_type:

PROCESS (agentic):
- module → <project>/<module>/AGENTS.md (module-specific rules)
- project_skill → <project>/.claude/skills/*.md (behavior pattern)
- project_command → <project>/.claude/commands/*.md (user-invoked workflow)
- agent_script → <project>/scripts/* (agent helper)
- project_agents → <project>/AGENTS.md (project-wide rules, LAST RESORT)

KNOWLEDGE (documentation):
- module_readme → <project>/<module>/README.md (module details)
- project_readme → <project>/README.md (architecture)

AUTOMATION (non-agentic):
- user_script → <project>/scripts/* (user tooling)
- hook → <project>/.git/hooks/* (git hook)

Output JSON only:
{{"improvements": [
  {{"type": "...", "title": "...", "description": "...", "confidence": "high|medium|low",
    "target_type": "...", "target_path": "...", "content": "...", "rationale": "..."}}
]}}
"""


def run_claude_reflect(session: dict) -> dict:
    """Run Claude CLI to analyze session and return improvements."""
    prompt = REFLECTION_PROMPT.format(
        session_id=session.get("id", "unknown"),
        project_path=session.get("project_path", "unknown"),
        tools_json=session.get("tools_used", "[]"),
        message_count=session.get("message_count", 0),
        tool_count=session.get("tool_count", 0),
    )

    try:
        result = subprocess.run(
            ["claude", "-p", prompt, "--output-format", "json"],
            capture_output=True,
            text=True,
            timeout=120
        )

        if result.returncode != 0:
            log_message(f"Claude CLI error: {result.stderr}")
            return {"improvements": []}

        # Try to parse JSON from output
        output = result.stdout.strip()

        # Handle potential markdown wrapping
        if "```json" in output:
            match = re.search(r"```json\s*(.*?)\s*```", output, re.DOTALL)
            if match:
                output = match.group(1)
        elif "```" in output:
            match = re.search(r"```\s*(.*?)\s*```", output, re.DOTALL)
            if match:
                output = match.group(1)

        return json.loads(output)

    except subprocess.TimeoutExpired:
        log_message("Claude CLI timeout")
        return {"improvements": []}
    except json.JSONDecodeError as e:
        log_message(f"JSON parse error: {e}")
        return {"improvements": []}
    except FileNotFoundError:
        log_message("Claude CLI not found")
        return {"improvements": []}
    except Exception as e:
        log_message(f"Reflect error: {e}")
        return {"improvements": []}


# ==============================================================================
# Web Server
# ==============================================================================

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Reflect - Improvements</title>
    <style>
        :root {
            --bg: #1a1a2e;
            --surface: #16213e;
            --primary: #0f3460;
            --accent: #e94560;
            --text: #eaeaea;
            --text-dim: #888;
            --success: #4ecca3;
            --warning: #ffc107;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: var(--bg);
            color: var(--text);
            line-height: 1.6;
            padding: 20px;
        }
        .container { max-width: 1000px; margin: 0 auto; }
        h1 { margin-bottom: 20px; color: var(--accent); }
        .tabs {
            display: flex;
            gap: 10px;
            margin-bottom: 20px;
            border-bottom: 1px solid var(--primary);
            padding-bottom: 10px;
        }
        .tab {
            padding: 8px 16px;
            background: var(--surface);
            border: none;
            color: var(--text);
            cursor: pointer;
            border-radius: 4px;
            transition: background 0.2s;
        }
        .tab:hover, .tab.active { background: var(--primary); }
        .card {
            background: var(--surface);
            border-radius: 8px;
            padding: 16px;
            margin-bottom: 12px;
            border-left: 4px solid var(--accent);
        }
        .card.process { border-left-color: var(--accent); }
        .card.automation { border-left-color: var(--success); }
        .card.knowledge { border-left-color: var(--warning); }
        .card-header {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            margin-bottom: 8px;
        }
        .card-title { font-size: 1.1em; font-weight: 600; }
        .badge {
            font-size: 0.75em;
            padding: 2px 8px;
            border-radius: 12px;
            background: var(--primary);
        }
        .badge.high { background: var(--accent); }
        .badge.medium { background: var(--warning); color: #000; }
        .badge.low { background: var(--text-dim); }
        .card-meta { color: var(--text-dim); font-size: 0.85em; margin-bottom: 8px; }
        .card-content {
            background: var(--bg);
            padding: 12px;
            border-radius: 4px;
            font-family: monospace;
            font-size: 0.85em;
            white-space: pre-wrap;
            max-height: 200px;
            overflow-y: auto;
            margin: 12px 0;
        }
        .card-actions {
            display: flex;
            gap: 8px;
            margin-top: 12px;
        }
        .btn {
            padding: 8px 16px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            font-size: 0.9em;
            transition: opacity 0.2s;
        }
        .btn:hover { opacity: 0.8; }
        .btn-apply { background: var(--success); color: #000; }
        .btn-reject { background: var(--accent); color: #fff; }
        .btn-postpone { background: var(--text-dim); color: #fff; }
        .empty {
            text-align: center;
            padding: 40px;
            color: var(--text-dim);
        }
        .toast {
            position: fixed;
            bottom: 20px;
            right: 20px;
            padding: 12px 24px;
            border-radius: 4px;
            background: var(--success);
            color: #000;
            display: none;
        }
        .toast.error { background: var(--accent); color: #fff; }
    </style>
</head>
<body>
    <div class="container">
        <h1>Reflect</h1>
        <div class="tabs">
            <button class="tab active" data-status="pending">Pending</button>
            <button class="tab" data-status="applied">Applied</button>
            <button class="tab" data-status="rejected">Rejected</button>
            <button class="tab" data-status="postponed">Postponed</button>
            <button class="tab" data-status="">All</button>
        </div>
        <div id="improvements"></div>
    </div>
    <div id="toast" class="toast"></div>

    <script>
        let currentStatus = 'pending';

        async function loadImprovements(status) {
            currentStatus = status;
            document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
            document.querySelector(`.tab[data-status="${status}"]`).classList.add('active');

            const url = status ? `/api/list?status=${status}` : '/api/list';
            const res = await fetch(url);
            const data = await res.json();

            const container = document.getElementById('improvements');
            if (data.length === 0) {
                container.innerHTML = '<div class="empty">No improvements found</div>';
                return;
            }

            container.innerHTML = data.map(imp => `
                <div class="card ${imp.type}">
                    <div class="card-header">
                        <span class="card-title">${escapeHtml(imp.title)}</span>
                        <span class="badge ${imp.confidence}">${imp.confidence}</span>
                    </div>
                    <div class="card-meta">
                        <span>${imp.type}</span> ·
                        <span>${imp.target_type || 'unknown'}</span> ·
                        <span>${imp.status}</span>
                    </div>
                    ${imp.description ? `<p>${escapeHtml(imp.description)}</p>` : ''}
                    <div class="card-content">${escapeHtml(imp.content)}</div>
                    ${imp.target_path ? `<div class="card-meta">Target: ${escapeHtml(imp.target_path)}</div>` : ''}
                    ${imp.status === 'pending' ? `
                        <div class="card-actions">
                            <button class="btn btn-apply" onclick="action(${imp.id}, 'apply')">Apply</button>
                            <button class="btn btn-postpone" onclick="action(${imp.id}, 'postpone')">Postpone</button>
                            <button class="btn btn-reject" onclick="action(${imp.id}, 'reject')">Reject</button>
                        </div>
                    ` : ''}
                </div>
            `).join('');
        }

        async function action(id, act) {
            const res = await fetch(`/api/${act}/${id}`, { method: 'POST' });
            const data = await res.json();

            const toast = document.getElementById('toast');
            toast.textContent = data.message;
            toast.className = 'toast' + (data.success ? '' : ' error');
            toast.style.display = 'block';
            setTimeout(() => toast.style.display = 'none', 3000);

            loadImprovements(currentStatus);
        }

        function escapeHtml(text) {
            if (!text) return '';
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }

        document.querySelectorAll('.tab').forEach(tab => {
            tab.addEventListener('click', () => loadImprovements(tab.dataset.status));
        });

        loadImprovements('pending');
    </script>
</body>
</html>
"""


class ReflectionHandler(BaseHTTPRequestHandler):
    """HTTP request handler for web UI."""

    def log_message(self, format, *args):
        """Suppress default logging."""
        pass

    def send_json(self, data, status=200):
        """Send JSON response."""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def send_html(self, html, status=200):
        """Send HTML response."""
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode())

    def do_GET(self):
        """Handle GET requests."""
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/":
            self.send_html(HTML_TEMPLATE)
        elif path == "/api/list":
            status = query.get("status", [None])[0]
            conn = get_connection()
            improvements = get_improvements(conn, status)
            conn.close()
            self.send_json(improvements)
        elif path.startswith("/api/show/"):
            try:
                imp_id = int(path.split("/")[-1])
                conn = get_connection()
                imp = get_improvement(conn, imp_id)
                conn.close()
                if imp:
                    self.send_json(imp)
                else:
                    self.send_json({"error": "Not found"}, 404)
            except ValueError:
                self.send_json({"error": "Invalid ID"}, 400)
        else:
            self.send_json({"error": "Not found"}, 404)

    def do_POST(self):
        """Handle POST requests."""
        parsed = urlparse(self.path)
        path = parsed.path

        # Parse ID from path
        parts = path.split("/")
        if len(parts) < 4:
            self.send_json({"error": "Invalid path"}, 400)
            return

        action = parts[2]
        try:
            imp_id = int(parts[3])
        except (ValueError, IndexError):
            self.send_json({"error": "Invalid ID"}, 400)
            return

        conn = get_connection()

        if action == "apply":
            success, message = apply_improvement(conn, imp_id)
            self.send_json({"success": success, "message": message})
        elif action == "reject":
            # Read body for reason
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode() if content_length else ""
            reason = None
            if body:
                try:
                    data = json.loads(body)
                    reason = data.get("reason")
                except json.JSONDecodeError:
                    reason = body

            success = update_improvement_status(conn, imp_id, "rejected", reason)
            self.send_json({"success": success, "message": "Rejected" if success else "Failed"})
        elif action == "postpone":
            success = update_improvement_status(conn, imp_id, "postponed")
            self.send_json({"success": success, "message": "Postponed" if success else "Failed"})
        else:
            self.send_json({"error": "Unknown action"}, 400)

        conn.close()


def is_port_in_use(port: int) -> bool:
    """Check if port is already in use."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


# ==============================================================================
# CLI Commands
# ==============================================================================

def cmd_install(args):
    """Initialize database and directories."""
    print("Initializing reflect...")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    init_db()
    print(f"✓ Database created at {DB_PATH}")
    print("✓ Ready to use")


def cmd_log(args):
    """Log session from transcript."""
    transcript = args.transcript
    session_id = args.session_id
    project = args.project

    if not transcript or not Path(transcript).exists():
        print(f"Transcript not found: {transcript}", file=sys.stderr)
        return 1

    stats = parse_transcript(transcript)

    conn = get_connection()
    project_id = get_or_create_project(conn, project) if project else None
    insert_session(conn, session_id, project_id, transcript, stats)
    conn.close()

    print(f"Logged session {session_id}: {stats['message_count']} messages, {stats['tool_count']} tools")
    return 0


def cmd_hook_entry(args):
    """Entry point for session-end hook. Reads JSON from stdin."""
    try:
        input_data = sys.stdin.read()
        data = json.loads(input_data)
    except json.JSONDecodeError:
        print("Invalid JSON input", file=sys.stderr)
        return 1

    transcript = data.get("transcript_path")
    session_id = data.get("session_id")
    project = data.get("cwd")

    if not transcript or not Path(transcript).exists():
        return 0  # Silent exit if no transcript

    # Check transcript has enough content
    try:
        with open(transcript) as f:
            line_count = sum(1 for _ in f)
        if line_count < 5:
            return 0  # Too short, skip
    except Exception:
        return 0

    # Phase 1: Log session (synchronous)
    stats = parse_transcript(transcript)
    conn = get_connection()
    project_id = get_or_create_project(conn, project) if project else None
    insert_session(conn, session_id, project_id, transcript, stats)
    conn.close()

    # Phase 2: Spawn reflect in background
    script_path = Path(__file__).resolve()
    subprocess.Popen(
        [sys.executable, str(script_path), "reflect", "--session-id", session_id],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True
    )

    return 0


def cmd_reflect(args):
    """Run reflection analysis on session(s)."""
    if not acquire_lock():
        print("Another reflect process is running", file=sys.stderr)
        return 1

    try:
        conn = get_connection()

        if args.session_id:
            # Reflect on specific session
            cursor = conn.execute("""
                SELECT s.*, p.path as project_path
                FROM sessions s
                LEFT JOIN projects p ON s.project_id = p.id
                WHERE s.id = ?
            """, (args.session_id,))
            sessions = [dict(row) for row in cursor.fetchall()]
        elif args.all:
            # Reflect on all unreflected sessions
            sessions = get_unreflected_sessions(conn)
        else:
            print("Specify --session-id or --all", file=sys.stderr)
            return 1

        if not sessions:
            print("No sessions to reflect on")
            return 0

        total_improvements = 0

        for session in sessions:
            print(f"Analyzing session {session['id']}...")
            result = run_claude_reflect(session)

            improvements = result.get("improvements", [])
            for imp in improvements:
                imp_id = insert_improvement(
                    conn, imp,
                    session_id=session["id"],
                    project_id=session.get("project_id")
                )
                if imp_id > 0:
                    total_improvements += 1
                    print(f"  + {imp['title']} ({imp['type']})")

            mark_session_reflected(conn, session["id"])

        conn.close()

        if total_improvements > 0:
            url = f"http://localhost:{DEFAULT_PORT}"
            if is_port_in_use(DEFAULT_PORT):
                notify("Reflect", f"{total_improvements} new improvements", url)
            else:
                log_message(f"{total_improvements} new improvements. Run 'reflection.py serve' to review.")

        print(f"\n{total_improvements} improvements added")
        return 0

    finally:
        release_lock()


def cmd_add(args):
    """Add improvements from JSON."""
    try:
        data = json.loads(args.json)
    except json.JSONDecodeError as e:
        print(f"Invalid JSON: {e}", file=sys.stderr)
        return 1

    improvements = data.get("improvements", [data] if "type" in data else [])

    conn = get_connection()
    added = 0
    for imp in improvements:
        imp_id = insert_improvement(conn, imp)
        if imp_id > 0:
            added += 1
            print(f"Added: {imp.get('title', 'Untitled')} (id={imp_id})")
    conn.close()

    print(f"\n{added} improvements added")
    return 0


def cmd_list(args):
    """List improvements."""
    conn = get_connection()
    improvements = get_improvements(conn, args.status)
    conn.close()

    if not improvements:
        print("No improvements found")
        return 0

    for imp in improvements:
        status_icon = {"pending": "○", "applied": "✓", "rejected": "✗", "postponed": "◑"}.get(imp["status"], "?")
        print(f"{status_icon} [{imp['id']}] {imp['title']}")
        print(f"   {imp['type']} | {imp['confidence']} | {imp['target_type'] or 'unknown'}")

    return 0


def cmd_show(args):
    """Show improvement details."""
    conn = get_connection()
    imp = get_improvement(conn, args.id)
    conn.close()

    if not imp:
        print(f"Improvement {args.id} not found", file=sys.stderr)
        return 1

    print(f"ID: {imp['id']}")
    print(f"Title: {imp['title']}")
    print(f"Type: {imp['type']}")
    print(f"Confidence: {imp['confidence']}")
    print(f"Status: {imp['status']}")
    print(f"Target: {imp['target_type']} → {imp['target_path']}")
    print(f"\nDescription: {imp['description'] or 'N/A'}")
    print(f"\nRationale: {imp['rationale'] or 'N/A'}")
    print(f"\nContent:\n{'-' * 40}\n{imp['content']}\n{'-' * 40}")

    return 0


def cmd_apply(args):
    """Apply an improvement."""
    conn = get_connection()
    success, message = apply_improvement(conn, args.id)
    conn.close()

    if success:
        print(f"✓ {message}")
        return 0
    else:
        print(f"✗ {message}", file=sys.stderr)
        return 1


def cmd_reject(args):
    """Reject an improvement."""
    conn = get_connection()
    success = update_improvement_status(conn, args.id, "rejected", args.reason)
    conn.close()

    if success:
        print(f"✓ Rejected improvement {args.id}")
        return 0
    else:
        print(f"✗ Failed to reject improvement {args.id}", file=sys.stderr)
        return 1


def cmd_postpone(args):
    """Postpone an improvement."""
    conn = get_connection()
    success = update_improvement_status(conn, args.id, "postponed")
    conn.close()

    if success:
        print(f"✓ Postponed improvement {args.id}")
        return 0
    else:
        print(f"✗ Failed to postpone improvement {args.id}", file=sys.stderr)
        return 1


def cmd_serve(args):
    """Start web UI server."""
    port = args.port or DEFAULT_PORT

    if is_port_in_use(port):
        print(f"Port {port} is already in use", file=sys.stderr)
        return 1

    # Ensure DB exists
    init_db()

    server = HTTPServer(("127.0.0.1", port), ReflectionHandler)
    print(f"Reflect web UI running at http://localhost:{port}")
    print("Press Ctrl+C to stop")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...")
        server.shutdown()

    return 0


# ==============================================================================
# Main Entry
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Reflect - Claude Code Session Reflection System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument("--version", action="version", version=f"reflect {VERSION}")

    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # install
    subparsers.add_parser("install", help="Initialize database")

    # log
    p_log = subparsers.add_parser("log", help="Log session from transcript")
    p_log.add_argument("--transcript", required=True, help="Path to transcript file")
    p_log.add_argument("--session-id", required=True, help="Session ID")
    p_log.add_argument("--project", help="Project path")

    # hook-entry
    subparsers.add_parser("hook-entry", help="Hook entry point (reads stdin)")

    # reflect
    p_reflect = subparsers.add_parser("reflect", help="Run reflection analysis")
    p_reflect.add_argument("--session-id", help="Specific session to reflect on")
    p_reflect.add_argument("--all", action="store_true", help="Reflect on all unreflected sessions")

    # add
    p_add = subparsers.add_parser("add", help="Add improvements from JSON")
    p_add.add_argument("--json", required=True, help="JSON string with improvements")

    # list
    p_list = subparsers.add_parser("list", help="List improvements")
    p_list.add_argument("--status", choices=["pending", "applied", "rejected", "postponed"],
                        help="Filter by status")

    # show
    p_show = subparsers.add_parser("show", help="Show improvement details")
    p_show.add_argument("id", type=int, help="Improvement ID")

    # apply
    p_apply = subparsers.add_parser("apply", help="Apply an improvement")
    p_apply.add_argument("id", type=int, help="Improvement ID")

    # reject
    p_reject = subparsers.add_parser("reject", help="Reject an improvement")
    p_reject.add_argument("id", type=int, help="Improvement ID")
    p_reject.add_argument("reason", nargs="?", help="Rejection reason")

    # postpone
    p_postpone = subparsers.add_parser("postpone", help="Postpone an improvement")
    p_postpone.add_argument("id", type=int, help="Improvement ID")

    # serve
    p_serve = subparsers.add_parser("serve", help="Start web UI server")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port (default: {DEFAULT_PORT})")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 0

    commands = {
        "install": cmd_install,
        "log": cmd_log,
        "hook-entry": cmd_hook_entry,
        "reflect": cmd_reflect,
        "add": cmd_add,
        "list": cmd_list,
        "show": cmd_show,
        "apply": cmd_apply,
        "reject": cmd_reject,
        "postpone": cmd_postpone,
        "serve": cmd_serve,
    }

    return commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main() or 0)
