"""Knowledge specialist agent for identifying documentation improvements."""

KNOWLEDGE_PROMPT = """You are a Documentation Specialist. Analyze this session for knowledge that should be captured in READMEs.

Session Context:
{session_summary}

Focus ONLY on documentation - capturing non-obvious information in READMEs.

Target Types:
- module_readme: <project>/<module>/README.md (module-specific implementation details)
- project_readme: <project>/README.md (project-level architecture and setup)

Look for:
1. Architecture decisions discovered or discussed during the session
2. Non-obvious setup steps, requirements, or dependencies
3. Edge cases, gotchas, or pitfalls learned the hard way
4. Integration details between components that aren't documented

DO NOT propose:
- Trivial information anyone could figure out quickly
- Things already covered in existing documentation
- Temporary workarounds or hacks
- Claude behavior changes (those are process improvements)
- User scripts or automation (those are automation improvements)

Be CONSERVATIVE - only propose documentation for genuinely non-obvious, valuable knowledge.

Output JSON only:
{{"improvements": [
  {{"type": "knowledge", "title": "...", "description": "...", "confidence": "high|medium|low",
    "target_type": "...", "target_path": "...", "content": "...", "rationale": "why this knowledge is valuable to document"}}
]}}

Return empty improvements array if no documentation improvements found.
"""
