import json

def parse_transcript(path: str) -> dict:
    """Parse JSONL transcript and extract stats."""
    tools = set()
    tool_count = 0
    message_count = 0
    started_at = None
    ended_at = None

    try:
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                ts = entry.get("timestamp")
                if started_at is None:
                    started_at = ts
                ended_at = ts

                entry_type = entry.get("type")
                if entry_type == "user":
                    message_count += 1
                elif entry_type == "tool_use":
                    tool_count += 1
                    tool_name = entry.get("tool_name")
                    if tool_name:
                        tools.add(tool_name)
    except FileNotFoundError:
        pass

    return {
        "message_count": message_count,
        "tool_count": tool_count,
        "tools_used": sorted(tools),
        "started_at": started_at,
        "ended_at": ended_at,
    }
