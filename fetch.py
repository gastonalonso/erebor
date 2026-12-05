#!/usr/bin/env python3

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from base64 import urlsafe_b64decode
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

import core

TEXT_LIMIT = 8000
PAGE_CAP = 10
_MARK = "\n[truncated]"
_TRANSPORT = (
    OSError,
    TimeoutError,
    subprocess.TimeoutExpired,
    RuntimeError,
    UnicodeError,
    ValueError,
)


class SourceError(Exception):
    pass


def stage(planned, vault, run_id, *, now=None, env=None, http=None, run=None):
    """Write one SourceBatch per planned source and return counts, not items."""
    now = now or datetime.now(timezone.utc)
    if env is None:
        env = os.environ
    root = Path(vault)
    staging = root / ".state" / "staging"
    if staging.exists():
        shutil.rmtree(staging)
    directory = staging / run_id
    directory.mkdir(parents=True)

    live = http is not None or run is not None
    fixture_dir = None if live else env.get("EREBOR_FETCH_DIR")
    fixtures = _read_fixtures(fixture_dir) if fixture_dir else None
    http_fn = _guard(http or _default_http)
    run_fn = _guard(run or _default_run)

    meta = {}
    for name, plan in planned.items():
        try:
            if fixtures is not None:
                ok, error, items = _from_fixture(fixtures, name)
            else:
                ok, error, items = _live(name, plan, now, env, http_fn, run_fn)
        except SourceError as exc:
            ok, error, items = False, _error_text(exc), []
        _write_json(
            directory / f"{name}.json", _batch(name, plan, ok, error, items)
        )
        meta[name] = {
            "path": f".state/staging/{run_id}/{name}.json",
            "ok": ok,
            "error": error,
            "items": len(items),
        }
    return meta


def _batch(name, plan, ok, error, items) -> dict:
    return {
        "source": name,
        "since": plan.get("since"),
        "options": plan.get("options") or {},
        "ok": ok,
        "error": error,
        "items": items,
    }


def _read_fixtures(directory: str) -> dict:
    return json.loads((Path(directory) / "batches.json").read_text())


def _from_fixture(fixtures: dict, name: str):
    entry = fixtures.get(name)
    if entry is None:
        return False, f"no fixture for '{name}'", []
    return entry.get("ok", True), entry.get("error"), entry.get("items") or []


def _live(name, plan, now, env, http, run):
    fetcher = FETCHERS.get(name)
    if fetcher is None:
        return False, f"no fetcher for '{name}'", []
    return fetcher(plan, now, env, http, run)


def _error_text(exc: Exception) -> str:
    text = str(exc).strip()
    return text or exc.__class__.__name__


def _guard(call):
    """Turn a failed request into SourceError and let bugs propagate."""

    def wrapped(*args):
        try:
            return call(*args)
        except _TRANSPORT as exc:
            raise SourceError(_error_text(exc)) from exc

    return wrapped


def _write_json(path: Path, data) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(path)


def _default_http(method, url, headers, body):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        url, data=data, headers=headers or {}, method=method
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode())


def _default_run(argv: list[str]) -> str:
    completed = subprocess.run(
        argv,
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"exit {completed.returncode}"
        raise SourceError(detail)
    return completed.stdout


def _item(
    item_id,
    title,
    updated,
    text,
    url=None,
    author=None,
    participants=None,
):
    return {
        "id": "" if item_id is None else str(item_id),
        "title": str(title or ""),
        "updated": str(updated or ""),
        "text": _clip(text),
        "url": url if isinstance(url, str) else None,
        "author": author if isinstance(author, str) else None,
        "participants": list(participants or []),
    }


def _clip(text) -> str:
    body = str(text or "")
    if len(body) <= TEXT_LIMIT:
        return body
    return body[: TEXT_LIMIT - len(_MARK)] + _MARK


def _missing(env, *names):
    missing = [name for name in names if not env.get(name)]
    if not missing:
        return None
    return "missing " + ", ".join(missing)


def fetch_fellow(plan, now, env, http, run):
    missing = _missing(env, "FELLOW_API_KEY", "FELLOW_WORKSPACE")
    if missing:
        return False, missing, []
    url = f"https://{env['FELLOW_WORKSPACE']}.fellow.app/api/v1/notes"
    headers = {
        "X-API-KEY": env["FELLOW_API_KEY"],
        "Content-Type": "application/json",
    }
    since = plan["since"]
    cursor = None
    items = []
    for _ in range(PAGE_CAP):
        body = {
            "pagination": {"page_size": 20, "cursor": cursor},
            "include": {
                "content_markdown": True,
                "event_attendees": True,
                "organizer_email": True,
            },
            "filters": {"updated_at_start": since},
        }
        payload = http("POST", url, headers, body)
        notes = payload.get("notes") or {}
        for note in notes.get("data") or []:
            started = note.get("event_start")
            if isinstance(started, str) and started < since:
                continue
            items.append(_fellow_item(note))
        cursor = (notes.get("page_info") or {}).get("cursor")
        if not cursor:
            return True, None, items
    return True, "stopped after 10 pages of notes", items


def _fellow_item(note):
    emails = []
    for attendee in note.get("event_attendees") or []:
        if isinstance(attendee, str):
            emails.append(attendee)
        elif isinstance(attendee, dict):
            email = attendee.get("email")
            if isinstance(email, str):
                emails.append(email)
    return _item(
        note.get("id"),
        note.get("title"),
        note.get("updated_at"),
        note.get("content_markdown"),
        None,
        note.get("organizer_email"),
        emails,
    )


def fetch_linear(plan, now, env, http, run):
    missing = _missing(env, "LINEAR_API_KEY")
    if missing:
        return False, missing, []
    headers = {
        "Authorization": env["LINEAR_API_KEY"],
        "Content-Type": "application/json",
    }
    teams = (plan.get("options") or {}).get("teams") or []
    if not isinstance(teams, list):
        teams = []
    since = plan["since"]
    cursor = None
    items = []
    for _ in range(PAGE_CAP):
        payload = http(
            "POST",
            "https://api.linear.app/graphql",
            headers,
            _linear_body(since, cursor, teams),
        )
        if payload.get("errors"):
            message = payload["errors"][0].get("message") or "linear error"
            raise SourceError(message)
        issues = (payload.get("data") or {}).get("issues") or {}
        for issue in issues.get("nodes") or []:
            items.append(_linear_item(issue))
        page = issues.get("pageInfo") or {}
        cursor = page.get("endCursor")
        if not page.get("hasNextPage") or not cursor:
            return True, None, items
    return True, "stopped after 10 pages of issues", items


def _linear_body(since, after, teams):
    team_decl = ", $teams: [String!]" if teams else ""
    team_filter = "team: { key: { in: $teams } }" if teams else ""
    query = f"""
    query ($since: DateTimeOrDuration!, $after: String{team_decl}) {{
      issues(first: 50, after: $after, filter: {{
        updatedAt: {{ gte: $since }}
        or: [
          {{ assignee: {{ isMe: {{ eq: true }} }} }}
          {{ creator: {{ isMe: {{ eq: true }} }} }}
        ]
        {team_filter}
      }}) {{
        pageInfo {{ hasNextPage endCursor }}
        nodes {{
          identifier title url description updatedAt
          state {{ name }} team {{ key }}
          assignee {{ name }} creator {{ name }}
          comments(first: 20) {{
            nodes {{ body createdAt user {{ name }} }}
          }}
        }}
      }}
    }}
    """
    variables = {"since": since, "after": after}
    if teams:
        variables["teams"] = list(teams)
    return {"query": " ".join(query.split()), "variables": variables}


def _linear_item(issue):
    state = (issue.get("state") or {}).get("name") or ""
    lines = [issue.get("description") or "", f"state: {state}"]
    comments = (issue.get("comments") or {}).get("nodes") or []
    for comment in comments:
        name = (comment.get("user") or {}).get("name") or ""
        lines.append(f"{name}: {comment.get('body') or ''}")
    author = (issue.get("assignee") or {}).get("name")
    if not author:
        author = (issue.get("creator") or {}).get("name")
    return _item(
        issue.get("identifier"),
        issue.get("title"),
        issue.get("updatedAt"),
        "\n".join(lines),
        issue.get("url"),
        author,
    )


def fetch_slack(plan, now, env, http, run):
    missing = _missing(env, "SLACK_USER_TOKEN")
    if missing:
        return False, missing, []
    headers = {"Authorization": f"Bearer {env['SLACK_USER_TOKEN']}"}
    auth = http("POST", "https://slack.com/api/auth.test", headers, None)
    _slack_ok(auth)
    user_id = auth.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise SourceError("slack auth.test returned no user_id")
    since = plan["since"]
    day = (core.from_iso(since) - timedelta(days=1)).strftime("%Y-%m-%d")
    options = plan.get("options") or {}
    queries = [f"after:{day} <@{user_id}>"]
    if options.get("include_dms") is not False:
        queries.append(f"after:{day} is:dm")
        queries.append(f"after:{day} is:mpim")
    channels = options.get("channels") or []
    if isinstance(channels, list):
        queries.extend(f"after:{day} in:{channel}" for channel in channels)
    since_ts = core.from_iso(since).timestamp()
    found = {}
    truncated = False
    for query in queries:
        matches, hit_cap = _slack_pages(http, headers, query, since_ts)
        for item in matches:
            found.setdefault(item["id"], item)
        truncated = truncated or hit_cap
    error = "stopped after 3 pages of messages" if truncated else None
    return True, error, list(found.values())


def _slack_ok(payload):
    if payload.get("ok") is False:
        raise SourceError(payload.get("error") or "slack error")


def _slack_pages(http, headers, query, since_ts):
    items = []
    encoded = quote(query, safe=":<>@")
    for page in range(1, 4):
        url = (
            "https://slack.com/api/search.messages"
            f"?query={encoded}&count=20&page={page}"
        )
        payload = http("GET", url, headers, None)
        _slack_ok(payload)
        messages = payload.get("messages") or {}
        matches = messages.get("matches") or []
        for match in matches:
            item = _slack_item(match, since_ts)
            if item:
                items.append(item)
        paging = messages.get("pagination") or messages.get("paging") or {}
        page_count = paging.get("page_count") or paging.get("pages") or page
        if page >= page_count or not matches:
            return items, False
    return items, True


def _slack_item(match, since_ts):
    raw = match.get("ts")
    if not isinstance(raw, str):
        return None
    try:
        stamp = float(raw)
    except ValueError:
        return None
    if stamp < since_ts:
        return None
    channel = (match.get("channel") or {}).get("id") or ""
    text = match.get("text") or ""
    username = match.get("username")
    author = username if isinstance(username, str) else None
    updated = core.to_iso(datetime.fromtimestamp(stamp, timezone.utc))
    return _item(
        f"{channel}:{raw}",
        text.split("\n", 1)[0],
        updated,
        text,
        match.get("permalink"),
        author,
        [author] if author else [],
    )


def fetch_gmail(plan, now, env, http, run):
    missing = _missing(env, "GOOGLE_TOKEN")
    if missing:
        return False, missing, []
    headers = {"Authorization": f"Bearer {env['GOOGLE_TOKEN']}"}
    label = (plan.get("options") or {}).get("label") or "knowledge"
    after = int(core.from_iso(plan["since"]).timestamp())
    listed = (
        "https://gmail.googleapis.com/gmail/v1/users/me/threads"
        f"?q=label:{quote(str(label), safe='')}%20after:{after}&maxResults=20"
    )
    payload = http("GET", listed, headers, None)
    items = []
    for thread in (payload.get("threads") or [])[:20]:
        thread_id = thread.get("id")
        if thread_id:
            items.append(_gmail_thread(http, headers, thread_id))
    if payload.get("nextPageToken"):
        return True, "stopped after 20 threads", items
    return True, None, items


def _gmail_thread(http, headers, thread_id):
    url = (
        "https://gmail.googleapis.com/gmail/v1/users/me/threads/"
        f"{quote(str(thread_id), safe='')}?format=full"
    )
    payload = http("GET", url, headers, None)
    title = ""
    author = None
    chunks = []
    updated = ""
    for message in payload.get("messages") or []:
        part = message.get("payload") or {}
        headers_list = part.get("headers") or []
        if not title:
            title = _header(headers_list, "subject")
        if author is None:
            author = _header(headers_list, "from") or None
        plain = _plain_text(part)
        if plain:
            chunks.append(plain)
        stamp = _internal_date(message.get("internalDate"))
        updated = max(updated, stamp)
    return _item(thread_id, title, updated, "\n".join(chunks), None, author)


def _header(headers, name):
    wanted = name.lower()
    for header in headers:
        if str(header.get("name", "")).lower() == wanted:
            return header.get("value") or ""
    return ""


def _plain_text(part):
    chunks = []

    def walk(node):
        if not isinstance(node, dict):
            return
        if node.get("mimeType") == "text/plain":
            data = (node.get("body") or {}).get("data")
            if isinstance(data, str) and data:
                chunks.append(_decode_base64url(data))
        for child in node.get("parts") or []:
            walk(child)

    walk(part)
    return "\n".join(chunks)


def _decode_base64url(data: str) -> str:
    padding = "=" * (-len(data) % 4)
    return urlsafe_b64decode(data + padding).decode()


def _internal_date(raw):
    if not raw:
        return ""
    moment = datetime.fromtimestamp(int(raw) / 1000, timezone.utc)
    return core.to_iso(moment)


def fetch_calendar(plan, now, env, http, run):
    missing = _missing(env, "GOOGLE_TOKEN")
    if missing:
        return False, missing, []
    headers = {"Authorization": f"Bearer {env['GOOGLE_TOKEN']}"}
    days = (plan.get("options") or {}).get("days_ahead")
    if not isinstance(days, int):
        days = 14
    since = plan["since"]
    time_max = core.to_iso(now + timedelta(days=days))
    items = []
    token = None
    for _ in range(3):
        params = {
            "timeMin": since,
            "timeMax": time_max,
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": "50",
        }
        if token:
            params["pageToken"] = token
        url = (
            "https://www.googleapis.com/calendar/v3/calendars/primary/events"
            f"?{urlencode(params)}"
        )
        payload = http("GET", url, headers, None)
        for event in payload.get("items") or []:
            items.append(_calendar_item(event))
        token = payload.get("nextPageToken")
        if not token:
            return True, None, items
    return True, "stopped after 3 pages of events", items


def _calendar_item(event):
    start = event.get("start") or {}
    start_text = start.get("dateTime") or start.get("date") or ""
    description = event.get("description") or ""
    organizer = (event.get("organizer") or {}).get("email")
    attendees = []
    for person in event.get("attendees") or []:
        email = person.get("email") if isinstance(person, dict) else None
        if isinstance(email, str):
            attendees.append(email)
    return _item(
        event.get("id"),
        event.get("summary"),
        event.get("updated") or start_text,
        f"{description}\nstart: {start_text}".strip(),
        event.get("htmlLink"),
        organizer if isinstance(organizer, str) else None,
        attendees,
    )


def fetch_github(plan, now, env, http, run):
    repos = (plan.get("options") or {}).get("repos")
    if not isinstance(repos, list) or not repos:
        return False, "github repos is empty", []
    items = []
    errors = []
    truncated = False
    returned = False
    for repo in repos:
        try:
            repo_items, repo_full = _github_repo(repo, plan["since"], run)
        except SourceError as exc:
            errors.append(_error_text(exc))
            continue
        returned = True
        items.extend(repo_items)
        truncated = truncated or repo_full
    if truncated:
        errors.append("stopped after 100 pulls")
    error = _join(errors)
    if returned:
        return True, error, items
    return False, error, []


def _join(errors):
    unique = []
    for error in errors:
        if error and error not in unique:
            unique.append(error)
    return "; ".join(unique) or None


def _github_repo(repo, since, run):
    fields = "number,title,url,repository,author,updatedAt,state"
    raw = run(
        [
            "gh",
            "search",
            "prs",
            "--involves",
            "@me",
            "--repo",
            repo,
            "--updated",
            f">={since}",
            "--limit",
            "100",
            "--json",
            fields,
        ]
    )
    pulls = _json_list(raw, repo)
    detail_fields = (
        "title,body,author,state,mergedAt,url,headRefName,"
        "reviews,comments,closingIssuesReferences"
    )
    items = []
    for pull in pulls:
        detail = _json_object(
            run(
                [
                    "gh",
                    "pr",
                    "view",
                    str(pull.get("number")),
                    "-R",
                    repo,
                    "--json",
                    detail_fields,
                ]
            ),
            repo,
        )
        items.append(_github_item(repo, pull, detail))
    return items, len(pulls) == 100


def _github_item(repo, pull, detail):
    parts = [detail.get("body") or ""]
    for review in detail.get("reviews") or []:
        if isinstance(review, dict) and review.get("body"):
            parts.append(review["body"])
    for comment in detail.get("comments") or []:
        if isinstance(comment, dict) and comment.get("body"):
            parts.append(comment["body"])
    author = (detail.get("author") or pull.get("author") or {}).get("login")
    return _item(
        f"{repo}#{pull.get('number')}",
        detail.get("title") or pull.get("title"),
        pull.get("updatedAt"),
        "\n".join(part for part in parts if part),
        detail.get("url") or pull.get("url"),
        author,
    )


def _load_json(raw, repo):
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SourceError(f"{repo}: {_error_text(exc)}") from exc


def _json_list(raw, repo):
    parsed = _load_json(raw, repo)
    if not isinstance(parsed, list):
        raise SourceError(f"{repo} search returned no list")
    return parsed


def _json_object(raw, repo):
    parsed = _load_json(raw, repo)
    if not isinstance(parsed, dict):
        raise SourceError(f"{repo} view returned no object")
    return parsed


FETCHERS = {
    "fellow": fetch_fellow,
    "linear": fetch_linear,
    "slack": fetch_slack,
    "calendar": fetch_calendar,
    "gmail": fetch_gmail,
    "github": fetch_github,
}


def main() -> int:
    payload = json.load(sys.stdin)
    meta = stage(payload["planned"], payload["vault"], payload["run_id"])
    sys.stdout.write(json.dumps(meta) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
