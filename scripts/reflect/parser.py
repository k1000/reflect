import json
from pathlib import Path
from . import config
from .utils import log_message

def parse_transcript(path: str, extract_content: bool = False) -> dict:
    """Parse JSONL transcript and extract stats.

    Handles two transcript formats:
    1. Simple: type=user/tool_use at top level
    2. Nested: type=user/assistant with message.content nested

    Args:
        path: Path to transcript JSONL file
        extract_content: If True, also extract message content for analysis

    Returns:
        Dict with stats and optionally transcript_content
    """
    tools = set()
    tool_count = 0
    message_count = 0
    error_count = 0
    context_chars = 0
    started_at = None
    ended_at = None

    # Content extraction (interleaved to preserve order)
    transcript_entries = []  # Interleaved: {"type": "user"|"tool", ...}

    try:
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                context_chars += len(line)
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                ts = entry.get("timestamp")
                if started_at is None:
                    started_at = ts
                ended_at = ts

                entry_type = entry.get("type")

                # Format 1: Simple top-level type
                if entry_type == "user" and "content" in entry:
                    message_count += 1
                    if extract_content:
                        content = entry.get("content", "")
                        if content and isinstance(content, str):
                            transcript_entries.append({"type": "user", "content": content})

                elif entry_type == "tool_use":
                    tool_count += 1
                    tool_name = entry.get("tool_name")
                    if tool_name:
                        tools.add(tool_name)
                    if extract_content:
                        transcript_entries.append({"type": "tool", "tool": tool_name, "input": entry.get("tool_input", {})})

                elif entry_type == "tool_result" and entry.get("is_error"):
                    # Capture errors from simple format
                    error_count += 1
                    if extract_content:
                        error_content = entry.get("content", "")
                        if error_content:
                            transcript_entries.append({
                                "type": "error",
                                "content": str(error_content)[:200]
                            })

                # Format 2: Nested message structure
                elif entry_type == "user" and "message" in entry:
                    msg = entry.get("message", {})
                    content = msg.get("content", "")
                    # Handle string content (actual user text)
                    if isinstance(content, str) and content:
                        message_count += 1
                        if extract_content:
                            transcript_entries.append({"type": "user", "content": content})
                    # Handle list content (may contain tool_result with errors)
                    elif isinstance(content, list):
                        for item in content:
                            if isinstance(item, dict) and item.get("type") == "tool_result" and item.get("is_error"):
                                error_count += 1
                                if extract_content:
                                    error_content = item.get("content", "")
                                    if error_content:
                                        transcript_entries.append({
                                            "type": "error",
                                            "content": str(error_content)[:200]
                                        })

                elif entry_type == "assistant" and "message" in entry:
                    msg = entry.get("message", {})
                    content = msg.get("content", [])
                    if isinstance(content, list):
                        for item in content:
                            if isinstance(item, dict) and item.get("type") == "tool_use":
                                tool_count += 1
                                tool_name = item.get("name")
                                if tool_name:
                                    tools.add(tool_name)
                                if extract_content:
                                    transcript_entries.append({"type": "tool", "tool": tool_name, "input": item.get("input", {})})

    except FileNotFoundError:
        pass

    result = {
        "message_count": message_count,
        "tool_count": tool_count,
        "tools_used": sorted(tools),
        "started_at": started_at,
        "ended_at": ended_at,
        "error_count": error_count,
        "context_chars": context_chars,
        "estimated_tokens": context_chars // 4,  # rough approximation
    }

    if extract_content:
        result["transcript"] = transcript_entries  # Interleaved for context

    return result


def format_transcript(transcript: list, limit: int = 50) -> str:
    """Format transcript entries for classifier prompt."""
    lines = []
    msg_num = 0
    for entry in transcript[:limit]:
        entry_type = entry.get("type")
        if entry_type == "user":
            msg_num += 1
            content = entry.get("content", "")[:400]
            lines.append(f"\n[USER {msg_num}] {content}")
        elif entry_type == "tool":
            inp = entry.get("input", {})
            summary = (
                inp.get("command") or inp.get("prompt") or
                inp.get("pattern") or inp.get("file_path") or str(inp)
            )[:80] if isinstance(inp, dict) else str(inp)[:80]
            lines.append(f"  → {entry.get('tool', '')}: {summary.replace(chr(10), ' ')}")
        elif entry_type == "error":
            error = entry.get("content", "").replace(chr(10), " ")[:100]
            lines.append(f"  ✗ ERROR: {error}")
    return "\n".join(lines)


def is_reflection_session(transcript_path: str, known_session_ids: set) -> bool:
    """Check if session is reflection-related (mentions /reflect/ or known session IDs)."""
    try:
        content = Path(transcript_path).read_text()
        if '/reflect/' in content:
            return True
        return any(session_id in content for session_id in known_session_ids)
    except FileNotFoundError:
        return False
    except Exception as e:
        log_message(f"Error checking reflection session: {e}")
        return False


def is_session_eligible_for_reflection(message_count: int, tool_count: int) -> bool:
    """
    Check if session has sufficient context for meaningful reflection.
    Filters out tool-only sessions that lack user interaction.
    """
    # Must have at least 1 user message (filters pure automation)
    if message_count < config.MIN_USER_MESSAGES:
        return False

    # Must have meaningful exchange (not just a single message)
    if message_count < config.MIN_TOTAL_MESSAGES:
        return False

    # For tool-heavy sessions, require proportional conversation
    if tool_count > 10:
        ratio = message_count / tool_count
        if ratio < config.MIN_TOOL_CALL_RATIO:
            return False

    return True
