# Future Improvements

## Implemented

- ✓ Chronological interleaved transcript (user → tools → errors)
- ✓ Session context passed to specialists (project_path, session_id)
- ✓ Error capture in transcripts
- ✓ Enhanced improvement schema with action, verification fields

## Parser Enhancements

### 1. Weight user messages higher than tool data
User messages show intent and are the primary signal for improvements.
Tool data is secondary - shows execution, not goals.

**Implementation idea:**
- Mark user messages as "primary" in classifier context
- Instruct classifier to prioritize patterns in user requests over tool patterns

### 2. Track tool sequences for pattern detection
Repeated tool sequences reveal automation opportunities.

**Examples:**
- `Edit → Bash(test) → Edit → Bash(test)` = test runner automation
- `Grep → Read → Read → Read` = exploration pattern, maybe needs docs
- `Bash(git status) → Bash(git add) → Bash(git commit)` = commit workflow

**Implementation idea:**
- Add sequence detection in parser
- Pass `tool_sequences` to classifier as: `Edit→Bash(test) x3`
- Classifier can recommend automation for repeated sequences

### 3. Skip or flag subagent transcripts
Subagent transcripts have limited user context (mostly "Warmup" + tool_results).
The real user intent is in parent session.

**Options:**
- Skip subagent transcripts entirely
- Follow `sessionId` to parent session for context
- Flag as low-priority in classifier prompt
