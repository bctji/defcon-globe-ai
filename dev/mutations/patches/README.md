# Trial repairs

Whoever wrote the tests also tried whether they can pass at all, with a quick repair of the code. These are the repairs. They are proofs, not finished work: nobody has reviewed them, they were
never tried in a real game, and a better way may exist. They save the time of finding the place.

Each was applied to commit `d18a00a`, and the tests of its module were run on it: the marked tests turned green, and no other test of the module failed. Since then `main` of 6ed9267 was merged into this
branch. The last column says whether the patch still fits.

| patch | marks that turned green | now |
|---|--:|---|
| `arena.patch` | 15 of 15 | applies |
| `client.patch` | 5 of 5 | applies |
| `launcher.patch` | 12 of 12 | applies |
| `storybook.patch` | 10 of 10 | applies |
| `cli.patch` | 8 of 10 | applies |
| `toolbox_looks.patch` | 11 of 13 | `toolbox.py` has moved: read it, or `git apply --3way` |
| `toolbox_fires.patch` (strikes, with `gunnery.py`) | 28 of 28 | `toolbox.py` has moved: read it, or `git apply --3way` |
| `toolbox_flies_and_talks.patch` (aircraft, votes, ceasefires, chat, with `tooling.py` and `resolver.py`) | 30 of 30 | `toolbox.py` has moved: read it, or `git apply --3way` |

```
git apply dev/mutations/patches/launcher.patch                # at the top of the repository
cd ai
python -m pytest tests/unit/test_more_launcher.py tests/recorded/test_more_launcher.py          # says "mended: 12" at the end
```

The first five can be applied together. The three for the tools touch the same lines of `toolbox.py`, so take one, mend what it is about, and then the next with `git apply --3way`. Afterwards take the marks
off (`../unmark.py`) and run everything: a few older tests hold a mistake as right, `../RESULTS.md` names them ("These hold a mistake as right").
