"""Run the paid make targets against stand-ins. Nothing here calls a model."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent.parent

# Logs its arguments, then writes the results the real tool would.
STAND_IN = """\
#!{python}
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open({log!r}, "a") as f:
    f.write({name!r} + " " + " ".join(args) + "\\n")
if {name!r} == "claude" and args[0] == "plugin":
    out = Path(args[args.index("--output-dir") + 1])
    out.mkdir(parents=True)
    (out / "aggregate-result.json").write_text({payload!r})
elif {name!r} == "scanner":
    Path(args[args.index("--output") + 1]).write_text({payload!r})
    bad = [str(p) for p in Path(args[1]).rglob("*.pyc")]
    assert not bad, bad
elif {name!r} == "python":
    if args[:2] != ["-m", "pytest"]:
        os.execv({python!r}, [{python!r}, *args])
    print({payload!r})
sys.exit({code})
"""


class Runner:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.log = tmp / "calls.log"
        self.env = {
            k: v for k, v in os.environ.items() if not k.startswith(("MAKE", "MFLAGS"))
        }
        self.env["ANTHROPIC_API_KEY"] = "stand-in"
        self.tests("3 passed", 0)
        self.evals(passed=True)
        self.scans([], 0)

    def _stand_in(self, name: str, payload: str, code: int) -> None:
        path = self.tmp / name
        path.write_text(
            STAND_IN.format(
                python=sys.executable,
                log=str(self.log),
                name=name,
                payload=payload,
                code=code,
            )
        )
        path.chmod(0o755)

    def tests(self, last_line: str, code: int) -> None:
        self._stand_in("python", last_line, code)

    def evals(self, passed: bool) -> None:
        runs = [{"passed": passed, "error": None}]
        data = {"partial": False, "cases": [{"name": "c1", "arms": {"with": runs}}]}
        self._stand_in("claude", json.dumps(data), 0 if passed else 1)

    def scans(self, findings: list[dict], code: int) -> None:
        self._stand_in("scanner", json.dumps({"findings": findings}), code)

    def make(self, *args: str, **overrides: str) -> tuple[int, str]:
        settings = {
            "PYTHON": self.tmp / "python",
            "CLAUDE": self.tmp / "claude",
            "SKILL_SCANNER": self.tmp / "scanner",
            "RUN_DIR": self.tmp / "run",
            "SCAN_OUTPUT_DIR": self.tmp / "scan-output",
            "EVAL_PLUGINS": "stand-in",  # not a real plugin: its cases would be rebuilt
            "PLUGIN": "wiki",
            **overrides,
        }
        done = subprocess.run(
            ["make", *args, *(f"{k}={v}" for k, v in settings.items())],
            cwd=REPO,
            env=self.env,
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stdout + done.stderr

    def calls(self) -> str:
        return self.log.read_text() if self.log.exists() else ""


@pytest.fixture
def runner(tmp_path):
    return Runner(tmp_path)


@pytest.mark.parametrize("target", ["eval", "scan", "all"])
@pytest.mark.parametrize("confirm", [[], ["CONFIRM=no"], ["CONFIRM="]])
def test_nothing_runs_without_confirm(runner, target, confirm):
    runner.env["CONFIRM"] = "yes"  # exported, not typed: must not count
    rc, out = runner.make(target, *confirm)
    assert rc == 2
    assert "Nothing was run" in out
    assert "$20" in out or target == "scan"
    assert "no cost cap" in out or target == "eval"
    assert runner.calls() == ""


def test_all_passes(runner):
    rc, out = runner.make("all", "CONFIRM=yes")
    assert rc == 0, out
    assert "Tests: passed" in out
    assert "stand-in, c1: passed" in out
    assert "wiki: passed" in out
    assert out.count("── summary ──") == 1
    calls = runner.calls()
    assert "--max-cost-usd 20" in calls
    assert "--scaffold" in calls
    generated = calls.index("tools/build_routing_evals.py stand-in")
    assert generated < calls.index("claude plugin eval")


def test_failing_tests_fail_all(runner):
    runner.tests("1 failed, 2 passed", 1)
    rc, out = runner.make("all", "CONFIRM=yes")
    assert rc != 0
    assert "Tests: failed" in out
    assert "stand-in, c1: passed" in out


def test_failing_eval_and_scan_only_inform(runner):
    runner.evals(passed=False)
    runner.scans([{"severity": "HIGH", "title": "Bad thing"}], 1)
    rc, out = runner.make("all", "CONFIRM=yes")
    assert rc == 0, out
    assert "stand-in, c1: failed" in out
    assert "wiki: failed" in out
    assert out.index("Bad thing") < out.index("Tests: passed")


def test_scan_that_cannot_start_didnt_run(runner):
    rc, out = runner.make("all", "CONFIRM=yes", SKILL_SCANNER="no-such-scanner")
    assert rc == 0, out
    assert "no-such-scanner is not installed" in out
    assert "wiki: didn't run" in out


def test_old_findings_are_not_reused(runner):
    assert runner.make("scan", "CONFIRM=yes")[0] == 0
    del runner.env["ANTHROPIC_API_KEY"]
    rc, out = runner.make("scan", "CONFIRM=yes")
    assert rc != 0
    assert "ANTHROPIC_API_KEY is not set" in out
    assert "wiki: didn't run" in out
