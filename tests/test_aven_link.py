import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import aven_link

FAKE_AVEN = Path(__file__).with_name("fake_aven.py")
SOURCE = "2026-12-24-dm-sam"
OTHER_SOURCE = "2026-12-28-dm-sam"
NOW = datetime(2026, 11, 10, tzinfo=timezone.utc)


class AvenCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.vault = Path(folder.name) / "vault"
        (self.vault / ".state").mkdir(parents=True)
        (self.vault / "sources/slack").mkdir(parents=True)
        for name in (SOURCE, OTHER_SOURCE):
            (self.vault / f"sources/slack/{name}.md").write_text(
                f'---\nurl: "https://chat.example/{name}"\n---\n'
            )
        self.db = Path(folder.name) / "aven.json"
        self.config = {
            "vault": str(self.vault),
            "aven": {
                "enabled": True,
                "project": "work",
                "bin": str(FAKE_AVEN),
                "db": str(self.db),
            },
        }
        self.pending = self.vault / ".state" / aven_link.PENDING_FILE

    def aven(self, *args, stdin=""):
        command = [str(FAKE_AVEN), "--db", str(self.db), *args]
        subprocess.run(command, input=stdin, text=True, check=True, stdout=-3)

    def user_adds(self, title, project="desktop", description=""):
        self.aven("add", "--project", project, title, stdin=description)

    def tables(self):
        return json.loads(self.db.read_text())

    def change_task(self, index, **fields):
        tables = self.tables()
        tables["tasks"][index].update(fields)
        self.db.write_text(json.dumps(tables))

    def fail(self, what=""):
        marker = Path(f"{self.db}.fail{what}")
        marker.touch()
        self.addCleanup(marker.unlink, missing_ok=True)
        return marker

    def write(self, tasks=(), notes=()):
        result = {"tasks": list(tasks), "task_notes": list(notes)}
        return aven_link.write(self.config, result)

    def ask(self, title="Send the link", **fields):
        return {"title": title, "source": SOURCE, **fields}

    def board(self):
        board = aven_link.read_board(self.config)
        return aven_link.render_board(board, "work", NOW)


class ReadTest(AvenCase):
    def test_off_unless_enabled(self):
        for config in ({}, {"aven": {}}, {"aven": {"enabled": False}}):
            self.assertEqual(aven_link.prompt_section(config), "Off.")

    def test_open_task_shows_ref_project_and_description(self):
        self.user_adds("Fix it", description="One.\nTwo.")
        self.assertIn(
            "- `DES-T000` · desktop · inbox — Fix it — One. Two.",
            self.board(),
        )

    def test_long_description_is_cut(self):
        self.user_adds("Fix it", description="word " * 500)
        self.assertLess(len(self.board()), 500)

    def test_recently_closed_task_is_handled(self):
        self.user_adds("Fix it")
        self.change_task(0, status="done")
        handled = self.board().split("**Handled**")[1]
        self.assertIn("Fix it", handled)

    def test_task_closed_long_ago_is_left_out(self):
        self.user_adds("Fix it")
        self.change_task(0, status="done", updated_at="2026-01-01T00:00:00Z")
        self.assertNotIn("Fix it", self.board())

    def test_task_the_user_deleted_is_left_out(self):
        self.user_adds("Private")
        self.change_task(0, deleted=1)
        self.assertNotIn("Private", self.board())

    def test_deleted_task_from_erebor_stays_handled(self):
        self.write([self.ask()])
        self.change_task(0, deleted=1, updated_at="2026-01-01T00:00:00Z")
        handled = self.board().split("**Handled**")[1]
        self.assertIn(f"from [[{SOURCE}]] — Send the link", handled)

    def test_deleted_project_is_not_offered(self):
        self.user_adds("Fix it")
        tables = self.tables()
        tables["projects"][0]["deleted"] = 1
        self.db.write_text(json.dumps(tables))
        self.assertIn("Projects: none.", self.board())

    def test_unreadable_aven_does_not_stop_the_run(self):
        self.fail()
        section = aven_link.prompt_section(self.config)
        self.assertIn("could not be read", section)

    def test_missing_binary_does_not_stop_the_run(self):
        self.config["aven"]["bin"] = "/nowhere/aven"
        section = aven_link.prompt_section(self.config)
        self.assertIn("could not be read", section)

    def test_refs_grow_until_they_are_unambiguous(self):
        ids = ["ABCD1X", "ABCD2X", "WXYZ1X"]
        refs = [aven_link._short_ref(task_id, ids) for task_id in ids]
        self.assertEqual(refs, ["ABCD1", "ABCD2", "WXYZ"])


class AddTest(AvenCase):
    def test_off_writes_nothing(self):
        self.config["aven"]["enabled"] = False
        self.assertIsNone(self.write([self.ask()]))
        self.assertFalse(self.db.exists())

    def test_new_task_lands_in_the_inbox_with_its_evidence(self):
        self.write([self.ask(description="Sam needs it.", due="2026-12-30")])
        task = self.tables()["tasks"][0]
        self.assertEqual(task["status"], "inbox")
        self.assertEqual(task["due_on"], "2026-12-30")
        self.assertEqual(
            task["description"],
            f"Sam needs it.\n\nFrom Erebor: [[{SOURCE}]] "
            f"https://chat.example/{SOURCE}",
        )
        self.assertEqual(self.tables()["task_metadata"][0]["value"], SOURCE)

    def test_listed_project_is_used(self):
        self.user_adds("Other")
        self.write([self.ask(project="desktop")])
        projects = [p["key"] for p in self.tables()["projects"]]
        self.assertEqual(projects, ["desktop"])

    def test_unlisted_project_falls_back_to_the_default(self):
        self.write([self.ask(project="made-up")])
        projects = [p["key"] for p in self.tables()["projects"]]
        self.assertEqual(projects, ["work"])

    def test_title_that_looks_like_a_flag_is_a_title(self):
        self.write([self.ask("--status done")])
        task = self.tables()["tasks"][0]
        self.assertEqual(
            (task["title"], task["status"]), ("--status done", "inbox")
        )

    def test_bad_due_date_is_dropped(self):
        for index, due in enumerate(("Friday", "2026-02-31", 5)):
            self.write([self.ask(f"Ask {index}", due=due)])
            self.assertEqual(self.tables()["tasks"][index]["due_on"], "")

    def test_open_task_with_the_same_title_is_not_repeated(self):
        self.user_adds("Send the link!")
        report = self.write([self.ask("send the Link")])
        self.assertEqual((report["added"], report["duplicates"]), ([], 1))

    def test_same_ask_twice_in_one_run_is_added_once(self):
        report = self.write([self.ask(), self.ask()])
        self.assertEqual((len(report["added"]), report["duplicates"]), (1, 1))

    def test_dismissed_ask_does_not_come_back(self):
        for dismissal in ({"status": "canceled"}, {"deleted": 1}):
            self.write([self.ask()])
            self.change_task(0, **dismissal)
            self.assertEqual(self.write([self.ask()])["added"], [])

    def test_finished_ask_can_come_from_a_new_source(self):
        self.write([self.ask()])
        self.change_task(0, status="done")
        report = self.write([self.ask(source=OTHER_SOURCE)])
        self.assertEqual(len(report["added"]), 1)

    def test_malformed_proposals_are_rejected(self):
        bad = ["text", {}, self.ask(""), self.ask(source="made-up")]
        report = self.write(bad)
        self.assertEqual(len(report["rejected"]), len(bad))
        self.assertEqual(report["pending"], 0)

    def test_result_without_proposals_is_fine(self):
        for result in ({}, {"tasks": None, "task_notes": "none"}):
            report = aven_link.write(self.config, result)
            self.assertEqual((report["added"], report["errors"]), ([], []))


class NoteTest(AvenCase):
    def news(self, ref="DES-T000", text="PR merged."):
        return {"ref": ref, "source": SOURCE, "text": text}

    def test_note_links_its_source(self):
        self.user_adds("Fix it")
        self.write(notes=[self.news()])
        body = self.tables()["notes"][0]["body"]
        self.assertTrue(body.startswith("PR merged.\n\nFrom Erebor: [["))

    def test_note_changes_nothing_else_about_the_task(self):
        self.user_adds("Fix it")
        before = self.tables()["tasks"]
        self.write(notes=[self.news()])
        self.assertEqual(self.tables()["tasks"], before)

    def test_same_note_is_not_repeated(self):
        self.user_adds("Fix it")
        self.write(notes=[self.news()])
        self.assertEqual(self.write(notes=[self.news()])["duplicates"], 1)
        self.assertEqual(len(self.tables()["notes"]), 1)

    def test_closed_or_unknown_task_gets_no_note(self):
        self.user_adds("Fix it")
        self.change_task(0, status="done")
        report = self.write(notes=[self.news(), self.news(ref="DES-XXXX")])
        self.assertEqual(len(report["rejected"]), 2)
        self.assertEqual(self.tables()["notes"], [])


class IdeaTest(AvenCase):
    INTRO = "# Inbox\n\nTo add an idea, write `- idea: the idea`.\n\n"
    FROM_SESSION = "- 2026-12-10 · desktop · idea — Cache it\n"

    def setUp(self):
        super().setUp()
        self.inbox = self.vault / "inbox.md"

    def file(self, *lines):
        self.inbox.write_text(self.INTRO + "".join(lines))
        return aven_link.file_ideas(self.config)

    def left(self):
        return self.inbox.read_text().removeprefix(self.INTRO)

    def test_idea_moves_from_the_inbox_to_its_project(self):
        report = self.file("- idea: Cache the manifest\n")
        project = self.tables()["projects"][0]
        task = self.tables()["tasks"][0]
        self.assertEqual((project["key"], project["name"]), ("ideas", "Ideas"))
        self.assertEqual(task["project_id"], project["id"])
        self.assertEqual(
            (task["title"], task["status"]), ("Cache the manifest", "inbox")
        )
        self.assertEqual(self.left(), "")
        self.assertEqual((len(report["added"]), report["waiting"]), (1, 0))

    def test_project_is_created_once(self):
        self.file("- idea: One\n")
        self.file("- idea: Two\n")
        self.assertEqual(len(self.tables()["projects"]), 1)

    def test_other_lines_stay(self):
        others = "- [ ] Ask Sam\n- [[checkout]] — an idea: no\n"
        self.file(others, "- idea: Cache it\n")
        self.assertEqual(self.left(), others)

    def test_inbox_without_ideas_is_left_alone(self):
        self.assertIsNone(self.file("- [ ] Ask Sam\n"))
        self.assertFalse(self.db.exists())

    def test_off_leaves_the_line(self):
        self.config["aven"]["enabled"] = False
        self.assertIsNone(self.file("- idea: Cache it\n"))
        self.assertEqual(self.left(), "- idea: Cache it\n")

    def test_link_and_indented_lines_go_in_the_description(self):
        self.file("- idea: [[checkout]] — Cache it\n  Per build.\n", "- x\n")
        task = self.tables()["tasks"][0]
        self.assertEqual(task["title"], "Cache it")
        self.assertEqual(
            task["description"], "Per build.\n\nAbout [[checkout]]"
        )
        self.assertEqual(self.left(), "- x\n")

    def test_long_idea_is_kept_whole_in_the_description(self):
        text = " ".join(["word"] * 100)
        self.file(f"- idea: {text}\n")
        self.assertEqual(self.tables()["tasks"][0]["description"], text)

    def test_session_idea_says_where_it_came_from(self):
        for kind in ("idea", "thought"):
            self.file(f"- 2026-12-10 · desktop · {kind} — [[a]] — {kind} x\n")
        for task in self.tables()["tasks"]:
            self.assertEqual(
                task["description"],
                "About [[a]]\n\nFrom a Claude session in desktop, 2026-12-10.",
            )

    def test_open_idea_is_not_repeated(self):
        report = self.file("- idea: Cache it\n", "- idea: cache it.\n")
        self.assertEqual((len(report["added"]), report["duplicates"]), (1, 1))
        self.assertEqual(self.left(), "")

    def test_only_the_user_brings_back_a_closed_idea(self):
        self.file("- idea: Cache it\n")
        self.change_task(0, status="canceled")
        self.assertEqual(self.file(self.FROM_SESSION)["added"], [])
        self.assertEqual(len(self.file("- idea: Cache it\n")["added"]), 1)

    def test_line_waits_when_aven_fails(self):
        for what in ("", "-add"):
            marker = self.fail(what)
            report = self.file("- idea: Cache it\n")
            self.assertEqual((report["added"], report["waiting"]), ([], 1))
            self.assertIn("locked", report["error"])
            self.assertEqual(self.left(), "- idea: Cache it\n")
            marker.unlink()

    def test_ideas_are_listed_apart_from_tasks(self):
        self.file("- idea: Cache it\n")
        board = self.board()
        self.assertIn("Projects: none.", board)
        self.assertIn("Cache it", board.split("**Ideas**")[1])

    def test_idea_does_not_stand_in_for_a_task(self):
        self.file("- idea: Send the link\n")
        self.write([self.ask(project="ideas")])
        task = self.tables()["tasks"][1]
        self.assertEqual(task["project_id"], "projects-work")


class PendingTest(AvenCase):
    def test_what_aven_refuses_waits_for_the_next_run(self):
        self.user_adds("Other")
        marker = self.fail("-add")
        report = self.write([self.ask()])
        self.assertEqual((report["added"], report["pending"]), ([], 1))
        marker.unlink()
        self.assertEqual(len(self.write()["added"]), 1)
        self.assertFalse(self.pending.exists())

    def test_unreadable_aven_keeps_every_proposal(self):
        self.fail()
        news = {"ref": "DES-T000", "source": SOURCE, "text": "Merged."}
        self.assertEqual(self.write([self.ask()], [news])["pending"], 2)
        saved = json.loads(self.pending.read_text())
        self.assertEqual(saved, {"tasks": [self.ask()], "task_notes": [news]})


if __name__ == "__main__":
    unittest.main()
