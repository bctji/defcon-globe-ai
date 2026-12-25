"""The `defcon-table` command: several language models and any number of people at one table, each model with a key of its own.

    defcon-table claude                                      Claude opens a match and waits for you
    defcon-table claude gpt-5@openai qwen3.5:9b@ollama       three of them, and you
    defcon-table claude claude --people 0                    two of them among themselves. Watch them with the game
    defcon-table claude gpt-5@openai --join 192.168.0.5      they come to the match that you have opened in the game
    defcon-table evening.json                                everything as this file says (defcon-table --example writes one)
    defcon-table                                             asks who shall play, and for the keys

Everybody at the table can talk with everybody in the chat of the game, make alliances and break them. Every model is told what it is, and which of the others are models, too, unless
that shall be a riddle (--riddle).

Each of them is a `defcon-player` of its own, with its own headless game client, its own memory and its own log. A key goes to the one player that it belongs to and to nobody else. It comes
from the environment, or is asked for once without being shown, and is never written down. What the models think stays off the terminal, because you may be playing against them:
it is in their logs, and --spoil shows it at once.
"""

from __future__ import annotations

import argparse
import dataclasses
import getpass
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence, TextIO

from .. import __version__, launcher, session
from ..client import DEFAULT_PORT, GameClient
from ..errors import DefconError
from ..models import SPEEDS, Status
from ..report import read_chat
from . import keys, persona, services
from .keys import Secret
from .budget import Prices
from .chat_completions import is_private
from .main import DEFAULT_COST, DEFAULT_TOKENS, Misuse, Stopped, _heed_signals

MOST = 6                            # Seats at a table
SPEED = 5                           # What the models ask for. The match never runs faster then, which leaves time to talk. People can ask for less
CHARACTERS = ("diplomat", "general", "gambler", "machine", "sporting")        # Dealt out in this order to those who have none
KEY_NAMES = ("_KEY", "_TOKEN", "_SECRET")                # How variables end that nobody at the table needs to see

EXAMPLE = {
    "people": 1, "computer_players": 1, "speed": 5, "riddle": False,
    "players": [
        {"name": "Claude", "model": "claude-opus-5-6", "personality": "diplomat", "territory": "europe"},
        {"name": "Vera", "model": "gpt-5", "service": "openai", "personality": "a retired admiral who has seen everything and says so"},
        {"name": "Quinn", "model": "qwen3.5:9b", "service": "ollama", "personality": "gambler", "eyes": "off"},
    ],
}


@dataclass
class Guest:
    """One language model at the table."""

    model: str = ""                     # "" for the usual Claude
    name: str = ""
    service: str = "anthropic"          # Or a name from services.py, or an address
    personality: str = ""
    system_prompt: str = ""             # A file with what it shall know or be, in somebody's own words
    territory: str = ""
    alliance: int | None = None
    key_env: str = ""                   # The variable with its key, if it is not the usual one
    effort: str = ""
    talk_model: str = ""
    talk_effort: str = ""
    eyes: str = ""
    profile: str = ""
    max_cost: float | None = None
    max_tokens: int | None = None
    price: str = ""
    options: list[str] = field(default_factory=list)            # Anything else that defcon-player understands

    @property
    def address(self) -> str:
        """Where it is asked. "" for Claude, whom Anthropic's own SDK finds."""
        return "" if self.service == "anthropic" else services.address_of(self.service)

    @property
    def maker(self) -> str:
        """Who gets to read what this model reads, in one word if there is one."""
        return self.service if self.address else "Anthropic"

    @property
    def far(self) -> bool:
        """Whether it is asked over the internet, and not on this computer or in this house."""
        return not self.address or not is_private(urllib.parse.urlsplit(self.address).hostname or "")

    @property
    def variable(self) -> str:
        """The environment variable that its key is in. "" if it needs none, or if we do not know."""
        return self.key_env or ("ANTHROPIC_API_KEY" if not self.address else services.variable_of(self.address))

    @property
    def about(self) -> str:
        """What the others may know of it."""
        return f"a language model like you ({self.model})"

    @classmethod
    def of(cls, text: str) -> "Guest":
        """[NAME=]MODEL[@SERVICE]"""
        name, equals, rest = text.partition("=")
        name, rest = (name, rest) if equals and "@" not in name else ("", text)
        model, _, service = rest.rpartition("@") if "@" in rest else (rest, "", "")
        model = model.strip()
        if not service:
            if not model.lower().startswith("claude"):
                raise Misuse(f"Where is {model or text} to be had? Say it like this: {model or 'MODEL'}@openai. Services: {', '.join(services.SERVICES)}, or the address of any other.")
            service = "anthropic"
        return cls("" if model.lower() == "claude" else model, name.strip(), service.strip())


@dataclass
class Table:
    guests: list[Guest]
    people: int = 1
    computer_players: int = 0
    speed: int = SPEED
    join: str = ""                      # The address of a match that somebody else has opened
    game_name: str = ""
    options: list[str] = field(default_factory=list)            # Of the game, NAME=VALUE
    riddle: bool = False                # Nobody is told which of the others are models

    def lay(self) -> None:
        """Gives everybody a name and a character, and sees whether all of this can be."""
        if not self.guests:
            raise Misuse("Nobody has been invited. Name at least one model, such as: defcon-table claude")
        seats = len(self.guests) + self.people + self.computer_players
        if not self.join and seats > MOST:
            raise Misuse(f"A match has {MOST} seats, and these are {seats}: {len(self.guests)} models, {self.people} people and {self.computer_players} computer players.")
        if not self.join and seats < 2:
            raise Misuse("Somebody has to play against it: --people 1 waits for you, --ai 1 adds a computer player.")
        if self.speed not in SPEEDS:
            raise Misuse(f"The speed is one of {', '.join(map(str, SPEEDS))}.")
        taken: list[str] = []
        for index, guest in enumerate(self.guests):
            guest.personality = guest.personality or CHARACTERS[index % len(CHARACTERS)]
            usual = "Claude" if guest.service == "anthropic" else guest.model.split("/")[-1].split(":")[0][:20]
            name = guest.name or usual
            if name.lower() in taken:
                name = next(f"{name} {number}" for number in range(2, 9) if f"{name} {number}".lower() not in taken)
            guest.name = name
            taken.append(name.lower())
            if guest.address and not guest.model:
                raise Misuse(f"Which model of {guest.service} shall {name} be?")
            guest.model = guest.model or services.CLAUDE

    @classmethod
    def read(cls, path: Path) -> "Table":
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise Misuse(f"{path}: {error.strerror or error}.") from None
        except ValueError as error:
            raise Misuse(f"{path} is not JSON: {error}") from None
        if not isinstance(found, dict) or not isinstance(found.get("players"), list):
            raise Misuse(f'{path} needs a list of "players". defcon-table --example writes a file that you can start from.')
        _no_keys_in(found, str(path))
        given = {**found, "guests": [_record(Guest, entry, f"{path}, player {number}") for number, entry in enumerate(found["players"], 1)]}
        del given["players"]
        table: Table = _record(cls, given, str(path))
        for guest in table.guests:                                          # Beside the file, and not where the command was started
            if guest.system_prompt:
                guest.system_prompt = str(path.parent / Path(guest.system_prompt).expanduser())
        return table


def _record(kind: Any, entry: Any, where: str) -> Any:
    """A dataclass from what stands in a file. A word that is not known is a mistake that somebody wants to hear of."""
    if not isinstance(entry, dict):
        raise Misuse(f"{where} is not an object.")
    known = {part.name: part for part in dataclasses.fields(kind)}
    strange = [name for name in entry if name not in known]
    if strange:
        raise Misuse(f'{where}: "{strange[0]}" is not known. There are: {", ".join(name if name != "guests" else "players" for name in known)}.')
    for name, value in entry.items():
        part = known[name]
        wanted: tuple[type, ...] = (bool,) if "bool" in str(part.type) else (list,) if "list" in str(part.type) else (str,) if str(part.type) == "str" else (int, float)
        if value is not None and (not isinstance(value, wanted) or isinstance(value, bool) != (wanted == (bool,))):
            raise Misuse(f"{where}: {name} cannot be {json.dumps(value)}.")
    return kind(**{name: value for name, value in entry.items() if value is not None})


def _no_keys_in(value: Any, where: str) -> None:
    if isinstance(value, dict):
        for entry in value.values():
            _no_keys_in(entry, where)
    elif isinstance(value, list):
        for entry in value:
            _no_keys_in(entry, where)
    elif isinstance(value, str) and keys.looks_like_a_key(value):
        raise Misuse(f"There is something in {where} that looks like a key. Keys do not belong into files: put it into an environment variable, or let defcon-table ask for it.")


# ---------------------------------------------------------------------------------------------------------------------
# Keys


def gather_keys(table: Table, ask: Callable[[str], Secret], finds_one: Callable[[Guest], bool]) -> list[Secret | None]:
    """The key of each guest, in their order. Whoever shares a service shares the key, and is asked about once. None: it needs none, or finds one by itself.

    `finds_one`: whether Anthropic's SDK has a key for this guest that is in no variable, from `ant auth login`."""
    found: dict[str, Secret | None] = {}
    result: list[Secret | None] = []
    for guest in table.guests:
        variable, place = guest.variable, guest.maker
        if not variable:
            result.append(None)                 # A server at home, or one that we do not know. If it wants a key after all, "key_env" says where that is
            continue
        if variable not in found:
            key, _ = keys.from_environment([variable])
            if key is None and guest.key_env:
                raise Misuse(f"The environment variable {variable}, which {guest.name} needs, is not set.")
            if key is None and not (not guest.address and finds_one(guest)):
                try:
                    key = ask(f"Key for {place}, for {guest.name}")
                except ValueError:              # There is no terminal, or nothing was typed
                    raise Misuse(f"There is no key for {place}, which {guest.name} needs. Set {variable}{', or sign in with `ant auth login`,' if not guest.address else ''} or start this at a "
                                 "terminal, where it can ask.") from None
            found[variable] = key
        result.append(found[variable])
    return result


def _anthropic_finds_a_key(guest: Guest) -> bool:
    try:
        from .claude import Claude
    except ImportError:
        raise Misuse("Playing with Claude needs Anthropic's SDK: pip install 'defcon-ai[anthropic]'") from None
    try:
        Claude(guest.model).check()
    except DefconError as failure:
        if getattr(failure, "kind", "") == "key":
            return False
        raise Misuse(str(getattr(failure, "message", failure))) from None
    return True


def environment_for(guest: Guest, key: Secret | None, environment: Mapping[str, str]) -> dict[str, str]:
    """What a player gets to see: everything but keys. Its own comes through its input, where no other program can read it. Only what Anthropic's SDK has to find by itself stays."""
    finds = key is None and not guest.address
    return {name: value for name, value in environment.items() if not name.endswith(KEY_NAMES) or name == "DEFCON_API_TOKEN" or finds and name.startswith("ANTHROPIC_")}


def introduce(guest: Guest) -> str:
    """Who has been invited, and what that may cost."""
    character = guest.personality if guest.personality in persona.PERSONALITIES else "with a character of its own"
    local = not guest.far and guest.max_cost is None and guest.max_tokens is None
    priced = guest.price or not guest.address and Prices.of(guest.model)
    limit = f"${guest.max_cost:g}" if guest.max_cost else f"{guest.max_tokens:,} tokens" if guest.max_tokens else f"${DEFAULT_COST:g}" if priced else f"{DEFAULT_TOKENS:,} tokens"
    return f"{guest.name}: {guest.model} of {guest.service}, {character}{'' if local else f', at most {limit} for the match'}"


# ---------------------------------------------------------------------------------------------------------------------
# The players


def words_for(table: Table, index: int, port: int, key: Secret | None, spoil: bool, log: str | None) -> list[str]:
    """The command line of a player. Its game client is in the lobby already."""
    guest = table.guests[index]
    words = ["--api", f"127.0.0.1:{port}", "--no-start", "--name", guest.name, "--speed", str(table.speed), "--personality", guest.personality]
    if index == 0 and not table.join:                       # One who waits is enough: a match begins when all are ready
        words += ["--wait-for", str(len(table.guests) - 1 + table.people)]
    words += ["--provider", "anthropic"] if not guest.address else ["--provider", "openai", "--base-url", guest.address]
    for option, value in (("--model", guest.model), ("--territory", guest.territory), ("--effort", guest.effort), ("--talk-model", guest.talk_model), ("--talk-effort", guest.talk_effort),
                          ("--eyes", guest.eyes), ("--profile", guest.profile), ("--price", guest.price), ("--system-prompt", guest.system_prompt), ("--alliance", guest.alliance),
                          ("--max-cost", guest.max_cost), ("--max-tokens", guest.max_tokens), ("--log", log)):
        words += [option, str(value)] if value not in (None, "") else []
    for other in table.guests:
        words += ["--knows", f"{other.name}={other.about}"] if other is not guest else []
    return [*words, *(["--riddle"] if table.riddle else []), *(["--key-stdin"] if key else []), *([] if spoil else ["--quiet"]), *guest.options]


class Evening:
    """The whole of it: starts the game clients, brings them into one match, sits the players down, and sees everybody out."""

    def __init__(self, table: Table, secrets: Sequence[Secret | None], spoil: bool = False, log: str | None = None, password: str | None = None, out: TextIO | None = None) -> None:
        self.table, self.secrets, self.spoil, self.log, self.password = table, secrets, spoil, log, password
        self.out = out or sys.stdout
        self.program = [sys.executable, "-m", "defcon_ai.player.main"]
        self.clients: list[launcher.ClientInfo] = []
        self.looks: list[GameClient] = []               # Our own connections. They only look
        self.players: list[subprocess.Popen[str]] = []
        self.ends: list[list[str]] = []                 # The last lines that each player had to say to whoever started it
        self._readers: list[threading.Thread] = []
        self._seen: list[int] = []
        self._lock = threading.Lock()

    def say(self, text: str) -> None:
        with self._lock:
            print(keys.redact(text, self.secrets), file=self.out, flush=True)

    def play(self) -> int:
        """Returns 0 if everybody has played to the end."""
        self.open()
        for index in range(len(self.table.guests)):
            self.sit_down(index)
        shown = ""
        while any(player.poll() is None for player in self.players):
            shown = self.tell(shown)
            gone = next((index for index, player in enumerate(self.players) if player.poll() is not None), None)
            if gone is not None and shown not in ("playing", "finished"):        # The others would wait for it in the lobby for ever
                self._readers[gone].join(timeout=5.0)
                raise DefconError(f"{self.table.guests[gone].name} cannot play. {' '.join(self.ends[gone][-3:])}".strip())
            time.sleep(0.5)
        for reader in self._readers:
            reader.join(timeout=5.0)
        self.tell(shown)
        for guest, player, last in zip(self.table.guests, self.players, self.ends):
            self.say("\n".join(last[-4:]) if last else f"{guest.name} has left the table without a word (code {player.returncode}).")
        return 0 if all(player.returncode == 0 for player in self.players) else 1

    def open(self) -> None:
        """A game client for each model, all of them in the lobby of one match."""
        table, address = self.table, self.table.join
        for index, guest in enumerate(table.guests):
            port = launcher.free_port(DEFAULT_PORT + 1)     # The usual one is for the window of whoever plays here
            info = launcher.start(name=guest.name, port=port, eyes=False if guest.eyes.lower() in ("off", "no", "0") else None, by="defcon-table")
            launcher._tie(info.pid)
            self.clients.append(info)
            launcher.stand_up(info.port)                # The seat is for the player
            look = GameClient(port=info.port, token=os.environ.get("DEFCON_API_TOKEN") or None, name="defcon-table")
            look.connect()
            self.looks.append(look)
            self._seen.append(0)
            if not index and not table.join:
                seats = len(table.guests) + table.people + table.computer_players
                _, port = session.host(look, table.game_name or None, self.password, table.computer_players, _options(table.options) or None, max_teams=seats if seats > session.USUAL_ROOM else None)
                address = f"127.0.0.1:{port}"
                here = f"The table is set. On this computer the match is at 127.0.0.1:{port}. "
                self.say(here + session.invitation(port, bool(self.password)) if table.people else here.strip())
            else:
                session.join(look, address, self.password)

    def sit_down(self, index: int) -> None:
        key, guest = self.secrets[index], self.table.guests[index]
        command = [*self.program, *words_for(self.table, index, self.clients[index].port, key, self.spoil, self.log)]
        environment = {**environment_for(guest, key, os.environ), "PYTHONIOENCODING": "utf-8"}
        player = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=environment)
        self.players.append(player)
        self.ends.append([])
        assert player.stdin is not None
        try:
            if key:
                player.stdin.write(key.reveal() + "\n")
            player.stdin.close()
        except OSError:                                 # It has ended already, and its last words say why
            pass
        reader = threading.Thread(target=self._read, args=(player, guest.name, self.ends[-1]), name=f"defcon-{guest.name}", daemon=True)
        reader.start()
        self._readers.append(reader)

    def _read(self, player: "subprocess.Popen[str]", name: str, last: list[str]) -> None:
        """Passes on what a player says, if somebody wants to hear it, and remembers the end of it."""
        assert player.stdout is not None
        for line in player.stdout:
            line = line.rstrip()
            if not line:
                continue
            last.append(line)
            del last[:-12]
            if self.spoil:
                self.say(f"{name}| {line}")

    def tell(self, shown: str) -> str:
        """Who is there, as long as not everybody is, and then what is said before all. Returns what it has shown of the lobby."""
        try:
            status = self.looks[0].status()
            lobby = self._lobby(status) if status.phase == "lobby" else status.phase
            if lobby != shown and status.phase in ("lobby", "playing", "finished"):
                self.say({"playing": "The match has begun.", "finished": "The match is over."}.get(status.phase, lobby))
            for line in self._talk(status):
                self.say(line)
            return lobby
        except DefconError:                             # The players notice that themselves, and say so
            return shown

    def _lobby(self, status: Status) -> str:
        models = {guest.name.lower() for guest in self.table.guests}
        lines = ["In the lobby:"]
        for seat in status.teams:
            kind = "a computer player" if seat.kind == "cpu" else "a language model" if seat.name.lower() in models else "a person" if seat.kind == "human" else "sits down"
            lines.append(f"  {seat.name} ({kind}): {', '.join(seat.territories) or 'no territory yet'}, {'ready' if seat.ready else 'not ready'}")
        return "\n".join([*lines, *(f"  {name} watches" for name in status.spectators)])

    def _talk(self, status: Status) -> list[str]:
        """What was said before all since the last time. Nobody hears from the game what he has said himself, so the words of the first are taken from the second."""
        lines = []
        names = {seat.id: seat.name for seat in status.teams}
        for index, look in enumerate(self.looks[:2]):
            events, last = look.events(self._seen[index], 200)
            self._seen[index] = max([event.seq for event in events], default=self._seen[index])
            for event in events:
                if event.event != "chat":
                    continue
                team, to, text = read_chat(event)
                if to not in ("all", "spectators") or index and team != status.team or team < 0 and not event.data.get("name"):
                    continue
                lines.append((event.time, f"{names.get(team) or event.data.get('name')}: {text}"))
        return [line for _, line in sorted(lines, key=lambda entry: entry[0])]

    def close(self) -> None:
        """Everybody gets up. Whoever is still playing is told to end, and gets the time to do it."""
        for player in self.players:
            if player.poll() is None:
                player.terminate()
        give_up = time.monotonic() + 15.0
        for player in self.players:
            try:
                player.wait(timeout=max(0.1, give_up - time.monotonic()))
            except subprocess.TimeoutExpired:
                player.kill()
        for look in self.looks:
            look.close()
        for info in self.clients:
            try:
                launcher.stop(info)
            except DefconError as error:
                self.say(error.message)
        self.clients, self.looks = [], []


def _options(pairs: Sequence[str]) -> dict[str, Any]:
    options: dict[str, Any] = {}
    for pair in pairs:
        name, equals, value = pair.partition("=")
        if not equals:
            raise Misuse(f"--option {pair} is not NAME=VALUE.")
        try:
            options[name] = float(value) if "." in value else int(value)
        except ValueError:
            options[name] = value
    return options


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="defcon-table", description="Several language models and any number of people at one table. Everybody can talk with everybody in the chat of the game.",
                                     epilog="Keys are read from the environment or asked for, once for each service. They are never given on the command line and never stored.")
    parser.add_argument("--version", action="version", version=f"defcon-ai {__version__}")
    parser.add_argument("players", nargs="*", metavar="PLAYER", help=f"[NAME=]MODEL[@SERVICE], such as claude, gpt-5@openai or Quinn=qwen3.5:9b@ollama. Services: {', '.join(services.SERVICES)}, "
                        "or an address. Or one file ending in .json that describes the whole table")
    parser.add_argument("--people", type=int, metavar="N", help="how many people sit down, too, or watch. The match begins when all of them are there and ready (default 1)")
    parser.add_argument("--ai", type=int, metavar="N", help="how many of the game's own computer players join (default 0)")
    parser.add_argument("--join", metavar="HOST[:PORT]", help="go to a match that somebody has opened in the game, instead of opening one here")
    parser.add_argument("--speed", type=int, choices=SPEEDS, help=f"the match never runs faster than this. People can ask for less (default {SPEED})")
    parser.add_argument("--max-cost", type=float, metavar="DOLLARS", help=f"what each of them may cost, where the price is known (default {DEFAULT_COST:g})")
    parser.add_argument("--riddle", action="store_true", help="do not tell the models which of the others are models. Every one of them still says what it is to whoever wants to know")
    parser.add_argument("--game-name", metavar="NAME", help="name of the match")
    parser.add_argument("--option", action="append", default=[], metavar="NAME=VALUE", help="a game option from data/gameoptions.txt")
    parser.add_argument("--ask-password", action="store_true", help="ask for the password of the match (or set DEFCON_PASSWORD)")
    parser.add_argument("--spoil", action="store_true", help="show on this terminal what the models think, plan and say in private. For those who only watch")
    parser.add_argument("--log", metavar="DIR", help="folder for the logs and transcripts of all of them (default: the matches folder of defcon-ai)")
    parser.add_argument("--example", action="store_true", help="write an example of a table file to the output, and do nothing else")
    return parser


INVITATION = """Which language models shall play? Name one or several, with blanks between them. Everybody can talk with everybody in the chat of the game.
    claude                 Claude, with your key for Anthropic
    gpt-5@openai           a model of OpenAI. In the same way: @google, @xai, @mistral, @deepseek, @groq, and @openrouter for nearly everybody's
    qwen3.5:9b@ollama      a model on this computer. In the same way: @lmstudio, @llamacpp
A name for the match can stand before it: Vera=gpt-5@openai"""


def ask_for(arguments: argparse.Namespace, ask: Callable[[str], str]) -> None:
    """For whoever has only started the program: asks who shall play. The keys are asked for later, without being shown."""
    print(INVITATION, flush=True)
    arguments.players = ask("Models [claude]: ").split() or ["claude"]
    for name, question, usual in (("people", "How many people play, you included? [1]: ", 1), ("ai", "How many of the game's own computer players? [0]: ", 0)):
        while getattr(arguments, name) is None and not arguments.join:
            said = ask(question).strip()
            if not said or said.isdigit():
                setattr(arguments, name, int(said) if said else usual)


def table_of(arguments: argparse.Namespace) -> Table:
    """The table that was asked for. What stands on the command line counts more than what stands in a file."""
    named = arguments.players
    for text in named:
        if keys.looks_like_a_key(text.rpartition("@")[0] or text):
            raise Misuse("That looks like a key. Keys do not belong on a command line. Put it into an environment variable, or let defcon-table ask for it.")
    if len(named) == 1 and named[0].lower().endswith(".json"):
        table = Table.read(Path(named[0]).expanduser())
    elif any(text.lower().endswith(".json") for text in named):
        raise Misuse("A file describes the whole table, so it comes alone.")
    else:
        table = Table([Guest.of(text) for text in named])
    for name, value in (("people", arguments.people), ("computer_players", arguments.ai), ("speed", arguments.speed), ("join", arguments.join), ("game_name", arguments.game_name)):
        if value is not None:
            setattr(table, name, value)
    if arguments.max_cost is not None:
        for guest in table.guests:              # Where no price is known the limit is one of tokens, and at home there is none
            guest.max_cost = arguments.max_cost if not guest.address or guest.price else guest.max_cost
    table.riddle = table.riddle or arguments.riddle
    table.options = [*table.options, *arguments.option]
    table.lay()
    return table


def main(words: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace") if stream.isatty() else stream.reconfigure(encoding="utf-8", errors="replace")
    arguments = build_parser().parse_args(words)
    if arguments.example:
        print(json.dumps(EXAMPLE, indent=2))
        return 0
    evening: Evening | None = None
    secrets: list[Secret | None] = []
    asks = not arguments.players and sys.stdin is not None and sys.stdin.isatty()
    _heed_signals()
    try:
        if asks:
            ask_for(arguments, input)
        table = table_of(arguments)
        _options(table.options)
        secrets = gather_keys(table, keys.ask, _anthropic_finds_a_key)
        password = (getpass.getpass("Password of the match: ") or None) if arguments.ask_password else os.environ.get("DEFCON_PASSWORD") or None
        print("\n".join(map(introduce, table.guests)), flush=True)
        readers = list(dict.fromkeys(guest.maker for guest in table.guests if guest.far))
        if readers:
            print(f"What is said in the chat of the match goes to {' and '.join(readers)}, where the models that hear it run. Tell your guests.", flush=True)
        evening = Evening(table, secrets, arguments.spoil, arguments.log, password)
        return evening.play()
    except (Misuse, ValueError) as error:
        print(keys.redact(f"defcon-table: {error}", secrets), file=sys.stderr)
        return 2
    except DefconError as error:
        print(keys.redact(f"defcon-table: {error.message}", secrets), file=sys.stderr)
        return 1
    except (KeyboardInterrupt, Stopped) as stop:
        print("\ndefcon-table: everybody gets up.", file=sys.stderr)
        return 143 if isinstance(stop, Stopped) else 130
    finally:
        if evening:
            evening.close()
        if asks and os.name == "nt":        # Started with a double click, the window would be gone with the last words in it
            try:
                input("Enter closes this window. ")
            except (EOFError, KeyboardInterrupt, Stopped):
                pass


if __name__ == "__main__":
    sys.exit(main())
