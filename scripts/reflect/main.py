import argparse
import sys
import json
import subprocess
from pathlib import Path
from http.server import HTTPServer

from .config import VERSION, DEFAULT_PORT, DB_PATH, DATA_DIR
from .database import (
    init_db, get_connection, get_or_create_project,
    insert_session, get_unreflected_sessions, mark_session_reflected,
    insert_improvement, get_improvements, get_improvement,
    update_improvement_status
)
from .parser import parse_transcript
from .utils import acquire_lock, release_lock, log_message, notify
from .analyzer import run_claude_reflect
from .improver import apply_improvement, export_improvement
from .server import ReflectionHandler, is_port_in_use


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
    # We call the main wrapper script here (scripts/reflection.py)
    # The current file is scripts/reflect/main.py.
    # The wrapper is at scripts/reflection.py (parent dir of package).
    # We can infer it or assume standard location.
    
    # Using sys.argv[0] is usually the script invoked. If we run via `python3 -m reflect.main` it might differ.
    # But usually it is called via the wrapper. Let's make it robust.
    
    wrapper_path = Path(__file__).parent.parent / "reflection.py"
    
    subprocess.Popen(
        [sys.executable, str(wrapper_path), "reflect", "--session-id", session_id],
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

        def on_improvement(conn, imp, session):
            """Callback: each specialist submits its own improvements."""
            nonlocal total_improvements
            imp_id = insert_improvement(
                conn, imp,
                session_id=session["id"],
                project_id=session.get("project_id")
            )
            if imp_id > 0:
                total_improvements += 1
                print(f"  + {imp['title']} ({imp['type']})")

        for session in sessions:
            print(f"Analyzing session {session['id']}...")
            use_specialists = not getattr(args, 'legacy', False)

            if use_specialists:
                # Specialists submit their own improvements via callback
                run_claude_reflect(
                    session,
                    use_specialists=True,
                    conn=conn,
                    on_improvement=on_improvement,
                )
            else:
                # Legacy mode: collect and insert
                result = run_claude_reflect(session, use_specialists=False)
                for imp in result.get("improvements", []):
                    on_improvement(conn, imp, session)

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


def cmd_export(args):
    """Export an improvement."""
    conn = get_connection()
    success, message, filepath = export_improvement(conn, args.id)
    conn.close()

    if success:
        print(f"✓ {message}: {filepath}")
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
    p_reflect.add_argument("--legacy", action="store_true", help="Use legacy single-prompt analysis")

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
        "export": cmd_export,
        "reject": cmd_reject,
        "postpone": cmd_postpone,
        "serve": cmd_serve,
    }

    return commands[args.command](args)
