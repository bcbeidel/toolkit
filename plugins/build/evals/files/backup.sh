#!/usr/bin/env bash
# Copy every file in one folder to another.
# Usage: backup.sh <source> <destination>
set -euo pipefail

src=$1
dest=$2

mkdir -p $dest
for f in $src/*; do
  cp $f $dest/$(basename $f).bak
done
echo "Backed up $src to $dest"
