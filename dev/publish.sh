#!/bin/bash
# Puts the present tree of a local branch on top of the public repository's default branch as one commit, without the local history
# (commit messages of the working sessions are not written for the public). Usage: bash dev/publish.sh [BRANCH] [MESSAGE]
set -euo pipefail
WORK=/home/user/work
CLONE=/home/user/defcon-globe-ai
BRANCH=${1:-main}
MESSAGE=${2:-"The work as of $(git -C "$WORK" log -1 --format=%h "$BRANCH"): $(git -C "$WORK" log -1 --format=%s "$BRANCH")"}
git -C "$CLONE" fetch -q origin main
git -C "$CLONE" fetch -q "$WORK" "$BRANCH"
TREE=$(git -C "$CLONE" rev-parse 'FETCH_HEAD^{tree}')
if [ "$TREE" = "$(git -C "$CLONE" rev-parse 'origin/main^{tree}')" ]; then echo "nothing new"; exit 0; fi
COMMIT=$(git -C "$CLONE" -c user.name=Claude -c user.email=noreply@anthropic.com commit-tree "$TREE" -p origin/main -m "$MESSAGE" \
    -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01QsTG4QyK7h77KJrPv2epmj")
git -C "$CLONE" push -q origin "$COMMIT:refs/heads/main"
git -C "$CLONE" fetch -q origin main
echo "published $(git -C "$CLONE" log -1 --format='%h %s' origin/main)"
