#!/usr/bin/env bash
# Tag a release and push the tag.
# Usage: release.sh <version>
set -euo pipefail

version="${1:?usage: release.sh <version>}"

git checkout main
git pull --ff-only
git tag -a "v$version" -m "Release $version"
git push origin "v$version"
echo "Released v$version"
