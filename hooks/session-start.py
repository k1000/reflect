#!/usr/bin/env python3
"""
Session Start Hook - Load Context on Session Begin

Loads previous session context when a new session starts.
Uses the Notification hook type to inject context into the conversation.

Input: JSON from stdin with cwd (current working directory)
Output: Markdown context to stdout (injected into conversation)
"""

import sys
import json
from pathlib import Path

# Add scripts directory to path for reflect imports
scripts_dir = Path(__file__).parent.parent / "scripts"
if str(scripts_dir) not in sys.path:
    sys.path.insert(0, str(scripts_dir))

try:
    from reflect.memory import get_session_context, format_context_for_display
    from reflect.config import DB_PATH
except ImportError:
    # Reflect not installed or not available
    sys.exit(0)


def main():
    try:
        input_data = sys.stdin.read()
        if not input_data.strip():
            return 0

        data = json.loads(input_data)
    except json.JSONDecodeError:
        return 0

    project_path = data.get("cwd")
    if not project_path:
        return 0

    # Check if database exists (reflect installed)
    if not DB_PATH.exists():
        return 0

    # Get context for this project
    try:
        context = get_session_context(project_path)
    except Exception:
        return 0

    # Only output if there's meaningful context
    if not context.get("last_session") and not context.get("recent_files"):
        return 0

    # Format and output context
    output = format_context_for_display(context)
    if output.strip():
        print(output)

    return 0


if __name__ == "__main__":
    sys.exit(main())
