"""What the game says to orders that it carries out. The answers are those of build 5b."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai.client import MAX_BATCH, GameClient
from defcon_ai.errors import ApiError
from defcon_ai.models import Answer

SURFACE = "The submarine is on the surface now: everybody can see it on radar, and its fleet has stopped."


class Scripted(GameClient):
    """Gets these answers, one after the other."""

    def __init__(self, *answers: Any) -> None:
        super().__init__()
        self.answers, self.asked = list(answers), list[tuple[str, Any]]()

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        self.asked.append((method, params))
        return self.answers.pop(0)


def test_an_order_can_be_carried_out_with_a_warning() -> None:
    game = Scripted({"ready_in": 10, "warning": SURFACE}, {"already": True}, {"launch_in": 65, "flight_time": 401}, {"distance": 1.8, "eta": 88}, {"left": 9}, {"messages": 2}, None)
    answer = game.set_state(63, "mirv")
    assert (answer.ready_in, answer.warning, answer.already, answer.error) == (10, SURFACE, False, None)
    assert game.set_state(63, "mirv").already
    answer = game.attack(63, 100064)
    assert (answer.launch_in, answer.flight_time, answer.warning) == (65, 401, None)
    assert game.move_fleet(3, -20.0, 40.0).eta == 88
    assert game.place("silo", 8.0, 48.0).left == 9
    assert game.chat("A long speech").messages == 2
    assert game.land(5, 6) == Answer(), "a game that says nothing"
    assert game.asked[2] == ("attack", {"id": 63, "target": 100064})


def test_every_one_of_many_orders_has_its_own_answer() -> None:
    game = Scripted({"results": [{"result": {"launch_in": 35, "flight_time": 512}}, {"error": {"code": "no_such_unit", "message": "There is no unit 99."}},
                                 {"result": {"flight_time": 300, "warning": "It has fuel for 4.8 degrees and this is 5.1 away: it will be lost on the way."}}, {"result": {}}]})
    first, second, third, fourth, fifth = game.give([("attack", {"id": 1, "target": 100001}), ("attack", {"id": 99, "target": 100001}), ("land", {"id": 5, "target": 6}),
                                                     ("clear_orders", {"id": 1}), ("chat", {"text": "Hi"})])
    assert first.error is None and first.launch_in == 35
    assert isinstance(second.error, ApiError) and (second.error.code, second.error.message) == ("no_such_unit", "There is no unit 99.")
    assert third.error is None and third.warning and "fuel" in third.warning
    assert fourth == Answer()
    assert fifth.error and fifth.error.message == "The game gave no answer to this order."


def test_whoever_only_asks_whether_it_worked() -> None:
    results = [{"result": {"launch_in": 35}}, {"error": {"code": "not_permitted", "message": "The match is paused."}}]
    refused = Scripted({"results": results}).batch([("attack", {"id": 1}), ("attack", {"id": 2})])
    assert refused[0] is None and refused[1] is not None and refused[1].code == "not_permitted"


@pytest.mark.parametrize("many", [0, 1, MAX_BATCH, MAX_BATCH + 1, 2 * MAX_BATCH + 5])
def test_long_lists_go_in_parts(many: int) -> None:
    parts = [min(MAX_BATCH, many - start) for start in range(0, many, MAX_BATCH)]
    game = Scripted(*({"results": [{"result": {"left": number}} for number in range(part)]} for part in parts))
    answers = game.give([("place", {"type": "radar"})] * many)
    assert [answer.left for answer in answers] == [number for part in parts for number in range(part)]
    assert [len(params["orders"]) for _, params in game.asked] == parts


def test_the_log_says_whether_there_is_more() -> None:
    event = {"event": "launch", "seq": 7, "time": 1830.0, "data": {"team": 2}}
    game = Scripted({"events": [event], "last": 7, "newest": 9}, {"events": [event], "last": 7, "newest": 9}, None)
    log = game.log(since=6, limit=1)
    assert ([event.seq for event in log.events], log.last, log.newest) == ([7], 7, 9)
    assert game.events(6, 1) == (log.events, 7)
    assert game.events() == ([], 0)
    assert game.asked[0] == ("events", {"since": 6, "limit": 1})
