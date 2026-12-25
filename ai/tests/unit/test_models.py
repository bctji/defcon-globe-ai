"""The answers of the game as typed objects. The API may grow at any time, and an older game leaves things out: neither may break anything."""

from __future__ import annotations

import base64
import dataclasses
from typing import Any

import pytest

from defcon_ai import models
from defcon_ai.models import City, Enemy, Event, Missile, Picture, Record, Seat, State, Status, Unit, UnitDetails, Waited

KINDS: list[type[Record]] = [kind for kind in vars(models).values() if isinstance(kind, type) and issubclass(kind, Record) and kind is not Record]


@pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.__name__)
def test_an_empty_answer_gives_an_object_with_defaults(kind: type[Record]) -> None:
    empty = kind.read({})
    assert empty == kind() and empty.raw == {}


@pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.__name__)
def test_null_is_like_nothing(kind: type[Record]) -> None:
    """The game sends null for what it does not know, and the default says what that means here."""
    names = [field.name for field in dataclasses.fields(kind) if field.name != "raw"]
    assert kind.read(dict.fromkeys(names)) == kind()


@pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.__name__)
def test_new_fields_are_kept_but_do_no_harm(kind: type[Record]) -> None:
    answer = {"a_field_of_tomorrow": [1, 2, {"x": 3}], "raw": "a field that is called like ours"}
    read = kind.read(answer)
    assert read == kind()
    assert read.raw == answer, "readable all the same"


@pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.__name__)
def test_lists_and_tables_are_not_shared(kind: type[Record]) -> None:
    one, two = kind(), kind()
    for field in dataclasses.fields(kind):
        value = getattr(one, field.name)
        if isinstance(value, (list, dict)):
            assert value is not getattr(two, field.name), field.name


def test_zero_false_and_empty_are_values() -> None:
    """Only null means "not given"."""
    unit = Unit.read({"id": 0, "nukes": 0, "fuel": 0.0, "state": "", "fleet": 0})
    assert (unit.id, unit.nukes, unit.fuel, unit.state, unit.fleet) == (0, 0, 0.0, "", 0)
    assert Unit.read({"id": 5}).nukes is None, "a unit that has no missiles at all"
    assert Missile.read({"visible": False}).visible is False and Missile.read({"visible": None}).visible is True


def test_status_with_its_parts() -> None:
    status = Status.read({"phase": "playing", "connection": {"host": "10.0.0.7", "port": 5010, "in_sync": False}, "winner": 0, "speed_requests": {"0": 5},
                          "teams": [{"id": 0, "kind": "me", "territories": ["europe"]}, {"id": 1, "kind": "human", "name": "Guest"}, {"id": 2, "kind": "cpu"}]})
    assert status.connection is not None and (status.connection.host, status.connection.in_sync) == ("10.0.0.7", False)
    assert [seat.kind for seat in status.teams] == ["me", "human", "cpu"]
    assert status.other_humans == [Seat(id=1, kind="human", name="Guest")]
    assert status.winner == 0, "team 0 can win"
    assert Status.read({"connection": None, "teams": None}).teams == []


def test_an_idle_client_says_mostly_null() -> None:
    """As preview 5b answers `status` outside of a match."""
    status = Status.read({"phase": "idle", "connection": None, "team": None, "name": None, "spectator": False, "time": None, "clock": None, "defcon": None, "next_defcon_in": None, "speed": None, "speed_requests": {},
                          "speeds_allowed": [], "teams": [], "spectators": [], "victory_timer": None, "winner": None, "draw": False, "error": None, "can_see": False})
    assert (status.phase, status.team, status.name, status.time, status.defcon, status.can_see) == ("idle", None, "", 0.0, 5, False)


def test_state_with_all_sections_and_with_none() -> None:
    everything: dict[str, Any] = {"time": 61.5, "defcon": 3, "me": {"team": 2, "units_left": {"silo": 1}}, "teams": [{"id": 1}], "units": [{"id": 57, "type": "silo"}], "fleets": [{"id": 0, "units": [3, 4]}],
                                  "allies": [{"id": 9}], "enemies": [{"id": 210, "type": "radar"}], "nukes": [{"id": 301, "mine": True}], "cities": [{"id": 100004, "name": "Paris"}], "votes": [{"vote": 0}]}
    state = State.read(everything)
    assert state.me is not None and state.me.team == 2 and state.me.units_left == {"silo": 1}
    assert [type(part[0]).__name__ for part in (state.teams, state.units, state.fleets, state.allies, state.enemies, state.nukes, state.cities)] == ["Team", "Unit", "Fleet", "Enemy", "Enemy", "Missile", "City"]
    assert state.votes == [{"vote": 0}] and state.raw == everything
    assert State.read({"time": 5, "defcon": 4, "me": None, "units": None}) == State(time=5.0, defcon=4)


def test_unit_details() -> None:
    unit = UnitDetails.read({"id": 57, "type": "silo", "ready_in": 3, "switching_in": 340, "states": [{"name": "launch", "left": 20, "allowed": False, "reason": "too early"}, {"name": "defend"}]})
    launch, defend = unit.option("launch"), unit.option("defend")
    assert launch is not None and (launch.left, launch.allowed, launch.reason) == (20, False, "too early")
    assert defend is not None and (defend.left, defend.allowed) == (-1, True), "-1 is no limit"
    assert unit.option("doomsday") is None
    assert unit.busy_for == 340


def test_waiting_and_its_events() -> None:
    waited = Waited.read({"reason": "event", "time": 12, "last": 7, "events": [{"event": "defcon", "seq": 7, "time": 12, "data": {"level": 4}}]})
    assert waited.events == [Event("defcon", 7, 12, {"level": 4})]


def test_a_picture_is_decoded() -> None:
    picture = Picture.read({"data": base64.b64encode(b"\x89PNG...").decode(), "format": "png", "zoom": 3})
    assert picture.image == b"\x89PNG..." and picture.media_type == "image/png" and picture.zoom == 3
    assert Picture().media_type == "image/png" and Picture().image == b""


def test_what_was_received_is_no_part_of_a_comparison() -> None:
    assert City.read({"id": 1, "name": "Paris", "new": 1}) == City.read({"id": 1, "name": "Paris"})
    assert "new" not in repr(City.read({"id": 1, "new": 1}))


def test_names_of_the_game() -> None:
    """The lists that schemas and checks are made of."""
    assert len(set(models.EVENT_NAMES)) == len(models.EVENT_NAMES)
    assert not set(models.BUILDINGS) & set(models.SHIPS) and not set(models.SHIPS) & set(models.AIRCRAFT)
    assert models.SPEEDS == tuple(sorted(models.SPEEDS))
    assert Enemy().visible is False
