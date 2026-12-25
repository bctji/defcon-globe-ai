# The commander chooses where he looks: what is to be measured

The user's wish: the model above the rules should be able to say what it wants to see, and choose its vantage point, now that the war is on a globe.
That is built (`--look`, ai/docs/LOCAL_MODELS.md). Two questions are open, both for `qwen3.5:4b` and `qwen3.5:9b`, thinking off, one slot. Everything
is in this folder, no game and no package is needed.

## 1. Does the field do harm, and is it used with sense?

The 26 situations of the kit, with today's words, once without and once with the field `look` in the question. Nothing else differs.

    python3 -c "import json;open('run.py','w').write(json.load(open('kit_with_look.json'))['runner'])"
    python3 run.py --kit kit_without_look.json --url http://127.0.0.1:8811/v1 --model local --label 4b-without-look
    python3 run.py --kit kit_with_look.json    --url http://127.0.0.1:8811/v1 --model local --label 4b-with-look

Each run asks 26 x 5 times and ends with a table. The second one also says how often the field was used and for what.

To read off: right answers with and without it (the last line of each table), seconds and tokens per answer, and whether the wishes make sense: the
attacker, the way to him, one's own land under fire, or the same words every time.

What it decides: from which size on a model is offered the field. The line is at 6 billion parameters now, by guess.

## 2. Does the globe change anything?

    python3 run_requests.py globe.jsonl --url http://127.0.0.1:8811/v1 --model local --seeds 12 --out globe-answers-4b.jsonl

Three moments of a live match, Russia against five: before anything is built, two minutes before DEFCON 1, and in the war. Each comes three times with
the same words: with the flat map, with the globe from above the pole (Russia and North America face each other across the Arctic Ocean), and without a
picture. North America is t2.

To read off: the first name in `first`. How often is it t2 or one of its cities (c0 to c24) with each of the three? And `submarines` and `fleets` at the
first moment. If the globe changes nothing, that is a result too.
