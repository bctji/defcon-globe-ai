"""A dress rehearsal of `ai/docs/TABLE.md`, without a key, without the game and without the internet: the commands of the page are typed at a terminal, exactly as they stand there.

    python dev/rehearsal/rehearse.py                  all scenes, four at a time, and what went wrong
    python dev/rehearsal/rehearse.py four down        these scenes, and everything that was to be seen in them

The programs are the real ones, the addresses of the services too. They lead to stand-ins on this computer (world.py). Keys are typed, at a real terminal. The game is a stand-in as well
(`tests/unit/small_table.py`). Linux or macOS, with openssl.
"""

from __future__ import annotations

import json
import os
import pty
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

VARIABLES = {"api.anthropic.com": "ANTHROPIC_API_KEY", "api.openai.com": "OPENAI_API_KEY", "generativelanguage.googleapis.com": "GEMINI_API_KEY", "api.x.ai": "XAI_API_KEY",
             "api.deepseek.com": "DEEPSEEK_API_KEY", "api.mistral.ai": "MISTRAL_API_KEY", "openrouter.ai": "OPENROUTER_API_KEY"}
SET = r"the match is at 127\.0\.0\.1:(\d+)"
SCENES: dict[str, Callable[["Stage"], None]] = {}


def scene(play: Callable[["Stage"], None]) -> Callable[["Stage"], None]:
    SCENES[play.__name__] = play
    return play


class Terminal:
    """Somebody types a command, and answers what he is asked."""

    def __init__(self, folder: Path, module: str, words: tuple[str, ...], environment: dict[str, str]) -> None:
        self.text, self._read_to = f"> ai\\{module} {' '.join(words)}\n", 0
        self._line, end = pty.openpty()
        program = {"defcon-table": "defcon_ai.player.table", "defcon-player": "defcon_ai.player.main"}[module]
        self.process = subprocess.Popen([sys.executable, "-m", program, *words], stdin=end, stdout=end, stderr=end, env=environment, cwd=folder, start_new_session=True)
        os.close(end)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            try:
                data = os.read(self._line, 4096)
            except OSError:
                return
            if not data:
                return
            self.text += data.decode("utf-8", "replace").replace("\r\n", "\n")

    def until(self, condition: Callable[[], Any], what: str, seconds: float = 90.0) -> Any:
        give_up = time.monotonic() + seconds
        while not (found := condition()):
            assert time.monotonic() < give_up, f"{what} did not happen"
            time.sleep(0.05)
        return found

    def answer(self, question: str, words: str) -> None:
        self.until(lambda: re.search(question, self.text[self._read_to:]), f"The question {question!r}")
        self._read_to = len(self.text)
        time.sleep(0.2)
        os.write(self._line, (words + "\n").encode())

    def port(self) -> int:
        return int(self.until(lambda: re.search(SET, self.text), "The table is set")[1])

    def end(self) -> int:
        self.until(lambda: self.process.poll() is not None, "The end", 150.0)
        time.sleep(0.3)
        return int(self.process.returncode)


class Person:
    """Somebody with a game of her own."""

    def __init__(self, name: str) -> None:
        from defcon_ai import launcher
        from defcon_ai.client import GameClient

        self.info = launcher.start(name=name, port=launcher.free_port(0), eyes=False, by="a person")
        self.name, self.client = name, GameClient(port=self.info.port, name="a person")
        self.client.connect()

    def join(self, port: int) -> None:
        from defcon_ai import session

        session.join(self.client, f"127.0.0.1:{port}")
        self.client.set_name(self.name)

    def host(self) -> int:
        from defcon_ai import session

        session.host(self.client, "The match of a person")
        self.client.set_name(self.name)
        return int(self.client.status().raw["connection"]["port"])

    def phase(self) -> str:
        return self.client.status().phase

    def heard(self) -> list[str]:
        return [str(event.data["text"]) for event in self.client.events(0, 500)[0] if event.event == "chat"]


class Stage:
    """What a scene has at hand."""

    def __init__(self, folder: Path) -> None:
        import world

        self.world, self.folder, self.shown, self.people = world, folder, [], []       # type: ignore[var-annotated]
        for name in [name for name in os.environ if name.endswith(("_API_KEY", "_TOKEN")) or name.startswith("ANTHROPIC")]:
            del os.environ[name]
        names = Path(__file__).parent / "names"
        os.environ |= {"REHEARSAL_PORT": str(world.open_the_door(folder)), "REHEARSAL_NAMES": ",".join(world.NAMES), "SSL_CERT_FILE": str(folder / "ca.pem"), "NO_PROXY": ",".join([*world.NAMES, "127.0.0.1"]), "no_proxy": ",".join([*world.NAMES, "127.0.0.1"]),
                       "DEFCON_AI_HOME": str(folder / "home"), "DEFCON_HEADLESS": str(world.AI / "tests/unit/small_table.py"), "PYTHONPATH": f"{world.AI / 'src'}:{names}", "PYTHONUNBUFFERED": "1"}
        self.keys = {variable: world.KEYS[name] for name, variable in VARIABLES.items()}

    def type(self, *words: str, keys: bool = True, module: str = "defcon-table") -> Terminal:
        self.shown.append(Terminal(self.folder, module, words, {**os.environ, **(self.keys if keys else {})}))
        return self.shown[-1]

    def person(self, name: str = "Anna") -> Person:
        self.people.append(Person(name))
        return self.people[-1]

    def evening(self, *words: str, people: tuple[str, ...] = ("Anna",)) -> str:
        """From the first word to the last. Returns what was to be seen."""
        terminal = self.type(*words)
        port = terminal.port()
        for person in [self.person(name) for name in people]:
            person.join(port)
        for person in self.people:
            person.client.ready()
        self.play_on(terminal)
        assert terminal.process.returncode == 0
        return terminal.text

    def play_on(self, terminal: Terminal) -> None:
        for person in self.people:
            terminal.until(lambda: person.phase() == "finished", "The match is played to its end")
        time.sleep(4.0)                         # For a last word
        for person in self.people:
            person.client.leave()
        terminal.end()

    def close(self) -> None:
        from defcon_ai import launcher

        for terminal in self.shown:
            if terminal.process.poll() is None:
                terminal.process.terminate()
                terminal.process.wait(30)
        for person in self.people:
            person.client.close()
            launcher.stop(person.info)
        lost = {(name, key) for name, key in self.world.seen if key not in (self.world.KEYS[name], "sk-oops")}
        assert not lost, f"a key has come to the wrong door: {lost}"
        told = [path.name for path in (self.folder / "home").rglob("*") if path.is_file() and b"sk-the-right-key" in path.read_bytes()]
        assert not told, f"a key stands in a file: {told}"


@scene
def four(stage: Stage) -> None:
    """The first evening of the page. The key for OpenAI is wrong at first, Google has another model by now, and falls silent in the middle of the war."""
    world = stage.world
    world.SITES["generativelanguage.googleapis.com"][0].model = "gemini-4-argon"
    terminal = stage.type("claude", "openai", "google", "xai", keys=False)
    for company, name in (("Anthropic", "api.anthropic.com"), ("OpenAI", ""), ("Google", "generativelanguage.googleapis.com"), ("xAI", "api.x.ai")):
        terminal.answer(f"Your key for {company}, for", world.KEYS.get(name, "sk-oops"))
    terminal.answer("Your key for OpenAI once more", world.KEYS["api.openai.com"])
    terminal.answer("Which one for Gemini", "2")
    anna = stage.person()
    anna.join(terminal.port())
    terminal.until(lambda: sum("a language model" in line for line in anna.heard()) == 4, "All of them say hello")
    assert anna.phase() == "lobby"
    anna.client.ready()
    terminal.until(lambda: anna.phase() == "playing", "The match begins")
    time.sleep(1.0)
    anna.client.chat("GPT, an alliance?", next(seat.id for seat in anna.client.status().teams if seat.name == "GPT"))
    world.trouble["generativelanguage.googleapis.com"] = "down"
    terminal.until(lambda: "(Gemini: " in terminal.text, "Gemini is missed")
    world.trouble.clear()
    terminal.until(lambda: "Tempting. Show me your submarines first." in anna.heard(), "GPT answers her")
    stage.play_on(terminal)
    said = terminal.text
    assert "GPT: api.openai.com does not accept the key (401)" in said and "Gemini: gemini-4-argon of Google is there." in said and "All of them together: at most $15 and 3,000,000 tokens" in said
    assert "Good game, everybody." in said and "Tempting" not in said and "sk-" not in said, "what is said in private is not for the terminal, and a key is not for anybody"


@scene
def down(stage: Stage) -> None:
    stage.world.trouble["api.x.ai"] = "down"
    terminal = stage.type("claude", "openai", "xai")
    assert terminal.end() == 2 and "Grok cannot play. api.x.ai answered with an error (503)" in terminal.text and "Nothing has been started." in terminal.text and "The table is set" not in terminal.text


@scene
def poor(stage: Stage) -> None:
    """No money in the account, and nobody types another key."""
    stage.world.trouble["api.openai.com"] = "no money"
    terminal = stage.type("claude", "openai")
    terminal.answer("once more", "")
    assert terminal.end() == 2 and "There is no money left for this key at api.openai.com" in terminal.text


@scene
def silent(stage: Stage) -> None:
    """Enter instead of a key."""
    terminal = stage.type("claude", "openai", keys=False)
    terminal.answer("Anthropic", "")
    assert terminal.end() == 2 and "There is no key for Anthropic, which Claude needs. Set ANTHROPIC_API_KEY" in terminal.text


@scene
def late(stage: Stage) -> None:
    """A service that is down when the evening begins, and nobody wants to wait for it."""
    stage.world.trouble["api.x.ai"] = "down"
    terminal = stage.type("claude", "xai", "--no-check")
    anna = stage.person()
    anna.join(terminal.port())
    anna.client.ready()
    terminal.until(lambda: "(Grok: api.x.ai answered with an error (503)" in terminal.text, "Grok is missed")
    stage.world.trouble.clear()
    stage.play_on(terminal)
    assert terminal.process.returncode == 0 and "Grok played: " in terminal.text


@scene
def click(stage: Stage) -> None:
    """A double click on the file: nothing is said on the command line."""
    terminal = stage.type()
    for question, words in ((r"Models \[claude\]", "claude Vera=openai"), ("How many people", "1"), ("computer players", "1")):
        terminal.answer(question, words)
    anna = stage.person()
    anna.join(terminal.port())
    anna.client.ready()
    stage.play_on(terminal)
    assert terminal.process.returncode == 0 and "Player 1 (a computer player)" in terminal.text and "Vera played: " in terminal.text


@scene
def alone(stage: Stage) -> None:
    said = stage.evening("claude")
    assert "Claude: Good evening. I am Claude, a language model" in said and "Claude: Good game, everybody." in said and "All of them together" not in said


@scene
def guests(stage: Stage) -> None:
    said = stage.evening("claude", "openai", "xai", "--people", "2", "--dead-hand", "--max-cost", "2", people=("Anna", "Ben"))
    assert "at most $6 for the match" in said and "The dead hand of every model is armed" in said and "Ben (a person)" in said


@scene
def others(stage: Stage) -> None:
    said = stage.evening("Gemini=google/gemini-3.8-flash@openrouter", "deepseek", "mistral", "--ai", "2")
    assert "goes to OpenRouter, DeepSeek and Mistral" in said and all(f"{name}: Good game, everybody." in said for name in ("Gemini", "DeepSeek", "Mistral"))


@scene
def riddle(stage: Stage) -> None:
    assert "GPT: Good game, everybody." in stage.evening("claude", "openai", "--riddle", "--speed", "1")


@scene
def watched(stage: Stage) -> None:
    said = stage.evening("claude", "openai", "--people", "0", "--spoil", people=())
    assert "Claude| " in said and "THINKS Everybody wants something." in said


@scene
def file(stage: Stage) -> None:
    made = subprocess.run([sys.executable, "-m", "defcon_ai.player.table", "--example"], capture_output=True, text=True, cwd=stage.folder).stdout
    (stage.folder / "evening.json").write_bytes(made.replace("qwen3.5:9b", "grok-4.7").replace("ollama", "xai").encode("utf-16"))        # As PowerShell writes it
    assert "with a character of its own" in stage.evening("evening.json")


@scene
def join(stage: Stage) -> None:
    """They come to a match that a person has opened, and a friend brings a Claude of his own. Then his log tells the match."""
    anna = stage.person()
    port = anna.host()
    terminal = stage.type("openai", "xai", "--join", f"127.0.0.1:{port}")
    friend = stage.type("--join", f"127.0.0.1:{port}", module="defcon-player")
    terminal.until(lambda: len(anna.client.status().teams) == 4 and all(seat.ready for seat in anna.client.status().teams if seat.name != "Anna"), "All of them sit down")
    anna.client.ready()
    stage.play_on(terminal)
    assert friend.end() == 0 and "Claude played: " in friend.text and "GPT played: " in terminal.text
    log = next(path for path in (stage.folder / "home").rglob("*-Claude.jsonl"))
    told = stage.type("--replay", str(log), module="defcon-player")
    assert told.end() == 0 and "Good game, everybody." in told.text


def play(name: str) -> tuple[bool, str]:
    """One scene in a process of its own, because each has its own troubles."""
    done = subprocess.run([sys.executable, __file__, "--scene", name], capture_output=True, text=True)
    return done.returncode == 0, done.stdout + done.stderr


def main() -> int:
    words = sys.argv[1:]
    if words[:1] == ["--scene"]:
        with tempfile.TemporaryDirectory() as folder:
            stage = Stage(Path(folder))
            try:
                SCENES[words[1]](stage)
            finally:
                try:
                    stage.close()
                finally:
                    print("\n".join(terminal.text for terminal in stage.shown), flush=True)
        return 0
    chosen = words or list(SCENES)
    unknown = [name for name in chosen if name not in SCENES]
    if unknown:
        print(f"There is no scene {unknown[0]}. There are: {', '.join(SCENES)}")
        return 2
    began = time.monotonic()
    with ThreadPoolExecutor(4) as pool:
        results = dict(zip(chosen, pool.map(play, chosen)))
    for name, (good, text) in results.items():
        print(f"===== {name}: {'good' if good else 'WENT WRONG'}" + (f"\n{text}" if words or not good else ""))
    print(json.dumps({"scenes": len(results), "good": sum(good for good, _ in results.values()), "seconds": round(time.monotonic() - began)}))
    return 0 if all(good for good, _ in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
