"""What is worth somebody's attention while he waits, and how to say what it was.

In a war the game has something to tell every few seconds, and most of it needs nobody: a fighter is lost, a silo that has been firing for minutes fires again,
others hit each other. `Alarm` reads the events and gives the reasons that do need somebody, in a few words each. Two kinds of people wait:

    who plays by hand       wants to know of every new danger and every loss that counts
    who only commands       has given standing orders (doctrine.py) and wants to be asked at the turns of the war: `Cockpit.moment` knows most of them, and here are the others:
                            the first launch of an enemy, a heavy loss, a word or a vote of another player. Whoever has nothing left to fire has no more to decide than he

The MCP server and the autonomous player use the same one, so that a match reads the same to all models.
"""

from __future__ import annotations

from typing import Collection, Iterable

from . import geo
from .board import Board, ref
from .models import BUILDINGS, SHIPS, Event
from .places import region_name
from .report import millions, quote, read_chat, seconds

# The words that a model can wait for, and what each stands for. They are names of events in the game too, but mean less than those: only what concerns us
WORDS = {
    "defcon": "a new DEFCON level", "launch": "an enemy fires from a place that was quiet", "city_hit": "a city of yours is hit", "lost": "you lose a ship or a building",
    "chat": "somebody talks", "vote": "others propose something, or a vote ends", "alliance": "somebody becomes your ally or betrays you", "victory_timer": "the end is announced",
    "finished": "the match is over", "sighted": "new on radar", "destroyed": "an enemy unit is destroyed", "arrived": "a fleet is where it was sent", "idle": "a unit has carried out its orders",
}
URGENT = ("defcon", "launch", "city_hit", "lost", "chat", "vote", "alliance", "victory_timer", "finished")      # What ends a wait if nobody says otherwise
COMMANDER = ("launch", "city_hit", "chat", "vote", "alliance", "finished")      # The same for somebody who only commands
CAN_WAIT = ("launch", "city_hit", "lost")       # Of these there are many in a war. They end a wait only when the last report is a while ago
GAP = 20.0                                      # Game seconds
BREATH = 60.0                                   # The same for somebody who only commands
QUIET = 600.0                                   # Game seconds after which a place that fires is news again
SAME_PLACE = 5.0                                # Degrees. A fleet of submarines fires from different places every time
HEAVY = 8e6                                     # People whose death is a heavy loss for a commander. The next one has to be twice as heavy, and so on


class Alarm:
    """One for each match. `strict`: for somebody who only commands. It can change at any time."""

    def __init__(self, board: Board, strict: bool = False) -> None:
        self.board = board
        self.strict = strict
        self._fired: list[tuple[int, float, float, float]] = []     # Team, place and time of launches that were news
        self._allies: set[int] = set()
        self._dead = 0.0                        # Our people who died since we last spoke of it
        self._heavy = HEAVY                     # How many it takes to speak of it again

    def reasons(self, events: Iterable[Event], wanted: Collection[str] = URGENT) -> list[tuple[str, str]]:
        """What of all this needs somebody: the word for it, and what it was. Read every event only once, because what was told is no news the second time."""
        found: dict[str, list[str]] = {}
        for event in events:
            why = self._why(event)
            if why and event.event in wanted and why not in found.setdefault(event.event, []):
                found[event.event].append(why)
        return [(word, self._together(whys)) for word, whys in found.items() if whys]

    @staticmethod
    def _together(whys: list[str]) -> str:
        return ", ".join(whys[:3]) + (f" and {len(whys) - 3} more like that" if len(whys) > 3 else "")

    def _why(self, event: Event) -> str | None:
        """A few words on an event that needs somebody, None if it does not."""
        data, me = event.data, self.board.me
        team = data.get("team")
        name = f"t{team}"
        if event.event == "launch":
            return self._launch(event, team) if isinstance(team, int) and team != me and not self.board.is_ally(team) else None
        if event.event == "city_hit":
            return self._city_hit(event) if team == me else None
        if event.event == "lost":
            if self.strict or data.get("type") not in (*SHIPS, *BUILDINGS):
                return None
            return f"you lost {data['type']} {ref('u', int(data.get('id') or 0))}" + (f" to t{data['by']}" if isinstance(data.get("by"), int) else "")
        if event.event == "defcon":
            return f"DEFCON {data.get('level')} has begun"
        if event.event == "chat":
            who, _, text = read_chat(event)
            return f"{f't{who}' if who >= 0 else data['name']} says {quote(text, 60)}" if who >= 0 and who != me or who < 0 and data.get("name") else None        # Not the game itself
        if event.event == "vote":
            if data.get("result") is None:
                return f"t{data.get('by')} proposes to {data.get('what')}" if data.get("by") != me else None
            return f"vote {data.get('vote')} ended with {data['result']}"
        if event.event == "alliance":
            return self._alliance(team, data.get("ally"))
        if event.event == "victory_timer":
            return f"the match ends in {seconds(data.get('seconds'))}"
        if event.event == "finished":
            return "the match is over"
        if event.event == "arrived":
            return f"{ref('f', int(data['fleet']))} has arrived" if data.get("fleet") is not None and data.get("id") is None else None
        if event.event == "idle":
            return f"{ref('u', int(data.get('id') or 0))} has nothing left to do"
        if event.event == "sighted":
            return f"{data.get('type')} of {name}"
        if event.event == "destroyed":
            return f"{data.get('type')} of {name} destroyed"
        return None

    def _launch(self, event: Event, team: int) -> str | None:
        lon, lat = float(event.data.get("lon") or 0.0), float(event.data.get("lat") or 0.0)
        for known, x, y, when in self._fired:
            if known == team and (self.strict or event.time - when < QUIET and geo.distance(lon, lat, x, y) < SAME_PLACE):
                return None
        self._fired.append((team, lon, lat, event.time))
        return f"t{team} {self.board.team_name(team)} launches missiles from {region_name(lon, lat)}"

    def _city_hit(self, event: Event) -> str | None:
        deaths = float(event.data.get("deaths") or 0.0)
        if not self.strict:
            return f"your city {event.data.get('city') or ref('c', int(event.data.get('id') or 0))} was hit, {millions(deaths)} dead"
        self._dead += deaths
        if self._dead < self._heavy:
            return None
        self._heavy *= 2
        dead, self._dead = self._dead, 0.0
        return f"{millions(dead)} of your people are dead since you last heard of it"

    def _alliance(self, team: object, ally: object) -> str | None:
        """The game sends this event also when an ally begins to share his radar."""
        if not isinstance(team, int) or not isinstance(ally, bool) or team == self.board.me or (team in self._allies) == ally:
            return None
        (self._allies.add if ally else self._allies.discard)(team)
        return f"t{team} {self.board.team_name(team)} is {'your ally now' if ally else 'not your ally any more'}"
