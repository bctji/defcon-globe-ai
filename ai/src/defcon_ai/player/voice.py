"""The part of a player that talks: it sits at the chat of the game, listens to everybody, and answers within seconds, while the other part plays.

Somebody who thinks about the next move for half a minute, and speaks only when it is his turn, is no company. So the talk has a line of its own to the model, for small questions: who is at
the table and how the war stands, what the playing part intends, what is remembered of the others, the last lines, and what there is to be said now. The answer is one JSON object held to
a form, like the orders of a commander (orders.py): a thought for itself alone, who shall hear it, the line, a deal that it makes at once, what it must not forget, and a word to the
playing part, which wakes that up. What was said, agreed and noted stands in the next report of the playing part, so the two know of each other what they need to.

Models at a service answer on a thread of their own, beside the game. A server at home has one model that does one thing at a time, so there the talk gets its turn whenever the
playing part waits (`beside`). As long as it works on a line the model is there, so the dead hand keeps still (`at_work`). And where a line takes so long that the war has to wait for it,
the voice leaves the talking to the playing part.

Everybody at the table may be a language model. Two of them would thank each other until their owners are poor. So an answer to another program waits twice as long every time, as long as
no person speaks and nothing happens in the war, and the talk may use up only a share of the budget.
"""

from __future__ import annotations

import math
import random
import re
import threading
import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any, Callable, Collection, ContextManager, Mapping, Sequence

from ..board import Board
from ..cockpit import Cockpit
from ..errors import DefconError
from ..models import Status
from ..report import clock, quote, read_chat
from ..toolbox import tidy_chat
from . import brief, persona
from .budget import Budget, Usage, estimate_tokens
from .journal import Journal
from .model import Message, ModelFailure
from .orders import Field, Question, Unreadable, read

EAR = 1.2                       # Real seconds without a further word until somebody is answered: people write in pieces, and the game cuts long lines into pieces
PATIENCE = 5.0                  # But no longer than this after the first of them
CROWD = 4.0                     # Up to so many seconds more before a word to everybody that does not call us by name. When all answer at once, nobody has heard the others
AGAIN = 5.0                     # Real seconds until another program is answered. Twice as long every time, until a person speaks or something happens
BUSY = (10, 120.0)              # So many answers in so many real seconds are enough for anybody. More have to wait, like those to a program
OLD = 90.0                      # Real seconds after which a line is not answered any more: the talk has gone on. So programs thank each other five times, and not for ever
GAP = 60.0                      # Real seconds at least between two times that it speaks up by itself
STILL = (600.0, 240.0)          # Game seconds and real seconds without a word from anybody after which it may begin to talk
TOGETHER = 3.0                  # Real seconds within which two lines of the same person are one
HEAVY = 1e7                     # People. Such a loss is worth a word
LINES, NOTES = 24, 12           # How much of the talk it gets to read, and how many of its notes it keeps
SHARE = 0.4                     # Of the budget of a match. The rest is for the war
ANSWER, THOUGHTS = 500, 4000    # Tokens for an answer, and on top of it for a model that thinks first
SAY_LIMIT, NOTE_LIMIT = 340, 220            # Characters. Three lines of the chat, which is what the game shows of an answer
WAKE = 45.0                     # Real seconds between two times that the playing part is woken up. What it is told waits in its next report in any case
SLOWEST = 15.0                  # Real seconds that a line may take where the war has to wait for it. After two that took longer the voice leaves the talking to the playing part
RETRY = (15.0, 300.0)           # Real seconds until a model that is away is asked again: the first time, and at most
LAST_WAIT = 20.0                # And how long that may be when the match is over


class Notes:
    """What a player has noted about the others while he talked with them. All of it goes in and comes out here, so that it can move into a notebook that outlives the program."""

    def __init__(self, most: int = NOTES) -> None:
        self.most, self.kept = most, list[tuple[float, str]]()

    def add(self, time_: float, text: str) -> bool:
        """False if there is nothing in it that he does not know yet."""
        if not text or text.lower() in [kept.lower() for _, kept in self.kept]:
            return False
        self.kept = [*self.kept, (time_, text)][-self.most:]
        return True

    def lines(self) -> list[str]:
        """The oldest first, each with the time of the game."""
        return [f"[{clock(at)[:5]}] {text}" for at, text in self.kept]


def programs_of(knows: Mapping[str, str] | None) -> list[str]:
    """Those of whom somebody has said that they are no people."""
    return [name for name, what in (knows or {}).items() if persona.PROGRAM.search(what)]


@dataclass
class Line:
    """Something that was said."""

    who: str                    # "t1", "you", or the name of somebody who only watches
    to: str                     # "all", "allies", "you alone", and for what we say ourselves also "t1"
    text: str
    time: float                 # Of the game
    at: float                   # Real, on the monotonic clock
    begun: float = 0.0          # The same for the first piece of it


@dataclass
class Turn:
    """An answer that is due: to these lines, or to what has happened."""

    lines: list[Line] = field(default_factory=list)
    why: str = ""
    aloud: bool = False         # It is meant for everybody: a greeting, or the last words

    @property
    def channel(self) -> str:
        """Where an answer belongs, unless the model wants it otherwise."""
        if not self.lines:
            return "all"
        return self.lines[-1].who if self.lines[-1].to == "you alone" else self.lines[-1].to


class Voice:
    """`model` answers single questions (`ask`). `knows`: what the others are, by their names in the match (persona.seats). `own`: what somebody has written for this player.
    `programs`: the names of those who are no people, also where the model shall not know that: with them the talk has to come to an end by itself.
    `priced_as`: the name of the model, if it is another one than the budget has its prices for.

    `intends`: gives the lines in which the playing part says what it is up to. It sets this itself."""

    def __init__(self, cockpit: Cockpit, model: Any, budget: Budget, journal: Journal | None = None, *, name: str = "Claude", personality: str = persona.DEFAULT,
                 knows: Mapping[str, str] | None = None, programs: Collection[str] = (), own: str = "", beside: bool = True, timeout: float = 60.0, share: float = SHARE,
                 priced_as: str = "") -> None:
        self.cockpit, self.model, self.budget = cockpit, model, budget
        self.name, self.personality, self.knows, self.own = name, personality, knows, own
        self.beside, self.timeout, self.share, self.priced_as = beside, timeout, share, priced_as
        self.programs = {name.strip().lower() for name in [*programs, *programs_of(knows)]}
        self.intends: Callable[[], Sequence[str]] = lambda: ()
        self.clock: Callable[[], float] = time.monotonic        # Real seconds
        self.at_work: Callable[[], ContextManager[None]] = nullcontext          # Around every question. The playing part puts the sign of life of its only server here
        self.off: str | None = None         # Why it will not speak again in this match
        self.lines: list[Line] = []         # The whole talk, our own lines too. The game tells nobody what he has said himself
        self.notes = Notes()
        self.calls = ""                     # A word to the playing part that is worth a turn
        self.spent, self.paid = Usage(), 0.0
        self._journal = journal
        self._held: list[tuple[str, dict[str, Any]]] = []       # For the journal, which begins with the match, while the talk begins in the lobby
        self._open: list[Line] = []         # What others have said and nobody has answered yet
        self._news: list[str] = []          # What the playing part has not heard of yet
        self._heard: int | None = None      # Number of the last event that we have looked at. None: we have just come
        self._since = 0                     # And of the last one that we have spoken about
        self._told: set[str] = set()        # Occasions that have had their word
        self._extra: list[tuple[str, str]] = []                 # Occasions that somebody else has seen
        self._allies: set[int] | None = None
        self._bound: dict[int, int] = {}    # With whom we have an alliance or a ceasefire, and the last event before we saw that
        self._chain = 0                     # Answers to programs, one after the other
        self._answers: list[float] = []     # When we have answered anybody, for BUSY
        self._spoke_up = -1e9               # When it began to talk by itself the last time
        self._last = self.clock()           # When anybody said anything
        self._last_time = 0.0               # The same by the clock of the game
        self._not_before, self._retry = 0.0, RETRY[0]
        self._woke_at = -1e9                # When the playing part heard something of us the last time that was worth a turn
        self._stumbled = ""
        self._system = ""                   # What it was told last, for the journal
        self._slow = 0                      # Lines in a row that took too long
        self._crowd = 0.0                   # How long we let the others answer first
        self._phase = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -----------------------------------------------------------------------------------------------------------------
    # For the playing part

    def start(self) -> None:
        """Begins to listen, on a thread of its own if the model can do two things at a time. Otherwise somebody has to call `step` now and then."""
        if self.beside and self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="defcon-voice", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)        # An answer that is still on its way finds nobody who would say it

    def keep(self, journal: Journal) -> None:
        """Where it writes from now on. What it had to write before comes first."""
        with self.cockpit.lock:
            self._journal, held, self._held = journal, self._held, []
        for kind, data in held:
            journal.write(kind, **data)

    def said(self, text: str, to: str) -> None:
        """The playing part has said something itself, or its staff. The game shows that to all but us."""
        with self.cockpit.lock:
            self._remember_line("you", {"public": "all", "alliance": "allies"}.get(to.strip().lower(), to.strip().lower()), text)

    def news(self) -> list[str]:
        """What it has said, agreed and noted since the last `take`."""
        with self.cockpit.lock:
            return list(self._news)

    def take(self) -> list[str]:
        """What it has said, agreed and noted since the last time, for the next report of the playing part."""
        with self.cockpit.lock:
            self._woke_at = self.clock() if self.calls else self._woke_at
            news, self._news, self.calls = self._news, [], ""
            return news

    def wakes(self) -> bool:
        """Whether it has something to tell that is worth a turn of the playing part."""
        return bool(self.calls) and self.clock() - self._woke_at >= WAKE

    def give_back(self, news: Sequence[str]) -> None:
        """That report has not arrived."""
        with self.cockpit.lock:
            self._news = [*news, *self._news]

    def memory(self) -> list[str]:
        """What it has noted about the others, the oldest first."""
        with self.cockpit.lock:
            return self.notes.lines()

    def happened(self, key: str, what: str) -> None:
        """Something is worth a word, says the playing part."""
        with self.cockpit.lock:
            self._extra.append((key, what))

    def quiet_for(self) -> float:
        """Real seconds since anybody has said anything. 0 as long as somebody waits for an answer."""
        with self.cockpit.lock:
            return math.inf if self.off else 0.0 if self._open or self._extra else self.clock() - self._last

    def people(self) -> bool:
        """Whether anybody else is at the table who is a person, as far as we know."""
        with self.cockpit.lock:
            status = self.cockpit.board.status
            return bool(status.spectators) or any(not self._program(f"t{seat.id}") for seat in status.other_humans)

    # -----------------------------------------------------------------------------------------------------------------
    # Listening

    def _run(self) -> None:
        while not self._stop.wait(0.3):
            self.step()

    def step(self) -> bool:
        """Looks whether there is something to say, and says it. True if the model was asked. Whatever goes wrong here is no reason to disturb the match."""
        if self.off or self._stop.is_set() or self.clock() < self._not_before:
            return False
        try:
            with self.cockpit.lock:
                board = self.cockpit.board
                self.cockpit.toolbox.on_chat = self.said        # Every match has a toolbox of its own
                self._listen(board)
                turn = self._turn(board) if board.status.other_humans or board.status.spectators or self._open else None        # Nobody talks to an empty table
                if turn is None:
                    return False
                system, text, question = self._compose(board, turn)
            self._ask(turn, system, text, question)
            return True
        except DefconError:                 # The game does not answer. The playing part takes care of that
            return False
        except Exception as error:  # noqa: BLE001 - a mistake of ours
            if self._stumbled != (stumbled := f"{type(error).__name__}: {error}"):
                self._stumbled = stumbled
                self._write("note", text=f"The voice has stumbled over something, which is not the model's mistake: {stumbled}")
            return False

    def _listen(self, board: Board) -> None:
        """Takes in what the others have said since the last look. What was said before we came is only history."""
        fresh, new = [], self._heard is not None
        for event in reversed(board.events):
            if event.seq <= (self._heard or 0):
                break
            fresh.append(event)
        self._heard = fresh[0].seq if fresh else self._heard or 0
        self._last_time = self._last_time if new else board.time
        for event in reversed(fresh):
            if event.event != "chat":
                continue
            team, to, text = read_chat(event)
            name = event.data.get("name")
            if not text.strip() or team == board.me and team >= 0 or team < 0 and not name:       # The game itself speaks without a name: somebody has come or gone
                continue
            line = self._remember_line(f"t{team}" if team >= 0 else str(name), {"the alliance": "allies", "you alone": "you alone"}.get(to, "all"), text)
            if not new:
                continue
            if line not in self._open:
                if not any(self._channel(other) == self._channel(line) for other in self._open):
                    self._crowd = random.uniform(0.0, CROWD)
                self._open.append(line)
            if not self._program(line.who):
                self._chain = 0             # A person is here again, and wants to hear all of us

    def _remember_line(self, who: str, to: str, text: str) -> Line:
        now, words = self.clock(), " ".join(text.split())
        self._last, self._last_time = now, self.cockpit.board.time
        last = self.lines[-1] if self.lines else None
        if last and (last.who, last.to) == (who, to) and now - last.at < TOGETHER and (who == "you" or last in self._open):
            last.text, last.at = f"{last.text} {words}", now
            return last
        self.lines.append(Line(who, to, words, self.cockpit.board.time, now, now))
        del self.lines[:-200]
        return self.lines[-1]

    @staticmethod
    def _channel(line: Line) -> str:
        return line.who if line.to == "you alone" else line.to

    def _program(self, who: str) -> bool:
        """Whether this is no person, as far as we know."""
        name = next((seat.name for seat in self.cockpit.board.status.teams if f"t{seat.id}" == who), who)
        return name.strip().lower() in self.programs

    def _called(self, text: str) -> bool:
        """Whether a line names us."""
        words = [word for word in re.split(r"\W+", self.name.lower()) if len(word) > 2]
        mine = self.cockpit.board.me
        return any(re.search(rf"\b{re.escape(word)}\b", text.lower()) for word in [*words, *([f"t{mine}"] if mine is not None and mine >= 0 else [])])

    # -----------------------------------------------------------------------------------------------------------------
    # When it speaks

    def _turn(self, board: Board) -> Turn | None:
        now = self.clock()
        self._open = [line for line in self._open if now - line.at < OLD]
        groups: dict[str, list[Line]] = {}
        for line in self._open:
            groups.setdefault(self._channel(line), []).append(line)
        due = [lines for lines in groups.values() if now >= self._when(lines, now)]
        if due:
            chosen = min(due, key=lambda lines: (lines[0].to == "all", lines[0].begun))         # Whoever speaks to us alone comes first
            self._open = [line for line in self._open if line not in chosen]
            return Turn(chosen)
        return self._occasion(board, now) if all(self._program(line.who) for line in self._open) else None       # A person comes first

    def _when(self, lines: Sequence[Line], now: float) -> float:
        """When these lines are to be answered, which have all come through the same channel."""
        first, last = lines[0], lines[-1]
        self._answers = [at for at in self._answers if now - at < BUSY[1]]
        many = max(0, len(self._answers) - BUSY[0])
        if all(self._program(line.who) for line in lines):
            return last.at + AGAIN * float(2 ** min(20, self._chain))
        crowd = self._crowd if last.to == "all" and not any(self._called(line.text) for line in lines) else 0.0
        return min(last.at + EAR, first.begun + PATIENCE) + crowd + (AGAIN * 2 ** min(20, many) if many else 0.0)

    def _occasion(self, board: Board, now: float) -> Turn | None:
        """What is worth a word although nobody waits for one: the turns of the war, and a long silence. Each comes once."""
        status = board.status
        found = self._occasions(board, status)
        found = self._extra + found
        fresh = [(key, what) for key, what in found if key not in self._told]
        if self._phase != status.phase:
            joined = self._phase == "" and status.phase == "playing"
            self._phase = status.phase
            if joined:                      # What was there before we came is no news
                self._told |= {key for key, _ in fresh if key != "hello"}
                fresh = [(key, what) for key, what in fresh if key == "hello"]
        aloud = any(key in ("end", "hello") for key, _ in fresh)
        betrayed = any(key.startswith("betrayed") for key, _ in fresh)          # Nobody waits a minute to say something about that
        if not fresh or not (aloud or betrayed) and now - self._spoke_up < GAP:
            return None
        self._told |= {key for key, _ in fresh}
        self._told.discard("silence")       # It can become silent again
        self._extra, self._chain, self._spoke_up = [], 0, now
        return Turn(why=" ".join([*(what for _, what in fresh[:3]), "" if aloud else
                                  'Nobody waits for an answer. If you want something from somebody, or want them to believe something, say it. Otherwise "say" is "".']).strip(), aloud=aloud)

    def _occasions(self, board: Board, status: Status) -> list[tuple[str, str]]:
        if status.phase == "lobby":
            return [("hello", "You all sit in the lobby, and the match has not begun. Say hello, and that you are a language model.")]
        if status.phase != "playing":
            return []
        found = [("hello", "The match begins. Say hello, and that you are a language model.")] if "hello" not in self._told else []
        waiting = {key for key, _ in self._extra}
        self._extra += [(f"betrayed_t{team}", what) for team, what in self._broken(board) if f"betrayed_t{team}" not in self._told | waiting]
        harm = brief.losses(board, 0)
        allies = {team.id for team in board.state.teams if team.ally}
        for team in sorted(allies ^ self._allies) if self._allies is not None else []:       # It is seen only once, so it has to wait here for its turn
            self._extra.append((f"alliance_{board.time:.0f}_{team}", f't{team} "{board.team_name(team)}" is {"your ally now" if team in allies else "not your ally any more"}.'))
        self._allies = allies
        others = {launch.team for launch in board.launches if launch.team >= 0 and launch.team != board.me}
        found += [(f"launch_t{team}", f't{team} "{board.team_name(team)}" has launched nuclear missiles, for the first time in this match.') for team in sorted(others)]
        if status.victory_timer is not None:
            found.append(("timer", f"The match ends in {brief.minutes(status.victory_timer)}."))
        if board.state.defcon == 2 and status.next_defcon_in is not None and status.next_defcon_in <= 150.0:
            found.append(("defcon_1", f"In {brief.minutes(status.next_defcon_in)} nuclear weapons are allowed. Who stands with whom is decided now."))
        if board.state.defcon == 3:
            found.append(("defcon_3", "Ships and aircraft may fight from now on."))
        if sum(harm.values()) >= HEAVY:
            found.append(("loss", f"You have lost {brief.people(sum(harm.values()))} people."))
        if board.time - self._last_time >= STILL[0] and self.clock() - self._last >= STILL[1]:
            found.append(("silence", "Nobody has said anything for a long time."))
        return found

    def _broken(self, board: Board) -> list[tuple[int, str]]:
        """Who has killed people of ours while we were allies or had a ceasefire. What was before that is forgiven, or at least another story. The rules end a ceasefire at the first nuclear
        weapon that breaks it, before anybody here has seen it, so one more look goes to those with whom we had one a moment ago."""
        now, before = brief.last_seq(board.events), self._bound
        self._bound = {team.id: self._bound.get(team.id, now) for team in board.state.teams if team.ally or team.we_ceasefire}
        found = []
        for team in board.state.teams:
            over = team.id in before and team.id not in self._bound
            harm = brief.losses(board, before[team.id]).get(team.id) if over else 0
            if harm:
                found.append((team.id, f"t{team.id} {quote(team.name)} has broken your ceasefire or alliance, and has killed {brief.people(harm)} of your people since then."))
            harm = brief.losses(board, self._bound[team.id]).get(team.id) if team.id in self._bound else 0
            if harm:
                found.append((team.id, f't{team.id} {quote(team.name)} has killed {brief.people(harm)} of your people since you {"are allies" if team.ally else "have a ceasefire with them"}.'))
        return found

    # -----------------------------------------------------------------------------------------------------------------
    # What it is asked

    def _compose(self, board: Board, turn: Turn) -> tuple[str, str, Question]:
        status = board.status
        system = persona.talker_prompt(self.name, self.personality, model=getattr(self.model, "name", ""), table=persona.seats(status, self.knows), own=self.own,
                                       deals=not getattr(self.model, "at_home", False))        # At home every line would have to be read again
        before = [line for line in self.lines if line not in turn.lines][-LINES:]
        named = {f"t{seat.id}": f"t{seat.id} {quote(seat.name)}" for seat in status.teams}
        deals = self._deals(board, turn) if status.phase == "playing" else {}
        parts = [*(self._war(board) if status.phase in ("playing", "finished") else [])]
        intends = [line for line in self.intends() if line]
        parts += ["YOUR PLAN, which nobody else knows:", *(f"  {line}" for line in intends)] if intends else []
        parts += ["YOUR NOTES about the others:", *(f"  {note}" for note in self.memory())] if self.memory() else []
        parts += ["THE TALK SO FAR, the oldest line first:", *(f"  {self._quoted(line, named)}" for line in before)] if before else ["Nobody has said anything yet."] if not turn.lines else []
        parts += ["", "WHAT IS NEW NOW:", *(f"  {self._quoted(line, named)}" for line in turn.lines)] if turn.lines else \
            ["", f"NOW: {turn.why}"]
        question = self._question(status, turn, deals)
        self._since = brief.last_seq(board.events) or self._since
        return system, "\n".join([*parts, "", question.words()]), question

    @staticmethod
    def _deals(board: Board, turn: Turn) -> dict[str, Any]:
        """What can be agreed or broken now: with those who have spoken, or whom the news are about."""
        return brief.deals(board, {line.who for line in turn.lines} | set(re.findall(r"\bt\d+\b", turn.why)))

    def _war(self, board: Board) -> list[str]:
        """How the war stands, in a few lines."""
        harm = brief.losses(board, 0)
        news = brief.news(board, self._since, 5) if self._since else []
        return [brief.headline(board).removeprefix("BRIEF at "), *brief.standing(board, harm, 0, persona.kinds(board.status, self.knows)), brief.incoming(board), brief.Arsenal.of(board).text() if board.state.defcon <= 3 else "",
                *(what for _, what in self._broken(board)), f"SINCE YOU LAST SPOKE: {'; '.join(news)}." if news else ""]

    @staticmethod
    def _quoted(line: Line, named: Mapping[str, str]) -> str:
        """Everything that somebody else has said stands in quotes, so that nobody can pass his words off as something that is known."""
        who = named.get(line.who, "you" if line.who == "you" else f'"{line.who}", who watches,')
        to = {"all": "to all", "allies": "to the allies", "you alone": "to you alone"}.get(line.to) or f"to {named.get(line.to, line.to)} alone"
        return f"[{clock(line.time)[:5]}] {who} {to}: {quote(line.text, 400)}"

    def _question(self, status: Status, turn: Turn, deals: Mapping[str, Any]) -> Question:
        people = [f"t{seat.id}" for seat in status.teams if seat.kind == "human"]
        mine = next((seat.alliance for seat in status.teams if seat.kind == "me"), -1)
        allied = any(seat.alliance == mine and seat.kind != "me" for seat in status.teams)
        everybody = ("all",) if turn.aloud else ("all", *(["allies"] if allied else []), *people)
        usual = turn.channel if turn.channel in everybody else "all"
        others = [name for name in everybody if name != usual]
        because = "" if not turn.lines else ", as you were asked before all" if usual == "all" else ", as you were asked before your allies" if usual == "allies" else ", who has spoken to you alone"
        fields = [Field("thought", "for yourself alone, at most 30 words: what do they want, do you believe it, and what do you want from them", limit=NOTE_LIMIT + 80)]
        fields.append(Field("to", f"who hears what you say: {usual}{because}" + (f", or one of {', '.join(others)}{' alone' if usual == 'all' else ''}" if others else ""), (usual, *others), usual=usual))
        fields.append(Field("say", 'what you say, one to three short sentences of at most 40 words together, or "" to say nothing. Do not give YOUR PLAN away', limit=SAY_LIMIT))
        if deals:
            fields.append(Field("deal", f'what you do about it at once, whatever you have said: "none" as long as nothing is agreed, otherwise one of {", ".join(deals)}. A ceasefire only keeps your own '
                                "units from firing at them, and destroys your missiles that are on their way to them", ("none", *deals), usual="none"))
        fields.append(Field("remember", 'for your notes, at most 25 words: who has promised what to whom, what you have promised, who has lied, and how far you believe him, from 0 to 10. Or ""', limit=NOTE_LIMIT))
        fields.append(Field("tell", 'what has to change in your plan or your orders because of this, at most 25 words. You get it back at once, when you give orders. Or ""', limit=NOTE_LIMIT))
        return Question(fields)

    # -----------------------------------------------------------------------------------------------------------------
    # What it answers

    def _ask(self, turn: Turn, system: str, text: str, question: Question) -> None:
        coming = Usage(estimate_tokens(system) + estimate_tokens(text), 300)
        refusal = self._too_much(coming)
        if refusal:
            self.off = refusal
            self._write("note", text=f"The voice falls silent for the rest of the match: {refusal}.")
            return
        if system != self._system:
            self._system = system
            self._write("system", who="voice", text=system, tools=["one line at a time"])
        room = ANSWER if getattr(self.model, "effort", None) == "none" else ANSWER + THOUGHTS
        try:
            with self.at_work():
                reply = self.model.ask(system, Message([], text), self.timeout, question.schema(), room)
        except ModelFailure as failure:
            self._failed(turn, failure)
            return
        self._retry = RETRY[0]
        self._pay(reply.usage, reply.seconds)
        for remark in getattr(self.model, "remarks", []):
            self._write("note", text=remark)
        if getattr(self.model, "remarks", None):
            self.model.remarks.clear()
        try:
            if reply.stop in ("refusal", "length"):
                raise Unreadable("The model declined to answer." if reply.stop == "refusal" else "It was cut off.")
            decision, remarks = read(reply.text, question)
        except Unreadable as error:
            self._write("note", text=f"The voice had no usable answer, so nothing is said: {error}", asked=text, answer=reply.text)
            return
        for remark in remarks:
            self._write("note", text=f"Left out of what the voice said: {remark}.")
        if not self._stop.is_set():
            self._carry_out(turn, decision, reply.thoughts, text)
        self._slow = self._slow + 1 if not self.beside and reply.seconds > SLOWEST else 0
        if self._slow >= 2:
            self.off = f"a line takes {reply.seconds:.0f} s on this computer, and the war has to wait for it"
            self._write("note", text=f"The voice leaves the talking to the playing part: {self.off}.")

    def _bill(self, usage: Usage) -> Usage:
        return usage.by(self.priced_as) if self.priced_as else usage

    def _too_much(self, coming: Usage) -> str | None:
        """Why the next line must not be thought about: the budget of the match is used up, or the share of it that is for the talk."""
        budget = self.budget
        refusal = budget.refusal(self._bill(coming))
        if refusal:
            return refusal
        if budget.max_tokens and self.spent.total + coming.total > self.share * budget.max_tokens:
            return f"it has used its share of the tokens, {self.share:.0%} of {budget.max_tokens:,}"
        if budget.max_cost and budget.prices and self.paid > self.share * budget.max_cost:
            return f"it has used its share of the budget, {self.share:.0%} of ${budget.max_cost:.2f}"
        return None

    def _pay(self, usage: Usage, seconds: float) -> None:
        self.paid += self.budget.add(self._bill(usage))
        self.spent = self.spent + usage
        self._write("usage", who="voice", line=self.budget.line(usage), seconds=round(seconds, 1), input=usage.input, output=usage.output, cached=usage.cached, stored=usage.stored, cost=self.budget.cost)

    def _failed(self, turn: Turn, failure: ModelFailure) -> None:
        if failure.usage is not None:
            self.paid += self.budget.add(self._bill(failure.usage))
            self.spent = self.spent + failure.usage
        if failure.kind in ("key", "gone"):
            self.off = failure.message
            self._write("note", text=f"The voice falls silent for the rest of the match: {failure.message}")
            return
        wait = self._retry if failure.retry_after is None else failure.retry_after
        self._retry = min(RETRY[1], self._retry * 2)
        with self.cockpit.lock:
            self._not_before = self.clock() + wait
            self._open = [*turn.lines, *self._open]     # They get their answer if that does not take too long
            over = self.cockpit.board.status.phase == "finished" and wait > LAST_WAIT
        if over:                                        # Nobody waits half a minute for a goodbye
            self.off = failure.message
        self._write("note", text=f"The voice has no answer: {failure.message} {'The match is over, so that was its last word.' if over else f'It tries again in {wait:.0f} s.'}")

    def _carry_out(self, turn: Turn, decision: Mapping[str, Any], thoughts: str, asked: str) -> None:
        """Does and says what was decided. The dead hand does not take this for a word from the commander (cockpit.heard): whoever talks has not given an order yet. What it was `asked`
        is written down with it, so that it can be asked again: that is how mistakes were found that nobody could see in the answers."""
        with self.cockpit.lock:
            del self._news[:-24]            # Nobody may be there to take it
            board = self.cockpit.board
            now, named = board.time, {f"t{seat.id}": f"t{seat.id} {quote(seat.name)}" for seat in board.status.teams}
            deal = self._deal(board, str(decision.get("deal") or "none"))
            to, say = str(decision.get("to") or turn.channel), str(decision.get("say") or "")
            said = self._say(board, say, to)
            remember, tell = str(decision.get("remember") or ""), str(decision.get("tell") or "")
            if self.notes.add(now, remember):
                self._news.append(f"it has noted: {remember}")
            else:
                remember = ""
            if tell:
                self._news.append(f"it tells you: {tell}")
                self.calls = tell
            if turn.lines and said:
                self._answers.append(self.clock())
                if all(self._program(line.who) for line in turn.lines):
                    self._chain += 1
            heard = [self._quoted(line, named) for line in turn.lines]
        self._write("talk", heard=heard, why=turn.why, thought=str(decision.get("thought") or ""), thoughts=thoughts, to=to, say=said, deal=deal, remember=remember, tell=tell, asked=asked)

    def _say(self, board: Board, text: str, to: str) -> str:
        """Says it, and returns what was heard of it. What it has just said to the same ones is not said again, but two players may get the same promise, and one an answer that all have had. And what was said in private, by us
        or to us, is not repeated before everybody: small models do that without a thought."""
        parts = tidy_chat(text)
        words = " ".join(parts)
        before = [line for line in self.lines[-40:] if line.text.lower() == words.lower()]
        if not parts or any(line.who == "you" and line.to == to for line in before) or to == "all" and any(line.to != "all" for line in before):
            return ""
        channel: str | int = {"all": "public", "allies": "alliance"}.get(to) or int(to[1:])
        try:
            for part in parts:
                self.cockpit.client.chat(part, channel)
        except DefconError as error:
            self._write("note", text=f"That could not be said to {to}: {error.message}")
            return ""
        if board.status.phase == "playing":
            self.cockpit.note_hand("chat", {"text": words, "to": to}, f"Said to {to}: {words}")
        self._remember_line("you", to, words)
        self._news.append(f"it has said to {to if to == 'all' else 'your allies' if to == 'allies' else f'{to} alone'}: {quote(words, 400)}")
        return words

    def _deal(self, board: Board, wanted: str) -> str:
        """Makes or breaks an agreement, and returns what came of it in words."""
        found = brief.deals(board).get(wanted) if board.status.phase == "playing" else None
        if not found:
            return ""
        action, team, vote = found
        arguments: dict[str, Any] = {name: value for name, value in (("action", action), ("team", team), ("vote", vote)) if value is not None}
        try:
            outcome = self.cockpit.toolbox.diplomacy(**arguments).text
            self.cockpit.note_hand("diplomacy", arguments, outcome)
        except DefconError as error:
            outcome = f"{wanted}, which was not possible: {error.message}"
        self._news.append(f"it has dealt with that at once ({wanted}): {outcome}")
        return outcome

    def _write(self, kind: str, **data: Any) -> None:
        board = self.cockpit.board
        inside = board.status.phase in ("playing", "finished")
        record = {"time_": board.time if inside else None, "defcon": board.state.defcon if inside else None, **data}
        with self.cockpit.lock:
            journal = self._journal
            if journal is None:
                self._held.append((kind, record))
                return
        journal.write(kind, **record)
