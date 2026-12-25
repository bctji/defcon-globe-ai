# How well does a model command?

`bench.py` asks a model on your own server what `defcon-player --profile commander` would ask it, at 32 moments of recorded matches, and holds the answers against
keys that were written before any model had seen them (`situations.json`: what is good, what is plainly wrong, and why). It needs no game.

    pip install -e "ai[test]"
    python dev/bench/bench.py run --base-url http://127.0.0.1:8811/v1 --model local --label "my 9B"       # add --effort high to let it think first
    python dev/bench/bench.py run --base-url http://127.0.0.1:8811/v1 --model local --label "my 9B" --kit  # 26 more, from `qwen_kit.json`
    python dev/bench/bench.py table dev/bench/results/*.json --out dev/bench/TABLES.md                    # the tables, with your run beside ours

That is 160 answers: about an hour on four cores for a model of 4 billion parameters, a few minutes on a graphics card. `python -m pytest dev/bench` tests the tool itself.

`talk.py` is another thing: a scene at the table that shows how a model talks, bluffs and is bluffed. What Qwen 3.5 said in it: `TALK.md`.
