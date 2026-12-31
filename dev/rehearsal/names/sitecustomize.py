"""Python reads this when it starts, wherever this folder is on PYTHONPATH. In a rehearsal the names of the services lead to this computer, for every program that takes part in it."""

import os
import socket
from typing import Any

_names, _port, _really = os.environ.get("REHEARSAL_NAMES", "").split(","), int(os.environ.get("REHEARSAL_PORT", "0")), socket.getaddrinfo


def _look_up(host: Any, port: Any, *rest: Any, **more: Any) -> Any:
    name = host.decode() if isinstance(host, bytes) else host
    return _really("127.0.0.1", _port, *rest, **more) if name in _names else _really(host, port, *rest, **more)


if _port:
    socket.getaddrinfo = _look_up
