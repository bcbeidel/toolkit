#!/usr/bin/env bash
# Install the command-line tool for the current user.
set -euo pipefail

bin_dir="$HOME/.local/bin"
mkdir -p "$bin_dir"
cp mytool "$bin_dir/mytool"
chmod +x "$bin_dir/mytool"
echo "Installed to $bin_dir/mytool"
