# defcon-ai: play DEFCON from a shell, from any MCP client, or let a language model play it

Four commands around the game. All of them take an ordinary seat in an ordinary match: the other players see one more
player, who sees only what a human in that seat would see and can do only what a human could do.

| command | what it is for |
|---|---|
| `defcon` | You play from a shell, or a script does. Every command takes `--json`. |
| `defcon-mcp` | An MCP server. Claude Desktop, Claude Code or any other MCP client plays, or helps you play. |
| `defcon-player` | A language model plays on its own, with your own key or on your own computer. You can talk with it in the chat of the game while it tries to beat you. |
| `defcon-table` | Several language models and people at one table, each model with its own key: [docs/AT_ONE_TABLE.md](docs/AT_ONE_TABLE.md). |

They talk to a **game client**: the game itself without a window, which can also take pictures for models that see,
`defcon-headless` (no window, no sound, no graphics card: for servers), or the game with its window open. The contract
between the two sides is [docs/AGENT_API.md](../../docs/AGENT_API.md).

## Install

**From the package for Windows** (the folder `ai` lies next to `Defcon.exe`): open a terminal in the folder of the game.

```
py -m pip install -e "ai[all]"
py -m defcon_ai doctor
```

`defcon doctor` looks at the computer and says what works: Python and the packages, the two game clients (it starts each once), the
addresses at which friends reach you, and model servers such as Ollama or LM Studio on this computer. It ends with commands that will
work as things are. `py -m defcon_ai ...` is the command `defcon ...`: use that form if Windows does not find `defcon`, which happens
when Python's folder for commands is not on the PATH.

**From the source tree:**

```
pip install -e "tools/ai[all]"        # from the folder of the game. Or: uv pip install -e "tools/ai[all]"
```

`defcon` alone needs nothing but Python 3.10: leave out `[all]`. The extras: `[mcp]` for `defcon-mcp` (the MCP SDK in version 2, which
needs Python 3.11), `[anthropic]` for `defcon-player` with Claude. A model behind an OpenAI-style endpoint needs no extra.

The Windows package has `defcon-headless.exe` next to `Defcon.exe`, and the commands find both there, from the folder of the game or from
any folder inside it. On Linux, `make -C targets/linux` builds the game and `make -C targets/headless` the headless client (that one also
on macOS). The commands find both in the source tree, and the headless client on the `PATH`. They start the game itself (`--no-window`)
where it is there and can draw, and the headless client otherwise. Anywhere else, or to choose yourself:

```
export DEFCON_GAME=/path/to/Defcon.exe              # the game itself: a client with eyes
export DEFCON_HEADLESS=/path/to/defcon-headless     # always this one, without pictures
export DEFCON_EYES=0                                # the headless client, also where the game is found
export DEFCON_DATA=/path/to/the/game                # the folder that has the game's "data" folder in it
```

### Linux and macOS with the package for Windows

Where Wine is installed, the commands run `defcon-headless.exe` and `Defcon.exe` through it by themselves, so the unpacked package is
enough: `defcon client start` from its folder. Both programs are 32-bit, so Wine needs its 32-bit half (Debian and Ubuntu:
`dpkg --add-architecture i386 && apt update && apt install wine wine32:i386`). The headless client needs nothing else. The game itself
needs a display and OpenGL to take pictures: on a server, a virtual one will do (`Xvfb :95 -screen 0 1920x1080x24 &` and
`export DISPLAY=:95`, with Mesa's software renderer and the 32-bit libraries `libgl1:i386 libgl1-mesa-dri:i386 libglx-mesa0:i386
libxrandr2:i386 libxcursor1:i386 libxi6:i386 libxrender1:i386 libxinerama1:i386`). Wine decides how it draws when its first program
starts, so set `DISPLAY` before you start any client, not only the one that draws. `DEFCON_WINE` names another Wine, or switches this
off with `0`. Tried on Ubuntu 24.04 with Wine 9.0: whole matches on both clients, pictures in under a second. Not tried on macOS.

## Five minutes: Claude Code or Claude Desktop

**Claude Code**

```
claude mcp add defcon -- defcon-mcp
```

or put this into `.mcp.json` in your project:

```json
{"mcpServers": {"defcon": {"command": "defcon-mcp"}}}
```

**Claude Desktop**: Settings, Developer, Edit Config, and add the server to `claude_desktop_config.json`. Desktop apps do
not know your shell's `PATH`, so give full paths (`which defcon-mcp` tells the first):

```json
{"mcpServers": {"defcon": {
    "command": "/full/path/to/defcon-mcp",
    "env": {"DEFCON_HEADLESS": "/full/path/to/defcon-headless", "DEFCON_DATA": "/full/path/to/the/game"}
}}}
```

Then say what you want:

> Host a DEFCON match against two computer players, take Europe, and play it.

> Join my friend's match at 100.64.0.7 and play as Russia. Be a polite diplomat who betrays late.

The server starts a game client by itself when none is running, and stops it when the conversation ends. It has
two prompts, "Play a match" and "Explain the situation", and the resources `defcon://rules` and `defcon://strategy`.
To watch, join the same match with the game itself, as a player or as a spectator.

## Five minutes: any other MCP client

The server speaks MCP over standard input and output, which is what clients mean by a "command":

```
command: defcon-mcp        arguments: none        environment: DEFCON_HEADLESS and DEFCON_DATA if needed
```

For clients that connect by URL, serve streamable HTTP:

```
defcon-mcp --http 8765                  # http://127.0.0.1:8765/mcp
DEFCON_MCP_TOKEN=... defcon-mcp --http 0.0.0.0:8765     # other computers must send "Authorization: Bearer ..."
```

The tools, in the order in which a model meets them: `host_match`, `join_match`, `lobby`, `wait`, `situation`, `look`,
`options`, `place`, `order`, `strike`, `diplomacy`, `chat`, `set_speed`, `autopilot`, `leave_match`. A model plays in a
loop: `wait` lets time pass and reports what is new, the model gives orders, and calls `wait` again. A match does not
stop while a model thinks, so the server keeps **reflexes** running: silos go back to defence when missiles come in,
aircraft land before their fuel is gone, and nothing stays unplaced when DEFCON 3 comes. `autopilot(mode="full")` hands
the whole match to built-in rules.

## Five minutes: your own key

```
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
defcon-player --host --ai 2 --territory europe          # Claude against two computer players
defcon-player --join 100.64.0.7 --personality diplomat  # Claude joins your friend's match
```

Claude is reached through Anthropic's own SDK, which finds the sign-in of `ant auth login` or the key in
`ANTHROPIC_API_KEY` by itself. The model is `claude-opus-5-6` unless `--model` says otherwise. It needs an organization
with 30 days of data retention, with zero data retention use `--model claude-opus-5-5`. Should the model decline a
request, the service may let another Claude model answer in its place (Anthropic's server-side fallback, a beta).
`--no-fallback` turns that off.

**Your key stays yours.** It comes from the environment, or from `--ask-key`, which asks at the terminal without
showing what you type. No option takes a key, because a command line can be read by other programs and stays in the
shell's history, and `defcon-player` refuses arguments that look like one. The key is not stored, and the log and the
transcript are searched for it before anything is written. A key for one service is never sent to another: for an
endpoint of your own choosing you name the variable with `--key-env`.

**The budget** is for one match: `--max-cost` in dollars (5 unless you say otherwise) and `--max-tokens`. After every
answer the terminal shows what the turn used and what the match has cost:

```
[00:38:50 D1] USAGE turn: 17.1k in (14.1k cached), 100 out, $0.020 | match: 95.3k in (79.1k cached), 1.1k out, $0.117 in 9 calls | budget: $0.12 of $5.00
```

When the budget is used up, the key is refused or the model declines three times in a row, the built-in autopilot plays
the match to its end. When the model is only away for a while (no network, too many requests) the autopilot plays
meanwhile, the model is asked again after 20 seconds, then 40, and so on, and is told what was done in its name. The
prices are a list in `player/budget.py` from December 2026: `--price IN,OUT` corrects them.

What a match costs is not known yet, because no match has been played with a real key. As an order of magnitude: in
the test match with the scripted model, 94 turns read 2.6 million tokens, nearly all of them from the cache, which at
the list price of `claude-opus-5-6` is about one dollar. A real model writes more and takes fewer turns. A new
conversation is begun every 60,000 tokens (`--context-limit`), and a model that has nothing to do is asked less often.

**The match never waits for the model.** Orders are checked against the game as it is when they arrive, not as it was
when the model began to think. Without other humans in the match you can be kind to a slow model:
`--speed 5 --think-speed 1` plays at speed 5 and drops to real time while the model thinks.

**It knows what it is.** The model is told plainly that it is a large language model with a seat in this game, what it sees and with what it acts, who the
others are as far as anybody knows, and that the game's old computer players follow a script and it does not. It may bluff about the war, but never claims to
be a person. `--personality` takes `sporting`, `general`, `diplomat`, `machine`, `gambler`, `silent`, or a description in your own words, and
`--system-prompt FILE` puts a text of yours before everything else that it is told.

**It has a staff.** The built-in rules work for the model: they build, sail, scout, defend and fight every second, by standing orders that it gives with the tool
`command`. What it orders by hand they leave alone. Nuclear weapons wait for its word, unless it falls silent while its land is hit. `--no-staff` gives it
nothing but reflexes, and `--order release=when_attacked` says what the staff goes by at first.

**You can talk with it.** A second line to the model listens to the chat and answers within seconds, while the first one plays: to all, to its allies, or to you
alone. It bargains, makes and breaks agreements at once, remembers who promised what, and tells the playing side when something was said that matters.
`--talk-model` takes another model for that, such as a faster one. `--no-voice` has it talk only when it is its turn, and `--no-chat` keeps it quiet. What is
said in the chat goes to the service of every model that hears it.

## Several of them, and you

```
defcon-table claude gpt-5@openai qwen3.5:9b@ollama      # opens a match, seats the three, and waits for you
```

Each has its own key, its own character and its own memory, and all of them can talk with you and with each other. People and models can be mixed as you like, up to six.
[docs/AT_ONE_TABLE.md](docs/AT_ONE_TABLE.md) has the rest.

## What a match leaves behind

**The record.** Every match leaves a log that tells what the model saw, what it decided and why, and what came of it,
and a transcript with the same as one JSON object per line (in `~/.local/state/defcon-ai/matches`, on Windows in
`%LOCALAPPDATA%\defcon-ai\matches`, on macOS in `~/Library/Application Support/defcon-ai/matches`, or where `--log`
says). `defcon-player --replay FILE.jsonl` tells a match again.
`--provider replay --transcript FILE.jsonl` lets the recorded answers play once more against a new match.

## Five minutes: a model on your own computer

Any server that speaks OpenAI's chat completions with tool calls will do: Ollama, LM Studio, llama.cpp, vLLM.

```
ollama pull <a model that can call tools>
defcon-player --host --ai 2 --provider openai --base-url http://localhost:11434/v1 --model <its name>
```

| where | `--base-url` | key |
|---|---|---|
| Ollama | `http://localhost:11434/v1` | none |
| LM Studio | `http://localhost:1234/v1` | none |
| vLLM, llama.cpp | `http://localhost:8000/v1`, `http://localhost:8080/v1` | none |
| OpenRouter | `openrouter`, or `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` |
| OpenAI | `openai`, or `https://api.openai.com/v1` (the default) | `OPENAI_API_KEY` |
| Google, xAI, Mistral, DeepSeek, Groq | `google`, `xai`, `mistral`, `deepseek`, `groq` | `GEMINI_API_KEY`, `XAI_API_KEY`, `MISTRAL_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY` |
| anything else | its address | `--key-env NAME`, or `--ask-key` |

Good to know for small models: `--effort none` keeps those that think first, like Qwen, from thinking for minutes about every
move. `--context-limit` is the length in tokens after which a new conversation is begun, with
the full situation and the model's own plan (12000 for these endpoints unless you say otherwise: set it below the
context length that your server was started with). `--eyes off` if the model cannot see. Without it the first picture is
simply tried, and a model that refuses it gets text from then on. Local models have no price, so the budget is
`--max-tokens` (3,000,000 unless you say otherwise), and `--price 0,0` is not needed.

## From a shell

```
defcon client start                         # starts a game client in the background (--eyes, --no-eyes to choose which)
defcon host --ai 2 --territory europe --ready
defcon status                               # the clock, DEFCON, the scores
defcon report                               # the situation the way language models get it
defcon map europe                           # a map of letters
defcon place silo 6                         # the game picks good spots
defcon place fleet 2 --ships battleship,carrier,sub --near "Norwegian Sea"
defcon targets u57                          # what one unit can reach, with the game's own odds
defcon launch Moscow c31 --count 3          # at DEFCON 1
defcon watch                                # events as they happen
defcon look --out war.png                   # a picture of what your seat sees
defcon autopilot                            # let the rules play
```

`defcon --help` lists everything. With `--json` every command prints one JSON value, errors go to standard error as
`{"error": {"code", "message"}}`, and the exit code is 0, 1 (refused or failed), 2 (wrong usage) or 3 (no game client).

## What a model is told

A model has no map in its head, so the tools give it names instead of coordinates, the game's own numbers instead of
geometry, and only what changed. The first report of a match has every city with a short name. After that a report
looks like this:

```
Only what changed. Anything that is not mentioned is as before.
SITUATION at 00:32:36 (1957 s) DEFCON 1 | speed 5x
SCORE you 0 (100M of 100M alive) | t1 NORAD 0 (100M) | t2 Red Star 0 (100M)
INCOMING MISSILES, first impact first
  c1 London: 3 from t1 in 212 to 240 s
NOT FIRED YET 0 of 6 silos in launch mode (0 of 120 missiles); 12 subs with 120 missiles; 44 bombers with nukes on the ground
BEST TARGETS for missiles (people alive, flight time from your nearest shooter, yours on the way)
  c25 New York 18.6M of t1, 195 s, 3 on the way
```

Its layout is always the same, and the system prompt (the rules, a strategy guide, the character) never changes within a
match, so that providers can cache what a model has read already.

Sizes, measured in a whole match against two computer players in the real headless client (94 turns, 2 hours 12 minutes
of game time, a turn about every 80 game seconds), before the model had a staff and a voice: with them the system prompt has about 1,100 tokens more, the tools as many, and
every answer in the chat reads 1,300 to 1,800 besides. Tokens are estimated at three characters each, because counting them
exactly needs a key. A real model reports the exact numbers with every answer, and the log shows them.

| what | characters | tokens, about |
|---|---|---|
| system prompt: how a turn works, the character, rules, strategy (once, cached) | 9,700 | 3,200 |
| descriptions of the tools (once, cached) | 8,200 | 2,800 |
| first report: all cities, teams, the situation | 2,800 | 930 |
| news in the early game (DEFCON 5 and 4), median and largest | 470 and 1,900 | 160 and 640 |
| news in the middle game (DEFCON 3 and 2) | 1,430 and 2,200 | 480 and 730 |
| news in the late game (DEFCON 1) | 1,220 and 3,900 | 410 and 1,300 |
| the full situation late in the match, when a new conversation begins | 4,650 | 1,550 |
| a picture: the map, 1456 by 728, or the globe, 1280 by 800 | | 1,352 or 1,334 |

## Eyes

Models that can see get pictures: `defcon look --out war.png`, the tool `look` of the MCP server and of the player, and a
picture of the map with every fourth report of `defcon-player` (`--eyes N`, `--eyes off`). Claude gets pictures as image
blocks, also inside the answer of a tool. OpenAI-style endpoints get them as `image_url` parts, and MCP clients as image
content. A picture costs a model about 1350 tokens, and the budget counts them.

The game draws them (`screenshot` in docs/AGENT_API.md) with its own renderers, for exactly what the seat may see. On top
are the names that orders are given with, each in the colour of its team (`u57` your unit, `f2` your fleet, `e210`
somebody else's unit, `c4` a city), a grid with its degrees at the edges, and who has which colour.

```
defcon look --out war.png                               # the whole world as a flat map, 1456 by 728
defcon look Paris --zoom 4 --layer radar --layer orders # closer, with radar cover and where your orders point
defcon look --view globe --zoom 2                       # the globe, as the players see it
```

The flat map is the default because one picture of it has the whole war in it and its grid is straight. The globe always
hides half of the world, and is the better picture of the Arctic. From zoom 3 on every ship has its name. In the whole
world's view your ships go by their fleet, and what is crowded has only part of its labels: the reports name everything.

A client without graphics answers `no_graphics`. Then, and whenever the model cannot see, `look` gives a map of letters
and the reports stay text. Nothing else changes.

## Tests

```
cd tools/ai && pip install -e ".[all,test]" && pytest
```

The tests need no key, no network and no game: `tests/mock_game.py` is a small DEFCON that speaks the agent API and
enforces its rules, and `tests/fake_model.py` is a "model" that plays by a script, behind fake servers for Anthropic's
SDK and for OpenAI-style endpoints. Keys that happen to be in the environment are removed before the tests run. The MCP
server is driven by the client of the MCP SDK: in the same process, as a child process, and over HTTP.

To see everything together without spending anything, let the fake model play in the real game. Its count of tokens
takes a real picture for text, so give it no limit:

```
python tests/fake_model.py --port 8399 &
ANTHROPIC_BASE_URL=http://127.0.0.1:8399 ANTHROPIC_API_KEY=not-a-key defcon-player --host --ai 2 --max-tokens 0 --keep-pictures
```

## What is where

| | |
|---|---|
| `client.py`, `models.py` | every method of the agent API, typed, with events, reconnecting and timeouts |
| `board.py`, `report.py`, `places.py` | what our side knows, the reports, and names for places |
| `toolbox.py`, `tooling.py` | the tools, described once for all models and for MCP |
| `autopilot.py`, `cockpit.py` | reflexes, the rule-based player, and the seat that both servers sit in |
| `eyes.py` | pictures, their cost, and the map of letters |
| `cli.py`, `launcher.py`, `session.py` | `defcon`, starting the game client, getting into a match |
| `mcp_server.py` | `defcon-mcp` |
| `player/` | `defcon-player`: the loop, the voice in the chat, Claude, OpenAI-style endpoints, budget, keys, character, log and transcript. `defcon-table`: `player/table.py` |
| `texts/` | the rules and the strategy guide that models read |
