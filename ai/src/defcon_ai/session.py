"""Getting into a match and out of it: what the command line, the MCP server and the player do in the lobby."""

from __future__ import annotations

import contextlib
import textwrap
import time
from typing import Any, Sequence

from .client import GameClient, parse_address
from .errors import ApiError, DefconError, RequestTimeout
from .launcher import own_addresses
from .models import TERRITORY_NAMES, Status
from .places import TERRITORIES
from .report import listing
from .tooling import ToolFailure

GAME_PORT = 5010
MOST_TEAMS = 6                  # One for each territory
USUAL_ROOM = 3                  # Teams in a match, if nobody says otherwise
LONGEST_NAME = 47               # Letters in the name of a player
LONGEST_MATCH_NAME = 23
CODES = "This match needs launch codes (option LaunchCodes), which only a person can enter in the window of the game. No program can fire a missile in it"


def territory_name(text: str) -> str:
    """Accepts "Europe", "north america" and "asia"."""
    key = text.strip().lower().replace(" ", "_").replace("-", "_")
    key = {"asia": "south_asia", "southern_asia": "south_asia", "usa": "north_america", "america": "north_america"}.get(key, key)
    if key not in TERRITORY_NAMES:
        raise ToolFailure(f'There is no territory "{text}". Territories: {", ".join(TERRITORY_NAMES)}.')
    return key


def join(client: GameClient, address: str, password: str | None = None, timeout: float = 30.0) -> Status:
    """Joins a match by address or host name and waits for the lobby, or for the match if it is running already."""
    try:
        host, port = parse_address(address, GAME_PORT)
    except ValueError as error:
        raise ToolFailure(str(error)) from None
    if client.status().phase == "finished":
        client.leave()
        client.wait_for_phase("idle")
    client.join(host, port, password)
    status = client.wait_for_phase("lobby", "playing", timeout=timeout)
    if not status.spectator and any(option.get("name") == "LaunchCodes" and option.get("value") for option in _options(client)):
        client.leave()
        client.wait_for_phase("idle")
        raise ToolFailure(f"{CODES}, so you left it again. Ask the host to switch them off.")
    return status


def _options(client: GameClient) -> list[dict[str, Any]]:
    try:
        return client.options()
    except DefconError:             # An older game
        return []


def _territories_each(client: GameClient) -> int:
    """How many territories a team can have in this match. One in a game that does not tell."""
    found = next((option.get("value") for option in _options(client) if option.get("name") == "TerritoriesPerTeam"), None)
    return found if isinstance(found, int) and found > 0 else 1


def host(client: GameClient, name: str | None = None, password: str | None = None, computer_players: int = 0, options: dict[str, Any] | None = None,
         max_teams: int | None = None) -> tuple[Status, int]:
    """Opens a match on this computer. Returns the status and the port. If it cannot be set up as it was asked for, no match is left behind."""
    if computer_players >= MOST_TEAMS:
        raise ToolFailure(f"A match has room for {MOST_TEAMS} teams, so there can be {MOST_TEAMS - 1} computer players besides you.")
    if options and options.get("LaunchCodes"):
        raise ToolFailure(f"{CODES}.")
    if client.status().phase == "finished":
        client.leave()
        client.wait_for_phase("idle")
    if name and len(name) > LONGEST_MATCH_NAME:             # Cut like the name of a player, but between two words if there are any
        name = textwrap.shorten(name, LONGEST_MATCH_NAME, placeholder="") or name.strip()[:LONGEST_MATCH_NAME]
    patience, client.timeout = client.timeout, max(client.timeout, 45.0)        # On a computer that has much to do it takes a while
    try:
        port = client.host_game(name, password, max_teams or room_for(computer_players, options), options)
    except RequestTimeout:
        client.timeout = patience
        with contextlib.suppress(DefconError):
            client.leave()                                  # The game does one thing after the other: this comes when the match is open after all, and nobody waits for it any more
        raise
    finally:
        client.timeout = patience
    try:
        client.wait_for_phase("lobby")
        if computer_players:
            client.add_ai(computer_players)
        return client.status(), port
    except DefconError:
        client.leave()
        raise


def room_for(computer_players: int, options: dict[str, Any] | None = None) -> int | None:
    """How many teams the match needs room for: ourselves, the computer players, and one friend as long as there is a territory for him. None if the usual room will do."""
    teams = computer_players + 1
    try:
        lands = max(1, int((options or {}).get("TerritoriesPerTeam") or 1))
    except (TypeError, ValueError):                         # A word where a number belongs. The game says what the option can be
        lands = 1
    room = max(teams, min(teams + 1, MOST_TEAMS // lands))
    return room if room > USUAL_ROOM else None


def enter_lobby(client: GameClient, name: str | None = None, territories: Sequence[str] = (), alliance: int | None = None, ready: bool | None = None) -> list[str]:
    """Sets what is given. Returns remarks on what did not work, and goes on: a taken territory is no reason to stay away.

    We keep the territories that we have as long as there is room for the new ones, and always if a new one belongs to somebody else already."""
    remarks = []
    status = client.status()
    if status.phase != "lobby":
        why = {"playing": "The match is running already, so nothing can be changed any more.", "finished": "The match is over, so nothing can be changed any more."}
        return [why.get(status.phase, "You are in no match, so nothing of that was set.")] if name or territories or alliance is not None else []
    if name:
        client.set_name(name[:LONGEST_NAME])
    ours = [*next((seat.territories for seat in status.teams if seat.kind == "me"), [])]                    # As it will be when the server has heard of everything
    wanted = [territory_name(territory) for territory in territories]
    if wanted:
        each, taken = 0, {territory for seat in status.teams if seat.kind != "me" for territory in seat.territories}
        too_much = []
        for territory in wanted:
            if territory in ours:
                continue
            if ours and territory not in taken:
                each = each or _territories_each(client)
            while each and territory not in taken and len(ours) >= each:
                old = next((entry for entry in ours if entry not in wanted), ours[0])
                client.set_territory(old, False)
                ours.remove(old)
                too_much += [old] if old in wanted else []
            try:
                client.set_territory(territory)
                ours.append(territory)
            except ApiError as error:
                remarks.append(error.message)
        if too_much:
            remarks.append(f"A team can have {each} {'territory' if each == 1 else 'territories'} in this match, so you have {listing(ours)} and not {listing(too_much)}.")
    if alliance is not None:
        client.set_alliance(alliance)
    if ready is not None:
        client.ready(ready)
    give_up = time.monotonic() + 2.0            # The server decides twice a second, so wait until it has told everybody
    while time.monotonic() < give_up:
        time.sleep(0.1)
        now = client.status()
        seat = next((seat for seat in now.teams if seat.kind == "me"), None)
        if now.phase != "lobby" or seat is None:
            break
        if (not name or seat.name == name[:LONGEST_NAME]) and (not wanted or set(ours) == set(seat.territories)) and (alliance is None or seat.alliance == alliance) \
                and (ready is None or seat.ready == ready):
            break
    return remarks


def radar_rule(client: GameClient) -> str:
    """Who shares his radar with whom in this match. At one table it was promised, traded and lied about before anybody tried, and nobody could."""
    value = next((option.get("value") for option in _options(client) if option.get("name") == "RadarSharing"), None)
    return {0: "Nobody shares his radar in this match, not even allies.", 1: "Allies see each other's radar in this match. Nobody can lend it to anybody else.",
            3: "Everybody sees everybody's radar in this match."}.get(value if isinstance(value, int) else -1, "")


def describe_lobby(status: Status) -> str:
    """Who is there, and what they have chosen."""
    lines = []
    for seat in status.teams:
        kind = {"me": "you", "cpu": "computer", "human": "player"}.get(seat.kind, seat.kind)
        lands = ", ".join(seat.territories) or "no territory yet"
        lines.append(f'  t{seat.id} "{seat.name}" ({kind}): {lands}, alliance {seat.alliance}, {"ready" if seat.ready else "not ready"}')
    taken = {name for seat in status.teams for name in seat.territories}
    free = [name for name in TERRITORIES if name not in taken]
    if free:
        lines.append(f"  free: {', '.join(free)}")
    if status.spectators:
        lines.append(f"  only watching: {', '.join(status.spectators)}")
    if any(seat.kind == "human" for seat in status.teams):
        lines.append("  Players can talk, persons and language models: the game does not say which they are. The computer players are scripts and never answer.")
    return "\n".join(lines)


def invitation(port: int, password: bool = False) -> str:
    """What to tell friends."""
    addresses = own_addresses()
    if not addresses:
        return f"This computer has no network address that others could use. The match runs on port {port}."
    where = ", ".join(f"{address}{'' if port == GAME_PORT else f':{port}'} ({network})" for address, network in addresses)
    return f"Friends can join at {where}{', with the password' if password else ''}, UDP{f' port {port}' if port == GAME_PORT else ''}."
