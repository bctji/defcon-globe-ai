#!/bin/bash
# One whole run of the offline suite at a time on this machine, for everybody, in the order of arrival.
# Six agents ran it at once on four processors: each run took twenty minutes instead of two, and tests that wait for
# something timed out for no reason of their own. This waits for its turn and then runs alone, ahead of everything else that runs at the lowest priority.
#
#   cd <your worktree>/ai && PYTHONPATH=$PWD/src bash /home/user/work/dev/suite.sh tests/unit tests/recorded -q
#
# Whatever you pass goes to pytest. It can wait a quarter of an hour for its turn, so start it in the background.
# Single test files do not need this: run them directly (with nice -n 19).
# Run the whole suite only before you name a commit for a merge. After every merge it is run once more on main anyway.
QUEUE=/home/user/work/runs/main/suite.queue
LOCK=/home/user/work/runs/main/suite.lock
mkdir -p "$QUEUE"
# A ticket: who came first goes first. (flock alone lets any waiter through, and one run waited twenty minutes while
# five later ones passed.) SUITE_FIRST=1 is for the run on main that everybody else waits for.
TICKET="$QUEUE/${SUITE_FIRST:+0}$(date +%s%N)-$$"
echo "$PWD" > "$TICKET"
trap 'rm -f "$TICKET"' EXIT
while true; do
    for other in $(ls "$QUEUE" | sort); do
        pid="${other##*-}"
        if [ "$QUEUE/$other" = "$TICKET" ]; then break 2; fi           # Nobody is before us
        if kill -0 "$pid" 2>/dev/null; then break; fi                   # Somebody is: wait
        rm -f "$QUEUE/$other"                                           # A ticket whose owner is gone
    done
    sleep 2
done
flock "$LOCK" nice -n 10 python -m pytest -p no:cacheprovider "$@"
