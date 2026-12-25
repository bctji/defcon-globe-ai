"""The film camera once more: whose recording it is, a studio that leaves the game alone and is what was asked for, films that break off, and what a survey must not miss."""

from __future__ import annotations

import contextlib
import json
import os
import random
import re
import struct
import subprocess
import zlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Sequence

import pytest
from defcon_testkit import defect
from defcon_testkit.album_stage import png

from defcon_ai import cinema, launcher
from defcon_ai.album import main
from defcon_ai.cinema import Deed, Lands, Take, War
from defcon_ai.geo import distance
from defcon_ai.tape import CinemaError, Recording

HOUR = 3600.0
NOON = 1_798_200_000.0                      # 2026-12-25 12:00 UTC


def archived(file: Path, teams: Sequence[str] = ("Europe", "Player 1"), date: str = "2026-12-25 12:00", written: float = NOON) -> Path:
    """The head of a recording as the war archive has it: who has played, and when. `written`: when the game has written to it last."""
    def text(words: str) -> bytes:
        return bytes([len(words)]) + words.encode("latin-1")

    facts: dict[str, str | int] = {"Date": date, "StartTick": 16, "Ticks": 3582, "GameTime": 7081, "Teams": len(teams)}
    for number, name in enumerate(teams):
        facts |= {f"Team{number}Id": number, f"Team{number}Name": name}
    entries = b"".join(text(name) + (b"\x01" + struct.pack("<i", value) if isinstance(value, int) else b"\x04" + text(value)) for name, value in facts.items())
    head = b"<" + text("Replay") + bytes([len(facts)]) + entries + b"\x00>"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes((b"DEFCONRC" + struct.pack("<II", 4096, len(head)) + head).ljust(4096, b"\x00"))
    os.utime(file, (written, written))
    return file


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Our own folder on a computer where nothing of the game is to be found."""
    for name in ("DEFCON_REPLAYS", "DEFCON_DATA", "DEFCON_GAME", "DEFCON_HEADLESS", "APPDATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WINEPREFIX", str(tmp_path / "wine"))
    monkeypatch.setattr(launcher, "find_game", lambda explicit=None: None)
    return tmp_path / "home"


@pytest.fixture
def installation(tmp_path: Path) -> Path:
    """The folder of the game, as far as a studio needs it."""
    data = tmp_path / "installation" / "data"
    for file, words in (("prefs_default.txt", "ScreenWidth = 0\nRenderWater = 2\n"), ("styles/red.txt", "red"), ("earth/europe.bmp", "a map"), ("sounds/bang.ogg", "bang")):
        (data / file).parent.mkdir(parents=True, exist_ok=True)
        (data / file).write_text(words)
    return data.parent


class Camera:
    """The game with a film script, as it is seen from outside. It takes `--data` for its current folder and plays the match from tick `start` on, at the speed that a shot asks
    for: at speed 1 ten ticks go by in a second. It saves a picture for every step of the film, and notes in which of them it heard what `happened`. After `most` pictures it
    stops, without a word."""

    def __init__(self) -> None:
        self.start, self.most = 16, 10 ** 6
        self.happened: list[tuple[int, str, str, float, float, float]] = []

    def run(self, command: Sequence[str], cwd: str | Path, env: dict[str, str], **options: Any) -> SimpleNamespace:
        folder, file = Path(cwd, command[-1]), Path(cwd, command[-1], env["DEFCON_FILM"])
        if not folder.is_dir() or not file.is_file():
            return SimpleNamespace(stdout=b"", returncode=0)
        script = file.read_text(encoding="utf-8")
        output, fps = Path(re.findall(r'^output "(.*)"$', script, re.M)[0]), int(re.findall(r"^fps (\d+)$", script, re.M)[0])
        number, last, rows = 0, self.start - 1.0, ["frame,type,event,longitude,latitude,value"]
        for line in re.findall(r"^shot .*$", script, re.M):
            speed = float((re.findall(r" speed (\S+)", line) or ["1"])[0])
            for step in range(round(float(re.findall(r" seconds (\S+)", line)[0]) * fps)):
                number, now = number + 1, self.start + step / fps * speed * cinema.TICKS_PER_SECOND
                if number <= self.most:
                    (output / f"frame_{number:06}.png").write_text(f"picture {number}")
                    rows += [f"{number},{type},{event},{lon},{lat},{value}" for tick, type, event, lon, lat, value in self.happened if last < tick <= now + 1e-6]
                last = now
        (output / "sounds.csv").write_text("\n".join(rows) + "\n")
        (output / "film.txt").write_text(f"match at tick {self.start}\n")
        return SimpleNamespace(stdout=b"", returncode=0)


@pytest.fixture
def camera(home: Path, monkeypatch: pytest.MonkeyPatch) -> Camera:
    camera = Camera()
    monkeypatch.setattr(launcher, "find_game", lambda explicit=None: ["/games/defcon"])
    monkeypatch.setattr(cinema.subprocess, "run", camera.run)
    return camera


# ---------------------------------------------------------------------------------------------------------------------
# Whose recording it is


def test_the_list_of_matches_needs_no_game(home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Recordings can lie where no game is, such as those that a friend has sent. The latest comes first."""
    monkeypatch.setenv("DEFCON_REPLAYS", str(home / "archive"))
    for hour in (2, 4, 3):
        archived(home / "archive" / f"2026-12-25_0{hour}0000.dcrec", date=f"2026-12-25 0{hour}:00", written=NOON + hour * HOUR)
    assert main(["list"]) == 0
    assert re.findall(r"2026-12-25 \d\d:\d\d", capsys.readouterr().out) == ["2026-12-25 04:00", "2026-12-25 03:00", "2026-12-25 02:00"]


def test_a_recording_belongs_to_all_who_have_played(tmp_path: Path) -> None:
    """Player 1 is in every match against the computer, and the archive has matches that were played long before."""
    archived(tmp_path / "earlier.dcrec", written=NOON - 5 * HOUR)
    archived(tmp_path / "ours.dcrec", written=NOON + HOUR)
    archived(tmp_path / "of others.dcrec", ["Europe", "Player 1", "Player 2"], written=NOON + 2 * HOUR)
    found = cinema.recording_of(["Player 1", "Europe"], NOON, [tmp_path])
    assert found is not None and found.file.name == "ours.dcrec"


@defect("cinema.py:91-101", "of several matches with the same players the latest is taken, so that the orders in a logbook stand beside the film of another match")
def test_a_logbook_gets_the_recording_of_its_own_match(home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    first = archived(tmp_path / "archive" / "2026-12-25_120000.dcrec", date="2026-12-25 12:00", written=NOON + 0.5 * HOUR)
    archived(tmp_path / "archive" / "2026-12-25_140000.dcrec", date="2026-12-25 14:00", written=NOON + 2.5 * HOUR)
    log = tmp_path / "logbook.jsonl"
    line = {"kind": "match", "time": 1.0, "at": "2026-12-25T12:00:00Z", "me": "t0", "teams": {"t0": "Europe", "t1": "Player 1"}, "replays": str(first.parent)}
    log.write_text(json.dumps(line) + "\n")
    assert main(["print", str(log), "--out", str(tmp_path / "album")]) == 1
    assert "I cannot find the folder of the game" in capsys.readouterr().err, "it gets no further than to the recording"
    assert (tmp_path / "album" / "match.dcrec").read_bytes() == first.read_bytes()


@defect("cinema.py:61-76", "every client without a window that we start keeps its matches in the folder `replays` of our own one (launcher.py:554-558), which is not looked "
                           "into. `defcon-album war` finds no recording of the match that it has led itself, so there are no prints, and `defcon-album list` does not know it")
def test_what_our_own_clients_have_recorded_is_found(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    told: list[dict[str, str]] = []

    def popen(command: Sequence[str], **options: Any) -> None:
        told.append(options["env"])
        raise OSError("nothing is started here")

    monkeypatch.setattr(launcher, "find_game", lambda explicit=None: ["/games/defcon"])
    monkeypatch.setattr(launcher.subprocess, "Popen", popen)
    with pytest.raises(launcher.LaunchFailure, match="nothing is started here"):
        launcher.start("Europe", eyes=True)
    file = archived(Path(told[0]["DEFCON_REPLAYS"]) / "2026-12-25_120000.dcrec")
    assert [recording.file for recording in cinema.recordings()] == [file]


# ---------------------------------------------------------------------------------------------------------------------
# The studio


def test_through_wine_the_folder_of_the_game_is_not_looked_for_beside_wine(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "DEFCON Globe" / "data").mkdir(parents=True)
    monkeypatch.setattr(launcher, "find_game", lambda explicit=None: [str(tmp_path / "bin" / "wine"), str(tmp_path / "DEFCON Globe" / "Defcon.exe")])
    assert cinema.game_folder() == (tmp_path / "DEFCON Globe").resolve()


def test_a_copy_of_the_game_that_broke_off_is_made_anew(installation: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It takes a while, so somebody may lose his patience, or the disk is full."""
    def half(source: Path, target: Path, **options: Any) -> None:
        (target / "styles").mkdir(parents=True)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(cinema.shutil, "copytree", half)
        with pytest.raises(KeyboardInterrupt):
            cinema.studio(tmp_path / "studio", source=installation)
    folder = cinema.studio(tmp_path / "studio", source=installation)
    assert (folder / "data" / "styles" / "red.txt").is_file() and (folder / "data" / "earth" / "europe.bmp").read_text() == "a map"


def test_a_film_has_the_map_of_its_match_and_the_settings_that_it_asks_for(installation: Path, tmp_path: Path) -> None:
    """Whoever owns the original game plays on its map, and a match can only be played again on its own. The fallout is only drawn when it is asked for."""
    (installation / "main.dat").write_text("the map of the original game")
    folder = cinema.studio(tmp_path / "studio", settings={"RenderRadiation": 1, "RenderWater": 0}, source=installation)
    assert (folder / "main.dat").read_text() == "the map of the original game"
    for file in ("data/prefs_default.txt", "preferences.txt"):
        lines = (folder / file).read_text().splitlines()
        assert "RenderRadiation = 1" in lines and [line for line in lines if line.startswith("RenderWater")] == ["RenderWater = 0"], file


@defect("cinema.py:146-160", "whether the copy is still right is told by the latest date in the data folder alone. A main.dat that comes or goes, which lies beside that folder, "
                             "or a file that is replaced by an older one is not noticed, and the match is played again on another map than its own")
@pytest.mark.parametrize("file, before, after", [("main.dat", None, "the original map"), ("main.dat", "the original map", None),
                                                 ("data/earth/europe.bmp", "a map", "an older map")])
def test_the_studio_follows_the_maps_of_the_game(file: str, before: str | None, after: str | None, installation: Path, tmp_path: Path) -> None:
    def lay(words: str | None) -> None:
        (installation / file).unlink(missing_ok=True)
        if words is not None:
            (installation / file).write_text(words)
            os.utime(installation / file, (NOON - 400 * 24 * HOUR,) * 2)

    lay(before)
    copy = cinema.studio(tmp_path / "studio", source=installation) / file
    lay(after)
    cinema.studio(tmp_path / "studio", source=installation)
    assert (copy.read_text() if copy.is_file() else None) == after


@defect("cinema.py:151-176", "what cannot be copied or written (a full disk, a folder that cannot be made) ends in a traceback instead of a message", raises=OSError, at="--quiet")
def test_a_studio_that_cannot_be_made_is_said_in_one_line(home: Path, installation: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                          capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "a file").write_text("and no folder")
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "a file" / "home"))
    monkeypatch.setenv("DEFCON_DATA", str(installation))
    assert main(["print", str(archived(tmp_path / "war.dcrec")), "--out", str(tmp_path / "album"), "--quiet"]) == 1
    assert capsys.readouterr().err.startswith("defcon-album: ")


@defect("cinema.py:182-185", "only the number of the numbers is looked at. 26.9.1983, as many write it, is a day of the year 26, and goes to the game as it is: the match begins under "
                             "another sky than the one that was meant, and nobody hears of it", raises=pytest.fail.Exception)
@pytest.mark.parametrize("words", ["2026-13-01", "1983-09-31 00:15", "1983-09-26 25:70"])
def test_a_moment_that_never_was_is_refused(words: str, installation: Path, tmp_path: Path) -> None:
    with pytest.raises(CinemaError, match="is not a moment"):
        cinema.studio(tmp_path / "studio", sky=words, source=installation)


@defect("cinema.py:141-155", "with DEFCON_DATA on the studio, so that all clients draw the night, the studio is its own source: it is deleted, and there is nothing to copy",
        raises=OSError, at="cinema.studio()")
def test_a_studio_that_is_its_own_source_is_not_deleted(home: Path, installation: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = cinema.studio(source=installation)
    monkeypatch.setenv("DEFCON_DATA", str(folder))
    with contextlib.suppress(CinemaError):
        cinema.studio()
    assert (folder / "data" / "styles" / "red.txt").is_file()


# ---------------------------------------------------------------------------------------------------------------------
# Films


@pytest.mark.parametrize("lon, lat, words", [(0.0, 51.5, "lon 0.000 lat 51.500"), (32.6, 0.0, "lon 32.600 lat 0.000")])
def test_a_camera_can_stand_on_the_meridian_of_greenwich_and_on_the_equator(lon: float, lat: float, words: str) -> None:
    assert Take("planet", "end", lon=lon, lat=lat).line().endswith(words), "without its place the camera looks wherever the game likes"


@pytest.mark.parametrize("trouble, words", [(subprocess.TimeoutExpired("defcon", 90.0), "did not finish the film within 90 seconds"),
                                            (PermissionError(13, "Permission denied"), "Cannot start /games/defcon: Permission denied")])
def test_a_game_that_hangs_or_does_not_start_is_said_in_one_line(trouble: Exception, words: str, camera: Camera, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def run(*_: Any, **__: Any) -> None:
        raise trouble

    monkeypatch.setattr(cinema.subprocess, "run", run)
    with pytest.raises(CinemaError, match=words):
        cinema.film(tmp_path / "war.dcrec", [Take("planet", "end")], tmp_path / "prints", (320, 180), tmp_path, timeout=90.0)


def test_a_game_that_leaves_nothing_behind_is_said_in_one_line(camera: Camera, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Where it cannot open a window it ends without a word."""
    recording = Recording(tmp_path / "war.dcrec", start_tick=16, ticks=3016)
    monkeypatch.setattr(cinema.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=b"", returncode=1))
    with pytest.raises(CinemaError, match="The game left no notes about the film"):
        cinema.survey(recording, tmp_path / "work", tmp_path)
    monkeypatch.setattr(launcher, "find_game", lambda explicit=None: None)
    with pytest.raises(CinemaError, match="I cannot find the game itself"):
        cinema.survey(recording, tmp_path / "work", tmp_path)


def test_pictures_of_an_earlier_film_do_not_count(camera: Camera, tmp_path: Path) -> None:
    """Whatever has ended the program in between: the folder may have pictures from the last time."""
    for number in (1, 2, 7):
        (tmp_path / "prints").mkdir(exist_ok=True)
        (tmp_path / "prints" / f"frame_{number:06}.png").write_text("of an earlier film")
    pictures = cinema.film(tmp_path / "war.dcrec", [Take("planet", "tick 100"), Take("planet", "tick 200")], tmp_path / "prints", (320, 180), tmp_path)
    assert [picture.read_text() for picture in pictures] == ["picture 1", "picture 2"]


def test_a_film_that_breaks_off_has_no_pictures(camera: Camera, tmp_path: Path) -> None:
    """Somebody has closed the window. What there is belongs to the first takes, and nobody can tell to which."""
    camera.most = 5
    takes = [Take("planet", "tick 100"), Take("city", "hit 1", seconds=4), Take("planet", "end")]
    with pytest.raises(CinemaError, match="The game made 5 pictures instead of 6"):
        cinema.film(tmp_path / "war.dcrec", takes, tmp_path / "prints", (320, 180), tmp_path)


@defect("cinema.py:254-258, 355-357", "the game is started in the folder of the studio. If DEFCON_AI_HOME is a path from where we are, so are those of its script and of that "
                                      "folder, and the game finds neither (launcher.py:543 makes such paths whole)", raises=CinemaError, at="cinema.film(")
def test_our_folder_may_be_named_from_where_we_are(camera: Camera, installation: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEFCON_AI_HOME", "files")
    monkeypatch.setenv("DEFCON_DATA", str(installation))
    assert len(cinema.film(tmp_path / "war.dcrec", [Take("planet", "end")], launcher.home() / "prints", (320, 180))) == 1
    assert cinema.survey(Recording(tmp_path / "war.dcrec", start_tick=16, ticks=416), launcher.home() / "survey").deeds == []


# ---------------------------------------------------------------------------------------------------------------------
# What happened


def test_a_survey_sees_the_whole_match(camera: Camera, tmp_path: Path) -> None:
    """From its first tick to its last, and when it was to within half a step. A long match takes larger steps."""
    camera.happened = [(17, "marker", "defcon", 0.0, 0.0, 5.0), (6000, "marker", "launch", -7.1, 63.3, 0.0), (9001, "Blast", "KillSea", 159.0, 36.0, 0.0),
                       (12008, "marker", "hit", 37.6, 55.8, 15708971.0)]
    war = cinema.survey(Recording(tmp_path / "war.dcrec", start_tick=16, ticks=12016), tmp_path / "work", tmp_path)
    assert [(deed.what, deed.lon, deed.lat, deed.value) for deed in war.deeds] == [
        ("defcon", 0.0, 0.0, 5.0), ("launch", -7.1, 63.3, 0.0), ("sunk", 159.0, 36.0, 0.0), ("hit", 37.6, 55.8, 15708971.0)]
    assert war.step == 8 and all(abs(deed.tick - tick) <= 4 for deed, (tick, *_) in zip(war.deeds, camera.happened))
    assert not list((tmp_path / "work").glob("frame_*.png")), "1,500 pictures of the empty sea are nothing to keep"


@defect("cinema.py:381", "the deeds go through a set, whose order is another one in every run. Of the missiles that rise in the same picture any can be told as the first of "
                         "the war, and the next print of the same match names another")
def test_what_is_in_one_picture_of_a_survey_keeps_its_order(camera: Camera, tmp_path: Path) -> None:
    camera.happened = [(5000, "marker", "launch", float(lon), 50.0, 0.0) for lon in range(-120, 120, 10)]
    war = cinema.survey(Recording(tmp_path / "war.dcrec", start_tick=16, ticks=12016), tmp_path / "work", tmp_path)
    assert [deed.lon for deed in war.deeds] == [float(lon) for lon in range(-120, 120, 10)]


@defect("cinema.py:381", "the set makes one of all deeds that are alike. A silo fires its ten doomsday missiles within ten seconds, all from one place, and a picture of the "
                         "survey holds eight of them: an album tells of 12 missiles in the air where 60 were launched")
def test_every_missile_of_a_silo_counts(camera: Camera, tmp_path: Path) -> None:
    camera.happened = [(1000 + second // 2, "marker", "launch", 10.5, 50.8, 0.0) for second in range(10)]
    assert cinema.survey(Recording(tmp_path / "war.dcrec", start_tick=16, ticks=3016), tmp_path / "work", tmp_path).fullest()[1] == 10


def test_without_a_tape_the_defcon_steps_set_the_clock() -> None:
    """A match that ran at speed 1 up to DEFCON 3, and at 20 from then on. If its time were spread evenly, the war would begin 40 minutes too early in the captions."""
    war = War(Recording(Path("war.dcrec"), start_tick=16, ticks=9856, game_time=6000.0), [Deed(3616, "defcon", 0, 0, 4), Deed(7216, "defcon", 0, 0, 3)])
    assert [war.clock().time(tick) for tick in (16, 3616, 5416, 7216, 7756, 9856)] == [0.0, 360.0, 540.0, 720.0, 1800.0, 6000.0] and war.clock().tick(1800.0) == 7756


def test_a_missile_that_was_shot_down_does_not_fly_any_more() -> None:
    deeds = [Deed(tick, what, 0, 0) for tick, what in ((10, "launch"), (20, "launch"), (30, "launch"), (40, "shotdown"), (41, "shotdown"), (50, "launch"), (60, "launch"))]
    assert War(Recording(Path("war.dcrec")), deeds).fullest() == (30, 3), "five were launched, but there were never more than three at a time"


# ---------------------------------------------------------------------------------------------------------------------
# Whose land, and which side of the earth


def bitmap(width: int, height: int, lit: Callable[[float, float], bool]) -> bytes:
    """A map of a territory as the game has it: 24 bits, the lowest line first, lines filled up to four bytes. It reaches from 100 degrees south to 100 north."""
    lines = []
    for row in range(height):
        line = b"".join((b"\xc8" if lit((column + 0.5) * 360 / width - 180, (row + 0.5) * 200 / height - 100) else b"\x0a") * 3 for column in range(width))
        lines.append(line + bytes(-len(line) % 4))
    body = b"".join(lines)
    return b"BM" + struct.pack("<IHHI", 54 + len(body), 0, 0, 54) + struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(body), 0, 0, 0, 0) + body


def test_the_maps_of_the_game_tell_whose_land_it_is(tmp_path: Path) -> None:
    """Russia ends at 50 degrees north here, and Europe at 30 east. 90 points to a line are 270 bytes, so that every line has two to spare."""
    folder = tmp_path / "data" / "earth"
    folder.mkdir(parents=True)
    (folder / "russia.bmp").write_bytes(bitmap(90, 100, lambda lon, lat: lon > 30 and lat > 50))
    (folder / "southasia.bmp").write_bytes(bitmap(90, 100, lambda lon, lat: lon > 30 and 0 < lat < 50))
    (folder / "europe.bmp").write_bytes(bitmap(90, 100, lambda lon, lat: -20 < lon < 30 and lat > 36))
    (folder / "africa.bmp").write_bytes(b"BM, and then nothing")
    lands = Lands(tmp_path)
    assert [lands.of(lon, lat) for lon, lat in ((37.6, 55.8), (105.0, 53.0), (105.0, 47.0), (77.2, 28.6), (27.0, 53.0), (2.3, 48.9), (179.0, 66.0))] == [
        "russia", "russia", "south_asia", "south_asia", "europe", "europe", "russia"]
    assert lands.of(-30.0, 50.0) == lands.of(105.0, -47.0) == "", "nobody's"
    assert Lands(tmp_path / "nowhere").of(37.6, 55.8) == ""


def test_the_camera_looks_at_one_of_two_wars_and_not_between_them() -> None:
    europe, australia = [(10.0, 50.0), (20.0, 45.0), (0.0, 48.0)], [(145.0, -35.0), (150.0, -30.0)]
    assert distance(*cinema.face([*europe, *australia]), 10.0, 48.0) < 3 and distance(*cinema.face([*europe[:1], *australia]), 147.5, -32.5) < 3


# ---------------------------------------------------------------------------------------------------------------------
# Reading a picture


def test_a_picture_with_few_colours_is_unpacked_as_it_was() -> None:
    """Where several neighbours are equally near, the way to pack a line has an order for them: left, above, corner."""
    dice = random.Random(1)
    colours = {(x, y): (dice.choice((0, 60, 120, 180)), dice.choice((0, 60, 120)), dice.choice((40, 80))) for y in range(20) for x in range(30)}
    _, _, _, body = cinema.pixels(png(30, 20, lambda x, y: colours[x, y], filters=(4,)))
    assert body == b"".join(bytes(colours[x, y]) for y in range(20) for x in range(30))


@defect("cinema.py:488-502", "only the first eight bytes are looked at before the picture is unpacked. One that breaks off (the disk was full) ends the album in a traceback",
        raises=(zlib.error, struct.error))
@pytest.mark.parametrize("there", [20, 100])
def test_a_damaged_picture_is_said_in_one_line(there: int) -> None:
    with pytest.raises(CinemaError):
        cinema.interest(png(64, 36, lambda x, y: (x * 3, y * 5, 40))[:there])
