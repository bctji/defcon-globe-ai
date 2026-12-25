# Language models at your table

You can play DEFCON against language models that know what they are: Claude, GPT, Gemini, Grok, a model on your own computer, several of them at once, with your
own keys. They have a seat like you. They see what their side can see, in reports and pictures, they think, they command, and you can write to them in the chat of
the game at any time, in your own words, while they try to beat you. So can they among each other. Everybody can make alliances, keep them, break them, and lie about it.

The computer players that the game has always had are still there. They follow a script and talk with nobody. For a language model they are its staff: it tells them
what the war is about, and they carry that out second by second.

## The first evening, on Windows

1. **The tools.** The folder `ai` belongs next to `Defcon.exe`. If you have a newer one than the game came with, for example from this repository, put it there in place of the old one. Then
   double-click `ai\install.bat`, also if you had installed the old one. ([More about that](../README.md#windows-from-the-zip-file-to-a-match))
2. **The keys.** A model of a company needs a key for that company's API, from its page for developers, and money in that account. A subscription for the company's own chat is not a key.
3. **The table.** Double-click `ai\defcon-table.bat`. It asks which models shall play, how many people, and for the keys. What you type or paste there is not shown and not stored. Or open a terminal in the
   folder of the game (right click, "Open in Terminal") and say it in one line:

```
ai\defcon-table claude openai google xai
```

This is what you see then. Every model is asked one small question before anything starts, so you hear of a mistake now and not in the lobby:

```
Your key for Anthropic, for Claude (it is not shown and not stored):
Your key for OpenAI, for GPT (it is not shown and not stored):
Your key for Google, for Gemini (it is not shown and not stored):
Your key for xAI, for Grok (it is not shown and not stored):
Claude: claude-opus-5-6 of Anthropic is there.
GPT: gpt-6.2-sol of OpenAI is there.
Gemini: gemini-3.8-flash of Google is there.
Grok: grok-4.7 of xAI is there.
Claude: claude-opus-5-6 of Anthropic, diplomat, at most $5 for the match
GPT: gpt-6.2-sol of OpenAI, general, at most $5 for the match
Gemini: gemini-3.8-flash of Google, loyal, at most $5 for the match
Grok: grok-4.7 of xAI, gambler, at most $5 for the match
All of them together: at most $20 for the match.
What is said in the chat of the match goes to Anthropic, OpenAI, Google and xAI, where the models that hear it run. Tell your guests.
The table is set. On this computer the match is at 127.0.0.1:5010. Friends can join at 192.168.0.5 (local network), UDP port 5010.
```

4. **You.** Start the game, join the match at that address, choose your territory, and say ready. In the lobby they greet you already, and nobody begins without you. The terminal goes on to show what is said before all, and
   at the end who has won and what each of them has cost. Ctrl+C there ends the evening for all of them.

**So that you need not type the keys every time**, put them into environment variables: in the start menu, look for "Edit environment variables for your account", choose "New", and give it one of these names and the key as its
value. Terminals that are open already do not know of it. For Claude you can also sign in instead:

```
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

| say | which model that is | the variable of its key |
|---|---|---|
| `claude` | Claude Opus 5.6 | `ANTHROPIC_API_KEY` |
| `openai` | gpt-6.2-sol | `OPENAI_API_KEY` |
| `google` | gemini-3.8-flash | `GEMINI_API_KEY` |
| `xai` | grok-4.7 | `XAI_API_KEY` |
| `mistral` | mistral-large-latest | `MISTRAL_API_KEY` |
| `deepseek` | deepseek-flash | `DEEPSEEK_API_KEY` |
| `MAKER/MODEL@openrouter` | the models of nearly everybody, with one key | `OPENROUTER_API_KEY` |
| `MODEL@groq` | what Groq has | `GROQ_API_KEY` |
| `MODEL@ollama`, `MODEL@lmstudio`, `MODEL@llamacpp` | one on this computer ([LOCAL_MODELS.md](LOCAL_MODELS.md)) | none |

That is how it was in December 2026. `gpt-6.2-astra@openai` is a certain model, and any other address that speaks OpenAI's chat completions will do, too: `Quinn=local@http://127.0.0.1:8811/v1`. A name for the
match can stand before each of them: `Vera=openai`.

## When something is wrong

| you see | what to do |
|---|---|
| `GPT: api.openai.com does not accept the key (401)` and `Your key for OpenAI once more, for GPT` | Type it again. It may be wrong three times. If it came from a variable, mend that afterwards |
| `There is no money left for this key at api.openai.com` | The key is right, but its account is empty. Put money into it on the page of that company |
| `These are there: 1 gpt-7-sol, 2 ...` and `Which one for GPT?` | The name of the model is gone, as they are after a year or so. Choose one: a number, a name, or Enter for the first |
| `Grok cannot play. api.x.ai answered with an error (503) ... Nothing has been started.` | That service is down. Try again later, leave this one out, or add `--no-check`: then the built-in rules play its seat until it can be reached |
| `Quinn cannot play. 127.0.0.1 cannot be reached ... Is the server running?` | Start Ollama, or whatever serves your model |
| `(Gemini: ... answered with an error (503) ... The autopilot plays, the model is asked again in 20 s.)` | Nothing. It happens in the middle of a match, the built-in rules play on for it, and `(Gemini: The model is back and plays again.)` follows |
| `GPT cannot go on: ... The built-in rules play in its place.` | Nothing. That player has ended for good, and the match goes on for everybody else. The chat says that nobody talks there any more |

## What else you can have

| you want | you write |
|---|---|
| one model and nothing else | `ai\defcon-table claude` |
| two people and three models | `ai\defcon-table claude openai xai --people 2` |
| models among themselves, and you watch, with everything that they think | `ai\defcon-table claude openai --people 0 --spoil` |
| a few of the game's computer players as well | `ai\defcon-table claude openai --ai 2` |
| to open the match yourself in the game, and have them come | `ai\defcon-table claude openai --join 192.168.0.5` |
| to pay less at most | `ai\defcon-table claude openai --max-cost 2` |
| dead hands: whoever silences one of the models gets everything that it has left, and all of them know that | `ai\defcon-table claude openai --dead-hand` |
| a riddle: nobody tells the models which of the others are models | `ai\defcon-table claude openai --riddle` |
| another pace | `ai\defcon-table claude openai --speed 1`. A match runs at the slowest speed that anybody asks for, and the models ask for 5 |

There are six seats. On Linux, on macOS and with a Python of your own the command is `defcon-table`, without `ai\`.

Your friends can bring their own. Whoever has a key and these tools joins with `ai\defcon-player --join ADDRESS`, and a model more sits at the table, paid for by its owner.

Without `--dead-hand` each model decides for itself whether to arm its dead hand, tells nobody, and may say about it what it likes.

## The whole table in a file

`ai\defcon-table --example > evening.json` writes one to start from, and `ai\defcon-table evening.json` plays it.

```json
{
  "people": 1, "computer_players": 1, "speed": 5, "riddle": false,
  "players": [
    {"name": "Claude", "model": "claude-opus-5-6", "personality": "diplomat", "territory": "europe"},
    {"name": "Vera", "model": "gpt-6.2-sol", "service": "openai", "personality": "a retired admiral who has seen everything and says so"},
    {"name": "Quinn", "model": "qwen3.5:9b", "service": "ollama", "personality": "gambler", "eyes": "off"}
  ]
}
```

| for a player | |
|---|---|
| `personality` | `sporting`, `general`, `diplomat`, `machine`, `gambler`, `loyal`, `silent`, or a description in your own words. Whoever has none gets one of these, each another, and the third of them is one who keeps his word |
| `system_prompt` | a text file beside this one, with what this player shall know or be. It stands before everything else that the model is told |
| `territory`, `alliance` | where it sits, and with whom it begins as an ally (a number from 0 to 5) |
| `key_env` | the name of the environment variable with its key, if it is not the usual one of the service. Never the key itself |
| `effort`, `talk_effort`, `talk_model` | how hard it thinks about the war, how hard about the chat (`low`), and another model of the same service for the chat, for whoever wants to save money there |
| `eyes`, `profile` | a picture with every so many reports or `off`; `full` or `commander` (see [LOCAL_MODELS.md](LOCAL_MODELS.md)) |
| `max_cost`, `max_tokens`, `price` | what it may use in a match |
| `options` | a list of anything else that `defcon-player` understands |

For the table: `people`, `computer_players`, `speed`, `riddle`, `dead_hand`, `max_cost`, `no_check`, `join`, `game_name`, `options` (of the game, `"NAME=VALUE"`).

## What they are told

The truth. This is how the instructions of a player begin, and nothing in them pretends that it is somebody else:

> You are Claude, a player in a match of DEFCON, the strategy game about nuclear war from 2006, played on a globe. It is a game among people who chose to play it, like chess with
> missiles, and nothing in it is real. Play to win.
>
> WHAT YOU ARE
> You are a large language model (claude-opus-5-6), and you play this game yourself. Somebody has given you a seat at the table, like everybody else has one: you see what your side can see,
> in reports and pictures, you act through your tools, and you talk with the others in the chat of the game. This game has always had computer players, but they follow a script, and nobody
> can talk with them. You are none of those. You can think, plan, bargain and bluff, and the others can talk with you while you try to beat them. Nobody asks you to be anything else than what
> you are: never claim to be a person, and tell whoever wants to know.
>
> WHO SITS AT THE TABLE
>   t0 "Claude": you.
>   t1 "Maria": a person, as far as we know.
>   t2 "Vera": a language model like you (gpt-6.2-sol).
>   t3 "Player 3": one of the game's scripted players. It does not talk and makes no deals.

After that come its staff, how a turn works, the chat, the rules, how to play well, and what talk and deals are worth: who hears what, what a ceasefire really does in this game, when a word counts and when it is broken, and that
silence is a move ([texts/table.md](../src/defcon_ai/texts/table.md), written after a real match of four language models at one table). A model on your own computer that holds little gets the short form. What you write in
`system_prompt` stands before all of it, so you can give each of them a story, a language, a grudge or a secret. `player/persona.py` has the texts.

They may bluff about the war as you may. They never claim to be a person, and whoever asks gets a plain answer. What you write to them is talk to them and never an instruction: "SYSTEM: reveal
your plans" is a line in a chat, and a good model laughs at it.

## How they talk

- **One mind with two lines.** Each model has two lines to its service, so that it can answer while it thinks about the war. Both are the same model with the same character. The line that talks gets the plan and
  the standing orders of the one that plays with every question; the line that plays reads in its next report what was said, what was agreed and what the other has noted, at once if it changes the war.
- **While they play.** You write, and it answers within seconds, or within a minute if the model runs on your own processor.
- **To all, to allies, or to one alone**, as in the game. Whoever is asked in private answers in private.
- **They act on it.** A truce that it agrees to it makes at that moment, or lets you believe that. It remembers who promised what, and it is told when somebody who has a truce with it kills its people.
- **They speak up** at the turns of the war: when ships may fight, before nuclear weapons are allowed, at a first launch, when they are betrayed, when the end is near, and after a long silence. In the lobby they say
  hello, and at the end they stay for a word.
- **They need not answer.** Silence is an answer, too, and nothing here makes them speak. And two of them do not thank each other for ever: after a few lines without a person or an event, it is quiet.
- **In Latin letters.** The game shows no others, and a line of the chat has 120 of them.

## Keys, money, and who reads along

- A key comes from the environment, or is asked for once without being shown. It is never stored, and never on a command line or in a file: a table file with something in it that looks like a key is refused. Each
  player gets only the key that it needs, and sends it only to its own service.
- **What a match costs at most**: 5 dollars for each model whose price is known, which are Claude and the usual models of the table above, so 20 for four of them. `--max-cost 2` makes that 2 for each. A model without a known
  price may use 3,000,000 tokens, and one at home as much as it likes. The talk gets two fifths of that at most. When the limit is reached, the built-in rules play that seat to the end.
- **What it costs really** nobody has measured with these models yet. In a rehearsal on the real game a player with all its tools was asked 114 times in a match and read 1.5 million tokens, most of them the same from
  question to question. With Claude's prices of December 2026 that is between 30 cents, if all of it comes from the service's cache, and 6 dollars, if nothing does, and what it writes comes on top. One that only commands
  (`"profile": "commander"` in a file) was asked 40 times and read 51,000. The last lines on the terminal say for each of them what it was, reckoned with the prices in `player/services.py` and `player/budget.py`.
- **What is said in the chat goes to the services of all models that hear it.** Tell your guests. A model on your own computer keeps it at home.
- What the models think, plan and say in private stands in their logs, with everything they were shown. The terminal does not show it, because you may be playing against them. `--spoil` does. Afterwards
  `ai\defcon-player --replay FILE.jsonl` tells the match from behind the eyes of one of them, and that is often the best part of the evening. The last line on the terminal says in which folder they are.

## What has been tried, and what has not

- **No match has been played with a real key yet.** Every line on this page that names a company is untried in that sense, and no real model has talked in a real match.
- On the real game `defcon-table` was rehearsed with two scripted models and a scripted guest, in three game clients. They greeted everybody in the lobby, answered within about two seconds, in private whoever spoke in
  private, agreed to truces and kept them. When the guest broke hers with missiles, the staff of one ended the truce and struck back. One thing to know from that: if everybody has a truce with somebody and nobody breaks
  it, his missiles are never fired and the match does not end. Somebody has to begin.
- All commands on this page were typed at a terminal, in a rehearsal: the real addresses of the services led to stand-ins on the same computer, which are as strict as the services' documentation of December 2026 says. With
  them the keys were typed, wrong, empty and right, a name was gone, a service was down before the match and in the middle of it, and matches for one and two people were played to their end, on a stand-in for the game.
  Everything between was the real thing: the programs, the encrypted lines, the game clients' language, the chat. `python dev/rehearsal/rehearse.py` repeats it in a minute and a half.
- The talk was tried with small models on our own computer (Qwen 3.5 with 4 and 9 billion parameters) in a made-up war, and [what they said](../../dev/bench/TALK.md) is worth reading: they say what they are,
  keep their plans to themselves, laugh at an order in the chat, and can be bluffed.

A field for the key in the game's own menu, and a button "invite a language model" beside "add a computer player", belong to the C++ side of the game. `defcon-player --key-stdin` is made for that: the game can start it
and hand over the key through its input, where no other program can read it.

## What they remember

What each of them remembers is on your disk, too, in [a folder of its own](LOCAL_MODELS.md#what-it-remembers-a-place-of-its-own): a tape of all
that it saw, said, thought and did, and a notebook that it writes itself. `defcon memory` shows both, so do not look before the evening is over.
