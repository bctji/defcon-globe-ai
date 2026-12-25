#!/bin/bash
# Writes every 15 seconds what the machine is doing, and syncs the file, so that after a sudden restart
# the last lines say what ran and how much memory was left. Start once:  nohup setsid bash dev/watch_machine.sh &
LOG="${1:-/home/user/work/runs/main/watch/machine.log}"
while true; do
    {
        echo "== $(date -u +%H:%M:%S) up $(cut -d' ' -f1 /proc/uptime)s load $(cut -d' ' -f1-3 /proc/loadavg) avail $(awk '/MemAvailable/ {printf "%d", $2/1024}' /proc/meminfo)MB procs $(ls -d /proc/[0-9]* | wc -l)"
        ps -eo rss,ni,pcpu,args --sort=-rss | awk 'NR>1 && NR<=7 {printf "   %5dMB ni%s %s%% %s\n", $1/1024, $2, $3, substr($0, index($0,$4), 90)}'
    } >> "$LOG"
    sync -d "$LOG" 2>/dev/null
    # keep the last 4000 lines
    if [ "$(wc -l < "$LOG")" -gt 6000 ]; then tail -n 4000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"; fi
    sleep 15
done
