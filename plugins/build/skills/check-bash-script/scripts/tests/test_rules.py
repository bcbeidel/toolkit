"""What the rules should say about known scripts. The owner approved each answer.

The scripts under test run as subprocesses: other skills have scripts with the
same names, so importing them would clash. The cases are read, never executed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
HEADER = "#!/usr/bin/env bash\nset -euo pipefail\n"  # cases start on line 3
MKTEMP = "mktemp-trap-pairing"
TRAP = "trap 'rm -f \"$x\"' EXIT\n"


def run(script: str, target: Path) -> list[dict]:
    """Every rule's result from one check script."""
    runner = "bash" if script.endswith(".sh") else sys.executable
    done = subprocess.run(
        [runner, str(SCRIPTS / script), str(target)], capture_output=True, text=True
    )
    assert done.stdout, done.stderr
    data = json.loads(done.stdout)
    return data if isinstance(data, list) else [data]


def findings(script: str, rule: str, target: Path) -> list[tuple[str, int]]:
    """(status, line) for each finding of one rule."""
    (result,) = [r for r in run(script, target) if r["rule_id"] == rule]
    return [(f["status"], f["location"]["line"]) for f in result["findings"]]


@pytest.fixture
def case(tmp_path):
    def write(body: str) -> Path:
        path = tmp_path / "case.sh"
        path.write_text(HEADER + body)
        return path

    return write


def test_1_unquoted_variable_in_rm_fails(case):
    assert shutil.which("shellcheck"), 'needs ShellCheck: pip install -e ".[dev]"'
    target = case('target="$1"\nrm -rf $target\n')
    found = findings("check_shellcheck.py", "unquoted-variable-expansion", target)
    assert found == [("fail", 4)]


def test_2_temp_file_without_a_trap_fails():
    target = FIXTURES / "dedupe-lines.sh"
    assert findings("check_structure.py", MKTEMP, target) == [("fail", 12)]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param('x="$(mktemp)"\n' + TRAP, id="2a-trap-on-next-line"),
        pytest.param('x="$(mktemp)"\n\n# Clean up.\n' + TRAP, id="2a-after-comment"),
        pytest.param('x=""\n' + TRAP + 'x="$(mktemp)"\n', id="2b-trap-first"),
        pytest.param("REQUIRED_CMDS=(awk mktemp sort)\n", id="2c-only-a-word"),
    ],
)
def test_2_safe_temp_file_use_passes(case, body):
    assert findings("check_structure.py", MKTEMP, case(body)) == []


def test_2d_trap_after_a_command_that_can_fail_warns(case):
    target = case('x="$(mktemp)"\nsort "$1" >"$x"\n' + TRAP)
    assert findings("check_structure.py", MKTEMP, target) == [("warn", 3)]


CLEAN = """\
#!/usr/bin/env bash
# count-lines.sh - print the number of lines in a file.
# Usage: count-lines.sh DIR NAME
# Exit codes: 0 success, 1 unreadable input, 2 usage error
set -euo pipefail

readonly PROG="${0##*/}"

main() {
  if [[ $# -ne 2 ]]; then
    printf 'usage: %s DIR NAME\\n' "$PROG" >&2
    exit 2
  fi
  local dir="$1"
  local name="$2"
  local count=0
  [[ -r "$dir/$name" ]] || exit 1
  while IFS= read -r _; do
    count=$((count + 1))
  done <"$dir/$name"
  printf '%s\\n' "$count"
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  main "$@"
fi
"""


@pytest.mark.parametrize("script", sorted(p.name for p in SCRIPTS.glob("check_*")))
def test_3_clean_script_has_no_findings(tmp_path, script):
    target = tmp_path / "count-lines.sh"
    target.write_text(CLEAN)
    found = [f for result in run(script, target) for f in result["findings"]]
    assert found == []


def test_3a_probable_missing_braces_warn(case):
    target = case('prefix="a"\nprintf "%s\\n" "$prefix_log"\n')
    assert findings("check_idioms.py", "var-braces", target) == [("warn", 4)]


def test_3a_assigned_variable_passes(case):
    target = case('prefix="a"\nprefix_log="b"\nprintf "%s\\n" "$prefix_log"\n')
    assert findings("check_idioms.py", "var-braces", target) == []


def test_3b_all_capitals_name_passes(case):
    # Usually an environment variable, so never assigned in the script.
    target = case('PYTHON="python3"\nprintf "%s\\n" "$PYTHON" "$PYTHONPATH"\n')
    assert findings("check_idioms.py", "var-braces", target) == []
