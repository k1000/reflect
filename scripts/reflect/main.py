import argparse
import sys
import json
import subprocess
import time
from pathlib import Path

from .config import VERSION, DB_PATH, DATA_DIR
from .database import (
    init_db, get_connection, db_connection, get_or_create_project,
    insert_session, get_unreflected_sessions, mark_session_reflected,
    claim_session_for_processing, reset_stale_processing_sessions,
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

    # Validate transcript path exists
    if not transcript:
        log_message("Hook called with no transcript_path")
        return 0  # Silent exit - not an error, just incomplete data

    # Brief delay to allow transcript file to be written
    time.sleep(0.5)

    transcript_path = Path(transcript)
    if not transcript_path.exists():
        log_message(f"Transcript file not found: {transcript}")
        log_message(f"Session ID: {session_id}, Project: {project}")
        # Check if parent directory exists to diagnose path encoding issues
        if transcript_path.parent.exists():
            log_message(f"Parent directory exists, file may not be written yet")
        else:
            log_message(f"Parent directory missing: {transcript_path.parent}")
        return 0  # Exit gracefully - file might not be written yet

    # Check transcript has enough content
    try:
        with open(transcript) as f:
            line_count = sum(1 for _ in f)
        if line_count < 5:
            log_message(f"Transcript too short ({line_count} lines), skipping")
            return 0
    except Exception as e:
        log_message(f"Error reading transcript {transcript}: {e}")
        return 0

    # Phase 1: Log session (synchronous)
    stats = parse_transcript(transcript)

    # Check if this is a reflection session (skip entirely if so)
    with db_connection() as conn:
        known_ids = get_all_session_ids(conn, status="reflected")
        if is_reflection_session(transcript, known_ids):
            log_message(f"Skipping reflection session: {session_id}")
            return 0

        # Log ALL sessions first (for analytics and debugging)
        project_id = get_or_create_project(conn, project) if project else None
        insert_session(conn, session_id, project_id, transcript, stats)

    # Check if session has enough content for meaningful reflection
    if not is_session_eligible_for_reflection(stats['message_count'], stats['tool_count']):
        log_message(f"Session logged but skipped for reflection: {stats['message_count']} messages, {stats['tool_count']} tools")
        return 0

    # Phase 2: Spawn reflect in background
    wrapper_path = Path(__file__).parent.parent / "reflection.py"
    debug_log_path = DATA_DIR / "reflect-debug.log"

    # Open without context manager - subprocess inherits file descriptor
    debug_log = open(debug_log_path, "a")
    subprocess.Popen(
        [sys.executable, str(wrapper_path), "reflect", "--session-id", session_id],
        stdout=debug_log,
        stderr=subprocess.STDOUT,
        start_new_session=True
    )

    return 0


def cmd_reflect(args):
    """Run reflection analysis on session(s)."""
    with db_connection() as conn:
        # Reset any stale sessions stuck in 'processing' (e.g., after crash)
        stale_count = reset_stale_processing_sessions(conn)
        if stale_count:
            print(f"Reset {stale_count} stale processing session(s)")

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

        for session in sessions:
            # Try to claim this session for processing (prevents duplicates)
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
    }

    return commands[args.command](args)
