import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import fetch

REPO = Path(__file__).resolve().parents[1]
SINCE = "2020-01-01T00:00:00Z"
NOW = datetime(2020, 6, 1, tzinfo=timezone.utc)
TOKENS = {
    "FELLOW_API_KEY": "fellow-key",
    "FELLOW_WORKSPACE": "acme",
    "LINEAR_API_KEY": "lin-key",
    "SLACK_USER_TOKEN": "xoxp",
    "GOOGLE_TOKEN": "google-token",
}
FELLOW = {
    "notes": {
        "data": [
            {
                "id": "note-1",
                "title": "Weekly",
                "updated_at": "2020-06-01T00:00:00Z",
                "content_markdown": "talked",
                "event_start": "2020-06-01T15:00:00Z",
                "organizer_email": "ada@example.com",
                "event_attendees": [{"email": "bea@example.com"}],
            },
            {
                "id": "note-old",
                "title": "Old",
                "updated_at": "2019-01-01T00:00:00Z",
                "content_markdown": "old",
                "event_start": "2019-01-01T00:00:00Z",
                "organizer_email": "ada@example.com",
                "event_attendees": [],
            },
        ],
        "page_info": {"cursor": None},
    }
}
LINEAR = {
    "data": {
        "issues": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [
                {
                    "identifier": "ENG-1",
                    "title": "Fix login",
                    "url": "https://linear.example/ENG-1",
                    "description": "details",
                    "updatedAt": "2020-06-01T00:00:00Z",
                    "state": {"name": "Started"},
                    "team": {"key": "ENG"},
                    "assignee": {"name": "Ada"},
                    "creator": {"name": "Bea"},
                    "comments": {
                        "nodes": [
                            {
                                "body": "ok",
                                "createdAt": "2020-06-01T01:00:00Z",
                                "user": {"name": "Ada"},
                            }
                        ]
                    },
                }
            ],
        }
    }
}
SLACK_MATCH = {
    "ts": "1577836801.000100",
    "text": "Ship it\nplease",
    "username": "ada",
    "permalink": "https://slack.example/p",
    "channel": {"id": "C1"},
}
GMAIL_THREAD = {
    "id": "t1",
    "messages": [
        {
            "internalDate": "1577836801000",
            "payload": {
                "mimeType": "text/plain",
                "headers": [
                    {"name": "Subject", "value": "Notes"},
                    {"name": "From", "value": "ada@example.com"},
                ],
                "body": {"data": "aGVsbG8"},
            },
        }
    ],
}
CALENDAR = {
    "items": [
        {
            "id": "event-1",
            "summary": "Design review",
            "description": "agenda",
            "htmlLink": "https://calendar.example/event-1",
            "updated": "2020-06-01T00:00:00Z",
            "start": {"dateTime": "2020-06-02T15:00:00Z"},
            "organizer": {"email": "ada@example.com"},
            "attendees": [{"email": "bea@example.com"}],
        }
    ]
}


def catalog_names():
    return list(json.loads((REPO / "sources.json").read_text()))


def options_for(name):
    if name == "linear":
        return {"teams": ["ENG"]}
    if name == "slack":
        return {"include_dms": True, "channels": ["eng"]}
    if name == "gmail":
        return {"label": "knowledge"}
    if name == "calendar":
        return {"days_ahead": 14}
    if name == "github":
        return {"repos": ["example-org/app"]}
    return {}


def planned_for(names):
    return {
        name: {"since": SINCE, "options": options_for(name)} for name in names
    }


def route(url):
    if "fellow.app" in url:
        return FELLOW
    if "api.linear.app" in url:
        return LINEAR
    if "slack.com/api/auth.test" in url:
        return {"ok": True, "user_id": "U1"}
    if "slack.com/api/search.messages" in url:
        return {
            "ok": True,
            "messages": {
                "matches": [
                    {
                        "ts": "1.000000",
                        "text": "old",
                        "username": "ada",
                        "permalink": "https://slack.example/old",
                        "channel": {"id": "C1"},
                    },
                    SLACK_MATCH,
                ],
                "pagination": {"page": 1, "page_count": 1},
            },
        }
    if "gmail.googleapis.com" in url and "/threads/" in url:
        return GMAIL_THREAD
    if "gmail.googleapis.com" in url:
        return {"threads": [{"id": "t1"}]}
    if "calendar" in url:
        return CALENDAR
    raise AssertionError(url)


class StageFetchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        self.addCleanup(shutil.rmtree, self.tmp)
        self.calls = []

    def http(self, method, url, headers, body):
        self.calls.append(
            {"method": method, "url": url, "headers": headers, "body": body}
        )
        return route(url)

    def run_command(self, argv):
        self.calls.append({"argv": argv})
        if argv[:3] == ["gh", "search", "prs"]:
            return json.dumps(
                [
                    {
                        "number": 7,
                        "title": "Add",
                        "url": "https://github.example/pull/7",
                        "updatedAt": "2020-06-01T00:00:00Z",
                        "author": {"login": "me"},
                    }
                ]
            )
        return json.dumps(
            {
                "title": "Add",
                "body": "because",
                "author": {"login": "me"},
                "url": "https://github.example/pull/7",
                "reviews": [{"body": "ship it"}],
                "comments": [{"body": "done"}],
            }
        )

    def stage(self, env, http=None, run=None):
        return fetch.stage(
            planned_for(catalog_names()),
            self.vault,
            "run-1",
            now=NOW,
            env=env,
            http=http or self.http,
            run=run or self.run_command,
        )

    def batches(self):
        directory = self.vault / ".state" / "staging" / "run-1"
        return {
            path.stem: json.loads(path.read_text())
            for path in directory.glob("*.json")
        }

    def test_every_configured_source_is_fetched(self):
        names = catalog_names()
        meta = self.stage(TOKENS)
        batches = self.batches()
        self.assertEqual(set(batches), set(names))
        for name in names:
            batch = batches[name]
            self.assertEqual(batch["source"], name)
            self.assertEqual(batch["since"], SINCE)
            self.assertTrue(batch["ok"], name)
            self.assertIsNone(batch["error"], name)
            self.assertGreaterEqual(len(batch["items"]), 1, name)
            self.assertEqual(meta[name]["items"], len(batch["items"]))
            for item in batch["items"]:
                self.assertTrue(item["id"], name)
                self.assertIsInstance(item["participants"], list)
        bodies = [json.dumps(call.get("body")) for call in self.calls]
        urls = [call.get("url", "") for call in self.calls]
        self.assertTrue(
            any(
                "fellow.app" in call.get("url", "")
                and "updated_at_start" in json.dumps(call.get("body"))
                for call in self.calls
            )
        )
        self.assertTrue(
            any(
                "linear.app" in call.get("url", "") and "ENG" in body
                for call, body in zip(self.calls, bodies, strict=True)
            )
        )
        self.assertTrue(any("after:" in url and "eng" in url for url in urls))
        self.assertTrue(any("label:knowledge" in url for url in urls))
        calendar = [url for url in urls if "timeMin" in url]
        self.assertTrue(calendar)
        query = parse_qs(urlparse(calendar[0]).query)
        self.assertEqual(query["timeMin"], [SINCE])
        self.assertTrue(
            any(
                "example-org/app" in call.get("argv", []) for call in self.calls
            )
        )
        self.assertEqual(
            [item["id"] for item in batches["fellow"]["items"]], ["note-1"]
        )
        self.assertEqual(
            [item["id"] for item in batches["slack"]["items"]],
            ["C1:1577836801.000100"],
        )
        self.assertEqual(batches["gmail"]["items"][0]["text"], "hello")

    def test_long_note_text_is_marked_truncated(self):
        note = dict(FELLOW["notes"]["data"][0])
        note["content_markdown"] = "x" * 9000
        payload = {"notes": {"data": [note], "page_info": {"cursor": None}}}

        def http(method, url, headers, body):
            if "fellow.app" in url:
                return payload
            return route(url)

        self.stage(TOKENS, http=http)
        text = self.batches()["fellow"]["items"][0]["text"]
        self.assertLessEqual(len(text), 8000)
        self.assertTrue(text.endswith("\n[truncated]"))

    def test_a_fetcher_bug_is_not_recorded_as_a_source_error(self):
        def http(method, url, headers, body):
            if "api.linear.app" in url:
                raise TypeError("bug")
            return route(url)

        with self.assertRaises(TypeError):
            self.stage(TOKENS, http=http)

    def test_missing_credentials_do_not_call_http(self):
        seen = []

        def http(method, url, headers, body):
            seen.append(url)
            raise AssertionError(url)

        def run(argv):
            raise RuntimeError("gh failed")

        self.stage({}, http=http, run=run)
        batches = self.batches()
        self.assertEqual(set(batches), set(catalog_names()))
        for name, batch in batches.items():
            self.assertFalse(batch["ok"], name)
            self.assertTrue(batch["error"], name)
        self.assertEqual(seen, [])
        self.assertIn("FELLOW_API_KEY", batches["fellow"]["error"])
        self.assertIn("FELLOW_WORKSPACE", batches["fellow"]["error"])
        self.assertIn("LINEAR_API_KEY", batches["linear"]["error"])
        self.assertIn("SLACK_USER_TOKEN", batches["slack"]["error"])
        self.assertIn("GOOGLE_TOKEN", batches["gmail"]["error"])
        self.assertIn("GOOGLE_TOKEN", batches["calendar"]["error"])
        self.assertIn("gh failed", batches["github"]["error"])

    def test_one_failing_fetcher_still_writes_the_others(self):
        def http(method, url, headers, body):
            if "api.linear.app" in url:
                raise RuntimeError("linear broke")
            return route(url)

        self.stage(TOKENS, http=http)
        batches = self.batches()
        self.assertEqual(set(batches), set(catalog_names()))
        self.assertFalse(batches["linear"]["ok"])
        self.assertIn("linear broke", batches["linear"]["error"])
        for name, batch in batches.items():
            if name == "linear":
                continue
            self.assertTrue(batch["ok"], name)
            self.assertGreaterEqual(len(batch["items"]), 1, name)

    def test_github_with_no_repos_does_not_call_gh(self):
        def run(argv):
            raise AssertionError(argv)

        planned = {"github": {"since": SINCE, "options": {"repos": []}}}
        fetch.stage(
            planned,
            self.vault,
            "run-1",
            now=NOW,
            env={},
            http=self.http,
            run=run,
        )
        batch = self.batches()["github"]
        self.assertFalse(batch["ok"])
        self.assertEqual(batch["error"], "github repos is empty")
        self.assertEqual(batch["items"], [])

    def test_github_keeps_a_repo_that_returned(self):
        def run(argv):
            repo = argv[argv.index("--repo") + 1] if "--repo" in argv else ""
            if repo.endswith("/bad"):
                raise RuntimeError("bad repo")
            if repo.endswith("/empty"):
                return "[]"
            if argv[:3] == ["gh", "search", "prs"]:
                return json.dumps(
                    [{"number": 7, "title": "Add", "author": {"login": "me"}}]
                )
            return json.dumps(
                {
                    "title": "Add",
                    "body": "because",
                    "author": {"login": "me"},
                    "reviews": [{"body": "ship"}],
                    "comments": [],
                }
            )

        planned = {
            "github": {
                "since": SINCE,
                "options": {
                    "repos": [
                        "example-org/app",
                        "example-org/empty",
                        "example-org/bad",
                    ]
                },
            }
        }
        fetch.stage(
            planned,
            self.vault,
            "run-1",
            now=NOW,
            env={},
            http=self.http,
            run=run,
        )
        batch = self.batches()["github"]
        self.assertTrue(batch["ok"])
        self.assertIn("bad repo", batch["error"])
        self.assertEqual(
            [item["id"] for item in batch["items"]], ["example-org/app#7"]
        )
        self.assertIn("because", batch["items"][0]["text"])
        self.assertIn("ship", batch["items"][0]["text"])

    def test_github_is_ok_when_a_returned_repo_has_no_pulls(self):
        def run(argv):
            repo = argv[argv.index("--repo") + 1]
            if repo.endswith("/bad"):
                raise RuntimeError("bad repo")
            return "[]"

        planned = {
            "github": {
                "since": SINCE,
                "options": {"repos": ["example-org/empty", "example-org/bad"]},
            }
        }
        fetch.stage(
            planned,
            self.vault,
            "run-1",
            now=NOW,
            env={},
            http=self.http,
            run=run,
        )
        batch = self.batches()["github"]
        self.assertTrue(batch["ok"])
        self.assertEqual(batch["items"], [])
        self.assertIn("bad repo", batch["error"])

    def test_github_search_of_100_pulls_is_truncated(self):
        def run(argv):
            if argv[:3] == ["gh", "search", "prs"]:
                pulls = [
                    {"number": index, "title": "T"} for index in range(100)
                ]
                return json.dumps(pulls)
            return json.dumps(
                {"title": "T", "body": "b", "author": {"login": "me"}}
            )

        planned = {
            "github": {
                "since": SINCE,
                "options": {"repos": ["example-org/app"]},
            }
        }
        fetch.stage(
            planned,
            self.vault,
            "run-1",
            now=NOW,
            env={},
            http=self.http,
            run=run,
        )
        batch = self.batches()["github"]
        self.assertTrue(batch["ok"])
        self.assertEqual(batch["error"], "stopped after 100 pulls")
        self.assertEqual(len(batch["items"]), 100)
