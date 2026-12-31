# What changed since preview 5b

This folder is `tools/ai` of the source tree, taken from `DEFCON-Globe-preview-5b.zip` and worked on with the real
engine of that build (both programs of the package, run through Wine on Linux). Everything below was tried on it.
The list is kept in the order in which it matters when the changes are taken over by hand. Each entry names its
files, so that it can be taken or left by itself.

Lines marked **engine** are in [ENGINE_NOTES.md](ENGINE_NOTES.md): things that only the C++ side can change.

## Newest: what came after the first interim zip (commit 416dcd7)

Whoever took the first zip over needs only this section. Everything in it is also in its place further down or in
the files named.

- **Every Python from 3.10 to 3.15, once more with the newest code** (`dev/pythons/RESULTS.md`): the offline suite
  passes on each of them on Linux. With the Pythons for Windows nine tests of `tests/recorded/test_tools.py` end in
  `NotRecorded`: two fleets tie at exactly 4 degrees, and the last digit of a sine differs between Linux and
  Windows. It does no harm in a match; the mend (`>= gap - 1e-6` in two lines of `toolbox.py`) needs the tape
  recorded anew and is described there. Tests that failed on 3.10 and 3.11, in the background of a script and on
  Windows are mended. `texts/table.md` holds the whole game for the context of a model with a large window (how
  deals work in this engine, who reads which line, the clock, the dead hand), and there is a character `loyal`,
  which keeps its word.
- **Models of other companies behind a key** (`player/chat_completions.py`, `player/responses.py`, `player/services.py`,
  `player/table.py`; the page is [docs/TABLE.md](docs/TABLE.md)). Written from the services' documentation of December
  and tried against strict stand-ins only, never with a key: OpenAI's newer models take tools together with
  thinking only at its Responses address; Gemini wants its thought signature back with each call, DeepSeek and
  OpenRouter their reasoning; Mistral refuses a user message right after a tool's. Without this the full player
  stopped at its second request with any key but Claude's. For a table the name of the service is enough now
  (`defcon-table claude openai google xai`): every model is asked one small question before anything starts, a wrong
  key is asked for again, a model name that is gone is replaced from the service's own list, the built-in rules
  take the seat of a player that ends, and `--dead-hand` arms the dead hand of every seat.
- **Every AI player has a memory of its own** (`player/memory.py`, `brain.py`, `commander.py`, `main.py`, `defcon memory`;
  guide: `docs/LOCAL_MODELS.md`). A language model knows nothing but its weights and what stands in its window. So each
  player has a folder under its name now, inside this package and without any harness: a tape (SQLite) on which the
  program writes all that it saw, said, thought and did, and a notebook (Markdown) that the model writes and you may
  read and edit, also while a match runs. A commander sees his last three decisions and their reasons with every
  question (100 tokens more on average). A model with all tools gets `note` and `recall`, and when its conversation
  has grown too long, the new one begins with the premise, its own record and its last answers word for word. A
  player that is started again in the same match goes on where it was, with its standing orders in force, and in
  later matches it knows what it wrote down. `--memory NAME|PATH|off`, `--fresh`, `--refresh`, `--keep`,
  `--sliding`. A full disk or a damaged file never stops a match. `defcon memory NAME --from-journal FILE` makes a
  tape from the transcript of an old match. NEW IN THE LAST HOUR of this work: built with 1,400 lines of tests and
  tried on stand-ins and on the journal of a real match; it was not read by a second pair of eyes and has never run
  in a match with a real model. `--memory off` plays without it.
- **A manual for commanders** ([docs/COMMANDER.md](docs/COMMANDER.md)): three ways to try it, the orders, when a
  commander is asked and what he is shown, the dead hand, past the orders by hand. Written from the code and held
  against it by four readers.
- **Measurements with the small models** (`dev/bench/handover/RESULTS.md`, from a second machine): the question
  that decided a real match (a false alarm had begun a strike; would the model stop it?), asked again. As it was
  asked in the match, the 4B stops the strike in 1 of 12 answers and the 9B in 0 of 12; told that it can, the 4B in
  4 of 12; with its own orders shown as in force again, in 12 of 12.
- **A model stands where it wants on the globe** (`toolbox.py`, `mcp_server.py`, on `cinema.py`). The tool `look`
  has a third view beside the flat map and the globe from straight above: `look(view="camera", stand="Lisbon",
  at="sea", height="low")`, above a pole, `stand="missile"` behind one that flies at `at`, `move="right 30,
  closer"` from where it stood last, up to three pictures in one call. It shows what the seat itself sees and no
  more. It films the recording that the game writes every 30 seconds, so the picture is up to half a minute old;
  without a recording, or in a match too long to film in seconds, the globe from straight above answers and says
  why. Seen on the engine: from Lisbon out to sea, from Paris towards Moscow, above the pole (5.5 s for two
  pictures), and from behind a MIRV of ours that splits over the Urals (28 s, because it waited for the present of
  a match that stood still).
- **An order to turn on somebody** (`doctrine.py`, `autopilot.py`): `turn="t1 t3 at 30:00"` ends the alliance and
  the ceasefire with them just before that second and fires at them first, whatever else is ordered. Other
  friends are spared, "nobody" takes it back. Four language models at one table had written shell scripts for
  this, and one of the scripts ran late. Tried in a real match: the alliance ended at 29:40, the first 23 MIRVs
  were ordered at 30:06, and all 123 hits fell on the player who was named. `tests/recorded/test_turn.py`.
- **Submarines that were told to fire stay where they are** (`autopilot.py`): rules that took over in the middle
  of a war (a model is gone, the dead hand) sent a fleet to a better sea in the same step, and 30 MIRVs stayed on
  board while they counted as fired.
- **What a model writes is no longer taken for something else** (`resolver.py`, `tooling.py`, `toolbox.py`,
  `doctrine.py`): a target that is not on the board is refused and not taken for the city whose name is most like
  it (`strike(["India"])` fired at Indianapolis, "not Moscow" at Moscow); `release="none"` is asked back and no
  longer counts as left out; an order that the game refuses leaves the unit to the rules.
- **Claude as the commander** (`player/claude.py`, `player/orders.py`): `defcon-player --profile commander` with a key
  for Claude. One question at a time with the picture that the last answer asked for, and an answer that the
  service itself holds to a form: one form for all questions of a match, because a new one has to be compiled
  first and starts the cache anew. A service without forms, or without time for one, is asked without. An answer
  that is not complete never counts as an order, and is paid for. A gateway that answers in the service's place is
  no model that is ready; a sign-in that another program has renewed goes on with the new token; a closed window
  ends the program also while Claude thinks; Opus 4.6 and Sonnet 4.6 take `--effort`. Tried on the real game with a
  strict stand-in for the service, twice: 37 questions without and 19 with pictures, none refused. NOT tried: a
  real key. `tests/unit/test_claude_commander.py`, `tests/unit/test_harden_claude_sign_in.py`.
- **`defcon client stop` ends a client that hangs** (`launcher.py`, `cli.py`): one that did not answer within five
  seconds was in no list, so "No client is running" was said while two were. Now the list says "no answer in 5 s".
  `tests/unit/test_harden_clients.py`.
- **A match that had to stand still does so also if the first word is lost** (`pace.py`): what the game has not heard
  about its speed is said again. `tests/unit/test_pace.py`.
- **Keys** (`player/journal.py`): a key with a quote or a backslash in it stayed in log and transcript, and a key
  of digits alone broke the transcript and ended the match. Keys are now taken out of a record's texts before
  they become JSON.
- **The talk of a whole match can be read again** (`board.py`, `toolbox.py`, `mcp_server.py`): the game keeps 2,000
  events, a war fills them in minutes, and every promise of the peace was gone from `chat()`. The board keeps the
  lines of the chat by themselves now, and `chat(to="t1")` without a text shows the talk with one player alone.
- **Instructions that fit the window of the model, by rule** (`player/brain.py`): before every conversation the
  full player reckons instructions, tools and room for a report against what the server holds, and leaves out, in
  this order, the advice how to play well, then gives the rules in short, then cuts what is said about the tools to
  its first sentence; if even that leaves no room, the commander takes the seat and the log says why. Tonight's
  texts had outgrown a window of 7,000 tokens together, and the player gave up without a word.
- **Language models at your table** (`player/persona.py`, `player/voice.py`, `player/table.py`, `player/brain.py`,
  `player/commander.py`, `player/main.py`; the command `defcon-table` with `defcon-table.bat`; the guide is
  [docs/TABLE.md](docs/TABLE.md)). The autonomous player is told plainly what it is: a language
  model in a seat of this game, among people, other models and scripts, which may bluff and never passes for a
  person; with a character in your own words (`--system-prompt`, `--knows`). It talks with everybody in the chat
  within seconds while it plays: a talking half beside the playing half, the same model by default, with one
  ledger of who promised what and how far to believe him. It chooses for every line whether all read it, its
  allies or one player, and it may say nothing. It commands the built-in rules as its staff and can still order
  any single unit. Several models with a key each sit at one table with people:
  `defcon-table claude openai qwen3.5:9b@ollama --people 1`; `--riddle` tells no model which of the others
  are models. Where a line would take more than 15 seconds (a small model on a processor) there is no talking half
  and the commander speaks with its answers; the dead hand keeps still while the only server works on a line; a
  promise can go to two players and nothing private is repeated to all. Tried on the real game with three clients
  and scripted models (greetings in the lobby, private truces answered in private within two seconds, a broken
  truce struck back by the rules). NOT tried: a real key, and a real model talking in a real match.
- **The reports know what a table of talkers lives by** (`report.py`, `board.py`). What an ally has and where, how many
  nuclear weapons he has left, what he fires at and when it lands, and that his submarines are shown to nobody; with
  whom you have a ceasefire, and when it has ended because an alliance changed ("CEASEFIRE OVER with t3: your units
  fire there again"); and "246 missiles of t3 dissolved in the air all at once: a ceasefire does that" instead of
  "destroyed by somebody". Three of four models at the first table had seen their partner's silos only in a picture.
- **Numbers that players took for wrong, and rightly** (`report.py`, `board.py`). Missiles that wait with an order are
  still there ("102 missiles (54 with orders)"), the dead do not become fewer when the log forgets their events, and a
  fleet that foreign warships slow down is eleven minutes away and not fifty-three. A missile that was still coming
  vanished from the board when nobody looked for a minute: now 193 of 193 looks agree with the game, 189 before. One
  whole match on the engine was held against the raw state, 455 of 455 weapon counts right.
- **Foreign ships are fleets with a course, and the map of letters can be read** (`eyes.py`, `worldmap.py`). "Round
  Tropical Atlantic 3N 24W, sailing north-west: battleships e88 e90, ..." for 24 positions; degrees at the edges of
  the map, and until everything is placed it shows where you can build and where your fleets can start.
- **A table of talkers** (`toolbox.py`, `mcp_server.py`, `texts/rules.md`, `texts/strategy.md`). Until tonight
  the tools had only met computer players, which never answer. In the first match of four language models at one
  table, nobody could hear anybody in the lobby. Now: `chat` takes a line to all, to the allies or to one player
  ("t1"), also in the lobby; every line that a model reads says who else has read it ("t1 Envoy to you alone",
  "to the alliance", "to all"); `chat()` without words shows the whole conversation again; whoever waits is woken
  at once when somebody speaks, and a line that arrives while a model gives orders comes with the next answer of
  whatever tool, once. The first report says who at the table can talk and who is a script. `set_speed` has
  `while_thinking`: at a table of models each asks for a slow clock while it thinks and a fast one while it waits,
  so the match hurries when nobody thinks. The prompt `play_match` takes `others` (people or models that join) and
  a character in your own words. Rules and strategy are shorter (11,100 characters together, held by a test), so
  that they still fit a model with a window of 7,000 tokens.
- **What a ceasefire costs, measured on the engine** (`docs/AGENT_API_OBSERVED.md`, `ENGINE_NOTES.md`, and said by
  the rules, the tool and its answer): whoever keeps a ceasefire does not defend against the one who breaks it.
  With a ceasefire in force our silos shot down 0 of 8 missiles of the other side, twice; without it 5 and 6 of 8.
  Ships the same: all sunk, nothing destroyed. And a change of alliance wipes ceasefires without an event: whoever
  joins or leaves loses all of his. **engine**
- **The camera behind it: a look from anywhere at a match that is still being played** (`cinema.py`: `recording_of`, `glance_cost`,
  `glance`, `vantage`). The live `screenshot` of the engine looks straight down at a place. The film renderer can
  stand anywhere, but only in a recording; the game writes the recording of a running match anew every 30 seconds,
  and it can be filmed while it grows. So a model can stand where it wants: over a place, above a pole, from one
  place towards another or towards a direction, out to sea, behind a missile, at the height of an aircraft, a
  satellite or from space, and in steps like arrow keys ("right 30, closer"). With `eyes N` the picture shows what
  that seat itself sees and no more. It is 0 to 30 real seconds old and costs 2 to 17 processor seconds for three
  sides up to game minute 62, 37 for six sides at minute 60, because the game plays the match again from its
  beginning each time. **engine**: the same camera in the live
  `screenshot` would make it instant.
- **`defcon replays`** (`replays.py`, `cli.py`): `list` shows the matches that were recorded (who played, how long,
  how it ended, whether the file is whole), `verify` plays one again in a client and compares. Recordings of our
  own clients are found where the launcher has them written (`cinema.py`; an album of a match that the package
  itself started got no film before). The clock of a recording counts people who are silent too (`tape.py`).
- **The commander says where it wants to look with its next question** (`player/commander.py`, `player/brief.py`,
  option `--look auto|on|off` of `defcon-player`). Its form has a field for it: a land, a city or the way between
  two lands, the flat map or the globe, how close, one layer. The picture that comes with the next question is the
  one it asked for. Whether a small model is helped or harmed by the choice, and whether the globe changes what it
  orders, is being measured on a second machine (`dev/bench/handover/look-and-globe.md`).
- **Rules** (`autopilot.py`, `salvo.py`, `doctrine.py`): `first` means before the others and not instead of them
  (for a city, a building, a team and for the dead hand); `doomsday=at_once` really empties that magazine, in ten
  seconds; `fleets=between` and `fleets=home` name their places in numbers; `bombers=ships` sends a bomber at every
  ship in reach; late in a won match the silos no longer stand idle outside their own defence; a salvo counts
  everybody who lives within two degrees of a target, our own people against it. `fleets=home` now hunts
  submarines in the waters where the computer players were seen to wait in recordings: it sinks a few and gains
  nothing (0, +11, -11, +3, +3 points on five deals), because four submarines that are left kill as many as twelve.
  The default stays `between`.
- **A seat that two calls use at once** (`cockpit.py`, `mcp_server.py`): a `wait` has a connection of its own, so
  that another tool's answer can no longer be taken for its own. Ten findings of the doctor are mended
  (`doctor.py`).
- **The command line names its own commands the way they must be typed on this computer** (`cli.py`, with
  `launcher.as_typed`). On Windows, in the folder of the game, the bare word `defcon` starts the game: every
  answer, hint and error for a person now says `ai\defcon ...` there. What a program reads as JSON is unchanged.
  `defcon client` lists who plays in each client ("played by"). `tests/recorded/test_cli_wording.py`.
- **`install.bat`** upgrades pip where a Python 3.10.0 to 3.10.2 needs it, and says when the folder of the game
  lies too deep for Windows (paths over 259 characters), with where to move it. Unpack the game near the top of a
  drive, for example `C:\DEFCON`.
- **The recorded tests hold on tapes that are recorded anew** (`tests/recorded`, `tests/defcon_testkit`): after
  `python -m defcon_testkit.record all` on an unchanged engine, 1,029 pass and none fails (27 failed before). A
  test that knows one match by heart says so (`@knows("match")`) and is skipped then. The stand-ins forget events
  as the game does (it keeps 2,000). Golden texts are written anew with `python -m defcon_testkit.golden --write`,
  which also works in the shells of Windows. The whole offline suite: 4,827 passed.
- **Engine notes** (`ENGINE_NOTES.md`): a wish for a call that lets the game's own computer player hold a seat
  that a program has, and take it back.
- **A sixth album**: "Two commanders" (87 pages): the same chair twice, a small model at home and a large one at
  the tool server, with what a commander has to know and no text had told it.
- **What the hunt for gaps in the tests found, and what is mended of it** (`client.py`, `launcher.py`, `session.py`,
  `places.py`, `pace.py`, `arena.py` and the modules of the album; the full list with what is still open:
  `dev/mutations/RESULTS.md`).
  *In the lobby:* whoever asks for a territory that somebody else has keeps his own, a second territory stays where a
  team can have two, and a match that opens too late is left again. *Clients:* a start that is broken off with Ctrl+C
  leaves no client behind; our own command `defcon` is not taken for the game that has the same name; `~` works in
  `DEFCON_AI_HOME` and `DEFCON_REPLAYS`; an old client that is stopped does not take the entry and the seat of a new
  one with it; whoever gets no client hears why, and who plays in it. *Places:* "waters off South America" is not South
  Africa any more, "South Pacific Ocean", "Anchorage, USA", "40.7N -74E" and "48,2N 9,1E" are understood. *Pace:* a match
  that stood still for a model goes on even if the word for it got lost. *The arena:* `defcon autopilot` can be a player
  of it, one more order leaves a calm player calm, a guest that leaves is told of, results after a line that was cut off
  are kept, `--like` takes over the speed, players of one match have logs of their own, and what a player has started
  ends with its match. *Albums:* orders are in force from when they were given, what somebody said stands in the chapter
  of its time, and beside the answer of a model stands what the rules made of it. Old prints stay until there are new
  ones, no picture is taken of a moment after the end, the match runs on as fast as its player wanted it after a
  picture, `--log` takes the orders of the match that is printed and not of all in the file, and two matches of the
  same minute have two albums.

NOT in this zip: a dead hand that outlives the program of its commander (half built: `dev/in-flight/keeper.patch`);
see `dev/in-flight/README.md` for what else was in flight.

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
- **With a key of OpenAI, Google, DeepSeek, OpenRouter or Mistral the player with all tools would have broken off at its second request** (`player/chat_completions.py`, `player/responses.py`). Models
  that think want their thoughts back, each service under another name, and refuse a conversation in which they are missing. We sent back what was said and nothing else. Now what comes with an
  answer goes back with it: `extra_content` of Google's calls, `reasoning_content` of DeepSeek, `reasoning_details` of OpenRouter. OpenAI takes tools and thinking together only in its newer
  interface, so its models are asked at `/v1/responses`, without anything being stored there. Mistral gets a word of the model between a tool and the user, and its answers may come in parts. Besides:
  a limit of 400 tokens for a line of talk also held the thoughts, which nobody sees; schemas had limits of length that OpenAI refuses; thoughts were missing from what xAI and Google had to be paid
  for; a key without money looked like a service that is busy; and at home, a model that thought for long looked like a server that cuts the conversation, so that every turn began a new one.
  `tests/unit/strict_services.py` plays the five services as strictly as their documentation says they are (the old client fails 17 of 22 tests there). **None of this was tried with a real key.**

## New

- **What a deal is worth in this game** (`texts/table.md`, `guide.py`, `player/persona.py`, `player/brain.py`, `player/voice.py`, `mcp_server.py`). The whole table in the instructions of every model that holds enough
  (all services do, and servers at home from 60,000 tokens on) and has somebody to talk with: who hears what, what alliances and ceasefires do in this engine and what they do not, that whoever keeps a ceasefire has no
  defence against the one who breaks it, when a word counts and when it is broken, whom to believe, that silence is a move, and that other models think of the same things in the same minute. It is taken from what the engine
  was seen to do and from the first match of four models at one table. MCP clients read it as `defcon://table`. A voice at a server at home gets two sentences of it. A new character, `loyal`, keeps its word: where all are
  told that they may break it, nobody can be believed. `defcon-table` gives it to the third model. `tests/unit/test_player_persona.py`, `tests/unit/test_talking_player.py`.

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
  own: `defcon-table claude openai google qwen3.5:9b@ollama`, or a file that says more. The name of a service is enough, `player/services.py` knows its usual model of December 2026, what that costs, and
  what it is called at a table. **Before anything is started every model is asked one small question**, because only an answer shows that its key is accepted, its account has money and its name is right:
  a wrong key is asked for again, and in place of a name that is gone the service's newest ones are offered. **Nobody has to stop because of one of them**: when a player ends before its time the
  built-in rules take its seat, and the chat says so; when a service is away they play until it is back, and the terminal says that. `--dead-hand` arms the dead hand of every model and tells all of
  them. `docs/TABLE.md`, `tests/unit/test_table.py`, `tests/unit/test_table_whole.py`.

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
- **What the dead hand's first match with a model above it taught** (`board.py`, `autopilot.py`, `cockpit.py`, `cli.py`,
  `player/commander.py`). Russia, six sides, the fire held, the hand armed, and Qwen 3.5 4B as commander. Twenty minutes
  in, at DEFCON 2, Russia's own defence shot down a fighter half a degree from Nizhny Novgorod. In this game whatever
  is shot down explodes, and the explosion killed 100,000 people there (**engine**). The dead hand took that for a
  nuclear hit, the model was asked, and its answer "Do not fire yet" came 18 game seconds (3.6 real ones) after the
  hand had struck, four minutes and 24 seconds before the first missile could leave. The player threw it away as a
  repetition of "hold" and told the model that the hand had "fired"; at DEFCON 1, 410 missiles left for five countries
  that had fired nothing, and the strike that nobody ordered won the match 613 to 77. Three things are different now.
  An explosion is no nuclear hit: the board answers which of the two a hit was (`Board.nuclear`), and the hand's clock
  starts only with a nuclear one, never before DEFCON 1. A commander who is answering is there: the hand waits for a
  model whose server is working on its answer, and strikes for one whose server is down or silent. And whoever is
  heard after the hand has struck is back in command: his own orders from before the strike are in force again, what
  has not left is taken back, and he is told what has left (`Autopilot.back`, `Cockpit.heard`, and for a person
  `defcon orders`); `release=at_once` lets the strike go on. The same question, put to the real model again six times
  in each form, stopped the strike once when the model was only told that it could, and six times when its own orders
  were in force again. The recording, the journal and the account are with the evidence
  (`runs/qwen/perimeter/FACTS.txt`); the second edition of the album "Black Saturday" tells it in pictures.
  `tests/recorded/test_blasts.py`, `tests/unit/test_logbook.py`, `tests/unit/test_cli_autopilot.py`,
  `tests/unit/test_small_commander.py`.
- **A model on your own computer commands, and the rules carry it out** (`player/commander.py`, `brief.py`, `orders.py`,
  `server.py`, `chat_completions.py`, `brain.py`, `main.py`; guide: `docs/LOCAL_MODELS.md`). The player of 5b sent every
  model ten tools and 7,000 to 10,000 tokens before its first move. With Qwen 3.5 4B behind Ollama as it comes, which
  holds 4,096, that was three refused requests in 70 seconds, and the autopilot played the match. Now the player asks the
  server what it is and what it holds, and a model at home gets a brief of 1,100 to 1,600 tokens and a picture at the
  moments that matter. It answers with one JSON object: which standing orders change, a note to itself, a line for the
  chat. `--profile full` still gives it all tools. Measured in two whole matches on the real engine, with Qwen 3.5 4B on
  four shared processor cores: it won 112 : 94 : 83 against two computer players (24 answers, 50,422 tokens in, 2,531
  out, 77 to 126 seconds each), and as "Perimeter" 613 : 77 against five, after its dead hand had taken a fighter shot
  down over a city for a nuclear attack. It is not better than the rules alone, which win 19 of 28 such matches against
  two. The two matches found fourteen flaws, all mended and held by tests, the worst: its "Do not fire yet", four minutes
  before the first missile could leave, was not passed on. Since then a model that thinks counts as being there, and one
  that comes back has its own orders in force again. Asked the same question that way it stopped the strike six times out
  of six, and only once when it was merely told. `tests/unit/test_small_*.py`, `test_local_*.py`.
- **No key goes where a server points** (`chat_completions.py`): Python follows a redirect with the Authorization header
  still on it. Now a redirect to another address is refused, by name, because the key was not meant for it.
- **The tools for models, after two rounds of models that played with them** (`mcp_server.py`, `toolbox.py`,
  `alarm.py`, `gunnery.py`, `arsenal.py`, `resolver.py`, `session.py`, `texts/`). A model plays by hand as before, or
  commands: `command` gives the standing orders, `autopilot(mode="full")` lets the rules fight by them, and `wait`
  comes back at the turns of the war with a short brief. By hand a won match had taken 417 calls and 328,000 returned
  characters; a script that only gave the usual orders and waited won one with 38 calls and 33,000. `wait` says what
  woke it and lets the rest be: replayed against two recorded matches, the old one comes back 531 and 495 times, the
  new one 122 and 109 times by hand, 28 and 26 times for a commander. Orders that a client sends at the same time take
  turns (some were refused in 2 of 5 runs), and a wait that was given up no longer blocks the next one for 35 s. A
  tool that only asks the game costs no game time. `strike` fires both magazines, MIRVs and doomsday missiles too,
  says where every warhead comes down, and takes hits per target or a number of missiles that go where they kill most.
  The rule by which a MIRV chooses its cities was found by experiment. `place` and `order` put things where they are
  wanted or say how far from there and why: a silo for Belgrade had stood 11 degrees away without a word. Fleets keep
  apart, sail to several places in turn, and are told a time that 22 measured voyages bear out. Matches against three
  to five computer players can be hosted. `texts/rules.md` has a table of every state of every unit that a test holds
  against recorded answers of the engine. `tests/unit/test_tools_*.py`, `tests/recorded/test_seat.py`,
  `tests/live/test_tools_live.py`.
- **The rules fight a different war** (`autopilot.py`, `salvo.py`, `approach.py`, `habits.py`): at DEFCON 1 the
  submarines fire their MIRVs, each at the city or silo where it is worth most together with the nine warheads that it
  spreads. Until then they wait where the nearest of them is as close as possible to all of the enemy's people, and
  they sail from the first minute on. The silos defend until the match waits for their missiles. Against the game's
  own players, missiles also go where those build their silos in nearly every match (`habits.py`, 24 places for each
  territory, learned from 51 matches, never used against people), because a missile hurts every building within two
  degrees of where it comes down. From the arena, same deals, 50 minutes after DEFCON 1: +104 points on 13 deals
  against rules that had the right missile speed and were otherwise those of the zip (95% +70 to +137, better in 13 of
  13). The places are a small part of that: they halve what enemy silos get off (58 missiles fewer per match, 7
  deals), and that is +2 points (95% -8 to +12). Tried and left out: sparing a computer player's people until his
  silos are gone, silos before people, all silos firing at once. `tests/unit/test_salvo.py`, `test_approach.py`,
  `tests/recorded/test_orders_in_force.py`.
- **The board answers what a commander asks, and the reports claim no more than it has seen** (`board.py`, `report.py`).
  What comes down where, when, and how sure that is (`attacks`), who has killed whom and who is left (`killed`,
  `people`), what an enemy has let us see (`shown`), what we can still fire (`stocks`, both magazines: a report had said
  "you are out of nuclear weapons" over 60 doomsday missiles and 80 MIRVs). Of an enemy's MIRV the report names our
  cities that its nine other warheads will hit, before it splits: right for all five that were recorded from the
  victim's seat. Three models had missed the rest: which silos fire and what is on the way to each, submarines that are
  launching, fleets that lie still, the nearest enemy ship, and where one MIRV after the other kills most.
- **A hit on a city is not always a nuclear weapon** (`Board.nuclear`, `Board.blast`, `tests/recorded/test_blasts.py`).
  What is shot down explodes and kills up to 15 in 100 of a city, and the game sends the same event for it: a dead hand
  struck in DEFCON 2 after a fighter had come down near Nizhny Novgorod. Over 2,542 hits in twelve matches, asked from
  every recorded seat: 5,256 of 5,258 nuclear hits and 30 of 34 explosions right, the others "unknown", none wrong.
- **The client keeps what the game says** (`client.py`, `models.py`): every order returns an `Answer` with the warning,
  the flight time and the time to launch, `give` one for each of many. An event that comes in while the past is fetched
  is not lost any more, and whoever waits for events hears when the game is gone for good.
- **`defcon-arena`** (`arena.py`): many real matches at once, same seats and seeds, and what they say about a player:
  the judge of every change to the autopilot and of every doctrine (`--pilot "a=autopilot:release=when_attacked"`).

- **`defcon-album`** (`album.py`, `storybook.py`, `photographer.py`, `cinema.py`, `darkroom.py`, `dispatches.py`,
  `tape.py`; standard library only): a picture book of a match. `defcon-album watch HOST:PORT` joins a match as a
  spectator and keeps a diary of all sides with pictures at the moments that matter; `defcon-album print FILE.dcrec`
  makes the book from a recording alone, with the logbook of a seat beside it (`--log`) if the orders in force shall
  stand under the pictures; `defcon-album war --ai N --order ...` hosts, plays and photographs a match in one command.
  The large pictures come from the game's film camera (**engine**: `DEFCON_FILM`), which draws a recorded match
  afterwards from any viewpoint, so a moment can be shown that nobody was looking at when it happened: the second in
  which a fighter was shot down over a city, from the south east, with the silo that fired on the horizon. A `.dcrec`
  file is read without the game (`tape.py`). Captions are taken from the events and counted against the game's own
  numbers; nothing in them is guessed (a launcher is named only where the recording names it). Four books were made
  with it and are in `albums/` of the repository. `tests/unit/test_album_*.py`.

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
- **The doctor's advice can be followed** (`doctor.py`): the entry that `defcon doctor --mcp` prints no longer switches
  the pictures off (it named the client without graphics beside the game, and Claude Desktop then got no picture from
  `look`), and no advice names a package on an index: there is no project of this name on PyPI, so `pip install
  'defcon-ai[mcp]'` failed, and whoever registered the name would have had his code installed by everybody who
  followed it. `doctor.how_to_install` names the folder, or `install.bat` on Windows. Found with a Windows Python.
- **Windows, run for the first time** (`install.bat`, `defcon*.bat`, `launcher.py`, `README.md`). `ai\install.bat`,
  double-clicked, finds a Python (3.10 or later), makes a private environment in `ai\.venv`, installs the package with
  its extras and has the doctor look at it. Without Python, internet, write access, or a part that exists for this
  Python, it says so in plain words and installs what can be had. `ai\defcon`, `ai\defcon-player`, `ai\defcon-mcp`,
  `ai\defcon-album` and `ai\defcon-arena` run in it from any folder. Never the bare word: in the folder of the game
  the Command Prompt takes `defcon` for `Defcon.exe` (`launcher.typed()` says what to type).
- **A game client has one seat, and the launcher knows whose** (`launcher.py`: `sit`, `stand_up`, `sitter`, `whose`).
  A second chat landed in the match of the first and could end it, and whoever answered at a port was taken for the
  client just started. Now a program gets a free client of ours, or the game with its window open, whose match it
  cannot end, or one of its own. `stop` refuses while another program plays there. A seat is taken under a lock:
  without it, two programs got the same one in 190 of 300 rounds under Windows. A client that was started for a
  program ends with it, on Windows also when the console window is closed.
- **What programs play is recorded in `replays` of the package's own folder**, no longer in the player's war archive,
  which holds the last fifty. - Tried with real Windows Pythons (3.10, 3.12, 3.13, 3.14, 3.15) inside Wine 9 on Linux:
  the offline suite of that day on all five without a failure of the package, a whole match, MCP over stdio and HTTP.
  That proves processes, paths, locks and batch files. It does not prove SmartScreen, the firewall, virus scanners,
  long paths or the look of the console. `tests/unit/test_windows_*.py`, `tests/recorded/test_seats.py`.
- **Tool calls of small models are understood when only their shape is wrong** (`tooling.py`). They write a list as a
  text, `silos` for `silo`, "null" for nothing, `[10, 50]` for a place or a number one too high, and every refusal
  cost them a whole turn. What leaves no doubt is now understood: packed JSON, lists as text, plurals and common
  synonyms, numbers in words, names written otherwise. What can be read in two ways is still refused, in one sentence
  that says what was sent and what is possible. What is done otherwise than written is said before the tool's answer:
  a number out of range is cut to it, a parameter that does not exist is left out. But nothing never becomes
  something: 0 missiles are refused. Of the 41 calls that the review had tried on the real engine 8 worked before, 28
  now. The other 13 break a rule of the game or are refused on purpose, but for two: "Europe" (known since, see below)
  and a `functions.` before a tool's name. `tests/unit/test_harden_tooling.py`, `tests/unit/test_tooling.py`.
- **A name leads to the right place or is refused, never to another place without a word** (`places.py`). "South
  America" was South Africa, "Southern Asia", as our own briefing says, was Southern Russia, "UK" was Ukraine.
  `find_place` now knows the six territories (none before), 176 of the 209 countries on the game's list (64 before)
  and other common names, and understands "St. Petersburg", "the coast of Norway" and "Birmingham, UK". What can be
  two places is refused with both. Of 154 probe names 75 were right before, 151 now; 12 led somewhere else before,
  none now. Every city with its country, in all choices of three territories: 1,168 of 2,950 were refused although
  they were there, now none. Buildings no longer stand in the sea either: `region_name` is told what is there and need
  not ask the coarse map. 35 of 298 buildings on the tapes had been named after water ("radar at Denmark Strait", in
  Iceland), now none. `tests/unit/test_harden_places.py`, `tests/recorded/test_names.py`.
- **While Claude plays nobody sleeps, and nothing is paid for unseen** (`player/claude.py`, `player/budget.py`, a few
  lines in `player/brain.py` and `model.py`). When Anthropic's service was busy its SDK slept for as long as it was
  told, 45 s measured, and nobody played; `--turn-timeout` counted twice; an answer that ended for an unknown reason
  cost the whole conversation. Now the autopilot takes over at once, the service is asked again when it wants to be,
  the time that is given is the whole time, and only complete answers stay in the conversation. Every attempt is
  counted at the price of its model, also one that was declined or broke off: a declined turn showed $0.007 where
  $0.077 was due, now $0.076. Cache reads of Fable 5.1 cost $0.25, not $1.00. Measured on the real engine against a
  stand-in for the service: there was no key, so the real one has not been tried. `tests/unit/test_harden_claude.py`,
  `tests/unit/test_harden_budget.py`.
- **The long name of a local model is no key, and many more keys are recognized** (`player/keys.py`). `defcon-player
  --model` refused every name of 40 letters, digits and hyphens, which is usual for local models, with no way round
  it. And a key of Mistral, Azure, Fireworks, Amazon or a new one of Google passed as the name of a model, was sent
  along and shown. A key now is what begins as its provider has them begin, or a long stretch that is not made of
  words and of codes such as 30B or Q4_K_M, or what a variable for keys holds (`--model $MY_KEY`). Of 179 names as
  they are really written 13 were taken for keys, now none. Of 39 formats of keys 15 were never recognized; now all
  are, but for one or two in a thousand of the keys that people make for their own servers, and 2% of these if they
  have only small letters and digits. `tests/unit/test_harden_keys.py` (the keys in it are made by chance when it
  runs, none is written there).
- **A game client that dies is replaced, and a match does not stand still for a program that has gone** (`cockpit.py`,
  `pace.py`). When the client that `defcon-mcp` had started crashed, every tool call waited 26 s and failed with the
  advice to start a client, until the server itself was started anew. Now the wait that is running ends in that very
  moment with one sentence (the client has ended, the match is gone with it, host or join another), orders and reports
  are refused with it, and the next match gets a new client: seen on the real engine, 4 s after the client was killed.
  Only a client that was named with `--api` stays an error, as nobody but its owner can bring it back. And a server that
  ended while the match stood still for its model left it so for ever: the next one had its orders refused ("The game is
  paused"), or said that the rules play while nothing moved. Now a seat that is given up lets the match go on at 1x, and
  whoever finds it standing still, also after a `kill -9`, lifts the pause himself. `tests/unit/test_harden_seat.py`.
- **Every Python from 3.10 to 3.15, on Linux and with the Pythons for Windows** (`launcher.py`, `cli.py`,
  `mcp_server.py`, `player/chat_completions.py`, `arena.py`, `dev/pythons/`). Everything had been tried on 3.13 only.
  On a second machine the offline suite was run on the newest release of each version, with and without the extras,
  three times in different orders: one test failed on 3.10, and six more differences were found that no test showed:
  `defcon-mcp` was kept from 3.10 for no good reason, an answer 308 of a model server was an error there, what the
  commands print into a file was in the code page of Windows before 3.15, an option between two words of a command
  was refused on some versions, and on Windows none of the tests in `tests/unit` ran at all. All are mended;
  `dev/pythons/RESULTS.md` has the tables before and after, `python3 dev/pythons/run.py` repeats them.
  `tests/unit/test_every_python.py`.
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

- `tests/unit/` and `tests/recorded/`: about 4,800 tests that need no game and run in about three minutes:
  `python -m pytest tests/unit tests/recorded`. The recorded ones play back tapes of real matches of the 5b engine
  (`tests/defcon_testkit/`: the tapes, stand-ins that answer from them, one of which accepts every order as the game
  would, and the recorder that makes new ones with `python -m defcon_testkit.record <name>`), and compare whole
  sessions of tool calls and shell commands with golden texts (`DEFCON_TEST_UPDATE=1` lets them follow a change that
  is meant; read the difference then, it is a review). Known defects are marked as strict expected failures, so a fix
  has to flip its mark.
- What the tests did not notice was looked for on purpose. On a second machine the new code was changed one small
  mistake at a time (a comparison turned round, a boundary moved, a branch removed), and the suite was run on each:
  of the first 149 such mistakes in the standing orders, the rules, the seat and the logbook, 79 went unnoticed. A
  test was written for each, and real defects turned up on the way; the five in the seat and the logbook are mended
  here (a match whose line in the logbook could not be written once had none for ever; a destroyed target that had
  been named stood in the way of every later order; `leave` that was refused ended the watch). A hole of another
  kind cost a day: `defcon strike` passed its words to the tool by position, the tool got a new parameter in the
  middle, and no strike from a shell worked, while the recorded shell session only struck before DEFCON 1, where a
  strike is refused anyway. `tests/recorded/test_cli_strike.py` fires eleven at the first second of DEFCON 1.
- `tests/live/`: against a real game client, which the tests start themselves (`defcon-headless`, found the way
  `defcon client start` finds it) and skip where there is none.
- `pyproject.toml`: `pythonpath = ["tests"]` and the marker `live`.
