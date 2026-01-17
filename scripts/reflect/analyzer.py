import json
import subprocess
import re
from .utils import log_message

REFLECTION_PROMPT = """Analyze this Claude Code session and identify improvements.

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


def run_claude_reflect(session: dict) -> dict:
    """Run Claude CLI to analyze session and return improvements."""
    prompt = REFLECTION_PROMPT.format(
        session_id=session.get("id", "unknown"),
        project_path=session.get("project_path", "unknown"),
        tools_json=session.get("tools_used", "[]"),
        message_count=session.get("message_count", 0),
        tool_count=session.get("tool_count", 0),
    )

    try:
        result = subprocess.run(
            ["claude", "-p", prompt, "--output-format", "json"],
            capture_output=True,
            text=True,
            timeout=120
        )

        if result.returncode != 0:
            log_message(f"Claude CLI error: {result.stderr}")
            return {"improvements": []}

        # Try to parse JSON from output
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
        return {"improvements": []}
    except json.JSONDecodeError as e:
        log_message(f"JSON parse error: {e}")
        return {"improvements": []}
    except FileNotFoundError:
        log_message("Claude CLI not found")
        return {"improvements": []}
    except Exception as e:
        log_message(f"Reflect error: {e}")
        return {"improvements": []}
