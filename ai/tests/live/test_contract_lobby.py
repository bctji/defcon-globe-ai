"""Getting into a match: hosting, options, seats, a second player, passwords, and what everybody hears when somebody leaves."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterator

import pytest

from defcon_ai import launcher, session
from defcon_ai.client import GameClient
from defcon_ai.errors import ApiError
from defcon_ai.models import TERRITORY_NAMES, Status

from .contract import (LISTING, OPTION, SEAT, STATUS, an_event, drift, drift_of_all, eventually, guest_info, newest, nothing_drifted,  # noqa: F401 - fixtures
                      raw_events, refused_with, to_idle)

OPTIONS = ["ServerName", "AdvertiseOnInternet", "AdvertiseOnLAN", "GameMode", "MaxTeams", "TerritoriesPerTeam", "CitiesPerTerritory", "PopulationPerTerritory", "CityPopulations",
           "RandomTerritories", "PermitDefection", "RadarSharing", "GameSpeed", "SlowestSpeed", "ScoreMode", "VictoryTrigger", "VictoryTimer", "MaxGameRealTime", "VariableUnitCounts",
           "WorldScale", "MaxSpectators", "SpectatorChatChannel", "TeamSwitching", "ServerPassword", "LaunchCodes"]
DEFAULTS = {"MaxTeams": 3, "TerritoriesPerTeam": 1, "CitiesPerTerritory": 25, "PopulationPerTerritory": 100, "RadarSharing": 1, "GameSpeed": 0, "SlowestSpeed": 1, "ScoreMode": 0,
            "VictoryTrigger": 20, "VictoryTimer": 45, "LaunchCodes": 0, "PermitDefection": 1}


def option(client: GameClient, name: str) -> Any:
    return next(entry["value"] for entry in client.options() if entry["name"] == name)


def my_seat(client: GameClient) -> Any:
    return next((seat for seat in client.status().teams if seat.kind == "me"), None)


@pytest.fixture
def lobby(game: GameClient) -> GameClient:
    """A lobby of our own with our seat in it."""
    game.host_game("Lobby")
    game.wait_for_phase("lobby")
    return game


@pytest.fixture
def guest(guest_info: launcher.ClientInfo) -> Iterator[GameClient]:  # noqa: F811
    with GameClient(port=guest_info.port, name="guest") as client:
        to_idle(client)
        try:
            yield client
        finally:
            to_idle(client)


# ---------------------------------------------------------------------------------------------------------------------
# Alone


def test_the_way_into_a_lobby(game: GameClient) -> None:
    """idle, connecting, lobby, and our seat comes a moment after the lobby: `wait_for_phase` waits for it."""
    since = newest(game)
    port = game.host_game("Lobby")
    assert port > 0
    status = game.wait_for_phase("lobby")
    nothing_drifted(drift(STATUS, status.raw, "status") + drift_of_all(SEAT, status.raw["teams"], "status.teams"))
    assert status.team is not None and status.connection is not None and (status.connection.port, status.connection.hosting) == (port, True)
    assert (status.time, status.defcon, status.speeds_allowed) == (0.0, 5, []), "Status fills in what the lobby leaves null"
    assert [event["data"]["phase"] for event in raw_events(game, since, "phase")] == ["connecting", "lobby"]
    game.leave()
    assert an_event(game, since, "phase", phase="idle")


def test_a_second_match_is_refused_with_the_code_that_the_tools_look_for(lobby: GameClient) -> None:
    """mcp_server.py turns `wrong_phase` from host and join into "You are in a match already"."""
    refused_with(lobby, "wrong_phase", "host")
    refused_with(lobby, "wrong_phase", "join", host="127.0.0.1")


def test_orders_and_looking_have_to_wait_for_the_match(lobby: GameClient) -> None:
    for method, params in (("state", {}), ("unit", {"id": 1}), ("place", {"type": "silo", "lon": 10, "lat": 50}), ("set_speed", {"speed": 5}), ("propose", {"what": "leave"})):
        refused_with(lobby, "wrong_phase", method, **params)
    waited = lobby.wait(until=["phase"], timeout_real=0.1)
    assert (waited.reason, waited.time) == ("timeout", 0), "but `wait` works in the lobby: the tools wait there for the match to begin"


def test_the_options_of_a_match(lobby: GameClient) -> None:
    entries = lobby.options()
    nothing_drifted(drift_of_all(OPTION, entries, "options"))
    assert [entry["name"] for entry in entries] == OPTIONS
    values = {entry["name"]: entry["value"] for entry in entries}
    assert {name: values[name] for name in DEFAULTS} == DEFAULTS
    fixed = {entry["name"] for entry in entries if not entry["editable"]}
    assert fixed == {"RadarSharing", "GameSpeed", "VariableUnitCounts", "WorldScale", "TeamSwitching"}, "what GameMode 0 does not let anybody change"


def test_set_option(lobby: GameClient) -> None:
    lobby.set_option("VictoryTimer", 30)
    eventually(lambda: option(lobby, "VictoryTimer") == 30, "the option has its new value")
    refused_with(lobby, "bad_params", "set_option", name="VictoryTimer", value=601)
    refused_with(lobby, "bad_params", "set_option", name="NoSuchThing", value=1)
    refused_with(lobby, "not_permitted", "set_option", name="RadarSharing", value=2)


def test_the_options_of_host_take_a_few_seconds(game: GameClient) -> None:
    """`host` answers at once, but the options go to the server one after the other: whoever is ready at once still gets them, because the
    match takes longer to begin."""
    game.host_game("Options", max_teams=2, options={"SlowestSpeed": 0, "VictoryTimer": 30})
    game.wait_for_phase("lobby")
    began = time.monotonic()
    eventually(lambda: (option(game, "SlowestSpeed"), option(game, "VictoryTimer"), option(game, "MaxTeams")) == (0, 30, 2), "the options of `host` are set")
    assert time.monotonic() - began < 6.0, "it took about 2.5 seconds in build 5b"


def test_a_match_that_may_be_paused(game: GameClient) -> None:
    """The MCP server hosts with SlowestSpeed 0, and pace.py looks for 0 in `speeds_allowed`."""
    session.host(game, "Pause", None, 1, {"SlowestSpeed": 0})
    session.enter_lobby(game, "Tester", ["europe"], None, True)
    status = game.wait_for_phase("playing")
    assert status.speeds_allowed == [0, 1, 5, 10, 20]
    game.set_speed(0)
    eventually(lambda: game.status().speed == 0, "the match stands still")
    spot = game.suggest_placement("silo")[0]
    refused_with(game, "not_permitted", "place", type="silo", lon=spot.lon, lat=spot.lat)
    assert game.wait(seconds=1, timeout_real=0.3).reason == "timeout", "no game time passes"
    game.set_speed(1)
    eventually(lambda: game.status().speed == 1, "the match goes on")
    game.place("silo", spot.lon, spot.lat)


def test_a_seat_in_the_lobby(lobby: GameClient) -> None:
    lobby.set_name("Grüße 50% 😀")
    eventually(lambda: my_seat(lobby).name.startswith("Grusse 50"), "the name has arrived, in plain letters")
    refused_with(lobby, "bad_params", "set_name", name="x" * 48)
    refused_with(lobby, "bad_params", "set_name", name="  ")
    lobby.set_name("x" * 47)
    lobby.set_territory("europe")
    eventually(lambda: my_seat(lobby).territories == ["europe"], "we have Europe")
    lobby.set_territory("africa")
    eventually(lambda: my_seat(lobby).territories == ["africa"], "a second choice takes the place of the first where a team has one territory")
    lobby.set_territory("africa", False)
    eventually(lambda: my_seat(lobby).territories == [], "we gave it back")
    lobby.set_alliance(4)
    eventually(lambda: my_seat(lobby).alliance == 4, "we are in alliance 4")
    refused_with(lobby, "bad_params", "set_alliance", alliance=6)
    refused_with(lobby, "bad_params", "set_territory", territory="Europe")
    for name in TERRITORY_NAMES:
        lobby.set_territory(name)


def test_computer_players(lobby: GameClient) -> None:
    lobby.add_ai(2)
    eventually(lambda: len(lobby.status().teams) == 3, "two computer players are there")
    teams = lobby.status().teams
    assert [seat.kind for seat in teams] == ["me", "cpu", "cpu"]
    refused_with(lobby, "none_left", "add_ai", count=1)
    refused_with(lobby, "bad_params", "add_ai", count=7)
    refused_with(lobby, "bad_params", "remove_ai", team=teams[0].id)
    lobby.remove_ai(teams[2].id)
    eventually(lambda: len(lobby.status().teams) == 2, "one of them is gone")


@pytest.mark.parametrize("count", [1, 2, pytest.param(5, marks=pytest.mark.xfail(strict=False, reason="drift: session.host leaves MaxTeams at 3, so 3 and more computer players "
                                                                                                      "are refused with none_left, and host_match offers up to 5"))])
def test_hosting_against_as_many_computer_players_as_the_tools_offer(game: GameClient, count: int) -> None:
    session.host(game, "Crowd", None, count, {"SlowestSpeed": 0})
    eventually(lambda: len(game.status().teams) == count + 1, f"{count} computer players are there")


def test_tournament_mode_cannot_be_hosted_directly(game: GameClient) -> None:
    """The engine sets AdvertiseOnLAN itself and then finds that this mode does not allow it. `set_option` in the lobby works."""
    refused_with(game, "not_permitted", "host", options={"GameMode": 5})
    refused_with(game, "not_permitted", "host", options={"RadarSharing": 2})
    refused_with(game, "bad_params", "host", options={"NoSuchThing": 1})
    refused_with(game, "bad_params", "host", name="x" * 24)
    refused_with(game, "bad_params", "host", password="x" * 16)
    refused_with(game, "bad_params", "host", max_teams=7)


# ---------------------------------------------------------------------------------------------------------------------
# With a second player


def test_a_wrong_password_is_not_connected(lobby: GameClient, guest: GameClient) -> None:
    lobby.set_option("ServerPassword", "secret")
    eventually(lambda: option(lobby, "ServerPassword") == "(set)", "the password is set, and nobody can read it")
    connection = lobby.status().connection
    assert connection is not None
    with pytest.raises(ApiError) as refused:
        session.join(guest, f"127.0.0.1:{connection.port}", "wrong")
    assert refused.value.code == "not_connected" and "password" in refused.value.message.lower()
    status = session.join(guest, f"127.0.0.1:{connection.port}", "secret")
    assert status.phase == "lobby" and status.connection is not None and not status.connection.hosting


def test_a_second_player_in_the_lobby(lobby: GameClient, guest: GameClient) -> None:
    connection = lobby.status().connection
    assert connection is not None
    guest.join("127.0.0.1", connection.port)
    status: Status = guest.wait_for_phase("lobby")
    assert len(eventually(lambda: lobby.status().other_humans, "the host sees the guest")) == 1
    assert status.team != lobby.status().team
    for method, params in (("add_ai", {}), ("remove_ai", {"team": 0}), ("set_option", {"name": "MaxTeams", "value": 2})):
        refused_with(guest, "not_permitted", method, **params)
    lobby.set_territory("europe")
    eventually(lambda: any("europe" in seat.territories for seat in guest.status().teams), "the guest sees who has Europe")
    refused_with(guest, "not_permitted", "set_territory", territory="europe")
    # What `find_games` says is up to three seconds old, so the guest may not be in it yet
    found = eventually(lambda: next((game for game in guest.find_games(1.0) if game.port == connection.port and game.teams == 2), None),
                       "the match is on the local network, with both players")
    nothing_drifted(drift(LISTING, found.raw, "find_games"))
    assert (found.name, found.max_teams, found.password, found.in_progress) == ("Lobby", 3, False, False)


def test_a_change_of_an_option_that_goes_back_at_once_is_lost(lobby: GameClient) -> None:
    """`set_option` compares with the value that the client still sees, which is the old one for some tenths of a second, and drops what seems to be no change.
    If this fails with 45, the engine has been repaired: then take it out of the documents."""
    def minutes() -> int:
        return next(option["value"] for option in lobby.options() if option["name"] == "VictoryTimer")

    assert minutes() == 45
    lobby.set_option("VictoryTimer", 30)
    lobby.set_option("VictoryTimer", 45)
    eventually(lambda: minutes() == 30, "the first change is there")
    time.sleep(1.0)
    assert minutes() == 30
    lobby.set_option("VictoryTimer", 45)
    eventually(lambda: minutes() == 45, "later it works")


def test_when_the_host_leaves(lobby: GameClient, guest: GameClient) -> None:
    """The others are thrown out, with the reason in `status.error` and in the event. A `wait` that is running comes back with the reason
    "phase", one that begins later is refused, although there is an event that it could return."""
    connection = lobby.status().connection
    assert connection is not None
    guest.join("127.0.0.1", connection.port)
    guest.wait_for_phase("lobby")
    since = newest(guest)
    with ThreadPoolExecutor(1) as other:
        waiting = other.submit(guest.wait, until=["launch"], timeout_real=10.0, since=since)
        time.sleep(0.5)
        lobby.leave()
        waited = waiting.result()
    assert waited.reason == "phase"
    refused_with(guest, "not_connected", "wait", since=since)
    status = guest.wait_for_phase("idle")
    assert status.error, "status.error says why"
    assert an_event(guest, since, "phase", phase="idle")["data"]["error"] == status.error


def test_when_a_player_leaves_a_running_match_the_computer_takes_his_place(lobby: GameClient, guest: GameClient) -> None:
    """pace.py lets a match stand still as soon as no other human plays."""
    connection = lobby.status().connection
    assert connection is not None
    guest.join("127.0.0.1", connection.port)
    guest.wait_for_phase("lobby")
    lobby.ready()
    guest.ready()
    for client in (lobby, guest):
        client.wait_for_phase("playing")
    assert len(lobby.status().other_humans) == 1
    team = guest.status().team
    guest.leave()
    eventually(lambda: not lobby.status().other_humans, "nobody else plays any more")
    assert next(seat.kind for seat in lobby.status().teams if seat.id == team) == "cpu"

    # The same player may come back and has his seat again. A newcomer only watches: see test_contract_events.py
    guest.join("127.0.0.1", connection.port)
    status = guest.wait_for_phase("playing", timeout=30.0)
    assert (status.team, status.spectator) == (team, False)
