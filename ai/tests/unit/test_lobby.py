"""Names of territories, and what is said about a lobby."""

from __future__ import annotations

import pytest

from defcon_ai import session
from defcon_ai.models import TERRITORY_NAMES, Seat, Status
from defcon_ai.places import TERRITORIES
from defcon_ai.session import describe_lobby, host, invitation, room_for, territory_name
from defcon_ai.tooling import ToolFailure


@pytest.mark.parametrize("name", TERRITORY_NAMES)
def test_every_territory_has_its_name(name: str) -> None:
    words = name.replace("_", " ")
    for text in (name, name.upper(), words, words.title(), name.replace("_", "-"), f"  {words} "):
        assert territory_name(text) == name


@pytest.mark.parametrize("text, name", [("asia", "south_asia"), ("Southern Asia", "south_asia"), ("USA", "north_america"), ("America", "north_america")])
def test_other_names_that_people_use(text: str, name: str) -> None:
    assert territory_name(text) == name


@pytest.mark.parametrize("text", ["", "atlantis", "north", "eu rope"])
def test_territories_that_do_not_exist(text: str) -> None:
    with pytest.raises(ToolFailure) as refused:
        territory_name(text)
    assert all(name in refused.value.message for name in TERRITORY_NAMES), "the text lists what there is"


def test_who_is_in_the_lobby() -> None:
    status = Status(phase="lobby", teams=[Seat(id=0, name="Guest", kind="human", alliance=1, ready=True, territories=["europe", "africa"]), Seat(id=1, name="Claude", kind="me", alliance=2), Seat(id=2, name="Player 2", kind="cpu", alliance=3),
                                          Seat(id=3, name="?", kind="robot")])
    assert describe_lobby(status).splitlines() == [
        '  t0 "Guest" (player): europe, africa, alliance 1, ready',
        '  t1 "Claude" (you): no territory yet, alliance 2, not ready',
        '  t2 "Player 2" (computer): no territory yet, alliance 3, not ready',
        '  t3 "?" (robot): no territory yet, alliance -1, not ready',
        "  free: north_america, south_america, russia, south_asia",
        "  Players can talk, persons and language models: the game does not say which they are. The computer players are scripts and never answer."]


def test_an_empty_lobby_and_a_full_one() -> None:
    assert describe_lobby(Status()) == f"  free: {', '.join(TERRITORIES)}"
    full = Status(teams=[Seat(id=index, name=name, territories=[name]) for index, name in enumerate(TERRITORY_NAMES)])
    assert "free" not in describe_lobby(full)


def test_what_to_tell_friends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "own_addresses", lambda: [("100.64.0.7", "Tailscale"), ("192.168.1.5", "local network")])
    assert invitation(5010) == "Friends can join at 100.64.0.7 (Tailscale), 192.168.1.5 (local network), UDP port 5010."
    assert invitation(5011, password=True) == "Friends can join at 100.64.0.7:5011 (Tailscale), 192.168.1.5:5011 (local network), with the password, UDP."
    monkeypatch.setattr(session, "own_addresses", lambda: [])
    assert invitation(5012) == "This computer has no network address that others could use. The match runs on port 5012."


@pytest.mark.parametrize("computers, options, room", [(0, None, None), (1, None, None), (2, None, 4), (3, None, 5), (4, None, 6), (5, None, 6), (2, {"TerritoriesPerTeam": 2}, None), (1, {"TerritoriesPerTeam": 3}, None)])
def test_there_is_room_for_a_friend_where_there_is_land_for_him(computers: int, options: dict[str, int] | None, room: int | None) -> None:
    """None: the three teams that the game takes by itself will do."""
    assert room_for(computers, options) == room


def test_a_match_that_no_program_can_play_is_not_opened() -> None:
    class Nobody:
        def __getattr__(self, name: str) -> None:
            raise AssertionError("the game was asked for something")

    for wrong, words in (({"computer_players": 6}, "there can be 5 computer players"), ({"options": {"LaunchCodes": 1}}, "needs launch codes")):
        with pytest.raises(ToolFailure, match=words):
            host(Nobody(), **wrong)                                     # type: ignore[arg-type]
