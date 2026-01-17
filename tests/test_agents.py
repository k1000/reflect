#!/usr/bin/env python3
"""Tests for specialized agent module."""

import unittest
from unittest.mock import patch, MagicMock
import sys
from pathlib import Path

# Add scripts directory to path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from reflect.agents.classifier import parse_classification, CLASSIFIER_PROMPT
from reflect.agents.process_agent import PROCESS_PROMPT
from reflect.agents.automation_agent import AUTOMATION_PROMPT
from reflect.agents.knowledge_agent import KNOWLEDGE_PROMPT


class TestClassifierParser(unittest.TestCase):
    """Tests for classifier output parsing."""

    def test_parse_valid_json(self):
        """Test parsing valid JSON output."""
        output = '{"has_process": true, "has_automation": false, "has_knowledge": true, "summary": "test session"}'
        result = parse_classification(output)

        self.assertTrue(result["has_process"])
        self.assertFalse(result["has_automation"])
        self.assertTrue(result["has_knowledge"])
        self.assertEqual(result["summary"], "test session")

    def test_parse_json_with_markdown_wrapper(self):
        """Test parsing JSON wrapped in markdown code block."""
        output = '''```json
{"has_process": true, "has_automation": true, "has_knowledge": false, "summary": "wrapped"}
```'''
        result = parse_classification(output)

        self.assertTrue(result["has_process"])
        self.assertTrue(result["has_automation"])
        self.assertFalse(result["has_knowledge"])

    def test_parse_invalid_json_returns_defaults(self):
        """Test that invalid JSON returns safe defaults."""
        result = parse_classification("not valid json")

        self.assertFalse(result["has_process"])
        self.assertFalse(result["has_automation"])
        self.assertFalse(result["has_knowledge"])
        self.assertEqual(result["summary"], "")

    def test_parse_empty_string_returns_defaults(self):
        """Test that empty string returns safe defaults."""
        result = parse_classification("")

        self.assertFalse(result["has_process"])
        self.assertFalse(result["has_automation"])
        self.assertFalse(result["has_knowledge"])

    def test_parse_partial_json_coerces_to_bool(self):
        """Test that partial JSON coerces values to bool."""
        output = '{"has_process": 1, "has_automation": 0, "has_knowledge": "yes"}'
        result = parse_classification(output)

        self.assertTrue(result["has_process"])
        self.assertFalse(result["has_automation"])
        self.assertTrue(result["has_knowledge"])


class TestPromptStructure(unittest.TestCase):
    """Tests for prompt template structure."""

    def test_classifier_prompt_has_placeholders(self):
        """Test that classifier prompt has required placeholders."""
        self.assertIn("{session_id}", CLASSIFIER_PROMPT)
        self.assertIn("{project_path}", CLASSIFIER_PROMPT)
        self.assertIn("{tools_json}", CLASSIFIER_PROMPT)
        self.assertIn("{message_count}", CLASSIFIER_PROMPT)
        self.assertIn("{tool_count}", CLASSIFIER_PROMPT)

    def test_specialist_prompts_have_session_summary(self):
        """Test that specialist prompts have session_summary placeholder."""
        self.assertIn("{session_summary}", PROCESS_PROMPT)
        self.assertIn("{session_summary}", AUTOMATION_PROMPT)
        self.assertIn("{session_summary}", KNOWLEDGE_PROMPT)

    def test_process_prompt_mentions_target_types(self):
        """Test that process prompt documents target types."""
        self.assertIn("module", PROCESS_PROMPT)
        self.assertIn("project_skill", PROCESS_PROMPT)
        self.assertIn("project_command", PROCESS_PROMPT)
        self.assertIn("agent_script", PROCESS_PROMPT)
        self.assertIn("project_agents", PROCESS_PROMPT)

    def test_automation_prompt_mentions_target_types(self):
        """Test that automation prompt documents target types."""
        self.assertIn("user_script", AUTOMATION_PROMPT)
        self.assertIn("hook", AUTOMATION_PROMPT)

    def test_knowledge_prompt_mentions_target_types(self):
        """Test that knowledge prompt documents target types."""
        self.assertIn("module_readme", KNOWLEDGE_PROMPT)
        self.assertIn("project_readme", KNOWLEDGE_PROMPT)


class TestAnalyzerIntegration(unittest.TestCase):
    """Integration tests for analyzer with mocked Claude CLI."""

    @patch("reflect.analyzer._run_claude_prompt")
    def test_classify_session_calls_claude(self, mock_prompt):
        """Test that classify_session calls Claude CLI."""
        from reflect.analyzer import _classify_session

        mock_prompt.return_value = {
            "has_process": True,
            "has_automation": False,
            "has_knowledge": False,
            "summary": "test",
        }

        session = {"id": "test-123", "project_path": "/test/project"}
        result = _classify_session(session)

        self.assertTrue(result["has_process"])
        mock_prompt.assert_called_once()

    @patch("reflect.analyzer._run_claude_prompt")
    def test_classify_session_handles_failure(self, mock_prompt):
        """Test that classifier failure returns all false."""
        from reflect.analyzer import _classify_session

        mock_prompt.return_value = {}  # Simulates failure

        session = {"id": "test-123", "project_path": "/test/project"}
        result = _classify_session(session)

        self.assertFalse(result["has_process"])
        self.assertFalse(result["has_automation"])
        self.assertFalse(result["has_knowledge"])

    @patch("reflect.analyzer._run_claude_prompt")
    def test_specialist_agent_returns_improvements(self, mock_prompt):
        """Test that specialist agent returns improvements list."""
        from reflect.analyzer import _run_specialist_agent

        mock_prompt.return_value = {
            "improvements": [
                {
                    "type": "process",
                    "title": "Test Improvement",
                    "content": "test content",
                    "confidence": "high",
                }
            ]
        }

        result = _run_specialist_agent("process", "test summary")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "process")
        self.assertEqual(result[0]["title"], "Test Improvement")

    @patch("reflect.analyzer._run_claude_prompt")
    def test_specialist_agent_handles_empty_response(self, mock_prompt):
        """Test that specialist handles empty response."""
        from reflect.analyzer import _run_specialist_agent

        mock_prompt.return_value = {}

        result = _run_specialist_agent("automation", "test summary")

        self.assertEqual(result, [])

    @patch("reflect.analyzer._classify_session")
    @patch("reflect.analyzer._run_specialist_agent")
    def test_run_claude_reflect_with_specialists(self, mock_specialist, mock_classify):
        """Test full reflection with specialists."""
        from reflect.analyzer import run_claude_reflect

        mock_classify.return_value = {
            "has_process": True,
            "has_automation": False,
            "has_knowledge": True,
            "summary": "test",
        }

        mock_specialist.return_value = [
            {"type": "process", "title": "Test", "content": "...", "confidence": "high"}
        ]

        session = {"id": "test-123", "project_path": "/test"}
        result = run_claude_reflect(session, use_specialists=True)

        # Should have called specialist for process and knowledge
        self.assertEqual(mock_specialist.call_count, 2)
        self.assertIn("improvements", result)

    @patch("reflect.analyzer._run_claude_prompt")
    def test_run_claude_reflect_legacy_mode(self, mock_prompt):
        """Test legacy single-prompt mode."""
        from reflect.analyzer import run_claude_reflect

        mock_prompt.return_value = {
            "improvements": [{"type": "process", "title": "Legacy Test", "content": "..."}]
        }

        session = {"id": "test-123", "project_path": "/test"}
        result = run_claude_reflect(session, use_specialists=False)

        self.assertEqual(len(result["improvements"]), 1)
        self.assertEqual(result["improvements"][0]["title"], "Legacy Test")


if __name__ == "__main__":
    unittest.main()
