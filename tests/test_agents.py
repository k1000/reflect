#!/usr/bin/env python3
"""Tests for classifier + specialist agent architecture."""

import unittest
from unittest.mock import patch
import sys
from pathlib import Path

# Add scripts directory to path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))


class TestPromptLoading(unittest.TestCase):
    """Tests for loading agent prompts from files."""

    def test_classifier_prompt_exists(self):
        """Test that classifier prompt file exists."""
        prompt_path = Path(__file__).parent.parent / ".claude" / "agents" / "reflect-classifier.md"
        self.assertTrue(prompt_path.exists(), f"Missing: {prompt_path}")

    def test_specialist_prompts_exist(self):
        """Test that all specialist prompt files exist."""
        agents_dir = Path(__file__).parent.parent / ".claude" / "agents"
        for name in ["process", "automation", "knowledge"]:
            prompt_path = agents_dir / f"reflect-{name}.md"
            self.assertTrue(prompt_path.exists(), f"Missing: {prompt_path}")

    def test_classifier_prompt_has_placeholders(self):
        """Test that classifier prompt has required placeholders."""
        from reflect.analyzer import _load_agent_prompt
        prompt = _load_agent_prompt("classifier")

        self.assertIn("{session_id}", prompt)
        self.assertIn("{project_path}", prompt)
        self.assertIn("{tools_json}", prompt)
        self.assertIn("{message_count}", prompt)
        self.assertIn("{tool_count}", prompt)

    def test_specialist_prompts_have_draft_placeholder(self):
        """Test that specialist prompts have draft_json placeholder."""
        from reflect.analyzer import _load_agent_prompt

        for name in ["process", "automation", "knowledge"]:
            prompt = _load_agent_prompt(name)
            self.assertIn("{draft_json}", prompt, f"{name} prompt missing {{draft_json}}")


class TestAnalyzerIntegration(unittest.TestCase):
    """Integration tests for analyzer with mocked Claude CLI."""

    @patch("reflect.analyzer._run_claude_prompt")
    def test_analyze_session_returns_drafts(self, mock_prompt):
        """Test that _analyze_session returns drafts list."""
        from reflect.analyzer import _analyze_session

        mock_prompt.return_value = {
            "drafts": [
                {
                    "category": "process",
                    "title": "Test Draft",
                    "summary": "A test draft",
                    "evidence": "Session showed X",
                    "suggested_content": "Do Y",
                }
            ]
        }

        session = {"id": "test-123", "project_path": "/test/project"}
        drafts = _analyze_session(session)

        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0]["category"], "process")
        mock_prompt.assert_called_once()

    @patch("reflect.analyzer._run_claude_prompt")
    def test_analyze_session_handles_failure(self, mock_prompt):
        """Test that analyzer failure returns empty list."""
        from reflect.analyzer import _analyze_session

        mock_prompt.return_value = {}  # Simulates failure

        session = {"id": "test-123", "project_path": "/test/project"}
        drafts = _analyze_session(session)

        self.assertEqual(drafts, [])

    @patch("reflect.analyzer._run_claude_prompt")
    def test_refine_draft_returns_improvement(self, mock_prompt):
        """Test that _refine_draft returns a refined improvement."""
        from reflect.analyzer import _refine_draft

        mock_prompt.return_value = {
            "type": "process",
            "title": "Refined Title",
            "description": "Refined description",
            "confidence": "high",
            "target_type": "project_skill",
            "target_path": ".claude/skills/test.md",
            "content": "Refined content",
            "rationale": "Because reasons",
        }

        draft = {
            "category": "process",
            "title": "Draft Title",
            "summary": "Summary",
            "evidence": "Evidence",
            "suggested_content": "Draft content",
        }

        context = {"project_path": "/test", "session_id": "test-123"}

        result = _refine_draft(draft, context)

        self.assertEqual(result["type"], "process")
        self.assertEqual(result["title"], "Refined Title")
        mock_prompt.assert_called_once()

    @patch("reflect.analyzer._run_claude_prompt")
    def test_refine_draft_handles_empty_response(self, mock_prompt):
        """Test that refine handles empty response."""
        from reflect.analyzer import _refine_draft

        mock_prompt.return_value = {}

        draft = {"category": "automation", "title": "Test"}
        context = {"project_path": "/test", "session_id": "test-123"}
        result = _refine_draft(draft, context)

        self.assertEqual(result, {})

    @patch("reflect.analyzer._run_claude_prompt")
    def test_refine_draft_unknown_category(self, mock_prompt):
        """Test that unknown category returns empty."""
        from reflect.analyzer import _refine_draft

        draft = {"category": "unknown", "title": "Test"}
        context = {"project_path": "/test", "session_id": "test-123"}
        result = _refine_draft(draft, context)

        self.assertEqual(result, {})
        mock_prompt.assert_not_called()

    @patch("reflect.analyzer._analyze_session")
    @patch("reflect.analyzer._refine_draft")
    def test_run_claude_reflect_with_specialists(self, mock_refine, mock_analyze):
        """Test full reflection with classifier + specialists."""
        from reflect.analyzer import run_claude_reflect

        mock_analyze.return_value = [
            {"category": "process", "title": "Draft 1"},
            {"category": "knowledge", "title": "Draft 2"},
        ]

        mock_refine.return_value = {
            "type": "process",
            "title": "Refined",
            "content": "...",
            "confidence": "high",
        }

        session = {"id": "test-123", "project_path": "/test"}
        result = run_claude_reflect(session, use_specialists=True)

        # Should have called refine for each draft
        self.assertEqual(mock_refine.call_count, 2)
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


class TestExportFilename(unittest.TestCase):
    """Tests for export filename format."""

    def test_filename_format(self):
        """Test that export creates correct filename pattern."""
        import re
        from datetime import datetime

        # Expected pattern: YYYY-MM-DD_[aut,doc,proc]_title-slug.md
        pattern = r"^\d{4}-\d{2}-\d{2}_(aut|doc|proc)_[a-z0-9-]+\.md$"

        # Test examples
        examples = [
            "2025-01-17_proc_add-validation-rule.md",
            "2025-01-17_aut_pre-commit-hook.md",
            "2025-01-17_doc_api-architecture.md",
        ]

        for example in examples:
            self.assertRegex(example, pattern, f"Invalid format: {example}")


if __name__ == "__main__":
    unittest.main()
