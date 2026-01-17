"""Lightweight classifier for determining which specialist agents to run."""

import json

CLASSIFIER_PROMPT = """Analyze this Claude Code session and determine which types of improvements might be relevant.

Session: {session_id}
Project: {project_path}
Tools used: {tools_json}
Messages: {message_count}
Tool calls: {tool_count}

Return ONLY a JSON object with boolean flags:
{{"has_process": true/false, "has_automation": true/false, "has_knowledge": true/false, "summary": "brief 1-sentence summary"}}

Criteria:
- has_process: Session involved Claude behavior patterns, workflows, or decision-making that could be codified as skills, commands, or AGENTS.md rules
- has_automation: Session involved repetitive manual tasks, scripts, or git operations that could be automated for the user
- has_knowledge: Session uncovered non-obvious architectural or implementation details that should be documented in READMEs

Be conservative - only mark true if there's clear evidence in the session.
"""


def parse_classification(output: str) -> dict:
    """Parse classifier output into category flags.

    Args:
        output: Raw string output from Claude CLI

    Returns:
        Dict with has_process, has_automation, has_knowledge booleans and summary
    """
    defaults = {
        "has_process": False,
        "has_automation": False,
        "has_knowledge": False,
        "summary": "",
    }

    try:
        # Handle potential markdown wrapping
        text = output.strip()
        if "```json" in text:
            import re
            match = re.search(r"```json\s*(.*?)\s*```", text, re.DOTALL)
            if match:
                text = match.group(1)
        elif "```" in text:
            import re
            match = re.search(r"```\s*(.*?)\s*```", text, re.DOTALL)
            if match:
                text = match.group(1)

        result = json.loads(text)
        return {
            "has_process": bool(result.get("has_process", False)),
            "has_automation": bool(result.get("has_automation", False)),
            "has_knowledge": bool(result.get("has_knowledge", False)),
            "summary": str(result.get("summary", "")),
        }
    except (json.JSONDecodeError, AttributeError, TypeError):
        return defaults
