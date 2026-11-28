#!/usr/bin/env bash
# Push without storing the token in git config, shell history or this script.
# Usage: GITHUB_TOKEN=... .opencode/scripts/git-push-with-token.sh [branch]
# Optional: GITHUB_REMOTE (default: origin).
set -euo pipefail

: "${GITHUB_TOKEN:?Defina GITHUB_TOKEN no ambiente antes de publicar}"
REMOTE="${GITHUB_REMOTE:-origin}"
BRANCH="${1:-$(git rev-parse --abbrev-ref HEAD)}"

git -c credential.helper= \
  -c 'credential.helper=!f() { printf "username=%s\npassword=%s\n" "x-access-token" "$GITHUB_TOKEN"; }; f' \
  push "$REMOTE" "$BRANCH"
