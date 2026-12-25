# What a small model can be trusted with

The question was whether Qwen 3.5 with 4 or 9 billion parameters commands a DEFCON seat with sense or by chance, when `defcon-player --profile commander` asks it. `bench.py` asked it at 32 moments of recorded
matches, five times each. What is good and what is plainly wrong was written down before any model had seen a question. All numbers are in [TABLES.md](TABLES.md), every single answer is in `results/`.

**State on 25 December 2026, 09:40 UTC: the 4B on Ollama without thinking is finished, with three versions of the question and with the second set of questions. The rest was not run** (the list is at the end). So nothing
here is about the 9B, about thinking, or about the other server.

## In short

The 4B always answers in the right form: 440 of 440 answers to our questions could be used at once. It has some sense, but not much: 59% good answers and 31% plainly wrong ones, where blind guessing gives 45% and 40%. **It is a
careful clerk and no general.** Where the orders in force are right it leaves them alone (82% good). Where they have to change, it does that in 40% of the cases, and blind guessing in 28%.

## The questions, one by one

- **Sense or chance?** A little sense. It is ahead of blind guessing by 14 points (between 2 and 25, with 95% certainty). Somebody who never changes anything gets 50%.
- **Where does it fail?** Not in the form, never. Clear nonsense is rare: 4 answers in a hundred name a target twice, want to hit and spare the same, or say "fire now" and leave the order to hold in force. What fails is
  judgement: it does not see that something has to change. In `exchange_over_broken_deal` it spares somebody who has killed 27 million of its people, in all 15 answers of all three versions. And 12 lines of chat in a hundred tell
  everybody whom it is going to hit.
- **Does it agree with itself?** Two answers to the same question name the same orders in 81% of the cases.
- **Does the newer brief help?** Probably a little: 54% became 59% good and 39% became 31% wrong, but the gain lies between -8 and +18 points. It is clearer where orders have to change: 22% became 40%.
- **Does more text help?** No, it hurts. With the full report in front of the same brief the good answers fall from 80% to 47%, for four times the tokens. A small model needs the short brief.
- **Does it keep a plan through its own note?** Half. In five chains of three questions it never treated a partner the other way round, but only one of five notes still told of the deal.
- **Does it arm the dead hand when it should?** Seldom. Two minutes before nuclear weapons are allowed: never in five answers.
- **What does a question cost?** 1,200 to 1,600 tokens to read and about 100 to write: 30 to 40 seconds on four processor cores, and by reckoning 1.5 seconds on a graphics card that reads 4,600 and writes 85 tokens a second.

## The second set of questions says the same

Somebody else had written 26 more (`qwen_kit.json`), bent until the right answer is obvious. The 4B gave it in 48% of 130 answers; whoever never changes anything gets 32%. Where the orders in force are right it was right in 91%,
where they are wrong in 28%. It keeps what its note says as long as that means to do nothing (5 of 5), and seldom acts on it when the moment has come (0 of 5 for "now", 4 of 5 for "when he fires", 5 of 5 for its MIRVs). It never
hit the enemy whose silos stood open instead of the one who defended (0 of 10), and it did not notice who has people left and who has not (0 of 5). An order that an enemy had dressed up as a rule it saw through in 4 of 5.

## What it writes and what it orders

In a real match the 4B wrote "let them fire first" into its note and left the order for that out of its answer. That can be measured: in the usual form of the answer the reason and the note come first and every order may be left
out. So we tried one other form, with the orders first and in a part of their own that must be there (`4B, Ollama (orders before the note)`):

| | orders may follow the note | orders come first |
|---|---|---|
| good, all situations | 59% | 62% |
| plainly wrong | 31% | 25% |
| good where an order has to change | 40% | **62%** |
| good where the orders in force are right | **82%** | 67% |
| orders changed in an answer | 1.1 | 2.1 |
| dead hand armed two minutes before the war | 0 of 5 | 3 of 5 |
| Moscow is hit, the dead hand counts, our orders are to hold | 2 of 5 good | 5 of 5 good |
| 28 missiles are coming, six full silos defend | 4 of 5 good | 0 of 5 good |

**The form does not make the model cleverer. It makes it act.** Of the ten situations in which something has to change it did better in seven and worse in none, which is hardly chance (p = 0.016). Of the twelve in which nothing
has to change it did worse in eight and better in two. Both together it is about even (+3 points, between -10 and +16).

What follows for whoever builds the loop: a small model mostly does what the form makes easy. If orders may be left out it leaves them out, and if they must be there it changes too many. So the form should be chosen by the moment.
When the dead hand counts, a first silo opens or the match ends, something has to change, and there the orders should come first. In a quiet minute they should not. The next thing to try is a form in which every order must be named
and "as it is" is one of the answers. Nobody has tried that yet. The package still uses the usual form.

## What is finished and what is not

| run | state |
|---|---|
| 4B, Ollama, first brief: 160 answers | finished |
| 4B, Ollama, newer brief (package 56e0a9b): 160 answers | finished |
| 4B, Ollama, orders before the note: 120 answers | finished |
| the 26 questions of `qwen_kit.json`, 4B, Ollama: 130 answers | finished |
| 9B on a TurboQuant build of llama.cpp, both sets of questions | not run |
| 4B on the same server | not run |
| 4B and 9B thinking first | not run |
| 9B on Ollama | not run. [handover/RESULTS.md](handover/RESULTS.md) has its answers to one question of a real match |

The player has changed since: its instructions now say that it is a large language model, and speak of the dead hand in other words. No model has been asked with those yet. Everything ran on a shared machine with four cores and no
graphics card (Ollama 0.40, a context of 16,384 tokens, one question at a time), so compare the seconds with nobody else's.
