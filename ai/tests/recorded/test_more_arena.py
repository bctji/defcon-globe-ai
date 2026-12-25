"""One match of the arena with nothing missing but the engine: the command, the game client and the player are programs of their own, and the client speaks from a tape."""

from __future__ import annotations

import json
import re
import signal
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import arena, launcher
from defcon_testkit import TESTS, defect

SOURCE = str(Path(launcher.__file__).parent.parent)

# A lobby until everybody is ready. Then a match, until its player has gone, or has looked at the board three times with nothing more to order
CLIENT = """
import sys, threading
sys.path[:0] = {paths!r}
from defcon_testkit.server import TapeServer
from defcon_testkit.world import World, is_order

game = TapeServer(World.at("match", "defcon1_begins", obliging=True), port=int(sys.argv[sys.argv.index("--api-port") + 1]))
stopped = threading.Event()

def status(params):
    answer = game.world.answer("status", params)
    players = {{number for number, method, given in game.seen if method == "hello" and given["client"] not in ("defcon-arena", "launcher")}}
    ordered = looks = 0
    for method in (method for number, method, _ in game.seen if number in players):
        ordered, looks = ordered + is_order(method), 0 if is_order(method) else looks + (method == "state")
    gone = players and game.connections < 2                     # Only the arena is there
    answer["result"]["phase"] = "lobby" if not game.asked("ready") else "finished" if gone or looks > (2 if ordered else 20) else "playing"
    return answer

game.answers["status"] = status
game.answers["quit"] = lambda params: (stopped.set(), {{"result": {{}}}})[1]
stopped.wait(60)
threading.Timer(0.1, game.close).start()
"""

Play = Callable[[str], tuple[dict[str, Any], str]]


@pytest.fixture
def play(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Play:
    """Plays a match with `defcon-arena play`. Returns its line in the results file, and what the player has written."""
    program = tmp_path / "client.py"
    program.write_text(CLIENT.format(paths=[str(TESTS), SOURCE]), encoding="utf-8")
    for name in ("DEFCON_GAME", "DEFCON_DATA", "DEFCON_API", "DEFCON_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DEFCON_HEADLESS", str(program))
    monkeypatch.setenv("PYTHONPATH", SOURCE)
    monkeypatch.setattr(arena, "seconds_until", lambda deal, now: 0.0)          # The deal is that of the tape, whenever we begin
    monkeypatch.setattr(arena, "LOOK_EVERY", 0.05)
    monkeypatch.setattr(signal, "signal", lambda *_: None)      # The command wants to hear of every wish to end it, and here it runs in the process of the tests

    def begin(player: str) -> tuple[dict[str, Any], str]:
        out = tmp_path / "results.jsonl"
        words = ["play", "--matches", "1", "--pilot", f"Tester={player}", "--territory", "europe", "--real-limit", "60"]
        assert arena.main([*words, "--first-port", str(launcher.free_port(0)), "--out", str(out)]) == 0
        assert launcher.running() == []
        [result] = map(json.loads, out.read_text(encoding="utf-8").splitlines())
        return result, (tmp_path / "results" / "0001-Tester.log").read_text(encoding="utf-8")

    return begin


def test_a_built_in_player_plays_a_match_in_a_process_of_its_own(play: Play) -> None:
    """With the copy of the code that was made when the arena began, on the words of the command line: the fiercest one lets the silos fire at once."""
    result, said = play("autopilot:fierceness=1,seed=7")
    pilot = result["pilots"][0]
    assert (result["ended"], result["trouble"], pilot["exit"], pilot["settings"]) == ("finished", [], 0, {"fierceness": 1.0, "seed": 7}), said
    assert pilot["did"]["autopilot"] and pilot["looks"] and not pilot["went_wrong"]
    assert re.search(r"missiles \((?:launch|doomsday)\) ordered from \d silos", said), said


@defect("arena.py:682-721", "the arena keeps the seat in every client that it starts (`launcher.sit`), and `defcon autopilot`, which the text of the module names first "
                            "as a pilot, does not sit down where somebody sits. It ends at once, the match is played with an empty seat, and counts")
def test_the_autopilot_of_the_command_line_gets_the_seat_that_it_was_started_for(play: Play) -> None:
    result, said = play(f"run:{sys.executable} -m defcon_ai autopilot")
    assert result["pilots"][0]["exit"] == 0 and "The autopilot plays." in said, said
