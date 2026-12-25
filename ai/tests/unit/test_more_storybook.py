"""The pages of an album once more: numbers that have to add up, words of strangers, pictures that somebody has thrown away, and what the script of the page does."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import fields
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Sequence

import pytest
from defcon_testkit import defect

from defcon_ai import storybook
from defcon_ai.album import main
from defcon_ai.models import Event
from defcon_ai.storybook import LEAVES, Album, Moment, Shot, Side, Voice, blow

HOLD, FIRE = "Nuclear weapons: not until this order is changed.", "Nuclear weapons: at once."


def shot(file: str, **more: Any) -> Shot:
    return Shot(file, **{"view": "globe", "width": 8, "height": 4, **more})


def moment(kind: str, time: float, defcon: int = 1, *shots: Shot, **more: Any) -> Moment:
    return Moment(kind, f"{kind} at {time:.0f}", "", time, defcon, shots=list(shots) or [shot(f"{kind}-{time:.0f}.png")], **more)


def album_of(folder: Path, *moments: Moment, **more: Any) -> Album:
    """An album of which all the pictures are there."""
    sides = [Side(0, "Tester", ["europe"], "red", "me"), Side(1, "Player 1", ["russia"], "green", "cpu")]
    album = Album(folder, **{"title": "The war", "made": "2026-12-25 03:00", "seat": "Europe", "sides": sides, "moments": list(moments), **more})
    for entry in album.shots():
        (folder / entry.file).parent.mkdir(exist_ok=True)
        (folder / entry.file).write_bytes(b"a picture")
    return album


def hit(city: str, time: float, dead: float, **more: Any) -> Event:
    return Event("city_hit", 0, time, {"city": city, "deaths": dead, **more})


def lost(type: str, time: float) -> Event:
    return Event("lost", 0, time, {"type": type, "by": 1})


def order(time: float, number: int, *force: str, acts: Sequence[str] = ()) -> Voice:
    return Voice(time, " ".join(force) or "Everything as the rules think best.", "the commander", "order", f"Order {number}", list(force), list(acts))


def answer(time: float, *force: str, passed: float = 0.0, **more: Any) -> Voice:
    """Of a model that was asked at this time. `passed`: how many seconds of the match went by until it had thought."""
    return Voice(time, "So be it.", "Tester", "consult", "Consultation 1", list(force), answered=time + passed, **more)


# ---------------------------------------------------------------------------------------------------------------------
# Numbers


def test_a_caption_adds_up_what_a_city_has_suffered() -> None:
    """As the game does on the screen. The first side has the number 0, and is a side like others."""
    hits = [hit("Moscow", 1950.0, 1e7, left=1.5e7, by=0), hit("Moscow", 1990.0, 7e6, left=8e6, by=1), hit("Moscow", 2100.0, 4e6, left=4e6, by=0)]
    assert [blow("Moscow", hits[:number], {0: "Europe", 1: "Africa"}.__getitem__) for number in (1, 2, 3)] == [
        "Moscow is hit at 00:32:30. 10.0 million people die, 15.0 million are left. The missile came from Europe.",
        "Moscow has been hit twice since 00:32:30. 17.0 million people are dead, 8.0 million are left. The missiles came from Europe and Africa.",
        "Moscow has been hit 3 times since 00:32:30. 21.0 million people are dead, 4.0 million are left. The missiles came from Europe and Africa."]
    assert blow("Moscow", [hit("Moscow", 1950.0, 1e7, by=None)], str) == "Moscow is hit at 00:32:30. 10.0 million people die.", "what nobody knows is not said"


def test_what_is_told_between_the_pictures_adds_up(tmp_path: Path) -> None:
    """Between two pictures stands what has happened since the last one. At the head of a chapter stands all of it until the next one begins, also what came after
    its last picture."""
    album = album_of(tmp_path, moment("defcon", 1800.0), moment("hit", 1910.0), moment("hit", 2300.0), moment("hit", 2700.0), moment("end", 4000.0))
    album.diary = [hit("Moscow", 1900.0, 5e6), hit("Moscow", 2000.0, 3e6), hit("Moscow", 2100.0, 1e6), lost("nuke", 2150.0),
                   Event("destroyed", 0, 2200.0, {"type": "nuke", "team": 1}), hit("Paris", 2400.0, 4e6), hit("London", 3000.0, 2e6), lost("silo", 3500.0)]
    assert [passage.words for passage in storybook.story(album) if passage.words] == [
        "37 minutes. 3 cities were hit, 5 times in all, and 15.0 million people died. Europe lost 1 silo. 2 missiles were shot down.",
        "One city was hit, 2 times in all, and 4.0 million people died. 2 missiles were shot down.",
        "One city was hit, and 4.0 million people died."]


def front(album: Album, part: str) -> list[str]:
    """The sides or the figures on the front page, as they are read."""
    [found] = re.findall(rf'<ul class="{part}">(.*?)</ul>', storybook.page(album), re.S)
    return [" ".join(re.sub(r"<[^>]*>", " ", entry).split()) for entry in found.split("</li>")[:-1]]


@pytest.mark.parametrize("seat, sky", [("Europe", "51 missiles seen in the air at once"), ("spectator", "51 missiles in the air at once")])
def test_the_front_page_says_who_has_won_and_what_it_has_cost(seat: str, sky: str, tmp_path: Path) -> None:
    """The radar of a side does not see everything, and the page must not say that it does."""
    album = album_of(tmp_path, moment("sky", 2350.0, facts={"flying": 51}), seat=seat, curve=[{"time": 0.0, "flying": 0}, {"time": 2400.0, "flying": 48}])
    album.result = {"finished": True, "winner": 0, "time": 6000.0, "scores": {"0": 207, "1": -35}, "dead": 270000000}
    album.diary = [hit("Moscow", 1900.0, 1.5e8), hit("Moscow", 2000.0, 7e7), hit("Paris", 2100.0, 5e7)]
    assert front(album, "sides") == ["Europe Tester 207 points winner", "Russia Player 1 -35 points"]
    assert front(album, "figures") == ["270 million people died", "3 hits on 2 cities", sky]


@defect("storybook.py:550-551", "the dead are counted in whole millions, and hits always in the plural. A match that was left after its first hit, which can kill as "
                                "few as 200,000, shows `0 million people died` and `1 hits on 1 cities`")
def test_a_small_war_has_small_numbers(tmp_path: Path) -> None:
    album = album_of(tmp_path, result={"time": 1100.0, "dead": 200000}, diary=[hit("Lisbon", 1024.6, 200000)])
    assert front(album, "figures") == ["200,000 people died", "1 hit on 1 city"]


# ---------------------------------------------------------------------------------------------------------------------
# Chapters


def test_an_album_of_prints_alone_ends_with_what_is_left(tmp_path: Path) -> None:
    """Nobody has photographed this match, so that all its pictures come from the recording, also those of the end."""
    album = album_of(tmp_path)
    for kind, when, defcon in (("film-peace", 330.0, 5), ("film-launch", 1826.0, 1), ("film-hit", 1968.0, 1), ("film-end", 6000.0, 1), ("film-fallout", 6000.0, 1)):
        album.hang(moment(kind, when, defcon))
    assert [(chapter.kicker, chapter.title, [entry.kind for entry in chapter.moments]) for chapter in storybook.chapters(album)] == [
        ("DEFCON 5", "Peace", ["film-peace"]), ("DEFCON 1", "Nuclear war", ["film-launch", "film-hit"]), ("", "What is left", ["film-end", "film-fallout"])]


def chapters_of(album: Album) -> dict[str, str]:
    """What stands at the head of every chapter."""
    return {passage.chapter.title: passage.words for passage in storybook.story(album) if passage.chapter}


@defect("storybook.py:384-385", "a chapter is counted from five seconds before its first picture, and the one before it up to that picture. What has happened in "
                                "between is told in both. In the album of a dead hand a chapter begins with the hit that it is about: there 45.8 million died in the "
                                "chapters, and 25.3 in the war")
def test_what_has_happened_is_told_in_one_chapter(tmp_path: Path) -> None:
    album = album_of(tmp_path, moment("film-silence", 1830.0), moment("film-hit", 1968.0), moment("film-end", 6000.0), diary=[hit("Paris", 1968.0, 5.5e6)])
    album.parts = [[0.0, "Silence"], [1967.0, "Our land is hit"]]
    assert [title for title, words in chapters_of(album).items() if "5.5 million people died" in words] == ["Our land is hit"]
    album = album_of(tmp_path, moment("defcon", 721.0, 3), moment("defcon", 1201.0, 2), moment("end", 1700.0, 2), diary=[lost("carrier", 1199.0)])
    assert sum("Europe lost 1 carrier." in words for words in chapters_of(album).values()) == 1


@defect("storybook.py:320-327", "a chapter of its own says when it begins, and is counted from its first picture all the same. Under `Silence: 38 minutes without a "
                                "word` stood `2 minutes.`, and what was lost in the 25 minutes before that was told in the chapter that had ended")
def test_a_chapter_of_its_own_begins_when_it_says(tmp_path: Path) -> None:
    album = album_of(tmp_path, moment("film-order", 120.0, 5), moment("film-quiet", 1820.0), moment("film-wound", 1984.0), moment("film-end", 6000.0))
    album.parts, album.diary = [[0.0, "The order"], [360.0, "Silence"], [1967.0, "Our land is hit"]], [lost("carrier", 1000.0)]
    assert chapters_of(album) == {"The order": "", "Silence": "27 minutes. Europe lost 1 carrier.", "Our land is hit": "", "What is left": ""}


def told(album: Album) -> list[str]:
    """Headings, orders and moments, one after the other."""
    return [entry.title for passage in storybook.story(album) if (entry := passage.chapter or passage.voice or passage.moment)]


@defect("storybook.py:383-391", "a new chapter begins before anything is told that was said since the last picture. An order of 00:16:40 stands under the heading of "
                                "DEFCON 2, which came at 00:20:00")
def test_an_order_stands_in_the_chapter_of_its_time(tmp_path: Path) -> None:
    strike = Voice(2038.0, "Everything goes.", "", "strike", "Nobody gave this order")
    album = album_of(tmp_path, moment("film-before", 2034.0), moment("film-strike", 2062.0), parts=[[0.0, "Silence"], [2037.0, "The dead hand"]], voices=[strike])
    assert told(album) == ["Silence", "film-before at 2034", "The dead hand", "Nobody gave this order", "film-strike at 2062"]
    album = album_of(tmp_path, moment("fight", 800.0, 3), moment("defcon", 1201.0, 2), voices=[order(1000.0, 1, HOLD)])
    assert told(album) == ["War at sea and in the air", "fight at 800", "Order 1", "The last quiet minutes", "defcon at 1201"]


# ---------------------------------------------------------------------------------------------------------------------
# What was ordered, and what came of it


def test_an_order_that_takes_the_others_back_leaves_none_in_force(tmp_path: Path) -> None:
    album = album_of(tmp_path, moment("contact", 500.0, 4), moment("fight", 800.0, 3), moment("hit", 1900.0), moment("end", 4000.0))
    album.voices = [order(9.0, 1, HOLD), order(1000.0, 2)]
    assert [passage.force for passage in storybook.story(album) if passage.moment] == [[HOLD], [HOLD], [], []]
    assert storybook.page(album).count("In force:") == storybook.markdown(album).count("Orders in force:") == 2


@pytest.mark.parametrize("number", [LEAVES, LEAVES + 1])
def test_what_came_of_an_order_is_told_however_many_there_are(number: int, tmp_path: Path) -> None:
    """In the printed book a few orders have a page each, and many stand with the next picture."""
    voices = [order(60.0 * n, n, HOLD, acts=[f"00:0{n}:30 {n}0 missiles ordered."]) for n in range(1, number + 1)]
    page = storybook.page(album_of(tmp_path, moment("hit", 1900.0), voices=voices))
    assert re.findall(r"<li>(00:.*?)</li>", page) == [act for voice in voices for act in voice.acts]


@defect("storybook.py:617-622", "the page shows what a model was asked, what it answered and what it ordered, but not what the rules made of that. It stands in "
                                "album.md alone: the consultation takes the place of the order (dispatches.py:128-132), and the deeds are lost with it")
def test_what_came_of_the_orders_of_a_model_is_told_too(tmp_path: Path) -> None:
    deed = "00:12:30 32 missiles ordered."
    album = album_of(tmp_path, moment("hit", 1900.0), voices=[answer(700.0, FIRE, orders=[FIRE], acts=[deed])])
    assert f"> - {deed}" in storybook.markdown(album).splitlines()
    assert deed in storybook.page(album)


@defect("storybook.py:388-391", "the orders of a model count from the moment at which it was asked, although `answered` says when it gave them. Under the pictures of "
                                "the minutes in between stand orders that nobody had given yet, and those that held are not told")
def test_an_order_is_in_force_from_when_it_was_given(tmp_path: Path) -> None:
    album = album_of(tmp_path, moment("defcon", 1801.0), moment("hit", 1950.0), moment("hit", 2300.0), voices=[answer(9.0, HOLD), answer(1684.0, FIRE, passed=300.0)])
    assert [passage.force for passage in storybook.story(album) if passage.moment] == [[HOLD], [HOLD], [FIRE]]


def took(folder: Path, seconds: float, passed: float) -> str:
    """What both pages say of a model that has thought for so many seconds, while so many of the match went by."""
    album = album_of(folder, moment("hit", 1900.0), voices=[answer(700.0, seconds=seconds, passed=passed)])
    [said] = re.findall(r"<h4>Took</h4><p>(.*?)</p>", storybook.page(album))
    assert f"> Took: {said}" in storybook.markdown(album).splitlines()
    return str(said)


def test_a_model_has_cost_no_time_while_the_match_stood_still(tmp_path: Path) -> None:
    assert took(tmp_path, 42.0, passed=0.0) == "42 seconds of thought"
    assert took(tmp_path, 42.0, passed=840.0) == "42 seconds of thought. Meanwhile 14 minutes of the match went by"


@defect("storybook.py:403, 496-497", "less than half a minute is told as a whole one. A model that needs 12 seconds in a match at speed 1 is said to have let a minute "
                                     "of it go by")
def test_a_few_seconds_are_no_minute(tmp_path: Path) -> None:
    assert "minute" not in took(tmp_path, 12.0, passed=12.0)


# ---------------------------------------------------------------------------------------------------------------------
# What others have written


class Tree(HTMLParser):
    """The elements of a page: `tags` with the names of their attributes, one after the other, and `root` with everything, one inside the other."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, list[str]]] = []
        self.root: list[Any] = ["page", {}, []]
        self._open = [self.root]
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, [name for name, _ in attrs]))
        element: list[Any] = [tag, dict(attrs), []]
        self._open[-1][2].append(element)
        if tag not in ("meta", "img", "input"):
            self._open.append(element)

    def handle_endtag(self, tag: str) -> None:
        if self._open[-1][0] == tag:
            self._open.pop()


def written(words: str, folder: Path) -> Album:
    """An album in which every name, every message and every answer is `words`, and so is what was made of them."""
    shots = [shot("a.png", caption=words), shot("a-film.png", camera="film", caption=f"{words} {words}")]
    album = album_of(folder, Moment("hit", words, words, 1900.0, 1, shots=shots), title=words, afterword=[words], diary=[lost("carrier", 1899.0)])
    album.sides = [Side(0, words, [], "red", "me"), Side(1, words, ["russia"], "green", "cpu")]
    album.voices = [Voice(700.0, words, f"{words}, to everybody"), Voice(800.0, words, words, "order", words, [words], [words]),
                    Voice(850.0, words, "", "strike", words, acts=[words]), Voice(9000.0, words, words),
                    Voice(900.0, words, words, "consult", words, [words], [words], asked=words, orders=[words], note=words)]
    return album


def test_nobody_brings_tags_of_his_own_into_the_page(tmp_path: Path) -> None:
    bad = '"><img src=x onerror=alert(1)></p></script><script>alert(2)</script>'
    assert Tree(storybook.page(written(bad, tmp_path))).tags == Tree(storybook.page(written("Good evening.", tmp_path))).tags


def test_what_others_have_written_stays_in_its_place_in_the_storyboard(tmp_path: Path) -> None:
    """After a line break or a bar the rest would stand outside of the table or the quotation, as a heading, a row or a picture of its own."""
    bad, tidy = "One | two\n\n# Three ![four](five) <img src=x onerror=alert(1)>", "One / two # Three !(four)(five) &lt;img src=x onerror=alert(1)>"
    assert storybook.markdown(written(bad, tmp_path)).replace(tidy, "Good evening.") == storybook.markdown(written("Good evening.", tmp_path))


@defect("storybook.py:680-682", "the parts are put into the page one after the other, each into the whole of it. Whoever writes @@DATA@@ in the chat gets the numbers "
                                "of the charts into his message")
def test_a_message_is_printed_as_it_was_written(tmp_path: Path) -> None:
    album = album_of(tmp_path, moment("hit", 1900.0), voices=[Voice(700.0, "I like @@DATA@@.", "Guest, to everybody")])
    assert "I like @@DATA@@." in storybook.page(album)


# ---------------------------------------------------------------------------------------------------------------------
# Pictures and files


def test_the_table_says_where_every_picture_was_taken(tmp_path: Path) -> None:
    """Whoever wants to take one again needs the place, the height and the layers."""
    seat = shot("a.png", clock="00:13:20", defcon=3, lon=-30.3, lat=48.0, zoom=4.5, layers=["radar", "orders"], marks=True, trigger="3 ships sank close to each other")
    film = shot("b.png", clock="00:33:10", defcon=1, lon=37.6, lat=55.8, zoom=0.0, camera="film", view="city", trigger="the darkroom chose this scene (hit)")
    lines = storybook.markdown(album_of(tmp_path, moment("fight", 800.0, 3, seat), moment("film-hit", 1990.0, 1, film))).splitlines()
    assert lines[-4:] == [
        "| file | time | DEFCON | camera | centre | zoom | size | layers | why |", "|---|---|---|---|---|---|---|---|---|",
        "| [a.png](a.png) | 00:13:20 | 3 | globe, names | -30.3, 48.0 | 4.5 | 8x4 | radar, orders | 3 ships sank close to each other |",
        "| [b.png](b.png) | 00:33:10 | 1 | film, city | 37.6, 55.8 | - | 8x4 | - | the darkroom chose this scene (hit) |"]


def pictures(album: Album) -> dict[str, str]:
    """The pictures of a page, each with the one that takes its place when somebody asks for names."""
    return dict(re.findall(r'<a class="shot(?: main)?" href="([^"]+)"(?: data-names="([^"]+)")?', storybook.page(album)))


def test_a_picture_with_names_shows_the_same_as_the_one_without(tmp_path: Path) -> None:
    """The end of a match is photographed from close by, from far away, and on the map, there once with the living drawn in. Only two of these have a picture with names."""
    home = {"lon": 10.0, "lat": 48.0}
    album = album_of(tmp_path, moment("end", 6000.0, 1, shot("close.png", zoom=3.2, **home), shot("globe.png", zoom=1.15, **home),
                                      shot("globe-names.png", zoom=1.15, marks=True, **home), shot("world.png", view="map"), shot("world-names.png", view="map", marks=True),
                                      shot("people.png", view="map", layers=["people"])))
    assert pictures(album) == {"close.png": "", "globe.png": "globe-names.png", "world.png": "world-names.png", "people.png": ""}
    (tmp_path / "globe.png").unlink()
    assert album.tidy() == 1
    assert pictures(album) == {"close.png": "", "globe-names.png": "", "world.png": "world-names.png", "people.png": ""}, "what is left of a pair is a picture"


def test_an_old_print_that_somebody_has_deleted_is_in_nobodys_way(tmp_path: Path) -> None:
    """The help says: delete the pictures that you do not like. Whoever has done so can still print the album again, which takes out the prints of the last time."""
    album = album_of(tmp_path, moment("hit", 1900.0, 1, shot("a.png"), shot("a-film.png", camera="film")), moment("film-sky", 2300.0, 1, shot("sky.png", camera="film")))
    (tmp_path / "a-film.png").unlink()
    album.take_out(lambda entry: entry.camera == "film")
    assert [entry.file for entry in album.shots()] == ["a.png"] == [file.name for file in tmp_path.iterdir()]


def data_of(album: Album) -> Any:
    """What the page gives to its script."""
    [found] = re.findall(r"const data = (.*);\n", storybook.page(album))
    return json.loads(found)


def test_deleted_pictures_of_the_steady_series_leave_no_holes(tmp_path: Path) -> None:
    album_of(tmp_path, moment("end", 600.0), rhythm=[shot(f"timelapse/{n:04}.png", clock=f"00:0{n}:00", view="map") for n in range(1, 7)]).save()
    for n in (2, 6):
        (tmp_path / f"timelapse/{n:04}.png").unlink()
    album = Album.load(tmp_path)
    assert album.tidy() == 2
    assert [file for file, *_ in data_of(album)["film"]] == [f"timelapse/{n:04}.png" for n in (1, 3, 4, 5)]
    assert "4 pictures of the whole world from 00:01:00 to 00:05:00" in storybook.markdown(album)


def test_an_album_comes_back_with_everything(tmp_path: Path) -> None:
    """Whatever is forgotten here is gone as soon as somebody writes the pages again."""
    album = album_of(tmp_path, moment("hit", 1900.0, facts={"flying": 51}), sky="1983.09.26.00.15", result={"finished": True, "winner": 0}, recording="match.dcrec",
                     rhythm=[shot("timelapse/0001.png")], curve=[{"time": 0.0, "flying": 0}], diary=[hit("Moscow", 1900.0, 5e6)], voices=[order(9.0, 1, HOLD), answer(60.0)],
                     parts=[[0.0, "The order"]], subtitle="Second edition.", afterword=["Who thinks: a model."])
    empty = Album(tmp_path)
    assert [entry.name for entry in fields(Album) if getattr(album, entry.name) == getattr(empty, entry.name)] == ["folder"], "a field that is empty here proves nothing"
    album.finish()
    assert Album.load(tmp_path) == album


def test_a_full_disk_leaves_the_album_from_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The album is saved after every moment of a match. If that breaks off, what was there until then is not lost."""
    album = album_of(tmp_path, moment("fight", 800.0, 3))
    album.save()
    write = Path.write_text

    def half(file: Path, text: str, **options: Any) -> int:
        write(file, text[:len(text) // 2], **options)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", half)
    album.moments.append(moment("hit", 1900.0))
    with pytest.raises(OSError):
        album.save()
    assert [entry.kind for entry in Album.load(tmp_path).moments] == ["fight"]


@pytest.fixture
def cut_off(tmp_path: Path) -> Path:
    """An album whose diary ends in the middle of a line, because the computer went down while it was written."""
    album_of(tmp_path, moment("hit", 1900.0), diary=[hit("Moscow", 1900.0, 5e6), hit("Paris", 1950.0, 4e6)]).finish()
    with open(tmp_path / Album.EVENTS, "a", encoding="utf-8") as diary:
        diary.write('{"event":"city_hit","time":19')
    return tmp_path


def test_half_a_line_in_the_diary_is_no_reason_to_give_up_the_album(cut_off: Path) -> None:
    assert [entry.kind for entry in Album.load(cut_off).moments] == ["hit"]


@defect("storybook.py:283-286", "the diary is read as a whole or not at all. With one broken line all of it is dropped without a word, and the pages tell a war in "
                                "which no city was hit and no ship was lost, while a logbook (logbook.py:121-138) loses only that line")
def test_half_a_line_in_the_diary_costs_only_that_line(cut_off: Path) -> None:
    assert [event.data["city"] for event in Album.load(cut_off).diary] == ["Moscow", "Paris"]


@defect("storybook.py:274-282", "a comma too many is told in one line, and a misspelt field ends in a traceback. The subtitle and the afterword have no option of their "
                                "own, so that whoever wants them has to edit album.json", raises=TypeError)
def test_a_slip_in_an_album_that_somebody_has_edited_is_told_in_one_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    album_of(tmp_path, moment("hit", 1900.0)).save()
    text, title = (tmp_path / Album.FILE).read_text(encoding="utf-8"), '"title": "hit at 1900"'
    for slip in (f"{title},", title.replace("title", "titel")):
        (tmp_path / Album.FILE).write_text(text.replace(title, slip), encoding="utf-8")
        assert title in text and main(["page", str(tmp_path)]) == 1
        [said] = capsys.readouterr().err.splitlines()
        assert said.startswith("defcon-album: ")


@defect("storybook.py:224-228", "a print goes to the first moment that fits, not to the nearest. If the second hit on the first city is the heavier one, its print "
                                "stands beside the picture of the first, minutes away, although there is a picture of the same hit")
def test_a_print_hangs_with_the_picture_of_its_own_hit(tmp_path: Path) -> None:
    first, second = moment("first", 1940.0, 1, shot("first.png"), subject="Moscow"), moment("hit", 2100.0, 1, shot("second.png"), subject="Moscow")
    album_of(tmp_path, first, second).hang(moment("film-hit", 2095.0, 1, shot("film.png", camera="film"), subject="Moscow"))
    assert [[entry.file for entry in there.shots] for there in (first, second)] == [["first.png"], ["second.png", "film.png"]]


def test_the_page_names_its_sources(tmp_path: Path) -> None:
    """The licence of the cities asks for it."""
    [footer] = re.findall(r"<footer>(.*?)</footer>", storybook.page(album_of(tmp_path)))
    assert [source for source in ("Natural Earth", "World Urbanization Prospects 2018 (CC BY 3.0 IGO)", "Yale Bright Star Catalogue") if source not in footer] == []
    assert footer.startswith("2026-12-25 03:00. ")


# ---------------------------------------------------------------------------------------------------------------------
# The script of the page

with_node = pytest.mark.skipif(shutil.which("node") is None, reason="what the script of the page does can only be seen with something that runs JavaScript")

BROWSER = """
class Element {
  constructor(tag, attributes = {}, children = []) {
    Object.assign(this, { tag, attributes, children: [], hears: {}, textContent: "" });
    for (const child of children) this.appendChild(new Element(...child));
  }
  appendChild(child) { child.parent = this; this.children.push(child); return child }
  after(other) { this.parent.appendChild(other) }
  getAttribute(name) { return this.attributes[name] ?? null }
  setAttribute(name, value) { this.attributes[name] = String(value) }
  get src() { return this.getAttribute("src") }
  set src(value) { this.setAttribute("src", value) }
  get dataset() { return { names: this.attributes["data-names"] } }
  addEventListener(name, act) { this.hears[name] = act }
  click() { this.hears.click({ preventDefault() {} }) }
  is(what) {
    const name = what.slice(1).replace("]", ""), classes = (this.attributes.class ?? "").split(" ");
    return { ".": classes.includes(name), "#": this.attributes.id === name, "[": name in this.attributes }[what[0]] ?? this.tag === what;
  }
  querySelectorAll(what) { return this.children.flatMap(child => [...(child.is(what) ? [child] : []), ...child.querySelectorAll(what)]) }
  querySelector(what) { return this.querySelectorAll(what)[0] }
  closest(what) { return this.is(what) ? this : this.parent.closest(what) }
}
const root = new Element(...TREE);
globalThis.document = { getElementById: id => root.querySelector("#" + id), querySelectorAll: what => root.querySelectorAll(what),
                        createElement: tag => new Element(tag), createElementNS: (_, tag) => new Element(tag) };
globalThis.addEventListener = () => {};
"""


def browse(album: Album, acts: str) -> Any:
    """What `acts` gives back after the script of the page has run. BROWSER is only as much of a browser as that needs."""
    page = storybook.page(album)
    [script] = re.findall(r"<script>(.*)</script>", page, re.S)
    program = f"const TREE = {json.dumps(Tree(page).root)};\n{BROWSER}\n{script}\nconsole.log(JSON.stringify((() => {{ {acts} }})()));"
    done = subprocess.run(["node", "-"], input=program, capture_output=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def alive(*ours: float) -> list[dict[str, Any]]:
    """The numbers of a match, every twenty minutes. Nobody dies in the other land."""
    return [{"time": 1200.0 * n, "sides": [{"id": 0, "people": people}, {"id": 1, "people": 1e8}]} for n, people in enumerate(ours)]


@with_node
def test_a_chart_says_how_many_are_still_alive(tmp_path: Path) -> None:
    album = album_of(tmp_path, result={"time": 3600.0}, curve=alive(1e8, 1e8, 5.5e7, 2e7))
    captions = browse(album, "return byId('charts').children.map(chart => chart.querySelector('figcaption').children.map(part => part.textContent))")
    assert captions == [["Europe", "20.0 million alive"], ["Russia", "100.0 million alive"]]


@with_node
def test_the_button_for_names_goes_there_and_back(tmp_path: Path) -> None:
    cities = ("moscow", 1900.0), ("paris", 2300.0)
    album = album_of(tmp_path, *(moment("hit", when, 1, shot(f"{city}.png"), shot(f"{city}-names.png", marks=True)) for city, when in cities))
    seen = browse(album, "const button = document.querySelectorAll('.names')[0], seen = () => document.querySelectorAll('.shot').map(shot => shot.querySelector('img').src);"
                         "return [seen(), (button.click(), seen()), (button.click(), seen())]")
    assert seen == [["moscow.png", "paris.png"], ["moscow-names.png", "paris.png"], ["moscow.png", "paris.png"]], "each moment has a button of its own"


@defect("storybook.py:673", "the charts end where the result says, and there is none if the game was gone before the match was over. The axis goes from 0:00 to 0:00 "
                            "then, and the lines run a million pixels out of the picture")
def test_the_charts_of_a_match_that_broke_off_go_as_far_as_their_lines(tmp_path: Path) -> None:
    data = data_of(album_of(tmp_path, curve=alive(1e8, 1e8, 5.5e7, 2e7)))
    assert data["end"] >= data["charts"][0]["points"][-1][0] == 3600
