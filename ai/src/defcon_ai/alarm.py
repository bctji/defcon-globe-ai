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
from .places import describe
from .report import millions, read_chat, seconds

# The words that a model can wait for, and what each stands for. They are names of events in the game too, but mean less than those: only what concerns us
WORDS = {
    "defcon": "a new DEFCON level", "launch": "an enemy fires from a place that was quiet", "city_hit": "a city of yours is hit", "lost": "you lose a ship or a building",
    "chat": "somebody talks", "vote": "others propose something, or a vote ends", "alliance": "somebody joins or leaves an alliance, yours or another", "victory_timer": "the end is announced",
    "finished": "the match is over", "sighted": "a ship or building is new on radar", "destroyed": "an enemy unit is destroyed", "arrived": "a fleet is where it was sent", "idle": "a unit has carried out its orders",
}
URGENT = ("defcon", "launch", "city_hit", "lost", "chat", "vote", "alliance", "victory_timer", "finished")      # What ends a wait if nobody says otherwise
ALWAYS = ("alliance", "finished")               # Ends a wait whatever somebody has asked to be woken for. One waited for DEFCON 1 only, and his ally left him in the seconds before it
COMMANDER = ("defcon", "launch", "city_hit", "chat", "vote", "alliance", "finished")        # The same for somebody who only commands
AT_ONCE = ("dead_hand_counts", "before_placing", "before_defcon_1", "defcon_3", "start")          # Moments of doctrine.py that cannot wait. The others come as rarely as losses
CAN_WAIT = ("launch", "city_hit", "lost")       # Of these there are many in a war. They end a wait only when the last report is a while ago
GAP = 20.0                                      # Game seconds
BREATH = 60.0                                   # The same for somebody who only commands
QUIET = 600.0                                   # Game seconds after which a place that fires is news again
SAME_PLACE = 5.0                                # Degrees. A fleet of submarines fires from different places every time
HEAVY = 8e6                                     # People whose death is a heavy loss for a commander. The next one has to be twice as heavy, and so on
UNDECIDED = 3.0                 # Game seconds after which nobody can tell any more whether a city was hit by a nuclear weapon


def in_words(reasons: Iterable[tuple[str, str]]) -> str:
    """What woke somebody, all together: "t1 Red launches missiles from Iran and North Atlantic; you lost carrier u33 to t1"."""
    found: dict[str, list[str]] = {}
    for word, why in reasons:
        head, _, place = why.partition(" from ") if word == "launch" else (why, "", "")
        known = found.setdefault(f"{word}:{head}" if place else word, [head] if place else [])
        if (place or why) not in known:
            known.append(place or why)
    texts = []
    for key, parts in found.items():
        if key.startswith("launch:"):
            texts.append(f"{parts[0]} from {' and '.join(parts[1:4])}{f' and {len(parts) - 4} more places' if len(parts) > 4 else ''}")
        else:
            texts.append(", ".join(parts[:3]) + (f" and {len(parts) - 3} more like that" if len(parts) > 3 else ""))
    return "; ".join(texts)


class Alarm:
    """One for each match. `strict`: for somebody who only commands. It can change at any time."""

    def __init__(self, board: Board, strict: bool = False) -> None:
        self.board = board
        self.strict = strict
        self._fired: list[tuple[int, float, float, float]] = []     # Team, place and time of launches that were news
        self._allies: set[int] = set()          # Ours, and the alliance of everybody, as they were told last
        self._sides: dict[int, int] = {}
        self._dead = 0.0                        # Our people who died since the last report
        self._heavy = HEAVY                     # How many it takes to speak of it
        self.read = -1                          # Number of the last line of the chat that somebody has read already
        self._unsure: list[Event] = []          # Hits on cities of which the board does not know yet whether they were nuclear

    def reported(self) -> None:
        """Somebody has just read how it stands."""
        self._dead = 0.0
        self._allies = {team.id for team in self.board.state.teams if team.ally}
        self._sides = {team.id: team.alliance for team in self.board.state.teams}

    def reasons(self, events: Iterable[Event], wanted: Collection[str] = URGENT) -> list[tuple[str, str]]:
        """What of all this needs somebody: for each event the word for it, and what it was. Read every event only once, because what was told is no news the second time."""
        asked_again, self._unsure = self._unsure, []
        found = [(event.event, self._why(event)) for event in [*asked_again, *events]]
        return [(word, why) for word, why in found if why and word in wanted]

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
            by, wreck = data.get("by"), self.board.blast(event)
            how = f" to the explosion of a {wreck.data.get('type')} that was destroyed beside it" if wreck else f" to t{by}" if isinstance(by, int) and by != me else ""
            return f"you lost {data['type']} {ref('u', int(data.get('id') or 0))}{how}"
        if event.event == "defcon":             # A commander is woken a moment later than DEFCON 1, when there is something to tell of his opening
            return f"DEFCON {data.get('level')} has begun" if not self.strict or data.get("level") != 1 else None
        if event.event == "chat":
            if event.seq <= self.read:
                return None
            who, to, _ = read_chat(event)       # Not what he says: a headline that broke off after sixty letters was read as the whole of it, or the rest was missed. All of it follows
            speaker = f"t{who} {self.board.team_name(who)}" if who >= 0 and who != me else str(data["name"]) if who < 0 and data.get("name") else ""        # Not the game itself
            return speaker and f"{speaker} speaks{' to you alone' if to == 'you alone' else ''}"
        if event.event == "vote":
            if data.get("result") is None:
                return f"t{data.get('by')} proposes to {data.get('what')} (vote {data.get('vote')}: diplomacy vote_yes or vote_no)" if data.get("by") != me else None
            return f"vote {data.get('vote')} ended with {data['result']}"
        if event.event == "alliance":
            return self._alliance(team, data.get("ally"), data.get("alliance"))
        if event.event == "victory_timer":
            return f"the match ends in {seconds(data.get('seconds'))}"
        if event.event == "finished":
            return "the match is over"
        if event.event == "arrived":
            return f"{ref('f', int(data['fleet']))} has arrived" if data.get("fleet") is not None and data.get("id") is None else None
        if event.event == "idle":
            return f"{ref('u', int(data.get('id') or 0))} has nothing left to do"
        if event.event == "sighted":
            return f"{data.get('type')} of {name}" if data.get("type") in (*SHIPS, *BUILDINGS) else None         # Fighters take off every few seconds
        if event.event == "destroyed":
            return f"{data.get('type')} of {name} destroyed" if data.get("type") in (*SHIPS, *BUILDINGS) else None
        return None

    def _launch(self, event: Event, team: int) -> str | None:
        lon, lat = float(event.data.get("lon") or 0.0), float(event.data.get("lat") or 0.0)
        for known, x, y, when in self._fired:
            if known == team and (self.strict or event.time - when < QUIET and geo.distance(lon, lat, x, y) < SAME_PLACE):
                return None
        self._fired.append((team, lon, lat, event.time))
        return f"t{team} {self.board.team_name(team)} launches missiles from {describe(lon, lat)}"           # With the numbers: submarines lie still there while they fire, and can be struck

    def _city_hit(self, event: Event) -> str | None:
        deaths = float(event.data.get("deaths") or 0.0)
        nuclear = self.board.nuclear(event) if not self.strict else True
        if nuclear is None and self.board.time - event.time < UNDECIDED:       # The game tells one step later that something was shot down there
            self._unsure.append(event)
            return None
        if nuclear is False:                    # The explosion of that. It is in the report, and nobody has fired at us
            return None
        if not self.strict:
            return f"your city {event.data.get('city') or ref('c', int(event.data.get('id') or 0))} was hit, {millions(deaths)} dead"
        self._dead += deaths
        if self._dead < self._heavy:
            return None
        self._heavy *= 2
        dead, self._dead = self._dead, 0.0
        return f"{millions(dead)} of your people have died since the last report"

    def _alliance(self, team: object, ally: object, alliance: object) -> str | None:
        """The game sends this event also when an ally begins to share his radar. When we change our alliance it sends one about us, and one for each ally that we win or lose."""
        if not isinstance(team, int) or not isinstance(ally, bool):
            return None
        before = self._sides.get(team, alliance)
        if isinstance(alliance, int):
            self._sides[team] = alliance
        if team == self.board.me:
            return None
        name = f"t{team} {self.board.team_name(team)}"
        if (team in self._allies) != ally:
            (self._allies.add if ally else self._allies.discard)(team)
            return f"{name} is {'your ally now' if ally else 'not your ally any more'}"
        if before == alliance:
            return None
        friends = [f"t{other} {self.board.team_name(other)}" for other, side in self._sides.items() if side == alliance and other != team]
        return f"{name} is allied with {' and '.join(friends)} now" if friends else f"{name} has left his alliance"
