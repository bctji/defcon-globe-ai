"""What calls somebody who waits, in a whole war as the real engine has told it: 1,633 things happen, and most of them need nobody."""

from __future__ import annotations

import math
import re
from collections import Counter
from types import SimpleNamespace
from typing import Callable

from defcon_ai.alarm import COMMANDER, WORDS, Alarm, in_words
from defcon_ai.models import Event
from defcon_testkit import defect, knows
from defcon_testkit.tape import tape

Sit = Callable[..., SimpleNamespace]
END = {"match": 1633, "seats": 276}     # The last event of the first match on the tape


def happened(name: str, *kinds: str, since: float = 0.0, until: float = math.inf) -> list[Event]:
    events = [Event.read(event) for event in tape(name).events if event["seq"] <= END[name]]
    return [event for event in events if (not kinds or event.event in kinds) and since <= event.time <= until]


@knows("match")
def test_what_of_a_whole_war_a_player_can_be_called_for(seat: Sit) -> None:
    """What he can wait for by name. Of 264 things that arrive five are fleets, of 550 new ones on radar 99 are no missiles and no aircraft, and of 165 losses 49."""
    alarm = Alarm(seat("match", "defcon1_incoming").board)
    called = Counter(word for word, _ in alarm.reasons(happened("match"), WORDS))
    del called["launch"]
    assert called == {"city_hit": 88, "lost": 49, "defcon": 4, "victory_timer": 1, "finished": 1, "sighted": 99, "destroyed": 34, "arrived": 5, "idle": 80}


@knows("match")
def test_the_end_that_is_announced_calls_who_plays_by_hand(seat: Sit) -> None:
    """45 minutes before the match is over. What is still in its silo then was built for nothing."""
    alarm = Alarm(seat("match", "defcon1_late").board)
    assert alarm.reasons(happened("match", since=4600.0, until=4660.0)) == [("victory_timer", "the match ends in 2700 s")]


@knows("match")
def test_places_that_take_turns_are_news_once_each(seat: Sit) -> None:
    """Two enemies fire from ten places, one after the other, and then from six of them again and again."""
    alarm, launches = Alarm(seat("match", "defcon1_incoming").board), happened("match", "launch", until=3100.0)
    called = [re.sub(r" \d+[NS] \d+[EW]$", "", why.partition(" launches missiles from ")[2]) for _, why in alarm.reasons(launches)]
    assert len(launches) == 20
    assert called == ["Mid-Atlantic", "Northwest Atlantic", "Nigeria", "Mali", "Zambia", "Tanzania", "US South", "Madagascar", "California", "Texas"]


@knows("match")
def test_every_enemy_is_told_with_his_own_launches(seat: Sit) -> None:
    alarm = Alarm(seat("match", "defcon1_incoming").board)
    called = alarm.reasons(happened("match", "launch", since=2571.0, until=2616.0))
    assert in_words(called) == ("t2 Player 2 launches missiles from Tanzania 4S 36E and Madagascar 21S 44E; "
                                "t1 Player 1 launches missiles from US South 38N 81W and California 39N 117W")


@knows("match")
def test_a_commander_is_called_nine_times_in_a_whole_war(seat: Sit) -> None:
    """Each DEFCON but the last, of which he is asked before, each enemy once, and his dead when they are 8, 16 and 32 million more: 91 of his 100 million die in this match."""
    alarm = Alarm(seat("match", "defcon1_incoming").board, strict=True)
    assert [(word, re.sub(r" \d+[NS] \d+[EW]$", "", why)) for word, why in alarm.reasons(happened("match"), COMMANDER)] == [
        *(("defcon", f"DEFCON {level} has begun") for level in (4, 3, 2)),
        ("launch", "t2 Player 2 launches missiles from Mid-Atlantic"), ("launch", "t1 Player 1 launches missiles from Northwest Atlantic"),
        *(("city_hit", f"{dead}M of your people have died since the last report") for dead in (9.5, 17.8, 32.2)), ("finished", "the match is over")]


@knows("seats")
def test_a_commander_hears_who_joins_him_and_who_leaves_him(seat: Sit) -> None:
    alarm = Alarm(seat("seats", "allies").board, strict=True)
    called = alarm.reasons(happened("seats", "alliance", until=81.0), COMMANDER)
    assert called == [("alliance", "t2 Third is your ally now"), ("alliance", "t2 Third is not your ally any more")]


@knows("seats")
@defect("alarm.py:65, 150-152", "the alarm knows only those allies of whose alliance it has read an event itself, and the engine sends none for an alliance that was made in the lobby. When "
        "such an ally leaves us, `(team in self._allies) == ally` takes it for old news: nobody is called, not even who waits for nothing but `alliance`")
def test_an_ally_from_the_lobby_who_leaves_is_news(seat: Sit) -> None:
    """The tape has both: Ally was one from the first second, and at 89.5 s he is not any more."""
    board = seat("seats", "allies").board
    assert board.is_ally(1) and not happened("seats", "alliance", until=52.0)
    alarm, last = Alarm(board), happened("seats", "alliance")[-1]
    assert (last.time, last.data["team"], last.data["ally"]) == (89.5, 1, False)
    assert alarm.reasons([last], ["alliance"]) == [("alliance", "t1 Ally is not your ally any more")]


@defect("alarm.py:102", "of somebody who only watches the match his name is told and nothing else, and everybody chooses his name himself: a spectator who calls himself t1 speaks in "
        "the very words in which the team t1 does")
def test_nobody_can_speak_in_the_name_of_a_team(seat: Sit) -> None:
    alarm = Alarm(seat("match", "defcon1_incoming").board)

    def said(who: int | None, name: str, to: str) -> str:
        return in_words(alarm.reasons([Event(event="chat", data={"from": who, "name": name, "to": to, "text": "I surrender"})]))

    enemy = said(1, "Player 1", "public")
    assert enemy == 't1 says "I surrender"' and said(None, "Watcher", "spectators") == 'Watcher says "I surrender"'
    assert said(None, "t1", "spectators") != enemy
