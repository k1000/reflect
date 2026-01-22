#!/usr/bin/env python3
"""
Save reflection improvement to database and create file.

Usage:
    python3 save_reflection.py --json '{"type":"process","title":"...","content":"...",...}'

Specialists call via Bash:
    Bash(python3 ~/.claude/scripts/save_reflection.py --json '...')
"""

import argparse
import json
import sys
import re
from datetime import datetime
from pathlib import Path

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from reflect.database import db_connection, get_or_create_project, insert_improvement
from reflect.improver import apply_improvement


def create_file(improvement: dict, project_path: str, imp_id: int) -> str:
    """Create markdown file in {project}/dev/reflect/ directory."""
    reflect_dir = Path(project_path) / "dev" / "reflect"
    reflect_dir.mkdir(parents=True, exist_ok=True)

    # Build filename: YYYY-MM-DD_{emoji}{stars}_{slug}.md
    date_str = datetime.now().strftime("%Y-%m-%d")

    type_emoji = {
        "automation": "🤖",
        "knowledge": "📚",
        "process": "⚙️",
    }.get(improvement["type"], "📄")

    confidence_stars = {
        "high": "⭐⭐⭐",
        "medium": "⭐⭐",
        "low": "⭐",
    }.get(improvement["confidence"], "⭐")

    # Create slug from title
    slug = re.sub(r'[^a-z0-9]+', '-', improvement["title"].lower()).strip('-')[:40]

    filename = f"{date_str}_{type_emoji}{confidence_stars}_{slug}.md"
    filepath = reflect_dir / filename

    # Build content
    content = f"""# {improvement['type'].title()}: {improvement['title']}

**Type:** {improvement['type']}
**Mode:** {improvement.get('mode', 'plan')}
**Confidence:** {improvement['confidence']}
**Target Type:** {improvement.get('target_type', 'unknown')}
**Target Path:** {improvement.get('target_path', 'N/A')}

## Description

{improvement.get('description', 'No description provided.')}

## Rationale

{improvement.get('rationale', 'No rationale provided.')}

## Content

```
{improvement['content']}
```
"""

    filepath.write_text(content)
    return str(filepath)


def main():
    parser = argparse.ArgumentParser(description="Save reflection improvement")
    parser.add_argument("--json", required=True, help="JSON improvement data")
    args = parser.parse_args()

    try:
        imp = json.loads(args.json)
    except json.JSONDecodeError as e:
        print(f"Error: Invalid JSON - {e}", file=sys.stderr)
        return 1

    # Validate required fields
    required = ["type", "title", "content", "confidence", "project_path"]
    missing = [f for f in required if f not in imp]
    if missing:
        print(f"Error: Missing required fields: {missing}", file=sys.stderr)
        return 1

    # Validate enum values
    if imp["type"] not in ("automation", "knowledge", "process"):
        print(f"Error: Invalid type '{imp['type']}'. Must be automation|knowledge|process", file=sys.stderr)
        return 1

    if imp["confidence"] not in ("high", "medium", "low"):
        print(f"Error: Invalid confidence '{imp['confidence']}'. Must be high|medium|low", file=sys.stderr)
        return 1

    project_path = imp.pop("project_path")

    with db_connection() as conn:
        project_id = get_or_create_project(conn, project_path)

        imp_id = insert_improvement(
            conn, imp,
            session_id=imp.get("session_id"),
            project_id=project_id
        )

        if imp_id < 0:
            print("Skipped: Duplicate improvement (already exists)")
            return 0

        filepath = create_file(imp, project_path, imp_id)

        auto_applied = False
        if imp.get("confidence") == "high" and imp.get("mode") == "execute":
            success, msg = apply_improvement(conn, imp_id)
            if success:
                auto_applied = True
                print(f"✓ Auto-applied: {msg}")

    print(f"Saved improvement #{imp_id}: {imp['title']}")
    print(f"File: {filepath}")
    if not auto_applied and imp.get("mode") == "execute":
        print("Note: Set confidence=high for auto-apply")

    return 0


if __name__ == "__main__":
    sys.exit(main())
