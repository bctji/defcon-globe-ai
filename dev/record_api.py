"""Records raw answers of the agent API while a match runs, as ground truth for documentation and tests.

    python dev/record_api.py OUTDIR [--api HOST:PORT] [--every SECONDS]

Writes OUTDIR/api.jsonl: one line per request, {"t": real seconds, "method", "params", "result" | "error"}.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from defcon_ai.client import GameClient, parse_address
from defcon_ai.errors import DefconError

SECTIONS = ["me", "teams", "units", "fleets", "allies", "enemies", "nukes", "cities", "votes", "threats"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("outdir")
    parser.add_argument("--api", default="127.0.0.1:5030")
    parser.add_argument("--every", type=float, default=3.0)
    args = parser.parse_args()
    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    host, port = parse_address(args.api)
    started = time.monotonic()
    seen_types: dict[str, float] = {}
    last_seq = 0
    idle_since: float | None = None
    with GameClient(host, port, name="recorder") as game, open(out / "api.jsonl", "a", encoding="utf-8") as log:

        def call(method: str, params: dict | None = None):
            entry = {"t": round(time.monotonic() - started, 2), "method": method, "params": params}
            try:
                entry["result"] = game.request(method, params)
            except DefconError as error:
                entry["error"] = {"code": getattr(error, "code", ""), "message": str(error)}
            log.write(json.dumps(entry, separators=(",", ":")) + "\n")
            log.flush()
            return entry.get("result")

        call("hello")
        call("help")
        call("options")
        while True:
            status = call("status") or {}
            phase = status.get("phase")
            if phase in ("playing", "finished"):
                state = call("state", {"sections": SECTIONS}) or {}
                now = time.monotonic()
                for unit in state.get("units") or []:
                    kind = unit.get("type")
                    if now - seen_types.get(kind, -1e9) > 45:
                        seen_types[kind] = now
                        call("unit", {"id": unit.get("id")})
                        call("targets", {"id": unit.get("id"), "limit": 5})
                for missile in (state.get("nukes") or [])[:3]:
                    call("impact", {"id": missile.get("id")})
                cities = [c for c in state.get("cities") or [] if c.get("team") == status.get("team")]
                if cities and now - seen_types.get("_coverage", -1e9) > 120:
                    seen_types["_coverage"] = now
                    call("coverage", {"lon": cities[0]["lon"], "lat": cities[0]["lat"]})
                    call("measure", {"from": {"lon": cities[0]["lon"], "lat": cities[0]["lat"]}, "to": {"lon": -74.0, "lat": 40.7}})
            events = call("events", {"since": last_seq, "limit": 500}) or {}
            for event in events.get("events") or []:
                last_seq = max(last_seq, int(event.get("seq") or 0))
            if phase == "finished" or phase == "idle":
                idle_since = idle_since or time.monotonic()
                if time.monotonic() - idle_since > 6:
                    return 0
            else:
                idle_since = None
            time.sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())
