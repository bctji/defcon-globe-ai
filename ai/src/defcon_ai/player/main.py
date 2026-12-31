"""The `defcon-player` command: a language model plays DEFCON, with your own key.

    defcon-player --host --ai 2                             Claude opens a match against two computer players
    defcon-player --join 100.64.0.7 --territory russia      Claude joins your friend's match
    defcon-player --host --ai 2 --provider openai --base-url http://127.0.0.1:8811/v1 --model local
                                                            a model on your own computer plays, see docs/LOCAL_MODELS.md

The key comes from the environment (ANTHROPIC_API_KEY, or what `ant auth login` stored; for other endpoints the variable that --key-env
names) or from --ask-key, which asks without showing what is typed. It is never stored, logged or shown, and no option takes one.

The model is told what it is: a language model with a seat in this game. It plays with tools and pictures, has the built-in rules for a staff that it commands, and talks with
everybody in the chat of the game, at any time. Several of them at one table, each with its own key: see defcon-table (table.py).
"""

from __future__ import annotations

import argparse
import getpass
import os
import signal
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Sequence

from .. import __version__, doctor, launcher, session
from ..cockpit import Cockpit
from ..doctrine import Doctrine
from ..errors import DefconError, NotReachable
from ..models import SPEEDS, Status
from ..tooling import ToolFailure
from . import journal as journals
from . import keys, persona, services
from .brain import Player, Settings
from .budget import Budget, Prices
from .commander import Commander
from .keys import Secret
from .memory import OFF, Memory, place_of
from .model import Model, ModelFailure
from .voice import SLOWEST, Voice, programs_of

DEFAULT_COST = 5.0                  # Dollars for one match, unless --max-cost says otherwise
DEFAULT_TOKENS = 3_000_000          # Tokens for one match with a model whose price we do not know

# What the player with all tools needs from a server at home. Below it he is told what to expect. Its first request has 7,000 tokens at the start of a match and 10,000 in the war,
# a picture takes about 1,100 more, and there has to be room for a few turns on top
FULL_WINDOW = 14_000
FULL_REQUEST = 8_500
SLOWEST_TURN = 60.0                 # Seconds for that request and an answer. Slower than this, and nobody wants to watch
SMALLEST_FULL = 6.0                 # Billions of parameters
TALK_REQUEST, TALK_ANSWER = 1_400, 130          # Tokens of a question of the voice (voice.py) with three players and some talk, and of its answer
LONGEST_CONVERSATION = 60_000       # Tokens. Beyond it the old reports only stand in the way
LONG_CONVERSATION, OFTEN = 40_000, 15.0         # Tokens, and game minutes between two reminders in conversations that get so long. The more stands behind the premise, the more of it fades
UNKNOWN_CONVERSATION = 24_000       # Where a server does not tell its window. If that is too much it says so, and the player makes it shorter


class Misuse(Exception):
    """The command was used wrongly. The text says how to do it right."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="defcon-player", description="A language model plays DEFCON with your own key. It joins a match like a human player.",
                                     epilog="Keys are read from the environment or asked for with --ask-key. They are never given on the command line.")
    parser.add_argument("--version", action="version", version=f"defcon-ai {__version__}")
    match = parser.add_argument_group("the match")
    match.add_argument("--join", metavar="HOST[:PORT]", help="join the match at this address or host name")
    match.add_argument("--host", action="store_true", help="open a match on this computer")
    match.add_argument("--ai", type=int, default=0, metavar="N", help="with --host: number of computer players")
    match.add_argument("--wait-for", type=int, metavar="N", help="say ready only when N others are there, as players who are ready or as spectators, so that the match does not begin without "
                       "them (default: 1 with --host and without --ai, otherwise 0)")
    match.add_argument("--game-name", metavar="NAME", help="with --host: name of the match")
    match.add_argument("--option", action="append", default=[], metavar="NAME=VALUE", help="with --host: a game option from data/gameoptions.txt")
    match.add_argument("--ask-password", action="store_true", help="ask for the password of the match (or set DEFCON_PASSWORD)")
    match.add_argument("--name", help="the player's name in the match (default: Claude, or the name of the model)")
    match.add_argument("--territory", action="append", default=[], metavar="NAME", help="north_america, south_america, europe, russia, south_asia or africa")
    match.add_argument("--alliance", type=int, choices=range(6), metavar="0-5", help="players with the same number are allies")
    match.add_argument("--speed", type=int, choices=SPEEDS, default=20, help="speed to ask for while playing. The match runs at the slowest wish (default 20: leave it to the others)")
    match.add_argument("--think-speed", type=int, choices=SPEEDS, help="speed to ask for while the model thinks, 0 to stop the match for that long. Only used when no "
                       "other human plays. Default: 0 with --host, otherwise the match just goes on")
    match.add_argument("--api", metavar="HOST:PORT", help="game client to use (default: DEFCON_API, the usual port, or a headless client that is started here)")
    match.add_argument("--no-start", action="store_true", help="never start a headless game client")

    mind = parser.add_argument_group("the model")
    mind.add_argument("--provider", choices=("anthropic", "openai", "replay"), help="anthropic (default), openai for any endpoint that speaks its chat completions, "
                      "replay for the answers of a transcript")
    mind.add_argument("--model", help=f"default: {services.CLAUDE}")
    mind.add_argument("--base-url", metavar="URL", help="for --provider openai, such as http://localhost:11434/v1 or https://openrouter.ai/api/v1, or one of the names "
                      f"{', '.join(services.SERVICES)}")
    mind.add_argument("--key-env", metavar="NAME", help="name of the environment variable that holds the key (not the key itself)")
    mind.add_argument("--ask-key", action="store_true", help="ask for the key at the terminal, without showing it")
    mind.add_argument("--key-stdin", action="store_true", help="read the key from the first line of the input, for programs that start this one")
    mind.add_argument("--effort", choices=("none", "low", "medium", "high", "xhigh", "max"), help="how hard the model thinks. More is slower and costs more. Claude: default "
                      "medium, never none. A model on your own computer: default none, it answers at once; anything else lets it think first. Other endpoints only hear of it when you say something")
    mind.add_argument("--no-fallback", action="store_true", help="Claude: do not let another model answer when the chosen one declines")
    mind.add_argument("--transcript", metavar="FILE", help="for --provider replay")
    mind.add_argument("--autopilot", action="store_true", help="no model at all: the built-in rules play")
    mind.add_argument("--no-check", action="store_true", help="do not ask the provider whether key and model are fine before joining, nor how long a conversation may be")
    mind.add_argument("--turn-timeout", type=float, metavar="S", help="real seconds to wait for one answer (default 120, 600 for a model on your own computer)")
    mind.add_argument("--context-limit", type=int, metavar="TOKENS", help="begin a new conversation when this one has grown so long (default 60000. For a model on your own computer: "
                      "as much as its server holds, up to that)")
    mind.add_argument("--profile", choices=("auto", "full", "commander"), default="auto", help="full: the model gets all tools, and the built-in rules for a staff. commander: it is asked at the moments that matter "
                      "and gives standing orders, which the built-in rules carry out. auto (default): commander for a model on your own computer or network, otherwise full")

    play = parser.add_argument_group("how it plays")
    play.add_argument("--personality", default=persona.DEFAULT, metavar="TEXT", help=f"one of {', '.join(persona.PERSONALITIES)}, or a description in your own words")
    play.add_argument("--system-prompt", metavar="FILE", help="a text file with what this player shall know, or be, in your own words. It stands before everything else that the model is told")
    play.add_argument("--knows", action="append", default=[], metavar="NAME=WHAT", help="what another player is, such as \"Vera=a language model like you (gpt-6.2-sol)\". The game only tells its own "
                      "computer players from everybody else")
    play.add_argument("--riddle", action="store_true", help="do not tell the model what --knows says. Only the program goes by it: two models among themselves would talk for ever")
    play.add_argument("--no-staff", action="store_true", help="for --profile full: the model gives every order itself. Usually the built-in rules play by its standing orders, and it does by hand "
                      "what it wants to do by hand")
    play.add_argument("--no-chat", action="store_true", help="do not talk in the game's chat")
    play.add_argument("--no-voice", action="store_true", help="talk only when it is the model's turn. Usually a second line to it answers the chat within seconds, while it plays")
    play.add_argument("--talk-model", metavar="NAME", help="another model of the same provider for the chat, such as a faster one (default: the same)")
    play.add_argument("--talk-effort", choices=("none", "low", "medium", "high", "xhigh", "max"), help="how hard it thinks about what it says (default: low. On your own computer: none)")
    play.add_argument("--eyes", metavar="N|off", help="send a picture of the map with every Nth report, for models that can see (default 4, 1 for --profile commander)")
    play.add_argument("--look", choices=("auto", "on", "off"), default="auto", help="for --profile commander: whether the model may choose what it sees with the next question: a land, a city, the way between "
                      f"two lands, on the map or the globe. auto (default): yes, except for models at home with fewer than {SMALLEST_FULL:.0f} billion parameters, which have enough to carry")
    play.add_argument("--picture", metavar="WxH", help="for --profile commander: the size of his pictures in pixels (default 1456x728). Smaller ones are read faster and show fewer names: "
                      "1092x546 has 42 percent fewer tokens and 14 percent fewer names")
    play.add_argument("--order", action="append", default=[], metavar="NAME=VALUE", help="a standing order that is in force when the model takes command, such as "
                      "release=hold or first=t1,c31. The model hears of it and may change it (names and values: defcon orders --help)")
    play.add_argument("--fierceness", type=float, default=0.5, help="of the autopilot, when it has to take over: 0 waits to be attacked, 1 strikes at once")

    money = parser.add_argument_group("the budget, for one match")
    money.add_argument("--max-cost", type=float, metavar="DOLLARS", help=f"default {DEFAULT_COST:g} where the price is known, 0 for no limit")
    money.add_argument("--max-tokens", type=int, metavar="N", help=f"input and output together. Default: none where --max-cost applies or the model runs on your own computer, else {DEFAULT_TOKENS:,}. 0 for no limit")
    money.add_argument("--price", metavar="IN,OUT[,CACHED]", help="dollars per million tokens, if the built-in list is out of date or does not know the model. 0,0 for your own")

    mine = parser.add_argument_group("its memory")
    mine.add_argument("--memory", metavar="NAME|PATH|off", help="the place of its own where this player keeps what it did, said and noted, and finds it again when it is started anew in the same "
                      "match: a folder under this name in the memory folder of defcon-ai, or the folder at this path (default: its name in the match. None with --no-log). See: defcon memory")
    mine.add_argument("--fresh", action="store_true", help="do not tell the model what its memory has of this match already. It is kept all the same")
    mine.add_argument("--refresh", type=float, metavar="GAME_MINUTES", help="how often the model is reminded: a commander of the course of the match and of his notebook, a model with all tools of who it is, what holds "
                      f"now, its plan, its notes, and what it did wrong. 0 for never. Default: {Settings.refresh:g}, and {OFTEN:g} for --profile full with conversations of {LONG_CONVERSATION:,} tokens or more, whose beginning "
                      "is far away by then. A shorter one begins anew before that, with all of it at its beginning")
    mine.add_argument("--keep", type=int, default=Settings.keep, metavar="N", help="for --profile full: how many of its last answers, with what followed them, a conversation keeps word for word when it has grown too long "
                      f"and begins anew (default {Settings.keep}). What was before them the model gets from its own record")
    mine.add_argument("--sliding", action="store_true", help="for --profile full: put every turn together anew, out of the premise, what the model's own record says about the match, its last answers (--keep) and the "
                      "situation. For a server with a small window. At a service it costs more: nothing is read from a cache any more, and Claude loses its thoughts at every turn")

    record = parser.add_argument_group("the record")
    record.add_argument("--log", metavar="DIR", help="folder for the log and the transcript of the match (default: the matches folder of defcon-ai)")
    record.add_argument("--no-log", action="store_true", help="write no files")
    record.add_argument("--keep-pictures", action="store_true", help="save the pictures that the model saw next to the transcript")
    record.add_argument("--quiet", "-q", action="store_true", help="do not tell the match on the terminal while it runs")
    record.add_argument("--replay", metavar="FILE", help="tell the story of a transcript and do nothing else")
    return parser


def make_model(arguments: argparse.Namespace) -> tuple[Model | None, list[Secret | None]]:
    """The model that was asked for, and every key that this process knows, so that none of them can get into a file."""
    if arguments.autopilot:
        return None, []
    known: list[Secret | None] = [Secret(os.environ[name]) for name in os.environ if name.endswith(("_API_KEY", "_AUTH_TOKEN", "_TOKEN")) and os.environ[name].strip()]
    for value in (arguments.key_env, arguments.model, arguments.name):
        if value and keys.looks_like_a_key(value):
            raise Misuse("That looks like a key. Keys do not belong on a command line: other programs can read it there, and it stays in the history of "
                        "the shell. Put the key into an environment variable and give its name with --key-env, or use --ask-key.")
    provider = arguments.provider or ("openai" if arguments.base_url else "anthropic")
    named, variable = keys.from_environment([arguments.key_env]) if arguments.key_env else (None, None)
    if arguments.key_env and not named:
        raise Misuse(f"The environment variable {arguments.key_env} is not set.")
    if arguments.key_stdin:
        named = keys.from_input()

    if provider == "replay":
        if not arguments.transcript:
            raise Misuse("--provider replay needs --transcript FILE.")
        try:
            return journals.Replay(Path(arguments.transcript).expanduser()), known
        except (OSError, UnicodeDecodeError) as error:
            raise Misuse(f"I cannot read the transcript {arguments.transcript}: {why_not(error)}.") from None

    if provider == "anthropic":
        if arguments.base_url:
            raise Misuse("--base-url is for --provider openai. Claude is reached through Anthropic's SDK, which reads ANTHROPIC_BASE_URL if you need another address.")
        try:
            from .claude import DEFAULT_MODEL, Claude
        except ImportError:
            raise Misuse(f"Playing with Claude needs Anthropic's SDK. {doctor.how_to_install('anthropic')}") from None
        key = keys.ask("Anthropic API key") if arguments.ask_key else named
        if "none" in (arguments.effort, arguments.talk_effort):
            raise Misuse(f"Claude always thinks. The least is {'--effort' if arguments.effort == 'none' else '--talk-effort'} low.")
        return Claude(arguments.model or DEFAULT_MODEL, key, arguments.effort or "medium", fallback=not arguments.no_fallback), [*known, key]

    from .chat_completions import DEFAULT_URL, ChatCompletions
    if not arguments.model:
        raise Misuse("--provider openai needs --model: the name under which the endpoint knows it.")
    base = services.address_of(arguments.base_url or os.environ.get("OPENAI_BASE_URL") or DEFAULT_URL)
    parts = urllib.parse.urlsplit(base)
    if parts.username or parts.password:
        raise Misuse("The address of the endpoint must not contain a user name or a password. Put the key into an environment variable and name it with --key-env.")
    key = keys.ask(f"Key for {parts.hostname}") if arguments.ask_key else named
    if key is None:                     # Only the key that belongs to this address. A key for one service is never sent to another
        usual = services.variable_of(base)
        key = keys.from_environment([usual])[0] if usual else None
    model = ChatCompletions(arguments.model, base, key, sees=(arguments.eyes or "").strip().lower() not in ("off", "0", "no"), effort=arguments.effort)
    if model.at_home and arguments.effort is None:
        model.effort = "none"           # Models that think do it for minutes on a computer at home, about every move
    return model, [*known, key]


def line_takes(model: Model | None) -> float:
    """Seconds that a server at home needs for a line of the voice, from how fast it has shown to read and to write (get_ready). 0: nobody knows, or it is not at home."""
    reads, writes = getattr(model, "reads", 0.0), getattr(model, "writes", 0.0)
    return TALK_REQUEST / reads + TALK_ANSWER / writes if getattr(model, "at_home", False) and reads and writes else 0.0


def make_voice(arguments: argparse.Namespace, model: Model | None, cockpit: Cockpit, budget: Budget, settings: Settings) -> Voice | None:
    """The part of the player that talks in the chat. None if nobody wants it to, if there is no model that could, or if a line would take so long at home that the war has to wait for
    it: then the player writes his lines beside his orders. Another model for the talk may be faster, which will show."""
    silent = arguments.no_chat or arguments.no_voice or settings.personality.strip().lower() == "silent"
    if silent or model is None or not hasattr(model, "beside"):
        return None
    home = getattr(model, "at_home", False)
    if not arguments.talk_model and line_takes(model) > SLOWEST:
        return None
    talker = model.beside(arguments.talk_model, arguments.talk_effort or ("none" if home else "low"))
    return Voice(cockpit, talker, budget, name=settings.name, personality=settings.personality, knows=settings.knows, programs=programs_of(known_of(arguments)), own=settings.own, beside=not home,
                 timeout=60.0, priced_as=talker.name if talker.name != model.name else "")


def begin_to_talk(voice: Voice | None, model: Model | None, arguments: argparse.Namespace, name: str, say: Callable[[str], None]) -> None:
    """From here on it listens to the chat, if it has a voice. If its computer is too slow for one it is better to know that than to wait for an answer."""
    if voice:
        say(f"{name} listens to the chat of the game and answers there, also while it plays" + (f" ({voice.model.name})." if voice.priced_as else "."))
        voice.start()
    elif line_takes(model) > SLOWEST and not (arguments.no_chat or arguments.no_voice):
        say(f"A line of its own in the chat would take {line_takes(model):.0f} s on this computer, and the war would wait for it. So {name} writes its lines beside its orders.")


def why_not(error: OSError | UnicodeDecodeError) -> str:
    """Why a file cannot be read, in a few words."""
    return "it is no text file. The transcripts of this program end in .jsonl" if isinstance(error, UnicodeDecodeError) else str(error.strerror or error)


def folder_of(arguments: argparse.Namespace) -> Path | None:
    """The folder for the log, made and tried before there is a match: a program that ends at its first line takes everybody's match with it."""
    if arguments.no_log:
        return None
    folder = Path(arguments.log).expanduser() if arguments.log else launcher.home() / "matches"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            pass
    except OSError as error:
        raise Misuse(f"The log of the match cannot be written into {folder}: {why_not(error)}. Name another folder with --log, or write none with --no-log.") from None
    return folder


def memory_of(arguments: argparse.Namespace, name: str, model: Model | None, secrets: Sequence[Secret | None]) -> Memory | None:
    """The place of its own for this player. The rules and recorded answers have none unless somebody asks for it: they cannot read what is in it."""
    asked = (arguments.memory or "").strip()
    if asked.lower() in OFF or not asked and (arguments.no_log or model is None or model.provider == "replay"):
        return None
    return Memory(place_of(asked) if asked else place_of(name, only_a_name=True), secrets)


def get_ready(model: Model, say: Callable[[str], None]) -> None:
    """Asks whether key and model are fine, and has a server at home load the model, so that the match does not begin with waiting for it."""
    remark, home = model.check() or "", getattr(model, "at_home", False)
    unsure = home and "does not say which" in remark                            # Perhaps because nobody is there at all, and then it is the wrong thing to say
    if remark and not unsure:
        say(remark)
    if not home:
        return
    try:
        speed = model.warm_up()                                                 # type: ignore[attr-defined]
    except ModelFailure as failure:
        raise Misuse(f"{failure.message.rstrip(' .')}. Is the server running at {model.base_url}, and is {model.name} the name of a model that it has? "       # type: ignore[attr-defined]
                     "To play without asking it first, use --no-check.") from None
    if unsure:
        say(remark)
    say(speed)


def profile_of(asked: str, model: Model | None) -> tuple[str, str]:
    """How the model plays, "full" or "commander", and what speaks against it, if anything.

    A model at home commands, whatever its size: the rules do in milliseconds what it would need minutes for, and it does what they cannot, look and judge."""
    home = getattr(model, "at_home", False)
    chosen = asked if asked != "auto" else getattr(model, "profile", None) or ("commander" if home else "full")        # Recorded answers are played as they were given
    if chosen != "full" or not home:
        return chosen, ""
    server, reads, writes = model.server, model.reads, model.writes             # type: ignore[union-attr]
    if server.window and server.window < FULL_WINDOW:
        return chosen, f"the server holds only {server.window:,} tokens, and all tools need about 16,000. {server.remedy(32768)}"
    seconds = FULL_REQUEST / reads + 200 / writes if reads and writes else 0.0
    if seconds > SLOWEST_TURN:
        return chosen, f"with all tools it takes about {seconds:.0f} seconds to begin a conversation on this computer"
    if server.billions and server.billions < SMALLEST_FULL:
        return chosen, f"it has only {server.billions:.1f} billion parameters, and there are ten tools to keep in mind"
    return chosen, ""


def looks_of(asked: str, model: Model | None) -> bool:
    """Whether a commander may choose what it looks at. Every field of an answer is one more thing to keep in mind."""
    billions = getattr(getattr(model, "server", None), "billions", None) if getattr(model, "at_home", False) else None
    return asked == "on" or asked == "auto" and not (billions and billions < SMALLEST_FULL)


def limit_of(asked: int | None, model: Model | None) -> int:
    """Tokens after which a new conversation is begun: what the server holds, less room for a report, a picture and an answer."""
    if asked:
        return asked
    if model is None or model.provider != "openai":
        return LONGEST_CONVERSATION
    window = getattr(model, "window", None)
    if not window:
        return UNKNOWN_CONVERSATION
    return max(4000, min(LONGEST_CONVERSATION, window - max(4500, window // 5)))


def refresh_of(asked: float | None, profile: str, limit: int) -> float:
    """Game minutes after which the model is reminded. A conversation that begins anew every few turns has everything at its beginning, and there a reminder would only take room. In a
    long one the premise is far away."""
    return max(0.0, asked) if asked is not None else OFTEN if profile == "full" and limit >= LONG_CONVERSATION else Settings.refresh


def make_budget(arguments: argparse.Namespace, model: Model | None) -> Budget:
    if model is None or model.provider == "replay":
        return Budget()
    try:
        prices = Prices.parse(arguments.price) if arguments.price else Prices.of(model.name) if model.provider == "anthropic" else None
    except ValueError as error:
        raise Misuse(str(error)) from None
    if arguments.max_cost and prices is None:
        raise Misuse(f"I do not know what {model.name} costs, so I cannot hold --max-cost. Give --price IN,OUT in dollars per million tokens (0,0 for a "
                    "model of your own), or use --max-tokens.")
    cost = (DEFAULT_COST if arguments.max_cost is None else arguments.max_cost) if prices else 0.0
    free = getattr(model, "at_home", False)                 # Your own computer sends no bill
    tokens = arguments.max_tokens if arguments.max_tokens is not None else (0 if cost or free else DEFAULT_TOKENS)
    return Budget(max(0, tokens), max(0.0, cost), prices)


def password_of(arguments: argparse.Namespace) -> str | None:
    if arguments.ask_password:
        return getpass.getpass("Password of the match: ") or None
    return os.environ.get("DEFCON_PASSWORD") or None


def think_speed_of(arguments: argparse.Namespace) -> int | None:
    """A match that we host ourselves waits for the model, unless we were told otherwise."""
    return 0 if arguments.think_speed is None and arguments.host and not arguments.autopilot else arguments.think_speed


def options_of(arguments: argparse.Namespace) -> dict[str, Any]:
    options: dict[str, Any] = {"SlowestSpeed": 0} if arguments.host and think_speed_of(arguments) == 0 else {}
    for pair in arguments.option:
        name, equals, value = pair.partition("=")
        if not equals:
            raise Misuse(f"--option {pair} is not NAME=VALUE.")
        try:
            options[name] = float(value) if "." in value else int(value)
        except ValueError:
            options[name] = value
    return options


def guests_of(arguments: argparse.Namespace) -> int:
    """How many others are waited for. Somebody who hosts without computer players has friends in mind, and would start alone if he said ready."""
    if arguments.wait_for is not None:
        return max(0, arguments.wait_for)
    return 1 if arguments.host and not arguments.ai else 0


def enter(cockpit: Cockpit, arguments: argparse.Namespace, say: Callable[[str], None], entered: list[str]) -> None:
    """Hosts or joins as asked. `entered` gets a word as soon as there is a match that this run has to leave again: one that was running before is
    none of our business, and least of all ours to end."""
    client = cockpit.connect()
    phase = client.status().phase
    password = password_of(arguments) if arguments.host or arguments.join else None
    if (arguments.host or arguments.join) and phase not in ("idle", "finished"):
        raise Misuse(f"This game client is in a match already ({phase}). To play in that match, leave out {'--host' if arguments.host else '--join'}. Otherwise leave it first "
                     "(defcon leave), or name another client with --api.")
    if arguments.host:
        entered.append("hosted")
        options = options_of(arguments)
        seats = min(6, 1 + arguments.ai + guests_of(arguments))         # The game makes room for three unless it is told otherwise
        _, port = cockpit.host(arguments.game_name, password, arguments.ai, options or None, max_teams=seats if seats > 3 and "MaxTeams" not in options else None)
        say(f"The match is open on port {port}. {session.invitation(port, bool(password))}")
    elif arguments.join:
        entered.append("joined")
        cockpit.join(arguments.join, password)
    elif phase not in ("lobby", "playing"):
        raise Misuse("The game client is not in a match. Use --host to open one, or --join ADDRESS.")
    else:
        cockpit.watch()


def picture_of(arguments: argparse.Namespace) -> tuple[int, int] | None:
    if not arguments.picture:
        return None
    width, _, height = arguments.picture.lower().partition("x")
    if not (width.isdigit() and height.isdigit() and 200 <= int(width) <= 2048 and 200 <= int(height) <= 2048):
        raise Misuse("--picture is a width and a height in pixels, from 200 to 2048, for example 1092x546.")
    return int(width), int(height)


def orders_of(arguments: argparse.Namespace) -> dict[str, Any]:
    """The standing orders of the command line, checked before a match is entered. Names of teams and cities are only known in the match."""
    orders: dict[str, Any] = {}
    for pair in arguments.order:
        name, equals, value = pair.partition("=")
        if not equals:
            raise Misuse(f"--order {pair} is not NAME=VALUE.")
        orders[name.strip()] = value.strip()
    try:
        full = Doctrine().changed(orders).to_dict()
    except ToolFailure as error:
        raise Misuse(f"--order: {error.message}") from None
    return {name: full[name] for name in orders}


def own_words_of(arguments: argparse.Namespace) -> str:
    """The text that somebody has written for this player."""
    if not arguments.system_prompt:
        return ""
    try:
        return Path(arguments.system_prompt).expanduser().read_text(encoding="utf-8")
    except OSError as error:
        raise Misuse(f"--system-prompt {arguments.system_prompt}: {error.strerror or error}.") from None
    except ValueError:
        raise Misuse(f"--system-prompt {arguments.system_prompt} is not a text file in UTF-8.") from None


def known_of(arguments: argparse.Namespace) -> dict[str, str] | None:
    """What the others are, as far as somebody has said it. None if nobody has."""
    known: dict[str, str] = {}
    for pair in arguments.knows:
        name, equals, what = pair.partition("=")
        if not (equals and name.strip() and what.strip()):
            raise Misuse(f'--knows {pair} is not NAME=WHAT, such as "Vera=a language model like you".')
        known[name.strip()] = what.strip()
    return known or None


def take_seat(cockpit: Cockpit, arguments: argparse.Namespace, name: str, say: Callable[[str], None], voice: Voice | None = None) -> Status:
    """Takes the seat, says ready, and waits for the match to begin. Whoever sits in the lobby can talk with the player already."""
    client = cockpit.client
    guests = guests_of(arguments)
    waiting = guests > 0
    for remark in cockpit.take_seat(name, arguments.territory, arguments.alliance, ready=not waiting):
        say(remark)
    shown = ""
    while True:
        status = client.status()
        if status.phase == "playing":
            return status
        if status.phase not in ("lobby", "connecting"):
            raise DefconError(f"The match did not begin: {status.error or f'the phase is {status.phase}'}.")
        here = sum(1 for seat in status.other_humans if seat.ready) + len(status.spectators)
        lobby = session.describe_lobby(status)
        if lobby != shown:
            shown = lobby
            say((f"Waiting in the lobby for {guests} other {'person' if guests == 1 else 'people'}, {here} ready so far (--wait-for 0 begins without anybody):\n" if waiting
                 else "Waiting in the lobby until everybody is ready:\n") + lobby)
        if waiting and here >= guests:
            waiting = False
            client.ready(True)
        if voice and not voice.beside and (waiting or any(not seat.ready for seat in status.other_humans)):
            voice.step()                    # Nobody else must be waiting for us alone: the match would begin while the model still looks for its words
        time.sleep(0.5)


class Stopped(BaseException):
    """The system or the terminal asks this program to end. No `Exception`, so that nobody who keeps the match going after a mistake keeps it going after this."""


def _heed_signals() -> None:
    """Being told to end, by `kill` or by a window that is closed, must reach the `finally` that leaves the match and stops the game client."""
    def stop(number: int, _: Any) -> None:
        raise Stopped(signal.Signals(number).name)

    for name in ("SIGTERM", "SIGHUP", "SIGBREAK"):      # The last one is what Windows makes of a closed console
        if hasattr(signal, name) and signal.getsignal(getattr(signal, name)) is not signal.SIG_IGN:      # Whoever starts us with `nohup` wants us to go on
            try:
                signal.signal(getattr(signal, name), stop)
            except ValueError:                          # Not in the main thread: somebody else is in charge
                return


def main(words: Sequence[str] | None = None) -> int:
    launcher.take_every_letter()
    arguments = build_parser().parse_args(words)
    if arguments.replay:
        try:
            if journals.tell(Path(arguments.replay).expanduser(), sys.stdout):
                return 0
            print(f"{arguments.replay}: there is no match in it.", file=sys.stderr)
        except (OSError, UnicodeDecodeError) as error:
            print(f"{arguments.replay}: {why_not(error)}.", file=sys.stderr)
        return 1

    def say(text: str) -> None:
        if not arguments.quiet:
            print(keys.redact(launcher.as_typed(text), secrets), file=sys.stderr, flush=True)

    def complain(text: str) -> None:
        """What went wrong. A server may have repeated the key in its answer."""
        print(keys.redact(f"defcon-player: {launcher.as_typed(text)}", secrets), file=sys.stderr)

    cockpit: Cockpit | None = None
    voice: Voice | None = None
    journal: journals.Journal | None = None
    memory: Memory | None = None
    secrets: list[Secret | None] = []
    entered: list[str] = []
    _heed_signals()
    try:
        if arguments.host and arguments.join:
            raise Misuse("--host and --join exclude each other.")
        eyes = (arguments.eyes or "").strip().lower()
        if eyes not in ("", "off", "no") and not eyes.isdigit():
            raise Misuse("--eyes is a number (a picture with every so many reports) or off.")
        model, secrets = make_model(arguments)
        budget = make_budget(arguments, model)
        name = arguments.name or ("Claude" if model is not None and model.provider == "anthropic" else "Autopilot" if model is None else model.name.split("/")[-1].split(":")[0][:20])
        if model is not None and not arguments.no_check:
            get_ready(model, say)
        profile, why = profile_of(arguments.profile, model)
        if profile == "commander" and not hasattr(model, "ask"):
            raise Misuse("--profile commander needs a model that answers one question at a time. A transcript cannot do that.")
        staff = profile == "full" and model is not None and model.provider != "replay" and not arguments.no_staff
        orders = orders_of(arguments)
        if orders and profile != "commander" and not staff:
            raise Misuse("--order is for a staff or for --profile commander. With --no-staff the model gives every order itself.")
        if profile == "commander":
            say(f"{model.name if model else 'The model'} plays as the commander: it gives standing orders, and the built-in rules carry them out second by second. (--profile full gives it all tools instead.)")
        elif why:
            say(f"{model.name if model else 'The model'} plays with all tools. That may be too much here: {why.rstrip('.')}. (--profile commander lets it give standing orders instead.)")

        settings = Settings(name=name, personality=arguments.personality, chat=not arguments.no_chat, speed=arguments.speed, think_speed=think_speed_of(arguments),
                            eyes_every=int(eyes) if eyes.isdigit() else 0 if eyes else 1 if profile == "commander" else 4,
                            turn_timeout=arguments.turn_timeout or (600.0 if getattr(model, "at_home", False) else 120.0),
                            context_limit=limit_of(arguments.context_limit, model), hands_over=hasattr(model, "ask"), orders=orders, picture=picture_of(arguments),
                            staff=staff, knows=None if arguments.riddle else known_of(arguments), own=own_words_of(arguments),
                            refresh=refresh_of(arguments.refresh, profile, limit_of(arguments.context_limit, model)), keep=max(0, arguments.keep), sliding=arguments.sliding)
        folder = folder_of(arguments)
        cockpit = Cockpit(arguments.api, may_start=not arguments.no_start, player=name, program="defcon-player", fierceness=arguments.fierceness)
        voice = make_voice(arguments, model, cockpit, budget, settings)
        enter(cockpit, arguments, say, entered)
        begin_to_talk(voice, model, arguments, name, say)
        take_seat(cockpit, arguments, name, say, voice)

        memory = memory_of(arguments, name, model, secrets)
        if memory:
            with cockpit.lock:
                cockpit.board.refresh()
                remembers = memory.enter(cockpit.board, arguments.fresh)
        journal = journals.Journal(folder, name, secrets, None if arguments.quiet else sys.stderr, arguments.keep_pictures, memory)
        journal.write("start", name=name, provider=model.provider if model else "autopilot", model=model.name if model else "the built-in rules", profile=profile if model else "",
                      personality=arguments.personality, picture=arguments.picture or "", speed=arguments.speed, think_speed=think_speed_of(arguments), budget=budget.line().split("budget: ")[-1] if budget.max_cost or budget.max_tokens else "",
                      version=__version__)
        if memory:
            journal.write("memory", cockpit.board.time, cockpit.board.state.defcon, text=remembers)
        player = (Commander(cockpit, model, budget, journal, settings, voice, looks=looks_of(arguments.look, model)) if profile == "commander"
                  else Player(cockpit, model, budget, journal, settings, voice))
        status = player.play()
        if player.too_small and status.phase == "playing":
            journal.write("switch", cockpit.board.time, cockpit.board.state.defcon, to="model", why=f"{player.too_small} The model goes on as the commander, with short reports.")
            settings.hands_over = False
            status = Commander(cockpit, model, budget, journal, settings, voice, looks=looks_of(arguments.look, model)).play()
        if journal.log_path:
            say(f"The log is {journal.log_path}, the transcript {journal.transcript_path}.")
        if status.phase != "finished":
            print(f"defcon-player: the match ended before its time: {status.error or 'the host has left, or the connection to him was lost'}.", file=sys.stderr)
            return 1
        mine = next((seat for seat in status.teams if seat.kind == "me"), None)
        print(f"{name} {'won' if mine and status.winner == mine.id else 'played'}: " + ", ".join(f"{seat.name} {seat.score:g}" for seat in sorted(status.teams, key=lambda seat: -seat.score))
              + f". {budget.line()}", flush=True)
        return 0
    except Misuse as error:
        complain(str(error))
        return 2
    except ValueError as error:
        complain(str(error))
        return 2
    except ModelFailure as failure:
        complain(failure.message)
        return 1
    except DefconError as error:
        if journal:
            journal.write("end", text=f"The match is over for us: {error.message}")
        complain(error.message)
        return 3 if isinstance(error, NotReachable) else 1
    except (KeyboardInterrupt, Stopped) as stop:
        if journal:
            journal.write("end", text="The program was told to stop.")
        print("\ndefcon-player: leaving the match." if entered else "\ndefcon-player: stopped. The match goes on without us.", file=sys.stderr)
        return 143 if isinstance(stop, Stopped) else 130
    finally:
        if voice:
            voice.stop()
        if journal:
            journal.close()
        if memory:
            memory.close()
        if cockpit:
            try:
                if entered:
                    cockpit.leave()
            except DefconError:
                pass
            cockpit.close()


if __name__ == "__main__":
    sys.exit(main())
