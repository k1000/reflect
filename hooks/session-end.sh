#!/usr/bin/env bash
# Reflect Plugin - Session End Hook
# Delegates to Python for all logic

# Use CLAUDE_PLUGIN_ROOT if set, otherwise derive from script location
if [ -z "$CLAUDE_PLUGIN_ROOT" ]; then
    CLAUDE_PLUGIN_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fi

exec python3 "${CLAUDE_PLUGIN_ROOT}/scripts/reflection.py" hook-entry
