"""What ends a wait, and what does not."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai.alarm import Alarm, CAN_WAIT, URGENT, WORDS, in_words
from defcon_ai.board import Board
from defcon_ai.models import EVENT_NAMES, Event, Me, State, Status, Team


class Game:
    def status(self) -> Status:
        return Status(phase="playing", team=0, defcon=1, speed=1)

    def state(self, *_: str) -> State:
        return State(time=2000.0, defcon=1, me=Me(team=0, population_start=100_000_000),
                     teams=[Team(id=1, name="Red"), Team(id=2, name="Blue"), Team(id=3, name="Friend", ally=True)])

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Any], int]:
        return [], 0


@pytest.fixture
def alarm() -> Alarm:
    board = Board(Game())                                           # type: ignore[arg-type]
    board.refresh()
    return Alarm(board)


def event(kind: str, /, time: float = 2000.0, **data: Any) -> Event:
    return Event(event=kind, time=time, data=data)


def told(alarm: Alarm, *events: Event, wanted: Any = URGENT) -> dict[str, str]:
    reasons = alarm.reasons(events, wanted)
    return {word: in_words([reason for reason in reasons if reason[0] == word]) for word, _ in reasons}


def test_every_word_is_an_event_of_the_game() -> None:
    assert set(WORDS) <= set(EVENT_NAMES) and set(CAN_WAIT) < set(URGENT) < set(WORDS)


def test_a_place_that_fires_is_news_once(alarm: Alarm) -> None:
    """A silo fires for ten minutes, once every thirty seconds. Every one of these launches woke the model."""
    silo = {"team": 1, "lon": 30.0, "lat": 55.0, "more": False}
    assert "t1 Red launches missiles from" in told(alarm, event("launch", 2000, **silo))["launch"]
    assert told(alarm, *(event("launch", 2000 + 30 * index, **silo) for index in range(1, 19))) == {}
    assert told(alarm, event("launch", 2100, team=1, lon=60.0, lat=55.0)), "another silo of his"
    assert told(alarm, event("launch", 2100, **{**silo, "team": 2})), "somebody else from the same place"
    assert told(alarm, event("launch", 2700, **silo)), "it has been quiet for ten minutes"


def test_our_own_launches_and_those_of_allies_are_no_alarm(alarm: Alarm) -> None:
    assert told(alarm, event("launch", team=0, lon=0.0, lat=0.0), event("launch", team=3, lon=0.0, lat=0.0)) == {}


def test_only_our_own_cities_count(alarm: Alarm) -> None:
    assert told(alarm, event("city_hit", id=100031, city="Moscow", team=1, deaths=5_000_000, by=0)) == {}
    assert told(alarm, event("city_hit", id=100013, city="Madrid", team=0, deaths=1_500_000, by=1)) == {"city_hit": "your city Madrid was hit, 1.5M dead"}


def test_a_carrier_is_a_loss_and_a_scout_is_not(alarm: Alarm) -> None:
    assert told(alarm, event("lost", id=230, type="fighter", reason="fuel"), event("lost", id=301, type="nuke", by=1)) == {}
    assert told(alarm, event("lost", id=33, type="carrier", by=2)) == {"lost": "you lost carrier u33 to t2"}
    assert told(alarm, event("lost", id=9, type="silo", by=None)) == {"lost": "you lost silo u9"}


def test_our_own_proposals_do_not_wake_us(alarm: Alarm) -> None:
    assert told(alarm, event("vote", vote=0, by=0, what="join", alliance=3, result=None)) == {}
    assert told(alarm, event("vote", vote=1, by=2, what="join", alliance=0, result=None)) == {"vote": "t2 proposes to join (vote 1: diplomacy vote_yes or vote_no)"}
    assert told(alarm, event("vote", vote=0, by=0, what="join", alliance=3, result="no")) == {"vote": "vote 0 ended with no"}


def test_people_are_heard_and_the_game_itself_is_not(alarm: Alarm) -> None:
    assert told(alarm, event("chat", **{"from": None, "name": None, "to": "public", "text": "Agent has joined the game"})) == {}
    assert told(alarm, event("chat", **{"from": 1, "name": "Red", "to": "public", "text": "Hello"})) == {"chat": "t1 Red speaks"}
    assert told(alarm, *(event("chat", **{"from": 2, "name": "Blue", "to": "private", "text": f"Part {part}"}) for part in range(3))) == {"chat": "t2 Blue speaks to you alone"}
    assert told(alarm, event("chat", **{"from": None, "name": "Watcher", "to": "spectators", "text": "Boom"})) == {"chat": "Watcher speaks"}


def test_an_alliance_that_ends_is_news_and_shared_radar_is_not(alarm: Alarm) -> None:
    assert told(alarm, event("alliance", team=3, alliance=0, ally=True, shares_radar=True)) == {"alliance": "t3 Friend is your ally now"}
    assert told(alarm, event("alliance", team=3, alliance=0, ally=True, shares_radar=False)) == {}
    assert told(alarm, event("alliance", team=3, alliance=3, ally=False, shares_radar=False)) == {"alliance": "t3 Friend is not your ally any more"}


def test_what_others_agree_among_themselves_is_news(alarm: Alarm) -> None:
    """Asia joined America in the middle of a war of nerves, and Russia learned of it from a word in a list. And an ally who was one before we came is one: his going is news."""
    for team in alarm.board.state.teams:
        team.alliance = team.id if team.id < 3 else 0
    alarm.reported()
    assert told(alarm, event("alliance", team=2, alliance=1, ally=False, shares_radar=False)) == {"alliance": "t2 Blue is allied with t1 Red now"}
    assert told(alarm, event("alliance", team=2, alliance=1, ally=False, shares_radar=True)) == {}, "radar alone"
    assert told(alarm, event("alliance", team=2, alliance=2, ally=False, shares_radar=False)) == {"alliance": "t2 Blue has left his alliance"}
    assert told(alarm, event("alliance", team=3, alliance=3, ally=False, shares_radar=False)) == {"alliance": "t3 Friend is not your ally any more"}
    assert told(alarm, event("alliance", team=0, alliance=2, ally=False, shares_radar=False)) == {}, "about ourselves: what we win or lose by it comes with an event of its own"


def test_many_of_a_kind_are_summed_up(alarm: Alarm) -> None:
    hits = [event("city_hit", id=100000 + index, city=f"City {index}", team=0, deaths=100_000, by=1) for index in range(9)]
    text = told(alarm, *hits)["city_hit"]
    assert text.count("was hit") == 3 and text.endswith("and 6 more like that")


def test_only_what_was_asked_for(alarm: Alarm) -> None:
    both = [event("defcon", level=1), event("lost", id=33, type="carrier", by=2)]
    assert told(alarm, *both, wanted=["defcon"]) == {"defcon": "DEFCON 1 has begun"}


def test_a_commander_is_asked_at_the_turns_of_the_war(alarm: Alarm) -> None:
    alarm.strict = True
    first = [event("launch", 2000, team=1, lon=30.0, lat=55.0), event("launch", 2030, team=1, lon=90.0, lat=55.0), event("launch", 2700, team=1, lon=30.0, lat=55.0)]
    assert told(alarm, *first)["launch"].count("launches") == 1, "each enemy once"
    assert told(alarm, event("lost", id=33, type="carrier", by=2)) == {}
    small = [event("city_hit", id=100013, city="Madrid", team=0, deaths=3_000_000, by=1)]
    assert told(alarm, *small) == {} and told(alarm, *small) == {}
    assert told(alarm, *small) == {"city_hit": "9.0M of your people have died since the last report"}
    assert told(alarm, *small * 5) == {}
    alarm.reported()
    assert told(alarm, *small * 5) == {}, "what a report has told does not count any more"
    assert told(alarm, *small) == {"city_hit": "18.0M of your people have died since the last report"}, "the next heavy loss is twice as heavy"


def test_launches_of_one_team_are_one_piece_of_news(alarm: Alarm) -> None:
    seen = [event("launch", 2000, team=1, lon=lon, lat=lat) for lon, lat in ((37.0, 56.0), (90.0, 55.0), (37.0, 56.0))]
    assert in_words([*alarm.reasons(seen), ("lost", "you lost carrier u33 to t1")]) == "t1 Red launches missiles from Moscow region 56N 37E and Central Siberia 55N 90E; you lost carrier u33 to t1"
    many = [("launch", f"t1 Red launches missiles from place {number}") for number in range(6)]
    assert in_words(many) == "t1 Red launches missiles from place 0 and place 1 and place 2 and 3 more places"


def test_the_wreck_of_an_enemy_takes_ships_with_it(alarm: Alarm) -> None:
    """The game names ourselves then. "You lost carrier u33 to your own fire" had made a player believe in submarines that he could not see."""
    alarm.board.events.append(event("destroyed", id=7, type="fighter", team=1, by=0, lon=10.2, lat=50.0))
    assert told(alarm, event("lost", id=33, type="carrier", by=0, lon=10.0, lat=50.0)) == {"lost": "you lost carrier u33 to the explosion of a fighter that was destroyed beside it"}
    assert told(alarm, event("lost", id=34, type="carrier", by=1, lon=20.0, lat=50.0)) == {"lost": "you lost carrier u34 to t1"}


def test_an_explosion_over_a_city_is_no_attack(alarm: Alarm) -> None:
    """The first "city hit" of three matches in twelve was a fighter that had been shot down there, minutes before anybody could fire."""
    alarm.board.nuclear = lambda event: {"Paris": True, "London": False}.get(str(event.data["city"]))          # type: ignore[method-assign]
    hits = [event("city_hit", team=0, city=name, deaths=100_000) for name in ("Paris", "London", "Rome")]
    assert told(alarm, *hits) == {"city_hit": "your city Paris was hit, 0.1M dead"}
    assert told(alarm) == {}, "the kill is told a moment after the hit"
    alarm.board.state.time += 4
    assert told(alarm) == {"city_hit": "your city Rome was hit, 0.1M dead"}, "nobody can tell any more, and one does not wait for ever"
    assert told(alarm) == {}
