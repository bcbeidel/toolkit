"""Free checks on the routing tables: plugins/<plugin>/evals/routing.csv."""

from __future__ import annotations

import csv
import re
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent.parent
TABLES = sorted(REPO.glob("plugins/*/evals/routing.csv"))


def read(table: Path) -> list[dict]:
    with table.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def skills(table: Path) -> set[str]:
    return {p.parent.name for p in table.parents[1].glob("skills/*/SKILL.md")}


def test_there_is_a_table():
    assert TABLES


@pytest.mark.parametrize("table", TABLES, ids=lambda t: t.parents[1].name)
class TestTable:
    def test_columns_and_ids(self, table):
        rows = read(table)
        assert list(rows[0]) == ["id", "prompt", "expect", "not"]
        ids = [r["id"] for r in rows]
        assert len(set(ids)) == len(ids)
        assert all(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", i) for i in ids)

    def test_prompts(self, table):
        prompts = [r["prompt"] for r in read(table)]
        assert len(set(prompts)) == len(prompts)
        for prompt in prompts:
            named = [s for s in skills(table) if s in prompt]
            assert not named, f"{prompt!r} names a skill"
            assert not re.search(r"(?:^|\s)[~/]", prompt), f"{prompt!r} has a path"

    def test_named_scripts_have_samples(self, table):
        prompts = " ".join(r["prompt"] for r in read(table))
        named = set(re.findall(r"\b[\w-]+\.sh\b", prompts))
        assert named == {p.name for p in table.parent.glob("files/*")}

    def test_skills_exist(self, table):
        for row in read(table):
            named = row["not"].split()
            if row["expect"] == "none":
                assert not named, f"{row['id']}: none already forbids every skill"
                continue
            assert row["expect"] not in named, row["id"]
            assert {row["expect"], *named} <= skills(table), row["id"]

    def test_coverage(self, table):
        rows = read(table)
        expected = [r["expect"] for r in rows]
        near_misses = {name for r in rows for name in r["not"].split()}
        assert expected.count("none") >= 3
        for skill in set(expected) - {"none"}:
            assert expected.count(skill) >= 4, skill
            assert skill in near_misses, f"{skill} is never a near miss"
