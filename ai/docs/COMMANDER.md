# Somebody thinks, the rules fight

The computer players of the game are scripts: fast and tireless, and none of them asks what the war is about. A language
model can weigh a war, but it needs seconds or minutes for one thought. So the work is divided.

| | who it is | what it does | how often |
|---|---|---|---|
| **the commander** | you, a language model, or nobody | gives standing orders | when a decision is due |
| **the rules** | the built-in player of this package | place, sail, scout, defend and fire | twice a second |

There are fourteen standing orders, a few words each. An order holds until it is changed. What nobody orders is done as
the rules think best. So a match without any order is still a whole match, and a commander who falls silent leaves a
side that fights on.

## 1. Three ways to try it

**On Windows** start `ai\install.bat` once. Then type `ai\defcon` where this page says `defcon`, and in the same way
`ai\defcon-player`, `ai\defcon-mcp`, `ai\defcon-album` and `ai\defcon-arena`. Not the bare word: in the folder of the
game the Command Prompt takes it for the game itself and starts that, and PowerShell does not know it. (If you installed
with pip instead: `py -m defcon_ai`, `py -m defcon_ai.mcp_server`, `py -m defcon_ai.player.main`.) `defcon doctor` says
what works on your computer, and spells its advice the way your computer needs it.

### You command, from a second window

In the first window:

```
defcon client start
defcon host --ai 2 --territory europe --ready
defcon autopilot
```

The match begins about five seconds after everybody is ready. If the last command says that no match is running, type it
again. In the second window:

```
defcon speed 20
defcon orders --words
defcon orders release=hold
defcon orders release=at_once silos=half
defcon orders
```

A match begins at speed 5. At speed 20, nuclear weapons are allowed after a minute and a half of real time. The second
line lists all orders. The third holds every nuclear weapon back. The fourth lets them go and has half of the silos
fire. The last one shows what is in force. The first window says within a second that an order is taken up, and then
what the rules do under it.

### A language model commands, through the MCP server

For Claude Code one line is enough:

```
claude mcp add defcon -- defcon-mcp
```

For Claude Desktop, other MCP clients, and on Windows, this prints the entry for their configuration:

```
defcon doctor --mcp
```

Then say what you want:

> Host a DEFCON match against two computer players and take Europe. You are the commander: when the match has begun,
> give standing orders with `command`, let the rules fight with `autopilot(mode="full")`, and call `wait` again and
> again. Change the orders when the war has changed.

The server has the same as a prompt: `play_match` with `way=command`.

### A small model on your own computer commands, through defcon-player

```
defcon-player --host --ai 2 --territory europe --base-url http://127.0.0.1:8811/v1 --model local
```

That is the address of hearth, and of the llama-server that comes with it. With Ollama:

```
ollama pull qwen3.5:4b
defcon-player --host --ai 2 --territory europe --base-url http://localhost:11434/v1 --model qwen3.5:4b
```

A model on your own computer is the commander, unless you add `--profile full`, which gives it all tools instead.
[LOCAL_MODELS.md](LOCAL_MODELS.md) tells how to set up its server. For a hosted model behind an address of the OpenAI
kind, add `--profile commander`. With Claude and a key that option only ends the program: Claude plays there with all
tools, and commands through the MCP server.
<!-- For whoever merges agent/claudecmd: runs/manual/commander_after_merges.patch has the words for that state. -->

## 2. The orders

Thirteen are described here. The fourteenth, `turn`, is newer than this manual: `turn="t1 t3 at 30:00"` ends the alliance and the ceasefire with
those it names just before that game time and fires at them first, whatever else is ordered; "nobody" takes it back. `defcon orders --words` has every
order with its words.

| order | what it decides | its words | usual |
|---|---|---|---|
| `release` | when nuclear weapons are fired | `at_once` `when_attacked` `after_their_silos` `hold` | `at_once` |
| `first` | whom and what to hit before all others | names, the most important first | nobody |
| `spare` | whom and what nothing nuclear is fired at | names | nobody |
| `aim` | cities or silos | `both` `cities` `silos` | `both` |
| `mirv` | the 10 extra missiles of each submarine, with 10 warheads each | `at_once` `reserve` `never` | `at_once` |
| `doomsday` | the 10 extra missiles of each silo | `at_once` `reserve` `never` | `reserve` |
| `silos` | what our silos do from DEFCON 1 on | `defend` `half` `all_out` | `defend` |
| `submarines` | where they wait for DEFCON 1 | `coasts` `home` | `coasts` |
| `fleets` | where battleships and carriers go | `coasts` `between` `home` | `between` |
| `fighters` | what fighters do | `scout` `guard` `stay` | `scout` |
| `bombers` | what bombers do | `strike` `ships` `stay` | `strike` |
| `ending` | what happens when the match is about to end | `fire_everything` `keep_defending` | `fire_everything` |
| `dead_hand` | what happens when we are hit and you are silent | `off` `armed` | `off` |

### How to give them

```
defcon orders release=when_attacked silos=half
defcon orders "first=c66,t2" spare=t1
defcon orders first= spare=
defcon orders --clear
```

- Only what you name changes. An empty value takes `first` or `spare` back, `--clear` everything, also the dead hand.
- `first` and `spare` take the short names of the reports, which change with every match: `t1` a team, `c66` a city,
  `e210` a building. `defcon status`, `defcon cities` and `defcon enemies` list them. PowerShell wants lists in quotes.
- A wrong word changes nothing. The answer lists the right ones. Capitals, blanks and hyphens do not matter.
- An order also reaches what is under way. `hold`, a new name in `spare`, or fewer silos that shall fire take back what
  waits in silos and submarines. Fleets turn round, at `hold` also armed bombers. Only missiles in flight do not.
- Orders that you type before the autopilot plays, even in the lobby, hold when it begins. Those of an earlier match do
  not. It can also start with orders, `defcon autopilot --order release=hold --order silos=half`, or with a JSON file
  that names some of them, `defcon autopilot --doctrine plan.json`.
- A model uses the same words, in the tool `command` or in its answer to `defcon-player`. In the seat of the MCP server
  orders also hold in the next match. Only the names in `first` and `spare` are forgotten: `t1` is somebody else then.

### What people want, and what to type

| you want | orders |
|---|---|
| to strike back, but never first | `release=when_attacked` |
| to wait until his silos fire and cannot defend him | `release=after_their_silos` |
| all your silos to defend, to the very end | `silos=defend doomsday=never ending=keep_defending` |
| nothing kept back | `silos=all_out doomsday=at_once` |
| one enemy hit before the other | `first=t2` |
| no nuclear weapon at one of them | `spare=t1` |
| to look after your own land | `submarines=home fleets=home fighters=guard bombers=stay` |
| revenge, should you not be there | `release=hold dead_hand=armed` |

### How one war was led

A language model commanded Europe against South America and Africa through the MCP server, and won 302 : 62 : -77. These
were its orders until the enemies were empty:

| clock | order | why |
|---|---|---|
| 3:14 | `fleets=coasts` | `between` had sent a fleet north, away from both enemies |
| 12:32 | `bombers=ships` | foreign fleets are in sight, and nothing nuclear may be fired before DEFCON 1 |
| 20:01 | `bombers=strike` | the battle at sea is won |
| 25:51 | `aim=cities doomsday=at_once silos=all_out fighters=guard` | people die only once, and what waits burns |
| 35:56 | `aim=both mirv=reserve doomsday=reserve silos=half` | their cities are covered, now their silos will fire |
| 43:27 | `aim=silos silos=defend` | hardly anybody is left there to hit, 43 million here to lose |
| 45:29 | `ending=keep_defending` | to fire everything at the end would earn nothing |

Beside these orders it used its hands, in 23 calls: it put two of its three submarine fleets in place, drew its warships
together in a battle at sea, and fired 17 of the 64 MIRVs, 39 ordinary missiles at silos, and 50 doomsday missiles that
the rules had left in spite of `doomsday=at_once` (mended since). Its report counts that among what decided the match,
and says what one match cannot tell: whether the rules alone would have won as well.

### What each word does, and what it costs

A match is won by killing first. A million people killed bring 2 points, a million of your own cost 1. People die only
once: the first hit on a city kills nearly half of those who live there, the next one half of the rest.

Numbers of missiles without a match beside them come from a recorded match, Europe against two computer players, at the
first second of DEFCON 1. They say what the rules order there, and not what comes of it.

#### `release`

| word | what the rules do |
|---|---|
| `at_once` (usual) | fire as soon as DEFCON 1 begins |
| `when_attacked` | fire once any enemy has launched a nuclear weapon, whoever it was meant for |
| `after_their_silos` | fire while at least half of the enemy silos that we know are out of defence |
| `hold` | fire nothing nuclear until the order is changed, not even at the end |

It counts for all nuclear weapons, also for those of the bombers. Fleets and scouts go on meanwhile. When the victory
timer runs, `when_attacked` and `after_their_silos` open by themselves. `hold` does not.

*Costs.* Whoever waits leaves the first hits to others. What waits in a silo burns there: every hit takes half of the
ordinary missiles that are left, and the fifth takes the silo and its doomsday missiles. `when_attacked` waits for the
first launch of an enemy: in 129 of 145 recorded matches against computer players that came within two minutes, in all
within 17. What that costs has not been measured. `after_their_silos` needs silos that you know, because somebody of
yours has seen them or they have fired. In a real match it held everything back for an hour. And if everybody holds
back, the match does not end: the victory timer starts when a fifth of the world's nuclear weapons is left.

#### `first`

Names, the most important first. A team stands for all its cities and buildings. The next missile goes at the first name
for which one more is still worth it. Airbases and submarines are placed on the side of a team that is named, other
ships if a coin says so. Later all ships sail there, unless told `home`. So name it before the rules have built.

*Costs.* No missiles, only their order: with `first=t2` the first strike has the same 98 MIRVs as without, but the first
forty all go there. A small city gets few, because each hit leaves only half: two MIRVs or three ordinary missiles for
one of 1.4 million people. A radar station or an airbase is worth too little: named alone, it gets one missile or none.
Use `defcon strike` for that. A new name in the middle of the war gives fleets new places. Submarines break off their
fire for that, and the next strike stops them again within 20 seconds.

#### `spare`

Names. Nothing nuclear is fired at them, and no MIRV of which a single warhead would come down there. A name in `spare`
wins over the same place in `first`. It is no peace: ships and fighters shoot on. After `defcon diplomacy ceasefire t1`
all your units hold their fire, but he is not told, and your silos let his missiles through.

*Costs.* Fewer missiles fly. With one of the two enemies spared, the first strike has 40 or 58 MIRVs and not 98. One
city can cost as much: with St. Louis spared there are 52, because so many others would have dropped a warhead there.

#### `aim`

| word | what the rules do |
|---|---|
| `both` (usual) | hit whatever is worth most. The first hit on a silo counts like the first on a city of 5 million |
| `cities` | hit people first, and silos when no city is worth a missile any more |
| `silos` | hit silos first, with up to five missiles each, then cities |

Computer players build their silos near the same places in many matches. The rules know these places and fire at them,
too: 48 of the 98 MIRVs of the first strike go there. Against people and other programs they never guess.

*Costs.* `silos` gives away the first minutes, in which people are worth most. `cities` leaves those alone who will fire
at you: in recorded matches computer players opened their silos 4 to 33 minutes after DEFCON 1, half of them within ten,
and a full one then fires for ten minutes. You know a silo when one of your units has seen it, or when it has fired:
four of twelve when DEFCON 1 began in the recorded match, eleven a quarter of an hour later. And `aim` is one word for
all weapons. If you want submarines on cities and doomsday missiles on silos, order one of the two by hand (section 5).

#### `mirv`

| word | what the rules do |
|---|---|
| `at_once` (usual) | submarines fire these before their ordinary missiles |
| `reserve` | submarines keep them for silos that fire, and for the end |
| `never` | they stay on board |

The ten ordinary missiles of a submarine have no order of their own. They follow `release` and `aim`.

*Costs.* These are the strongest weapons of a side: twelve submarines carry 120 of them, and each has ten warheads. What
is kept back goes down with its submarine.

#### `doomsday`

| word | what the rules do |
|---|---|
| `at_once` | silos fire all of these first, one per second |
| `reserve` (usual) | silos fire up to five at an enemy silo that fires within 30 degrees, and the rest at the end |
| `never` | they stay in the silos |

*Costs.* This order is stronger than `silos=defend`. A silo that fires doomsday missiles does not defend, and it needs
340 seconds to get back. `at_once` takes all six out of defence in the first strike. `reserve` takes the silo from which
the missiles are there soonest: for two enemy silos in Africa one of Europe's, for two in Russia two.

#### `silos`

| word | what the rules do |
|---|---|
| `defend` (usual) | all shoot down missiles, and fire their own only at the end |
| `half` | half of those that are left fire, rounded down: three of six, two of five, none of one |
| `all_out` | all fire until they are empty, and defend then |

*Costs.* A silo either fires or defends. It needs 35 seconds to get ready and 30 between two missiles, so its 20
missiles take ten minutes, and then 340 seconds until it defends again. Defence stops a trickle and no flood: in one
match six silos shot down 6 of 168 missiles that came at Europe. But what waits, burns. In sixteen matches of the rules
129 missiles were lost on average in silos and submarines that were hit.

With the usual orders the silos defend, one or two leave for each enemy silo that opens fire near you, and all fire at
the end. Only `silos=defend doomsday=never ending=keep_defending` keeps them all in defence to the last second.

#### `submarines`

| word | what the rules do |
|---|---|
| `coasts` (usual) | send them as close to the enemies' people as they can get before DEFCON 1 |
| `home` | send them to the sea nearest to your own cities |

*Costs.* A missile flies about eight seconds for every degree (111 km). From near his coast it is there first. From home
others hit first. Decide this early: from the first second on a submarine can sail 36 degrees until DEFCON 1, from
minute 13 on only 20. The rules place submarines on the enemy's side of your waters in both cases.

#### `fleets`

| word | what the rules do |
|---|---|
| `coasts` | send battleships and carriers near the enemy, where their radar can see his silos |
| `between` (usual) | send them together a little less than half of the way from us to the nearest enemy |
| `home` | send them where submarines of computer players come up to fire at you, or else near your own cities |

*Costs.* What `coasts` is worth in points has not been measured. `home` won nothing against `between`: one point on
average, in five matches with the same luck. It is not near, either: for Europe those waters lie 8 to 28 degrees from
the nearest city. The orders only say where a fleet goes. Whom it shoots at there, the game decides.

#### `fighters`

| word | what the rules do |
|---|---|
| `scout` (usual) | send one every 30 seconds over places where a silo may stand that nobody has seen |
| `guard` | send two at the enemy bomber that is nearest to your people, if a base of yours is within 22 degrees of it |
| `stay` | send none |

*Costs.* A scout is sent up to 44 degrees far, and beyond half of that it does not come back. Without scouts and radar
the rules know few silos. Under `stay` the game itself still sends fighters up from carriers when an enemy comes near.

#### `bombers`

| word | what the rules do |
|---|---|
| `strike` (usual) | send up to four about every minute, with a missile each, as soon as `release` allows it |
| `ships` | send one at every ship in sight within 60 degrees, submarines too, from DEFCON 3 on |
| `stay` | send none |

*Costs.* An airbase that has sent a bomber stays set to bombers and sends no more scouts. A bomber that is sent at a
ship takes a nuclear missile along for nothing, and if it is lost, both are. An airbase has ten of them, a carrier six.

#### `ending`

| word | what the rules do |
|---|---|
| `fire_everything` (usual) | fire all that is left, also at empty cities. Only MIRVs still want 200,000 people |
| `keep_defending` | leave the silos in defence. The submarines fire on at what is worth it |

*Costs.* A missile that is still in its silo at the end has earned nothing. But when the enemies have hardly anybody
left, your own people are all that can still be lost. Then `silos=defend ending=keep_defending` is right, at once.

#### `dead_hand`

| word | what the rules do |
|---|---|
| `off` (usual) | nothing by itself |
| `armed` | fire all that is left at those who hit us, if the commander is silent for five minutes (section 4) |

### The numbers behind the words

| what | how much |
|---|---|
| the rules plan a nuclear strike | every 20 seconds of the game, from DEFCON 1 on |
| "the end" for submarines and bombers | from 55:00 on, 25 minutes after DEFCON 1, or when the victory timer runs |
| "the end" for silos that defend | from 70:00 on or with the timer, while at most six foreign warheads may hit you |
| an enemy silo "fires" | when we saw it last, it was in another state than defence |
| hits that destroy a silo, an airbase, a radar station | 5, 2, 1 |
| a city is worth an ordinary missile | from 300,000 people on. Silos told to fire, and all at the end, take less |
| the rules build | at once, in a minute and a half. For a model they wait until it has spoken, two minutes at most |

To have a building elsewhere, place it before the rules do: `defcon place silo 2 --near Berlin`.

### Where this version does not keep its word

1. **`spare` does not hold for aircraft.** With `bombers=ships` or `fighters=guard` the rules attack ships and bombers
   of a team that is spared, or that you have a ceasefire with. Only allies are safe.
2. **After a strike of the dead hand the first `defcon orders release=at_once` stops it.** The shell compares what you
   type with the orders of the dead hand and finds nothing new, and your old orders hold again. Type it twice. `defcon
   orders --clear` has the same fault. At the MCP server once is enough.
3. **A model at the MCP server can miss such a strike.** If its next call is refused, no answer ever says it.

## 3. When a commander is asked, and what he is shown

These are the moments at which a thought is worth its time, the most urgent first. Each comes once in a match, only the
first again and again in `defcon-player`. What it says is only what this side has seen, in numbers.

| moment | when | orders that are worth deciding then |
|---|---|---|
| `dead_hand_counts` | our land is hit, and the dead hand is armed | `dead_hand` `release` `first` `silos` |
| `victory_timer` | the final countdown runs | `ending` `silos` `first` |
| `silos_fire_t1` | known silos of an enemy are ready to launch, once for each enemy | `first` `aim` `mirv` `doomsday` |
| `nobody_fires` | six minutes of DEFCON 1, and no nuclear weapon seen | `release` `first` `aim` `silos` |
| `first_exchange_over` | six minutes after the first missile | `first` `spare` `aim` `silos` |
| `before_defcon_1` | the last two minutes before nuclear weapons are allowed | all from `release` to `silos` |
| `defcon_3` | ships and aircraft may fight | `fighters` `bombers` `fleets` `first` |
| `before_placing` | the first two minutes, while nothing is built | `first` `spare` `submarines` `fleets` |
| `start` | DEFCON 5 and 4, for whoever was not asked before | `first` `spare` `submarines` `fleets` |

The three kinds of commander meet these moments in different ways:

| | you, with `defcon orders` | a model, through the MCP server | a model, in `defcon-player` |
|---|---|---|---|
| who asks | nobody | `wait` comes back | the program |
| what is shown | what you look at | the brief | the brief, a picture and a question |
| the answer | `defcon orders NAME=VALUE` | `command(NAME=VALUE)` | one JSON object |
| the war meanwhile | goes on | stands still for two minutes | stands still, with `--host` |

It stands still only against nothing but computer players, and if the match allows a pause (`host_match` and
`defcon-player --host` see to that, `defcon host` does not). With other people the rules fight on under the last orders.

**You** have to look for yourself. `defcon report` tells the situation, `defcon look --out war.png` takes a picture, and
in a third window `defcon watch --only defcon launch city_hit victory_timer` prints the turns of the war as they come.

**A model at the MCP server** calls `wait`, and it comes back at these moments, all but the first: whoever waits is
there. (`before_placing` comes with the answer to `autopilot(mode="full")`.) It also comes back at every new DEFCON
level, for the first launch of each enemy, for heavy losses (8 million dead since the last report, the next time 16,
then 32), for a chat line, a vote, an ally won or lost, and the end. Lost ships and hits on others do not end it. One
call takes 25 seconds of real time at most (40 when nothing is left to fire, more on a busy computer), so a long quiet
time needs several. The answer says what has woken it, which orders are worth a thought, and then gives the brief: what
is new, in about 1,300 characters, where the full report has 7,500. `situation` tells the rest, and `look` takes a
picture. The match stands still, if it can, for two minutes of real time after the model's last call. Then the rules
fight on, whether it has said anything or not.

**A model in `defcon-player`** is asked by the program: at the same moments, at the first launch of each enemy, after 8
million dead, when somebody speaks to it, at a vote, when it wins or loses an ally, and at DEFCON 1 after five quiet
minutes. If its last answers have changed nothing, the program waits ten or fifteen. At least a minute of the game lies
between two questions, unless the dead hand counts. The first one comes before anything is built, and the rules wait for
the answer for two minutes of the game. Each question is new and short: 1,700 to 3,900 characters against two enemies,
up to 4,200 against five, and a picture of the world if the model can see. With 6 billion parameters or more it may say
what it wants to see next, on the map or on the globe. There is no conversation behind it, only a note of 30 words that
the model writes to itself. It is asked for the orders of the moment, and besides for `release` as long as it holds its
fire, for `dead_hand` as long as that is armed and once before DEFCON 1, and for `spare` when that no longer fits the
war. If it does not answer, its last orders stay in force. While the match stands still, a silent server at home is
asked every five seconds for two minutes, and a slow model again at once, with three times as long. After that, or in a
match that goes on, it is asked again after 20 seconds, then after 40, and so on up to every five minutes.

This is a brief from a recorded match, with its long lines wrapped and the question cut:

```
BRIEF at 00:33, DEFCON 1. Nuclear weapons are allowed.
WHY YOU ARE ASKED: t1 Player 1 and t2 Player 2 have launched nuclear missiles, for the first time in this match.
YOUR ORDERS IN FORCE: None yet, your staff does what usually works best.
YOU hold Europe: 36 points (nobody has more), 90 of 100 million people alive.
t1 "Player 1" holds North America, enemy: -10 points, 89 of 100 million alive. He has killed none of yours. He has
  launched missiles, the last ones 3 minutes ago. You have seen 1 silo of his, none of them fires. His largest cities:
  c2 Los Angeles 10, c3 Chicago 7, c4 Houston 5 million.
t2 "Player 2" holds Africa, enemy: -7 points, 89 of 100 million alive. He killed 9.5 million of yours. ...
COMING AT YOU: 62 missiles, the first hits in 2 seconds: Paris 7, London 6, Rome 5, Berlin 5, Barcelona 4 ...
YOU STILL HAVE 30 missiles and 90 MIRVs of 10 warheads each in submarines, 8 missiles and 60 doomsday missiles ...
NEWS: t2 has launched missiles; t1 has launched missiles; t2 hit your city Madrid, 5.1 million dead; ...
PICTURE: the whole world on the flat map. ...
ANSWER with one JSON object. ...
```

And this is what a small model answered in a real match, two minutes before DEFCON 1 (shortened):

```
{"why": "We must fire t1's big cities before his silos can turn off their defense.",
 "note": "Bombers on t1 cities first. Subs to coast. Don't fire silos yet.", "say": "T1 cities, go. Hold the line.",
 "release": "after_their_silos", "first": ["c57", "c56", "c58"], "aim": "cities", "mirv": "reserve"}
```

## 4. The dead hand

The idea belongs to the maker of the mod "Defcon Deterrence". It was to have a "perimeter", a dead hand that strikes
back while the player is away from the computer, and that part was never finished. Here it is the thirteenth order.

### The rule

The dead hand strikes when all of this is true:

1. The order `dead_hand=armed` is in force.
2. A nuclear weapon has hit our land: one of our cities, or a building of ours. Ships do not count, and neither do our
   own missiles, nor the wreck of an aircraft that falls on a city.
3. Nothing was heard from the commander for five minutes after the first hit, or after his last word if that came later.
4. The match runs, and the seat is not in the mode `off`.

**The five minutes are minutes of the game: 300 seconds of its clock.** At speed 20 that is 15 seconds of real time, at
speed 5 one minute, at speed 1 five minutes. While the match stands still, the clock stands still, too.

### What counts as a word from the commander

| commander | this is heard | this is not |
|---|---|---|
| you, beside `defcon autopilot` | every `defcon orders` that is accepted | `defcon orders --words`, any other command |
| a model at the MCP server | every call of any tool, also a `wait` that runs | what it says to you in the chat |
| a model in `defcon-player` | every answer that can be read, also work on one | a server that is down or too slow |

A word starts the five minutes anew. It need not change anything: `defcon orders` alone is enough. It does not disarm
the hand. `defcon orders dead_hand=off` does.

- **Nobody warns you.** At speed 20 no person types often enough. Play at speed 1 if the hand shall wait for a person.
- **A model at the MCP server** is silent from the last answer that it got. A match that can stand still does so for two
  more minutes of real time, and then the five minutes of the game begin. In any other they begin at once.
- **`defcon-player` asks its model again in time,** at the latest two minutes before the hand would strike. A model that
  is at work on its answer is there. The hand strikes for one whose server has died, or who takes too long.

### What it does

It gives itself orders: `release` and `mirv` at once, `bombers=strike`, `ending=fire_everything`. Those who hit us stand
in `first`, whoever killed most of us at the front. Everybody else stands in `spare`. If nobody knows whose weapons they
were, it goes at every enemy that you have not spared. The silos fire everything, too. Only while more than six foreign
warheads are known in the air that may be for you they go on defending, and fire when it is quieter.

It takes over every unit, also those that you were using by hand. It ends your ceasefire with whoever hit us. It says
one line to everybody in the chat. If a model plays its seat by hand, the rules take it over for this, and keep it.

### When you come back

The hand acts for somebody who is not there. With your next word you command again. Your own orders are in force, and
what waits against them is taken back: under `release=hold` that is every missile that has not left. A line says what
has left meanwhile and what was stopped: in the first window, with the next question of `defcon-player`, or with the
next answer of the MCP server. `release=at_once` lets missiles fly on (in the shell say it twice), but as your own
strike: also at those who did nothing to you. The hand stays armed and counts five minutes from your word.

### What it does not do

- **It does not win.** It is revenge. Twice it struck for a side whose commander was really gone, and both matches were
  lost, 99 to 137 and -18 to 243. When it strikes, the others have been hitting us for five minutes.
- **It does not threaten.** Nobody is told that it is armed. If it is to deter anybody, say so in the chat.
- **It adds little to a side that fires anyway, and can harm it.** The rules fight on for a silent commander. The hand
  only forgives everybody who has not hit you yet, and takes all silos out of defence. It makes sense with
  `release=hold` or `after_their_silos` (`when_attacked` opens long before the first hit), or if a model plays by hand.

**It has been wrong four times.** Three times it struck for a commander who was there: his `wait` was running, and that
did not count as a word. (It does now.) The fourth time was worse. Twenty minutes into a real match a fighter was shot
down half a degree from Nizhny Novgorod, and its explosion killed 100,000 people there. The version of that hour took
this for a nuclear attack. A small model held the seat, with `release=hold` and the hand armed, and was asked at once.
Its answer, "Do not fire yet", came 18 seconds of the game after the hand had struck, and four and a half minutes before
the first missile could leave. The program between them threw it away. When DEFCON 1 began, 120 MIRVs and 60 doomsday
missiles were ordered within seconds, at five countries that had fired nothing. That side won, 613 to 77. It was no
revenge. It was a first strike that nobody had ordered. Three rules above come from that match: only nuclear weapons
count, a model at work on its answer is there, and whoever comes back can stop it.

### Try it

With a match that runs (the first two commands of section 1), one command arms the hand and lets the rules play:

```
defcon autopilot --order release=hold --order dead_hand=armed
```

Say nothing more, and it strikes five minutes of the game after the first hit. In another window, this is your word:

```
defcon orders
```

With a small model in the seat, add `--order release=hold --order dead_hand=armed` to its command of section 1. To see
the hand strike, stop the model's server when the war has begun. Tell a model at the MCP server to begin with
`command(release="hold", dead_hand="armed")`.

## 5. Past the orders, by hand

Orders are for what lasts. Some things only a hand can do: put a building where you want it, choose the ship that a
fleet shoots at, offer a ceasefire or an alliance, share radar, talk. The rules do none of that. (They hunt submarines
with `bombers=ships` and `fleets=home`, and the dead hand says one line.)

**Through the MCP server** a model uses `strike`, `order` and `place` beside its standing orders. The rules then leave
those units alone until they have done what they were told, and ten minutes of the game at the longest. At speed 20 that
is half a minute. When DEFCON 1 begins they take back every unit that has no missiles waiting, so a submarine that was
sent somewhere at minute 25 fires with the others.

- A fleet that you only `place` is not left alone: the rules send it on. Give it an `order` to move as well.
- Silos that you fire by hand belong to the half of `silos=half`.
- The reflexes are less patient. Under fire, a silo without orders goes back to defence 45 seconds after your last one.
- Whoever lets the rules play after a longer time without them hands over every unit, also those that he ordered just
  before. `autopilot(mode="reflexes")` takes the controls back.

**From a shell, a running `defcon autopilot` does not notice.** The commands `strike`, `order` and `move` in a second
window go to the game, and the autopilot goes on using the same units. What you have queued in a silo is usually fired
(in a trial without the game 9 of 280 strikes were undone), and then the silo goes back to defence. Under `silos=half`
or `all_out` it gets more targets first, and so do your submarines whenever they may fire. Only `defcon orders` reaches
the autopilot. For more work by hand stop it with Ctrl+C and start it again later. The orders still hold then.

**In `defcon-player`** a commander has only orders, a chat line, deals with people, and a wish for its next picture.

## 6. The logbook and the albums

Whoever commands leaves a trace: a file with one JSON object per line.

| who plays | the logbook |
|---|---|
| `defcon autopilot` | `seats/logbook-PORT.jsonl`, one file for each game client. `--no-logbook` writes none |
| `defcon-mcp` | the same file |
| `defcon-player`, as commander | `matches/DATE-NAME-logbook.jsonl`, beside the transcript `DATE-NAME.jsonl` |
| `defcon-album war` with `--order` | `logbook.jsonl` in the folder of the album. Without an order it writes none |

`seats` and `matches` lie in the home folder of the package: `%LOCALAPPDATA%\defcon-ai` on Windows,
`~/.local/state/defcon-ai` on Linux, `~/Library/Application Support/defcon-ai` on macOS, or wherever `DEFCON_AI_HOME`
says. `PORT` is the port of the game client, usually 5030. `defcon client` shows it. All matches go into the same file.

| kind of line | what it says |
|---|---|
| `match` | a match begins: who plays, in which lands, and the folder of the recording, if the program knows it |
| `order` | who gave an order, what it changed, that in plain words, and all orders that hold from then on |
| `hand` | what a model did with a tool, past its orders |
| `act` | what the rules did, one sentence each |
| `dead_hand` | the hand has struck, and why |

`time` is the clock of the game in seconds. `by` is `person`, `model`, `leadership` (the option `--order` of
`defcon-player`), `commander` (that of `defcon-album war`) or `dead hand`, and `person, back` or `commander, back` when
somebody has his own orders again. This prints the story of the last match:

```python
from defcon_ai import logbook

for line in logbook.read("logbook-5030.jsonl", last_match=True):
    if line["kind"] == "order":
        print(line["time"], line["by"], *line["words"].values())
```

**A book from a match.** `defcon-album` draws pictures of a recorded match with the film camera of the game and puts the
orders between them: what was ordered, what the rules did under it, and, for a model in `defcon-player`, why it was
asked, what it was shown and what it answered. (The MCP server does not write that down.) It needs the game itself, not
only the client without pictures. A match with its album:

```
defcon-album war --ai 2 --order release=hold --order dead_hand=armed --title "Dead hand"
```

An album of a match that you have commanded yourself needs the recording. The game client that can draw always keeps
one, the headless one only if it is started with `defcon client start --record`. It is complete when the match has been
left (`defcon leave`). Then the logbook is enough, if the recording lies in a usual folder. (Else name it, too:
`defcon-album print FILE.dcrec --log logbook-5030.jsonl`.)

```
defcon-album print logbook-5030.jsonl
```

The folder `albums` of the repository has several such books. `two-commanders.pdf` has the match of section 2. Two are
about the dead hand: `dead-hand.pdf` shows the first match of section 7 that was lost, and the second half of
`black-saturday-second-edition.pdf` the strike that nobody had ordered, second by second.

## 7. What is measured, and what is not

All matches were played with the real engine of preview 5b, its Windows programs run through Wine on Linux. The files
are in the folder `evidence` that comes with this package, without those of the arena. They are not in the repository.

| match | who commanded | score, this side first | file |
|---|---|---|---|
| Europe against two | a language model, with orders | **302** : 62 : -77 | `playtest5/REPORT.md` |
| Europe against two | a language model, every order by hand | **286** : 14 : -31 | `playtest3/REPORT.md` |
| Russia against three | a language model without pictures, by hand | **398** : 48 : 13 : -83 | `playtest4/REPORT.md` |
| Europe against two | a script, with `defcon orders` in a second shell | **191** : 97 : -8 | `main/live_orders/` |
| Europe against two | nobody, `release=hold dead_hand=armed` | 99 : **137** : 3 | `main/live_dead_hand/` |
| Europe against two | nobody, the same orders | -18 : **243** : 58 | (arena) |
| 16 matches against two | nobody, no orders at all | 252 on average: 11 won, 1 lost, 4 stopped | (arena) |

What they show:

- **Orders are obeyed.** Under `release=hold` not one missile was in the air 2 minutes 41 seconds into DEFCON 1. Then
  came `release=at_once silos=half`, and at 33:17 on the clock 32 MIRVs were ordered from 11 submarines.
- **A commander has less to do.** The one with orders made 124 calls and read 138,000 characters. The two that played
  the same version by hand made 291 and 314 calls and read 287,000 and 339,000.
- **The dead hand keeps its rule.** The first missile came down on Istanbul in minute 52, and the hand struck at 57:28
  by the recording (at 58:44 by the logs, which noted the end of that step). Until then it had fired nothing nuclear.
- **The rules are strong without anybody.** An earlier version of them, with the usual orders, won 11 of 16 matches
  against two computer players and lost one. The arena stopped the other four after three hours of the game, with this
  side far ahead. A commander has to be better than that to be worth his time.

### The matches of the small local model

<!-- LOCAL MODEL: THE ONE PLACE FOR ITS RESULTS. One row for each match, a sentence below for what it taught. -->

Qwen 3.5 with 4 billion parameters and its eyes, behind the llama-server that hearth comes with, on three of four
processor cores that had other work to do, without a graphics card.

| match | score, this side first | asked | tokens in, out | file |
|---|---|---|---|---|
| Europe against two | **112** : 94 : 83 | 26 times | 50,400, 2,500 | `qwen/commander-match/` |
| Russia against five, hand armed | **613** : 77 : 6 : -2 : -5 : -101 | 12 times | 22,600, 1,200 | `qwen/perimeter/` |

Most answers took one to two minutes, the first four of the first match five to eight. In that match another program
used up the memory of the machine, the system ended the model's server, and the rules held the seat alone for twenty
minutes of the game (one minute of real time). It shows that a small model can lead a match to its end, and no more: the
rules alone do better on average. The second match was decided by the mistake of section 4.

### Not measured

- **Which orders win most.** The arena has tried `aim=silos`, `doomsday=at_once`, `silos=all_out doomsday=at_once` and
  `fleets=home` against the usual orders, in 3 to 8 matches with the same luck. No difference was more than chance.
- **Whether a commander beats the rules.** Nobody has played the same luck twice, once with him and once without.
- **`release=when_attacked`** has not been used in any of these matches. Tests on recorded matches hold it.

### What nobody could verify here

- hearth itself. Only the llama-server that it stands on was used, built from the same source.
- Any model on a graphics card, and the model with 9 billion parameters in a match.
- Windows without Wine. `install.bat`, the commands and two whole matches ran with real Windows Pythons, inside Wine.
- Claude with a key. There was no key for any model.
- People as opponents. Everybody who was beaten here was a computer player.

## 8. For people who want to change it

Everything is Python, in `src/defcon_ai`. Only `defcon-mcp`, and Claude in `defcon-player`, need a package beside it.

| piece | where | tests that hold it |
|---|---|---|
| the words, the moments, orders in English | `doctrine.py` | `unit/test_doctrine.py` |
| what the rules do under each order | `autopilot.py` | `recorded/test_orders_in_force.py` |
| who fires at what | `salvo.py`, `habits.py` | `unit/test_salvo.py`, `recorded/test_doctrine_matches.py` |
| the dead hand | `autopilot.py` | `recorded/test_orders_in_force.py`, `recorded/test_blasts.py` |
| the seat: who is heard, whose orders hold | `cockpit.py` | `unit/test_logbook.py`, `recorded/test_seat.py` |
| `defcon orders`, `defcon autopilot` | `cli.py` | `unit/test_cli_autopilot.py`, `recorded/test_commands.py` |
| the tools `command` and `wait` | `mcp_server.py`, `alarm.py` | `unit/test_tools_wait.py`, `unit/test_tools_alarm.py` |
| the small commander | `player/commander.py`, `player/brief.py` | `unit/test_small_commander.py` |
| its question and its answer | `player/orders.py` | `unit/test_small_orders.py` |
| the logbook and its album | `logbook.py`, `dispatches.py` | `unit/test_logbook.py`, `unit/test_album_dispatches.py` |
| who wins more, over many matches | `arena.py` | `unit/test_arena_numbers.py`, `unit/test_arena_plan.py` |

The tests of `unit` and `recorded` need no game. The recorded ones play real matches back and look at what is ordered.

**A fourteenth order.** Add a field to `Doctrine` and an entry to `WORDS`, both in `doctrine.py`. `defcon orders`, the
tool `command`, `defcon-player`, the arena and the logbook know it from then on. (The reports show no orders.) Teach the
rules to read it in `autopilot.py`. If a commander shall be asked for it, name it in a moment of `doctrine.moment`. Then
write a test that shows what the rules order with it and without it, in `recorded/test_orders_in_force.py`.

**Better usual orders.** The arena plays the same seats and the same luck with different orders and says whether the
difference is more than chance:

```
defcon-arena play --apart --matches 30 --pilot usual=autopilot --pilot wait=autopilot:release=when_attacked
```

**Something else than a language model.** Whoever can write `seats/orders-PORT.json` can command a running autopilot. It
looks at that file twice a second and takes each change as a word from the commander. What it leaves out is as usual.
