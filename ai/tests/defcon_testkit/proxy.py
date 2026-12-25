"""A transparent proxy that stands between any program and a game client and writes down what they say.

    python -m defcon_testkit.proxy --to 127.0.0.1:5030 --listen 5040 --out my.tape.xz [--every 60]

Every program that takes an address works through it unchanged: `DEFCON_API=127.0.0.1:5040 defcon autopilot`, and so do `defcon-mcp`
and `defcon-player`. Ctrl+C ends the recording and writes the tape.

The bytes are passed on as they came, one line at a time, in both directions. A line is written down before it is passed on, so that
a request always stands before its answer on the tape.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any, BinaryIO, Sequence

from defcon_ai.client import GameClient, parse_address

from .tape import Recorder, Tape, thin


class RecordingProxy:
    def __init__(self, game: tuple[str, int], recorder: Recorder | None = None, port: int = 0) -> None:
        self.game = game
        self.recorder = recorder or Recorder()
        self._listener = socket.create_server(("127.0.0.1", port))
        self.port = int(self._listener.getsockname()[1])
        self._links = 0
        self._open: set[socket.socket] = set()
        self._lock = threading.Lock()
        threading.Thread(target=self._accept, name="proxy", daemon=True).start()

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.port}"

    def __enter__(self) -> "RecordingProxy":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._listener.close()
        with self._lock:
            ends, self._open = list(self._open), set()
        for end in ends:
            _hang_up(end)

    def _accept(self) -> None:
        while True:
            try:
                program, _ = self._listener.accept()
            except OSError:
                return
            try:
                game = socket.create_connection(self.game, timeout=5.0)
                game.settimeout(None)
            except OSError:
                program.close()             # The program sees a connection that breaks at once, instead of one that is refused
                continue
            with self._lock:
                self._links += 1
                link = self._links
                self._open |= {program, game}
            for end in (program, game):
                end.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.recorder.note(link=link, **{"is": "open"})
            closed = threading.Event()
            threading.Thread(target=self._pass_on, args=(link, "program", program, game, closed), name=f"proxy-{link}-ask", daemon=True).start()
            threading.Thread(target=self._pass_on, args=(link, "game", game, program, closed), name=f"proxy-{link}-answer", daemon=True).start()

    def _pass_on(self, link: int, speaker: str, source: socket.socket, target: socket.socket, closed: threading.Event) -> None:
        try:
            with source.makefile("rb") as stream:
                self._lines(link, speaker, stream, target)
        except OSError:
            pass
        if not closed.is_set():
            closed.set()
            self.recorder.note(link=link, by=speaker, **{"is": "closed"})
        with self._lock:
            self._open -= {source, target}
        _hang_up(source)
        _hang_up(target)

    def _lines(self, link: int, speaker: str, stream: BinaryIO, target: socket.socket) -> None:
        for line in iter(stream.readline, b""):
            if line.strip():
                self.recorder.note(link=link, **_what(speaker, line))
            target.sendall(line)


def _what(speaker: str, line: bytes) -> dict[str, Any]:
    try:
        message = json.loads(line)
    except ValueError:
        message = None
    if not isinstance(message, dict) or not line.endswith(b"\n"):
        return {"garbled": line.decode("utf-8", "replace").rstrip("\n"), "from": speaker}
    return {"ask" if speaker == "program" else "push" if "event" in message else "answer": message}


def _hang_up(end: socket.socket) -> None:
    try:
        end.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    end.close()


def main(words: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m defcon_testkit.proxy", description="Records what a program and a game client say to each other.")
    parser.add_argument("--to", default="127.0.0.1:5030", metavar="HOST:PORT", help="the game client (default 127.0.0.1:5030)")
    parser.add_argument("--listen", type=int, default=0, metavar="PORT", help="where the program connects (default: any free port)")
    parser.add_argument("--out", required=True, metavar="FILE", help="the tape, its name ends in .tape.xz")
    parser.add_argument("--title", default="", help="what is on it")
    parser.add_argument("--every", type=float, default=0.0, metavar="S", help="keep one answer to status and state per so many game seconds (default: all of them)")
    arguments = parser.parse_args(words)
    game = parse_address(arguments.to)
    with GameClient(*game, name="proxy") as client:
        hello = client.connect().raw
    with RecordingProxy(game, port=arguments.listen) as proxy:
        print(f"Recording. Connect to {proxy.address}, Ctrl+C ends it.", flush=True)
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            pass
    entries = proxy.recorder.entries
    tape = Tape({"title": arguments.title or Path(arguments.out).name, "made": time.strftime("%Y-%m-%d"), "by": "python -m defcon_testkit.proxy", "game": hello},
                thin(entries, arguments.every) if arguments.every > 0 else entries)
    print(f"{arguments.out}: {tape.save(Path(arguments.out)):,} bytes\n{tape.tell()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
