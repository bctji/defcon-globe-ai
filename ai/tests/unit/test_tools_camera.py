"""The camera of the tool `look`: a player's words become places for it, and where it cannot film the globe from straight above answers. The game does not run here, so nothing is filmed."""

from __future__ import annotations

import base64
import time
from pathlib import Path
from typing import Any, Sequence

import pytest

from defcon_ai import cinema
from defcon_ai.board import Board
from defcon_ai.cinema import CinemaError, Glance, Vantage
from defcon_ai.cockpit import Cockpit
from defcon_ai.models import City, Fleet, Me, Missile, Picture, Seat, State, Status, Team
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure

RECORDING = Path(__file__).parent / "data" / "2026-12-25_042245.dcrec"
CITIES = [City(id=100013, name="Lisbon", team=0, lon=-9.14, lat=38.72, population=2_800_000), City(id=100014, name="Paris", team=0, lon=2.35, lat=48.85, population=11_900_000),
          City(id=100025, name="New York", team=1, lon=-74.0, lat=40.7, population=18_000_000)]


class Game:
    port = 5030

    def __init__(self) -> None:
        self.flying: list[Missile] = []
        self.asked: list[tuple[Any, ...]] = []

    def status(self) -> Status:
        return Status(phase="playing", team=0, defcon=1, speed=1, time=2000.0, teams=[Seat(id=0, name="Tester", kind="me", alliance=0), Seat(id=1, name="Player 1", kind="cpu", alliance=1)])

    def state(self, *_: str) -> State:
        return State(time=2000.0, defcon=1, me=Me(team=0), teams=[Team(id=1, name="Player 1", kind="cpu")], cities=CITIES, fleets=[Fleet(id=2, lon=-12.0, lat=40.0)], nukes=self.flying)

    def events(self, *_: Any, **__: Any) -> tuple[list[Any], int]:
        return [], 0

    def screenshot(self, view: str, lon: float | None, lat: float | None, *_: Any) -> Picture:
        self.asked.append((view, lon, lat))
        return Picture(width=64, height=36, data=base64.b64encode(b"globe").decode(), view=view, lon=lon or 0.0, lat=lat or 0.0)


class Films:
    """Stands for the film camera. It keeps what it was asked for."""

    def __init__(self) -> None:
        self.stood: list[Vantage] = []
        self.known: list[tuple[str, float, float, float]] = []
        self.fails: str | None = None

    def __call__(self, recording: Path, seat: int | None, views: Sequence[Any], known: Any = (), **_: Any) -> list[Glance]:
        assert recording == RECORDING and seat == 0
        if self.fails:
            raise CinemaError(self.fails)
        self.stood, self.known = [view if isinstance(view, Vantage) else view(1980.0) for view in views], list(known)
        return [Glance(b"picture %d" % number, 1980.0, view.says(), 6.0) for number, view in enumerate(self.stood)]


@pytest.fixture
def films(monkeypatch: pytest.MonkeyPatch) -> Films:
    films = Films()
    asked: list[Any] = []
    monkeypatch.setattr(cinema, "glance", films)
    monkeypatch.setattr(cinema, "recording_of", lambda names, since: asked.append((names, since)) or cinema.Recording.read(RECORDING) if sorted(names) == ["Player 1", "Tester"] else None)
    monkeypatch.setattr(cinema, "glance_cost", lambda _: 6.0)
    return films


@pytest.fixture
def seat() -> tuple[Toolbox, Game]:
    game = Game()
    return Toolbox(Board(game)), game                                   # type: ignore[arg-type]


def test_a_player_stands_where_he_wants(seat: tuple[Toolbox, Game], films: Films) -> None:
    tools, _ = seat
    outcome = tools.look(view="camera", stand="Paris", at="New York", height="aircraft")
    (view,) = films.stood
    assert (view.lon, view.lat, view.km) == (2.35, 48.85, 250.0) and view.goal and view.goal[0] == "New York" and 290 < view.heading < 295
    assert [picture.image for picture in outcome.pictures] == [b"picture 0"] and outcome.pictures[0].media_type == "image/png"
    assert outcome.text.startswith("250 km above Paris, looking west-north-west towards New York") and "This is how it was 20 s of the match ago. It shows what your seat sees and nothing more. Colours: red you; green t1 Player 1." in outcome.text
    assert ("your fleet f2", -12.0, 40.0, 4e6) in films.known and ("New York", -74.0, 40.7, 18e6) in films.known


def test_the_camera_moves_from_where_it_stood(seat: tuple[Toolbox, Game], films: Films) -> None:
    """"Pan, zoom, tilt, and use the arrow keys and kind of navigate the actual fully 3D globe"."""
    tools, _ = seat
    with pytest.raises(ToolFailure, match="The camera has not stood anywhere yet"):
        tools.look(view="camera", move="right 30")
    tools.look(stand="Lisbon", at="west", height="low")
    first = films.stood[0]
    tools.look(move="right 30, closer")
    assert films.stood[0].heading == pytest.approx(first.heading + 30.0) and films.stood[0].km == first.km / 2
    tools.look(move="back 5")
    assert films.stood[0].lon > first.lon, "it stood west of where it looked from"
    with pytest.raises(ToolFailure, match='I do not know how to move the camera "sideways"'):
        tools.look(move="sideways")


def test_two_views_cost_one_call(seat: tuple[Toolbox, Game], films: Films) -> None:
    tools, _ = seat
    outcome = tools.look(view="camera", stand="Paris; Lisbon", at="sea", height="low")
    assert [(view.lon, view.lat) for view in films.stood] == [(2.35, 48.85), (-9.14, 38.72)] and len(outcome.pictures) == 2 and 180 < films.stood[1].heading < 330
    tools.look(view="camera", at="Paris; New York", height="space")
    assert [view.down for view in films.stood] == [90.0, 90.0]
    with pytest.raises(ToolFailure, match="At most 3 pictures at once, and these are 4"):
        tools.look(view="camera", at="Paris; New York; Lisbon; pole")


def test_behind_a_missile(seat: tuple[Toolbox, Game], films: Films) -> None:
    tools, game = seat
    with pytest.raises(ToolFailure, match="You see no missile that flies at New York"):
        tools.look(view="camera", stand="missile", at="New York")
    goal = {"lon": -74.0, "lat": 40.7, "id": 100025, "type": "city"}
    game.flying = [Missile(id=300 + number, team=0, mine=True, lon=lon, lat=lat, altitude=9e5, fraction=fraction, impact_in=left, heading=300.0, target=goal)
                   for number, (lon, lat, fraction, left) in enumerate([(0.0, 50.0, 0.1, 500.0), (-35.0, 50.0, 0.5, 250.0), (-70.0, 42.0, 0.95, 30.0)])]
    tools.look(view="camera", stand="missile", at="New York")
    (view,) = films.stood
    assert -35.0 < view.lon < -20.0 and view.km > 300, "behind the one in the middle of its way, and as far back as it was twenty seconds ago"
    with pytest.raises(ToolFailure, match="You see no missile that flies at Paris"):
        tools.look(view="camera", stand="missile", at="Paris")


@pytest.mark.parametrize("reason", ["no recording", "too long a match", "the game fails", "no eyes"])
def test_where_the_camera_cannot_film_the_globe_answers(seat: tuple[Toolbox, Game], films: Films, monkeypatch: pytest.MonkeyPatch, reason: str) -> None:
    tools, game = seat
    says = {"no recording": "The camera needs the recording of this match, and there is none", "too long a match": "The camera would take about 44 seconds by now",
            "the game fails": "The game made 0 pictures instead of 1.", "no eyes": "Pictures are no use to you"}[reason]
    if reason == "no recording":
        monkeypatch.setattr(cinema, "recording_of", lambda *_: None)
    elif reason == "too long a match":
        monkeypatch.setattr(cinema, "glance_cost", lambda _: 44.0)
    elif reason == "the game fails":
        films.fails = "The game made 0 pictures instead of 1."
    else:
        tools.pictures = False
    outcome = tools.look(view="camera", stand="Lisbon", at="sea", height="low")
    assert outcome.text.startswith(says) and "Here is the globe from straight above instead." in outcome.text
    assert game.asked == ([] if reason == "no eyes" else [("globe", -9.14, 38.72)]) and len(outcome.pictures) == len(game.asked)


def test_words_that_mean_no_place_are_said_at_once(seat: tuple[Toolbox, Game], films: Films) -> None:
    tools, _ = seat
    for words, says in (({"stand": "Atlantis"}, "Atlantis"), ({"stand": "Paris", "at": "sea", "height": "very"}, '"very" is not a height'), ({}, "Say where to stand and what to look at")):
        with pytest.raises(ToolFailure, match=says):
            tools.look(view="camera", **words)                          # type: ignore[arg-type]
    assert not films.stood


def test_nobody_waits_for_the_film(films: Films, monkeypatch: pytest.MonkeyPatch) -> None:
    """The reflexes hold the lock of the seat while they act. A film takes six to twenty seconds, and as long no silo would go back to defence."""
    cockpit = Cockpit(may_start=False)
    cockpit._client = Game()                                            # type: ignore[assignment]
    cockpit._renew()
    free: list[bool] = []
    real = films.__call__

    def glance(*arguments: Any, **words: Any) -> list[Glance]:
        import threading

        def look() -> None:
            free.append(cockpit.lock.acquire(timeout=1.0))
            if free[-1]:
                cockpit.lock.release()

        other = threading.Thread(target=look)
        other.start()
        other.join()
        return real(*arguments, **words)

    monkeypatch.setattr(cinema, "glance", glance)
    (tool,) = cockpit.tools(["look"])
    began = time.monotonic()
    assert tool.call({"view": "camera", "stand": "Paris", "at": "New York"}).pictures and free == [True] and time.monotonic() - began < 1.0
