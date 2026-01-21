"""Tests for parser module."""

import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from reflect.parser import parse_transcript, format_transcript, is_session_eligible_for_reflection


class TestParseTranscript(unittest.TestCase):
    """Tests for transcript parsing."""

    def test_parse_simple_format(self):
        """Test parsing simple format transcript."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "test.jsonl"
            lines = [
                json.dumps({"type": "user", "content": "Hello", "timestamp": "2025-01-01T10:00:00Z"}),
                json.dumps({"type": "tool_use", "tool_name": "Read", "timestamp": "2025-01-01T10:00:01Z"}),
                json.dumps({"type": "tool_use", "tool_name": "Edit", "timestamp": "2025-01-01T10:00:02Z"}),
            ]
            path.write_text("\n".join(lines))

            stats = parse_transcript(str(path))

            self.assertEqual(stats["message_count"], 1)
            self.assertEqual(stats["tool_count"], 2)
            self.assertEqual(set(stats["tools_used"]), {"Edit", "Read"})

    def test_parse_empty_file(self):
        """Test parsing empty transcript."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "empty.jsonl"
            path.write_text("")

            stats = parse_transcript(str(path))

            self.assertEqual(stats["message_count"], 0)
            self.assertEqual(stats["tool_count"], 0)

    def test_parse_nonexistent_file(self):
        """Test parsing nonexistent file returns empty stats."""
        stats = parse_transcript("/nonexistent/file.jsonl")
        self.assertEqual(stats["message_count"], 0)
        self.assertEqual(stats["tool_count"], 0)


class TestFormatTranscript(unittest.TestCase):
    """Tests for transcript formatting."""

    def test_format_user_messages(self):
        """Test formatting user messages."""
        transcript = [
            {"type": "user", "content": "Hello world"},
            {"type": "tool", "tool": "Read", "input": {"file_path": "/test.py"}},
        ]

        result = format_transcript(transcript)

        self.assertIn("[USER 1]", result)
        self.assertIn("Hello world", result)
        self.assertIn("Read:", result)

    def test_format_respects_limit(self):
        """Test that limit parameter works."""
        transcript = [{"type": "user", "content": f"Message {i}"} for i in range(100)]

        result = format_transcript(transcript, limit=5)

        self.assertIn("[USER 5]", result)
        self.assertNotIn("[USER 6]", result)


class TestSessionEligibility(unittest.TestCase):
    """Tests for session eligibility checking."""

    def test_eligible_session(self):
        """Test session with enough messages is eligible."""
        self.assertTrue(is_session_eligible_for_reflection(5, 10))

    def test_no_messages_ineligible(self):
        """Test session with no messages is ineligible."""
        self.assertFalse(is_session_eligible_for_reflection(0, 10))

    def test_single_message_ineligible(self):
        """Test session with single message is ineligible."""
        self.assertFalse(is_session_eligible_for_reflection(1, 0))

    def test_tool_heavy_low_ratio_ineligible(self):
        """Test tool-heavy session with low message ratio is ineligible."""
        # 2 messages, 100 tools = 0.02 ratio (below 0.3 threshold)
        self.assertFalse(is_session_eligible_for_reflection(2, 100))


if __name__ == "__main__":
    unittest.main()
