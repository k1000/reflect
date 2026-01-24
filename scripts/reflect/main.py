import argparse
import sys
import json
import subprocess
from pathlib import Path

from . import config
from .config import VERSION, DB_PATH, DATA_DIR
from .database import (
    init_db, db_connection, get_or_create_project,
    insert_session, get_unreflected_sessions, mark_session_reflected,
    claim_session_for_processing,
    insert_improvement, get_improvements, get_improvement,
    update_improvement_status, get_all_session_ids
)
from .parser import parse_transcript, is_reflection_session, is_session_eligible_for_reflection
from .utils import log_message
from .analyzer import run_claude_reflect
from .improver import apply_improvement, export_improvement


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

    with db_connection() as conn:
        project_id = get_or_create_project(conn, project) if project else None
        insert_session(conn, session_id, project_id, transcript, stats)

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

    # Check if session has enough user interaction for meaningful reflection
    if not is_session_eligible_for_reflection(stats['message_count'], stats['tool_count']):
        log_message(f"Session skipped: {stats['message_count']} messages, {stats['tool_count']} tools")
        return 0

    # Check if this is a reflection session (skip if so)
    with db_connection() as conn:
        known_ids = get_all_session_ids(conn, status="reflected")
        if is_reflection_session(transcript, known_ids):
            return 0  # Silently skip reflection sessions

        project_id = get_or_create_project(conn, project) if project else None
        insert_session(conn, session_id, project_id, transcript, stats)

    # Phase 2: Spawn reflect in background
    wrapper_path = Path(__file__).parent.parent / "reflection.py"
    debug_log = open(config.DATA_DIR / "reflect-debug.log", "a")
    subprocess.Popen(
        [sys.executable, str(wrapper_path), "reflect", "--session-id", session_id],
        stdout=debug_log,
        stderr=subprocess.STDOUT,
        start_new_session=True
    )

    return 0


def cmd_reflect(args):
    """Run reflection analysis on session(s).

    Runs classifier agent which spawns specialists via Task tool.
    Specialists write improvements directly using save_reflection.py.
    """
    with db_connection() as conn:
        if args.session_id:
            cursor = conn.execute("""
                SELECT s.*, p.path as project_path
                FROM sessions s
                LEFT JOIN projects p ON s.project_id = p.id
                WHERE s.id = ?
            """, (args.session_id,))
            sessions = [dict(row) for row in cursor.fetchall()]
        elif args.all:
            sessions = get_unreflected_sessions(conn)
        else:
            print("Specify --session-id or --all", file=sys.stderr)
            return 1

        if not sessions:
            print("No sessions to reflect on")
            return 0

        for session in sessions:
            if not claim_session_for_processing(conn, session["id"]):
                print(f"Session {session['id']} already being processed, skipping")
                continue

            print(f"Analyzing session {session['id']}...")
            run_claude_reflect(session)
            mark_session_reflected(conn, session["id"])

    print(f"\nReflection complete for {len(sessions)} session(s)")
    return 0


def cmd_add(args):
    """Add improvements from JSON."""
    try:
        data = json.loads(args.json)
    except json.JSONDecodeError as e:
        print(f"Invalid JSON: {e}", file=sys.stderr)
        return 1

    improvements = data.get("improvements", [data] if "type" in data else [])

    with db_connection() as conn:
        added = 0
        for imp in improvements:
            imp_id = insert_improvement(conn, imp)
            if imp_id > 0:
                added += 1
                print(f"Added: {imp.get('title', 'Untitled')} (id={imp_id})")

    print(f"\n{added} improvements added")
    return 0


def cmd_list(args):
    """List improvements."""
    with db_connection() as conn:
        improvements = get_improvements(conn, args.status)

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
    with db_connection() as conn:
        imp = get_improvement(conn, args.id)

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
    with db_connection() as conn:
        success, message = apply_improvement(conn, args.id)

    if success:
        print(f"✓ {message}")
        return 0
    else:
        print(f"✗ {message}", file=sys.stderr)
        return 1


def cmd_export(args):
    """Export an improvement."""
    with db_connection() as conn:
        success, message, filepath = export_improvement(conn, args.id)

    if success:
        print(f"✓ {message}: {filepath}")
        return 0
    else:
        print(f"✗ {message}", file=sys.stderr)
        return 1


def cmd_reject(args):
    """Reject an improvement."""
    with db_connection() as conn:
        success = update_improvement_status(conn, args.id, "rejected", args.reason)

    if success:
        print(f"✓ Rejected improvement {args.id}")
        return 0
    else:
        print(f"✗ Failed to reject improvement {args.id}", file=sys.stderr)
        return 1


def cmd_postpone(args):
    """Postpone an improvement."""
    with db_connection() as conn:
        success = update_improvement_status(conn, args.id, "postponed")

    if success:
        print(f"✓ Postponed improvement {args.id}")
        return 0
    else:
        print(f"✗ Failed to postpone improvement {args.id}", file=sys.stderr)
        return 1


def cmd_stats(args):
    """Show improvement statistics."""
    with db_connection() as conn:
        cursor = conn.execute("SELECT COUNT(*) FROM improvements")
        total = cursor.fetchone()[0]

        if total == 0:
            print("No improvements found")
            return 0

        print("Reflect Statistics")
        print("=" * 40)
        print(f"Total improvements: {total}\n")

        print("By Status:")
        cursor = conn.execute("""
            SELECT status, COUNT(*) as count
            FROM improvements
            GROUP BY status
            ORDER BY count DESC
        """)
        status_icons = {"pending": "○", "applied": "✓", "rejected": "✗", "postponed": "◑"}
        for row in cursor.fetchall():
            icon = status_icons.get(row[0], "?")
            pct = (row[1] / total) * 100
            print(f"  {icon} {row[0]:10} {row[1]:3} ({pct:.0f}%)")

        print("\nBy Confidence:")
        cursor = conn.execute("""
            SELECT confidence, COUNT(*) as count
            FROM improvements
            GROUP BY confidence
            ORDER BY CASE confidence WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END
        """)
        for row in cursor.fetchall():
            pct = (row[1] / total) * 100
            print(f"  {row[0]:10} {row[1]:3} ({pct:.0f}%)")

        print("\nBy Type:")
        cursor = conn.execute("""
            SELECT type, COUNT(*) as count
            FROM improvements
            GROUP BY type
            ORDER BY count DESC
        """)
        for row in cursor.fetchall():
            pct = (row[1] / total) * 100
            print(f"  {row[0]:12} {row[1]:3} ({pct:.0f}%)")

        cursor = conn.execute("""
            SELECT id, title, rejection_reason
            FROM improvements
            WHERE status = 'rejected'
            ORDER BY resolved_at DESC
            LIMIT 3
        """)
        rejections = cursor.fetchall()
        if rejections:
            print("\nRecent Rejections:")
            for row in rejections:
                reason = row[2] or "no reason"
                print(f"  [{row[0]}] {row[1][:30]}... - {reason}")

        # Session metrics
        cursor = conn.execute("""
            SELECT COUNT(*) as session_count,
                   AVG(context_chars) as avg_context,
                   AVG(estimated_tokens) as avg_tokens,
                   AVG(error_count) as avg_errors,
                   SUM(error_count) as total_errors
            FROM sessions
            WHERE context_chars > 0
        """)
        row = cursor.fetchone()
        if row and row['session_count'] > 0:
            print("\nSession Metrics:")
            print(f"  Sessions tracked:    {row['session_count']}")
            print(f"  Avg context (chars): {int(row['avg_context'] or 0):,}")
            print(f"  Avg tokens (est):    {int(row['avg_tokens'] or 0):,}")
            print(f"  Avg errors/session:  {row['avg_errors'] or 0:.1f}")
            print(f"  Total errors:        {int(row['total_errors'] or 0)}")

    return 0


def main():
    parser = argparse.ArgumentParser(
        description="Reflect - Claude Code Session Reflection System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="See README.md for more details."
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

    # export
    p_export = subparsers.add_parser("export", help="Export an improvement to markdown")
    p_export.add_argument("id", type=int, help="Improvement ID")

    # reject
    p_reject = subparsers.add_parser("reject", help="Reject an improvement")
    p_reject.add_argument("id", type=int, help="Improvement ID")
    p_reject.add_argument("reason", nargs="?", help="Rejection reason")

    # postpone
    p_postpone = subparsers.add_parser("postpone", help="Postpone an improvement")
    p_postpone.add_argument("id", type=int, help="Improvement ID")

    # stats
    subparsers.add_parser("stats", help="Show improvement statistics")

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
        "export": cmd_export,
        "reject": cmd_reject,
        "postpone": cmd_postpone,
        "stats": cmd_stats,
    }

    return commands[args.command](args)
