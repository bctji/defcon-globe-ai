"""The pages of an album."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from defcon_ai import storybook
from defcon_ai.models import Event
from defcon_ai.storybook import LABELS, Album, Moment, Shot, Side, Voice


def shot(file: str, clock: str = "00:33:00", caption: str = "", **more: object) -> Shot:
    return Shot(file, view="globe", width=2048, height=1280, caption=caption, trigger="a trigger", clock=clock, **more)      # type: ignore[arg-type]


@pytest.fixture
def album(tmp_path: Path) -> Album:
    album = Album(tmp_path, "The war", "2026-12-25 03:00", "Europe", "1983.09.26.00.15", [Side(0, "Europe", ["europe"], "red", "me"), Side(1, "Player 1", ["russia"], "green", "cpu")])
    album.moments = [
        Moment("opening", "Before", "Nothing has happened.", 4.0, 5, shots=[Shot("a.png", view="map", width=2048, height=1024), Shot("a-names.png", view="map", marks=True, width=2048, height=1024)]),
        Moment("fight", "The fight", "Ships fight.", 800.0, 3, shots=[shot("b.png")]),
        Moment("hit", "Moscow is hit", "10 million people die.", 1990.0, 1, weight=9, shots=[shot("c.png", "00:33:10", "Two missiles have hit Moscow.", zoom=2.6),
            shot("c-names.png", "00:33:10", f"Two missiles have hit Moscow. {LABELS}", zoom=2.6, marks=True), shot("c-film.png", "00:32:50", "The first missile.", camera="film")]),
        Moment("hit", "Paris is hit", "5 million people die.", 2500.0, 1, shots=[shot("d.png")]),
        Moment("end", "What is left", "It is over.", 6000.0, 1, shots=[shot("e.png")])]
    album.diary = [Event("city_hit", 1, 2100.0, {"city": "Kyiv", "deaths": 2e6}), Event("city_hit", 2, 2200.0, {"city": "Minsk", "deaths": 1e6}), Event("lost", 3, 2300.0, {"type": "silo"}),
                   Event("destroyed", 4, 2350.0, {"type": "fighter", "team": 1}), Event("destroyed", 5, 2360.0, {"type": "bomber", "team": 1}), Event("destroyed", 6, 2400.0, {"type": "nuke", "team": 1})]
    album.curve = [{"time": when, "flying": 7, "sides": [{"id": 0, "people": alive}, {"id": 1, "people": 1e8}]} for when, alive in ((0, 1e8), (3000, 5e7), (6000, 2e7))]
    album.result = {"finished": True, "winner": 0, "time": 6000.0, "scores": {"0": 207, "1": -35}, "dead": 2.7e8, "earth": {"lights": 2019, "lights_start": 2931, "soot": 97, "sunlight": 0.46, "cooling": 6.3}}
    return album


def test_a_chapter_for_every_level(album: Album) -> None:
    assert [(chapter.kicker, chapter.title, len(chapter.moments)) for chapter in storybook.chapters(album)] == [
        ("DEFCON 5", "Peace", 1), ("DEFCON 3", "War at sea and in the air", 1), ("DEFCON 1", "Nuclear war", 2), ("", "What is left", 1)]


def test_an_album_can_have_chapters_of_its_own(album: Album) -> None:
    album.parts = [[0.0, "The order"], [900.0, "Silence"], [2400.0, "The dead hand"]]
    assert [(chapter.kicker, chapter.title, [moment.title for moment in chapter.moments]) for chapter in storybook.chapters(album)] == [
        ("", "The order", ["Before", "The fight"]), ("", "Silence", ["Moscow is hit"]), ("", "The dead hand", ["Paris is hit"]), ("", "What is left", ["What is left"])]
    album.save()
    assert Album.load(album.folder).parts == album.parts


@pytest.mark.parametrize("lost, words", [
    ({"type": "fighter", "team": 1, "by": 0}, "The wreck of a fighter of Africa falls on Oslo at 00:20:00. Europe has shot it down. 100,000 people die, 500,000 are left."),
    ({"type": "battleship", "team": 1, "by": 0}, "A battleship of Africa explodes off Oslo at 00:20:00. Europe has sunk it. 100,000 people die, 500,000 are left."),
    ({"type": "nuke", "team": 1, "by": None}, "The wreck of a missile of Africa falls on Oslo at 00:20:00. 100,000 people die, 500,000 are left.")])
def test_what_guns_destroy_over_a_city_costs_lives_in_it(lost: dict[str, Any], words: str) -> None:
    hit = Event("city_hit", 1, 1200.0, {"city": "Oslo", "deaths": 1e5, "left": 5e5, "by": None, "lon": 10.7, "lat": 59.9})
    unit = Event("destroyed", 2, 1200.5, {**lost, "lon": 10.9, "lat": 60.2})
    title = {0: "Europe", 1: "Africa"}.__getitem__
    assert storybook.wreck(hit, [unit]) is unit and storybook.wreckage("Oslo", hit, unit, "Africa", title) == words
    assert storybook.wreck(hit, [replace(unit, time=1190.0), replace(unit, data={**unit.data, "lat": 62.0})]) is None, "that was somewhere else, or at another time"
    assert storybook.wreck(replace(hit, data={**hit.data, "by": 1}), [unit]) is None, "somebody has fired a missile at it"


def test_the_time_stands_once_beside_a_picture() -> None:
    moment = Moment("film-hit", "Moscow is hit", "", 2002.0, 1, shots=[Shot("moscow.png", clock="00:33:22", camera="film", caption="00:33:22. A missile comes down on Moscow.")])
    assert storybook.words(moment) == "A missile comes down on Moscow."


def test_the_losses_of_three_sides_are_enough(album: Album) -> None:
    album.sides = [Side(id, land, [land]) for id, land in enumerate(("europe", "russia", "africa", "south_asia", "north_america"))]
    album.diary = [Event("destroyed", 10 * team + number, 900.0 + number, {"type": "carrier", "team": team}) for team in range(5) for number in range(5 - team)]
    assert storybook.meanwhile(album, 800.0, 1000.0) == "Europe lost 5 carriers. Russia lost 4 carriers. Africa lost 3 carriers. The others lost less."
    album.diary = [event for event in album.diary if event.data["team"] < 4]
    assert storybook.meanwhile(album, 800.0, 1000.0).endswith("Africa lost 3 carriers. The other lost less.")


def test_a_chapter_with_words_of_its_own(album: Album) -> None:
    album.parts = [[0.0, "The order"], [900.0, "Five minutes", "In which nothing happens."], [2400.0, "The dead hand", ""]]
    assert [passage.words for passage in storybook.story(album) if passage.chapter][1:3] == ["In which nothing happens.", ""]


def test_a_row_of_pictures_with_bars_for_the_time(album: Album) -> None:
    """The five minutes in which a model thought and the dead hand counted, to scale."""
    row = Moment("strip", "Five minutes", "The hand was faster.", 2310.0, 2, shots=[shot(f"minute-{number}.png", caption=f"Minute {number}") for number in range(3)],
                 facts={"bars": [["The dead hand counts", 1000.0, 1300.0, "It strikes.", "hand"], ["The model <thinks>", 1100.0, 1400.0, "It answers.", "model"]]})
    album.moments.insert(3, row)
    page = storybook.page(album)
    assert "<time>00:33:00</time><h3>Five minutes</h3>" in page, "its time is that of the first picture"
    assert page.count('<article class="moment strip">') == 1 and all(f"<time>00:33:00</time> Minute {number}</span>" in page for number in range(3))
    assert '<i class="hand" style="margin-left:0.00%;width:75.00%"></i>' in page and '<i class="model" style="margin-left:25.00%;width:75.00%"></i>' in page
    assert "The model &lt;thinks&gt;" in page and "- 00:33:00 [minute-2.png](minute-2.png): Minute 2" in storybook.markdown(album)
    row.facts = {}
    assert '<ul class="bars">' not in storybook.page(album)


def test_a_question_has_a_page_and_the_last_words_have_headings(album: Album) -> None:
    album.voices = [Voice(2300.0, "The dead hand fires in 296 s unless you <speak>.", "the program", "question", "The question", acts=["DEFCON 2."])]
    album.afterword = ["Who thinks.", "# Could it have been stopped?", "Yes, twice.", "# What was changed", "A blast is no nuclear hit."]
    page, text = storybook.page(album), storybook.markdown(album)
    assert '<section class="voice question leaf">' in page and "The question, by the program" in page and "unless you &lt;speak&gt;." in page
    assert [page.index(f"<h2>{title}</h2>") for title in ("Afterword", "Could it have been stopped?", "What was changed")] == sorted(page.index(f"<h2>{title}</h2>") for title in (
        "Afterword", "Could it have been stopped?", "What was changed")) and page.count('class="afterword short"') == 3
    assert "## Could it have been stopped?" in text and "# #" not in text


def test_every_hit_belongs_to_one_chapter(album: Album) -> None:
    """Istanbul had been hit in the silence before, and again when its own chapter began."""
    album.diary = [Event("city_hit", number, when, {"city": city, "deaths": 1e6}) for number, (when, city) in enumerate([(2100.0, "Moscow"), (2390.0, "Kyiv"), (2399.5, "Paris"), (2700.0, "Minsk")])]
    for parts in ([[0.0, "The order"], [900.0, "Silence"], [2399.0, "Our land is hit"]], []):
        album.parts = parts
        told = " ".join(passage.words for passage in storybook.story(album) if passage.chapter)
        assert sum(int(number) if number.isdigit() else 1 for number in re.findall(r"(\d+|One) cit(?:y was|ies were) hit", told)) == 4, told


def test_what_was_ordered_stands_where_it_was_said(album: Album) -> None:
    hold, dead = "Nuclear weapons: not until this order is changed.", "DEAD HAND: nothing heard <from> the commander."
    album.voices = [Voice(2300.0, dead, "", "strike", "Nobody gave this order", acts=["00:38:20 80 missiles ordered."]), Voice(700.0, hold, "the commander", "order", "Order 1", [hold]),
                    Voice(2350.0, "What have we done.", "the model")]
    album.save()
    assert Album.load(album.folder).voices == album.voices
    told = [passage.voice.title or passage.voice.by if passage.voice else passage.moment.title for passage in storybook.story(album) if passage.voice or passage.moment]
    assert told == ["Before", "Order 1", "The fight", "Moscow is hit", "Nobody gave this order", "the model", "Paris is hit", "What is left"]
    assert [passage.force for passage in storybook.story(album) if passage.moment] == [[], [hold], [hold], [], []], "a dead hand that strikes asks no order"
    text, page = storybook.markdown(album), storybook.page(album)
    assert f"> **00:11:40 Order 1, by the commander:** {hold}" in text and "> - 00:38:20 80 missiles ordered." in text and f"Orders in force: {hold}" in text
    assert page.count("voice order leaf") == 1 and page.count("voice strike leaf") == 1, "an order has a page of its own in the printed book"
    assert "&lt;from&gt;" in page and "<from>" not in page and page.count(f"In force: {hold}") == 2
    assert page.index("What have we done.") < page.index("<h3>Paris is hit") and "voice word leaf" not in page, "and what somebody thought stands with the next picture"
    album.voices.append(Voice(9999.0, "Nobody was there to give the order.", ""))
    page = storybook.page(album)
    assert page.count("voice word leaf") == 1 and page.index("Nobody was there") > page.index("What is left</h3>"), "the last words have a page of their own"


def test_what_happened_meanwhile(album: Album) -> None:
    assert storybook.meanwhile(album, 2000, 2500) == "2 cities were hit, and 3.0 million people died. Russia lost 2 aircraft. Europe lost 1 silo. 1 missile was shot down."
    assert storybook.meanwhile(album, 0, 100) == ""


def test_the_storyboard(album: Album) -> None:
    text = storybook.markdown(album)
    assert "1 hour and 40 minutes of war, seen by Europe, under the sky of 26 September 1983, 00:15 UTC." in text
    assert "| Russia | Player 1 (computer) | green | -35 |" in text
    assert "### 00:32:50 Moscow is hit\n\n![Moscow is hit](c-film.png)\n\nThe first missile.\n" in text, "the large picture of the film camera leads, with its time and its words"
    assert "- [the globe](c.png): Two missiles have hit Moscow.\n" in text, "the others say what they show"
    assert "*00:33:10 to 00:41:40: 2 cities were hit" in text
    for moment in album.moments:
        for entry in moment.shots:
            assert f"]({entry.file})" in text


def test_the_words_of_players_cannot_break_the_pages(album: Album) -> None:
    album.sides[1] = Side(1, 'x | <script>alert(1)</script> [a](b)', [], "green", "human")
    album.title = "</title><script>alert(2)</script>"
    page, text = storybook.page(album), storybook.markdown(album)
    assert "<script>alert" not in page and "<script>alert" not in text.replace(album.title, "")
    assert "<" not in re.search(r"const data = (.*);\n", page)[1]                          # type: ignore[index]
    assert "| x / &lt;script>alert(1)&lt;/script> (a)(b) |" in text


def test_a_print_hangs_with_the_pictures_of_the_same_event(album: Album) -> None:
    fight, first = album.moments[1], Moment("launch", "Russia opens fire", "", 1830.0, 1, lon=40.0, lat=75.0, subject="first", shots=[shot("l.png")])
    fight.lon, fight.lat = -30.0, 45.0
    album.moments.insert(2, first)
    prints = {"fight": Moment("film-fight", "The fight", "", 850.0, 3, -34.0, 47.0, shots=[shot("fight.png", camera="film")]),
              "launch": Moment("film-launch", "The first launch", "", 1822.0, 1, subject="first", shots=[shot("launch.png", camera="film")]),
              "later": Moment("film-fight", "The fight", "", 1700.0, 2, -34.0, 47.0, shots=[shot("later.png", camera="film")]),
              "salvo": Moment("film-salvo", "Silos open", "", 1850.0, 1, shots=[shot("salvo.png", camera="film")])}
    for moment in prints.values():
        album.hang(moment)
    assert [entry.file for entry in fight.shots] == ["b.png", "fight.png"] and [entry.file for entry in first.shots] == ["l.png", "launch.png"]
    assert prints["later"] in album.moments and prints["salvo"] in album.moments and [moment.time for moment in album.moments] == sorted(moment.time for moment in album.moments)


def test_a_model_that_commands(album: Album) -> None:
    """What it was shown stands beside what it answered, on a page of its own, and its orders are in force from the answer on: not yet in the fight, while it was thinking."""
    armed = "Dead hand: armed."
    album.voices = [Voice(700.0, "A silo <found>.", "Perimeter", "consult", "Consultation 2", [armed], picture="seen/0002.png", asked="Ships may fight.", seconds=303.1, orders=[armed],
                          note="Subs to coast.", answered=1000.0), Voice(2300.0, "No answer.", "Perimeter", "consult", "Consultation 3", [armed])]
    text, page = storybook.markdown(album), storybook.page(album)
    assert "![What the model was shown](seen/0002.png)" in text and "> Asked because: Ships may fight." in text and "> Orders: Dead hand: armed." in text
    assert "Took: 303 seconds of thought. Meanwhile 5 minutes of the match went by" in text
    assert page.count("voice consult leaf") == 2 and page.count("In force: Dead hand: armed.") == 3 and "A silo &lt;found>" not in page and "A silo &lt;found&gt;." in page
    asked = page[page.index("Consultation 2"):page.index("<h3>The fight")]
    assert all(words in asked for words in ("Asked because", "303 seconds of thought", "Subs to coast.")) and 'src="seen/0002.png"' in page


def test_pictures_are_taken_out(album: Album) -> None:
    """New prints take the place of the old ones, and their files go with them."""
    album.moments.append(Moment("film-sky", "The sky is full", "", 3000.0, 1, shots=[shot("sky.png", camera="film")]))
    for entry in album.shots():
        (album.folder / entry.file).write_bytes(b"x")
    album.take_out(lambda entry: entry.camera == "film")
    assert not any(entry.camera == "film" for entry in album.shots()) and "The sky is full" not in [moment.title for moment in album.moments]
    assert not (album.folder / "sky.png").exists() and not (album.folder / "c-film.png").exists() and (album.folder / "c.png").exists()


def test_the_printed_book(album: Album) -> None:
    """Every moment is a page with one picture and its words. What happened before it is on the same page, and the chapters open with a picture."""
    album.rhythm = [Shot(f"timelapse/{n:04}.png", 120.0 * n, clock=f"0{n // 30}:{n % 30 * 2:02}:00") for n in range(50)]
    page = storybook.page(album)
    assert page.count('<section class="plate">') == len(album.moments) and page.count('class="veil"') == len(storybook.chapters(album))
    assert '<article class="moment hit"><section class="plate"><p class="between"><time>00:33:10 to 00:41:40</time> 2 cities were hit' in page
    series = page[page.index('<section class="series">'):page.index('<section class="film"')]
    assert series.count("<img") == storybook.SERIES and "timelapse/0000.png" in series and "timelapse/0049.png" in series
    assert "adds up all missiles that have come down on the city while it is shown" in page, "or the labels in the pictures seem to contradict the captions"


def test_an_afterword(album: Album) -> None:
    album.subtitle, album.afterword = "Second edition.", ["Who thinks: a model.", "Who acts: <the rules>."]
    album.save()
    again = Album.load(album.folder)
    assert (again.subtitle, again.afterword) == (album.subtitle, album.afterword)
    text, page = storybook.markdown(again), storybook.page(again)
    assert "\nSecond edition.\n" in text and "## Afterword\n\nWho thinks: a model.\n" in text
    assert "<p>Second edition.</p>" in page and "<p>Who acts: &lt;the rules&gt;.</p>" in page and page.index("Afterword") > page.index("What is left</h3>")


def test_the_page_stands_alone(album: Album) -> None:
    page = storybook.page(album)
    assert "@@" not in page and not re.search(r"(src|href)=\"https?:|url\(\"?https?:|@import|fetch\(", page)
    data = json.loads(re.search(r"const data = (.*);\n", page)[1])        # type: ignore[index]
    assert [chart["name"] for chart in data["charts"]] == ["Europe", "Russia"] and data["charts"][0]["points"][1] == [3000, 50.0]
    assert "270 million" in page and "2,019 of 2,931" in page and "46%" in page


def test_the_button_for_names_shows_the_twin(album: Album) -> None:
    page = storybook.page(album)
    before = page[page.index("Before"):page.index("The fight")]
    assert 'href="a.png" data-names="a-names.png"' in before and '<button class="names"' in before
    fight = page[page.index("<h3>The fight"):page.index("<h3>Moscow")]
    assert "<button" not in fight, "there is no picture with names to show"


def test_an_album_without_anything_has_pages_too(tmp_path: Path) -> None:
    empty = Album(tmp_path, "Nothing")
    storybook.write(empty)
    assert (tmp_path / "album.md").read_text(encoding="utf-8").startswith("# Nothing") and "@@" not in (tmp_path / "album.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("sky, words", [("1983.09.26.00.15", "26 September 1983, 00:15 UTC"), ("2026-06-21", "21 June 2026, 12:00 UTC"), ("soon", "soon")])
def test_the_date_of_the_sky(sky: str, words: str) -> None:
    assert storybook.date_of(sky) == words
