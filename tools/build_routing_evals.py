#!/usr/bin/env python3
"""Turn plugins/<plugin>/evals/routing.csv into cases for `claude plugin eval`.

Each row asks: does this request load the right skill, and no similar one?
Writes plugins/<plugin>/evals/routing/<id>/. That folder is generated and
gitignored: edit the table, not the cases.

A run starts in an empty folder, so a script named in a request must exist in
plugins/<plugin>/evals/files/. The case's fixture.sh writes it into that folder.

Free: it only writes files. It never deletes any. If the folder holds files the
table no longer calls for, it stops and names them, because the runner would
still run them. A plugin without a table is skipped.

Example:
    build_routing_evals.py build
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shlex
import sys
from pathlib import Path

REPO = Path(__file__).parent.parent
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
SCRIPT = re.compile(r"\b[\w-]+\.sh\b")

RUNS = 10
MAX_TURNS = 3  # enough to choose a skill; the run stops before the skill does much
TIMEOUT_SECONDS = 180


def front_matter(fields: dict) -> str:
    # A JSON value is also a valid YAML value.
    lines = [f"{key}: {json.dumps(value)}" for key, value in fields.items()]
    return "\n".join(["---", *lines, "---", ""])


def loads(plugin: str, skills: list[str]) -> str:
    """Regex for a Skill call naming one of these, with or without the prefix."""
    return rf'"skill"\s*:\s*"(?:{plugin}:)?(?:{"|".join(skills)})"'


def grader(pattern: str, forbid: bool) -> str:
    fields = {"type": "tool_used", "tool": "Skill", "input_match": pattern}
    return front_matter({**fields, "min": 0, "max": 0} if forbid else fields)


def case_files(row: dict, plugin: str, skills: list[str]) -> dict[str, str]:
    """{path below the case folder: text} for one row."""
    settings = {
        "name": f"routing-{row['id']}",
        "tags": ["routing"],
        "runs": RUNS,
        "max_turns": MAX_TURNS,
        "timeout_seconds": TIMEOUT_SECONDS,
        "allowed_tools": ["Read", "Glob", "Grep", "Skill"],
    }
    files = {"prompt.md": f"{front_matter(settings)}\n{row['prompt']}\n"}
    if row["expect"] == "none":
        files["graders/no-skill.md"] = grader(loads(plugin, skills), forbid=True)
    else:
        pattern = loads(plugin, [row["expect"]])
        files["graders/expected.md"] = grader(pattern, forbid=False)
    for name in row["not"].split():
        files[f"graders/not-{name}.md"] = grader(loads(plugin, [name]), forbid=True)
    return files


def fixture_files(row: dict, samples: Path) -> dict[str, str]:
    """The setup step that writes each script the request names, if any."""
    names = sorted(set(SCRIPT.findall(row["prompt"])))
    if not names:
        return {}
    lines = ["#!/usr/bin/env bash", "set -euo pipefail"]
    for name in names:
        text = (samples / name).read_text(encoding="utf-8")
        lines.append(f"printf '%s' {shlex.quote(text)} > {name}")
    case = {
        "schema_version": "1.1",
        "name": f"routing-{row['id']}",
        "context": {"scaffold_script": "fixture.sh"},
    }
    return {
        "case.yaml": json.dumps(case, indent=2) + "\n",  # JSON is valid YAML
        "fixture.sh": "\n".join(lines) + "\n",
    }


def build(plugin_dir: Path) -> int:
    """Write the cases and return how many there are."""
    table = plugin_dir / "evals" / "routing.csv"
    if not table.exists():
        return 0
    with table.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    skills = sorted(p.parent.name for p in plugin_dir.glob("skills/*/SKILL.md"))
    out = plugin_dir / "evals" / "routing"

    wanted: dict[Path, str] = {}
    for row in rows:
        if not NAME.fullmatch(row["id"]):
            raise ValueError(f"{row['id']!r} can't be used as a folder name")
        unknown = {row["expect"], *row["not"].split()} - {*skills, "none"}
        if unknown:
            raise ValueError(f"{row['id']}: no such skill: {sorted(unknown)}")
        files = case_files(row, plugin_dir.name, skills)
        files.update(fixture_files(row, plugin_dir / "evals" / "files"))
        for path, text in files.items():
            wanted[out / row["id"] / path] = text

    leftover = sorted(p for p in out.rglob("*") if p.is_file() and p not in wanted)
    if leftover:
        names = ", ".join(str(p.relative_to(out)) for p in leftover)
        raise ValueError(f"the table no longer calls for these in {out}: {names}")
    for path, text in wanted.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("plugins", nargs="*", metavar="plugin")
    for plugin in parser.parse_args(argv).plugins:
        try:
            count = build(REPO / "plugins" / plugin)
        except (OSError, ValueError) as err:
            print(f"error: {plugin}: {err}", file=sys.stderr)
            return 1
        print(f"{plugin}: {count} routing cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
