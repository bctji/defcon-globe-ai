# What changed since preview 5b

This folder is `tools/ai` of the source tree, taken from `DEFCON-Globe-preview-5b.zip` and worked on with the real
engine of that build (both programs of the package, run through Wine on Linux). Everything below was tried on it.
The list is kept in the order in which it matters when the changes are taken over by hand. Each entry names its
files, so that it can be taken or left by itself.

Lines marked **engine** are in [ENGINE_NOTES.md](ENGINE_NOTES.md): things that only the C++ side can change.

## Defects of the 5b tools, found on the real engine

- **Missiles were assumed to fly at 0.30 degrees per second; the engine of 5b flies them at 0.20** (`geo.py`). The
  figure was that of the original game, and of preview 1. Every missile time that a model read was a third too
  short: the briefing ("missiles take 365 s" for what takes 550), BEST TARGETS, and "first in N s" of `strike`.
  `measure` of the engine is the witness: 437 s for 55.64 degrees, 1406 s for 179.
  `tests/live/test_geo_live.py` holds speeds, distances and bearings against the engine.
- **39 of the 69 seas could not take a fleet** (`places.py`). The game's own map of where ships can go is coarse:
  22 of the positions took no ship at all, 17 more not a fleet of six. `order ... move` refused, and then named
  three "seas near there" that were just as closed. The autopilot tries the six most appealing seas and found none
  from Russia or South Asia: its fleets stayed in port for the whole match. `SEAS` now holds 54 positions that take
  six ships (24 were moved), and `CLOSED_SEAS` the 15 that no ship can enter (North Sea, Baltic, Mediterranean,
  Black Sea, Gulf of Mexico, Hudson Bay, Sea of Japan and others): names for what is seen there, never somewhere to
  go. `tests/live/test_seas_live.py` asks the engine about every one of them, from three territories. **engine**
- **The autopilot sat out the second match of a session** (`cockpit.py`, one line in `mcp_server.py`). Board, toolbox,
  reflexes and autopilot were made once per connection. The autopilot keeps game times ("sail again at 1020 s"), and
  the clock of the next match starts at zero: in a second match all 53 units were still unplaced at 304 s. They are
  now made anew for every match: by `host` and `join`, and by the watch when a match begins that somebody else opened
  (the person at the game's own window) or when the clock runs backwards. `tests/unit/test_cockpit_matches.py`.

- **Where foreign missiles will come down was guessed, and guessed wrong one time in four** (`models.py`, `client.py`,
  `board.py`, `report.py`). The engine of 5b tracks them itself (`state.threats`, `impact`, an estimate with every
  missile), and the tools used none of it: they reckoned on their own with the missile speed of the old game. Over
  four matches with 649 missiles at us, two minutes before impact the old estimate named the right target for 64%
  and a wrong one for 22%, and was a minute and a half off in time; now the reports say what the game's own tracking
  says: 82% right and 1.5% wrong at two minutes, 99.5% at ten seconds, the time within two seconds, and "too early
  to tell" where it is too early. A second check by other means, on two other matches: "N at place" without "maybe"
  was right 881 of 882 times. An engine without the new fields is still served, by a reckoning that was mended too.
  `tests/live/test_threats_live.py`, `tests/recorded/`.
- **The events of the last match were told in the next one** (`board.py`): a new board began at the first event that
  the game client still had. Reports also cut the wrong end of long lists (13 of 91.5 million own dead were named),
  took every reload of a launching silo for a change of state (`board.switching` now tells the two apart: 11,528 of
  11,618 real switches recognised, none of 7,051 reloads mistaken), and named lost units without place or attacker.
- **A launch counted as an attack for 400 s; missiles fly up to 1,414 s** (`autopilot.py`, `Reflexes.under_attack`).

- **Whoever broke a truce with us was never answered** (`autopilot.py`, `player/brief.py`). Under `release=when_attacked` the rules looked only for launches of
  an enemy who is not in a ceasefire with us. One who had a ceasefire could empty his silos at our cities, and ours stayed shut. A hit on our land counts as an
  attack now, whoever it was, our side of that ceasefire is ended (unless the orders spare him by name), and the brief of a commander says who has killed how many although there is
  a ceasefire. `tests/unit/test_doctrine.py`, `tests/unit/test_small_commander.py`.
- **A commander could never take back an order for his bombers** (`player/commander.py`, `player/brief.py`). It was offered at DEFCON 3 only, where it is wise to hunt ships, and about 40 bombers
  with a nuclear missile each hunted ships for the rest of the match. Every question from DEFCON 2 on carries the order now, as long as it is another one than to strike.
- **A wreck that fell on a city started the dead hand** (`board.py`, `doctrine.py`, `autopilot.py`, `player/brief.py`). The game sends `city_hit` for other things too that come down on a city. On a
  tape one fell on Lisbon at DEFCON 3 and killed 6% of its people, and the dead hand struck at DEFCON 2. Of 650 recorded hits three killed 6 to 11%, all others a quarter
  or more: `board.nuclear_hit` tells them apart. `tests/recorded/test_events.py`.

## New

- **A language model is somebody at the table: it knows what it is, talks with everybody while it plays, and commands the built-in rules** (`player/persona.py`, `player/voice.py`,
  `player/brain.py`, `player/commander.py`, `player/main.py`, `player/claude.py`, `player/services.py`). The prompt called the model a player and left the rest to its imagination. Now it says
  plainly that it is a large language model with a seat in this game, what it sees and with what it acts, who the others are as far as anybody knows, and that the game's own computer players follow a script
  and it does not. It may bluff about the war and never claims to be a person. **The voice**: a second line to the model listens to the chat and answers within seconds, in private to whoever speaks in
  private; before, a line in the chat waited for the model's next turn, a minute or more. It knows the war, the plan, the talk so far and its own notes on who promised what, makes and breaks
  agreements at once, speaks up at the turns of the war, in the lobby and at the end, and wakes the playing side when something was said that matters. Two programs do not thank each other for ever, and
  the talk gets two fifths of the budget at most. **The staff**: with all tools the model gave every order by hand and nothing but reflexes worked while it thought. Now the rules play every second by the
  standing orders that it gives with the tool `command`, and leave alone what it orders by hand; nuclear weapons wait for its word, unless it falls silent under fire or never comes back.
  Options: `--system-prompt`, `--knows`, `--no-staff`, `--no-voice`, `--talk-model`, `--talk-effort`, `--key-stdin`, `--order` for the full player too, short names for services with `--base-url`, and
  `--profile commander` for Claude. `tests/unit/test_voice.py`, `tests/unit/test_talking_player.py`, `tests/unit/test_player_persona.py`, `tests/unit/test_harden_claude.py`. Not tried: a real key,
  and the real game.
- **`defcon-table`** (`player/table.py`, `defcon-table.bat`, one line in `pyproject.toml`): several language models and people in one match, each model with a key, a character and a memory of its
  own: `defcon-table claude gpt-5@openai qwen3.5:9b@ollama`, or a file that says more. `docs/AT_ONE_TABLE.md`, `tests/unit/test_table.py`.

- **Standing orders: somebody who thinks commands, and the rules fight** (`doctrine.py`, `autopilot.py`, `cockpit.py`,
  `logbook.py`, `arsenal.py`, `arena.py`, `cli.py`). Until now a model either gave every single order (381 and 417
  tool calls and about 105,000 tokens for a match, in two test matches that models played) or the built-in rules
  played the whole seat with one knob. Now there is a layer between: a **doctrine** of twelve standing orders with a
  closed vocabulary (when nuclear weapons are released, whom to hit first and whom to spare, cities or silos, MIRVs
  and doomsday missiles, how the silos are used, where submarines and fleets go, what fighters and bombers do, what to
  do at the end). A commander sets and changes them, only what he names; the autopilot carries them out at its own
  speed and leaves alone, for ten game minutes, whatever the commander ordered by hand. The commander can be a
  language model through the MCP server, a small local model that is asked only at the moments that matter
  (`doctrine.moment`, `Cockpit.moment`), or a person: `defcon orders release=hold first=t2` in a second window while
  `defcon autopilot` plays (`defcon orders --words` lists the vocabulary). `Cockpit.keep_logbook()` writes down which
  orders were given when and what the rules did under them (`logbook.py`), which is what a match is told from
  afterwards. Tried on the real engine with a person as commander: under `release=hold` no missile of ours was in the
  air 2 min 41 s into DEFCON 1; 24 game seconds after `release=at_once silos=half` came from a second shell, 32 MIRVs
  were ordered from 11 submarines; the match was won 191 : 97 : -8. `tests/unit/test_doctrine.py`,
  `tests/recorded/test_orders_in_force.py` (every word of the vocabulary held against the orders that come out, on
  recorded matches), `tests/unit/test_logbook.py`.
- **The dead hand** (`doctrine.py`, `autopilot.py`, `cockpit.py`, `cli.py`): the thirteenth standing order, and an old
  plan from this game's modding days: the mod "Defcon Deterrence" was to get a "perimeter / dead hand" system, a strike
  back while the player is away from the computer. `dead_hand=armed`: if nuclear weapons have hit our land and nothing is
  heard from the commander for five minutes of the game, every magazine is emptied at the teams whose weapons hit us,
  those who killed most of our people first, whatever the other orders say. Teams that did us nothing are left out of
  it (no MIRV is fired whose warheads would reach them), a ceasefire of ours with a guilty team is ended first, one
  line of chat tells everybody, and the orders in force say afterwards what was done. The commander is "heard"
  whenever a model calls a tool or answers a question, or a person types `defcon orders`; a seat that a model plays
  by hand is handed to the rules when the clock runs out. Tried on the real engine: Europe against two computer
  players with `release=hold dead_hand=armed` and nobody at the controls. Africa's first missile came down on
  Istanbul at 52:22; five minutes and six seconds later, at 57:28, the log
  says "DEAD HAND: nothing heard from the commander for 57 minutes, and 6 of our cities are hit. Everything goes at
  t1 Player 1, then t2 Player 2.", and within three minutes 80 MIRVs, 60 doomsday missiles and 200 others were ordered.
  `tests/recorded/test_orders_in_force.py`, `tests/recorded/test_doctrine_matches.py`, `tests/unit/test_logbook.py`.
- **`defcon-arena`** (`arena.py`): many real matches at once, same seats and seeds, and what they say about a player:
  the judge of every change to the autopilot and of every doctrine (`--pilot "a=autopilot:release=when_attacked"`).

- **The package for Windows runs on Linux and macOS through Wine, by itself** (`launcher.py`). The commands find
  `defcon-headless.exe` and `Defcon.exe` in the unpacked package, from its folder or any folder inside it, and start
  them with Wine where it is installed, with the `--data` path translated. `DEFCON_WINE` names another Wine or
  switches it off. Both clients were tried: whole matches, and pictures from the one that draws (on a virtual
  display with software OpenGL). The launcher also steps around a defect of the Wine in Debian and Ubuntu, which
  dies with "free(): invalid pointer" where nobody is logged in and `TMPDIR` is set, as in containers and services.
  `tests/unit/test_launcher_wine.py`.
- **`defcon doctor`** (`doctor.py`, a few lines in `cli.py`): looks at the computer and says what works: Python and
  the SDKs, both game clients (it starts each once), the addresses for friends, model servers on this computer
  (hearth on port 8811, Ollama, LM Studio, llama.cpp, vLLM) and which keys the environment has, never their values. It ends with the
  commands that will work as things are. `defcon doctor --mcp` prints the entry for Claude Desktop and other MCP
  clients with full paths. `tests/unit/test_doctor.py`.
- **`docs/AGENT_API_OBSERVED.md`**: the agent API as the engine of 5b was seen to speak it, every statement marked
  with how it is known (held by a live test, seen several times, seen once, only read), to lay beside the normative
  document of the source tree. It begins with 17 things in which the engine differs from what the package assumed,
  and with what looks like a defect or a trap in the engine itself. `tests/live/test_contract_*.py` hold it: when the
  engine changes, they fail.
- **`python -m defcon_ai ...` is `defcon ...`** (`__main__.py`), for Windows, where the folder with the commands is
  often not on the PATH after `pip install`.
- **README**: how to install from the package for Windows (`py -m pip install -e "ai[all]"`), next to the source
  tree; Wine; the doctor.

## Tests

`tests/` had come without its files, so these are new, and they are placed where they cannot collide with the ones
in the source tree: nothing lies in `tests/` itself. `tests/README.md` says how they work.

- `tests/unit/` and `tests/recorded/`: 1,754 tests that need no game and run in under a minute:
  `python -m pytest tests/unit tests/recorded`. The recorded ones play back tapes of real matches of the 5b engine
  (`tests/defcon_testkit/`: the tapes, stand-ins that answer from them, and the recorder that makes new ones with
  `python -m defcon_testkit.record <name>`), and compare whole sessions of tool calls and shell commands with golden
  texts (`DEFCON_TEST_UPDATE=1` lets them follow a change that is meant). Known defects are marked as strict
  expected failures, so a fix has to flip its mark.
- `tests/live/`: against a real game client, which the tests start themselves (`defcon-headless`, found the way
  `defcon client start` finds it) and skip where there is none.
- `pyproject.toml`: `pythonpath = ["tests"]` and the marker `live`.
