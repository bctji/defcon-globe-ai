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
from itertools import takewhile
from pathlib import Path
from typing import Any, Mapping, NamedTuple, Sequence

from . import cinema, geo, logbook
from .darkroom import Chronicle, Scene, around, from_afar, times
from .doctrine import Doctrine
from .errors import DefconError
from .report import clock, plural
from .storybook import Voice, listing, people

WHO = {"model": "the model", "person": "a person", "commander": "the commander", "dead hand": "the dead hand"}
ACTS = 4                                # Of what the rules did under an order, so much is told
IDLE = ("low on fuel", "attack order on", "attack orders on")               # Deeds of every minute, not worth a line in a book
PLACED = re.compile(r"\b(u\d+) [^\d,(]+ (\d+)([NS]) (\d+)([EW])")       # u6 Germany 48N 8E. A place without a unit is where something was wanted, or would have had room
TOGETHER = 5.0                          # Game seconds between an answer and the orders in it
OURS = 20.0                             # Degrees from one of our silos within which a hit is one on our land
WAITING = {2: "second", 4: "fourth"}    # Minutes of silence after the first hit on our land that get a picture
REPLY = 24.0                            # Game seconds after the dead hand strikes until the first missiles can be seen
GONE = 90.0                             # And until all of them are on their way


class Hit(NamedTuple):
    time: float
    city: str
    dead: float


def sentences(text: str) -> list[str]:
    """A text in its sentences. A full stop behind a short word with a capital letter ends none: it can be the one in St. Louis or in Washington, D.C. Two that stay together for it
    do no harm."""
    found: list[str] = []
    for piece in re.split(r"(?<=\.)\s+", text.strip()):
        word = re.split(r"\W", found[-1][:-1])[-1] if found else ""         # What stands before the full stop
        if word.isalpha() and word.istitle() and len(word) <= 3:
            found[-1] += f" {piece}"
        else:
            found.append(piece)
    return found


def told(text: str, longest: int = 200) -> str:
    """The first sentences of what the rules did."""
    if len(text) <= longest:
        return text
    said = ""
    for sentence in sentences(text):
        if len(said) + len(sentence) >= longest:
            break
        said = f"{said} {sentence}".strip()
    return said or f"{text[:longest].rsplit(' ', 1)[0]} ..."


def fires(text: str) -> bool:
    """Whether a line of the logbook tells that nuclear missiles were ordered."""
    return "ordered" in text and ("missile" in text or "MIRV" in text)


def telling(acts: Sequence[tuple[float, str]]) -> list[str]:
    """Those deeds that say most about an order: missiles before ships, and of the ships and buildings only the first."""
    def weight(text: str) -> int:
        return 3 if fires(text) else 2 if "missiles are coming in" in text else 0 if any(idle in text for idle in IDLE) else 1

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
            reason, say, note = (str((answer or {}).get(name) or "").strip() for name in ("why", "say", "note"))
            voice.text = reason or say or (told(whole, 300) if answer is None else "It says nothing.")      # Who is asked for a last word to the others has no reason to give
            voice.note, voice.answered, voice.seconds = note, when, round(float(line.get("t") or 0) - began, 1)
            order = next((other for other in given if other.kind == "order" and other.by == WHO["model"] and abs(other.time - when) < TOGETHER), None)
            if order:
                voice.orders, voice.acts = sentences(order.text), order.acts
        elif kind == "switch" and line.get("to") == "autopilot" and found and not found[-1].text:
            found[-1].text = "No answer. The model could not be reached, and the rules went on by themselves."
    for voice in found:
        voice.text = voice.text or "No answer."
        until = (voice.time if voice.answered is None else voice.answered) + TOGETHER
        last = max((other for other in given if other.kind in ("order", "strike") and other.time <= until), key=lambda other: other.time, default=None)
        voice.force = last.force if last else []        # Whoever gave it. A dead hand that has struck leaves none in force
    return found


def _object(text: str) -> dict[str, Any] | None:
    """The JSON object in an answer, if there is a whole one."""
    begin, end = text.find("{"), text.rfind("}")
    try:
        found = json.loads(text[begin:end + 1]) if 0 <= begin < end else None
    except ValueError:
        found = None
    return found if isinstance(found, dict) else None


def conversation(orders: Sequence[Voice], asked: Sequence[Voice]) -> list[Voice]:
    """Both in one line of time. An order that a consultation tells already is not told again."""
    answers = [voice.answered for voice in asked if voice.orders and voice.answered is not None]
    rest = [voice for voice in orders if voice.kind != "order" or voice.by != WHO["model"] or not any(abs(voice.time - when) < TOGETHER for when in answers)]
    return sorted([*rest, *asked], key=lambda voice: voice.time)


def buildings(lines: Sequence[Mapping[str, Any]], type: str = "silo") -> list[tuple[float, float]]:
    """Where our buildings of a type were placed, from what the rules said about it. That can be in several goes, and one line can tell of several types."""
    found: dict[str, tuple[float, float]] = {}
    for line in lines:
        if line.get("kind") in ("act", "hand"):
            for those in re.findall(rf"\bPlaced \d+ {type}: (.*?)(?= Placed \d|$)", str(line.get("text") or "")):
                found |= {unit: (float(east) * (1 if way == "E" else -1), float(north) * (1 if half == "N" else -1)) for unit, north, half, east, way in PLACED.findall(those)}
    return list(found.values())


def strike_of(lines: Sequence[Mapping[str, Any]], chronicle: Chronicle | None = None) -> float | None:
    """When the dead hand has struck. The logbook is written when all orders are out, which takes a while. Before that it says in the chat what it does, and the recording
    has that with its tick."""
    written = next((float(line.get("time") or 0) for line in lines if line.get("kind") == "dead_hand"), None)
    if written is None or chronicle is None:
        return written
    me = _me(lines)                                 # The others answer, and may have a dead hand of their own
    said = [chronicle.clock.time(word.tick) for word in chronicle.war.tape.chat if word.text.startswith("Dead hand") and me in (None, word.team)]
    return max((when for when in said if when <= written + 5), default=written)


def last_word(lines: Sequence[Mapping[str, Any]], struck: float) -> float:
    """When the commander was last heard before the dead hand struck: when he gave his last order or did something by hand. Of an answer that changed nothing there is no line, but the
    dead hand itself says for how many minutes it had heard nothing."""
    own = [float(line.get("time") or 0) for line in lines if line.get("kind") == "hand" or line.get("kind") == "order" and line.get("by") != "dead hand"]
    silent = next((re.search(r"nothing heard from the commander for (\d+) minutes", str(line.get("text"))) for line in lines if line.get("kind") == "dead_hand"), None)
    return max([0.0, *(when for when in own if when <= struck), *([struck - 60 * int(silent[1])] if silent else [])])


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
    found = found if struck is None else [*found[:1], *_dead_hand(chronicle, lines, lon, lat, struck)]
    return [scene for scene in found if scene.tick <= chronicle.last]           # The match may be over before all of it has come, and nobody has seen the rest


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
    before = takewhile(lambda line: line.get("kind") != "dead_hand", lines)             # What stands behind its line was ordered by the dead hand
    ours = next((float(line.get("time") or 0) for line in before if fires(str(line.get("text") or ""))), math.inf)
    if first < struck - 240 and first + 40 < ours:                                      # The film does not know whose they are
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
    heard = last_word(lines, struck)
    for minute, word in WAITING.items():                # The same view again and again: whoever leafs through the book waits with it
        when = max(hits[0].time, heard) + minute * 60 if hits else math.inf
        if when < struck - 30:
            found.append(scene("waiting", f"The {word} minute", f"{toll(when)} Nothing is heard from the commander.", when))
    quiet = [] if ours < math.inf else ["We have not fired a single nuclear missile."]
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
        words = f"{people(sum(hit.dead for hit in every))} of our people are dead. The camera has not moved."
        found.append(scene("place", "The same place at the end", words, chronicle.clock.time(chronicle.last)))
    return found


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
    heard = last_word(lines, struck)
    found: list[list[Any]] = [[0.0, "The order"], [max(heard + 1, 360.0), f"Silence: {plural(round((struck - heard) / 60), 'minute')} without a word"]]
    hits = wounds(chronicle, lines, struck)
    if hits:
        found.append([hits[0].time - 1, "Our land is hit"])
    lands = min((hit.time for hit in answers(chronicle, lines, struck)), default=struck + 600)
    return sorted([*found, [struck - 1, "The dead hand"], [lands - 1, "What it changed"]], key=lambda part: part[0])           # He may have been heard after the first hit


def load(path: str | Path) -> list[dict[str, Any]]:
    """The lines of the last match in a logbook."""
    return logbook.read(path, last_match=True)
