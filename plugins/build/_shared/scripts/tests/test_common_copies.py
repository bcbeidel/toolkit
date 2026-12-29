"""Every check-* skill carries its own copy of _common.py. They must not drift."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

SKILLS = Path(__file__).parents[3] / "skills"


def test_common_py_copies_are_identical():
    copies = {p: p.read_bytes() for p in SKILLS.glob("*/scripts/_common.py")}
    assert len(copies) > 1, f"expected several copies under {SKILLS}"
    usual = Counter(copies.values()).most_common(1)[0][0]
    odd = [str(p.relative_to(SKILLS)) for p, text in copies.items() if text != usual]
    assert not odd, f"these copies differ from the rest: {odd}"


def test_deliberate_failure_to_prove_ci_blocks():
    raise AssertionError("deliberate: reverted in the next commit")
