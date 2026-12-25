"""The logbook of a seat as part of an album once more: who has ordered what, whose land was hit by whom, and how long nothing was heard before the dead hand struck."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from defcon_testkit.album_stage import PLACES, SIDES, war

from defcon_ai import dispatches
from defcon_ai.darkroom import Chronicle
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import Event
from defcon_ai.storybook import Album, Moment, Shot, story
from defcon_ai.tape import Said, Tape

STRUCK = 2090.0                             # When the logbook has the line of the dead hand


def order(time: float, number: int, by: str = "commander", **changed: Any) -> dict[str, Any]:
    orders = Doctrine().changed(changed)
    return {"kind": "order", "time": time, "number": number, "by": by, "changed": changed, "words": orders.sentences(), "orders": orders.to_dict(), "places": {}}


def act(time: float, text: str, kind: str = "act") -> dict[str, Any]:
    return {"kind": kind, "time": time, "text": text}


def book(*between: dict[str, Any], **first: Any) -> list[dict[str, Any]]:
    """The logbook of Europe in a match that the dead hand has decided: the `first` order, what came `between`, and the strike."""
    return [{"kind": "match", "time": 9.0, "me": "t0"}, order(9.0, 1, **(first or {"release": "hold", "dead_hand": "armed"})),
            act(15.0, "Placed 3 silo: u6 Germany 48N 8E, u8 France 44N 1E, u9 Poland 50N 21E. Still to place: 7 radar."), *between,
            order(STRUCK, 9, "dead hand", release="at_once"), act(STRUCK, "DEAD HAND: nothing heard from the commander. Everything goes at t1 Player 1.", "dead_hand"),
            act(STRUCK, "80 missiles (mirv) ordered from 8 subs at 19 targets, 0 left.")]


class Maps:
    """The game's maps of the territories, as far as they are needed here."""

    def of(self, lon: float, lat: float) -> str:
        return "europe" if -30 < lon < 30 and lat > 36 else "russia" if lon > 30 and lat > 50 else ""


def watched(*hits: tuple[float, str, int, int], tape: Tape | None = None, end: float = 6000.0, by_film: bool = False) -> Chronicle:
    """A match as somebody has seen it: when which city was hit, whose it was, and by whom. Or as the film alone tells it, which does not know the last. It runs at speed 20,
    two seconds to a tick, and the first missile rises at 1828 s."""
    deeds = war([(16 + round(when / 2), city, 5e6) for when, city, _, _ in hits])
    deeds.tape, deeds.recording.ticks, deeds.recording.game_time = tape or Tape(), 16 + round(end / 2), end
    diary = [Event("city_hit", number, when, {"city": city, "team": team, "by": by, "deaths": 5000000}) for number, (when, city, team, by) in enumerate(hits, 2)]
    return Chronicle(deeds, PLACES, SIDES, [] if by_film else [Event("defcon", 1, 362.0, {"level": 4}), *diary], Maps())        # type: ignore[arg-type]


OURS = ((2008.0, "Paris", 0, 1), (2040.0, "London", 0, 1))


# ---------------------------------------------------------------------------------------------------------------------
# Who has ordered it


def asked(answer: str, when: float = 1984.0) -> list[dict[str, Any]]:
    """The journal of a model that was asked, a minute before it answered."""
    return [{"t": 1.0, "time": when - 60, "kind": "saw", "text": "WHY YOU ARE ASKED: Nuclear weapons are allowed soon.", "pictures": []},
            {"t": 9.0, "time": when, "kind": "reply", "text": answer}]


def test_every_order_is_told_once_and_as_his_who_gave_it() -> None:
    """The model answers twice, and while it does so for the first time a person gives an order, too."""
    given = dispatches.voices([order(1982.0, 1, "person", bombers="stay"), order(1984.0, 2, "model", release="hold"), order(2400.0, 3, "model", aim="cities")])
    answers = dispatches.consultations([*asked('{"why": "We wait."}'), *asked('{"why": "Now."}', 2400.0)], given)
    assert [(voice.title, voice.orders) for voice in answers] == [
        ("Consultation 1", ["Nuclear weapons: not until this order is changed."]), ("Consultation 2", ["Targets: people, and silos only when no city is left."])]
    assert [(voice.by, voice.text) for voice in dispatches.conversation(given, answers)] == [
        ("the model", "We wait."), ("a person", "Bombers: stay on the ground."), ("the model", "Now.")]


def test_what_the_rules_did_before_the_first_order_belongs_to_none() -> None:
    placed, sailed = act(5.0, "Placed 1 silo: u6 Germany 48N 8E. Everything is placed."), act(963.0, "f0 sails to Kara Sea 78N 76E, 900 s.")
    [given] = dispatches.voices([placed, order(900.0, 1, release="hold"), sailed])
    assert given.acts == ["00:16:03 f0 sails to Kara Sea 78N 76E, 900 s."]


def test_an_answer_that_holds_another_object_is_understood() -> None:
    [voice] = dispatches.consultations(asked('My answer: {"why": "Moscow first.", "orders": {"first": ["c31"]}, "note": "Then the fleets."}'))
    assert (voice.text, voice.note) == ("Moscow first.", "Then the fleets.")


def test_an_answer_that_is_nearly_json_is_told_as_it_came() -> None:
    """Small models forget the quotes. That is no reason for an album to end in a traceback."""
    [voice] = dispatches.consultations(asked("{why: We wait.}"))
    assert (voice.text, voice.note, voice.answered) == ("{why: We wait.}", "", 1984.0)


def test_a_name_with_dots_in_an_order_stays_whole() -> None:
    line = {**order(1984.0, 1, "model", first=["c12"]), "words": {"first": "First: c12 Washington, D.C.."}}
    [voice] = dispatches.consultations(asked('{"why": "Their head first."}'), dispatches.voices([line]))
    assert "Washington, D.C." in " ".join(voice.orders)


@pytest.mark.parametrize("name", ["Washington, D.C.", "St. Louis", "Gen. Turgidson", "Г. Иванов", "Poland 50N 8E"])
def test_a_sentence_ends_where_it_ends(name: str) -> None:
    """After a name, too. The letter in a position is none."""
    assert dispatches.sentences(f"First: {name}. Fighters: stay on the ground.") == [f"First: {name}.", "Fighters: stay on the ground."]


def test_a_long_deed_is_not_cut_in_a_name() -> None:
    fired = act(1900.0, "4 missiles ordered from u29, u30, u32: c61 St. Louis 1 (first in 1304 s), c57 Antananarivo 1 (first in 1371 s), c72 Durban 1 (first in 1369 s), "
                        "c80 Johannesburg 1 (first in 1402 s), c81 Cape Town 1 (first in 1411 s). 3 of 6 silos defend.")
    [told] = dispatches.voices([order(9.0, 1), fired])[0].acts
    assert "St. Louis" in told


def test_the_last_words_of_a_model_are_words() -> None:
    [voice] = dispatches.consultations([
        {"t": 1.0, "time": 6000.0, "kind": "saw", "text": "THE MATCH IS OVER. You have won.\nSay a last word to the others.", "pictures": []},
        {"t": 5.0, "time": 6000.0, "kind": "reply", "text": '{"say": "Well fought, all of you."}'}])
    assert voice.text == "Well fought, all of you."


@pytest.mark.parametrize("answer", ['{"release": "hold"}', '{"say": ""}', "{}"])
def test_an_answer_without_words_is_told_as_one(answer: str) -> None:
    assert dispatches.consultations(asked(answer))[0].text == "It says nothing."


# ---------------------------------------------------------------------------------------------------------------------
# Our land


def test_land_south_of_the_equator_and_west_of_greenwich() -> None:
    placed = act(15.0, "Placed 3 silo: u6 Tanzania 6S 35E, u7 Angola 12S 18E, u8 Mali 14N 2W. Everything is placed.")
    assert dispatches.buildings([placed]) == [(35.0, -6.0), (18.0, -12.0), (-2.0, 14.0)]
    assert {scene.lat < 0 for scene in dispatches.scenes(watched(), [order(9.0, 1, release="hold"), placed])} == {True}, "the camera looks at our own land"


@pytest.mark.parametrize("texts", [
    ("Placed 1 silo: u6 Germany 48N 8E. Still to place: 1 silo, 7 radar.", "Placed 1 silo: u9 Poland 50N 21E. Still to place: 7 radar."),
    ("DEFCON 3 is near, placed what was left: Placed 2 silo: u6 Germany 48N 8E, u9 Poland 50N 21E. Still to place: 1 radar. Placed 1 radar: u12 Spain 40N 4W. "
     "Everything is placed.",)])
def test_all_of_our_silos_are_our_land(texts: tuple[str, ...]) -> None:
    assert dispatches.buildings([act(10.0 * number, text) for number, text in enumerate(texts, 1)]) == [(8.0, 48.0), (21.0, 50.0)]


def test_only_what_stands_is_our_land() -> None:
    """Whoever places by hand also hears how far that is from where he wanted it, and where there is room instead. What is told twice stands once."""
    told = act(10.0, "Placed 1 silo: u6 Norway 66N 20E (3 degrees from 69N 33E). Still to place: 5 silo. Refused: There is no legal spot for a silo within 5 degrees of 10N 10E. "
                     "There is room at France 44N 1E (5 degrees away).", "hand")
    assert dispatches.buildings([told, told]) == [(20.0, 66.0)]


def test_the_first_picture_of_our_land_waits_until_something_is_placed() -> None:
    [first] = dispatches.scenes(watched(), [order(9.0, 1, release="hold"), act(15.0, "Placed 1 silo: u6 Germany 48N 8E. Everything is placed.")])
    assert (first.time, first.tick) == (120.0, 76) and first.takes[0].at == "tick 76"


# ---------------------------------------------------------------------------------------------------------------------
# The dead hand


@pytest.mark.parametrize("by_film, changed", [(False, 2399.0), (True, 2199.0)])
def test_the_chapters_of_a_match_that_the_dead_hand_has_decided(by_film: bool, changed: float) -> None:
    """Our land is hit from the first hit on it, and what the strike has changed begins with our first hit on somebody else. The film does not know who has fired, so it takes
    the first that is late enough: a missile flies for more than a minute."""
    chronicle = watched(*OURS, (2060.0, "Moscow", 1, 2), (2140.0, "Tokyo", 1, 2), (2200.0, "New York", 1, 2), (2400.0, "Moscow", 1, 0), by_film=by_film)
    assert dispatches.parts(chronicle, book()) == [
        [0.0, "The order"], [360.0, "Silence: 35 minutes without a word"], [2007.0, "Our land is hit"], [2089.0, "The dead hand"], [changed, "What it changed"]]
    assert dispatches.parts(watched(*OURS), book())[-1][0] > 2089.0, "also if nothing has come down when the recording ends"


def test_the_pictures_of_a_strike_are_of_the_moments_that_they_tell() -> None:
    """The first missile rises at 1828 s, Paris is hit at 1984 s, and the dead hand strikes at 2090 s. The second minute after the hit is not waited for any more."""
    when = {scene.kind: scene.time for scene in dispatches.scenes(watched((1984.0, "Paris", 0, 1)), book())}
    assert 1828 < when["silence"] < 1984 < when["wound"] < when["before"] < 2090 < when["strike"] < when["gone"] < when["space"] and "waiting" not in when


def test_words_about_a_dead_hand_are_not_yet_its_strike() -> None:
    warned = [Said(100, 0, "Dead hand is armed on our side. Think twice."), Said(1035, 0, "Dead hand: our land was hit and nobody stopped the clock.")]
    assert dispatches.strike_of(book(), watched(*OURS, tape=Tape([(16, 20.0)], warned))) == 2038.0


@pytest.mark.parametrize("words", ["Dead hand? What dead hand?", "Dead hand: our land was hit and nobody stopped the clock."])
def test_what_others_say_about_our_dead_hand_is_not_its_strike(words: str) -> None:
    """They may have one of their own."""
    said = [Said(1035, 0, "Dead hand: our land was hit and nobody stopped the clock."), Said(1050, 1, words)]
    assert dispatches.strike_of(book(), watched(*OURS, tape=Tape([(16, 20.0)], said))) == 2038.0


@pytest.mark.parametrize("fired, silent", [("low on fuel: u177 sent home", True), ("1 missile (launch) ordered from 1 sub at 1 target, 9 left.", False),
                                           ("4 MIRVs ordered from u3, aimed at c31 Moscow 4. Each splits half-way into 10 warheads.", False)])
def test_whether_we_have_fired_before_the_strike(fired: str, silent: bool) -> None:
    [before] = [scene for scene in dispatches.scenes(watched(*OURS), book(act(1900.0, fired))) if scene.kind == "before"]
    assert ("We have not fired a single nuclear missile." in before.caption) is silent


def test_what_the_dead_hand_itself_has_ordered_was_not_fired_before_it() -> None:
    """The logbook has the moment at which the rules began with it, and the recording their message two seconds later."""
    chronicle = watched(*OURS, tape=Tape([(16, 20.0)], [Said(1062, 0, "Dead hand: our land was hit and nobody stopped the clock.")]))
    [before] = [scene for scene in dispatches.scenes(chronicle, book()) if scene.kind == "before"]
    assert dispatches.strike_of(book(), chronicle) == STRUCK + 2 and "We have not fired a single nuclear missile." in before.caption


def test_the_silence_begins_with_the_last_word_of_the_commander() -> None:
    [silence] = [title for _, title in dispatches.parts(watched(*OURS), book(order(1500.0, 2, dead_hand="armed", fleets="home"))) if title.startswith("Silence")]
    assert silence == "Silence: 10 minutes without a word"


def test_an_answer_that_has_changed_nothing_was_a_word_too() -> None:
    """No logbook has it. The dead hand has heard it, and says for how long there was nothing."""
    lines = [{**line, "text": "DEAD HAND: nothing heard from the commander for 6 minutes, and 2 of our cities are hit."} if line["kind"] == "dead_hand" else line for line in book()]
    assert [1731.0, "Silence: 6 minutes without a word"] in dispatches.parts(watched(*OURS), lines)


def test_a_commander_who_was_heard_after_the_first_hit() -> None:
    """He has fired something by hand. That stops the clock of the dead hand, and it begins anew: the silence and its minutes are counted from there."""
    lines = [{**line, "time": 2460.0} if line["time"] == STRUCK else line for line in book(act(2150.0, "f0 sails to Kara Sea 78N 76E, 900 s.", "hand"))]
    assert [part[1] for part in dispatches.parts(watched(*OURS), lines)] == ["The order", "Our land is hit", "Silence: 5 minutes without a word", "The dead hand", "What it changed"]
    assert [scene.time for scene in dispatches.scenes(watched(*OURS), lines) if scene.kind == "waiting"] == [2270.0, 2390.0]


def test_others_have_not_fired_first_if_we_have() -> None:
    """The stage has the first launch at 1828 s, right after our own order."""
    lines = book(act(1806.0, "32 missiles (mirv) ordered from 4 subs at 19 targets, 0 left."), dead_hand="armed")
    assert "Others fire" not in [scene.title for scene in dispatches.scenes(watched(*OURS), lines)]
    assert "Others fire" in [scene.title for scene in dispatches.scenes(watched(*OURS), book(act(1900.0, "1 missile (launch) ordered from 1 sub at 1 target, 9 left.")))], "we did it later"


def test_after_the_strike_the_orders_of_the_commander_are_not_in_force_any_more() -> None:
    moments = [Moment("film-gone", title, "", when, 1, shots=[Shot("a.png")]) for title, when in (("The last moment before", 2086.0), ("A minute later", 2180.0))]
    before, after = [passage.force for passage in story(Album(Path("album"), voices=dispatches.voices(book()), moments=moments)) if passage.moment]
    hold = "Nuclear weapons: not until this order is changed."
    assert hold in before and after == []


def test_no_picture_of_the_strike_is_one_after_the_end() -> None:
    assert [(scene.title, scene.time) for scene in dispatches.scenes(watched(*OURS, end=2140.0), book()) if scene.time > 2140.0] == []


def test_an_order_that_the_recording_does_not_reach_has_no_picture() -> None:
    """The client was ended by force, and whoever has played went on in another one, with the same logbook."""
    lines = [order(9.0, 1, release="hold"), act(15.0, "Placed 1 silo: u6 Germany 48N 8E. Everything is placed."), order(1500.0, 2, aim="cities")]
    assert [scene.title for scene in dispatches.scenes(watched(end=1000.0), lines)] == ["Our land under order 1"]
