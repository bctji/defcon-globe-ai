# Trial repairs

Whoever wrote the tests also tried whether they can pass at all, with a quick repair of the code. These are the repairs for the modules on which others work. They are proofs, not finished work: nobody
has reviewed them, they were never tried in a real game, and a better way may exist. They save the time of finding the place. Those for `client.py`, `launcher.py` and `storybook.py` were gone through, written
out properly and committed on this branch, so they are not here any more.

With each of them the marked tests of its module turned green at the time, and no other test of the module failed.

| patch | made for | now |
|---|---|---|
| `arena.patch` | `d18a00a`: 15 of 15 marks | fits |
| `cli.patch` | `d18a00a`: 8 of 10 marks | fits |
| `salvo_approach_and_rules.patch` (`salvo.py`, `approach.py`, `autopilot.py`) | `28f25ca`: 5 of 5 marks in `test_more_salvo.py`, `test_more_approach.py`, `test_more_habits.py` | fits |
| `toolbox_looks.patch` | `d18a00a`: 11 of 13 marks | `toolbox.py` has moved: read it, or `git apply --3way` |
| `toolbox_fires.patch` (strikes, with `gunnery.py`) | `d18a00a`: 28 of 28 marks | the same |
| `toolbox_flies_and_talks.patch` (aircraft, votes, ceasefires, chat, with `tooling.py` and `resolver.py`) | `d18a00a`: 30 of 30 marks | the same |

```
git apply dev/mutations/patches/arena.patch                # at the top of the repository
cd ai
python -m pytest tests/unit/test_more_arena.py tests/recorded/test_more_arena.py          # says "mended: 15" at the end
```

The three for the tools touch the same lines of `toolbox.py`, so take one, mend what it is about, and then the next. Afterwards take the marks off (`../unmark.py`) and run everything: a few older tests hold a
mistake as right, `../RESULTS.md` names them ("These hold a mistake as right").
