#!/usr/bin/env python3
"""Stand-in for `aven`: a JSON file at --db holds its export tables.

A file named `<db>.fail` makes every command fail; `<db>.fail-add` only `add`.
"""

import argparse
import json
import sys
from pathlib import Path

WORKSPACE = "w1"
STAMP = "2026-11-02T00:00:00Z"
TABLES = ("projects", "metadata_fields", "tasks", "task_metadata", "notes")

parser = argparse.ArgumentParser()
parser.add_argument("--db", type=Path)
parser.add_argument("--workspace")
commands = parser.add_subparsers(dest="command")
export = commands.add_parser("export")
export.add_argument("--output", type=Path)
add = commands.add_parser("add")
for flag in ("--project", "--status", "--metadata", "--due"):
    add.add_argument(flag, default="")
add.add_argument("--description-stdin", action="store_true")
add.add_argument("title")
project = commands.add_parser("project")
project.add_argument("action", choices=["create"])
project.add_argument("name")
note = commands.add_parser("note")
note.add_argument("ref")
note.add_argument("--stdin", action="store_true")
args = parser.parse_args()

for failure in (f"{args.db}.fail", f"{args.db}.fail-{args.command}"):
    if Path(failure).exists():
        sys.exit("Error: database is locked")

if args.db.exists():
    tables = json.loads(args.db.read_text())
else:
    tables = {name: [] for name in TABLES}
    tables["workspaces"] = [{"id": WORKSPACE, "key": "default"}]


def insert(table, **row):
    tables[table].append({"workspace_id": WORKSPACE, **row})


def find_or_insert(table, key, **row):
    if not any(found["key"] == key for found in tables[table]):
        insert(table, id=f"{table}-{key}", key=key, **row)
    return f"{table}-{key}"


if args.command == "export":
    data = {"format": "aven-export", "version": 2, "tables": tables}
    args.output.write_text(json.dumps(data))
elif args.command == "add":
    prefix = args.project[:3].upper()
    task_id = f"T{len(tables['tasks']):03}ABCDEFGH"
    insert(
        "tasks",
        id=task_id,
        title=args.title,
        description=sys.stdin.read(),
        # Like the real one, `add` creates a project it doesn't know.
        project_id=find_or_insert(
            "projects", args.project, prefix=prefix, deleted=0
        ),
        status=args.status or "inbox",
        priority="none",
        due_on=args.due,
        updated_at=STAMP,
        deleted=0,
    )
    if args.metadata:
        key, value = args.metadata.split("=", 1)
        field = find_or_insert("metadata_fields", key)
        insert("task_metadata", task_id=task_id, field_id=field, value=value)
    print(f"created {prefix}-{task_id[:4]} ref={task_id[:4]}")
elif args.command == "project":
    key = args.name.lower()
    find_or_insert("projects", key, name=args.name, prefix="IDS", deleted=0)
elif args.command == "note":
    insert("notes", task_id=args.ref, body=sys.stdin.read())
    print("noted")
args.db.write_text(json.dumps(tables))
