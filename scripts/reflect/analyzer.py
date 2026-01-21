"""Session analyzer with classifier + specialist architecture."""

import yaml
import shutil
import subprocess
import re
from pathlib import Path
from .utils import log_message
from .parser import parse_transcript, format_transcript
from .config import AGENT_TIMEOUT_CLASSIFY

# Load agent prompts from agents/*.md files
# This file is in scripts/reflect/analyzer.py
# Repository root is 2 levels up from scripts directory (scripts/reflect/../../)
_REPO_ROOT = Path(__file__).resolve().parents[2]
_AGENTS_DIR = _REPO_ROOT / "agents"


def _load_agent_prompt(name: str) -> str:
    """Load agent prompt from agents/reflect-{name}.md"""
    path = _AGENTS_DIR / f"reflect-{name}.md"
    if not path.exists():
        log_message(f"Agent prompt not found: {path}")
        return ""

    content = path.read_text()

    # Strip YAML frontmatter if present
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            content = parts[2].lstrip()

    return content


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
    if not shutil.which("claude"):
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
        if not output:
            return {"improvements": []}

        # Extract YAML: try --- markers, then code blocks, then raw
        yaml_content = output
        if match := re.search(r'^---\s*\n(.*?)\n---\s*$', output, re.DOTALL | re.MULTILINE):
            yaml_content = match.group(1).strip()
        elif match := re.search(r'```(?:yaml)?\s*\n(.*?)\n```', output, re.DOTALL):
            yaml_content = match.group(1).strip()

        try:
            parsed = yaml.safe_load(yaml_content)
            if isinstance(parsed, list):
                return {"improvements": parsed}
            return parsed if parsed else {"improvements": []}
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


def run_claude_reflect(session: dict) -> dict:
    """Run reflection analysis on a session.

    The classifier agent detects symptoms and delegates to specialist agents.
    Specialists write remedies directly to {project}/reflect/ directory.

    Args:
        session: Session data dict with id, project_path, tools_used, etc.

    Returns:
        Dict with status information
    """
    log_message(f"Session {session.get('id')}: Running classifier (agentic mode)...")

    # Extract transcript content
    transcript_content = ""
    if transcript_path := session.get("transcript_path"):
        content = parse_transcript(transcript_path, extract_content=True)
        if content.get("transcript"):
            transcript_content = format_transcript(content["transcript"])

    # Build classifier prompt
    prompt = _load_agent_prompt("classifier").format(
        session_id=session.get("id", "unknown"),
        project_path=session.get("project_path", "unknown"),
        tools_json=session.get("tools_used", "[]"),
        message_count=session.get("message_count", 0),
        tool_count=session.get("tool_count", 0),
        transcript=transcript_content or "(no transcript)",
    )

    # Run classifier (spawns specialists via Task tool)
    project_path = session.get("project_path", "unknown")
    _run_claude_prompt(
        prompt,
        timeout=AGENT_TIMEOUT_CLASSIFY,
        tools=["Task", "Read", "Glob", "Grep", "Write"],
        working_dir=project_path if project_path != "unknown" else None,
    )

    log_message(f"Session {session.get('id')}: Reflection complete")
    return {"status": "complete"}
