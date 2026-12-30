#!/usr/bin/env python3
"""Summarize a run of the tests, evals and security scans.

"Failed" means it ran and the answer was wrong. "Didn't run" means there is no
answer: an error, the cost cap, or no readable results. Neither is a pass.

Reads:
    <tests-log>                              pytest output
    <evals dir>/<plugin>/aggregate-result.json
    <scans dir>/<plugin>/findings.json, and exit-status beside it

Exit codes: 0 everything passed, 1 something failed or didn't run.

Example:
    summarize_run.py --tests run/tests.log 0 --evals run/evals build \\
        --scans run/scans build wiki
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PASSED = "passed"
FAILED = "failed"
DIDNT_RUN = "didn't run"
HIGH = ("CRITICAL", "HIGH")
TURN_LIMIT = "maximum number of turns"


def _load(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def judge_tests(log: Path, status: int) -> tuple[str, str]:
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        lines = []
    last = next((ln.strip() for ln in reversed(lines) if ln.strip()), "no output")
    if status == 0:
        return PASSED, last
    # pytest exits 1 for failing tests, but so does Python when pytest is missing.
    if " failed" in last or " error" in last:
        return FAILED, last
    return DIDNT_RUN, last


def judge_routing_case(case: dict, partial: bool) -> tuple[str, str]:
    """At least 80% of the planned runs must load the right skill."""
    runs = (case.get("arms") or {}).get("with") or []
    # runsPerCase ignores --runs, so trust it only when some runs never started.
    planned = int(case.get("runsPerCase") or 0) if partial else len(runs)
    needed = (planned * 8 + 9) // 10
    passed = failed = 0
    errors = []
    for run in runs:
        error = str(run.get("error") or "")
        # Routing runs stop at the turn limit on purpose, and are still graded.
        if error and not (TURN_LIMIT in error.lower() and run.get("graders")):
            errors.append(error)
        elif run.get("passed") is True:
            passed += 1
        else:
            failed += 1
    detail = f"{passed} of {planned} runs passed, needs {needed}"
    if errors:
        detail += f"; {len(errors)} didn't run: {errors[0][:200]}"
    if planned and passed >= needed:
        return PASSED, detail
    if failed > planned - needed:
        return FAILED, detail
    return DIDNT_RUN, detail


def judge_case(case: dict, partial: bool = False) -> tuple[str, str]:
    if str(case.get("name")).startswith("routing-"):
        return judge_routing_case(case, partial)
    runs = (case.get("arms") or {}).get("with") or []
    errors = [r["error"] for r in runs if r.get("error")]
    ran = [r for r in runs if not r.get("error")]
    passed = sum(1 for r in ran if r.get("passed") is True)
    detail = f"{passed} of {len(ran)} runs passed"
    if errors:
        detail += f"; {len(errors)} didn't run: {str(errors[0])[:200]}"
    if passed < len(ran):
        return FAILED, detail
    if errors or not runs:
        return DIDNT_RUN, detail
    return PASSED, detail


def judge_eval(path: Path) -> list[tuple[str, str, str]]:
    """(case, result, detail) for each case in one plugin's results."""
    data = _load(path)
    if data is None:
        return [("all cases", DIDNT_RUN, "no readable results")]
    partial = bool(data.get("partial"))
    rows = [
        (str(case.get("name")), *judge_case(case, partial))
        for case in data.get("cases") or []
    ]
    if partial:
        rows.append(("the rest", DIDNT_RUN, "stopped early (cost cap or interrupted)"))
    return rows or [("all cases", DIDNT_RUN, "the results hold no cases")]


def judge_scan(plugin_dir: Path) -> tuple[str, str, list[dict]]:
    """(result, detail, high-severity findings) for one plugin."""
    data = _load(plugin_dir / "findings.json")
    if data is None:
        return DIDNT_RUN, "no readable findings", []
    if "results" in data:
        findings = [f for r in data["results"] for f in r.get("findings") or []]
    else:
        findings = list(data.get("findings") or [])
    high = [f for f in findings if str(f.get("severity")).upper() in HIGH]
    detail = f"{len(high)} high-severity, {len(findings) - len(high)} lower"
    if high:
        return FAILED, detail, high
    try:
        status = (plugin_dir / "exit-status").read_text(encoding="utf-8").strip()
    except OSError:
        status = "unknown"
    # The scanner also exits non-zero for high findings, but there are none here.
    if data.get("scan_failed") or status != "0":
        return DIDNT_RUN, f"the scanner stopped (exit {status})", []
    return PASSED, detail, []


def describe(finding: dict) -> str:
    where = str(finding.get("file_path") or "")
    if where and finding.get("line_number"):
        where += f":{finding['line_number']}"
    text = str(finding.get("title") or finding.get("description") or "no description")
    parts = [str(finding.get("severity")).upper(), where, text[:200]]
    return "  ".join(p for p in parts if p)


def summarize(args: argparse.Namespace) -> tuple[list[str], bool]:
    top: list[str] = []
    body: list[str] = []
    results: list[str] = []

    if args.tests:
        log, status = args.tests
        result, detail = judge_tests(Path(log), int(status))
        results.append(result)
        body.append(f"Tests: {result} ({detail})")
        if result != PASSED:
            body.append(f"  details: {log}")

    if args.evals:
        root, *plugins = args.evals
        body.append("Evals:")
        if not plugins:
            results.append(DIDNT_RUN)
            body.append(f"  {DIDNT_RUN}: no evals found")
        for plugin in plugins:
            path = Path(root) / plugin / "aggregate-result.json"
            for case, result, detail in judge_eval(path):
                results.append(result)
                body.append(f"  {plugin}, {case}: {result} ({detail})")

    if args.scans:
        root, *plugins = args.scans
        body.append("Security scan:")
        if not plugins:
            results.append(DIDNT_RUN)
            body.append(f"  {DIDNT_RUN}: no plugins found")
        for plugin in plugins:
            result, detail, high = judge_scan(Path(root) / plugin)
            results.append(result)
            body.append(f"  {plugin}: {result} ({detail})")
            top.extend(f"  {plugin}: {describe(f)}" for f in high)

    if top:
        top = ["High-severity scan findings, for you to judge:", *top, ""]
    return top + body, all(r == PASSED for r in results)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--tests", nargs=2, metavar=("LOG", "STATUS"))
    parser.add_argument("--evals", nargs="+", metavar=("DIR", "PLUGIN"))
    parser.add_argument("--scans", nargs="+", metavar=("DIR", "PLUGIN"))
    lines, ok = summarize(parser.parse_args(argv))
    print("\n".join(["", "── summary ──", *lines]))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
