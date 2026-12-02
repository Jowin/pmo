import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CopilotFilesInSync(unittest.TestCase):
    def test_generated_copilot_files_match_skills(self):
        r = subprocess.run([sys.executable, str(ROOT / "bin" / "sync-copilot"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_instructions_exist(self):
        self.assertTrue((ROOT / ".github" / "copilot-instructions.md").is_file())
