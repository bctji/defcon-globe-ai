"""The logbook of a seat as part of an album: what was ordered, what the rules made of it, and what the dead hand did."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from defcon_testkit.album_stage import HITS, PLACES, SIDES, png, war

from defcon_ai import cinema, darkroom, dispatches
from defcon_ai.cinema import Deed, Take
from defcon_ai.darkroom import Chronicle, plan
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import Event
from defcon_ai.storybook import Voice
from defcon_ai.tape import Said, Tape

PLACED = "Placed 6 silo: u6 Germany 48N 8E, u7 Italy 46N 15E, u8 France 44N 1E, u9 Poland 50N 21E, u10 Balkans 42N 23E, u11 Azores 38N 28W. Still to place: 7 radar at 10N 20E."
STRIKE = "DEAD HAND: nothing heard from the commander for 30 minutes, and 2 of our cities are hit. Everything goes at t1 Player 1."


class Maps:
    """The game's maps of the territories, as far as this war needs them."""

    def of(self, lon: float, lat: float) -> str:
        return "russia" if lon > 30 and lat > 50 else "europe" if -30 < lon < 30 and lat > 36 else "north_america" if lon < -30 else "africa"


def order(time: float, number: int, by: str = "commander", places: dict[str, Any] | None = None, **changed: Any) -> dict[str, Any]:
    orders = Doctrine().changed(changed)
    return {"kind": "order", "time": time, "number": number, "by": by, "changed": changed, "words": orders.sentences(), "orders": orders.to_dict(), "places": places or {}}


def act(time: float, text: str, kind: str = "act") -> dict[str, Any]:
    return {"kind": kind, "time": time, "text": text}


LOG = [{"kind": "match", "time": 9.0, "me": "t0", "teams": {"t0": "Europe", "t1": "Player 1"}, "orders": {}},
       order(9.0, 1, release="hold", dead_hand="armed"), act(15.0, PLACED), act(311.0, "f0 sails to Caribbean Sea 18N 75W, 1849 s."), act(343.0, "f1 sails to Sargasso Sea 30N 62W, 1393 s."),
       act(963.0, "low on fuel: u177 sent home"), {**order(2090.0, 2, "dead hand", release="at_once"), "words": {}}, act(2090.0, STRIKE, "dead_hand"),
       act(2090.0, "80 missiles (mirv) ordered from 8 subs at 19 targets, 0 left. 60 missiles (doomsday) ordered from 6 silos at 11 targets, 0 left. 4 missiles ordered from u29, u30, u32: "
                   "c61 Cape Town 1 (first in 1304 s), c57 Antananarivo 1 (first in 1371 s), c72 Durban 1 (first in 1369 s).")]


def test_orders_become_voices() -> None:
    given, struck = dispatches.voices(LOG)
    assert (given.kind, given.title, given.by, given.time) == ("order", "Order 1", "the commander", 9.0)
    assert given.text.startswith("Nuclear weapons: not until this order is changed. Dead hand: armed.") and len(given.force) == 2
    assert given.acts == ["00:00:15 " + PLACED, "00:05:11 f0 sails to Caribbean Sea 18N 75W, 1849 s."], "two deeds are enough where no missile was fired, and fuel is no news"
    assert (struck.kind, struck.text, struck.time) == ("strike", STRIKE, 2090.0), "the line of the dead hand says more than the orders that it gave itself"
    assert struck.acts == ["00:34:50 80 missiles (mirv) ordered from 8 subs at 19 targets, 0 left. 60 missiles (doomsday) ordered from 6 silos at 11 targets, 0 left."]


def test_the_time_of_the_strike_counts_for_what_was_done_with_it() -> None:
    struck = dispatches.voices(LOG, 2038.0)[1]
    assert struck.time == 2038.0 and struck.acts[0].startswith("00:33:58 80 missiles")


def test_names_in_orders() -> None:
    line = order(1712.0, 3, "model", {"c31": {"name": "c31 Moscow", "lon": 37.6, "lat": 55.8}}, first=["c31", "t2"])
    line["words"] = {"first": "First: c31 Moscow, then t2."}
    voice = dispatches.voices([line])[0]
    assert voice.force == ["First: c31 Moscow, then t2."] and voice.by == "the model" and voice.title == "Order 3"


def test_orders_that_this_version_does_not_know() -> None:
    line = {"kind": "order", "time": 5, "orders": {"surrender": "never"}, "words": {"surrender": "Surrender: never."}}
    assert dispatches.voices([line, {"kind": "order"}])[0].force == ["Surrender: never."]


def test_where_our_land_is() -> None:
    assert dispatches.buildings(LOG) == [(8.0, 48.0), (15.0, 46.0), (1.0, 44.0), (21.0, 50.0), (23.0, 42.0), (-28.0, 38.0)]
    assert dispatches.buildings(LOG, "radar") == [] and dispatches.buildings([]) == []


@pytest.mark.parametrize("diary", [False, True])
def test_the_album_of_the_dead_hand(diary: bool) -> None:
    """Paris and London are ours. Moscow, New York and the others are not."""
    events = [Event("city_hit", n, 2.0 * (tick - 16), {"city": city, "team": 0 if city in ("Paris", "London", "Madrid") else 1, "deaths": dead, "by": 1 if city in ("Paris", "London", "Madrid") else 0})
              for n, (tick, city, dead) in enumerate(HITS)] if diary else []
    chronicle = Chronicle(war(HITS), PLACES, SIDES, events, None if diary else Maps())          # type: ignore[arg-type]
    hits = dispatches.wounds(chronicle, LOG, 2090.0)
    assert [hit.city for hit in hits] == ["Paris", "London"] and hits[0].dead == 5.5e6
    scenes = dispatches.scenes(chronicle, LOG)
    assert [scene.kind for scene in scenes] == ["order", "silence", "wound", "before", "strike", "gone", "space", "paid", "place"] and [scene.tick for scene in scenes] == sorted(scene.tick for scene in scenes)
    assert scenes[2].caption == "Paris and London are hit, and 10.3 million people are dead. The clock of the dead hand begins to run.", "the picture shows both"
    assert "Paris and London are hit, and 10.3 million people are dead. We have not fired a single nuclear missile." in scenes[3].caption
    assert scenes[7].caption == "Our land is hit once within one minute, and 3.0 million people die.", "it had fired everything, and it saved nobody"
    assert scenes[8].caption == "13.3 million of our people are dead. The camera has not moved."
    assert [scene.kind for scene in scenes if scene.same != "home"] == ["space"] and [scene.kind for scene in scenes if scene.leads] == ["strike"]
    parts = dispatches.parts(chronicle, LOG)
    assert [title for _, title in parts] == ["The order", "Silence: 30 minutes without a word", "Our land is hit", "The dead hand", "What it changed"], "as the dead hand says"
    assert [when for when, _ in parts] == sorted(when for when, _ in parts) and parts[3][0] == 2089.0 and parts[4][0] == 2167.0
    assert set(map(id, scenes)) <= set(map(id, plan(chronicle, 5, scenes))), "the scenes of the orders come before all others"


def test_sides_are_called_by_their_land() -> None:
    """The logbook says "t1 Player 1", and the captions say "Africa". The number stays: it stands in the pictures as well."""
    said = "Everything goes at t1 Player 1, then t10 Player 10. c57 Tokyo waits."
    assert dispatches.named(said, LOG, {0: "Europe", 1: "Africa"}) == "Everything goes at Africa (t1), then t10 Player 10. c57 Tokyo waits."
    assert dispatches.named(said, LOG, {}) == said and dispatches.named(said, [], {1: "Africa"}) == said
    assert dispatches.named(said, LOG, {1: "Player 1"}) == said, "a side whose land nobody knows keeps its name"


def test_whoever_leafs_through_the_book_waits_with_the_commander() -> None:
    """Five minutes between the first hit on our land and the strike, from the same place."""
    hits = [(1000, "Paris", 5.5e6), (1070, "London", 4.8e6), (1300, "Moscow", 1.5e7)]
    lines = [{**line, "time": 2280.0} if line["time"] == 2090.0 else line for line in LOG]
    scenes = [scene for scene in dispatches.scenes(Chronicle(war(hits), PLACES, SIDES, lands=Maps()), lines) if scene.same == "home"]          # type: ignore[arg-type]
    assert [(scene.title, scene.time) for scene in scenes[2:6]] == [
        ("The first hit on our land", 1984.0), ("The second minute", 2088.0), ("The fourth minute", 2208.0), ("The last moment before", 2276.0)]
    assert scenes[3].caption == "Paris is hit, and 5.5 million people are dead. Nothing is heard from the commander."
    assert scenes[4].caption.startswith("Paris and London are hit, and 10.3 million people are dead.")


def test_a_match_without_a_dead_hand_keeps_its_chapters() -> None:
    lines = [line for line in LOG if line["kind"] != "dead_hand" and line.get("by") != "dead hand"]
    chronicle = Chronicle(war(HITS), PLACES)
    assert dispatches.parts(chronicle, lines) == []
    assert [(scene.kind, scene.title) for scene in dispatches.scenes(chronicle, lines)] == [("order", "Our land under order 1")]
    assert dispatches.scenes(chronicle, []) == []


def test_pictures_that_belong_together_are_taken_from_one_side(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Before and after can only be compared if the camera has not moved. Where it stands is decided by the picture that matters most."""
    asked: list[Take] = []

    def film(recording: Path, takes: list[Take], folder: Path, size: tuple[int, int], data: Path) -> list[Path]:
        folder.mkdir(parents=True, exist_ok=True)
        asked.extend(takes)
        files = []
        for number, take in enumerate(takes):
            files.append(folder / f"{number}.png")
            busy = take.camera["azimuth"] == (90 if take.at == "tick 20" else 180)
            files[-1].write_bytes(png(64, 36, lambda x, y, busy=busy: (255, 130, 20) if busy and (x // 4 + y // 4) % 3 == 0 else (0, 0, 60)))
        return files

    monkeypatch.setattr(cinema, "film", film)
    scenes = [darkroom.Scene(kind, kind, "", tick, [Take("horizon", f"tick {tick}", camera={"azimuth": float(side)}) for side in (0, 90, 180)], same=same, leads=kind == "strike")
              for kind, tick, same in (("before", 10, "home"), ("strike", 20, "home"), ("space", 30, ""), ("gone", 40, "home"))]
    chosen = darkroom.scout(tmp_path / "war.dcrec", scenes, tmp_path / "proofs", tmp_path)
    assert [(take.at, take.camera["azimuth"]) for take in chosen] == [("tick 10", 90.0), ("tick 20", 90.0), ("tick 30", 180.0), ("tick 40", 90.0)]
    assert {take.at for take in asked} == {"tick 20", "tick 30"}, "the others need no proofs"


def test_the_last_match_of_a_logbook(tmp_path: Path) -> None:
    file = tmp_path / "logbook.jsonl"
    file.write_text("\n".join(json.dumps(line) for line in [LOG[0], act(1, "an earlier match"), *LOG]) + "\nhalf a li", encoding="utf-8")
    assert dispatches.load(file) == LOG and dispatches.load(tmp_path / "none") == []


def test_long_deeds_are_cut_at_a_sentence() -> None:
    assert dispatches.told("One. Two is 2.5 long. " + "x" * 300) == "One. Two is 2.5 long." and dispatches.told("short") == "short"
    assert dispatches.told("word " * 100).endswith("word ...") and len(dispatches.told("word " * 100)) < 210


def test_whose_land_it_was() -> None:
    """Moscow is eleven degrees from a silo in Poland, and not ours for that. Only without the maps of the game nearness has to do."""
    deeds = war([(1000, "Moscow", 1.5e7), (1010, "Paris", 5e6), (1020, "Tokyo", 5e6)], [Deed(1015, "hit", 10.0, 50.0, 0.0)])
    assert [hit.city for hit in dispatches.wounds(Chronicle(deeds, PLACES, lands=Maps()), LOG)] == ["Paris"]            # type: ignore[arg-type]
    assert [hit.city for hit in dispatches.wounds(Chronicle(deeds, PLACES), LOG)] == ["Moscow", "Paris"]


def test_the_strike_was_before_the_logbook_says() -> None:
    """The line is written when some 280 orders are out. What the dead hand says in the chat is in the recording, with its tick."""
    deeds = war(HITS)
    chronicle = Chronicle(deeds, PLACES)
    assert dispatches.strike_of(LOG, chronicle) == dispatches.strike_of(LOG) == 2090.0
    deeds.tape = Tape([(16, 20.0)], [Said(400, 0, "Good morning."), Said(1035, 0, "Dead hand: our land was hit and nobody stopped the clock."), Said(1200, 1, "Dead hand? What dead hand?")])
    assert dispatches.strike_of(LOG, Chronicle(deeds, PLACES)) == 2 * (1035 - 16)


# ---------------------------------------------------------------------------------------------------------------------
# A model that commands


ANSWER = '{"why": "We must fire first.", "note": "Bombers on t1 first.", "say": "Go.", "release": "at_once", "dead_hand": "armed"}'
JOURNAL = [
    {"t": 0.0, "time": None, "kind": "start", "name": "Perimeter", "model": "local"},
    {"t": 1.3, "time": 0, "kind": "saw", "turn": 1, "text": "BRIEF at 00:00.\nWHY YOU ARE ASKED: The match begins.\nYOU hold Russia.", "pictures": [{"file": "/far/away/0001.png", "width": 1456}]},
    {"t": 308.9, "time": 0, "kind": "reply", "text": 'Let me see. {"why": "Nothing to do yet.", "note": "Wait."} That is all.'},
    {"t": 697.1, "time": 1684.2, "kind": "saw", "turn": 2, "text": "BRIEF\nWHY YOU ARE ASKED: Nuclear weapons are allowed in 116 s.", "pictures": []},
    {"t": 999.5, "time": 1984.2, "kind": "reply", "text": ANSWER},
    {"t": 1014.8, "time": 2100.0, "kind": "saw", "turn": 3, "text": "BRIEF", "pictures": []}]


def test_what_a_model_was_shown_and_what_it_answered() -> None:
    given = dispatches.voices([order(1984.2, 1, "model", release="at_once", dead_hand="armed"), act(1990.0, "32 missiles ordered.")])
    first, second, third = dispatches.consultations(JOURNAL, given)
    assert (first.by, first.asked, first.text, first.note, first.seconds, first.picture) == ("Perimeter", "The match begins.", "Nothing to do yet.", "Wait.", 307.6, "/far/away/0001.png")
    assert first.orders == [] and first.force == []
    assert second.text == "We must fire first." and second.answered == 1984.2 and second.force == given[0].force and second.acts == ["00:33:10 32 missiles ordered."]
    assert second.orders[0].startswith("Dead hand: armed.")
    assert third.text == "No answer." and third.answered is None and third.force == given[0].force, "the match was over before it had thought about it"
    leader, strike = Voice(5.0, "Hold.", "the leadership", "order", force=["Nuclear weapons: never."]), Voice(1980.0, "DEAD HAND", "", "strike")
    assert [voice.force for voice in dispatches.consultations(JOURNAL, [leader])] == [leader.force] * 3, "a model that changes nothing leaves the orders of others in force"
    assert [voice.force for voice in dispatches.consultations(JOURNAL, [leader, strike])] == [leader.force, [], []], "a dead hand that has struck does not"
    told = dispatches.conversation(given, [first, second, third])
    assert [voice.kind for voice in told] == ["consult"] * 3, "its order is not told a second time"
    assert [voice.kind for voice in dispatches.conversation(dispatches.voices(LOG), [first])] == ["consult", "order", "strike"], "those of others are"


def test_a_model_that_was_gone() -> None:
    """Its server had been killed in the middle of the match. What the rules did then is not the model's doing."""
    gone = {"t": 700.0, "time": 1700.0, "kind": "switch", "to": "autopilot", "why": "127.0.0.1 cannot be reached. The autopilot plays, the model is asked again in 20 s."}
    first, second = dispatches.consultations([JOURNAL[3], gone, {**JOURNAL[3], "time": 2000.0}, {**JOURNAL[4], "time": 2100.0}])
    assert first.text == "No answer. The model could not be reached, and the rules went on by themselves." and second.text == "We must fire first."


@pytest.mark.parametrize("text, said", [("We wait.", "We wait."), ('{"why": 5}', "5"), ("{broken", "{broken"), ("[1, 2]", "[1, 2]"), ("", "No answer.")])
def test_answers_that_are_no_answers(text: str, said: str) -> None:
    assert dispatches.consultations([JOURNAL[1], {"t": 9, "time": 0, "kind": "reply", "text": text}])[0].text == said
