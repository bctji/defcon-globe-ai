# DEFCON: the rules that matter

DEFCON is a real-time strategy game about nuclear war, played on the globe. Up to six players each hold a territory: North America,
South America, Europe, Russia, South Asia or Africa. Every territory has cities with people in them. Nobody can save all of them.
You win on points: by killing more people than you lose.

## The clock

The match runs at speed 1, 5, 10 or 20, at the slowest speed that any player asks for, and it stops for nobody. The one exception: with
nothing but computer players against you it can stand still while you think, and you are told so if it does. All times in the reports are
game seconds. The DEFCON level decides what is allowed:

| DEFCON | usually from | allowed |
|---|---|---|
| 5 | 00:00 | Place buildings and fleets. No fighting. |
| 4 | 00:06 | Placing goes on. Radar starts to show foreign units. |
| 3 | 00:12 | Placing is over, and whatever was not placed is lost. Ships and aircraft fight. No nuclear weapons. |
| 2 | 00:20 | The same. The last quiet minutes. |
| 1 | 00:30 | Nuclear weapons. |

## What you have

The usual match gives each territory 6 silos, 7 radar stations, 4 airbases, 12 battleships, 12 carriers and 12 submarines. The
report says what you really have, and the tool `options` tells for one unit what each of its states can do: reach, time to get
ready, time between shots, and stock.

- **Silo.** In state `launch` it fires long range missiles that reach everything. In state `defend` it shoots at missiles and
  aircraft that come near, and that is the only thing that stops missiles. It cannot do both, and switching takes minutes.
  Everybody sees a silo the moment it launches. A silo survives several hits, and loses missiles with each of them.
- **Radar station.** Sees far. One hit destroys it.
- **Airbase.** Sends fighters (state `fighters`) and bombers (state `bombers`), and stores the bombers' missiles.
- **Battleship.** Guns against ships, submarines that it can see, and aircraft.
- **Carrier.** Fighters, bombers, or hunting submarines with depth charges (state `antisub`).
- **Submarine.** State `passive`: hidden, sees and does little. `active`: sonar, attacks ships and submarines, can be found.
  `launch`: comes up and fires nuclear missiles from wherever it is, and everybody sees it then.
- **Fighter.** Fast and short of fuel. Scouts, and shoots down bombers and fighters.
- **Bomber.** Slow, flies far. State `naval` against ships, state `launch` to carry one nuclear missile close to its target.
- Aircraft that run out of fuel are lost. They land on any airbase or carrier of yours that has room.
- Ships sail in fleets of up to six. A fleet moves as one, and only through water.

## Seeing

You see what your radar, ships and aircraft cover, and nothing else. Buildings that you have seen once stay known. Moving units
that leave your radar remain as ghosts at the place where they were last seen, and fade. A launch from a silo or a submarine is
detected by everybody, with its position. Allies can share their radar.

## Missiles and people

A missile flies an arc over the globe and takes minutes of game time, longer for longer ways. Every hit on a city kills about half
of the people who are still alive there, so the first hits count most. A defending silo shoots at the missiles in its range, with
a chance of one in four per shot: single missiles are stopped, many at once get through.

## Points and the end

In the usual scoring you get 2 points for every million people you kill and lose 1 point for every million of yours who die. Other
matches count only survivors, or only kills, and the report shows the score as the game counts it. When only a fifth of all nuclear
weapons in the world is left, a victory timer starts (usually 45 minutes of game time). When it has run down the match is over and
the highest score wins. Weapons that are still in their silos then have earned nothing.

## Other players

Players with the same alliance number are allies: they do not shoot at each other and can share radar. Alliances are made and
left by vote, anybody can be thrown out, and only one player wins in the end. A ceasefire with another team stops your own units
from firing at it, nothing more. Everybody can talk in the chat, to all, to the allies, or to one player in private.
