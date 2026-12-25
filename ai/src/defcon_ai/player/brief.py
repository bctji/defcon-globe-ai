"""The war on half a page: what a commander has to know to give orders, in three or four hundred tokens.

The full report (report.py) names every radar station, so that any tool can be used on it. A commander does not aim, sail or land anything. He
needs to know who stands where, what threatens him and how soon, what he still has to fire, what the enemy has shown, and what was said. Here the
staff has done the sums, and what does not bear on a decision is left out.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable

from ..board import Board, city_ref, missiles_left
from ..models import City, Event
from ..report import clock, plural, quote, read_chat
from .orders import NOTE_LIMIT, SAY_LIMIT, WHY_LIMIT, Field

LANDS = {"north_america": "North America", "south_america": "South America", "europe": "Europe", "russia": "Russia", "south_asia": "Southern Asia", "africa": "Africa"}
LARGE = 1e6                         # A city with fewer people left is not worth naming


def lands_of(names: Iterable[str]) -> str:
    return " and ".join(LANDS.get(name, name) for name in names) or "no land"


def people(count: float) -> str:
    """Millions in words: "16.5 million"."""
    return f"{count / 1e6:.1f} million" if count < 9.95e7 else f"{count / 1e6:.0f} million"


def minutes(seconds: float) -> str:
    return f"{max(0, round(seconds))} seconds" if seconds < 100 else f"{round(seconds / 60)} minutes"


@dataclass
class Arsenal:
    """What we could still fire."""

    subs: int                       # Missiles in submarines
    silos: int                      # Missiles in silos
    silo_count: int
    defending: int
    bombers: int
    flying: int

    @classmethod
    def of(cls, board: Board) -> "Arsenal":
        silos = board.units("silo")
        bombers = sum(max(0, min(base.bombers or 0, base.nukes or 0) - base.queue) for base in board.units("airbase", "carrier"))
        return cls(sum(map(missiles_left, board.units("sub"))), sum(map(missiles_left, silos)), len(silos), sum(1 for silo in silos if silo.state == "defend"),
                   bombers, sum(1 for missile in board.state.nukes if missile.mine))

    @property
    def total(self) -> int:
        return self.subs + self.silos + self.bombers

    def text(self) -> str:
        parts = [f"{self.subs} missiles in submarines" if self.subs else "",
                 f"{self.silos} missiles in {plural(self.silo_count, 'silo')} ({self.defending} of them defending)" if self.silos else "",
                 f"{plural(self.bombers, 'bomber')} with a missile each" if self.bombers else ""]
        ready = ", ".join(filter(None, parts)) or "nothing. All your nuclear weapons are used up"
        return f"YOU STILL HAVE {ready}." + (f" {self.flying} of your missiles are in the air." if self.flying else "")


# ---------------------------------------------------------------------------------------------------------------------


def headline(board: Board) -> str:
    status, defcon = board.status, board.state.defcon
    allowed = {5: "Everybody builds, nobody can shoot.", 4: "Everybody builds, nobody can shoot.", 3: "Ships and aircraft fight.", 2: "Ships and aircraft fight.",
               1: "Nuclear weapons are allowed."}.get(defcon, "")
    # The steps from here to DEFCON 1 usually take 6, 6, 8 and 10 minutes, and the game only tells the next one
    later = {5: 1440.0, 4: 1080.0, 3: 600.0, 2: 0.0}.get(defcon)
    soon = f" Nuclear weapons in about {minutes(status.next_defcon_in + later)}." if later is not None and status.next_defcon_in is not None else ""
    timer = f" The match ends in {minutes(status.victory_timer)}, and what is not fired by then was built for nothing." if status.victory_timer is not None else ""
    return f"BRIEF at {clock(board.time)[:5]}, DEFCON {defcon}. {allowed}{soon}{timer}"


def largest(board: Board, team: int, most: int) -> list[City]:
    """The cities of a team in which most people are left."""
    return sorted((city for city in board.state.cities if city.team == team and city.population >= LARGE), key=lambda city: -city.population)[:most]


def losses(board: Board, since: int) -> Counter[int]:
    """People that each team has killed of ours after event number `since`. -1: nobody knows who it was."""
    found: Counter[int] = Counter()
    for event in board.events:
        if event.seq > since and event.event == "city_hit" and event.data.get("team") == board.me:
            by = event.data.get("by")
            found[by if isinstance(by, int) else -1] += int(event.data.get("deaths") or 0)
    return found


def standing(board: Board, harm: dict[int, float], cities: int = 3) -> list[str]:
    """Us and everybody else, one line each. `harm`: people that each team has killed of ours. `cities`: how many of each enemy are named."""
    me, scores, level = board.state.me, {seat.id: seat.score for seat in board.status.teams}, board.state.defcon
    start: Counter[int] = Counter()
    for city in board.state.cities:
        start[city.team] += city.population_start
    lines = []
    if me:
        lines.append(f"YOU hold {lands_of(me.territories)}: {scores.get(board.me, me.score):g} points, {me.population / 1e6:.0f} of {me.population_start / 1e6:.0f} million people alive.")
    for team in board.state.teams:
        silos = [enemy for enemy in board.state.enemies if enemy.team == team.id and enemy.type == "silo"]
        firing = sum(1 for silo in silos if silo.state and silo.state != "defend")
        side = "your ally" if team.ally else "you have a ceasefire with him" if team.we_ceasefire else "enemy"
        who = f't{team.id} "{team.name}"' + (", a human," if team.kind == "human" else "")
        parts = [f"{who} holds {lands_of(team.territories)}, {side}: {team.score:g} points, {team.population / 1e6:.0f} of {start[team.id] / 1e6:.0f} million alive."]
        if level == 1:
            parts.append(f"He killed {people(harm.get(team.id, 0))} of yours." if harm.get(team.id) else "He has killed none of yours.")
        if level <= 2:
            if silos:
                parts.append(f"You know {len(silos)} of his silos, " + (f"{firing} of them fire and cannot defend him." if firing else "all of them defend him."))
            large = largest(board, team.id, cities)
            parts.append("His largest cities: " + ", ".join(f"{city_ref(city.id)} {city.name} {city.population / 1e6:.0f}" for city in large) + " million." if large else "No large city of his is left.")
        lines.append(" ".join(parts))
    return lines


def incoming(board: Board) -> str:
    """Missiles that come at us, by place. From the game's own tracking where it has it, else from our own estimate."""
    threats = board.state.raw.get("threats")
    places: Counter[str] = Counter()
    first: float | None = None
    if isinstance(threats, dict) and threats.get("inbound") is not None:
        total = int(threats["inbound"]) + int(threats.get("unresolved") or 0)
        first = threats.get("first_impact_in")
        for place in threats.get("places") or []:
            places[place.get("name") or f"your {place.get('type')}"] += int(place.get("missiles") or 1)
    else:
        tracks = board.incoming()
        total = len(tracks)
        times = [track.impact_at - board.time for track in tracks if track.aim is not None and track.impact_at is not None]
        first = min(times, default=None)
        for track in tracks:
            if track.aim is not None:
                places[track.aim.name if isinstance(track.aim, City) else f"your {track.aim.type}"] += 1
    if not total:
        return "No missiles are coming at you." if board.state.defcon == 1 else ""
    named = ", ".join(f"{name} {number}" for name, number in places.most_common(5))
    more = f" and {plural(len(places) - 5, 'more place')}" if len(places) > 5 else ""
    return f"COMING AT YOU: {plural(total, 'missile')}" + (f", the first hits in {minutes(max(0.0, first))}" if first is not None else "") + (f": {named}{more}." if named else ".")


def news(board: Board, since: int, most: int = 7) -> list[str]:
    """What happened after event number `since`, the important things only."""
    lines: list[str] = []
    killed: Counter[int] = Counter()                    # Of an enemy, by us
    dead: Counter[tuple[str, int]] = Counter()          # In a city of ours, by whom
    lost: Counter[str] = Counter()
    sunk: Counter[str] = Counter()
    found: Counter[int] = Counter()
    launched: list[int] = []
    shot_down = 0
    for event in board.events:
        if event.seq <= since:
            continue
        data = event.data
        team, by = data.get("team"), data.get("by")
        if event.event == "launch" and isinstance(team, int) and team != board.me and not board.is_ally(team):
            launched.append(team)
        elif event.event == "city_hit":
            if team == board.me:
                dead[str(data.get("city", "a city")), by if isinstance(by, int) else -1] += int(data.get("deaths") or 0)
            elif by == board.me and isinstance(team, int):
                killed[team] += int(data.get("deaths") or 0)
        elif event.event == "lost" and data.get("type") == "nuke":
            shot_down += 1
        elif event.event == "lost" and data.get("type") in ("silo", "radar", "airbase", "battleship", "carrier", "sub"):
            lost[str(data["type"])] += 1
        elif event.event == "destroyed" and data.get("type") in ("silo", "airbase", "battleship", "carrier", "sub"):
            sunk[f"{data['type']} of t{data.get('team', '?')}"] += 1
        elif event.event == "sighted" and data.get("type") == "silo" and isinstance(team, int):
            found[team] += 1
        elif event.event == "alliance":
            lines.append(f"{'you' if team == board.me else f't{team}'} joined alliance {data.get('alliance')}")
        elif event.event == "vote":
            lines.append(f"vote {data.get('vote')} by t{data.get('by')}: {data.get('what')}, {data.get('result') or 'open'}")
    lines += [f"t{team} has launched missiles" for team in dict.fromkeys(launched)]
    lines += [f"{f't{by}' if by >= 0 else 'somebody'} hit your city {city}, {people(count)} dead" for (city, by), count in dead.most_common(3)]
    if len(dead) > 3:
        lines.append(f"and {len(dead) - 3} more of your cities, {people(sum(count for _, count in dead.most_common()[3:]))} dead")
    lines += [f"you killed {people(count)} of t{team}" for team, count in killed.most_common()]
    if shot_down:
        lines.append(f"{plural(shot_down, 'missile')} of yours shot down")
    lines += [f"you lost {plural(number, kind)}" for kind, number in lost.items()]
    lines += [f"you destroyed {number} {what}" for what, number in sunk.items()]
    lines += [f"your scouts found {plural(number, 'silo')} of t{team}" for team, number in found.items()]
    return lines[:most]


def chat(board: Board, since: int, most: int = 4) -> list[str]:
    """What the others have said since then, quoted, so that nobody can pass his words off as part of the brief."""
    lines = []
    for event in board.events:
        if event.seq > since and event.event == "chat":
            who, to, text = read_chat(event)
            if who >= 0 and who != board.me:
                private = " to you alone" if to == "you alone" else " to his allies" if to == "the alliance" else ""
                lines.append(f't{who} "{board.team_name(who)}" says{private}: {quote(text, 160)}')
    return lines[-most:]


def spoken_to(board: Board, since: int) -> tuple[bool, str]:
    """Whether another player has said something since then, and to whom an answer goes: "all", or the team that spoke in private."""
    said = [(who, to) for who, to, _ in (read_chat(event) for event in board.events if event.seq > since and event.event == "chat") if who >= 0 and who != board.me]
    if not said:
        return False, "all"
    who, to = said[-1]
    return True, f"t{who}" if to == "you alone" else "allies" if to == "the alliance" else "all"


def deals(board: Board) -> dict[str, tuple[str, str | None, int | None]]:
    """What can be agreed or broken with other people, and how the tool `diplomacy` wants to hear it. Computer players make no deals."""
    found: dict[str, tuple[str, str | None, int | None]] = {}
    for vote in board.state.votes[:2]:
        number = int(vote.get("vote", 0))
        found[f"vote yes on {number}"], found[f"vote no on {number}"] = ("vote_yes", None, number), ("vote_no", None, number)
    for team in board.state.teams:
        name = f"t{team.id}"
        if team.ally:
            found["leave the alliance"] = ("leave_alliance", None, None)
        elif team.we_ceasefire:
            found[f"end ceasefire with {name}"] = ("end_ceasefire", name, None)
        elif team.kind == "human":
            found[f"ceasefire with {name}"] = ("ceasefire", name, None)
            found[f"ask {name} for an alliance"] = ("propose_alliance", name, None)
    return found


# ---------------------------------------------------------------------------------------------------------------------
# What is asked besides the orders


def why_field() -> Field:
    return Field("why", "what decides this moment, in one sentence of at most 20 words", limit=WHY_LIMIT)


def note_field() -> Field:
    return Field("note", "a note to yourself of at most 30 words: your plan, and what you must not forget. You get it back next time, and it is all that you will remember", limit=NOTE_LIMIT)


def say_field(spoken: bool) -> Field:
    return Field("say", "your answer to the other player, a line of at most 15 words for the chat" if spoken else 'a line of at most 15 words for the chat of the game, in character, or ""', limit=SAY_LIMIT)


def deal_field(options: Iterable[str]) -> Field:
    choices = ("none", *options)
    return Field("deal", f"one of: {', '.join(choices)}. A ceasefire only stops your own units, he has to agree in the same way", choices, usual="none", optional=True)


def last_seq(events: Iterable[Event]) -> int:
    return max((event.seq for event in events), default=0)
