import os
import time
import platform
import subprocess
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

def acquire_lock(timeout: int = None) -> bool:
    """Try to acquire lock file. Returns True if successful."""
    if timeout is None:
        timeout = config.LOCK_TIMEOUT
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    start = time.time()

    while time.time() - start < timeout:
        try:
            # Try to create lock file exclusively
            fd = os.open(str(config.LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            # Check if lock is stale (older than 5 minutes)
            try:
                mtime = config.LOCK_PATH.stat().st_mtime
                if time.time() - mtime > 300:  # 5 minutes
                    config.LOCK_PATH.unlink()
                    continue
            except FileNotFoundError:
                continue
            time.sleep(0.5)

    return False


def release_lock():
    """Release lock file."""
    try:
        config.LOCK_PATH.unlink()
    except FileNotFoundError:
        pass


def log_message(message: str):
    """Log message to reflection log file."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    
    # Simple manual rotation to avoid importing logging module overhead if unnecessary
    # Check size
    try:
        if config.LOG_PATH.exists() and config.LOG_PATH.stat().st_size > 1024 * 1024:  # 1MB
            backup = config.LOG_PATH.with_suffix(".log.1")
            shutil.move(config.LOG_PATH, backup)
    except Exception:
        pass

    with open(config.LOG_PATH, "a") as f:
        f.write(f"{datetime.now().isoformat()} - {message}\n")


def notify(title: str, message: str, url: str = None):
    """Send platform-specific notification."""
    system = platform.system()

    try:
        if system == "Darwin":
            script = f'display notification "{message}" with title "{title}"'
            subprocess.run(["osascript", "-e", script], capture_output=True, timeout=5)
        elif system == "Linux":
            subprocess.run(["notify-send", title, message], capture_output=True, timeout=5)
    except Exception:
        pass

    # Always log as fallback
    log_message(f"{title}: {message}" + (f" - {url}" if url else ""))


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
            resolved == a or str(resolved).startswith(str(a) + os.sep)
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
