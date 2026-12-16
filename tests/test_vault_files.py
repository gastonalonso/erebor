import tempfile
import unittest
from pathlib import Path

import vault_files

TEMPLATE = Path(__file__).resolve().parents[1] / "vault-template"


class InitVaultTest(unittest.TestCase):
    def test_init_refreshes_the_guide_and_leaves_inbox(self):
        vault = Path(tempfile.mkdtemp())
        (vault / ".claude").mkdir()
        (vault / ".claude" / "CLAUDE.md").write_text("outdated rules\n")
        (vault / "cloth.md").write_text("stale misnamed guide\n")
        (vault / "dashboards").mkdir()
        (vault / "dashboards" / "Thoughts.md").write_text("old dashboard\n")
        (vault / "dashboards" / "Due.md").write_text("old due dashboard\n")
        (vault / "inbox.md").write_text("my inbox\n")
        vault_files.init_vault(vault, TEMPLATE, [])
        guide = (vault / ".claude" / "CLAUDE.md").read_text()
        dashboard = (vault / "dashboards" / "Thoughts.md").read_text()
        due = (vault / "dashboards" / "Due.md").read_text()
        self.assertIn("adrs/drafts/", guide)
        self.assertIn("thoughts/", guide)
        self.assertIn("(due YYYY-MM-DD)", guide)
        self.assertNotIn("outdated rules", guide)
        self.assertNotIn("cloth.md", guide)
        self.assertIn("Updated", dashboard)
        self.assertNotIn("old dashboard", dashboard)
        self.assertIn("Overdue", due)
        self.assertNotIn("old due dashboard", due)
        self.assertEqual((vault / "inbox.md").read_text(), "my inbox\n")
        self.assertFalse((vault / "agent-inbox.md").exists())
        # Init must not create or refresh cloth.md; a leftover file stays put.
        self.assertEqual((vault / "cloth.md").read_text(), "stale misnamed guide\n")
