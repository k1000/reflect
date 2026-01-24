# Context Window & Error Tracking

## Goal
Track LLM context window usage and error counts per session for future analysis of their correlation.

## Completed Tasks

- [x] Add error_count column to sessions table schema
- [x] Add migration function for existing databases
- [x] Update parse_transcript to count errors and calculate context size
- [x] Update insert_session to store new metrics
- [x] Update stats command to display context and error metrics

## Review

### Changes Made

**database.py:**
- Added `error_count INTEGER DEFAULT 0` to sessions table schema
- Added `_migrate_sessions_add_metrics()` function to handle existing databases
- Updated `insert_session()` to store `context_chars`, `estimated_tokens`, `error_count`

**parser.py:**
- Added `error_count` and `context_chars` tracking variables
- Count errors from both transcript formats (simple and nested)
- Calculate `context_chars` from raw transcript line lengths
- Estimate tokens as `context_chars // 4` (rough approximation)

**main.py:**
- Added "Session Metrics" section to `cmd_stats()` showing:
  - Sessions tracked
  - Average context (chars)
  - Average tokens (estimated)
  - Average errors per session
  - Total errors

### Metrics Tracked

| Metric | Source | Notes |
|--------|--------|-------|
| context_chars | Sum of transcript line lengths | Raw character count |
| estimated_tokens | context_chars / 4 | Rough approximation |
| error_count | tool_result entries with is_error=true | Both formats |

### How to Verify
1. Run `python scripts/reflection.py install` to apply migration
2. Complete a Claude Code session to generate data
3. Run `python scripts/reflection.py stats` to see new metrics

---

## Refactoring (2026-01-24)

### Changes Made

**database.py:**
- Extracted `_add_columns_if_missing()` helper to eliminate repetitive migration boilerplate
- Simplified `_migrate_improvements_add_mode()` to use new helper
- Simplified `_migrate_sessions_add_metrics()` to use new helper

**main.py:**
- Replaced magic array indices (row[0], row[1], etc.) with named columns in session metrics query
- Uses SQL column aliases (`as session_count`, `as avg_context`, etc.) for readability

### Benefits
- Future migrations now require minimal code (just add tuple to list)
- Stats display code is self-documenting with named column access
- All 22 tests pass
