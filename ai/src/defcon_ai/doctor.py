"""The `defcon doctor` command: looks at this computer and says what works, what does not, and what to do about it.

    defcon doctor               everything, including a short start of the game client
    defcon doctor --no-start    without starting anything
    defcon doctor --mcp         the entry for the configuration of Claude Desktop or another MCP client, with full paths

It changes nothing, shows no key, and asks nobody but this computer: the programs of the game, and the usual ports of model servers
(hearth, Ollama, LM Studio, llama.cpp, vLLM) on localhost.
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import shutil
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from . import __version__, launcher
from .client import PROTOCOL, GameClient
from .errors import DefconError

Mark = Literal["ok", "bad", "note"]
LOCAL_SERVERS = (("hearth", "http://127.0.0.1:8811/v1"), ("Ollama", "http://localhost:11434/v1"), ("LM Studio", "http://localhost:1234/v1"),
                 ("llama.cpp", "http://localhost:8080/v1"), ("vLLM", "http://localhost:8000/v1"))
KEYS = (("Anthropic", "ANTHROPIC_API_KEY"), ("OpenAI", "OPENAI_API_KEY"), ("OpenRouter", "OPENROUTER_API_KEY"), ("Google", "GEMINI_API_KEY"), ("xAI", "XAI_API_KEY"), ("Mistral", "MISTRAL_API_KEY"),
        ("DeepSeek", "DEEPSEEK_API_KEY"), ("Groq", "GROQ_API_KEY"))


@dataclass
class Finding:
    """One thing that was looked at. `mark`: ok, bad (something will not work), or note (good to know)."""

    mark: Mark
    what: str
    advice: str = ""
    data: dict[str, Any] = field(default_factory=dict)


def _installed(package: str) -> str | None:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def how_to_install(extra: str) -> str:
    """What to type to get an optional part ("mcp", "anthropic", "all"), for where this package lives: the folder `ai` of the Windows package,
    `tools/ai` of the source tree, or elsewhere.

    Never by a name alone: there is no package of our name on PyPI, so that advice fails, and whoever took the name there would have his own
    code installed by everybody who follows it. Always the folder. `pip` is often no command on Windows, so it is called through the Python that runs us."""
    here = Path(__file__).resolve().parents[2]                   # The folder with pyproject.toml, if we are installed from our source
    python = f"py -{sys.version_info[0]}.{sys.version_info[1]}" if os.name == "nt" else "python3" if not shutil.which("python") else "python"
    if os.name == "nt" and (here / "install.bat").is_file():
        return f'Start "{here / "install.bat"}" again: it installs every part that this Python can run.'
    if not (here / "pyproject.toml").is_file():
        return f'{python} -m pip install "FOLDER[{extra}]", where FOLDER is the folder ai that came with the game (tools/ai in its source tree)'
    try:
        shown = str(here.relative_to(Path.cwd()))
    except ValueError:
        shown = str(here)
    return f'{python} -m pip install -e "{shown}[{extra}]"'


_how_to_install = how_to_install


def python_and_packages() -> list[Finding]:
    found = []
    version = sys.version_info
    text = f"Python {platform.python_version()} on {platform.system()} {platform.release()}"
    if version < (3, 10):
        return [Finding("bad", text, "defcon-ai needs Python 3.10 or later, from python.org.")]
    found.append(Finding("ok", text))
    mcp = _installed("mcp")
    if version < (3, 11):
        found.append(Finding("note", "defcon-mcp needs Python 3.11 or later, so it is not available here. The other commands are."))
    elif mcp is None:
        found.append(Finding("note", "The MCP SDK is not installed, so defcon-mcp will not start.", f"For Claude Desktop, Claude Code and other MCP clients: {_how_to_install('mcp')}"))
    elif not mcp.startswith("2."):
        found.append(Finding("bad", f"The MCP SDK is version {mcp}, defcon-mcp needs version 2.", _how_to_install("mcp")))
    else:
        found.append(Finding("ok", f"MCP SDK {mcp}: defcon-mcp can run"))
    anthropic = _installed("anthropic")
    if anthropic is None:
        found.append(Finding("note", "Anthropic's SDK is not installed. It is only needed to let Claude play with a key.", _how_to_install("anthropic")))
    else:
        found.append(Finding("ok", f"Anthropic SDK {anthropic}: defcon-player can ask Claude"))
    return found


def _named(command: list[str]) -> str:
    return f"{command[-1]} (through {command[0]})" if len(command) > 1 else command[0]


def game_clients(start: bool = True) -> list[Finding]:
    """Where the two game clients are, and whether they start and answer."""
    found = []
    program: list[str] | None = None
    try:
        program = launcher.find_program()
        found.append(Finding("ok", f"The headless game client: {_named(program)}", data={"program": list(program)}))
    except DefconError as error:
        found.append(Finding("bad", f"No headless game client: {error.message}",
                             "It is defcon-headless.exe in the folder of the game. Start the commands from that folder, or set DEFCON_HEADLESS to its full path."))
    try:
        game = launcher.find_game()
    except DefconError as error:
        game = None
        found.append(Finding("bad", f"The game itself: {error.message}"))
    else:
        if game:
            found.append(Finding("ok", f"The game itself, which can draw pictures for models that see: {_named(game)}", data={"game": game}))
        else:
            found.append(Finding("note", "The game itself (Defcon.exe) was not found, so models get the map as text instead of pictures.",
                                 "It is found next to the headless client, or set DEFCON_GAME to its full path."))
    data = os.environ.get("DEFCON_DATA") or (launcher.data_near((program or game or [""])[-1]) if program or game else None)
    if program or game:
        if data and (Path(data) / "data").is_dir():
            found.append(Finding("ok", f"The folder of the game, with its data: {data}", data={"folder": data}))
        else:
            found.append(Finding("bad", "The data folder of the game was not found near its programs.", "Set DEFCON_DATA to the folder that has the folder \"data\" in it."))
    if start and program:
        found.append(_try(False))
    if start and game:
        found.append(_try(True))
    return found


def _try(eyes: bool) -> Finding:
    """Starts a client, asks it who it is, and stops it."""
    name = "The game itself" if eyes else "The headless client"
    began = time.monotonic()
    try:
        info = launcher.start(name="Doctor", eyes=eyes, timeout=40.0)
    except DefconError as error:
        return Finding("bad", f"{name} does not start: {error.message}",
                       "On Windows, look whether the firewall or the virus scanner asked about it. The log that the message names says more.")
    try:
        with GameClient(port=info.port, name="doctor", timeout=10.0, token=os.environ.get("DEFCON_API_TOKEN")) as client:
            hello, status = client.server, client.status()
        took = time.monotonic() - began
        said = f"{name} starts in {took:.1f} s and answers: {hello.game if hello else '?'} {hello.version if hello else '?'}, agent API version {hello.protocol if hello else '?'}"
        if hello is None or hello.protocol != PROTOCOL:
            return Finding("bad", said, f"This package speaks version {PROTOCOL} of the agent API. Take the folder \"ai\" from the same package as the game.")
        if eyes and not status.can_see:
            return Finding("note", f"{said}. It cannot draw on this computer, so models get the map as text.",
                           "It needs a display and OpenGL. On a server without a screen that is as it should be.")
        return Finding("ok", said + (". It can take pictures" if eyes else ""), data={"seconds": round(took, 2), "version": hello.version, "protocol": hello.protocol})
    except DefconError as error:
        return Finding("bad", f"{name} starts, but does not answer: {error.message}", f"Its log is {info.log}.")
    finally:
        launcher.stop(info)


def running_clients() -> list[Finding]:
    """The game clients that were started here, with who plays in each, and who answers at the usual port: that is the one that every command talks
    to which is not told otherwise."""
    found, ours = [], set()
    for info in launcher.running():
        ours.add(info.port)
        try:
            with GameClient(port=info.port, name="doctor", timeout=5.0, connect_timeout=1.0, token=os.environ.get("DEFCON_API_TOKEN")) as client:
                phase = client.status().phase
        except DefconError:
            phase = "does not answer"
        plays = launcher.sitter(info.port)
        found.append(Finding("note", f"A game client is running on port {info.port} (process {info.pid}): {phase}" + (f". {plays} plays in it" if plays else ""),
                             "Stop it with: defcon client stop --all" if phase == "idle" and not plays else ""))
    if launcher.DEFAULT_PORT not in ours:
        usual = launcher.whose()
        if usual:
            found.append(Finding("note", usual))
    return found


def network() -> list[Finding]:
    addresses = launcher.own_addresses()
    if not addresses:
        return [Finding("note", "This computer has no network address that others could use. Matches against the computer work all the same.")]
    return [Finding("ok", "Friends can reach this computer at " + ", ".join(f"{address} ({what})" for address, what in addresses) + ". Matches use UDP port 5010",
                    data={"addresses": [address for address, _ in addresses]})]


def models_at(base_url: str, timeout: float = 1.0) -> list[str] | None:
    """The models that an OpenAI-style server lists. None if nothing answers there."""
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{base_url}/models", headers={"Accept": "application/json", "User-Agent": "defcon-ai"}), timeout=timeout) as answer:  # noqa: S310
            listed = json.loads(answer.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    entries = listed.get("data") if isinstance(listed, dict) else None
    return [str(entry.get("id")) for entry in entries or [] if isinstance(entry, dict) and entry.get("id")]


def is_healthy(base_url: str, timeout: float = 1.0) -> bool:
    """Whether a server of the llama.cpp kind says that it is up. It may not list its models before the first one is loaded."""
    try:
        with urllib.request.urlopen(urllib.request.Request(base_url.removesuffix("/v1") + "/health", headers={"User-Agent": "defcon-ai"}), timeout=timeout) as answer:  # noqa: S310
            return bool(json.loads(answer.read().decode("utf-8")).get("status") == "ok")
    except (urllib.error.URLError, OSError, ValueError, AttributeError):
        return False


def model_servers() -> list[Finding]:
    """Model servers on this computer, and which keys the environment has. Never the keys themselves."""
    found = []
    for name, url in LOCAL_SERVERS:
        models = models_at(url)
        if models is None and name == "hearth" and is_healthy(url):
            models = ["local"]                                  # hearth and the server that comes with it call their model so
        if models is None:
            continue
        if models:
            more = f" and {len(models) - 6} more" if len(models) > 6 else ""
            found.append(Finding("ok", f"{name} answers at {url} with {', '.join(models[:6])}{more}", data={"server": name, "base_url": url, "models": models}))
        else:
            found.append(Finding("note", f"{name} answers at {url}, but it has no model yet.", "Load one that can call tools, and one that can see if you want it to get pictures."))
    if not found:
        found.append(Finding("note", "No model server answers on this computer (hearth, Ollama, LM Studio, llama.cpp, vLLM).",
                             "Only needed for a model of your own: start one, then pass its address with --base-url."))
    for maker, variable in KEYS:
        if os.environ.get(variable, "").strip():
            found.append(Finding("ok", f"A key for {maker} is in the environment ({variable})"))
    return found


def examine(start: bool = True) -> list[Finding]:
    """Everything, in the order in which it matters."""
    found = python_and_packages()
    if found[0].mark == "bad":
        return found
    return [*found, *game_clients(start), *running_clients(), *network(), *model_servers()]


def suggestions(findings: list[Finding]) -> list[str]:
    """Commands that will work on this computer as it is: a remark, then what to type, one command to a line.

    They are spelled as this computer needs them (`launcher.typed`): in the folder of the game the Command Prompt of Windows takes the bare word
    `defcon` for Defcon.exe and starts the game. And no `&&` and no remark behind a command: PowerShell 5.1 knows neither."""
    said = " ".join(finding.what for finding in findings)
    if not any(finding.mark == "ok" and finding.what.startswith("The headless game client") for finding in findings) \
            and not any(finding.mark == "ok" and finding.what.startswith("The game itself") for finding in findings):
        return []
    defcon, player = launcher.typed("defcon"), launcher.typed("defcon-player")
    lines = ["Watch the built-in rules play a match:", f"    {defcon} client start", f"    {defcon} host --ai 2 --territory europe --ready", f"    {defcon} autopilot",
             "Command them from a second window while they play:", f"    {defcon} orders --words", f"    {defcon} orders release=hold dead_hand=armed"]
    for finding in findings:
        if finding.data.get("models"):
            lines += [f'{finding.data["server"]} plays, a model on this computer:',
                      f'    {player} --host --ai 2 --provider openai --base-url {finding.data["base_url"]} --model {finding.data["models"][0]}']
    claude = "Anthropic SDK" in said and "A key for Anthropic" in said
    if claude:
        lines += ["Claude plays, with your key:", f"    {player} --host --ai 2 --territory europe"]
    guests = ["claude"] * claude + [f'{finding.data["models"][0]}@{finding.data["base_url"]}' for finding in findings if finding.data.get("models")]
    if guests:
        lines += [f"You against {'them' if len(guests) > 1 else 'it'}, and you can talk with {'all of them' if len(guests) > 1 else 'it'} in the chat of the game meanwhile:",
                  f"    {launcher.typed('defcon-table')} {' '.join(guests)}"]
    if "defcon-mcp can run" in said:
        lines += ["The entry for Claude Desktop, Claude Code or another MCP client:", f"    {defcon} doctor --mcp"]
    return lines


def mcp_config() -> dict[str, Any]:
    """The entry for an MCP client's configuration. Desktop programs do not know the shell's PATH, so everything is a full path."""
    # On Windows `which` also finds a defcon-mcp.bat in the current folder, as ".\\defcon-mcp.BAT": no full path, and nothing a desktop program can start
    script = None if os.name == "nt" else shutil.which("defcon-mcp")
    entry: dict[str, Any] = {"command": script} if script else {"command": sys.executable, "args": ["-m", "defcon_ai.mcp_server"]}
    environment: dict[str, str] = {}
    try:
        game = launcher.find_game()
    except DefconError:
        game = None
    if game and len(game) == 1:
        environment["DEFCON_GAME"] = game[0]
    try:
        program = launcher.find_program()
        # DEFCON_HEADLESS says "always the client without pictures" to the launcher: with it in the entry, `look` gave no pictures in Claude Desktop.
        # The launcher finds that client next to the game by itself, so it is only named where there is no game that can draw
        if len(program) == 1 and "DEFCON_GAME" not in environment:      # Through Wine, the launcher finds it again by itself
            environment["DEFCON_HEADLESS"] = program[0]
        data = os.environ.get("DEFCON_DATA") or launcher.data_near(program[-1])
        if data:
            environment["DEFCON_DATA"] = data
    except DefconError:
        pass
    if environment:
        entry["env"] = environment
    return {"mcpServers": {"defcon": entry}}


def report(findings: list[Finding]) -> str:
    """The findings as text."""
    signs = {"ok": " ok ", "bad": " !! ", "note": " -- "}
    lines = [f"defcon-ai {__version__}", ""]
    for finding in findings:
        lines.append(f"{signs[finding.mark]} {finding.what}")
        if finding.advice:
            lines.append(f"      {finding.advice}")
    bad = sum(1 for finding in findings if finding.mark == "bad")
    lines += ["", "Everything that was looked at works." if not bad else f"{bad} thing{'s' if bad != 1 else ''} will not work as it is, see the lines with !! above."]
    can = suggestions(findings)
    if can:
        lines += ["", "What you can do now:", *(f"  {line}" for line in can)]
    return "\n".join(lines)


def main(words: list[str] | None = None) -> int:
    """`python -m defcon_ai.doctor`, for when the command `defcon` itself is what does not work."""
    words = sys.argv[1:] if words is None else words
    if "--mcp" in words:
        print(json.dumps(mcp_config(), indent=2))
        return 0
    findings = examine(start="--no-start" not in words)
    if "--json" in words:
        print(json.dumps([{"mark": finding.mark, "what": finding.what, "advice": finding.advice, **finding.data} for finding in findings]))
    else:
        print(report(findings))
    return 1 if any(finding.mark == "bad" for finding in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
