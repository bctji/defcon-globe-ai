# Tests against what the real game says

| folder | what it needs | what it is for |
|---|---|---|
| `unit/` | nothing | pure Python: geometry, names, schemas, budgets, texts |
| `recorded/` | nothing | the package against recordings of the real engine, and against a server that speaks from them and breaks on purpose |
| `live/` | a game client | the package against the engine itself. Skipped where no client can be started |
| `defcon_testkit/` | | the tools behind them: tapes, stand-ins, golden files |

```
python -m pytest tests/unit tests/recorded          # about 1,900 tests, half a minute, no game, no network, no key
python -m pytest tests/live                         # with defcon-headless
```

Nothing lies in `tests/` itself, so the folder fits next to other tests: files and fixtures may have the same names.
`mock_game.py` checks the code against what we think the game does, the tapes check it against what it did. Both are needed: the
mock can be led into every corner, and a tape cannot be wrong.

The tests of `unit` and `recorded` never connect to the usual port 5030, even if somebody plays there while they run.

## Tapes

A tape is everything that a program and a game client said to each other, word by word. `recorded/data` has ten, 0.6 MB together:

| tape | what is on it | to record |
|---|---|---|
| `match` | a whole match from Europe, stopped at 13 turning points from the first second to the final score, then a second match in the same client | 8 min |
| `russia` | the same from Russia, across the date line and around the pole, at 7 points | 7 min |
| `tools` | 115 calls of the model's tools, used well and used wrongly | 2 min |
| `commands` | 67 `defcon` commands at a shell | 40 s |
| `lobby` | from an idle client into a match, with 77 requests that the game refuses | 20 s |
| `seats` | three programs: alliances, votes, whispers, a player who leaves | 1 min |
| `spectator`, `worlds`, `pictures` | somebody who only watches; six teams, three territories each, no opponent; two small pictures | seconds |
| `seas` | where fleets of one to six ships can go | 30 s |

At a turning point ("moment") the match stood still and was asked everything that our code could want to know. `python -m
defcon_testkit.tape match` tells what is on a tape. It and the other commands below are run in the folder `tests`.

## Writing a test

```python
def test_the_first_report(seat):                            # a real board, reporter and toolbox, at a moment of a tape
    here = seat("match", "defcon3_scouting")
    assert "YOUR FORCES" in here.tools.situation(full=True).text

def test_what_is_ordered(seat):                             # every order is accepted, and units do as they are told
    here = seat("match", "defcon1_begins", obliging=True)
    here.tools.strike(["c1"])
    assert here.world.orders()

def test_a_connection_that_breaks(server, connect):         # a real GameClient at a real TCP server
    game = server("match", "defcon3_scouting")
    game.trouble("status", Trouble.HALF)                    # the next answer breaks off in the middle
    assert connect(game).status().phase == "playing"
```

The stand-ins make nothing up. A question that the tape has no answer to fails the test with `NotRecorded`, which says what the tape
has instead. `world.py` and `server.py` in the kit begin with what they can do.

## When a test fails

| it says | what to do |
|---|---|
| The text is not the one in the golden file | Read the difference. If the new text is meant to be: `DEFCON_TEST_UPDATE=1 python -m pytest tests/recorded`, and `git diff tests/recorded/golden` is the review. These files are what a language model reads |
| the program orders ... but on the tape it was ... | A tool or a command gives other orders now. If that is meant to be, record the session again: `python -m defcon_testkit.record tools commands` |
| the tape has no answer to ... | The code asks the game for something new. Add the question to `census` in `record.py`, and record again |
| The game was not asked about ... | A sea in `places.py` has moved: `python -m defcon_testkit.record seas` |
| XPASS(strict) | A known mistake is mended. Take the `@defect(...)` off the test, and it is an ordinary test |
| something in `test_physics.py` or `test_rules.py` after a new recording | The game itself has changed: a speed, a range, a price. The test names the constant or the sentence that has to follow |

## Known mistakes

A test for a mistake that is still there says how it should be, and carries `@defect("file.py:lines", "what is wrong")`. It is
expected to fail, and complains when it does not any more. `python -m pytest tests/unit tests/recorded -rx` lists them all.

## New recordings

```
python -m defcon_testkit.record --list
python -m defcon_testkit.record match russia                # needs a game client, found as `defcon client start` finds it
DEFCON_TEST_UPDATE=1 python -m pytest ../tests/recorded     # the golden files follow the new match
```

After a new version of the engine, record all of them (20 minutes, and ten more if a match does not come to an end and has to be
played again): what fails then is what has changed. No two matches are the same,
because the computer players are not, so expect a large difference in the golden files, and read the ones for `tools` and
`commands` first. `python -m defcon_testkit.golden` lists golden files that no test asks for any more.

Any program can be recorded, also a language model that plays:

```
python -m defcon_testkit.proxy --to 127.0.0.1:5030 --listen 5040 --out evening.tape.xz
DEFCON_API=127.0.0.1:5040 defcon-player ...
```
