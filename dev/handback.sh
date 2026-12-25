#!/bin/bash
# Builds the zip that goes back to the owner of the game: the folder `ai` as it is on a commit, the same as one patch
# against the folder that came in the Windows package of preview 5b, the notes, and the evidence that the notes name.
#
#   bash dev/handback.sh [COMMIT]        (default: main)   ->   /home/user/out/defcon-ai-after-5b-<commit>.zip
#
# The game itself (its programs and data) is never in it.
set -euo pipefail
ROOT=/home/user/work
OUT=/home/user/out
BASE=6c4d1a8                                    # the folder ai exactly as it came in the zip
REV=$(git -C "$ROOT" rev-parse --short "${1:-main}")
NAME="defcon-ai-after-5b-$REV"
WORK="$OUT/.build"
rm -rf "$WORK/$NAME" && mkdir -p "$WORK/$NAME/patch" "$WORK/$NAME/evidence"
cd "$WORK/$NAME"

git -C "$ROOT" archive "$REV" ai | tar -x
git -C "$ROOT" archive "$REV" dev README.md albums/README.md 2>/dev/null | tar -x || true
git -C "$ROOT" diff --binary "$BASE" "$REV" -- ai > patch/ai-since-preview-5b.patch
git -C "$ROOT" log --first-parent --format='%h  %ad  %s' --date=format:'%Y-%m-%d %H:%M' "$BASE..$REV" > patch/history.txt
{
    echo "From the root of the source tree, where the folder is tools/ai:"
    echo "    git apply -p2 --directory=tools/ai patch/ai-since-preview-5b.patch"
    echo "The four .bat files need Windows line endings (ai/.gitattributes says so). git apply writes them as they are in"
    echo "the patch, with Unix ones, so afterwards:    git add --renormalize tools/ai && git checkout -- tools/ai/*.bat"
    echo "or take these four files from the folder ai of this zip, where they are right."
    echo "In the Windows package, where the folder is ai: replace the folder ai with the one in this zip."
    echo "The patch is the difference between the folder ai of DEFCON-Globe-preview-5b.zip and commit $REV."
} > patch/HOW.txt
[ -f "$OUT/HANDBACK.md" ] && cp "$OUT/HANDBACK.md" README-FIRST.md

# Evidence: small files only, each where the notes say it is. A line of the list is a path below runs/, a glob is allowed.
while read -r line; do
    case "$line" in ""|\#*) continue ;; esac
    for found in $ROOT/runs/$line; do
        [ -e "$found" ] || continue
        target="evidence/$(dirname "${found#$ROOT/runs/}")"
        mkdir -p "$target" && cp -r "$found" "$target/"
    done
done < "$ROOT/dev/handback_evidence.txt"

cd "$WORK" && rm -f "$OUT/$NAME.zip" && zip -r -q -X "$OUT/$NAME.zip" "$NAME"
echo "$OUT/$NAME.zip  $(du -h "$OUT/$NAME.zip" | cut -f1)  $(unzip -l "$OUT/$NAME.zip" | tail -n 1 | awk '{print $2}') files"
