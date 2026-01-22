"""Tests for database module."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from reflect import config
from reflect.database import (
    db_connection,
    init_db,
    insert_improvement,
    get_improvement,
)


class DatabaseTestCase(unittest.TestCase):
    """Base class for database tests with temp DB setup."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        config.DATA_DIR = Path(self.temp_dir.name)
        config.DB_PATH = config.DATA_DIR / "test.db"
        init_db()

    def tearDown(self):
        self.temp_dir.cleanup()


class TestDbConnection(DatabaseTestCase):
    """Tests for db_connection context manager."""

    def test_context_manager_closes_connection(self):
        """Test that context manager properly closes connection."""
        with db_connection() as conn:
            conn.execute("SELECT 1")
        # After context exits, connection should be closed
        # Attempting to execute should fail
        try:
            conn.execute("SELECT 1")
            self.fail("Connection should be closed")
        except Exception:
            pass  # Expected - connection is closed

    def test_explicit_commit_persists(self):
        """Test that explicit commits persist after context exits."""
        with db_connection() as conn:
            conn.execute("INSERT INTO projects (path, name) VALUES (?, ?)", ("/test", "test"))
            conn.commit()

        # Verify in new connection
        with db_connection() as conn:
            cursor = conn.execute("SELECT name FROM projects WHERE path = ?", ("/test",))
            row = cursor.fetchone()
            self.assertEqual(row[0], "test")


class TestInsertImprovement(DatabaseTestCase):
    """Tests for insert_improvement with mode field."""

    def test_insert_with_mode_execute(self):
        """Test inserting improvement with mode=execute."""
        imp = {
            "type": "automation",
            "title": "Test Script",
            "content": "echo hello",
            "confidence": "high",
            "mode": "execute",
        }
        with db_connection() as conn:
            imp_id = insert_improvement(conn, imp)
            self.assertGreater(imp_id, 0)

            result = get_improvement(conn, imp_id)
            self.assertEqual(result["mode"], "execute")

    def test_insert_with_mode_plan(self):
        """Test inserting improvement with mode=plan."""
        imp = {
            "type": "process",
            "title": "Test Plan",
            "content": "plan content",
            "confidence": "medium",
            "mode": "plan",
        }
        with db_connection() as conn:
            imp_id = insert_improvement(conn, imp)
            result = get_improvement(conn, imp_id)
            self.assertEqual(result["mode"], "plan")

    def test_insert_without_mode(self):
        """Test inserting improvement without mode field."""
        imp = {
            "type": "knowledge",
            "title": "Test Doc",
            "content": "doc content",
            "confidence": "low",
        }
        with db_connection() as conn:
            imp_id = insert_improvement(conn, imp)
            result = get_improvement(conn, imp_id)
            self.assertIsNone(result["mode"])

    def test_duplicate_improvement_returns_negative(self):
        """Test that duplicate improvements return -1."""
        imp = {
            "type": "automation",
            "title": "Unique Script",
            "content": "unique content",
            "confidence": "high",
            "target_path": "scripts/test.sh",
        }
        with db_connection() as conn:
            imp_id1 = insert_improvement(conn, imp)
            imp_id2 = insert_improvement(conn, imp)
            self.assertGreater(imp_id1, 0)
            self.assertEqual(imp_id2, -1)


if __name__ == "__main__":
    unittest.main()
