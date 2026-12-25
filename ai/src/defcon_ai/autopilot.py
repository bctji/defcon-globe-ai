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
from typing import Callable, Collection, Literal, Sequence

from . import geo
from .arsenal import HITS_NEEDED, spread
from .board import Board, nuclear_hit, ref
from .doctrine import DEAD_HAND_AFTER, DEFCON_1, Doctrine
from .errors import ApiError
from .models import BUILDINGS, City, Enemy, Fleet, Team, Unit, UnitDetails
from .places import SEAS, Region
from .report import plural
from .toolbox import FUEL, Toolbox
from .tooling import ToolFailure

HANDS_OFF = 600.0               # Game seconds for which we leave a unit alone that somebody else gave an order
PAUSE = 200.0                   # Game seconds without a step after which it was somebody else who played
LATE = 1500.0                   # Seconds after DEFCON 1 from which on the end is near
SILOS_EACH = 6                  # What a territory has in the usual match
PLACES_AT_ONCE = 20             # More the game does not suggest
FIGHTER_WAY = 44.0              # Fuel of a fighter in degrees, and a little less
SCOUT_SEES = 6.0                # Degrees around a fighter
BUILDING_VALUES = {"silo": 3.0, "airbase": 0.25, "radar": 0.1}      # What a hit is worth, in millions of people in a city. Every silo that is left fires twenty missiles

SiloPolicy = Literal["auto", "defend", "hold"]
SILO_POLICIES: dict[str, str] = {
    "auto": "a silo goes back to defence when missiles come in and it has no orders left",
    "defend": "silos go back to defence as soon as missiles come in, even if that cancels orders",
    "hold": "silos stay as they are",
}


def _near(way: float) -> float:
    """How well something can be reached over so many degrees: 1 from close by, 0 from far away. A missile needs eight seconds for each."""
    return max(0.0, min(1.0, (60.0 - way) / 45.0))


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
        return [*self._defend(), *self._land(), *self._place_leftovers()]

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
    """`doctrine`: standing orders, which can be changed at any time. `fierceness` stands for them where nobody gives any: 0 waits to be attacked, 1 keeps nothing back."""

    def __init__(self, toolbox: Toolbox, fierceness: float = 0.5, seed: int | None = None, doctrine: Doctrine | None = None) -> None:
        self.toolbox = toolbox
        self.board: Board = toolbox.board
        self.fierceness = max(0.0, min(1.0, fierceness))
        self.random = random.Random(seed)
        self._doctrine = doctrine or Doctrine.of_fierceness(self.fierceness)
        self._next: dict[str, float] = {}           # When to do each kind of thing again, game time
        self._sent: dict[int, Region | None] = {}   # Fleet: the sea that it was sent to
        self._failed: Counter[str] = Counter()
        self._looked: set[int] = set()              # Cities that a scout was sent over, and bombers that fighters were sent at
        self._strikes = 0
        self._aimed: list[tuple[float, int]] = []   # Warheads that were ordered: when they should have come down, and on what
        self.heard: float | None = None             # Game time at which the commander was last heard, as the seat tells us. None: never in this match
        self.dead_hand_fired: float | None = None   # Game time at which the dead hand struck back in his place
        self._land_hit: float | None = None         # When the first nuclear weapon hit our land
        self._wounds: Counter[int] = Counter()      # Whose weapons did, and how many people each of them killed. Buildings count for little
        self._cities_hit: set[int] = set()
        self._buildings: dict[int, int] = {}        # Our own, and how whole they are
        self._last_event = 0
        self._last_step = -1e9                      # Game time
        self._ours: dict[int, float] = {}           # `touched` as we left it, so that we notice when somebody else gives orders
        self._taken: dict[int, float] = {}          # Units that got orders from somebody else, and when

    @property
    def doctrine(self) -> Doctrine:
        return self._doctrine

    @doctrine.setter
    def doctrine(self, orders: Doctrine) -> None:
        """New orders count from the next step on. Fleets get new places if the orders have anything to do with that."""
        before, self._doctrine = self._doctrine, orders
        if orders.dead_hand == "armed" != before.dead_hand and self.board.time > 0:
            self.heard = self.board.time                    # Whoever arms it is there
        if (before.submarines, before.fleets, before.first, before.spare) != (orders.submarines, orders.fleets, orders.first, orders.spare):
            self._sent.clear()

    def step(self) -> list[str]:
        """Does what is due now. Call it every second or so, after `board.refresh()`."""
        if self.board.status.phase != "playing" or self.board.status.speed == 0:        # Nobody can give orders in a match that stands still
            return []
        touched, now = self.toolbox.touched, self.board.time
        if abs(now - self._last_step) > PAUSE:              # We have just been given the controls, so everything is ours
            self._ours, self._taken = dict(touched), {}
        self._taken.update((id, when) for id, when in touched.items() if self._ours.get(id) != when)
        defcon = self.board.state.defcon
        done: list[str | None] = [self._dead_hand() if self.dead_hand_due() else None]
        if defcon > 3:
            done.append(self._due("build", 5, self.build_something))
        done.append(self._due("sail", 5, self._sail))
        if defcon <= 3:
            done.append(self._due("fly", 30, self._fly))
        if defcon <= 1:
            done.append(self._due("strike", 20, self._strike))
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
        """Our units of these types, without those that somebody else gave an order lately."""
        return [unit for unit in self.board.units(*types) if unit.id not in self._taken or self.board.time - self._taken[unit.id] > HANDS_OFF]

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
        """Keeps account of the nuclear weapons that hit our land. Only they can harm a city or a building."""
        board = self.board
        for event in board.events:
            if event.seq <= self._last_event:
                continue
            self._last_event = event.seq
            ours = nuclear_hit(event) and event.data.get("team") == board.me
            if not ours and not (event.event == "lost" and event.data.get("type") in BUILDINGS) or event.data.get("by") == board.me:
                continue
            if self._land_hit is None:
                self._land_hit = event.time
            if ours:
                self._cities_hit.add(int(event.data.get("id") or 0))
            if isinstance(event.data.get("by"), int):       # The game does not always know
                self._wounds[event.data["by"]] += 1 + int(event.data.get("deaths") or 0)
        buildings = {unit.id: unit.life for unit in board.units(*BUILDINGS)}
        hit = any(life < self._buildings.get(id, life) for id, life in buildings.items())
        self._buildings = buildings
        if hit and self._land_hit is None:                  # A silo stands five hits, and the game does not report the first four
            self._land_hit = board.time

    def _dead_hand(self) -> str:
        """Everything that is left goes at those who hit us, once in a match, whatever the other orders say."""
        self.dead_hand_fired = self.board.time
        foes = {team.id: team for team in self.board.state.teams if not team.ally}
        guilty = [id for id, _ in self._wounds.most_common() if id in foes]
        # Whoever did us nothing stays out of it. If nobody knows whose weapons they were, it goes at everybody whom the orders do not spare
        spare = [f"t{id}" for id in foes if id not in guilty] if guilty else self.doctrine.spare
        self._doctrine = dataclasses.replace(self.doctrine, release="at_once", first=[f"t{id}" for id in guilty], spare=spare, silos="all_out", mirv="at_once",
                                             doomsday="at_once", bombers="strike", ending="fire_everything")
        self._taken = {}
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
        return f"DEAD HAND: nothing heard from the commander{silence}, and {wounds}. Everything goes at {', then '.join(f't{id} {foes[id].name}' for id in guilty) or 'all enemies'}."

    # -----------------------------------------------------------------------------------------------------------------
    # Building up

    def build_something(self) -> str | None:
        """Places all units of one kind, or some fleets of one kind."""
        me = self.board.state.me
        left = dict(me.units_left) if me else {}
        for kind in ("silo", "radar", "airbase"):
            if left.get(kind) and self._failed[kind] < 5:   # There may be no room, but once is not proof of it
                try:
                    return self.toolbox.place(kind, min(left[kind], PLACES_AT_ONCE)).text       # type: ignore[arg-type]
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

    def _rank(self, thing: City | Enemy | Team) -> int:
        """The place of a target in the orders, 0 before all others. Whoever is not named comes after those who are."""
        first = self.doctrine.first
        team = thing.id if isinstance(thing, Team) else thing.team
        names = [f"t{team}"] if isinstance(thing, Team) else [ref("e", thing.id), f"t{team}"]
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
        """Sends one fleet to its place."""
        free = {unit.id: unit for unit in self._free("sub", "battleship", "carrier")}
        idle = [fleet for fleet in self.board.state.fleets if not fleet.moving and fleet.id not in self._sent and all(id in free for id in fleet.units)]
        if not self._enemies() or not idle:
            return None
        fleet = idle[0]
        goal = self._sea_for(fleet, bool(fleet.units) and all(free[id].type == "sub" for id in fleet.units))
        self._sent[fleet.id] = goal
        if not goal:
            return None
        return self.toolbox.order([ref("f", fleet.id)], "move", to=goal.name).text

    def _sea_for(self, fleet: Fleet, subs: bool) -> Region | None:
        """The best sea that nobody has yet and that the fleet can reach in time. None if it is best where it is."""
        where = self.doctrine.submarines if subs else self.doctrine.fleets
        rivals = self._rivals()
        if not rivals:
            return None
        home, enemy = self._home(), self._centre(rivals[0])
        taken = {sea.name for sea in self._sent.values() if sea}
        now = self.board.time
        time = max(DEFCON_1 - now, 600.0) if subs else 3600.0           # Submarines want to be there when they may fire
        reach = time * (geo.SUB_SPEED if subs else geo.SHIP_SPEED)
        people = self._people_to_visit(fleet) if where == "coasts" else []

        def appeal(lon: float, lat: float) -> float:
            if where == "coasts":
                return sum(count * _near(geo.distance(lon, lat, city.lon, city.lat)) for city, count in people)
            to_home = geo.distance(lon, lat, *home)
            return -to_home if where == "home" else -abs(geo.distance(lon, lat, *enemy) - 0.55 * geo.distance(*home, *enemy)) - 0.5 * to_home

        seas = [sea for sea in SEAS if sea.name not in taken and geo.distance(fleet.lon, fleet.lat, sea.lon, sea.lat) <= reach]
        for sea in sorted(seas, key=lambda sea: -appeal(sea.lon, sea.lat))[:8]:
            if where == "coasts" and appeal(sea.lon, sea.lat) < 1.05 * appeal(fleet.lon, fleet.lat):       # Hardly better than here
                break
            check = self.board.client.can_move_fleet(fleet.id, sea.lon, sea.lat)
            if check.get("ok") and (check.get("eta") or 0) < 1.1 * time:
                return sea
        return None

    def _people_to_visit(self, fleet: Fleet) -> list[tuple[City, float]]:
        """The enemy's cities, with as many people as other fleets do not have near them yet: so the fleets spread over all enemies."""
        chosen = {team.id for team in self._rivals()}
        others = [(sea.lon, sea.lat) for id, sea in self._sent.items() if sea and id != fleet.id]
        people = []
        for city in self.board.state.cities:
            if city.team in chosen:
                left = float(city.population)
                for lon, lat in others:
                    left *= 1 - 0.7 * _near(geo.distance(lon, lat, city.lon, city.lat))
                people.append((city, left))
        return people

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
        """Sends a fighter over the cities of an enemy whose silos we do not all know. Silos stand near cities, and it need not come back."""
        known = Counter(enemy.team for enemy in self.board.state.enemies if enemy.type == "silo")
        blind = [team.id for team in self._enemies() if known[team.id] < SILOS_EACH * max(1, len(team.territories))]
        cities = [city for city in self.board.state.cities if city.team in blind]
        if cities and all(city.id in self._looked for city in cities):
            self._looked.clear()                            # Not all scouts got through, so once more
        best: tuple[int, float, Unit, City] | None = None
        for base in self._bases("fighters"):
            for goal in cities:
                way = geo.distance(base.lon, base.lat, goal.lon, goal.lat)
                if way < FIGHTER_WAY and goal.id not in self._looked:
                    seen = len(self._along(base, goal, cities) - self._looked)
                    if best is None or (seen, -way) > (best[0], -best[1]):
                        best = (seen, way, base, goal)
        if best is None:
            return None
        _, _, base, goal = best
        self._looked |= self._along(base, goal, cities)
        return self.toolbox.order([ref("u", base.id)], "attack", state="fighters", to=f"{goal.lon:.2f},{goal.lat:.2f}").text

    @staticmethod
    def _along(base: Unit, goal: City, cities: Collection[City]) -> set[int]:
        """The cities that a fighter sees on its way."""
        way, heading = geo.distance(base.lon, base.lat, goal.lon, goal.lat), geo.bearing(base.lon, base.lat, goal.lon, goal.lat)
        seen = set()
        for city in cities:
            ahead, beside = geo.track_offset(base.lon, base.lat, heading, city.lon, city.lat)
            if -SCOUT_SEES < ahead < way + SCOUT_SEES and abs(beside) < SCOUT_SEES:
                seen.add(city.id)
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
        if not self._enemies() or not self._released(ending, bool(silos) and 2 * len(firing) >= len(silos)):
            return None
        late = ending or since > LATE
        self._strikes += 1
        guns = self._guns()
        busy: set[int] = set()

        def volley(type: str, state: str, least: float, only: Collection[int] | None = None, most: int | None = None) -> str | None:
            able = [gun for gun in guns if gun.type == type][:most]
            return self._volley([gun for gun in able if gun.id not in busy and (gun.state == state or not gun.queue)], state, least, only, busy)

        everything = late and orders.ending == "fire_everything" or self.dead_hand_fired is not None
        rest = 0.0 if everything else 0.3                   # Even at empty cities: the match only ends when most missiles are gone
        everything = everything and (ending and not self._much_incoming() or self.dead_hand_fired is not None)      # But the silos defend as long as they can
        done = [volley("sub", "mirv", 0.0 if self.dead_hand_fired is not None else 0.2 if late else 1.0, None if orders.mirv == "at_once" or late else firing) if orders.mirv != "never" else None,     # These do not count for that
                volley("sub", "launch", rest)]
        if orders.doomsday != "never" and (orders.doomsday == "at_once" or firing or everything):
            done.append(volley("silo", "doomsday", rest, None if orders.doomsday == "at_once" or everything else firing))
        if orders.silos != "defend" or everything:
            # Silos that are ordered to fire do so as long as there is anybody to hit: what waits in them may burn there
            done.append(volley("silo", "launch", min(rest, 0.02), None, len(board.units("silo")) // 2 if orders.silos == "half" and not everything else None))
        if orders.bombers == "strike" and self._strikes % 3 == 1:
            done.append(self._bombers(rest))
        idle = [gun for gun in guns if gun.type == "silo" and gun.state != "defend" and not gun.queue and gun.id not in busy and gun.id not in self._just_ordered()]
        if idle:                                            # They only go back by themselves when their usual missiles are gone
            self.toolbox.order([ref("u", silo.id) for silo in idle], "set_state", state="defend")
        return " ".join(filter(None, done)) or None

    def _guns(self) -> list[UnitDetails]:
        """Our silos and submarines with all that they have, without those that somebody else uses."""
        found = []
        for unit in self._free("sub", "silo"):
            try:
                found.append(self.board.client.unit(unit.id))
            except ApiError:                                # It has just been destroyed
                pass
        return found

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

    def _released(self, ending: bool, silos_fire: bool) -> bool:
        """Whether the orders let us use nuclear weapons now. We are attacked when an enemy fires, whomever he fires at, and when anybody's nuclear weapon hits our land: also
        that of somebody with whom we have a ceasefire, who is no enemy as long as he keeps it."""
        enemies = {team.id for team in self.board.enemies()}
        attacked = self._land_hit is not None or any(launch.team in enemies for launch in self.board.launches)
        return {"at_once": True, "when_attacked": attacked or ending, "after_their_silos": silos_fire or ending, "hold": False}[self.doctrine.release]

    def _volley(self, guns: Collection[UnitDetails], state: str, least: float, only: Collection[int] | None, busy: set[int]) -> str | None:
        """Empties one magazine of some silos or submarines: every missile goes where it is worth most, until that is less than `least`, and whoever hits soonest fires it.

        `only`: nothing but these targets. Whoever fires is `busy` then."""
        modes = {gun.id: mode for gun in guns if (mode := gun.option(state)) and mode.allowed and mode.left > 0}
        places = {gun.id: gun for gun in guns if gun.id in modes}
        ready = {id: places[id].busy_for + places[id].queue * mode.reload if places[id].state == state else mode.prepare for id, mode in modes.items()}
        targets = [thing for thing in self._things() if only is None or thing.id in only]
        prospect = _Prospect(self.board, self._coming(), self._spared())
        falls = {thing.id: prospect.falls(thing, state == "mirv") for thing in targets}
        shots: list[tuple[int, City | Enemy, float]] = []   # Who fires at what, and when it comes down
        used: Counter[int] = Counter()
        while any(used[id] < mode.left for id, mode in modes.items()):
            gain = {thing.id: prospect.gain(falls[thing.id]) for thing in targets}
            good = [thing for thing in targets if gain[thing.id] >= least]
            if not good:
                break
            aim = min(good, key=lambda thing: (self._order(thing, prospect.worth(thing.id)), -gain[thing.id], prospect.coming[thing.id]))
            when = {id: ready[id] + used[id] * mode.reload + geo.nuke_time(geo.distance(places[id].lon, places[id].lat, aim.lon, aim.lat)) for id, mode in modes.items() if used[id] < mode.left}
            gun = min(when, key=lambda id: when[id])
            shots.append((gun, aim, when[gun]))
            used[gun] += 1
            prospect.coming.update(falls[aim.id])
        if not shots:
            return None
        busy.update(used)
        self.toolbox.order([ref("u", id) for id in used], "set_state", state=state)
        in_state = {unit.id for unit in self.board.units() if unit.id in used and unit.state == state}
        shots = [shot for shot in shots if shot[0] in in_state]         # The others were destroyed, or the game takes its time. They get their orders the next time
        errors = self.board.client.batch([("attack", {"id": gun, "target": aim.id}) for gun, aim, _ in shots])
        fired = [shot for shot, error in zip(shots, errors) if not error]
        self._aimed += [(self.board.time + 60 + 1.15 * after, hit) for _, aim, after in fired for hit in falls[aim.id]]
        if not fired:
            return None
        left = sum(mode.left for mode in modes.values()) - sum(used.values())
        units = plural(len({gun for gun, _, _ in fired}), places[fired[0][0]].type)
        return f"{plural(len(fired), 'missile')} ({state}) ordered from {units} at {plural(len({aim.id for _, aim, _ in fired}), 'target')}, {left} left."

    def _bombers(self, least: float) -> str | None:
        """Sends bombers with nuclear missiles at the best targets within their reach."""
        bases = [base for base in self._free("airbase", "carrier") if min(base.bombers or 0, base.nukes or 0) > base.queue]
        prospect = _Prospect(self.board, self._coming(), self._spared())
        gain = {thing.id: prospect.gain([thing.id]) for thing in self._things()}
        near = [thing for thing in self._things() if gain[thing.id] >= least and any(geo.distance(base.lon, base.lat, thing.lon, thing.lat) < 130 for base in bases)]
        if not near:
            return None
        best = sorted(near, key=lambda thing: (self._order(thing, prospect.worth(thing.id)), -gain[thing.id]))[:4]
        return self.toolbox.strike([ref("e", thing.id) for thing in best], 1, units=[ref("u", base.id) for base in bases]).text

    def _things(self) -> list[City | Enemy]:
        """Everything that we may fire a missile at."""
        teams, spared = {team.id for team in self._enemies()}, self._spared()
        things: list[City | Enemy] = [city for city in self.board.enemy_cities() if city.id not in spared]
        return things + [enemy for enemy in self.board.state.enemies if enemy.type in BUILDING_VALUES and enemy.team in teams and enemy.id not in spared]

    def _spared(self) -> set[int]:
        """Cities and buildings that nothing of ours may hit, not even one of the warheads that a MIRV spreads."""
        teams = {team.id for team in self._enemies()}
        things: list[City | Enemy] = [*self.board.state.cities, *self.board.state.enemies]
        return {thing.id for thing in things if thing.team not in teams or ref("e", thing.id) in self.doctrine.spare}

    def _order(self, thing: City | Enemy, worth: float) -> tuple[int, int]:
        """What decides before the worth does: the place in the orders, and whether cities or silos come first."""
        silo = isinstance(thing, Enemy) and thing.type == "silo" and worth > 0
        return self._rank(thing), int(silo) if self.doctrine.aim == "cities" else int(not silo) if self.doctrine.aim == "silos" else 0

    def _coming(self) -> Counter[int]:
        """How many warheads of ours are on their way to each target, or are ordered."""
        self._aimed = [(when, id) for when, id in self._aimed if when > self.board.time]
        return Counter(id for _, id in self._aimed) | Counter(self.board.on_the_way())

    def _much_incoming(self) -> bool:
        return sum(track.warheads for track in self.board.tracks.values()) > 6


class _Prospect:
    """What will be left of the enemies when everything has come down that flies or is ordered, and what one more missile would be worth then."""

    def __init__(self, board: Board, coming: Counter[int], spared: set[int]) -> None:
        self.coming, self.spared = Counter(coming), spared
        self.things: dict[int, City | Enemy] = {city.id: city for city in board.state.cities}
        self.things.update((enemy.id, enemy) for enemy in board.state.enemies)
        friends = {board.me, *(team.id for team in board.state.teams if team.ally)}
        self.cities = [city for city in board.state.cities if city.team not in friends]             # Those that a MIRV may hit, whether we want that or not

    def falls(self, aim: City | Enemy, splits: bool) -> list[int]:
        """Everything that a missile at this target hits."""
        return [aim.id, *(city.id for city in spread(aim.lon, aim.lat, self.cities))] if splits else [aim.id]

    def worth(self, id: int) -> float:
        """What one more hit is worth, in millions of people: each one on a city kills half of those who are left."""
        thing = self.things[id]
        if isinstance(thing, City):
            return thing.population / 1e6 * 0.5 ** self.coming[id]
        return BUILDING_VALUES.get(thing.type, 0.0) if self.coming[id] < HITS_NEEDED.get(thing.type, 0) else 0.0

    def gain(self, hits: Collection[int]) -> float:
        """The same for all that a missile hits. Less than nothing if it must not be fired, because it would hit somebody whom we spare."""
        return -1.0 if any(id in self.spared for id in hits) else sum(self.worth(id) for id in hits)
