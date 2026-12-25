"""Every command of a shell that gives an order, played at a moment at which the game accepts it.

The recorded session at a shell (test_commands.py) goes through a whole match in a minute, so many of its orders come too early and are refused before they get to the game. That hid a command that did
not work at all: no `defcon strike` had fired for hours, and the session was content, because at DEFCON 5 the answer was the right one. Here every order has to arrive.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import cli
from defcon_ai import client as client_module
from defcon_testkit.record import command
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import tape
from defcon_testkit.world import World, is_order

ORDERS = [                          # The words, a moment of a tape at which they are possible, and what the game has to be asked to do
    (("place", "silo", "6"), ("match", "defcon5_empty"), "place"),
    (("place", "fleet", "--ships", "sub,sub"), ("match", "defcon5_empty"), "place_fleet"),
    (("move", "f0", "Norwegian Sea"), ("seas", "waiting"), "move_fleet"),
    (("order", "f0", "move", "--to", "Norwegian Sea"), ("seas", "waiting"), "move_fleet"),
    (("order", "all silos", "set_state", "--state", "launch"), ("match", "defcon1_begins"), "set_state"),
    (("order", "all airbases", "attack", "--state", "fighters", "--to", "towards t1"), ("match", "defcon3_scouting"), "attack"),
    (("order", "all silos", "cancel"), ("match", "defcon1_begins"), "clear_orders"),
    (("order", "all fighters", "land"), ("match", "fighters"), "land"),
    (("order", "all fighters", "move", "--to", "towards t1"), ("match", "fighters"), "move"),
    (("strike", "t1"), ("match", "defcon1_begins"), "attack"),
    (("chat", "Good", "luck"), ("match", "defcon3_scouting"), "chat"),
    (("diplomacy", "ceasefire", "t1"), ("match", "defcon3_scouting"), "ceasefire"),
    (("diplomacy", "end_ceasefire", "t1"), ("match", "defcon3_scouting"), "ceasefire"),
    (("diplomacy", "leave_alliance"), ("seats", "allies"), "propose"),
    (("diplomacy", "vote_yes"), ("seats", "open_vote"), "vote"),
    (("speed", "5"), ("match", "defcon3_scouting"), "set_speed"),
]
ONLY_LOOK = {"client", "doctor", "status", "games", "map", "memory", "look", "units", "enemies", "cities", "targets", "report", "watch", "wait", "orders", "api",
             "replays"}                             # It lists recordings and plays one again to compare: no order to a match (test_replays.py)
PLAYED_ELSEWHERE = {"join", "autopilot"}          # test_lobby.py and test_client.py, test_commands.py


@pytest.fixture
def shell(server: Callable[..., TapeServer], capsys: pytest.CaptureFixture[str], clock: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., tuple[TapeServer, int, str]]:
    for module in (cli, client_module):
        monkeypatch.setattr(module, "time", clock)
    for name in ("DEFCON_API", "DEFCON_API_TOKEN", "DEFCON_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))

    def run(where: tuple[str, str], *words: str) -> tuple[TapeServer, int, str]:
        name, moment = where
        if moment == "fighters":
            moment = next(moment for moment in tape(name).moments if any(unit["type"] == "fighter" for unit in (World.at(name, moment).result("state")["units"] if moment.startswith("defcon") else [])))
        game = server(name, moment, obliging=True)
        capsys.readouterr()
        code = command([*words, "--api", game.address])
        printed = capsys.readouterr()
        return game, code, printed.out + printed.err

    return run


@pytest.mark.parametrize("words, where, wanted", ORDERS, ids=lambda value: " ".join(value) if isinstance(value, tuple) else None)
def test_an_order_from_a_shell_reaches_the_game(shell: Callable[..., tuple[TapeServer, int, str]], words: tuple[str, ...], where: tuple[str, str], wanted: str) -> None:
    game, code, printed = shell(where, *words)
    given = [order["method"] for method, params in game.world.orders() for order in (params["orders"] if method == "batch" else [{"method": method}])]
    assert wanted in given, f"the game was asked for {given or 'nothing'}, and the command said: {printed}"
    assert code == 0, printed


def test_no_command_that_gives_orders_is_left_out() -> None:
    """A new one belongs into the list above, unless it only looks, or the game has done what it says in the recorded session."""
    commands = next(action for action in cli.build_parser()._actions if isinstance(action, argparse._SubParsersAction)).choices
    names = {parser: name for name, parser in reversed(commands.items())}                  # `launch` is another word for `strike`, and the same parser
    done = {next(word for word in call.what["words"] if not word.startswith("-")) for call in tape("commands").calls
            if any(is_order(exchange.method) and not exchange.refused for exchange in World.during("commands", call).exchanges)}
    assert set(names.values()) - ONLY_LOOK - PLAYED_ELSEWHERE - done <= {words[0] for words, _, _ in ORDERS}
    actions = {action.dest: set(action.choices) for name in ("order",) for action in commands[name]._actions if action.choices and action.dest == "action"}
    assert actions["action"] == {words[2] for words, _, _ in ORDERS if words[0] == "order"}
