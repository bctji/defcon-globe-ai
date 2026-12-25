"""What was ordered, and what came of it: the logbook of a seat as part of an album.

A seat that is led by standing orders writes a logbook (logbook.py): every order with the time at which it was given, and what the rules did by themselves. Beside
the recording of the same match that is a story. `voices` turns the lines into words that stand between the pictures. `scenes` chooses what to photograph for them:
our own land when an order is given, and, if the dead hand strikes, the same view of it again and again, so that the pictures can be compared.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, NamedTuple, Sequence

from . import cinema, geo, logbook
from .darkroom import Chronicle, Scene, around, from_afar
from .doctrine import Doctrine
from .errors import DefconError
from .report import clock, plural
from .storybook import Voice, listing, people

WHO = {"model": "the model", "person": "a person", "commander": "the commander", "dead hand": "the dead hand"}
ACTS = 4                                # Of what the rules did under an order, so much is told
IDLE = ("low on fuel", "attack order on", "attack orders on")               # Deeds of every minute, not worth a line in a book
PLACE = re.compile(r"(\d+)([NS]) (\d+)([EW])")
TOGETHER = 5.0                          # Game seconds between an answer and the orders in it
OURS = 20.0                             # Degrees from one of our silos within which a hit is one on our land
WAITING = {2: "second", 4: "fourth"}    # Minutes after the first hit on our land that get a picture
REPLY = 24.0                            # Game seconds after the dead hand strikes until the first missiles can be seen
GONE = 90.0                             # And until all of them are on their way


class Hit(NamedTuple):
    time: float
    city: str
    dead: float


def told(text: str, longest: int = 200) -> str:
    """The first sentences of what the rules did."""
    if len(text) <= longest:
        return text
    end = text.rfind(". ", 0, longest)
    return text[:end + 1] if end > 0 else f"{text[:longest].rsplit(' ', 1)[0]} ..."


def telling(acts: Sequence[tuple[float, str]]) -> list[str]:
    """Those deeds that say most about an order: missiles before ships, and of the ships and buildings only the first."""
    def weight(text: str) -> int:
        return 3 if "missile" in text and "ordered" in text else 2 if "missiles are coming in" in text else 0 if any(idle in text for idle in IDLE) else 1

    chosen = [(when, text) for when, text in acts if weight(text) > 1][:ACTS]
    chosen += [(when, text) for when, text in acts if weight(text) == 1][:max(0, min(2, ACTS - len(chosen)))]
    return [f"{clock(when)} {told(text)}" for when, text in sorted(chosen)]


def voices(lines: Sequence[Mapping[str, Any]], struck: float | None = None) -> list[Voice]:
    """The orders of a logbook, each with what holds from then on and with the most telling deeds under it. The strike of the dead hand is a voice of its own. `struck`: when
    that was, if somebody knows it better than the logbook."""
    found: list[Voice] = []
    acts: list[list[tuple[float, str]]] = []
    for line in lines:
        kind, when = line.get("kind"), float(line.get("time") or 0)
        if kind == "order":
            names = {short: str(entry.get("name") or short) for short, entry in (line.get("places") or {}).items() if isinstance(entry, Mapping)}
            try:
                force = list(Doctrine.of(line.get("orders") or {}).sentences(lambda short, names=names: names.get(short, short)).values())      # type: ignore[misc]
            except DefconError:                     # Orders that this version does not know
                force = [str(words) for words in (line.get("words") or {}).values()]
            text = " ".join(str(words) for words in (line.get("words") or {}).values()) or "Everything as the rules think best."
            if line.get("by") != "dead hand":        # What the dead hand has changed says less than its own line
                found.append(Voice(when, text, WHO.get(str(line.get("by")), str(line.get("by") or "")), "order", f"Order {line.get('number') or len(found) + 1}", force))
                acts.append([])
        elif kind == "dead_hand":
            late = when if struck is None else struck
            found.append(Voice(late, str(line.get("text") or ""), "", "strike", "Nobody gave this order"))
            acts.append([])
        elif kind in ("act", "hand") and acts and line.get("text"):
            acts[-1].append((when, str(line["text"])))
    for voice, deeds in zip(found, acts):
        written = strike_of(lines) if voice.kind == "strike" else None              # What was written down with the strike was done with it
        voice.acts = telling([(voice.time if when == written else when, text) for when, text in deeds])
    return found


def consultations(lines: Sequence[Mapping[str, Any]], given: Sequence[Voice] = ()) -> list[Voice]:
    """Every time a model was asked, from the journal of `defcon-player`: what it was shown and why, what it answered, and what it ordered. `given`: the orders of the
    logbook, which say in full what has changed and what holds from then on. `picture` is the file as the journal names it."""
    found: list[Voice] = []
    name, began = "the model", 0.0
    for line in lines:
        kind, when = line.get("kind"), float(line.get("time") or 0)
        if kind == "start":
            name = str(line.get("name") or name)
        elif kind == "saw":
            why = re.search(r"WHY YOU ARE ASKED: (.+)", str(line.get("text") or ""))
            pictures = [str(entry.get("file") or "") for entry in line.get("pictures") or [] if isinstance(entry, Mapping)]
            found.append(Voice(when, "", name, "consult", f"Consultation {len(found) + 1}", picture=next(iter(pictures), ""), asked=why[1].strip() if why else ""))
            began = float(line.get("t") or 0)
        elif kind == "reply" and found and not found[-1].text:
            voice, whole = found[-1], str(line.get("text") or "").strip()
            answer = _object(whole)
            voice.text = str(answer.get("why") or "").strip() or told(whole, 300)
            voice.note, voice.answered, voice.seconds = str(answer.get("note") or "").strip(), when, round(float(line.get("t") or 0) - began, 1)
            order = next((other for other in given if other.kind == "order" and other.by == WHO["model"] and abs(other.time - when) < TOGETHER), None)
            if order:
                voice.orders, voice.acts = [words.strip() for words in re.findall(r"[^.]+\.", order.text)], order.acts
        elif kind == "switch" and line.get("to") == "autopilot" and found and not found[-1].text:
            found[-1].text = "No answer. The model could not be reached, and the rules went on by themselves."
    for voice in found:
        voice.text = voice.text or "No answer."
        until = (voice.time if voice.answered is None else voice.answered) + TOGETHER
        last = max((other for other in given if other.kind in ("order", "strike") and other.time <= until), key=lambda other: other.time, default=None)
        voice.force = last.force if last else []        # Whoever gave it. A dead hand that has struck leaves none in force
    return found


def _object(text: str) -> dict[str, Any]:
    """The JSON object in an answer, or an empty one."""
    begin, end = text.find("{"), text.rfind("}")
    try:
        found = json.loads(text[begin:end + 1]) if 0 <= begin < end else {}
    except ValueError:
        found = {}
    return found if isinstance(found, dict) else {}


def conversation(orders: Sequence[Voice], asked: Sequence[Voice]) -> list[Voice]:
    """Both in one line of time. An order that a consultation tells already is not told again."""
    answers = [voice.answered for voice in asked if voice.orders and voice.answered is not None]
    rest = [voice for voice in orders if voice.kind != "order" or voice.by != WHO["model"] or not any(abs(voice.time - when) < TOGETHER for when in answers)]
    return sorted([*rest, *asked], key=lambda voice: voice.time)


def buildings(lines: Sequence[Mapping[str, Any]], type: str = "silo") -> list[tuple[float, float]]:
    """Where our buildings of a type were placed, from what the rules said about it."""
    for line in lines:
        text = str(line.get("text") or "")
        if line.get("kind") in ("act", "hand") and re.match(rf"Placed \d+ {type}", text):
            return [(float(east) * (1 if way == "E" else -1), float(north) * (1 if half == "N" else -1)) for north, half, east, way in PLACE.findall(text.split(". Still")[0])]
    return []


def strike_of(lines: Sequence[Mapping[str, Any]], chronicle: Chronicle | None = None) -> float | None:
    """When the dead hand has struck. The logbook is written when all orders are out, which takes a while. Before that it says in the chat what it does, and the recording
    has that with its tick."""
    written = next((float(line.get("time") or 0) for line in lines if line.get("kind") == "dead_hand"), None)
    if written is None or chronicle is None:
        return written
    said = [chronicle.clock.time(word.tick) for word in chronicle.war.tape.chat if word.text.startswith("Dead hand")]
    return max((when for when in said if when <= written + 5), default=written)


def _me(lines: Sequence[Mapping[str, Any]]) -> int | None:
    seat = next((str(line.get("me") or "") for line in lines if line.get("kind") == "match"), "")
    return int(seat[1:]) if re.fullmatch(r"t\d+", seat) else None


def wounds(chronicle: Chronicle, lines: Sequence[Mapping[str, Any]], until: float = math.inf) -> list[Hit]:
    """The hits on our cities up to a moment. The diary of whoever has watched the match knows whose a city is. Without it the game's maps of the territories do, and if
    those are missing, what comes down near our silos counts."""
    me = _me(lines)
    known = [event for event in chronicle.diary if event.event == "city_hit" and event.data.get("team") is not None]
    if known and me is not None:
        return [Hit(event.time, str(event.data.get("city")), float(event.data.get("deaths") or 0)) for event in known if event.data.get("team") == me and event.time <= until]
    silos = buildings(lines)
    ours = Counter(filter(None, (chronicle.land(*silo) for silo in silos))).most_common(1)

    def is_ours(deed: cinema.Deed) -> bool:
        if ours:
            return chronicle.land(deed.lon, deed.lat) == ours[0][0]
        return any(geo.distance(deed.lon, deed.lat, *silo) < OURS for silo in silos)

    hits = [deed for deed in chronicle.war.of("hit") if deed.value and is_ours(deed) and chronicle.time(deed) <= until]
    return [Hit(chronicle.time(deed), chronicle.cities[deed], deed.value) for deed in hits]


def answers(chronicle: Chronicle, lines: Sequence[Mapping[str, Any]], struck: float) -> list[Hit]:
    """The hits on cities that are not ours, from the strike of the dead hand on."""
    me, ours = _me(lines), {(hit.time, hit.city) for hit in wounds(chronicle, lines)}
    known = [event for event in chronicle.diary if event.event == "city_hit" and event.time > struck and "film" not in event.data]    # The film does not know whose it was
    if known and me is not None:
        return [Hit(event.time, str(event.data.get("city")), float(event.data.get("deaths") or 0)) for event in known if event.data.get("by") == me]
    hits = [Hit(chronicle.time(deed), chronicle.cities[deed], deed.value) for deed in chronicle.war.of("hit") if deed.value]
    return [hit for hit in hits if hit.time > struck + 60 and (hit.time, hit.city) not in ours]


def scenes(chronicle: Chronicle, lines: Sequence[Mapping[str, Any]]) -> list[Scene]:
    """Pictures for the orders of a match, best before all others: our land when they were given, and what the dead hand did."""
    land = buildings(lines)
    if not land:
        return []
    lon, lat = geo.middle(land)
    struck = strike_of(lines, chronicle)
    found: list[Scene] = []
    for voice in voices(lines):
        if voice.kind == "order":
            when = max(voice.time, 120.0)               # Before that nothing is placed
            tick = chronicle.clock.tick(when)
            title = f"Our land under {voice.title[0].lower()}{voice.title[1:]}"
            found.append(Scene("order", title, ' '.join(voice.force), tick, _view(tick, lon, lat), lon, lat, when, voice.title, same="home"))
    return found if struck is None else [*found[:1], *_dead_hand(chronicle, lines, lon, lat, struck)]


def _view(tick: int, lon: float, lat: float) -> list[cinema.Take]:
    """All of our land with the sky over it, from every side."""
    return around("horizon", f"tick {tick}", lon, lat, 0.62, 20)


def _dead_hand(chronicle: Chronicle, lines: Sequence[Mapping[str, Any]], lon: float, lat: float, struck: float) -> list[Scene]:
    """The silence, the hits on our land, the strike, and what it looks like from space. The camera stands where the strike looks best, and does not move."""
    def scene(kind: str, title: str, text: str, when: float) -> Scene:
        tick = chronicle.clock.tick(when)
        return Scene(kind, title, text, tick, _view(tick, lon, lat), lon, lat, when, title, same="home")

    found = []
    first = next((chronicle.clock.time(deed.tick) for deed in chronicle.war.of("launch")), math.inf)
    if first < struck - 240:
        found.append(scene("silence", "Others fire", "The first missiles of the war are in the air. Our silos stay closed.", first + 40))
    every = wounds(chronicle, lines)
    hits = [hit for hit in every if hit.time <= struck]

    def toll(until: float) -> str:
        """Which of our cities are hit by then, and how many people are dead."""
        now = [hit for hit in hits if hit.time <= until]
        cities = list(dict.fromkeys(hit.city for hit in now))
        names = f"{listing(cities[:6])}{' and others' if len(cities) > 6 else ''} {'is' if len(cities) == 1 else 'are'}"
        return f"{names} hit, and {people(sum(hit.dead for hit in now))} people are dead." if now else ""

    if hits:
        found.append(scene("wound", "The first hit on our land", f"{toll(hits[0].time + 16)} The clock of the dead hand begins to run.", hits[0].time + 16))
    for minute, word in WAITING.items():                # The same view again and again: whoever leafs through the book waits with it
        when = hits[0].time + minute * 60 if hits else math.inf
        if when < struck - 30:
            found.append(scene("waiting", f"The {word} minute", f"{toll(when)} Nothing is heard from the commander.", when))
    fired = any("missile" in str(line.get("text")) and "ordered" in str(line.get("text")) for line in lines if float(line.get("time") or 0) < struck)
    quiet = [] if fired else ["We have not fired a single nuclear missile."]
    found.append(scene("before", "The last moment before", " ".join(filter(None, [toll(struck), *quiet])) or "Nothing has happened yet.", struck - 4))
    leader = scene("strike", "Dead hand", "Everything that is left goes at once.", struck + REPLY)
    leader.leads = True
    found += [leader, scene("gone", "A minute later", "The silos fire until they are empty.", struck + GONE)]
    later = struck + GONE + 60
    tick = chronicle.clock.tick(later)
    found.append(Scene("space", "The answer, seen from space", "This has risen within two and a half minutes.", tick,
                       from_afar(f"tick {tick}", lon, lat - 15, (-50, -25, 0, 25, 50)), lon, lat, later))
    after = [hit for hit in every if hit.time > later]
    if after:                                           # It saves nobody. The camera still stands where it stood
        minutes = [[hit for hit in after if first.time <= hit.time < first.time + 60] for first in after]
        worst = max(minutes, key=lambda minute: sum(hit.dead for hit in minute))
        words = f"Our land is hit {times(len(worst))} within one minute, and {people(sum(hit.dead for hit in worst))} people die."
        found.append(scene("paid", "What it did not prevent", words, worst[-1].time + 10))
    if every and chronicle.war.recording.finished:
        end = min(chronicle.war.recording.game_time, chronicle.clock.time(chronicle.war.recording.ticks)) - 2
        found.append(scene("place", "The same place at the end", f"{people(sum(hit.dead for hit in every))} of our people are dead. The camera has not moved.", end))
    return found


def times(number: int) -> str:
    return {1: "once", 2: "twice"}.get(number, f"{number} times")


def named(text: str, lines: Sequence[Mapping[str, Any]], titles: Mapping[int, str]) -> str:
    """A text of the logbook with the sides called as the album calls them: "Africa (t1)" and not "t1 Player 1"."""
    seats = next((line.get("teams") for line in lines if line.get("kind") == "match"), None)
    for seat, name in (seats if isinstance(seats, Mapping) else {}).items():
        title = titles.get(int(seat[1:])) if re.fullmatch(r"t\d+", str(seat)) else None
        if title and title != name:
            text = text.replace(f"{seat} {name}", f"{title} ({seat})")
    return text


def parts(chronicle: Chronicle, lines: Sequence[Mapping[str, Any]]) -> list[list[Any]]:
    """Chapters for a match that the dead hand has decided. None for others: their chapters are the DEFCON levels."""
    struck = strike_of(lines, chronicle)
    if struck is None:
        return []
    armed = next((voice.time for voice in voices(lines) if any(words.startswith("Dead hand") for words in voice.force)), 0.0)
    found: list[list[Any]] = [[0.0, "The order"], [max(armed + 1, 360.0), f"Silence: {plural(round((struck - armed) / 60), 'minute')} without a word"]]
    hits = wounds(chronicle, lines, struck)
    if hits:
        found.append([hits[0].time - 1, "Our land is hit"])
    lands = min((hit.time for hit in answers(chronicle, lines, struck)), default=struck + 600)
    return [*found, [struck - 1, "The dead hand"], [lands - 1, "What it changed"]]


def load(path: str | Path) -> list[dict[str, Any]]:
    """The lines of the last match in a logbook."""
    return logbook.read(path, last_match=True)
