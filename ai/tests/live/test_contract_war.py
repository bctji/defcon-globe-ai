"""Two seats in one match, both in our hands: alliances, votes, radar, and missiles as the one who fires and the one who is hit see them.

Missiles can be had within seconds because two states launch before DEFCON 1 (`doomsday` and `mirv`, see test_contract_orders.py). When the engine
closes that hole, the tests about missiles move to test_contract_late.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator

import pytest

from defcon_ai import geo, launcher
from defcon_ai.board import Board
from defcon_ai.client import GameClient
from defcon_ai.models import Team
from defcon_ai.report import summarise_events

from . import contract
from .contract import (an_event, drift, drift_of_all, drift_of_events, drift_of_missile, eventually, first_of, guest_info, newest, nothing_drifted,  # noqa: F401 - fixtures
                      own_unit, place_some, raw_events, refused_with, run_until, to_idle, two_seats)


@dataclass
class Duel:
    """`west` holds Europe and hosts, `east` holds Russia."""

    west: GameClient
    east: GameClient
    west_team: int
    east_team: int

    def seen_by(self, client: GameClient, team: int) -> Team:
        return next(entry for entry in client.state("teams").teams if entry.id == team)

    def set_speed(self, speed: int) -> None:
        for client in (self.west, self.east):
            client.set_speed(speed)
        eventually(lambda: self.west.status().speed == speed, f"the match runs at speed {speed}")


@pytest.fixture(scope="module")
def duel(client_info: launcher.ClientInfo, guest_info: launcher.ClientInfo) -> Iterator[Duel]:  # noqa: F811
    with GameClient(port=client_info.port, name="west") as west, GameClient(port=guest_info.port, name="east") as east:
        two_seats(west, east)
        west.set_name("West")
        east.set_name("East")
        for client in (west, east):
            place_some(client, silos=2, radars=2)
        west_team, east_team = west.status().team, east.status().team
        assert west_team is not None and east_team is not None
        try:
            yield Duel(west, east, west_team, east_team)
        finally:
            to_idle(east)
            to_idle(west)


def vote_of(client: GameClient, what: str) -> dict[str, Any]:
    return eventually(lambda: next((vote for vote in client.state("votes").votes if vote["what"] == what), None), f"there is a vote to {what}")


def fire(client: GameClient, targets: list[tuple[float, float]] | list[int]) -> dict[str, Any]:
    """Launches from the last of our silos, which goes into the state `doomsday`. Returns the silo."""
    silo = next(unit.raw for unit in reversed(client.state("units").units) if unit.type == "silo")
    if silo["state"] != "doomsday":
        client.set_state(silo["id"], "doomsday")
        eventually(lambda: (own_unit(client, silo["id"]) or {})["state"] == "doomsday", "the silo is in its new state")
    for target in targets:
        if isinstance(target, int):
            client.attack(silo["id"], target)
        else:
            client.attack(silo["id"], lon=target[0], lat=target[1])
    return silo


def missiles_of(client: GameClient) -> list[Any]:
    return [missile for missile in client.state("nukes").nukes if missile.mine]


def east_city(duel: Duel) -> int:
    """The largest city of the other side."""
    return max((city for city in duel.west.state("cities").cities if city.team == duel.east_team), key=lambda city: city.population).id


# ---------------------------------------------------------------------------------------------------------------------
# A launch. This comes first, because an ally sees where everything is and does not forget it


def test_everybody_hears_a_launch_and_sees_the_silo(duel: Duel) -> None:
    west, east = duel.west, duel.east
    assert not east.state("enemies").enemies, "nobody sees anything of the others at DEFCON 5"
    since = {client: newest(client) for client in (west, east)}
    silo = fire(west, [east_city(duel)])
    launch = an_event(east, since[east], "launch")
    sighted = an_event(east, since[east], "sighted", type="silo")
    nothing_drifted(drift_of_events([launch, sighted]))
    assert launch["data"]["team"] == duel.west_team and sighted["data"]["id"] == silo["id"]
    assert geo.distance(launch["data"]["lon"], launch["data"]["lat"], silo["lon"], silo["lat"]) < 0.1, "a silo is given away with its exact position"
    assert not raw_events(west, since[west], "launch"), "whoever launches gets no event for it"
    known = eventually(lambda: next((enemy for enemy in east.state("enemies").enemies if enemy.id == silo["id"]), None), "the silo is among the enemies that are known")
    nothing_drifted(drift(contract.ENEMY, known.raw, "state.enemies"))
    assert not east.state("nukes").nukes, "but radar shows no foreign missile before DEFCON 4"


# ---------------------------------------------------------------------------------------------------------------------
# Words


def test_chat_reaches_whom_it_should(duel: Duel) -> None:
    since = newest(duel.east)
    for text, to in (("to all", "public"), ("to you", duel.east_team), ("to my side", "alliance")):
        duel.west.chat(text, to)
    private = an_event(duel.east, since, "chat", to="private")
    public = an_event(duel.east, since, "chat", to="public", text="to all")
    nothing_drifted(drift_of_events([private, public]))
    assert private["data"] == {"from": duel.west_team, "name": "West", "to": "private", "text": "to you"}
    assert not [event for event in raw_events(duel.east, since, "chat") if event["data"]["text"] == "to my side"], "we are not in his alliance"


def test_what_the_game_makes_of_letters_that_it_cannot_show(duel: Duel) -> None:
    since = newest(duel.east)
    duel.west.chat("50% Grüße für €5 … “so” 日本 😀 end")
    said = an_event(duel.east, since, "chat")["data"]["text"]
    assert said == '50 percent Grusse fur EUR5 ... "so" ?? end', "plain letters only, and no percent sign that could be taken for a format"


# ---------------------------------------------------------------------------------------------------------------------
# Friends


def test_an_alliance_from_the_proposal_to_the_end(duel: Duel) -> None:
    west, east = duel.west, duel.east
    refused_with(west, "not_permitted", "propose", what="leave")
    refused_with(west, "not_permitted", "propose", what="kick", team=duel.east_team)
    refused_with(west, "bad_params", "propose", what="join")
    refused_with(west, "bad_params", "propose", what="join", team=duel.west_team)
    since = {client: newest(client) for client in (west, east)}

    west.propose("join", duel.east_team)
    vote = vote_of(east, "join")
    nothing_drifted(drift(contract.VOTE, vote, "state.votes"))
    assert (vote["by"], vote["alliance"], vote["my_answer"], vote["needed"]) == (duel.west_team, duel.seen_by(east, duel.east_team).alliance, "abstain", 1)
    assert 50 <= vote["seconds_left_real"] <= 60, "a vote is open for a minute of real time"
    refused_with(west, "not_permitted", "propose", what="join", team=duel.east_team)        # That vote is open already
    refused_with(west, "not_permitted", "vote", vote=vote["vote"], answer="yes")            # The other side decides
    refused_with(east, "bad_params", "vote", vote=vote["vote"], answer="maybe")
    east.vote(vote["vote"], "yes")
    eventually(lambda: duel.seen_by(west, duel.east_team).ally and duel.seen_by(east, duel.west_team).ally, "they are allies")

    # Allies hold their fire and share their radar without being asked
    eventually(lambda: duel.seen_by(west, duel.east_team).we_share_radar and duel.seen_by(west, duel.east_team).shares_radar, "they share their radar")
    ally = duel.seen_by(west, duel.east_team)
    assert ally.we_ceasefire and ally.raw["nukes"] is not None, "and they know how many missiles the other has"
    theirs = eventually(lambda: west.state("allies").allies, "an ally's units are in `allies`")
    nothing_drifted(drift_of_all(contract.ENEMY, (unit.raw for unit in theirs), "state.allies"))
    refused_with(west, "not_your_unit", "unit", id=theirs[0].id)
    refused_with(west, "not_permitted", "share_radar", team=duel.east_team, on=False)       # The option RadarSharing is "Alliance"

    for client in (west, east):
        events = raw_events(client, since[client], "vote", "alliance")
        nothing_drifted(drift_of_events(events))
        assert [event["data"]["result"] for event in events if event["event"] == "vote"] == [None, "yes"], "one event when a vote opens and one when it is decided"

    # One side throws the other out. He hears of it only through an `alliance` event: no vote is shown to him
    since = {client: newest(client) for client in (west, east)}
    east.propose("kick", duel.west_team)
    eventually(lambda: not duel.seen_by(west, duel.east_team).ally, "the alliance is over")
    assert an_event(west, since[west], "alliance", team=duel.west_team)["data"]["ally"] is False
    assert not raw_events(west, since[west], "vote")
    kick = an_event(east, since[east], "vote", what="kick")["data"]
    assert kick["team"] == duel.west_team and kick["my_answer"] == "yes", "who proposes has said yes"


@pytest.mark.xfail(strict=False, reason='drift: summarise_events takes every `alliance` event for somebody joining, also when an ally only begins to share his radar or an alliance ends')
def test_the_report_tells_what_an_alliance_event_means(duel: Duel) -> None:
    """The event also comes when nothing but the sharing of radar changes, and for the end of an alliance."""
    since = newest(duel.west)
    duel.west.propose("join", duel.east_team)
    duel.east.vote(vote_of(duel.east, "join")["vote"], "yes")
    eventually(lambda: duel.seen_by(duel.west, duel.east_team).shares_radar, "they are allies and share their radar")
    duel.west.propose("leave")
    eventually(lambda: not duel.seen_by(duel.west, duel.east_team).ally, "the alliance is over")
    events = [event for event in duel.west.events(since, 500)[0] if event.event == "alliance"]
    board = Board(duel.west)
    board.refresh()
    over = [event for event in events if event.data["team"] == duel.east_team and not event.data["ally"]]
    assert over, "the end of an alliance has an event for the other side, too"
    assert all("joined" not in line for line in summarise_events(over, board))


def test_a_ceasefire_is_not_seen_by_the_other_side(duel: Duel) -> None:
    duel.west.ceasefire(duel.east_team)
    eventually(lambda: duel.seen_by(duel.west, duel.east_team).we_ceasefire, "we hold our fire")
    assert duel.seen_by(duel.east, duel.west_team).ceasefire is None, "`ceasefire` has never been anything but null"
    duel.west.ceasefire(duel.east_team, False)
    eventually(lambda: not duel.seen_by(duel.west, duel.east_team).we_ceasefire, "we do not any more")


# ---------------------------------------------------------------------------------------------------------------------
# Missiles


@pytest.mark.xfail(strict=False, reason="drift: rules.md and the tool `diplomacy` say that a ceasefire only stops our own units")
def test_what_models_are_told_about_a_ceasefire(duel: Duel) -> None:
    from defcon_ai import guide
    from defcon_ai.toolbox import Toolbox

    assert "nothing more" not in guide.rules().partition("ceasefire")[2][:200]
    assert "only stops your own units" not in (Toolbox.diplomacy.__doc__ or "")


def test_a_ceasefire_destroys_our_missiles_on_their_way(duel: Duel) -> None:
    west = duel.west
    fire(west, [east_city(duel)] * 2)
    flying = eventually(lambda: [missile for missile in missiles_of(west) if missile.raw["state"] == "flight"], "missiles fly")
    since = newest(west)
    west.ceasefire(duel.east_team)
    eventually(lambda: all(missile.raw["state"] == "disarm" and (missile.impact_in or 0) <= 10 for missile in missiles_of(west)), "all of them are called back, and `impact_in` "
                                                                                                                                "counts down to their own end")
    duel.set_speed(5)
    eventually(lambda: not missiles_of(west), "they have destroyed themselves")
    duel.set_speed(1)
    assert not [event for event in raw_events(west, since) if event["data"].get("id") in {missile.id for missile in flying}], "and no event tells us"
    warned = west.request("attack", {"id": first_doomsday(west), "target": east_city(duel)})
    assert "warning" in warned, "an attack in spite of the ceasefire is carried out, with a warning"
    west.ceasefire(duel.east_team, False)
    eventually(lambda: not duel.seen_by(west, duel.east_team).we_ceasefire, "the ceasefire is over")


def first_doomsday(client: GameClient) -> int:
    return next(unit.id for unit in client.state("units").units if unit.state == "doomsday")


def lower_the_shield(client: GameClient) -> list[dict[str, Any]]:
    """Silos in any state but `defend` shoot at nothing, so that every missile gets through. Returns the silos."""
    silos = [unit.raw for unit in client.state("units").units if unit.type == "silo"]
    for silo in silos:
        if silo["state"] == "defend":
            client.set_state(silo["id"], "doomsday")
    eventually(lambda: all(unit.state != "defend" for unit in client.state("units").units if unit.type == "silo"), "no silo defends")
    return silos


def test_foreign_missiles_on_radar(duel: Duel) -> None:
    """From DEFCON 4 on. What is known of a missile grows with the time that it is seen: from nothing to a bearing, a wide and a firm estimate."""
    west, east = duel.west, duel.east
    silo = lower_the_shield(east)[0]
    run_until((west, east), defcon=4, timeout=40.0)
    since = newest(east)
    fire(west, [(silo["lon"], silo["lat"])])
    duel.set_speed(20)
    drifted: list[str] = []
    qualities: list[str] = []
    threatened: dict[str, Any] = {}

    def look() -> bool:
        state = east.state("nukes", "threats").raw
        for missile in state["nukes"]:
            drifted.extend(drift_of_missile(missile, "state.nukes (foreign)"))
            quality = missile["estimate"]["quality"]
            if qualities[-1:] != [quality]:
                qualities.append(quality)
            if missile["threatens"] is not None and not threatened:
                impact = east.request("impact", {"id": missile["id"]})
                drifted.extend(drift_of_missile(impact, "impact (foreign)", contract.IMPACT))
                assert missile["threatens"] == missile["estimate"]["places"][0]["id"], "`threatens` is the first of the places that the estimate names"
        drifted.extend(drift(contract.THREATS, state["threats"], "state.threats") + drift_of_all(contract.THREAT_PLACE, state["threats"]["places"], "state.threats.places"))
        if state["threats"]["places"]:
            threatened.update(state["threats"]["places"][0])
        return bool(qualities) and not state["nukes"]

    eventually(look, "the missile was on radar and has come down", timeout=60.0, pause=0.02)
    duel.set_speed(1)
    hit = own_unit(east, silo["id"])
    assert hit is not None and (hit["life"], hit["nukes"]) == (silo["life"] - 10, silo["nukes"] // 2), "a hit takes 10 of the 45 lives of a silo, and half of its missiles"
    nothing_drifted(list(dict.fromkeys(drifted)))
    assert set(qualities) <= {"none", "bearing", "wide", "firm"} and "firm" in qualities, f"the estimates went through {qualities}"
    assert threatened["id"] == silo["id"] and threatened["certain"] and threatened["missiles"] == 1, f"the engine names what is threatened: {threatened}"
    assert an_event(east, since, "sighted", type="nuke")
    nothing_drifted(drift_of_events(raw_events(east, since)))


def test_what_a_hit_does(duel: Duel) -> None:
    """A radar station dies from one missile, about half of a city from the next, and both sides have events for it."""
    west, east = duel.west, duel.east
    lower_the_shield(east)
    city = next(city for city in west.state("cities").cities if city.id == east_city(duel))
    radar = min((unit for unit in east.state("units").units if unit.type == "radar"), key=lambda unit: geo.distance(unit.lon, unit.lat, 10.0, 50.0))
    since = {client: newest(client) for client in (west, east)}
    fire(west, [(radar.lon, radar.lat)])
    fire(west, [city.id])
    duel.set_speed(20)
    lost = an_event(east, since[east], "lost", timeout=60.0, type="radar", id=radar.id)
    hit = an_event(west, since[west], "city_hit", timeout=60.0, id=city.id)
    eventually(lambda: not missiles_of(west), "all missiles have come down", timeout=60.0)
    duel.set_speed(1)
    assert lost["data"]["by"] == duel.west_team
    assert an_event(west, since[west], "arrived", type="nuke"), "a missile of ours that comes down has arrived"
    assert hit["data"]["by"] == duel.west_team and hit["data"]["team"] == duel.east_team and hit["data"]["city"] == city.name
    assert hit["data"]["deaths"] + hit["data"]["left"] == city.population
    assert 0.4 < hit["data"]["deaths"] / city.population < 0.6, "about half of the people die, as the rules say"
    for client in (west, east):
        nothing_drifted(drift_of_events(raw_events(client, since[client])))

    score = {seat.id: seat.score for seat in west.status().teams}
    me = west.state("me").me
    assert me is not None and me.kills > 0 and score[duel.west_team] == int(2 * me.kills / 1e6) and score[duel.east_team] == -int(me.kills / 1e6), \
        "two points for a million dead of the others, one lost for a million of our own"
