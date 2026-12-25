# Work that was in flight when the allowance of this night ended

Each file here is a patch against the folder `ai` as it was at the commit of this work's history that the entry names (`patch/history.txt` in
the hand-back zip lists them); on a newer tree `git apply -3 -p1` from the root of the repository merges it.
None of it is merged, and none of it is finished. It is kept so that it can be finished.

- `keeper.patch` (against commit 11ffa28): THE DEAD HAND OUTLIVES ITS COMMANDER. When the program that commands a seat ends (a model is gone, the window is closed, Ctrl+C)
  while a match is played and `dead_hand=armed` stands in the orders in force, the seat is not given up: a small detached process, `defcon keeper`,
  holds it until the match is over, with the standing orders that were in force (stance "orders") or doing nothing until the hand is due (stance
  "hand", for a person who has taken the controls back at the game's window). It follows the orders file, so `defcon orders` from any shell still
  reaches it, and it gives way as soon as another program sits at that game client. State: the orders of a seat on disk have a module of their own
  (`orders_file.py`); `Cockpit.close`, the command and the launcher's part are half written; not reviewed, not tried on the engine. On Windows the
  game client is tied to the life of the program that started it (`launcher._tie`): the keeper has to take that tie over, which nobody has seen run.

- `claude-commander-lines-for-the-player.patch`: 29 lines for `player/brain.py` and `player/commander.py` that the Claude commander (merged
  in the last hour of this work) still wants, from its builder: after a strike of the dead hand a refusal, a cut-off or an empty answer of the
  service no longer counts as "the commander is back"; a commander who is given up while he was away no longer leaves the loop looking at the
  match without a pause; an answer that broke off is paid for in the last words. Three marked tests in `tests/unit/test_claude_commander.py`
  wait for it. Not merged because nobody but its author has read it.

## An idea for later: a tier of typed decisions between the rules and the language model

The owner's idea, noted on the night of this work and not built. Three tiers: the rules act within milliseconds; a model of typed decisions (in the
manner of "Jev": application state and typed questions in, answers from fixed options out in one forward pass, each with a probability) fills the form
of the standing orders every few seconds and answers "wake the commander now?" and "is this line an offer, a threat or a bluff?"; the language model
is asked only for talk, plans and lies, or when the middle tier is not sure. The seam exists: the commander's form is a set of typed questions
(`ai/src/defcon_ai/doctrine.py` has every order with its words, `player/orders.py` reads an answer). A measurement of this night says why it would
help: asked whether to stop a strike that a false alarm had begun, a small model said "wait" in 8 of 12 answers and gave the order in 4
(`dev/bench/handover`). A typed readout cannot disagree with itself. A local model can be read in this way through the token probabilities of
llama.cpp, one order a question, with the brief as a cached beginning; nobody has tried it.
