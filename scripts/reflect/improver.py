import os
import sqlite3
from pathlib import Path
from .utils import validate_target_path, backup_file, resolve_target_path
from .database import get_improvement, update_improvement_status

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

    # Get project path from improvement data
    project_path = imp.get("project_path")

    # Resolve relative paths against project root.
    target = resolve_target_path(target_path, project_path)
    if not target:
        return False, "Relative target path requires project path"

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


def export_improvement(conn: sqlite3.Connection, improvement_id: int) -> tuple:
    """
    Export improvement to /reflections directory with dated filename.
    Format: YYYY-MM-DD_[aut,doc,proc]_title.md
    Returns (success: bool, message: str, filepath: str)
    """
    from datetime import datetime
    import re as regex

    imp = get_improvement(conn, improvement_id)
    if not imp:
        return False, "Improvement not found", None

    project_path = imp.get("project_path")
    if not project_path:
        return False, "Project path not found", None

    # Map type to short code
    type_codes = {
        "automation": "aut",
        "knowledge": "doc",
        "process": "proc",
    }
    type_code = type_codes.get(imp['type'], imp['type'][:3])

    # Create slug from title
    title_slug = regex.sub(r'[^a-z0-9]+', '-', imp['title'].lower()).strip('-')[:40]

    # Date prefix
    date_str = datetime.now().strftime("%Y-%m-%d")

    # Build filename
    filename = f"{date_str}_{type_code}_{title_slug}.md"

    # Construct file content with YAML frontmatter
    content = "---\n"
    content += f"id: {imp['id']}\n"
    content += f"type: {imp['type']}\n"
    content += f"confidence: {imp['confidence']}\n"
    content += f"status: {imp['status']}\n"
    content += f"target_type: {imp.get('target_type') or 'null'}\n"
    content += f"target_path: {imp.get('target_path') or 'null'}\n"
    content += f"session_id: {imp.get('session_id') or 'null'}\n"
    content += f"created_at: {imp.get('created_at') or 'null'}\n"
    content += "---\n\n"

    content += f"# {imp['title']}\n\n"

    if imp.get('description'):
        content += f"## Description\n\n{imp['description']}\n\n"

    if imp.get('rationale'):
        content += f"## Rationale\n\n{imp['rationale']}\n\n"

    content += "## Content\n\n```\n"
    content += imp['content']
    content += "\n```\n"

    # Export to /reflections directory
    reflections_dir = Path(project_path) / "reflections"
    filepath = reflections_dir / filename

    try:
        if not Path(project_path).exists():
            return False, f"Project path does not exist: {project_path}", None

        reflections_dir.mkdir(parents=True, exist_ok=True)
        filepath.write_text(content)
        return True, "Exported successfully", str(filepath)
    except Exception as e:
        return False, f"Error exporting: {e}", None
