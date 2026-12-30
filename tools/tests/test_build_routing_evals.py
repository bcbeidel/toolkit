"""The cases generated from a routing table. Nothing here calls a model."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import build_routing_evals  # noqa: E402

HEADER = "id,prompt,expect,not\n"
ROW = 'fix-it,"Look at a.sh, please",check-a,build-a\n'
NONE_ROW = "just-asking,What is a shell?,none,\n"
SAMPLE = "#!/bin/bash\necho \"it's $1\" \\\n  %s `x`\n"


@pytest.fixture
def plugin(tmp_path):
    for name in ("build-a", "check-a", "check-a-chain"):
        (tmp_path / "demo" / "skills" / name).mkdir(parents=True)
        (tmp_path / "demo" / "skills" / name / "SKILL.md").touch()
    (tmp_path / "demo" / "evals" / "files").mkdir(parents=True)
    for name in ("a.sh", "b.sh"):
        (tmp_path / "demo" / "evals" / "files" / name).write_text(SAMPLE)
    return tmp_path / "demo"


def build(plugin: Path, rows: str) -> Path:
    (plugin / "evals" / "routing.csv").write_text(HEADER + rows)
    build_routing_evals.build(plugin)
    return plugin / "evals" / "routing"


def fields(path: Path) -> dict:
    block = path.read_text().split("---\n")[1]
    pairs = (line.split(": ", 1) for line in block.splitlines())
    return {key: json.loads(value) for key, value in pairs}


def matches(grader: Path, skill: str) -> bool:
    call = json.dumps({"skill": skill})
    return bool(re.search(fields(grader)["input_match"], call))


def test_a_row_becomes_a_case(plugin):
    case = build(plugin, ROW) / "fix-it"
    settings = fields(case / "prompt.md")
    assert settings["name"] == "routing-fix-it"
    assert (settings["runs"], settings["max_turns"]) == (10, 3)
    assert (case / "prompt.md").read_text().endswith("---\n\nLook at a.sh, please\n")
    graders = sorted(p.name for p in (case / "graders").iterdir())
    assert graders == ["expected.md", "not-build-a.md"]


def test_graders_match_only_their_skill(plugin):
    graders = build(plugin, ROW) / "fix-it" / "graders"
    expected, forbidden = graders / "expected.md", graders / "not-build-a.md"
    assert matches(expected, "check-a")
    assert matches(expected, "demo:check-a")
    for other in ("check-a-chain", "build-a", "other:check-a"):
        assert not matches(expected, other)
    assert "max" not in fields(expected)
    assert matches(forbidden, "demo:build-a")
    assert (fields(forbidden)["min"], fields(forbidden)["max"]) == (0, 0)


def test_none_forbids_every_skill(plugin):
    grader = build(plugin, NONE_ROW) / "just-asking" / "graders" / "no-skill.md"
    for skill in ("build-a", "check-a", "demo:check-a-chain"):
        assert matches(grader, skill)
    assert fields(grader)["max"] == 0


def test_setup_writes_the_named_script(plugin, tmp_path):
    out = build(plugin, ROW + NONE_ROW)
    case = json.loads((out / "fix-it" / "case.yaml").read_text())
    assert case["name"] == "routing-fix-it"
    script = out / "fix-it" / case["context"]["scaffold_script"]
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    subprocess.run(["bash", str(script)], cwd=workspace, check=True)
    assert {p.name: p.read_text() for p in workspace.iterdir()} == {"a.sh": SAMPLE}
    assert not (out / "just-asking" / "case.yaml").exists()


def test_rebuilding_updates_a_prompt(plugin):
    build(plugin, ROW)
    out = build(plugin, ROW.replace("a.sh", "b.sh"))
    assert "Look at b.sh" in (out / "fix-it" / "prompt.md").read_text()


def test_leftovers_from_a_removed_row_stop_the_build(plugin):
    out = build(plugin, ROW + NONE_ROW)
    with pytest.raises(ValueError, match="just-asking/prompt.md"):
        build(plugin, ROW)
    assert (out / "just-asking" / "prompt.md").exists()


@pytest.mark.parametrize(
    "bad",
    ["../../oops,Hi,none,\n", "typo,Hi,check-b,\n", "lost,Fix c.sh,none,\n"],
)
def test_a_bad_row_writes_nothing(plugin, bad):
    with pytest.raises((OSError, ValueError)):
        build(plugin, ROW + bad)
    assert not (plugin / "evals" / "routing").exists()


def test_a_plugin_without_a_table_is_skipped(tmp_path):
    assert build_routing_evals.build(tmp_path) == 0
