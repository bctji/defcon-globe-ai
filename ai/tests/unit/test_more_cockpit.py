"""The seat once more: whose game client it is and for how long, what belongs to one match and what to the next, who is at the controls, and what is written down."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import launcher, logbook, session
from defcon_ai.cockpit import MODES, Cockpit
from defcon_ai.doctrine import Doctrine
from defcon_ai.errors import NotReachable
from defcon_ai.mcp_server import MatchTools
from defcon_ai.models import State, Status
from defcon_ai.tooling import Outcome, ToolFailure
from defcon_testkit.world import Clock

from .small_game import SmallGame

NEVER = 3600.0                          # An interval at which the watch does not look before the test is over. Every look is one of the test's own


class Table(SmallGame):
    """A game client that goes into a match and out of it at once."""

    port = 5999

    def __init__(self, phase: str = "idle", **moment: Any) -> None:
        super().__init__(**moment)
        self.phase = phase
        self.course: dict[str, float] | None = None         # Where our fleet sails to

    def host_game(self, name: str | None = None, password: str | None = None, max_teams: int | None = None, options: dict[str, Any] | None = None) -> int:
        self.orders.append(("host", {"name": name, "password": password, "max_teams": max_teams, "options": options}))
        self.phase = "lobby"
        return 5010

    def join(self, host: str, port: int | None = None, password: str | None = None) -> None:
        self.orders.append(("join", {"host": host, "port": port, "password": password}))
        self.phase = "lobby"

    def leave(self) -> None:
        self.orders.append(("leave", {}))
        self.phase = "idle"

    def wait_for_phase(self, *phases: str, timeout: float = 30.0) -> Status:
        assert self.phase in phases, f"it is in phase {self.phase}, and that will not change"
        return self.status()

    def close(self) -> None: ...

    def begin(self, defcon: int, time: float) -> None:
        self.phase, self.defcon, self.time, self.soon, self.course = "playing", defcon, time, 300.0, None

    def move_fleet(self, fleet: int, lon: float, lat: float) -> None:
        """It sails at once. A fleet that does not is told a second time."""
        self.orders.append(("move_fleet", {"fleet": fleet, "lon": lon, "lat": lat}))
        self.course = {"lon": lon, "lat": lat}

    def state(self, *sections: str) -> State:
        state = super().state(*sections)
        state.fleets[0].moving, state.fleets[0].target = self.course is not None, self.course
        return state

    def told(self, kind: str) -> list[list[Any]]:
        """The same as `given`, for orders whose values say enough."""
        return [list(order.values()) for order in self.given(kind)]


Sit = Callable[..., Cockpit]


@pytest.fixture
def sit(monkeypatch: pytest.MonkeyPatch) -> Iterator[Sit]:
    """A cockpit at a game client that the launcher has found, or `started` for it."""
    cockpits: list[Cockpit] = []

    def at(game: SmallGame, started: launcher.ClientInfo | None = None, **options: Any) -> Cockpit:
        monkeypatch.setattr(launcher, "connect_or_start", lambda *_, **__: (game, started))
        cockpits.append(Cockpit(**{"interval": NEVER, **options}))
        cockpits[-1].board.refresh()
        return cockpits[-1]

    yield at
    for cockpit in cockpits:
        cockpit.close()


def use(cockpit: Cockpit, tool: str, **arguments: Any) -> Outcome:
    """What a language model does."""
    return next(entry for entry in cockpit.tools() if entry.name == tool).call(arguments)


# ---------------------------------------------------------------------------------------------------------------------
# The game client


def test_a_seat_that_may_not_start_a_game_client_does_not(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """`defcon-mcp --no-start` and `defcon-player --no-start`, on a computer where no client runs."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path))
    monkeypatch.delenv("DEFCON_API", raising=False)
    monkeypatch.setattr(launcher, "start", lambda *_, **__: pytest.fail("a game client was started"))
    with pytest.raises(NotReachable):
        Cockpit(may_start=False).connect()


def test_only_a_client_that_was_started_for_the_seat_ends_with_it(sit: Sit, monkeypatch: pytest.MonkeyPatch) -> None:
    stopped: list[launcher.ClientInfo] = []
    monkeypatch.setattr(launcher, "stop", stopped.append)
    sit(Table()).close()
    assert stopped == [], "that one is somebody else's"
    ours = launcher.ClientInfo(pid=1, port=5999, name="", command=[], log="5999.log", started=0.0)
    cockpit = sit(Table(), started=ours)
    cockpit.close()
    cockpit.close()
    assert stopped == [ours]


def test_nobody_keeps_watch_in_a_seat_that_was_closed(sit: Sit) -> None:
    """A watch that goes on would look at the game, connect again for that, and start another client."""
    cockpit = sit(Table("playing"))
    cockpit.watch()
    watch = cockpit._watch
    cockpit.close()
    assert watch is not None and not watch.is_alive() and not cockpit.connected


# ---------------------------------------------------------------------------------------------------------------------
# Into a match and out of it


def test_a_private_match_is_private(sit: Sit) -> None:
    game = Table()
    cockpit = sit(game)
    cockpit.host("Friday", "sesame", 2, {"SlowestSpeed": 0}, 4)
    assert game.given("host") == [{"name": "Friday", "password": "sesame", "max_teams": 4, "options": {"SlowestSpeed": 0}}] and game.told("add_ai") == [[2]]
    cockpit.leave()
    cockpit.join("10.0.0.7", "sesame")
    assert game.given("join") == [{"host": "10.0.0.7", "port": 5010, "password": "sesame"}]


@pytest.mark.parametrize("enter", [lambda cockpit: cockpit.host(), lambda cockpit: cockpit.join("10.0.0.7")], ids=["host", "join"])
def test_every_match_that_we_enter_is_watched_and_played_from_its_beginning(sit: Sit, enter: Callable[[Cockpit], object]) -> None:
    """The autopilot remembers what it has sent away already, and when. In the second match it is all to do again."""
    game = Table()
    cockpit = sit(game, mode="full")
    cockpit.command({"submarines": "home"})
    for match in (1, 2):
        enter(cockpit)
        watch = cockpit._watch
        assert watch is not None and watch.is_alive()
        game.begin(defcon=4, time=400.0)
        cockpit.tick()
        assert len(game.given("move_fleet")) == match, "the fleet sails in each of them"
        cockpit.leave()
        assert not watch.is_alive()


def test_a_match_that_somebody_opens_after_we_have_left_one_is_played_from_its_beginning(sit: Sit) -> None:
    game = Table()
    cockpit = sit(game, mode="full")
    cockpit.command({"submarines": "home"})
    cockpit.host()
    game.begin(defcon=4, time=400.0)
    cockpit.tick()
    cockpit.leave()
    game.phase = "lobby"
    cockpit.tick()
    game.begin(defcon=4, time=400.0)
    cockpit.tick()
    assert len(game.given("move_fleet")) == 2, "the fleet sails in each of them"


@pytest.mark.parametrize("phase, left", [("idle", 0), ("lobby", 1), ("playing", 1), ("finished", 1)])
def test_a_lobby_and_a_match_that_is_over_are_left_too(sit: Sit, phase: str, left: int) -> None:
    """The game takes us into no other match before that."""
    game = Table(phase)
    sit(game).leave()
    assert len(game.given("leave")) == left and game.phase == "idle"


def test_what_is_chosen_in_the_lobby_reaches_the_game(sit: Sit, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "time", Clock())
    game = Table("lobby")
    sit(game).take_seat("Tester", ["europe", "russia"], 3, True)
    assert game.told("set_name") == [["Tester"]] and game.told("set_territory") == [["russia"]], "Europe is ours already"
    assert game.told("set_alliance") == [[3]] and game.told("ready") == [[True]]


# ---------------------------------------------------------------------------------------------------------------------
# What acts by itself


@pytest.mark.parametrize("mode, promise", [("off", "nothing happens by itself"), ("reflexes", "silos go back to defence when missiles come in"),
                                           ("full", "the built-in rules play the whole match")])
def test_each_mode_does_what_models_read_about_it(sit: Sit, mode: Any, promise: str) -> None:
    game = Table("playing")
    game.units[0]["state"] = "launch"
    game.happen("launch", team=2, lon=40.0, lat=55.0)
    cockpit = sit(game, mode=mode)
    cockpit.tick()
    assert promise in MODES[mode]
    assert (game.units[0]["state"] == "defend") is (mode != "off")
    assert bool(game.missiles()) is (mode == "full")


class Looks:
    """Takes the place of the event that ends the watch. The next look follows at once, as often as the test says."""

    def __init__(self, count: int) -> None:
        self.left, self.pauses = count, list[float]()

    def wait(self, seconds: float) -> bool:
        self.pauses.append(seconds)
        self.left -= 1
        return self.left < 0


def test_the_watch_looks_twice_a_second_and_outlives_our_mistakes(monkeypatch: pytest.MonkeyPatch) -> None:
    cockpit, looks = Cockpit(may_start=False), Looks(3)
    trouble: list[str | None] = []

    def tick() -> list[str]:
        trouble.append(cockpit.trouble)
        if len(trouble) == 1:
            raise KeyError("lon")
        return []

    monkeypatch.setattr(cockpit, "tick", tick)
    cockpit._keep_watch(looks)                      # type: ignore[arg-type]
    assert trouble == [None, "KeyError: 'lon'", None], "it looks again, says what was wrong, and forgets it when all is well"
    assert max(looks.pauses) <= 0.5, "ten seconds of a match that runs at 20x"


def test_there_is_never_more_than_one_watch(sit: Sit) -> None:
    """`host_match` asks for one, and so does `autopilot`. Of two, one would go on when the match is left."""
    cockpit = sit(Table("playing"))
    cockpit.watch()
    first = cockpit._watch
    cockpit.watch()
    assert first is not None and cockpit._watch is first
    cockpit.stop_watch()
    cockpit.watch()
    assert not first.is_alive() and cockpit._watch is not None and cockpit._watch.is_alive(), "when it has ended there can be another"


def test_nothing_acts_by_itself_in_the_middle_of_an_order(sit: Sit) -> None:
    free = []

    class Nosy(Table):
        def set_state(self, id: int, state: str) -> None:
            def another_hand() -> None:
                free.append(cockpit.lock.acquire(blocking=False))
                if free[-1]:
                    cockpit.lock.release()

            watch = threading.Thread(target=another_hand)
            watch.start()
            watch.join()
            super().set_state(id, state)

    cockpit = sit(Nosy("playing"))
    use(cockpit, "order", units=["u1", "u2"], action="set_state", state="launch")
    assert free == [False, False]


# ---------------------------------------------------------------------------------------------------------------------
# Who is at the controls


def test_nobody_launches_before_defcon_1_unless_the_seat_was_told_that_it_may(sit: Sit) -> None:
    order = {"units": ["u1"], "action": "set_state", "state": "launch"}
    game = Table("playing", defcon=3, time=800.0)
    with pytest.raises(ToolFailure, match="No nuclear weapons before DEFCON 1"):
        use(sit(game), "order", **order)
    assert game.given("set_state") == []
    assert "In state launch: u1" in use(sit(game, allow_early_nukes=True), "order", **order).text and game.given("set_state") == [{"id": 1, "state": "launch"}]


def test_the_dead_hand_waits_for_a_model_that_only_looks(sit: Sit) -> None:
    """Five minutes after the hit it would strike, but the model has read a report since: five minutes after that, then."""
    game = Table("playing", time=1900.0)
    cockpit = sit(game, mode="reflexes")
    cockpit.command({"release": "hold", "dead_hand": "armed"})
    game.hit(0, 5.0, by=2)

    def look_at(time: float) -> bool:
        game.time = time
        cockpit.tick()
        return cockpit.mode == "full" and bool(game.missiles())

    assert not look_at(1901.0) and not look_at(2150.0)
    use(cockpit, "situation")
    assert not look_at(2201.0) and not look_at(2449.0) and not game.missiles()
    assert look_at(2451.0)


@pytest.mark.parametrize("order", ["first", "spare"])
def test_a_name_that_nobody_has_is_refused_in_both_lists(sit: Sit, order: str) -> None:
    """Whoever wants to spare c25 and writes c52 would see c25 burn."""
    cockpit = sit(Table("playing"))
    with pytest.raises(ToolFailure, match="I know nothing called c52"):
        cockpit.command({order: ["c25", "c52"]})
    assert cockpit.command({order: ["c25"]}).count("c25 Moscow") == 1


@pytest.mark.parametrize("order", ["first", "spare"])
def test_neither_list_of_names_outlives_its_match(sit: Sit, order: str) -> None:
    """The person at the window of the game leaves the match that is over and opens the next one, in which t1 is somebody else."""
    game = Table("playing")
    cockpit = sit(game)
    cockpit.command({"release": "hold", order: ["t1"]})
    for phase in ("playing", "finished", "lobby"):
        game.phase = phase
        cockpit.tick()
    assert cockpit.autopilot.doctrine == cockpit.doctrine == Doctrine(release="hold")


@pytest.mark.parametrize("orders, fires", [({}, True), ({"release": "when_attacked"}, False), ({"release": "hold"}, False)])
def test_a_match_is_handed_over_with_the_orders_that_were_given_before(sit: Sit, orders: dict[str, Any], fires: bool) -> None:
    """Nobody has attacked us. A model that says so first and hands over the match then does not have its missiles fly at the next look."""
    game = Table("playing")
    cockpit = sit(game)
    tools = MatchTools(cockpit)
    tools.command(**orders)
    tools.autopilot("full")
    game.speed = 20.0                                                       # It stood still while the model was thinking, and nobody can give orders then
    cockpit.tick()
    assert bool(game.missiles()) is fires


def test_a_match_that_was_there_already_is_watched_too(sit: Sit) -> None:
    cockpit = sit(Table("playing"))
    MatchTools(cockpit).wait()
    assert cockpit._watch is not None


# ---------------------------------------------------------------------------------------------------------------------
# What is written down


def test_the_logbook_has_what_was_done_by_hand_and_no_looks(sit: Sit, tmp_path: Path) -> None:
    cockpit = sit(Table("playing"))
    cockpit.toolbox.pictures = False
    book = cockpit.keep_logbook(tmp_path / "book.jsonl")
    use(cockpit, "situation", full=True)
    use(cockpit, "look")
    use(cockpit, "options", unit="u1")
    assert logbook.read(book.path) == []
    order = {"units": ["u1"], "action": "set_state", "state": "launch"}
    use(cockpit, "order", **order)
    match, hand = logbook.read(book.path)
    assert (hand["kind"], hand["tool"], hand["arguments"]) == ("hand", "order", order) and hand["text"].startswith("In state launch: u1")
    assert {tool.name for tool in cockpit.tools() if tool.read_only} == {"situation", "look", "options"}, "these need nobody's permission"


def test_every_seat_has_a_logbook_of_its_own(sit: Sit, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Two clients on one computer, one that was started for us and records its matches, and one of which we know nothing."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path))
    monkeypatch.setattr(launcher, "stop", lambda info: None)
    ours = launcher.ClientInfo(pid=1, port=5999, name="", command=[], log="/logs/5999.log", started=0.0, replays="/recordings")
    other = Table("playing")
    other.port = 5998
    for game, started, name, replays in ((Table("playing"), ours, "logbook-5999.jsonl", "/recordings"), (other, None, "logbook-5998.jsonl", None)):
        cockpit = sit(game, started=started)
        cockpit.keep_logbook()
        cockpit.command({"release": "hold"})
        match, _ = logbook.read(tmp_path / "seats" / name)
        assert match["kind"] == "match" and match["replays"] == replays, "where the recording of the match is, for the album"
