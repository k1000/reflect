#!/usr/bin/env bash
# Reflect Plugin - Session End Hook
# Delegates to Python for all logic
# Uses CLAUDE_PLUGIN_ROOT for portability across installations

exec python3 "${CLAUDE_PLUGIN_ROOT}/scripts/reflection.py" hook-entry
