"""The board, fed with real matches: what our side knows, and where the missiles of the others will come down."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import geo
from defcon_ai.autopilot import Reflexes
from defcon_ai.board import ANYWHERE, Board, missiles_left
from defcon_ai.client import GameClient
from defcon_ai.errors import DefconError
from defcon_ai.models import SHIPS, City, State
from defcon_testkit import defect
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import tape
from defcon_testkit.world import RecordedClient, World

Seat = Callable[..., SimpleNamespace]

PLAYED = [(name, moment) for name in ("match", "russia", "seats", "worlds") for moment in tape(name).moments if moment not in ("idle", "lobby")]


def film(name: str) -> Iterator[Board]:
    """A board that sees one look after the other of the first match on a tape, about one per minute of game time."""
    source = tape(name)
    over = next(event["seq"] for event in source.events if event["event"] == "finished")
    status = [exchange for exchange in source.exchanges if exchange.method == "status" and not exchange.refused]
    client = RecordedClient(World(source, [], "nothing yet"))
    board = Board(client)
    for look in source.exchanges:
        if look.method == "state" and not look.params and not look.refused and source.newest(look.place) <= over:
            latest = [exchange for exchange in status if exchange.place <= look.place][-1]
            client.go_to(World(source, [latest, look], f"{name}, at {look.t:.0f} s"))
            board.refresh()
            yield board


# ---------------------------------------------------------------------------------------------------------------------
# At every moment


@pytest.mark.parametrize("name, moment", PLAYED)
def test_what_the_board_says_agrees_with_itself(seat: Seat, name: str, moment: str) -> None:
    board: Board = seat(name, moment).board
    raw = board.state.raw
    assert board.time == raw["time"] and board.me == raw["me"]["team"]
    assert [team.id for team in board.state.teams] == [team["id"] for team in raw["teams"] if team["kind"] != "me"], "we are not among the others"
    assert board.team(board.me) is None and board.team_name(board.me) == "you"
    assert all(board.team_name(team["id"]) == team["name"] for team in raw["teams"] if team["kind"] != "me")
    assert len(board.my_cities()) == sum(city["team"] == board.me for city in raw["cities"]) > 0
    assert {city.team for city in board.enemy_cities()} <= {team.id for team in board.enemies()}
    assert not any(board.is_ally(team.id) for team in board.enemies())
    for unit in board.state.units:
        assert board.unit(unit.id) is unit and board.enemy(unit.id) is None
        assert (unit.type in SHIPS) == (unit.fleet is not None)
        assert 0 <= missiles_left(unit) <= (unit.nukes or 0)
    for fleet in board.state.fleets:
        assert board.fleet(fleet.id) is fleet
        assert all((ship := board.unit(id)) is not None and ship.fleet == fleet.id for id in fleet.units)
    for enemy in board.state.enemies:
        assert board.enemy(enemy.id) is enemy and enemy.team != board.me
    assert board.units("silo", "sub") == [unit for unit in board.state.units if unit.type in ("silo", "sub")]


def test_nothing_is_there_before_a_match(clock: object) -> None:
    for moment in ("idle", "lobby"):
        board = Board(RecordedClient(World.at("lobby", moment)))
        assert board.refresh().phase == moment
        assert board.state == State() and board.incoming() == [] and board.on_the_way() == {} and board.modes("silo") == []


def test_a_match_without_anybody_else(seat: Seat) -> None:
    board: Board = seat("worlds", "nobody_else").board
    assert board.enemies() == board.enemy_cities() == [] and len(board.my_cities()) == 25


def test_three_territories(seat: Seat) -> None:
    board: Board = seat("worlds", "three_lands").board
    assert board.state.me is not None and set(board.state.me.territories) == {"russia", "europe", "south_america"}
    assert len(board.my_cities()) == 75


def test_who_only_watches_has_no_team(seat: Seat) -> None:
    board: Board = seat("spectator", "watching").board
    assert board.status.spectator and board.me == -1 and board.my_cities() == [] and board.state.units == []
    assert len(board.state.teams) == 2


def test_allies_are_no_enemies(seat: Seat) -> None:
    allied: Board = seat("seats", "three_allies").board
    assert [team.id for team in allied.enemies()] == [3] and allied.is_ally(1) and allied.is_ally(2)
    left: Board = seat("seats", "betrayed").board
    assert not left.is_ally(2)
    assert [team.id for team in left.enemies()] == [3], "we hold our fire against the one who left, so he is nobody to shoot at"


# ---------------------------------------------------------------------------------------------------------------------
# Our missiles


@pytest.mark.parametrize("moment", ["defcon1_strike", "defcon1_incoming", "defcon1_cities_hit"])
def test_our_missiles_are_counted_by_where_they_go(seat: Seat, moment: str) -> None:
    here = seat("match", moment)
    ours = [missile for missile in here.board.state.nukes if missile.mine and missile.target]
    coming = here.board.on_the_way()
    assert sum(coming.values()) == len(ours) > 0
    assert set(coming) == {missile.target["id"] for missile in ours}


@pytest.mark.parametrize("name, moment", [("match", "defcon1_cities_hit"), ("russia", "defcon1_incoming"), ("russia", "defcon1_late")])
def test_the_game_counts_them_the_same_way(seat: Seat, name: str, moment: str) -> None:
    """`incoming` of a target is what we have on the way to it, and what is ordered. The game leaves targets that have enough at the end of its list, or out of it."""
    here = seat(name, moment)
    coming = here.board.on_the_way()
    seen = 0
    for exchange in here.world.exchanges:
        if exchange.method == "targets" and not exchange.refused and exchange.result["state"] == "launch":
            for target in exchange.result["targets"]:
                assert target["incoming"] >= coming.get(target["id"], 0), target
                seen += target["incoming"] > 0
    assert seen > 0


# ---------------------------------------------------------------------------------------------------------------------
# Foreign missiles


@dataclass
class Look:
    """What the board knew about foreign missiles at one look."""

    time: float
    missiles: dict[int, dict[str, Any]]                 # Those that the game shows, as it shows them
    tracks: dict[int, tuple[int, int]]                  # Of whom, and how many sightings
    aims: dict[int, tuple[float, float, float, int | None]]     # Where and when we think that it comes down, and on what of ours
    order: list[float | None]                           # Times of `incoming`, in its order
    things: dict[int, tuple[float, float]]


@pytest.fixture(scope="module", params=["match", "russia"])
def looks(request: pytest.FixtureRequest) -> list[Look]:
    """A whole match, watched once for all the tests below: every estimate takes a few milliseconds."""
    return [Look(board.time, {missile["id"]: missile for missile in board.state.raw["nukes"] if not missile["mine"]},
                 {track.id: (track.team, len(track.sightings)) for track in board.tracks.values()},
                 {track.id: (*track.impact, track.impact_at, track.aim.id if track.aim else None) for track in board.tracks.values() if track.impact and track.impact_at is not None},
                 [track.impact_at for track in board.incoming()], {thing.id: (thing.lon, thing.lat) for thing in [*board.state.cities, *board.state.units]})
            for board in film(request.param)]


def test_we_know_where_foreign_missiles_go(looks: list[Look]) -> None:
    """The game says for some missiles what they will hit (`threatens`). The board says the same, and as unsure as the game is of the place."""
    right = wrong = unknown = 0
    apart, late = [], []
    for look in looks:
        for id, missile in look.missiles.items():
            if missile["threatens"] is None:
                continue
            if id not in look.aims:
                unknown += 1
                continue
            lon, lat, when, aim = look.aims[id]
            right, wrong = right + (aim == missile["threatens"]), wrong + (aim != missile["threatens"])
            apart.append(geo.distance(lon, lat, *look.things[missile["threatens"]]))
            if missile["impact_in"] is not None:
                late.append(abs(when - look.time - missile["impact_in"]))
    assert right > 100
    assert not wrong and not unknown
    assert sorted(apart)[len(apart) // 2] < 0.5, "degrees from the city that is hit"
    assert max(late) < 0.1, "seconds from when the game expects it"


@pytest.fixture(scope="module", params=["match", "russia"])
def forecasts(request: pytest.FixtureRequest) -> list[tuple[float, int, bool, float, float]]:
    """Everything that the board has said about missiles at our cities during a match: when it said so, which city, whether it was certain, when the missile would
    come down, and how many seconds earlier or later that might be."""
    said = []
    for board in film(request.param):
        for track in board.tracks.values():
            if isinstance(track.aim, City) and track.impact_at is not None and track.impact_at > board.time:
                said.append((board.time, track.aim.id, track.certain, track.impact_at, track.error or 0.0))
    over = max(event["time"] for event in tape(request.param).events if event["event"] == "city_hit")
    return [(now, city, certain, when, error) for now, city, certain, when, error in said if when + error < over]


def test_what_the_board_says_comes_true(request: pytest.FixtureRequest, forecasts: list[tuple[float, int, bool, float, float]]) -> None:
    """The judge is what happened afterwards: a city was hit at the time that was said, give or take the seconds that were said. Some missiles are shot down, and
    then nothing happens, so it cannot be all of them. What was called uncertain comes true less often, or it would not have to be called so."""
    name = request.node.callspec.params["forecasts"]
    hits = [(event["data"]["id"], event["time"]) for event in tape(name).events if event["event"] == "city_hit"]
    cities = sorted({city for _, city, *_ in forecasts})

    def came_true(certain: bool, beside: int = 0) -> float:
        """`beside`: as if the forecast had been about another city, so many places further down the list."""
        those = [any(hit == cities[(cities.index(city) + beside) % len(cities)] and abs(time - when) <= error + 3 for hit, time in hits)
                 for _, city, sure, when, error in forecasts if sure is certain]
        assert len(those) >= 20
        return sum(those) / len(those)

    assert came_true(True) > 0.95 and came_true(False) < came_true(True), (came_true(True), came_true(False))
    assert came_true(True, beside=1) < 0.5, "and it is no luck: cities are hit often, but not so often that any forecast comes true"


def test_the_next_impact_comes_first(looks: list[Look]) -> None:
    for look in looks:
        known = [time for time in look.order if time is not None]
        assert known == sorted(known)
        assert look.order[:len(known)] == known, "those that nobody can tell yet come last"


def test_tracks_end_with_their_missiles(looks: list[Look]) -> None:
    assert max(len(look.tracks) for look in looks) > 10
    for look in looks:
        gone = set(look.tracks) - set(look.missiles)
        assert all(look.aims[id][2] > look.time for id in gone), "out of sight for long, so the game does not list it, but its time has not come yet"
        assert all(look.tracks[id][0] == missile["team"] for id, missile in look.missiles.items() if id in look.tracks)


# ---------------------------------------------------------------------------------------------------------------------
# Units and their states


def test_the_states_of_a_unit_are_asked_for_once(seat: Seat) -> None:
    here = seat("match", "defcon3_scouting")
    assert [mode.name for mode in here.board.modes("sub")] == ["passive", "active", "launch", "mirv"]
    asked = len(here.world.asked)
    launch = here.board.mode("sub", "launch")
    assert launch is not None and launch.range is not None and launch.range >= ANYWHERE and launch.defcon == 1 and not launch.allowed
    assert here.board.mode("sub", "defend") is None
    assert len(here.world.asked) == asked


def test_kinds_that_we_do_not_have_have_no_states(seat: Seat) -> None:
    here = seat("match", "defcon5_empty")
    asked = len(here.world.asked)
    assert here.board.modes("silo") == [] and len(here.world.asked) == asked, "there is nobody to ask about"


# ---------------------------------------------------------------------------------------------------------------------
# One match after the other


def test_a_board_that_lives_on_forgets_the_old_match() -> None:
    """The same client and the same board, in the next match."""
    client = RecordedClient(World.at("match", "defcon1_incoming"))
    board = Board(client)
    board.refresh()
    assert board.tracks and board.launches and board.events
    client.go_to(World.at("match", "finished"))
    assert board.refresh().phase == "finished"
    client.go_to(World.at("match", "second_match"))
    assert board.refresh().phase == "playing"
    started = max(event["seq"] for event in tape("match").events if event["event"] == "finished")
    assert not board.tracks and not board.launches
    assert all(event.seq > started for event in board.events)


def test_a_new_board_in_the_second_match_knows_nothing_of_the_first(seat: Seat) -> None:
    """Every `defcon` command makes a board of its own, and so does the cockpit for every match. The game client numbers its events for as long as it runs."""
    here = seat("match", "second_match")
    assert here.board.state.defcon == 5
    assert list(here.board.launches) == []
    assert not Reflexes(here.tools).under_attack()


def test_the_first_report_of_the_second_match_is_about_this_match(seat: Seat) -> None:
    """At DEFCON 5 nobody has lost anything yet."""
    text = seat("match", "second_match").tools.situation(full=True).text
    for old in ("LAUNCHES DETECTED", "YOU LOST", "YOUR CITY", "destroyed:", "the match is over"):
        assert old not in text


def test_a_game_client_that_was_started_anew(server: Callable[..., TapeServer], connect: Callable[..., GameClient]) -> None:
    """Its events count from 1 again, and none of them is missed."""
    story = tape("match").events
    game = server("match", "defcon3_scouting", events=story)
    game.happen(60)
    board = Board(connect(game))
    board.refresh()
    assert board.events[-1].seq == 60
    game.restart([{**event, "seq": event["seq"] - 60} for event in story[60:90]])
    game.happen(5)
    board.refresh()
    assert [event.seq for event in board.events][-5:] == [1, 2, 3, 4, 5]
    assert [event.time for event in board.events][-5:] == [event["time"] for event in story[60:65]]


@defect("board.py:236-240", "a new game client is only noticed while it has had fewer events than the old one. When it has more, those with the old numbers are never read")
def test_a_game_client_that_was_started_anew_and_is_ahead_already(server: Callable[..., TapeServer], connect: Callable[..., GameClient]) -> None:
    story = tape("match").events
    game = server("match", "defcon3_scouting", events=story)
    game.happen(60)
    board = Board(connect(game))
    board.refresh()
    game.restart([{**event, "seq": event["seq"] - 60} for event in story[60:200]])
    game.happen(80)
    board.refresh()
    assert [event.time for event in board.events][-80:] == [event["time"] for event in story[60:140]]


# ---------------------------------------------------------------------------------------------------------------------
# When the game is gone, and when several look at once


def test_a_board_keeps_what_it_knows_when_the_game_is_gone(server: Callable[..., TapeServer], connect: Callable[..., GameClient]) -> None:
    game = server("match", "defcon3_scouting")
    board = Board(connect(game, reconnect_for=0.1))
    board.refresh()
    before = board.state
    game.refuse()
    game.cut()
    with pytest.raises(DefconError):
        board.refresh()
    assert board.state is before and board.status.phase == "playing"


def test_several_threads_look_at_once(server: Callable[..., TapeServer], connect: Callable[..., GameClient]) -> None:
    """The reflexes refresh the board while a tool does: every event is there once, in order."""
    story: list[dict[str, Any]] = tape("match").events
    game = server("match", "defcon3_scouting", events=story)
    board = Board(connect(game))
    failed: list[BaseException] = []

    def look() -> None:
        try:
            for _ in range(10):
                game.happen(10)
                board.refresh()
                assert board.me == 0 and board.units("silo")
        except BaseException as error:  # noqa: BLE001 - shown below
            failed.append(error)

    threads = [threading.Thread(target=look) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30.0)
    assert failed == []
    board.refresh()
    assert [event.seq for event in board.events] == [event["seq"] for event in story[:600]]
