"""The player as a commander: a model that gives the orders, and rules that carry them out.

The full player (brain.py) gives a model every tool and lets it issue every order. That takes 7,000 to 10,000 tokens before the first one, a model that does
not lose its way in them, and a computer that reads them quickly. Here the work is divided. The rules (autopilot.py) are the reflexes: they build, sail,
scout, defend and fire, second by second, under the standing orders that are in force (doctrine.py). The model is the head. It is consulted at the
moments that matter, looks at a short brief and a picture of the war, and answers with the orders that it wants changed, a line for the chat if it
likes, and a note to itself.

So the match never depends on how fast the model is, a slow one is still a full opponent, and one that fails leaves its last orders behind. There
is no conversation that grows: everything that the model has to remember is in its note and in the brief. A consultation costs the same at the end
of a match as at its beginning, about 1,000 tokens, or 2,000 with a picture, and fits into the smallest window that servers use.

Whoever plays needs one method, `ask`: one question, one answer, held to a JSON Schema (see `ChatCompletions.ask`).
"""

from __future__ import annotations

import time
from typing import Any

from .. import doctrine
from ..board import city_ref
from ..doctrine import Doctrine, Moment
from ..errors import DefconError
from ..eyes import visual_tokens
from ..models import Status
from ..tooling import Tool, ToolFailure
from . import brief, persona
from .brain import Player
from .budget import Usage, estimate_tokens
from .model import Message, ModelFailure, Reply, ToolCall
from .orders import Field, Question, Unreadable, read

ANSWER = 400                        # Tokens, for a model that does not think first
THOUGHTS = 6000                     # Tokens on top of it for one that does
RHYTHM = 300.0                      # Game seconds between consultations at DEFCON 1 while nothing special happens and there is something left to fire.
                                    # Up to three times as long when the model has changed nothing the last times
BREATH = 60.0                       # Game seconds between two consultations at least
SILENCE = 600.0                     # Game seconds after which the model is asked for a line again, without an occasion
HEAVY = 8e6                         # People. Such a loss since the last consultation is worth another one
NAMED = 3                           # Cities of each enemy that can be named in an order, the largest
LATE = 20.0                         # Game seconds. A model whose answers take longer than that is told so, and gets no picture when every second counts


class Commander(Player):
    """`model` must know how to answer one question (`ask`)."""

    mode = "full"                                   # The rules never rest

    def __init__(self, *arguments: Any, **options: Any) -> None:
        super().__init__(*arguments, **options)
        self.note = ""
        self.system = ""
        self._question = Question()
        self._deals: dict[str, tuple[str, str | None, int | None]] = {}
        self._answer_to = "all"                     # Who hears what the model says next
        self._now_asked = ("", 0, 0)                # The present question: its moment, the last event in it, and DEFCON. It counts once there is an answer
        self._seen = 0                              # The last event that the model has heard of
        self._level = 0                             # DEFCON at the last consultation
        self._took = 0.0                            # Game seconds that went by while the model thought about its last answer
        self._said: set[str] = set()
        self._spoke_at = -1e9                       # Game time
        self.settings.min_game_gap = max(self.settings.min_game_gap, BREATH)

    # -----------------------------------------------------------------------------------------------------------------
    # When it is asked

    def _make_tools(self) -> list[Tool]:
        """What the model's own words and agreements are carried out with. It never hears of them. The seat keeps a logbook from here on: who
        wants to know what the orders did reads it beside the recording of the match."""
        if self.cockpit.logbook is None:
            self.cockpit.keep_logbook(self.journal.beside("logbook.jsonl"))
        return self.cockpit.tools(("diplomacy", "chat"))

    def _moment(self) -> Moment | None:
        """What is worth a question now: the turning points of every match, and whatever this one brings."""
        board = self.cockpit.board
        found = self.cockpit.moment(mark=False)
        if found:
            return found
        if brief.spoken_to(board, self._seen)[0]:
            return Moment("chat", "Another player has spoken to you.", ("first", "spare", "release"))
        lost = brief.losses(board, self._seen)
        if sum(lost.values()) >= HEAVY:
            return Moment("loss", f"You have lost {brief.people(sum(lost.values()))} people since your last orders.", ("first", "aim", "silos"))
        if any(event.seq > self._seen and event.event == "vote" for event in board.events):
            return Moment("vote", "There is a vote.", ("first", "spare"))
        if board.state.defcon == 1 and board.time - self._turn_time >= RHYTHM * min(3, 1 + self._idle) and brief.Arsenal.of(board).total:
            return Moment("time", "Some minutes have passed. Do your orders still fit?", ("first", "spare", "aim", "silos"))
        return None

    def _pause(self) -> None:
        """Lets the match run until something is worth a question. The staff works meanwhile, in the thread that keeps watch (cockpit.py)."""
        cockpit, settings = self.cockpit, self.settings
        while True:
            self._gather()
            board = cockpit.board
            if cockpit.trouble and not cockpit.client.connected:
                raise DefconError(f"The game client is gone: {cockpit.trouble}", "connection_lost")
            if board.status.phase != "playing":
                return
            if self.away_until is not None:
                if time.monotonic() >= self.away_until:
                    return
            elif not self.gone and time.monotonic() - self._turn_ended >= settings.min_gap and board.time - self._turn_time >= settings.min_game_gap and self._moment():
                return
            time.sleep(0.25)

    # -----------------------------------------------------------------------------------------------------------------
    # What it is asked

    def _compose(self) -> Message:
        assert self.model is not None
        cockpit, settings = self.cockpit, self.settings
        self.turn += 1
        with cockpit.lock:
            cockpit.board.refresh()
            toolbox = cockpit.toolbox
            toolbox.pictures = self.model.sees and settings.eyes_every > 0
            urgent = self._took > LATE and getattr(self._moment(), "name", "") == "dead_hand_counts"
            picture = self._picture() if toolbox.pictures and (self.turn - 1) % settings.eyes_every == 0 and not urgent else None
            if not self.system:
                me = cockpit.board.state.me
                self.system = persona.commander_prompt(settings.name, settings.personality, brief.lands_of(me.territories if me else []))
                self.journal.write("system", *self._now(), text=self.system, tools=["one question at a time"])
            text = self._brief(picture is not None)
        self._fresh = self._missed = False
        self._gather()                              # What the staff did goes into the log. The brief says what came of it
        self._reported, self._meanwhile = [], []
        return Message([], text, [picture] if picture else [])

    def _brief(self, pictured: bool = False) -> str:
        """The brief with its question. Remembers what the question was about, to understand the answer."""
        board, since = self.cockpit.board, self._seen
        moment = self._moment() or Moment("time", "Do your orders still fit?", ("first", "spare", "aim", "silos"))
        spoken, self._answer_to = brief.spoken_to(board, since)
        self._deals = brief.deals(board)
        happened, said = brief.news(board, since), brief.chat(board, since)
        orders = self.cockpit.autopilot.doctrine
        lines = [
            brief.headline(board),
            f"WHY YOU ARE ASKED: {moment.why}",
            f"The match does not wait for you. Your last answer took {brief.minutes(self._took)} of it." if self._took > LATE else "",
            *brief.standing(board, brief.losses(board, 0), NAMED),
            brief.incoming(board),
            brief.Arsenal.of(board).text() if board.state.defcon <= 3 else "",
            f"NEWS: {'; '.join(happened)}." if happened else "",
            *(["CHAT, words of other players:", *(f"  {line}" for line in said)] if said else []),
            "The picture shows the map as your side sees it. Every team has its colour, see the list in the corner." if pictured else "",
            " ".join(["YOUR ORDERS IN FORCE:", *(orders.sentences(self.cockpit._name).values() or ["None yet, your staff does what usually works best."])]),
            f'YOUR NOTE from last time: "{self.note}"' if self.note else "",
        ]
        wanted = (*moment.orders, "dead_hand") if moment.name == "before_defcon_1" else moment.orders       # Who may be too slow has to say so before the war
        fields = [brief.why_field(), *self._order_fields(tuple(dict.fromkeys(wanted)), orders)]
        if self._deals:
            fields.append(brief.deal_field(self._deals))
        fields.append(brief.note_field())
        talks = self.settings.chat and self.settings.personality.strip().lower() != "silent"
        if talks and (spoken or self.turn == 1 or board.state.defcon != self._level or board.time - self._spoke_at > SILENCE):
            fields.append(brief.say_field(spoken))
        self._question = Question(fields)
        self._now_asked = (moment.name, brief.last_seq(board.events) or since, board.state.defcon)
        return "\n".join([*filter(None, lines), "", self._question.words()])

    def _names(self) -> list[str]:
        """What the lists of an order can hold: the enemies, and the largest cities of each, which the brief names."""
        board = self.cockpit.board
        teams = [f"t{team.id}" for team in board.enemies()]
        return teams + [city_ref(city.id) for team in board.enemies() for city in brief.largest(board, team.id, NAMED)] if board.state.defcon <= 2 else teams

    def _order_fields(self, wanted: tuple[str, ...], orders: Doctrine) -> list[Field]:
        """The orders that are worth a thought now, in the words of the doctrine, with what is in force."""
        names, now = self._names(), orders.to_dict()
        parts = doctrine.schema(names)["properties"]
        found = []
        for name in wanted:
            part, value = parts[name], now[name]
            listed = part.get("type") == "array"
            if listed and not names:
                continue
            force = f" In force: {', '.join(value) or 'none'}." if listed else f" In force: {value}."
            found.append(Field(name, f"{part.get('description', '').rstrip('.')}.{force}", tuple(part["items"]["enum"] if listed else part["enum"]), many=4 if listed else 0, optional=True))
        return found

    # -----------------------------------------------------------------------------------------------------------------
    # What it answers

    def _converse(self, message: Message) -> None:
        """Asks once, and once more if there was no decision in the answer."""
        assert self.model is not None
        question, asked = self._question, message
        began = self.cockpit.board.time
        for last in (False, True):
            self._undelivered = asked
            self._account(asked)
            if self.pace.still:
                self.pace.think()
            reply: Reply = self.model.ask(self.system, asked, self._patience, question.schema(), self._room())    # type: ignore[attr-defined]
            self._undelivered = Message()
            self._heard(reply)
            if reply.stop == "refusal":
                raise ModelFailure("The model declined to answer.", "rejected")
            try:
                decision, remarks = read(reply.text, question)
                break
            except Unreadable as error:
                self.journal.write("note", *self._now(), text=f"That answer had no decision in it: {error}")
                if last:
                    raise ModelFailure("The model gave no usable answer twice.", "rejected") from None
                asked = Message([], f"{message.text}\n\nYour last answer could not be used. {error} Write the JSON object and nothing else.", message.pictures)
        for remark in remarks:
            self.journal.write("note", *self._now(), text=f"Left out of the answer: {remark}.")
        self._took = max(0.0, self.cockpit.board.time - began)
        self._obey(decision)

    def _room(self) -> int:
        """Tokens for an answer."""
        return ANSWER if getattr(self.model, "effort", None) == "none" else ANSWER + THOUGHTS

    def _obey(self, decision: dict[str, Any]) -> None:
        """Puts a decision into force."""
        moment, self._seen, self._level = self._now_asked
        self.cockpit.told(moment)
        self.cockpit.heard()                        # Also by an answer that changes nothing: the commander is there
        now = self.cockpit.autopilot.doctrine.to_dict()
        update = settled({name: value for name, value in decision.items() if name in now and value != now[name]}, now)
        if update:
            try:
                self.journal.write("orders", *self._now(), text=self.cockpit.command(update, by="model"), changed=update)
            except ToolFailure as error:
                self.journal.write("note", *self._now(), text=f"The orders stay as they are: {error.message}")
        if self.pace.still:
            self.pace.act()
        deal = self._deals.get(str(decision.get("deal")))
        if deal:
            action, team, vote = deal
            self._carry_out(ToolCall("deal", "diplomacy", {"action": action, "team": team, "vote": vote}))
        self.note = str(decision.get("note") or "") or self.note
        self._say(str(decision.get("say") or ""), self._answer_to)
        self._idle = 0 if update or deal else self._idle + 1

    def _say(self, text: str, to: str) -> None:
        if text and text.lower() not in self._said and not self._carry_out(ToolCall("say", "chat", {"text": text, "to": to})).failed:
            self._said.add(text.lower())
            self._spoke_at = self.cockpit.board.time

    # -----------------------------------------------------------------------------------------------------------------

    def _account(self, message: Message) -> None:
        """As in the full player, for a request that has no conversation before it."""
        assert self.model is not None
        seen = sum(visual_tokens(picture.width, picture.height) for picture in message.pictures) if self.model.sees else 0
        refusal = self.budget.refusal(Usage(estimate_tokens(self.system) + estimate_tokens(message.text) + seen, self._last_output))
        if refusal:
            raise ModelFailure(f"The model stops here: {refusal}.", "gone")
        if self.model.sees:
            self.budget.pictures += len(message.pictures)
            self.budget.picture_tokens += seen
        self.journal.write("saw", *self._now(), turn=self.turn, text=message.text, results=0,
                           pictures=[self.journal.picture(picture, visual_tokens(picture.width, picture.height)) for picture in message.pictures])

    def _farewell(self, status: Status, verdict: str, table: str) -> None:
        """One last question, if the model talks at all."""
        assert self.model is not None
        if self.settings.personality.strip().lower() == "silent":
            return
        question = Question([brief.say_field(False)])
        message = Message([], f"THE MATCH IS OVER. {verdict} Final scores: {table}.\nSay a last word to the others.\n\n{question.words()}")
        self._account(message)
        reply: Reply = self.model.ask(self.system, message, self._patience, question.schema(), self._room())     # type: ignore[attr-defined]
        self._heard(reply)
        try:
            self._say(str(read(reply.text, question)[0].get("say") or ""), "all")
        except Unreadable:
            pass


def settled(update: dict[str, Any], now: dict[str, Any]) -> dict[str, Any]:
    """An update without contradictions between `first` and `spare`. The newer order counts: whoever is to be hit first now is no longer spared, and the
    other way round. What is in both lists of the same update is in neither, because nobody can say what was meant."""
    first, spare = update.get("first"), update.get("spare")
    if first is not None and spare is not None:
        both = set(first) & set(spare)
        return {**update, "first": [name for name in first if name not in both], "spare": [name for name in spare if name not in both]}
    if first is not None and set(first) & set(now["spare"]):
        return {**update, "spare": [name for name in now["spare"] if name not in first]}
    if spare is not None and set(spare) & set(now["first"]):
        return {**update, "first": [name for name in now["first"] if name not in spare]}
    return update
