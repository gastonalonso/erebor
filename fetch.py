#!/usr/bin/env python3
"""Stage one SourceBatch file for every configured source."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# Live fetchers register here under their sources.json name.
FETCHERS = {}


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
    http_fn = http or _default_http
    run_fn = run or _default_run

    meta = {}
    for name, plan in planned.items():
        try:
            if fixtures is not None:
                ok, error, items = _from_fixture(fixtures, name)
            else:
                ok, error, items = _live(name, plan, now, env, http_fn, run_fn)
        except Exception as exc:  # noqa: BLE001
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
        raise RuntimeError(f"exit {completed.returncode}: {completed.stderr}")
    return completed.stdout


def main() -> int:
    payload = json.load(sys.stdin)
    meta = stage(payload["planned"], payload["vault"], payload["run_id"])
    sys.stdout.write(json.dumps(meta) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
