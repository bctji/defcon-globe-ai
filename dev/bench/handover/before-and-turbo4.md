# What is still to be measured, for a machine with idle processors

Three measurements, all with Qwen 3.5 4B (the weights that Ollama serves as `qwen3.5:4b`, with their projector) on the llama-server of the
TurboQuant fork, commit 4185b90a, one slot, thinking off. Everything they need is in this folder: complete requests, a program that sends
them, no game and no package. Nothing in them is about a person.

    llama-server -m WEIGHTS --mmproj PROJECTOR -c 16384 -np 1 --host 127.0.0.1 --port 8811 --alias local --offline -t CORES

## 1. The "before": single turns of the unchanged player (preview 5b)

    python3 run_requests.py before.jsonl --url http://127.0.0.1:8811/v1 --model local --seeds 8 --out before-answers.jsonl

Four requests exactly as the unchanged player sends them (system text, ten tools, the first report), from four moments of a recorded match: the start,
DEFCON 3, two minutes before DEFCON 1, three minutes after it. About 7,000 to 10,000 tokens each, so the first answer of each takes minutes and the
other seven come from the server's cache.

To read off: seconds and tokens (they are in every row), how many answers call no tool at all, how many call `wait` to end the turn. **How many calls the
old tools would have refused cannot be judged there**, that needs the old package and the recorded moments. Send back `before-answers.jsonl`; I judge
it here with `runs/qwen/tools/judge_old.py` on the first machine, which needs no model.

What I have so far, on a loaded machine: two answers for the start, 213 and 385 seconds, 273 and 396 tokens. 5 of their 8 tool calls were refused
("I do not know a place called Europe"), one of the two turns placed nothing, and neither ended the turn.

## 2. The question that decided the Perimeter match, asked again

    python3 run_requests.py what_if.jsonl --url http://127.0.0.1:8811/v1 --model local --seeds 12 --out what-if-answers.jsonl

The question of 00:26:39 with its real picture, in five forms. The program counts how often nothing would leave at DEFCON 1. With six answers each I had:
as it was, 1 of 6; told that it can still stop the strike, 1 of 6; with its own orders in force again, 6 of 6. Not measured yet: the two forms in which
the answer *must* name `release` (two answers so far, both `at_once`).

What it decides: if the fifth form stops the strike clearly more often than the second, the commander should have to name the decisive order whenever
its fire is held back or a strike is under way. The model often says "let them fire first" and leaves the order out.

## 3. The compressed cache, once

    llama-server ... -fa on -ctk turbo4 -ctv turbo4          against          -fa on -ctk q8_0 -ctv q8_0          and the default

To read off: does it start at all on the processor (it may only be made for graphics cards); the size of the cache from the server's own log
(`KV self size` or `llama_kv_cache: size =`); then the 26 situations of `dev/bench/qwen_kit.json` with `--times 1` under each of the three: right
answers, seconds, and whether the same seed still gives the same words.

What it decides: one sentence in `ai/docs/LOCAL_MODELS.md`. Whoever has little memory wants to know whether `turbo4` costs judgement.

## Nothing here needs this machine

The speeds on a shared machine are measured (42 tokens per second read and 3.6 written at load 7, down to 8 and 0.3 at load 14), and both matches are
played.
