"""Session analyzer with classifier + specialist architecture."""

import json
import shutil
import subprocess
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from .utils import log_message
from .parser import parse_transcript, format_transcript
from .config import (
    USE_SPECIALIST_AGENTS,
    AGENT_TIMEOUT_CLASSIFY,
    AGENT_TIMEOUT_SPECIALIST,
)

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
        
    return path.read_text()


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
        cmd = ["claude", "-p", prompt, "--output-format", "json"]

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

        # Handle potential markdown wrapping
        if "```json" in output:
            match = re.search(r"```json\s*(.*?)\s*```", output, re.DOTALL)
            if match:
                output = match.group(1)
        elif "```" in output:
            match = re.search(r"```\s*(.*?)\s*```", output, re.DOTALL)
            if match:
                output = match.group(1)

        return json.loads(output)

    except subprocess.TimeoutExpired:
        log_message("Claude CLI timeout")
        return {}
    except json.JSONDecodeError as e:
        log_message(f"JSON parse error: {e}")
        return {}
    except FileNotFoundError:
        log_message("Claude CLI not found")
        return {}
    except Exception as e:
        log_message(f"Prompt error: {e}")
        return {}


def _analyze_session(session: dict) -> list:
    """Run classifier to analyze session and create draft recommendations.

    The classifier is the "thick" agent that reads the full session and
    creates draft recommendations with category assignments.

    Returns:
        List of draft dicts with category, title, summary, evidence, suggested_content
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

    result = _run_claude_prompt(prompt, timeout=AGENT_TIMEOUT_CLASSIFY)
    return result.get("drafts", [])


def _refine_draft(draft: dict, session_context: dict) -> dict:
    """Run specialist agent to refine a single draft recommendation.

    Args:
        draft: Draft dict with category, title, summary, evidence, suggested_content
        session_context: Context from session (project_path, session_id)

    Returns:
        Refined improvement dict or empty dict on failure
    """
    category = draft.get("category", "")

    # Map category to specialist agent
    agent_map = {
        "process": "process",
        "automation": "automation",
        "knowledge": "knowledge",
    }

    agent_type = agent_map.get(category)
    if not agent_type:
        log_message(f"Unknown category: {category}")
        return {}

    project_path = session_context.get("project_path", "unknown")

    prompt = _load_agent_prompt(agent_type).format(
        draft_json=json.dumps(draft, indent=2),
        project_path=project_path,
        session_id=session_context.get("session_id", "unknown"),
    )

    # Specialists can explore the project to avoid duplicates and find context
    result = _run_claude_prompt(
        prompt,
        timeout=AGENT_TIMEOUT_SPECIALIST,
        tools=["Read", "Glob", "Grep"],
        working_dir=project_path if project_path != "unknown" else None,
    )

    # Specialist returns a single improvement (not a list)
    if result and "type" in result:
        return result
    return {}


# Legacy single prompt for fallback
LEGACY_PROMPT = """Analyze this Claude Code session and identify improvements.

Session ID: {session_id}
Project: {project_path}
Tools used: {tools_json}
Messages: {message_count}
Tool calls: {tool_count}

Classify improvements as:
- process: agentic AI behavior (skills, commands, agent scripts, instructions)
- automation: non-agentic user tooling (user scripts, git hooks)
- knowledge: documentation (READMEs only)

For each improvement, choose the most specific target_type:

PROCESS (agentic):
- module → <project>/<module>/AGENTS.md (module-specific rules)
- project_skill → <project>/.claude/skills/*.md (behavior pattern)
- project_command → <project>/.claude/commands/*.md (user-invoked workflow)
- agent_script → <project>/scripts/* (agent helper)
- project_agents → <project>/AGENTS.md (project-wide rules, LAST RESORT)

KNOWLEDGE (documentation):
- module_readme → <project>/<module>/README.md (module details)
- project_readme → <project>/README.md (architecture)

AUTOMATION (non-agentic):
- user_script → <project>/scripts/* (user tooling)
- hook → <project>/.git/hooks/* (git hook)

Output JSON only:
{{"improvements": [
  {{"type": "...", "title": "...", "description": "...", "confidence": "high|medium|low",
    "target_type": "...", "target_path": "...", "content": "...", "rationale": "..."}}
]}}
"""


def _run_legacy_reflect(session: dict) -> dict:
    """Legacy single-prompt reflection."""
    prompt = LEGACY_PROMPT.format(
        session_id=session.get("id", "unknown"),
        project_path=session.get("project_path", "unknown"),
        tools_json=session.get("tools_used", "[]"),
        message_count=session.get("message_count", 0),
        tool_count=session.get("tool_count", 0),
    )

    result = _run_claude_prompt(prompt, timeout=120)
    if not result:
        return {"improvements": []}
    return result


def run_claude_reflect(
    session: dict,
    use_specialists: bool = None,
    conn=None,
    on_improvement=None,
) -> dict:
    """Run reflection analysis on a session.

    Architecture:
    1. Classifier (thick agent) analyzes session → creates draft recommendations
    2. Each draft is sent to appropriate specialist for refinement
    3. Specialists run in parallel, each submits refined improvement via callback

    Args:
        session: Session data dict with id, project_path, tools_used, etc.
        use_specialists: If True, use classifier+specialist approach.
                        If False, use legacy single prompt.
        conn: Database connection (for direct insertion).
        on_improvement: Callback(conn, improvement, session) for each improvement.

    Returns:
        Dict with "improvements" list (empty if on_improvement callback is used)
    """
    if use_specialists is None:
        use_specialists = USE_SPECIALIST_AGENTS

    if not use_specialists:
        return _run_legacy_reflect(session)

    # Phase 1: Classifier analyzes session and creates drafts
    log_message(f"Session {session.get('id')}: Running classifier...")
    drafts = _analyze_session(session)

    if not drafts:
        log_message(f"Session {session.get('id')}: No recommendations from classifier")
        return {"improvements": []}

    log_message(f"Session {session.get('id')}: {len(drafts)} drafts to refine")

    # Phase 2: Send each draft to specialist for refinement (parallel)
    all_improvements = []

    session_context = {
        "project_path": session.get("project_path", "unknown"),
        "session_id": session.get("id", "unknown"),
    }

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {
            executor.submit(_refine_draft, draft, session_context): draft
            for draft in drafts
        }

        for future in as_completed(futures):
            draft = futures[future]
            try:
                improvement = future.result()
                if improvement:
                    log_message(f"  Refined: {improvement.get('title', 'untitled')} ({draft.get('category')})")

                    # Each specialist submits its own improvement
                    if on_improvement and conn:
                        on_improvement(conn, improvement, session)
                    else:
                        all_improvements.append(improvement)

            except Exception as e:
                log_message(f"  Refine failed for '{draft.get('title', 'unknown')}': {e}")

    return {"improvements": all_improvements}
