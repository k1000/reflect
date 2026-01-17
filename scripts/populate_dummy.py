
import sys
import os
from pathlib import Path

# Add scripts directory to path
sys.path.insert(0, str(Path(__file__).parent))

from reflect.database import get_connection, get_or_create_project, insert_improvement

def main():
    conn = get_connection()
    cwd = os.getcwd()
    project_id = get_or_create_project(conn, cwd)
    
    imp = {
        "type": "process",
        "title": "Export Verification Improvement",
        "description": "This is a test improvement for export feature verification.",
        "content": "def hello():\n    print('Hello World')",
        "confidence": "high",
        "target_type": "project_skill",
        "target_path": "test_skill.md",
        "rationale": "Testing export feature."
    }
    
    imp_id = insert_improvement(conn, imp, project_id=project_id)
    print(f"Created improvement {imp_id}")
    conn.close()

if __name__ == "__main__":
    main()
