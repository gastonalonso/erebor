import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def text(path):
    return (REPO / path).read_text()


class GuideTest(unittest.TestCase):
    def test_adrs_are_gone(self):
        guides = [
            "vault-template/.claude/CLAUDE.md",
            "vault-template/inbox.md",
            "prompt.md",
            "upkeep.md",
            "skills/knowledge-vault/SKILL.md",
            "README.md",
        ]
        for path in guides:
            self.assertNotRegex(text(path), r"(?i)\badrs?\b")
        self.assertFalse((REPO / "vault-template/adrs").exists())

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

    def test_inbox_takes_no_tasks_of_mine_and_no_ideas(self):
        guide = text("vault-template/.claude/CLAUDE.md")
        inbox = text("vault-template/inbox.md")
        prompt = text("prompt.md")
        skill = text("skills/knowledge-vault/SKILL.md")
        self.assertIn("` — not filed: add it to Aven`", prompt)
        self.assertIn("to-dos and ideas go in Aven, not here", inbox)
        self.assertIn("My own action items and ideas don't\n  belong", guide)
        self.assertIn("never\nin the vault or `inbox.md`", skill)
        for body in (guide, inbox, skill):
            self.assertNotIn("idea:", body)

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
