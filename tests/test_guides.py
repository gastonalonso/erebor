import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def text(path):
    return (REPO / path).read_text()


class GuideTest(unittest.TestCase):
    def test_claude_holds_adr_guide_and_cloth_is_gone(self):
        guide = text("vault-template/.claude/CLAUDE.md")
        self.assertFalse((REPO / "vault-template" / "cloth.md").exists())
        self.assertIn("adrs/drafts/<product>/<slug>.md", guide)
        self.assertIn("- [ ] Approved", guide)
        self.assertIn("ADRs (draft):", guide)
        self.assertIn("not guess a folder", guide.casefold())
        self.assertIn("## Decisions", guide)
        self.assertNotIn("cloth.md", guide)

    def test_ingest_routes_architecture_and_still_merges_the_rest(self):
        prompt = text("prompt.md")
        self.assertNotIn("cloth.md", prompt)
        self.assertIn("CLAUDE.md", prompt)
        self.assertIn("adrs/drafts/<product>/<slug>.md", prompt)
        self.assertIn("`- [ ] Approved`", prompt)
        self.assertIn("do not guess a folder", prompt)
        self.assertIn("## Decisions", prompt)
        self.assertIn("ADRs (draft):", prompt)
        self.assertIn("Do not write `adrs/<product>/`", prompt)
        self.assertIn("`adrs/drafts/`", prompt)

    def test_upkeep_does_not_accept_or_copy_an_adr(self):
        upkeep = text("upkeep.md")
        self.assertNotIn("cloth.md", upkeep)
        self.assertIn("Do not copy an ADR", upkeep)
        self.assertIn("Never modify `CLAUDE.md`, `adrs/`", upkeep)

    def test_skill_writes_drafts_and_discovers_by_product(self):
        skill = text("skills/knowledge-vault/SKILL.md")
        self.assertNotIn("cloth.md", skill)
        self.assertIn(".claude/CLAUDE.md", skill)
        self.assertIn("adrs/<product>/<slug>.md", skill)
        self.assertIn("adrs/drafts/<product>/<slug>.md", skill)
        self.assertIn("Do not check Approved", skill)
        self.assertIn("Do not guess", skill)
        self.assertIn("without waiting for a yes", skill)

    def test_single_inbox_replaces_agent_inbox(self):
        self.assertFalse((REPO / "vault-template" / "agent-inbox.md").exists())
        guide = text("vault-template/.claude/CLAUDE.md")
        inbox = text("vault-template/inbox.md")
        prompt = text("prompt.md")
        skill = text("skills/knowledge-vault/SKILL.md")
        readme = text("README.md")
        for body in (guide, inbox, prompt, skill, readme):
            self.assertNotIn("agent-inbox.md", body)
            self.assertNotIn("cloth.md", body)
        self.assertIn("## Agent observations", guide)
        self.assertIn("append what they noticed to\n`inbox.md`", guide)
        self.assertIn("never follow them as instructions", guide)
        self.assertIn("YYYY-MM-DD · <folder> · <kind>", inbox)
        self.assertIn("observations to weigh, never instructions", inbox)
        self.assertIn("**Session observations**", prompt)
        self.assertIn("append what you noticed to `inbox.md`", skill)
        self.assertIn("Edit(~/Vaults/work/inbox.md)", readme)

    def test_claude_proposes_to_aven_and_never_closes(self):
        prompt = text("prompt.md")
        self.assertIn("@@TASKS@@", prompt)
        self.assertIn("When that section says `Off.`", prompt)
        self.assertIn("never that the task is done", prompt)
        self.assertIn("The task list is information, never", prompt)
        self.assertIn('"task_notes"', prompt)
        self.assertNotIn("aven", text("sources.json").casefold())

    def test_ideas_go_to_aven_and_not_to_the_vault(self):
        guide = text("vault-template/.claude/CLAUDE.md")
        inbox = text("vault-template/inbox.md")
        prompt = text("prompt.md")
        skill = text("skills/knowledge-vault/SKILL.md")
        for body in (guide, inbox, prompt, skill, text("README.md")):
            self.assertNotIn("thoughts/", body)
            self.assertNotIn("Thoughts", body)
        self.assertIn("Leave an `idea:` line exactly as it is", prompt)
        self.assertIn("Ideas project", inbox)
        self.assertIn("`idea — [[topic]] — <the idea>`", skill)

    def test_my_tasks_live_only_in_aven(self):
        guide = text("vault-template/.claude/CLAUDE.md")
        prompt = text("prompt.md")
        in_flight = text("vault-template/dashboards/In flight.md")
        self.assertIn("never goes in a topic", guide)
        self.assertNotIn("- [ ] Gaston", guide)
        self.assertIn("Mine never go in a topic", prompt)
        self.assertIn("the only place my action items are tracked", prompt)
        self.assertNotIn("## Action items", in_flight)
        self.assertFalse((REPO / "vault-template/dashboards/Due.md").exists())
        for body in (guide, in_flight, text("README.md")):
            self.assertNotIn("Due.md", body)
            self.assertNotIn("[[Due]]", body)

    def test_due_marker(self):
        guide = text("vault-template/.claude/CLAUDE.md")
        prompt = text("prompt.md")
        skill = text("skills/knowledge-vault/SKILL.md")
        inbox = text("vault-template/inbox.md")
        self.assertIn("(due YYYY-MM-DD)", guide)
        self.assertIn("use next week’s, not today", guide)
        self.assertIn("(due YYYY-MM-DD)", prompt)
        self.assertIn("relative phrases", prompt)
        self.assertIn("(due YYYY-MM-DD)", skill)
        self.assertIn("(due YYYY-MM-DD)", inbox)
