import tempfile
import unittest
from pathlib import Path

import vault_files

TEMPLATE = Path(__file__).resolve().parents[1] / "vault-template"


class InitVaultTest(unittest.TestCase):
    def test_init_refreshes_claude_md_and_leaves_inbox(self):
        vault = Path(tempfile.mkdtemp())
        (vault / ".claude").mkdir()
        (vault / ".claude" / "CLAUDE.md").write_text("outdated rules\n")
        (vault / "dashboards").mkdir()
        (vault / "dashboards" / "Thoughts.md").write_text("old dashboard\n")
        (vault / "inbox.md").write_text("my inbox\n")
        vault_files.init_vault(vault, TEMPLATE, [])
        claude = (vault / ".claude" / "CLAUDE.md").read_text()
        dashboard = (vault / "dashboards" / "Thoughts.md").read_text()
        self.assertIn("thoughts/", claude)
        self.assertNotIn("outdated rules", claude)
        self.assertIn("Updated", dashboard)
        self.assertNotIn("old dashboard", dashboard)
        self.assertEqual((vault / "inbox.md").read_text(), "my inbox\n")
