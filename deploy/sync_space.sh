#!/usr/bin/env bash
# Build the Hugging Face Space commit for a git ref (default: main) and print its id.
#
# The Space needs YAML front matter at the top of README.md; GitHub would render
# it as a table, so it lives in deploy/space-header.md and is added here. The
# commit sits on top of the Space's own history, so publishing is a normal,
# fast-forward push:
#
#   git remote add space https://huggingface.co/spaces/oshom/finsight-ai   # once
#   commit=$(deploy/sync_space.sh)
#   git push space "$commit":refs/heads/main
set -euo pipefail

ref="${1:-main}"
remote="${SPACE_REMOTE:-space}"

git fetch --quiet "$remote" main
parent=$(git rev-parse "$remote/main")

readme=$( { cat deploy/space-header.md; echo; git show "$ref:README.md"; } | git hash-object -w --stdin )

index=$(mktemp)
trap 'rm -f "$index"' EXIT
GIT_INDEX_FILE="$index" git read-tree "$ref"
GIT_INDEX_FILE="$index" git update-index --cacheinfo "100644,$readme,README.md"
tree=$(GIT_INDEX_FILE="$index" git write-tree)

git commit-tree "$tree" -p "$parent" -m "Sync from GitHub $ref $(git rev-parse --short "$ref")"
