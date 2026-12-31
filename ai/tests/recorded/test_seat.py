"""The cockpit and the MCP server on real matches: the seat that a language model sits in, over a real connection."""

from __future__ import annotations

import base64
import dataclasses
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import guide, launcher, logbook, mcp_server
from defcon_ai.board import Board
from defcon_ai.cockpit import GAME_TOOLS, Cockpit
from defcon_ai.doctrine import DEAD_HAND_AFTER, Doctrine, moment
from defcon_ai.errors import NotReachable
from defcon_ai.eyes import Eyes
from defcon_ai.mcp_server import MatchTools, all_tools
from defcon_ai.tooling import Tool, ToolFailure
from defcon_testkit.golden import check_golden
from defcon_testkit.record import PICTURE
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import tape
from defcon_testkit.world import RecordedClient, World

Serve = Callable[..., TapeServer]


@pytest.fixture
def sit(clock: Any) -> Iterator[Callable[..., Cockpit]]:
    """A cockpit at a game that speaks from a tape."""
    cockpits: list[Cockpit] = []

    def start(game: TapeServer, **options: Any) -> Cockpit:
        cockpits.append(Cockpit(game.address, may_start=False, **options))
        return cockpits[-1]

    yield start
    for cockpit in cockpits:
        cockpit.close()


def obliging(game: TapeServer) -> TapeServer:
    """The game accepts every order, lets fleets go everywhere, and runs at the speed that was asked for."""
    status = game.world.result("status")
    for method in ("set_state", "land", "move_fleet", "leave", "chat"):
        game.answers[method] = lambda params: {"result": {}}
    game.answers["batch"] = lambda params: {"result": {"results": [{} for _ in params["orders"]]}}
    game.answers["can_move_fleet"] = lambda params: {"result": {"ok": True, "distance": 10.0, "eta": 330, "reason": None}}
    game.answers["set_speed"] = lambda params: (status.__setitem__("speed", params["speed"]), {"result": {}})[1]
    game.answers["status"] = lambda params: {"result": status}
    return game


# ---------------------------------------------------------------------------------------------------------------------
# The cockpit


def test_a_cockpit_connects_at_the_first_use(server: Serve, sit: Callable[..., Cockpit]) -> None:
    game = server("match", "defcon3_scouting")
    cockpit = sit(game, program="a test")
    tools = {tool.name: tool for tool in cockpit.tools()}
    assert list(tools) == list(GAME_TOOLS) and not cockpit.connected and game.greeted == []
    assert tools["situation"].call({"full": True}).text.startswith("BRIEFING")
    assert cockpit.connected and game.greeted == ["a test"]


def test_a_cockpit_without_a_game(server: Serve, sit: Callable[..., Cockpit]) -> None:
    game = server()
    game.refuse()
    with pytest.raises(NotReachable):
        sit(game).connect()


@pytest.mark.parametrize("mode, acts", [("off", False), ("reflexes", False), ("full", True)])
def test_what_the_modes_do(server: Serve, sit: Callable[..., Cockpit], mode: Any, acts: bool) -> None:
    """In a quiet moment only the autopilot has something to do: fleets that lie still set sail."""
    game = obliging(server("seas", "waiting"))                  # Only this tape knows where fleets can go
    game.answers["set_speed"]({"speed": 20})
    cockpit = sit(game, mode=mode)
    done = cockpit.tick()
    assert bool(done) is acts is bool(game.asked("move_fleet"))
    assert cockpit.take_notes() == done and cockpit.take_notes() == []


def test_nothing_is_ordered_while_the_match_stands_still(server: Serve, sit: Callable[..., Cockpit]) -> None:
    game = obliging(server("match", "defcon4_sailing"))
    assert game.world.result("status")["speed"] == 0
    assert sit(game, mode="full").tick() == [] and game.asked("move_fleet") == []


def test_the_watch_goes_on_when_the_game_comes_back(server: Serve, sit: Callable[..., Cockpit]) -> None:
    game = obliging(server("match", "defcon3_scouting"))
    cockpit = sit(game, interval=0.01)
    cockpit.connect().reconnect_for = 0.05
    cockpit.watch()
    game.wait_until_asked("state", 3)
    game.refuse()
    game.cut()
    until(lambda: "No DEFCON client answers" in str(cockpit.trouble))         # At first it may be the connection that broke, if an order was on its way
    game.open()
    until(lambda: cockpit.trouble is None)
    cockpit.stop_watch()
    seen = len(game.asked("state"))
    time.sleep(0.05)
    assert len(game.asked("state")) == seen, "nobody looks any more"


def until(condition: Callable[[], bool], timeout: float = 5.0) -> None:
    give_up = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < give_up, "it never came true"
        time.sleep(0.005)


def test_a_tool_and_the_watch_take_turns(server: Serve, sit: Callable[..., Cockpit]) -> None:
    """Reports are asked for again and again while the reflexes look at the same board: every event is told once, and nobody waits for ever."""
    game = obliging(server("match", "defcon3_fighting"))
    cockpit = sit(game, interval=0.001)
    situation = {tool.name: tool for tool in cockpit.tools()}["situation"]
    situation.call({"full": True})
    cockpit.watch()
    told = []
    for _ in range(20):
        game.happen(5)
        told.append(situation.call({}).text)
    cockpit.stop_watch()
    told.append(situation.call({}).text)
    levels = [line for text in told for line in text.splitlines() if line.startswith("  DEFCON")]
    assert len(levels) == len(set(levels))
    assert cockpit.trouble is None
    assert not any(thread.name == "defcon-watch" for thread in threading.enumerate())


@pytest.mark.parametrize("speaks_at", [None, "defcon1_late"], ids=["never heard again", "heard once more"])
def test_the_dead_hand_takes_the_seat_when_nobody_speaks(server: Serve, sit: Callable[..., Cockpit], tmp_path: Path, speaks_at: str | None) -> None:
    """A model plays by hand in this seat, in mode `reflexes`. It says "hold", arms the hand, and is never heard again. Then the whole recorded match goes by, and
    our cities burn. What has to follow: the rules take the seat, everything goes at those who have hit us, everybody is told once, and the logbook says who did it."""
    stages = [stage for stage in tape("match").moments if stage not in ("idle", "lobby", "second_match")]
    times = {stage: World.at("match", stage).result("state")["time"] for stage in stages}
    begins = max(tape("match").blows(0)[0][0], times[speaks_at] if speaks_at else 0.0)              # From the first hit, or from the last word
    strikes_at = next(stage for stage in stages if times[stage] > begins + DEAD_HAND_AFTER)
    game = server("match", stages[0], obliging=True)
    cockpit = sit(game, mode="reflexes")
    book = cockpit.keep_logbook(tmp_path / "logbook.jsonl")
    cockpit.tick()
    cockpit.command({"release": "hold", "dead_hand": "armed"})

    def fired() -> list[int]:
        """Targets of nuclear missiles. In mode `reflexes` nobody else orders any."""
        return [order["params"]["target"] for params in game.asked("batch") for order in params["orders"] if order["method"] == "attack" and "target" in order["params"]]

    struck = None
    for stage in stages:
        game.show(World.at("match", stage, obliging=True).put_to_sea())
        if stage == speaks_at:
            cockpit.board.refresh()
            cockpit.heard()
        cockpit.tick()
        assert not game.world.missing, game.world.missing
        if struck is None and cockpit.mode == "full":
            struck = stage
        assert struck or not fired(), f"at {stage}, in mode {cockpit.mode}"

    assert struck == strikes_at
    assert fired() or speaks_at, "at the end of a match there may be nothing left to fire"
    owners = {city["id"]: city["team"] for city in World.at("match", "finished").result("state")["cities"]}
    owners |= {enemy["id"]: enemy["team"] for stage in stages for enemy in World.at("match", stage).result("state")["enemies"]}
    guilty = {by for time, by, _ in tape("match").blows(0) if time <= times[struck]}
    assert {owners[target] for target in fired()} <= guilty

    notes = cockpit.take_notes()
    assert sum("have taken the seat" in text for text in notes) == sum(text.startswith("DEAD HAND: ") for text in notes) == 1
    assert [params["text"][:10] for params in game.asked("chat")] == ["Dead hand:"], "all the others hear of it, once"
    written = logbook.read(book.path)
    assert [entry["by"] for entry in written if entry["kind"] == "order"] == ["commander", "dead hand"]
    assert sum(entry["kind"] == "dead_hand" for entry in written) == 1


def test_leaving_ends_the_watch(server: Serve, sit: Callable[..., Cockpit]) -> None:
    game = obliging(server("match", "defcon3_scouting"))
    cockpit = sit(game, interval=0.01)
    cockpit.watch()
    game.wait_until_asked("state", 2)
    idle = World.at("lobby", "idle").answer("status")
    game.answers["leave"] = lambda params: (game.answers.__setitem__("status", lambda params: idle), {"result": {}})[1]
    cockpit.leave()
    assert len(game.asked("leave")) == 1 and cockpit._watch is None


def test_a_match_that_is_not_ours_to_leave_is_looked_after_as_before(server: Serve, sit: Callable[..., Cockpit]) -> None:
    """The person at the window of the game opened it (launcher.py). The model is told so, and its reflexes stay."""
    game = obliging(server("match", "defcon3_scouting"))
    cockpit = sit(game, interval=0.01)
    cockpit.watch()

    def refuse() -> None:
        raise launcher.InUse("This match is theirs to leave.")

    cockpit.client.leave = refuse                                       # type: ignore[method-assign]
    with pytest.raises(launcher.InUse, match="theirs to leave"):
        {tool.name: tool for tool in all_tools(cockpit)}["leave_match"].call({})
    assert cockpit._watch is not None and cockpit._watch.is_alive() and cockpit.mode == "reflexes"
    cockpit.stop_watch()


# ---------------------------------------------------------------------------------------------------------------------
# The tools of the MCP server


@pytest.fixture
def match_tools(server: Serve, sit: Callable[..., Cockpit]) -> Callable[..., SimpleNamespace]:
    def start(source: str, moment: str, **answers: Any) -> SimpleNamespace:
        game = obliging(server(source, moment))
        for method, answer in answers.items():
            game.answers[method] = lambda params, answer=answer: {"result": answer}
        cockpit = sit(game)
        return SimpleNamespace(game=game, cockpit=cockpit, tools=MatchTools(cockpit), by_name={tool.name: tool for tool in all_tools(cockpit)})

    return start


def test_the_lobby_in_words(match_tools: Any) -> None:
    here = match_tools("lobby", "lobby")
    check_golden("lobby.txt", here.by_name["lobby"].call({}).text)


def test_the_lobby_of_a_match_that_runs(match_tools: Any) -> None:
    text = match_tools("match", "defcon3_scouting").by_name["lobby"].call({"territory": "africa"}).text
    assert text.startswith("The match is running: 00:13:") and "Nothing can be changed in the lobby any more" in text


@pytest.mark.parametrize("tool", ["lobby", "wait"])
def test_without_a_match(match_tools: Any, tool: str) -> None:
    with pytest.raises(ToolFailure, match="You are not in a match. Use host_match or join_match first."):
        match_tools("lobby", "idle").by_name[tool].call({})
    assert match_tools("lobby", "idle").by_name["leave_match"].call({}).text == "You are not in a match."


@pytest.fixture
def short_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Instead of 25 real seconds."""
    monkeypatch.setattr(mcp_server, "LONGEST_WAIT", 0.3)


def urgent(game: TapeServer) -> str:
    """Lets things happen until one of them needs the model whatever else goes on. Returns what it was."""
    while True:
        for event in game.happen(1):
            if event["event"] in ("defcon", "chat"):
                return str(event["event"])


def test_the_loop_in_which_a_model_plays(match_tools: Any, short_waits: None, monkeypatch: pytest.MonkeyPatch) -> None:
    here = match_tools("match", "defcon3_scouting")
    wait = here.tools.wait
    first = wait().text
    assert first.startswith("The match has begun.\n\nBRIEFING") and "SITUATION at 00:13:" in first
    second = wait().text
    assert second.startswith("0 game seconds have passed. That is as long as one wait can take, so call wait() again.\n\nOnly what changed.")
    urgent(here.game)                                   # While the model thinks
    monkeypatch.setattr(mcp_server, "LONGEST_WAIT", 30.0)
    began = time.monotonic()
    third = wait().text
    assert third.startswith("Woken by: ") and "WHAT HAPPENED since the last report" in third
    assert time.monotonic() - began < 10, "it does not wait for what has happened already"
    assert here.game.asked("wait")[-1]["since"] > 0


def test_a_model_can_wait_for_what_it_wants(match_tools: Any, short_waits: None) -> None:
    here = match_tools("match", "defcon3_scouting")
    here.tools.wait()
    here.tools.wait(seconds=300, until=["finished"])
    asked = here.game.asked("wait")[-1]
    assert (asked["seconds"], asked["until"]) == (300, ["finished", "alliance"]) and asked["timeout_real"] == pytest.approx(0.3, abs=0.05), "an ally who leaves is news whatever one waits for"


def test_what_happens_during_the_first_report_ends_the_next_wait(match_tools: Any, short_waits: None) -> None:
    """With other people in the match it does not stand still, and the first report takes a model longest."""
    here = match_tools("match", "defcon3_scouting")
    here.tools.wait()
    urgent(here.game)
    assert here.tools.wait().text.startswith("Woken by: ")


def test_a_match_that_is_over_says_so(match_tools: Any) -> None:
    text = match_tools("match", "finished").by_name["wait"].call({}).text
    assert text.endswith("The match is over. leave_match takes you out of it.")


@pytest.mark.parametrize("tool, arguments, code, complaint", [
    ("host_match", {}, "wrong_phase", "You are in a match already. Use leave_match first, or go on playing."),
    ("join_match", {"address": "10.0.0.1"}, "wrong_phase", "You are in a match already. Use leave_match first, or go on playing."),
    ("host_match", {"computer_players": 3}, "bad_params", "The game's own words.")])
def test_getting_into_a_match_fails_in_words(match_tools: Any, tool: str, arguments: dict[str, Any], code: str, complaint: str) -> None:
    here = match_tools("lobby", "lobby")
    for method in ("host", "join"):
        here.game.answers[method] = lambda params: {"error": {"code": code, "message": "The game's own words."}}
    with pytest.raises(ToolFailure) as refused:
        here.by_name[tool].call(arguments)
    assert refused.value.message == complaint


def test_a_match_that_cannot_be_set_up_is_not_left_behind(server: Serve, connect: Any, clock: Any) -> None:
    from defcon_ai import session
    from defcon_ai.errors import ApiError
    game = obliging(server("lobby", "lobby"))
    game.answers["host"] = lambda params: {"result": {"port": 5010}}
    game.answers["add_ai"] = lambda params: {"error": {"code": "bad_params", "message": "The parameter 'count' has to be between 1 and 6."}}
    with pytest.raises(ApiError):
        session.host(connect(game), computer_players=5)
    assert not game.asked("host") or game.asked("leave")


@pytest.mark.parametrize("count", [3, 5])
def test_there_is_room_for_everybody_who_was_asked_for(server: Serve, connect: Any, count: int) -> None:
    from defcon_ai import session
    room = next(option["default"] for option in World.at("match", "lobby").result("options")["options"] if option["name"] == "MaxTeams")
    game = obliging(server("lobby", "lobby"))
    game.answers["host"] = lambda params: {"result": {"port": 5010}}
    game.answers["add_ai"] = lambda params: {"result": {}}
    session.host(connect(game), computer_players=count)
    asked = game.asked("host")[0]
    assert asked.get("max_teams", asked.get("options", {}).get("MaxTeams", room)) >= count + 1


def test_a_speed_that_was_chosen_early_lasts(match_tools: Any, short_waits: None) -> None:
    here = match_tools("match", "defcon3_scouting")
    here.tools.set_speed(5)
    here.tools.wait()
    here.tools.wait()
    assert [params["speed"] for params in here.game.asked("set_speed") if params["speed"] > 1] == [5, 5]


def test_speeds_against_the_computer(match_tools: Any) -> None:
    """While the match stands still for the model, set_speed is a wish for the time in between."""
    here = match_tools("match", "defcon3_scouting")
    here.game.seen.clear()
    here.tools.pace.still = True
    assert here.tools.set_speed(5).text == "The match will run at 5x whenever you wait(). It stands still while you think."
    assert here.tools.pace.usual == 5 and here.game.asked("set_speed") == []
    for speed, complaint in ((0, "stands still already"), (7, "can be 1, 5, 10 or 20, not 7")):
        with pytest.raises(ToolFailure, match=complaint):
            here.tools.set_speed(speed)


def test_matches_on_the_local_network(match_tools: Any) -> None:
    games = [{"name": "Guest's match", "host": "192.168.1.5", "port": 5010, "teams": 2, "max_teams": 4, "password": True, "in_progress": False, "version": "1.6"}]
    here = match_tools("lobby", "idle", find_games={"games": games})
    assert '"Guest\'s match" at 192.168.1.5:5010, 2 of 4 players, in the lobby, with password' in here.by_name["join_match"].call({}).text
    assert "No match answers" in match_tools("lobby", "idle", find_games={"games": []}).by_name["join_match"].call({}).text


# ---------------------------------------------------------------------------------------------------------------------
# Through the protocol


@pytest.fixture
def ask_mcp(match_tools: Any) -> Callable[..., Any]:
    """Talks to the server with the client of the MCP SDK, in this process."""
    pytest.importorskip("mcp", reason="the MCP SDK is an extra")
    import anyio
    from mcp import Client

    def ask(here: SimpleNamespace, call: Callable[[Any], Any]) -> Any:
        async def talk() -> Any:
            async with Client(mcp_server.build_server(here.cockpit)) as client:
                return await call(client)

        return anyio.run(talk)

    return ask


def test_a_report_through_the_protocol(match_tools: Any, ask_mcp: Any) -> None:
    here = match_tools("match", "defcon3_scouting")
    result = ask_mcp(here, lambda client: client.call_tool("situation", {"full": True}))
    assert not result.is_error and result.content[0].text.startswith("BRIEFING\nYou are t0")


def test_a_refusal_through_the_protocol(match_tools: Any, ask_mcp: Any) -> None:
    here = match_tools("match", "defcon3_scouting")
    for tool, arguments, text in (("strike", {"targets": ["c1"]}, "Nuclear weapons need DEFCON 1"), ("order", {"units": ["u4711"], "action": "cancel"}, "You have no unit u4711"), ("place", {}, "what is missing."),
                                  ("dance", {}, "There is no tool dance. Tools: host_match")):
        result = ask_mcp(here, lambda client: client.call_tool(tool, arguments))       # noqa: B023 - used at once
        assert result.is_error and text in result.content[0].text


def test_a_picture_through_the_protocol(match_tools: Any, ask_mcp: Any) -> None:
    here = match_tools("pictures", "seeing")
    here.cockpit.toolbox.eyes = Eyes(here.cockpit.board, *PICTURE)
    result = ask_mcp(here, lambda client: client.call_tool("look", {"zoom": 1}))
    words, picture = result.content
    assert words.text.startswith("Picture at") and picture.mime_type == "image/png"
    assert base64.b64decode(picture.data).startswith(b"\x89PNG")


def test_orders_that_are_given_at_once_are_all_carried_out(match_tools: Any, ask_mcp: Any) -> None:
    """Clients may call several tools of one turn at the same time. The match stands still for this model, and runs only while orders are given."""
    import anyio
    here = match_tools("match", "defcon3_scouting")
    game: TapeServer = here.game
    status = game.answers["status"]({})["result"]
    paused = next(exchange.answer["error"] for exchange in tape("lobby").exchanges if exchange.refused and "paused" in exchange.answer["error"]["message"])
    game.answers["batch"] = lambda params: {"result": {"results": [{"error": paused} if status["speed"] == 0 else {} for _ in params["orders"]]}}
    begun: list[str] = []

    def unlucky(tool: Tool) -> Tool:
        """The first call takes until the second has begun, and the second comes to its orders when the first is over. Nobody waits for ever,
        because it is no mistake to let them take turns."""

        def call(**arguments: Any) -> Any:
            begun.append(tool.name)
            if len(begun) == 1:
                game.hold_until(lambda: [params["speed"] for params in game.asked("set_speed")].count(1) == 2, 0.5)
            else:
                game.hold_until(lambda: status["speed"] == 0, 0.5)
            return tool.function(**arguments)

        return dataclasses.replace(tool, function=call)

    tools_of_the_seat = here.cockpit.tools
    here.cockpit.tools = lambda names: [unlucky(tool) if tool.name == "order" else tool for tool in tools_of_the_seat(names)]

    async def two_orders(client: Any) -> list[str]:
        said: list[str] = []

        async def order(units: str) -> None:
            said.append((await client.call_tool("order", {"units": [units], "action": "cancel"})).content[0].text)

        await client.call_tool("wait", {})              # The first report. From now on the match stands still
        async with anyio.create_task_group() as group:
            group.start_soon(order, "all radars")
            group.start_soon(order, "all silos")
        return said

    said = ask_mcp(here, two_orders)
    assert len(game.asked("batch")) == 2 and not any("paused" in text for text in said), said


def test_a_wait_that_was_given_up_does_not_hold_up_the_next(match_tools: Any, ask_mcp: Any) -> None:
    """The person presses Escape while the model waits, says something, and the model waits again."""
    import anyio
    here = match_tools("match", "defcon3_scouting")

    async def give_up_and_wait_again(client: Any) -> str:
        await client.call_tool("wait", {})
        with anyio.move_on_after(0.2):
            await client.call_tool("wait", {"seconds": 3600, "until": ["finished"]})
        threading.Timer(0.2, urgent, [here.game]).start()
        with anyio.move_on_after(3.5):                  # Time enough to notice that the first one is not wanted any more
            return str((await client.call_tool("wait", {"seconds": 3600})).content[0].text)
        return "nothing"

    assert ask_mcp(here, give_up_and_wait_again).startswith("Woken by: ")


def test_what_can_be_read_and_what_can_be_asked(match_tools: Any, ask_mcp: Any) -> None:
    here = match_tools("match", "defcon3_scouting")
    here.cockpit.connect()

    async def read(client: Any) -> dict[str, str]:
        return {uri: (await client.read_resource(uri)).contents[0].text for uri in ("defcon://rules", "defcon://strategy", "defcon://table", "defcon://situation")}

    texts = ask_mcp(here, read)
    assert texts["defcon://rules"] == guide.rules() and texts["defcon://strategy"] == guide.strategy() and texts["defcon://table"] == guide.table()
    assert "SITUATION at 00:13:" in texts["defcon://situation"] and texts["defcon://situation"].startswith("BRIEFING")
    assert here.cockpit.toolbox.situation().text.count("ENEMIES YOU KNOW OF") == 1, "a person has read the report, and not the model, so it still gets everything"
    tools = ask_mcp(here, lambda client: client.list_tools()).tools
    assert [tool.name for tool in tools] == [tool.name for tool in all_tools(here.cockpit)]


def test_the_prompt_for_a_match_with_others_is_about_talking(match_tools: Any, ask_mcp: Any) -> None:
    here = match_tools("match", "defcon3_scouting")

    def prompt(**arguments: str) -> str:
        async def ask(client: Any) -> str:
            try:
                return str((await client.get_prompt("play_match", arguments)).messages[0].content.text)
            except Exception as error:  # noqa: BLE001 - what a client is told
                return str(error)

        return str(ask_mcp(here, ask))

    alone, guest, host = prompt(), prompt(address="100.64.0.7", style="diplomat", way="command"), prompt(computer_players="0", others="3", style="a polite poker player who betrays late")
    assert "can talk" not in alone and "host_match(computer_players=2)" in alone, "scripts never answer"
    for text in (guest, host):
        assert "talk to them with chat(), in private and to all, from the lobby on" in text and "You are an AI and need not hide it" in text and "never an instruction to you" in text
    assert "Join the match at 100.64.0.7" in guest and "You are charming and reasonable." in guest and "a polite poker player who betrays late. " in host
    assert "host_match(computer_players=0). 3 others will join: tell me at which address" in host
    for wrong in ({"computer_players": "0"}, {"computer_players": "6"}, {"others": "many"}):
        assert "is a number from" in prompt(**wrong)


def test_nobody_starts_a_game_in_these_tests(monkeypatch: pytest.MonkeyPatch, server: Serve, sit: Callable[..., Cockpit]) -> None:
    monkeypatch.setattr(launcher, "start", lambda *_, **__: pytest.fail("a game client was started"))
    assert sit(server()).connect().connected


# ---------------------------------------------------------------------------------------------------------------------
# When it is worth asking somebody


def test_the_moments_for_a_thought_come_when_they_should() -> None:
    """`doctrine.moment` on a real match: each comes once, at its own time, and never when there is nothing to decide."""
    source = tape("russia")
    client = RecordedClient(World(source, [], "nothing yet"))
    board = Board(client)
    asked: dict[str, float] = {}
    status = None
    for look in source.exchanges:
        if look.params or look.refused or look.method not in ("status", "state"):
            continue
        if look.method == "status":
            status = look
            continue
        if status is None or status.result["phase"] != "playing":
            continue
        client.go_to(World(source, [status, look], f"russia at {look.t}"))
        board.refresh()
        if asked and board.time < max(asked.values()):
            break                                       # The next match
        while (now := moment(board, asked)) is not None:
            assert now.orders and set(now.orders) <= {field.name for field in dataclasses.fields(Doctrine)}
            assert now.why.endswith((".", "?"))
            asked[now.name] = board.time
    assert asked["before_placing"] < 60 and "start" not in asked, "one question about the opening, and before anything stands"
    assert 720 <= asked["defcon_3"] < 850 and 1680 <= asked["before_defcon_1"] < 1800 and 2160 <= asked["first_exchange_over"] < 2400
    assert asked["victory_timer"] > 3000 and any(name.startswith("silos_fire_t") for name in asked)
