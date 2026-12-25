# The package on every Python

`ai/pyproject.toml` promises Python 3.10 or later, and a core that needs nothing but the standard library. Until now everything had been tried on one Python, 3.13.
This is what came out when it was tried on the newest release of each version from 3.10 to 3.15, with and without the extras, on Linux and with the Pythons for Windows
(through Wine), on December 25, 2026.

**The promise holds now.** Before the changes of this branch, one test failed on 3.10. Six more differences between versions were found that no test showed, one of them that
`defcon-mcp` was kept from 3.10 for no good reason. And on Windows none of the tests in `tests/unit` ran, on any Python. All of that is mended, and so is what `main` brought in the
meantime. Left is one thing that depends on the computer and not on the Python, and whose mending needs the game: nine tests of the tools on Windows (at the end of the list below).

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

After, the same code with the changes of this branch (1de3806), from a fresh clone, with `python3 dev/pythons/run.py` (four runs at once):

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

And once more with what `main` had become by 09:34 (cfd349b), merged into this branch (0d47647). It has some 2,100 tests more. One order, two runs at once, with those for Windows below beside them:

| Python | environment | passed | failed | skipped | known mistakes | seconds |
|---|---|---|---|---|---|---|
| 3.10.22 | bare | 4519 | 0 | 57 | 4 | 221 |
| 3.10.22 | full | 4819 | 0 | 9 | 12 | 267 |
| 3.11.18 | bare | 4519 | 0 | 57 | 4 | 196 |
| 3.11.18 | full | 4819 | 0 | 9 | 12 | 243 |
| 3.12.16 | bare | 4519 | 0 | 57 | 4 | 188 |
| 3.12.16 | full | 4819 | 0 | 9 | 12 | 226 |
| 3.13.18 | bare | 4519 | 0 | 57 | 4 | 182 |
| 3.13.18 | full | 4819 | 0 | 9 | 12 | 235 |
| 3.14.11 | bare | 4519 | 0 | 57 | 4 | 192 |
| 3.14.11 | full | 4819 | 0 | 9 | 12 | 238 |
| 3.15.3 | bare | 4519 | 0 | 57 | 4 | 187 |
| 3.15.3 | full | 4819 | 0 | 9 | 12 | 232 |

The state of 08:33 (`main` 6ed9267, merged: be4b054) passed as well, all twelve in two orders: 4,037 tests bare and 4,158 full, and none failed. And the last one, with `main` of 10:29
(119d3eb, merged: 6ecb95d), on the oldest and the newest Python: 4,527 on 3.10.22 bare and 4,827 on 3.15.3 with all extras, and none failed.

In each environment every module was imported with warnings as errors, and `defcon --help`, `defcon orders --words`, `defcon doctor --no-start` and the `--help` of `defcon-player`,
`defcon-table`, `defcon-arena`, `defcon-album` and `defcon-mcp` said what they should. The doctor ends with exit code 1 here, because there is no game.

## Windows

The same releases as builds for Windows, through Wine 9.0, one order. They differ from those for Linux in ways that matter here: up to 3.12 the clock moves every 15.6 ms, 3.14 and later
have another zlib, and up to 3.14 text goes through the code page. Wine lacks a few things that Windows has. `run.py` steps around them, and says which.

Before, `python -m pytest tests/unit` stopped on all six while it collected the tests, so that none ran (number 8 below). With `--continue-on-collection-errors`, two tests failed on all six,
the one of 3.10 failed there as well, and one more on 3.10, 3.11 and 3.12. `tests/recorded` passed on all six.

After, the same code with the changes of this branch (ca3b2e0), with `python3 dev/pythons/run.py --wine --orders 1`:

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

And with `main` of 09:08 merged (646ae9d, 7ec03c1), three runs at once, with others on Linux beside them:

| Python | environment | passed | failed | skipped | known mistakes | seconds |
|---|---|---|---|---|---|---|
| 3.10.22 | bare | 4300 | 9 | 76 | 4 | 356 |
| 3.10.22 | full | 4428 | 9 | 31 | 4 | 390 |
| 3.11.18 | bare | 4300 | 9 | 76 | 4 | 333 |
| 3.11.18 | full | 4428 | 9 | 31 | 4 | 376 |
| 3.12.16 | bare | 4300 | 9 | 76 | 4 | 400 |
| 3.12.16 | full | 4428 | 9 | 31 | 4 | 450 |
| 3.13.18 | bare | 4300 | 9 | 76 | 4 | 396 |
| 3.13.18 | full | 4428 | 9 | 31 | 4 | 438 |
| 3.14.11 | bare | 4300 | 9 | 76 | 4 | 332 |
| 3.14.11 | full | 4428 | 9 | 31 | 4 | 388 |
| 3.15.3 | bare | 4300 | 9 | 76 | 4 | 345 |
| 3.15.3 | full | 4428 | 9 | 31 | 4 | 369 |

The nine are the same on every version: all tests of `tests/recorded/test_tools.py` that play the recorded session again. See the end of the next section. The state of 09:34 (merged: b06287f)
was tried on the oldest and the newest Python, 3.10.22 and 3.15.3 with all extras: 4,787 passed on both, and the same nine failed.

The last releases that python.org made installers for passed as well, before the merge (3.10.11, 3.11.9 and 3.12.10, with all extras): later ones of these versions are sources only, so this
is what people have. `install.bat` was tried from its first line to the last one of `defcon doctor`, with nothing on the computer but a Python and a connection: 3.10.0, 3.10.11, 3.11.9, 3.12.10,
3.13.18, 3.14.11 and 3.15.3 end with all parts installed.

**Two runs that hung or broke off in the middle.** The second was the fault of Wine, and the first most likely, too:

- Which: 3.11.18 in `test_seats.py::test_a_second_program_gets_a_client_of_its_own`, and 3.10.22 bare in
  `test_windows_launcher.py::test_a_client_ends_with_the_program_that_it_was_started_for`, or right before it.
- Where it hung: pytest was gone without a word, also without one from its own handler for crashes. The `wineserver` of that run had died (seen the second time), the services of Wine still sat
  there and held the pipes, and `run.py` waited for them.
- Ruled out: the tests, and the code that ties a client to its program. The first was repeated with all its neighbours (3 times), the second 292 times in a row, and nothing happened. And the
  version: 22 whole runs came to their end since, 8 of them with 3.10.
- Not known: what the server dies of. The test kit warns of one cause (many connections that break at once), but the test for that one is skipped on Windows.
- What `run.py` does now: it notices within twenty seconds that the server is gone, clears away what is left, runs the tests once more, and says so under the table. It does the same when something
  of Wine's own stays behind after the last test, which happened once (3.11.18 with all extras).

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
7. **pip of Python 3.10.0 to 3.10.2** cannot do the `pip install -e` of the README, and neither what `install.bat` does with it: that ended without the parts for Claude and for MCP clients,
   and with the advice that this Python may be too new. The README says now what to do (ca3b2e0), and `install.bat` gets a newer pip for them (3538e73).

In the tests:

8. **None of `tests/unit` ran on Windows** (f47e487). `test_local_player.py` named `signal.SIGHUP` in a decorator, which Windows does not have, so pytest stopped while it collected the
   tests. Two tests of `test_album_cinema.py` expected `/` in paths. `tests/live` stopped in the same way at `signal.SIGKILL` in `test_arena_live.py`, and 13 tests of `test_harden_seat.py`,
   which came with `main`, failed because of that name (6e001a2, and in `main` at the same time, whose way stays). A test looks for such decorators on Linux now (30807a8).
9. **A clock that stands still for 15.6 ms**, on Windows before 3.13 (`test_harden_claude.py`, 807462d): 0.4 seconds from now came back as 0.40000000000009.
10. **A race** (`test_seat.py`, 89a862a): the first trouble of the watch may be that the connection broke, and only the second that nobody answers. Seen once, on a slow Windows with 3.10.
11. **Tests that were started with `nohup`, or in the background of a script** (`test_local_player.py`, e77c5b8, and in `main` at the same time, whose way stays; `test_table_whole.py`, 7b59341).
    The one makes programs ignore a closed terminal, and a shell makes what it starts with `&` ignore Ctrl+C. The programs under test inherited that and went on, as they should. Not a
    matter of the Python either, but it looked like one: the same test passed on 3.10 and 3.15, and failed a quarter of an hour later on 3.11 to 3.14.
12. **A sum that was 2.9999999999999973 up to 3.11 and is 3 from 3.12 on** (`test_pace.py`, e9cdc19): `sum()` keeps now what is lost between decimals, and the test wanted
    3 at least. The code that it is about is right on all of them. The test had come with `main` ten minutes before, so `run.py` is worth running now and then.
13. **A game that gave its port back while it refused** (`defcon_testkit/server.py`, 6053d7f). Where the tests run several times at once, another run took the port in between: then the game could
    not come back ("Access denied"), or the game of the other run answered where nobody should. Four times in 45 runs on Windows, in `test_events.py` and `test_client.py`, never on Linux, where
    everything is quicker. With a program beside it that does nothing but take ports, it was 46 times in 300 on both. The port stays taken now. (And `run.py` gives each run a network
    of its own, because `defcon-table` looks for free ports from 5031 on, and two runs that do so in the same moment find the same.)
14. **Two golden texts that depended on the Python on Windows** (`test_commands.py`, 4d5c3ef, with `main` of 08:33): the answers say now how a command is typed on this computer, there
    `py -3.10 -m defcon_ai host`, with the number of the Python that runs. The tests of a session at a shell name the commands as on Linux now.
15. **A late answer that never came** (`defcon_testkit/server.py`, 82f30c3). The game of the tests noted first that something was asked, and put the late answer aside after that. A test that waits
    for the note could let the answers go in between. With the Python that has no lock around its threads (3.15t) one test failed in 12 of 50 runs, and in none of 120 since. On the usual
    ones it was never seen.

And found, but not mended here, because it needs the game:

- **Nine tests of `tests/recorded/test_tools.py` on Windows**, on every Python. `toolbox.py` takes a spot for a fleet if it is at least 8, 6 or 4 degrees away from the others (line 164 for
  sailing, 873 for placing), and it looks at spots on rings whose distances are round numbers. In the session `tools`, 26 of these comparisons are about a spot that is exactly 4 degrees away,
  and there the last digit decides: 4 minus 0.000000000000003 is too near. The mathematics of Linux and of Windows (here Wine's) differ in it, so on Windows the tools ask the game about
  another spot than in the recording. For a match it means nothing, both spots are good. With `>= gap - 1e-6` in both lines, all computers ask the same. That was tried with 600 seas that
  fill with fleets, on Linux and with the Windows builds of 3.10 and 3.15: 5 differed before, and none after. But then the tools ask for other spots than before on Linux too, and the
  session has to be recorded again: `python -m defcon_testkit.record tools commands`.

## What differs, and may

- What argparse writes. Before 3.13 the help says `-o FILE, --out FILE`, later `-o, --out FILE`. The columns are others before 3.12. From 3.14 on it has colours at a terminal. After a
  wrong word, 3.12 lists the right ones without quotes. No text of ours depends on it, and the golden file of the commands leaves the quotes out.
- From 3.14 on, argparse takes `-21,44.5` for a value and not for an option. `defcon` protects positions on every version. The other commands have no use for one. Of the 20,000 command lines
  nothing else is left that two versions understand differently, but what nobody types: `--near=--`, or `--` before the command.
- The bytes of a compressed picture: 3.14 and later come with zlib-ng on Windows. No test compares them.

## Looked for, and not found

- **Syntax newer than 3.10**: every file of `ai/` and `dev/` compiles on each of the six with warnings as errors. `vermin` finds nothing that needs more than 3.10, and `ruff` neither.
- **Library calls newer than 3.10**, or gone since: mypy for each version from 3.10 to 3.15, pyright for 3.10, 3.13 and 3.15. Only number 5 of the list above.
- **Deprecations**: every module imports with `-W error` on all six, compiled anew. On 3.14 and 3.15 all tests pass with every warning as an error, also in the programs that they start.
  Only `ResourceWarning` had to be left out: game clients are meant to live on, and an `HTTPError` that has been read is not closed (`chat_completions.py`). Neither depends on the version.
- **Texts without an encoding**: number 4 above is the only one in the package. In the tests there are 39, all for plain ASCII that the test itself has made.
- **Calls that mean something else now** (searched in the syntax trees): `count` or `flags` by position in `re.sub`, `return` in `finally`, `tarfile`, `utcnow`, `get_event_loop`, `asdict` with
  counters, `partial` as a class attribute. `ipaddress` moved some special blocks between private and public. No address at which a model server can be is among them.
- **Golden texts** that depend on the version: none any more (number 14), all of them are compared in every run above.

## Also tried

One order each, no failure in any of them. With `main` of 09:34 or 10:29 merged:

- **The first releases** 3.10.0, 3.12.0 and 3.13.0, bare. (pytest 9.2 does not run on 3.10.0, whatever the tests are. pytest 9.1 does.)
- **What comes next**, bare: 3.16.0a3, and the free-threaded builds of 3.14.11 and 3.15.3 (after number 15).
- **The lowest versions of the extras** that `pyproject.toml` allows: anthropic 2.0.0, mcp 2.0.0 and pytest 8.0.0 on 3.12, with the tests that use them.
- **Every warning as an error** on 3.14 and 3.15 with all extras, but for those named above.
- **Together with the tests of the branch `cloud/tests`** (a07da78, with `main` of 08:33): 5,080 passed on 3.10 bare and 5,225 on 3.15 with all extras.

Before the merges:

- **The first release of each version**, bare and full: also 3.11.1, 3.14.0 and 3.15.0.
- **Every single test in a random order**, on 3.10, 3.13 and 3.15 with all extras.
- **A computer that is far too slow**: all twelve environments at once on four processors, in a fourth order. Every run took nearly twice as long.
- **`defcon-mcp` as MCP clients use it**: started as a child, and over HTTP with a token, on all six for Linux and on 3.10, 3.13 and 3.15 for Windows.
- **Installing on Windows without a compiler**: everything in `[all]` comes ready-made for each version, for 64 bits, for 32 bits, and for ARM from 3.11 on.

## mypy and pyright

`mypy src` and `pyright src` in `ai/`, on 3.13 with all extras (mypy 2.5.0, pyright 1.1.414), and the same for 3.10. At 56b33c6 they had 10 and 24 complaints, and a few more for 3.10. At
0d47647 mypy has none, and pyright 12, none of them a mistake, for whoever works on these files:

- `autopilot.py:616`: `*goal` in a `lambda`, where `goal` may be None as far as the checker knows. The line before it ends the loop then.
- `camera.py:57`: a list of `Vantage` where one of `Wanted` is asked for. A `Vantage` is a `Wanted`, but a list may be added to.
- `cinema.py:374`, four times: `start` and `aim` are set in a loop that always runs.
- `player/main.py:221`: `Model` has no `beside`. A few lines above it is asked whether this one has.
- `player/main.py:486`: `main` has become too long for pyright. It does not look at what is in it any more. mypy still does.
- `toolbox.py:803`, three times: `sorted` with a key over two lists in one makes it forget what is in them.
- `toolbox.py:832`: `self.board.fleet(id)` in a `lambda`, like the first.

## How to repeat it

```
python3 dev/pythons/run.py                                       # the table for Linux: twelve environments, three orders
python3 dev/pythons/run.py --wine                                # the table for Windows. First: apt-get install wine wine64
python3 dev/pythons/run.py --versions 3.10.0,3.12.0 --orders 1   # any other releases
```

It needs Linux and a connection to PyPI and GitHub, and touches nothing outside of `runs/pythons`, which git does not see. As root it gives each run a network of its own. For Windows it
ends with exit code 1 as long as the nine tests above fail. By hand, for one environment:

```
pip install --upgrade uv && uv python install 3.10
"$(uv python find --managed-python 3.10)" -m venv /tmp/3.10-full && /tmp/3.10-full/bin/pip install -e "ai[all,test]"        # bare: ... install -e ai pytest
cd ai
/tmp/3.10-full/bin/python -m pytest tests/unit tests/recorded -q                                                            # also with the files as a list, in any order
/tmp/3.10-full/bin/python -W error -c "import defcon_ai, defcon_ai.cli, defcon_ai.doctor"                                   # with PYTHONPYCACHEPREFIX in an empty folder, and every module
/tmp/3.10-full/bin/python -m defcon_ai doctor --no-start
```

Whoever has only one Python at hand can still catch the two likeliest mistakes, in seconds:

- `ruff check --target-version py310 --select E9 ai/src ai/tests` refuses syntax that 3.10 does not have, such as the same quotes inside and outside of an f-string, which 3.12 and later
  accept without a word.
- `mypy --platform win32 tests | grep "Module has no attribute"` in `ai/` finds names in the tests that Windows does not have, such as `signal.SIGKILL`. It finds none now. (In `src` there are a
  few, all of them where the program knows that it is not on Windows.)
