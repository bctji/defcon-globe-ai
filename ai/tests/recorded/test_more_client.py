"""`GameClient` once more, at the server that speaks from a tape: every request word by word, what takes long or is large, who is let in and lets go again."""

from __future__ import annotations

import base64
import socket
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable

import pytest

from defcon_ai import client as client_module
from defcon_ai.client import GameClient
from defcon_ai.errors import ApiError, ConnectionLost, NotReachable, RequestTimeout
from defcon_testkit.server import TapeServer, Trouble
from defcon_testkit.tape import tape
from defcon_testkit.world import Answer, Clock

Serve = Callable[..., TapeServer]
Connect = Callable[..., GameClient]
Ask = Callable[[GameClient], Any]


# ---------------------------------------------------------------------------------------------------------------------
# Word by word


GREENWICH, ATLANTIC = {"lon": 0.0, "lat": 51.5}, {"lon": -30.0, "lat": 0.0}

# What the caller does, and what the game has to hear. Zero and no are words, too: team 0, unit 0, speed 0, the equator, the end of a ceasefire
ORDERS: list[tuple[str, Ask, dict[str, Any]]] = [
    ("host", lambda game: game.host_game("Tonight", "sesame", 4, {"VictoryTimer": 30}, False),
     {"name": "Tonight", "password": "sesame", "max_teams": 4, "options": {"VictoryTimer": 30}, "lan": False}),
    ("join", lambda game: game.join("100.64.0.7", 5011, "sesame"), {"host": "100.64.0.7", "port": 5011, "password": "sesame"}),
    ("leave", lambda game: game.leave(), {}),
    ("quit", lambda game: game.quit(), {}),
    ("set_name", lambda game: game.set_name("Tester"), {"name": "Tester"}),
    ("set_option", lambda game: game.set_option("LaunchCodes", 0), {"name": "LaunchCodes", "value": 0}),
    ("add_ai", lambda game: game.add_ai(2), {"count": 2}),
    ("remove_ai", lambda game: game.remove_ai(0), {"team": 0}),
    ("set_territory", lambda game: game.set_territory("europe", False), {"territory": "europe", "on": False}),
    ("set_alliance", lambda game: game.set_alliance(0), {"alliance": 0}),
    ("ready", lambda game: game.ready(False), {"on": False}),
    ("place", lambda game: game.place("silo", 0.0, 51.5), {"type": "silo", **GREENWICH}),
    ("place_fleet", lambda game: game.place_fleet(["carrier", "sub"], -30.0, 0.0), {"ships": ["carrier", "sub"], **ATLANTIC}),
    ("set_state", lambda game: game.set_state(0, "launch"), {"id": 0, "state": "launch"}),
    ("attack", lambda game: game.attack(0, 100004), {"id": 0, "target": 100004}),
    ("attack", lambda game: game.attack(7, lon=0.0, lat=51.5), {"id": 7, **GREENWICH}),
    ("move", lambda game: game.move(7, 0.0, 51.5), {"id": 7, **GREENWICH}),
    ("land", lambda game: game.land(7, 0), {"id": 7, "target": 0}),
    ("move_fleet", lambda game: game.move_fleet(0, -30.0, 0.0), {"fleet": 0, **ATLANTIC}),
    ("clear_orders", lambda game: game.clear_orders(0, last=True), {"id": 0, "last": True}),
    ("set_speed", lambda game: game.set_speed(0), {"speed": 0}),
    ("chat", lambda game: game.chat("Only for you", 0), {"text": "Only for you", "to": 0}),
    ("ceasefire", lambda game: game.ceasefire(0, False), {"team": 0, "on": False}),
    ("share_radar", lambda game: game.share_radar(0, False), {"team": 0, "on": False}),
    ("propose", lambda game: game.propose("kick", 0), {"what": "kick", "team": 0}),
    ("vote", lambda game: game.vote(0, "no"), {"vote": 0, "answer": "no"}),
    ("batch", lambda game: game.batch([("attack", {"id": 0, "target": 100004})]), {"orders": [{"method": "attack", "params": {"id": 0, "target": 100004}}]}),
    # No order, but time that has passed cannot be called back either
    ("wait", lambda game: game.wait(0, ["launch"], 1.5, 0), {"seconds": 0, "until": ["launch"], "timeout_real": 1.5, "since": 0}),
]
QUESTIONS: list[tuple[str, Ask, dict[str, Any]]] = [
    ("find_games", lambda game: game.find_games(0), {"seconds": 0}),
    ("options", lambda game: game.options(), {}),
    ("state", lambda game: game.state("me", "units"), {"sections": ["me", "units"]}),
    ("unit", lambda game: game.unit(0), {"id": 0}),
    ("targets", lambda game: game.targets(0, "launch", 5), {"id": 0, "state": "launch", "limit": 5}),
    ("can_place", lambda game: game.can_place("radar", 0.0, 51.5), {"type": "radar", **GREENWICH}),
    ("suggest_placement", lambda game: game.suggest_placement("radar", 3, (0.0, 51.5)), {"type": "radar", "count": 3, "near": GREENWICH}),
    ("can_move_fleet", lambda game: game.can_move_fleet(0, -30.0, 0.0), {"fleet": 0, **ATLANTIC}),
    ("measure", lambda game: game.measure((0.0, 51.5), (-30.0, 0.0)), {"from": GREENWICH, "to": ATLANTIC}),
    ("coverage", lambda game: game.coverage(0.0, 51.5), GREENWICH),
    ("impact", lambda game: game.impact(0), {"id": 0}),
    ("screenshot", lambda game: game.screenshot("globe", 0.0, 51.5, 3, 640, 480, False, [], False),
     {"view": "globe", **GREENWICH, "zoom": 3, "width": 640, "height": 480, "marks": False, "layers": [], "interface": False}),
    ("events", lambda game: game.events(0, 2000), {"since": 0, "limit": 2000}),
]


@pytest.fixture
def broken(server: Serve) -> TapeServer:
    """A game that hears every request, but the connection breaks before its answer. What it has to hear is held against its own list of methods (`help`)."""
    listed = next(exchange.result["methods"] for exchange in tape("lobby").exchanges if exchange.method == "help" and not exchange.refused)
    words = {entry["method"]: entry["params"].split() for entry in listed}
    game = server()
    for method, _, meant in [*ORDERS, *QUESTIONS]:
        needed, known = {word for word in words[method] if not word.endswith("?")}, {word.rstrip("?") for word in words[method]}
        assert needed <= set(meant) <= known, f"{method} takes {words[method]}"
        game.answers[method] = lambda params: {"result": {}}
        game.trouble(method, Trouble.DROP)
    return game


def fate(game: TapeServer, client: GameClient, method: str, ask: Ask) -> tuple[str, str, list[dict[str, Any]]]:
    """What becomes of a request on which the connection breaks: whether there is an answer in the end, and what the game has heard, as often as it did."""
    before = len(game.asked(method))
    try:
        ask(client)
        end = "answered"
    except ConnectionLost:
        end = "lost"
    return method, end, game.asked(method)[before:]


def test_an_order_is_given_once_and_word_by_word(broken: TapeServer, connect: Connect) -> None:
    """Whatever it is. A second missile cannot be called back, so whoever gave the order hears that nobody knows what became of it."""
    client = connect(broken)
    assert [fate(broken, client, method, ask) for method, ask, _ in ORDERS] == [(method, "lost", [meant]) for method, _, meant in ORDERS]


def test_a_question_is_asked_again_in_the_same_words(broken: TapeServer, connect: Connect) -> None:
    client = connect(broken)
    assert [fate(broken, client, method, ask) for method, ask, _ in QUESTIONS] == [(method, "answered", [meant, meant]) for method, _, meant in QUESTIONS]


# ---------------------------------------------------------------------------------------------------------------------
# What takes long, and what is large


@pytest.mark.parametrize("method, ask", [("wait", lambda game: game.wait(until=["finished"], timeout_real=20.0)), ("find_games", lambda game: game.find_games(20.0)),
                                         ("screenshot", lambda game: game.screenshot())], ids=["wait", "find_games", "screenshot"])
def test_what_takes_its_time_is_not_given_up(server: Serve, connect: Connect, method: str, ask: Ask) -> None:
    """`timeout` is for what the game answers at once. Here it is zero, and still a wait gets the seconds that it asked for, and a picture half a minute."""
    game = server()
    game.answers[method] = lambda params: {"result": {}}
    client = connect(game)
    ask(client)                                         # Connects, also the second connection of `wait`
    client.timeout = 0.0
    game.trouble("status", Trouble.LATE)
    with pytest.raises(RequestTimeout):
        client.status()
    game.trouble(method, Trouble.LATE)
    with ThreadPoolExecutor(1) as pool:
        asking = pool.submit(ask, client)
        game.wait_until_asked(method, times=2)
        game.let_go()
        asking.result(timeout=5.0)


def test_the_time_for_connecting_does_not_go_on_running(server: Serve, connect: Connect, monkeypatch: pytest.MonkeyPatch) -> None:
    """A socket remembers how long it might take to connect, and would end every silence of that length: a wait lasts for 25 seconds. Here none of that time is left."""
    dial = socket.create_connection

    def dial_at_the_last_moment(*arguments: Any, **options: Any) -> socket.socket:
        there = dial(*arguments, **options)
        there.settimeout(0.0)
        return there

    monkeypatch.setattr(socket, "create_connection", dial_at_the_last_moment)
    game = server()
    client = connect(game)
    game.trouble("status", Trouble.LATE)
    with ThreadPoolExecutor(1) as pool:
        asking = pool.submit(client.status)
        game.wait_until_asked("status")
        game.let_go()
        assert asking.result(timeout=5.0).phase == "playing"
    assert len(game.greeted) == 1


def test_a_picture_of_some_megabytes_arrives_whole(server: Serve, connect: Connect) -> None:
    """The game draws up to 2048 by 2048 pixels."""
    game = server()
    image = bytes(range(256)) * 24_000
    game.answers["screenshot"] = lambda params: {"result": {"width": 2048, "height": 2048, "data": base64.b64encode(image).decode("ascii")}}
    whole = connect(game).screenshot(width=2048, height=2048).image == image            # Nobody wants to read the difference
    assert whole


# ---------------------------------------------------------------------------------------------------------------------
# Coming and going


def test_who_is_not_let_in_leaves_no_connection_behind(server: Serve, connect: Connect) -> None:
    """The game has room for sixteen, and a seat with the wrong token goes on asking."""
    game = server(token="sesame")
    client = connect(game)
    for _ in range(3):
        with pytest.raises(ApiError, match="wants a token"):
            client.status()
    assert game.hold_until(lambda: game.connections == 0, 5.0), f"{game.connections} are still open"


def test_who_waits_shows_the_token_as_well(server: Serve, connect: Connect) -> None:
    assert connect(server(token="sesame"), token="sesame").wait(timeout_real=0.0).reason == "timeout"


def test_closing_ends_a_wait(server: Serve, connect: Connect) -> None:
    """Which has a connection of its own."""
    game = server()
    client = connect(game)
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(client.wait, None, ["finished"], 60.0)
        game.wait_until_asked("wait")
        client.close()
        try:
            with pytest.raises(ConnectionLost):
                waiting.result(timeout=5.0)
        finally:
            game.close()                                # Ends it if closing did not


def test_an_error_of_an_earlier_try_does_not_end_the_next_one(server: Serve, connect: Connect, monkeypatch: pytest.MonkeyPatch) -> None:
    """Right after `join` the game is still idle for a moment, and still says why the last try failed. If it stays so, that is the answer."""
    clock = Clock()
    monkeypatch.setattr(client_module, "time", clock)
    game = server()
    refused = {"phase": "idle", "error": "Wrong password"}
    told = [*[refused] * 5, {"phase": "connecting"}, {"phase": "lobby", "team": None}, {"phase": "lobby", "team": 0}]
    game.answers["status"] = lambda params: {"result": told.pop(0) if told else refused}
    client = connect(game)
    assert client.wait_for_phase("lobby").team == 0
    began = clock.now
    with pytest.raises(ApiError, match="Wrong password"):
        client.wait_for_phase("lobby")
    assert 2.0 < clock.now - began < 3.0


# ---------------------------------------------------------------------------------------------------------------------
# Events


def take(client: GameClient, count: int) -> list[int]:
    """Numbers of the next events, as many as come."""
    found: list[int] = []
    while len(found) < count and (event := client.next_event(5.0)) is not None:
        found.append(event.seq)
    return found


def test_who_only_listens_waits_for_a_game_that_is_away(server: Serve, connect: Connect, monkeypatch: pytest.MonkeyPatch) -> None:
    """Not only for the first moment. Nobody makes a request here that would connect again."""
    game = server(events=tape("match").events)
    client = connect(game, reconnect_for=30.0)
    client.subscribe()
    knocked = threading.Event()
    dial = socket.create_connection

    def knock(*arguments: Any, **options: Any) -> socket.socket:
        try:
            return dial(*arguments, **options)
        except OSError:
            knocked.set()
            raise

    monkeypatch.setattr(socket, "create_connection", knock)
    game.refuse()
    game.cut()
    assert knocked.wait(5.0), "it has tried, and nobody was there"
    game.happen(3)
    game.open()
    assert take(client, 3) == [1, 2, 3]


def test_what_happens_behind_the_last_look_at_the_past_is_told_as_well(server: Serve, connect: Connect) -> None:
    """The client asks what it has missed until there is nothing more. What happens while that last answer is on its way is only pushed."""
    game = server(events=tape("match").events)
    game.happen(10)
    client = connect(game)
    client.subscribe()
    behind = [2]

    def answer(params: dict[str, Any]) -> Answer:
        told = game._events(params)
        if behind and not told["result"]["events"]:
            game.happen(behind.pop())
        return told

    game.answers["events"] = answer
    game.refuse()
    game.cut()
    game.happen(3)
    game.open()
    assert take(client, 5) == [11, 12, 13, 14, 15]


# ---------------------------------------------------------------------------------------------------------------------
# What is wrong today


UNREADABLE = b'{"id": null, "error": {"code": "bad_request", "message": "The line is no request."}}\n'
FULL = b'{"id": null, "error": {"code": "not_permitted", "message": "There are too many connections."}}\n'


def test_a_request_that_the_game_cannot_read_is_refused_with_its_reason(server: Serve, connect: Connect) -> None:
    """Half of a letter is enough. That is what is left of an emoji that a language model did not finish, or of an umlaut from a terminal with another encoding."""
    game = server()
    client = connect(game, timeout=1.0)                 # Which it takes only as long as the mistake is there
    client.status()
    game.trouble("set_name", Trouble.SILENCE)
    with ThreadPoolExecutor(1) as pool:
        naming = pool.submit(client.set_name, "Tester \ud83d")
        game.wait_until_asked("set_name")
        game.broadcast(UNREADABLE)                      # It serves one request after the other, so there is no doubt whose answer this is
        with pytest.raises(ApiError, match="no request") as refused:
            naming.result(timeout=5.0)
    assert refused.value.code == "bad_request"


def test_who_finds_no_place_at_the_game_is_told_so() -> None:
    with socket.create_server(("127.0.0.1", 0)) as listener, ThreadPoolExecutor(1) as pool:
        connecting = pool.submit(GameClient(port=listener.getsockname()[1], timeout=5.0).connect)
        program, _ = listener.accept()
        with program, program.makefile("rb") as requests:
            requests.readline()
            program.sendall(FULL)
        with pytest.raises(ApiError, match="too many connections") as refused:
            connecting.result(timeout=5.0)
    assert refused.value.code == "not_permitted"


@pytest.mark.parametrize("host", ["laptop..local", ".local", "x" * 64])
def test_nobody_is_there_under_a_name_that_no_computer_can_have(host: str) -> None:
    with pytest.raises(NotReachable, match="No DEFCON client answers at"):
        GameClient(host, 5040).connect()


def test_closing_does_not_wait_for_a_greeting(server: Serve, connect: Connect) -> None:
    """The system takes connections for a program that hangs, and then nothing comes."""
    game = server()
    client = connect(game, timeout=60.0)
    client.status()
    game.trouble("hello", Trouble.SILENCE)
    game.cut()
    with ThreadPoolExecutor(2) as pool:
        asking = pool.submit(client.status)
        game.wait_until_asked("hello", times=2)
        closing = pool.submit(client.close)
        try:
            closing.result(timeout=2.0)
            with pytest.raises(ConnectionLost):
                asking.result(timeout=5.0)
        finally:
            game.cut()                                  # Which is what ends both today


def test_closing_in_the_moment_of_connecting_does_not_wait_either(server: Serve, connect: Connect, monkeypatch: pytest.MonkeyPatch) -> None:
    """The connection stands, and nobody knows of it yet but the thread that has just opened it."""
    game, dial = server(), socket.create_connection
    client = connect(game, timeout=60.0)
    game.trouble("hello", Trouble.SILENCE)
    with ThreadPoolExecutor(2) as pool:
        closing: list[Future[None]] = []

        def somebody_closes(*arguments: Any, **options: Any) -> socket.socket:
            line = dial(*arguments, **options)
            closing.append(pool.submit(client.close))
            while not client._closed:
                pass
            return line

        monkeypatch.setattr(socket, "create_connection", somebody_closes)
        asking = pool.submit(client.status)
        try:
            with pytest.raises(ConnectionLost, match="closed"):
                asking.result(timeout=2.0)
            closing[0].result(timeout=2.0)
        finally:
            game.cut()


@pytest.mark.parametrize("stream", [True, False], ids=["the stream", "one event"])
def test_whoever_listens_hears_of_no_error_when_the_client_is_closed_while_the_game_is_away(server: Serve, connect: Connect, monkeypatch: pytest.MonkeyPatch, stream: bool) -> None:
    game = server()
    client = connect(game, reconnect_for=60.0)
    monkeypatch.setattr(client, "_link_lost", lambda link: None)            # Which looks for the game on a thread of its own
    client.subscribe()

    def dial(*_: Any, **__: Any) -> None:
        client.close()                                  # Somebody does, just now
        raise ConnectionRefusedError

    if stream:
        monkeypatch.setattr(client, "next_event", lambda timeout: None)     # A second without news, which nobody has to wait for here
    else:
        monkeypatch.setattr(client._news, "wait", lambda timeout: False)
    monkeypatch.setattr(socket, "create_connection", dial)
    game.cut()
    while client.connected:
        pass
    assert (list(client.iter_events()) if stream else client.next_event()) in ([], None)
