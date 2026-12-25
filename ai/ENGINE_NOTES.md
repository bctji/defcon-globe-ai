# Notes for the engine

Things that came up while the Python tools were worked on against the engine of preview 5b (protocol 1, version
"1.6"; both programs of the package, run through Wine on Linux), and that only the C++ side can change. None of them
stops the tools from working. Each says what was seen; where a test holds it, the test is named, and it fails when
the engine changes. `docs/AGENT_API_OBSERVED.md` has the whole API as it was seen, with a mark on every statement.

## What the agent API gives away

- **The exact position and height of foreign missiles.** `state.nukes` has `lon`, `lat` and `altitude` to the metre
  for every missile on radar. From two sightings a program can work out where and when it comes down: with the
  flight formula of the game, 91% of 649 missiles had the right target two minutes before impact and 99.7% ten
  seconds before, against 82% and 99.5% for the game's own threat board, which is uncertain on purpose. The tools
  now say what the threat board says, so that a program in a seat knows what a person in that seat knows. Any other
  program can do better than the board. If that is not wanted, the engine has to blur or withhold these fields for
  missiles that are not ours.
- **A missile that radar has lost goes on in `state.nukes` for up to 50 s, almost at its true place.** Compared with
  what a spectator saw at the same moment it was off by 0.05 degrees in the median and by 1.1 at the most (255
  samples of one match). Its `heading` stays that of the last sighting, up to 9 degrees from the way that it takes.
- **Whoever joins a running match sees everything.** He becomes a spectator, and `state` shows him all units of all
  sides from DEFCON 5 on and the real target of every missile. MaxSpectators is 3 by default, so a program in a seat
  could open a second client and look at everybody's cards. The others read "A new spectator is connecting" in the
  chat. `join` does not say that it gave no seat, `status.spectator` does.
- **Where the game's own players build.** They put their silos in nearly the same places every time. A table of
  those places, learned from 51 matches, lets a program aim at silos that it has never seen (the arena agent's
  `habits.py`; the autopilot uses it only against computer players, and the arena reports its gain apart).

## Things that look unintended

- **MIRV and doomsday launches are accepted from DEFCON 5 on**, without launch codes where the match asks for them.
  `set_state` to `mirv` (submarines) and `doomsday` (silos) followed by `attack` works before DEFCON 1. The tools
  refuse it by a rule of their own (`Toolbox._refuse_early_nukes`), other programs and the game's own window need
  not (`tests/live/test_contract_orders.py`).
- **A ceasefire that we offer destroys our own missiles that are already in flight towards that team.** Nothing in
  the answer says so, and we get no event for them; the others get `destroyed` with `by: null`
  (`tests/live/test_contract_war.py`).
- **A MIRV does not ask whom it may hit.** It splits at exactly half of its way; one warhead goes on to the target and
  nine start anew to cities near it, of everybody except the team that fires and its allies. A team that the firing
  side has a ceasefire with is hit, and so is a third team that happens to have cities there. Cities in which nobody
  is left still get a warhead. The rule is exact enough to predict: 108 of 108 warheads of 12 splits, and 117 of 117
  on recordings that are older than the rule (`arsenal.spread`, `tests/unit/mirv_splits.json`). A MIRV may be aimed at
  a bare position and splits there like any other.
- **A missile hurts every building within 2 degrees of where it comes down as much as a direct hit**: 1.92 degrees
  beside a silo took 10 of its 45 life, 2.01 did nothing (34 arrivals).
- **`nukes` never counts the second magazines.** A silo has 10 doomsday missiles besides its 20, a submarine 10 MIRVs
  besides its 10; `unit.nukes` and `me.nukes` count neither, so a side that still has 60 doomsday missiles reads as
  out of nuclear weapons. Only `unit` tells, one unit at a time (`states[].left`). `teams[].nukes` counts silos that
  are not placed yet with 10 missiles and submarines with 5: 164 for a fresh team, 284 when all is placed.
- **Changing the state of a unit forgets all orders that wait for it.** The answer has no warning and there is no
  event `idle`. Missiles that those orders had claimed are free again (`tests/live/test_contract_orders.py`).
- **`allowed` is true for the present state of a unit, whatever the DEFCON level.** An airbase in state `fighters`
  says so at DEFCON 5, and its `attack` is refused with `defcon_required`.
- **`switching_in` of a silo or submarine in state `launch` is the time to reload.** For other units it is 0 then.
  (`board.switching` tells a change of state from a reload.)
- **An airbase says that its fighters reach 65 degrees; they have fuel for 45.** `unit` gives the state `fighters`
  of an airbase a range of 65, that of a carrier 45, for the same aircraft: one sent 60 degrees away fell after 44.9.
  `attack` accepts targets up to 65 degrees without a word, `move` answers with a warning
  (`tests/live/test_contract_late.py`).
- **A bomber cannot fire in the first 240 s after take-off**, so the engine's own `flight_time` is too short for
  near targets: 8 degrees take 260 s (told 65), 20 degrees 304 (told 158), 30 degrees 382 (told 296).
- **The `eta` of a fleet is an upper limit**, planned over a coarse net: 662 s sailed for a told 1,465, 856 for 1,259,
  1,218 for 2,058, 906 for 1,828, 272 for 321.
- **`idle` for a battleship does not mean that it has nothing to do.** The event comes when an order leaves the
  queue; the ship keeps firing at that target every 20 s until it sinks or is out of reach, and picks targets itself.
- **`add_ai` answers `none_left` from the third computer player on**, unless `host` was given `max_teams` or the
  option MaxTeams was set. It is 3 by default (`tests/live/test_contract_lobby.py`).
- **`suggest_placement` gives at most 20 places at a time**, and a team with three territories has 21 radars.
- **`set_option` loses a change that goes back.** VictoryTimer from 45 to 30 and at once to 45 leaves 30: the second
  value is compared with the one that the client still sees. 0.3 s in between are too short, 0.6 s are enough. The
  same with GameMode and LaunchCodes (`tests/live/test_contract_lobby.py`).
- **A Tournament match cannot be opened with `host`.** `{"options": {"GameMode": 5}}` is refused: "AdvertiseOnLAN is
  fixed in game mode Tournament". `host` sets that option itself. `set_option` in the lobby works.
- **Launch codes cannot be entered through the API.** A chat text that begins with "/" is refused, and no event
  tells the challenge. Such a seat can launch only `doomsday` and `mirv`, which ask for no codes.
- **`wait` can answer `event` without that event in its list**: it returns the latest 200 at most.
- **Computer players never answer a vote** (11 of 11 proposals, 5 of them at DEFCON 1). After 60 s that counts as no.
- **Two keys are twice in `data/language/english.txt`**: `state_submirv` and `state_splitmirv`. `debug.txt` says so
  at every start ("found duplicate key").
- **The map of where ships can go is much coarser than the coastline that is drawn.** No fleet can enter the North
  Sea, the Baltic, the Bay of Biscay, the Mediterranean, the Black Sea, the Gulf of Mexico, Hudson Bay, Baffin Bay,
  the Sea of Japan, the Yellow Sea, the Mozambique Channel, the Red Sea, the Persian Gulf or the Gulf of Aden
  (`can_move_fleet` with a fleet of six, from three territories: `tests/live/test_seas_live.py` lists them as
  `places.CLOSED_SEAS`). On the globe these look like water.

## The war archive and the film renderer

- **Where recordings land.** `defcon-headless.exe --record` writes into `replays/` inside the data folder, which for
  this package is the folder of the game itself. `Defcon.exe` records every match without being asked, also with
  `--no-window`: into `%APPDATA%\Defcon Globe\replays`, or into `<data>/replays` if the data folder has a
  `preferences.txt`, which is the player's own archive, and that keeps the last fifty: matches that programs play push
  his own out of it. `DEFCON_REPLAYS=<folder>` sends both elsewhere. The tools set it for every windowless client
  that they start (`<home>/replays`, or `defcon client start --record DIR`). `Defcon.exe` does not know `--record`
  and `--verify` ("Unknown option --record", exit code 2); `defcon-headless` verifies its recordings.
- **The file is written every 30 s**, and complete once the match is left: a client that is ended by a signal loses
  the rest.
- **If the folder in `DEFCON_REPLAYS` cannot be written, the match goes on without a recording**, and only
  `--verbose` says so. The engine makes the last folder of the path itself, but not those above it.
- **`--verify` says SAME, with exit code 0, for a damaged recording.** It compares as far as it can read: with one
  wrong byte, or cut off, 429 recorded ticks became "SAME: 26 ticks, 1 hashes". The header still says 429 (`Ticks`),
  so whoever checks a file has to compare the two (`tests/live/test_contract_archive.py`).
- **A recording holds more than a film.** Behind 4,096 bytes of head come packed blocks with one record for every
  tick: every change of speed (so the exact game clock), every chat message, every order and placement of the seats
  that people or programs hold, the territories they chose. Not in it: what the computer players do, which the game
  works out again. `tape.py` reads it without the game. The head writes `Winner 999` when nobody won.
- **`DEFCON_FILM=<script>` draws a recorded match afterwards**, from any camera, up to 7680 x 4320, and writes a
  diary of every launch and hit beside the frames. It is ignored with `--no-window`; its exit code is always 0;
  errors are one line on standard output; a misspelt option in a `shot` line is ignored and a misspelt kind becomes
  "director". The album tool (`defcon-album`) is built on it. Its labels add up all missiles that come down on a city
  while the label is on the screen ("NEW YORK HIT, 11.4M DEAD" was two hits).

## Small things

- Both programs print "Cannot open main.dat / File not found. / No files to extract" (and the same for `sounds.dat`)
  when they start without those files, which is the normal case for this package.
- `hello` answers `"headless": true` for `Defcon.exe --no-window` as well. `status.can_see` tells the two apart.
- In pictures of the globe from `screenshot` the stars sit only in the lower left corner. The film camera draws them
  right.
- Guests see ServerName as "New Game Server" with a line break at its end, ServerPassword empty where there is one,
  and `editable: true` although they may change nothing.
- At the start of a match `speed` can be 20 although 1 or 5 was asked for. Both times the client was behind the
  server: `latency_real` was 6.3 and 81.8. `find_games` is up to 3 s old. Options given to `host` take effect 0.6 s
  to 2.6 s after the answer. In the lobby `team` is null for up to 0.5 s. `wait` just after the end of a match is
  refused with `not_connected`.
- `screenshot` refuses a wrong `lon` or `lat` with `bad_params` instead of `invalid_position`, and holds up all
  other connections while the game draws (0.3 to 1 s here).
- `host` accepts an empty name. A token beyond ASCII on the command line never matches (seen under Wine).
- When a match ends, every unit that was hidden gives an event `sighted`. A message says "A airbase can not land."
- Typed in the folder of the game, the word `defcon` starts the game: the Command Prompt of Windows looks in the
  current folder first and finds `Defcon.exe`. The tools spell their own commands accordingly (`ai\defcon`).
