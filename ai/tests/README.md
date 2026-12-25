# Tests against what the real game says

| folder | what it needs | what it is for |
|---|---|---|
| `unit/` | nothing | pure Python: geometry, names, schemas, budgets, texts |
| `recorded/` | nothing | the package against recordings of the real engine, and against a server that speaks from them and breaks on purpose |
| `live/` | a game client | the package against the engine itself. Skipped where no client can be started |
| `defcon_testkit/` | | the tools behind them: tapes, stand-ins, golden files |

```
python -m pytest tests/unit tests/recorded          # about 4,800 tests, three minutes, no game, no network, no key
python -m pytest tests/live                         # against the game itself, about nine minutes, with defcon-headless
```

These two run in the folder above this one, all other commands below in this one. All are the same in every shell, also on Windows. They need pytest: `python -m pip install -e ".[all,test]"`.
Whoever has used `install.bat` takes `.venv\Scripts\python` for `python`.

Nothing lies in `tests/` itself, so the folder fits next to other tests: files and fixtures may have the same names.
`mock_game.py` checks the code against what we think the game does, the tapes check it against what it did. Both are needed: the
mock can be led into every corner, and a tape cannot be wrong.

The tests of `unit` and `recorded` never connect to the usual port 5030, even if somebody plays there while they run.

## Tapes

A tape is everything that a program and a game client said to each other, word by word. `recorded/data` has twelve, 1 MB together:

| tape | what is on it | to record |
|---|---|---|
| `match` | a whole match from Europe, stopped at 13 turning points from the first second to the final score, then a second match in the same client | 8 min |
| `russia` | the same from Russia, across the date line and around the pole, at 7 points | 7 min |
| `tools` | 125 calls of the model's tools, used well and used wrongly | 2 min |
| `commands` | 78 `defcon` commands at a shell | 40 s |
| `lobby` | from an idle client into a match, with 77 requests that the game refuses | 20 s |
| `seats` | three programs: alliances, votes, whispers, a player who leaves | 1 min |
| `spectator`, `worlds`, `pictures` | somebody who only watches; six teams, three territories each, no opponent; two small pictures | seconds |
| `seas` | where fleets of one to six ships can go | 30 s |
| `wreck` | a false alarm: before DEFCON 1 an aircraft that our own silos have shot down falls on a city of ours | 1 min |
| `perimeter` | the events of the match in which such a wreck set off a dead hand, and with it the war that everybody had held back. No boards | never again |

At a turning point ("moment") the match stood still and was asked everything that our code could want to know. `python -m
defcon_testkit.tape match` tells what is on a tape.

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

No two matches are the same, and one day somebody records these anew. So a test takes times, names and who shot at whom from the tape
(`tape("match").blows(0)` is every nuclear hit on our land), and says what it needs if a match may not have it:
`here.world.suppose("sub", nukes=0)` empties the magazines. Where fleets can go stands only on the tape `seas`. A test that has to know the
match by heart, its numbers and names, carries `@knows("match")`, and is skipped when somebody has recorded that tape anew.

## When a test fails

| it says | what to do |
|---|---|
| The text is not the one in the golden file | Read the difference. If the new text is meant to be: `python -m defcon_testkit.golden --write`, and `git diff recorded/golden` is the review. These files are what a language model reads |
| the program orders ... but on the tape it was ... | A tool or a command gives other orders now. If that is meant to be, record the session again: `python -m defcon_testkit.record tools commands` |
| the tape has no answer to ... | The code asks the game for something new. Add the question to `census` in `record.py`, and record again |
| The game was not asked about ... | A sea in `places.py` has moved: `python -m defcon_testkit.record seas` |
| XPASS(strict) | A known mistake is mended: see "When a test with a mark passes" |
| This test is marked with a known mistake, and fails for another reason | The test broke before its claim. Mend what leads there, not the mark |
| something in `test_physics.py` or `test_rules.py` after a new recording | The game itself has changed: a speed, a range, a price. The test names the constant or the sentence that has to follow |

## Known mistakes

A test for a mistake that is still there says how it should be, and carries `@defect("file.py:lines", "what is wrong")`. It is
expected to fail, and complains when it does not any more. `python -m pytest unit recorded -rx` lists them all.

Such a test has to fail at its last statement, which is its claim, and one that fails before that counts as failed: it would show
nothing, and nobody would notice (`honest.py`). So what the claim takes for granted is checked in statements before it. If the mistake
shows at another line, the mark names a piece of that line: `@defect(..., raises=ValueError, at="journal.write(")`.

## When a test with a mark passes

You have mended something, and a test fails that you never touched, with `[XPASS(strict)]`. That is good news: the test is about the
mistake that you have mended, it was expected to fail, and now it passes. The last lines of the run list all of them:

```
=== mended: 1 ===
These tests are marked with a known mistake and pass now. Take the whole @defect(...) off: ...
  tests/recorded/test_names.py::test_a_territory_is_a_place
      places.py:119-161: five of the six territories are no places, ...
```

1. Read the test. Is what it says of the code really so now, or does it pass by accident? If it is so, delete the decorator `@defect(...)`, all lines of it, and nothing else. The test stays and guards
   what you have mended. Take the import of `defect` away if nobody else in the file uses it.
2. `partly mended` lists tests with several cases of which only some pass. The mark stays until all of them do. "still failing" says which are left.
3. `marks that say something else` lists tests that fail before their claim or with another exception than the mark names. Your change has altered something on the way there. That is for you to mend: in the
   code if it was not meant to change, in the test if it was. Never make a test pass by loosening the mark.
4. Run the file once more. It has to end without `failed`.

To see the mistakes that are left, with file, lines and what is wrong: `python -m pytest unit recorded -rx`. To see how one of them fails: `python -m pytest --runxfail unit/test_geo.py`.

## All tapes anew, after a new version of the engine

With the game client where `defcon client start` finds it:

```
python -m defcon_testkit.record all                         # about half an hour. A match that takes another course is played again by itself
python -m defcon_testkit.golden --write                     # the golden texts follow the new matches. What fails here has to be read: see below
python -m pytest unit recorded                              # and now everything has to pass
```

If the engine plays as before, nothing fails: the tests take times, names and places from the tapes. Some are skipped and say why: they know
the old match by heart (`@knows`), or the new one did not have what they are about. Whoever brings the first kind in line with the new match writes that
down with `python -m defcon_testkit.tape --known`, and they count again. The golden texts all change, since no two matches are alike; read `git diff` of
`golden/tools.txt` and `golden/commands.txt`, that is what a language model reads. What may fail, and what it means:

- `test_physics.py`, `test_rules.py`, `test_threats_*.py`: the game itself has changed, a speed, a range, a price. The test names the constant or the sentence of the rules that has to follow.
- `NotRecorded`: the game was not asked something that the code wants to know. That is for `census` in `record.py`.
- `match ... never came to ...`, from the recorder: four matches in a row lacked a moment that the tests need. The old tape is still there. Try again.

`python -m defcon_testkit.record --list` tells what there is, and `python -m defcon_testkit.record match russia` makes only those two. `python -m defcon_testkit.golden` lists golden
files that no test asks for any more. `perimeter` cannot be made again: it is a piece of history.

## Other recordings

Any program can be recorded, also a language model that plays:

```
python -m defcon_testkit.proxy --to 127.0.0.1:5030 --listen 5040 --out evening.tape.xz
defcon-player --api 127.0.0.1:5040 ...
```
