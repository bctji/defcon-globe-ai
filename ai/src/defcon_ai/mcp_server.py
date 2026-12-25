"""The `defcon-mcp` command: DEFCON as a handful of tools for any MCP client, such as Claude Desktop or Claude Code.

    defcon-mcp                      talks over standard input and output, the way MCP clients start their servers
    defcon-mcp --http 8765          streamable HTTP at http://127.0.0.1:8765/mcp, for clients that connect by URL

It finds the game client through --api or DEFCON_API or at the usual port, and starts a headless one itself if there is none. So one
can say "join my friend's match at 100.64.0.7 and play" and need nothing else. Nothing but the protocol goes to standard output.

The tools are the methods of `Toolbox` and of `MatchTools` below, described by their own annotations (see tooling.py).
"""

from __future__ import annotations

import argparse
import dataclasses
import hmac
import logging
import os
import sys
from typing import TYPE_CHECKING, Annotated, Any, Literal, Sequence

from . import __version__, guide, session
from .client import parse_address
from .cockpit import GAME_TOOLS, LOOKING, MODES, Cockpit, Mode
from .errors import ApiError, DefconError, NotReachable
from .launcher import LaunchFailure
from .models import EVENT_NAMES, SPEEDS, Status
from .pace import Pace
from .report import clock
from .tooling import Doc, Outcome, Tool, ToolFailure, tools_of

if TYPE_CHECKING:
    from mcp.server.lowlevel import Server

log = logging.getLogger("defcon-mcp")

URGENT = ("launch", "defcon", "chat", "city_hit", "lost", "vote", "victory_timer", "finished")
LONGEST_WAIT = 25.0                 # Real seconds: MCP clients give up on a tool that takes a minute
TOKEN_VARIABLE = "DEFCON_MCP_TOKEN"

INSTRUCTIONS = """\
DEFCON is the 2006 strategy game about nuclear war, played here on a globe. You take a seat like a human player: you see only what your \
radar sees, and your orders are a player's orders. A match with other people in it runs in real time and does not wait for you. Against \
computer players only, it stands still while you think, and time passes when you call wait().

1. Get into a match with host_match or join_match, choose your seat with lobby, and say lobby(ready=true).
2. Then loop: wait() lets time pass and tells what is new. Decide. Act with place, order, strike, diplomacy and chat. Call wait() again.

The first report of a match explains the short names (u57 your unit, f2 your fleet, e210 an enemy unit, c31 a city, t0 a team). Read the \
resources defcon://rules and defcon://strategy before your first match. While you think, reflexes look after your units (see autopilot)."""

PLAY = """\
Play a match of DEFCON with the defcon tools, to win.

{start}
{seat}Then say lobby(ready=true), and call wait() until the match begins.

Before the first move, read the resources defcon://rules and defcon://strategy. Then play in a loop: wait() tells you what is new, you decide \
and give orders, and you call wait() again. If other people play, the match does not stop while you think, so keep your turns short. Place \
everything in the first minutes, scout and fight at sea when DEFCON 3 comes, and have a plan for the moment DEFCON 1 arrives.

{style}Tell me in one or two sentences what you intend whenever your plan changes, and go on playing until the match is over. \
Then tell me how it went."""

EXPLAIN = """\
Explain the situation of my DEFCON match to me, as a staff officer would brief a commander who has just come into the room.

Call situation(full=true){look}. Then tell me, in plain words and with the names of places rather than coordinates: where we stand \
(time, DEFCON, score), what threatens us right now and how long we have, what our own forces are doing, what the enemy seems to be up \
to, and what you would do in the next few minutes and why. {audience}Do not give any orders."""


class MatchTools:
    """What an MCP client needs besides the toolbox: getting into a match, letting time pass, and who plays in the meantime."""

    def __init__(self, cockpit: Cockpit, player: str | None = None) -> None:
        self.cockpit = cockpit
        self.player = player
        self._seen: int | None = None           # Number of the last event that `wait` has reported
        self._briefed = False                   # Whether the model has had the full report of this match
        self.pace = Pace(cockpit)

    def _new_match(self) -> None:
        self._seen, self._briefed = None, False
        self.pace = Pace(self.cockpit)
        self.cockpit.take_notes()

    def ordering(self, tool: Tool) -> Tool:
        """The same tool, for a match that stands still while the model thinks: the game takes orders only while it runs."""

        def call(**arguments: Any) -> Outcome:
            self.pace.act()
            try:
                return tool.function(**arguments)
            finally:
                if self.pace.still:
                    self.pace.think()

        return dataclasses.replace(tool, function=call)

    def _lobby_text(self, status: Status, remarks: Sequence[str] = ()) -> str:
        return "\n".join(["In the lobby:", session.describe_lobby(status), *remarks,
                          "The match starts when every player is ready. Say lobby(ready=true) when all are there, then call wait()."])

    def host_match(
        self,
        computer_players: Annotated[int, Doc("How many computer opponents to add", 0, 5)] = 1,
        territory: Annotated[str | None, Doc("The territory you want: north_america, south_america, europe, russia, south_asia or africa")] = None,
        player_name: Annotated[str | None, Doc("Your name in the match")] = None,
        match_name: Annotated[str | None, Doc("Name of the match, as other players see it in their list")] = None,
        password: Annotated[str | None, Doc("Only if the match shall be private: others need it to join")] = None,
    ) -> Outcome:
        """Opens a new match on this computer and takes a seat in it. Starts a game client in the background if none is running.

        The answer has the addresses at which friends can join. Nothing happens until every player is ready: say lobby(ready=true) when all are
        there, then call wait().
        """
        try:
            _, port = self.cockpit.host(match_name, password, computer_players, {"SlowestSpeed": 0} if computer_players else None)     # May be paused
        except ApiError as error:
            raise ToolFailure("You are in a match already. Use leave_match first, or go on playing." if error.code == "wrong_phase" else error.message) from None
        self._new_match()
        remarks = self.cockpit.take_seat(player_name or self.player, [territory] if territory else ())
        return Outcome(f"You host a match on port {port}. {session.invitation(port, bool(password))}\n" + self._lobby_text(self.cockpit.client.status(), remarks))

    def join_match(
        self,
        address: Annotated[str | None, Doc('Where the match is: an address or host name, with ":port" behind it if the port is not 5010, for example '
                                           '"100.64.0.7" or "bo-laptop:5011". Without it: list the matches on the local network')] = None,
        password: Annotated[str | None, Doc("If the match has one")] = None,
        player_name: Annotated[str | None, Doc("Your name in the match")] = None,
        territory: Annotated[str | None, Doc("The territory you want: north_america, south_america, europe, russia, south_asia or africa")] = None,
    ) -> Outcome:
        """Joins a match that somebody else hosts and takes a seat in it. Starts a game client in the background if none is running.

        Works over a local network, Tailscale, WireGuard or the internet, by address or host name. Afterwards: lobby(ready=true), then wait().
        """
        cockpit = self.cockpit
        if not address:
            games = cockpit.client.find_games(2.0)
            if not games:
                return Outcome("No match answers on the local network. Ask the host for the address, and for the port if it is not 5010.")
            lines = [f'  "{game.name}" at {game.host}:{game.port}, {game.teams} of {game.max_teams} players, '
                     f'{"running" if game.in_progress else "in the lobby"}{", with password" if game.password else ""}' for game in games]
            return Outcome("\n".join(["Matches on the local network:", *lines, "Join one with join_match(address=...)."]))
        try:
            status = cockpit.join(address, password)
        except ApiError as error:
            raise ToolFailure("You are in a match already. Use leave_match first, or go on playing." if error.code == "wrong_phase" else error.message) from None
        self._new_match()
        remarks = cockpit.take_seat(player_name or self.player, [territory] if territory else ())
        if status.phase == "playing":
            return Outcome("You joined a match that is running already. Call situation(full=true) to see where you stand.")
        return Outcome(f"You joined the match at {address}.\n" + self._lobby_text(cockpit.client.status(), remarks))

    def lobby(
        self,
        ready: Annotated[bool | None, Doc("true: you are ready to start. false: take it back")] = None,
        territory: Annotated[str | None, Doc("The territory you want: north_america, south_america, europe, russia, south_asia or africa")] = None,
        player_name: Annotated[str | None, Doc("Your name in the match")] = None,
        alliance: Annotated[int | None, Doc("Players with the same number are allies", 0, 5)] = None,
    ) -> Outcome:
        """Shows who is in the lobby and what they chose, and changes your own seat: territory, name, alliance, ready or not.

        Only before the match. The match starts when every player is ready.
        """
        cockpit = self.cockpit
        status = cockpit.client.status()
        if status.phase == "playing":
            return Outcome(f"The match is running: {clock(status.time)}, DEFCON {status.defcon}. Nothing can be changed in the lobby any more. Call wait() or situation().")
        if status.phase != "lobby":
            raise ToolFailure("You are not in a match. Use host_match or join_match first." if status.phase == "idle" else f"Not possible now, the phase is {status.phase}.")
        remarks = cockpit.take_seat(player_name, [territory] if territory else (), alliance, ready)
        return Outcome(self._lobby_text(cockpit.client.status(), remarks))

    def leave_match(self) -> Outcome:
        """Leaves the match for good. If you are the host, the match ends for everybody."""
        if self.cockpit.client.status().phase == "idle":
            return Outcome("You are not in a match.")
        self.cockpit.leave()
        self._new_match()
        return Outcome("You left the match.")

    def wait(
        self,
        seconds: Annotated[float, Doc("Game seconds to let pass at most", 1, 3600)] = 120,
        until: Annotated[list[Literal[EVENT_NAMES]] | None, Doc(f"Come back at once when one of these happens. Without it: {', '.join(URGENT)}")] = None,  # type: ignore[valid-type]
    ) -> Outcome:
        """Lets time pass, and reports what is new. Comes back when something happens that needs you, or when the game seconds are over.

        Call it whenever you have nothing more to do right now: this is how the match moves on for you. Against computer players only, it is the
        only time that passes at all, because the match stands still while you think. It never takes longer than 25 real seconds.
        If nothing happened by then it says so, and you simply call it again. In the lobby it waits for the match to start.
        """
        cockpit = self.cockpit
        status = cockpit.client.status()
        if status.phase == "idle":
            raise ToolFailure("You are not in a match. Use host_match or join_match first.")
        if status.phase in ("lobby", "connecting"):
            cockpit.client.wait(until=["phase"], timeout_real=LONGEST_WAIT)
            status = cockpit.client.status()
            if status.phase != "playing":
                return Outcome("The match has not started yet.\n" + self._lobby_text(status) if status.phase == "lobby" else f"The phase is {status.phase}.")
        reason = ""
        self.pace.go()
        if status.phase == "playing" and self._briefed:
            waited = self._wait(seconds, list(until or URGENT))
            self._seen = waited.last
            reason = {"time": f"{seconds:g} game seconds have passed.", "timeout": "Nothing that needs you has happened in 25 real seconds, the match goes on.",
                      "phase": "The match has entered another phase."}.get(waited.reason, "Something has happened.")
        if cockpit.mode != "full":
            self.pace.think()
        with cockpit.lock:
            first, self._briefed = not self._briefed, True
            report = cockpit.toolbox.situation(full=first).text
            done = cockpit.take_notes()
            over = cockpit.board.status.phase == "finished"
        parts = ["The match has begun." if first and not over else reason, report]
        if done:
            parts.append("Done for you meanwhile:\n" + "\n".join(f"  {text}" for text in done[-12:]))
        if over:
            parts.append("The match is over. leave_match takes you out of it.")
        return Outcome("\n\n".join(part for part in parts if part))

    def _wait(self, seconds: float, until: list[str]) -> Any:
        client = self.cockpit.client
        try:
            return client.wait(seconds, until, LONGEST_WAIT, self._seen)
        except ApiError as error:
            if error.code != "bad_params" or self._seen is None:
                raise
            return client.wait(seconds, until, LONGEST_WAIT)        # A game from before `since`

    def set_speed(self, speed: Annotated[int, Doc("0 paused, 1, 5, 10 or 20", 0, 20)]) -> Outcome:
        """Asks for a game speed. The match runs at the slowest speed that any human or program asks for.

        Against computer players only, this is the speed while you wait(): the match stands still while you think. Ask for a slower one when things
        happen faster than you can answer them, and for a faster one when nothing happens. If humans play, the speed is theirs to choose.
        """
        if not self.pace.still:
            with self.cockpit.lock:
                return self.cockpit.toolbox.set_speed(speed)
        if speed not in SPEEDS[1:]:
            raise ToolFailure("The match stands still already while you think." if speed == 0 else f"The speed can be 1, 5, 10 or 20, not {speed}.")
        self.pace.usual = speed
        return Outcome(f"The match will run at {speed}x whenever you wait(). It stands still while you think.")

    def autopilot(
        self,
        mode: Annotated[Literal["reflexes", "full", "off"], Doc("; ".join(f"{name}: {text}" for name, text in MODES.items()))],
        fierceness: Annotated[float | None, Doc("Only for full: 0 waits to be attacked, 1 strikes as soon as it may", 0, 1)] = None,
    ) -> Outcome:
        """Chooses what happens by itself while you think or are away. At the start it is `reflexes`.

        Use `full` to hand the whole match to the built-in rules, for example when you have to stop playing. wait() tells you what was done for you.
        """
        cockpit = self.cockpit
        with cockpit.lock:
            cockpit.mode = mode
            if fierceness is not None:
                cockpit.fierceness = cockpit.autopilot.fierceness = fierceness      # Also for the autopilot of the next match
        if cockpit.client.status().phase in ("lobby", "playing"):
            cockpit.watch()
        if mode == "full":
            self.pace.go()                      # Nobody has to think any more
        return Outcome(f"From now on {MODES[mode]}.")


def all_tools(cockpit: Cockpit, player: str | None = None) -> list[Tool]:
    """The tools of the server, in the order in which a model should read them."""
    match_tools = MatchTools(cockpit, player)
    game = [tool if tool.name in LOOKING else match_tools.ordering(tool) for tool in cockpit.tools([name for name in GAME_TOOLS if name != "set_speed"])]
    return [*tools_of(match_tools, ["host_match", "join_match", "lobby", "wait"]), *game, *tools_of(match_tools, ["set_speed", "autopilot", "leave_match"])]


def build_server(cockpit: Cockpit, player: str | None = None) -> "Server[Any]":
    """An MCP server (the low-level one of the SDK, because the tools bring their own schemas and checks)."""
    import anyio
    import mcp.types as types
    from mcp import MCPError
    from mcp.server.lowlevel import Server

    tools = {tool.name: tool for tool in all_tools(cockpit, player)}
    listed = [types.Tool(name=tool.name, description=tool.description, input_schema=tool.schema,
                         annotations=types.ToolAnnotations(title=tool.name.replace("_", " ").capitalize(), read_only_hint=tool.read_only,
                                                           open_world_hint=tool.name in ("host_match", "join_match", "chat")))
              for tool in tools.values()]

    def text(words: str, failed: bool = False) -> types.CallToolResult:
        return types.CallToolResult(content=[types.TextContent(type="text", text=words)], is_error=failed)

    async def list_tools(context: Any, params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=listed)

    async def call_tool(context: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        tool = tools.get(params.name)
        if tool is None:
            return text(f"There is no tool {params.name}. Tools: {', '.join(tools)}.", failed=True)
        try:
            outcome = await anyio.to_thread.run_sync(tool.call, params.arguments or {}, abandon_on_cancel=True)
        except (NotReachable, LaunchFailure) as error:
            return text(f"{error.message} The game client is the program defcon-headless, or the game itself with its window. Set DEFCON_HEADLESS to where it is, "
                        "or start it and set DEFCON_API to its address.", failed=True)
        except DefconError as error:
            return text(error.message, failed=True)
        except Exception as error:  # noqa: BLE001 - the model should hear about it, and the person at the terminal too
            log.exception("Tool %s failed", params.name)
            return text(f"The tool failed, which is a mistake in defcon-mcp: {type(error).__name__}: {error}", failed=True)
        content: list[Any] = [types.TextContent(type="text", text=outcome.text)]
        content += [types.ImageContent(type="image", data=picture.data, mime_type=picture.media_type) for picture in outcome.pictures]
        return types.CallToolResult(content=content, is_error=False)

    resources = {
        "defcon://rules": ("rules", "The rules of DEFCON that matter to a player: the clock, the units, seeing, missiles, points.", guide.rules),
        "defcon://strategy": ("strategy", "How to play DEFCON well, and how to work with these tools.", guide.strategy),
        "defcon://situation": ("situation", "The full report of the match that is running, as the tool situation(full=true) gives it.", lambda: _situation(cockpit)),
    }

    async def list_resources(context: Any, params: Any) -> types.ListResourcesResult:
        return types.ListResourcesResult(resources=[types.Resource(name=name, uri=uri, description=about, mime_type="text/markdown" if name != "situation" else "text/plain")
                                                    for uri, (name, about, _) in resources.items()])

    async def read_resource(context: Any, params: types.ReadResourceRequestParams) -> types.ReadResourceResult:
        uri = str(params.uri)
        if uri not in resources:
            raise MCPError(types.INVALID_PARAMS, f"There is no resource {uri}. Resources: {', '.join(resources)}.")
        name, _, read = resources[uri]
        words = await anyio.to_thread.run_sync(read)
        return types.ReadResourceResult(contents=[types.TextResourceContents(uri=uri, mime_type="text/markdown" if name != "situation" else "text/plain", text=words)])

    prompts = [
        types.Prompt(name="play_match", title="Play a match", description="Host or join a match of DEFCON and play it to the end.", arguments=[
            types.PromptArgument(name="address", description="Join the match at this address. Without it, a new match against the computer is opened.", required=False),
            types.PromptArgument(name="territory", description="north_america, south_america, europe, russia, south_asia or africa", required=False),
            types.PromptArgument(name="style", description="How to play and talk, for example: a polite diplomat who betrays late", required=False)]),
        types.Prompt(name="explain_situation", title="Explain the situation", description="A briefing on the match that is running, in plain words. No orders are given.",
                     arguments=[types.PromptArgument(name="audience", description="Whom to explain it to, for example: somebody who has never played", required=False)]),
    ]

    async def list_prompts(context: Any, params: Any) -> types.ListPromptsResult:
        return types.ListPromptsResult(prompts=prompts)

    async def get_prompt(context: Any, params: types.GetPromptRequestParams) -> types.GetPromptResult:
        given = {name: value.strip() for name, value in (params.arguments or {}).items() if value and value.strip()}
        if params.name == "play_match":
            start = (f'Join the match at {given["address"]} with join_match.' if "address" in given
                     else "Open a match with host_match, against two computer players, and ask for speed 10 with set_speed once it runs.")
            seat = f'Take {given["territory"]} as your territory. ' if "territory" in given else ""
            style = f'Play and chat in this style: {given["style"]}. ' if "style" in given else "Use the chat now and then: it is a game, and the others enjoy an opponent who talks. "
            words = PLAY.format(start=start, seat=seat, style=style)
        elif params.name == "explain_situation":
            audience = f'Explain it for {given["audience"]}. ' if "audience" in given else ""
            words = EXPLAIN.format(look=", and look() if you can see pictures", audience=audience)
        else:
            raise MCPError(types.INVALID_PARAMS, f"There is no prompt {params.name}. Prompts: play_match, explain_situation.")
        return types.GetPromptResult(description=next(prompt.description for prompt in prompts if prompt.name == params.name),
                                     messages=[types.PromptMessage(role="user", content=types.TextContent(type="text", text=words))])

    return Server("defcon", version=__version__, title="DEFCON", description="Play the strategy game DEFCON: host or join matches, command your forces, talk to the others.",
                  instructions=INSTRUCTIONS, on_list_tools=list_tools, on_call_tool=call_tool, on_list_resources=list_resources, on_read_resource=read_resource,
                  on_list_prompts=list_prompts, on_get_prompt=get_prompt)


def _situation(cockpit: Cockpit) -> str:
    if not cockpit.connected:
        return "You are not in a match. Use host_match or join_match."
    try:
        with cockpit.lock:
            board = cockpit.board
            if board.refresh().phase not in ("playing", "finished"):
                return f"There is no match running, the phase is {board.status.phase}."
            return cockpit.toolbox.situation(full=True).text
    except DefconError as error:
        return error.message


class _Guard:
    """Lets only those in who know the token. For a server that listens on more than this computer."""

    def __init__(self, app: Any, token: str) -> None:
        self.app, self.expected = app, f"Bearer {token}".encode()

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and not hmac.compare_digest(dict(scope["headers"]).get(b"authorization", b""), self.expected):
            await send({"type": "http.response.start", "status": 401, "headers": [(b"www-authenticate", b"Bearer"), (b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"Send the token of this server as Authorization: Bearer.\n"})
            return
        await self.app(scope, receive, send)


async def _serve_stdio(server: "Server[Any]") -> None:
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (reading, writing):
        await server.run(reading, writing, server.create_initialization_options())


async def _serve_http(server: "Server[Any]", host: str, port: int, token: str | None) -> None:
    import uvicorn

    app: Any = server.streamable_http_app(host=host)
    if token:
        app = _Guard(app, token)
    print(f"defcon-mcp listens at http://{host}:{port}/mcp{' (with a token)' if token else ''}", file=sys.stderr, flush=True)
    await uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning")).serve()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="defcon-mcp", description="DEFCON as tools for any MCP client. Without options it talks over standard input and output.")
    parser.add_argument("--http", metavar="[HOST:]PORT", help=f"serve streamable HTTP instead, at /mcp. Any host but this computer needs a token in {TOKEN_VARIABLE}")
    parser.add_argument("--api", metavar="HOST:PORT", help="game client to use (default: DEFCON_API, the usual port, or a headless client that is started here)")
    parser.add_argument("--no-start", action="store_true", help="never start a headless game client")
    parser.add_argument("--name", help="your name in matches, unless a tool call says otherwise")
    parser.add_argument("--autopilot", choices=list(MODES), default="reflexes", help="what happens by itself at the start (default: reflexes)")
    parser.add_argument("--early-nukes", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"defcon-ai {__version__}")
    return parser


def main(words: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(words)
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="defcon-mcp: %(message)s")
    try:
        import anyio
        from mcp.server.lowlevel import Server  # noqa: F401
    except ImportError:
        print("defcon-mcp needs the MCP SDK in version 2, and Python 3.11 or later: pip install 'defcon-ai[mcp]'", file=sys.stderr)
        return 2
    mode: Mode = arguments.autopilot
    cockpit = Cockpit(arguments.api, may_start=not arguments.no_start, player=arguments.name, program="defcon-mcp", allow_early_nukes=arguments.early_nukes, mode=mode)
    server = build_server(cockpit, arguments.name)
    try:
        if arguments.http:
            try:
                host, port = parse_address(arguments.http if ":" in arguments.http else f"127.0.0.1:{arguments.http}")
            except ValueError as error:
                print(f"--http: {error}", file=sys.stderr)
                return 2
            token = os.environ.get(TOKEN_VARIABLE) or None
            if host not in ("127.0.0.1", "localhost", "::1") and not token:
                print(f"Serving on {host} lets other computers play your game, so it needs a token: set {TOKEN_VARIABLE}, and give it to your MCP client as "
                      "the header Authorization: Bearer.", file=sys.stderr)
                return 2
            anyio.run(_serve_http, server, host, port, token)
        else:
            anyio.run(_serve_stdio, server)
    except KeyboardInterrupt:
        pass
    finally:
        cockpit.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
