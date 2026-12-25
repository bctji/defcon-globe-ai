"""The command `defcon-album`, with stand-ins for the game."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Sequence

import pytest
from defcon_testkit.album_stage import HITS, PLACES, Stage, png, war

from defcon_ai import album as command
from defcon_ai import cinema, darkroom, launcher, session
from defcon_ai.album import main
from defcon_ai.board import Board
from defcon_ai.darkroom import Chronicle, Print, Scene
from defcon_ai.doctrine import Doctrine
from defcon_ai.logbook import Logbook
from defcon_ai.models import Event
from defcon_ai.storybook import Album, Moment, Shot
from defcon_ai.tape import RecordedTeam, Recording, Said, Tape

LOG = [{"kind": "match", "time": 9.0, "me": "t0", "teams": {}, "orders": {}, "lands": {"t0": ["europe"], "t2": ["africa"]}},
       {"kind": "order", "time": 9.0, "number": 1, "by": "person", "words": {"release": "Nuclear weapons: not until this order is changed."}, "orders": {"release": "hold"}},
       {"kind": "act", "time": 15.0, "text": "Placed 2 silo: u6 Germany 48N 8E, u8 France 44N 1E."}]


@pytest.fixture
def recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A recording that needs no game: its head, its tape, and a darkroom that prints one-coloured pictures."""
    file = tmp_path / "2026-12-25_041352.dcrec"
    file.write_bytes(b"a recording")
    teams = [RecordedTeam(0, "Tester", False, 99, 10300000), RecordedTeam(1, "Player 1", True, 137), RecordedTeam(2, "Player 2", True, 3)]
    head = Recording(file, "2026-12-25 04:13", "", 16, 3016, 6000.0, True, 1, 48800000, teams)
    tape = Tape([(16, 20.0)], [Said(900, 0, "Good morning."), Said(1200, 1, "Is it?")], {0: ["europe"]})
    monkeypatch.setattr(Recording, "read", classmethod(lambda cls, path: head))
    monkeypatch.setattr(Tape, "read", classmethod(lambda cls, recording: tape))

    def examine(recording: Path, work: Path, sides: Any = None, diary: Sequence[Event] = (), holders: Any = None, say: Any = None) -> Chronicle:
        deeds = war(HITS)
        deeds.tape = tape
        return Chronicle(deeds, PLACES, sides, diary, holders=holders)

    def develop(recording: Path, scenes: Sequence[Scene], folder: Path, work: Path, size: Any, sky: Any, style: Any, say: Any) -> list[Print]:
        prints = []
        for number, scene in enumerate(scenes):
            (folder / f"film-{number}.png").write_bytes(png(8, 4))
            prints.append(Print(scene, scene.takes[0], folder / f"film-{number}.png"))
        return prints

    def film(recording: Path, takes: Sequence[Any], folder: Path, size: Any, data: Path) -> list[Path]:
        folder.mkdir(parents=True, exist_ok=True)
        for number in range(len(takes)):
            (folder / f"{number}.png").write_bytes(png(16, 9))
        return [folder / f"{number}.png" for number in range(len(takes))]

    monkeypatch.setattr(darkroom, "examine", examine)
    monkeypatch.setattr(darkroom, "develop", develop)
    monkeypatch.setattr(cinema, "film", film)
    monkeypatch.setattr(cinema, "studio", lambda *_, **__: tmp_path / "studio")
    return file


def test_an_album_from_a_recording(recorded: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "album"
    assert main(["print", str(recorded), "--out", str(out), "--land", "t1=north_america", "--scenes", "12", "--title", "What a day", "-q"]) == 0
    album = Album.load(out)
    assert album.title == "What a day" and [side.title for side in album.sides] == ["Europe", "North America", "Player 2"] and [side.colour for side in album.sides] == ["red", "green", "blue"]
    assert album.result["winner"] == 1 and album.result["scores"] == {"0": 99, "1": 137, "2": 3}
    assert [(voice.by, voice.text) for voice in album.voices] == [("Tester, to everybody", "Good morning."), ("North America, to everybody", "Is it?")], "a name that the game has given says less than the land"
    assert len(album.diary) == len(HITS) and all(event.event == "city_hit" for event in album.diary), "nobody watched it, so the film tells what happened"
    assert "Good morning." in (out / "album.html").read_text(encoding="utf-8") and (out / "match.dcrec").read_bytes() == b"a recording"
    assert len(album.rhythm) == 51 and album.rhythm[-1].clock == "01:40:00" and (out / "timelapse" / "0051.png").is_file(), "and it takes the steady series, too"
    assert len({(shot.lon, shot.lat) for shot in album.rhythm}) == 1 and [shot.defcon for shot in album.rhythm[:8]] == [5, 5, 5, 4, 4, 4, 3, 3]
    assert str(out / "album.html") in capsys.readouterr().out


def test_the_orders_of_a_logbook_are_the_story(recorded: Path, tmp_path: Path) -> None:
    log, out = tmp_path / "logbook-5151.jsonl", tmp_path / "album"
    log.write_text("".join(json.dumps(line) + "\n" for line in LOG), encoding="utf-8")
    assert main(["print", str(recorded), "--out", str(out), "--log", str(log), "-q"]) == 0
    album = Album.load(out)
    assert [voice.title for voice in album.voices if voice.kind == "order"] == ["Order 1"] and [side.title for side in album.sides] == ["Europe", "Player 1", "Africa"]
    assert "film-order" in [moment.kind for moment in album.moments] and (out / command.LOGBOOK).is_file()
    said = len(album.voices)
    assert main(["print", str(out), "-q"]) == 0
    assert len(Album.load(out).voices) == said, "however often it is printed, everything is said once"


def test_a_logbook_finds_its_recording(recorded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(cinema, "recording_of", lambda names, since, folders=None: asked.append((names, since, folders)) or (Recording.read(recorded) if folders else None))
    line = {**LOG[0], "at": "2026-12-25T04:13:52Z", "teams": {"t0": "Tester", "t1": "Player 1"}, "replays": str(tmp_path)}
    log = tmp_path / "logbook-5152.jsonl"
    log.write_text("".join(json.dumps(entry) + "\n" for entry in [line, *LOG[1:]]), encoding="utf-8")
    assert main(["print", str(log), "--out", str(tmp_path / "album"), "-q"]) == 0
    assert asked == [(["Tester", "Player 1"], 1798172032.0, [tmp_path])] and [voice.title for voice in Album.load(tmp_path / "album").voices if voice.kind == "order"] == ["Order 1"]
    log.write_text(json.dumps({**line, "replays": None}) + "\n", encoding="utf-8")
    assert main(["print", str(log), "--out", str(tmp_path / "other"), "-q"]) == 1 and "defcon-album print FILE.dcrec --log" in capsys.readouterr().err


def test_the_journal_of_a_model(recorded: Path, tmp_path: Path) -> None:
    """Its pictures come into the album, wherever the journal says they are: it may have been written on another computer."""
    lines = [{"t": 0, "kind": "start", "name": "Perimeter"}, {"t": 1, "time": 0, "kind": "saw", "text": "WHY YOU ARE ASKED: The match begins.", "pictures": [{"file": "/there/0001-000000.png"}]},
             {"t": 9, "time": 0, "kind": "reply", "text": '{"why": "We wait."}'}, {"t": 10, "time": 0, "kind": "usage", "line": "2k"}]
    journal, out = tmp_path / "20261225-Qwen.jsonl", tmp_path / "album"
    journal.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    (tmp_path / "20261225-Qwen-pictures").mkdir()
    (tmp_path / "20261225-Qwen-pictures" / "0001-000000.png").write_bytes(png(6, 3))
    assert main(["print", str(recorded), "--out", str(out), "--journal", str(journal), "-q"]) == 0
    [asked] = [voice for voice in Album.load(out).voices if voice.kind == "consult"]
    assert asked.text == "We wait." and asked.picture == "seen/0001-000000.png" and (out / asked.picture).read_bytes() == png(6, 3)
    assert main(["print", str(recorded), "--out", str(tmp_path / "other"), "--journal", str(recorded), "-q"]) == 1, "a file that is no journal"


def test_a_picture_that_was_deleted_is_forgotten(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    album = Album(tmp_path, "War")
    album.moments = [Moment("hit", f"{name} is hit", "", when, 1, shots=[Shot(f"{name}.png")]) for name, when in (("Moscow", 2000.0), ("Paris", 2100.0))]
    for name in ("Moscow", "Paris"):
        (tmp_path / f"{name}.png").write_bytes(png(4, 4))
    album.finish()
    (tmp_path / "Paris.png").unlink()
    assert main(["page", str(tmp_path)]) == 0
    assert "1 picture left out." in capsys.readouterr().err and "Paris" not in (tmp_path / "album.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("words, why", [
    (["page", "nowhere"], "There is no album in nowhere"), (["war", "--order", "release"], "--order release is not NAME=VALUE."), (["war", "--order", "release=perhaps"], "release"),
    (["war", "--option", "Speed"], "--option Speed is not NAME=VALUE."), (["war", "--territory", "atlantis"], 'There is no territory "atlantis"'), (["print", "nothing.dcrec"], "Cannot read nothing.dcrec")])
def test_what_is_wrong_is_said_in_one_line(words: list[str], why: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(launcher, "start", lambda *_, **__: pytest.fail("no game is started for that"))
    assert main(words) == 1
    error = capsys.readouterr().err
    assert error.startswith("defcon-album: ") and why in error and "Traceback" not in error


def test_sizes(capsys: pytest.CaptureFixture[str]) -> None:
    assert command.build_parser().parse_args(["print", "x", "--size", "3840x2160"]).size == (3840, 2160)
    with pytest.raises(SystemExit):
        main(["print", "x", "--size", "large"])
    assert "large" in capsys.readouterr().err


class Rules:
    """The built-in player, who gives himself other orders in the third step: the dead hand."""

    def __init__(self, tools: Any, fierceness: float = 0.5) -> None:
        self.doctrine, self.steps = Doctrine(), 0
        self.dead_hand_fired: float | None = None

    def step(self) -> list[str]:
        self.steps += 1
        if self.steps == 3:
            self.doctrine, self.dead_hand_fired = self.doctrine.changed({"release": "at_once"}), 100.0
            return ["DEAD HAND: nothing heard from the commander.", "80 missiles ordered."]
        return ["f0 sails to the Sargasso Sea."] if self.steps == 1 else []


@pytest.fixture
def rules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(command, "Autopilot", Rules)
    monkeypatch.setattr(command, "Reflexes", lambda tools: SimpleNamespace(run=lambda: []))
    monkeypatch.setattr(command, "Toolbox", lambda board: board)


def test_the_logbook_of_a_match_that_the_album_leads(tmp_path: Path, rules: None) -> None:
    seat = Board(Stage([]))         # type: ignore[arg-type]
    play = command._pilot(seat, 0.5, False, Doctrine().changed({"release": "hold", "dead_hand": "armed"}), Logbook(tmp_path / command.LOGBOOK))
    for _ in range(5):
        play()
    lines = [json.loads(line) for line in (tmp_path / command.LOGBOOK).read_text(encoding="utf-8").splitlines()]
    assert [line["kind"] for line in lines] == ["match", "order", "act", "order", "dead_hand", "act"]
    assert [(line["by"], line["changed"]) for line in lines if line["kind"] == "order"] == [
        ("commander", {"release": "hold", "dead_hand": "armed"}), ("dead hand", {"release": "at_once"})]


def test_a_war_from_its_beginning_to_its_album(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rules: None) -> None:
    """Everything in one go: the client is started and stopped, the recording is copied, the prints are made."""
    calls: list[str] = []
    stage = Stage([(360, "defcon", {"level": 4}), (1800, "defcon", {"level": 1})], end=2000)
    stage.__dict__.update(connect=lambda: calls.append("connect"), close=lambda: calls.append("close"), leave=lambda: calls.append("leave"),
                          wait_for_phase=lambda *phases, timeout=0.0: stage.status())

    def start(name: str, port: int | None = None, data: str | None = None, extra: Sequence[str] = (), eyes: bool | None = None) -> SimpleNamespace:
        calls.append(f"start {name} {port} {list(extra)} eyes={eyes}")
        return SimpleNamespace(port=5133)

    monkeypatch.setattr(command, "GameClient", lambda **_: stage)
    monkeypatch.setattr(launcher, "start", start)
    monkeypatch.setattr(launcher, "stop", lambda info: calls.append("stop"))
    monkeypatch.setattr(cinema, "studio", lambda *_, **__: tmp_path / "studio")
    monkeypatch.setattr(session, "host", lambda *arguments: (stage.status(), 5137))
    monkeypatch.setattr(session, "enter_lobby", lambda *arguments: [])
    monkeypatch.setattr(command.time, "sleep", lambda seconds: None)
    file = tmp_path / "war.dcrec"
    file.write_bytes(b"a recording")
    monkeypatch.setattr(cinema, "recording_of", lambda names, since: Recording(file, finished=True) if names == ["Player 0", "Player 1", "Player 2"] else None)
    monkeypatch.setattr(command, "develop", lambda album, arguments, say: calls.append(f"develop {album.recording}"))
    out = tmp_path / "album"
    assert main(["war", "--out", str(out), "--port", "5133", "--match-port", "5137", "--order", "release=hold", "-q"]) == 0
    assert calls == ["start Europe 5133 ['--port', '5137'] eyes=True", "connect", "leave", "close", "stop", "develop match.dcrec"]
    album = Album.load(out)
    assert [moment.kind for moment in album.moments] == ["opening", "deployment", "defcon", "countdown", "defcon", "end"] and album.recording == "match.dcrec"
    assert (out / "match.dcrec").read_bytes() == b"a recording" and (out / command.LOGBOOK).is_file() and stage.speed == 20


def test_a_folder_with_an_album_is_not_written_over(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    Album(tmp_path, "War").finish()
    assert main(["war", "--out", str(tmp_path)]) == 1 and "There is an album in" in capsys.readouterr().err
