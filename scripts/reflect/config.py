import os
from pathlib import Path

VERSION = "1.0.0"
DEFAULT_PORT = 9823

# Paths
DATA_DIR = Path.home() / ".claude" / "data"
DB_PATH = DATA_DIR / "claude.db"
LOCK_PATH = DATA_DIR / "reflection.lock"
LOG_PATH = DATA_DIR / "reflection.log"

# Timeouts
LOCK_TIMEOUT = 10  # seconds
SQLITE_TIMEOUT = 5000  # milliseconds

# Agent configuration
USE_SPECIALIST_AGENTS = True  # Set to False to use legacy single-prompt
AGENT_TIMEOUT_CLASSIFY = 60  # seconds for classifier
AGENT_TIMEOUT_SPECIALIST = 90  # seconds for each specialist


def get_plugin_root() -> Path:
    """Get plugin root from env or script location."""
    if "CLAUDE_PLUGIN_ROOT" in os.environ:
        return Path(os.environ["CLAUDE_PLUGIN_ROOT"])
    # Fallback: script is in scripts/reflect/, so parent.parent is plugin root
    # Adjusting logic for new package structure: scripts/reflect/config.py
    # This file is in scripts/reflect/config.py
    # Original script was in scripts/reflection.py
    # So assuming we run from scripts/reflection.py (wrapper), __file__ there is scripts/reflection.py
    # Here __file__ is scripts/reflect/config.py. Parent is scripts/reflect. Parent.parent is scripts. Parent.parent.parent is root.
    return Path(__file__).parent.parent.parent
