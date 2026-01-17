#!/usr/bin/env python3
"""
Tests for the Reflect plugin.
"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

# Add scripts directory to path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

# Import from the new package structure
from reflect import config
from reflect import database
from reflect import parser
from reflect import utils

class TestTranscriptParsing(unittest.TestCase):
    """Tests for transcript parsing."""

    def setUp(self):
        self.fixtures_dir = Path(__file__).parent / "fixtures"

    def test_parse_sample_transcript(self):
        """Test parsing the sample JSONL transcript."""
        stats = parser.parse_transcript(str(self.fixtures_dir / "sample.jsonl"))

        self.assertEqual(stats["message_count"], 2)
        self.assertEqual(stats["tool_count"], 3)
        self.assertIn("read", stats["tools_used"])
        self.assertIn("edit", stats["tools_used"])
        self.assertIn("bash", stats["tools_used"])
        self.assertEqual(stats["started_at"], "2025-01-17T10:00:00.000Z")
        self.assertEqual(stats["ended_at"], "2025-01-17T10:01:30.000Z")

    def test_parse_nonexistent_file(self):
        """Test parsing a file that doesn't exist."""
        stats = parser.parse_transcript("/nonexistent/file.jsonl")

        self.assertEqual(stats["message_count"], 0)
        self.assertEqual(stats["tool_count"], 0)
        self.assertEqual(stats["tools_used"], [])

    def test_parse_empty_file(self):
        """Test parsing an empty file."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
            pass

        try:
            stats = parser.parse_transcript(f.name)
            self.assertEqual(stats["message_count"], 0)
            self.assertEqual(stats["tool_count"], 0)
        finally:
            os.unlink(f.name)


class TestDatabase(unittest.TestCase):
    """Tests for database operations."""

    def setUp(self):
        # Use temporary database
        self.temp_dir = tempfile.mkdtemp()
        self.original_db_path = config.DB_PATH
        config.DB_PATH = Path(self.temp_dir) / "test.db"
        config.DATA_DIR = Path(self.temp_dir)
        database.init_db()

    def tearDown(self):
        config.DB_PATH = self.original_db_path
        import shutil
        shutil.rmtree(self.temp_dir)

    def test_init_db_creates_tables(self):
        """Test that init_db creates all required tables."""
        conn = database.get_connection()
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        tables = {row["name"] for row in cursor.fetchall()}
        conn.close()

        self.assertIn("projects", tables)
        self.assertIn("sessions", tables)
        self.assertIn("improvements", tables)

    def test_get_or_create_project(self):
        """Test project creation and retrieval."""
        conn = database.get_connection()

        # Create project
        project_id = database.get_or_create_project(conn, "/test/project")
        self.assertIsNotNone(project_id)

        # Get same project
        same_id = database.get_or_create_project(conn, "/test/project")
        self.assertEqual(project_id, same_id)

        conn.close()

    def test_insert_improvement(self):
        """Test improvement insertion."""
        conn = database.get_connection()

        imp = {
            "type": "process",
            "title": "Test Improvement",
            "content": "Test content",
            "confidence": "high",
            "target_type": "project_skill",
            "target_path": "/test/path",
        }

        imp_id = database.insert_improvement(conn, imp)
        self.assertGreater(imp_id, 0)

        # Verify it was inserted
        retrieved = database.get_improvement(conn, imp_id)
        self.assertEqual(retrieved["title"], "Test Improvement")
        self.assertEqual(retrieved["type"], "process")
        self.assertEqual(retrieved["status"], "pending")

        conn.close()

    def test_duplicate_improvement_rejected(self):
        """Test that duplicate improvements are rejected."""
        conn = database.get_connection()

        imp = {
            "type": "automation",
            "title": "Duplicate Test",
            "content": "Same content",
            "confidence": "medium",
            "target_path": "/same/path",
        }

        # First insert succeeds
        first_id = database.insert_improvement(conn, imp)
        self.assertGreater(first_id, 0)

        # Second insert returns -1 (duplicate)
        second_id = database.insert_improvement(conn, imp)
        self.assertEqual(second_id, -1)

        conn.close()

    def test_update_improvement_status(self):
        """Test status updates."""
        conn = database.get_connection()

        imp = {
            "type": "knowledge",
            "title": "Status Test",
            "content": "Test content",
            "confidence": "low",
        }
        imp_id = database.insert_improvement(conn, imp)

        # Update to rejected
        success = database.update_improvement_status(
            conn, imp_id, "rejected", "Not needed"
        )
        self.assertTrue(success)

        # Verify
        retrieved = database.get_improvement(conn, imp_id)
        self.assertEqual(retrieved["status"], "rejected")
        self.assertEqual(retrieved["rejection_reason"], "Not needed")
        self.assertIsNotNone(retrieved["resolved_at"])

        conn.close()


class TestPathValidation(unittest.TestCase):
    """Tests for path validation."""

    def test_valid_claude_path(self):
        """Test that paths in ~/.claude are valid."""
        home = str(Path.home())
        valid = utils.validate_target_path(
            f"{home}/.claude/skills/test.md"
        )
        self.assertTrue(valid)

    def test_valid_project_path(self):
        """Test that paths in project are valid."""
        valid = utils.validate_target_path(
            "/project/src/test.ts",
            project_path="/project"
        )
        self.assertTrue(valid)

    def test_relative_project_path(self):
        """Test that relative paths are resolved against project root."""
        valid = utils.validate_target_path(
            "src/test.ts",
            project_path="/project"
        )
        self.assertTrue(valid)

    def test_relative_path_without_project_root_invalid(self):
        """Test that relative paths are invalid without a project root."""
        valid = utils.validate_target_path("src/test.ts")
        self.assertFalse(valid)

    def test_invalid_path_outside_allowed(self):
        """Test that paths outside allowed locations are invalid."""
        valid = utils.validate_target_path(
            "/etc/passwd"
        )
        self.assertFalse(valid)

    def test_invalid_path_traversal(self):
        """Test that path traversal attempts are caught."""
        home = str(Path.home())
        # This resolves to outside ~/.claude
        valid = utils.validate_target_path(
            f"{home}/.claude/../../../etc/passwd"
        )
        self.assertFalse(valid)


class TestContentHash(unittest.TestCase):
    """Tests for content hashing/deduplication."""

    def test_same_content_same_hash(self):
        """Test that same content produces same hash."""
        import hashlib

        content = "test content"
        path = "/test/path"

        hash1 = hashlib.sha256((content + path).encode()).hexdigest()[:16]
        hash2 = hashlib.sha256((content + path).encode()).hexdigest()[:16]

        self.assertEqual(hash1, hash2)

    def test_different_content_different_hash(self):
        """Test that different content produces different hash."""
        import hashlib

        path = "/test/path"

        hash1 = hashlib.sha256(("content1" + path).encode()).hexdigest()[:16]
        hash2 = hashlib.sha256(("content2" + path).encode()).hexdigest()[:16]

        self.assertNotEqual(hash1, hash2)


if __name__ == "__main__":
    unittest.main()
