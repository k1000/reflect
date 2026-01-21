import os
from pathlib import Path

VERSION = "1.0.0"

# Paths
DATA_DIR = Path.home() / ".claude" / "data"
DB_PATH = DATA_DIR / "claude.db"
LOG_PATH = DATA_DIR / "reflection.log"

# Timeouts
SQLITE_TIMEOUT = 5000  # milliseconds

# Agent configuration
AGENT_TIMEOUT_CLASSIFY = 180  # seconds for classifier (calls specialists via Task)

# Reflection eligibility thresholds
MIN_USER_MESSAGES = 1
MIN_TOTAL_MESSAGES = 2
MIN_TOOL_CALL_RATIO = 0.3


def get_plugin_root() -> Path:
    """Get plugin root from env or infer from script location."""
    if "CLAUDE_PLUGIN_ROOT" in os.environ:
        return Path(os.environ["CLAUDE_PLUGIN_ROOT"])
    # scripts/reflect/config.py -> scripts/reflect -> scripts -> root
    return Path(__file__).parent.parent.parent
