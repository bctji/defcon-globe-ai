# defcon-ai: programs and language models play DEFCON

DEFCON is a strategy game about nuclear war, played here on a globe. Its engine lets a program take an ordinary seat in an
ordinary match: the other players see one more player, who sees only what a human in that seat would see and can do only
what a human could do. These commands sit down there:

| command | what it is for |
|---|---|
| `defcon` | You play from a terminal, or a script does. Every command takes `--json`. |
| `defcon-player` | A language model plays on its own: one on your own computer, or Claude with your own key. You can talk with it in the chat of the game while it tries to beat you. |
| `defcon-table` | Several language models and people at one table, each model with its own key: [docs/TABLE.md](docs/TABLE.md). |
| `defcon-mcp` | An MCP server. In Claude Desktop, Claude Code or any other MCP client, a model plays or helps you play. |
| `defcon-album` | Tells a match in pictures. |
| `defcon-arena` | Plays many matches at once and says which way of playing is better. |

**On Windows, write them with `ai\` in front, from the folder of the game: `ai\defcon status`.** The bare word `defcon` starts the game
there. [How to install, and a first match on Windows](#windows-from-the-zip-file-to-a-match).

They talk to a **game client**: the game itself without a window, which can also take pictures for models that see,
`defcon-headless` (no window, no sound, no graphics card: for servers), or the game with its window open. What the two sides
say to each other is written down in [docs/AGENT_API_OBSERVED.md](docs/AGENT_API_OBSERVED.md).

## Who thinks, and who acts

A war of missiles is two jobs. One is to decide: when to strike, whom first, whom to spare, what to hold back. That takes
thought, and a language model or a person is good at it. The other is to carry it out, on dozens of units at once and within
seconds: build, sail, scout, shoot down, fire. Built-in rules are good at that. So the one who thinks gives **standing orders**,
thirteen of them with a few plain words each, and the rules fight under them at their own speed. The thinker may take minutes for
a decision and still command a whole war. Whoever wants to can also do everything by hand.

One of the orders is a **dead hand**. With `dead_hand=armed`, if nuclear weapons have hit your land and nothing has been heard
from you for five minutes of the game, everything that is left is fired at those who did it.

Three ways to try it (how to install comes next):

- **You command.** `defcon autopilot` plays in one terminal. In a second one, `defcon orders release=when_attacked first=t2` changes
  its orders while it plays. `defcon orders --words` lists all orders and what each word does.
- **A model on your own computer commands**, with a picture of the map: [below](#a-model-on-your-own-computer).
- **Claude commands, or plays by hand**, in Claude Desktop or Claude Code: [below](#claude-desktop-claude-code-and-other-mcp-clients).
  Say: "Host a DEFCON match against two computer players, take Europe, and command it."

## Windows: from the zip file to a match

The folder `ai` lies next to `Defcon.exe`.

1. Get Python from <https://www.python.org/downloads/> and install it the way it suggests. (3.10 or later. 3.15 was tried.)
2. Double-click **`install.bat`** in the folder `ai`. It takes a minute or two, looks whether everything works, and says what to do
   if not. It changes nothing outside of its folder.
3. Open a terminal in the folder of the game, the one with `Defcon.exe` in it (right click, "Open in Terminal"), and type:

```
ai\defcon doctor
```

The doctor says what works on this computer: Python and its packages, both game clients (it starts each once), the addresses at
which friends reach you, and model servers such as hearth, Ollama or LM Studio. It ends with commands that will work as things are.
To see a match, type these one after the other:

```
ai\defcon client start
ai\defcon host --ai 2 --territory europe --ready
ai\defcon autopilot
```

The built-in rules play Europe against two computer players. In a second terminal in the same folder you can look on and command:

```
ai\defcon map europe
ai\defcon report
ai\defcon orders release=when_attacked first=t1
ai\defcon speed 20
```

Ctrl+C in the first one takes the controls back, and `ai\defcon client stop` ends it all.

**How the commands are written.** The rest of this page says `defcon`, for every system. In the package for Windows, write `ai\` in front:
`ai\defcon`, `ai\defcon-player`, `ai\defcon-mcp`, `ai\defcon-album`, `ai\defcon-arena`. Not the word alone: in the folder of the game the
Command Prompt takes `defcon` for `Defcon.exe` and starts the game, and PowerShell does not know it. Apart from that, both take the same
commands. Only variables are set differently:

| | Command Prompt | PowerShell | Linux, macOS |
|---|---|---|---|
| for this window | `set DEFCON_EYES=0` | `$env:DEFCON_EYES = "0"` | `export DEFCON_EYES=0` |

| what you see | what to do |
|---|---|
| "Windows protected your PC", or a warning about `install.bat` | The same as for the game: "More info", "Run anyway". The files carry no signature that Microsoft knows |
| Windows asks whether defcon-headless or Defcon may use the network | Allow it for private networks if friends shall join. Matches against the computer work without |
| `NOT INSTALLED:` and a part, at the end of `install.bat` | Only that part is missing. Without internet: try again later. With a Python that is brand new: get 3.15 as well, and `ai\install 3.15` |
| "the path of this folder is too long for Windows" | Move the folder of the game nearer to the top of a drive, for example to `C:\DEFCON`, and start `install.bat` there |
| "Terminate batch job (Y/N)?" after Ctrl+C | Either answer ends it |
| "The Python behind these tools was removed or replaced" | Start `install.bat` again |
| You have moved the folder of the game | The commands still work. Start `install.bat` again all the same, and renew the entry for Claude Desktop, which has the old path in it |

To get rid of it, delete `ai\.venv`, and `%LOCALAPPDATA%\defcon-ai` with the logs, transcripts and recordings.

## Other ways to install

**On Windows with a Python of your own**, from the folder of the game:

```
py -m pip install -e "ai[all]"
py -m defcon_ai doctor
```

If pip says that a directory cannot be installed in editable mode, it is too old, like the one that came with Python 3.10.0 to 3.10.2. Then
`py -m pip install --upgrade pip` comes first. The folder with the commands is usually not on the PATH afterwards. Write `py -m defcon_ai`, `py -m defcon_ai.player.main`,
`py -m defcon_ai.mcp_server`, `py -m defcon_ai.album` and `py -m defcon_ai.arena`, which work from any folder.

**On Linux and macOS**, from the unpacked package or from the source tree of the game, where this folder is `tools/ai`:

```
pip install -e "ai[all]"                  # or: pip install -e "tools/ai[all]"
defcon doctor
```

Everything but the extras needs nothing but Python 3.10: leave out `[all]`, and `defcon` and a model on your own computer work all the
same. The extras are `[mcp]` for `defcon-mcp` and `[anthropic]` for `defcon-player` with Claude.

**The game client on Linux and macOS.** In the source tree, `make -C targets/linux` builds the game and `make -C targets/headless` the headless
client (that one also on macOS), and the commands find both. The programs of the package for Windows run through Wine where that is
installed, by themselves: `defcon client start` from the unpacked folder is enough. Both are 32-bit, so Wine needs its 32-bit half
(Debian and Ubuntu: `dpkg --add-architecture i386 && apt update && apt install wine wine32:i386`). The headless client needs nothing
else. The game itself needs a display and OpenGL to take pictures: on a server, a virtual one will do
(`Xvfb :95 -screen 0 1920x1080x24 &` and `export DISPLAY=:95`, with Mesa's software renderer and the 32-bit libraries `libgl1:i386
libgl1-mesa-dri:i386 libglx-mesa0:i386 libxrandr2:i386 libxcursor1:i386 libxi6:i386 libxrender1:i386 libxinerama1:i386`). Wine decides
how it draws when its first program starts, so set `DISPLAY` before you start any client. Tried on Ubuntu 24.04 with Wine 9.0: whole
matches on both clients, pictures in under a second. Not tried on macOS.

**To choose the programs yourself**, set variables, the way your shell does it:

| variable | what it says |
|---|---|
| `DEFCON_GAME` | the game itself, a client with eyes: the full path of `Defcon.exe` |
| `DEFCON_HEADLESS` | always this headless client, without pictures |
| `DEFCON_EYES=0` | the headless client, also where the game is found |
| `DEFCON_DATA` | the folder that has the game's `data` folder in it |
| `DEFCON_WINE` | another Wine, or `0` for none |

## Which game client is played in

A client has one seat, so one program plays in it at a time. `defcon-player` and `defcon-mcp` look for a client in this order:

1. the one that you name, with `--api 127.0.0.1:5031` or in the variable `DEFCON_API`;
2. one that was started here with `defcon client start` and in which no other program plays;
3. the game with its window open, if you have started it with a port for programs: `.\Defcon.exe --api-port 5030`. A program plays along
   with you there. It cannot leave a match that was there before it came;
4. otherwise they start one of their own, on the next free port, and stop it in the end.

So two chats or two players at once get a client each, and can play against each other: `defcon-player --host --wait-for 1` in one terminal,
`defcon-player --join 127.0.0.1` in another. A client that somebody else has started is left alone unless you name it. `defcon client` lists those
that run here, and who plays in them.

## A model on your own computer

Any server that speaks OpenAI's chat completions will do. No key, no bill, no internet:

```
defcon-player --host --ai 2 --territory europe --provider openai --base-url http://127.0.0.1:8811/v1 --model local
```

Before the match the player asks the server what it is, how long a conversation may be and whether the model sees, and says what it found. If
nobody answers there, it says so and ends without touching a game. A model at home then **commands**: at the moments that matter it gets a short
brief and a picture of the war, and gives standing orders, which the built-in rules carry out second by second. That fits into the smallest
window that servers use. `--profile full` gives a model all the tools instead.

| server | `--base-url` | key |
|---|---|---|
| hearth, llama.cpp | `http://127.0.0.1:8811/v1`, `http://127.0.0.1:8080/v1` | none |
| Ollama | `http://localhost:11434/v1` | none |
| LM Studio | `http://localhost:1234/v1` | none |
| vLLM | `http://localhost:8000/v1` | none |
| OpenRouter | `openrouter`, or `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` |
| OpenAI | `openai`, or `https://api.openai.com/v1` (the default) | `OPENAI_API_KEY` |
| Google, xAI, Mistral, DeepSeek, Groq | `google`, `xai`, `mistral`, `deepseek`, `groq` | `GEMINI_API_KEY`, `XAI_API_KEY`, `MISTRAL_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY` |
| anything else | its address | `--key-env NAME`, or `--ask-key` |

**[docs/LOCAL_MODELS.md](docs/LOCAL_MODELS.md)** says how to set up each server (Ollama needs one setting for more than the commander), what a small
model can do and what it cannot, how large its pictures have to be, and what to do when something goes wrong. A model at home sends no bill, so it
has no token limit. For all others behind this kind of endpoint the budget is `--max-tokens` (3,000,000 unless you say otherwise), or
`--price IN,OUT` with `--max-cost`.

The first whole match of a small model at home (Qwen 3.5 with 4 billion parameters, as commander, on four processor cores without a graphics
card, against two computer players) was won 112 : 94 : 83. That is one match, and the rules alone win two of three.

## Claude Desktop, Claude Code and other MCP clients

`defcon doctor --mcp` prints the entry for this computer, with full paths, because desktop programs do not know your terminal's PATH. On
Windows it looks like this:

```json
{
  "mcpServers": {
    "defcon": {
      "command": "C:\\Users\\you\\DEFCON Globe\\ai\\.venv\\Scripts\\python.exe",
      "args": ["-m", "defcon_ai.mcp_server"],
      "env": {
        "DEFCON_DATA": "C:\\Users\\you\\DEFCON Globe",
        "DEFCON_GAME": "C:\\Users\\you\\DEFCON Globe\\Defcon.exe"
      }
    }
  }
}
```

- **Claude Desktop**: Settings, Developer, Edit Config opens the folder with `claude_desktop_config.json`. Put the entry in. If the file has
  `mcpServers` already, add only the part `"defcon": {...}` to it. Then quit Claude Desktop completely, also next to the clock, and start it again.
- **Claude Code**: put the same into `.mcp.json` in your project, or type this in one line, with the command and the arguments of your entry:
  `claude mcp add defcon -- "C:\Users\you\DEFCON Globe\ai\.venv\Scripts\python.exe" -m defcon_ai.mcp_server`
- **Any other client**: the same command and arguments. The server speaks MCP over standard input and output.

Then say what you want:

> Host a DEFCON match against two computer players, take Europe, and play it.

> Join my friend's match at 100.64.0.7 and play as Russia. Be a polite diplomat who betrays late.

The server starts a game client by itself when there is none to play in, and stops it when the conversation ends. It has two prompts, "Play a
match" and "Explain the situation", and the resources `defcon://rules` and `defcon://strategy`. To watch, join the same match with the game
itself, as a player or as a spectator.

For clients that connect by URL, `defcon-mcp --http 8765` serves streamable HTTP at `http://127.0.0.1:8765/mcp`. To let other computers in,
set the variable `DEFCON_MCP_TOKEN` to a password of your choice and start `defcon-mcp --http 0.0.0.0:8765`. They must send it as
`Authorization: Bearer ...`.

**The tools**, in the order in which a model meets them: `host_match`, `join_match`, `lobby`, `wait`, `situation`, `look`, `options`, `place`, `order`,
`strike`, `diplomacy`, `chat`, `command`, `set_speed`, `autopilot`, `leave_match`. A model plays by hand in a loop: `wait` lets time pass and reports what is
new, the model gives orders, and calls `wait` again. Or it commands: `command` gives standing orders, and `autopilot(mode="full")` lets the rules
fight by them. **Against computer players only, the match stands still while the model thinks.** With other people in it, it never waits: then
**reflexes** keep running, so that silos go back to defence when missiles come in, aircraft land before their fuel is gone, and nothing stays
unplaced when DEFCON 3 comes.

## Claude with your own key

```
defcon-player --host --ai 2 --territory europe          # Claude against two computer players
defcon-player --join 100.64.0.7 --personality diplomat  # Claude joins your friend's match
```

The key comes from the variable `ANTHROPIC_API_KEY`, from the sign-in of `ant auth login`
([the ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)), or from `--ask-key`, which asks at the terminal without
showing what you type. Claude is reached through Anthropic's own SDK. The model is `claude-opus-5-6` unless `--model` says otherwise. It needs an
organization with 30 days of data retention, with zero data retention use `--model claude-opus-5-5`. Should the model decline a request, the
service may let another Claude model answer in its place (Anthropic's server-side fallback, a beta). `--no-fallback` turns that off.

**Your key stays yours.** No option takes a key, because a command line can be read by other programs and stays in the shell's history, and
`defcon-player` refuses arguments that look like one. The key is not stored, and the log and the transcript are searched for it before
anything is written. A key for one service is never sent to another: for an endpoint of your own choosing you name the variable with
`--key-env`.

**The budget** is for one match: `--max-cost` in dollars (5 unless you say otherwise) and `--max-tokens`. After every answer the terminal shows
what the turn used and what the match has cost:

```
[00:38:50 D1] USAGE turn: 17.1k in (14.1k cached), 100 out, $0.020 | match: 95.3k in (79.1k cached), 1.1k out, $0.117 in 9 calls | budget: $0.12 of $5.00
```

When the budget is used up, the key is refused or the model declines three times in a row, the built-in autopilot plays the match to its end.
When the model is only away for a while (no network, too many requests) the autopilot plays meanwhile, the model is asked again after 20
seconds, then 40, and so on, and is told what was done in its name. The prices are a list in `player/budget.py` from December 2026:
`--price IN,OUT` corrects them.

What a match costs is not known yet, because no match has been played with a real key. As an order of magnitude: in the test match with the
scripted model, 94 turns read 2.6 million tokens, nearly all of them from the cache, which at the list price of `claude-opus-5-6` is about one
dollar. A real model writes more and takes fewer turns. A new conversation is begun every 60,000 tokens (`--context-limit`), and a model that has
nothing to do is asked less often.

**Whether the match waits for the model.** With `--host` against computer players it stands still while the model thinks (`--think-speed 1` lets
the war go on in real time meanwhile). With other people in the match it never waits: orders are checked against the game as it is when they
arrive, not as it was when the model began to think.

**It knows what it is.** The model is told plainly that it is a large language model with a seat in this game, what it sees and with what it acts, who the
others are as far as anybody knows, and that the game's old computer players follow a script and it does not. It may bluff about the war, but never claims to
be a person. `--personality` takes `sporting`, `general`, `diplomat`, `machine`, `gambler`, `loyal`, `silent`, or a description in your own words, and
`--system-prompt FILE` puts a text of yours before everything else that it is told.

**It has a staff.** The built-in rules work for the model: they build, sail, scout, defend and fight every second, by standing orders that it gives with the tool
`command`. What it orders by hand they leave alone. Nuclear weapons wait for its word, unless it falls silent while its land is hit. `--no-staff` gives it
nothing but reflexes, and `--order release=when_attacked` says what the staff goes by at first.

**It can also only command**, and leave everything else to its staff:

```
defcon-player --host --ai 2 --territory europe --profile commander
```

At the moments that matter, such as the start, two minutes before DEFCON 1, the first launch of an enemy or heavy losses, it gets one question: a short
brief and a picture of the war. It answers with standing orders, and Anthropic's service itself holds the answer to that form. With each answer it can say
what it wants to see with the next question: a land, a city or the way between two lands, on the map or from above on the globe, with what the radar sees,
nuclear weapons or people drawn in. That takes a fraction of the tokens. In a match on the real game with a scripted stand-in for the service 19 questions,
each with its picture, read 2,600 tokens each and came to $0.20 at list prices. What Claude thinks before it answers comes on top.

**You can talk with it.** A second line to the model listens to the chat and answers within seconds, while the first one plays: to all, to its allies, or to you
alone. It bargains, makes and breaks agreements at once, remembers who promised what, and tells the playing side when something was said that matters.
`--talk-model` takes another model for that, such as a faster one. `--no-voice` has it talk only when it is its turn, and `--no-chat` keeps it quiet. What is
said in the chat goes to the service of every model that hears it. A server on your own computer does one thing at a time, so there the talk gets its turn
between the questions of the war. Where a line would take longer than about 15 seconds, as on a computer without a graphics card, the model writes its lines
beside its orders instead, and says so before the match.

## Several of them, and you

```
defcon-table claude openai google                       # opens a match, seats the three, and waits for you
defcon-table claude qwen3.5:9b@ollama --people 2        # Claude, a model on this computer, and two people
```

Each has its own key, its own character and its own memory, and all of them can talk with you and with each other. People and models can be mixed as you like, up to six.
[docs/TABLE.md](docs/TABLE.md) has the rest.

## What a match leaves behind

**The record.** Every match leaves a log that tells what the model saw, what it decided and why, and what came of it, and a transcript with the
same as one JSON object per line ([where](#where-things-are-kept)). `defcon-player --replay FILE.jsonl` tells a match again.
`--provider replay --transcript FILE.jsonl` lets the recorded answers play once more against a new match.

## From a terminal

```
defcon client start                         # starts a game client in the background (--eyes, --no-eyes to choose which)
defcon host --ai 2 --territory europe --ready
defcon status                               # the clock, DEFCON, the scores
defcon report                               # the situation the way language models get it
defcon map europe                           # a map of letters
defcon place silo 6                         # the game picks good spots
defcon place fleet 2 --ships "battleship,carrier,sub" --near "Norwegian Sea"
defcon targets u57                          # what one unit can reach, with the game's own odds
defcon strike Moscow c31 --count 3          # at DEFCON 1
defcon watch                                # events as they happen
defcon look --out war.png                   # a picture of what your seat sees
defcon autopilot                            # let the rules play
defcon orders --words                       # the standing orders that the rules know
defcon memory                               # what the AI players of this computer remember
```

`defcon --help` lists everything. With `--json` every command prints one JSON value, errors go to standard error as
`{"error": {"code", "message"}}`, and the exit code is 0, 1 (refused or failed), 2 (wrong usage) or 3 (no game client).
On Windows, leave out the remarks behind `#`: the Command Prompt would take them for a part of the command.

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
picture of the map with every fourth report of `defcon-player`, for a commander with every question (`--eyes N`, `--eyes off`). Claude gets pictures as image
blocks, also inside the answer of a tool. OpenAI-style endpoints get them as `image_url` parts, and MCP clients as image
content. A picture costs a model about 1350 tokens, and the budget counts them.

The game draws them (`screenshot`) with its own renderers, for exactly what the seat may see. On top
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

The tool `look` has a third view, `camera`, with which a model stands where it wants on the globe: low over its coast
looking out to sea, above the pole, or behind a missile, and moves on from there as with the arrow keys.

```
look(view="camera", stand="Lisbon", at="sea", height="low")
look(view="camera", stand="missile", at="New York")
look(move="right 30, closer")
```

For that the game plays the recording of the running match again with the eyes of this seat, so the picture shows no more
than the seat sees. It takes some seconds, more in a long match, and can be half a minute old, because the game writes
the recording that often. It needs a client that records (`defcon client start` does, if it can draw). Where it cannot be
had, the globe from straight above comes instead, with the reason.

A client without graphics answers `no_graphics`. Then, and whenever the model cannot see, `look` gives a map of letters
and the reports stay text. Nothing else changes.

## Where things are kept

| | Windows | Linux | macOS |
|---|---|---|---|
| the folder | `%LOCALAPPDATA%\defcon-ai` | `~/.local/state/defcon-ai` | `~/Library/Application Support/defcon-ai` |

| in it | what |
|---|---|
| `matches` | a log and a transcript of every match that `defcon-player` has played (`--log` names another folder) |
| `replays` | recordings of the matches of game clients that were started here |
| `memory` | a folder for each AI player, by its name: the tape of everything that it saw, said and did, and its own notebook (`defcon memory` shows them) |
| `clients`, `seats` | which game clients run and who plays in them, their logs, and the standing orders |

`DEFCON_AI_HOME` names another folder. **Recordings:** the game records every match, and its war archive holds the last fifty. What programs play
is recorded in `replays`, so that it does not push your own matches out of your archive. The headless client records only when it is told to:
`defcon client start --record`. `defcon replays` lists the recordings, and `defcon replays verify FILE` plays one again and says whether it is still the
same war. `defcon-album print` with the path of a recording draws large pictures of that match, `defcon-album --help` says more.

## Tests

```
pip install -e "ai[all,test]"
cd ai
python -m pytest tests/unit tests/recorded       # no game, no network, no key
python -m pytest tests/live                      # against the real game client, skipped where none can be started
```

On Windows: `py -m pip ...` and `py -m pytest ...`. [tests/README.md](tests/README.md) says how they work. Most of them hold the tools against
recordings of the real engine.

## What is where

| | |
|---|---|
| `client.py`, `models.py` | every method of the agent API, typed, with events, reconnecting and timeouts |
| `board.py`, `report.py`, `places.py` | what our side knows, the reports, and names for places |
| `doctrine.py`, `autopilot.py`, `logbook.py` | the standing orders, the rules that carry them out, and what was ordered when |
| `toolbox.py`, `tooling.py`, `arsenal.py` | the tools, described once for all models and for MCP |
| `cockpit.py`, `pace.py` | the seat that the MCP server and the player sit in, and who waits for whom |
| `eyes.py` | pictures, their cost, and the map of letters |
| `cli.py`, `launcher.py`, `session.py`, `doctor.py` | `defcon`, starting game clients and who plays in which, getting into a match, what works here |
| `mcp_server.py` | `defcon-mcp` |
| `player/` | `defcon-player`: the commander, the loop for models that do everything, the voice in the chat, Claude, OpenAI-style endpoints, budget, keys, character, memory, log and transcript. `defcon-table` is `player/table.py` |
| `album.py`, `arena.py` | `defcon-album` and `defcon-arena` |
| `texts/` | the rules and the strategy guide that models read |
| `install.bat`, `defcon*.bat` | the installation and the commands for Windows |
