#!/usr/bin/env python3
"""The link to Aven, the user's task manager.

A run reads the tasks to tell Claude what is already tracked, and writes only
new inbox tasks and notes. It never edits, closes or deletes a task. Claude has
no Aven access: it proposes in the result file, and `write` checks and applies.
The ideas in the vault's `inbox.md` don't pass through Claude at all:
`file_ideas` moves them to their own project before it starts.

The script engine imports this module. The plugin runs it, with JSON on stdin
and stdout: `aven_link.py read`, `aven_link.py ideas` and `aven_link.py write`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

OFF = "Off."
SOURCE_FIELD = "erebor-source"
DEFAULT_PROJECT = "work"
IDEAS_PROJECT, IDEAS_KEY = "Ideas", "ideas"
DEFAULT_WORKSPACE = "default"
PENDING_FILE = "aven-pending.json"
EXPORT_FORMAT, EXPORT_VERSION = "aven-export", 2
TIMEOUT_SECONDS = 30
CLOSED_STATUSES = ("done", "canceled")
RECENTLY_CLOSED = timedelta(days=30)
MIN_REF_LENGTH = 4
TITLE_LIMIT, EXCERPT_LIMIT = 200, 200
CREATED = re.compile(r"^created (\S+)", re.MULTILINE)
ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# `- idea: text` is the user's. `- <day> · <folder> · idea — text` is another
# Claude session's; older copies of the skill call that kind `thought`.
IDEA_LINE = re.compile(
    r"[-*] (?:idea:|(?P<day>\d{4}-\d{2}-\d{2}) · (?P<folder>[^·]+) · "
    r"(?:idea|thought) —)\s*(?P<text>\S.*)",
    re.IGNORECASE,
)
IDEA_LINKS = re.compile(r"((?:\[\[[^\]]+\]\][,\s]*)+)—\s*(\S.*)")
NOT_FILED = re.compile(r"\s+— not filed: .*$")


class AvenError(Exception):
    """Aven is missing, failed, or answered in a shape this can't read."""


@dataclass
class Task:
    id: str
    ref: str
    title: str
    description: str
    project: str
    status: str
    priority: str
    due: str
    updated: str
    deleted: bool
    source: str | None
    notes: list = field(default_factory=list)

    @property
    def is_open(self) -> bool:
        return not self.deleted and self.status not in CLOSED_STATUSES

    @property
    def is_idea(self) -> bool:
        return self.project == IDEAS_KEY


@dataclass
class Board:
    projects: list
    tasks: list


def is_enabled(config) -> bool:
    return bool(config.get("aven", {}).get("enabled"))


def _one_line(text, limit: int) -> str:
    line = " ".join(str(text).split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


# --- Reading ---------------------------------------------------------------


def _aven(config, *args, stdin: str = "") -> str:
    options = config["aven"]
    binary = options.get("bin") or shutil.which("aven")
    if not binary:
        raise AvenError("aven not found; set aven.bin in config.json")
    command = [binary]
    if options.get("db"):
        command += ["--db", str(Path(options["db"]).expanduser())]
    command += ["--workspace", options.get("workspace") or DEFAULT_WORKSPACE]
    try:
        done = subprocess.run(
            [*command, *args],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,  # a failure is reported with Aven's own words
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AvenError(f"aven {args[0]}: {error}") from error
    if done.returncode:
        reason = _one_line(done.stderr or done.stdout, EXCERPT_LIMIT)
        raise AvenError(f"aven {args[0]}: {reason}")
    return done.stdout


def _export(config) -> dict:
    with tempfile.TemporaryDirectory(prefix="erebor-aven-") as folder:
        file = Path(folder) / "export.json"
        _aven(config, "export", "--output", str(file))
        try:
            data = json.loads(file.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise AvenError(f"unreadable export: {error}") from error
    found = data.get("format"), data.get("version")
    if found != (EXPORT_FORMAT, EXPORT_VERSION):
        raise AvenError(f"unknown export format {found[0]} v{found[1]}")
    return data["tables"]


def _short_ref(task_id: str, ids) -> str:
    """The shortest start of an id, as Aven shows it, that is unambiguous."""
    for length in range(MIN_REF_LENGTH, len(task_id)):
        start = task_id[:length]
        if sum(other.startswith(start) for other in ids) == 1:
            return start
    return task_id


def _parse_board(tables, workspace_key: str) -> Board:
    workspace = next(
        (w["id"] for w in tables["workspaces"] if w["key"] == workspace_key),
        None,
    )
    if workspace is None:
        raise AvenError(f"no workspace '{workspace_key}'")

    def rows(name):
        table = tables[name]
        return [row for row in table if row["workspace_id"] == workspace]

    projects = {row["id"]: row for row in rows("projects")}
    source_fields = {
        row["id"]
        for row in rows("metadata_fields")
        if row["key"] == SOURCE_FIELD
    }
    sources = {
        row["task_id"]: row["value"]
        for row in rows("task_metadata")
        if row["field_id"] in source_fields
    }
    notes = {}
    for row in rows("notes"):
        notes.setdefault(row["task_id"], []).append(row["body"])
    ids = [row["id"] for row in rows("tasks")]
    tasks = [
        Task(
            id=row["id"],
            ref=f"{projects[row['project_id']]['prefix']}-"
            f"{_short_ref(row['id'], ids)}",
            title=row["title"],
            description=row["description"],
            project=projects[row["project_id"]]["key"],
            status=row["status"],
            priority=row["priority"],
            due=row["due_on"],
            updated=row["updated_at"],
            deleted=bool(row["deleted"]),
            source=sources.get(row["id"]),
            notes=notes.get(row["id"], []),
        )
        for row in rows("tasks")
    ]
    live = [p["key"] for p in projects.values() if not p["deleted"]]
    return Board(projects=sorted(live), tasks=tasks)


def read_board(config) -> Board:
    workspace = config["aven"].get("workspace") or DEFAULT_WORKSPACE
    tables = _export(config)
    try:
        return _parse_board(tables, workspace)
    except (KeyError, TypeError) as error:
        raise AvenError(f"unexpected export: {error!r}") from error


def _task_line(task: Task) -> str:
    facts = [f"`{task.ref}`", task.project]
    facts.append("deleted" if task.deleted else task.status)
    if task.is_open and task.priority != "none":
        facts.append(task.priority)
    if task.is_open and task.due:
        facts.append(f"due {task.due}")
    if task.source:
        facts.append(f"from [[{task.source}]]")
    line = f"- {' · '.join(facts)} — {_one_line(task.title, TITLE_LIMIT)}"
    if task.is_open and task.description.strip():
        line += f" — {_one_line(task.description, EXCERPT_LIMIT)}"
    return line


def _is_worth_listing(task: Task, cutoff: str) -> bool:
    """A closed task Erebor added always is, so it is never proposed again."""
    if task.source:
        return True
    return not task.deleted and task.updated >= cutoff


def render_board(board: Board, default_project: str, now: datetime) -> str:
    cutoff = (now - RECENTLY_CLOSED).strftime("%Y-%m-%dT%H:%M:%SZ")
    ideas = [task for task in board.tasks if task.is_idea and task.is_open]
    tasks = [task for task in board.tasks if not task.is_idea]
    groups = {
        "Open": [task for task in tasks if task.is_open],
        "Handled": [
            task
            for task in tasks
            if not task.is_open and _is_worth_listing(task, cutoff)
        ],
        "Ideas": ideas,
    }
    keys = [f"`{key}`" for key in board.projects if key != IDEAS_KEY]
    projects = ", ".join(keys) or "none"
    lines = [f"Projects: {projects}. Default: `{default_project}`."]
    for heading, tasks in groups.items():
        lines += ["", f"**{heading}**", ""]
        lines += [_task_line(task) for task in tasks] or ["None."]
    return "\n".join(lines)


def prompt_section(config) -> str:
    """What the prompt says about the user's tasks. Never stops a run."""
    if not is_enabled(config):
        return OFF
    try:
        board = read_board(config)
    except AvenError as error:
        return (
            f"The list could not be read ({error}). Still propose `tasks`: "
            "they are checked for duplicates later. Leave `task_notes` empty."
        )
    return render_board(
        board, _default_project(config), datetime.now(timezone.utc)
    )


# --- Writing ---------------------------------------------------------------


def _default_project(config) -> str:
    return config["aven"].get("project") or DEFAULT_PROJECT


def _source_urls(vault: Path) -> dict:
    """Each source note's name, and the link to its original."""
    # Imported here: `read` needs nothing from the vault.
    import vault_notes

    return {
        note.name: str(note.meta.get("url") or "")
        for note in vault_notes.load(vault)
        if note.folder == "sources"
    }


def _same_title(one: str, other: str) -> bool:
    def words(title):
        return re.findall(r"\w+", title.casefold())

    return words(one) == words(other)


def _valid_due(value) -> str | None:
    if not isinstance(value, str) or not ISO_DAY.fullmatch(value):
        return None
    try:
        date.fromisoformat(value)
    except ValueError:
        return None
    return value


def _text(proposal, key: str) -> str:
    value = proposal.get(key)
    return value.strip() if isinstance(value, str) else ""


def _evidence(source: str, urls: dict) -> str:
    return f"From Erebor: [[{source}]] {urls[source]}".rstrip()


def _create_task(config, title: str, description: str, *options) -> str:
    """Add an inbox task and return its ref."""
    # `--` keeps a title that starts with a dash from being read as a flag.
    output = _aven(
        config,
        *("add", "--status", "inbox", *options),
        *("--description-stdin", "--", title),
        stdin=description,
    )
    created = CREATED.search(output)
    return created[1] if created else ""


class _Writer:
    """Applies proposals one by one, and sorts out what became of each."""

    def __init__(self, config, board: Board, urls: dict):
        self.config, self.board, self.urls = config, board, urls
        self.report = {
            "added": [],
            "noted": [],
            "duplicates": 0,
            "rejected": [],
            "errors": [],
        }
        self.failed = {"tasks": [], "task_notes": []}

    def _attempt(self, kind: str, apply, proposal) -> None:
        if not isinstance(proposal, dict):
            self._reject(kind, proposal, "not an object")
            return
        source = _text(proposal, "source").strip("[]")
        if source not in self.urls:
            self._reject(kind, proposal, "no such source note")
            return
        try:
            apply(proposal, source)
        except AvenError as error:
            self.failed[kind].append(proposal)
            self.report["errors"].append(str(error))

    def _reject(self, kind: str, proposal, reason: str) -> None:
        shown = _one_line(json.dumps(proposal, ensure_ascii=False), 120)
        self.report["rejected"].append(f"{kind}: {reason}: {shown}")

    def add(self, proposal) -> None:
        self._attempt("tasks", self._add, proposal)

    def note(self, proposal) -> None:
        self._attempt("task_notes", self._note, proposal)

    def _is_tracked(self, title: str, source: str) -> bool:
        # A closed task of the user's own may come round again; one that came
        # from this same source note may not.
        return any(
            _same_title(task.title, title)
            and (task.is_open or task.source == source)
            for task in self.board.tasks
            if not task.is_idea
        )

    def _add(self, proposal, source: str) -> None:
        title = _one_line(_text(proposal, "title"), TITLE_LIMIT)
        if not title:
            self._reject("tasks", proposal, "no title")
            return
        if self._is_tracked(title, source):
            self.report["duplicates"] += 1
            return
        # `aven add` creates any project it is given, so check it first.
        project = _text(proposal, "project")
        if project not in self.board.projects or project == IDEAS_KEY:
            project = _default_project(self.config)
        due = _valid_due(proposal.get("due"))
        details = [_text(proposal, "description"), _evidence(source, self.urls)]
        description = "\n\n".join(filter(None, details))
        options = ["--project", project]
        options += ["--metadata", f"{SOURCE_FIELD}={source}"]
        options += ["--due", due] if due else []
        ref = _create_task(self.config, title, description, *options)
        self.report["added"].append({"ref": ref, "title": title})
        self.board.tasks.append(
            Task(
                id=ref,
                ref=ref,
                title=title,
                description=description,
                project=project,
                status="inbox",
                priority="none",
                due=due or "",
                updated="",
                deleted=False,
                source=source,
            )
        )

    def _note(self, proposal, source: str) -> None:
        ref, text = _text(proposal, "ref").strip("`"), _text(proposal, "text")
        task = next((t for t in self.board.tasks if t.ref == ref), None)
        if task is None or not task.is_open or not text:
            reason = "no text" if not text else "not an open task"
            self._reject("task_notes", proposal, reason)
            return
        body = f"{text}\n\n{_evidence(source, self.urls)}"
        if body in map(str.strip, task.notes):
            self.report["duplicates"] += 1
            return
        _aven(self.config, "note", task.id, "--stdin", stdin=body)
        task.notes.append(body)
        self.report["noted"].append({"ref": ref, "text": text})


def _proposals(data, key: str) -> list:
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, list) else []


def _read_pending(file: Path) -> dict:
    try:
        return json.loads(file.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _write_pending(file: Path, proposals: dict) -> None:
    file.write_text(json.dumps(proposals, indent=2) + "\n")


def write(config, result) -> dict | None:
    """Apply the run's proposals, and any an earlier run couldn't apply.

    What Aven refuses is kept in `.state/` for the next run: the sources'
    cursors move on, so Claude won't propose it again.
    """
    if not is_enabled(config):
        return None
    vault = Path(config["vault"])
    pending_file = vault / ".state" / PENDING_FILE
    pending = _read_pending(pending_file)
    tasks, notes = (
        _proposals(pending, key) + _proposals(result, key)
        for key in ("tasks", "task_notes")
    )
    writer = _Writer(config, Board([], []), {})
    if tasks or notes:
        # Saved before anything is applied, so a crash loses nothing: what did
        # reach Aven is recognized as a duplicate next time.
        _write_pending(pending_file, {"tasks": tasks, "task_notes": notes})
        try:
            writer = _Writer(config, read_board(config), _source_urls(vault))
        except AvenError as error:
            writer.failed = {"tasks": tasks, "task_notes": notes}
            writer.report["errors"].append(str(error))
        else:
            for proposal in tasks:
                writer.add(proposal)
            for proposal in notes:
                writer.note(proposal)
    waiting = sum(map(len, writer.failed.values()))
    if waiting:
        _write_pending(pending_file, writer.failed)
    else:
        pending_file.unlink(missing_ok=True)
    return {**writer.report, "pending": waiting}


# --- Ideas -----------------------------------------------------------------


@dataclass
class Idea:
    raw: str  # its lines in the inbox, to take out once Aven has it
    text: str
    details: str
    links: str
    day: str | None
    folder: str | None

    @property
    def title(self) -> str:
        return _one_line(self.text, TITLE_LIMIT)

    @property
    def description(self) -> str:
        whole = "" if self.title == self.text else self.text
        about = f"About {self.links}" if self.links else ""
        origin = (
            f"From a Claude session in {self.folder}, {self.day}."
            if self.folder
            else ""
        )
        return "\n\n".join(filter(None, (whole, self.details, about, origin)))


def _find_ideas(inbox: str) -> list:
    """The inbox's idea lines, each with the indented lines under it."""
    ideas, lines = [], inbox.splitlines(keepends=True)
    for index, line in enumerate(lines):
        match = IDEA_LINE.fullmatch(line.rstrip())
        if not match:
            continue
        end = index + 1
        while end < len(lines) and re.match(r"[ \t]+\S", lines[end]):
            end += 1
        text, links = NOT_FILED.sub("", match["text"]), ""
        linked = IDEA_LINKS.fullmatch(text)
        if linked:
            links, text = linked[1].strip(" ,"), linked[2]
        ideas.append(
            Idea(
                raw="".join(lines[index:end]),
                text=" ".join(text.split()),
                details=textwrap.dedent(
                    "".join(lines[index + 1 : end])
                ).strip(),
                links=links,
                day=match["day"],
                folder=match["folder"],
            )
        )
    return ideas


def _is_known_idea(idea: Idea, board: Board) -> bool:
    """A session may not bring back an idea the user closed; the user may."""
    return any(
        _same_title(task.title, idea.title) and (task.is_open or idea.folder)
        for task in board.tasks
        if task.is_idea
    )


def _add_ideas(config, inbox: Path, ideas: list, report: dict) -> None:
    board = read_board(config)
    if IDEAS_KEY not in board.projects:
        _aven(config, "project", "create", IDEAS_PROJECT)
    added = []
    for idea in ideas:
        is_repeat = any(_same_title(idea.title, title) for title in added)
        if is_repeat or _is_known_idea(idea, board):
            report["duplicates"] += 1
        else:
            ref = _create_task(
                config, idea.title, idea.description, "--project", IDEAS_KEY
            )
            added.append(idea.title)
            report["added"].append({"ref": ref, "title": idea.title})
        # Read again each time: the user may be typing in it.
        inbox.write_text(inbox.read_text().replace(idea.raw, "", 1))
        report["waiting"] -= 1


def file_ideas(config) -> dict | None:
    """Move the inbox's ideas to Aven. A line stays until Aven has it."""
    inbox = Path(config["vault"]) / "inbox.md"
    if not is_enabled(config) or not inbox.exists():
        return None
    ideas = _find_ideas(inbox.read_text())
    if not ideas:
        return None
    report = {
        "added": [],
        "duplicates": 0,
        "waiting": len(ideas),
        "error": None,
    }
    try:
        _add_ideas(config, inbox, ideas, report)
    except AvenError as error:
        report["error"] = str(error)
    return report


def main(argv) -> int:
    if argv not in (["read"], ["ideas"], ["write"]):
        print(
            "usage: aven_link.py read|ideas|write < request.json",
            file=sys.stderr,
        )
        return 64
    request = json.load(sys.stdin)
    config = request["config"]
    if argv == ["read"]:
        answer = prompt_section(config)
    elif argv == ["ideas"]:
        answer = file_ideas(config)
    else:
        answer = write(config, request["result"])
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
