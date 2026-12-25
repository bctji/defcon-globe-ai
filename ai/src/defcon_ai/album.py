"""The `defcon-album` command: an album of a match, with pictures of what matters, captions, and the story of the war.

    defcon-album war --territory europe --ai 2      opens a match, lets the built-in rules play it, and photographs it
    defcon-album war --ai 5 --spectator             the same from outside, where all sides can be seen
    defcon-album watch 100.64.0.7                   photographs somebody else's match as a spectator
    defcon-album follow                             photographs the match that a game client is in: yours, for example
    defcon-album print ALBUM                        large pictures from the game's film camera, out of the recording of the match
    defcon-album print FILE.dcrec                   the same for any match in the war archive, also if nobody photographed it
    defcon-album print FILE.dcrec --log LOGBOOK     and with the standing orders of the seat that played it as the story
    defcon-album page ALBUM                         writes the pages again, after you have thrown pictures away
    defcon-album list                               the matches in the war archive

There are two cameras. The seat camera is the `screenshot` of the agent API: it is there while the match runs, sees what the seat sees, and can write names
on everything (photographer.py). The film camera works afterwards, sees all sides, and goes close to the ground (cinema.py, darkroom.py). storybook.py makes the pages.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, NoReturn, Sequence

from . import __version__, cinema, darkroom, dispatches, launcher, logbook, session
from .autopilot import Autopilot, Reflexes
from .board import Board
from .client import GameClient
from .doctrine import Doctrine
from .errors import DefconError, NotReachable
from .logbook import Logbook
from .models import SPEEDS, Status
from .photographer import COLOURS, Brake, Onlooker, Photographer, people
from .report import clock, plural
from .storybook import LANDS, Album, AlbumError, Moment, Shot, Side, Voice
from .tape import DEFCON_AT, RECORDING, Recording, Tape
from .toolbox import Toolbox

LOGBOOK = "logbook.jsonl"               # In the folder of the album: what was ordered in the seat, and what the rules did
JOURNAL = "journal.jsonl"               # And every time that a model was asked, if one has commanded
SEEN = "seen"                           # The pictures that it was shown

# ---------------------------------------------------------------------------------------------------------------------
# Matches


def follow(photographer: Photographer, others: Callable[[], None] | None = None, interval: float = 0.4) -> None:
    """Photographs until the match is over. `others`: what else has to be done at every step, such as playing."""
    board = photographer.board
    while board.refresh().phase == "playing":
        if others:
            others()
        photographer.step()
        time.sleep(interval if board.status.speed >= 10 else 2.5 * interval)            # In a slow match nothing is missed by looking less often


def _pilot(seat: Board, fierceness: float, shared: bool, orders: Doctrine | None = None, book: Logbook | None = None) -> Callable[[], None]:
    """The built-in rules on a seat, under standing orders if there are any. `shared`: the photographer looks at the same board, so it is fresh already. `book`: where the
    orders and what the rules do are written down."""
    tools = Toolbox(seat)
    reflexes, autopilot = Reflexes(tools), Autopilot(tools, fierceness)
    held = autopilot.doctrine
    if orders is not None:
        autopilot.doctrine = orders

    def play() -> None:
        nonlocal held
        if not shared:
            seat.refresh()
        if seat.status.phase != "playing" or not seat.status.speed:
            return
        done = [*reflexes.run(), *autopilot.step()]
        if book and autopilot.doctrine != held:         # Our orders at first. Later only the dead hand changes them
            changed = {name: value for name, value in autopilot.doctrine.to_dict().items() if value != getattr(held, name)}
            book.order(seat, changed, autopilot.doctrine, "dead hand" if autopilot.dead_hand_fired is not None else "commander")
            held = autopilot.doctrine
        if book:
            book.acts(seat, done, held)

    return play


def keep_recording(album: Album, names: Sequence[str], since: float, patience: float = 5.0) -> bool:
    """Copies the game's recording of the match into the album. The game may still be writing its last lines."""
    give_up = time.monotonic() + patience
    while True:
        found = cinema.recording_of(names, since)
        if found and (found.finished or time.monotonic() > give_up):
            shutil.copyfile(found.file, album.folder / "match.dcrec")
            album.recording = "match.dcrec"
            return True
        if time.monotonic() > give_up:
            return False
        time.sleep(0.5)


def _speaker(side: Side) -> str:
    """Whose words these are: the name that somebody has chosen for himself, or else the land."""
    return side.title if not side.name or re.fullmatch(r"NewPlayer|Player \d+", side.name) else side.name


def develop(album: Album, arguments: argparse.Namespace, say: Callable[[str], None]) -> None:
    """Prints from the recording of an album, instead of those of an earlier time. What the recording and the logbook of a seat tell besides becomes part of the story."""
    album.take_out(lambda shot: shot.camera == "film")
    recording, work = album.folder / album.recording, launcher.home() / "darkroom" / cinema.slug(album.folder.name)
    titles = {side.id: side.title for side in album.sides if side.lands}
    chronicle = darkroom.examine(recording, work, titles, album.diary, {side.id: side.lands[0] for side in album.sides if len(side.lands) == 1}, say)
    album.diary = chronicle.diary
    lines, journal = dispatches.load(album.folder / LOGBOOK), logbook.read(album.folder / JOURNAL)
    said = [voice for voice in album.voices if voice.kind == "word"]
    for word in chronicle.war.tape.chat:                # In the album once, however often it is printed
        side, when = album.side(word.team), chronicle.clock.time(word.tick)
        if side and not any(voice.text == word.text and abs(voice.time - when) < 5 for voice in said):
            said.append(Voice(when, word.text, f"{_speaker(side)}, to everybody"))
    orders = dispatches.voices(lines, dispatches.strike_of(lines, chronicle))
    for voice in orders:
        voice.text, *rest = (dispatches.named(text, lines, titles) for text in (voice.text, *voice.force, *voice.acts))
        voice.force, voice.acts = rest[:len(voice.force)], rest[len(voice.force):]
    album.voices = sorted([*said, *dispatches.conversation(orders, dispatches.consultations(journal, orders))], key=lambda voice: voice.time)
    album.parts = dispatches.parts(chronicle, lines) or album.parts
    album.curve = album.curve or chronicle.curve()
    width, height = arguments.size
    scenes = darkroom.plan(chronicle, arguments.scenes, dispatches.scenes(chronicle, lines))
    for entry in darkroom.develop(recording, scenes, album.folder, work, (width, height), arguments.sky or album.sky or None, arguments.style, say):
        scene, take = entry.scene, entry.take
        level = _level(scene.time)
        trigger = f"the darkroom chose this scene ({scene.kind})"
        shot = Shot(entry.file.name, round(scene.time, 1), clock(scene.time), level, "film", take.kind, round(scene.lon, 2), round(scene.lat, 2), 0.0, width, height,
                    ["radiation"] if scene.fallout else [], trigger=trigger, caption=scene.caption, take=take.line())
        subject = scene.subject or scene.title
        album.hang(Moment(f"film-{scene.kind}", scene.title, scene.caption, shot.time, level, shot.lon, shot.lat, subject, 0.0, trigger, dict(scene.facts), [shot]))
    if not album.rhythm and not arguments.no_series:
        album.rhythm = _steady(album, chronicle, arguments, say)


# ---------------------------------------------------------------------------------------------------------------------
# The command


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: {message}\n")


def _size(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)[x,](\d+)", text.strip().lower())
    if not match:
        raise argparse.ArgumentTypeError(f"{text} is not WIDTHxHEIGHT, for example 2560x1440")
    return int(match[1]), int(match[2])


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="defcon-album", description="Makes an album of a match: pictures of what matters, with captions, and the story of the war.",
                     epilog="An album is a folder. Open its album.html, and delete the pictures that you do not like: `defcon-album page ALBUM` then forgets them.")
    parser.add_argument("--version", action="version", version=f"defcon-ai {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    camera = _Parser(add_help=False)
    group = camera.add_argument_group("the pictures")
    group.add_argument("--out", "-o", metavar="DIR", help="folder of the album (default: a new one in albums)")
    group.add_argument("--title", help="what stands on the cover")
    group.add_argument("--every", type=float, default=2.0, metavar="MIN", help="minutes of the match between two pictures of the steady series, 0 for none (default 2)")
    group.add_argument("--no-names", action="store_true", help="only clean pictures, not each one again with names and grid")
    group.add_argument("--quiet", "-q", action="store_true", help="say nothing while the match runs")
    group.add_argument("--port", type=int, metavar="N", help="port for the game client that is started for this (default: any that is free)")

    light = _Parser(add_help=False)
    group = light.add_argument_group("the light")
    group.add_argument("--sky", metavar="Y.M.D.H.M", help="the moment whose sun and stars the match begins under, universal time: 1983.09.26.00.15 (default: now)")
    group.add_argument("--style", metavar="NAME", help="colours of the map, one of data/styles: default, blue, green, red, light")

    paper = _Parser(add_help=False)
    group = paper.add_argument_group("the prints")
    group.add_argument("--size", type=_size, default=darkroom.SIZE, metavar="WxH",
                       help=f"of the pictures of the film camera, up to 7680x4320 (default {darkroom.SIZE[0]}x{darkroom.SIZE[1]})")
    group.add_argument("--scenes", type=int, default=darkroom.SCENES, metavar="N", help=f"how many (default {darkroom.SCENES})")
    group.add_argument("--no-series", action="store_true", help="no steady series from the film camera where the album has none")

    c = commands.add_parser("war", parents=[camera, light, paper], help="open a match, let the built-in rules play it, and photograph it")
    c.add_argument("--territory", default="europe", metavar="NAME", help="north_america, south_america, europe (default), russia, south_asia or africa")
    c.add_argument("--ai", type=int, default=2, metavar="N", help="number of computer players (default 2)")
    c.add_argument("--spectator", action="store_true", help="photograph from outside, where all sides can be seen, and not from the seat that plays")
    c.add_argument("--speed", type=int, default=20, choices=SPEEDS[1:], help="of the match (default 20)")
    c.add_argument("--fierceness", type=float, default=0.5, help="of the built-in rules: 0 waits to be attacked, 1 strikes at once")
    c.add_argument("--order", action="append", default=[], metavar="NAME=VALUE",
                   help="a standing order for the rules, as in `defcon orders`: release=hold, dead_hand=armed. The album then tells what was ordered and what came of it")
    c.add_argument("--option", action="append", default=[], metavar="NAME=VALUE", help="a game option from data/gameoptions.txt")
    c.add_argument("--match-port", type=int, metavar="N", help="port of the match itself (default 5010, or the next free one)")
    c.add_argument("--name", help="name of the player")
    c.add_argument("--no-prints", action="store_true", help="no pictures of the film camera at the end")

    c = commands.add_parser("watch", parents=[camera, light], help="photograph somebody else's match as a spectator")
    c.add_argument("address", metavar="HOST[:PORT]")
    c.add_argument("--ask-password", action="store_true", help="ask for the password of the match (or set DEFCON_PASSWORD)")

    c = commands.add_parser("follow", parents=[camera], help="photograph the match that a game client is in, until it ends")
    c.add_argument("--api", metavar="HOST:PORT", help="game client to use (default: DEFCON_API, or 127.0.0.1:5030)")
    c.add_argument("--freeze", action="store_true", help="stop the match for every picture. Only possible if it allows a pause and no other person plays")

    c = commands.add_parser("print", parents=[light, paper], help="large pictures from the game's film camera, for an album or for any recorded match")
    c.add_argument("album", metavar="ALBUM|FILE", help="folder of an album, a recording (.dcrec) from the war archive, or a logbook (.jsonl) that says where its recording is")
    c.add_argument("--out", "-o", metavar="DIR", help="with a recording: folder of the new album")
    c.add_argument("--title", help="with a recording: what stands on the cover")
    c.add_argument("--land", action="append", default=[], metavar="tN=NAME",
                   help="with a recording: which territory a computer player held, t1=africa. The recording does not say it, and the captions can then speak of lands")
    c.add_argument("--log", metavar="FILE", help="logbook of the seat that has played it: its orders become chapters, and what the rules made of them is told below")
    c.add_argument("--journal", metavar="FILE", help="journal of defcon-player, if a model has commanded: what it was shown, what it answered and what it ordered")
    c.add_argument("--quiet", "-q", action="store_true")

    c = commands.add_parser("page", help="write album.md and album.html again")
    c.add_argument("album", metavar="ALBUM")
    commands.add_parser("list", help="list the matches in the war archive")
    return parser


def _new_album(arguments: argparse.Namespace, name: str) -> Album:
    folder = Path(arguments.out).expanduser() if arguments.out else Path.cwd() / "albums" / f"{time.strftime('%Y-%m-%d %H%M')} {name}"
    if (folder / Album.FILE).exists():
        raise AlbumError(f"There is an album in {folder} already. Give another folder with --out.")
    folder.mkdir(parents=True, exist_ok=True)
    return Album(folder, getattr(arguments, "title", None) or "", time.strftime("%Y-%m-%d %H:%M"), sky=getattr(arguments, "sky", None) or "")


def _pairs(pairs: Sequence[str], option: str) -> dict[str, str]:
    """NAME=VALUE, as often as it was given."""
    found = {}
    for pair in pairs:
        name, equals, value = pair.partition("=")
        if not equals:
            raise AlbumError(f"{option} {pair} is not NAME=VALUE.")
        found[name.strip()] = value.strip()
    return found


def _options(pairs: Sequence[str]) -> dict[str, Any]:
    return {name: int(value) if value.lstrip("-").isdigit() else value for name, value in _pairs(pairs, "--option").items()}


def _photographer(arguments: argparse.Namespace, board: Board, album: Album, brake: Brake | None, say: Callable[[str], None]) -> Photographer:
    return Photographer(board, album, brake, max(0.0, arguments.every), not arguments.no_names, say=say)


def _war(arguments: argparse.Namespace, say: Callable[[str], None]) -> Album:
    """Everything in one go: the clients, the match, the pictures, the prints."""
    orders = Doctrine.of_fierceness(arguments.fierceness).changed(_pairs(arguments.order, "--order")) if arguments.order else None
    options, territory = {"SlowestSpeed": 0, **_options(arguments.option)}, session.territory_name(arguments.territory)
    album = _new_album(arguments, f"{arguments.territory} against {arguments.ai}")
    token = os.environ.get("DEFCON_API_TOKEN")
    began = time.time()
    started: list[launcher.ClientInfo] = []
    clients: list[GameClient] = []

    def start(name: str, eyes: bool) -> GameClient:
        data = str(cinema.studio(sky=arguments.sky, style=arguments.style)) if eyes else None
        extra = ["--port", str(arguments.match_port)] if arguments.match_port and not started else []
        started.append(launcher.start(name, arguments.port + len(started) if arguments.port else None, data=data, extra=extra, eyes=eyes))
        clients.append(GameClient(port=started[-1].port, token=token, name="defcon-album"))
        clients[-1].connect()
        return clients[-1]

    try:
        name = arguments.name or LANDS.get(territory, "Autopilot")
        player = start(name, eyes=not arguments.spectator)
        _, port = session.host(player, album.title or None, None, arguments.ai, options, max(2, arguments.ai + 1))
        camera = player
        if arguments.spectator:                         # Whoever comes when all seats are taken watches
            camera = start("Photographer", eyes=True)
            session.join(camera, f"127.0.0.1:{port}")
        for remark in session.enter_lobby(player, name, [territory], None, True):
            say(remark)
        player.wait_for_phase("playing", timeout=60.0)
        camera.wait_for_phase("playing", timeout=60.0)
        player.set_speed(arguments.speed)
        seat = Board(player)
        photographer = _photographer(arguments, seat if camera is player else Onlooker(camera), album, Brake(player, arguments.speed), say)
        try:
            follow(photographer, _pilot(seat, arguments.fierceness, camera is player, orders, Logbook(album.folder / LOGBOOK) if orders else None))
        finally:
            photographer.finish()
        names = [side.name for side in album.sides]
        for client in clients:                          # The recording is complete when the match has been left
            client.leave()
        keep_recording(album, names, began)
    finally:
        for client in clients:
            client.close()
        for info in started:
            launcher.stop(info)
    if album.recording and not arguments.no_prints:
        develop(album, arguments, say)
    album.finish()
    return album


def _watch(arguments: argparse.Namespace, say: Callable[[str], None]) -> Album:
    album = _new_album(arguments, "watched")
    began = time.time()
    info = launcher.start("Photographer", arguments.port, data=str(cinema.studio(sky=arguments.sky, style=arguments.style)), eyes=True)
    client = GameClient(port=info.port, token=os.environ.get("DEFCON_API_TOKEN"), name="defcon-album")
    try:
        password = os.environ.get("DEFCON_PASSWORD") or None
        if arguments.ask_password:
            password = getpass.getpass("Password of the match: ")
        status = session.join(client, arguments.address, password, timeout=120.0)
        if not status.spectator:
            raise AlbumError("The match has a free seat, so the game made us a player. Whoever wants to watch joins when all seats are taken, or when the match is "
                             "running.")
        say("Waiting for the match to begin." if status.phase == "lobby" else "Watching.")
        client.wait_for_phase("playing", timeout=3600.0)
        photographer = _photographer(arguments, Onlooker(client), album, None, say)
        try:
            follow(photographer)
        finally:
            photographer.finish()
        client.leave()
        keep_recording(album, [side.name for side in album.sides], began)
    finally:
        client.close()
        launcher.stop(info)
    album.finish()
    return album


def _follow(arguments: argparse.Namespace, say: Callable[[str], None]) -> Album:
    began = time.time()
    with GameClient.from_environment(arguments.api, name="defcon-album") as client:
        status: Status = client.status()
        if status.phase not in ("lobby", "playing", "finished"):
            raise AlbumError(f"The game client is not in a match, its phase is {status.phase}.")
        if status.can_see is False:
            raise AlbumError("This game client runs without graphics. An album needs one that can draw: defcon client start --eyes")
        album = _new_album(arguments, status.name or "match")
        if status.phase == "lobby":
            say("Waiting for the match to begin.")
            client.wait_for_phase("playing", timeout=3600.0)
        brake = Brake(client, int(status.speed) or SPEEDS[-1]) if arguments.freeze else None
        photographer = _photographer(arguments, Onlooker(client), album, brake, say)
        try:
            follow(photographer)
        finally:
            photographer.finish()
    keep_recording(album, [side.name for side in album.sides], began)
    album.finish()
    return album


def _steady(album: Album, chronicle: darkroom.Chronicle, arguments: argparse.Namespace, say: Callable[[str], None]) -> list[Shot]:
    """The steady series from the film camera."""
    width, height = darkroom.STRIP
    shots = []
    work = launcher.home() / "darkroom" / cinema.slug(album.folder.name)
    for when, file, take in darkroom.series(chronicle, album.folder / "timelapse", work, arguments.sky or album.sky or None, arguments.style, say=say):
        shots.append(Shot(file.relative_to(album.folder).as_posix(), when, clock(when), _level(when), "film", take.kind, round(take.lon or 0.0, 2), round(take.lat or 0.0, 2), 0.0,
                          width, height, trigger="every 2 minutes", caption=f"The world at {clock(when)}, DEFCON {_level(when)}.", take=take.line()))
    return shots


def _level(time: float) -> int:
    """The DEFCON level of a usual match at this time."""
    return next((level for level, begins in sorted(DEFCON_AT.items()) if time >= begins), 5)


def keep_journal(album: Album, file: Path) -> None:
    """Copies what a model was asked, what it was shown and what it answered from the journal of `defcon-player` into the album."""
    lines = [line for line in logbook.read(file) if line.get("kind") in ("start", "saw", "reply")]
    if not lines:
        raise AlbumError(f"{file} is no journal of defcon-player, or there is nothing in it.")
    (album.folder / SEEN).mkdir(exist_ok=True)
    for line in lines:
        for picture in line.get("pictures") or []:
            shown = Path(str(picture.get("file") or ""))
            source = next((place for place in (shown, file.parent / shown.name, file.parent / f"{file.stem}-pictures" / shown.name) if shown.name and place.is_file()), None)
            if source:
                shutil.copyfile(source, album.folder / SEEN / shown.name)
            picture["file"] = f"{SEEN}/{shown.name}" if source else ""
    (album.folder / JOURNAL).write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8")


def _sides(recording: Recording, arguments: argparse.Namespace) -> list[Side]:
    """Who has played. A recording says which land a player has chosen, but not which one a computer player was given: that has to come from --land or from the logbook."""
    lands = Tape.read(recording).lands
    lines = dispatches.load(Path(arguments.log).expanduser()) if arguments.log else []
    given = {team: list(names) for line in lines if line.get("kind") == "match" for team, names in (line.get("lands") or {}).items()}
    for team, names in _pairs(arguments.land, "--land").items():
        given[team] = [session.territory_name(name) for name in names.split(",")]
    lands |= {int(team[1:]): names for team, names in given.items() if re.fullmatch(r"t\d+", team)}
    return [Side(team.id, team.name, lands.get(team.id, []), COLOURS[team.id % len(COLOURS)], "cpu" if team.computer else "human") for team in recording.teams]


def _recording_of(log: Path) -> Path:
    """The recording of the match that a logbook is about. The logbook says in which folder it is, if the launcher was asked for one (`defcon client start --record`)."""
    match = next((line for line in dispatches.load(log) if line.get("kind") == "match"), None)
    if match is None:
        raise AlbumError(f"{log} is no logbook, or there is nothing in it.")
    try:
        began = datetime.fromisoformat(str(match.get("at")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        began = 0.0
    folders = [Path(str(match["replays"]))] if match.get("replays") else None
    found = cinema.recording_of(list((match.get("teams") or {}).values()), began, folders)
    if found is None:
        raise AlbumError(f"I do not find the recording of this match. Name it, and the logbook with it: defcon-album print FILE.dcrec --log {log}")
    return found.file


def _print(arguments: argparse.Namespace, say: Callable[[str], None]) -> Album:
    target = Path(arguments.album).expanduser()
    if target.suffix == ".jsonl":
        arguments.log = arguments.log or str(target)
        journal = target.with_name(target.name.replace("-logbook.jsonl", ".jsonl"))            # defcon-player puts them side by side
        arguments.journal = arguments.journal or (str(journal) if journal != target and journal.is_file() else None)
        target = _recording_of(target)
        say(f"The recording is {target}")
    if target.suffix == RECORDING:
        recording = Recording.read(target)
        album = _new_album(arguments, target.stem)
        shutil.copyfile(target, album.folder / "match.dcrec")
        album.recording, album.seat = "match.dcrec", "spectator"
        album.sides = _sides(recording, arguments)
        album.result = {"finished": recording.finished, "winner": recording.winner, "time": recording.game_time, "dead": recording.dead,
                        "scores": {str(team.id): team.score for team in recording.teams}}
        album.title = album.title or f"The war of {recording.date}"
    else:
        album = Album.load(target)
        if not album.recording or not (album.folder / album.recording).is_file():
            raise AlbumError(f"The album in {album.folder} has no recording, so there is nothing to print from.")
    if arguments.log:
        lines = dispatches.load(Path(arguments.log).expanduser())
        if not lines:
            raise AlbumError(f"{arguments.log} is no logbook, or there is nothing in it.")
        (album.folder / LOGBOOK).write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8")
    if arguments.journal:
        keep_journal(album, Path(arguments.journal).expanduser())
    develop(album, arguments, say)
    album.finish()
    return album


def _list() -> int:
    found = cinema.recordings()
    for recording in found:
        teams = sorted(recording.teams, key=lambda team: -team.score)
        names = ", ".join(f"{team.name}{' (computer)' if team.computer else ''} {team.score}" for team in teams)
        print(f"{recording.date}  {clock(recording.game_time)}  {people(recording.dead)} dead  {names}{'' if recording.finished else '  not finished'}")
        print(f"    {recording.file}")
    if not found:
        print("There are no recorded matches where I looked: " + (", ".join(map(str, cinema.archives())) or "I found no war archive."))
    return 0


def main(words: Sequence[str] | None = None) -> int:
    launcher.take_every_letter()
    arguments = build_parser().parse_args(words)

    def say(text: str) -> None:
        if not getattr(arguments, "quiet", False):
            print(text, file=sys.stderr, flush=True)

    try:
        if arguments.command == "list":
            return _list()
        if arguments.command == "page":
            album = Album.load(Path(arguments.album).expanduser())
            gone = album.tidy()
            album.finish()
            say(f"{plural(gone, 'picture')} left out." if gone else "All pictures are there.")
        else:
            album = {"war": _war, "watch": _watch, "follow": _follow, "print": _print}[arguments.command](arguments, say)
        pictures = sum(len(moment.shots) for moment in album.moments)
        print(f"{plural(len(album.moments), 'moment')}, {plural(pictures, 'picture')} and {len(album.rhythm)} of the steady series: {album.folder / 'album.html'}")
        return 0
    except NotReachable as error:
        print(f"defcon-album: {error.message}", file=sys.stderr)
        return 3
    except DefconError as error:
        print(f"defcon-album: {error.message}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ndefcon-album: stopped. The album has what was taken until now.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
