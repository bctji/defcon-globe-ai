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
local reads 21 and writes 0.8 tokens per second here.
local plays as the commander: it gives standing orders, the built-in rules carry them out, because with the full set of tools it would take about
671 seconds to begin a conversation on this computer. (--profile full gives it all tools.)
```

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
  slot. The player never sends two requests at once: the talk in the chat gets its turn whenever the war does not need the model. hearth has `"slots": 4` by default. Whether it lets them work at the same time we do not know. If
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
| who talks in the chat | a small question of its own for every answer, as soon as the model is free | the same |
| when it is asked | every one to two minutes of the war, and at every event | at the moments that matter: the start, DEFCON 3, two minutes before DEFCON 1, when enemy silos open fire, after the first exchange, after heavy losses, when somebody speaks to it, before the end, and otherwise every 5 to 15 minutes |
| tokens per question | 7,000 at the start of a match, 10,000 in the war, then what is new | about 1,000, always, and 1,058 more for a picture (Qwen 3.5) |
| window it needs | 16,384 or more | 4,096 |
| what it remembers | the conversation, until it gets too long | a note to itself, which it gets back the next time |

`--profile auto`, the default, takes the commander when the window is smaller than 14,000 tokens, when the first request would take more than a
minute, or when the model has fewer than 6 billion parameters. Otherwise the model gets all tools. The commander is not only for weak computers:
a model that leaves the aiming to the rules has its head free for the war. Try both.

## Settings that matter

| option | default for a model at home | when to change it |
|---|---|---|
| `--effort` | `none`: the model answers at once | `high` lets it think first. That takes hundreds to thousands of tokens for every answer |
| `--context-limit` | what the server holds, less room for the next report, 60,000 at most. 24,000 if it does not say | lower, if a model gets confused in long conversations. Only for `--profile full` |
| `--eyes` | a picture with every question for the commander, with every fourth report for the full player | `off` saves about 1,100 tokens each time |
| `--turn-timeout` | 600 seconds. While the match stands still for the model, a late answer is asked for again at once, with three times as long | |
| `--think-speed` | 0 with `--host`: against computer players the match stands still while the model thinks | `1`: the war goes on in real time meanwhile |
| `--max-tokens` | no limit | |
| `--talk-effort` | `none` | anything else lets it think before it answers somebody in the chat, which takes minutes on most computers |
| `--no-voice` | | the commander writes a line for the chat with his orders, when he is asked, instead of answering at once |
| `--personality` | `sporting` | `general`, `diplomat`, `machine`, `gambler`, `silent`, or your own words. This is what you notice most in the chat |
| `--wait-for N` | 1 without `--ai`, otherwise 0 | how many friends must have joined before the match begins |

## When something goes wrong

Every match leaves a log and a transcript in `%LOCALAPPDATA%\defcon-ai\matches` (or where `--log` says), with everything that the model was shown and
what it answered. `defcon-player --replay FILE.jsonl` tells it again.

| what you see | what it is | what to do |
|---|---|---|
| `... cannot be reached: ... Is the server running` | nothing answers at the address | start the server, compare the port |
| `... plays as the commander ... because the server holds only 4,096 tokens` | the window is too small for all tools | the line says how to enlarge it, for the server that you have. Or leave it: the commander works |
| `Conversations are kept below N tokens from now on` | the server held less than it had said | nothing, the player has adapted |
| `has dropped the beginning of the conversation` | the server cuts instead of refusing | enlarge the window |
| `does not take pictures` or `sees no pictures` | there is no projector | load the `mmproj` file |
| `has not answered within 600 seconds` | the computer is too slow for what is asked | `--profile commander`, `--eyes off`, a smaller model |
| `The model only talks and calls no tool` | it cannot use tools, or not reliably | `--profile commander` |
| `The model gave no usable answer twice` | the server cannot hold the model to a form, and the model does not keep to it by itself | a larger model |
| answers without sense | several slots at work at once, see above | `-np 1` |
| `AUTOPILOT ...` in the log | the model was away, and the rules played for it | the line says why |
