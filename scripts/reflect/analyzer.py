"""Session analyzer with classifier + specialist architecture."""

import json
import yaml
import shutil
import subprocess
import re
from pathlib import Path
from .utils import log_message, strip_yaml_frontmatter
from .parser import parse_with_subagents, format_transcript
from .config import AGENT_TIMEOUT_CLASSIFY
from .memory import save_pattern, save_session_end_context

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
        path = Path.home() / ".claude" / "agents" / f"reflect-{name}.md"

    if not path.exists():
        log_message(f"Agent prompt not found: reflect-{name}.md")
        return ""

    return strip_yaml_frontmatter(path.read_text())


def _check_claude_cli() -> bool:
    """Check if claude CLI is available."""
    return shutil.which("claude") is not None


def _run_claude_prompt(
    prompt: str,
    timeout: int = 120,
    tools: list[str] = None,
    working_dir: str = None,
    parse_yaml: bool = True,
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

        # Skip YAML parsing if not needed (e.g., classifier returns prose)
        if not parse_yaml:
            return {"status": "complete", "summary": output[:500] if output else ""}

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
    """Analyze session using classifier agent.

    The classifier detects symptoms and delegates to specialist agents via Task tool.
    Specialists write remedies directly to {project}/reflect/ directory.

    Returns:
        Dict with status information
    """
    # Extract transcript content for classifier (including sub-agents)
    transcript_path = session.get("transcript_path")
    transcript_content = ""
    subagent_count = 0

    if transcript_path:
        content = parse_with_subagents(transcript_path)
        subagent_count = content.get("subagent_count", 0)
        if subagent_count > 0:
            log_message(f"Session {session.get('id')}: Including {subagent_count} sub-agent(s)")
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
    # Classifier uses Task tool to spawn specialists, and Write tool (via specialists)
    # Classifier returns prose summary, not YAML - skip parsing
    return _run_claude_prompt(
        prompt,
        timeout=AGENT_TIMEOUT_CLASSIFY,
        tools=["Task", "Read", "Glob", "Grep", "Write"],
        working_dir=project_path if project_path != "unknown" else None,
        parse_yaml=False,
    )




def _extract_patterns(session: dict, transcript_content: str) -> list:
    """Extract reusable patterns from successful session.

    Looks for indicators of successful task completion and extracts
    the approach used for future reference.
    """
    patterns = []
    project_path = session.get("project_path")
    session_id = session.get("id", "unknown")

    if not project_path or not transcript_content:
        return patterns

    # Success indicators in transcript
    success_markers = [
        "completed successfully",
        "all tests pass",
        "build succeeded",
        "fixed the",
        "implemented",
        "resolved",
    ]

    # Check if session appears successful
    content_lower = transcript_content.lower()
    has_success = any(marker in content_lower for marker in success_markers)

    if not has_success:
        return patterns

    # Extract tools used as patterns
    tools_used = session.get("tools_used", "[]")
    if isinstance(tools_used, str):
        try:
            tools_used = json.loads(tools_used)
        except:
            tools_used = []

    # Pattern: Successful workflow with specific tools
    if tools_used and len(tools_used) >= 3:
        pattern = {
            "type": "workflow",
            "description": f"Successful session using: {', '.join(tools_used[:5])}",
            "tools": tools_used[:10],
            "confidence": "medium"
        }
        patterns.append(pattern)
        save_pattern(project_path, session_id, pattern)

    # Pattern: Bug fix (if transcript mentions fix/debug)
    if "fix" in content_lower or "debug" in content_lower or "bug" in content_lower:
        pattern = {
            "type": "error_resolution",
            "description": "Debugging session completed successfully",
            "confidence": "low"
        }
        patterns.append(pattern)
        save_pattern(project_path, session_id, pattern)

    return patterns


def _save_session_files(session: dict, transcript_content: str) -> None:
    """Extract and save files worked on during session."""
    project_path = session.get("project_path")
    session_id = session.get("id", "unknown")

    if not project_path or not transcript_content:
        return

    # Extract file paths from transcript (simple heuristic)
    file_patterns = re.findall(r'["\']?([/\w.-]+\.[a-z]{1,4})["\']?', transcript_content)

    # Filter to likely real files
    files = []
    for f in file_patterns:
        if f.startswith('/') and not f.startswith('//'):
            files.append(f)
        elif '.' in f and not f.startswith('.'):
            files.append(f)

    # Dedupe and limit
    files = list(dict.fromkeys(files))[:20]

    if files:
        save_session_end_context(project_path, session_id, files=files)


def run_claude_reflect(session: dict) -> dict:
    """Run reflection analysis on a session.

    The classifier agent detects symptoms and delegates to specialist agents.
    Specialists write remedies directly to {project}/reflect/ directory.

    Args:
        session: Session data dict with id, project_path, tools_used, etc.

    Returns:
        Dict with status from analysis
    """
    log_message(f"Session {session.get('id')}: Running classifier (agentic mode)...")

    # Extract transcript for pattern analysis
    transcript_path = session.get("transcript_path")
    transcript_content = ""
    if transcript_path:
        content = parse_with_subagents(transcript_path)
        if content.get("transcript"):
            transcript_content = format_transcript(content["transcript"])

    # Extract and save patterns (continuous learning)
    patterns = _extract_patterns(session, transcript_content)
    if patterns:
        log_message(f"Session {session.get('id')}: Extracted {len(patterns)} pattern(s)")

    # Save files worked on
    _save_session_files(session, transcript_content)

    # Run main analysis
    result = _analyze_session(session)
    log_message(f"Session {session.get('id')}: Reflection complete")
    return result if result else {"status": "complete"}
