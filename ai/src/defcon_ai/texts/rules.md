# DEFCON: the rules that matter

DEFCON is a real-time strategy game about nuclear war, played on the globe. Up to six players each hold a territory with 100 million people:
North America, South America, Europe, Russia, South Asia or Africa. Nobody can save all of them. You win by killing more people than you lose.

## The clock

The match runs at speed 1, 5, 10 or 20, the slowest that any player asks for, and it stops for nobody. The one exception: against nothing but
computer players it can stand still while you think, and you are told so if it does. All times in the reports are seconds of the game. The
DEFCON level decides what is allowed:

| DEFCON | usually after | allowed |
|---|---|---|
| 5 | 0 min | Place buildings and fleets. No fighting. |
| 4 | 6 min | Placing goes on. Radar starts to show foreign units. |
| 3 | 12 min | Placing is over, what was not placed is lost. Ships and aircraft fight. |
| 2 | 20 min | The same. The last quiet minutes. |
| 1 | 30 min | Nuclear weapons, MIRVs and doomsday missiles too. |

## What you have

The usual match gives each territory 6 silos, 7 radar stations, 4 airbases, 12 battleships, 12 carriers and 12 submarines. A unit is
in one state at a time. Distances are degrees of the globe (one is 111 km), times are seconds:

| unit | state | reaches | ready after | then every | what it does |
|---|---|---|---|---|---|
| silo | launch | all | 35 | 30 | fires its 20 missiles |
| silo | doomsday | all | 1 | 1 | fires 10 more, a magazine of their own |
| silo | defend | 30 | 340 | 60 | shoots at missiles and aircraft |
| airbase | fighters | 45 | 18 | 20 | sends up its 5 fighters |
| airbase | bombers | 140 | 120 | 120 | sends up its 5 bombers. Has 10 missiles for them |
| carrier | fighters | 45 | 10 | 20 | sends up its 5 fighters |
| carrier | bombers | 140 | 120 | 120 | sends up its 2 bombers. Has 6 missiles for them |
| carrier | antisub | 5 | 240 | 60 | hunts submarines with depth charges |
| battleship | attack | 10 | 60 | 20 | guns against ships, aircraft and submarines that it can see |
| sub | passive | 5 | 240 | 20 | hidden. Attacks ships that come near |
| sub | active | 8 | 20 | 15 | sonar. Attacks ships and submarines, and can be found |
| sub | launch | all | 20 | 10 | fires its 10 missiles |
| sub | mirv | all | 10 | 10 | fires 10 more, a magazine of their own. Each splits half-way into 10 warheads |
| bomber | naval | 20 | 60 | 30 | against ships |
| bomber | launch | 25 | 240 | 120 | fires its one missile, 240 seconds after it was sent at a city or building at the earliest |

- A fighter has fuel for 45 degrees: 22 out and back, or 45 one way. A bomber has fuel for 150. They land on any airbase or carrier of yours
  that has room, or are lost.
- For one degree a missile needs 8 seconds, a fighter 10, a bomber 20, a warship 33, a submarine 50.
- They see: radar station 40 degrees, airbase and carrier 15, silo, battleship and bomber 10, fighter 6.
- A missile hits everything within 2 degrees, also what is yours. Ships sink. Of a silo's missiles half are lost with each hit, and the fifth
  destroys it, an airbase the second, a radar station the first.
- Whatever guns or torpedoes destroy explodes: ships, aircraft and missiles. Within 0.6 degrees that kills up to 15% of a city, hurts a silo as
  much as a hit, and takes ships and aircraft with it. So you can lose ships to the wreck of an enemy, and people before DEFCON 1.
- Ships sail in fleets of up to six and only through water. When the submarines of a fleet come up to fire, it stops. No ship can enter the
  Mediterranean, Black Sea, Baltic, North Sea, Gulf of Mexico, Hudson Bay, Red Sea, Persian Gulf, Yellow Sea or Sea of Japan.
- **Foreign warships slow a fleet down**, anybody's, in peace, too: battleships and carriers 7 degrees away to half of its speed, 4.5 degrees or
  nearer to a fifth. Fleets of nothing but submarines are not slowed.
- Ships that you order to attack take their fleet along until it is 5 degrees from the target. From DEFCON 3 on they also fight by themselves what
  comes near, and carriers send up all their fighters.
- A bomber may start before DEFCON 1 if it gets within 25 degrees of its target after DEFCON 1 has begun. Sent four minutes before at something
  37 degrees away or more, it fires when the war begins.

## Seeing

You see what your radar, ships and aircraft cover. Buildings that you have seen once stay known, moving units remain as ghosts where they were
last seen, and fade. Everybody hears of every launch: from then on the silo is known to all, and of a submarine they learn where its fleet is.

## Missiles and people

A hit on a city kills about half of the people who are still alive right below, fewer farther away, and nobody at 2 degrees. So the first hits
count most. A silo that defends has a chance of one in four per shot, once a minute: six of them stop one or two missiles a minute, whether ten
come or a hundred. A MIRV goes to its target with one warhead. The other nine fall on cities around it, of everybody but you and your allies.

## Points and the end

In the usual scoring you get 2 points for every million people you kill and lose 1 point for every million of yours who die. The report shows the
score as the game counts it. When only a fifth of all nuclear weapons in the world is left, a victory timer starts, usually 45 minutes. When it
has run down the highest score wins. Weapons that are still in their silos then have earned nothing.

## Other players

- **Allies** have the same alliance number. They do not shoot at each other and can share radar. The members of an alliance vote on who joins it
  and who is thrown out. Only one player wins in the end.
- **A ceasefire binds only you**, and he is not told: your units hold their fire, your silos do not shoot at his missiles either, and missiles of
  yours that fly to him at that moment destroy themselves. What you order later flies, and the ceasefire stays. So whoever keeps one has no
  defence against the one who breaks it.
- Everybody can talk in the chat, to all, to the allies, or to one player in private. Computer players do not talk, do not vote and make no deals.
- **An armed dead hand** fires everything that is left at those who hit you, if nuclear weapons have hit your land and nothing is heard from you for
  five minutes of the game. Any call of a tool, and a wait that is running, tells it that you are there.
