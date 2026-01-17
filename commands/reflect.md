---
name: reflect
description: Analyze current session and propose improvements
---

Analyze this session to identify improvements.

## Instructions

1. Use the Task tool with `subagent_type=reflect-classifier` to analyze the current session
2. For each draft recommendation returned:
   - **process** drafts → Task tool with `subagent_type=reflect-process`
   - **automation** drafts → Task tool with `subagent_type=reflect-automation`
   - **knowledge** drafts → Task tool with `subagent_type=reflect-knowledge`
3. Present refined improvements to the user for approval
4. For approved improvements, use Task tool with `subagent_type=improvement-executor`

## Categories

- **Process**: Agentic behavior patterns (skills, commands, AGENTS.md rules)
- **Automation**: User tooling (scripts, git hooks)
- **Knowledge**: Documentation for READMEs

## Save Path

All agents save to: `<project>/reflect/YYYY-MM-DD_[aut,doc,proc]_<title>.md`

Where: `aut`=automation, `doc`=knowledge, `proc`=process
