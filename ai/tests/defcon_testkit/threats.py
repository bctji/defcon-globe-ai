"""Moments of real matches around foreign missiles, for tests of what the board and the report make of them.

`recorded/data/threats_NAME.json` has a few looks at one match, seconds apart. Each has what a board reads: all foreign missiles as the game gave them, our
buildings and cities, and the threat board of the game itself. `truth` tells what became of every missile, from the attacker's own seat, or because it was
followed down to the ground. What no board needs was left out, nothing was changed.
"""

from __future__ import annotations

import copy
import json
from typing import Any, Iterator

from defcon_ai.board import Board
from defcon_ai.errors import ApiError
from defcon_ai.models import Event, State, Status, Target, UnitDetails

from . import DATA

NEWER = ("impact_error", "estimate", "fraction", "mirv", "split_in", "threatens", "state")      # What the first preview did not say about a missile


class Scene:
    """Stands in for a game client. `looks` moves on from one moment to the next and has the board read each."""

    def __init__(self, name: str, silent: bool = False) -> None:
        """`silent`: a game that does not say where missiles go, as it was before the threat board."""
        self.data: dict[str, Any] = json.loads((DATA / f"threats_{name}.json").read_text(encoding="utf-8"))
        self.frames: list[dict[str, Any]] = self.data["frames"]
        self.truth: dict[int, dict[str, Any]] = {int(id): fate for id, fate in self.data["truth"].items()}
        if silent:
            for frame in self.frames:
                frame.pop("threats", None)
                frame["nukes"] = [{name: value for name, value in missile.items() if name not in NEWER} for missile in frame["nukes"]]
        self.frame = self.frames[0]
        self.board = Board(self)                    # type: ignore[arg-type]

    def looks(self, until: float | None = None) -> Iterator[dict[str, Any]]:
        for frame in self.frames:
            if until is None or int(frame["time"]) <= until:
                self.frame = frame
                self.board.refresh()
                yield frame

    def look_at(self, time: float | None = None) -> Board:
        """The board at this moment, or at the end, when it has seen all that came before."""
        for _ in self.looks(until=time):
            pass
        return self.board

    @property
    def standing(self) -> set[int]:
        """Our cities and buildings that there are at this moment."""
        return {city["id"] for city in self.data["always"]["cities"] if city["team"] == self.board.me} | {unit["id"] for unit in self.frame["units"]}

    # What a board asks

    def status(self) -> Status:
        seats = [{"id": team["id"], "name": team["name"], "kind": team["kind"], "score": team["score"], "territories": team["territories"]} for team in self.data["always"]["teams"]]
        return Status.read({"phase": "playing", "team": self.data["always"]["me"]["team"], "time": self.frame["time"], "defcon": self.frame["defcon"], "speed": 20, "teams": seats})

    def state(self, *sections: str) -> State:
        return State.read(copy.deepcopy({**self.data["always"], **self.frame}))

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Event], int]:
        found = [Event.read(event) for event in self.data["events"] if event["seq"] > since and event["time"] <= self.frame["time"]][:limit]
        return found, found[-1].seq if found else since

    def measure(self, start: tuple[float, float], end: tuple[float, float]) -> dict[str, Any]:
        return dict(self.data["measure"])

    def targets(self, id: int, state: str | None = None, limit: int | None = None) -> list[Target]:
        raise ApiError("This was not recorded.")

    def unit(self, id: int) -> UnitDetails:
        return UnitDetails(id=id)                   # What is in the second magazines was not recorded
