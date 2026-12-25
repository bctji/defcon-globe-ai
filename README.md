# defcon-globe-ai

`defcon-ai` is the Python package through which programs and language models take a seat in a match of "DEFCON on a
globe": a command line (`defcon`), an MCP server for Claude Desktop and other clients (`defcon-mcp`), a player that
lets a language model play on its own, with a key or on your own computer (`defcon-player`), a table at which several
of them sit with people, talk, make alliances and break them ([`defcon-table`](ai/docs/TABLE.md)), an arena that judges
players in real matches (`defcon-arena`) and a photographer that tells a match as a picture book (`defcon-album`).
The folder [`ai/`](ai) is `tools/ai` of the game's source tree. The game itself is not in this repository.

This is work in progress on the package as it came with preview 5b of the game.

## Who thinks, and who acts

A language model that gives every single order needs about four hundred tool calls for a match, and a small one cannot
do it at all. So there is a layer between: thirteen **standing orders** with a closed vocabulary (when nuclear
weapons are released, whom to hit first and whom to spare, what the silos, submarines, fleets and aircraft do). A
commander sets and changes them, a few words at a time, at the moments that matter; built-in rules carry them out at
the speed of the game. The commander can be a frontier model at the MCP server, a 4B model on your own processor that
looks at one picture and answers with one small JSON object, or you, typing `defcon orders release=hold` in a second
window. A model that commanded, with 23 orders by hand where the vocabulary was not enough, won a whole match against
two computer players in 124 tool calls.

The thirteenth order is the **dead hand**: if our land is hit by nuclear weapons and nothing is heard from the
commander for five minutes of the game, everything that is left goes at those who did it.

## The match in which it fired by mistake

The first time the dead hand was armed with a language model above it, it fired on a false alarm. Russia's own
defence shot down a fighter over Nizhny Novgorod; in this game whatever is shot down explodes, and 100,000 people died;
the dead hand took that for a nuclear hit and counted. The model, a 4B on a processor, answered "Do not fire yet" 3.6
real seconds after the hand had struck, four and a half minutes before the first missile could leave, and the program
between them threw the answer away. The strike that nobody ordered won the match, 613 to 77.

All three mistakes were the package's, and all three are mended with that match as their test: an explosion is no
nuclear hit, a commander who is answering is there, and whoever is heard after the hand has struck has his own orders
in force again. The book [`albums/black-saturday-second-edition.pdf`](albums/black-saturday-second-edition.pdf) tells
it second by second from the recording. The idea of a "perimeter" for this game is older than the package: the mod
"Defcon Deterrence" planned one and never built it.

## Where to read on

- [`ai/README.md`](ai/README.md): how to install and use it (on Windows: `ai\install.bat`, then `ai\defcon doctor`).
- [`ai/CHANGES.md`](ai/CHANGES.md): everything that changed since preview 5b, and how each change was measured.
- [`ai/docs/LOCAL_MODELS.md`](ai/docs/LOCAL_MODELS.md): a model on your own computer as the commander.
- [`ai/ENGINE_NOTES.md`](ai/ENGINE_NOTES.md) and [`ai/docs/AGENT_API_OBSERVED.md`](ai/docs/AGENT_API_OBSERVED.md): what the engine was
  seen to do, for whoever works on the engine.
- [`ai/tests/README.md`](ai/tests/README.md): about 3,700 tests, most of which play back recordings of real matches and
  need no game.
- [`albums/`](albums): four picture books of real matches.
- [`dev/`](dev): helpers of the sessions that do this work. `AGENTS.md` is their briefing, `pythons/` has the runs on
  every Python from 3.10 to 3.15, `bench/` the questions for small models, `rehearsal/` types the commands for a table of
  models at a terminal, with stand-ins for all services behind their real addresses.
