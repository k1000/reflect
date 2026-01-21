import re
import sqlite3
from datetime import datetime
from pathlib import Path
from .utils import validate_target_path, backup_file, resolve_target_path
from .database import get_improvement, update_improvement_status


def _get_marker(improvement_id: int, target_type: str) -> str:
    """Generate idempotent marker for improvement tracking."""
    if target_type in ("module", "project_agents", "module_readme", "project_readme"):
        return f"<!-- reflection:{improvement_id} -->"
    elif target_type == "hook":
        return f"# reflection:{improvement_id}"
    return None


def _append_with_marker(target: Path, content: str, marker: str,
                        new_file_prefix: str = "") -> tuple:
    """Append content with idempotent marker.

    Returns (success: bool, error_message: str or None)
    """
    if target.exists():
        existing = target.read_text()
        if marker in existing:
            return False, "Already applied (marker found)"
        backup_file(target)
        new_content = existing.rstrip() + f"\n\n{marker}\n{content}\n"
    else:
        new_content = f"{new_file_prefix}{marker}\n{content}\n"

    target.write_text(new_content)
    return True, None


def apply_improvement(conn: sqlite3.Connection, improvement_id: int) -> tuple:
    """Apply improvement to target file. Returns (success: bool, message: str)"""
    imp = get_improvement(conn, improvement_id)
    if not imp:
        return False, "Improvement not found"
    if imp["status"] != "pending":
        return False, f"Improvement is already {imp['status']}"
    if not (target_path := imp.get("target_path")):
        return False, "No target path specified"

    project_path = imp.get("project_path")
    if not (target := resolve_target_path(target_path, project_path)):
        return False, "Relative target path requires project path"
    if not validate_target_path(str(target), project_path):
        return False, f"Target path not allowed: {target}"

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        content = imp["content"]
        target_type = imp.get("target_type", "")

        # Append with marker for documentation types and hooks
        if marker := _get_marker(improvement_id, target_type):
            new_file_prefix = "#!/usr/bin/env bash\n" if target_type == "hook" else ""
            success, error = _append_with_marker(target, content, marker, new_file_prefix)
            if not success:
                return False, error
            if target_type == "hook":
                target.chmod(0o755)
        else:
            # Overwrite with backup for skills/commands/scripts
            if target.exists():
                backup_file(target)
            target.write_text(content)
            if target_type in ("agent_script", "user_script", "global_script"):
                target.chmod(0o755)

        update_improvement_status(conn, improvement_id, "applied")
        return True, f"Applied to {target}"
    except Exception as e:
        return False, f"Error applying: {e}"


def export_improvement(conn: sqlite3.Connection, improvement_id: int) -> tuple:
    """Export improvement to /reflections directory. Returns (success, message, filepath)"""
    imp = get_improvement(conn, improvement_id)
    if not imp:
        return False, "Improvement not found", None
    if not (project_path := imp.get("project_path")):
        return False, "Project path not found", None

    # Build filename: YYYY-MM-DD_[aut,doc,proc]_title.md
    type_codes = {"automation": "aut", "knowledge": "doc", "process": "proc"}
    type_code = type_codes.get(imp['type'], imp['type'][:3])
    title_slug = re.sub(r'[^a-z0-9]+', '-', imp['title'].lower()).strip('-')[:40]
    filename = f"{datetime.now().strftime('%Y-%m-%d')}_{type_code}_{title_slug}.md"

    # Build content with YAML frontmatter
    content = f"""---
id: {imp['id']}
type: {imp['type']}
confidence: {imp['confidence']}
status: {imp['status']}
target_type: {imp.get('target_type') or 'null'}
target_path: {imp.get('target_path') or 'null'}
session_id: {imp.get('session_id') or 'null'}
created_at: {imp.get('created_at') or 'null'}
---

# {imp['title']}
"""

    if imp.get('description'):
        content += f"\n## Description\n\n{imp['description']}\n"
    if imp.get('rationale'):
        content += f"\n## Rationale\n\n{imp['rationale']}\n"

    content += f"\n## Content\n\n```\n{imp['content']}\n```\n"

    try:
        if not Path(project_path).exists():
            return False, f"Project path does not exist: {project_path}", None

        reflections_dir = Path(project_path) / "reflections"
        reflections_dir.mkdir(parents=True, exist_ok=True)
        filepath = reflections_dir / filename
        filepath.write_text(content)
        return True, "Exported successfully", str(filepath)
    except Exception as e:
        return False, f"Error exporting: {e}", None
