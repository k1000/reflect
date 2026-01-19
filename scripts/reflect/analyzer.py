"""Session analyzer with classifier + specialist architecture."""

import json
import yaml
import shutil
import subprocess
import re
from pathlib import Path
from .utils import log_message
from .parser import parse_transcript, format_transcript
from .config import AGENT_TIMEOUT_CLASSIFY

# Load agent prompts from .claude/agents/*.md files
# We look for the .claude directory relative to the repository root.
# This file is in scripts/reflect/analyzer.py
# Repository root is 2 levels up from scripts directory (scripts/reflect/../../)
_REPO_ROOT = Path(__file__).resolve().parents[2]
_AGENTS_DIR = _REPO_ROOT / ".claude" / "agents"


def _load_agent_prompt(name: str) -> str:
    """Load agent prompt from .claude/agents/reflect-{name}.md"""
    path = _AGENTS_DIR / f"reflect-{name}.md"
    if not path.exists():
        # Fallback for when installed as a package without the full repo
        # Try to find relative to user's home directory if standard location
        path = Path.home() / ".claude" / "agents" / f"reflect-{name}.md"

    if not path.exists():
        log_message(f"Agent prompt not found: {path} (and fallback)")
        return ""

    content = path.read_text()

    # Strip YAML frontmatter (--- block at start) to avoid CLI parsing issues
    if content.startswith("---"):
        # Find the closing ---
        end_idx = content.find("---", 3)
        if end_idx != -1:
            content = content[end_idx + 3:].lstrip()

    return content


def _check_claude_cli() -> bool:
    """Check if claude CLI is available."""
    return shutil.which("claude") is not None


def _run_claude_prompt(
    prompt: str,
    timeout: int = 120,
    tools: list[str] = None,
    working_dir: str = None,
) -> dict:
    """Execute a single Claude CLI call and parse JSON response.

    Args:
        prompt: The prompt to send to Claude
        timeout: Timeout in seconds
        tools: List of tool names to enable (e.g., ["Read", "Glob", "Grep"])
        working_dir: Working directory for tool access
    """
    if not _check_claude_cli():
        log_message("Claude CLI not found in PATH")
        return {}

    try:
        # Use text output - json format has issues with complex content strings
        cmd = ["claude", "-p", prompt, "--output-format", "text"]

        if tools:
            cmd.extend(["--tools", ",".join(tools)])
            cmd.append("--dangerously-skip-permissions")

        if working_dir:
            cmd.extend(["--add-dir", working_dir])

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

        if result.returncode != 0:
            log_message(f"Claude CLI error: {result.stderr}")
            return {}

        output = result.stdout.strip()

        # Extract YAML between --- markers
        yaml_match = re.search(r'^---\s*\n(.*?)\n---\s*$', output, re.DOTALL | re.MULTILINE)
        if yaml_match:
            yaml_content = yaml_match.group(1).strip()
        else:
            # Try to find YAML in markdown code block
            code_match = re.search(r'```(?:yaml)?\s*\n(.*?)\n```', output, re.DOTALL)
            if code_match:
                yaml_content = code_match.group(1).strip()
            else:
                yaml_content = output

        # Handle empty response
        if not yaml_content or yaml_content == "":
            return {"improvements": []}

        try:
            parsed = yaml.safe_load(yaml_content)
            # Wrap list in dict if needed
            if isinstance(parsed, list):
                return {"improvements": parsed}
            elif parsed is None:
                return {"improvements": []}
            return parsed
        except yaml.YAMLError as e:
            log_message(f"YAML parse error: {e}")
            log_message(f"Raw output (first 1000 chars): {output[:1000]}")
            return {}

    except subprocess.TimeoutExpired:
        log_message("Claude CLI timeout")
        return {}
    except FileNotFoundError:
        log_message("Claude CLI not found")
        return {}
    except Exception as e:
        log_message(f"Prompt error: {e}")
        return {}


def _analyze_session(session: dict) -> dict:
    """Analyze session and return improvements.

    Returns:
        Dict with "improvements" list
    """
    # Extract transcript content for classifier
    transcript_path = session.get("transcript_path")
    transcript_content = ""

    if transcript_path:
        content = parse_transcript(transcript_path, extract_content=True)
        if content.get("transcript"):
            transcript_content = format_transcript(content["transcript"])

    prompt = _load_agent_prompt("classifier").format(
        session_id=session.get("id", "unknown"),
        project_path=session.get("project_path", "unknown"),
        tools_json=session.get("tools_used", "[]"),
        message_count=session.get("message_count", 0),
        tool_count=session.get("tool_count", 0),
        transcript=transcript_content if transcript_path else "(no transcript)",
    )

    project_path = session.get("project_path", "unknown")
    return _run_claude_prompt(
        prompt,
        timeout=AGENT_TIMEOUT_CLASSIFY,
        tools=["Task", "Read", "Glob", "Grep"],
        working_dir=project_path if project_path != "unknown" else None,
    )




def run_claude_reflect(
    session: dict,
    conn=None,
    on_improvement=None,
) -> dict:
    """Run reflection analysis on a session.

    Args:
        session: Session data dict with id, project_path, tools_used, etc.
        conn: Database connection (for direct insertion).
        on_improvement: Callback(conn, improvement, session) for each improvement.

    Returns:
        Dict with "improvements" list (empty if callback was used)
    """
    log_message(f"Session {session.get('id')}: Running classifier...")
    result = _analyze_session(session)

    improvements = result.get("improvements", [])
    if not improvements:
        log_message(f"Session {session.get('id')}: No improvements found")
        return {"improvements": []}

    log_message(f"Session {session.get('id')}: {len(improvements)} improvements")

    if on_improvement and conn:
        for improvement in improvements:
            on_improvement(conn, improvement, session)
        return {"improvements": []}

    return {"improvements": improvements}
