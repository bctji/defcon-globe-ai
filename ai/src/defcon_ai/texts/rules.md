# DEFCON: the rules that matter

DEFCON is a real-time strategy game about nuclear war, played on the globe. Up to six players each hold a territory: North America,
South America, Europe, Russia, South Asia or Africa. Every territory has 100 million people in its cities, and nobody can
save all of them. You win on points: by killing more people than you lose.

## The clock

The match runs at speed 1, 5, 10 or 20, at the slowest speed that any player asks for, and it stops for nobody. The one exception: with
nothing but computer players against you it can stand still while you think, and you are told so if it does. All times in the reports are
seconds of the game. The DEFCON level decides what is allowed:

| DEFCON | usually after | allowed |
|---|---|---|
| 5 | 0 min | Place buildings and fleets. No fighting. |
| 4 | 6 min | Placing goes on. Radar starts to show foreign units. |
| 3 | 12 min | Placing is over, and whatever was not placed is lost. Ships and aircraft fight. No nuclear weapons. |
| 2 | 20 min | The same. The last quiet minutes. |
| 1 | 30 min | Nuclear weapons. |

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
| bomber | launch | 25 | 240 | 120 | fires its one missile, never sooner than 240 seconds after it was sent at a city or building |

- A fighter has fuel for 45 degrees: 22 out and back, or 45 one way. A bomber has fuel for 150. Aircraft without fuel are lost. They land
  on any airbase or carrier of yours that has room.
- For one degree a missile needs 8 seconds, a fighter 10, a bomber 20, a warship 33, a submarine 50.
- They see: radar station 40 degrees, airbase and carrier 15, silo, battleship and bomber 10, fighter 6.
- Each hit on a silo burns half of what is left of its 20 missiles, and the fifth destroys it. An airbase dies from the second hit, a
  radar station from the first. One missile hits all ships and buildings within 2 degrees.
- What gunfire shoots down explodes, missiles too. Within 0.6 degrees that kills up to 15% of a city, hurts a silo as much as a hit, and
  destroys ships and aircraft. So ships are lost "to your own fire", and people die before DEFCON 1.
- Ships sail in fleets of up to six. A fleet moves as one, and only through water. When its submarines come up to fire, it stops. No ship can
  enter the Mediterranean, Black Sea, Baltic, North Sea, Gulf of Mexico, Hudson Bay, Red Sea, Persian Gulf, Yellow Sea or Sea of Japan.
- A bomber cannot prepare its missile before DEFCON 1 by waiting somewhere. Sent at a city from its base, it may start earlier, as long as it
  arrives after DEFCON 1 has begun.
- From DEFCON 3 on ships fight what comes near without being told. Carriers send up all their fighters then, and switch to bombers when
  none are left.

## Seeing

You see what your radar, ships and aircraft cover, and nothing else. Buildings that you have seen once stay known. Moving units
that leave your radar remain as ghosts at the place where they were last seen, and fade. Everybody hears of every launch: from then on
the silo is known to all, and of a submarine they learn where its fleet is. Allies can share their radar.

## Missiles and people

A missile flies an arc over the globe and takes minutes. Every hit on a city kills about half of the people who are still alive there,
so the first hits count most. A silo that defends has a chance of one in four per shot, once a minute: six of them stop one or two
missiles a minute, whether ten come or a hundred. A MIRV goes to its target with one warhead. The other nine fall on cities around it, of
everybody but you and your allies, also of a team that you have a ceasefire with.

## Points and the end

In the usual scoring you get 2 points for every million people you kill and lose 1 point for every million of yours who die. Other
matches count only survivors, or only kills, and the report shows the score as the game counts it. When only a fifth of all nuclear
weapons in the world is left, a victory timer starts (usually 45 minutes of game time). When it has run down the match is over and
the highest score wins. Weapons that are still in their silos then have earned nothing.

## Other players

Players with the same alliance number are allies: they do not shoot at each other and can share radar. The members of an alliance vote
on who joins it and who is thrown out. Only one player wins in the end. A ceasefire binds only you: your units hold their fire, and
your missiles that are in the air to that team destroy themselves. He is not told, and has to do the same himself. Everybody can talk in
the chat, to all, to the allies, or to one player in private. Computer players do not talk, do not vote and make no deals.

An armed dead hand strikes for you if you cannot: when nuclear weapons have hit your land and nothing is heard from you for five minutes
of the game, everything that is left is fired at those who hit you. Any call of a tool tells it that you are there.
