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

With a voice (voice.py) the commander says nothing in the chat himself. The voice answers everybody between two consultations, tells him what was said and agreed, and has him
consulted when that changes something. Without one, as on a computer that needs a minute for every answer, he writes a line for the chat beside his orders. When somebody has spoken to
him and nothing else is new he gets a question about nothing but the talk, a third as long, and says in his answer whether he wants to change his orders because of it.
"""

from __future__ import annotations

import time
from typing import Any

from .. import doctrine, geo
from ..board import city_ref
from ..doctrine import Doctrine, Moment
from ..errors import DefconError
from ..eyes import visual_tokens
from ..models import Picture, Status
from ..report import quote, read_chat
from ..tooling import Tool, ToolFailure
from . import brief, persona
from .brain import AWAY, IN_SHORT, Player
from .budget import Usage, estimate_tokens
from .model import Message, ModelFailure, Reply, ToolCall
from .orders import NOTE_LIMIT, WHY_LIMIT, Field, Question, Unreadable, read
from .voice import Notes

ANSWER = 400                        # Tokens, for a model that does not think first
THOUGHTS = 6000                     # Tokens on top of it for one that does
LATELY, LATELY_ROOM = 3, 160        # Decisions that come back with every question, and their tokens at most. A model that sees what it has ordered and why holds on to it
COURSE, SHORT_COURSE = 450, 250     # Tokens for the whole course of the match, after a new start and once in a while. The second where the server holds little
NOTEBOOK, EARLIER = 200, 200        # And for the notebook of this match, and what it says about earlier ones
LITTLE = 6000                       # Tokens
RHYTHM = 300.0                      # Game seconds between consultations at DEFCON 1 while nothing special happens and there is something left to win.
                                    # Up to three times as long when the model has changed nothing the last times
BREATH = 60.0                       # Game seconds between two consultations at least
SILENCE = 600.0                     # Game seconds after which the model is asked for a line again, without an occasion
WORTH = 1e6                         # People. When no enemy has more of them left, or we have nothing left to fire, there is nothing to decide any more
HEAVY = 8e6                         # People. Such a loss since the last consultation is worth another one
NAMED = 3                           # Cities of each enemy that can be named in an order, the largest. Two each when there are more than three enemies
URGENT = ("dead_hand_counts", "before_defcon_1")        # Moments that come before the news that somebody has launched
LATE = 20.0                         # Game seconds. A model whose answers take longer than that is told so
COUNTDOWN = 120.0                   # Game seconds before the dead hand would strike at which the model is asked at the latest. The hand is there for a commander who does not
                                    # answer, not for one whom nobody has asked


class Commander(Player):
    """`model` must know how to answer one question (`ask`). `looks`: whether it may choose what it sees with the next question."""

    mode = "full"                                   # The rules never rest

    def __init__(self, *arguments: Any, looks: bool = True, **options: Any) -> None:
        super().__init__(*arguments, **options)
        self.looks = looks
        self._brevity = len(IN_SHORT) - 1           # His instructions are as short as they can be
        self._look: list[str] = []                  # What it wants to see with the next question
        self._saw: list[str] = []                   # And what it had asked for when it got the present one
        self.note = ""
        self.system = ""
        self._question = Question()
        self._deals: dict[str, tuple[str, str | None, int | None]] = {}
        self._answer_to = "all"                     # Who hears what the model says next
        # The present question: its moment, the last event in it, DEFCON, who has launched by then, and our allies. It counts once there is an answer
        self._now_asked: tuple[str, int, int, set[int], set[int]] = ("", 0, 0, set(), set())
        self._seen = 0                              # The last event that the model has heard of
        self._level = 0                             # DEFCON at the last consultation
        self._warned: set[int] = set()              # Enemies whose first launch the model has heard of
        self._then_allies: set[int] = set()
        self._grave = False                         # The dead hand counted, or had struck, when the model was asked
        self._then: dict[str, Any] = {}             # The orders that were in force when it was asked
        self._took = 0.0                            # Game seconds that went by while the model thought about its last answer
        self._said: dict[str, set[str]] = {}        # What was said, and to whom
        self._mine: list[brief.Said] = []           # The same in the order in which it was said
        self._notes = Notes()                       # What he must not forget of the others, if he talks with them himself
        self._read = self._reads = 0                # The last word of the others that he has answered, and the last one in the present question
        self._talking = False                       # The present question is about nothing but the talk
        self._rethink = ""                          # Why he wants to change his orders after a talk
        self._ordered_at = 0.0                      # Game time at which he was asked for orders the last time
        self._spoke_at = -1e9                       # Game time
        self.settings.min_game_gap = max(self.settings.min_game_gap, BREATH)
        self._reminded = 0.0                        # Game time of the present question, if the course of the match is in it
        if self.memory:                             # Perhaps he was here before, and only the program was started again
            self.note, self._mine = self.memory.last_note, self.memory.own_words()[-40:]
            for when, text in self.memory.about_others() if not self.voice else ():
                self._notes.add(when, text)

    # -----------------------------------------------------------------------------------------------------------------
    # When it is asked

    def _make_tools(self) -> list[Tool]:
        """What the model's own words and agreements are carried out with. It never hears of them. The seat keeps a logbook from here on: who
        wants to know what the orders did reads it beside the recording of the match."""
        self.cockpit.led = True                         # The rules build only when he has been heard, so that his first orders decide where
        path = self.journal.beside("logbook.jsonl")
        if self.cockpit.logbook is None and path is not None:           # Who wants no log of the match wants no logbook either
            self.cockpit.keep_logbook(path)
        if self.settings.orders:
            self.journal.write("orders", *self._now(), text=self.cockpit.command(self.settings.orders, by="leadership"), changed=self.settings.orders, by="leadership")
            self.cockpit.autopilot.heard = None         # They were not his. He has said nothing yet
        self._take_up_orders()
        return self.cockpit.tools(("diplomacy", "chat"))

    def _moment(self) -> Moment | None:
        """What is worth a question now: the turning points of every match, and whatever this one brings."""
        board = self.cockpit.board
        if self.cockpit.autopilot.dead_hand_fired is not None or self._strike():
            return Moment("dead_hand_struck", " ".join(self._strike()) or "The dead hand has struck in your place.", ("release", "first", "spare", "silos"))
        total = brief.Arsenal.of(board).total
        to_win = total and any(team.population >= WORTH for team in board.enemies())
        found = self.cockpit.moment(mark=False) if to_win or board.state.defcon > 1 else None       # Whoever has nothing to fire, or nobody to hit, has nothing to decide
        if found and found.name in URGENT:
            return found
        new = self._launching() - self._warned
        if new and to_win:
            who = " and ".join(f"t{team} {board.team_name(team)}" for team in sorted(new))
            return Moment("launch", f"{who} {'has' if len(new) == 1 else 'have'} launched nuclear missiles, for the first time in this match.", ("release", "first", "spare", "silos"))
        if found:
            return found
        allies = self._allies()
        if allies != self._then_allies and self._level:                     # Whoever is thrown out of an alliance is told by nobody else
            changed = [f"t{team} {board.team_name(team)} is {'your ally now' if team in allies else 'not your ally any more'}" for team in sorted(allies ^ self._then_allies)]
            return Moment("alliance", f"{', and '.join(changed)}.", ("first", "spare", "release"))
        if self._talks():
            assert self.voice is not None
            if self.voice.wakes():
                return Moment("chat", f"You have talked with the others, and this came of it: {quote(self.voice.calls, 240)}", ("first", "spare", "release"))
        elif self._rethink:
            return Moment("talk", self._rethink, ("first", "spare", "release"))
        elif brief.spoken_to(board, self._read)[0]:
            return Moment("chat", "Another player has spoken to you.", ("first", "spare", "release"))
        lost = brief.losses(board, self._seen)
        if sum(lost.values()) >= HEAVY and total:
            return Moment("loss", f"You have lost {brief.people(sum(lost.values()))} people since your last orders.", ("first", "spare", "aim", "silos"))
        open_votes = {vote.get("vote") for vote in board.state.votes}       # The game also tells how a vote has ended, and then there is nothing to decide
        if any(event.seq > self._seen and event.event == "vote" and event.data.get("result") is None and event.data.get("by") != board.me and event.data.get("vote") in open_votes
               for event in board.events):
            return Moment("vote", "There is a vote.", ("first", "spare"))
        if board.state.defcon == 1 and board.time - self._ordered_at >= RHYTHM * min(3, 1 + self._idle) and to_win:
            return Moment("time", "Some minutes have passed. Do your orders still fit?", ("first", "spare", "aim", "silos"))
        left = self._hand_in()
        if left is not None and left <= COUNTDOWN:
            return Moment("dead_hand_counts", f"Your land is hit and the dead hand is armed. It fires in {max(0.0, left):.0f} s unless you answer.", ("release", "first"))
        return None

    def _talks(self) -> bool:
        """Whether somebody else speaks for us in the chat."""
        return self.voice is not None and self.voice.off is None

    def _intent(self) -> list[str]:
        """What the commander is up to, for the part that talks."""
        cockpit = self.cockpit
        orders = " ".join(cockpit.autopilot.doctrine.sentences(cockpit._name).values())
        return [self.note, f"Your orders in force: {orders}" if orders else ""]

    def _strike(self) -> list[str]:
        """What the seat has said about the dead hand since the model last heard anything: that it has struck, what had left when the commander was back, and what was stopped."""
        return [text for text in self._meanwhile if "dead hand" in text.lower()]

    def _hand_in(self) -> float | None:
        """Game seconds until the dead hand strikes, unless the model is heard before. None: it does not count."""
        at = self.cockpit.autopilot.dead_hand_at
        return None if at is None else at - self.cockpit.board.time

    def _allies(self) -> set[int]:
        return {team.id for team in self.cockpit.board.state.teams if team.ally}

    def _launching(self) -> set[int]:
        """Enemies that have launched missiles."""
        board = self.cockpit.board
        enemies = {team.id for team in board.state.teams if not team.ally}
        return {launch.team for launch in board.launches if launch.team in enemies}

    def _pause(self) -> None:
        """Lets the match run until something is worth a question. The staff works meanwhile, in the thread that keeps watch (cockpit.py)."""
        cockpit, settings = self.cockpit, self.settings
        while True:
            self._gather()
            board = cockpit.board
            try:
                if cockpit.trouble:                 # So says the watch. If the game does not answer us either, it is away: it gets the time that every player gives it
                    with cockpit.lock:
                        board.refresh()
                self._game_gone = None
            except AWAY as error:
                try:
                    self._bear(error)
                except AWAY:
                    raise DefconError(f"The game client is gone: {error.message}", "connection_lost") from None
                continue
            if board.status.phase != "playing":
                return
            if self.away_until is not None:
                if time.monotonic() >= self.away_until:
                    return
            elif not self.gone and time.monotonic() - self._turn_ended >= settings.min_gap:
                left = self._hand_in()
                urgent = left is not None and left <= COUNTDOWN or cockpit.autopilot.dead_hand_fired is not None or bool(self._strike() or self._rethink)
                rested = urgent or board.time - self._turn_time >= settings.min_game_gap
                if rested and self._moment():
                    return
            if self.voice and not self.voice.beside and self.away_until is None:
                self.voice.step()                   # A server at home does one thing at a time, and the war comes first
            time.sleep(0.25)

    # -----------------------------------------------------------------------------------------------------------------
    # What it is asked

    def _compose(self) -> Message:
        assert self.model is not None
        cockpit, settings = self.cockpit, self.settings
        self.turn += 1
        if not self.system:
            me = cockpit.board.state.me
            self.system = persona.commander_prompt(settings.name, settings.personality, brief.lands_of(me.territories if me else []), model=self.model.name, own=settings.own)
            self.journal.write("system", *self._now(), text=self.system, tools=["one question at a time"])
        if cockpit.autopilot.dead_hand_fired is not None and self._line_is_back():
            cockpit.heard()                         # So he is back in command, and the seat says what had left and what is stopped
        with cockpit.lock:
            cockpit.board.refresh()
            toolbox = cockpit.toolbox
            toolbox.pictures = self.model.sees and settings.eyes_every > 0
            toolbox.eyes.width, toolbox.eyes.height = settings.picture or (None, None)
            toolbox.on_chat = toolbox.on_chat or self._heard_myself         # A voice keeps the talk itself
            self._talking = self._only_talk()
            picture, shows = self._see() if not self._talking and toolbox.pictures and ((self.turn - 1) % settings.eyes_every == 0 or self._look) else (None, "")
            self._gather()                          # What the staff did goes into the log. The brief says what came of it, and repeats only what concerns the dead hand
            text = self._talk() if self._talking else self._brief(shows if picture else "")
            self._voiced = self.voice.take() if self.voice else []          # It stands in the brief
        self._fresh = self._missed = False
        self._reported, self._meanwhile = self._strike(), []
        return Message([], text, [picture] if picture else [])

    def _line_is_back(self) -> bool:
        """Whether the model answers at all, asked in as few words as possible. After a strike the dead hand lets go for a commander who is really there, and not for a server
        that is still dead or only just starting."""
        assert self.model is not None
        question = Question([Field("back", "yes, if you can read this", ("yes",))])
        message = Message([], f"Your line was cut. Is it back?\n\n{question.words()}")
        self._now_asked = ("is_the_line_back", *self._now_asked[1:])
        try:
            self._account(message)
            self._heard(self.model.ask(self.system, message, self._patience, question.schema(), 20))        # type: ignore[attr-defined]
            return True
        except ModelFailure:
            return False

    def _see(self) -> tuple[Picture | None, str]:
        """The picture for this question, and what it shows: the one that the model has asked for, or the whole world."""
        wish, self._look, self._saw = self._look, [], []
        place = next((word for word in wish if word != brief.GLOBE and word not in brief.OVERLAYS), "me" if wish else "")
        if not place:
            return self._picture(), brief.shown()
        globe, layer = brief.GLOBE in wish, next((word for word in wish if word in brief.OVERLAYS), "")
        lon, lat, zoom = self._vantage(place, globe)
        eyes, size = self.cockpit.toolbox.eyes, self.settings.picture
        width, height = (None, None) if not size or not globe else (round((size[0] * size[1] * 1.6) ** 0.5), round((size[0] * size[1] / 1.6) ** 0.5))       # A globe is round
        try:
            picture = eyes.look(lon, lat, zoom, brief.GLOBE if globe else "map", [layer] if layer else None, width=width, height=height)
        except DefconError as error:
            self.journal.write("note", *self._now(), text=f"It asked to see {' '.join(wish)}, and that did not work: {error.message}")
            picture = None
        if picture is None:
            return self._picture(), brief.shown()
        self._saw = wish
        return picture, brief.shown(self._words_for(place), globe, lon, lat, zoom, layer)

    def _vantage(self, place: str, globe: bool) -> tuple[float, float, float]:
        """Where to look down at, and how closely, so that all of a place is in the picture. The way between two lands is the short one, across the pole if need be."""
        board = self.cockpit.board
        if place.startswith("c"):
            city = next((city for city in board.state.cities if city_ref(city.id) == place), None)
            if city:
                return city.lon, city.lat, 5.0
        teams = [board.me if name == "me" else int(name[1:]) for name in place.split("-") if name == "me" or name[1:].isdigit()]
        lands = [[(city.lon, city.lat) for city in board.state.cities if city.team == team] or [(0.0, 0.0)] for team in teams or [board.me]]
        lon, lat = geo.middle([geo.middle(land) for land in lands])
        far = max(geo.distance(lon, lat, *spot) for land in lands for spot in land)
        return lon, lat, round(2 * max(1.0, min(4.0, 90.0 / (far + 5.0) if globe else 125.0 / (far + 10.0)))) / 2

    def _words_for(self, place: str) -> str:
        names = ["your land" if name == "me" else self.cockpit._name(name) for name in place.split("-")]
        return f"the way between {' and '.join(names)}" if len(names) > 1 else names[0]

    def _brief(self, shows: str = "") -> str:
        """The brief with its question. Remembers what the question was about, to understand the answer. `shows`: what the picture beside it shows, if there is one."""
        board, since = self.cockpit.board, self._seen
        moment = self._moment() or Moment("time", "Do your orders still fit?", ("first", "spare", "aim", "silos"))
        spoken, self._answer_to = brief.spoken_to(board, self._read)
        self._deals = brief.deals(board)
        happened, said = brief.news(board, since), brief.chat(board, since, mine=self._mine)
        orders, left = self.cockpit.autopilot.doctrine, self._hand_in()
        harm = brief.losses(board, 0)
        odd = brief.contradictions(board, orders, harm)
        told = orders.sentences(self.cockpit._name)
        told = {name: told[name] for name in sorted(told, key=lambda name: name not in ("release", "dead_hand"))}      # What holds the missiles comes first
        lines = [                                   # What it had in mind comes before what has happened: the last thing that it reads counts most
            brief.headline(board),
            f"WHY YOU ARE ASKED: {moment.why}",
            f"Your land is hit, and the dead hand fires in {max(0.0, left):.0f} s unless you answer." if left is not None and moment.name not in ("dead_hand_counts", "dead_hand_struck") else "",
            f"The match does not wait for you. Your last answer took {brief.minutes(self._took)} of it." if self._took > LATE else "",
            "" if self.turn > 1 else "You have commanded this match until now, and were interrupted. Your own orders are in force again." if self._goes_on else
            "Your leadership gave the orders below before you took command. They hold until you change them, and you may." if self.settings.orders else "",
            " ".join(["YOUR ORDERS IN FORCE:", *(told.values() or ["None yet, your staff does what usually works best."])]),
            f'YOUR NOTE from last time, before all that follows: "{self.note}"' if self.note else "",
            *self._past(),
            *brief.standing(board, harm, self._named(), persona.kinds(board.status, self.settings.knows)),
            brief.incoming(board),
            brief.Arsenal.of(board).text() if board.state.defcon <= 3 else "",
            f"NEWS: {'; '.join(happened)}." if happened else "",
            *(["CHAT, words of other players:", *(f"  {line}" for line in said)] if said else []),
            *self._of_the_talk(),
            shows,
            *(["YOUR STAFF POINTS OUT:", *(f"  {line}" for line in odd)] if odd else []),
        ]
        wanted = self._worth_asking(moment, orders)
        fields = [brief.why_field(), *self._order_fields(tuple(dict.fromkeys([*wanted, *(["spare"] if odd and orders.spare else [])])), orders)]
        if self._deals:
            fields.append(brief.deal_field(self._deals))
        if self.looks and self.cockpit.toolbox.pictures:
            others = [f"t{team.id}" for team in board.state.teams]
            fields.append(brief.look_field(["me", *others, *(f"me-{name}" for name in others), *(name for name in self._names() if name.startswith("c"))]))
        fields.append(brief.note_field())
        talks = self.settings.chat and self.settings.personality.strip().lower() != "silent" and not self._talks()
        if talks and (spoken or self.turn == 1 or board.state.defcon != self._level or board.time - self._spoke_at > SILENCE):
            fields.append(brief.say_field(self._reader() if spoken else ""))
        self._question = Question(fields)
        self._now_asked = (moment.name, brief.last_seq(board.events) or since, board.state.defcon, self._launching(), self._allies())
        self._reads = self._now_asked[1]
        self._then, self._grave = orders.to_dict(), left is not None or moment.name == "dead_hand_struck"
        return "\n".join([*filter(None, lines), "", self._question.words()])

    def _past(self) -> list[str]:
        """What he has decided so far and why, from his memory. There is nothing that a model could hold together from one question to the next: it knows what stands in the brief. So
        his last decisions stand in every one, and the course of the whole match, with his notebook, in the first after a new start and then once in a while."""
        memory, now, every = self.memory, self.cockpit.board.time, 60 * self.settings.refresh
        self._reminded = 0.0
        if memory is None:
            return []
        if self._refreshed_at is None and not self._goes_on:            # He comes into this match for the first time
            self._reminded = max(now, 1.0)
            return [memory.earlier(EARLIER)]
        if self._refreshed_at is None or every and now - self._refreshed_at >= every:
            self._reminded = max(now, 1.0)
            window = getattr(self.model, "window", None)
            return [memory.notes(NOTEBOOK), memory.course(SHORT_COURSE if window and window < LITTLE else COURSE)]
        lately = memory.lately(LATELY, LATELY_ROOM)
        return ["WHAT YOU DECIDED LATELY:", *(f"  {line}" for line in lately)] if lately else []

    @property
    def notes(self) -> Notes:
        return self.voice.notes if self.voice else self._notes

    def _reader(self) -> str:
        """Who reads the answer, in words."""
        return {"all": "all", "allies": "your allies"}.get(self._answer_to) or self.cockpit._name(self._answer_to)

    def _heard_myself(self, text: str, to: str) -> None:
        """What we say ourselves, by whomever. The game tells it to all but us."""
        self._mine = [*self._mine, (self.cockpit.board.time, {"public": "all", "alliance": "allies"}.get(to.strip().lower(), to.strip().lower()), text)][-40:]

    def _only_talk(self) -> bool:
        """Whether nothing is new but what somebody has said. As long as the dead hand counts every question is about that too."""
        moment = self._moment()
        may_talk = self.settings.chat and self.settings.personality.strip().lower() != "silent"       # Who shall not talk is never asked for a line
        return may_talk and moment is not None and moment.name == "chat" and not self._talks() and self._hand_in() is None

    def _talk(self) -> str:
        """The question about nothing but the talk. What happened in the war meanwhile is told with the next question about orders, so nothing of it counts as heard."""
        board, orders = self.cockpit.board, self.cockpit.autopilot.doctrine
        said, (_, self._answer_to) = brief.chat(board, 0, 6, self._mine), brief.spoken_to(board, self._read)
        speakers = {f"t{who}" for who, _, _ in (read_chat(event) for event in board.events if event.seq > self._read and event.event == "chat") if who >= 0 and who != board.me}
        self._deals = brief.deals(board, speakers)
        sentences = orders.sentences(self.cockpit._name)
        told = [sentences[name] for name in ("release", "first", "spare") if name in sentences]
        lines = [
            f"{brief.headline(board).removeprefix('BRIEF at ')} Somebody has spoken to you, and nothing else is new.",
            "WHO SITS AT THE TABLE:", *(f"  {line}" for line in brief.table(board, brief.losses(board, 0), persona.kinds(board.status, self.settings.knows))),
            " ".join(["YOUR ORDERS IN FORCE, which nobody else knows:", *told]) if told else "",
            f'YOUR NOTE, which nobody else knows: "{self.note}"' if self.note else "",
            *self._of_the_talk(),
            "THE LAST WORDS IN THE CHAT, the newest at the end:", *(f"  {line}" for line in said),
        ]
        fields = [Field("why", "what he wants from you, and whether you believe him, in at most 12 words", limit=WHY_LIMIT), brief.say_field(self._reader()),
                  Field("remember", 'for your notes, at most 15 words: who has promised what, and how far you believe him, from 0 to 10. Or ""', limit=NOTE_LIMIT, usual=""),
                  Field("change", '"yes" if your orders have to change because of this, and you are asked for them at once, otherwise "no"', ("no", "yes"), usual="no")]
        if self._deals:
            fields.append(brief.deal_field(self._deals))
        self._question = Question(fields)
        self._now_asked, self._reads = ("chat", *self._now_asked[1:]), brief.last_seq(board.events)
        self._then, self._grave = orders.to_dict(), False
        return "\n".join([*filter(None, lines), "", self._question.words()])

    def _of_the_talk(self) -> list[str]:
        """What the voice has said, agreed and noted: what is new, and the notes from before that, as far as there is room for them. Whoever speaks himself knows the rest."""
        news = self.voice.news()[-6:] if self.voice else []
        notes = [note for note in self.notes.lines() if not any(line.endswith(note.partition("] ")[2]) for line in news)][-4:]
        return [*(["YOUR VOICE IN THE CHAT, since you were asked last:", *(f"  {line}" for line in news)] if news else []),
                *(["NOTED EARLIER about the others:", *(f"  {note}" for note in notes)] if notes else [])]

    def _worth_asking(self, moment: Moment, orders: Doctrine) -> tuple[str, ...]:
        """The orders of the moment, and those that a commander must be able to change whenever he is asked."""
        first = ["release"] if orders.release != "at_once" else []          # As long as he holds back, the first question is whether he still wants to
        first += ["dead_hand"] if orders.dead_hand == "armed" else []
        last = ["dead_hand"] if moment.name == "before_defcon_1" else []    # Who may be too slow has to say so before the war
        board = self.cockpit.board                      # At DEFCON 3 it is wise to hunt ships with the bombers. From DEFCON 1 on each of them can carry a nuclear missile
        last += ["bombers"] if board.state.defcon <= 2 and orders.bombers != "strike" and board.bombers_ready() else []
        return tuple(dict.fromkeys([*first, *moment.orders, *last]))

    def _named(self) -> int:
        """How many cities of each enemy are named. A brief about five enemies must not be twice as long as one about two."""
        return NAMED if len(self.cockpit.board.enemies()) <= 3 else NAMED - 1

    def _names(self) -> list[str]:
        """What the lists of an order can hold: the enemies, and the largest cities of each, which the brief names."""
        board = self.cockpit.board
        teams = [f"t{team.id}" for team in board.enemies()]
        return teams + [city_ref(city.id) for team in board.enemies() for city in brief.largest(board, team.id, self._named())] if board.state.defcon <= 2 else teams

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
            about = part.get("description", "").replace("[] for none", '["none"] for nobody').rstrip(".")
            force = f" In force: {', '.join(value) or 'none'}." if listed else f" In force: {value}."
            found.append(Field(name, f"{about}.{force}", (*part["items"]["enum"], "none") if listed else tuple(part["enum"]), many=4 if listed else 0, optional=True))
        return found

    # -----------------------------------------------------------------------------------------------------------------
    # What it answers

    def _converse(self, message: Message) -> None:
        """Asks once, and once more if there was no decision in the answer."""
        assert self.model is not None
        question, asked = self._question, message
        decision: dict[str, Any] = {}
        remarks: list[str] = []
        began = self.cockpit.board.time
        for last in (False, True):
            self._undelivered = asked
            self._account(asked)
            if self.pace.still:
                self.pace.think()
            with self._at_work():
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
        (self._reply if self._talking else self._obey)(decision)

    def _room(self) -> int:
        """Tokens for an answer."""
        return ANSWER if getattr(self.model, "effort", None) == "none" else ANSWER + THOUGHTS

    def _obey(self, decision: dict[str, Any]) -> None:
        """Puts a decision into force."""
        moment, self._seen, self._level, self._warned, self._then_allies = self._now_asked
        self._read, self._rethink = self._reads, ""
        self._refreshed_at = self._reminded or self._refreshed_at      # Only now it is certain that he has read it
        grave = self._grave or self._hand_in() is not None or self.cockpit.autopilot.dead_hand_fired is not None
        self.cockpit.told(moment)
        self.cockpit.heard()                        # Also by an answer that changes nothing: the commander is there. If the dead hand has struck meanwhile, his own orders are in force again
        now = self.cockpit.autopilot.doctrine.to_dict()
        named = settled({name: value for name, value in decision.items() if name in now}, now)      # Its own contradictions first, before anything is left out
        if not grave:
            # Small models repeat every order that they are shown. What was in force when it was asked is no decision about what a person at this seat has ordered since. But while
            # the dead hand counts or has struck, every word counts. In a real match "hold" and "do not fire yet" came 18 seconds after the strike and four minutes before the first
            # missile could leave, and were thrown away because they only repeated what had been in force
            named = {name: value for name, value in named.items() if value != self._then.get(name)}
        update = {name: value for name, value in named.items() if value != now[name] or grave and name in ("release", "dead_hand")}
        if update:
            try:
                self.journal.write("orders", *self._now(), text=self.cockpit.command(update, by="model"), changed=update, by="model")
            except ToolFailure as error:
                self.journal.write("note", *self._now(), text=f"The orders stay as they are: {error.message}")
        if self.pace.still:
            self.pace.act()
        dealt = self._deal(decision)
        if decision.get("note"):
            self.note = str(decision["note"])
            self.journal.write("noted", *self._now(), text=self.note)
        self._look = list(decision.get("look") or [])
        self._say(str(decision.get("say") or ""), self._answer_to)
        self._idle, self._ordered_at = 0 if update or dealt else self._idle + 1, self.cockpit.board.time

    def _reply(self, decision: dict[str, Any]) -> None:
        """What comes of a talk: a line, perhaps a deal and a note, and perhaps the question which orders fit now."""
        self._read = self._reads
        self.cockpit.heard()
        self._say(str(decision.get("say") or ""), self._answer_to)
        self._deal(decision)
        if self.notes.add(self.cockpit.board.time, str(decision.get("remember") or "")):
            self.journal.write("noted", *self._now(), text=str(decision["remember"]), about="others")
        if decision.get("change") == "yes":
            why = str(decision.get("why") or "")
            self._rethink = f"You have talked with {'the others' if self._answer_to == 'all' else self._reader()}, and want to change your orders because of it{f': {quote(why, 200)}' if why else '.'}"

    def _deal(self, decision: dict[str, Any]) -> bool:
        """Makes or breaks the agreement that was decided on."""
        deal = self._deals.get(str(decision.get("deal")))
        if deal:
            action, team, vote = deal
            self._carry_out(ToolCall("deal", "diplomacy", {"action": action, "team": team, "vote": vote}))
        return bool(deal)

    def _say(self, text: str, to: str) -> None:
        heard = self._said.setdefault(text.lower(), set())
        if not text or to in heard or to == "all" and heard:            # Small models repeat themselves. What was said to one player alone is nothing for everybody
            return
        if not self._carry_out(ToolCall("say", "chat", {"text": text, "to": to})).failed:
            heard.add(to)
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
        self.journal.write("saw", *self._now(), turn=self.turn, moment=self._now_asked[0], look=self._saw if message.pictures else [], text=message.text, results=0,
                           pictures=[self.journal.picture(picture, visual_tokens(picture.width, picture.height)) for picture in message.pictures])

    def _farewell(self, status: Status, verdict: str, table: str) -> None:
        """One last question, if the model talks at all."""
        assert self.model is not None
        if self.settings.personality.strip().lower() == "silent":
            return
        question = Question([brief.say_field(over=True)])
        message = Message([], f"THE MATCH IS OVER. {verdict} Final scores: {table}.\nSay a last word to the others.\n\n{question.words()}")
        self._now_asked = ("the_end", *self._now_asked[1:])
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
