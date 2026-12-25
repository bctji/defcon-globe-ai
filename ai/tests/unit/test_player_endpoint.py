"""Where the key goes: to the endpoint that was named, and to nobody else. Two small web servers play the endpoint and somebody else."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Iterator

import pytest

from defcon_ai.errors import DefconError
from defcon_ai.player.chat_completions import ChatCompletions
from defcon_ai.player.keys import Secret
from defcon_ai.player.model import Message

KEY = "sk-proj-not-a-real-key-0123456789"


class Site:
    """A web server that notes the keys it is shown. It answers like an endpoint with one model, or sends everybody elsewhere."""

    def __init__(self) -> None:
        self.keys: list[str | None] = []
        self.elsewhere: tuple[int, str] | None = None               # Status and address
        site = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                site.keys.append(self.headers.get("Authorization"))
                body = b'{"data": [{"id": "m"}], "choices": [{"message": {"content": "Hello."}, "finish_reason": "stop"}]}'
                if site.elsewhere:
                    self.send_response(site.elsewhere[0])
                    self.send_header("Location", site.elsewhere[1] + self.path)
                    body = b""
                else:
                    self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = answer

            def log_message(self, *_: object) -> None: ...

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_port
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def sites(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Site, Site]]:
    """The endpoint, and somebody else."""
    for name in ("http_proxy", "https_proxy", "all_proxy"):         # A proxy of this computer has nothing to do with them
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    both = Site(), Site()
    yield both
    for site in both:
        site.close()


def model(site: Site) -> ChatCompletions:
    found = ChatCompletions("m", f"http://127.0.0.1:{site.port}/v1", Secret(KEY))
    found.begin("You play.", [])
    return found


def test_the_endpoint_gets_the_key(sites: tuple[Site, Site]) -> None:
    endpoint, _ = sites
    assert str(model(endpoint).check()).startswith("m at 127.0.0.1 is ready")
    assert model(endpoint).send(Message(text="Hello?"), 5.0).text == "Hello."
    assert set(endpoint.keys) == {f"Bearer {KEY}"}


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_does_not_take_the_key_elsewhere(sites: tuple[Site, Site], status: int) -> None:
    """Python follows redirects by itself, and takes the header with the key along."""
    endpoint, other = sites
    endpoint.elsewhere = status, f"http://localhost:{other.port}"
    for ask in (lambda: model(endpoint).check(), lambda: model(endpoint).send(Message(text="Hello?"), 5.0)):
        try:
            ask()
        except DefconError:                                         # To refuse such an answer is one way to keep the key
            pass
    assert endpoint.keys and set(other.keys) <= {None}, "somebody else has the key now"


def test_whoever_is_sent_elsewhere_hears_where(sites: tuple[Site, Site]) -> None:
    """If it was the right address after all, he can name it himself."""
    endpoint, other = sites
    endpoint.elsewhere = 302, f"http://localhost:{other.port}"
    with pytest.raises(DefconError, match=rf"127\.0\.0\.1 sends us on to http://localhost:{other.port}"):
        model(endpoint).check()
