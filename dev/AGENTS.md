# Guide for every agent working on this project

Read this whole file before you touch anything. It is kept current by the orchestrator.

## What this is

The user has a fork of the strategy game DEFCON ("DEFCON on a globe"). Its engine has an **agent API**
(JSON lines over TCP) through which programs take an ordinary seat in a match. `defcon-ai` is the Python package
on top of it: `defcon` (command line), `defcon-mcp` (MCP server), `defcon-player` (a language model plays on its
own). We only have the *built Windows package* of preview 5b, not the engine's C++ source. So **all work is on
the Python package** (code, tests, docs), which the user will merge by hand into his source tree, where it lives
at `tools/ai/`. The user's own tree also has `tools/ai/tests/` (with `mock_game.py`, `fake_model.py`,
`_territories.py`, `_cities.py`, a `conftest.py`) and `docs/AGENT_API.md`; **we cannot see those files.**

The user's brief: maximum ambition, intelligence and quality; pick up where the last session left off and push
further; polish. Work autonomously, verify what you claim, and report honestly.

## Where things are

| path | what |
|---|---|
| `/home/user/work` | git repo (branch `main`). `ai/` is the package. You work in **your own worktree** if your brief names one. |
| `/home/user/work/dev` | our own helpers: `env.sh`, `bin/defcon-headless` (Wine wrapper), `record_api.py`, `mcpcall.py`, this guide |
| `/home/user/DEFCON-Globe-preview-5b` | the game as the user ships it (`Defcon.exe`, `defcon-headless.exe`, `data/`). **Never edit.** |
| `/home/user/work/runs/first_match/api.jsonl` | raw API answers recorded during one whole real match (548 requests) |
| `/home/user/base-2012/defcon` | the *original 2012* game source (only in the first container, not in any repository). Read-only reference for game mechanics. See the rules below. |
| `/home/user/HYDRATION.md` | the orchestrator's state file. Worth reading for background. Do not edit. |

## The real engine runs in this container

```
. /home/user/work/dev/env.sh                       # Wine vars, venv on PATH, DEFCON_HEADLESS, DEFCON_DATA
export DEFCON_AI_HOME=/home/user/work/runs/<your-name>/home      # YOUR OWN, so that your clients are yours alone
defcon client start --no-eyes --port <one of YOUR ports>          # API on 127.0.0.1:<port>
export DEFCON_API=127.0.0.1:<port>                                # all `defcon` commands talk to it from now on
defcon host --ai 2 --territory europe --ready                     # a match against two computer players starts
defcon speed 20                                                   # 0 (only if the match allows a pause), 1, 5, 10, 20
defcon report        defcon status        defcon --json api state   defcon --json api help
defcon autopilot                                                   # the built-in rules play (blocks until the match ends)
defcon client stop --all                                           # ALWAYS when you are done
```

- A whole match at 20x takes about 5.5 real minutes (DEFCON 1 comes at 30:00 game time = 90 real seconds).
- The engine needs about 10% of one CPU at 20x. The machine has 4 CPUs and is shared with other agents: do not
  run more than about 6 engines at once unless your brief says so, and never busy-wait.
- **Never run anything without saying which game client you mean.** Without `--api`/`DEFCON_API` (and for the MCP
  server and the player without `--api`), the tools talk to whoever answers at the usual port 5030, and a
  `leave_match` or `client stop` then ends ANOTHER agent's match (it has happened). Port 5030 and match port 5010
  belong to nobody: do not start a client there. If you must test the behaviour without a port, do it in a
  network namespace of your own (`unshare -n`, then `ip link set lo up`).
- **Memory: the machine has 16 GB and no swap, and everything that is started from a shell shares one limit.** A language
  model's server that needs 7.5 GB runs here for other agents. The kernel kills the largest process when the limit is
  reached (it has killed that server in the middle of its match because of one script that read a whole folder of logs
  into memory). No job of yours may take more than 1 GB: read files one at a time, line by line, keep counts and not
  parsed lines, and never walk all of `/home/user/work/runs` (it holds gigabytes of recorded API traffic).
- **Nothing about the user goes into code, tests, documents or commit messages**: not his name, not his accounts, not
  his computer. The repository is public. Sample names in tests are `Tester`, `Guest`, or the ones the game gives.
- Use only the ports your brief gives you. Never stop or kill a process you did not start
  (`defcon client stop --all` only touches clients registered in your own `DEFCON_AI_HOME`). Never `pkill wine`,
  never `wineserver -k`.
- In a worktree, run your copy of the code with `PYTHONPATH=<worktree>/ai/src` (it wins over the installed one):
  `PYTHONPATH=$PWD/ai/src python -m defcon_ai.cli status`, `python -m defcon_ai.mcp_server`, `python -m defcon_ai.player.main`.
- Ubuntu's Wine dies with "free(): invalid pointer" when `/run/user/0` does not exist while `TMPDIR` is set
  (env.sh creates the folder; in a shell without env.sh, `mkdir -p /run/user/0` or `unset TMPDIR`).
- The match takes no orders while it is paused (speed 0). A match may only be paused if it was hosted with the
  option `SlowestSpeed: 0` (the MCP server does that when it hosts against computer players).
- **The game itself can draw here too** (Wine + Xvfb `:95` + Mesa llvmpipe, software OpenGL 4.5):
  `defcon client start --eyes --port <port>` starts `Defcon.exe --no-window` through `dev/bin/defcon-game`
  (`DEFCON_GAME` points to it), `status.can_see` is true, and `defcon look --out file.png` takes a picture in
  under a second (flat map 1456x728 or `--view globe` 1280x800, `--zoom`, `--size WxH` up to 2048, `--layer`,
  `--no-marks`, `--interface`). Without `--eyes` you get `defcon-headless.exe`, which answers `no_graphics`.
  Samples: `/home/user/work/runs/eyes/first_map.png`, `first_globe.png`. You can look at PNG files with the
  Read tool. Wine picks its display driver when its server starts, so `DISPLAY=:95` must be set for every Wine
  process (env.sh does it); a client started without it leaves the whole prefix unable to open windows.
- There is no API key for any language model here and no network access to model providers.

## The agent API as the 5b engine speaks it (observed, protocol 1, version "1.6")

One JSON object per line. Request `{"id", "method", "params"?}`, answer `{"id", "result"}` or
`{"id", "error": {"code", "message"}}`, pushed events `{"event", "seq", "time", "data"}`.

Methods (from `help`): hello, help, status, host, join, leave, quit, find_games, set_name, options, set_option,
add_ai, remove_ai, set_territory, set_alliance, ready, state (sections: me, teams, units, fleets, enemies, allies,
nukes, cities, votes, **threats**), unit, targets, can_place, suggest_placement, can_move_fleet, measure, coverage,
**impact**, screenshot, events, subscribe, wait, place, place_fleet, set_state, attack, move, land, move_fleet,
clear_orders, set_speed, chat, ceasefire, share_radar, propose, vote, batch.

**New in 5b and not used by the Python side yet** (this is where the last session stopped):

- `impact {id}` → one missile, with `path: [{lon, lat, altitude, in}]` and `apogee`.
- `state.threats` → `{inbound, unresolved, first_impact_in, places: [{id, type, name, team, lon, lat, missiles,
  impact_in, impact_error, certain}]}`.
- every entry of `state.nukes` has, besides `id, team, mine, lon, lat, altitude, target, impact_in, visible`:
  `impact_error, estimate, fraction, mirv, split_in, threatens, state, seen_ago, heading, speed`.
  Our own missiles: `target: {lon, lat, id, type, name}`, `estimate: null`. Foreign ones: `target: null` and
  `estimate: {quality: "bearing" | "wide" | "firm", lon, lat, semi_major, semi_minor, axis,
  places: [{id, type, name, team, lon, lat, inside}], places_inside}`; `threatens` is the id of what it will hit
  once that is known; `altitude` is null while `visible` is false (`seen_ago` seconds).
- `board.py` still estimates foreign missiles by itself (`Track`, `_find_flight`), `models.Missile` knows none of
  the new fields, `client.py` has no `impact()`.
- `defcon-headless.exe` has `--record` (keeps matches in the war archive, folder "replays") and `--verify FILE`
  (plays a recorded match again and compares hashes). The Python launcher never passes them.

Events seen in a real match: phase, chat, speed, placed, defcon, sighted, arrived, idle, destroyed, lost, launch,
city_hit. `models.EVENT_NAMES` also lists alliance, vote, victory_timer, finished, out_of_sync.

Ids: cities are 100000 + n (`c12`), units `u57`, fleets `f2`, enemy units `e210`, missiles `m301`, teams `t0`.
A `state` answer is ~95 KB with 130 missiles in flight.

## The package (`ai/src/defcon_ai`, 7.4k lines, standard library only at its core)

`client.py` + `models.py` typed API · `board.py` what our side knows · `report.py` the situation in words ·
`places.py`, `geo.py`, `worldmap.py`, `_land.py`, `resolver.py` names and geometry · `toolbox.py` + `tooling.py`
the model-facing tools (docstrings and `Doc` notes are what models read) · `autopilot.py` reflexes and the
rule-based player · `cockpit.py` the seat (client + board + tools + watch thread) · `pace.py` who waits for whom ·
`eyes.py` pictures and the map of letters · `cli.py`, `launcher.py`, `session.py` · `mcp_server.py` ·
`player/` the autonomous player (brain loop, claude, chat_completions, budget, keys, persona, journal, model) ·
`texts/rules.md`, `texts/strategy.md` what models read · `scripts/make_geography.py`.

## Rules

1. **Stay inside your brief.** Edit only the files it gives you. If you find something outside it, report it;
   do not fix it. Other agents work in parallel on other files.
2. **Style: write it the way the package is written.** Long lines are fine (up to ~170), type hints everywhere,
   `from __future__ import annotations`, plain declarative English in docstrings and messages ("Returns what it
   did, one sentence each."), comments only where the code cannot say it, no new dependencies in the core.
   Errors are `DefconError` subclasses with `.message` and `.code`; tools raise `ToolFailure` with a text that
   tells a language model what to do differently.
3. **Compatibility.** Anything that uses new engine fields must still work against an engine that does not send
   them (fields absent or null), because the user may run older builds.
4. **Tests go where they cannot collide with the user's own.** Never create files directly in `ai/tests/`.
   Use `ai/tests/unit/` (pure, no game), `ai/tests/recorded/` (real recorded API traffic, no game),
   `ai/tests/live/` (need a real game client; marked `live` and skipped when none can be started), and the
   helper package `ai/tests/defcon_testkit/`. Each folder has its own `conftest.py` if it needs one.
5. **Verify on the real engine** whatever can be verified there, and say exactly what you ran and saw.
   Never claim something works that you did not see work. If you could not verify, say so.
6. **The 2012 source** in `/home/user/base-2012/defcon` may only be *read*, to understand mechanics
   (ranges, speeds, scoring, how the computer player thinks). Never copy code or text from it, never use the
   licence keys or `sounds.dat` in it, never put anything from it into our tree. The fork's engine may differ
   from it: the live engine is the truth.
7. **Commits.** If you work in a worktree, commit there on your branch as often as makes sense. End every commit
   message with these two lines, exactly:
   `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`
   `Claude-Session: https://claude.ai/code/session_01QsTG4QyK7h77KJrPv2epmj`
   Never push anywhere. Do not touch `main` or other worktrees.
8. **No network** beyond PyPI installs you truly need (ask first in your report instead, if in doubt).
9. **Clean up**: stop your game clients and background processes before you report. Leave `runs/<your-name>/`
   in place if it holds evidence you cite.

## Your final report

It goes to the orchestrator, not to the user. Make it complete and exact, because nothing else of your context
survives: what you did, the files you changed or created (paths), how you verified each claim (commands and
what you saw), what is not done, what you are unsure about, and what you would do next. Give numbers where you
have them. If you found defects outside your brief, list each with file, line and a concrete failing scenario.

## The machine is small: rules since its restart

The machine (4 processors, 16 GB, no swap) was restarted once in the middle of the work, with a load above 20. Since then:

- Everything runs at `nice -n 19`. Only a language model's server that plays a match does not.
- The whole offline suite (`tests/unit tests/recorded`) runs ONE AT A TIME for everybody, through
  `bash /home/user/work/dev/suite.sh tests/unit tests/recorded -q` from your `ai` folder with your `PYTHONPATH`. It waits for its
  turn (start it in the background) and then takes two to three minutes. Single test files are run directly.
  Run the whole suite only before you name a commit for a merge; otherwise the files you touched. After every merge it is
  run once more on main (in `/home/user/wt/verify`), and the owner hears what failed. Turns go in the order of arrival.
- One heavy job at a time per agent: a suite run, or a batch of matches, or a Windows Python, not two of them.
- Nothing over 1 GB. Never read all of `runs/` into memory.
- `/home/user/work/runs/main/watch/machine.log` says every 15 seconds what the machine is doing.

## The scratchpad is shared

All agents of this session see the same scratchpad folder. A file `open.sh` or `numbers.py` of yours there is somebody else's, too: one agent's
script was run by another's shell in the middle of a match, and a module of that name broke a third one's import. Keep what you write there in a
folder of your own (your branch's name), never in its top level, and never put a folder of yours on a path where Python or a shell looks for names.
