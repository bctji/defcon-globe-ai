"""An evening with everything that is ours: the real programs with their game clients, keys and conversations, a person who joins, talks and plays, and the end. Only the game and the
models are stand-ins (small_table.py, local_endpoint.py)."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import launcher, session
from defcon_ai.client import GameClient

from .local_endpoint import Endpoint, call, obey, refuse, say

SOURCE = Path(launcher.__file__).parents[1]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in for the game is started as a script")


def mind(body: dict[str, Any], number: int) -> Any:
    """Talks when it is asked what to say, commands when it is asked for orders, and waits when it has tools."""
    text = body["messages"][-1]["content"]
    text = text if isinstance(text, str) else text[0]["text"]
    if body.get("tools"):
        return say("", call("command", release="when_attacked"), call("wait", seconds=60)) if number % 2 else say("", call("wait", seconds=60))
    if "response_format" not in body:
        return obey(body, number)           # It is only asked how fast it is
    fields = body["response_format"]["json_schema"]["schema"]["properties"]
    if "thought" not in fields:
        return obey(body, number)
    answer = {"thought": "Anna is dangerous.", "to": "all", "say": "", "remember": "", "tell": "", **({"deal": "none"} if "deal" in fields else {})}
    if "Say hello" in text:
        answer["say"] = f"Hello, I am a language model, number {number}."
    elif "MATCH IS OVER" in text:
        answer["say"] = "Good game."
    elif "Truce?" in text.partition("WHAT IS NEW NOW")[2]:
        answer |= {"to": fields["to"]["enum"][0], "say": "Agreed.", "deal": next(deal for deal in fields["deal"]["enum"] if deal.startswith("ceasefire")), "remember": "Anna wants a truce.", "tell": "Leave Anna alone."}
    return say(json.dumps(answer))


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    for name in ("DEFCON_GAME", "DEFCON_DATA", "DEFCON_API", "DEFCON_API_TOKEN", "DEFCON_EYES", "DEFCON_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DEFCON_HEADLESS", str(Path(__file__).with_name("small_table.py")))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-of-somebody-else-0123456789")
    monkeypatch.setenv("TABLE_KEY", "sk-the-key-of-vera-0123456789")
    return {**os.environ, "PYTHONPATH": str(SOURCE), "PYTHONUNBUFFERED": "1"}


class Terminal:
    """`defcon-table` at work, and what it writes."""

    def __init__(self, words: list[str], environment: dict[str, str]) -> None:
        self.lines: list[str] = []
        before = signal.signal(signal.SIGINT, signal.default_int_handler)       # Tests that a script starts in the background ignore Ctrl+C, and the program would inherit that
        self.process = subprocess.Popen([sys.executable, "-m", "defcon_ai.player.table", *words], env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        signal.signal(signal.SIGINT, before)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.process.stdout
        self.lines.extend(iter(self.process.stdout.readline, ""))

    @property
    def text(self) -> str:
        return "".join(self.lines)

    def until(self, condition: Callable[[], Any], what: str, seconds: float = 40.0) -> Any:
        give_up = time.monotonic() + seconds
        while not (found := condition()):
            assert time.monotonic() < give_up, f"{what} did not happen:\n{self.text}"
            time.sleep(0.05)
        return found


@pytest.fixture
def terminal(house: dict[str, str]) -> Iterator[Callable[..., Terminal]]:
    running: list[Terminal] = []

    def start(*words: str) -> Terminal:
        running.append(Terminal(list(words), house))
        return running[-1]

    yield start
    for one in running:
        if one.process.poll() is None:
            one.process.terminate()
            one.process.wait(20)


@pytest.fixture
def person(house: dict[str, str]) -> Iterator[GameClient]:
    """Somebody with a game of her own."""
    info = launcher.start(name="Anna", port=launcher.free_port(0), eyes=False, by="a person")
    client = GameClient(port=info.port, name="a person")
    client.connect()
    yield client
    client.close()
    launcher.stop(info)


def heard(client: GameClient) -> list[tuple[str, str]]:
    return [(str(event.data["to"]), str(event.data["text"])) for event in client.events(0, 500)[0] if event.event == "chat"]


def test_two_models_and_a_person(terminal: Callable[..., Terminal], person: GameClient, tmp_path: Path) -> None:
    with Endpoint(mind, kind="ollama", model="small") as home, Endpoint(mind, kind="hearth", model="big") as cloud:
        table = tmp_path / "evening.json"
        table.write_text(json.dumps({"people": 1, "computer_players": 1, "speed": 20, "players": [
            {"name": "Max", "model": "small", "service": home.url, "personality": "gambler", "eyes": "off"},
            {"name": "Vera", "model": "big", "service": cloud.url, "key_env": "TABLE_KEY", "profile": "full", "eyes": "off", "options": ["--no-check"]}]}), encoding="utf-8")
        evening = terminal(str(table), "--log", str(tmp_path / "logs"))
        port = int(evening.until(lambda: re.search(r"On this computer the match is at 127\.0\.0\.1:(\d+)", evening.text), "The table is set")[1])
        assert session.join(person, f"127.0.0.1:{port}").phase == "lobby"
        person.set_name("Anna")
        evening.until(lambda: sum("I am a language model" in text for _, text in heard(person)) == 2, "Both have said hello in the lobby")
        assert person.status().phase == "lobby", "nobody begins without her"
        names = {seat.name: seat.id for seat in person.status().teams}
        assert set(names) == {"Max", "Vera", "Anna", "Player 1"} or {"Max", "Vera", "Anna"} < set(names)
        person.ready()
        evening.until(lambda: person.status().phase == "playing", "The match has begun")
        time.sleep(1.0)                                             # The others look twice a second whether it has
        person.chat("Truce?", names["Vera"])
        person.chat("Truce?", names["Max"])
        evening.until(lambda: heard(person).count(("private", "Agreed.")) == 2, "Both agree, each in private")
        person.chat("Good luck to all of you!")
        evening.until(lambda: heard(person).count(("public", "Good game.")) == 2, "They say goodbye")
        person.leave()                                              # The models would give her time for a word
        evening.until(lambda: evening.process.poll() is not None, "It is over", 60.0)
        said = evening.text
    assert evening.process.returncode == 0, said
    assert "Max: small of http://127.0.0.1" in said and "Anna (a person)" in said and "Vera (a language model)" in said and "The match has begun." in said and "The match is over." in said
    assert "Anna: Good luck to all of you!" in said and "Agreed." not in said, "what is said in private is not for the terminal"
    assert re.search(r"Max won: Max 10, ", said) and re.search(r"Vera played: Max 10, ", said)
    assert set(cloud.keys) == {"Bearer sk-the-key-of-vera-0123456789"} and set(home.keys) == {None}, "her key goes to her service and to no other"
    logs = {path.name.split("-", 2)[2]: path.read_text("utf-8") for path in (tmp_path / "logs").glob("*.log")}
    assert set(logs) == {"Max.log", "Vera.log"} and "sk-the-key" not in "".join(logs.values()) + said
    assert "TALKS to t" in logs["Max.log"] and "TELLS the playing half: Leave Anna alone." in logs["Max.log"] and "The staff goes to work." in logs["Vera.log"]
    prompts = [request["messages"][0]["content"] for request in cloud.requests]
    assert any('"Max": a language model like you (small).' in prompt and '"Anna": a person, as far as we know.' in prompt and "Player 3" in prompt or "scripted players" in prompt for prompt in prompts)
    assert any("Leave Anna alone." in json.dumps(request["messages"]) for request in cloud.requests if request.get("tools")), "the playing half has heard of the truce"
    assert launcher.running() == [info for info in launcher.running() if info.name == "Anna"], "nothing of it still runs"


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_getting_up_early(number: signal.Signals, terminal: Callable[..., Terminal]) -> None:
    with Endpoint(mind, kind="ollama", model="small") as home:
        evening = terminal(f"small@{home.url}", "--people", "1")
        evening.until(lambda: "Waiting" in evening.text or "In the lobby" in evening.text, "It waits in the lobby")
        time.sleep(1.0)
        evening.process.send_signal(number)
        assert evening.process.wait(30) == (130 if number == signal.SIGINT else 143), evening.text
    assert "everybody gets up" in evening.text and launcher.running() == []


def test_a_model_that_is_not_there_keeps_everybody_at_home(terminal: Callable[..., Terminal]) -> None:
    """It is heard of before a game client is started, or friends come to a table that is none."""
    with Endpoint(lambda body, number: refuse(404, 'model "ghost" not found') if body["model"] == "ghost" else mind(body, number), kind="ollama", model="small") as home:
        evening = terminal(f"small@{home.url}", "Ghost=ghost@http://127.0.0.1:9/v1")
        assert evening.process.wait(40) == 2
        assert "small: small at 127.0.0.1 is ready (Ollama" in evening.text and "Ghost cannot play. 127.0.0.1 cannot be reached" in evening.text and "Is the server running?" in evening.text
        assert "Nothing has been started." in evening.text and "The table is set" not in evening.text and launcher.running() == []
        evening = terminal(f"Ghost=ghost@{home.url}")
        assert evening.process.wait(40) == 2 and "Ghost cannot play." in evening.text and "These are there: small." in evening.text, evening.text


def test_one_who_leaves_and_one_who_never_comes(terminal: Callable[..., Terminal], person: GameClient, tmp_path: Path) -> None:
    """The match goes on for everybody else. The built-in rules take the seat of a player that ends before its time, and play for one whose model is away."""
    with Endpoint(mind, kind="ollama", model="small") as home:
        table = tmp_path / "evening.json"
        table.write_text(json.dumps({"people": 1, "speed": 20, "dead_hand": True, "no_check": True, "players": [
            {"name": "Max", "model": "small", "service": home.url, "eyes": "off"}, {"name": "Away", "model": "small", "service": "http://127.0.0.1:9/v1", "eyes": "off", "options": ["--no-voice"]},
            {"name": "Vera", "model": "small", "service": home.url, "eyes": "off", "options": ["--effort", "a lot"]}]}), encoding="utf-8")
        evening = terminal(str(table), "--log", str(tmp_path / "logs"))
        port = int(evening.until(lambda: re.search(r"On this computer the match is at 127\.0\.0\.1:(\d+)", evening.text), "The table is set")[1])
        session.join(person, f"127.0.0.1:{port}")
        person.set_name("Anna")
        evening.until(lambda: any("Simple rules play on for it" in text for _, text in heard(person)), "Everybody hears that nobody sits there any more")
        person.ready()
        evening.until(lambda: person.status().phase == "finished", "The match is played to its end", 60.0)
        person.leave()
        evening.until(lambda: evening.process.poll() is not None, "It is over", 60.0)
    said = evening.text
    assert evening.process.returncode == 0, said
    assert "Vera cannot go on: " in said and "a lot" in said and "The built-in rules play in its place." in said and said.count("cannot go on") == 1
    assert "(Away: 127.0.0.1 cannot be reached" in said and "The dead hand of every model is armed" in said and f"What they thought meanwhile is in {tmp_path / 'logs'}." in said
    prompts = [str(request["messages"][0]["content"]) for request in home.requests if len(str(request["messages"][0]["content"])) > 500]
    assert prompts and all(prompt.startswith("A RULE OF THIS TABLE\nThe dead hand of every language model at this table is armed") for prompt in prompts)
    assert any("ead hand: armed" in str(request["messages"][-1]["content"]) for request in home.requests), "and its own is"
