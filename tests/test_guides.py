import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def text(path):
    return (REPO / path).read_text()


class GuideTest(unittest.TestCase):
    def test_cloth_is_the_adr_guide_and_claude_only_points_at_it(self):
        guide = text("vault-template/cloth.md")
        pointer = text("vault-template/.claude/CLAUDE.md")
        self.assertIn("adrs/drafts/<product>/<slug>.md", guide)
        self.assertIn("- [ ] Approved", guide)
        self.assertIn("ADRs (draft):", guide)
        self.assertIn("not guess a folder", guide.casefold())
        self.assertIn("cloth.md", pointer)
        self.assertNotIn("## Decisions", pointer)

    def test_ingest_routes_architecture_and_still_merges_the_rest(self):
        prompt = text("prompt.md")
        self.assertIn("Read `cloth.md`", prompt)
        self.assertIn("adrs/drafts/<product>/<slug>.md", prompt)
        self.assertIn("`- [ ] Approved`", prompt)
        self.assertIn("do not guess a folder", prompt)
        self.assertIn("## Decisions", prompt)
        self.assertIn("ADRs (draft):", prompt)
        self.assertIn("Do not write `adrs/<product>/`", prompt)
        self.assertIn("`adrs/drafts/`", prompt)

    def test_upkeep_does_not_accept_or_copy_an_adr(self):
        upkeep = text("upkeep.md")
        self.assertIn("Do not copy an ADR", upkeep)
        self.assertIn("Never modify `cloth.md`, `adrs/`", upkeep)

    def test_skill_writes_drafts_and_discovers_by_product(self):
        skill = text("skills/knowledge-vault/SKILL.md")
        self.assertIn("adrs/<product>/<slug>.md", skill)
        self.assertIn("adrs/drafts/<product>/<slug>.md", skill)
        self.assertIn("Do not check Approved", skill)
        self.assertIn("Do not guess", skill)
        self.assertIn("without waiting for a yes", skill)
