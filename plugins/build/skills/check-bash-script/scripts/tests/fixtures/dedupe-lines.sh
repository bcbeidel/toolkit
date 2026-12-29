#!/usr/bin/env bash
# dedupe-lines.sh - print the unique lines of a file, sorted.
# Usage: dedupe-lines.sh FILE
# Exit codes: 0 success, 1 unreadable input, 2 usage error
set -euo pipefail

readonly PROG="${0##*/}"

dedupe() {
  local input="${1}"
  local work_file
  work_file="$(mktemp)"
  sort -u -- "${input}" >"${work_file}"
  printf '%s\n' "$(<"${work_file}")"
  rm -f -- "${work_file}"
}

main() {
  if [[ $# -ne 1 ]]; then
    printf 'usage: %s FILE\n' "${PROG}" >&2
    exit 2
  fi
  [[ -r ${1} ]] || exit 1
  dedupe "${1}"
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  main "$@"
fi
