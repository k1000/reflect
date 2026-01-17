"""Session analyzer with support for specialized agents."""

import json
import subprocess
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from .utils import log_message
from .config import (
    USE_SPECIALIST_AGENTS,
    AGENT_TIMEOUT_CLASSIFY,
    AGENT_TIMEOUT_SPECIALIST,
)
from .agents import (
    CLASSIFIER_PROMPT,
    parse_classification,
    PROCESS_PROMPT,
    AUTOMATION_PROMPT,
    KNOWLEDGE_PROMPT,
)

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


def _run_claude_prompt(prompt: str, timeout: int = 120) -> dict:
    """Execute a single Claude CLI call and parse JSON response.

    Args:
        prompt: The prompt to send to Claude
        timeout: Timeout in seconds

    Returns:
        Parsed JSON dict or empty dict on error
    """
    try:
        result = subprocess.run(
            ["claude", "-p", prompt, "--output-format", "json"],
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


def _classify_session(session: dict) -> dict:
    """Run classifier to determine which specialist agents are needed.

    Args:
        session: Session data dict

    Returns:
        Dict with has_process, has_automation, has_knowledge booleans
    """
    prompt = CLASSIFIER_PROMPT.format(
        session_id=session.get("id", "unknown"),
        project_path=session.get("project_path", "unknown"),
        tools_json=session.get("tools_used", "[]"),
        message_count=session.get("message_count", 0),
        tool_count=session.get("tool_count", 0),
    )

    result = _run_claude_prompt(prompt, timeout=AGENT_TIMEOUT_CLASSIFY)
    if not result:
        # On classifier failure, return all false (skip specialists)
        return {
            "has_process": False,
            "has_automation": False,
            "has_knowledge": False,
            "summary": "",
        }

    return parse_classification(json.dumps(result))


def _run_specialist_agent(agent_type: str, session_summary: str) -> list:
    """Run a specialized agent and return its improvements.

    Args:
        agent_type: One of "process", "automation", "knowledge"
        session_summary: Formatted session context string

    Returns:
        List of improvement dicts
    """
    prompts = {
        "process": PROCESS_PROMPT,
        "automation": AUTOMATION_PROMPT,
        "knowledge": KNOWLEDGE_PROMPT,
    }

    prompt = prompts[agent_type].format(session_summary=session_summary)
    result = _run_claude_prompt(prompt, timeout=AGENT_TIMEOUT_SPECIALIST)
    return result.get("improvements", [])


def _run_legacy_reflect(session: dict) -> dict:
    """Legacy single-prompt reflection (original implementation).

    Args:
        session: Session data dict

    Returns:
        Dict with "improvements" list
    """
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

    Args:
        session: Session data dict with id, project_path, tools_used, etc.
        use_specialists: If True, use multi-agent approach.
                        If False, use legacy single prompt.
                        If None, use config default (USE_SPECIALIST_AGENTS).
        conn: Database connection (optional, for direct insertion).
        on_improvement: Callback function(conn, improvement, session) called for each
                       improvement found. If provided, improvements are submitted
                       individually rather than collected.

    Returns:
        Dict with "improvements" list (empty if on_improvement callback is used)
    """
    if use_specialists is None:
        use_specialists = USE_SPECIALIST_AGENTS

    if not use_specialists:
        return _run_legacy_reflect(session)

    # Phase 1: Classify session
    classification = _classify_session(session)

    has_any = any(
        [
            classification["has_process"],
            classification["has_automation"],
            classification["has_knowledge"],
        ]
    )

    if not has_any:
        log_message(
            f"Session {session.get('id')}: No improvements identified by classifier"
        )
        return {"improvements": []}

    # Phase 2: Build session summary for specialists
    session_summary = f"""Session ID: {session.get("id", "unknown")}
Project: {session.get("project_path", "unknown")}
Tools used: {session.get("tools_used", "[]")}
Messages: {session.get("message_count", 0)}
Tool calls: {session.get("tool_count", 0)}
Classifier Summary: {classification["summary"]}"""

    # Determine which agents to run
    agents_to_run = []
    if classification["has_process"]:
        agents_to_run.append("process")
    if classification["has_automation"]:
        agents_to_run.append("automation")
    if classification["has_knowledge"]:
        agents_to_run.append("knowledge")

    log_message(
        f"Session {session.get('id')}: Running specialists: {agents_to_run}"
    )

    # Phase 3: Run specialists in parallel, each submits its own improvements
    all_improvements = []

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {
            executor.submit(_run_specialist_agent, agent, session_summary): agent
            for agent in agents_to_run
        }

        for future in as_completed(futures):
            agent_type = futures[future]
            try:
                improvements = future.result()
                log_message(f"  {agent_type}: {len(improvements)} improvements")

                # Each specialist submits its own improvements
                if on_improvement and conn:
                    for imp in improvements:
                        on_improvement(conn, imp, session)
                else:
                    all_improvements.extend(improvements)

            except Exception as e:
                log_message(f"  {agent_type} failed: {e}")

    return {"improvements": all_improvements}
