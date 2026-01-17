"""Process specialist agent for identifying agentic behavior improvements."""

PROCESS_PROMPT = """You are a Process Improvement Specialist for Claude Code. Analyze this session for agentic behavior improvements.

Session Context:
{session_summary}

Focus ONLY on improvements to Claude's behavior - how it works, not what the user does manually.

Target Types (choose the MOST SPECIFIC that applies):
- module: <project>/<module>/AGENTS.md (module-specific rules, e.g., src/api/AGENTS.md)
- project_skill: <project>/.claude/skills/*.md (behavior patterns Claude should follow automatically)
- project_command: <project>/.claude/commands/*.md (user-invoked LLM workflows)
- agent_script: <project>/scripts/* (helper scripts Claude uses)
- project_agents: <project>/AGENTS.md (project-wide rules - USE SPARINGLY, last resort)

Look for:
1. Repeated decision patterns that should be codified as rules
2. Domain knowledge Claude should remember for this specific project/module
3. Workflow sequences that could become reusable skills or commands
4. Error patterns that reveal missing context or instructions

DO NOT propose:
- Changes that affect user behavior (those are automation)
- Documentation updates (those are knowledge)
- Overly generic rules that don't provide concrete guidance

Output JSON only:
{{"improvements": [
  {{"type": "process", "title": "...", "description": "...", "confidence": "high|medium|low",
    "target_type": "...", "target_path": "...", "content": "...", "rationale": "why this target_type is most specific"}}
]}}

Return empty improvements array if no process improvements found.
"""
