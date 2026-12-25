"""The tapes, and the stand-ins that speak from them. The other tests here are only as good as these."""

from __future__ import annotations

import json
import os
import re
import socket
import time
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import geo
from defcon_ai.client import GameClient
from defcon_ai.errors import ApiError
from defcon_testkit import DATA, golden, record
from defcon_testkit.proxy import RecordingProxy
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import ENDING, Tape, tape, thin
from defcon_testkit.world import NotRecorded, RecordedClient, World

TAPES = sorted(path.name.removesuffix(ENDING) for path in DATA.glob(f"*{ENDING}"))
LIFE = ["idle", "lobby", "defcon5_empty", "defcon5_placed", "defcon4_sailing", "defcon3_scouting", "defcon3_fighting", "defcon2_waiting", "defcon1_begins", "defcon1_strike", "defcon1_incoming",
        "defcon1_cities_hit", "defcon1_late", "victory_timer", "finished", "second_match"]


# ---------------------------------------------------------------------------------------------------------------------
# What is on the tapes


def test_the_tapes_cover_the_life_of_a_match() -> None:
    assert list(tape("match").moments) == LIFE, "in this order"


def test_the_tapes_have_what_the_game_can_say() -> None:
    """Every kind of event but the two that nobody can bring about at will, and every code with which the game refuses something."""
    events = {event["event"] for name in TAPES for event in tape(name).events}
    assert events >= {"phase", "defcon", "speed", "chat", "launch", "sighted", "lost", "destroyed", "city_hit", "placed", "arrived", "idle", "alliance", "vote", "victory_timer", "finished"}
    refused = {exchange.answer["error"]["code"] for name in TAPES for exchange in tape(name).exchanges if exchange.refused}
    assert refused >= {"unknown_method", "bad_params", "not_connected", "wrong_phase", "not_permitted", "invalid_position", "invalid_target", "defcon_required", "no_such_unit", "none_left", "no_graphics"}


def test_the_tapes_are_small() -> None:
    sizes = {path.name: path.stat().st_size for path in DATA.glob(f"*{ENDING}")}
    assert sum(sizes.values()) < 2_000_000, sizes


@pytest.mark.parametrize("name", [name for name in TAPES if name != "perimeter"])         # Nobody recorded that match, and 1,230 events in the middle of it are lost
def test_the_events_of_a_tape_are_complete(name: str) -> None:
    """Numbered without a gap, the time never running backwards but where another match begins."""
    events = tape(name).events
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    for before, after in zip(events, events[1:]):
        assert after["time"] >= before["time"] or after["event"] == "phase", after


@pytest.mark.parametrize("name", TAPES)
def test_every_request_on_a_tape_has_its_answer(name: str) -> None:
    source = tape(name)
    asked = sum(1 for entry in source.entries if "ask" in entry and isinstance(entry["ask"].get("method"), str))
    unanswered = asked - len(source.exchanges)
    assert unanswered <= sum(1 for entry in source.entries if entry.get("is") == "closed"), "only the last request before a connection is closed may lack one"


# ---------------------------------------------------------------------------------------------------------------------
# A world that stands still


def test_a_moment_answers_what_the_game_answered(world_at: Callable[..., World]) -> None:
    source = tape("match")
    world = world_at("match", "defcon3_scouting")
    for exchange in source.during("defcon3_scouting"):
        if exchange.method != "events":
            assert world.answer(exchange.method, exchange.params) == exchange.answer, (exchange.method, exchange.params)


def test_answers_are_copies(world_at: Callable[..., World]) -> None:
    world = world_at("match", "defcon3_scouting")
    world.result("state")["units"].clear()
    world.result("status")["phase"] = "idle"
    assert world.result("state")["units"] and world.result("status")["phase"] == "playing"


def test_sections_are_cut_out_of_the_whole_state(world_at: Callable[..., World]) -> None:
    world = world_at("match", "defcon3_scouting")
    everything = world.result("state")
    assert world.result("state", sections=["me", "cities"]) == {name: everything[name] for name in ("time", "defcon", "me", "cities")}
    assert world.result("state", sections=[]) == {"time": everything["time"], "defcon": 3}
    refused = world.answer("state", {"sections": ["me", "bogus"]})
    assert refused["error"]["code"] == "bad_params" and "There is no such section" in refused["error"]["message"]


def test_the_events_of_a_moment_end_there(world_at: Callable[..., World]) -> None:
    everything = tape("match").events
    world = world_at("match", "defcon3_scouting")
    newest = world.result("events", limit=1)["newest"]
    assert everything[newest - 1]["time"] <= world.result("state")["time"] <= everything[newest]["time"]
    found: list[dict[str, Any]] = []
    while batch := world.result("events", since=len(found), limit=50)["events"]:
        found += batch
    assert found == everything[:newest]
    assert world.result("events", since=newest, limit=5) == {"events": [], "last": newest, "newest": newest}
    assert world.answer("events", {"since": -1})["error"]["code"] == world.answer("events", {"limit": 5000})["error"]["code"] == "bad_params"


def test_a_short_list_of_targets_is_the_top_of_the_long_one(world_at: Callable[..., World]) -> None:
    world = world_at("match", "defcon1_begins")
    shooter = next(params["id"] for method, params in ((exchange.method, exchange.params) for exchange in world.exchanges) if method == "targets" and params.get("state") == "launch")
    full = world.result("targets", id=shooter, state="launch", limit=40)["targets"]
    assert len(full) > 10
    assert world.result("targets", id=shooter, state="launch", limit=3)["targets"] == full[:3]
    assert world.result("targets", id=shooter, state="launch")["targets"] == full[:10], "ten, if nobody says how many"


def test_things_that_are_not_there_are_refused_like_in_the_game(world_at: Callable[..., World]) -> None:
    world = world_at("match", "defcon3_scouting")
    assert world.answer("unit", {"id": 4711})["error"] == {"code": "no_such_unit", "message": "There is no unit 4711. Your units are in 'units' in state. It may have been destroyed or have landed."}
    assert world.answer("impact", {"id": 4711})["error"]["code"] == "no_such_unit"
    assert world.answer("can_move_fleet", {"fleet": 200, "lon": 0, "lat": 0})["error"] == {"code": "no_such_unit", "message": "You have no fleet 200, or its ships are lost or not placed yet. See 'fleets' in state."}


def test_what_is_not_on_the_tape_fails_the_test(world_at: Callable[..., World]) -> None:
    """And not as an error of the game, which the code under test might take in its stride."""
    world = world_at("match", "defcon3_scouting")
    unit = world.result("state")["units"][0]["id"]
    for method, params in (("measure", {"from": {"lon": 1, "lat": 1}, "to": {"lon": 2, "lat": 2}}), ("set_state", {"id": unit, "state": "launch"}), ("dance", {})):
        with pytest.raises(NotRecorded, match=f"has no answer to {method}"):
            world.answer(method, params)
    with pytest.raises(KeyError, match="It has: idle, lobby"):
        World.at("match", "nowhere")


def test_distances_are_the_same_in_every_match(world_at: Callable[..., World]) -> None:
    """Which is why a world may take the answer to `measure` from another moment, and from the tape of the seas."""
    told: dict[str, set[str]] = {}
    for name in TAPES:
        for exchange in tape(name).exchanges:
            if exchange.method == "measure" and not exchange.refused:
                told.setdefault(json.dumps(exchange.params, sort_keys=True), set()).add(json.dumps(exchange.result, sort_keys=True))
    assert len(told) > 20 and all(len(answers) == 1 for answers in told.values())
    far = {"from": {"lon": 0.0, "lat": 0.0}, "to": {"lon": 179.0, "lat": 0.0}}
    assert world_at("match", "defcon3_scouting").answer("measure", far) == world_at("seas", "waiting").answer("measure", far)


def test_an_obliging_world_does_what_it_is_told() -> None:
    """As far as one can see at once. The tape is as it was, and so is the next world that is made from it."""
    world = World.at("match", "defcon1_begins", obliging=True)
    silo, other = (unit["id"] for unit in world.result("state")["units"][:2])
    fleet = world.result("state")["fleets"][0]["id"]
    assert world.result("unit", id=silo)["state"] == "defend"
    world.result("set_state", id=silo, state="launch")
    assert world.result("batch", orders=[{"method": "attack", "params": {"id": silo, "target": 100001}}] * 3 + [{"method": "move_fleet", "params": {"fleet": fleet, "lon": 0, "lat": 0}}]) == {"results": [{}] * 4}
    units = {unit["id"]: (unit["state"], unit["queue"]) for unit in world.result("state")["units"]}
    assert units[silo] == ("launch", 3) and units[other] == ("defend", 0)
    assert (world.result("unit", id=silo)["state"], world.result("unit", id=silo)["queue"]) == ("launch", 3)
    assert world.result("state", sections=["fleets"])["fleets"][0]["moving"] is True
    assert World.at("match", "defcon1_begins").result("unit", id=silo)["state"] == "defend"
    assert [method for method, _ in world.orders()] == ["set_state", "batch"]

    empty = World.at("match", "defcon5_empty", obliging=True)
    empty.result("place", type="silo", lon=10.0, lat=50.0)
    empty.result("place_fleet", ships=["sub", "sub"], lon=0.0, lat=65.0)
    state = empty.result("state")
    assert [(unit["type"], unit.get("fleet")) for unit in state["units"]] == [("silo", None), ("sub", 0), ("sub", 0)] and len({unit["id"] for unit in state["units"]}) == 3
    assert state["fleets"][0]["units"] == [unit["id"] for unit in state["units"][1:]]
    assert (state["me"]["units_left"]["silo"], state["me"]["units_left"]["sub"]) == (5, 10)


def test_an_obliging_world_forgets_buildings_that_are_too_close_as_the_game_does() -> None:
    """It says yes to them. Who wants to know has to count them, or has to have asked for a place that is free."""
    world = World.at("match", "defcon5_empty", obliging=True)
    spots = [(place["lon"], place["lat"]) for place in world.result("suggest_placement", type="silo", count=6)["places"]]
    at = geo.destination(*spots[0], 90.0, 5.0)
    assert world.result("batch", orders=[{"method": "place", "params": {"type": "silo", "lon": lon, "lat": lat}} for lon, lat in (spots[0], at)]) == {"results": [{}, {}]}
    assert [(unit["lon"], unit["lat"]) for unit in world.result("state")["units"]] == [spots[0]] and world.result("state")["me"]["units_left"]["silo"] == 5
    free = [(place["lon"], place["lat"]) for place in world.result("suggest_placement", type="silo", count=6)["places"]]
    assert free == spots[1:], "what stands on the tape was asked when nothing had been placed yet"
    world.result("place", type="silo", lon=free[0][0], lat=free[0][1])
    assert len(world.result("state")["units"]) == 2


# ---------------------------------------------------------------------------------------------------------------------
# A world that goes on


def test_a_call_is_played_step_by_step() -> None:
    """Looks go forward through the tape up to the next order, and an order has to be the one that was given."""
    source = tape("tools")
    batches = [(call, [exchange for exchange in World.during(source, call).exchanges if exchange.method == "batch"]) for call in source.calls if call.what["tool"] == "place"]
    call, recorded = next((call, orders) for call, orders in batches if len(orders) == 1)
    kind, number = recorded[0].params["orders"][0]["params"]["type"], len(recorded[0].params["orders"])
    world = World.during(source, call)
    before = world.result("state")["me"]["units_left"][kind]
    for _ in range(50):
        assert world.result("state")["me"]["units_left"][kind] == before, "nothing is placed as long as nobody has ordered it"
    with pytest.raises(NotRecorded, match="the program orders ready"):
        world.answer("ready")
    assert world.answer("batch", recorded[0].params) == recorded[0].answer
    seen = [world.result("state")["me"]["units_left"][kind] for _ in range(50)]
    assert seen[-1] == before - number and sorted(seen, reverse=True) == seen
    with pytest.raises(NotRecorded, match="nothing more was ordered"):
        world.answer("batch", recorded[0].params)
    assert [method for method, _ in world.orders()] == ["ready", "batch", "batch"]


# ---------------------------------------------------------------------------------------------------------------------
# The stand-ins


def test_the_client_without_a_connection_is_a_real_client(world_at: Callable[..., World]) -> None:
    client = RecordedClient(world_at("match", "defcon3_scouting"))
    assert client.connected and client.connect().protocol == 1
    assert client.status().phase == "playing" and client.state("me").me is not None
    with pytest.raises(ApiError) as refused:
        client.unit(4711)
    assert refused.value.code == "no_such_unit"
    assert client.wait(5, timeout_real=0.1).reason == "timeout"
    client.close()
    assert not client.connected


def test_client_and_server_give_the_same_answers(server: Callable[..., TapeServer], connect: Callable[..., GameClient], world_at: Callable[..., World]) -> None:
    near, far = RecordedClient(world_at("match", "defcon1_strike")), connect(server("match", "defcon1_strike"))
    assert near.state().raw == far.state().raw
    assert near.status().raw == far.status().raw
    assert [event.raw for event in near.events(0, 2000)[0]] == [event.raw for event in far.events(0, 2000)[0]]
    unit = near.state().units[0].id
    assert near.unit(unit).raw == far.unit(unit).raw


def test_the_server_serves_one_request_after_the_other(server: Callable[..., TapeServer]) -> None:
    """Like the game: on one connection a `wait` holds up whatever comes behind it."""
    game = server()
    with socket.create_connection(("127.0.0.1", game.port), timeout=5.0) as program, program.makefile("rb") as answers:
        program.sendall(b'{"id": 1, "method": "wait", "params": {"timeout_real": 0.2}}\n{"id": 2, "method": "status"}\n')
        began = time.monotonic()
        assert [json.loads(answers.readline())["id"] for _ in range(2)] == [1, 2]
        assert time.monotonic() - began > 0.15


# ---------------------------------------------------------------------------------------------------------------------
# Making tapes


def test_the_proxy_changes_nothing_and_writes_everything_down(server: Callable[..., TapeServer], tmp_path: Path) -> None:
    game = server()
    with RecordingProxy(("127.0.0.1", game.port)) as proxy:
        with GameClient(port=proxy.port, timeout=5.0, name="recorded") as client:
            client.subscribe()
            state = client.state()
            pushed = game.happen(2)
            assert [client.next_event(5.0), client.next_event(5.0)]
            with pytest.raises(ApiError):
                client.unit(4711)
        give_up = time.monotonic() + 5.0
        while not any(entry.get("is") == "closed" for entry in proxy.recorder.entries) and time.monotonic() < give_up:
            time.sleep(0.005)
        entries = list(proxy.recorder.entries)
    assert state.raw == game.world.result("state")
    assert [entry["is"] for entry in entries if "is" in entry] == ["open", "closed"]
    assert [entry["push"] for entry in entries if "push" in entry] == pushed

    made = Tape({"title": "a test", "game": {"protocol": 1}}, entries)
    methods = [exchange.method for exchange in made.exchanges]
    assert methods[0] == "hello" and methods[-2:] == ["state", "unit"] and set(methods[1:-2]) == {"events", "subscribe"}
    assert [exchange.refused for exchange in made.exchanges] == [False] * (len(methods) - 1) + [True]

    size = made.save(tmp_path / "a.tape.xz")
    again = Tape.load(tmp_path / "a.tape.xz")
    assert size < len(json.dumps(entries)) / 5
    assert again.entries == entries and again.about == made.about and again.events == made.events
    assert "1 unit" in again.tell() and "1 no_such_unit" in again.tell()


def test_the_proxy_passes_on_what_it_does_not_understand() -> None:
    """Bytes are bytes."""
    with socket.create_server(("127.0.0.1", 0)) as listener, RecordingProxy(("127.0.0.1", listener.getsockname()[1])) as proxy:
        with socket.create_connection(("127.0.0.1", proxy.port), timeout=5.0) as program:
            game, _ = listener.accept()
            with game:
                program.sendall(b"GET / HTTP/1.1\r\n")
                assert game.recv(100) == b"GET / HTTP/1.1\r\n"
                game.sendall(b"\xff\xfe not text\n")
                assert program.recv(100) == b"\xff\xfe not text\n"
        assert [entry["from"] for entry in proxy.recorder.entries if "garbled" in entry] == ["program", "game"]


def test_the_recorder_uses_only_what_is_public() -> None:
    """Nobody runs it for months, and then it has to work. What begins with an underscore may be gone by then, and no other test would say so."""
    source = (Path(record.__file__)).read_text(encoding="utf-8")
    assert re.findall(r"\b(?:pilot|pilots|builder|board|boards|second|tools|box|reflexes|game|client|studio|launcher|session|cli|geo)\._\w+", source) == []


class NoStudio(record.Studio):
    """Without a game client: a session only notes that it took place."""

    def __enter__(self) -> record.Studio:
        return self

    def tape(self, every: float) -> Tape:
        return Tape({"title": self.title}, self.recorder.entries)


@pytest.mark.parametrize("course, matches", [("good", 1), ("endless good", 2), ("endless short endless good", 4), ("endless endless endless endless good", None)])
def test_a_match_that_took_another_course_is_played_again(course: str, matches: int | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Some matches never come to an end, and a tape that calls them finished would lie. The old tape stays until there is a better one."""
    courses, played = iter(course.split()), []

    def session(studio: record.Studio) -> None:
        played.append(next(courses))
        studio.recorder.note(moment=played[-1], about="")
        studio.recorder.note(moment=None)
        if played[-1] != "good":
            raise record.AnotherCourse("The match does not end.")

    monkeypatch.setattr(record, "Studio", NoStudio)
    monkeypatch.setitem(record.SESSIONS, "match", record.Session(session))
    old = tmp_path / f"match{ENDING}"
    old.write_bytes(b"the old one")
    if matches is None:
        with pytest.raises(SystemExit, match="the old one has not been touched"):
            record.record("match", folder=tmp_path)
        assert old.read_bytes() == b"the old one" and len(played) == record.SESSIONS["match"].attempts
    else:
        assert list(Tape.load(record.record("match", folder=tmp_path)).moments) == ["good"], "nothing of the matches before"
        assert len(played) == matches


def test_a_program_that_finds_no_game_behind_the_proxy() -> None:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        nobody = listener.getsockname()[1]
    with RecordingProxy(("127.0.0.1", nobody)) as proxy, socket.create_connection(("127.0.0.1", proxy.port), timeout=5.0) as program:
        assert program.recv(10) == b""


def test_thinning_leaves_out_only_what_was_asked_again_and_again() -> None:
    def talk(number: int, method: str, result: Any, t: float) -> list[dict[str, Any]]:
        return [{"t": t, "link": 1, "ask": {"id": number, "method": method}}, {"t": t, "link": 1, "answer": {"id": number, "result": result}}]

    entries: list[dict[str, Any]] = []
    for step in range(100):
        entries += talk(3 * step, "status", {"phase": "playing", "time": step * 10.0}, step)
        entries += talk(3 * step + 1, "events", {"events": [{"event": "idle", "seq": 1 + step // 40}] if step % 40 == 0 else [], "last": 1 + step // 40}, step)
        if step == 50:
            entries.append({"t": step, "moment": "here", "about": ""})
        if step == 53:
            entries.append({"t": step, "moment": None})
        if step == 70:
            entries += talk(1000, "place", {"left": 5}, step)
    thinned = Tape({}, thin(entries, every=300.0))
    kept = [exchange.result["time"] for exchange in thinned.exchanges if exchange.method == "status"]
    assert kept == [0.0, 300.0, 510.0, 520.0, 530.0, 600.0, 900.0], "one per 300 seconds, and everything while the match stood still"
    assert len(thinned.events) == 3
    assert [exchange.method for exchange in thinned.exchanges if exchange.method == "place"] == ["place"]


# ---------------------------------------------------------------------------------------------------------------------
# Golden texts


def test_a_text_that_has_changed_is_shown_and_can_be_written_anew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(golden, "GOLDEN", tmp_path)
    monkeypatch.delenv(golden.UPDATE, raising=False)
    with pytest.raises(pytest.fail.Exception, match=r"There is no golden file report/first\.txt.*golden --write"):
        golden.check_golden("report/first.txt", "SITUATION\nall quiet")
    monkeypatch.setenv(golden.UPDATE, "1")
    golden.check_golden("report/first.txt", "SITUATION\nall quiet   ")
    monkeypatch.delenv(golden.UPDATE)
    golden.check_golden("report/first.txt", "SITUATION\nall quiet")
    with pytest.raises(pytest.fail.Exception) as failed:
        golden.check_golden("report/first.txt", "SITUATION\n3 missiles at you")
    assert "\n-all quiet\n+3 missiles at you" in str(failed.value)


def test_the_command_that_writes_them_anew(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same words in every shell. Windows has no way to set a variable for one command."""
    asked: list[list[str]] = []
    monkeypatch.setenv(golden.UPDATE, "")
    monkeypatch.setattr(pytest, "main", lambda words: asked.append(words) or os.environ[golden.UPDATE] == "1" and 0)
    assert golden.main(["--write", "-k", "doctrines"]) == 0
    assert asked == [[str(DATA.parent), "-q", "-k", "doctrines"]]


def test_no_golden_text_is_left_over() -> None:
    assert golden.main() == 0
