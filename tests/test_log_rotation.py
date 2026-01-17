import shutil
import os
import sys
import unittest
import tempfile
from pathlib import Path

# Add scripts directory to path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from reflect import utils, config

class TestLogRotation(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.original_data_dir = config.DATA_DIR
        config.DATA_DIR = Path(self.temp_dir)
        config.LOG_PATH = config.DATA_DIR / "reflection.log"

    def tearDown(self):
        config.DATA_DIR = self.original_data_dir
        shutil.rmtree(self.temp_dir)

    def test_log_rotation(self):
        # Create a dummy large log file (> 1MB)
        with open(config.LOG_PATH, "wb") as f:
            f.seek(1024 * 1024 + 1)
            f.write(b"0")
        
        # Log a message to trigger rotation
        utils.log_message("New log message")

        # Check if backup exists
        backup_path = config.LOG_PATH.with_suffix(".log.1")
        self.assertTrue(backup_path.exists(), "Backup log file created")
        
        # Check if new log file started fresh
        self.assertTrue(config.LOG_PATH.exists(), "New log file created")
        self.assertLess(config.LOG_PATH.stat().st_size, 1000, "New log file should be small")

if __name__ == "__main__":
    unittest.main()
