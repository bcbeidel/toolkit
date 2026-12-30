from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "summarize_run.py"
OK = {"passed": True, "error": None}
WRONG = {"passed": False, "error": None}
ERRORED = {"passed": False, "error": "EACCES"}


def summarize(*args: object) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
    )
    assert not done.stderr, done.stderr
    return done.returncode, done.stdout


@pytest.mark.parametrize(
    ("status", "last_line", "expected", "code"),
    [
        (0, "481 passed in 1.19s", "Tests: passed", 0),
        (1, "1 failed, 480 passed in 1.19s", "Tests: failed", 1),
        (2, "13 errors in 0.50s", "Tests: failed", 1),
        (1, "python3: No module named pytest", "Tests: didn't run", 1),
    ],
)
def test_tests(tmp_path, status, last_line, expected, code):
    log = tmp_path / "tests.log"
    log.write_text(f"....\n{last_line}\n")
    rc, out = summarize("--tests", log, status)
    assert expected in out
    assert rc == code


def write_eval(
    root: Path,
    runs: list[dict],
    partial: bool = False,
    name: str = "c1",
    planned: int | None = None,
) -> None:
    case = {"name": name, "runsPerCase": planned or len(runs), "arms": {"with": runs}}
    (root / "build").mkdir()
    (root / "build" / "aggregate-result.json").write_text(
        json.dumps({"partial": partial, "cases": [case]})
    )


@pytest.mark.parametrize(
    ("runs", "expected", "code"),
    [
        ([OK, OK], "c1: passed", 0),
        ([OK, WRONG], "c1: failed", 1),
        ([ERRORED, ERRORED], "c1: didn't run", 1),
        ([OK, ERRORED], "c1: didn't run", 1),
        ([WRONG, ERRORED], "c1: failed", 1),
        ([], "c1: didn't run", 1),
    ],
)
def test_eval_results(tmp_path, runs, expected, code):
    write_eval(tmp_path, runs)
    rc, out = summarize("--evals", tmp_path, "build")
    assert expected in out
    assert rc == code


LIMIT = "exit 1: Reached maximum number of turns (3)"
STOPPED_OK = {"passed": True, "error": LIMIT, "graders": [{"passed": True}]}
STOPPED_WRONG = {"passed": False, "error": LIMIT, "graders": [{"passed": False}]}
UNGRADED = {"passed": False, "error": LIMIT, "graders": []}


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ([OK] * 8 + [WRONG] * 2, "passed"),
        ([OK] * 7 + [WRONG] * 3, "failed"),
        ([OK] * 8 + [ERRORED] * 2, "passed"),
        ([OK] * 7 + [WRONG] + [ERRORED] * 2, "didn't run"),
        ([STOPPED_OK] * 10, "passed"),
        ([STOPPED_OK] * 7 + [STOPPED_WRONG] * 3, "failed"),
        ([UNGRADED] * 10, "didn't run"),
        ([OK], "passed"),
        ([WRONG], "failed"),
        ([], "didn't run"),
    ],
)
def test_routing_needs_8_of_10(tmp_path, runs, expected):
    write_eval(tmp_path, runs, name="routing-c1")
    rc, out = summarize("--evals", tmp_path, "build")
    assert f"routing-c1: {expected}" in out
    assert rc == (0 if expected == "passed" else 1)


@pytest.mark.parametrize(
    ("run", "partial", "expected"),
    [
        (OK, False, "passed (1 of 1 "),
        (WRONG, False, "failed (0 of 1 "),
        (OK, True, "didn't run (1 of 10 "),  # the cost cap stopped the other 9
    ],
)
def test_runs_override_is_not_in_runs_per_case(tmp_path, run, partial, expected):
    write_eval(tmp_path, [run], partial, name="routing-c1", planned=10)
    assert f"routing-c1: {expected}" in summarize("--evals", tmp_path, "build")[1]


def test_turn_limit_is_still_an_error_for_other_evals(tmp_path):
    write_eval(tmp_path, [STOPPED_OK])
    assert "c1: didn't run" in summarize("--evals", tmp_path, "build")[1]


def test_partial_eval_is_not_a_pass(tmp_path):
    write_eval(tmp_path, [OK], partial=True)
    rc, out = summarize("--evals", tmp_path, "build")
    assert "the rest: didn't run" in out
    assert rc == 1


def test_missing_results_and_no_evals_didnt_run(tmp_path):
    rc, out = summarize("--evals", tmp_path, "build")
    assert "didn't run (no readable results)" in out
    assert rc == 1
    rc, out = summarize("--evals", tmp_path)
    assert "didn't run: no evals found" in out
    assert rc == 1


def write_scan(root: Path, data: object, status: str | None = "0") -> None:
    (root / "build").mkdir()
    (root / "build" / "findings.json").write_text(json.dumps(data))
    if status is not None:
        (root / "build" / "exit-status").write_text(status)


HIGH = {"severity": "high", "title": "Bad thing", "file_path": "a.sh", "line_number": 7}
LOW = {"severity": "LOW", "title": "Small thing"}


@pytest.mark.parametrize(
    ("data", "status", "expected", "code"),
    [
        ({"results": [{"findings": [LOW]}]}, "0", "build: passed", 0),
        ({"findings": []}, "0", "build: passed", 0),
        ({"results": [{"findings": [LOW, HIGH]}]}, "1", "build: failed", 1),
        ({"findings": [HIGH], "scan_failed": True}, "1", "build: failed", 1),
        ({"findings": [], "scan_failed": True}, "0", "build: didn't run", 1),
        ({"findings": [LOW]}, "2", "build: didn't run", 1),
        ({"findings": []}, None, "build: didn't run", 1),
        ([], "0", "build: didn't run", 1),
    ],
)
def test_scan_results(tmp_path, data, status, expected, code):
    write_scan(tmp_path, data, status)
    rc, out = summarize("--scans", tmp_path, "build")
    assert expected in out
    assert rc == code


def test_high_findings_come_first(tmp_path):
    log = tmp_path / "tests.log"
    log.write_text("3 passed\n")
    write_scan(tmp_path, {"findings": [HIGH]}, "1")
    _, out = summarize("--tests", log, 0, "--scans", tmp_path, "build")
    assert out.index("HIGH  a.sh:7  Bad thing") < out.index("Tests: passed")
