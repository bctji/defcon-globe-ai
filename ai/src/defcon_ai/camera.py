"""A camera that somebody who plays puts where he wants, for the tool `look`: behind the missiles that fly at a city, low over his coast looking out to sea, above the pole.

cinema.py films it: the game plays the recording of the running match again up to its newest moment, with the eyes of this seat, and saves what the camera sees. Here the words of a
player become a place for the camera, and it is decided whether that can be had now and is worth what it costs."""

from __future__ import annotations

import time
from typing import Callable, NamedTuple

from . import cinema, geo
from .board import Board, ref
from .cinema import CinemaError, Glance, Vantage, Wanted
from .models import Missile
from .report import seconds
from .resolver import Resolver
from .tooling import ToolFailure

MOST_VIEWS = 3                      # In one call. They cost hardly more than one, but somebody has to look at them
DEAREST = 20.0                      # Seconds of a processor that a picture may take
PATIENCE, HURRY = 31.0, 8.0         # Seconds that we wait for the next writing of the recording at the most: until it shows the present, in a match that stands still for us, and in one that runs on
NEAR = 4.0                          # Degrees between a place and where a missile comes down that counts as flying at it
MISSILE = ("missile", "a missile", "the missile", "missiles", "the missiles", "behind the missile", "behind the missiles", "behind a missile")


class Cannot(ToolFailure):
    """No fault of whoever asked: there is no recording, or it would take too long. A map of the same place can still be had."""


class Shots(NamedTuple):
    glances: list[Glance]
    text: str


class Camera:
    def __init__(self, board: Board, resolver: Resolver) -> None:
        self.board = board
        self.resolver = resolver
        self.stood: list[Vantage] = []          # Where it stood when it took the last pictures

    def aim(self, at: str | None, stand: str | None, height: str | None, move: str | None) -> list[Wanted]:
        """Where the camera goes, one place for each picture. "Paris; London" are two."""
        places, stands = [[part.strip() for part in text.split(";") if part.strip()] for text in (at or "", stand or "")]
        number = max(len(places), len(stands), 1)
        if number > MOST_VIEWS:
            raise ToolFailure(f"At most {MOST_VIEWS} pictures at once, and these are {number}.")
        try:
            if places or stands:
                pairs = [[parts[min(index, len(parts) - 1)] if parts else "" for parts in (places, stands)] for index in range(number)]
                views = [self._view(place, spot, height) for place, spot in pairs]
            elif move and self.stood:
                views = [self.stood[-1]]
            elif move:
                raise ToolFailure("The camera has not stood anywhere yet, so it cannot be moved. " + cinema.VIEWS)
            else:
                raise ToolFailure(cinema.VIEWS)
            return [self._moved(view, move) for view in views] if move else views
        except CinemaError as error:
            raise ToolFailure(error.message) from None

    def film(self, views: list[Wanted]) -> Callable[[], Shots]:
        """Gets everything ready that needs the board. What comes back takes the pictures, which lasts some seconds, and needs nothing any more that others may change meanwhile."""
        board = self.board
        recording = cinema.recording_of([team.name for team in board.status.teams], time.time())
        if recording is None:
            raise Cannot("The camera needs the recording of this match, and there is none: the game client was started without (defcon client start records, with pictures always).")
        cost = cinema.glance_cost(recording)
        if cost > DEAREST:
            raise Cannot(f"The camera would take about {cost:.0f} seconds by now, because the game has to play this long match again for it.")
        # Cities have names in the picture's description, and so have our own fleets: nothing else tells which of the ships in the picture they are
        known = [(city.name, city.lon, city.lat, float(city.population or 1)) for city in board.state.cities] + [
            (f"your fleet {ref('f', fleet.id)}", fleet.lon, fleet.lat, 4e6) for fleet in board.state.fleets]
        from .photographer import COLOURS               # Only here: it brings the whole album along

        sides: dict[int, list[str]] = {}
        for team in board.status.teams:
            sides.setdefault(team.alliance, []).append("you" if team.id == board.me else f"t{team.id} {team.name}")
        paint = "; ".join(f"{COLOURS[side % len(COLOURS)]} {' and '.join(names)}" for side, names in sorted(sides.items()) if side >= 0)         # The film has no legend
        seat, now = board.me if board.me >= 0 else None, board.time
        wait = PATIENCE if not board.status.speed else HURRY

        def shoot() -> Shots:
            stood: list[Vantage] = []

            def keep(view: Wanted) -> Callable[[float], Vantage]:
                def chosen(moment: float) -> Vantage:
                    stood.append(view if isinstance(view, Vantage) else view(moment))
                    return stood[-1]
                return chosen

            glances = cinema.glance(recording.file, seat, [keep(view) for view in views], known=known, wait=wait)
            self.stood = stood
            age = max(0.0, now - glances[0].time)
            old = f"This is how it was {seconds(age)} of the match ago." if age > 2.0 else "This is how it is now."
            return Shots(glances, "\n".join([*(glance.text for glance in glances), f"{old} It shows what your seat sees and nothing more.{f' Colours: {paint}.' if paint else ''} "
                                                                                 "Move the camera from here with `move`."]))

        return shoot

    def _view(self, at: str, stand: str, height: str | None) -> Wanted:
        if stand.lower() in MISSILE:
            return cinema.behind(self._missile(at), self.board.time)
        return cinema.vantage(self.resolver.place, at, stand, height)

    @staticmethod
    def _moved(view: Wanted, move: str) -> Wanted:
        if isinstance(view, Vantage):
            return view.step(move)
        cinema.Vantage.over(0.0, 0.0).step(move)        # Whether the words can be understood is said at once
        return lambda moment: view(moment).step(move)

    def _missile(self, at: str) -> Missile:
        """One that flies there, ours or somebody else's, best in the middle of its way."""
        flying = [missile for missile in self.board.state.nukes if missile.visible and None not in (missile.fraction, missile.impact_in, missile.heading) and missile.state != "disarm"]
        if at:
            name, lon, lat = self.resolver.place(at)
            flying = [missile for missile in flying if (goal := self._goal(missile)) and geo.distance(lon, lat, *goal) < NEAR]
        if not flying:
            raise ToolFailure(f"You see no missile that flies at {at}." if at else "You see no missile in the air.")
        return min(flying, key=lambda missile: abs((missile.fraction or 0.0) - 0.6))

    def _goal(self, missile: Missile) -> tuple[float, float] | None:
        """Where it comes down, as far as we can know."""
        if isinstance(missile.target, dict) and missile.target.get("lon") is not None:
            return float(missile.target["lon"]), float(missile.target["lat"])
        track = self.board.tracks.get(missile.id)
        return track.impact if track else None
