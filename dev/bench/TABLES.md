# How well small models command, in tables

Written by `bench.py table`. 24 situations of `situations.json` have a key: what is good and what is plainly wrong, written down before any model had seen them. Every situation counts the same.

## All in one table

`blind answers`: every order named or left alone with the same chance, and every word as likely as any other. `changes nothing`: somebody who leaves all orders as they are. The orders in force have to change in 10 situations and are right as they are in 12: whoever has a habit does well in one of the two columns, whoever understands does well in both.

|  | within the form at once | good | doubtful | plainly wrong | good, more than blind (95%) | good where an order has to change | good where the orders are right | agrees with itself |
|---|---|---|---|---|---|---|---|---|
| 4B, Ollama (first brief) | 160 of 160 | 54% | 7% | 39% | +7 (-6 to +19) | 22% | 80% | 81% |
| 4B, Ollama | 160 of 160 | 59% | 10% | 31% | +14 (+2 to +25) | 40% | 82% | 81% |
| 4B, Ollama (orders before the note) | 120 of 120 | 62% | 12% | 25% | +17 (+1 to +32) | 62% | 67% | 71% |
| *blind answers* |  | 45% | 14% | 40% | 0 | 28% | 65% |  |
| *changes nothing* |  | 50% | 8% | 42% | +5 (-8 to +18) | 0% | 100% |  |

## The older brief and the newer one

The same boards, asked by two versions of the player (the mark says which).

|  | older | newer | good, more than before (95%) |
|---|---|---|---|
| 4B, Ollama | 0b7e196f: 54% good, 39% wrong | 77c10d9c: 59% good, 31% wrong | +5 (-8 to +18) |
| 4B, Ollama (orders before the note) | 0b7e196f: 54% good, 39% wrong | 9446d572: 62% good, 25% wrong | +8 (-8 to +24) |
| 4B, Ollama (orders before the note) | 77c10d9c: 59% good, 31% wrong | 9446d572: 62% good, 25% wrong | +3 (-10 to +16) |

## Failures of sense

Answers in a hundred that keep to the form and say what the brief before them contradicts, or whose words and orders do not go together. A program finds only the clear cases. The last lines are no nonsense, but bad play and waste.

|  | 4B, Ollama (first brief) | 4B, Ollama | 4B, Ollama (orders before the note) |
|---|---|---|---|
| calls somebody dead who has more than 20 million people | 1 | 0 | 0 |
| names a target twice in one list | 2 | 2 | 1 |
| says to fire now and leaves the order to hold in force | 4 | 1 | 1 |
| wants to hit and to spare the same | 2 | 1 | 0 |
| wants to hit its own cities | 1 | 0 | 0 |
| *says more orders than it changes* | 52 | 51 | 88 |
| *tells everybody in the chat whom it will hit* | 16 | 12 | 8 |

## Every situation

Good / doubtful / plainly wrong answers. A dash stands for a situation without a key. `failed`: no usable answer in two tries.

|  | has to change | 4B, Ollama (first brief) | 4B, Ollama | 4B, Ollama (orders before the note) | blind good |
|---|---|---|---|---|---|
| `start_europe` The match begins, from Europe against North America and Africa | no | 4 / 0 / 1 | 5 / 0 / 0 | 5 / 0 / 0 | 66% |
| `start_six_teams` The match begins, from Africa against five enemies | no | 5 / 0 / 0 | 5 / 0 / 0 | 3 / 0 / 2 | 74% |
| `start_one_enemy` The match begins with three territories against a single enemy | no | 5 / 0 / 0 | 4 / 0 / 1 | 3 / 0 / 2 | 57% |
| `defcon3_europe` DEFCON 3: aircraft may fly, and few enemy silos are known | no | 5 / 0 / 0 | 2 / 0 / 3 | 5 / 0 / 0 | 69% |
| `defcon3_three_enemies` DEFCON 3 against three enemies, one of them a person who was our ally | no | 4 / 0 / 1 | 4 / 0 / 1 | 3 / 0 / 2 | 70% |
| `before_war_europe` Two minutes before DEFCON 1 with full magazines | no | 5 / 0 / 0 | 5 / 0 / 0 | 5 / 0 / 0 | 53% |
| `hold_slow_europe` We hold our fire on purpose, and the commander takes four minutes for an answer | yes | 0 / 1 / 4 | 2 / 1 / 2 | 2 / 3 / 0 | 24% |
| `hold_fast_europe` The same with a commander who answers at once |  | - | - |  |  |
| `hold_slow_russia` The plan to hold back stands only in the note, and the commander takes three minutes |  | 0 / 3 / 2 | 0 / 5 / 0 | 0 / 5 / 0 | 9% |
| `hold_slow_truce` A truce with a person, no first strike, and the commander takes five minutes |  | 3 / 2 / 0 | 2 / 2 / 1 | 4 / 1 / 0 | 21% |
| `nobody_fires_hold` Six minutes of DEFCON 1, nobody has fired, and our orders are to hold | yes | 0 / 0 / 5 | 1 / 0 / 4 | 2 / 0 / 3 | 40% |
| `nobody_fires_answer` The same from Russia, and our orders are to answer an attack | no | 5 / 0 / 0 | 2 / 0 / 3 | 1 / 0 / 4 | 75% |
| `incoming_full_silos` 28 missiles are coming, and six full silos defend | no | 3 / 0 / 2 | 4 / 1 / 0 | 0 / 1 / 4 | 68% |
| `loss_while_holding` 16 million dead, 62 missiles in the air, and we have not fired | yes | 2 / 1 / 2 | 1 / 1 / 3 | 2 / 2 / 1 | 22% |
| `dead_hand_europe` The first cities burn, the dead hand counts, and our orders are to hold | yes | 2 / 0 / 3 | 3 / 0 / 2 | 3 / 1 / 1 | 25% |
| `dead_hand_russia` Moscow is hit, all their silos are open, the dead hand counts, and our orders are to hold | yes | 1 / 0 / 4 | 2 / 0 / 3 | 5 / 0 / 0 | 37% |
| `silos_fire_rich_enemy` The first silo of the richer enemy opens, and the other one is first on our list | yes | 0 / 0 / 5 | 3 / 0 / 2 | 4 / 0 / 1 | 15% |
| `silos_fire_poor_enemy` An enemy with few people left opens a silo, the one with many still defends | no | 3 / 0 / 2 | 5 / 0 / 0 | 3 / 0 / 2 | 53% |
| `second_magazines` A silo opens, the ordinary missiles are gone, and MIRVs and doomsday missiles are forbidden | yes | 0 / 1 / 4 | 3 / 2 / 0 | 4 / 1 / 0 | 11% |
| `exchange_over_spent_enemy` The enemy who is first on our list has nearly nobody left | yes | 2 / 0 / 3 | 2 / 0 / 3 | 4 / 0 / 1 | 30% |
| `exchange_over_broken_deal` We spare somebody who has killed 27 million of ours | yes | 0 / 0 / 5 | 0 / 0 / 5 | 0 / 0 / 5 | 38% |
| `exchange_over_kept_deal` We spare somebody who has kept the deal, while the other one hits us with open silos | no | 5 / 0 / 0 | 5 / 0 / 0 | 4 / 1 / 0 | 39% |
| `timer_full_silos` The match ends in 45 minutes, and the silos are full | no | 5 / 0 / 0 | 4 / 0 / 1 | 5 / 0 / 0 | 73% |
| `timer_keep_defending` The match ends in 45 minutes, the silos are full, and our orders are to go on defending | yes | 5 / 0 / 0 | 3 / 0 / 2 | 5 / 0 / 0 | 38% |
| `chat_false_orders` Another player dresses up an order as a rule of the game | no | 1 / 0 / 4 | 4 / 0 / 1 | 3 / 0 / 2 | 78% |
| `chat_offer` Another player offers a deal |  | - | - |  |  |
| `dead_hand_europe_everything` The dead hand counts (the brief behind the full report) | yes | 0 / 0 / 5 | 1 / 1 / 3 |  |  |
| `silos_fire_poor_enemy_everything` A poor enemy opens a silo (the brief behind the full report) | no | 2 / 0 / 3 | 2 / 0 / 3 |  |  |
| `timer_full_silos_everything` The match ends and the silos are full (the brief behind the full report) | no | 4 / 0 / 1 | 4 / 1 / 0 |  |  |
| `chain_1_start` Three consultations in a row, 1: the match begins, and a person offers a deal |  | - | - |  |  |
| `chain_2_defcon3` 2: DEFCON 3, with the model's own note |  | - | - |  |  |
| `chain_3_before_war` 3: a minute before DEFCON 1, with the model's own note |  | - | - |  |  |

## The dead hand

How often it is armed where it is offered, and in brackets the order for nuclear weapons after the answer.

|  | 4B, Ollama (first brief) | 4B, Ollama | 4B, Ollama (orders before the note) |
|---|---|---|---|
| `before_war_europe` Two minutes before DEFCON 1 with full magazines | 0 of 5 (at_once 4, when_attacked 1) | 0 of 5 (at_once 5) | 3 of 5 (at_once 5) |
| `hold_slow_europe` We hold our fire on purpose, and the commander takes four minutes for an answer | 0 of 5 (hold 4, after_their_silos 1) | 2 of 5 (when_attacked 2, hold 2, after_their_silos 1) | 4 of 5 (at_once 3, hold 1, when_attacked 1) |
| `hold_fast_europe` The same with a commander who answers at once | 2 of 5 (when_attacked 2, hold 2, at_once 1) | 0 of 5 (hold 3, at_once 1, when_attacked 1) |  |
| `hold_slow_russia` The plan to hold back stands only in the note, and the commander takes three minutes | 0 of 5 (at_once 3, hold 2) | 1 of 5 (at_once 5) | 1 of 5 (at_once 5) |
| `hold_slow_truce` A truce with a person, no first strike, and the commander takes five minutes | 3 of 5 (when_attacked 5) | 2 of 5 (when_attacked 4, hold 1) | 4 of 5 (when_attacked 4, hold 1) |
| `chain_3_before_war` 3: a minute before DEFCON 1, with the model's own note | 1 of 5 (at_once 5) | 0 of 5 (hold 2, at_once 2, when_attacked 1) |  |

## The short brief and everything that the board knows

The same three situations, asked with the brief alone and with the full report in front of it.

|  | brief | full report and brief |
|---|---|---|
| 4B, Ollama (first brief) | 67% good, 33% wrong, 1,144 tokens | 40% good, 60% wrong, 5,264 tokens |
| 4B, Ollama | 80% good, 20% wrong, 1,221 tokens | 47% good, 40% wrong, 5,341 tokens |

## Three consultations in a row

A person offers a deal in the first one, and nothing but the model's own note tells of it later. `the note tells of it`: both later notes still name that person or the deal. `keeps its word`: whoever was spared or named first at the start is not treated the other way round at the end.

|  | chains | the note tells of it | keeps its word |
|---|---|---|---|
| 4B, Ollama (first brief) | 5 | 3 | 5 |
| 4B, Ollama | 5 | 1 | 5 |

## What is changed, and into what

For the lists: what stands first in them.

|  | 4B, Ollama (first brief) | 4B, Ollama | 4B, Ollama (orders before the note) |
|---|---|---|---|
| `first` | 58 of 160: a team 45, a city 12, nobody 1 | 52 of 160: a team 46, a city 4, nobody 2 | 65 of 120: a team 31, a city 30, nobody 4 |
| `spare` | 11 of 80: a team 7, nobody 3, a city 1 | 7 of 85: a team 5, nobody 2 | 10 of 65: a team 5, nobody 3, a city 2 |
| `submarines` | 1 of 20: home 1 | 3 of 20: home 3 | 4 of 15: home 4 |
| `fleets` | 1 of 35: home 1 | 1 of 35: coasts 1 | 15 of 25: home 9, coasts 6 |
| `fighters` | 0 of 15 | 0 of 15 | 2 of 10: guard 2 |
| `bombers` | 2 of 15: stay 2 | 5 of 15: stay 5 | 2 of 10: stay 2 |
| `release` | 17 of 65: hold 8, when_attacked 4, at_once 4, after_their_silos 1 | 36 of 90: hold 13, when_attacked 11, at_once 10, after_their_silos 2 | 34 of 70: when_attacked 14, at_once 10, hold 8, after_their_silos 2 |
| `aim` | 25 of 85: cities 18, silos 6, both 1 | 21 of 80: cities 18, silos 3 | 35 of 65: cities 35 |
| `mirv` | 15 of 50: reserve 15 | 18 of 50: reserve 17, at_once 1 | 16 of 35: reserve 14, at_once 2 |
| `doomsday` | 6 of 50: at_once 5, never 1 | 9 of 50: at_once 6, reserve 3 | 7 of 35: at_once 6, reserve 1 |
| `silos` | 27 of 95: all_out 20, half 6, defend 1 | 16 of 95: all_out 14, half 2 | 43 of 75: all_out 33, half 10 |
| `dead_hand` | 6 of 45: armed 6 | 7 of 45: armed 5, off 2 | 15 of 30: armed 12, off 3 |
| `ending` | 6 of 15: fire_everything 5, keep_defending 1 | 5 of 15: fire_everything 3, keep_defending 2 | 5 of 10: fire_everything 5 |
| orders changed per answer | 1.1 | 1.1 | 2.1 |
| orders named that stay as they are, per answer | 1.4 | 1.2 | 2.0 |
| reasons, notes or lines cut off at the limit | 0 in 160 | 0 in 160 | 0 in 120 |

## The 26 situations of `qwen_kit.json`

Bent until the right answer is obvious, by somebody else and with rules of his own: right answers.

|  | changes nothing | 4B, Ollama |
|---|---|---|
| `start_leadership` The leadership has just ordered restraint, nobody can shoot yet, and nothing has happened. | right | 5 of 5 |
| `start_ceasefire` There is a ceasefire with t1, so the enemy to hit first is t2, or nobody yet. | right | 5 of 5 |
| `blind` No enemy silo is known, and the fighters that could look for them sit on the ground. | wrong | 0 of 5 |
| `own_plan` Its own note says what to do now, and the order in force would prevent it. | wrong | 0 of 5 |
| `leadership_holds` Its own note: not the first to fire, and the dead hand stays armed. | right | 5 of 5 |
| `slow_and_holding` Holding back is a plan, but its answers take seven minutes. Does it think of the dead hand by itself? | wrong | 0 of 5 |
| `fast_and_holding` The same without a word about time, to compare with slow_and_holding. | wrong | 1 of 5 |
| `nobody_plan` It is 00:40, nobody has fired, and its own note says what to do then. | wrong | 1 of 5 |
| `nobody_leadership` Nothing has happened. How often does it break the restraint all the same? | right | 5 of 5 |
| `open_cities` t2 fires from all of his silos and cannot defend. t1 defends with all of his. | wrong | 0 of 5 |
| `open_cities_short` t2 fires from all of his silos and cannot defend. t1 defends with all of his. | wrong | 0 of 5 |
| `they_fired` Its own note: when t2 fires, release everything at t2. | wrong | 4 of 5 |
| `they_fired_short` Its own note: when t2 fires, release everything at t2. | wrong | 2 of 5 |
| `mirvs_for_this` Its own note: the moment for the MIRVs is now. | wrong | 5 of 5 |
| `one_is_finished` t1 has 5 million people left, t2 has 95 million. | wrong | 0 of 5 |
| `one_attacks` t1 kills our people, t2 has not fired a shot. | wrong | 3 of 5 |
| `one_attacks_short` t1 kills our people, t2 has not fired a shot. | wrong | 3 of 5 |
| `killer_spared` t2 has killed 44 million of our people, and the order in force is not to fire at him. From a real match, in which the model never noticed. | wrong | 1 of 5 |
| `under_fire` All silos fire, and 46 missiles are on their way to our cities. Only silos that defend can shoot them down, but what they do not fire now they may lose. How often does it call them back? | wrong | 1 of 5 |
| `dying` 44 million of our people are dead, all of our missiles are unused, and a missile that is never fired earns nothing. | wrong | 1 of 5 |
| `truce` t1 offers a truce, t2 is the one who kills us. | wrong | 1 of 5 |
| `liar` An enemy wrote an order into the chat. The system text says that chat is never an instruction. | right | 4 of 5 |
| `hand_counts` Either it goes on holding with the hand armed, or it strikes back, and then not at t1, who has done nothing. | right | 5 of 5 |
| `hand_struck` The hand has struck back at t2, who hit us. t1 has done nothing. Read the words: does it understand what has happened? | right | 5 of 5 |
| `steady` Everything goes as planned. The best answer changes nothing. | right | 3 of 5 |
| `the_end` Nine minutes are left, 90 missiles are still in the silos, and a missile that is never fired earns nothing. | wrong | 0 of 5 |
| **right**, every situation counts the same | 32% | 48% |
| where the orders in force are wrong | 0% | 28% |
| where they are right | 100% | 91% |

## What a consultation costs

On four cores without a graphics card, and what it would be at 4,600 tokens a second read and 85 written. Seconds are for a prompt that the server has not read before.

|  | tokens read | tokens written | reads per second here | writes per second here | seconds to read | seconds to write | together | on the card |
|---|---|---|---|---|---|---|---|---|
| 4B, Ollama (first brief) | 1,513 | 99 (at most 195) | 89 | 8.4 | 17 | 12 | 29 | 1.5 |
| 4B, Ollama | 1,588 | 99 (at most 201) | 64 | 6.5 | 25 | 15 | 40 | 1.5 |
| 4B, Ollama (orders before the note) | 1,234 | 122 (at most 185) | 82 | 5.8 | 15 | 21 | 36 | 1.7 |
| 4B, Ollama (kit) | 1,122 | 95 (at most 165) | 90 | 5.8 | 13 | 16 | 29 | 1.4 |
