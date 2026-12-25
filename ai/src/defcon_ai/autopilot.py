"""Play without a language model, or for one.

`Reflexes` do the few simple things that cannot wait until a model has thought: silos go back to defence when missiles come in, aircraft land before
their fuel is gone, nothing stays unplaced when DEFCON 3 comes.

`Autopilot` plays the whole match by rules. It takes over when the model cannot play (no money left, no network, no key), and is an opponent of its own. Whoever
thinks more slowly but further than it does, a model or a person, leads it with standing orders (doctrine.py), which it reads at every step.
"""

from __future__ import annotations

import dataclasses
import random
from collections import Counter
from typing import Callable, Collection, Iterable, Literal, Mapping, Sequence

from . import geo, habits
from .approach import Point, approach, clear_way
from .board import Board, ref
from .doctrine import DEAD_HAND_AFTER, DEFCON_1, PATIENCE, Doctrine
from .errors import ApiError
from .models import BUILDINGS, City, Enemy, Event, Fleet, Team, Unit
from .places import SEAS, Region
from .report import clock, plural
from .salvo import BLAST, Gun, Place, Prospect, Target, order_for, plan
from .toolbox import FUEL, Toolbox
from .tooling import ToolFailure

HANDS_OFF = 600.0               # Game seconds for which we leave a unit alone at the most that somebody else gave an order
PAUSE = 200.0                   # Game seconds without a step after which it was somebody else who played
LATE = 1500.0                   # Seconds after DEFCON 1 from which on the end is near
IN_TIME = 240.0                 # Seconds of flight after which a silo that has begun to fire still holds more than half of its missiles
QUIET = 2400.0                  # Seconds after DEFCON 1 after which most of what computer players fire has come down
SILOS_EACH = 6                  # What a territory has in the usual match
PLACES_AT_ONCE = 20             # More the game does not suggest
FIGHTER_WAY = 44.0              # Fuel of a fighter in degrees, and a little less
SCOUT_SEES = 5.0                # Degrees around a fighter, and one less, as a silo stands beside its place rather than on it
APART = 6.0                     # Degrees around a silo within which the same team hardly ever has another one. The game itself demands 5

SiloPolicy = Literal["auto", "defend", "hold"]
SILO_POLICIES: dict[str, str] = {
    "auto": "a silo goes back to defence when missiles come in and it has no orders left",
    "defend": "silos go back to defence as soon as missiles come in, even if that cancels orders",
    "hold": "silos stay as they are",
}


def _near(way: float) -> float:
    """How well something can be reached over so many degrees: 1 from close by, 0 from far away. A missile needs eight seconds for each."""
    return max(0.0, min(1.0, (60.0 - way) / 45.0))


def _in_sight(way: float) -> float:
    """The same for the radar of a carrier, which sees fifteen degrees."""
    return max(0.0, min(1.0, (18.0 - way) / 6.0))


class Reflexes:
    def __init__(self, toolbox: Toolbox, silos: SiloPolicy = "auto") -> None:
        self.toolbox = toolbox
        self.board: Board = toolbox.board
        self.silos: SiloPolicy = silos
        self._landing: dict[int, int] = {}          # Aircraft that we sent home, and where to
        self._errands: dict[int, tuple[object, bool]] = {}      # Where each aircraft is going, and whether whoever sent it meant one way
        self._builder = Autopilot(toolbox)

    def run(self) -> list[str]:
        """Looks at the board as it is and acts. Returns what it did, one sentence each."""
        if self.board.status.phase != "playing":
            return []
        return [*self._defend(), *self._land(), *self.toolbox.sail_on(), *self._place_leftovers()]

    def under_attack(self) -> bool:
        """Enemy missiles are in the air that are for us or may be, whether we see them or only their launch."""
        board = self.board
        hostile = {team.id for team in board.state.teams if not team.ally}
        return any(track.team in hostile and track.may_hit_us for track in board.tracks.values()) or \
            any(launch.team in hostile and board.arrival(launch)[1] > board.time for launch in board.launches)

    def _defend(self) -> list[str]:
        if self.silos == "hold" or not self.under_attack():
            return []
        done = []
        for silo in self.board.units("silo"):
            if silo.state == "defend":                      # Not `switching_in`: in the state `launch` the game sends it for every reload, too
                continue
            just_ordered = self.board.time - self.toolbox.touched.get(silo.id, -1e9) < 45
            if self.silos == "auto" and (silo.queue or just_ordered):
                continue
            try:
                self.board.client.set_state(silo.id, "defend")
                done.append(silo)
            except ApiError:
                pass
        return [f"missiles are coming in: {', '.join(ref('u', silo.id) for silo in done)} back to defence"] if done else []

    def _land(self) -> list[str]:
        done: list[Unit] = []
        moved: list[Unit] = []
        flying = {plane.id: plane for plane in self.board.units("fighter", "bomber")}
        self._landing = {id: base for id, base in self._landing.items() if id in flying and self.board.unit(base)}
        self._errands = {id: errand for id, errand in self._errands.items() if id in flying}
        for plane in flying.values():
            crowded = plane.landing is not None and not self.toolbox.fits_in(plane)         # The game does not count those that are on the way to the same base
            if plane.fuel is None or not crowded and (plane.landing is not None or plane.id in self._landing):
                continue
            pads = self.toolbox.landing_pads(plane)
            if not pads or self._sent_one_way(plane, pads):
                continue
            if crowded and (full := self.board.unit(plane.landing or 0)) and plane.fuel > sum(geo.distance(a.lon, a.lat, b.lon, b.lat) for a, b in ((plane, full), (full, pads[0]))) + 3.0:
                continue                            # The game sends it on when it gets there, and it has the fuel for that
            home = geo.distance(plane.lon, plane.lat, pads[0].lon, pads[0].lat)
            speed = geo.FIGHTER_SPEED if plane.type == "fighter" else geo.BOMBER_SPEED
            reserve = 3.0 + 2.0 * speed * (self.board.status.speed or 1)        # It has to turn round, and flies on until we look again
            if not crowded and plane.fuel > home + reserve or plane.fuel < home * (1.0 if crowded else 0.8):
                continue                            # Enough left, or too late anyway
            if plane.type == "bomber" and plane.nukes and plane.state == "launch":
                continue                            # It carries a missile to its target, that is worth a bomber
            base = self.toolbox.land_somewhere(plane)
            if isinstance(base, Unit):
                self._landing[plane.id] = base.id
                (moved if crowded else done).append(plane)
        return ([f"low on fuel: {', '.join(ref('u', plane.id) for plane in done)} sent home"] if done else []) + (
            [f"no room where they were going to land: {', '.join(ref('u', plane.id) for plane in moved)} sent to other bases"] if moved else [])

    def _sent_one_way(self, plane: Unit, pads: Sequence[Unit]) -> bool:
        """Whether somebody sent it farther than its fuel lasts for the way there and back to any base. He meant it so: it flies on until it is there, and turns home by itself then.

        Judged once for every errand, when it begins: later on each plane that flies on has too little. One that we see for the first time when it has flown for a while is not judged."""
        goal = plane.destination
        if not isinstance(goal, dict) or goal.get("lon") is None or goal.get("lat") is None:
            return False
        errand = plane.target if plane.target is not None else (round(goal["lon"]), round(goal["lat"]))
        known, fuel = self._errands.get(plane.id), plane.fuel or 0.0
        if known is None or known[0] != errand:
            way = geo.distance(plane.lon, plane.lat, goal["lon"], goal["lat"])
            back = min(geo.distance(goal["lon"], goal["lat"], pad.lon, pad.lat) for pad in pads)
            self._errands[plane.id] = (errand, fuel < way + back and (known is not None or fuel > 0.9 * FUEL[plane.type]))
        return self._errands[plane.id][1]

    def _place_leftovers(self) -> list[str]:
        status, me = self.board.status, self.board.state.me
        if status.defcon != 4 or status.next_defcon_in is None or not me or not any(me.units_left.values()):
            return []
        if status.next_defcon_in > max(45.0, 6.0 * (status.speed or 1)):        # Placing takes a few seconds of real time
            return []
        done = []
        while any((self.board.state.me.units_left if self.board.state.me else {}).values()):
            step = self._builder.build_something()
            if not step:
                break
            done.append(step)
        return [f"DEFCON 3 is near, placed what was left: {' '.join(done)}"] if done else []


class Autopilot:
    """`doctrine`: standing orders, which can be changed at any time. `fierceness` stands for them where nobody gives any: 0 waits to be attacked, 1 keeps nothing back.
    `use_habits`: whether it makes use of what is known about the game's own computer players (habits.py). It never does so against people or other programs."""

    def __init__(self, toolbox: Toolbox, fierceness: float = 0.5, seed: int | None = None, doctrine: Doctrine | None = None, use_habits: bool = True) -> None:
        self.toolbox = toolbox
        self.board: Board = toolbox.board
        self.fierceness = max(0.0, min(1.0, fierceness))
        self.random = random.Random(seed)
        self.use_habits = use_habits
        self._doctrine = doctrine or Doctrine.of_fierceness(self.fierceness)
        self._next: dict[str, float] = {}           # When to do each kind of thing again, game time
        self.commanded = False                      # Somebody who thinks leads us. So we wait with building until he has said something, for a while
        self._sent: dict[int, Point] = {}           # Fleet: where it was sent to
        self._goals: dict[int, Point] = {}          # Where submarines will be sent that wait for their order
        self._turning: set[int] = set()             # Fleets that are under way under older orders
        self._diving: set[int] = set()              # Those that are submarines
        self._stuck: Counter[int] = Counter()       # How often the game has refused to let a fleet sail
        self._failed: Counter[str] = Counter()
        self._looked: set[int] = set()              # Cities and places that a scout was sent over, and bombers that fighters were sent at
        self._strikes = 0
        self._stand_down: Literal["", "release", "all"] = ""    # New orders may forbid what has been ordered already: all of it, or only if they do not let us fire now
        self._aimed: list[tuple[float, int]] = []   # Warheads that were ordered: when they should have come down, and on what
        self._blind: Counter[int] = Counter()       # Those that were aimed at mere places. They count for good, as nobody tells us whether they hit anything
        self._silos: dict[int, Enemy] = {}          # All enemy silos that anybody of ours has ever seen
        self._empty: set[int] = set()               # Places in which there is none, because we would have seen it
        self.heard: float | None = None             # Game time at which the commander was last heard, as the seat tells us. None: never in this match
        self.dead_hand_fired: float | None = None   # Game time at which the dead hand struck back in his place
        self._last_will: Doctrine | None = None     # The orders that it gave then. As long as they are in force, nothing is kept back
        self._before: Doctrine | None = None        # Those that were in force before
        self._avenged = 0                           # Missiles that were ordered since it struck
        self._land_hit: float | None = None         # When the first nuclear weapon hit our land
        self._wounds: Counter[int] = Counter()      # Whose weapons did, and how many people each of them killed. Buildings count for little
        self._cities_hit: set[int] = set()
        self._doubtful: list[Event] = []            # Hits of which the board could not tell yet whether they were nuclear
        self._struck = 0                            # How many of the buildings that were hit and still stand are counted already
        self._last_event = 0
        self._last_step = -1e9                      # Game time
        self._ours: dict[int, float] = {}           # `touched` as we left it, so that we notice when somebody else gives orders
        self._taken: dict[int, float] = {}          # Units that got orders from somebody else, and when
        self._at_work: set[int] = set()             # Those of them that were seen carrying them out
        self._at_war = False                        # DEFCON 1 has begun
        self._scouted: Counter[int] = Counter()     # How many scouts were sent over the land of each enemy

    @property
    def doctrine(self) -> Doctrine:
        return self._doctrine

    @doctrine.setter
    def doctrine(self, orders: Doctrine) -> None:
        """New orders count from the next step on, also for missiles that wait to be fired. Fleets get new places if the orders have anything to do with that."""
        before, self._doctrine = self._doctrine, orders
        if set(orders.spare) - set(before.spare) or orders.silos != before.silos and orders.silos != "all_out":
            self._stand_down = "all"
        elif orders.release != before.release:
            self._stand_down = self._stand_down or "release"
        if orders.dead_hand == "armed" != before.dead_hand and self.board.time > 0:
            self.heard = self.board.time                    # Whoever arms it is there
        whom = (before.first, before.spare) != (orders.first, orders.spare)
        turned = {id for id in self._sent if whom or (before.submarines != orders.submarines if id in self._diving else before.fleets != orders.fleets)}
        self._turning |= turned
        self._sent = {id: goal for id, goal in self._sent.items() if id not in turned}
        self._goals.clear()

    def step(self) -> list[str]:
        """Does what is due now. Call it every second or so, after `board.refresh()`."""
        if self.board.status.phase != "playing" or self.board.status.speed == 0:        # Nobody can give orders in a match that stands still
            return []
        touched, now = self.toolbox.touched, self.board.time
        if abs(now - self._last_step) > PAUSE:              # We have just been given the controls, so everything is ours
            self._ours, self._taken = dict(touched), {}
        self._taken.update((id, when) for id, when in touched.items() if self._ours.get(id) != when)
        defcon = self.board.state.defcon
        self._give_back(defcon <= 1)
        done: list[str | None] = [self._dead_hand() if self.dead_hand_due() else None]
        if self._stand_down:
            done.append(self._recall())
        if defcon == 2:                                     # Every question takes the game a moment, and on a busy computer more than that. So nothing is asked when it counts
            self._due("count", 600, self._count_magazines)
        if defcon <= 4:
            self._due("look", 10, self._look_for_silos)
        if defcon <= 1:
            done.append(self._due("strike", 20, self._strike))
        if not self.commanded or self.heard is not None or now > PATIENCE:
            if defcon > 3:
                done.append(self._due("build", 5, self.build_something))
            done.append(self._due("sail", 5, self._sail))
        if defcon <= 3:
            done.append(self._due("fly", 30, self._fly))
        self._ours, self._last_step = dict(touched), now
        return [text for text in done if text]

    def _due(self, what: str, every: float, action: Callable[[], str | None]) -> str | None:
        now = self.board.time
        if now < self._next.get(what, 0.0):
            return None
        self._next[what] = now + every
        try:
            return action()
        except (ToolFailure, ApiError) as error:            # A refusal is no reason to give up. It is due again before long
            self._failed[error.message] += 1
            return None

    def _free(self, *types: str) -> list[Unit]:
        """Our units of these types, without those that somebody else has in his hands."""
        return [unit for unit in self.board.units(*types) if unit.id not in self._taken]

    def _give_back(self, war: bool) -> None:
        """A unit that somebody else ordered is ours again when it has done what he wanted, and after ten minutes in any case. When nuclear weapons are allowed we take back whatever has
        no missiles waiting: a submarine that he sent on its way shall not stay silent then."""
        begins, self._at_war = war and not self._at_war, war
        for id, when in list(self._taken.items()):
            unit = self.board.unit(id)
            fleet = self.board.fleet(unit.fleet) if unit and unit.fleet is not None else None
            working = unit is not None and bool(unit.queue or fleet and fleet.moving)
            if working:
                self._at_work.add(id)
            if unit is None or begins and not unit.queue or not working and id in self._at_work or self.board.time - when > HANDS_OFF:
                del self._taken[id]
                self._at_work.discard(id)

    def _recall(self) -> str | None:
        """Takes back what waits in silos, submarines and bases, because it was ordered under other orders. What may still be fired is planned anew."""
        orders, silent = self.doctrine, not self._may_fire()
        if self._stand_down == "release" and not silent:
            self._stand_down = ""
            return None
        waiting = [gun for gun in self._free("sub", "silo", *(("airbase", "carrier") if silent else ())) if gun.queue and gun.state != "fighters"]
        silos = [silo for silo in self._free("silo") if silo.state != "defend" and (orders.silos == "defend" or silent)]
        planes = [plane for plane in self._free("bomber") if plane.nukes and plane.state == "launch" and plane.landing is None] if silent else []
        parts = []
        try:
            if waiting:
                for error in self.board.client.batch([("clear_orders", {"id": gun.id}) for gun in waiting]):
                    if error:
                        raise error
                parts.append(f"{plural(sum(gun.queue for gun in waiting), 'missile')} that waited in {plural(len(waiting), 'unit')} taken back")
            if silos:
                self.toolbox.order([ref("u", silo.id) for silo in silos], "set_state", state="defend")
                parts.append(f"{plural(len(silos), 'silo')} back to defence")
            if planes:
                self.toolbox.order([ref("u", plane.id) for plane in planes], "land")
                parts.append(f"{plural(len(planes), 'bomber')} turned round")
        except (ToolFailure, ApiError):                     # The match stands still, or one of them has just been destroyed. Once more at the next step
            return None
        self._stand_down = ""
        if waiting:
            self._aimed.clear()                             # What flies already the board knows
            self._next["strike"] = self.board.time + 10     # The game needs a moment to forget them
        return f"New orders: {', '.join(parts)}." if parts else None

    # -----------------------------------------------------------------------------------------------------------------
    # The dead hand: a strike back that nobody has to be there for

    @property
    def dead_hand_at(self) -> float | None:
        """The game time at which the dead hand will strike unless the commander is heard before. None while nothing has hit our land, when it is not armed, and
        after it has struck."""
        if self.doctrine.dead_hand != "armed" or self._land_hit is None or self.dead_hand_fired is not None:
            return None
        return max(self._land_hit, self.heard if self.heard is not None else 0.0) + DEAD_HAND_AFTER

    def dead_hand_due(self) -> bool:
        """Whether the dead hand strikes at the next step. This also keeps the account of the hits, so a seat in which nobody calls `step` asks it at every look,
        and hands over the controls when the answer is yes."""
        if self.board.status.phase != "playing":
            return False
        self._count_wounds()
        when = self.dead_hand_at
        return when is not None and self.board.time > when

    def _count_wounds(self) -> None:
        """Keeps account of the nuclear weapons that hit our land, and of whose they were. What is shot down over our heads hurts cities and buildings, too, but that is not an attack.
        Sometimes the board can only tell a moment later which it was. What it cannot tell then does not count: in a nuclear war others follow, and a false start costs everything."""
        board = self.board
        fresh = [event for event in board.events if event.seq > self._last_event]
        if fresh:
            self._last_event = fresh[-1].seq
        self._doubtful += [event for event in fresh if event.event == "city_hit" and event.data.get("team") == board.me or event.event == "lost" and event.data.get("type") in BUILDINGS]
        doubtful, self._doubtful = self._doubtful, []
        for event in doubtful:
            nuclear, by = board.nuclear(event), event.data.get("by")        # The game does not always know who it was
            if nuclear is None and board.time <= event.time + 3:
                self._doubtful.append(event)
            elif nuclear and by != board.me:
                if event.event == "city_hit":
                    self._cities_hit.add(int(event.data.get("id") or 0))
                self._wounded(event.time, by, int(event.data.get("deaths") or 0))
        for struck in board.struck[self._struck:]:              # Buildings that still stand. The game says nothing of those
            if struck.nuclear and struck.by != board.me:
                self._wounded(struck.time, struck.by)
        self._struck = len(board.struck)

    def _wounded(self, time: float, by: int | None, dead: int = 0) -> None:
        if self._land_hit is None:
            self._land_hit = time
        if by is not None:
            self._wounds[by] += 1 + dead

    def _dead_hand(self) -> str:
        """Everything that is left goes at those who hit us, once in a match, whatever the other orders say."""
        self.dead_hand_fired = self.board.time
        foes = {team.id: team for team in self.board.state.teams if not team.ally}
        guilty = [id for id, _ in self._wounds.most_common() if id in foes]
        storm = self._much_incoming()                       # Then the silos are worth more in defence, and fire when it is over
        # Whoever did us nothing stays out of it. If nobody knows whose weapons they were, it goes at everybody whom the orders do not spare
        spare = [f"t{id}" for id in foes if id not in guilty] if guilty else self.doctrine.spare
        self._before, self._avenged = self.doctrine, 0
        self._doctrine = self._last_will = dataclasses.replace(self.doctrine, release="at_once", first=[f"t{id}" for id in guilty], spare=spare, mirv="at_once", bombers="strike", ending="fire_everything",
                                                                 silos="defend" if storm else "all_out", doomsday="reserve" if storm else "at_once")
        self._taken, self._stand_down = {}, ""
        self._next.pop("strike", None)
        try:
            for id in guilty:
                if foes[id].we_ceasefire:                   # Our own units would not fire at them
                    self.board.client.ceasefire(id, False)
            self.toolbox.chat("Dead hand: our land was hit and nobody stopped the clock. All we have left is on its way to "
                              + (" and ".join(foes[id].name for id in guilty) or "all of you") + ".")
        except (ToolFailure, ApiError):                     # Then nobody hears of it. It strikes all the same
            pass
        silence = f" for {(self.board.time - self.heard) / 60:.0f} minutes" if self.heard is not None else " in this match"
        wounds = f"{len(self._cities_hit)} of our cities {'is' if len(self._cities_hit) == 1 else 'are'} hit" if self._cities_hit else "our land is hit"
        at = ", then ".join(f"t{id} {foes[id].name}" for id in guilty) or "all enemies"
        return f"DEAD HAND: nothing heard from the commander{silence}, and {wounds}. Everything goes at {at}." + (" The silos defend until fewer missiles come in, and fire then." if storm else "")

    def back(self) -> list[str]:
        """The commander is heard after the dead hand has struck. It acts only for somebody who is not there, so his own orders are in force again, what waits against them is taken back, and
        the hand counts anew from now. Returns what he has to know: what the dead hand has done, and what is stopped. Nothing happens if it has not struck."""
        if self.dead_hand_fired is None or self._before is None or self._last_will is None:
            return []
        whom = " and ".join(f"{name} {self.board.team_name(int(name[1:]))}" for name in self._last_will.first) or "all enemies"
        waiting = sum(gun.queue for gun in self.board.units("sub", "silo") if gun.state in ("launch", "mirv", "doomsday"))
        gone = max(0, self._avenged - waiting)
        done = f"At {clock(self.dead_hand_fired)} the dead hand struck in your place, at {whom}. "
        if self.board.state.defcon > 1:
            done += f"No missile has left yet, because none may before {clock(DEFCON_1)}."
        else:
            done += f"{plural(gone, 'missile')} {'has' if gone == 1 else 'have'} left since then and cannot be called back." if gone else "No missile has left since then."
        if self._doctrine == self._last_will:               # Otherwise he has given other orders since
            self.doctrine = self._before
        self.dead_hand_fired = self._last_will = self._before = None
        self.heard = self.board.time
        taken, allowed = self._recall() if self._stand_down else None, self._may_fire()
        stopped = f"The dead hand's strike is stopped. {taken}" if taken else "The dead hand's strike is stopped, and nothing waited to be fired." if not allowed else ""
        if allowed:
            stopped = f"{taken or ''} What the dead hand ordered and your own orders allow is fired all the same.".strip()
        stopped += f" Your own orders are in force again. {self.doctrine.sentences().get('release') or 'Nuclear weapons: as soon as DEFCON 1 allows it.'}"
        stopped += "" if allowed else " release=at_once lets the strike go on."
        stopped += f" The dead hand is armed and counts {DEAD_HAND_AFTER / 60:.0f} minutes from now." if self.doctrine.dead_hand == "armed" else ""
        return [done, stopped]

    # -----------------------------------------------------------------------------------------------------------------
    # Building up

    def build_something(self) -> str | None:
        """Places all units of one kind, or some fleets of one kind."""
        me = self.board.state.me
        left = dict(me.units_left) if me else {}
        for kind in ("silo", "radar", "airbase"):
            if left.get(kind) and self._failed[kind] < 5:   # There may be no room, but once is not proof of it
                # Aircraft start on the side of whom the commander wants first. For the rest the game knows the best ground
                near = "towards {:.1f},{:.1f}".format(*self._centre(self._rivals()[0])) if kind == "airbase" and self.doctrine.first and self._rivals() else None
                try:
                    return self.toolbox.place(kind, min(left[kind], PLACES_AT_ONCE), near).text     # type: ignore[arg-type]
                except (ToolFailure, ApiError) as error:
                    self._failed[kind] += 1
                    return error.message
        ships = self._next_fleet(left)
        if not ships or self._failed["fleet"] > 4:
            return None
        near = None
        if self._failed["fleet"] < 3 and (ships[0] == "sub" or self.random.random() < 0.5):
            rivals = self._rivals() if ships[0] == "sub" else self._rivals()[:1]        # On the side of the enemy, and of all of them in turn if they can hit any
            near = "; ".join("towards {:.1f},{:.1f}".format(*self._centre(team)) for team in rivals) or None
        try:
            return self.toolbox.place("fleet", max(1, min(left.get(ship, 0) // ships.count(ship) for ship in set(ships))), near, ships).text   # type: ignore[arg-type]
        except (ToolFailure, ApiError) as error:
            self._failed["fleet"] += 1
            return error.message

    @staticmethod
    def _next_fleet(left: dict[str, int]) -> list[str]:
        if left.get("sub"):
            return ["sub"] * min(4, left["sub"])
        return (["battleship"] * min(3, left.get("battleship", 0)) + ["carrier"] * min(3, left.get("carrier", 0)))

    # -----------------------------------------------------------------------------------------------------------------
    # Who comes first

    def _rank(self, thing: Target | Team) -> int:
        """The place of a target in the orders, 0 before all others. Whoever is not named comes after those who are."""
        first = self.doctrine.first
        team = thing.id if isinstance(thing, Team) else thing.team
        names = [f"t{team}"] if isinstance(thing, (Team, Place)) else [ref("e", thing.id), f"t{team}"]
        return min((first.index(name) for name in names if name in first), default=len(first))

    def _enemies(self) -> list[Team]:
        """Teams that we may fire at, those that come first in the orders at the front."""
        return sorted((team for team in self.board.enemies() if f"t{team.id}" not in self.doctrine.spare), key=self._rank)

    def _rivals(self) -> list[Team]:
        """The enemies we care about: those who come first in the orders, the nearest at the front, and later the one with most people left."""
        enemies = self._enemies()
        enemies = [team for team in enemies if self._rank(team) == self._rank(enemies[0])]
        if self.board.state.defcon > 1:
            home = self._home()
            return sorted(enemies, key=lambda team: geo.distance(*home, *self._centre(team)))
        return sorted(enemies, key=lambda team: -team.population)

    def _home(self) -> tuple[float, float]:
        return geo.middle([(city.lon, city.lat) for city in self.board.my_cities()])

    def _centre(self, team: Team) -> tuple[float, float]:
        return geo.middle([(city.lon, city.lat) for city in self.board.state.cities if city.team == team.id])

    # -----------------------------------------------------------------------------------------------------------------
    # Ships

    def _sail(self) -> str | None:
        """Sends one fleet to its place. Those that are under way under older orders turn round if the new ones want them elsewhere."""
        free = {unit.id: unit for unit in self._free("sub", "battleship", "carrier")}
        idle = [fleet for fleet in self.board.state.fleets if fleet.units and fleet.id not in self._sent and (not fleet.moving or fleet.id in self._turning) and all(id in free for id in fleet.units)]
        if not self._rivals() or not idle:
            return None
        fleet = min(idle, key=lambda fleet: self._stuck[fleet.id])      # One that the game does not let go must not keep the others waiting
        here, dives = (fleet.lon, fleet.lat), lambda fleet: all(free[id].type == "sub" for id in fleet.units)
        if dives(fleet):
            self._diving.add(fleet.id)
        where = self.doctrine.submarines if dives(fleet) else self.doctrine.fleets
        if dives(fleet) and where == "coasts":
            if fleet.id not in self._goals:                 # All that wait at the same time, so that they share the enemies among themselves
                self._goals = self._approach([other for other in idle if dives(other)])
            goal, name = self._goals.pop(fleet.id), None
        else:
            sea = self._sea_for(fleet, where)
            goal, name = ((sea.lon, sea.lat), sea.name) if sea else (here, None)
        text = None
        if goal != here or fleet.moving:
            try:
                text = self.toolbox.order([ref("f", fleet.id)], "move", to=name or "{:.2f},{:.2f}".format(*goal)).text
            except (ToolFailure, ApiError):
                self._stuck[fleet.id] += 1
                if self._stuck[fleet.id] < 5:               # The match may just stand still
                    raise
                goal = here
        self._sent[fleet.id] = goal
        self._turning.discard(fleet.id)
        return text

    def _approach(self, fleets: Sequence[Fleet]) -> dict[int, Point]:
        """Where these submarines should be when they may fire: as near as possible to the people of all enemies that count."""
        time, rivals = max(DEFCON_1 - self.board.time, 600.0), {team.id for team in self._rivals()}
        starts = {fleet.id: (fleet.lon, fleet.lat) for fleet in fleets}

        def can_sail(id: int, goal: Point) -> bool:
            check = self.board.client.can_move_fleet(id, *goal)     # The time that it tells is an upper limit, up to twice the real one
            return bool(check.get("ok")) and ((check.get("eta") or 0) <= time or clear_way(starts[id], goal))

        people = [(city.lon, city.lat, float(city.population)) for city in self.board.state.cities if city.team in rivals]
        return approach(starts, people, time * geo.SUB_SPEED, can_sail, [goal for id, goal in self._sent.items() if id in self._diving and id not in starts])

    def _sea_for(self, fleet: Fleet, where: str) -> Region | None:
        """The best sea for ships that go home, half way to the nearest enemy, or near all of them. Nobody else has it yet, and the fleet can reach it in time. None if it is best
        where it is."""
        home = self._home()
        enemy = min((self._centre(team) for team in self._rivals()), key=lambda centre: geo.distance(*home, *centre))
        time = max(DEFCON_1 - self.board.time, 600.0) if where == "coasts" else 3600.0      # There they want to be when it begins
        worth = self._worth_seeing(fleet) if where == "coasts" else None

        def appeal(lon: float, lat: float) -> float:
            if worth:
                return worth(lon, lat)
            to_home = geo.distance(lon, lat, *home)
            return -to_home if where == "home" else -abs(geo.distance(lon, lat, *enemy) - 0.55 * geo.distance(*home, *enemy)) - 0.5 * to_home

        seas = [sea for sea in SEAS if (sea.lon, sea.lat) not in self._sent.values() and geo.distance(fleet.lon, fleet.lat, sea.lon, sea.lat) <= time * geo.SHIP_SPEED]
        for sea in sorted(seas, key=lambda sea: -appeal(sea.lon, sea.lat))[:8]:
            if worth and worth(sea.lon, sea.lat) <= 1.05 * worth(fleet.lon, fleet.lat):     # Hardly better than here
                break
            check = self.board.client.can_move_fleet(fleet.id, sea.lon, sea.lat)
            if check.get("ok") and (check.get("eta") or 0) < 1.1 * time:
                return sea
        return None

    def _worth_seeing(self, fleet: Fleet) -> Callable[[float, float], float]:
        """What makes a place at sea good for ships with radar near the enemy: silos that nobody has seen probably stand there, or else people live there. What other such
        fleets see counts little."""
        rivals = {team.id for team in self._rivals()}
        goals = [(place.lon, place.lat, place.chance) for place in self._places() if place.team in rivals]
        sight = _in_sight if goals else _near
        goals = goals or [(city.lon, city.lat, city.population / 1e6) for city in self.board.state.cities if city.team in rivals]
        for sea in [goal for id, goal in self._sent.items() if id != fleet.id and id not in self._diving]:
            goals = [(lon, lat, worth * (1 - 0.7 * sight(geo.distance(*sea, lon, lat)))) for lon, lat, worth in goals]
        return lambda lon, lat: sum(worth * sight(geo.distance(lon, lat, *spot)) for *spot, worth in goals)

    # -----------------------------------------------------------------------------------------------------------------
    # Aircraft

    def _fly(self) -> str | None:
        """Gives work to fighters and bombers, as the orders say. Nuclear missiles on bombers are a matter of `_strike`."""
        done = [self._scout() if self.doctrine.fighters == "scout" else self._guard() if self.doctrine.fighters == "guard" else None,
                self._hunt_ships() if self.doctrine.bombers == "ships" else None]
        return " ".join(filter(None, done)) or None

    def _bases(self, state: str) -> list[Unit]:
        """Airbases and carriers that could send aircraft now."""
        return [base for base in self._free("airbase", "carrier") if not base.queue and base.state == state and ((base.fighters if state == "fighters" else base.bombers) or 0) > 0]

    def _scout(self) -> str | None:
        """Sends a fighter over places where silos may stand that we do not know. It need not come back. All enemies get their share."""
        places = self._places()
        known = Counter(silo.team for silo in self._silos.values())
        # We know where computer players build. The silos of others stand somewhere near their cities
        blind = {team.id for team in self._enemies() if known[team.id] < SILOS_EACH * max(1, len(team.territories))} - {place.team for place in places}
        spots = {place.id: (place.lon, place.lat, place.chance) for place in places}
        whose = {place.id: place.team for place in places}
        for city in self.board.state.cities:
            if city.team in blind:
                spots[city.id], whose[city.id] = (city.lon, city.lat, 0.3), city.team
        flights = [(way, base, goal) for base in self._bases("fighters") for goal, (lon, lat, _) in spots.items() if (way := geo.distance(base.lon, base.lat, lon, lat)) < FIGHTER_WAY]
        if not flights:
            return None
        if all(goal in self._looked for _, _, goal in flights):         # Not all scouts got through, so once more
            self._looked.difference_update(spots)

        def appeal(flight: tuple[float, Unit, int]) -> tuple[int, float, float]:
            """First whoever has seen fewest scouts, then what the flight shows that nobody was sent to see yet."""
            way, base, goal = flight
            return -self._scouted[whose[goal]], sum(spots[id][2] for id in self._along(base, goal, spots) - self._looked), -way

        _, base, goal = max((flight for flight in flights if flight[2] not in self._looked), key=appeal)
        self._looked |= self._along(base, goal, spots)
        self._scouted[whose[goal]] += 1
        return self.toolbox.order([ref("u", base.id)], "attack", state="fighters", to="{:.2f},{:.2f}".format(*spots[goal][:2])).text

    @staticmethod
    def _along(base: Unit, goal: int, spots: Mapping[int, tuple[float, float, float]]) -> set[int]:
        """The spots that a fighter sees on its way to one of them."""
        to_lon, to_lat, _ = spots[goal]
        way, heading = geo.distance(base.lon, base.lat, to_lon, to_lat), geo.bearing(base.lon, base.lat, to_lon, to_lat)
        seen = set()
        for id, (lon, lat, _) in spots.items():
            ahead, beside = geo.track_offset(base.lon, base.lat, heading, lon, lat)
            if -SCOUT_SEES < ahead < way + SCOUT_SEES and abs(beside) < SCOUT_SEES:
                seen.add(id)
        return seen

    def _guard(self) -> str | None:
        """Sends two fighters at the enemy bomber that is nearest to our people."""
        bombers = [enemy for enemy in self.board.state.enemies if enemy.type == "bomber" and enemy.visible and enemy.id not in self._looked]
        home = self._home()
        for bomber in sorted(bombers, key=lambda enemy: geo.distance(enemy.lon, enemy.lat, *home)):
            near = min(self._bases("fighters"), key=lambda base: geo.distance(base.lon, base.lat, bomber.lon, bomber.lat), default=None)
            if near and geo.distance(near.lon, near.lat, bomber.lon, bomber.lat) < FIGHTER_WAY / 2:
                self._looked.add(bomber.id)
                return self.toolbox.order([ref("u", near.id)], "attack", state="fighters", target=ref("e", bomber.id), count=2).text
        return None

    def _hunt_ships(self) -> str | None:
        """Sends a bomber at a ship that we see, from the base that is nearest to it."""
        ships = [enemy for enemy in self.board.state.enemies if enemy.type in ("carrier", "battleship", "sub") and enemy.visible]
        bases = [base for base in self._free("airbase", "carrier") if (base.bombers or 0) > 0 and not base.queue]
        pairs = [(geo.distance(base.lon, base.lat, ship.lon, ship.lat), base, ship) for base in bases for ship in ships]
        way, base, ship = min(pairs, key=lambda pair: pair[0], default=(180.0, None, None))
        if base is None or ship is None or way > 60:
            return None
        return self.toolbox.order([ref("u", base.id)], "attack", state="bombers", target=ref("e", ship.id)).text

    # -----------------------------------------------------------------------------------------------------------------
    # Nuclear weapons

    def _strike(self) -> str | None:
        """Submarines first, with all that is worth it: whoever hits a city first gets the points for it. What the silos do is a matter of orders."""
        board, orders, ending = self.board, self.doctrine, self.board.status.victory_timer is not None
        broken = self._end_broken_truces() if orders.release == "when_attacked" else None
        if broken:                                          # They are enemies from the next look on, and it is due again then
            self._next.pop("strike", None)
            return broken
        since = board.time - DEFCON_1
        silos = [enemy for enemy in board.state.enemies if enemy.type == "silo"]
        firing = {silo.id for silo in silos if silo.state not in (None, "defend")}
        if not self._enemies() or not self._may_fire():
            return None
        late = ending or since > LATE
        self._strikes += 1
        guns = self._free("sub", "silo")
        busy: set[int] = set()

        def volley(type: str, state: str, least: float, only: Collection[int] | None = None, most: int | None = None) -> str | None:
            able = [gun for gun in guns if gun.type == type][:most]
            return self._volley([gun for gun in able if gun.id not in busy and (gun.state == state or not gun.queue)], state, least, only, busy)

        revenge = orders == self._last_will                 # Until a commander is back and changes the orders
        everything = late and orders.ending == "fire_everything" or revenge
        rest = 0.0 if everything else 0.3                   # Even at empty cities: the match only ends when most missiles are gone
        # The silos defend as long as that is worth more. But the match also waits for what is in them
        everything = everything and (revenge and orders.silos == "all_out" or (revenge or ending or since > QUIET) and not self._much_incoming())
        done = []
        if orders.mirv != "never":                          # These first, and rather too many than too few: the match does not wait until they are gone
            least = 0.0 if revenge else 0.2 if late else 0.5
            done.append(volley("sub", "mirv", least, None if orders.mirv == "at_once" or late else firing))
        done.append(volley("sub", "launch", rest))
        if orders.doomsday != "never" and (orders.doomsday == "at_once" or everything):
            done.append(volley("silo", "doomsday", rest))
        elif orders.doomsday == "reserve" and (soon := self._in_time(silo for silo in silos if silo.id in firing)):
            done.append(volley("silo", "doomsday", 0.3, soon))      # A silo that fires them does not defend for six minutes, so only as many as it takes
        if orders.silos != "defend" or everything:
            # Silos that are ordered to fire do so until they are empty: what waits in them may burn there. Those that somebody fires by hand belong to the half that fires
            by_hand = sum(silo.id in self._taken and silo.state != "defend" for silo in board.units("silo"))
            done.append(volley("silo", "launch", 0.0, None, max(0, len(board.units("silo")) // 2 - by_hand) if orders.silos == "half" and not everything else None))
        if orders.bombers == "strike" and self._strikes % 3 == 1:
            done.append(self._bombers(rest))
        idle = [gun for gun in guns if gun.type == "silo" and gun.state != "defend" and not gun.queue and gun.id not in busy and gun.id not in self._just_ordered()]
        if idle:                                            # They only go back by themselves when their usual missiles are gone
            self.toolbox.order([ref("u", silo.id) for silo in idle], "set_state", state="defend")
        return " ".join(filter(None, done)) or None

    def _count_magazines(self) -> None:
        """Has the board find out what each silo and submarine holds. It remembers that until the unit uses its second magazine."""
        for unit in self._free("sub", "silo"):
            self.board.arsenal.magazine(unit)

    def _in_time(self, silos: Iterable[Enemy]) -> set[int]:
        """Those that our silos can hit while most of their missiles are still in them."""
        guns = self._free("silo")
        return {silo.id for silo in silos if any(geo.nuke_time(geo.distance(gun.lon, gun.lat, silo.lon, silo.lat)) < IN_TIME for gun in guns)}

    def _just_ordered(self) -> set[int]:
        """Units whose orders the game may not show yet."""
        return {id for id, when in self.toolbox.touched.items() if self.board.time - when < 45}

    def _end_broken_truces(self) -> str | None:
        """Under the order to strike back when we are attacked: whoever has hit our land with nuclear weapons in spite of a ceasefire has ended it, and our own units would
        not fire at him otherwise. Not if the orders spare him by name. Under other orders it is the commander's to decide, and his brief tells him."""
        over = [team for team in self.board.state.teams if team.we_ceasefire and not team.ally and self._wounds[team.id] and f"t{team.id}" not in self.doctrine.spare]
        for team in over:
            self.board.client.ceasefire(team.id, False)
        return f"{' and '.join(f't{team.id} {team.name}' for team in over)} hit our land with nuclear weapons, so the ceasefire is over." if over else None

    def _may_fire(self) -> bool:
        """Whether the orders let us use nuclear weapons now. We are attacked when an enemy fires, whomever he fires at, and when anybody's nuclear weapon hits our land: also that of
        somebody with whom we have a ceasefire, who is no enemy as long as he keeps it."""
        ending, enemies = self.board.status.victory_timer is not None, {team.id for team in self.board.enemies()}
        silos = [enemy.state not in (None, "defend") for enemy in self.board.state.enemies if enemy.type == "silo"]
        attacked = self._land_hit is not None or any(launch.team in enemies for launch in self.board.launches)
        return {"at_once": True, "when_attacked": attacked or ending, "after_their_silos": bool(silos) and 2 * sum(silos) >= len(silos) or ending, "hold": False}[self.doctrine.release]

    def _volley(self, guns: Collection[Unit], state: str, least: float, only: Collection[int] | None, busy: set[int]) -> str | None:
        """Empties one magazine of some silos or submarines: every missile goes where it is worth most, until that is less than `least`.

        `only`: nothing but these targets. Whoever fires is `busy` then."""
        ready = []
        for gun in guns:
            mode = next((mode for mode in self.board.modes(gun.type) if mode.name == state), None)
            stock = self.board.arsenal.magazine(gun)
            left = stock.launch if state == "launch" else stock.extra
            if mode and left > 0:
                wait = gun.busy_for + gun.queue * mode.reload if gun.state == state else mode.prepare
                ready.append(Gun(gun.id, gun.lon, gun.lat, wait, mode.reload, left))
        targets = [target for target in [*self._things(), *self._places()] if only is None or target.id in only]
        prospect = self._prospect(targets)
        shots = plan(ready, targets, prospect, state == "mirv", least, lambda target: self._order(target, prospect.worth(target.id)))
        if not shots:
            return None
        used = Counter(shot.gun for shot in shots)
        busy.update(used)
        self.toolbox.order([ref("u", id) for id in used], "set_state", state=state)
        in_state = {unit.id for unit in self.board.units() if unit.id in used and unit.state == state}
        shots = [shot for shot in shots if shot.gun in in_state]        # The others were destroyed, or the game takes its time. They get their orders the next time
        errors = self.board.client.batch([("attack", {"id": shot.gun, **order_for(shot.aim)}) for shot in shots])
        fired = [shot for shot, error in zip(shots, errors) if not error]
        for shot in fired:
            falls = prospect.falls(shot.aim, state == "mirv")
            self._aimed += [(self.board.time + 60 + 1.15 * shot.after, id) for id in falls if id >= 0]
            self._blind.update(id for id in falls if id < 0)
        if self.doctrine == self._last_will:
            self._avenged += len(fired)
        if not fired:
            return f"No missile ({state}) could be fired: {errors[0].message if errors and errors[0] else 'the units did not change their state'}"
        units = plural(len({shot.gun for shot in fired}), next(gun.type for gun in guns if gun.id == fired[0].gun))
        blind = sum(isinstance(shot.aim, Place) for shot in fired)
        return f"{plural(len(fired), 'missile')} ({state}) ordered from {units} at {plural(len({shot.aim.id for shot in fired}), 'target')}, " + \
            (f"{blind} of them at places where silos probably stand, " if blind else "") + f"{sum(gun.left for gun in ready) - len(shots)} left."

    def _bombers(self, least: float) -> str | None:
        """Sends bombers with nuclear missiles at the best targets within their reach."""
        bases = [base for base in self._free("airbase", "carrier") if min(base.bombers or 0, base.nukes or 0) > base.queue]
        things = self._things()
        prospect = self._prospect(things)
        gain = {thing.id: prospect.gain([thing.id]) for thing in things}
        near = [thing for thing in things if gain[thing.id] >= least and any(geo.distance(base.lon, base.lat, thing.lon, thing.lat) < 130 for base in bases)]
        if not near:
            return None
        best = sorted(near, key=lambda thing: (self._order(thing, prospect.worth(thing.id)), -gain[thing.id]))[:4]
        return self.toolbox.strike([ref("e", thing.id) for thing in best], 1, units=[ref("u", base.id) for base in bases]).text

    def _things(self) -> list[Target]:
        """Everything that we may fire a missile at, and that somebody of us has seen."""
        teams, spared = {team.id for team in self._enemies()}, self._spared()
        things: list[Target] = [city for city in self.board.enemy_cities() if city.id not in spared]
        return things + [enemy for enemy in self.board.state.enemies if enemy.type in BUILDINGS and enemy.team in teams and enemy.id not in spared]

    def _spared(self) -> set[int]:
        """Cities and buildings that nothing of ours may hit, not even one of the warheads that a MIRV spreads."""
        teams = {team.id for team in self._enemies()}
        things: list[City | Enemy] = [*self.board.state.cities, *self.board.state.enemies]
        return {thing.id for thing in things if thing.team not in teams or ref("e", thing.id) in self.doctrine.spare}

    def _look_for_silos(self) -> None:
        """Remembers which silos we have seen, and where we have looked and seen none."""
        self._silos.update((enemy.id, enemy) for enemy in self.board.state.enemies if enemy.type == "silo")
        eyes = [(unit.lon, unit.lat, unit.radar - BLAST) for unit in self.board.units() if unit.radar > BLAST]
        self._empty |= {place.id for place in self._places() if any(geo.distance(place.lon, place.lat, lon, lat) < sees for lon, lat, sees in eyes)}

    def _places(self) -> list[Place]:
        """Where silos of computer players probably stand that nobody has seen."""
        places: list[Place] = []
        if not self.use_habits:
            return places
        for team in self._enemies():
            seen = [silo for silo in self._silos.values() if silo.team == team.id]
            if team.kind == "cpu" and len(seen) < SILOS_EACH * len(team.territories):
                places += [Place(id, team.id, lon, lat, chance) for land in team.territories for id, lon, lat, chance in habits.silos(land)
                           if id not in self._empty and all(geo.distance(lon, lat, silo.lon, silo.lat) > APART for silo in seen)]
        return places

    def _prospect(self, targets: Collection[Target]) -> Prospect:
        friends = {self.board.me, *(team.id for team in self.board.state.teams if team.ally)}
        return Prospect(targets, [city for city in self.board.state.cities if city.team not in friends], self._coming(), self._spared())

    def _order(self, thing: Target, worth: float) -> tuple[int, int]:
        """What decides before the worth does: the place in the orders, and whether cities or silos come first."""
        silo = not isinstance(thing, City) and thing.type == "silo" and worth > 0
        return self._rank(thing), int(silo) if self.doctrine.aim == "cities" else int(not silo) if self.doctrine.aim == "silos" else 0

    def _coming(self) -> Counter[int]:
        """How many warheads of ours are on their way to each target, or are ordered."""
        self._aimed = [(when, id) for when, id in self._aimed if when > self.board.time]
        return (Counter(id for _, id in self._aimed) | Counter(self.board.on_the_way())) + self._blind

    def _much_incoming(self) -> bool:
        return sum(track.warheads for track in self.board.tracks.values()) > 6
