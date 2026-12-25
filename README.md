# defcon-globe-ai

Work in progress on `defcon-ai`, the Python package through which programs and language models take a seat in a
match of "DEFCON on a globe": a command line (`defcon`), an MCP server (`defcon-mcp`), a player that lets a language
model play on its own (`defcon-player`), an arena that judges players in real matches (`defcon-arena`) and a
photographer that tells a match in pictures (`defcon-album`).

- [`ai/README.md`](ai/README.md): how to install and use it.
- [`ai/CHANGES.md`](ai/CHANGES.md): what changed since preview 5b, and how each change was tried.
- [`ai/ENGINE_NOTES.md`](ai/ENGINE_NOTES.md) and [`ai/docs/AGENT_API_OBSERVED.md`](ai/docs/AGENT_API_OBSERVED.md): what the engine was
  seen to do.
- [`ai/docs/LOCAL_MODELS.md`](ai/docs/LOCAL_MODELS.md): playing against a model on your own computer.
- [`ai/tests/README.md`](ai/tests/README.md): the tests, most of which need no game.
- [`dev/`](dev): helpers of the sessions that do this work (`AGENTS.md` is their briefing).

The folder `ai/` is `tools/ai` of the game's source tree.
