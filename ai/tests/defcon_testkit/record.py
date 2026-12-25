"""Makes the tapes in `recorded/data` with a real game client. Needs one (found as `defcon client start` finds it), and time.

    python -m defcon_testkit.record --list
    python -m defcon_testkit.record lobby tools commands      # these
    python -m defcon_testkit.record all                       # every one of them: about 20 minutes, most of it for the two matches

Every session starts game clients of its own, plays its script against computer players, and writes one tape. No two recordings are the
same, because the computer players are not: after a new one, let the golden files follow and read what has changed in them (see
README.md in the folder of the tests).
"""

from __future__ import annotations

import argparse
import dataclasses
import socket
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from defcon_ai import cli, geo, launcher, session
from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.board import Board, city_ref, ref
from defcon_ai.client import GameClient
from defcon_ai.cockpit import GAME_TOOLS
from defcon_ai.doctrine import DEAD_HAND_AFTER, DEFCON_1, Doctrine
from defcon_ai.errors import DefconError
from defcon_ai.models import Status
from defcon_ai.places import CLOSED_SEAS, SEAS
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import tools_of

from . import DATA
from .proxy import RecordingProxy
from .tape import ENDING, NOBODY, Recorder, Tape, thin

MOST_IMPACTS = 40                   # Missiles that are asked about one by one in a moment
PICTURE = (140, 70)                 # Large enough to be a picture, and small enough for a tape


# ---------------------------------------------------------------------------------------------------------------------
# The studio


class Studio:
    """Game clients of our own for one session. `game` talks to the first of them, and everything it says is recorded."""

    def __init__(self, title: str, names: Sequence[str] = ("Tester",), ports: Sequence[int] = (), eyes: bool = False) -> None:
        self.title, self.names, self.ports, self.eyes = title, names, ports, eyes
        self.recorder = Recorder()
        self.clients: list[launcher.ClientInfo] = []
        self.others: list[GameClient] = []

    def __enter__(self) -> "Studio":
        try:
            for index, name in enumerate(self.names):
                port = self.ports[index] if index < len(self.ports) else launcher.free_port(0)
                if _somebody_at(port):              # The launcher would take whoever answers there for the client that it started
                    raise SystemExit(f"Port {port} is in use.")
                self.clients.append(launcher.start(name=name, port=port, eyes=self.eyes))
            self.proxy = RecordingProxy(("127.0.0.1", self.clients[0].port), self.recorder)
            self.game = GameClient(port=self.proxy.port, name="recorder")
            self.others = [GameClient(port=info.port, name="somebody else") for info in self.clients[1:]]
            for client in (self.game, *self.others):
                client.connect()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        for client in (getattr(self, "game", None), *self.others):
            if client:
                client.close()
        if getattr(self, "proxy", None):
            self.proxy.close()
        for info in self.clients:
            launcher.stop(info)

    def say(self, text: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {self.title}: {text}", flush=True)

    # -- Marks on the tape

    def moment(self, name: str, about: str, pause: bool = True, seas: bool = False) -> None:
        """Stops the match, asks the game everything that a tool could want to know, and lets it go on at the speed it had. `seas`: also
        whether each fleet can go to each sea that we have a name for."""
        speed = int(self.game.status().speed)
        if pause and speed:
            change_speed(self.game, 0)
        self.recorder.note(moment=name, about=about)
        asked = census(self.game, seas)
        self.recorder.note(moment=None)
        if pause and speed:
            change_speed(self.game, speed)
        self.say(f"moment {name}: {asked} questions")

    def call(self, what: dict[str, Any], action: Callable[[], Any]) -> Any:
        """Carries something out, with a note on the tape of what it was. A refusal is an answer like any other."""
        self.recorder.note(call=what)
        try:
            answer = action()
        except DefconError as error:
            answer = f"! {error.message}"
        finally:
            self.recorder.note(call=None)
        text = getattr(answer, "text", answer)
        self.say(f"{what} -> {str(text)[:160]!r}")
        return answer

    def tape(self, every: float) -> Tape:
        hello = self.game.server.raw if self.game.server else {}
        return Tape({"title": self.title, "made": time.strftime("%Y-%m-%d"), "by": "python -m defcon_testkit.record", "game": hello}, thin(self.recorder.entries, every))


def _somebody_at(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def change_speed(game: GameClient, speed: int, patience: float = 5.0) -> None:
    game.set_speed(speed)
    give_up = time.monotonic() + patience
    while time.monotonic() < give_up:
        status = game.status()
        if status.phase != "playing" or status.speed == speed:
            return
        time.sleep(0.05)
    raise DefconError(f"The match does not run at speed {speed}.")


class AnotherCourse(Exception):
    """This match has not become what the tests need, and it takes another one."""


def pass_time(board: Board, until: Callable[[Board], bool], act: Callable[[], object] = lambda: None, longest: float = 600.0) -> bool:
    """Looks twice a second and lets `act` act, until something is true or the match is over. Returns whether it became true."""
    give_up = time.monotonic() + longest
    while time.monotonic() < give_up:
        if board.refresh().phase != "playing":
            return until(board)
        if until(board):
            return True
        act()
        time.sleep(0.5)
    return False


def begin(game: GameClient, territory: str, computer_players: int, speed: int = 20, **options: Any) -> Status:
    """A match against computer players that may be paused."""
    session.host(game, "Recorded match", None, computer_players, {"SlowestSpeed": 0, **options}, 6 if computer_players > 2 else None)
    session.enter_lobby(game, "Tester", [territory], None, True)
    status = game.wait_for_phase("playing", timeout=30.0)
    change_speed(game, speed)
    return status


# ---------------------------------------------------------------------------------------------------------------------
# Everything that can be asked


def census(game: GameClient, seas: bool = False) -> int:
    """Asks for everything that the tools ask for: the state, every unit, what the first of each kind can shoot at in each of its states,
    where things could be placed and fleets could go, distances, missiles. Returns the number of questions."""
    asked = 0

    def ask(method: str, **params: Any) -> Any:
        nonlocal asked
        asked += 1
        try:
            return game.request(method, params or None)
        except DefconError:
            return None

    status, state = ask("status"), ask("state") or {}
    ask("state", sections=["earth"])
    newest = (ask("events", since=0, limit=1) or {}).get("newest") or 0
    seen = 0
    while seen < newest:                            # The tape has to have every event once, also those of before the recording
        batch = ask("events", since=seen, limit=500) or {}
        if not batch.get("events"):
            break
        seen = batch["events"][-1]["seq"]
    ask("options")
    ask("screenshot")

    units: list[dict[str, Any]] = state.get("units") or []
    states = {unit["id"]: [entry["name"] for entry in (ask("unit", id=unit["id"]) or {}).get("states") or []] for unit in units}
    chosen: dict[int, dict[str, Any]] = {}
    for kind in dict.fromkeys(unit["type"] for unit in units):
        group = [unit for unit in units if unit["type"] == kind]
        armed = [unit for unit in group if (unit.get("nukes") or 0) > unit.get("queue", 0)]
        chosen.update((unit["id"], unit) for unit in [*group[:1], *armed[:1]])
    for unit in chosen.values():
        ask("targets", id=unit["id"], limit=40)
        for name in states[unit["id"]]:
            ask("targets", id=unit["id"], state=name, limit=40)
    ask("unit", id=NOBODY["id"])
    ask("targets", id=NOBODY["id"], limit=40)
    ask("impact", id=NOBODY["id"])

    mine = [city for city in state.get("cities") or [] if city["team"] == (status or {}).get("team")]
    others = [city for city in state.get("cities") or [] if city["team"] != (status or {}).get("team")]
    if mine and others:
        home, away = mine[0], others[0]
        for a, b in ((home, away), (away, home), (home, home), ({"lon": 179.5, "lat": 10.0}, {"lon": -179.5, "lat": 10.0}), ({"lon": 0.0, "lat": 89.0}, {"lon": 180.0, "lat": 89.0}),
                     ({"lon": -20.0, "lat": 50.0}, {"lon": -40.0, "lat": 40.0}), ({"lon": 0.0, "lat": 0.0}, {"lon": 179.0, "lat": 0.0})):      # The last one tells a board how fast things move
            ask("measure", **{"from": {"lon": a["lon"], "lat": a["lat"]}, "to": {"lon": b["lon"], "lat": b["lat"]}})
        for place in (home, away):
            ask("coverage", lon=place["lon"], lat=place["lat"])
        left = ((state.get("me") or {}).get("units_left") or {})
        for kind in ("silo", "radar", "airbase", "battleship", "carrier", "sub"):
            ask("suggest_placement", type=kind, count=max(1, left.get(kind, 0)))
            ask("can_place", type=kind, lon=home["lon"], lat=home["lat"])
        ask("can_place", type="silo", lon=away["lon"], lat=away["lat"])
        for fleet in state.get("fleets") or []:
            for lon, lat in ((3.0, 67.0), (-40.0, 40.0), (home["lon"], home["lat"]), *((sea.lon, sea.lat) for sea in [*SEAS, *CLOSED_SEAS] if seas)):
                ask("can_move_fleet", fleet=fleet["id"], lon=lon, lat=lat)
    ask("can_move_fleet", fleet=NOBODY["fleet"], lon=3.0, lat=67.0)

    missiles = state.get("nukes") or []
    foreign = sorted((missile for missile in missiles if not missile["mine"]), key=lambda missile: missile["impact_in"] if missile.get("impact_in") is not None else 1e9)
    for missile in [*foreign[:MOST_IMPACTS], *[missile for missile in missiles if missile["mine"]][:5]]:
        ask("impact", id=missile["id"])
    return asked


# ---------------------------------------------------------------------------------------------------------------------
# The life of a match


@dataclasses.dataclass
class Stage:
    name: str
    about: str
    reached: Callable[[Board], bool]


def inbound(board: Board) -> int:
    return int((board.state.raw.get("threats") or {}).get("inbound") or 0)


def happened(board: Board, *kinds: str, **data: Any) -> int:
    return sum(1 for event in board.events if event.event in kinds and all(event.data.get(name) == value for name, value in data.items()))


STAGES = [
    Stage("defcon5_empty", "The match has just begun, nothing is placed", lambda board: True),
    Stage("defcon5_placed", "Everything is placed, nothing moves", lambda board: board.state.me is not None and not any(board.state.me.units_left.values())),
    Stage("defcon4_sailing", "Some fleets sail, others wait", lambda board: board.state.defcon == 4 and sum(fleet.moving for fleet in board.state.fleets) >= 2),
    Stage("defcon3_scouting", "Fighters look for the enemy's silos", lambda board: board.state.defcon == 3 and len(board.units("fighter")) >= 2 and board.time > 800),
    Stage("defcon3_fighting", "Fleets and aircraft fight", lambda board: board.state.defcon == 3 and board.time > (1000 if happened(board, "lost", "destroyed") >= 5 else 1150)),
    Stage("defcon2_waiting", "The last quiet minutes", lambda board: board.state.defcon == 2 and board.time > 1500),
    Stage("defcon1_begins", "Nuclear weapons are allowed since this moment", lambda board: board.state.defcon == 1),
    Stage("defcon1_strike", "Our strike is under way", lambda board: sum(missile.mine for missile in board.state.nukes) >= 10),
    Stage("defcon1_incoming", "Missiles come in, and it is known where to", lambda board: inbound(board) >= 5),
    Stage("defcon1_cities_hit", "Our cities are hit", lambda board: happened(board, "city_hit", team=board.me) >= 4),
    Stage("defcon1_late", "Much is destroyed on both sides", lambda board: board.time > 2900),
    Stage("victory_timer", "Few missiles are left in the world, the match will end", lambda board: board.status.victory_timer is not None),
]


def record_match(studio: Studio, territory: str = "europe", stages: Sequence[Stage] = tuple(STAGES), reckless: bool = True) -> None:
    """The autopilot plays, and the match is stopped at its turning points. `reckless`: all silos launch at DEFCON 1 and none goes back to
    defence, so that our cities are hit for certain. Afterwards the same game client begins another match."""
    game = studio.game
    studio.recorder.note(moment="idle", about="No match yet")
    game.status()
    game.events(0, 500)
    studio.recorder.note(moment=None)
    session.host(game, "Recorded match", None, 2, {"SlowestSpeed": 0})
    session.enter_lobby(game, "Tester", [territory], None, None)
    studio.recorder.note(moment="lobby", about="Two computer players are there, we have chosen our territory")
    game.status()
    game.options()
    studio.recorder.note(moment=None)
    game.ready()
    game.wait_for_phase("playing")

    board = Board(game)
    tools = Toolbox(board)
    reflexes, pilot = Reflexes(tools, "hold" if reckless else "auto"), Autopilot(tools, seed=5)
    board.refresh()
    waiting = list(stages)
    studio.moment("defcon5_empty", waiting.pop(0).about, pause=False)
    change_speed(game, 20)
    sent_out = launched = False

    def look_and_act() -> None:
        nonlocal sent_out, launched
        for stage in list(waiting):
            if stage.reached(board):
                waiting.remove(stage)
                studio.moment(stage.name, stage.about)
                board.refresh()
        done = [*reflexes.run(), *pilot.step()]
        if board.state.defcon == 4 and not sent_out:                        # The autopilot keeps fleets at home if the enemy is far away
            sent_out = True
            done += send_out(tools)
        if reckless and board.state.defcon == 1 and not launched:
            launched = True
            cities = sorted(board.enemy_cities(), key=lambda city: -city.population)[:20]
            targets = [ref("e", enemy.id) for enemy in board.state.enemies if enemy.type == "silo"] + [city_ref(city.id) for city in cities]
            done.append(tools.strike(targets, 6, weapons="silos", all_out=True).text)
        for text in done:
            studio.say(f"{board.time:.0f} {text[:140]}")

    if not pass_time(board, lambda board: board.status.phase == "finished", look_and_act, longest=900):
        raise AnotherCourse(f"The match does not end. After {board.time:.0f} s the victory timer {'has not begun' if board.status.victory_timer is None else 'is still running'}.")
    if waiting:
        raise AnotherCourse(f"The match is over, and it never came to {', '.join(stage.name for stage in waiting)}.")
    studio.moment("finished", "The match is over", pause=False)

    # The same game client plays another match: its events go on counting, its clock begins again
    game.leave()
    game.wait_for_phase("idle")
    begin(game, "africa", 1)
    second = Board(game)
    second.refresh()
    builder = Autopilot(Toolbox(second), seed=6)
    pass_time(second, lambda board: board.state.me is not None and not any(board.state.me.units_left.values()), lambda: builder.step(), longest=60)
    studio.moment("second_match", "Another match in the same game client, at DEFCON 5")


def record_wreck(studio: Studio) -> None:
    """A false alarm: long before anybody may fire a nuclear weapon, an aircraft that was shot down falls on a city of ours. The game counts the dead and does not say whose fault it was. In the match of
    the tape "perimeter" a dead hand took such a wreck for an attack, and began the war that everybody had held back. Left to chance it is rare, so a guest sends his fighters over Kyiv until our silos
    have brought one down there."""
    game, guest = studio.game, studio.others[0]
    port = game.host_game("Recorded match", None, 3, {"SlowestSpeed": 0})
    game.wait_for_phase("lobby")
    session.join(guest, f"127.0.0.1:{port}")
    game.add_ai()
    session.enter_lobby(game, "Tester", ["europe"], None)
    session.enter_lobby(guest, "Guest", ["russia"], None)
    for client in (guest, game):
        client.ready()
    for client in (guest, game):
        client.wait_for_phase("playing")
        client.set_speed(20)
    board, his = Board(game), Board(guest)
    tools, orders = Toolbox(board), Doctrine(release="hold", fighters="guard")
    ours = (Reflexes(tools), Autopilot(tools, seed=5, doctrine=orders))
    visitor = Toolbox(his)
    his.refresh()
    visitor.place("airbase", 4, "towards Kyiv")
    his_pilot = Autopilot(visitor, seed=6, doctrine=Doctrine(release="hold", fighters="stay", bombers="stay"))

    def wreck() -> float | None:
        return next((event.time for event in board.events if event.event == "city_hit" and event.data["team"] == board.me and event.data.get("by") is None), None)

    def play() -> None:
        his.refresh()
        his_pilot.step()
        if his.state.defcon == 3 and wreck() is None:
            try:
                visitor.order(["all airbases"], "attack", state="fighters", to="Kyiv")
            except DefconError:                         # They have none left for the moment
                pass
        for text in [*ours[0].run(), *ours[1].step()]:
            studio.say(f"{board.time:.0f} {text[:140]}")

    latest = DEFCON_1 - DEAD_HAND_AFTER - 10.0          # So that five minutes are over when DEFCON 1 begins, as they were in that match
    pass_time(board, lambda board: wreck() is not None or board.time > latest, play, longest=300)
    fell = wreck()
    if fell is None or fell > latest:
        raise AnotherCourse(f"Until {board.time:.0f} s no wreck has fallen on a city of ours.")
    studio.moment("wreck", "An aircraft that was shot down has fallen on a city of ours. Nobody may fire nuclear weapons yet")
    pass_time(board, lambda board: board.state.defcon == 1, play, longest=120)
    studio.moment("defcon1_begins", "More than five minutes later. Nuclear weapons are allowed since this moment, and nobody has fired one")


def send_out(tools: Toolbox) -> list[str]:
    """Every second fleet that lies still goes to a sea that is a while away."""
    done = []
    taken: set[str] = set()
    for fleet in [fleet for fleet in tools.board.state.fleets if not fleet.moving][::2]:
        for sea in sorted(SEAS, key=lambda sea: abs(geo.distance(fleet.lon, fleet.lat, sea.lon, sea.lat) - 20)):       # noqa: B023 - used at once
            if sea.name not in taken and tools.client.can_move_fleet(fleet.id, sea.lon, sea.lat).get("ok"):
                taken.add(sea.name)
                done.append(tools.order([ref("f", fleet.id)], "move", to=sea.name).text)
                break
    return done


def record_russia(studio: Studio) -> None:
    """A match in another part of the world, across the date line and around the pole. Here the silos defend."""
    wanted = {"defcon5_empty", "defcon4_sailing", "defcon3_fighting", "defcon1_incoming", "defcon1_late", "victory_timer"}
    record_match(studio, "russia", [stage for stage in STAGES if stage.name in wanted], reckless=False)


# ---------------------------------------------------------------------------------------------------------------------
# The tools, one call after the other


def record_tools(studio: Studio) -> None:
    """Every tool of the toolbox, used well and used wrongly, from the first placement to the strike."""
    game = studio.game
    board = Board(game)
    box = Toolbox(board)
    tools = {tool.name: tool for tool in tools_of(box, GAME_TOOLS)}

    def use(tool: str, **arguments: Any) -> Any:
        return studio.call({"tool": tool, "arguments": arguments}, lambda: tools[tool].call(arguments))

    use("situation")
    use("order", units=["all silos"], action="cancel")
    session.host(game, "Recorded match", None, 2, {"SlowestSpeed": 0})
    use("place", what="silo")
    use("chat", text="Hello! Who are you two?")
    session.enter_lobby(game, "Tester", ["europe"], None, True)
    game.wait_for_phase("playing")
    change_speed(game, 1)
    board.refresh()

    # DEFCON 5: placing
    use("situation", full=True)
    use("options", unit="u1")
    use("options", unit="silo")
    use("place", what="silo", count=2, near="Paris")
    use("place", what="silo", count=9)
    use("place", what="silo")
    use("place", what="radar", count=3, near="c1; c2; c3")
    use("place", what="radar", near="Atlantis")
    use("place", what="radar", near="towards Moscow")
    use("place", what="radar", near="Moscow", count=2)
    use("place", what="radar", count=40)
    use("place", what="airbase", count=4, near="Britain; Poland")
    use("place", what="silo", ships=["sub"])
    use("place", what="fleet")
    use("place", what="fleet", ships=["battleship"] * 7)
    use("place", what="fleet", ships=["sub", "sub"], near="Norwegian Sea")
    use("place", what="fleet", count=2, ships=["battleship", "battleship", "carrier"], near="Mid-Atlantic; Bay of Biscay")
    use("place", what="fleet", count=3, ships=["carrier", "carrier", "carrier", "battleship"], near="10,40")
    use("place", what="fleet", count=9, ships=["sub", "sub", "sub", "sub", "sub"])
    use("place", what="fleet", count=9, ships=["battleship"])
    use("place", what="fleet", ships=["carrier"])
    use("situation")
    for name in ("airbase", "battleship", "carrier", "sub", "radar", "silo"):
        use("options", unit=name)

    # Orders in peace
    fleets = [ref("f", fleet.id) for fleet in board.state.fleets]
    carriers = [fleet.id for fleet in board.state.fleets if any(unit.type == "carrier" for unit in box.resolver.fleet_units(fleet))]
    use("options", unit=fleets[1])
    use("order", units=[fleets[0]], action="move", to="Norwegian Sea")
    use("order", units=[fleets[1], fleets[2]], action="move", to="Moscow")
    use("order", units=[fleets[1]], action="move", to="-30,45")
    use("order", units=[fleets[1], "u9999"], action="cancel")
    use("order", units=[fleets[1]], action="move", to="-30,45")
    use("order", units=["f77"], action="move", to="North Sea")
    use("order", units=["all silos"], action="move", to="North Sea")
    use("order", units=[fleets[1]], action="move")
    use("order", units=["all silos"], action="set_state", state="launch")
    use("order", units=["all silos"], action="set_state", state="doomsday")
    use("order", units=["all silos"], action="set_state", state="sleep")
    use("order", units=["all silos"], action="set_state")
    use("order", units=["2 subs"], action="set_state", state="active")
    use("order", units=["all subs"], action="set_state", state="passive")
    use("order", units=["all radars"], action="cancel")
    use("order", units=["all airbases"], action="set_state", state="bombers")
    use("order", units=["all airbases"], action="set_state", state="fighters")
    use("order", units=["all silos"], action="attack")
    use("order", units=["the enemy"], action="cancel")
    use("strike", targets=["c30"])
    use("look")
    use("look", at="Paris", zoom=6)
    use("look", at=fleets[0], zoom=12, view="globe")
    use("look", at="Atlantis")
    use("place", what="radar", near="9.1,98.2")
    use("diplomacy", action="ceasefire", team="t1")
    use("diplomacy", action="end_ceasefire", team="t1")
    use("diplomacy", action="share_radar", team="t1")
    use("diplomacy", action="propose_alliance", team="Tester")
    use("diplomacy", action="propose_alliance", team="t2")
    use("diplomacy", action="propose_kick", team="t2")
    use("diplomacy", action="vote_yes")
    use("diplomacy", action="vote_yes", vote=99)
    use("diplomacy", action="ceasefire")
    use("diplomacy", action="leave_alliance")
    use("chat", text="Nobody has to shoot. We are 50% sure that you are bluffing \u2013 or are you? \u201cPeace\u201d", to="all")
    use("chat", text="Just between us: shall we go for the other one?", to="t1")
    use("chat", text="Anybody?", to="allies")
    use("chat", text="\u65e5\u672c", to="all")
    use("chat", text="Hello", to="t9")
    use("chat", text="We have watched your fleets for a while now, and we know where they are going. Turn them round before midnight, and nothing will happen. If you do not, there will be "
        "no talks and no second warning. We mean it, and you know that we keep our word, for better or worse. Good night, and sleep well.")
    use("set_speed", speed=3)
    use("set_speed", speed=0)
    use("order", units=[fleets[1]], action="move", to="-32,46")
    use("order", units=["all silos"], action="set_state", state="defend")
    use("chat", text="A break?")
    use("set_speed", speed=20)
    use("situation")

    # DEFCON 3: fights
    pass_time(board, lambda board: board.state.defcon == 3)
    change_speed(game, 5)
    use("place", what="silo")
    use("situation")
    enemies = sorted(board.enemy_cities(), key=lambda city: min(geo.distance(base.lon, base.lat, city.lon, city.lat) for base in board.units("airbase")))
    near = enemies[0]
    use("order", units=["idle airbases"], action="attack", state="fighters", to=near.name, count=2)
    use("order", units=[ref("f", carriers[0])], action="attack", state="fighters", to=f"{near.lon:.1f},{near.lat:.1f}")
    use("order", units=["2 airbases"], action="attack", state="fighters", to="towards t1")
    use("order", units=["2 airbases"], action="attack", state="fighters", to=f"{enemies[1].name}; {enemies[2].name}", count=2)
    pass_time(board, lambda board: len(board.units("fighter")) >= 4, longest=60)
    use("order", units=["all fighters"], action="move", to=near.name)
    use("order", units=["2 fighters"], action="land")
    use("order", units=["all fighters"], action="land", to="airbase")
    use("order", units=["all silos"], action="land")
    use("order", units=["all battleships"], action="attack", target=city_ref(near.id))
    use("order", units=["all fleets"], action="move", to="Mid-Atlantic")
    use("order", units=["all airbases"], action="attack", target=city_ref(board.my_cities()[0].id))
    use("order", units=["all airbases"], action="attack", target="u57")
    use("order", units=["all airbases"], action="attack", target="e9999")
    use("order", units=["all airbases"], action="attack", to="nowhere in particular")
    change_speed(game, 20)
    seen = pass_time(board, lambda board: any(enemy.visible and enemy.type in ("battleship", "carrier") for enemy in board.state.enemies), longest=60)
    change_speed(game, 5)
    if seen:
        ship = next(enemy for enemy in board.state.enemies if enemy.visible and enemy.type in ("battleship", "carrier"))
        use("order", units=["all airbases"], action="attack", state="bombers", target=ref("e", ship.id))
        ships = [ref("e", enemy.id) for enemy in board.state.enemies if enemy.visible and enemy.type in ("battleship", "carrier", "sub")]
        use("order", units=["all battleships"], action="attack", target=", ".join(ships[:3]))
        use("strike", targets=[ref("e", ship.id)])
    use("situation")
    change_speed(game, 20)

    # DEFCON 1: the strike
    pass_time(board, lambda board: board.state.defcon == 1)
    change_speed(game, 5)
    use("situation")
    cities = sorted(board.enemy_cities(), key=lambda city: -city.population)
    known = [enemy for enemy in board.state.enemies if enemy.type in ("silo", "radar", "airbase")]
    use("strike", targets=[city_ref(cities[0].id), cities[1].name], missiles_each=3, weapons="subs")
    use("strike", targets=[city_ref(cities[2].id)], weapons="silos")
    use("options", unit="sub", state="mirv")
    use("strike", targets=[city_ref(cities[2].id)], missiles_each=1, weapons="mirv")
    use("strike", targets=[f"{city_ref(cities[6].id)}*3"], weapons="doomsday")
    use("strike", targets=[city_ref(cities[3].id), city_ref(cities[4].id)], missiles_each=2, weapons="bombers")
    use("strike", targets=[city_ref(board.my_cities()[0].id)])
    use("strike", targets=["Atlantis"])
    use("strike", targets=[])
    use("strike", targets=[city_ref(cities[5].id)], units=["u9999"])
    use("strike", targets=[city_ref(cities[5].id)], units=["all battleships"])
    if known:
        use("strike", targets=[ref("e", known[0].id)], missiles_each=1)
    use("options", unit="silo")
    use("options", unit="sub", state="launch", limit=3)
    use("options", unit="silo", state="nonsense")
    use("order", units=["all silos in launch"], action="cancel")
    use("strike", targets=["silos of t1"])
    use("strike", targets=["t1"], missiles=30)
    use("strike", targets=["t1"], missiles=300, weapons="subs")
    use("strike", targets=["t1"], missiles=300, weapons="subs")
    use("strike", targets=["t2"])
    use("strike", targets=[city_ref(city.id) for city in cities[:8]], missiles_each=10, all_out=True)
    use("strike", targets=[city_ref(cities[0].id)], missiles_each=1)
    use("order", units=["all silos"], action="set_state", state="defend")
    use("situation")
    change_speed(game, 20)
    pass_time(board, lambda board: happened(board, "city_hit") >= 12, longest=60)
    change_speed(game, 1)
    dead = [city for city in board.enemy_cities() if city.population < 50000]
    if dead:
        use("strike", targets=[city_ref(dead[0].id)])
    use("situation")
    use("situation", full=True)
    game.leave()
    game.wait_for_phase("idle")
    use("situation")


# ---------------------------------------------------------------------------------------------------------------------
# The command line


def command(words: Sequence[str]) -> int:
    """Runs the `defcon` command in this process. Returns its exit code, also where argparse leaves by itself."""
    try:
        return cli.main(words)
    except SystemExit as leaving:
        return leaving.code if isinstance(leaving.code, int) else 1


def record_commands(studio: Studio) -> None:
    """The `defcon` command, one after the other, as somebody at a shell would use it."""
    game = studio.game
    api = studio.proxy.address

    def run(*words: str) -> None:
        studio.call({"words": list(words)}, lambda: command([*words, "--api", api]))

    run("status")
    run("--json", "status")
    run("report")
    run("ready")
    run("host", "--ai", "9")                        # Refused, and all the same there is a match now
    run("leave")
    run("host", "--ai", "1", "--territory", "europe", "--option", "SlowestSpeed=0", "--option", "Speed", "--name", "Tester")
    run("host", "--ai", "1", "--territory", "europe", "--option", "SlowestSpeed=0", "--name", "Tester")
    run("lobby", "--territory", "atlantis")
    run("lobby", "--alliance", "3")
    run("host")
    run("units")
    run("ready")
    game.wait_for_phase("playing")
    run("status")
    run("lobby", "--territory", "africa")
    run("speed", "1")
    run("units")
    run("enemies")
    run("place", "silo", "6")
    run("place", "silo")
    run("place", "fleet", "2", "--ships", "battleships,carrier,sub", "--near", "Norwegian Sea")
    run("place", "airbase", "4", "--near", "-3.7,40.4")
    run("--json", "place", "radar", "7")
    run("status")
    run("--json", "status")
    run("units")
    run("units", "silo", "--idle")
    run("--json", "units", "airbase")
    run("cities", "me")
    run("cities", "t1")
    run("cities", "t7")
    run("map", "europe", "--width", "90")
    run("map")
    run("--json", "map", "atlantic", "--width", "40")
    run("targets", "silo")
    run("targets", "airbase", "--state", "bombers", "--limit", "3")
    run("--json", "targets", "sub", "--limit", "2")
    run("move", "f1", "-20,50")
    run("move", "f0", "Moscow")
    run("order", "all fleets", "move", "--to", "North Sea")
    run("order", "all battleships", "attack", "--target", "c0", "--count", "3")
    run("order", "all silos", "set_state", "--state", "launch")
    run("order", "2 airbases", "set_state", "--state", "bombers")
    run("chat", "Good", "luck", "to", "all")
    run("chat", "--to", "t1", "You will need it")
    run("diplomacy", "ceasefire", "t1")
    run("diplomacy", "vote_yes")
    run("orders", "--words")
    run("orders")
    run("orders", "release=hold", "dead_hand=armed")
    run("orders")
    run("orders", "release=maybe")
    run("orders", "first=t9")
    run("orders", "first=t1", "Silos=all-out")
    run("orders", "--clear")
    run("launch", "Moscow")
    run("strike", "t1", "--weapons", "mirv", "--all-out")
    run("look")
    run("look", "--size", "large")
    run("map", "nowhere")
    run("speed", "3")
    run("order", "u9999", "cancel")
    run("speed", "20")
    run("wait", "20")
    run("--json", "wait", "20")
    run("wait", "--until", "defcon", "--timeout-real", "60")
    run("wait", "--until", "finished", "--timeout-real", "0.3")
    run("enemies")
    run("enemies", "silo")
    run("report")
    run("api", "state", 'sections=["me"]')
    run("api", "measure", 'from={"lon":0,"lat":50}', 'to={"lon":10,"lat":50}')
    run("api", "nonsense")
    run("api", "unit", "id=999999")
    run("--json", "api", "unit", "id=999999")
    while game.status().defcon > 1:                 # Once no strike from a shell worked for a day, and nobody saw it: all that were recorded came too early
        game.wait(until=["defcon"], timeout_real=20)
    change_speed(game, 1)
    run("strike", "t1", "--missiles", "12", "--weapons", "mirv")
    run("strike", "silos of t1", "--weapons", "doomsday", "--count", "2", "--all-out")
    run("leave")
    run("status")
    run("leave")


# ---------------------------------------------------------------------------------------------------------------------
# The lobby, and what the game refuses


REFUSED_IDLE: list[tuple[str, dict[str, Any] | None]] = [
    ("nonsense", None), ("state", None), ("unit", {"id": 5}), ("targets", {"id": 5}), ("measure", {"from": {"lon": 0, "lat": 0}, "to": {"lon": 1, "lat": 1}}), ("coverage", {"lon": 0, "lat": 0}),
    ("screenshot", None), ("set_speed", {"speed": 5}), ("chat", {"text": "Hello?"}), ("wait", {"seconds": 1, "timeout_real": 0.2}), ("batch", {"orders": [{"method": "place"}]}),
    ("events", {"since": -1}), ("events", {"limit": 0}), ("events", {"limit": 2001}), ("host", {"options": {"NoSuchOption": 1}}), ("host", {"options": {"SlowestSpeed": 9}}),
    ("host", {"max_teams": 9}), ("join", {"host": "no.such.host.invalid"}), ("ready", None)]
REFUSED_LOBBY: list[tuple[str, dict[str, Any] | None]] = [
    ("host", None), ("join", {"host": "127.0.0.1"}), ("add_ai", {"count": 7}), ("add_ai", {"count": 2}), ("set_territory", {"territory": "atlantis"}), ("set_alliance", {"alliance": 9}),
    ("set_option", {"name": "CitiesPerTerritory", "value": 1000}), ("set_option", {"name": "Nope", "value": 1}), ("set_option", {"name": "GameSpeed", "value": 1}), ("state", None),
    ("place", {"type": "silo", "lon": 10, "lat": 50}), ("set_name", {"name": ""}), ("set_name", {"name": "x" * 48}), ("chat", {"text": ""}), ("chat", {"text": "/quit"}),
    ("chat", {"text": "x" * 601}), ("chat", {"text": "Hello", "to": 77}), ("set_speed", {"speed": 20}), ("remove_ai", {"team": 0})]
REFUSED_PLAYING: list[tuple[str, dict[str, Any] | None]] = [
    ("state", {"sections": ["me", "bogus"]}), ("unit", {"id": NOBODY["id"]}), ("unit", {"id": "x"}), ("unit", None), ("place", {"type": "silo", "lon": -100, "lat": 40}), ("place", {"type": "silo", "lon": 0, "lat": 95}),
    ("place", {"type": "tank", "lon": 0, "lat": 50}), ("place", {"type": "silo"}), ("place", {"type": "battleship", "lon": 0, "lat": 50}), ("place_fleet", {"ships": [], "lon": 0, "lat": 50}),
    ("place_fleet", {"ships": ["battleship"] * 7, "lon": 0, "lat": 50}), ("place_fleet", {"ships": ["silo"], "lon": 0, "lat": 50}), ("place_fleet", {"ships": ["sub"], "lon": 10, "lat": 50}),
    ("set_state", {"id": 1, "state": "launch"}), ("move_fleet", {"fleet": 9, "lon": 0, "lat": 0}), ("set_speed", {"speed": 7}), ("set_speed", {"speed": 21}), ("ceasefire", {"team": 0, "on": True}),
    ("ceasefire", {"team": 9, "on": True}), ("share_radar", {"team": 1, "on": True}), ("propose", {"what": "dance", "team": 1}), ("propose", {"what": "join"}), ("propose", {"what": "kick", "team": 1}),
    ("vote", {"vote": 99, "answer": "yes"}), ("wait", {"until": ["nonsense"]}), ("wait", {"seconds": -5}), ("events", {"since": "x"}), ("measure", {"from": {"lon": 0, "lat": 91}, "to": {"lon": 0, "lat": 0}}),
    ("set_name", {"name": "Late"}), ("set_territory", {"territory": "africa"}), ("ready", None), ("add_ai", {"count": 1})]


def record_lobby(studio: Studio) -> None:
    """From an idle client into a running match, with everything that the game refuses on the way. A second person joins."""
    game, friend = studio.game, studio.others[0]

    def refused(requests: Sequence[tuple[str, dict[str, Any] | None]]) -> None:
        for method, params in requests:
            try:
                game.request(method, params)
            except DefconError:
                continue
            studio.say(f"NOT REFUSED: {method} {params}")

    studio.recorder.note(moment="idle", about="No match yet, and what the game says to somebody who thinks otherwise")
    for method in ("hello", "help", "status", "options"):
        game.request(method)
    game.events(0, 500)
    refused(REFUSED_IDLE)
    studio.recorder.note(moment=None)

    port = game.host_game("Recorded match", "sesame", 4, {"SlowestSpeed": 0})
    game.wait_for_phase("lobby")
    friend.join("127.0.0.1", port, "wrong")
    try:
        friend.wait_for_phase("lobby")
    except DefconError as error:
        studio.say(f"as it should be: {error.message}")
    session.join(friend, f"127.0.0.1:{port}", "sesame")
    game.add_ai()
    session.enter_lobby(game, "Tester", ["europe"])
    session.enter_lobby(friend, "Zo\u00eb", ["south_asia"])
    friend.chat("Good evening! 100% ready \u2013 \u201calmost\u201d")
    friend.chat("Only you can read this", 0)
    time.sleep(1.0)
    for length in (119, 120, 121, 128, 240, 241):       # The answer says into how many messages the game has split it
        game.request("chat", {"text": ("word " * 60)[:length - 1] + "."})
    studio.recorder.note(moment="lobby", about="A friend and a computer player are there, and what the game refuses now")
    game.request("status")
    game.request("options")
    for remark in session.enter_lobby(game, None, ["south_asia"]):
        studio.say(f"as it should be: {remark}")
    session.enter_lobby(game, None, ["europe"])
    refused(REFUSED_LOBBY)
    game.events(0, 500)
    game.request("status")
    studio.recorder.note(moment=None)
    session.enter_lobby(friend, ready=True)
    session.enter_lobby(game, ready=True)
    game.wait_for_phase("playing")
    game.set_speed(1)
    time.sleep(0.5)
    studio.recorder.note(moment="playing", about="The match has begun, and what the game refuses now")
    game.request("status")
    game.request("state")
    refused(REFUSED_PLAYING)
    spot = game.suggest_placement("silo")[0]
    game.place("silo", spot.lon, spot.lat)
    time.sleep(1.0)
    state = game.state()
    silo, mine = state.units[0].id, next(city.id for city in state.cities if city.team == 0)
    refused([("attack", {"id": silo, "target": mine}), ("attack", {"id": silo}), ("set_state", {"id": silo, "state": "launch"}), ("set_state", {"id": silo, "state": "sleep"}), ("move", {"id": silo, "lon": 0, "lat": 0}),
             ("land", {"id": silo, "target": silo}), ("place", {"type": "silo", "lon": spot.lon + 1, "lat": spot.lat})])
    game.batch([("place", {"type": "radar", "lon": spot.lon + 6, "lat": spot.lat}), ("place", {"type": "silo", "lon": -100.0, "lat": 40.0}), ("nonsense", {}), ("clear_orders", {"id": NOBODY["id"]})])
    for seconds, until, longest in ((1.0, None, 5.0), (500.0, None, 0.3), (None, ["defcon"], 0.3), (None, None, 0.2)):
        game.wait(seconds, until, longest)
    game.events(0, 500)
    game.set_speed(0)
    time.sleep(0.5)
    refused([("place", {"type": "silo", "lon": 10, "lat": 50})])            # Nobody can give orders in a match that stands still
    game.request("status")
    studio.recorder.note(moment=None)


# ---------------------------------------------------------------------------------------------------------------------
# People


def record_seats(studio: Studio) -> None:
    """Three programs and a computer player: alliances, votes, whispers, radar that is shared."""
    game, ally, third = studio.game, *studio.others
    port = game.host_game("Recorded match", None, 4, {"SlowestSpeed": 0})
    game.wait_for_phase("lobby")
    for friend in (ally, third):
        session.join(friend, f"127.0.0.1:{port}")
    game.add_ai()
    session.enter_lobby(game, "Tester", ["europe"], 0)
    session.enter_lobby(ally, "Ally", ["africa"], 0)
    session.enter_lobby(third, "Third", ["south_asia"], 2)
    for client in (ally, third, game):
        client.ready()
    for client in (ally, third, game):
        client.wait_for_phase("playing")
        client.set_speed(5)
    boards = [Board(client) for client in (game, ally, third)]
    pilots = [Autopilot(Toolbox(board), seed=index) for index, board in enumerate(boards)]

    def everybody() -> None:
        for board, pilot in zip(boards[1:], pilots[1:]):
            board.refresh()
            pilot.step()
        pilots[0].step()

    def talk() -> None:
        time.sleep(1.2)                             # The server passes things on twice a second
        boards[0].refresh()

    pass_time(boards[0], lambda board: all(board.state.me is not None and not any(board.state.me.units_left.values()) for board in boards), everybody, longest=60)
    studio.moment("allies", "We have an ally from the beginning, and see what he sees")
    ally.chat("I cover the south", "alliance")
    third.chat("Tester, let me in and we finish them together", 0)
    third.chat("Hello everybody")
    third.propose("join", 0)
    talk()
    studio.moment("open_vote", "Somebody asks to join our alliance, and three messages came in: to the alliance, to us alone, to all")
    for client in (game, ally):
        client.vote(client.state("votes").votes[0]["vote"], "yes")
    talk()
    studio.moment("three_allies", "Now there are three of us")
    game.propose("kick", 2)
    talk()
    ally.vote(ally.state("votes").votes[-1]["vote"], "no")
    talk()
    third.propose("leave")
    talk()
    game.ceasefire(2)
    studio.moment("betrayed", "The third has left, and we hold our fire against him")
    game.propose("leave")
    talk()
    third.leave()
    talk()
    for client in (game, ally):
        client.set_speed(20)
    pass_time(boards[0], lambda board: board.state.defcon == 3 and board.time > 900, lambda: None, longest=120)
    studio.moment("alone", "We have left the alliance, one player has left the match")


def record_spectator(studio: Studio) -> None:
    """Somebody who joins a match that is running already gets no seat, only a view."""
    game, host = studio.game, studio.others[0]
    begin(host, "europe", 1, 1)
    board = Board(host)
    board.refresh()
    Toolbox(board).place("silo", 6)
    port = host.status().connection
    session.join(game, f"127.0.0.1:{port.port if port else 0}")
    time.sleep(1.0)
    studio.moment("watching", "We only watch: there is no team that is ours", pause=False)
    for method, params in (("place", {"type": "silo", "lon": 10, "lat": 50}), ("set_speed", {"speed": 5}), ("ready", None), ("chat", {"text": "Good luck to both of you"})):
        studio.call({"request": method}, lambda: game.request(method, params))       # noqa: B023 - used at once
    time.sleep(1.0)
    studio.moment("watching_later", "The same a moment later", pause=False)


# ---------------------------------------------------------------------------------------------------------------------
# Small ones


def record_seas(studio: Studio) -> None:
    """Whether fleets of one to six ships can go to the seas that we have names for. To be made anew when a position in places.py changes."""
    game = studio.game
    begin(game, "europe", 1)
    board = Board(game)
    tools = Toolbox(board)
    for ships in (["battleship"] * 3 + ["carrier"] * 3, ["sub"], ["sub", "sub"], ["battleship"] * 3, ["carrier"] * 4, ["sub"] * 5, ["battleship"] * 3 + ["carrier"] * 3):
        tools.place("fleet", 1, None, ships)            # type: ignore[arg-type]
    pass_time(board, lambda board: board.state.defcon == 4, longest=60)
    studio.moment("waiting", "Seven fleets lie still at DEFCON 4, and the game was asked where each of them could go", seas=True)


def record_worlds(studio: Studio) -> None:
    """Matches with other options: six teams with fifty cities each, two teams with three territories each, and nobody but us."""
    game = studio.game
    begin(game, "africa", 5, CitiesPerTerritory=50)
    studio.moment("six_teams", "Six teams, three hundred cities, DEFCON 5")
    game.leave()
    game.wait_for_phase("idle")
    session.host(game, "Recorded match", None, 1, {"SlowestSpeed": 0, "TerritoriesPerTeam": 3}, 2)
    session.enter_lobby(game, "Tester", ["russia", "europe", "south_america"], None, True)
    game.wait_for_phase("playing", timeout=30.0)
    studio.moment("three_lands", "Two teams with three territories each, DEFCON 5")
    game.leave()
    game.wait_for_phase("idle")
    begin(game, "europe", 0)
    studio.moment("nobody_else", "A match without any opponent")


def record_pictures(studio: Studio) -> None:
    """Pictures from the game itself, very small ones."""
    game = studio.game
    begin(game, "europe", 1, 1)
    board = Board(game)
    board.refresh()
    tools = Toolbox(board)
    tools.place("silo", 3)
    studio.recorder.note(moment="seeing", about="A client that can draw")
    game.request("status")
    game.request("state")
    game.events(0, 500)
    for picture in (tools.eyes.look(width=PICTURE[0], height=PICTURE[1]), tools.eyes.look(10.0, 50.0, 4.0, "globe", ["radar"], width=PICTURE[0], height=PICTURE[1])):
        studio.say(tools.eyes.caption(picture) if picture else "no picture")
    for params in ({"zoom": 99}, {"view": "inside"}, {"width": 10, "height": 10}, {"layers": ["nonsense"]}):
        try:
            game.request("screenshot", params)
        except DefconError as error:
            studio.say(f"as it should be: {error.message}")
    studio.recorder.note(moment=None)


@dataclasses.dataclass(frozen=True)
class Session:
    record: Callable[[Studio], None]
    names: tuple[str, ...] = ("Tester",)
    every: float = 60.0             # Of the answers between the moments, one per so many game seconds stays on the tape
    eyes: bool = False
    attempts: int = 4               # A match that takes another course is played again



SESSIONS: dict[str, Session] = {
    "lobby": Session(record_lobby, ("Tester", "Friend")),
    "tools": Session(record_tools, every=300.0),
    "commands": Session(record_commands, every=300.0),
    "seats": Session(record_seats, ("Tester", "Ally", "Third"), every=300.0),
    "spectator": Session(record_spectator, ("Watcher", "Host")),
    "seas": Session(record_seas),
    "worlds": Session(record_worlds),
    "pictures": Session(record_pictures, eyes=True),
    "match": Session(record_match, every=60.0),
    "russia": Session(record_russia, every=120.0),
    "wreck": Session(record_wreck, ("Tester", "Guest"), every=300.0),
}


def record(name: str, ports: Sequence[int] = (), folder: Path = DATA) -> Path:
    """Makes one tape. The old one stays until the new one is complete. A match that took another course is played again: of 168 matches in the arena, 26 never came to
    an end, because too many missiles were left that nobody fired."""
    wanted = SESSIONS[name]
    for left in reversed(range(wanted.attempts)):
        with Studio(name, wanted.names, ports, wanted.eyes) as studio:
            try:
                wanted.record(studio)
            except AnotherCourse as reason:
                studio.say(f"{reason} {'It is played again, from the beginning.' if left else 'That was the last attempt.'}")
                continue
            tape = studio.tape(wanted.every)
        path = folder / f"{name}{ENDING}"
        size = tape.save(path)
        studio.say(f"{path}: {size:,} bytes")
        return path
    raise SystemExit(f"{name}: {wanted.attempts} matches, and none of them took the course that the tests need. There is no new tape, the old one has not been touched.")


def _ports(text: str) -> Iterator[int]:
    first, _, last = text.partition("-")
    yield from range(int(first), int(last or first) + 1)


def main(words: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m defcon_testkit.record", description="Makes the tapes in recorded/data with a real game client.")
    parser.add_argument("sessions", nargs="*", metavar="SESSION", help=f"all, or some of {', '.join(SESSIONS)}")
    parser.add_argument("--list", action="store_true", help="tell what there is")
    parser.add_argument("--ports", default="", metavar="A-B", help="ports for the game clients (default: any that are free)")
    parser.add_argument("--out", type=Path, default=DATA, metavar="DIR", help="where the tapes go (default: recorded/data)")
    arguments = parser.parse_args(words)
    if arguments.list or not arguments.sessions:
        for name, one in SESSIONS.items():
            print(f"{name:10} {(one.record.__doc__ or 'The life of a match, stopped at its turning points.').strip().splitlines()[0]}")
        return 0
    for name in SESSIONS if "all" in arguments.sessions else arguments.sessions:
        record(name, list(_ports(arguments.ports)) if arguments.ports else (), arguments.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
