#!/usr/bin/env python3
"""
PreToolUse Hook - Code Validation before Edit/Write

Validates code changes before they are applied, checking for:
- Debug statements (console.log, print, debugger)
- Hardcoded secrets (API keys, passwords, tokens)
- Debug imports (pdb, debugger)

Input: JSON from stdin with tool_input containing file_path and new_string/content
Output: Warning message to stdout if issues found (blocks execution)
        Empty output allows execution to proceed
"""

import sys
import json
import re
from pathlib import Path

# Patterns to detect potential issues
PATTERNS = {
    "debug_js": {
        "pattern": r"\bconsole\.(log|debug|info|warn|error)\s*\(",
        "extensions": [".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"],
        "message": "Debug statement: console.{} found",
        "severity": "warning"
    },
    "debug_python": {
        "pattern": r"\bprint\s*\([^)]*\)(?!\s*#\s*noqa)",
        "extensions": [".py"],
        "message": "Debug statement: print() found",
        "severity": "info"  # print is common in Python, just info
    },
    "debugger_js": {
        "pattern": r"\bdebugger\b",
        "extensions": [".js", ".jsx", ".ts", ".tsx"],
        "message": "Debugger statement found",
        "severity": "warning"
    },
    "pdb_import": {
        "pattern": r"\bimport\s+pdb\b|\bfrom\s+pdb\s+import\b",
        "extensions": [".py"],
        "message": "Debug import: pdb found",
        "severity": "warning"
    },
    "breakpoint": {
        "pattern": r"\bbreakpoint\s*\(\s*\)",
        "extensions": [".py"],
        "message": "Debug statement: breakpoint() found",
        "severity": "warning"
    },
    "api_key": {
        "pattern": r"['\"][A-Za-z0-9_-]{20,}['\"]",
        "extensions": ["*"],
        "message": "Possible hardcoded API key or secret",
        "severity": "warning",
        "context_check": True  # Only flag if near keywords like 'key', 'secret', 'token'
    },
    "password": {
        "pattern": r"password\s*=\s*['\"][^'\"]+['\"]",
        "extensions": ["*"],
        "message": "Hardcoded password detected",
        "severity": "error"
    },
}

# Keywords that suggest a string might be a secret
SECRET_KEYWORDS = ["key", "secret", "token", "password", "api", "auth", "credential"]


def check_content(content: str, file_path: str) -> list:
    """Check content for issues based on file extension."""
    issues = []
    ext = Path(file_path).suffix.lower()

    for name, config in PATTERNS.items():
        # Check if this pattern applies to this file type
        extensions = config["extensions"]
        if extensions != ["*"] and ext not in extensions:
            continue

        pattern = config["pattern"]
        matches = re.finditer(pattern, content, re.IGNORECASE if "password" in name else 0)

        for match in matches:
            # For API key pattern, check context
            if config.get("context_check"):
                # Get surrounding context (50 chars before)
                start = max(0, match.start() - 50)
                context = content[start:match.start()].lower()
                if not any(kw in context for kw in SECRET_KEYWORDS):
                    continue

            line_num = content[:match.start()].count('\n') + 1
            issues.append({
                "type": name,
                "message": config["message"],
                "severity": config["severity"],
                "line": line_num,
                "match": match.group()[:50]  # Truncate for display
            })

    return issues


def main():
    try:
        input_data = sys.stdin.read()
        if not input_data.strip():
            return 0

        data = json.loads(input_data)
    except json.JSONDecodeError:
        return 0  # Invalid input, allow execution

    tool_input = data.get("tool_input", {})
    file_path = tool_input.get("file_path", "")

    # Get content to check (Edit uses new_string, Write uses content)
    content = tool_input.get("new_string") or tool_input.get("content", "")

    if not content or not file_path:
        return 0  # Nothing to check

    # Skip non-code files
    skip_extensions = [".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".env.example"]
    if Path(file_path).suffix.lower() in skip_extensions:
        return 0

    issues = check_content(content, file_path)

    if not issues:
        return 0  # All clear

    # Filter to only warnings and errors
    warnings = [i for i in issues if i["severity"] in ("warning", "error")]

    if not warnings:
        return 0  # Only info-level issues

    # Output warning message (this will be shown to user)
    print("Code validation warnings:")
    for issue in warnings:
        severity_icon = "!" if issue["severity"] == "error" else "?"
        print(f"  {severity_icon} Line {issue['line']}: {issue['message']}")

    # Return non-zero only for errors (blocks execution)
    # Warnings just inform but allow execution
    has_errors = any(i["severity"] == "error" for i in warnings)
    return 1 if has_errors else 0


if __name__ == "__main__":
    sys.exit(main())
