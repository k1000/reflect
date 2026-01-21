import shutil
from pathlib import Path
from typing import Optional
from datetime import datetime
from . import config

def resolve_target_path(path: str, project_path: str = None) -> Optional[Path]:
    """Resolve target path, anchoring relative paths to the project root."""
    target = Path(path).expanduser()
    if not target.is_absolute():
        if not project_path:
            return None
        target = Path(project_path) / target
    return target.resolve()

def log_message(message: str):
    """Log message to reflection log file with simple rotation."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Rotate if > 1MB
    try:
        if config.LOG_PATH.exists() and config.LOG_PATH.stat().st_size > 1024 * 1024:
            shutil.move(config.LOG_PATH, config.LOG_PATH.with_suffix(".log.1"))
    except Exception:
        pass

    with open(config.LOG_PATH, "a") as f:
        f.write(f"{datetime.now().isoformat()} - {message}\n")


def validate_target_path(path: str, project_path: str = None) -> bool:
    """Ensure path is within allowed locations."""
    try:
        resolved = resolve_target_path(path, project_path)
        if not resolved:
            return False
        allowed = [Path.home() / ".claude"]
        if project_path:
            allowed.append(Path(project_path).resolve())

        return any(
            resolved == a or a in resolved.parents
            for a in allowed
        )
    except Exception:
        return False


def backup_file(path: Path) -> Path:
    """Backup file before modification. Returns backup path."""
    if not path.exists():
        return None

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = path.with_suffix(f".bak.{timestamp}{path.suffix}")
    shutil.copy2(path, backup_path)
    return backup_path
