# For a Claude session on a machine of its own

You were started by the orchestrating session of this work to do one piece of it on a whole machine. Your first
message says which piece. This file says how to get ready and how to hand back.

1. Get ready (about ten minutes): from the checkout of this repository run `bash dev/setup_container.sh` (add the word
   `model` if your piece needs the local language model). It installs Wine and a virtual display, fetches the game from
   branch `game-5b`, makes the Python environment and starts both game clients once. Then, in every shell:
   `. /home/user/work/dev/env.sh`.
2. Read `dev/AGENTS.md` completely: what the project is, how the engine is driven, the rules (they bind you too). The
   machine is yours alone, so its limits on engines, memory and `nice` do not apply to you; its rules about ports, about
   never acting on a game client you did not start, about style, tests and commits do.
3. Work on a branch of your own, named as your first message says, and push it (`git push -u origin <branch>`) whenever
   a step is whole. Never push to `main` or to `game-5b`. Evidence that is too large for git (recordings, logs,
   pictures) stays in `runs/<your name>/` on your machine: say in your report what is there, and push only what is
   small and needed (a recording of a match is small; a journal is; a folder of pictures is not).
4. Report to the orchestrating session with the tool that sends a message to another session (its id is in your
   first message): when you begin, when something blocks you, and at the end a complete report: what you did, what you
   saw (numbers), which branch and commit hold it, what is not done. Nothing else of your work is seen by anybody.
5. The repository is public. Nothing about the user of this project (name, accounts, computers, his own programs)
   goes into code, tests, documents or commit messages, and nothing from the repository goes anywhere else.
