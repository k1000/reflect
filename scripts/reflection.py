#!/usr/bin/env python3
"""
Reflect - Claude Code Session Reflection System

A plugin for Claude Code that analyzes session transcripts and proposes
improvements across process, automation, and knowledge domains.
"""

import sys
from pathlib import Path

# Add the directory containing the reflect package to sys.path
script_dir = Path(__file__).parent
if str(script_dir) not in sys.path:
    sys.path.insert(0, str(script_dir))

from reflect.main import main

if __name__ == "__main__":
    sys.exit(main())
