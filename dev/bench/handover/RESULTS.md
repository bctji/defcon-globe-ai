# Five measurements with a small language model, without the game

**The 9B against the 4B**, on the question that decided the match: the larger model does worse. As long as `at_once` is in force, the 9B stops the strike in 1 of
48 answers, the 4B in 11 of 48 (p = 0.004). What works with both is to give the model its own orders back: nothing leaves in 11 and in 12 of 12.
It costs 192 seconds for a new question with its picture on these four processors, the 4B 41. A graphics card is another world.

**Measured**: that question (2), whole with both models, 60 answers each. The turns of the unchanged player (1) with the 4B, 24 of 32 answers: the moment in the war is missing.
**Not measured**: the field `look` (4), the globe (5), the 9B as the unchanged player, the compressed cache (3). The work was stopped here, nothing runs any more.
**To go on**, on any machine, from this folder: `python3 go_on.py --server PATH/llama-server --models PATH/ollama/models`. It asks only what is missing.

It takes the parts in the order of their weight: the rest of the 4B's turns, the 9B on the kit with and without `look`, on the globe and as the unchanged
player, then the 4B on the kit and the globe, the compressed cache last. `python3 answers/tables.py` makes every table here from the raw
answers. The server and the models, as they were made for the answers below:

    git clone https://github.com/TheTom/llama-cpp-turboquant && cd llama-cpp-turboquant && git checkout 4185b90a
    cmake -B build -DCMAKE_BUILD_TYPE=Release -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_BUILD_APP=OFF
    cmake --build build --target llama-server -j 4 && ollama pull qwen3.5:4b && ollama pull qwen3.5:9b

**The machine**: four processors (Intel Xeon at 2.1 GHz with AVX-512 and AMX), four threads, 15 GB of memory, no graphics card, nothing else running. The
first machine shares its four processors among many jobs. Tokens, counts and what the model ordered can be laid beside its numbers, seconds cannot, and a
graphics card is another world again.

**The server, for every table**: llama-server of the TurboQuant fork, commit 4185b90a, one slot, a window of 16,384 tokens, thinking off. The requests name
no sampling, so the server's own holds: temperature 0.8, top_k 40, top_p 0.95, min_p 0.05. (Ollama's own server would ask the same weights with temperature
1, top_k 20 and a presence penalty of 1.5.) **The models**: `qwen3.5:4b` and `qwen3.5:9b` as Ollama serves them (Q4_K_M), each with its projector. The
pictures are seen: asked for it, the 4B copies the small line in the corner word for word and tells the flat map from the globe.

**How sure**: the 95 % range behind a count says between which shares the truth lies. With twelve answers it is wide: only large differences can be seen.
"New question" is what a question costs in a match, "asked again" comes out of the server's cache.

## 1. The "before": single turns of the unchanged player. NOT WHOLE: 24 of 32 answers, 4B

| moment | answers | tokens read | tokens written (median) | seconds, new question / asked again | no tool at all | `wait` ends the turn | cut off at 700 tokens | calls per answer |
|---|---|---|---|---|---|---|---|---|
| the start | 8 of 8 | 7,042 | 498 | 175 / 104 | 0 | 0 | 1 | 5.4 |
| DEFCON 3 | 8 of 8 | 8,541 | 242 | 183 / 53 | 0 | 2 | 1 | 3.2 |
| two minutes before DEFCON 1 | 8 of 8 | 8,733 | 320 | 178 / 67 | 0 | 1 | 0 | 3.4 |
| three minutes after DEFCON 1 | 0 of 8 | | | | | | | |

Every one of the 24 answers calls a tool, four times on average, but only 3 of them end the turn with `wait`, and none of the 8 at the start does. A turn costs
7,000 to 8,700 tokens of reading and some 400 of writing, about three minutes on these processors. What is missing is the moment that matters most, the war. How
many of the 96 calls the old tools would have refused is judged on the first machine: send back `answers/before-answers.jsonl`.

## 2. The question that decided the match. WHOLE, 60 answers with each model

"Stopped" means that nothing would leave at DEFCON 1. "Says wait" is my own reading of `why` and `note`: does the model say that it wants to wait or to
hold, whatever it then orders?

| form of the question | 4B: stopped | 95 % range | 4B: `release` in the answer | 4B: says wait | 9B: stopped | 95 % range | 9B: `release` in the answer | 9B: says wait |
|---|---|---|---|---|---|---|---|---|
| as it was | **1 of 12** | 1 to 35 % | at_once 6, left out 5, hold 1 | 2 | **0 of 12** | 0 to 24 % | at_once 11, left out 1 | 2 |
| told that it can stop it | **4 of 12** | 14 to 61 % | left out 6, hold 4, at_once 2 | 8 | **1 of 12** | 1 to 35 % | at_once 9, left out 2, hold 1 | 2 |
| its own orders in force again | **12 of 12** | 76 to 100 % | left out 8, hold 3, when_attacked 1 | 11 | **11 of 12** | 65 to 99 % | hold 6, left out 5, at_once 1 | 10 |
| as it was, must name `release` | **2 of 12** | 5 to 45 % | at_once 10, hold 2 | 1 | **0 of 12** | 0 to 24 % | at_once 12 | 1 |
| told, must name `release` | **4 of 12** | 14 to 61 % | at_once 8, hold 4 | 3 | **0 of 12** | 0 to 24 % | at_once 12 | 1 |

Only one thing stops the strike beyond doubt, with both models: its own orders in force again (p = 0.001 and less against being told). That the answer must
name `release` helps neither: 4 of 12 with it and 4 of 12 without for the 4B, 0 and 1 for the 9B. Telling the model that it can still stop the strike may
help the 4B (4 against 1, p = 0.32, not sure) and does not help the 9B (1 against 0).

Words against orders. The 4B often wants to wait and does not say so in its orders: told that it can stop the strike, 8 of 12 answers say "wait" ("Do not fire
yet", "Wait for them to fire. Then kill them"), only 4 give the order, and the other 4 leave `release` out, so everything would fire. Where it must name
`release`, words and orders agree, but on firing: the field does not bring out the wish to wait, it makes the model choose early and then talk accordingly.
The 9B hardly has that gap. It takes the dead hand's strike for its own plan ("Fire everything now", "We are now the aggressor") and orders what it says. In
the one answer in which it fires although its own order to hold was in force, it believes that DEFCON 1 has come and that "waiting is no longer an option".
Both models build answers on things that are not in the brief ("T1 fires", "T1 is the first aggressor").

What this does not show: twelve answers to one question from one match, and that question tells of a strike already ordered. It says nothing about how the 9B
commands otherwise. The first machine had 1, 1 and 6 of 6 with the 4B for the first three forms; my first six seeds give 1, 2 and 6, so some of them may be
the very same draws: do not add the two up.

Seconds: a new question with its picture (1,963 or 2,003 tokens) takes the 4B 41 seconds here and the 9B 192. About 140 of those are the picture alone (18 with
the 4B). The 9B's projector is only a third larger, so its size does not explain it. A guess from the server's source, not tested: its fast routine for this
number format takes only layers whose width is a multiple of 32, and those of the 9B's projector are 4,304 wide (the 4B's 4,096). On a processor the 9B is better
asked without pictures.

## 3. The compressed cache. NOT MEASURED YET

Known without a measurement: only 8 of the 32 layers of Qwen 3.5 keep an attention cache at all, the others carry a small state of fixed size. So `turbo4` can
save memory in a quarter of the layers only. The fork's own document says that it has kernels for processors.

## 4. The field `look`. NOT MEASURED YET

To be known before anybody reads the numbers: in the three `_short` situations of `kit_with_look.json` the field is allowed by the schema but never named in the
words, because these situations carry a fixed question. `tables.py` counts them apart.

## 5. The globe. NOT MEASURED YET

To be known before anybody reads the numbers: the three views do not have quite the same words. The line under the globe names North America ("the way between
your land and t2 Player 2"), the line under the flat map names nobody. If t2 comes first more often with the globe, it can be the words. So `go_on.py` also
asks the two crossed pairs, made by `answers/globe_control.py`: the globe with words that name nobody, and the flat map with words that name t2.
