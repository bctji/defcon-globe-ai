"""The situation in words, for somebody who cannot see the globe.

A language model reads one briefing (what does not change: teams and cities), one full report, and after that only reports of what
changed. Sections always come in the same order and look the same, and nothing that was sent is ever rewritten, so that the
provider can cache all of it. Every line stands for one thing (`Line.key`) and is repeated only when its `gist` changes: a fleet that
sails on or a plane that burns fuel is no news.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from . import geo
from .arsenal import EXTRA, HITS_NEEDED, WARHEADS, Magazine
from .board import CITY_IDS, CITY_SEES, Attack, Board, Launch, Track, city_ref, one_line, reaches, ref, switching
from .gunnery import WORTH, Plan
from .models import AIRCRAFT, BUILDINGS, SHIPS, Candidate, City, Enemy, Event, Fleet, Unit
from .places import TERRITORIES, describe, region_name
from .resolver import Aim

FAR_AWAY = 1e9
LIFE_PER_HIT = 10               # A hit takes so much `life` from a building, and half of the missiles that are in it
OWN_FIRE = "the explosion of something that you shot down there"     # The game says then that we did it ourselves
UNSEEN = " by somebody you have not seen"       # Mostly a missile that our radar has not shown
DISSOLVED = 3                   # So many missiles of one side never vanish in the same moment by themselves: in eleven matches it was always a single one
BATTLE = 8.0                    # Degrees between ships that are told together
FLEET_GAP = 4.0                 # Degrees from a ship to the next one in its fleet. The game puts them three apart
COMPASS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")
SHOWN_TARGETS = 8
SHOWN_PLACES = 12
SHOWN_WAYS = 5
SHOWN_HITS = 8
SHOWN_CITIES = 12
SHOWN_PLANES = 6
SHOWN_MIRVS = 4
HELD_UP = 0.9                   # Part of its speed that a fleet makes at most when it is worth a word
CLOSE = 15.0                    # Degrees between a fleet of ours and an enemy ship. Battleships reach 10
NOBODY_LEFT = 50_000            # Fewer people than this in a city are not worth another missile
SHOWN_EVENTS = 16
SHOWN_SAYINGS = 8
PIECE = (40, 120)               # Letters. A longer text comes in pieces: the game cuts it right there, and players like ours at the end of a sentence or a word
LONGEST_SAYING = 480            # So long, pieces are put together again
NO_NEWS = re.compile(r" has joined the game$| renamed to |^A new spectator is connecting$")        # The game says that of ourselves, too, and the briefing has all names
ON_ORDER = ("launch", "fighters", "bombers", "mirv", "doomsday")       # States in which a unit does only what it is told. In others it finds its targets itself


@dataclass
class Line:
    key: str
    text: str
    gist: str = ""

    def __post_init__(self) -> None:
        self.gist = self.gist or self.text


@dataclass
class Section:
    title: str
    lines: list[Line] = field(default_factory=list)
    volatile: bool = False              # Is always sent in full
    says_gone: bool = True              # Tells when a line is not there any more

    def add(self, key: str, text: str, gist: str = "") -> None:
        self.lines.append(Line(key, text, gist))


def millions(people: float) -> str:
    return f"{people / 1e6:.1f}M" if people < 9.95e7 else f"{people / 1e6:.0f}M"


def seconds(value: float | None) -> str:
    return "?" if value is None else f"{max(0, round(value))} s"


def clock(time: float) -> str:
    whole = int(time)
    return f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02}"


def names(kind: str, ids: Iterable[int]) -> str:
    return " ".join(ref(kind, id) for id in ids)


def plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def listing(things: Sequence[str]) -> str:
    """a, b and c"""
    return " and ".join(filter(None, [", ".join(things[:-1]), *things[-1:]]))


def teams_of(tracks: Iterable[Track]) -> str:
    return listing([f"t{team}" for team in dict.fromkeys(track.team for track in tracks)])


class Reporter:
    """Writes reports about a board and remembers what it has told already."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self._told: dict[str, str] = {}             # Line key: gist
        self._unplaced: dict[str, int] = {}         # What was still to be placed in the last report, by type
        self._truces: set[int] = set()              # With whom we had a ceasefire then
        self._match = board.match                   # The match of which all this is true
        self._last_seq = 0
        self.chat_read = 0                      # Number of the last line of the chat that the reader has had some other way (mcp_server.py)

    # -----------------------------------------------------------------------------------------------------------------
    # What does not change

    def briefing(self) -> str:
        """Teams, and all cities with their short names. Once per conversation."""
        board = self.board
        me = next((seat for seat in board.status.teams if seat.kind == "me"), None)
        lands = " and ".join(TERRITORIES.get(name, name) for name in (me.territories if me else []))
        plays = board.me >= 0
        lines = ["BRIEFING", f'You are t{board.me} {quote(me.name if me else board.status.name)}, you hold {lands or "no territory"}.' if plays
                 else "You only watch this match: you have no team, and nobody takes orders from you."]
        for team in board.state.teams:
            kind = "a person or a language model, who can talk" if team.kind == "human" else "the computer"       # The game does not say which
            side = "" if not plays else ": your ally" if team.ally else ": enemy, but you have a ceasefire with him" if team.we_ceasefire else ": enemy"
            lines.append(f't{team.id} is {quote(team.name)}, {kind}, holds {" and ".join(TERRITORIES.get(name, name) for name in team.territories)}{side}.')
        cities = board.state.cities
        home = geo.middle([(city.lon, city.lat) for city in board.my_cities()])
        for id in [board.me] + [team.id for team in board.state.teams]:
            group = sorted((city for city in cities if city.team == id), key=lambda city: -city.population_start)
            if not group:
                continue
            title = "YOUR CITIES" if id == board.me else f"CITIES OF t{id}"
            if id != board.me and plays:
                arc = geo.distance(*home, *geo.middle([(city.lon, city.lat) for city in group]))
                title += f" (centre {arc:.0f} degrees from yours: missiles take {geo.nuke_time(arc):.0f} s, bombers {arc / geo.BOMBER_SPEED:.0f} s, ships {arc / geo.SHIP_SPEED:.0f} s, submarines {arc / geo.SUB_SPEED:.0f} s)"
            struck = any(city.population < city.population_start for city in group)
            entries = [f"{city_ref(city.id)} {city.name} {f'{city.population / 1e6:.1f} of ' if city.population < city.population_start else ''}{city.population_start / 1e6:.1f} "
                       + geo.format_position(city.lon, city.lat) for city in sorted(group, key=lambda city: -city.population)]
            lines.append(f"{title}, millions of people {'now (of so many ' if struck else ''}at the start{')' if struck else ''}, position:")
            lines.append("; ".join(entries))
        return "\n".join(lines)

    # -----------------------------------------------------------------------------------------------------------------
    # What does

    def full(self) -> str:
        """Everything as it is now."""
        self._told.clear()
        return self._write(everything=True)

    def changes(self) -> str:
        """What is new since the last report, and always what is urgent."""
        return self._write(everything=not self._told)

    def _write(self, everything: bool) -> str:
        board = self.board
        with board.lock:
            if board.match != self._match:          # Nothing of the last war is news in this one
                self._match, everything = board.match, True
                for known in (self._told, self._unplaced, self._truces):
                    known.clear()
            if board.events and board.events[-1].seq < self._last_seq:
                self._last_seq = self.chat_read = 0             # The game client was started anew and counts from 1 again
            sections = [self._head(), self._incoming(), self._launches(), self._ready(), self._people(), self._forces(), self._allies(), self._enemies(), self._targets(),
                        self._events(), self._chat()]
            last_seq = max(self._last_seq, board.events[-1].seq) if board.events else self._last_seq
        lines = [] if everything else ["Only what changed. Anything that is not mentioned is as before, but whatever sails or flies has moved on."]
        told: dict[str, str] = {}
        for section in sections:
            keep = []
            for line in section.lines:
                told[line.key] = line.gist
                if everything or section.volatile or self._told.get(line.key) != line.gist:
                    keep.append(line.text)
            if section.says_gone and not section.volatile and not everything:
                gone = [key.split(":", 1)[1] for key in self._told if key.startswith(section.title + ":") and key not in told]
                keep += [f"  none any more: {', '.join(gone)}"] if gone else []
            if keep and section.title:
                lines.append(section.title)
            lines += keep
        self._told, self._last_seq = told, last_seq
        return "\n".join(lines)

    def _head(self) -> Section:
        board, status = self.board, self.board.status
        section = Section("", volatile=True)
        next_level = f", DEFCON {status.defcon - 1} in {seconds(status.next_defcon_in)}" if status.defcon > 1 and status.next_defcon_in is not None else ""
        timer = f" | the match ends in {seconds(status.victory_timer)}" if status.victory_timer is not None else ""
        speed = f"{status.speed:g}x" if status.speed else "paused"
        over = status.phase == "finished"
        section.add("now", f"SITUATION at {clock(board.time)} ({board.time:.0f} s)"
                    + (f": {_verdict(None if status.draw else status.winner, board)}" if over else f" DEFCON {board.state.defcon}{next_level} | speed {speed}{timer}"))

        me, scores = board.state.me, {seat.id: seat.score for seat in status.teams}
        own = f"you {scores.get(board.me, 0):g}"
        if me:
            own += f" ({millions(me.population)} of {millions(me.population_start)} alive)"
        others = [f"t{team.id} {quote(team.name)} {team.score:g} ({millions(team.population)})" for team in board.state.teams]
        section.add("score", "SCORE " + " | ".join([own, *others] if board.me >= 0 else others))
        if me:
            left = [f"{count} {type}" for type, count in me.units_left.items() if count]
            if not left and self._unplaced:         # Whoever read of it hears what became of it
                placed = Counter(event.data.get("type") for event in board.events if event.seq > self._last_seq and event.event == "placed")
                late = [f"{count - placed[type]} {type}" for type, count in self._unplaced.items() if count > placed[type]] if board.state.defcon < 4 else []
                section.add("unplaced", f"NOT PLACED BEFORE DEFCON 3, so lost: {', '.join(late)}" if late else "Everything is placed.")
            self._unplaced = {type: count for type, count in me.units_left.items() if count}
            if left:
                costs = f". You cannot pay for all: you have {me.credits} credits, and one costs: {', '.join(f'{type} {cost}' for type, cost in me.unit_costs.items())}" if me.unit_costs else ""
                section.add("unplaced", f"NOT PLACED YET {', '.join(left)}" + (" (lost at DEFCON 3)" if board.state.defcon > 3 else "") + costs)
        truces = {team.id for team in board.state.teams if team.we_ceasefire and not team.ally} if not over else set()
        ended = sorted(self._truces - truces - {team.id for team in board.state.teams if team.ally}) if not over else []
        self._truces = truces
        if truces:
            section.add("truce", f"CEASEFIRE you hold your fire at {listing([f't{id}' for id in sorted(truces)])}, and nobody can tell you whether they do the same")
        if ended:
            section.add("truce over", f"CEASEFIRE OVER with {listing([f't{id}' for id in ended])}: your units fire there again. Whoever joins or leaves an alliance loses all that he had")
        sailing = [" ".join([ref("f", fleet.id), *([seconds(self._voyage(fleet)[0])] if fleet.eta is not None else []), *(["held up"] if self._pace(fleet) < HELD_UP else [])])
                   for fleet in board.state.fleets if fleet.moving]
        still = [ref("f", fleet.id) for fleet in board.state.fleets if not fleet.moving]
        if (sailing or still) and not over:
            section.add("fleets", "FLEETS " + "; ".join([f"on their way: {', '.join(sailing)}"] * bool(sailing) + [f"lying still: {' '.join(still)}"] * bool(still)))
        earth = board.state.earth
        if earth and over:
            section.add("earth", f"THE WORLD AFTER IT: {earth.lights:,} of {earth.lights_start:,} lights are left at night, {plural(earth.fires, 'fire')} on the ground, "
                        f"the soot lets {earth.sunlight:.0%} of the sunlight through, and it is {earth.cooling:.1f} degrees colder")
        return section

    def _incoming(self) -> Section:
        """Foreign missiles, with the doubt that the game has about them: all in one line, then what of ours they will hit, and at last what they may hit while it
        is too early to tell."""
        board = self.board
        if board.status.phase == "finished":
            return Section("", volatile=True)       # Nothing comes down any more
        if board.me < 0:
            section, flying = Section("MISSILES IN THE AIR", volatile=True), Counter(missile.team for missile in board.state.nukes)
            section.lines += [Line("in", "  " + ", ".join(f"{number} of t{team}" for team, number in sorted(flying.items())))] if flying else []
            return section
        section = Section("INCOMING MISSILES, your cities first, in the order of impact", volatile=True)
        tracks = board.incoming()
        if not tracks:
            section.lines += self._unseen()
            return section
        coming = [track for track in tracks if track.aim]
        unclear = [track for track in tracks if track.may_hit_us and track.impact is None]
        beside = [track for track in tracks if track.may_hit_us and track.impact and not track.aim]
        away = [track for track in tracks if not track.may_hit_us]
        told = [f"{len(coming)} at you from {teams_of(coming)}, {'the first ' if len(coming) > 1 else ''}in {self._when(coming[:1])}"] if coming else []
        told += [f"{plural(len(beside), 'MIRV')} at others that will hit you, too"] if beside else []
        told += [f"{len(unclear)} from {teams_of(unclear)} may be for you, too early to tell"] if unclear else []
        allied = sum(1 for track in away if track.other and board.is_ally(track.other.team))
        told += [(f"{len(away)} elsewhere" if told else f"none of the {len(away)} on your radar is for you") + (f" ({allied} at your allies)" if allied else "")] if away else []
        section.add("in", f"  {'; '.join(told)}")

        mirvs = [track for track in tracks if track.mirv and track.may_hit_us]
        if mirvs:
            one = len(mirvs) == 1
            split = min((track.splits_at for track in mirvs if track.splits_at is not None), default=None)
            when = f"{'' if one else ' each, the first'} in {seconds(split - board.time)}" if split is not None else "" if one else " each"
            sure = "" if all(track.certain for track in mirvs if track.falls_on) else "probably "
            cities = sorted((city for track in mirvs for city in track.falls_on), key=lambda city: -city.population)
            falls = f", {sure}also for {_some(map(self._name_ours, cities), SHOWN_PLACES, 'of your cities')}" if cities else ""
            section.add("in-mirv", f"  {plural(len(mirvs), 'MIRV')} will split into {WARHEADS} missiles{when}{falls}")

        attacks = board.attacks()
        several = len({track.team for track in coming}) > 1
        gravest = sorted(attacks, key=lambda attack: -self._at_stake(attack.place))[:SHOWN_PLACES]
        for attack in (attack for attack in attacks if attack in gravest):
            section.add(f"in-{self._name_ours(attack.place)}", f"  {self._strike_text(attack, several)}")
        rest = [track for attack in attacks if attack not in gravest for track in attack.tracks]
        if rest:
            first = min(rest, key=lambda track: track.impact_at or 0.0)
            section.add("in-more", f"  and {plural(len(rest), 'missile')} at {plural(len(attacks) - len(gravest), 'place')} with less at stake, the first in {self._when([first])}")
        courses = [self._name_ours(place) for track in unclear for place in track.on_course or ()]
        if 0 < len(set(courses)) <= 2 * SHOWN_WAYS:         # A list of half of what we have tells nobody anything
            section.add("in-course", f"  too early to tell, but on {'their courses' if len(unclear) > 1 else 'its course'} {'lies' if len(set(courses)) == 1 else 'lie'} "
                        f"{_some(courses, SHOWN_WAYS, 'of your places')}")
        section.lines += self._unseen()
        return section

    def _at_stake(self, place: City | Unit | Fleet) -> float:
        """What we lose there, for a choice where there is no room for everything: millions of people, or missiles that are not fired yet, or ships."""
        if isinstance(place, City):
            return place.population / 1e6
        if isinstance(place, Fleet):
            return len(place.units)
        aboard = self._aboard(place)
        return aboard.launch + aboard.extra

    def _aboard(self, building: Unit) -> Magazine:
        """Missiles that go down with a building, also those that wait for their launch."""
        return Magazine(building.nukes or 0, self.board.magazine(building).extra)

    def _unseen(self) -> list[Line]:
        """Everybody hears of a launch, but only radar shows the missiles. They have just begun, or we are blind."""
        board, lines = self.board, []
        for team in board.state.teams:
            launches = [] if team.ally else board.unseen(team.id)
            if launches:
                times = [time - board.time for launch in launches for time in board.arrival(launch)]
                where = ", ".join(dict.fromkeys(map(self._launch_place, launches)))
                radar = "yet" if board.units("radar") else "and you have none left"
                lines.append(Line(f"in-unseen{team.id}", f"  not on your radar {radar}: what t{team.id} launched from {where} may be for you, in {max(0.0, min(times)):.0f} to {max(times):.0f} s"))
        return lines

    def _launch_place(self, launch: Launch) -> str:
        """The silo, or where the submarines are: whoever reads that can strike them there."""
        silo = self.board.launcher(launch)          # Unless it has been destroyed since
        return f"{ref('e', silo.id)} silo {region_name(silo.lon, silo.lat, 'silo')}" if silo else describe(launch.lon, launch.lat)

    def _strike_text(self, attack: Attack, several: bool) -> str:
        """Missiles at the same place of ours: "c14 London 5.1M: 2 in 104 to 128 s", or "maybe 2" if each may hit something else as well. Where `several` teams
        attack us, it also says which."""
        place, tracks, sure = attack.place, attack.tracks, attack.certain
        if isinstance(place, City):
            worth = f" {millions(place.population)}"
        elif isinstance(place, Fleet):
            worth = f" of {plural(len(place.units), 'ship')}"
        else:
            aboard = self._aboard(place)
            worth = f" with {_stock_text('silo', aboard)}" if aboard != Magazine() else ""
        number = f"{sure}, maybe {len(tracks)}," if 0 < sure < len(tracks) else str(sure) if sure else f"maybe {len(tracks)}"
        others = [] if sure else list(dict.fromkeys(self._place_text(track.other) for track in tracks if track.other))
        return f"{self._name_ours(place)}{worth}: {number}" + (f" from {teams_of(tracks)}" if several else "") + f" in {self._when(tracks)}" + (f", or at {' or '.join(others)}" if others else "")

    @staticmethod
    def _name_ours(thing: City | Unit | Fleet) -> str:
        if isinstance(thing, City):
            return f"{city_ref(thing.id)} {thing.name}"
        return f"{ref('f', thing.id)} fleet" if isinstance(thing, Fleet) else f"{ref('u', thing.id)} {thing.type}"

    def _place_text(self, place: Candidate) -> str:
        """A place that may belong to anybody."""
        ours = place.team == self.board.me
        return f"{ref('u' if ours else 'e', place.id)} {place.name or place.type}" + ("" if ours else f" of t{place.team}")

    def _when(self, tracks: Sequence[Track]) -> str:
        """Time to the first impact and to the last one, each with its error where that is large enough to matter: "45+-12 to 90+-32 s"."""
        times = []
        for track in (tracks[0], tracks[-1]):
            left = max(0.0, (track.impact_at or 0.0) - self.board.time)
            error = track.error or 0.0
            times.append(f"{left:.0f}" + (f"+-{error:.0f}" if error >= 10 and error > left / 6 else ""))
        return f"{' to '.join(dict.fromkeys(times))} s"

    def _launches(self) -> Section:
        """Where missiles were launched since the last report."""
        section = Section("LAUNCHES DETECTED since the last report", volatile=True)
        places: dict[int, list[list[Launch]]] = defaultdict(list)
        for launch in self.board.launches if self.board.status.phase != "finished" else ():
            if launch.seq > self._last_seq:
                same = next((found for found in places[launch.team] if geo.distance(found[-1].lon, found[-1].lat, launch.lon, launch.lat) < FLEET_GAP), None)
                same.append(launch) if same else places[launch.team].append([launch])
        for team, fired in places.items():
            section.add(f"launch{team}", f"  t{team} from " + ", ".join(self._launch_place(found[-1]) + (" (several)" if len(found) > 1 or found[0].more else "") for found in fired))
        return section

    def _ready(self) -> Section:
        """One line on what could fire and does not. Weapons that are left at the end were wasted."""
        section = Section("", volatile=True)
        board = self.board
        if board.state.defcon > 1 or board.me < 0:
            return section
        parts = []
        for type in EXTRA:
            stock, waiting, units = board.stocks(type), board.waiting(type), board.units(type)
            if stock != Magazine() or waiting != Magazine():
                armed = sum(unit.state in ("launch", EXTRA[type]) for unit in units)
                parts.append(f"{_stock_text(type, stock, waiting)} in {plural(len(units), type)} ({armed or 'none'} in launch mode)")
        bombers = board.bombers()
        flights = [f"{bombers.ready + bombers.ordered} on the ground{_with_orders(bombers.ready, bombers.ordered)}"] if bombers.ready + bombers.ordered else []
        flights += [f"{bombers.flying} in the air"] if bombers.flying else []
        parts += [f"bombers with a missile: {', '.join(flights)}"] if flights else []
        parts += [f"in airbases and carriers {plural(bombers.spare, 'more missile' if flights else 'missile')} for bombers"] if bombers.spare else []
        title = "NEVER FIRED" if board.status.phase == "finished" else "NOT FIRED YET"
        section.add("ready", f"{title} " + ("; ".join(parts) or "nothing, you are out of nuclear weapons"))
        return section

    def _people(self) -> Section:
        """Where our people live now. The briefing has the cities as they were at the start, so there is nothing to tell before the first hit."""
        section, me = Section("YOUR PEOPLE NOW, in millions", says_gone=False), self.board.state.me
        if me and me.population < me.population_start:
            cities = sorted(self.board.my_cities(), key=lambda city: -city.population)
            shown = [f"{city_ref(city.id)} {city.name} {city.population / 1e6:.1f}" for city in cities[:SHOWN_CITIES]]
            rest = f"{len(cities) - SHOWN_CITIES} more cities together {sum(city.population for city in cities[SHOWN_CITIES:]) / 1e6:.1f}"
            section.add(f"{section.title}:", f"  {listing([*shown, rest] if len(cities) > SHOWN_CITIES else shown)}")
        return section

    def _forces(self) -> Section:
        board = self.board
        section = Section("YOUR FORCES")

        def add(key: str, text: str, gist: str = "") -> None:
            section.add(f"{section.title}:{key}", "  " + text, gist)

        silos = board.units("silo")
        for state, title in (("launch", "silos in launch mode (cannot defend)"), ("defend", "silos defending"), ("doomsday", "silos in doomsday mode")):
            group = [silo for silo in silos if silo.state == state]
            if not group:
                continue
            entries, reserves = [], dict[str, int]()
            for silo in group:
                stock = board.magazine(silo)
                extra = [f"{stock.extra if state == 'doomsday' else stock.launch} free", f"{silo.queue} queued"] if silo.queue else []
                if switching(silo) or silo.queue and silo.busy_for > 0:
                    extra.append(f"{'defends' if state == 'defend' else 'next launch'} in {seconds(silo.busy_for)}")
                entries.append((f"{ref('u', silo.id)} {silo.nukes or 0}" + (f" ({', '.join(extra)})" if extra else ""), f"{silo.id} {silo.nukes} {silo.queue > 0} {switching(silo)} {stock.extra}"))
                reserves[ref("u", silo.id)] = stock.extra
            left = list(reserves.values())
            if len(set(left)) == 1:
                reserve = plural(left[0], "doomsday missile") + (" each" if len(group) > 1 else "")
            else:
                reserve = f"doomsday missiles: {', '.join(f'{name} {number}' for name, number in reserves.items())}"
            add(title, f"{title}: {', '.join(text for text, _ in entries)} missiles" + (f", and {reserve}" if any(left) else ""), ";".join(gist for _, gist in entries))
        stands = [(building, -(-building.life // LIFE_PER_HIT)) for building in board.units(*HITS_NEEDED)]
        damaged = [f"{ref('u', building.id)} {building.type} {hits}" for building, hits in stands if 0 < hits < HITS_NEEDED[building.type]]
        if damaged:
            add("damaged buildings", f"damaged buildings, and how many more hits destroy them: {', '.join(damaged)}")

        radars = board.units("radar")
        if radars:
            add("radars", f"radars: {names('u', (radar.id for radar in radars))}")
        dark = [city for city in board.unwatched() if city.population > NOBODY_LEFT] if board.state.defcon < 4 else []
        if dark:
            shown = [f"{city_ref(city.id)} {city.name} {millions(city.population)}" for city in dark[:SHOWN_WAYS]]
            shown += [f"{len(dark) - SHOWN_WAYS} more of your cities"] if len(dark) > SHOWN_WAYS else []
            add("no radar", f"no radar of yours reaches {listing(shown)}: what comes down there you see only {CITY_SEES / geo.NUKE_SPEED:.0f} s before", " ".join(sorted(str(city.id) for city in dark)))
        for base in board.units("airbase"):
            add(f"airbase {ref('u', base.id)}", self._carrier_text(base) + f" at {region_name(base.lon, base.lat, 'airbase')}", f"{base.fighters} {base.bombers} {base.nukes} {base.state} {base.queue > 0}")
        for fleet in board.state.fleets:
            ships = [unit for unit in (board.unit(id) for id in fleet.units) if unit]
            kinds = Counter(ship.type for ship in ships)
            subs = [ship for ship in ships if ship.type == "sub"]
            carriers = [ship for ship in ships if ship.type == "carrier"]
            text = f"{ref('f', fleet.id)} {', '.join(f'{number} {type}' for type, number in kinds.items())} at {describe(fleet.lon, fleet.lat, 'fleet')}"
            gist = f"{sorted(fleet.units)} {fleet.moving} {region_name(fleet.lon, fleet.lat, 'fleet')}"
            if fleet.moving and fleet.target:
                goal = describe(fleet.target["lon"], fleet.target["lat"], "fleet")
                text += f", sailing to {goal}, {self._voyage(fleet)[1]}"
                gist += goal
            far, enemy = min(((geo.distance(fleet.lon, fleet.lat, enemy.lon, enemy.lat), enemy) for enemy in board.state.enemies if enemy.type in SHIPS and enemy.visible),
                             key=lambda entry: entry[0], default=(FAR_AWAY, None))
            if enemy and far < CLOSE:
                text += f"; {plural(round(far), 'degree')} from {ref('e', enemy.id)}, a {enemy.type} of t{enemy.team}"
                text += f", and so near to foreign warships it makes only {self._pace(fleet):.0%} of its speed" if fleet.moving and self._pace(fleet) < HELD_UP else ""
                gist += f" {enemy.id}"
            far, ally = min(((geo.distance(fleet.lon, fleet.lat, ally.lon, ally.lat), ally) for ally in board.state.allies if ally.type in SHIPS), key=lambda entry: entry[0], default=(FAR_AWAY, None))
            if ally and far < BATTLE:
                text += f"; {plural(round(far), 'degree')} from {ref('e', ally.id)}, a {ally.type} of your ally t{ally.team}"
                gist += f" {ally.team}"
            if subs:
                stocks = [board.magazine(sub) for sub in subs]
                stock = Magazine(sum(stock.launch for stock in stocks), sum(stock.extra for stock in stocks))
                text += f"; subs {names('u', (sub.id for sub in subs))}: {_stock_text('sub', stock)}, {', '.join(Counter(sub.state for sub in subs))}"
                gist += f"{[(sub.nukes, stock.extra, sub.state) for sub, stock in zip(subs, stocks)]}"
            if carriers:
                text += "; carriers " + ", ".join(self._carrier_text(carrier) for carrier in carriers)
                gist += f"{[(carrier.fighters, carrier.bombers, carrier.nukes, carrier.state) for carrier in carriers]}"
            add(f"fleet {ref('f', fleet.id)}", text, gist)
        for type in ("fighter", "bomber"):
            planes = board.units(type)
            if planes:
                planes = sorted(planes, key=lambda plane: not plane.nukes)          # Those that can still strike first
                armed = f", {sum(1 for plane in planes if plane.nukes)} with a missile" if type == "bomber" and board.state.defcon == 1 else ""
                shown = [f"{ref('u', plane.id)} over {region_name(plane.lon, plane.lat)}, fuel {plane.fuel or 0:.0f}" + (", empty" if armed and not plane.nukes else "") for plane in planes[:8]]
                more = f" and {len(planes) - 8} more" if len(planes) > 8 else ""
                add(f"{type}s in the air", f"{type}s in the air{armed}: " + "; ".join(shown) + more, names("u", sorted(plane.id for plane in planes)) + armed)
        flying = board.on_the_way()
        if flying:
            people = {city.id: city.population for city in board.state.cities if city.id in flying}
            cities = sorted((id for id in people if people[id] > NOBODY_LEFT), key=lambda id: -people[id])
            shown = [f"{flying[id]} to {self._name(id)}" for id in cities[:SHOWN_PLACES]]
            rest = sum(flying[id] for id in cities[SHOWN_PLACES:])
            shown += [f"{rest} to {len(cities) - SHOWN_PLACES} cities with fewer people"] if rest else []
            empty, buildings = sum(flying[id] for id in people if people[id] <= NOBODY_LEFT), sum(number for id, number in flying.items() if id not in people)
            shown += [f"{empty} to cities where hardly anybody is left"] if empty else []
            shown += [f"{buildings} to buildings, see your enemies"] if buildings else []
            add("your missiles in the air", f"your missiles in the air, {sum(flying.values())}: {', '.join(shown)}", ",".join(shown))
        return section

    def _pace(self, fleet: Fleet) -> float:
        """Which part of its speed a sailing fleet makes. Foreign warships within ten degrees slow it down, to a fifth at the worst, and submarines alone are not slowed."""
        top = geo.SUB_SPEED if any((unit := self.board.unit(id)) and unit.type == "sub" for id in fleet.units) else geo.SHIP_SPEED
        return min(1.0, fleet.speed / top) if fleet.speed else 1.0

    def _voyage(self, fleet: Fleet) -> tuple[float, str]:
        """How long a fleet is still on its way, and that in words: what such voyages really take. The game thinks of too many detours, and as if it stayed as slow as it is now."""
        if fleet.eta is None or not fleet.target:
            return fleet.eta or 0.0, seconds(fleet.eta)
        way, pace = geo.distance(fleet.lon, fleet.lat, fleet.target["lon"], fleet.target["lat"]), self._pace(fleet)
        return geo.sailing_time(fleet.eta * pace, way * pace / (fleet.speed or geo.SHIP_SPEED))

    @staticmethod
    def _carrier_text(unit: Unit) -> str:
        """Airbase or carrier: what is aboard, and what it is set to launch."""
        text = f"{ref('u', unit.id)} {unit.type}" if unit.type == "airbase" else ref("u", unit.id)
        text += f" {unit.fighters or 0} fighters {unit.bombers or 0} bombers {unit.nukes or 0} nukes, set to {unit.state}"
        return text + (f", {unit.queue} queued" if unit.queue else "")

    def _allies(self) -> Section:
        """What our allies have and where, and what they fire at. No alliance lasts for ever, so this also says what the game does not show us of them."""
        board, fire = self.board, self.board.allied_fire()
        section = Section("YOUR ALLIES, as far as the game shows you what they have")
        for team in board.state.teams if board.me >= 0 else []:
            if not team.ally:
                continue
            units, hidden = [unit for unit in board.state.allies if unit.team == team.id], "where its submarines are is not shown to you"
            told = [f"{team.nukes} nuclear weapons ready to fly, not counting MIRVs and doomsday missiles"] if team.nukes is not None else []
            told.append("you see what its radar sees" if team.shares_radar else "it does not share its radar, so you know only what yours sees")
            told += [hidden] if not any(unit.type == "sub" for unit in units) else []
            section.add(f"{section.title}:t{team.id}", f"  t{team.id} {quote(team.name)}: {'; '.join(told)}", f"{(team.nukes or 0) // 20} {told[1:]}")
            self._tell_units(section, units, Counter())
            flying = {target: mine for target, missiles in fire.items() if (mine := [missile for missile in missiles if missile.team == team.id])}
            if flying:
                most = sorted(flying, key=lambda target: -len(flying[target]))
                shown = [f"{len(flying[target])} to {self._name(target)} in {_from_to([missile.impact_in or 0.0 for missile in flying[target]])}" for target in most[:SHOWN_HITS]]
                rest = sum(len(flying[target]) for target in most[SHOWN_HITS:])
                shown += [f"{rest} to {len(most) - SHOWN_HITS} other places"] if rest else []
                section.add(f"{section.title}:t{team.id} missiles", f"  t{team.id} missiles in the air, {sum(map(len, flying.values()))}: {', '.join(shown)}",
                            " ".join(f"{target}:{len(flying[target])}" for target in sorted(flying)))
        return section

    def _enemies(self) -> Section:
        board = self.board
        section = Section("ENEMIES YOU KNOW OF" if board.me >= 0 else "UNITS OF ALL TEAMS")
        self._tell_units(section, board.state.enemies, board.our_hits(), [team.id for team in board.enemies()] if board.state.defcon < 4 else [])
        return section

    def _tell_units(self, section: Section, units: Iterable[Enemy], coming: Counter[int], silos_of: Iterable[int] = ()) -> None:
        """Buildings with what of ours is on the way to them, silos that launch first. Ships that sail together in one entry. Of aircraft those that are nearest to us.
        `silos_of`: teams of which we have to know that we have not found any silo."""
        board = self.board
        groups: dict[tuple[int, str], list[Enemy]] = defaultdict(list)
        for unit in units:
            groups[unit.team, "ships" if unit.type in SHIPS else unit.type].append(unit)
        for id in silos_of:
            groups[id, "silo"] += []
        ours = [(city.lon, city.lat) for city in board.my_cities()] + [(fleet.lon, fleet.lat) for fleet in board.state.fleets]
        for (team_id, type), group in sorted(groups.items()):
            more = ""
            if type in BUILDINGS:
                group.sort(key=lambda enemy: enemy.state in (None, "defend"))
                entries = [f"{ref('e', enemy.id)} {describe(enemy.lon, enemy.lat, type)}" + (f" {enemy.state}" if type == "silo" and enemy.state else "")
                           + (f", {coming[enemy.id]} on the way" if coming[enemy.id] else "") for enemy in group]
                gist = ";".join(sorted(f"{enemy.id} {enemy.state if type == 'silo' else ''} {coming[enemy.id]}" for enemy in group))
            elif type == "ships":
                fleets = _fleets_among(group)
                entries = [_fleet_text(fleet) for fleet in fleets]
                gist = ";".join(sorted(f"{region_name(*geo.middle([(ship.lon, ship.lat) for ship in fleet]), 'fleet')} "
                                       + " ".join(sorted(f"{ship.id} {ship.visible} {_launches_now(ship)}" for ship in fleet)) for fleet in fleets))
            else:
                if type in AIRCRAFT and len(group) > SHOWN_PLANES:
                    more = f"{len(group)}, the nearest to you are "
                    group = sorted(group, key=lambda enemy: min((geo.distance(enemy.lon, enemy.lat, *place) for place in ours), default=0.0))[:SHOWN_PLANES]
                entries = [f"{ref('e', enemy.id)} {describe(enemy.lon, enemy.lat, type)}" + ("" if enemy.visible else f", seen {enemy.seen_ago:.0f} s ago") for enemy in group]
                gist = ";".join(sorted(f"{enemy.id} {region_name(enemy.lon, enemy.lat, type)} {enemy.visible}" for enemy in group))
            section.add(f"{section.title}:t{team_id} {type}", f"  t{team_id} {type}: {more}{'; '.join(entries) or 'none seen yet'}", gist or "none")

    def _name(self, target: int) -> str:
        """Short and full name of a target: "c31 Moscow" or "e210 silo"."""
        city = self.board.city(target)
        if city:
            return f"{city_ref(target)} {city.name}"
        enemy = self.board.enemy(target)
        return f"{ref('e', target)} {enemy.type}" if enemy else ref("e", target)

    def _targets(self) -> Section:
        """Where one more missile of ours does most. The game has a list of its own, but that puts radar stations before cities."""
        board = self.board
        section = Section("BEST TARGETS for missiles (people alive, flight time from your nearest shooter, yours on the way)", says_gone=False)
        if board.state.defcon > 2:
            return section
        shooters = [unit for unit in board.units("silo", "sub") if board.magazine(unit) != Magazine()]
        if not shooters:
            return section
        foes, coming, allied = {team.id for team in board.enemies()}, board.our_hits(), Counter({target: len(missiles) for target, missiles in board.allied_fire().items()})
        targets: list[City | Enemy] = [*board.enemy_cities(), *(enemy for enemy in board.state.enemies if enemy.type in WORTH and enemy.team in foes)]
        best = sorted(((_gain(target, coming[target.id] + allied[target.id]), target) for target in targets), key=lambda entry: -entry[0])
        for gain, target in best[:SHOWN_TARGETS]:
            if gain > NOBODY_LEFT / 2:
                nearest = min(geo.distance(shooter.lon, shooter.lat, target.lon, target.lat) for shooter in shooters)
                people = target.population if isinstance(target, City) else 0
                what = f"{target.name} {millions(people)}" if isinstance(target, City) else f"{target.type} at {region_name(target.lon, target.lat, target.type)}"
                section.add(f"{section.title}:{ref('e', target.id)}", f"  {ref('e', target.id)} {what} of t{target.team}, {geo.nuke_time(nearest):.0f} s"
                            + (f", {coming[target.id]} on the way" if coming[target.id] else "") + (f", {allied[target.id]} of your allies" if allied[target.id] else ""),
                            f"{round(people / 5e5)} {coming[target.id]} {allied[target.id]}")
        salvo = self._best_for_mirvs(coming) if board.stocks("sub").extra else []
        if salvo:
            section.add(f"{section.title}:MIRVs", f"  with one MIRV after the other, and all that their {WARHEADS} warheads kill: "
                        + ", ".join(f"{ref('c', city.id)} {city.name} of t{city.team} {millions(dead)}" for city, dead in salvo), " ".join(str(city.id) for city, _ in salvo))
        return section

    def _best_for_mirvs(self, coming: Counter[int]) -> list[tuple[City, float]]:
        """Where a few MIRVs kill most if one is fired after the other. Neighbours share their warheads, so the second best city is seldom next to the best one."""
        board, found = self.board, []
        plan = Plan([], [city for city in board.state.cities if city.team != board.me and not board.is_ally(city.team)], coming)
        aims = [(city, Aim(city.id, city.team, "city", city.lon, city.lat, city.name)) for city in board.enemy_cities()]
        for _ in range(SHOWN_MIRVS):
            dead, city, aim = max(((plan.kills(aim), city, aim) for city, aim in aims), key=lambda entry: entry[0], default=(0.0, None, None))
            if city is None or aim is None or dead < WORTH["airbase"]:
                break
            found.append((city, dead))
            plan.hits.update([city.id, *(other.id for other in plan.falls(aim))])
        return found

    def _sayings(self) -> list[tuple[str, str]]:
        """Who has said what to whom since the last report, with the pieces of a long text put together."""
        said: list[tuple[str, str]] = []
        last, piece = 0.0, ""
        for event in self.board.events:
            if event.seq <= max(self._last_seq, self.chat_read) or event.event != "chat":
                continue
            (who, to, text), name = read_chat(event), event.data.get("name")
            if who == self.board.me or who < 0 and not name:            # The game itself speaks, see `summarise_events`
                continue
            head = f"t{who} {quote(self.board.team_name(who))} to {to}" if who >= 0 else f"a spectator, {quote(str(name))}, to {to}"
            if said and said[-1][0] == head and event.time <= last + 2 and len(piece) >= PIECE[0] and len(said[-1][1]) < LONGEST_SAYING:
                said[-1] = head, said[-1][1] + ("" if len(piece) == PIECE[1] else " ") + text
            else:
                said.append((head, text))
            last, piece = event.time, text
        return said

    def _events(self) -> Section:
        section = Section("WHAT HAPPENED since the last report", volatile=True)
        lines = summarise_events([event for event in self.board.events if event.seq > self._last_seq and (event.event != "idle" or self._still_idle(event))], self.board)
        shown = lines if len(lines) <= SHOWN_EVENTS + 1 else [*lines[:SHOWN_EVENTS], f"... and {len(lines) - SHOWN_EVENTS} more"]
        for index, text in enumerate(shown):
            section.add(f"event{index}", "  " + text)
        return section

    def _still_idle(self, event: Event) -> bool:
        """Some have been lost since then, have orders again, or were set to something else by somebody who has thought of them."""
        unit = self.board.unit(_id_of(event.data.get("id")))
        return unit is not None and not unit.queue and unit.state == event.data.get("state", unit.state)

    def _chat(self) -> Section:
        """Words of other players, the latest of them. They are quoted, so that nobody can pass them off as part of the report."""
        section, said = Section("CHAT, said by other players", volatile=True), self._sayings()
        if len(said) > SHOWN_SAYINGS:
            section.add("chat before", f"  {plural(len(said) - SHOWN_SAYINGS, 'older message')} left out")
        for index, (head, text) in enumerate(said[-SHOWN_SAYINGS:]):
            section.add(f"chat{index}", f"  {head}: {quote(text, 2 * LONGEST_SAYING)}")
        for vote in self.board.state.votes:
            about = f"alliance {vote['alliance']}" if vote.get("alliance") is not None else f"t{vote.get('team')}"
            section.add(f"vote{vote.get('vote')}", f"  open vote {vote.get('vote')}: t{vote.get('by')} proposes to {vote.get('what')} {about}")
        return section


def _from_to(times: Sequence[float]) -> str:
    first, last = round(min(times)), round(max(times))
    return f"{first} s" if first == last else f"{first} to {last} s"


def _verdict(winner: Any, board: Board) -> str:
    """How a match has ended. `winner`: the number of a team."""
    return "the match is over, " + (("you win" if winner == board.me else f"t{winner} {quote(board.team_name(winner))} wins") if isinstance(winner, int) else "nobody wins")


def _gain(target: City | Enemy, coming: int) -> float:
    """How many people one more missile kills after those that are coming down there already: half of those who are left then. Buildings count as if they were
    small cities, until as many hits are on the way as they stand."""
    if isinstance(target, City):
        return target.population * 0.5 ** (coming + 1)
    return WORTH[target.type] * 0.5 ** (coming + 1) if coming < HITS_NEEDED[target.type] else 0.0


def _some(names: Iterable[str], most: int, what: str) -> str:
    """Names, those that come up most often first: "c39 London (2), c46 Lyon and 3 more of your cities"."""
    count = Counter(names)
    shown = [f"{name} ({number})" if number > 1 else name for name, number in count.most_common(most)]
    return ", ".join(shown) + (f" and {len(count) - most} more {what}" if len(count) > most else "")


def _fleets_among(ships: Sequence[Enemy]) -> list[list[Enemy]]:
    """Ships that are no farther from each other than those of a fleet, from ship to ship."""
    found: list[list[Enemy]] = []
    for ship in ships:
        near = [fleet for fleet in found if any(geo.distance(ship.lon, ship.lat, other.lon, other.lat) < FLEET_GAP for other in fleet)]
        found = [fleet for fleet in found if fleet not in near] + [[*(other for fleet in near for other in fleet), ship]]
    return sorted(found, key=lambda fleet: min(ship.id for ship in fleet))


def _launches_now(ship: Enemy) -> bool:
    return ship.type == "sub" and ship.state in ("launch", "mirv")


def _fleet_text(fleet: Sequence[Enemy]) -> str:
    """"round Norwegian Sea 63N 15W, sailing north-east: launching sub e108, battleships e100 e101, carrier e103 seen 40 s ago"."""
    lon, lat = geo.middle([(ship.lon, ship.lat) for ship in fleet])
    moving = [math.radians(ship.heading) for ship in fleet if ship.heading is not None and ship.speed]
    north, east = sum(map(math.cos, moving)), sum(map(math.sin, moving))
    course = f", sailing {COMPASS[round(math.degrees(math.atan2(east, north)) / 45) % 8]}" if moving and math.hypot(north, east) > 0.8 * len(fleet) else ""
    kinds = []
    for launching, kind in ((True, "sub"), *((False, kind) for kind in SHIPS)):
        ids = [ref("e", ship.id) + ("" if ship.visible else f" seen {ship.seen_ago:.0f} s ago") for ship in fleet if ship.type == kind and _launches_now(ship) == launching]
        kinds += [f"{'launching ' if launching else ''}{kind}{'s' if len(ids) > 1 else ''} {(', ' if any(' ' in id for id in ids) else ' ').join(ids)}"] if ids else []
    return f"{'round ' if len(fleet) > 1 else ''}{describe(lon, lat, 'fleet')}{course}: {', '.join(kinds)}"


def _stock_text(type: str, free: Magazine, waiting: Magazine = Magazine()) -> str:
    """Both magazines of silos or submarines: "120 missiles (82 with orders) and 58 doomsday missiles"."""
    kinds = ((free.launch, waiting.launch, "missile"), (free.extra, waiting.extra, "doomsday missile" if type == "silo" else "MIRV"))
    return listing([plural(left + ordered, kind) + _with_orders(left, ordered) for left, ordered, kind in kinds if left + ordered]) or "no missiles"


def _with_orders(free: int, ordered: int) -> str:
    return "" if not ordered else f" ({ordered} with orders)" if free else " (all with orders)"


def quote(text: str, limit: int = 300) -> str:
    """A foreign text on one line, in quotes."""
    text = one_line(text)
    return f'"{text[:limit]}{"..." if len(text) > limit else ""}"'


def read_chat(event: Event) -> tuple[int, str, str]:
    """Sender, channel and text."""
    data = event.data
    who = data.get("from", data.get("team", -1))
    to = data.get("to", data.get("channel", "all"))
    return (who if isinstance(who, int) else -1), {"public": "all", "alliance": "the alliance", "private": "you alone"}.get(str(to), str(to)), \
        str(data.get("text") or data.get("message") or "")


def summarise_events(events: Sequence[Event], board: Board) -> list[str]:
    """Events as short lines, those of the same kind together, and what matters most first: whoever has no room for all of them leaves out the last ones."""
    news: dict[str, str] = {}                       # What changed more than once is told as it is now
    hits: dict[int, list[Event]] = defaultdict(list)
    blasts: dict[int, list[Event]] = defaultdict(list)          # Not by nuclear weapons
    doubtful: Counter[int] = Counter()              # Hits of which nobody can tell
    lost: list[Event] = []
    destroyed: dict[str, list[Event]] = defaultdict(list)       # By whom
    idle: dict[int, bool] = {}
    arrived, sighted, shot_down = [], Counter[str](), 0
    vanished = Counter(_vanished(event) for event in events)
    dissolved = {key: number for key, number in vanished.items() if key and number >= DISSOLVED}
    gone: Counter[int | None] = Counter()           # None: ours
    for (kind, team, _), number in dissolved.items():
        gone[team if kind == "destroyed" else None] += number
    for team, number in gone.items():
        news[f"dissolved {team}"] = f"{number} missiles of {'yours' if team is None else f't{team}'} dissolved in the air all at once: a ceasefire does that to those that fly to the other side"
    for event in events:
        if _vanished(event) in dissolved:
            continue
        data = event.data
        if event.event == "city_hit":
            nuclear = board.nuclear(event)
            (blasts if nuclear is False else hits)[_id_of(data.get("id"))].append(event)
            doubtful[_id_of(data.get("id"))] += nuclear is None
        elif event.event == "lost":
            if data.get("type") == "nuke":
                shot_down += 1
            else:
                lost.append(event)
        elif event.event == "destroyed":
            by, team = data.get("by"), data.get("team")
            who = "somebody" if by is None else "you" if by == board.me else f"explosions of what {f't{team}'} shot down itself" if by == team else f"t{by}"
            destroyed[who].append(event)
        elif event.event == "sighted":
            if data.get("type") != "nuke":          # They are among the incoming missiles
                sighted[f"{data.get('type', 'unit')} of t{data.get('team', '?')}"] += 1
        elif event.event == "arrived":
            if data.get("fleet") is not None:       # Missiles that hit and aircraft that land also arrive, but that shows elsewhere
                arrived.append(ref("f", _id_of(data["fleet"])))
        elif event.event == "idle":
            idle[_id_of(data.get("id"))] = data.get("left") != 0 and data.get("state") in ON_ORDER
        elif event.event == "defcon":
            news["defcon"] = f"DEFCON {data.get('level')} since {clock(event.time)}"
        elif event.event == "victory_timer":
            news["timer"] = f"few missiles are left in the world, the match ends in {seconds(data.get('seconds'))}"
        elif event.event == "finished":
            news["end"] = _verdict(data.get("winner"), board)
        elif event.event == "alliance":
            news[f"alliance of {data.get('team')}"] = _alliance_text(data, board)
        elif event.event == "vote":
            result = {"yes": "accepted", "no": "rejected"}.get(str(data.get("result")), "is open")
            about = f"alliance {data['alliance']}" if data.get("alliance") is not None else f"t{data.get('team')}"
            news[f"vote {data.get('vote')}"] = f"vote {data.get('vote')} (t{data.get('by')}: {data.get('what')} {about}) {result}"
        elif event.event == "chat":                 # What players say stands under CHAT. The game itself has neither a team nor a name
            if read_chat(event)[0] < 0 and not data.get("name") and not NO_NEWS.search(read_chat(event)[2]):
                news[f"notice {event.seq}"] = f"the game says {quote(read_chat(event)[2])}"
        elif event.event == "out_of_sync":
            news["sync"] = "the game is out of sync" + (", it repairs itself" if data.get("me") else f": teams {data.get('teams')}")

    def dead(ids: Iterable[int]) -> int:
        return sum(int(event.data.get("deaths") or 0) for id in ids for event in hits[id])

    lines = list(news.values())
    homes = {city.id for city in board.my_cities()}
    worst = sorted(hits, key=lambda id: -dead([id]))
    ours, others = [id for id in worst if id in homes], [id for id in worst if id not in homes]
    if len(ours) == 1:
        lines.append(f"YOUR CITY {_hit_text(ours[0], hits[ours[0]], board, doubtful[ours[0]])}")
    elif ours:
        cities = [_hit_text(id, hits[id], board, doubtful[id]) for id in ours[:SHOWN_HITS]] + _more_cities(ours[SHOWN_HITS:], dead)
        lines.append(f"YOUR DEAD {millions(dead(ours))}: {'; '.join(cities)}")
    lines += _blast_line("YOUR CITIES", {id: found for id, found in blasts.items() if id in homes}, board)
    if lost:
        lines.append("YOU LOST " + "; ".join(_loss_texts(lost, board.me)))
    if any(idle.values()):
        lines.append("nothing left to do for: " + names("u", (id for id, waits in idle.items() if waits)))
    lines += [_hit_text(id, hits[id], board, doubtful[id]) for id in others[:SHOWN_HITS]] + _more_cities(others[SHOWN_HITS:], dead)
    lines += _blast_line("other cities", {id: found for id, found in blasts.items() if id not in homes}, board)
    if shot_down:
        lines.append(f"{plural(shot_down, 'missile')} of yours shot down")
    if destroyed:
        order = sorted(destroyed, key=lambda who: (who != "you", who == "somebody", who))
        named = sum(event.data.get("type") in (*SHIPS, *BUILDINGS) for found in destroyed.values() for event in found) <= SHOWN_HITS
        lines.append("destroyed " + "; ".join(f"by {who}: {_things(destroyed[who], named)}" for who in order))
    if sighted:
        lines.append("new on radar: " + ", ".join(f"{number} {what}" for what, number in sighted.items()))
    if arrived:
        lines.append("arrived: " + " ".join(arrived))
    return lines


def _vanished(event: Event) -> tuple[str, int | None, float] | None:
    """A missile that was destroyed by nobody, by whose it was and when."""
    if event.event in ("destroyed", "lost") and event.data.get("type") == "nuke" and event.data.get("by") is None:
        return event.event, event.data.get("team"), event.time
    return None


def _alliance_text(data: dict[str, Any], board: Board) -> str:
    """Who is allied with whom now. The event does not only come when somebody joins, but also when an alliance ends or an ally begins to share his radar."""
    who = data.get("team")
    friends = ["you"] if data.get("ally") else []
    friends += [f"t{team.id}" for team in board.state.teams if team.id != who and team.alliance == data.get("alliance")]
    radar = " and shares its radar with you" if data.get("shares_radar") else ""
    return f"{'you are' if who == board.me else f't{who} is'} allied with {listing(friends) or 'nobody'} now{radar}"


def _hit_text(id: int, hits: Sequence[Event], board: Board, doubtful: int = 0) -> str:
    """What nuclear weapons did to one city: "c31 Moscow hit 2 times by t3: 23.7M dead, 7.9M left". `doubtful`: so many of the hits may have been something else."""
    doubt = f", {'' if doubtful == len(hits) else f'{doubtful} of them '}perhaps only by the explosion of something shot down" if doubtful else ""
    return f"{_city_name(id, hits, board)} hit{f' {len(hits)} times' if len(hits) > 1 else ''}{_by(hits, board.me)}{doubt}: {_toll(hits)}"


def _city_name(id: int, hits: Sequence[Event], board: Board) -> str:
    city = board.city(id)
    return f"{city_ref(id)} {city.name}" if city else str(hits[0].data.get("city", id))


def _toll(hits: Sequence[Event]) -> str:
    return f"{millions(sum(int(event.data.get('deaths') or 0) for event in hits))} dead, {millions(float(hits[-1].data.get('left') or 0))} left"


def _blast_line(whose: str, blasts: dict[int, list[Event]], board: Board) -> list[str]:
    """What aircraft, ships and missiles did to cities when they were shot down there. It looks like a nuclear hit to whoever reads only the numbers."""
    texts = []
    for id, hits in blasts.items():
        kills = Counter(str(kill.data.get("type")) if kill else "something" for kill in map(board.blast, hits))
        what = listing([f"{number} {kind}s" if number > 1 else kind if kind == "something" else f"a {kind}" for kind, number in kills.items()]).replace("nuke", "missile")
        texts.append(f"{_city_name(id, hits, board)} {_toll(hits)}, by the explosion of {what} shot down there")
    return [f"{whose}, no nuclear weapons: {'; '.join(texts)}"] if texts else []


def _things(events: Sequence[Event], named: bool) -> str:
    """What was destroyed: "carrier e97 of t1, 3 fighter of t1", or only the numbers."""
    texts, rest = [], Counter[str]()
    for event in events:
        kind, team = "missile" if event.data.get("type") == "nuke" else event.data.get("type", "unit"), event.data.get("team", "?")
        if named and kind in (*SHIPS, *BUILDINGS):
            texts.append(f"{kind} {ref('e', _id_of(event.data.get('id')))} of t{team}")
        else:
            rest[f"{kind} of t{team}"] += 1
    return ", ".join([*texts, *(f"{number} {what}" for what, number in rest.items())])


def _more_cities(ids: Sequence[int], dead: Callable[[Iterable[int]], int]) -> list[str]:
    return [f"and {len(ids)} more {'city' if len(ids) == 1 else 'cities'}, {millions(dead(ids))} dead"] if ids else []


def _loss_texts(events: Sequence[Event], me: int) -> list[str]:
    """Our units that are gone, where and by whom. Every building and every submarine has its name, but where many are gone at once, their places would take too
    much room. Ships that went down close together are told together, one missile can sink several fleets. Of aircraft only the number counts."""
    buildings: list[Event] = []
    battles: list[list[Event]] = []
    planes: dict[str, list[Event]] = defaultdict(list)
    for event in events:
        data, kind = event.data, str(event.data.get("type", "unit"))
        if kind in AIRCRAFT:
            planes[kind + (" out of fuel" if data.get("reason") == "fuel" else "")].append(event)
        elif kind in SHIPS:
            near = next((battle for battle in battles if battle[0].data.get("by") == data.get("by") and (battle[0].data.get("type") == "sub") == (kind == "sub")
                         and _apart(battle[0].data, data) < BATTLE), None)
            if near:
                near.append(event)
            else:
                battles.append([event])
        else:
            buildings.append(event)

    battles.sort(key=lambda battle: battle[0].data.get("type") != "sub")        # With each of them go up to twenty nuclear weapons

    texts = []
    if len(buildings) <= SHOWN_HITS:
        texts += [f"{event.data.get('type', 'unit')} {ref('u', _id_of(event.data.get('id')))}{_at(event, 'at')}{_by([event], me, OWN_FIRE)}" for event in buildings]
    else:
        for kind in _kinds(buildings):
            group = [event for event in buildings if event.data.get("type", "unit") == kind]
            texts.append(f"{plural(len(group), kind) if len(group) > 1 else kind} {names('u', (_id_of(event.data.get('id')) for event in group))}{_by(group, me, OWN_FIRE)}")
    for battle in battles[:SHOWN_HITS]:
        kinds = _kinds(battle)
        what = f"{'subs' if len(battle) > 1 else 'sub'} {names('u', (_id_of(event.data.get('id')) for event in battle))}" if "sub" in kinds else \
            listing([plural(number, kind) for kind, number in kinds.items()]) if len(battle) > 1 else f"{next(iter(kinds))} {ref('u', _id_of(battle[0].data.get('id')))}"
        at_once = " at one blow" if len(battle) > 1 and battle[-1].time - battle[0].time < 1 else ""
        texts.append(f"{what}{_fleets(battle)}{at_once}{_at(battle[0], 'near' if len(battle) > 1 else 'at')}{_by(battle, me, OWN_FIRE) or UNSEEN}")
    rest = [event for battle in battles[SHOWN_HITS:] for event in battle]
    if rest:
        texts.append(f"and {listing([plural(number, kind) for kind, number in _kinds(rest).items()])} more{_fleets(rest)}")
    for what, group in planes.items():
        kind, _, fate = what.partition(" ")
        texts.append(plural(len(group), kind) + (f" {fate}" if fate else _by(group, me, OWN_FIRE)))
    return texts


def _fleets(events: Iterable[Event]) -> str:
    fleets = dict.fromkeys(ref("f", event.data["fleet"]) for event in events if event.data.get("fleet") is not None)
    return f" of {' '.join(fleets)}" if fleets else ""


def _kinds(events: Iterable[Event]) -> Counter[str]:
    return Counter(str(event.data.get("type", "unit")) for event in events)


def _by(events: Sequence[Event], me: int, we: str = "you") -> str:
    """Who did it, as far as the game says it: " by t1 and t2", or ", 39 of them by t1 and t2". It does not know whose missiles our radar has not seen, nor who
    sank ships with one. `we`: what to say of ourselves."""
    known = [by for event in events if isinstance(by := event.data.get("by"), int)]
    who = listing([we if team == me else f"t{team}" for team in sorted(set(known), key=lambda team: (team == me, team))])
    return f" by {who}" if known and len(known) == len(events) else f", {len(known)} of them by {who}" if known else ""


def _has_place(data: dict[str, Any]) -> bool:
    return data.get("lon") is not None and data.get("lat") is not None


def _at(event: Event, word: str) -> str:
    return f" {word} {describe(event.data['lon'], event.data['lat'], event.data.get('type'))}" if _has_place(event.data) else ""


def _apart(one: dict[str, Any], other: dict[str, Any]) -> float:
    """Degrees between two events. Those without a place belong together."""
    if _has_place(one) and _has_place(other):
        return geo.distance(one["lon"], one["lat"], other["lon"], other["lat"])
    return 0.0 if _has_place(one) == _has_place(other) else FAR_AWAY


def _id_of(value: object) -> int:
    """Events may name a thing by its id or as an object with an id."""
    if isinstance(value, dict):
        value = value.get("id")
    return value if isinstance(value, int) else -1


def reach_text(range: float | None) -> str:
    return "everywhere" if reaches(range, FAR_AWAY) or (range or 0) >= 179 else f"{range:g} degrees"


__all__ = ["CITY_IDS", "Reporter", "clock", "millions", "plural", "quote", "read_chat", "reach_text", "seconds", "summarise_events"]
