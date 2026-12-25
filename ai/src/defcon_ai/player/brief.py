"""The war on half a page: what a commander has to know to give orders, in three or four hundred tokens.

The full report (report.py) names every radar station, so that any tool can be used on it. A commander does not aim, sail or land anything. He
needs to know who stands where, what threatens him and how soon, what he still has to fire, what the enemy has shown, and what was said. Here the
staff has done the sums, and what does not bear on a decision is left out.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Collection, Iterable, Mapping

from ..arsenal import WARHEADS, Magazine
from ..board import Attack, Board, city_ref
from ..doctrine import Doctrine
from ..eyes import LAYER_SAYS
from ..models import City, Event, Fleet
from ..report import clock, listing, plural, quote, read_chat
from ..toolbox import conversation
from .orders import NOTE_LIMIT, SAY_LIMIT, WHY_LIMIT, Field

LANDS = {"north_america": "North America", "south_america": "South America", "europe": "Europe", "russia": "Russia", "south_asia": "Southern Asia", "africa": "Africa"}
LARGE = 1e6                         # A city with fewer people left is not worth naming
GLOBE = "globe"
OVERLAYS = ("radar", "nukes", "people")         # What can be drawn into a picture on top (eyes.py)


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

    subs: Magazine                  # Of all submarines together
    silos: Magazine
    silo_count: int
    defending: int
    bombers: int
    flying: int
    ordered: int = 0                # Missiles that have an order and are not launched yet. Somebody who did not hear of them took them for lost
    away: int = 0                   # Bombers with a missile that have an order or are in the air

    @classmethod
    def of(cls, board: Board) -> "Arsenal":
        silos, waiting, bombers = board.units("silo"), [board.waiting(type) for type in ("sub", "silo")], board.bombers()
        return cls(board.stocks("sub"), board.stocks("silo"), len(silos), sum(1 for silo in silos if silo.state == "defend"),
                   bombers.ready, sum(1 for missile in board.state.nukes if missile.mine), sum(magazine.launch + magazine.extra for magazine in waiting), bombers.ordered + bombers.flying)

    @property
    def total(self) -> int:
        return self.subs.launch + self.subs.extra + self.silos.launch + self.silos.extra + self.bombers

    def text(self) -> str:
        subs = listing([plural(self.subs.launch, "missile")] * bool(self.subs.launch) + [f"{plural(self.subs.extra, 'MIRV')} of {WARHEADS} warheads each"] * bool(self.subs.extra))
        silos = listing([plural(self.silos.launch, "missile")] * bool(self.silos.launch) + [plural(self.silos.extra, "doomsday missile")] * bool(self.silos.extra))
        parts = [f"{subs} in submarines" if subs else "",
                 f"{silos} in {plural(self.silo_count, 'silo')} ({self.defending} of them defending)" if silos else "",
                 f"{plural(self.bombers, 'bomber')} with a missile each" if self.bombers else ""]
        ready = ", ".join(filter(None, parts)) or ("nothing that has no order yet" if self.ordered or self.away else "nothing. All your nuclear weapons are used up")
        more = [f"{plural(self.ordered, 'missile')} {'have their orders and wait' if self.ordered > 1 else 'has its order and waits'} for launch"] * bool(self.ordered)
        more += [f"{plural(self.away, 'bomber')} with a missile {'have their orders or are' if self.away > 1 else 'has its order or is'} in the air"] * bool(self.away)
        return f"YOU STILL HAVE {ready}." + (f" {' and '.join(more)}." if more else "") + (f" {plural(self.flying, 'warhead')} of yours {'are' if self.flying > 1 else 'is'} in the air." if self.flying else "")


# ---------------------------------------------------------------------------------------------------------------------


def until_war(board: Board) -> float | None:
    """Game seconds until nuclear weapons are allowed. The steps from here to DEFCON 1 usually take 6, 6, 8 and 10 minutes, and the game only tells the next one."""
    later = {5: 1440.0, 4: 1080.0, 3: 600.0, 2: 0.0}.get(board.state.defcon)
    return None if later is None or board.status.next_defcon_in is None else board.status.next_defcon_in + later


def headline(board: Board) -> str:
    status, defcon = board.status, board.state.defcon
    allowed = {5: "Everybody builds, nobody can shoot.", 4: "Everybody builds, nobody can shoot.", 3: "Ships and aircraft fight.", 2: "Ships and aircraft fight.",
               1: "Nuclear weapons are allowed."}.get(defcon, "")
    war = until_war(board)
    soon = f" Nuclear weapons in about {minutes(war)}." if war is not None else ""
    timer = f" The match ends in {minutes(status.victory_timer)}, and what is not fired by then was built for nothing." if status.victory_timer is not None else ""
    return f"BRIEF at {clock(board.time)[:5]}, DEFCON {defcon}. {allowed}{soon}{timer}"


def largest(board: Board, team: int, most: int) -> list[City]:
    """The cities of a team in which most people are left."""
    return sorted((city for city in board.state.cities if city.team == team and city.population >= LARGE), key=lambda city: -city.population)[:most]


def losses(board: Board, since: int) -> Counter[int]:
    """People that each team has killed of ours after event number `since`. -1: nobody knows who it was."""
    return Counter({by: dead for (by, whose), dead in board.killed(since).items() if whose == board.me})


def bombed(board: Board) -> bool:
    """Whether a nuclear weapon has hit our land, as far as our side can tell for certain. What is shot down over a city kills people, too, and long before DEFCON 1."""
    return (any(event.event == "city_hit" and event.data.get("team") == board.me and board.nuclear(event) for event in board.events)
            or any(hit.nuclear for hit in board.struck))


def _no_weapon(board: Board, event: Event) -> str | None:
    """A hit on a city of ours in words, if it was no nuclear weapon, or if nobody knows. None: it was one. Whoever reads the brief takes every word for a fact."""
    nuclear, city, dead = board.nuclear(event), event.data.get("city") or "a city", people(int(event.data.get("deaths") or 0))
    if nuclear:
        return None
    if nuclear is None:
        return f"your city {city} was hit, {dead} dead, nobody knows by what"
    wreck = board.blast(event)
    what = {"fighter": "a fighter", "bomber": "a bomber", "nuke": "a missile"}.get(str(wreck.data.get("type")) if wreck else "", "something")
    return f"{what} was shot down over your city {city}, and its explosion killed {dead}. That was no nuclear weapon"


def standing(board: Board, harm: Mapping[int, int], cities: int = 3, kinds: Mapping[int, str] | None = None) -> list[str]:
    """Us and everybody else, one line each. `harm`: people that each team has killed of ours. `cities`: how many of each enemy are named. `kinds`: what a team is, where
    somebody knows it better than the game (persona.kinds). That one only tells its own scripted players from everybody else, who may be people or language models."""
    me, scores, level = board.state.me, {seat.id: seat.score for seat in board.status.teams}, board.state.defcon
    lines = []
    if me:
        mine = scores.get(board.me, me.score)
        ahead, all = sum(score > mine for score in scores.values()), len(scores)
        rank = " (nobody has more)" if not ahead else " (the fewest of all)" if ahead == all - 1 else f" (place {ahead + 1} of {all})"
        lines.append(f"YOU hold {lands_of(me.territories)}: {mine:g} points{rank if any(scores.values()) else ''}, {me.population / 1e6:.0f} of {me.population_start / 1e6:.0f} million people alive.")
    for team in board.state.teams:
        alive, start = board.people(team.id)
        shown = board.shown(team.id)
        silos, firing = shown.known["silo"], shown.firing
        side = "your ally" if team.ally else "you have a ceasefire with him" if team.we_ceasefire else "enemy"
        kind = (kinds or {}).get(team.id) or ("who can talk" if team.kind == "human" else "")
        who = f"t{team.id} {quote(team.name)}" + (f", {kind}," if kind else "")
        parts = [f"{who} holds {lands_of(team.territories)}, {side}: {team.score:g} points, {alive / 1e6:.0f} of {start / 1e6:.0f} million alive."]
        if level == 1:
            parts.append(f"He killed {people(harm.get(team.id, 0))} of yours." if harm.get(team.id) else "He has killed none of yours as far as you know." if harm.get(-1) else
                         "He has killed none of yours.")
            parts.append(f"He has launched missiles, the last ones {minutes(board.time - shown.last_launch)} ago." if shown.last_launch is not None else "Nobody has seen him launch a missile.")
        if level <= 3:
            parts.append("You have seen none of his silos." if not silos else f"You have seen {plural(silos, 'silo')} of his, " +
                         (f"{firing} of them {'fires' if firing == 1 else 'fire'} and cannot defend him." if firing else "none of them fires."))
        if level <= 2 and cities:
            large = largest(board, team.id, cities)
            parts.append("His largest cities: " + ", ".join(f"{city_ref(city.id)} {city.name} {city.population / 1e6:.0f}" for city in large) + " million." if large else "No large city of his is left.")
        lines.append(" ".join(parts))
    return lines


def incoming(board: Board) -> str:
    """Missiles that come at us, by place: what our radar has seen, and what everybody has heard. It never says that nothing is coming, only that we see nothing."""
    attacks, unclear = board.attacks(), sum(1 for track in board.incoming() if track.may_hit_us and track.impact is None)
    unseen = [f"t{team.id}" for team in board.state.teams if not team.ally and board.unseen(team.id)]
    heard = f" {listing(unseen)} launched missiles that your radar has not seen, and they may be for you." if unseen else ""
    if not attacks and not unclear:
        if board.state.defcon > 1:
            return ""
        return ("You see no missile that comes at you." if board.units("radar") else "You have no radar left that would show you missiles.") + heard

    def name(attack: Attack) -> str:
        return attack.place.name if isinstance(attack.place, City) else "your fleet" if isinstance(attack.place, Fleet) else f"your {attack.place.type}"

    text = ""
    if attacks:
        first = min(attack.tracks[0].impact_at or 0.0 for attack in attacks) - board.time
        gravest = sorted(attacks, key=lambda attack: -len(attack.tracks))
        named = ", ".join(f"{name(attack)} {len(attack.tracks)}" for attack in gravest[:5]) + (f" and {plural(len(attacks) - 5, 'more place')}" if len(attacks) > 5 else "")
        text = f"COMING AT YOU: {plural(sum(len(attack.tracks) for attack in attacks), 'missile')}, the first hits in {minutes(first)}: {named}."
    more = f"{plural(unclear, 'more missile' if text else 'missile')} may be for you, it is too early to tell." if unclear else ""
    return " ".join(filter(None, [text, more])) + heard


def news(board: Board, since: int, most: int = 7) -> list[str]:
    """What happened after event number `since`, the important things only."""
    lines: list[str] = []
    killed: Counter[int] = Counter()                    # Of an enemy, by us
    dead: Counter[tuple[str, int]] = Counter()          # In a city of ours, by whom
    lost: Counter[str] = Counter()
    sunk: Counter[tuple[str, int]] = Counter()          # What we destroyed, and what we saw others destroy
    gone: Counter[tuple[str, int]] = Counter()
    found: Counter[int] = Counter()
    sides: dict[int, str] = {}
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
            other = _no_weapon(board, event) if team == board.me else None
            if other:
                lines.append(other)
            elif team == board.me:
                dead[str(data.get("city", "a city")), by if isinstance(by, int) else -1] += int(data.get("deaths") or 0)
            elif by == board.me and isinstance(team, int):
                killed[team] += int(data.get("deaths") or 0)
        elif event.event == "lost" and data.get("type") == "nuke":
            shot_down += 1
        elif event.event == "lost" and data.get("type") in ("silo", "radar", "airbase", "battleship", "carrier", "sub"):
            lost[str(data["type"])] += 1
        elif event.event == "destroyed" and data.get("type") in ("silo", "airbase", "battleship", "carrier", "sub") and isinstance(team, int):
            (sunk if by == board.me else gone)[str(data["type"]), team] += 1
        elif event.event == "sighted" and data.get("type") == "silo" and isinstance(team, int):
            found[team] += 1
        elif event.event == "alliance" and isinstance(team, int):       # Also when an alliance ends, and when an ally begins or stops to share his radar
            sides[team] = _side(board, team, data)
        elif event.event == "vote":
            lines.append(f"vote {data.get('vote')} by t{data.get('by')}: {data.get('what')}, {data.get('result') or 'open'}")
    lines += [text for text in sides.values() if text]
    lines += [f"t{team} has launched missiles" for team in dict.fromkeys(launched)]
    lines += [f"{f't{by}' if by >= 0 else 'somebody'} hit your city {city}, {people(count)} dead" for (city, by), count in dead.most_common(3)]
    if len(dead) > 3:
        lines.append(f"and {len(dead) - 3} more of your cities, {people(sum(count for _, count in dead.most_common()[3:]))} dead")
    lines += [f"you killed {people(count)} of t{team}" for team, count in killed.most_common()]
    if shot_down:
        lines.append(f"{plural(shot_down, 'missile')} of yours shot down")
    lines += [f"you lost {plural(number, kind)}" for kind, number in lost.items()]
    lines += [f"you destroyed {plural(number, kind)} of t{team}" for (kind, team), number in sunk.items()]
    lines += [f"t{team} lost {plural(number, kind)}" for (kind, team), number in gone.items()]
    lines += [f"{plural(number, 'silo')} of t{team} came into sight" for team, number in found.items()]
    return lines[:most]


def _side(board: Board, team: int, data: Mapping[str, Any]) -> str:
    """Where a team stands after a change of alliances. Whoever is thrown out of one hears it from nothing else."""
    if team == board.me:
        allies = [f"t{other.id}" for other in board.state.teams if other.ally]
        return f"your alliance has changed, {' and '.join(allies)} {'are' if len(allies) > 1 else 'is'} in it with you" if allies else "you are in an alliance with nobody now"
    if not data.get("ally"):
        return f"t{team} is in alliance {data.get('alliance')}, not in yours"
    return f"t{team} is your ally" + (" and shows you what his radar sees" if data.get("shares_radar") else "")


def contradictions(board: Board, orders: Doctrine, harm: Mapping[int, int]) -> list[str]:
    """Where the orders in force and the war do not go together, as facts side by side. A small model holds on to what it has once decided and overlooks
    that it was decided in another situation."""
    found = []
    for team in board.state.teams:
        name = f"t{team.id}"
        if harm.get(team.id) and name in orders.spare:
            found.append(f"{name} has killed {people(harm[team.id])} of your people, and your order is not to fire at him.")
        elif harm.get(team.id) and team.we_ceasefire and not team.ally:
            found.append(f"{name} has killed {people(harm[team.id])} of your people, and you have a ceasefire with him.")
        if name in orders.first and team.population < 1e7 and board.state.defcon == 1:
            found.append(f"{name}, whom you hit first, has only {people(team.population)} people left.")
    if board.state.defcon == 1 and orders.release in ("hold", "after_their_silos") and any(harm.values()) and Arsenal.of(board).total and bombed(board):
        silos = [enemy for enemy in board.state.enemies if enemy.type == "silo"]
        firing = sum(1 for silo in silos if silo.state and silo.state != "defend")
        found.append("Nuclear weapons fall on your land, and " + (
            "your order is to hold yours." if orders.release == "hold" else
            f"yours wait until most enemy silos that you know are firing. You know {len(silos)}, and {firing or 'none'} of them {'fires' if firing <= 1 else 'fire'}."))
    waiting = board.bombers_ready() if board.state.defcon == 1 and orders.bombers != "strike" else 0
    if waiting:
        found.append(f"{plural(waiting, 'bomber')} {'stands' if waiting == 1 else 'stand'} ready with a nuclear missile each, and your order for bombers is to {'hunt ships' if orders.bombers == 'ships' else 'stay on the ground'}.")
    return found


def table(board: Board, harm: Mapping[int, int], kinds: Mapping[int, str] | None = None) -> list[str]:
    """Who the others are and how we stand with them, in as few words as possible, for a question about nothing but the talk."""
    scores = {seat.id: seat.score for seat in board.status.teams}
    return [f"t{team.id} {quote(team.name)}, " + ", ".join(filter(None, [(kinds or {}).get(team.id) or ("who can talk" if team.kind == "human" else "a script that cannot talk"),
            "your ally" if team.ally else "you have a ceasefire with him" if team.we_ceasefire else "your enemy", f"{scores.get(team.id, team.score):g} points",
            f"has killed {people(harm[team.id])} of yours" if harm.get(team.id) else ""])) for team in board.state.teams]


Said = tuple[float, str, str]       # Something that we have said ourselves: when, to whom ("all", "allies", "t1"), and what


def chat(board: Board, since: int, most: int = 10, mine: Iterable[Said] = ()) -> list[str]:
    """What the others have said since then, quoted, so that nobody can pass his words off as part of the brief. `mine`: what we have said ourselves, which the game tells nobody. It
    stands between the words of the others where it was said. A long message comes in two or three lines of the chat, and is one here: players lost words that were for them alone when only the last
    lines were kept."""
    begins, lines = min((event.time for event in board.events if event.seq > since), default=board.time), list[tuple[float, str]]()
    for event, who, to, text in conversation(board.events, board.me if board.me is not None else -1):
        if event.seq > since:
            private = " to you alone" if to == "you alone" else " to his allies" if to == "the alliance" else ""
            sender = f"t{who} {quote(board.team_name(who))}" if who >= 0 else f"{quote(str(event.data.get('name')))}, who only watches,"
            lines.append((event.time, f"{sender} says{private}: {quote(text, 360)}"))
    for time, to, text in mine:
        if time >= begins:
            lines.append((time, f"you said {'to all' if to == 'all' else 'to your allies' if to == 'allies' else f'to {to} alone'}: {quote(text, 360)}"))
    return [line for _, line in sorted(lines, key=lambda line: line[0])][-most:]


def spoken_to(board: Board, since: int) -> tuple[bool, str]:
    """Whether another player has said something since then, and to whom an answer goes: "all", or the team that spoke in private."""
    said = [(who, to) for who, to, _ in (read_chat(event) for event in board.events if event.seq > since and event.event == "chat") if who >= 0 and who != board.me]
    if not said:
        return False, "all"
    who, to = said[-1]
    return True, f"t{who}" if to == "you alone" else "allies" if to == "the alliance" else "all"


def deals(board: Board, about: Collection[str] | None = None) -> dict[str, tuple[str, str | None, int | None]]:
    """What can be agreed or broken with other people, and how the tool `diplomacy` wants to hear it. Computer players make no deals. `about`: only with these ("t1"), because they have spoken. A
    small model that may choose among all of them makes peace with the wrong one."""
    found: dict[str, tuple[str, str | None, int | None]] = {}
    for vote in board.state.votes[:2]:
        number = int(vote.get("vote", 0))
        found[f"vote yes on {number}"], found[f"vote no on {number}"] = ("vote_yes", None, number), ("vote_no", None, number)
    for team in board.state.teams:
        name = f"t{team.id}"
        if about is not None and name not in about:
            continue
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


def say_field(to: str = "", over: bool = False) -> Field:
    """`to`: who has spoken and gets an answer. "all": in the chat of everybody. "": nobody has. Who will read it is told, or Red's secrets go to Blue. In two whole matches nearly every line
    of a small model told all enemies whom it would hit next, as if it spoke to its own staff. `over`: the match is, and there are no secrets any more."""
    secret = "" if over else ", your enemies too, so nothing true about your plan, your targets or what you hold back"
    about = (f'a line of at most 15 words for the other players, in character, or "". Everybody reads it{secret}' if not to
             else f"your answer to the other player, a line of at most 15 words. Everybody reads it{secret}" if to == "all"
             else f"your answer to {to}, a line of at most 15 words. Nobody else reads it")
    return Field("say", about, limit=SAY_LIMIT)


def look_field(places: Iterable[str]) -> Field:
    """What the commander wants to see with the next question. A place, and at most two words on how: a small model has to carry every one of them."""
    return Field("look", 'what you want to see with the next question: a place (me, t1, c25, or me-t1 for the way from your land to his), and if you like "globe" to see it from above on the '
                         f'globe, and one of {", ".join(OVERLAYS)}. Leave it out to see the whole world', (*places, GLOBE, *OVERLAYS), many=3, optional=True)


def shown(what: str = "", globe: bool = False, lon: float = 0.0, lat: float = 0.0, zoom: float = 1.0, layer: str = "") -> str:
    """What the picture beside the brief shows. Whoever chooses his vantage point has to know where he stands."""
    where = (f"PICTURE, as you asked: {what}, {'from above on the globe' if globe else 'on the flat map'}. In the middle {abs(lat):.0f}{'N' if lat >= 0 else 'S'} {abs(lon):.0f}{'E' if lon >= 0 else 'W'}, "
             f"zoom {zoom:g}." if what else "PICTURE: the whole world on the flat map.")
    return " ".join(filter(None, [where, LAYER_SAYS.get(layer, ""), "Every team has its colour, see the list in the corner."]))


def deal_field(options: Iterable[str]) -> Field:
    choices = ("none", *options)
    return Field("deal", f"one of: {', '.join(choices)}. A ceasefire keeps your units from firing at him and destroys your missiles that are on their way to him. He has to agree in the same way", choices, usual="none", optional=True)


def last_seq(events: Iterable[Event]) -> int:
    return max((event.seq for event in events), default=0)
