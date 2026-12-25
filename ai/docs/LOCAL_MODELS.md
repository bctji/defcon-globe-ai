# Playing against a model on your own computer

`defcon-player` can put a language model that runs on your own computer into a seat of a match: behind hearth, llama.cpp's server, Ollama, LM
Studio, or anything else that speaks OpenAI's chat completions. No key, no bill, no internet.

```
defcon-player --host --ai 2 --territory europe --provider openai --base-url http://127.0.0.1:8811/v1 --model local
```

If Windows does not find `defcon-player`, write `py -m defcon_ai.player.main` instead. That one line is meant to be enough. Before the match the
player asks the server what it is, how long a conversation may be and whether the model sees, has it load the model, and measures how fast it is.
Then it says what it found, and how the model will play. This is the start of a real match on a busy computer without a graphics card:

```
local at 127.0.0.1 is ready (llama.cpp, 4.2 billion parameters, a window of 16,384 tokens, sees pictures).
local reads 60 and writes 5.0 tokens per second here.
local plays as the commander: it gives standing orders, and the built-in rules carry them out second by second. (--profile full gives it all tools
instead.)
```

A Qwen 3.5 with 4 billion parameters has played a whole match this way, on four processor cores and without a graphics card, and won it: 112 points
against 94 and 83 for two computer players. What that proves and what it does not is at the end of this page.

## Two things decide everything

1. **The window**: how many tokens the server holds in one conversation. Whatever does not fit is refused, or cut off without a word.
2. **The projector** (the `mmproj` file): without it the model is blind, and gets text instead of pictures.

The player notices both and says so. It cannot change them: they belong to the server, and the next sections say how to set them.

## hearth, and the llama-server that comes with it

The address is `http://127.0.0.1:8811/v1` and the model is called `local`, whichever of the two is running:

```
defcon-player --host --ai 2 --territory europe --provider openai --base-url http://127.0.0.1:8811/v1 --model local
```

hearth plans its window by itself, as large as the card allows, and that is usually far more than a match needs. If you start the engine's own
server by hand, the line from the hearth manual is right as it is:

```
llama-server.exe -m "MODEL.gguf" --mmproj "MMPROJ.gguf" -c 131072 -ngl 99 -fa on -ctk q8_0 -ctv q8_0 -np 1 --host 127.0.0.1 --port 8811 --alias local --offline
```

- **Thinking** is switched off through the chat template (`chat_template_kwargs: {"enable_thinking": false}`), the way hearth's manual does it in
  its own tests. `--effort high` lets the model think first. If hearth should ignore the switch one day, `"thinking": false` for the model in
  `hearth.json` does the same.
- **The first answer after 15 idle minutes** takes 15 to 20 seconds longer, because hearth has to load the model again. The player waits ten
  minutes for an answer (`--turn-timeout`), and a match against computer players stands still meanwhile, so nothing is lost.
- **One conversation at a time.** Keep `-np 1` for the engine's own server. With several slots at work at once, this build of the engine
  (4185b90a) wrote empty or senseless answers with Qwen 3.5 in our tests on the processor: 14 of 15 answers, against none of the answers with one
  slot. The player never sends two requests at once: the talk in the chat gets its turn between the questions of the war. hearth has `"slots": 4` by default. Whether it lets them work at the same time we do not know. If
  answers look senseless while another program uses hearth too, try `"slots": 1`.
- **Pictures** need the projector next to the model. Without it llama-server answers pictures with an error 500, and the player goes on with text.

Not tested: hearth itself (it runs only on Windows with an NVIDIA card), the 9B on a graphics card, and the compressed cache (`turbo4`). Tested: the
engine's own server, built from the same source (commit 4185b90a), on Linux on the processor, with Qwen 3.5 4B and its projector.

## llama.cpp's own server, any version

```
llama-server -m Qwen3.5-4B-Q4_K_M.gguf --mmproj mmproj-Qwen3.5-4B.gguf -c 16384 -np 1 --port 8080
defcon-player --host --ai 2 --provider openai --base-url http://127.0.0.1:8080/v1 --model local
```

`-c` is the window: 16384 or more, as much as your memory holds. The name after `--model` does not matter here, the server has only one model. Add
`-ngl 99` for a graphics card.

## Ollama

```
ollama pull qwen3.5:4b
defcon-player --host --ai 2 --provider openai --base-url http://localhost:11434/v1 --model qwen3.5:4b
```

**The trap: without 24 GB of video memory Ollama holds only 4,096 tokens**, whatever the model could do, and this is how it looked when nobody knew:
three refused requests in 70 seconds, then "the autopilot plays the rest of the match", and the model had not said a word. Older versions do not even
refuse, they cut off the beginning. The player now sees the small window and lets the model play as the commander, which fits into it. For the full
set of tools give Ollama more room. On Windows: quit Ollama (its symbol next to the clock), then in a terminal

```
setx OLLAMA_CONTEXT_LENGTH 32768
```

and start Ollama again. `ollama ps` shows the window in the column CONTEXT.

## LM Studio

Load the model with a context length of 16384 or more (it is a setting of the model when it is loaded), start the server, and use
`--base-url http://localhost:1234/v1` with the name that LM Studio shows. The player asks LM Studio's own interface for window and eyes. **We could
not test LM Studio**: what is written here comes from its documentation as we remember it.

## Two ways to play

| | `--profile full` | `--profile commander` |
|---|---|---|
| what the model does | what it likes with eleven tools: it places, sails, scouts, aims and fires by hand, and gives its staff standing orders for the rest | it gives standing orders: whom to hit first, when to release the missiles, what the silos do, and whom to spare |
| who does the rest | the built-in rules, by the standing orders. With `--no-staff` only reflexes | the built-in rules, second by second, under the orders in force |
| who talks in the chat | a small question of its own for every answer, as soon as the model is free. On a slow computer the tool `chat`, when it is its turn | the same small question. On a slow computer a line beside the orders, and a short question about the talk alone when somebody has spoken to it |
| when it is asked | every one to two minutes of the war, and at every event | at the moments that matter: the start, DEFCON 3, two minutes before DEFCON 1, the first launch of each enemy, when enemy silos open fire, after the first exchange, after heavy losses, when an alliance changes, when a talk in the chat changes something, while its dead hand counts, before the end, and otherwise every 5 to 15 minutes |
| tokens per question | 7,000 at the start of a match, 10,000 in the war, then what is new | about 1,200 with two opponents and 1,600 with five, at any time of the match, and 1,058 more for a picture (Qwen 3.5) |
| window it needs | 16,384 or more | 4,096 |
| what it remembers | the conversation until it gets too long, and then what [its memory](#what-it-remembers-a-place-of-its-own) makes of it | a note to itself, which it gets back the next time. With it come its last decisions and their reasons, from its memory |

`--profile auto`, the default, makes every model at home a commander. The rules do in milliseconds what a language model needs seconds or minutes for,
and the model does what no rule can: look at the whole map, weigh what it sees, change its mind, keep a promise, and talk. `--profile full` gives it all
ten tools instead. For that it should have a window of 16,384 tokens or more, 6 billion parameters or more, and a graphics card. The player says so if
one of these is missing, and does it all the same.

The first question comes before anything is built. Whom the model wants to hit first decides on which side its airbases stand and its fleets start, and
nothing but ships can be moved later. The rules wait for that answer for two minutes of the game at the longest, and then build without it. Against
computer players the match stands still while the model thinks, so there is time enough. In a match that runs on, a slow model is too late for that.

### Orders that hold before the model takes command

`--order NAME=VALUE`, as often as you like, puts standing orders in force before the model is asked for the first time. It is told so, and may change them.
`defcon orders --words` lists all names and values.

```
defcon-player --host --ai 5 --territory russia --base-url http://127.0.0.1:8811/v1 --provider openai --model local \
              --order release=hold --order dead_hand=armed --think-speed 5 --speed 5
```

This one is the Perimeter: the missiles are held back, and the dead hand is armed. If nuclear weapons have hit your land and nothing is heard from the
model for five minutes of the game, everything that is left is fired at those who did it. A model that thinks about its answer is there, however long it
takes: the hand strikes for one whose server has died, or whose answer does not come within `--turn-timeout`. When it is heard again after a strike, its
own orders are in force again, and whatever has not left yet stays on the ground unless it says otherwise.

It was not always so. In the first match with these orders a fighter was shot down over a city, before nuclear weapons were even allowed. The hand took
its explosion for an attack, the model's "Do not fire yet" came 18 seconds too late for the clock and four minutes before the first missile could leave,
and nobody passed it on. Five countries that had done nothing were destroyed. We asked the same model the same question again, six times each way. Told
only what had happened, it stopped the strike once. Told that it could still stop it, once. With its own orders in force again, all six times.

## What it remembers: a place of its own

A language model knows its weights and what is in its window at this moment, and nothing else. So every player has a folder of its own on your disk, under
the name that it plays under, from which `defcon-player` puts together what it has to know now:

| in `memory/<name>/` | who writes it | what |
|---|---|---|
| `tape.sqlite3` | the program | everything: every report that the model saw, its answers and thoughts, its orders and what came of them, what was said in the chat and by whom, when each DEFCON level began and who launched first |
| `notes.md` | the model | what it chose to keep: its notes, one line each with the clock of the game, under a heading for every match |

Where the `memory` folder is, the README says ("Where things are kept"). Nothing in it leaves your computer except what the model is shown of it, and no
key ever gets into it.

What a **commander** gets back from it:

- **with every question** its last three decisions with their reasons, in a few lines. Over the eleven questions of a real match that made a brief of 1,228
  tokens one of 1,328 on average, and the longest one of 1,384 became one of 1,498 (reckoned at three letters for a token. The server counted about a quarter less);
- **when it is started again in the same match**, after a crash, a restart of the computer or a change of its model, its note, its notebook, what it noted
  about the others, and the course of the match so far: what it decided and why, what was said, the turning points. Its standing orders are in force again,
  which the game itself knows nothing of. It goes on where it was. `--fresh` tells it nothing of all that and begins anew;
- **every 20 minutes of the game** the same course once more, so that it does not lose its way. `--refresh 10` does it more often, `--refresh 0` never;
- **with the first question of a new match** the last lines that it wrote down in earlier ones.

A model **with all tools** has two more of them, which take about 360 tokens: `note` writes a line into its notebook, and `recall` looks something up, in this match and in
earlier ones. Its conversation grows until the window is full. Then a new one begins, which is put together from what there is: the premise first, then what its
own record says about everything that is left out, then its last four answers word for word with what came of them (`--keep N`), then the situation as it is
now. The same happens after a new start in the same match. In between it is reminded every 15 minutes of the game, or every 20 with a small window, of who it is,
what holds at this DEFCON level, what it planned and noted, and which calls of its tools were refused and why (`--refresh`). Where a window is small,
`--sliding` puts every single turn together in that way, so that the last turn of a match is as easy to read as the first one. Do not use it with a service that
you pay for: nothing would come from its cache any more.

`--memory NAME` gives it the place of another name, `--memory PATH` any folder, `--memory off` none. Two players of the same name that run at the same time
get two places (`Qwen` and `Qwen-2`), and the log says so. A disk that is full, a file that is locked or damaged: the match goes on, and the log says once
what is wrong.

**You may read all of it, and edit the notebook**, also while a match runs. It is plain Markdown, and it is read again every time the model is shown it. A line
that you write under the heading of the match reaches the model with the rest, and one that you delete is gone for it (it stays on the tape). `defcon memory`
lists all players and their matches, `defcon memory Qwen` shows the notebook and the course of the last one, and `defcon memory Qwen --grep "truce"` finds
every line with that word. Any program that reads SQLite can open the tape, also during a match. The view `story` has it in plain columns:

```
sqlite3 tape.sqlite3 "SELECT clock, who, whom, text FROM story WHERE kind IN ('heard', 'talk', 'did') ORDER BY id"
```

A match from before there was a memory can be put on a tape from its transcript: `defcon memory Qwen --from-journal matches/20261225-055943-Qwen.jsonl`.

## Settings that matter

| option | default for a model at home | when to change it |
|---|---|---|
| `--effort` | `none`: the model answers at once | `high` lets it think first. That takes hundreds to thousands of tokens for every answer |
| `--context-limit` | what the server holds, less room for the next report, 60,000 at most. 24,000 if it does not say | lower, if a model gets confused in long conversations. Only for `--profile full` |
| `--eyes` | a picture with every question for the commander, with every fourth report for the full player | `off` saves about 1,100 tokens each time |
| `--look` | `auto`: a commander with 6 billion parameters or more chooses his own view, see below | `on` for a smaller one, `off` for the whole world every time |
| `--picture WxH` | 1456x728, only for the commander | `1092x546` on a computer without a graphics card, see below |
| `--turn-timeout` | 600 seconds. While the match stands still for the model, a late answer is asked for again at once, with three times as long | |
| `--think-speed` | 0 with `--host`: against computer players the match stands still while the model thinks | `1`: the war goes on in real time meanwhile |
| `--max-tokens` | no limit | |
| `--talk-effort` | `none` | anything else lets it think before it answers somebody in the chat, which takes minutes on most computers |
| `--no-voice` | off, unless a line would take longer than about 15 seconds on your computer: then on | the commander writes a line for the chat beside his orders, instead of having a voice that answers at once |
| `--talk-model NAME` | the same model | another one of the same server for the talk. A small quick one can chat while the large one commands, if both fit into the memory of the card |
| `--personality` | `sporting` | `general`, `diplomat`, `machine`, `gambler`, `loyal`, `silent`, or your own words. This is what you notice most in the chat |
| `--wait-for N` | 1 without `--ai`, otherwise 0 | how many friends must have joined before the match begins |

### Where the commander stands when he looks

Every question comes with a picture, and the brief says in one line what it shows. Usually that is the whole world on the flat map. But the war is on a
globe, and where one stands decides what one sees: on the map Russia and North America lie at opposite ends of the world, and from above the pole they
face each other across the Arctic Ocean. So the commander may say with each answer what he wants to see with the next question: a land, a city, or the
way between his land and another one, on the map or from above on the globe, and with one thing drawn in: what his radar sees, where nuclear weapons
are left, or where people live. The transcript keeps every picture together with what was asked for, so a match can be told through its eyes.

`--look auto`, the default, offers that to every model but those at home with fewer than 6 billion parameters. Each field of an answer is one more thing
to keep in mind, and they have enough of them. `--look on` offers it to them as well.

### How large a picture has to be

The names on the map keep their size in pixels, so in a smaller picture there are fewer of them, but each is as clear as before. Qwen 3.5 counts 1,058
tokens for a picture of 1456x728 and about 580 for 1092x546. On the processor, where a picture is read more slowly than words, the large one took about
half of the time of a whole answer. The table was measured on one frozen moment at DEFCON 3 with 190 things on the map (by the photographer of this package, which
counts patches of 28 x 28 pixels, so its tokens are not those of Qwen):

| picture | tokens | things with a name that can be read |
|---|---|---|
| whole world, 1456x728 | 1,352 | 94 |
| whole world, 1092x546 | 780 | 81 |
| zoom 2 over the theatre, 1092x546 | 780 | 87 |
| whole world, 728x364 | 338 | 61 |
| a continent, zoom 3, 1092x546 | 780 | 75 of the 135 there |
| a sea, zoom 5, 728x364 | 338 | 50 of the 56 there |

### Talking while it plays

You can write to the model in the chat of the game at any time, and it answers while it plays. For a model at a service there is a second line for that. A
server on your own computer does one thing at a time, so there the talk gets its turn between the questions of the war, and the war waits for every line. How
long that is the player works out before the match, from how fast the server has just read and written. A question of the talk has about 1,400 tokens with two
opponents, its answer 130:

| | reads | writes | a line takes | |
|---|---|---|---|---|
| a fast graphics card, as an example | 1,500 tokens per second | 50 | 4 seconds | it has a voice, and answers at once |
| four processor cores without one, as we measured them | 50 | 4.5 | 57 seconds | it writes its lines beside its orders |

Above 15 seconds there is no voice of its own, and the player says so when it starts. If you speak to the model then, and nothing else is new in the war, it gets
a short question about the talk alone, without a picture: by the same arithmetic about 25 seconds instead of 50. It may agree to a truce with that answer, and it
says whether its orders have to change because of it, in which case it is asked for them right after.

As long as the server works on a line the model counts as there, so its dead hand keeps still. What it says to you alone it does not repeat before everybody, and
it notes who has promised what, and how far it believes him. ([How to spend an evening with several of them.](TABLE.md))

### When the server stops in the middle of a match

The rules play on under the last orders that the model gave, and the log says so. While the match stands still for the model anyway (against computer
players), the player waits up to two minutes for a server at home that is just starting again. After that, or when other people are in the match, it
asks again after 20 seconds, then after 40, and so on, up to every five minutes. As soon as the server answers, the model is back in command, with a brief
about what has happened. Nothing has to be restarted but the server.

## When something goes wrong

Every match leaves a log and a transcript in `%LOCALAPPDATA%\defcon-ai\matches` (or where `--log` says), with everything that the model was shown and
what it answered. `defcon-player --replay FILE.jsonl` tells it again.

| what you see | what it is | what to do |
|---|---|---|
| `... cannot be reached: ... Is the server running` | nothing answers at the address | start the server, compare the port |
| `... plays with all tools. That may be too much here: ...` | you asked for `--profile full`, and the window, the computer or the model is small for it | do what the line says, or leave `--profile full` out |
| `Conversations are kept below N tokens from now on` | the server held less than it had said | nothing, the player has adapted |
| `has dropped the beginning of the conversation` | the server cuts instead of refusing | enlarge the window |
| `does not take pictures` or `sees no pictures` | there is no projector | load the `mmproj` file |
| `has not answered within 600 seconds` | the computer is too slow for what is asked | `--profile commander`, `--eyes off`, a smaller model |
| `The model only talks and calls no tool` | it cannot use tools, or not reliably | `--profile commander` |
| `we wait for the server for up to 120 seconds` | it is starting, or it has just died | start it again if it does not do so by itself |
| `The model gave no usable answer twice` | the server cannot hold the model to a form, and the model does not keep to it by itself | a larger model |
| answers without sense | several slots at work at once, see above | `-np 1` |
| `AUTOPILOT ...` in the log | the model was away, and the rules played for it | the line says why |

## What a model of 4 billion parameters can do, and what it cannot

From one whole match of Qwen 3.5 4B as the commander (thinking off, against two computer players, December 2026), and not from a benchmark:

- **It keeps to the form.** All of its 23 decisions could be read and carried out.
- **It has a plan, and keeps it through its own note.** Two minutes before nuclear weapons were allowed it ordered: hold the fire until the enemies'
  silos fire, because then they cannot defend; cities first; keep the MIRVs. When their silos opened an hour later, everything went at once, and in 17
  minutes the match turned from -56 points to 128.
- **It talks in character**: "T1 cities, go. Hold the line." And at the end: "Clean sweep. You're the only ones left for breakfast."
- **It cannot keep a secret.** That line went to everybody, and so did nearly every other one in our two matches: it told its enemies whom it would hit next, as if it spoke to its own staff. The question says
  now who reads the answer. Whether that helps it has not been tried yet. The model with 9 billion parameters kept its plan to itself and bluffed ([what both said at a made-up table](../../dev/bench/TALK.md)).
- **It reads numbers badly.** It called an enemy dead who had 82 of his 100 million people left.
- **It does not notice by itself that the world has changed.** It had once decided to spare one enemy, and went on for 44 minutes, while he killed 56
  million of its people. Since then the brief points out orders that no longer fit.
- **It can lose track of who is who.** "My cities are worth points. Hit them all now." That did no harm, because only enemies can be named as targets.
- **It often says one thing and orders another.** "Let them fire first" stood in answers that left the order to fire in force. So whatever is meant to
  happen should be the order that is already in force when it is asked.
- **It is not better than the rules under it.** They alone, without any model, won 19 of 28 matches against two computer players, and as the same side
  3 of 5, with a median of 167 points. A win of 112 points shows that a small model can hold a seat for a whole match. It does not show more.

On four processor cores that it had to share, an answer took one and a half minutes with a picture, and half a minute to a minute without.
