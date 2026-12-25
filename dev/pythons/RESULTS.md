# The package on every Python

`ai/pyproject.toml` promises Python 3.10 or later, and a core that needs nothing but the standard library. Until now everything had been tried on one Python, 3.13.
This is what came out when it was tried on the newest release of each version from 3.10 to 3.15, with and without the extras, on Linux and with the Pythons for Windows
(through Wine), in December 2026.

**The promise holds now.** Before the changes of this branch, one test failed on 3.10. Six more differences between versions were found that no test showed, one of them that
`defcon-mcp` was kept from 3.10 for no good reason. And on Windows none of the tests in `tests/unit` ran, on any Python. All of that is mended.

## Linux

`tests/unit` and `tests/recorded`, three times in each environment: the files in the order in which pytest finds them, from the last to the first, and shuffled. One
number where the three agree. "bare" is the package with pytest and nothing else, "full" is `ai[all,test]`. The known mistakes are the tests that carry `@defect` and are
expected to fail.

Before (56b33c6), six runs at once on four processors:

| Python | environment | passed | failed | skipped | known mistakes | seconds |
|---|---|---|---|---|---|---|
| 3.10.22 | bare | 2367 | 1 | 41 | 71 | 122 / 116 / 83 |
| 3.10.22 | full | 2445 | 1 | 40 | 71 | 144 / 133 / 103 |
| 3.11.18 | bare | 2368 | 0 | 41 | 71 | 112 / 103 / 75 |
| 3.11.18 | full | 2484 | 0 | 0 | 73 | 130 / 123 / 96 |
| 3.12.16 | bare | 2368 | 0 | 41 | 71 | 104 / 99 / 75 |
| 3.12.16 | full | 2484 | 0 | 0 | 73 | 128 / 116 / 98 |
| 3.13.18 | bare | 2368 | 0 | 41 | 71 | 88 / 73 / 72 |
| 3.13.18 | full | 2484 | 0 | 0 | 73 | 108 / 86 / 97 |
| 3.14.11 | bare | 2368 | 0 | 41 | 71 | 92 / 69 / 74 |
| 3.14.11 | full | 2484 | 0 | 0 | 73 | 113 / 88 / 93 |
| 3.15.3 | bare | 2368 | 0 | 41 | 71 | 87 / 68 / 73 |
| 3.15.3 | full | 2484 | 0 | 0 | 73 | 99 / 88 / 91 |

The failure is `test_the_key_does_not_follow_to_another_address[308]`, in all six runs on 3.10. Test by test, all other runs agree with 3.13.

After, from a fresh clone, with `python3 dev/pythons/run.py` (four runs at once, a quarter of an hour for all of it):

| Python | environment | passed | failed | skipped | known mistakes | seconds |
|---|---|---|---|---|---|---|
| 3.10.22 | bare | 2385 | 0 | 41 | 71 | 85 / 92 / 95 |
| 3.10.22 | full | 2501 | 0 | 0 | 73 | 107 / 111 / 111 |
| 3.11.18 | bare | 2385 | 0 | 41 | 71 | 77 / 78 / 79 |
| 3.11.18 | full | 2501 | 0 | 0 | 73 | 94 / 99 / 97 |
| 3.12.16 | bare | 2385 | 0 | 41 | 71 | 75 / 75 / 77 |
| 3.12.16 | full | 2501 | 0 | 0 | 73 | 94 / 94 / 93 |
| 3.13.18 | bare | 2385 | 0 | 41 | 71 | 75 / 74 / 72 |
| 3.13.18 | full | 2501 | 0 | 0 | 73 | 94 / 94 / 89 |
| 3.14.11 | bare | 2385 | 0 | 41 | 71 | 76 / 75 / 70 |
| 3.14.11 | full | 2501 | 0 | 0 | 73 | 99 / 100 / 90 |
| 3.15.3 | bare | 2385 | 0 | 41 | 71 | 76 / 74 / 69 |
| 3.15.3 | full | 2501 | 0 | 0 | 73 | 99 / 100 / 87 |

In each environment every module was imported with warnings as errors, and `defcon --help`, `defcon orders --words`, `defcon doctor --no-start` and the `--help` of `defcon-player`,
`defcon-arena`, `defcon-album` and `defcon-mcp` said what they should. The doctor ends with exit code 1 here, because there is no game.

## Windows

The same releases as builds for Windows, through Wine 9.0, one order. They differ from those for Linux in ways that matter here: up to 3.12 the clock moves every 15.6 ms, 3.14 and later
have another zlib, and up to 3.14 text goes through the code page. Wine lacks a few things that Windows has. `run.py` steps around them, and says which.

Before, `python -m pytest tests/unit` stopped on all six while it collected the tests, so that none ran (number 8 below). With `--continue-on-collection-errors`, two tests failed on all six,
the one of 3.10 failed there as well, and one more on 3.10, 3.11 and 3.12. `tests/recorded` passed on all six.

After, with `python3 dev/pythons/run.py --wine --orders 1`:

| Python | environment | passed | failed | skipped | known mistakes | seconds |
|---|---|---|---|---|---|---|
| 3.10.22 | bare | 2371 | 0 | 55 | 71 | 185 |
| 3.10.22 | full | 2487 | 0 | 14 | 73 | 230 |
| 3.11.18 | bare | 2371 | 0 | 55 | 71 | 173 |
| 3.11.18 | full | 2487 | 0 | 14 | 73 | 214 |
| 3.12.16 | bare | 2371 | 0 | 55 | 71 | 192 |
| 3.12.16 | full | 2487 | 0 | 14 | 73 | 262 |
| 3.13.18 | bare | 2371 | 0 | 55 | 71 | 189 |
| 3.13.18 | full | 2487 | 0 | 14 | 73 | 257 |
| 3.14.11 | bare | 2371 | 0 | 55 | 71 | 189 |
| 3.14.11 | full | 2487 | 0 | 14 | 73 | 244 |
| 3.15.3 | bare | 2371 | 0 | 55 | 71 | 183 |
| 3.15.3 | full | 2487 | 0 | 14 | 73 | 220 |

What is skipped with all extras: 11 tests about running Windows programs through Wine, 2 about signals that Windows does not have, and one that ends the server of Wine.

The last releases that python.org made installers for passed as well (3.10.11, 3.11.9 and 3.12.10, with all extras): later ones of these versions are sources only, so this is what people
have. Once, a run on 3.11.18 broke off in the middle of `test_seats.py` without a word, also none from pytest's own handler for crashes. The same tests passed five times more. It may have been
the server of Wine. Nobody saw it.

## What was found, and mended

In the package:

1. **A server that has moved for good, on 3.10** (`player/chat_completions.py`, `_StayHere`, commit e657319). This is the test that failed. `urllib` knows the code 308 only since
   3.11, so the player took it for an error like any other: it did not say that the model's server sends us on to another address, and did not follow one that sends us on within
   itself. The key was never sent anywhere. The test for the second half did not send anybody on, and does now.
2. **An option between two words, on 3.10, 3.11, 3.12.0 to 3.12.6 and 3.13.0** (`cli.py`, `_Parser`, 8ba8d85). `defcon place silo --near Paris 3`, `defcon diplomacy ceasefire
   --timeout 5 t1` and `defcon api unit --json id=57` were refused ("unrecognized arguments: 3"): argparse used to give up a word that may be left out as soon as an option came
   before it. No test showed it. It was found by giving 20,000 generated command lines to the parsers of all commands on every version, and comparing what each understood.
3. **What is not shown in a window, on Windows before 3.15** (`launcher.take_every_letter`, which every command calls first, 6a803b0). Python 3.15 made UTF-8 the default. Before
   it, a file or another program gets the code page: with a letter in a path that is not in it, `defcon client find > file` ended with exit code 2 ("'charmap' codec can't encode
   characters"), and what `defcon --json` gave to another program was not UTF-8. Only `defcon-player` had lines against that.
4. **The answer of `winepath`, on 3.15** (`launcher.windows_path`, 1424ab5). The same change the other way round: on a Linux whose locale is not UTF-8, a folder with a letter beyond
   ASCII in its name ended `defcon client start` with a UnicodeDecodeError. This was the only text in the package that was read or written without naming its encoding.
5. **Two names at once for `joinpath`, on 3.10** (`guide.py`, 1d0a4a1). `importlib.resources` promises only one there. It worked because the package lies in an ordinary folder.
6. **`defcon-mcp` was kept from 3.10** (`pyproject.toml`, the README, `doctor.py`, `mcp_server.py`, 08d7e32). Only the MCP SDK from 2.4.0 on (December 18) needs Python 3.11. pip takes
   2.3.0 on 3.10 by itself, and everything works with it: all tests, and a client that talks to `defcon-mcp` over standard input and output and over HTTP.
7. **pip of Python 3.10.0 to 3.10.2** cannot do the `pip install -e` of the README. The README says now what to do (ca3b2e0).

In the tests:

8. **None of `tests/unit` ran on Windows** (f47e487). `test_local_player.py` named `signal.SIGHUP` in a decorator, which Windows does not have, so pytest stopped while it collected the
   tests. Two tests of `test_album_cinema.py` expected `/` in paths.
9. **A clock that stands still for 15.6 ms**, on Windows before 3.13 (`test_harden_claude.py`, 807462d): 0.4 seconds from now came back as 0.40000000000009.
10. **A race** (`test_seat.py`, 89a862a): the first trouble of the watch may be that the connection broke, and only the second that nobody answers. Seen once, on a slow Windows with 3.10.

## What differs, and may

- What argparse writes. Before 3.13 the help says `-o FILE, --out FILE`, later `-o, --out FILE`. The columns are others before 3.12. From 3.14 on it has colours at a terminal. After a
  wrong word, 3.12 lists the right ones without quotes. No text of ours depends on it, and the golden file of the commands leaves the quotes out.
- From 3.14 on, argparse takes `-21,44.5` for a value and not for an option. `defcon` protects positions on every version. The other commands have no use for one.
- The bytes of a compressed picture: 3.14 and later come with zlib-ng on Windows. No test compares them.

## Looked for, and not found

- **Syntax newer than 3.10**: every file of `ai/` and `dev/` compiles on each of the six with warnings as errors. `vermin` finds nothing that needs more than 3.10, and `ruff` neither.
- **Library calls newer than 3.10**, or gone since: mypy for each version from 3.10 to 3.15, pyright for 3.10, 3.13 and 3.15. Only number 5 of the list above.
- **Deprecations**: every module imports with `-W error` on all six, compiled anew. On 3.14 and 3.15 all tests pass with every warning as an error, also in the programs that they start.
  Only `ResourceWarning` had to be left out: game clients are meant to live on, and an `HTTPError` that has been read is not closed (`chat_completions.py`). Neither depends on the version.
- **Texts without an encoding**: number 4 above is the only one in the package. In the tests there are 39, all for plain ASCII that the test itself has made.
- **Calls that mean something else now** (searched in the syntax trees): `count` or `flags` by position in `re.sub`, `return` in `finally`, `tarfile`, `utcnow`, `get_event_loop`, `asdict` with
  counters, `partial` as a class attribute. `ipaddress` moved some special blocks between private and public. No address at which a model server can be is among them.
- **Golden texts** that depend on the version: none, all of them are compared in every run above.

## Also tried

One order each, no failure in any of them:

- **The first release of each version**, bare and full: 3.10.0, 3.11.1, 3.12.0, 3.13.0, 3.14.0 and 3.15.0. (pytest 9.2 does not run on 3.10.0, whatever the tests are. pytest 9.1 does.)
- **What comes next**, bare: 3.16.0a3, and the free-threaded builds of 3.14.11 and 3.15.3.
- **The lowest versions of the extras** that `pyproject.toml` allows: anthropic 2.0.0, mcp 2.0.0 and pytest 8.0.0 on 3.12, with the tests that use them.
- **Every single test in a random order**, on 3.10, 3.13 and 3.15 with all extras.
- **A computer that is far too slow**: all twelve environments at once on four processors, in a fourth order. Every run took nearly twice as long.
- **`defcon-mcp` as MCP clients use it**: started as a child, and over HTTP with a token, on all six for Linux and on 3.10, 3.13 and 3.15 for Windows.
- **Installing on Windows without a compiler**: everything in `[all]` comes ready-made for each version, for 64 bits, for 32 bits, and for ARM from 3.11 on.

## mypy and pyright

`mypy src` and `pyright src` in `ai/`, on 3.13 with all extras (mypy 2.5.0, pyright 1.1.414). Before: 10 and 24 complaints, and a few more for 3.10. Now they say the same for every
version, and nothing about the files that these changes touch (94900d6). Left for whoever works on these files, 2 and 8:

| where | mypy | pyright |
|---|---|---|
| `player/brief.py:138` | `Fleet` has no `type`. This one is a mistake: with an older engine, which sends no `threats`, a missile that comes down at a fleet of ours ends the brief with an AttributeError | the same |
| `player/commander.py:144` | a `Counter[int]` where `standing` wants a `dict[int, float]` | the same |
| `player/commander.py:211`, `:214` | | `remarks` and `decision` may have no value |
| `player/model.py:95`, `:99` | | `send` and `context` of the protocol return nothing. With `...` below their docstrings, pyright is content |
| `toolbox.py:316` | | `trouble` may have no value |
| `toolbox.py:360` | | `int | None` where `fleet` wants an `int` |

## How to repeat it

```
python3 dev/pythons/run.py                                       # the table for Linux: twelve environments, three orders
python3 dev/pythons/run.py --wine                                # the table for Windows. First: apt-get install wine wine64
python3 dev/pythons/run.py --versions 3.10.0,3.12.0 --orders 1   # any other releases
```

It needs Linux and a connection to PyPI and GitHub, and touches nothing outside of `runs/pythons`, which git does not see. By hand, for one environment:

```
pip install --upgrade uv && uv python install 3.10
"$(uv python find --managed-python 3.10)" -m venv /tmp/3.10-full && /tmp/3.10-full/bin/pip install -e "ai[all,test]"        # bare: ... install -e ai pytest
cd ai
/tmp/3.10-full/bin/python -m pytest tests/unit tests/recorded -q                                                            # also with the files as a list, in any order
/tmp/3.10-full/bin/python -W error -c "import defcon_ai, defcon_ai.cli, defcon_ai.doctor"                                   # with PYTHONPYCACHEPREFIX in an empty folder, and every module
/tmp/3.10-full/bin/python -m defcon_ai doctor --no-start
```

Whoever has only one Python at hand can still catch the likeliest mistake, in a second: `ruff check --target-version py310 --select E9 ai/src ai/tests` refuses syntax that 3.10 does not
have, such as the same quotes inside and outside of an f-string, which 3.12 and later accept without a word.
