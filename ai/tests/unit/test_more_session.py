"""The way into a match once more: matches that no program can play, computers that need their time, and a seat in a lobby where others have chosen already."""

from __future__ import annotations

import contextlib
from typing import Any, Callable, Iterator, Sequence

import pytest

from defcon_ai import client as client_module
from defcon_ai import launcher, session
from defcon_ai.client import GameClient
from defcon_ai.cockpit import Cockpit
from defcon_ai.errors import ApiError, DefconError, RequestTimeout
from defcon_ai.mcp_server import all_tools
from defcon_ai.models import Seat
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect
from defcon_testkit.world import Clock


class Lobby(GameClient):
    """A game client in front of a match. It does and refuses what the engine was seen to do (the tapes `lobby` and `worlds`, live/test_contract_lobby.py): what somebody
    chooses shows half a second later, and where a team has one territory the new one takes the place of the old. A friend hosts, and has Southern Asia."""

    def __init__(self, clock: Clock, phase: str = "lobby", mine: Sequence[str] = (), each: int = 1, options: dict[str, Any] | None = None, takes: float = 0.0) -> None:
        """`each`: territories for every team. `options`: None in an older game, which does not know the question. `takes`: seconds until a match is open."""
        super().__init__(name="test")
        self.clock, self.phase, self.each, self.settings, self.takes = clock, phase, each, options, takes
        self.friend: dict[str, Any] = {"id": 0, "name": "Guest", "kind": "human", "alliance": 0, "ready": True, "territories": ["south_asia"]}
        self.me: dict[str, Any] = {"id": 1, "name": "Player 1", "kind": "me", "alliance": 1, "ready": False, "territories": [*mine]}
        self.asked: list[str] = []
        self._chosen: list[tuple[float, Callable[[], None]]] = []

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        while self._chosen and self._chosen[0][0] <= self.clock.now:
            self._chosen.pop(0)[1]()
        self.asked.append(method)
        return getattr(self, f"on_{method}")(**(params or {}))

    @property
    def seat(self) -> Seat:
        """Ours, as the game tells it now."""
        return self.status().teams[1]

    def on_status(self) -> dict[str, Any]:
        there = self.phase in ("lobby", "playing", "finished")
        teams = [{**seat, "territories": [*seat["territories"]]} for seat in (self.friend, self.me)] if there else []
        return {"phase": self.phase, "team": 1 if there else None, "teams": teams}

    def on_options(self) -> dict[str, Any]:
        if self.settings is None:
            raise ApiError("There is no method 'options'. Call help for a list.", "unknown_method")
        return {"options": [{"name": name, "value": value, "default": 0} for name, value in self.settings.items()]}

    def on_host(self, name: str = "", **_: Any) -> dict[str, Any]:
        if len(name) > 23:
            raise ApiError("The parameter 'name' is too long. It can have 23 characters.", "bad_params")
        self._enter()
        if self.takes > self.timeout:                       # The game does not know that nobody waits any more
            raise RequestTimeout(f"The game did not answer host within {self.timeout:g} seconds.")
        return {"port": 5010}

    def on_join(self, **_: Any) -> None:
        self._enter()

    def _enter(self) -> None:
        if self.phase not in ("idle", "finished"):
            raise ApiError(f"You are in a match already (phase '{self.phase}'). Call leave first.", "wrong_phase")
        self.phase = "lobby"

    def on_leave(self) -> None:
        self.phase = "idle"

    def _choose(self, change: Callable[[], None]) -> None:
        if self.phase != "lobby":
            raise ApiError("The match has started, this can only be changed in the lobby.", "wrong_phase")
        self._chosen.append((self.clock.now + 0.5, change))

    def on_set_name(self, name: str) -> None:
        if len(name) > 47:
            raise ApiError("The parameter 'name' is too long. It can have 47 characters.", "bad_params")
        self._choose(lambda: self.me.update(name=name))

    def on_set_territory(self, territory: str, on: bool = True) -> None:
        if on and territory in self.friend["territories"]:
            raise ApiError(f"Team 0 has {territory} already. Choose another one, see 'teams' in status.", "not_permitted")

        def change() -> None:
            mine = [name for name in self.me["territories"] if name != territory]
            self.me["territories"] = [*(mine if self.each > 1 else []), territory][:self.each] if on else mine

        self._choose(change)

    def on_set_alliance(self, alliance: int) -> None:
        self._choose(lambda: self.me.update(alliance=alliance))

    def on_ready(self, on: bool = True) -> None:
        self._choose(lambda: self.me.update(ready=on))


Open = Callable[..., Lobby]


@pytest.fixture
def lobby(monkeypatch: pytest.MonkeyPatch) -> Open:
    clock = Clock()
    for module in (session, client_module):
        monkeypatch.setattr(module, "time", clock)
    return lambda *where, **how: Lobby(clock, *where, **how)


# ---------------------------------------------------------------------------------------------------------------------
# Joining and hosting


def test_a_match_that_needs_launch_codes_is_left_again(lobby: Open) -> None:
    """Else we would sit in it until DEFCON 1, and then not one missile could be fired. The others would wait for us in the lobby."""
    game = lobby("idle", options={"MaxTeams": 3, "LaunchCodes": 1})
    with pytest.raises(ToolFailure, match=r"needs launch codes \(option LaunchCodes\).*, so you left it again\. Ask the host to switch them off\."):
        session.join(game, "10.0.0.7")
    assert game.phase == "idle" and "ready" not in game.asked


@pytest.mark.parametrize("options", [{"MaxTeams": 3, "LaunchCodes": 0}, {}, None], ids=["switched off", "not known", "an older game"])
def test_every_other_match_can_be_joined(lobby: Open, options: dict[str, Any] | None) -> None:
    game = lobby("idle", options=options)
    assert session.join(game, "10.0.0.7").phase == game.phase == "lobby"


def test_a_match_may_take_half_a_minute_to_open(lobby: Open) -> None:
    """On a computer on which a language model runs, too."""
    game = lobby("idle", takes=30.0)
    status, port = session.host(game)
    assert (status.phase, port) == ("lobby", 5010) and game.timeout == 10.0, "and whatever is asked later is not waited for so long"


@defect("session.py:65-77", "only what goes wrong after the match was opened makes us leave it. When the game takes longer than 45 seconds `host` ends with an error, "
                            "and the match opens all the same: we sit in it, friends find it in their list, and the next try hears that we are in a match already")
def test_a_match_that_opens_too_late_is_not_left_behind(lobby: Open) -> None:
    """`host` promises that no match is left behind. The game serves one request after the other, so a word to leave comes when the match is open."""
    game = lobby("idle", takes=60.0)
    with pytest.raises(RequestTimeout):
        session.host(game)
    assert game.phase == "idle"


@defect("session.py:67", "the name of a match goes to the game as it is, and the game takes 23 letters. `host_match(match_name=\"Friendly match against two "
                         "computers\")` is refused because the parameter `name` is too long, and the tool has none: it has match_name and player_name, and neither "
                         "says how long it can be. `defcon-album war` names the match after the album, so no album can have a longer title", raises=ApiError, at="session.host(")
def test_a_match_with_a_long_name_is_opened_all_the_same(lobby: Open) -> None:
    """The name of a player is cut to what the game takes."""
    game = lobby("idle")
    session.host(game, "Friendly match against two computers")
    assert game.phase == "lobby"


@defect("session.py:83", "the number of territories is read here before the game has seen it, and nobody expects a word. `defcon host --option TerritoriesPerTeam=two` "
                         "prints `invalid literal for int() with base 10: 'two'`, and not which option it is and what it can be, as the game says it of every option",
                         raises=ValueError)
def test_a_word_where_an_option_wants_a_number_is_refused_by_the_game(lobby: Open) -> None:
    game = lobby("idle")
    with contextlib.suppress(DefconError):
        session.host(game, computer_players=1, options={"TerritoriesPerTeam": "two"})


# ---------------------------------------------------------------------------------------------------------------------
# The seat


def test_what_was_chosen_is_there_when_the_answer_comes(lobby: Open) -> None:
    """The server takes half a second. A model that reads "no territory yet, not ready" would say all of it again. Alliance 0 is that of the host."""
    game = lobby(mine=["europe"])
    assert session.enter_lobby(game, "x" * 60, ["africa"], 0, True) == []
    assert (game.seat.name, game.seat.territories, game.seat.alliance, game.seat.ready) == ("x" * 47, ["africa"], 0, True)


def test_whoever_was_ready_can_take_it_back(lobby: Open) -> None:
    game = lobby()
    session.enter_lobby(game, ready=True)
    session.enter_lobby(game, None, ["africa"])
    assert game.seat.ready, "nobody has said anything about that"
    session.enter_lobby(game, ready=False)
    assert not game.seat.ready


def test_a_territory_that_is_taken_is_told_and_no_reason_to_stay_away(lobby: Open) -> None:
    game = lobby()
    assert session.enter_lobby(game, "Tester", ["south_asia"], 0, True) == ["Team 0 has south_asia already. Choose another one, see 'teams' in status."]
    assert (game.seat.name, game.seat.alliance, game.seat.ready) == ("Tester", 0, True)


@pytest.mark.parametrize("wish", [{"name": "Tester"}, {"territories": ["africa"]}, {"alliance": 0}], ids=["a name", "a territory", "an alliance"])
def test_whoever_wants_something_else_in_a_match_that_runs_hears_that_it_is_too_late(lobby: Open, wish: dict[str, Any]) -> None:
    game = lobby("playing", mine=["europe"])
    assert session.enter_lobby(game, **wish) == ["The match is running already, so nothing can be changed any more."]
    assert session.enter_lobby(game) == [] and set(game.asked) == {"status"}


@defect("session.py:98-107, 119", "our own territory is given back before the game has said whether the new one is free. If it is taken we have neither, and the "
                                  "answer still shows the old one as ours, because the server takes half a second. On the tape `lobby` the match began so: we were in "
                                  "Russia, and a computer player had our Europe")
def test_whoever_wants_a_territory_that_is_taken_keeps_his_own(lobby: Open) -> None:
    game = lobby(mine=["europe"])
    assert session.enter_lobby(game, None, ["south_asia"]), "it is taken"
    assert game.seat.territories == ["europe"], "that is what the answer shows"
    game.clock.sleep(1.0)
    assert game.seat.territories == ["europe"]


@defect("session.py:102-122", "where a team has one territory, the second that is named takes the place of the first. `enter_lobby` waits two seconds for both, sees "
                              "that it does not have them, and returns no remark: `defcon lobby --territory europe --territory africa` ends in Africa, and with 0")
def test_more_land_than_a_team_can_have_is_told(lobby: Open) -> None:
    game = lobby()
    remarks = session.enter_lobby(game, None, ["europe", "africa"])
    assert game.seat.territories == ["africa"], "that is how the game does it"
    assert remarks


@defect("session.py:92-93", "every phase but the lobby is taken for a match that runs. Without a match, `defcon lobby --territory europe` prints `Not in a match.` and "
                            "below it `The match is running already, so nothing can be changed any more.` It says the same when the match is over")
@pytest.mark.parametrize("phase", ["idle", "finished"])
def test_a_match_that_is_not_there_is_not_said_to_run(lobby: Open, phase: str) -> None:
    [remark] = session.enter_lobby(lobby(phase), None, ["europe"])
    assert "running" not in remark


@pytest.fixture
def tool(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[Lobby], Callable[..., str]]]:
    """The tool `lobby` of the MCP server, in this lobby."""
    cockpits: list[Cockpit] = []

    def sit(game: Lobby) -> Callable[..., str]:
        monkeypatch.setattr(launcher, "connect_or_start", lambda *_, **__: (game, None))
        cockpits.append(Cockpit())
        choose = next(entry for entry in all_tools(cockpits[-1]) if entry.name == "lobby")
        return lambda **wish: choose.call(wish).text

    yield sit
    for cockpit in cockpits:
        cockpit.close()


@defect("mcp_server.py:378-395, session.py:98-101", "a model can name one territory, and with it gives back every other. In a match with two for each team it names "
                                                    "Europe, then Africa, and has Africa alone, without a word about Europe. `europe, africa` is refused: there is no "
                                                    "such territory. So it never gets the land that it wants")
def test_a_model_can_take_all_the_land_that_a_team_can_have(lobby: Open, tool: Callable[[Lobby], Callable[..., str]]) -> None:
    """Three players with two territories each fill the map."""
    game = lobby(each=2)
    assert session.enter_lobby(game, None, ["europe", "africa"]) == [] and game.seat.territories == ["europe", "africa"], "a program gets both"
    held = []
    for words in (["europe", "africa"], ["europe, africa"]):
        game = lobby(each=2)
        choose = tool(game)
        for word in words:
            with contextlib.suppress(ToolFailure):
                choose(territory=word)
        held.append(sorted(game.seat.territories))
    assert ["africa", "europe"] in held
