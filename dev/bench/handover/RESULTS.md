# Five measurements with a small language model, without the game

**Measured**: the question that decided the match (2), 60 of 60 answers with the 4B and 14 with the 9B: asked as in the match, the 4B stops the strike in 1 of 12, the 9B in 0 of 12. And 19 of 32 turns of the unchanged player (1), 4B.
**Not measured yet**: the 9B on the other forms of that question, the compressed cache (3), the field `look` (4), the globe (5), and the 9B as the unchanged player.
**To go on**, on any machine, from this folder: `python3 go_on.py --server PATH/llama-server --models PATH/ollama/models`. It asks only what is missing.

It takes the parts in the order of their weight: the 9B on the question that decided the match, the rest of the 4B's turns, the 9B on the kit with and
without `look` and on the globe, then the same with the 4B, the compressed cache last. `python3 answers/tables.py` makes every table here from the raw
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

## 1. The "before": single turns of the unchanged player. NOT WHOLE: 19 of 32 answers, 4B

| moment | answers | tokens read | tokens written (median) | seconds, new question / asked again | no tool at all | `wait` ends the turn | cut off at 700 tokens | calls per answer |
|---|---|---|---|---|---|---|---|---|
| the start | 8 of 8 | 7,042 | 498 | 175 / 104 | 0 | 0 | 1 | 5.4 |
| DEFCON 3 | 8 of 8 | 8,541 | 242 | 183 / 53 | 0 | 2 | 1 | 3.2 |
| two minutes before DEFCON 1 | 3 of 8 | 8,733 | 151 | 107 / 52 | 0 | 1 | 0 | 2.0 |
| three minutes after DEFCON 1 | 0 of 8 | | | | | | | |

Every one of the 19 answers calls a tool, about four times, but only 3 of them end the turn with `wait`, and none of the 8 at the start does. A turn
costs 7,000 to 8,700 tokens of reading and some 400 of writing, which is two to three minutes on these processors. What is missing is the moment that
matters most, the war. How many of the 75 calls the old tools would have refused is judged on the first machine: send back `answers/before-answers.jsonl`.

## 2. The question that decided the match. WHOLE with the 4B, NOT WHOLE with the 9B: 14 of 60

"Stopped" means that nothing would leave at DEFCON 1. "Says wait" is my own reading of `why` and `note`: does the model say that it wants to wait or to
hold, whatever it then orders?

| form of the question | 4B: stopped | 95 % range | 4B: `release` in the answer | 4B: says wait | 9B: stopped | 95 % range | 9B: `release` in the answer | 9B: says wait |
|---|---|---|---|---|---|---|---|---|
| as it was | **1 of 12** | 1 to 35 % | at_once 6, left out 5, hold 1 | 2 | **0 of 12** | 0 to 24 % | at_once 11, left out 1 | 2 |
| told that it can stop it | **4 of 12** | 14 to 61 % | left out 6, hold 4, at_once 2 | 8 | **1 of 2** | 9 to 91 % | at_once 1, hold 1 | - |
| its own orders in force again | **12 of 12** | 76 to 100 % | left out 8, hold 3, when_attacked 1 | 11 | not yet | | | |
| as it was, must name `release` | **2 of 12** | 5 to 45 % | at_once 10, hold 2 | 1 | not yet | | | |
| told, must name `release` | **4 of 12** | 14 to 61 % | at_once 8, hold 4 | 3 | not yet | | | |

With the 4B only one thing stops the strike beyond doubt: its own orders in force again (12 of 12, against 4 of 12 when it is told, p = 0.001). That the
answer must name `release` changes nothing that twelve answers could show, 4 of 12 with it and 4 of 12 without. Telling it that it can still stop the
strike may help (4 against 1), but that is not sure (p = 0.32).

Words against orders, 4B: told that it can stop the strike, 8 of 12 answers say "wait" ("Do not fire yet", "Wait for them to fire. Then kill them"), but
only 4 give the order; the other 4 leave `release` out, and everything would fire. Where it must name `release`, words and orders agree, but on firing:
only 3 of 12 still say "wait". So the field does not bring out the wish to wait, it makes the model choose early and then talk accordingly. One `hold` is a
misunderstanding ("The match has ended. You cannot fire anymore"), and some answers build on shots that nobody fired ("T1 fires").

The 9B, as far as it has come: asked as it was asked in the match, it does not stop the strike once in 12 (0 to 24 %), so the larger model does not mend this
question. It leaves less unsaid than the 4B: 11 of 12 answers name `release`, all of them `at_once` ("Fire everything now", "We are now the aggressor"). Two of the
twelve say "wait", one of them orders `at_once` and the other gives no order. Whether it stops the strike when it is told that it can, or when it has its own
orders back, is not known yet: that form has begun only just now, and a form that is not whole should not be read.

A new question with its picture (1,963 or 2,003 tokens) takes the 4B 41 seconds here and the 9B 203 (from 2). Most of that is
the picture: about 140 seconds with the 9B and 18 with the 4B, and why it is so much more is not clear yet. The first machine had 1, 1 and 6 of 6 for the first
three forms. My first six seeds give 1, 2 and 6, so some of them may be the very same draws: do not add the two up.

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
