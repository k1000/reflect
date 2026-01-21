"""Tests for utils module."""

import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from reflect.utils import resolve_target_path, validate_target_path


class TestResolveTargetPath(unittest.TestCase):
    """Tests for path resolution."""

    def test_absolute_path(self):
        """Test resolving absolute path."""
        result = resolve_target_path("/tmp/test.txt")
        self.assertEqual(result, Path("/tmp/test.txt").resolve())

    def test_relative_path_with_project(self):
        """Test resolving relative path with project root."""
        result = resolve_target_path("subdir/file.txt", "/project")
        self.assertEqual(result, Path("/project/subdir/file.txt").resolve())

    def test_relative_path_without_project(self):
        """Test relative path without project returns None."""
        result = resolve_target_path("subdir/file.txt")
        self.assertIsNone(result)

    def test_home_expansion(self):
        """Test tilde expansion."""
        result = resolve_target_path("~/test.txt")
        self.assertEqual(result, (Path.home() / "test.txt").resolve())


class TestValidateTargetPath(unittest.TestCase):
    """Tests for path validation."""

    def test_claude_dir_allowed(self):
        """Test paths in ~/.claude are allowed."""
        self.assertTrue(validate_target_path("~/.claude/agents/test.md"))

    def test_project_dir_allowed(self):
        """Test paths in project directory are allowed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            self.assertTrue(validate_target_path(f"{tmpdir}/file.txt", tmpdir))

    def test_outside_allowed_rejected(self):
        """Test paths outside allowed locations are rejected."""
        self.assertFalse(validate_target_path("/etc/passwd"))
        self.assertFalse(validate_target_path("/tmp/random.txt"))


if __name__ == "__main__":
    unittest.main()
