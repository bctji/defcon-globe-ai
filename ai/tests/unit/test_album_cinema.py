"""The film camera: recordings, scripts, the studio, and what a survey finds. Without the game."""

from __future__ import annotations

import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from defcon_testkit.album_stage import png

from defcon_ai import cinema, launcher
from defcon_ai.cinema import CinemaError, Deed, Place, Take, War
from defcon_ai.tape import Clock, Recording


def text(value: str) -> bytes:
    return bytes([len(value)]) + value.encode("latin-1")


def recording(**changes: object) -> bytes:
    """The head of a recording, as the game writes it."""
    facts: dict[str, object] = {"Format": 1, "Protocol": 4, "Version": "1.6", "Date": "2026-12-25 02:27", "StartTick": 16, "Ticks": 3582, "GameTime": 7081, "Finished": True, "Winner": 0,
                                "Dead": 263523852, "Teams": 2, "Team0Id": 0, "Team0Name": "Europe", "Team0AI": False, "Team0Score": 217, "Team1Id": 1, "Team1Name": "Player 1", "Team1AI": True,
                                "Team1Score": -35, **changes}
    body = b"<" + text("Replay") + bytes([len(facts)])
    for name, value in facts.items():
        body += text(name)
        body += b"\x05" + bytes([value]) if isinstance(value, bool) else b"\x01" + struct.pack("<i", value) if isinstance(value, int) else b"\x04" + text(str(value))
    body += b"\x00>"
    return (b"DEFCONRC" + struct.pack("<II", 4096, len(body)) + body).ljust(4096, b"\0") + b"the orders"


def test_the_head_of_a_recording(tmp_path: Path) -> None:
    file = tmp_path / "war.dcrec"
    file.write_bytes(recording())
    found = Recording.read(file)
    assert (found.date, found.start_tick, found.ticks, found.game_time, found.finished, found.winner, found.dead) == ("2026-12-25 02:27", 16, 3582, 7081.0, True, 0, 263523852)
    assert [(team.name, team.computer, team.score) for team in found.teams] == [("Europe", False, 217), ("Player 1", True, -35)]


@pytest.mark.parametrize("data, why", [(b"", "is not a recorded match"), (b"PNG", "is not a recorded match"), (b"DEFCONRC", "is not a recorded match")])
def test_what_is_no_recording(tmp_path: Path, data: bytes, why: str) -> None:
    file = tmp_path / "x.dcrec"
    file.write_bytes(data)
    with pytest.raises(CinemaError, match=why):
        Recording.read(file)


def test_a_recording_that_breaks_off_tells_what_it_can(tmp_path: Path) -> None:
    file = tmp_path / "x.dcrec"
    file.write_bytes(recording()[:120])
    assert Recording.read(file).date == "2026-12-25 02:27"


def test_a_match_without_a_winner(tmp_path: Path) -> None:
    file = tmp_path / "x.dcrec"
    file.write_bytes(recording(Winner=-1, Finished=False))
    assert Recording.read(file).winner is None


def test_the_recording_of_a_match_is_found_by_its_players(tmp_path: Path) -> None:
    (tmp_path / "a.dcrec").write_bytes(recording())
    (tmp_path / "b.dcrec").write_bytes(recording(Team1Name="Somebody"))
    (tmp_path / "c.dcrec").write_bytes(b"broken")
    found = cinema.recording_of(["Player 1", "Europe"], 0.0, [tmp_path])
    assert found and found.file.name == "a.dcrec"
    assert cinema.recording_of(["Nobody"], 0.0, [tmp_path]) is None
    assert cinema.recording_of(["Player 1", "Europe"], 1e12, [tmp_path]) is None        # Written to before the match began


def test_the_recordings_of_our_own_clients_are_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The launcher has them recorded in a folder of ours when nobody says where."""
    monkeypatch.delenv("DEFCON_REPLAYS", raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    ours = tmp_path / "home" / "replays"
    assert ours not in cinema.archives(), "It is not there yet"
    ours.mkdir(parents=True)
    (ours / "a.dcrec").write_bytes(recording())
    assert ours in cinema.archives()
    found = cinema.recording_of(["Player 1", "Europe"], 0.0)
    assert found and found.file == ours / "a.dcrec"


# ---------------------------------------------------------------------------------------------------------------------
# Scripts


def test_a_take_is_a_line_of_the_script() -> None:
    take = Take("city", "hit 1 +0.8", "hit 1", camera={"azimuth": 135, "distance": 0.2, "title": 'The "end"'}, seconds=4)
    assert take.line() == "shot city at hit 1 +0.8 seconds 4 hit 1 azimuth 135 distance 0.2 title \"The 'end'\""
    assert Take("planet", "end", lon=-30.5, lat=40).line() == "shot planet at end seconds 1 lon -30.500 lat 40.000"


def test_there_is_no_camera_of_that_name() -> None:
    with pytest.raises(CinemaError, match="There is no camera drone. Cameras: planet, orbit"):
        Take("drone", "end").line()


def test_a_script(tmp_path: Path) -> None:
    recording, out = Path("/a b/war.dcrec"), Path("/out")
    lines = cinema.script(recording, [Take("planet", "end")], out, (2560, 1440)).splitlines()
    assert lines == [f'replay "{recording}"', f'output "{out}"', "fps 1", "seed 1", "size 2560 1440", "quit 1", "shot planet at end seconds 1"]


@pytest.mark.parametrize("size", [(8000, 100), (100, 8), (0, 0)])
def test_sizes_that_the_game_refuses(size: tuple[int, int]) -> None:
    with pytest.raises(CinemaError, match="from 16x16 to 7680x4320"):
        cinema.script(Path("x"), [], Path("y"), size)


GAME = '''
import os, re, sys
script = open(os.environ["DEFCON_FILM"], encoding="latin-1").read()
if "refuse" in script:
    print("DEFCON_FILM: This is not a recorded match."); sys.exit()
out = re.search(r'output "(.*)"', script)[1]
seconds = [int(float(s)) for s in re.findall(r"^shot .* seconds (\\S+)", script, re.M)]
for number in range(1, sum(seconds) + 1):
    open(f"{out}/frame_{number:06}.png", "wb").write(str(number).encode())
'''


@pytest.fixture
def game(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A program that behaves like the game with DEFCON_FILM set."""
    file = tmp_path / "game.py"
    file.write_text(GAME)
    monkeypatch.setattr(cinema.launcher, "find_game", lambda explicit=None: [sys.executable, str(file)])
    return tmp_path


def test_the_last_picture_of_a_take_is_the_one_that_counts(game: Path) -> None:
    takes = [Take("planet", "end"), Take("city", "hit 1", seconds=4), Take("planet", "end")]
    pictures = cinema.film(game / "war.dcrec", takes, game / "prints", (320, 180), game)
    assert [picture.read_text() for picture in pictures] == ["1", "5", "6"]


@pytest.mark.skipif(sys.platform == "win32", reason="Wine is what does this")
def test_whoever_stays_behind_does_not_hold_us_up(game: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first program under Wine starts services that inherit its output and stay for a while after it has ended."""
    (game / "game.py").write_text("import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'])\nprint('DEFCON_FILM: Done at once.')\n")
    began = time.monotonic()
    with pytest.raises(CinemaError, match="Done at once"):
        cinema.film(game / "war.dcrec", [Take("planet", "end")], game / "prints", (320, 180), game)
    assert time.monotonic() - began < 6


def test_the_game_says_why_it_cannot(game: Path) -> None:
    with pytest.raises(CinemaError, match="The game cannot make the film: This is not a recorded match."):
        cinema.film(game / "refuse.dcrec", [Take("planet", "end")], game / "prints", (320, 180), game)


# ---------------------------------------------------------------------------------------------------------------------
# The studio


@pytest.fixture
def installation(tmp_path: Path) -> Path:
    data = tmp_path / "game" / "data"
    for name in ("sounds", "ambx", "styles", "earth"):
        (data / name).mkdir(parents=True)
        (data / name / "thing.txt").write_text(name)
    (data / "styles" / "red.txt").write_text("red")
    (data / "sounds.txt").write_text("many sounds")
    (data / "sounds_nosound.txt").write_text("none")
    (data / "prefs_default.txt").write_text("ScreenWidth = 0\nEffectsLevel = 2\nRenderWater = 2\n")
    return tmp_path / "game"


def test_the_studio_has_settings_of_its_own(installation: Path, tmp_path: Path) -> None:
    before = {file: file.read_bytes() for file in installation.rglob("*") if file.is_file()}
    folder = cinema.studio(tmp_path / "studio", sky="1983-09-26 00:15", style="red", source=installation)
    defaults = (folder / "data" / "prefs_default.txt").read_text().splitlines()
    assert "EffectsLevel = 2" not in defaults and "RenderWater = 2" in defaults         # Without that line the pictures for programs have the night in them
    assert "SkyDate = 1983.09.26.00.15" in defaults and "InterfaceStyle = red.txt" in defaults and "ScreenWidth = 640" in defaults
    assert (folder / "preferences.txt").is_file()                                       # Makes the game keep its logs and recordings here
    assert (folder / "data" / "sounds.txt").read_text() == "none" and not (folder / "data" / "sounds").exists()
    assert before == {file: file.read_bytes() for file in installation.rglob("*") if file.is_file()}


def test_the_film_camera_needs_the_effects(installation: Path, tmp_path: Path) -> None:
    folder = cinema.studio(tmp_path / "studio", living=False, source=installation)
    assert "EffectsLevel = 2" in (folder / "data" / "prefs_default.txt").read_text()


def test_a_studio_is_used_again_and_renewed_when_the_game_changes(installation: Path, tmp_path: Path) -> None:
    folder = cinema.studio(tmp_path / "studio", source=installation, sky="1983.09.26")
    marker = folder / "data" / "earth" / "marker"
    marker.write_text("still here")
    cinema.studio(tmp_path / "studio", source=installation)
    assert marker.exists() and "SkyDate" not in (folder / "data" / "prefs_default.txt").read_text()
    new = installation / "data" / "earth" / "new.txt"
    new.write_text("a new map")
    import os
    os.utime(new, (4e9, 4e9))
    cinema.studio(tmp_path / "studio", source=installation)
    assert not marker.exists() and (folder / "data" / "earth" / "new.txt").exists()


def test_a_style_that_the_game_does_not_have(installation: Path, tmp_path: Path) -> None:
    with pytest.raises(CinemaError, match="There is no style pink. Styles: red, thing."):
        cinema.studio(tmp_path / "studio", style="pink", source=installation)


@pytest.mark.parametrize("words, setting", [("1983.09.26.00.15", "1983.09.26.00.15"), ("1962-10-27 21:30", "1962.10.27.21.30"), ("2026.06.21", "2026.06.21.12.00")])
def test_moments_for_the_sky(words: str, setting: str) -> None:
    assert cinema._sky(words) == setting


def test_what_is_no_moment() -> None:
    with pytest.raises(CinemaError, match='"tonight" is not a moment'):
        cinema._sky("tonight")


# ---------------------------------------------------------------------------------------------------------------------
# The survey


def row(frame: int, type: str, event: str, lon: str = "", lat: str = "", value: str = "") -> dict[str, str]:
    return {"frame": str(frame), "type": type, "event": event, "longitude": lon, "latitude": lat, "value": value}


def test_the_notes_of_a_film_become_deeds() -> None:
    rows = [row(1, "cut", "city"), row(20, "marker", "defcon", value="4"), row(93, "marker", "launch", "-7.1", "63.3", "0"), row(101, "marker", "hit", "37.6", "55.8", "15708971"),
            row(60, "Blast", "KillSea", "159.0", "36.0", "0"), row(70, "Object_carrier", "SonarPing", "1", "2", "0")]
    deeds = cinema._deeds(rows, 19, 10)
    assert [(deed.what, deed.tick) for deed in deeds] == [("defcon", 204), ("sunk", 604), ("launch", 934), ("hit", 1014)]
    assert deeds[-1] == Deed(1014, "hit", 37.6, 55.8, 15708971.0)


def test_the_notes_tell_who_fired() -> None:
    """A submarine that fires is noted in the middle of its fleet, a silo on its own spot, and a bomber not at all."""
    rows = [row(95, "Object_sub", "LaunchNuke", "-33.223", "18.958"), row(95, "Object_silo", "LaunchNuke", "7.636", "48.5"), row(95, "marker", "launch", "-36.036", "20.65"),
            row(95, "marker", "launch", "7.819", "48.659"), row(95, "marker", "launch", "10.5", "48.5"), row(96, "marker", "launch", "7.819", "48.659")]
    assert [deed.by for deed in cinema._deeds(rows, 0, 1)] == ["sub", "silo", "bomber", "bomber"]


def test_the_sky_is_fullest_when_most_were_launched_and_have_not_come_down() -> None:
    deeds = [Deed(10, "launch", 0, 0), Deed(20, "launch", 1, 0), Deed(25, "launch", 2, 0), Deed(30, "impact", 0, 0), Deed(30, "hit", 0, 0, 5.0), Deed(40, "launch", 3, 0), Deed(50, "shotdown", 1, 0)]
    assert War(Recording(Path("x")), deeds).fullest() == (25, 3)


def test_the_clock_of_a_recording() -> None:
    clock = Clock([(16, 0.0), (206, 360.0), (926, 1800.0), (3526, 7000.0)])
    assert clock.tick(360.0) == 206 and clock.time(926) == 1800.0
    assert clock.time(1026) == 2000.0 and clock.tick(2000.0) == 1026
    assert clock.tick(-50) <= 16 and clock.time(99999) > 7000


def test_a_clock_knows_that_time_does_not_run_backwards() -> None:
    clock = Clock([(16, 0.0), (100, 200.0), (90, 210.0), (110, 190.0), (200, 400.0)])
    assert [seconds for _, seconds in clock.known] == sorted(seconds for _, seconds in clock.known)


def test_a_clock_that_knows_nothing_runs_all_the_same() -> None:
    assert Clock([]).time(100) == pytest.approx(10.0) and Clock([(5, 0.0)]).tick(0.0) == 5


def test_the_city_of_a_hit_is_the_large_one_nearby() -> None:
    places = [Place("Moscow", "Russia", 37.6, 55.75, 12000000, True), Place("Suburb", "Russia", 37.61, 55.76, 90000, False), Place("Paris", "France", 2.35, 48.85, 10900000, True)]
    assert cinema.nearest(places, 37.614, 55.763) == places[0]
    assert cinema.nearest(places, 20.0, 50.0) is None


def test_the_columns_of_the_city_list(tmp_path: Path) -> None:
    file = tmp_path / "data" / "earth" / "free" / "cities.txt"
    file.parent.mkdir(parents=True)
    file.write_text("Sao Paulo                                Brazil                                   -46.625027    -23.558698   21650000      0\nshort line\n", encoding="latin-1")
    assert cinema.cities(tmp_path) == [Place("Sao Paulo", "Brazil", -46.625027, -23.558698, 21650000, False)]


# ---------------------------------------------------------------------------------------------------------------------
# Looking at a picture without eyes


def test_every_way_to_pack_a_png_is_understood() -> None:
    def colour(x: int, y: int) -> tuple[int, int, int]:
        return x * 7 % 256, y * 11 % 256, (x * y) % 256

    width, height, channels, body = cinema.pixels(png(20, 15, colour, filters=(0, 1, 2, 3, 4)))
    assert (width, height, channels) == (20, 15, 3)
    assert body == b"".join(bytes(colour(x, y)) for y in range(15) for x in range(20))


def test_what_is_no_png() -> None:
    with pytest.raises(CinemaError):
        cinema.pixels(b"GIF89a")


def test_fire_is_more_interesting_than_the_sea() -> None:
    sea = png(64, 36, lambda x, y: (0, 0, 160))
    coast = png(64, 36, lambda x, y: (140, 140, 255) if x == y else (0, 0, 40))
    ships = png(64, 36, lambda x, y: (60, 220, 60) if x % 8 < 2 and y % 8 < 2 else (0, 0, 40))
    fires = png(64, 36, lambda x, y: (255, 140, 30) if x % 16 < 3 and y % 12 < 3 else (0, 0, 40))
    assert cinema.interest(sea) == cinema.interest(coast) == 0
    assert cinema.interest(ships) > 0.2 and cinema.interest(fires) > 0.05
    assert cinema.interest(fires, fire=True) > 0.05 and cinema.interest(ships, fire=True) == 0


def test_the_side_of_the_globe_that_shows_most() -> None:
    lon, lat = cinema.face([(10.0, 50.0), (20.0, 45.0), (0.0, 40.0), (-170.0, -40.0)])
    assert 0 < lon < 20 and 40 < lat < 55
    assert cinema.face([]) == (0.0, 30.0)


@pytest.mark.parametrize("words, name", [("Moscow is hit", "moscow-is-hit"), ("  São Paulo!", "s-o-paulo"), ("???", "picture"), ("x" * 99, "x" * 48)])
def test_names_for_files(words: str, name: str) -> None:
    assert cinema.slug(words) == name


@pytest.mark.parametrize("lon, lat, words", [(3, 56, "the North Sea"), (9, 47, "the Alps"), (140, 32, "the waters off Japan"), (-85, 60, "Hudson Bay"), (10, 51, "Germany"), (-83, 42, "the US Midwest")])
def test_regions_stand_in_a_sentence(lon: float, lat: float, words: str) -> None:
    assert cinema.whereabouts(lon, lat) == words


@pytest.mark.parametrize("game, folder", [(["/games/defcon"], "{data}"), (["wine", "/games/Defcon.exe"], "Z:{data}")])
def test_the_game_is_started_as_the_launcher_does(game: list[str], folder: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Through Wine the folder needs a path as Windows writes it. The script and what is in it do not."""
    seen: list[tuple[list[str], dict[str, str]]] = []

    def run(command: list[str], **options: object) -> SimpleNamespace:
        seen.append((command, options["env"]))              # type: ignore[arg-type]
        return SimpleNamespace(stdout=b"Film: 3 pictures")

    monkeypatch.setattr(launcher, "find_game", lambda: game)
    monkeypatch.setattr(launcher, "windows_path", lambda path, emulator: f"Z:{path}")
    monkeypatch.setattr(launcher, "wine_environment", lambda: {"THROUGH": "wine"})
    monkeypatch.setattr(cinema.subprocess, "run", run)
    cinema.run_script(tmp_path / "script.txt", tmp_path)
    [(command, environment)] = seen
    assert command == [*game, "--data", folder.format(data=tmp_path)] and environment["DEFCON_FILM"] == str(tmp_path / "script.txt")
    assert (environment.get("THROUGH") == "wine") == (game[0] == "wine")


def test_a_path_that_the_game_cannot_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """On a Windows of another language the letters of a user name may not exist."""
    monkeypatch.setattr(cinema, "LETTERS", "cp1252")
    monkeypatch.setattr(cinema, "run_script", lambda *arguments: pytest.fail("the game is not started"))
    folder = tmp_path / "\u041f\u0440\u0438\u043c\u0435\u0440"
    with pytest.raises(CinemaError, match="cannot read a path with .* Take a folder whose name has only plain letters"):
        cinema.film(folder / "war.dcrec", [Take("planet", "end")], folder, (64, 36), tmp_path)
    with pytest.raises(CinemaError, match="quotation mark"):
        cinema.script(Path('a "good" match.dcrec'), [Take("planet", "end")], tmp_path, (64, 36))
    recording = Path("My  matches/war.dcrec")
    assert f'replay "{recording}"' in cinema.script(recording, [Take("planet", "end")], tmp_path, (64, 36)), "a path is not tidied up"
