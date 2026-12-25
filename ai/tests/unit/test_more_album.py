"""The command `defcon-album` once more: what becomes of the pictures, recordings and words that are there already, and of a match that somebody plays while it looks on."""

from __future__ import annotations

import json
import math
import os
import re
import struct
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Sequence

import pytest
from defcon_testkit import defect
from defcon_testkit.album_stage import HITS, PLACES, Stage, hit, png, war
from defcon_testkit.world import Clock

from defcon_ai import album as command
from defcon_ai import cinema, darkroom, launcher, photographer
from defcon_ai.album import main
from defcon_ai.cinema import Deed, Take
from defcon_ai.client import GameClient
from defcon_ai.darkroom import Chronicle, Print, Scene
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import Event, State, Status
from defcon_ai.storybook import Album, Moment, Shot, Side, Voice
from defcon_ai.tape import CinemaError, Recording, Tape

PLAYERS = ("Player 0", "Player 1", "Player 2")          # As the stage calls them
EVENING = datetime(2026, 12, 25, 18, 0, tzinfo=timezone.utc).timestamp()


def recording(file: Path, names: Sequence[str] = PLAYERS, written: float | None = None, **more: Any) -> Path:
    """A file as the game keeps it in its war archive, with nothing in it but its head. The first player is a person. `written`: when the game wrote the last of it."""
    def text(words: str) -> bytes:
        return bytes([len(words)]) + words.encode("latin-1")

    sides = {f"Team{number}{what}": value for number, name in enumerate(names)
             for what, value in (("Id", number), ("Name", name), ("AI", number > 0), ("Score", (99, 137, 3)[number]), ("Dead", 10300000), ("Kills", 7000000))}
    facts = {"Date": "2026-12-25 04:13", "StartTick": 16, "Ticks": 3016, "GameTime": 6000, "Finished": True, "Winner": 1, "Dead": 48800000, "Teams": len(names), **sides, **more}
    head = b"<" + text("Replay") + bytes([len(facts)])
    for name, value in facts.items():
        head += text(name) + (b"\x05" + bytes([value]) if isinstance(value, bool) else b"\x01" + struct.pack("<i", value) if isinstance(value, int) else b"\x04" + text(value))
    file.write_bytes((b"DEFCONRC" + struct.pack("<II", 4096, len(head) + 2) + head + b"\x00>").ljust(4096, b"\x00"))
    if written is not None:
        os.utime(file, (written, written))
    return file


class Client(Stage):
    """The stage as the game client that the command starts or finds. `leaves`: when its player goes, in the middle of the match. `lobby`: the match has not begun yet."""

    def __init__(self, script: Sequence[tuple[float, str, dict[str, Any]]] = (), leaves: float = math.inf, lobby: bool = False, **options: Any) -> None:
        super().__init__(list(script), **options)
        self.leaves, self.lobby, self.name = leaves, lobby, "Tester"
        self.calls: list[str] = []
        self.room: int | None = None
        self.looks, self.timeout = 0, 10.0

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def connect(self) -> None:
        pass

    def close(self) -> None:
        self.calls.append("close")

    def leave(self) -> None:
        self.calls.append("leave")

    def join(self, host: str, port: int | None = None, password: str | None = None) -> None:
        self.calls.append(f"join {host}:{port}")

    def host_game(self, name: str | None = None, password: str | None = None, max_teams: int | None = None, options: dict[str, Any] | None = None) -> int:
        self.room = max_teams
        return 5010

    def options(self) -> list[dict[str, Any]]:
        return []

    def add_ai(self, count: int = 1) -> None:
        pass

    def wait_for_phase(self, *phases: str, timeout: float = 30.0) -> Status:
        self.lobby = self.lobby and "lobby" in phases
        return self.status()

    def status(self) -> Status:
        self.looks += 1
        assert self.looks < 5000, "nobody plays any more, and the command still looks on"
        status = super().status()
        status.name = self.name
        if self.lobby or self.now >= self.leaves:
            status.phase, status.speed = "lobby" if self.lobby else "idle", 0
        return status


class Waiting(Clock):
    """Nobody waits, but something can happen `meanwhile`."""

    def __init__(self) -> None:
        super().__init__()
        self.meanwhile: Callable[[], None] = lambda: None

    def sleep(self, seconds: float) -> None:
        super().sleep(seconds)
        self.meanwhile()


@pytest.fixture(autouse=True)
def clock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Waiting:
    """Nobody else's files are looked at, no game is started, and nobody really waits."""
    for name in ("DEFCON_AI_HOME", "DEFCON_DATA", "WINEPREFIX", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    monkeypatch.setenv("DEFCON_REPLAYS", str(tmp_path / "archive"))
    (tmp_path / "archive").mkdir()
    monkeypatch.setattr(launcher, "find_game", lambda explicit=None: None)
    clock = Waiting()
    monkeypatch.setattr(command, "time", clock)
    monkeypatch.setattr(photographer, "time", Clock())
    monkeypatch.chdir(tmp_path)
    return clock


class Halves(cinema.Lands):
    """The maps of the territories, as far as this file needs them: Russia lies east of Kyiv, and everything else is Europe."""

    def __init__(self) -> None:
        super().__init__(Path("nowhere"))

    def of(self, lon: float, lat: float) -> str:
        return "russia" if lon > 30.5 else "europe"


@pytest.fixture
def printer(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A darkroom without the game. The war of the stage was fought in every recording, with two ships that sank before it, and the prints have one colour."""
    seen = SimpleNamespace(skies=[])

    def examine(recording: Path, work: Path, sides: Any = None, diary: Sequence[Event] = (), holders: Any = None, say: Any = None) -> Chronicle:
        Recording.read(recording)
        deeds = war(HITS, [Deed(500, "sunk", -30.0, 45.0), Deed(505, "sunk", -31.0, 45.5)])
        deeds.tape = Tape([(16, 20.0)])
        return Chronicle(deeds, PLACES, sides, diary, Halves(), holders)

    def develop(recording: Path, scenes: Sequence[Scene], folder: Path, work: Path, size: Any, sky: Any, style: Any, say: Any) -> list[Print]:
        seen.skies.append(sky)
        for number, _ in enumerate(scenes):
            (folder / f"film-{number}.png").write_bytes(png(8, 4))
        return [Print(scene, scene.takes[0], folder / f"film-{number}.png") for number, scene in enumerate(scenes)]

    def series(chronicle: Chronicle, folder: Path, work: Path, sky: Any, style: Any, say: Any) -> list[tuple[float, Path, Take]]:
        folder.mkdir()
        (folder / "0001.png").write_bytes(png(4, 4))
        return [(0.0, folder / "0001.png", Take("planet", "tick 16", lon=10.0, lat=40.0))]

    monkeypatch.setattr(darkroom, "examine", examine)
    monkeypatch.setattr(darkroom, "develop", develop)
    monkeypatch.setattr(darkroom, "series", series)
    return seen


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Callable[..., SimpleNamespace]:
    """These clients are there when the command starts a game, one after the other. In the seat of the first sit rules that do nothing."""
    def start(*clients: Client) -> SimpleNamespace:
        seen = SimpleNamespace(stopped=[])
        free = iter(range(len(clients)))
        monkeypatch.setattr(launcher, "start", lambda *_, **__: SimpleNamespace(port=next(free)))
        monkeypatch.setattr(launcher, "stop", lambda info: seen.stopped.append(info.port))
        monkeypatch.setattr(command, "GameClient", lambda port, **_: clients[port])
        monkeypatch.setattr(cinema, "studio", lambda *_, **__: Path("studio"))
        monkeypatch.setattr(command, "Toolbox", lambda board: board)
        monkeypatch.setattr(command, "Reflexes", lambda tools: SimpleNamespace(run=list))
        monkeypatch.setattr(command, "Autopilot", lambda tools, fierceness: SimpleNamespace(doctrine=Doctrine.of_fierceness(fierceness), step=list, dead_hand_fired=None))
        return seen

    return start


@pytest.fixture
def follow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., tuple[int, Album]]:
    """`defcon-album follow` beside somebody who plays in this client."""
    def run(client: Client, *words: str) -> tuple[int, Album]:
        monkeypatch.setattr(GameClient, "from_environment", lambda address=None, **_: client)
        return main(["follow", "--out", str(tmp_path / "album"), "-q", *words]), Album.load(tmp_path / "album")

    return run


def kinds(album: Album) -> list[str]:
    return [moment.kind for moment in album.moments]


def missing(folder: Path) -> list[str]:
    """Pictures that the page shows and that are not there."""
    return [name for name in re.findall(r'src="([^"]+)"', (folder / "album.html").read_text(encoding="utf-8")) if not (folder / name).is_file()]


# ---------------------------------------------------------------------------------------------------------------------
# Beside somebody who plays


@pytest.mark.parametrize("words, asked", [([], set()), (["--freeze"], {0, 5})])
def test_a_match_that_somebody_plays_keeps_its_speed(words: list[str], asked: set[int], follow: Callable[..., tuple[int, Album]]) -> None:
    """It stands still for a picture only if that was asked for, and goes on as fast as before."""
    client = Client(end=900)
    client.speed = 5
    code, album = follow(client, *words)
    assert code == 0 and kinds(album) == ["opening", "deployment", "end"] and set(client.asked) == asked and client.speed == 5


@pytest.mark.parametrize("words, names", [([], True), (["--no-names"], False)])
def test_every_picture_comes_with_names_too_unless_nobody_wants_them(words: list[str], names: bool, follow: Callable[..., tuple[int, Album]]) -> None:
    _, album = follow(Client(end=400), *words)
    assert any(shot.marks for shot in album.shots()) == names and not all(shot.marks for shot in album.shots())


def test_the_album_is_done_when_the_player_leaves_the_match(follow: Callable[..., tuple[int, Album]]) -> None:
    code, album = follow(Client(leaves=600))
    assert code == 0 and kinds(album) == ["opening", "deployment"] and missing(album.folder) == []


def test_ctrl_c_ends_the_album_with_a_last_picture_and_its_pages(follow: Callable[..., tuple[int, Album]], capsys: pytest.CaptureFixture[str]) -> None:
    class Impatient(Client):
        def state(self, *sections: str) -> State:
            if self.now == 500:
                self.now += self.step
                raise KeyboardInterrupt
            return super().state(*sections)

    code, album = follow(Impatient())
    assert code == 130 and "The album has what was taken until now." in capsys.readouterr().err
    assert kinds(album) == ["opening", "deployment", "end"] and album.moments[-1].caption.startswith("The match was left at 00:08:") and missing(album.folder) == []


@pytest.mark.parametrize("ends", [True, False])
def test_the_recording_is_copied_when_the_game_has_written_all_that_comes(ends: bool, follow: Callable[..., tuple[int, Album]], clock: Waiting, tmp_path: Path) -> None:
    """The file is there while the match runs, and its end comes a moment after it. If the match was left it never comes. The war archive keeps what it has."""
    client, file = Client(end=400), recording(tmp_path / "archive" / "war.dcrec", written=time.time() + 3600, Finished=False)

    def write_the_end() -> None:
        if ends and "close" in client.calls:
            recording(file, written=time.time() + 3600)

    clock.meanwhile = write_the_end
    _, album = follow(client)
    copy = album.folder / album.recording
    assert album.recording and Recording.read(copy).finished == ends
    assert file.is_file() and file.read_bytes() == copy.read_bytes()


@defect("album.py:343", "the speed of the match is read while everybody is still in the lobby, where there is none, and 20 is taken for it. The first picture makes a match that "
                        "begins at speed 5 four times as fast")
def test_a_match_that_was_followed_from_the_lobby_keeps_its_speed(follow: Callable[..., tuple[int, Album]]) -> None:
    client = Client(lobby=True, end=900)
    client.speed = 5
    follow(client, "--freeze")
    assert set(client.asked) == {0, 5} and client.speed == 5


@defect("album.py:53-60, photographer.py:603", "a match that is over is accepted, but its players are only noted while it runs. The album is empty, and the command says so as if all "
                                               "had gone well: 0 moments, 0 pictures")
def test_a_match_that_is_over_is_photographed_as_it_has_ended(follow: Callable[..., tuple[int, Album]]) -> None:
    client = Client([(900, "city_hit", hit("Moscow", 1, 9e6))], end=1000)
    client.now = 1000.0
    _, album = follow(client)
    assert kinds(album) == ["end"] and album.result["dead"] == 9000000


@defect("album.py:224, 339", "the name of the player becomes a part of the path as it is. Tester 1/2 gets an album in a folder in a folder, and on Windows a name with a bar, a star or a "
                             "question mark, which clans like, ends the command in a traceback before the first picture", raises=(AssertionError, OSError))
def test_every_name_of_a_player_makes_a_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = Client(end=100)
    client.name = "|TT| *Tester* 1/2?"
    monkeypatch.setattr(GameClient, "from_environment", lambda address=None, **_: client)
    assert main(["follow", "-q"]) == 0
    [folder] = (tmp_path / "albums").iterdir()
    assert (folder / "album.html").is_file() and not set(folder.name) & set('<>:"/\\|?*')


# ---------------------------------------------------------------------------------------------------------------------
# With a client of its own


def test_whoever_only_wants_to_watch_takes_no_seat(started: Callable[..., SimpleNamespace], capsys: pytest.CaptureFixture[str]) -> None:
    """In the lobby a seat may be free, and then the game makes us a player for whom the others wait. The client is ended, and the seat is free again."""
    client = Client(me=0, lobby=True)
    seen = started(client)
    assert main(["watch", "100.64.0.7"]) == 1 and "The match has a free seat" in capsys.readouterr().err
    assert client.calls == ["join 100.64.0.7:5010", "close"] and seen.stopped == [0] and not client.pictures


def test_the_client_that_watched_is_ended(started: Callable[..., SimpleNamespace], tmp_path: Path) -> None:
    client = Client(me=-1, end=400)
    seen = started(client)
    assert main(["watch", "100.64.0.7:5011", "--out", "album", "-q"]) == 0
    assert client.calls == ["join 100.64.0.7:5011", "leave", "close"] and seen.stopped == [0] and Album.load(tmp_path / "album").seat == "spectator"


def test_whoever_photographs_from_outside_finds_all_seats_taken(started: Callable[..., SimpleNamespace], tmp_path: Path) -> None:
    """Our player and five computers. With one more seat the photographer would be a player, for whom the match waits."""
    player, camera = Client(end=400), Client(me=-1, end=400)
    started(player, camera)
    assert main(["war", "--ai", "5", "--spectator", "--out", "album", "-q"]) == 0
    assert player.room == 6 and camera.pictures and not player.pictures and Album.load(tmp_path / "album").seat == "spectator"


def test_a_match_that_is_opened_at_another_speed_keeps_it(started: Callable[..., SimpleNamespace]) -> None:
    player = Client(end=900)
    started(player)
    assert main(["war", "--speed", "5", "--out", "album", "-q"]) == 0
    assert set(player.asked) == {0, 5} and player.speed == 5


def test_a_match_without_a_recording_has_an_album_too(started: Callable[..., SimpleNamespace], printer: SimpleNamespace, tmp_path: Path) -> None:
    started(Client(end=400))
    assert main(["war", "--out", "album", "-q"]) == 0, "nothing can be printed, and that is no reason to end with an error"
    album = Album.load(tmp_path / "album")
    assert not album.recording and kinds(album)[-1] == "end" and not printer.skies


@pytest.mark.parametrize("trouble", [KeyboardInterrupt(), CinemaError("The game did not finish the film within 1200 seconds.")])
@defect("album.py:290-298", "that the recording is in the album is written down only after the prints. Whoever stops those, or whose game cannot make them, has match.dcrec in the "
                            "folder, and hears from `defcon-album print ALBUM` that the album has no recording")
def test_prints_that_did_not_come_can_be_made_later(trouble: BaseException, started: Callable[..., SimpleNamespace], printer: SimpleNamespace, tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: Any) -> Chronicle:
        raise trouble

    started(Client(end=400))
    recording(tmp_path / "archive" / "war.dcrec", written=time.time() + 3600)
    with monkeypatch.context() as today:
        today.setattr(darkroom, "examine", broken)
        assert main(["war", "--out", "album", "-q"]) != 0
    assert (tmp_path / "album" / "match.dcrec").is_file()
    assert main(["print", "album", "-q"]) == 0


@defect("album.py:79", "an order that is what the rules would do anyway is no change for them, and is not written down. The album then tells neither the order nor anything that was "
                       "done under it, although --order promises both")
def test_an_order_that_changes_nothing_is_told_all_the_same(started: Callable[..., SimpleNamespace], tmp_path: Path) -> None:
    started(Client(end=100))
    assert main(["war", "--order", "release=at_once", "--no-prints", "--out", "album", "-q"]) == 0
    book = tmp_path / "album" / command.LOGBOOK
    assert book.is_file() and "order" in [json.loads(line)["kind"] for line in book.read_text(encoding="utf-8").splitlines()]


# ---------------------------------------------------------------------------------------------------------------------
# Printing again


@pytest.fixture
def album(tmp_path: Path) -> Album:
    """Photographed from a seat, printed once, and with chapters that somebody has written into it."""
    folder = tmp_path / "album"
    folder.mkdir()
    recording(folder / "match.dcrec")
    sides = [Side(0, "Tester", ["europe"], "red", "me"), Side(1, "Player 1", ["russia"], "green", "cpu")]
    album = Album(folder, "The war", sky="1983.09.26.00.15", recording="match.dcrec", sides=sides)
    album.moments = [Moment("fight", "The fight", "Ships fight.", 900.0, 3, -30.0, 45.0, "the North Atlantic", shots=[Shot("fight.png", 900.0, "00:15:00", 3, view="globe")]),
                     Moment("hit", "Moscow is hit", "10 million people die.", 1990.0, 1, 37.6, 55.8, "Moscow",
                            shots=[Shot("moscow.png", 1990.0, "00:33:10", 1, view="globe"), Shot("old-print.png", 1968.0, "00:32:48", 1, "film")])]
    album.parts = [[0.0, "How it began"], [1800.0, "How it ended"]]
    album.curve = [{"time": when, "sides": [{"id": 0, "people": people}]} for when, people in ((0, 1e8), (3000, 6.1e7))]
    for shot in album.shots():
        (folder / shot.file).write_bytes(png(4, 4))
    album.finish()
    return album


def test_new_prints_take_the_place_of_old_prints_and_of_nothing_else(album: Album, printer: SimpleNamespace) -> None:
    """What was photographed, read and written while the match ran cannot be had again."""
    assert main(["print", str(album.folder), "-q"]) == 0
    again = Album.load(album.folder)
    assert {shot.file for shot in again.shots() if shot.camera == "seat"} == {"fight.png", "moscow.png"} and (album.folder / "moscow.png").read_bytes() == png(4, 4)
    assert not (album.folder / "old-print.png").exists() and any(shot.camera == "film" for shot in again.shots()) and missing(album.folder) == []
    assert again.parts == [[0.0, "How it began"], [1800.0, "How it ended"]] and "How it ended" in (album.folder / "album.html").read_text(encoding="utf-8")
    assert again.curve == album.curve, "the numbers that the seat has read are better than an estimate from the recording"


def test_a_print_hangs_where_it_belongs(album: Album, printer: SimpleNamespace) -> None:
    """Beside the pictures of the same event, at the DEFCON level of its time, and under the sky that the page names."""
    assert main(["print", str(album.folder), "-q"]) == 0
    again = Album.load(album.folder)
    [moscow] = [moment for moment in again.moments if "Moscow" in moment.title]
    assert moscow.kind == "hit" and [shot.camera for shot in moscow.shots] == ["seat", "film"]
    levels = {moment.kind: {shot.defcon for shot in moment.shots} for moment in again.moments}
    assert levels["film-peace"] == {5} and levels["fight"] == {3} and levels["film-launch"] == levels["film-hit"] == levels["film-end"] == {1}
    assert printer.skies == ["1983.09.26.00.15"]


@defect("album.py:110", "the old prints are deleted before anybody has tried to make new ones. If the game is not found, the style is misspelt or the size too large, they are gone, "
                        "there are none in their place, and album.html shows broken pictures")
def test_old_prints_stay_until_there_are_new_ones(album: Album) -> None:
    assert main(["print", str(album.folder), "-q"]) == 1, "there is no game here"
    assert (album.folder / "old-print.png").is_file() and missing(album.folder) == []


@defect("storybook.py:275-282", "`tidy` looks only at the pictures of the photographer. Whoever has deleted one that the model was shown hears `All pictures are there`, and the page "
                                "has a broken picture")
def test_a_picture_that_the_model_was_shown_can_be_thrown_away_too(album: Album) -> None:
    (album.folder / "seen").mkdir()
    (album.folder / "seen" / "0001.png").write_bytes(png(4, 4))
    album.voices = [Voice(1900.0, "We wait.", "Tester", "consult", "Consultation 1", picture="seen/0001.png")]
    album.finish()
    (album.folder / "seen" / "0001.png").unlink()
    assert main(["page", str(album.folder)]) == 0 and missing(album.folder) == []


# ---------------------------------------------------------------------------------------------------------------------
# From a recording, and from what was written down beside it


def test_who_has_played_and_what_it_has_cost(printer: SimpleNamespace, tmp_path: Path) -> None:
    """The game has counted all the dead. Adding up what the sides have killed leaves some out."""
    assert main(["print", str(recording(tmp_path / "war.dcrec", ["Tester", "Player 1", "Player 2"])), "--out", "album", "-q"]) == 0
    album, page = Album.load(tmp_path / "album"), (tmp_path / "album" / "album.html").read_text(encoding="utf-8")
    assert [(side.name, side.kind) for side in album.sides] == [("Tester", "human"), ("Player 1", "cpu"), ("Player 2", "cpu")]
    assert album.result["dead"] == 48800000 and "<b>49 million</b>people died" in page


def lines(at: str, order: str, names: Sequence[str] = PLAYERS, **more: Any) -> str:
    """A match in a logbook: who has played when, and one order."""
    match = {"kind": "match", "time": 1.0, "at": at, "me": "t0", "teams": {f"t{number}": name for number, name in enumerate(names)}, "orders": {}, **more}
    given = {"kind": "order", "time": 9.0, "number": 1, "by": "person", "words": {"release": order}, "orders": {"release": "hold"}}
    return "".join(json.dumps(line) + "\n" for line in (match, given))


def orders(folder: Path) -> list[str]:
    return [voice.text for voice in Album.load(folder).voices if voice.kind == "order"]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="Windows has one time zone for all programs")
def test_a_logbook_is_enough_wherever_one_lives(printer: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its hour is that of Greenwich, and the file times are too. The journal of the model lies beside it. A picture of the journal that is gone leaves no hole in the page."""
    recording(tmp_path / "archive" / "war.dcrec", written=EVENING + 1800)
    (tmp_path / "20261225-Tester-logbook.jsonl").write_text(lines("2026-12-25T18:00:00Z", "Not yet."), encoding="utf-8")
    asked = [{"t": 0, "kind": "start", "name": "Tester"}, {"t": 9, "time": 0, "kind": "reply", "text": "We wait."}]
    asked.insert(1, {"t": 1, "time": 0, "kind": "saw", "text": "WHY YOU ARE ASKED: The match begins.", "pictures": [{"file": "/elsewhere/0001.png"}]})
    (tmp_path / "20261225-Tester.jsonl").write_text("".join(json.dumps(line) + "\n" for line in asked), encoding="utf-8")
    try:
        with monkeypatch.context() as there:
            there.setenv("TZ", "EST5")
            time.tzset()
            assert main(["print", "20261225-Tester-logbook.jsonl", "--out", "album", "-q"]) == 0
    finally:
        time.tzset()
    [voice] = [voice for voice in Album.load(tmp_path / "album").voices if voice.kind == "consult"]
    assert orders(tmp_path / "album") == ["Not yet."] and voice.text == "We wait." and voice.asked == "The match begins."
    assert voice.picture == "" and missing(tmp_path / "album") == []


@defect("album.py:389, 435", "a seat writes all its matches into one logbook, and only the last of them is read. A recording of an earlier one is told with the orders of a match that "
                             "others have played")
def test_a_recording_is_told_with_the_orders_of_its_own_match(printer: SimpleNamespace, tmp_path: Path) -> None:
    file = recording(tmp_path / "war.dcrec", Date="2026-12-25 18:00", written=EVENING + 1800)
    book = lines("2026-12-25T18:00:00Z", "Not yet.") + lines("2026-12-26T18:00:00Z", "At once.", ["Player 0", "Guest"])
    (tmp_path / "logbook-5030.jsonl").write_text(book, encoding="utf-8")
    assert main(["print", str(file), "--log", "logbook-5030.jsonl", "--out", "album", "-q"]) == 0
    assert orders(tmp_path / "album") == ["Not yet."]


@defect("album.py:376-383", "in the journal of an album the pictures are called seen/0001.png, and are looked for beside the album's own folder. They are not found, and the journal is "
                            "written anew without them. In the folder itself the copy has the same place as the original, and that is a SameFileError", raises=(AssertionError, OSError), at=("command.JOURNAL", "voice.picture"))
@pytest.mark.parametrize("folder", [".", "album"])
def test_the_journal_of_an_album_can_be_named_again(folder: str, printer: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "0001.png").write_bytes(png(4, 4))
    asked = [{"t": 1, "time": 0, "kind": "saw", "text": "", "pictures": [{"file": "0001.png"}]}, {"t": 9, "time": 0, "kind": "reply", "text": "We wait."}]
    (tmp_path / "journal.jsonl").write_text("".join(json.dumps(line) + "\n" for line in asked), encoding="utf-8")
    assert main(["print", str(recording(tmp_path / "war.dcrec")), "--journal", "journal.jsonl", "--out", "album", "-q"]) == 0
    if folder == ".":
        monkeypatch.chdir(tmp_path / "album")
    assert main(["print", folder, "--journal", f"{folder}/{command.JOURNAL}", "-q"]) == 0
    assert [voice.picture for voice in Album.load(tmp_path / "album").voices] == ["seen/0001.png"]


@pytest.mark.parametrize("land", ["T1=africa", "1=africa", "t7=africa"])
@defect("album.py:393", "what does not begin with a small t, and a side that has not played, is passed over without a word. The captions then speak of Player 1, and nobody says "
                        "why")
def test_a_land_for_nobody_is_not_passed_over(land: str, printer: SimpleNamespace, tmp_path: Path) -> None:
    code = main(["print", str(recording(tmp_path / "war.dcrec")), "--land", land, "--out", "album", "-q"])
    assert code == 1 or Album.load(tmp_path / "album").sides[1].title == "Africa"


# ---------------------------------------------------------------------------------------------------------------------
# Folders and files


def full(stage: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    """The disk is full from the fifth minute on."""
    write = Path.write_bytes

    def write_bytes(self: Path, data: bytes) -> int:
        if stage.now > 300:
            raise OSError(28, "No space left on device", str(self))
        return write(self, data)

    monkeypatch.setattr(Path, "write_bytes", write_bytes)


@pytest.mark.parametrize("case", ["a file has that name", "the recording is there already", "the disk is full"])
@defect("album.py:466-487", "only errors of the game are caught. What the disk refuses ends in a traceback: at once if --out is a file or has the recording in it, and in the middle of a "
                            "match if the disk is full", raises=OSError, at="code = main(")
def test_what_cannot_be_written_is_said_in_one_line(case: str, printer: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    file = recording(tmp_path / "match.dcrec")
    words = {"a file has that name": ["print", str(file), "--out", str(file)], "the recording is there already": ["print", str(file), "--out", str(tmp_path)],
             "the disk is full": ["follow", "--out", "album"]}[case]
    client = Client(end=900)
    monkeypatch.setattr(GameClient, "from_environment", lambda address=None, **_: client)
    if case == "the disk is full":
        full(client, monkeypatch)
    code = main([*words, "-q"])
    assert code == 0 and case == "the recording is there already" or code == 1 and capsys.readouterr().err.startswith("defcon-album: ")


@defect("album.py:224-227", "the name of a folder has only minutes in it, and whether it is taken is seen by its album.json, which comes with the first picture. Two matches that a script "
                            "begins in the same minute share one folder, and each writes over what the other has noted")
def test_two_matches_of_the_same_minute_have_two_albums(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Waiting) -> None:
    second = Client(end=100)

    class First(Client):
        def state(self, *sections: str) -> State:
            if not second.looks:
                assert main(["follow", "-q"]) == 0
            return super().state(*sections)

    clients = iter([First(end=100), second])
    monkeypatch.setattr(clock, "strftime", lambda form: time.strftime(form, time.gmtime(EVENING)), raising=False)
    monkeypatch.setattr(GameClient, "from_environment", lambda address=None, **_: next(clients))
    assert main(["follow", "-q"]) == 0
    assert len(list((tmp_path / "albums").iterdir())) == 2


def test_the_list_says_who_has_won_and_which_matches_broke_off(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    whole = recording(tmp_path / "archive" / "a.dcrec", ["Tester", "Player 1", "Player 2"], written=EVENING + 1800)
    broken = recording(tmp_path / "archive" / "b.dcrec", ["Tester", "Player 1"], written=EVENING, Date="2026-12-24 20:00", GameTime=1830, Finished=False, Winner=-1, Dead=850000)
    assert main(["list"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "2026-12-25 04:13  01:40:00  48.8 million dead  Player 1 (computer) 137, Tester 99, Player 2 (computer) 3", f"    {whole}",
        "2026-12-24 20:00  00:30:30  850,000 dead  Player 1 (computer) 137, Tester 99  not finished", f"    {broken}"]
