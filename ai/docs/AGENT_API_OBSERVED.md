# The agent API as build 5b speaks it (observed)

This is **not** the normative document. That one is `docs/AGENT_API.md` in the source tree of the game. This one was written by asking the
engine of `DEFCON-Globe-preview-5b` (protocol 1, version "1.6"): `defcon-headless.exe`, and `Defcon.exe --no-window` for pictures, both run
through Wine on Linux in December 2026. Where the two documents disagree, one of them has to change.

Every statement carries a mark that says how it is known:

| mark | meaning |
|---|---|
| **T:name** | seen, and held by a live test in `ai/tests/live/test_contract_name.py` (`T:geo` is `test_geo_live.py`, `T:seas` is `test_seas_live.py`). When the engine changes, that test fails |
| **T:arsenal** | held by `ai/tests/unit/test_tools_arsenal.py` against splits that were recorded on the engine. It does not notice when the engine changes |
| **S** | seen or measured more than once, in probes or in recorded matches. No test holds it |
| **1** | seen once |
| **H** | read, not tried: in `help`, `--help` or a message of the engine |
| **O** | seen on the engine by somebody else who worked on this package, and not tried again for this document. The source is named |

A mark at the end of a paragraph or in the last column of a table is for all of it.

1. [Lines](#1-lines) · 2. [Limits](#2-limits) · 3. [Who may connect](#3-who-may-connect) · 4. [Phases](#4-phases) ·
5. [Ids, places, times](#5-ids-places-times) · 6. [Error codes](#6-error-codes) · 7. [Methods](#7-methods) · 8. [Events](#8-events) ·
9. [Units and their states](#9-units-and-their-states) · 10. [Missiles](#10-missiles) · 11. [Game options](#11-game-options) ·
12. [Spectators](#12-spectators) · 13. [Command line](#13-command-line) · 14. [War archive](#14-war-archive) · 15. [Not observed](#15-not-observed)

## Where the engine differs from what the Python package assumed

The package is `ai/src/defcon_ai` as it came with build 5b.

| | the package | the engine | mark |
|---|---|---|---|
| 1 | missiles fly at 0.30 degrees per second at the end (`geo.py`) | 0.20. All flight times were a third too short | T:geo |
| 2 | a launch is over after 400 s (`Reflexes.under_attack`) | flights take up to 1414 s, 7.85 s per degree | T:geo |
| 3 | a line of chat holds 128 letters (`CHAT_LIMIT`) | 120. Longer ones are split again, in the middle of a sentence | T:orders |
| 4 | `place` takes up to 40 at once | `suggest_placement` gives 20 at most. A team with three territories has 21 radar stations: `defcon autopilot` ended with exit code 1 | T:methods |
| 5 | `host_match` offers up to 5 computer players | a match has room for 3 teams unless `max_teams` says otherwise: 3 and more are refused with `none_left`, and the client stays in the lobby alone | T:lobby |
| 6 | a ceasefire "only stops your own units", "nothing more" | it also destroys our own missiles that are on their way to that team | T:war |
| 7 | "switching takes minutes" (silos) | 35 s to `launch`, 340 s back to `defend` | T:late |
| 8 | `switching_in` means that a new state is on its way | silos and submarines in `launch` give the time to reload there, too. The policy `defend` of the reflexes waits for 0 and hardly ever finds it, reports say "switching" | T:late |
| 9 | the range that the tool `options` reads out is the reach | an airbase says 65 degrees for its fighters, but they have fuel for 45 like all others | T:late |
| 10 | a bomber is over its target after the way to 25 degrees before it (`Launcher.time_to`) | it cannot fire in the first 240 s after it has taken off. Targets nearer than 37 degrees are hit later than the package says: 8 degrees after 260 s instead of 65 | S |
| 11 | `allowed` tells whether a state can be used now | it is true for the present state whatever DEFCON says: `options` calls fighters ready at DEFCON 5 | T:orders |
| 12 | everybody sees a submarine that launches | whoever has radar there. The event `launch` gives everybody the middle of its fleet, not its place | S |
| 13 | an event `alliance` means that somebody has joined one | it also comes when an ally begins to share his radar, and when an alliance ends | T:war |
| 14 | who joins a running match plays in it | he only watches, unless he was in it before | T:events |
| 15 | an order succeeds or fails | many answers carry a `warning`, a flight time or a waiting time. `GameClient` drops them all | T:late |
| 16 | silos and submarines have the missiles that `nukes` counts | they have ten more each in the states `doomsday` and `mirv`. `strike` never uses them, no report mentions them | T:orders |
| 17 | `strike` lets missiles arrive together (strategy.md) | a silo fires every 30 s, a submarine every 10 s, and `strike` does nothing to make them meet | T:late |

Fields and methods that the package does not know: `impact`; `state.threats` and `state.earth`; the estimates of missiles (section 10); our own
missiles as units that can be disarmed or split (section 10); `me.name`, `me.alliance`, `me.unit_costs`; `teams[].collateral`, `teams[].nukes`;
`heading` and `speed` of enemies; `state` of targets; `newest` of `events`. Nothing that models.py expects is missing. [T:methods]

## What looks like a defect or a trap in the engine itself

- **A damaged recording verifies as SAME.** `--verify` stops at the first block that it cannot read and compares what it has: one wrong byte, and
  429 recorded ticks became `SAME: 26 ticks, 1 hashes` with exit code 0. The header still says 429. [T:archive]
- **`defcon-headless --record` writes into the game's own folder**: `replays/` below `--data`, because the path is relative and `--data` becomes the
  current folder. `Defcon.exe` uses `%APPDATA%\Defcon Globe\replays`. `DEFCON_REPLAYS` helps with both. [S]
- **`Defcon.exe` does not know `--record` and `--verify`** ("Unknown option --record", exit code 2). It records anyway. [S]
- **`doomsday` and `mirv` launch nuclear missiles at DEFCON 5**, without launch codes where the match asks for them. [T:orders, codes S]
- **A program cannot enter launch codes**: a chat text that begins with `/` is refused, and no event tells the challenge. Where the match asks for them it can launch nothing but `doomsday` and `mirv`. [S]
- **`host` cannot open a Tournament match**: `{"options": {"GameMode": 5}}` is refused with "AdvertiseOnLAN is fixed in game mode Tournament". The engine sets that option itself.
  `set_option` in the lobby works. [T:lobby]
- **`set_option` loses a change that goes back.** 45 to 30 and at once to 45 leaves 30: the second is compared with the value that the client still sees, and dropped as no change.
  0.3 s in between were too short, 0.6 s were enough (S). [T:lobby]
- **An airbase says that its fighters reach 65 degrees**, and `attack` takes targets up to there without a warning. They fall into the sea after 45. `move` does warn. [T:late]
- **`flight_time` of a bomber leaves out the 240 s** that it needs before it can fire: 65 told, 260 taken. [S]
- **A missile of ours that a ceasefire or `disarm` destroys gives us no event.** Counting missiles by events goes wrong. [T:war]
- **`suggest_placement` stops at 20**, but a team can have more of a kind to place. [T:methods]
- **`teams[].nukes` counts silos that are not placed yet with 10 missiles and submarines with 5**: a fresh team has 164, and 284 when all is placed. [S]
- **`switching_in` of silos and submarines in `launch`** is the time to reload. [T:late]
- **Guests see wrong options**: ServerName is "New Game Server\n", with a line break, ServerPassword empty where there is one, and `editable` is true though they may change nothing. [S]
- **In the first moment of a match** `speed` can be 20 although 1 or 5 was asked for. Both times that this was seen the client was behind the server: `latency_real` was 6.3 and 81.8. In game mode Speed Defcon `speed_requests` had a 25 (1). [S]
- **`screenshot` holds up every connection** while the game draws, 0.3 to 1 s on a software renderer. [S]
- **A token with letters beyond ASCII never matches** if it was given on the command line, under Wine. [1]
- **A client that is ended by a signal loses up to 30 s of its recording**, ten minutes of the match at speed 20, because the file is only written that often. `leave` and `quit` complete it.
  `--verify` calls the short file SAME. [S]
- **If the folder in `DEFCON_REPLAYS` is not there, nothing is recorded**, and only `--verbose` says so. The engine makes the last folder of the path itself, but not those above it. [S]
- **A change of state forgets all orders that wait for the unit**, without a warning in the answer and without an event. [T:orders]
- **`launch` events tell little about how many there were**: six silos that fired in the same second gave two, and `more` was false for places that had been told before. [S]
- **Whoever joins a running match sees everything of everybody**, from DEFCON 5 on, with the real target of every missile: he is a spectator, and the answer of `join` does not say so. A program with a seat could open a second client for that. The others read "A new
  spectator is connecting" in the chat. [T:events, the targets and the chat S]
- **Computer players never answer a vote**: eleven proposals to join one of them were left alone, five of them at DEFCON 1. After 60 s of real time that counts as no. [S]
- **`wait` can answer `event` without that event in its list**, because it gives the latest 200 at most. [S]

## 1. Lines

TCP, by default at 127.0.0.1:5030. One JSON object per line, UTF-8, ended by `\n` (`\r\n` works, empty lines are skipped). [T:transport]

```
-> {"id": 1, "method": "status", "params": {}}
<- {"id": 1, "result": {"phase": "idle", ...}}
-> {"id": 2, "method": "unit", "params": {"id": 1}}
<- {"id": 2, "error": {"code": "not_connected", "message": "You are not in a match. Call host to open one, or join to enter one."}}
<- {"event": "chat", "seq": 820, "time": 55.1, "data": {"from": 1, "name": "Bravo", "to": "public", "text": "hello"}}      (only after `subscribe`)
```

- `id` comes back exactly as it was sent, whatever it is (number, text, list, object). Without one the answer has `"id": null`. [T:transport]
- `params` may be missing or null (S). Other members of a request (`"jsonrpc"`) are ignored. **A parameter that the method does not know is refused** with
  `bad_params`, also when it is null (S). A known parameter that is null counts as not given (S). [T:transport]
- **Answers come in the order of the requests of a connection.** A slow one (`wait`, `find_games`, `screenshot`) holds up everything that was sent behind it on the
  same connection, but not other connections, and not the events that are pushed there (S). [T:transport]
- One request at a time takes about 5 ms. 2000 `status` in one go were answered within 0.2 s. [S]
- What is not JSON is answered with `bad_request` and `"id": null`, and the connection goes on. The parser is strict: no text after the value, no `NaN`, no name twice in
  an object, no byte order mark, no half of a surrogate pair, no `\u0000` (S). [T:transport]
- A line that begins like an HTTP request gets no answer, the connection is closed at once. [T:transport]

## 2. Limits

| what | limit | beyond it | mark |
|---|---|---|---|
| one line | 1,048,576 bytes without its `\n` | `bad_request`, the connection goes on | T:transport |
| a line that never ends | the same | `bad_request`, and the connection is closed | 1 |
| nesting | 32 levels, the request itself is the first | `bad_request` | T:transport |
| values in one line | 50,000 | `bad_request` | S |
| members of one object | 1,000 | `bad_request` | S |
| connections at once | 16 | the 17th gets `"id": null` and `not_permitted`, and is closed | T:transport |
| orders in one `batch` | 200 | `bad_params`, none is carried out | T:orders |
| orders that wait to be sent | 1,000, of which "50 go out per second" | `not_permitted` | S |
| events that are kept | the latest 2,000 | older ones are forgotten | 1 |
| events in one answer of `events` | `limit`, 1 to 2000 | `bad_params` | T:methods |
| events in one answer of `wait` | the latest 200 | | T:events |
| a client that sends and never reads | was cut off after 0.7 s and 6 MB | | 1 |

The limit of 50 per second only shows after very many orders: 120 attacks in one `batch` were all in the queues of the units 20 ms later. Orders that wait are carried out in turn, and
`set_speed` waits behind them like any other. [S]

## 3. Who may connect

- Without a token anybody who reaches the port may do everything. `hello` is not needed. [T:transport]
- With `--api-token TEXT` (S), or the environment variable `DEFCON_API_TOKEN` of the engine, every method but `hello` is answered with `unauthorised`, also `help` and names that do not
  exist, until this connection has said `hello` with the token. [T:transport]
- A wrong token leaves the connection open for another try. `hello` with a wrong token or without one locks a connection again that was open already. [S]
- `--api-bind ADDRESS` lets the API listen elsewhere. Anything but this computer needs a token, otherwise the program ends with code 1: "listening on 0.0.0.0 needs a token, because other
  computers can reach that address". [S]

## 4. Phases

`status.phase`, and an event `phase` for each change:

| phase | what works | mark |
|---|---|---|
| `idle` | in no match. `host`, `join`, `find_games`, `options`, `set_name`, `events`, `subscribe`. `leave` and an empty `batch` do nothing. The rest is `not_connected` | T:methods |
| `connecting` | after `host` or `join`. `status`, `events`, `wait`, `leave`. Others are `not_connected`, `host` and `join` are `wrong_phase` | S |
| `lobby` | seats, options, chat, `ready`, `wait`. What belongs to the match is `wrong_phase` | T:lobby |
| `playing` | everything but the lobby's methods, which are `wrong_phase` (S) | T:orders |
| `finished` | looking, `chat`, `wait` (which only times out), `leave`, and `host` for the next match. Orders and `set_speed` are `wrong_phase` | T:late |

- After `host`: `connecting`, `lobby` after 0.1 s, our `team` after 0.5 s, our name after about 1.5 s ("Player 0" before). So `phase: "lobby"` comes with `team: null` for a moment. [S]
- The match begins 4 to 5 seconds after everybody is ready. Computer players get ready together with the first human. [S]
- `join` answers `{}` at once. What went wrong is told by `status.error` and by `error` in the event `phase`: "Wrong password" after 0.5 s (T:lobby), "... does not answer on port 5999.
  Please check ..." after 12 s (1). A name that cannot be resolved is refused by `join` itself with `not_connected` (S).
- **Who joins a match that is running becomes a spectator**, also where a seat is free (1). It takes a while, because the whole match is played again first: 12 s for 1 h 20 min (1). The
  exception is a player who was in this match before: he gets his team back (T:lobby). [T:events]
- When a human leaves a running match, the computer takes over: his `kind` becomes `cpu` (T:lobby), and a chat event says "NAME has Left the Game" (1).
- When the host leaves, all others fall back to `idle` with the error "The host has ended the game". [T:lobby] If the match was finished already they stay in `finished`, where `status`, `state`,
  `events`, `options` and `host` still answer. [1]
- `finished` comes when the victory timer has run down (T:late), or after `MaxGameRealTime` minutes of real time, without a victory timer (1). All units become visible, with one event `sighted`
  each, between the events `finished` and `phase` (S).

## 5. Ids, places, times

- **Cities** have ids from 100000 on (T:methods), counted over the cities of all territories in the match: another match gives a city another id. **Units and missiles** share one count per
  match. **Fleets** have small numbers per team (0 to 255), not always one after the other. **Teams** are 0 to 5, votes count from 0. [S]
- **Events** (`seq`) are counted from 1 for the life of the engine, across matches, without gaps. [T:events]
- Places are longitude (-180 to 180, east is positive) and latitude (-90 to 90) in degrees. Anything else is `invalid_position` (T:methods), but `bad_params` in `screenshot` (S). `state` rounds to
  3 decimals, events to 2 (S).
- Distances and ranges are degrees of arc on the globe, 111.19 km each. [T:geo] A range of 180 reaches everything. [S]
- Times are game seconds, except where the name ends in `_real`. The game takes 10 steps per second of real time, so at speed 20 the clock moves by 2 seconds. [S]
- `clock` is cut, not rounded: `time` 5 came with "00:00:04". [T:orders]
- Without a match `time` is null in `status`, and 0 in events and in the answer of `wait`. In the lobby it is the same. [S]
- Numbers have no decimals where they need none: `7`, not `7.0`. [S]

## 6. Error codes

`{"code", "message"}`. The message is written for whoever reads it, and names what to do instead.

| code | when | mark |
|---|---|---|
| `bad_request` | the line is no request (section 1), or an entry of `batch` is none | T:transport, T:orders |
| `unknown_method` | there is no such method. Names are case sensitive (S) | T:methods |
| `bad_params` | a parameter is missing, unknown, of the wrong type or out of its range. Also: no such team, vote, territory, state, option, event or section | T:methods |
| `unauthorised` | the token is missing or wrong | T:transport |
| `not_connected` | no match, still connecting (S), or the host has left the finished match (1) | T:methods |
| `wrong_phase` | `host` and `join` in a match, match methods in the lobby, orders after the end, lobby methods in a match (S) | T:lobby, T:late |
| `not_permitted` | a spectator (T:events), somebody who is not the host (T:lobby), an option that is fixed, a territory that is taken (T:lobby), a speed that the options forbid (S), **any order while the match is paused** (T:lobby), launch codes (S), a vote that is not yours (T:war), a unit that cannot do such a thing at all: a radar station cannot attack (T:orders), too many connections (T:transport) or waiting orders (S) | |
| `no_such_unit` | no unit, fleet or missile with this id that you know of | T:methods |
| `not_your_unit` | it is a city (T:methods), or somebody else's (T:war) | |
| `invalid_position` | nothing can be placed there or sail there, or it is not on the globe | T:orders |
| `invalid_target` | your own, something that this unit in this state cannot shoot at, or a city with nobody left (1) | T:orders |
| `out_of_range` | too far for this unit in this state | T:late |
| `none_left` | nothing left of that kind: to place, also after DEFCON 3 (T:late), missiles that no order has claimed (T:late), aircraft (T:late), or room for computer players (T:lobby) | |
| `defcon_required` | the DEFCON level does not allow it yet. The message says when | T:orders |
| `no_graphics` | `screenshot` on a client that cannot draw | T:methods |

## 7. Methods

A star marks what must be given, brackets the default. Methods without a word about their answer give `{}`. The names of all methods and parameters are held by T:methods.

### The client and the match

| method | parameters | answer and remarks | mark |
|---|---|---|---|
| `hello` | `token`, `client` | `{protocol: 1, game: "Defcon", version: "1.6", headless}`. `headless` is true for `Defcon.exe --no-window` as well (S): `status.can_see` tells the two apart. `client` is not checked (S) | T:transport |
| `help` | `method` | `{methods: [{method, params, help}]}`. `params` is a text, a question mark behind a name means that it can be left out | T:methods |
| `status` | | below | T:methods |
| `host` | `name` (23 letters), `password` (15), `max_teams` 1–6, `options` {name: value}, `lan` (true) | `{port}`: UDP, 5010 or the next free one, or what `--port` says (S). `lan` sets the option AdvertiseOnLAN (S) | T:lobby |
| `join` | `host`* (name, address, `address:port`), `port` 1–65535 (5010), `password` | only IPv4 (H) | T:lobby |
| `leave` | | works in every phase | T:lobby |
| `quit` | | ends the program. The answer still comes, then the connection closes and the port is free | S |
| `find_games` | `seconds` 0–30 (2) | `{games: [{name, host, port, teams, max_teams, password, in_progress, version}]}`: matches on the local network. With 0 it gives what it has heard already (S). A match tells about itself every few seconds: a change shows after 1 to 3 s (S) | T:lobby |
| `set_name` | `name`* (47 letters) | also in `idle`, for the next match (S). Letters are changed as in `chat`, but `%` becomes a blank (S) | T:lobby |
| `options` | | `{options: [{name, value, min, max, default, choices, editable}]}`, with `max_length` instead of the numbers for texts. Section 11 | T:lobby |
| `set_option` | `name`*, `value`* | host only, in the lobby. A value may be a number, a switch, a number as text, or one of `choices` (S) | T:lobby |
| `add_ai` | `count` 1–6 (1) | host only, in the lobby. `none_left` if there is no room: MaxTeams is 3 unless it was changed | T:lobby |
| `remove_ai` | `team`* | the same | T:lobby |
| `set_territory` | `territory`*, `on` (true) | `north_america`, `south_america`, `europe`, `russia`, `south_asia`, `africa`. Where a team has one territory the new one replaces the old | T:lobby |
| `set_alliance` | `alliance`* 0–5 | everybody begins in an alliance of his own, with the number of his team (S) | T:lobby |
| `ready` | `on` (true) | | T:lobby |

`status`:

```
{"phase": "playing", "connection": {"host": "127.0.0.1", "port": 5016, "hosting": true, "latency_real": 0.1, "in_sync": true}, "team": 0, "name": "Tester",
 "spectator": false, "time": 5, "clock": "00:00:04", "defcon": 5, "next_defcon_in": 355, "speed": 0, "speed_requests": {"0": 0}, "speeds_allowed": [0, 1, 5, 10, 20],
 "teams": [{"id": 0, "name": "Tester", "kind": "me", "alliance": 0, "ready": true, "territories": ["europe"], "score": 0}, ...], "spectators": [],
 "victory_timer": null, "winner": null, "draw": false, "error": null, "can_see": false}
```

- All fields are always there. `connection`, `team`, `name`, `time`, `clock`, `defcon`, `next_defcon_in`, `speed`, `victory_timer`, `winner` and `error` can be null. [T:methods, T:lobby]
- `kind` is `me`, `human` or `cpu`. [T:lobby] `speed_requests` has the wish of every human, by the id of his team as text. It begins with 5. [S]
- `speeds_allowed` is `[1, 5, 10, 20]` in a usual match (T:methods), with 0 if SlowestSpeed is 0 (T:lobby), and `[]` in the lobby (T:lobby), for spectators (T:events), after the end and where the speed is
  fixed (S).
- `next_defcon_in` is null at DEFCON 1. `winner` is the id of a team, `draw` true if nobody has won. `victory_timer` counts down in game seconds once it runs. [S]
- `can_see` tells whether `screenshot` works. It is true without a match, too. [S]

### Looking

| method | parameters | answer | mark |
|---|---|---|---|
| `state` | `sections` (all) | what our side knows, below. A single name may stand without a list | T:methods |
| `unit` | `id`* | one of our units as in `state.units`, with `states` (section 9). Our missiles in flight, too (T:orders) | T:methods |
| `targets` | `id`*, `state` (the present one), `limit` 1–100 (20, S) | `{state, targets: [...]}`, best first | T:methods |
| `can_place` | `type`*, `lon`*, `lat`* | `{ok, reason}` for silo, radar, airbase, battleship, carrier, sub | T:methods |
| `suggest_placement` | `type`*, `count` **1–20** (1), `near` {lon, lat} | `{places: [{lon, lat, why}]}`, for ships also `max_ships`: how large a fleet has room | T:methods |
| `can_move_fleet` | `fleet`*, `lon`*, `lat`* | `{ok, distance, eta, reason}`. `distance` is that of the way at sea (S). All but `reason` are null if it is not possible. The game's own map of where ships can go is coarse: 15 seas that look open are closed to every fleet (T:seas) | T:methods |
| `measure` | `from`*, `to`*: {lon, lat} or the id of a city or unit | `{distance, km, bearing, nuke_time, bomber_time, fighter_time, ship_distance, ship_time}`. The last two are null if ships cannot get there | T:methods |
| `coverage` | `lon`*, `lat`* | `{radar, silos, enemy_silos_known}`: whether our radar sees the place, how many silos of ours defend it, and how many of others | T:methods |
| `impact` | `id`* | one missile with its way ahead, section 10 | T:orders, T:war |
| `screenshot` | below | | S |

A target: `{id, type, name, team, lon, lat, distance, odds, flight_time, state, population, incoming}`. `name` and `population` only come with cities, `state` only with units. [T:methods] `odds` are percent for one
shot and count the silos that are known to defend the target: 99 for an open city, 6 for a silo where five defend. `incoming` counts our own missiles that fly there, not the orders that wait. Teams
with which we have a ceasefire are left out. [S]

`measure`: missiles take 7.85 s per degree (90 degrees 707 s, 180 degrees 1414 s), bombers 20 s, fighters 10 s [T:geo], ships 33.3 s [S].

**`state`** has `time` and `defcon`, and these sections, all of them if none is asked for (11 KB at the beginning, 108 KB with 180 missiles in the air, S). The fields are held by T:methods, for others' units and missiles by
T:war, unless a mark says otherwise.

- `me`: `team, name, alliance, territories, units_left {silo, radar, airbase, battleship, carrier, sub}, credits, nukes {silo, sub, airbase, carrier, bomber}, score, population, population_start, kills, deaths,
  collateral, codes`. `credits` is a number, and there is also `unit_costs`, only where VariableUnitCounts is on (S). `codes` is false where launch codes are needed and we have none (S).
- `teams`: **everybody, we too** (`kind: "me"`): `id, name, kind, alliance, ally, ceasefire, shares_radar, we_ceasefire, we_share_radar, territories, score, population, kills, deaths, collateral, nukes`. `ceasefire` was
  always null: nobody is told of the ceasefire of others (T:war). `nukes` counts what the team could still launch: missiles of silos and submarines, and bombers that have one (S). It is null for others, except allies
  (T:war), until the match is finished (T:late).
- `units`, `fleets`: ours. A fleet is `{id, lon, lat, units: [ids], moving, target {lon, lat}, eta, speed}`, in the middle of its ships (S). `target` and `eta` are null when it lies still.
- `enemies`, `allies`: what we see or have seen of others: `{id, type, team, lon, lat, visible, seen_ago, state}`, with `heading` and `speed` for what moves. `state` is null where we cannot tell: it was given for silos, radar
  stations, battleships, fighters, and submarines that launch (S). What is out of sight stays with `visible: false` where it was seen last: aircraft and missiles for 50 s, ships for 150 s, buildings for good (S).
- `nukes`, `threats`: section 10.
- `cities`: `{id, name, team, lon, lat, population, population_start, capital}`, all of them, whether seen or not.
- `votes`: those that are open and that we may know of: `{vote, what, by, team | alliance, yes, no, abstain, needed, seconds_left_real, my_answer}` (T:war).
- `earth`: `{sun {lon, lat}, lights, lights_start, fires, soot, sunlight, cooling}`: what the war has done to the planet. 2931 lights and sunlight 1 at the beginning (S). After a war that cost 264 million lives: 1150 lights,
  19 fires, soot 95.5, sunlight 0.47, cooling 6.3 (1).

**`screenshot`**: `view` "map" (the default) or "globe", `lon`, `lat`, `zoom` 1–20 (1), `width`, `height` 64–2048 (1456 x 728 for the map, 1280 x 800 for the globe), `marks` (true), `layers` (of `radar`, `orders`, `nukes`, `people`,
`territory`), `interface` (false). The answer: `{format: "png", width, height, data (base64), view, lon, lat, zoom, time, bytes, seconds_real, drawing_real, marks: [{id, label, type, team, x, y, shown}]}`. `lon` and `lat` say what was really
shown: the map does not move beyond its edges. `label` is the name on the picture (`u1`, `f0`, `c12`), `type` can be `fleet`, too. `shown` is only there, and false, where a label had no room: from zoom 3 on hardly any ship is
without one. Works while the match is paused and when it is finished, `wrong_phase` in the lobby, `not_connected` without a match. [S]

### Waiting for something

| method | parameters | answer | mark |
|---|---|---|---|
| `events` | `since` (0), `limit` 1–2000 (100, S) | `{events, last, newest}`: those with a higher `seq` than `since`, oldest first. `last` is the last one in this answer, `newest` the last one there is. Beyond the end: an empty list and `last` = `newest` | T:methods |
| `subscribe` | `on` (true) | `{last}` (S). From now on events are pushed to this connection. The past is not repeated | T:events |
| `wait` | `seconds` 0–86400, `until` [names], `since`, `timeout_real` 0–300 (30, S) | `{reason, time, events, last}` | T:events |

`wait` comes back with the `reason`

- `time` when `seconds` of game time have passed. None pass while the match is paused (T:lobby), but `seconds: 0` comes back at once (S),
- `event` when one of `until` has happened, also if that was before the call but after `since` (T:events),
- `timeout` after `timeout_real` seconds of real time (T:events),
- `phase` when the phase has changed, whether it was asked for or not (T:lobby).

`events` has everything since `since`, or since the call without it, not only what was waited for, but never more than the latest 200, even if the event that ended the wait is older (S). `last` is `since` for the next call. In `idle` the
method is refused with `not_connected`: a match that has ended just before the call cannot be waited for (T:lobby). [T:events]

### Orders

They are checked at once, against what the client knows. What they change shows 0.1 to 0.2 s later, when the server has sent them back (S). While the match is paused (speed 0) they are refused with `not_permitted` (T:lobby), except `chat`,
`set_speed`, `ceasefire`, `share_radar`, `propose` and `vote` (S).

| method | parameters | answer | mark |
|---|---|---|---|
| `place` | `type`* silo, radar or airbase, `lon`*, `lat`* | `{left}`: how many of the type are left. Buildings need more than 5 degrees between them | T:orders |
| `place_fleet` | `ships`* 1 to 6 of battleship, carrier, sub, `lon`*, `lat`* | `{fleet}`: its id. Six ships take 3 degrees around the place, every one needs water and room (S) | T:orders |
| `set_state` | `id`*, `state`* | `{ready_in}`, with `already: true` if it is in that state, or a `warning`. **The orders that wait for the unit are forgotten**, without a word | T:orders, T:late |
| `attack` | `id`*, `target` (id) or `lon` and `lat` | silo, sub: `{launch_in, flight_time}` (T:late). Airbase, carrier, aircraft: `{flight_time}` (T:late). Ships against ships: `{odds, pursuing}`: the whole fleet sails after the target (1) | |
| `move` | `id`*, `lon`*, `lat`* | aircraft only: `{flight_time}`, with a `warning` if the fuel does not last | T:late |
| `land` | `id`*, `target`* airbase or carrier | `{flight_time}`, with a `warning` if there is no room: then it goes to the nearest place that has some | T:late |
| `move_fleet` | `fleet`*, `lon`*, `lat`* | `{distance, eta}`, with a `warning` if submarines have to stop launching (T:late). It finds its own way. **`eta` is the latest, not the likely time**: five fleets took 45 to 85% of it (S; three of them O: `ENGINE_NOTES.md`) | T:orders |
| `clear_orders` | `id`*, `last` (false) | forgets the orders that wait, or only the last one | T:late |
| `set_speed` | `speed`* 0, 1, 5, 10, 20 | the match runs at the slowest speed that a human asks for (S) | T:lobby |
| `chat` | `text`* (600 letters), `to` "public" (default), "alliance" or the id of a team | `{messages}` if the text needed more than one line: it is split after 120 letters, at a blank if there is one | T:orders |
| `ceasefire` | `team`*, `on`* | below | T:war |
| `share_radar` | `team`*, `on`* | `not_permitted` (T:war) unless the option RadarSharing is 2, "Selective" (S) | |
| `propose` | `what`* join, leave or kick, `team` (not for leave) | opens a vote | T:war |
| `vote` | `vote`*, `answer`* yes, no or abstain | can be changed until the vote is decided (S) | T:war |
| `batch` | `orders`* [{method, params}] | `{results: [{result} or {error}]}`, one for each, in their order. One that fails does not stop the others. Only the other methods of this table are allowed | T:orders |

- Every order that is accepted joins the queue of its unit (`queue`). Missiles go one after the other, so `launch_in` grows with every order: 35, 65, 95 for a silo that has to switch first. An order that can be carried out at once
  never waits, and `queue` stays 0. [T:late]
- **An answer can carry a `warning`** although the order is carried out: "It has fuel for 44.4 degrees and this is 72.3 away: it will be lost on the way.", "You have a cease fire with this team. Your order breaks it.", "The submarine is on the
  surface now: everybody can see it on radar, and its fleet has stopped.", "There is no room on it now. The aircraft will go on to the nearest place that has some." [T:late]
- A fleet is there before all of its ships are: they come within the next tenths of a second. [S]
- **Chat**: letters are turned into plain ones (`Grüße für €5 … “so”` arrives as `Grusse fur EUR5 ... "so"`), others into `?`, emoji are dropped, `%` becomes " percent" (T:war), line breaks and double blanks one blank (S). A text that begins with
  `/` is refused (T:methods). Nobody gets an event for what he says himself (T:orders).
- **A ceasefire** makes our units hold their fire, takes that team out of `targets` (S), and **destroys our own missiles that are on their way to it**: they go into the state `disarm` and are gone 10 s later. The other side is not told.
  An attack in spite of it is carried out, with a warning. [T:war]
  **Whatever defends holds its fire, too, also while the other side shoots at it** (S). Tried twice each way with two clients: of 8 missiles at a silo beside five silos in `defend` 0 were shot down (without the
  ceasefire 5 and 6), and three battleships and two carriers were all sunk by a fleet like theirs without destroying one ship or aircraft of it (without the ceasefire they destroyed 10 and 5). Bombers were not
  tried, nor fighters from airbases.
  **A change of alliance ends ceasefires**: whoever joins or leaves an alliance loses all of his (but holds his fire at his new allies), and everybody else loses the one with him. No event says so, `we_ceasefire`
  is false from then on. [`tests/live/test_table_live.py`; that the one who leaves loses all of his: S]
- **Votes** are open for 60 seconds of real time. Who proposes says yes by it. `join` asks the members of that team's alliance; `kick` asks the members of ours, except the one who is meant, who does not see the vote. [T:war] They are
  decided as soon as enough have answered, a second later; `leave` needs nobody else. Computer players never answered (eleven proposals). The same proposal is `not_permitted` while its vote is
  open. [S]
- **Allies** see each other's buildings and surface ships as `allies`, but not each other's submarines [`tests/live/test_table_live.py`]. They hold their fire (`we_ceasefire`) and, with the usual options, share their radar from the moment that they are allies. [T:war] Both end with the alliance (S).

## 8. Events

`{"event", "seq", "time", "data"}`. The engine lists the names itself when `wait` is given a wrong one. [T:events] The data of all kinds but the last is held against `contract.py` by the test in the last column.

| event | data | meaning | mark |
|---|---|---|---|
| `phase` | `phase`, `error`? | section 4 | T:lobby |
| `defcon` | `level` | 4 at 6:00, 3 at 12:00, 2 at 20:00, 1 at 30:00 | T:late |
| `speed` | `speed` | the match runs at another speed. 0 at the end | T:late |
| `chat` | `from`, `name`, `to`, `text` | `to` is `public`, `alliance`, `private` (to us alone) or `spectators`. `from` is a team, or null for a spectator (then `name` says who, T:events) and for the game itself (then `name` is null, too): "X has joined the game", "X renamed to Y", "X has Left the Game", "A new spectator is connecting", "Spectator X has Left the Game", also about ourselves (S) | T:war |
| `launch` | `team`, `lon`, `lat`, `more` | **somebody else** has launched nuclear missiles there, never we. For a silo it is its exact place, for submarines the middle of their fleet (S). Launches close to each other make one event, and a place is told again after 30 to 60 s if more comes from there (S) | T:war |
| `sighted` | `id`, `type`, `team`, `lon`, `lat` | something of others that we did not know before, on radar or because it launched. Once for each thing (S). On radar from DEFCON 4 on. Missiles, too (`nuke`) | T:war |
| `lost` | `id`, `type`, `lon`, `lat`, `fleet`?, and `by` or `reason` | a unit or missile of ours is gone. `by` is the team that shot it (T:war), or null (S). Aircraft that just fall have `reason` instead: `"fuel"` (T:late), or null (S). With the type `nuke`: one of our missiles was shot down (S) | |
| `destroyed` | `id`, `type`, `team`, `lon`, `lat`, `by` | the same for something of others that we could see. `by` is whoever did it, not always we, or null | S |
| `city_hit` | `id`, `city`, `team`, `deaths`, `left`, `by` | any city, anybody's missile. `by` can be null (S) | T:war |
| `placed` | `id`, `type`, `lon`, `lat`, `fleet`? | a unit of ours stands. One event for each ship of a fleet | T:orders |
| `arrived` | `fleet`, `lon`, `lat`, or `id`, `type`, `lon`, `lat`, `landed_on`? | a fleet of ours is there (S), an aircraft has landed (T:late), or a missile of ours has come down, `type: "nuke"` (T:war) | |
| `idle` | `id`, `type`, `lon`, `lat`, `fleet`?, `state`, `left` | no order waits any more for this unit: the last one was carried out (T:orders), or they were forgotten (T:late). An order that is carried out at once has never waited, and gives no event (T:late). `left` is the stock of the present state | |
| `alliance` | `team`, `alliance`, `ally`, `shares_radar` | **either** the team has changed its alliance **or** it is our ally or shares its radar with us now, or does not any more. Who is thrown out hears it only from this event | T:war |
| `vote` | as in `state.votes`, and `result` | once with `result: null` when a vote opens that we may know of, once with `"yes"` or `"no"` | T:war |
| `victory_timer` | `seconds` | it has started. With the usual options at a fifth of the nuclear weapons of the world: 171 of 852 (1) | T:late |
| `finished` | `winner`, `draw`, `scores` {team: score} | | T:late |
| `out_of_sync` | not observed | | |

- In a war, events come every few seconds: in two matches against two computer players there was a `launch`, `city_hit`, `lost`, `chat`, `defcon`, `vote`, `victory_timer` or `finished` every 4 to 6 game seconds (median) after DEFCON 1. [S]
- A missile of ours that we destroy ourselves, or that a ceasefire destroys, gives us no event at all (T:orders, T:war). Others see `destroyed` with `by: null` if it was on their radar (S).

## 9. Units and their states

A unit: `{id, type, lon, lat, state, ready_in, switching_in, life, nukes, fighters, bombers, radar, range, target, queue, fleet}`. What a type does not have is null. [T:methods]

- `radar` and `range` are those of the present state. `target` is the id of what it shoots at or follows. [S]
- `ready_in`: seconds until it can act. `switching_in`: seconds until a new state is reached. **Silos and submarines in `launch` give the time to reload as `switching_in`, too.** [T:late]
- Ships have `heading` and `speed` while their fleet sails (T:orders). Aircraft and our missiles in flight have them, too, and `fuel` in degrees (null for missiles), `destination` {lon, lat} and `landing`, the id of the base
  that they return to (T:late).

`unit` adds `states`: `[{name, current, left, range, prepare, reload, defcon, allowed, reason}]`. `left` is the stock, -1 without limit. In `doomsday` it counts what waiting orders have claimed as gone. `prepare` is the time to switch to it, `reload` the time between two shots. `allowed` is true for the
present state **even if the DEFCON level does not let it do anything yet**: an airbase says so at DEFCON 5, and `attack` is refused with `defcon_required`. [T:orders]

| type | state | range | prepare | reload | from DEFCON | stock | mark |
|---|---|---|---|---|---|---|---|
| silo | `launch` | 180 | 35 | 30 | 1 | its 20 missiles | T:methods |
| | `defend` | 30 | 340 | 60 | 5 | | T:methods |
| | `doomsday` | 180 | 1 | 1 | **5** | 10 of its own | T:methods, T:orders |
| radar | `scan` | 0 | 0 | 0 | 5 | | T:methods |
| airbase | `fighters` | 65 | 18 | 20 | 3 | its fighters | T:methods |
| | `bombers` | 140 | 120 | 120 | 3 | its bombers | T:methods |
| battleship | `attack` | 10 | 60 | 20 | 3 | | T:methods |
| carrier | `fighters` | 45 | 10 | 20 | 3 | its fighters | T:methods |
| | `bombers` | 140 | 120 | 120 | 3 | its bombers | T:methods |
| | `antisub` | 5 | 240 | 60 | 3 | | T:methods |
| sub | `passive` | 5 | 240 | 20 | 3 | | T:methods |
| | `active` | 8 | 20 | 15 | 3 | | T:methods |
| | `launch` | 180 | 20 | 10 | 1 | its 10 missiles | T:methods |
| | `mirv` | 180 | 10 | 10 | **5** | 10 of its own | T:methods, T:orders |
| fighter | `attack` | 12 | 40 | 15 | 5 | | T:late |
| bomber | `naval` | 20 | 60 | 30 | 3 | | T:late |
| | `launch` | 25 | 240 | 120 | 1 | its missile | T:late |
| nuke | `flight` | 180 | 0 | 0 | 5 | | T:orders (names) |
| | `disarm` | 0 | 10 | 0 | 5 | | T:orders (names) |
| | `split` | 0 | 1 | 0 | 5 | | T:orders (names) |

| when placed | life | radar | aboard | odds of its shots in percent (S) |
|---|---|---|---|---|
| silo | 45 | 10 | 20 missiles | `defend`: 25 against missiles, 10 against aircraft |
| radar | 1 | 40 | | |
| airbase | 18 | 15, and 10 in `bombers` (S) | 5 fighters, 5 bombers, 10 missiles for them. Room for 10 fighters and 10 bombers (S) | fighters: 30 against bombers, 10 against battleships and carriers, 3 against submarines |
| battleship | 3 | 10 | | 30 against submarines, 20 against carriers and bombers, 10 against battleships |
| carrier | 3 | 15 | 5 fighters, 2 bombers, 6 missiles. Room for no more than these: 5 fighters (T:late), 2 bombers (1) | fighters: as above |
| sub | 8 | 0, and 3 in `launch` and `mirv` (S) | 10 missiles | `passive`: 20 against battleships and carriers, 10 against submarines |

A fighter has life 1 and radar 6 (S) and fuel for 45 degrees (T:late), a bomber life 1, radar 10 (5 in `launch`) and fuel for 150 degrees (S). The usual match gives 6 silos, 7 radar stations, 4 airbases, and 12 battleships, carriers and submarines each. What is not
placed at DEFCON 3 is gone (T:late). [T:methods]

What they do by themselves, or otherwise than one might expect:

- **Silos.** Five hits destroy one. Each takes 10 of its 45 lives and half of its missiles: 16, 8, 4, 2, 1, gone (S, the first hit T:war). Everybody sees a silo from the moment that it launches (T:war).
- **`doomsday` and `mirv` launch nuclear missiles from the first minute of a match.** Their stock of 10 is not part of `nukes`. A silo fires its ten within ten seconds (S). A missile of `mirv` splits
  into ten in flight, section 10. [T:orders]
- **A fighter flies 45 degrees**, from an airbase, too. One that was sent 60 degrees away fell after 44.9. It does not turn back in time by itself when it was sent too far. [T:late]
- **A bomber** fires its missile 25 degrees from the target, but not in the first 240 s after it has taken off. After that it turns to `naval` and flies home by itself: `landing` is set, `arrived` follows. [T:late] For targets of 8, 20, 30 and 50 degrees
  it fired after 241, 241, 241 and 496 s, and hit after 260, 304, 382 and 693 s (1). One that lands with its missile adds it to the `nukes` of the base (1).
- **Aircraft** that have arrived where they were sent look for something in their range, and later fly home by themselves, not always in time: of 12 fighters that carriers had sent up on their own 2 landed, 9 were shot down, 1 ran out of fuel. [1]
- **Units change their state by themselves** when they have no use for it any more: an airbase or carrier without fighters goes to `bombers` (T:late), a carrier without bombers to `antisub` (S), a submarine that has fired its last missile to `passive` (S). An
  airbase stays in `bombers` when fighters land on it again, and `attack` then sends a bomber (S).
- **Units open fire by themselves** on enemies in their range, and carriers send up fighters: `queue` and `target` can be set without any order of ours. [S]
- **An airbase that has lost fighters gets a new one about every 1,023 s** (17 minutes): one that was empty had its next at 1754, 2776, 3804 and 4823 s, though none had landed. [S]
- **Submarines** in `launch` or `mirv` are at the surface and their fleet stops. Whoever has radar there sees them: 8 of 12 in one case (1). Sailing on takes them down again (T:late).

## 10. Missiles

`state.nukes` has ours, and what our radar sees or has seen in the last 50 seconds (S). Foreign ones do not show before DEFCON 4 (T:war). The fields are held by T:orders for ours and T:war for foreign ones.

```
ours    {"id": 160, "team": 0, "mine": true, "lon": 14.658, "lat": 45.583, "altitude": 11366, "target": {"lon": 37.614, "lat": 55.754, "id": 100025, "type": "city", "name": "Moscow"},
         "impact_in": 138.2, "impact_error": 0, "estimate": null, "fraction": 0.01, "mirv": false, "split_in": null, "threatens": null, "state": "flight",
         "visible": true, "seen_ago": 0, "heading": 46.5, "speed": 0.1}
foreign {"id": 203, "team": 1, "mine": false, "lon": 32.163, "lat": 57.736, "altitude": 430670, "target": null, "impact_in": 98.7, "impact_error": 98,
         "estimate": {"quality": "wide", "lon": 11.601, "lat": 50.302, "semi_major": 19.43, "semi_minor": 0.44, "axis": 230.6, "places_inside": 2,
                      "places": [{"id": 1, "type": "silo", "team": 0, "lon": 7.636, "lat": 48.5, "inside": true}, {"id": 100021, "type": "city", "name": "Lyon", ... "inside": true}]},
         "fraction": 0.3, "mirv": false, "split_in": null, "threatens": 1, "visible": true, "seen_ago": 0, "heading": 248.2, "speed": 0.1065}
```

- **A foreign missile that our radar has lost** stays for up to 50 s with `visible: false`, and its `lon` and `lat` go on along its way: compared with what a spectator saw at the same time they were off by 0.05 degrees (median), and by 1.1 at the
  most (255 samples of one match, 1). Its `heading` stays that of the last sighting, up to 9 degrees from the way that it really takes. [S]
- `altitude` is in metres, null while `visible` is false. `fraction` is the part of the way that is done. `heading` and `speed` are missing in the first moment after a launch. [S]
- `target` of ours has `id`, `type` and `name` where it is a thing that we know, and only a position otherwise. `state` only comes with ours. `split_in` counts down for a MIRV of ours. [S]
- **`estimate`** of a foreign missile gets better the longer it is seen: `quality` is `none`, `bearing`, `wide` or `firm` (T:war). In the last two there is an ellipse (`lon`, `lat`, `semi_major`, `semi_minor` in degrees, `axis` the direction of the
  long side) in which it will come down, and `impact_in` with its error in seconds. `places` are the one or two likeliest things that we know of, ours or not, `places_inside` counts all that lie in the ellipse. [S]
- **`threatens`** is the first of `places` if it is ours and lies inside, else null (4,000 missiles, no exception, S). That happens with `wide` already, so it can still change.

**`impact`** gives one missile in the same form, with `path` (9 points `{lon, lat, altitude, in}` from where it is to where it comes down) and `apogee` in metres. For a foreign one that is not `wide` or `firm` yet `path` is empty and `apogee` null (S). [T:orders, T:war]

**`state.threats`** adds it up: `{inbound, unresolved, first_impact_in, places: [{id, type, name?, team, lon, lat, missiles, impact_in, impact_error, certain}]}` (T:war). `inbound` is the number of missiles with `threatens`, `unresolved` the number of
visible ones that are `none` or `bearing` still. `places` are ours only, sorted by `impact_in`, which is that of their first missile. `certain` is true when for at least one of the missiles this is the only thing inside its ellipse (`places_inside` 1): that
explained 310 of 310 cases. [S]

**A missile of ours can be ordered about** with `set_state`: `disarm` destroys it after 10 s (T:orders), `split` divides a MIRV early (T:orders). In the state `disarm`, `impact_in` counts the seconds until it is gone (T:war).

**A MIRV** splits when `fraction` is 0.5, or a second after the order `split`. It flies on to its target itself, with its old id, as one of ten, and says `mirv: false` from then on. Nine warheads start anew from the same place, each with an id
of its own, for cities near the target. [T:orders for the early split, S for the other]

- Which cities: those of **everybody except the team that fires and its allies**. A team that we have a ceasefire with is hit, and so is a third team that happens to have cities there. Cities in which nobody is left get a warhead, too. The target can be among
  the nine, and is hit twice then. If there are fewer than nine cities, some get more than one. [T:arsenal, O: `src/defcon_ai/arsenal.py`]
- They are nearly the nine nearest, but not quite. `arsenal.spread` has the exact rule. It foretold 108 of 108 warheads of 12 splits (T:arsenal), and 18 of 18 in two others, recorded for this document, one of which was split early (S).
- Every warhead flies from the place of the split to its city as a missile of its own, so they come down at different times (T:arsenal, `arsenal.flight_times`).

A missile flies at 0.1 * (1 + f * f) degrees per second, where f is `fraction`. The formulas of `geo.py` for time, height and apogee (at most 1,319 km) agree with what the engine says. [T:geo for the times, S]

A hit on a city kills 47% of the people who are left, on the average of 160 hits, 4 to 73% (S). Score, with the usual ScoreMode: 2 points for a million people killed, minus 1 for a million of one's own, cut to whole points (T:war).

## 11. Game options

| name | values (default) | name | values (default) |
|---|---|---|---|
| ServerName | text, 23 letters | GameSpeed ¹ | 0 slowest wish (0), 1 to 4: fixed at 1x, 5x, 10x, 20x |
| AdvertiseOnInternet | 0–1 (1). `host` sets 0 | SlowestSpeed | 0 pause, 1 real time (1), 2, 3, 4: 5x, 10x, 20x |
| AdvertiseOnLAN | 0–1 (1) | ScoreMode | 0 default (0), 1 survivor, 2 genocide |
| GameMode | 0–6 (0), below | VictoryTrigger | 0–100 percent (20) |
| MaxTeams | 1–6 (3) | VictoryTimer | 0–600 minutes (45) |
| TerritoriesPerTeam | 1–6 (1) | MaxGameRealTime | 0–600 minutes of real time (0: none) |
| CitiesPerTerritory | 1–50 (25) | VariableUnitCounts ¹ | 0–1 (0) |
| PopulationPerTerritory | 10–200 million (100) | WorldScale ¹ | 50–200 (100) |
| CityPopulations | 0 default (0), 1 equal, 2 random, 3 totally random | MaxSpectators | 0–100 (3) |
| RandomTerritories | 0–1 (0) | SpectatorChatChannel | 0 private, 1 public (1) |
| PermitDefection | 0–1 (1) | TeamSwitching ¹ | 0–1 (0) |
| RadarSharing ¹ | 0 off, 1 alliance (1), 2 selective, 3 always | ServerPassword | text, 15 letters. Reads "(set)" |
| | | LaunchCodes | 0–1 (0) |

¹ cannot be changed in GameMode 0: `editable` is false. [T:lobby for the names, the defaults and what is fixed, S for the ranges]

| GameMode | changes | cannot be changed |
|---|---|---|
| 0 Default | | the five marked above |
| 1 Office Mode | GameSpeed 1, VictoryTimer 60, MaxGameRealTime 360 | GameSpeed, SlowestSpeed, VictoryTimer, MaxGameRealTime, TeamSwitching |
| 2 Speed Defcon | GameSpeed 4, SlowestSpeed 4, MaxGameRealTime 15 | GameSpeed, SlowestSpeed, MaxGameRealTime, TeamSwitching |
| 3 Diplomacy | ScoreMode 1 | PermitDefection, RadarSharing, ScoreMode, TeamSwitching |
| 4 BigWorld | CitiesPerTerritory 40, WorldScale 200 | CitiesPerTerritory, WorldScale, TeamSwitching |
| 5 Tournament | RandomTerritories 1, MaxSpectators 10, SpectatorChatChannel 0 | all but ServerName, GameMode and TerritoriesPerTeam |
| 6 Custom | | nothing |

All of this table: [1]

- **The options of `host` take effect after the answer**: GameMode after 0.6 s, the others after about 2.6 s. A match cannot begin before that. [T:lobby]
- With VariableUnitCounts, `units_left` is 10 silos, 12 radar stations, 8 airbases and 18 of each ship, `me.credits` 120, and `me.unit_costs` 3, 1, 2 and 2 for a battleship, 2 for a carrier, 3 for a submarine. [1]
- With TerritoriesPerTeam 3 a team gets three times the usual units: 18 silos, 21 radar stations, 12 airbases, 36 of each ship. [1]
- With LaunchCodes, `launch` of silos and submarines and bombers against cities are `not_permitted` at DEFCON 1. [S]

## 12. Spectators

By `--connect ... --spectate` on the command line, or by joining a match that runs already. The API has no other way in: `join` takes no `spectate`. [S]

- **The others are told**: the game says "A new spectator is connecting" in the chat, to everybody. [S]
- `status`: `spectator: true`, `team: null` (T:events), `name: null` (S). The others see the name in `status.spectators`, for a moment as "Spectator" (T:events).
- `state` shows everything of everybody from the first second: all units in `enemies` (T:events) with `visible: true`, all missiles with their real `target`, `teams[].nukes` of all (S). `me` is null, `units` and `fleets` are empty (T:events).
- `events` are those of everybody: `sighted` for each unit that is placed and each missile that starts, `launch` for every team, `destroyed` for all losses. He hears the chat of alliances, but no private one. [S]
- He may use `status`, `state`, `events`, `wait`, `subscribe`, `impact`, `options`, `set_name` and `chat` (S; to all, it arrives with `to: "spectators"`, T:events). Orders and the other ways of looking are `not_permitted` (T:events).

## 13. Command line

```
defcon-headless [--host] [--connect HOST[:PORT]] [--password TEXT] [--name NAME] [--ai N] [--option NAME=VALUE]... [--port N] [--spectate]
                [--api-port N] [--api-bind ADDRESS] [--api-token TEXT] [--data DIR] [--verbose] [--record] [--verify FILE]
```

- `--port N` is for all matches of this client, also for those that are hosted through the API. [S]
- `--data DIR` is the folder with `data` in it, and becomes the current folder of the program. [S]
- `--api-port 0` takes any free port and prints it: "Agent API on 127.0.0.1:42261". [1]
- `--ai` 0 to 6. `--password`, `--ai` and `--option` belong to `--host`. [H]
- Exit codes: 2 for a wrong command line ("there is no option --nonsense / Try --help"), 1 if it cannot start (port taken, no token for `--api-bind`, a wrong option of the match), 0 after `--help`. [S]
- Environment: `DEFCON_API_TOKEN` (the token, T:transport), `DEFCON_REPLAYS` (folder of the war archive, T:archive), `DEFCON_FILM` (section 14, O).
- It answers half a second after it was started. [S]
- `Defcon.exe --no-window` takes `--host --connect --spectate --password --name --ai --option --port --data --api-port --api-bind --api-token` (H), but not `--record` and `--verify` (S). It needs a display that it can open a window on.

## 14. War archive

There is nothing about it in the API. [T:archive]

- **`--record`** keeps every match of a headless client, whether it hosted or joined. [S] `Defcon.exe` does it without being told, and refuses the option. [S]
- The file is `YYYY-MM-DD_HHMMSS.dcrec` (T:archive), after the local time at which the match began, not the lobby (S). A player who leaves and comes back has two files, the second one with the whole match from its beginning (1).
- **Where**: in the folder `DEFCON_REPLAYS`, if that is set, for both programs (T:archive for the headless client, 1 for the game; a Linux path works under Wine). Without it `Defcon.exe` takes `%APPDATA%\Defcon Globe\replays` (under Wine
  `~/.wine/drive_c/users/NAME/AppData/Roaming/Defcon Globe/replays`), and `defcon-headless` takes **`replays` in the folder given with `--data`**, which is the folder of the game. [S] If the folder given to `Defcon.exe` with `--data` has a
  `preferences.txt`, it takes `replays` there, too (O: `runs/album/film-renderer.md`).
- The engine makes the last folder of `DEFCON_REPLAYS` if it is missing, but not those above it. **If it cannot write, the match goes on without a recording**, and only `--verbose` says "Can't record this match in FOLDER/NAME". [S]
- **The file is there from the first moment, but it is written anew only every 30 s** of real time: `Ticks` was 17, 318, 618 and 918 after 0, 30, 60 and 90 s (S). `leave` and `quit` complete it (S). When the client is ended by a signal
  the rest is lost, also with a polite one (SIGTERM), and `--verify` calls the short file SAME: nothing tells that something is missing (S). [T:archive for the incomplete file while a match runs] Sizes: 4.5 KB for a few seconds, 5.7 KB for 13 minutes with few orders, 82 KB for a long match. [S]
- **Only the latest 50 are kept.** The next match deletes the oldest `.dcrec` of the folder. Other files stay. [1]
- `--verbose` prints "Recording this match in FOLDER/NAME" and "Recorded 429 ticks in FOLDER/NAME". Without it nothing is said. [S]
- **The header can be read without the game**: `DEFCONRC`, two little-endian 32 bit numbers (4096, where the match begins, and the length of what follows), then `<`, a name ("Replay"), a byte with the number of fields, and for each its name, a type (1: 32 bit
  number, 4: text, 5: switch) and the value. Names and texts have a byte with their length in front. The fields: `Format` (1), `Protocol` (4 in its low byte), `Version`, `Date`, `StartTick`, `Ticks`, `GameTime`, `Finished`, `Winner` (999: nobody has won, -1: the match has no result yet, S), `Dead`, `Teams`, and
  for each team N `TeamNId`, `TeamNName`, `TeamNAI`, `TeamNScore`, `TeamNDead`, `TeamNKills`. `read_header` in `tests/live/test_contract_archive.py` does it in 25 lines. [T:archive]
- Behind it come blocks: two 32 bit numbers (length unpacked, length packed) and a zlib stream each. [S]

**`--verify FILE`** plays a recording again and compares the hashes in it. It opens no API and ends by itself, at 200 to 900 ticks per second and with one or two seconds to start. [S]

| last line of standard output | exit code | mark |
|---|---|---|
| `SAME: 429 ticks, 6 hashes, 1.2 seconds (358 ticks per second)` | 0 | T:archive |
| `DIFFERENT: the world of this program is not the recorded one after tick 125 (1 hashes were the same before that)` | 1 | 1, with a recording that was changed for it |
| `STOPPED at tick 26 of 429` | 1 | 1, the same |
| nothing, and on standard error `FILE: This is not a recorded match.` | 2 | T:archive |

Other reasons for exit code 2: "This match was recorded by a newer version of the game.", "This match was played with protocol 73. This game speaks protocol 4 and would not get the same war out of it.", "This match ended before it began." [1 each]

The line before the last says what was recorded: `FILE: recorded 2026-12-25 03:11 by version 1.6, protocol 4, 2 teams, 429 ticks, played to the end` (or `not finished`). For a damaged file **that number is what could be read, not what was recorded**: whoever
checks has to compare it with `Ticks` in the header. [T:archive]

Every undamaged recording that was tried verified: those of the headless client as host (T:archive) and as guest (S), and two of `Defcon.exe` by the headless client (S).

**A recording can be drawn afterwards.** With the environment variable `DEFCON_FILM` naming a film script, `Defcon.exe` (without `--no-window`) plays a recording again and saves pictures of it, from any camera, of all sides at once, up to 7680 x 4320, together
with a list of every launch and hit (`sounds.csv`). It ends by itself if the script says so, always with exit code 0: errors are a line `DEFCON_FILM: ...` on its standard output. The script, its cameras and its traps are described in the note
`runs/album/film-renderer.md` of the agent who found it. [O: that note]

## 15. Not observed

- The event `out_of_sync` and its data, and `connection.in_sync: false`.
- The error code `internal`. It is in the program ("... did not work, and does not know why").
- `teams[].ceasefire` other than null.
- What `collateral` counts. It was 100,000 once, for a computer player.
- `DIFFERENT` for a recording that was not changed on purpose.
- The effect of the other values of ScoreMode, CityPopulations, RandomTerritories, WorldScale, PermitDefection, TeamSwitching and SpectatorChatChannel, and of RadarSharing 0 and 3, on a running match.
- The API and the war archive on Windows itself.
