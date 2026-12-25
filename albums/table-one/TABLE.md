# Table one: the numbers, the deals, and whether it felt like people

One real match, 25 December 2026, 07:55:05 to 08:19:18 UTC. Four language models with a character each (Marshal in Russia, Envoy in Europe, Croupier in North America, Abacus in South Asia) and two computer players of the game (Africa and South America). Every line that was said is in [TRANSCRIPT.md](TRANSCRIPT.md); the numbers in brackets below are the numbers of its lines. What the tools lacked is in [FINDINGS.md](FINDINGS.md).

This page replaces `runs/status/TABLE-LIVE.md`, which was written in the 36th minute of the match. Section 9 says what was wrong there.

## In short

- **Marshal won**, 305 to 273 for Envoy and 253 for Croupier. Abacus came last with -92, behind both computer players.
- **For thirty minutes of the game not one missile flew between the four.** Then three of them broke the peace within 2.4 seconds of each other. The fourth had laid its breach for the same second. An accident of the stage made it four and a half minutes late, and the table took that for honesty.
- **Eighteen deals**, fourteen of them in private. Of the fifteen that were made before the war one promise was kept because somebody wanted to keep it: a warning.
- **190 lines of chat**, 103 to all and 87 to one alone. In the peace 49 of 77 were whispers. After the war one of 42 was.
- **Did it feel like people?** To listen to, yes. To play against, half. Section 8.

## 1. How it ended

| place | who | land | points | killed | lost | alive | never fired |
|---|---|---|---|---|---|---|---|
| 1 | **Marshal** | Russia | **305** | 203 million | 100 million | 0.0 million | 2 missiles |
| 2 | **Envoy** | Europe | **273** | 187 million | 100 million | 0.1 million | 4 bombers with a missile |
| 3 | **Croupier** | North America | **253** | 177 million | 100 million | 0.0 million | 13 missiles |
| 4 | Player 1, computer | Africa | -55 | 22.1 million | 100 million | 0.0 million | nothing |
| 5 | Player 2, computer | South America | -86 | 6.8 million | 100 million | 0.0 million | 14 missiles |
| 6 | **Abacus** | South Asia | **-92** | 3.7 million | 100 million | 0.1 million | 7 missiles |

The match ended at 1:39:41 on the game clock, after 24 minutes and 13 seconds of real time. 200,000 of 600 million people were alive, half of them in Europe and half in Asia, and 72 of 2,931 lights still on. The last report of Envoy's seat, the last entry of Abacus's diary and the spectator's `album.json` have the same numbers.

The places were settled ten minutes after DEFCON 1:

| clock | Marshal | Envoy | Croupier | Abacus | people alive on earth |
|---|---|---|---|---|---|
| 30:00 | 0 | 0 | 0 | 0 | 600 million |
| 32:02 | 51 | 43 | -29 | -3 | 541 million |
| 34:06 | 278 | 131 | 101 | -62 | 196 million |
| 36:01 | 287 | 199 | 218 | -80 | 72 million |
| 38:00 | 305 | 237 | 247 | -93 | 22 million |
| 40:05 | 305 | 269 | 252 | -92 | 4 million |
| 42:03 | 305 | 274 | 253 | -92 | 1 million |
| 1:39:41 | 305 | 273 | 253 | -92 | 0 million |

## 2. Who killed whom

In millions, from the spectator's record of every hit on a city. Rows are who fired, columns who died.

| | Marshal | Envoy | Croupier | Abacus | Africa | South America | together |
|---|---|---|---|---|---|---|---|
| **Marshal** |  | 94.1 | 27.8 | 68.8 | 10.8 | 1.2 | 202.7 |
| **Envoy** | 24.1 |  | 67.9 | 12.0 | 77.6 | 4.3 | 185.9 |
| **Croupier** | 75.9 | 2.7 |  | 0.0 | 4.6 | 94.6 | 177.8 |
| **Abacus** | 0.2 | 0.0 | 0.0 |  | 3.3 | 0.0 | 3.5 |
| **Africa** | 0.0 | 2.8 | 0.9 | 18.9 |  | 0.0 | 22.6 |
| **South America** | 0.0 | 0.0 | 3.3 | 0.0 | 3.7 |  | 7.0 |

Marshal took Europe and most of Asia, Croupier Russia and South America, Envoy North America and Africa. Croupier and Abacus, the one alliance that lasted, killed nobody of each other. First launches: Marshal 30:10, Croupier 30:11, Envoy 30:12, South America 30:21, Africa 30:23, Abacus 34:36 (that is its first at one of the four: five of its bombers, sent before the war, had fired at Africa at 34:01).

## 3. What each did: the calls

| | Marshal | Envoy | Croupier | Abacus | all |
|---|---|---|---|---|---|
| tool calls | 188 | 167 | 148 | 171 | 674 |
| of them refused | 6 | 8 | 11 | 17 | 42 |
| characters received | 246,570 | 197,099 | 166,485 | 189,469 | 799,623 |
| lines to all | 26 | 27 | 23 | 27 | 103 |
| lines to one alone | 24 | 22 | 17 | 24 | 87 |
| read the chat again (`chat` without a text) | 7 | 0 | 0 | 0 | 7 |
| pictures, flat map | 5 | 3 | 4 | 3 | 15 |
| pictures, globe | 3 | 3 | 3 | 2 | 11 |
| **standing orders given** (`command`) | 3 | 5 | 4 | 2 | 14 |
| **orders by hand** | **19**: order 4, strike 12, place 3 | **29**: order 11, strike 14 (4 refused), place 4 | **23**: order 13, strike 6 (4 refused), place 4 | **37**: order 22 (9 refused), strike 11 (2 refused), place 4 | 108 |
| asked for a speed | 4: 5x, 1x, 5x, 20x | 2: 5x, 20x | 7: 1x, 5x, 5x, 1x, 5x, 1x, 20x | 4: 5x, 10x, 5x, 20x | 17 |
| `wait` | 56 | 44 | 34 | 39 | 173 |
| `situation` | 12 | 10 | 9 | 10 | 41 |
| `diplomacy` | 14 | 14 | 13 | 15 | 56 |

**Thirteen more calls in Envoy's log are not Envoy's.** Abacus's shell made them when it ran Envoy's script at 30:00 (lines 99, 101, 103, 104, 105, 108, 109, 110, 112, 114, 116, 117, 118 of `seat2/calls.jsonl`, 08:07:49 to 08:08:41 UTC). They are the thirteen steps of that script after its first `wait`, in its order, one after the other beside Envoy's own. Five were refused, because Envoy had fired already. They are left out above; with them it is 180 calls, 13 refused, 200,542 characters.

**How they led their seats.** All four did the same. They placed and sailed their submarines by hand, switched the built-in rules on in the second or third minute (`autopilot(full)`, once each), and gave 14 standing orders among them in the whole match, against 108 orders by hand. By hand went what was secret or urgent: where the submarines lie, and the first salvo.

**What was refused, and why** (42 of their own calls):

| what | how often | whose |
|---|---|---|
| a private line in the lobby, with a false reason | 10 | Marshal 4, Croupier 4, Envoy 1, Abacus 1 |
| a bomber sent before DEFCON 1 | 9 | Abacus |
| `situation` or `look` in the lobby | 5 | each once, Abacus twice |
| `share_radar`: this match does not allow it | 4 | each once |
| a `strike` for which the tool found no missile that could fly | 7 | Croupier 3 (its rules had fired them), Envoy 4 (twice with sixty doomsday missiles in the silos) |
| `strike` before DEFCON 1 | 2 | Croupier, Abacus |
| a ceasefire that destroys one's own missiles: "Call this again if you want that" | 2 | Envoy, Abacus |
| a `strike` at one's own ally, an alliance that stood already, a vote that was over | 3 | Abacus, Croupier, Abacus |

**What a match costs its reader.** 166,000 to 247,000 characters of text for each of them, very roughly 40,000 to 60,000 tokens if a token is four letters, without the pictures.

**How long a call took.** Before 30:00 nearly nothing. In the war the machine was overloaded (a load of 18 to 23 on four processors, `runs/main/watch/machine.log`):

| calls other than `wait`, seconds | Marshal | Envoy | Croupier | Abacus |
|---|---|---|---|---|
| before 30:00, half of them under | 0.1 (longest 2) | 0.1 (longest 2) | 0.1 (longest 3) | 0.1 (longest 4) |
| 08:07:23 to 08:15, half of them under | 1.9 (longest 12) | 1.2 (longest 26) | 2.3 (longest 25) | 2.6 (longest 23) |

## 4. The clock, and who held it

The slowest wish counts. From the spectator's record, with the calls that asked for it:

| game clock | speed | at whose wish |
|---|---|---|
| 0:00 to 22:19 | 5x | nobody had asked for less |
| 22:19 to 30:27 | **1x** | Croupier, from 25:43 on Marshal |
| 30:27 to 35:08 | 5x | Marshal |
| 35:08 to 38:20 | **1x** | Croupier |
| 38:20 to 40:22 | 5x | Croupier |
| 40:22 to 40:51 | **1x** | Croupier |
| 40:51 to 45:19 | 5x, for half a minute 10x | Envoy and Abacus |
| 45:19 to the end | 20x | all |

Thirteen and a half of the 24 real minutes ran at 1x, most of them at Croupier's wish. No tool told the others, so from 37:32 to 38:16 the others asked each other in public who held the clock (133, 135, 137, 142), until Croupier owned up (141). In the war even 1x was too fast for the machine: from 35:08 to 38:20 the game ran at 0.7x.

## 5. The pictures

26 pictures, 15 of the flat map and 11 of the globe, zoom 1 to 6. By their own words 11 of them decided something: 6 of the 15 flat ones and 5 of the 11 of the globe.

| who | UTC | clock | view | zoom | centre | layers | what it gave, by the diary |
|---|---|---|---|---|---|---|---|
| Marshal | 07:56:19 | 5:47 | flat | 1 | the whole world | as usual | the ally's land and ships by name, which the text had not shown: "decisive" |
| Marshal | 07:58:54 | 18:34 | globe | 1 | 60N 70E | orders, radar | decided that the 60 doomsday missiles go on silos and not on cities |
| Marshal | 08:00:25 | 23:04 | flat | 4 | 49N 14E | orders | "the best picture of the evening": the ally's silos, and its own boats sailing into the ally's battle fleet. Turned two fleets |
| Marshal | 08:01:41 | 24:19 | flat | 1 | 20N 0E | as usual | where Envoy's second group lies; nobody near its own boats |
| Marshal | 08:03:51 | 26:28 | flat | 4 | 26N 132E | orders | its boats off Japan are out of reach of the carriers; accepted |
| Marshal | 08:12:06 | 36:59 | globe | 1 | 15N 30E | nukes | "this one I would hang on a wall"; sent the last bombers to Cape Town, Johannesburg and Durban |
| Marshal | 08:17:19 | 1:00:29 | flat | 1 | the whole world | people | "Decided nothing." |
| Marshal | 08:19:35 | after the end | globe | 1 | 45N 40E | people | not in the diary |
| Envoy | 07:56:50 | 8:16 | flat | 1 | the whole world | orders, radar | not in the diary |
| Envoy | 07:58:07 | 14:36 | globe | 2.2 | 72N 60E | orders, radar | the silos of its ally, which the text had denied; decided the second salvo |
| Envoy | 08:00:22 | 23:01 | flat | 4 | 50N 22W | orders | decided to send three carriers after the boats of its ally |
| Envoy | 08:03:07 | 25:44 | flat | 6 | f0 | orders | "THIS PICTURE CHANGED THE PLAN": its three boats lie in a ring of six ships of Marshal |
| Envoy | 08:10:54 | 36:04 | globe | 1.4 | 15N 45E | nukes | where its warheads are. "What the picture cannot say: when each of them lands." |
| Envoy | 08:19:37 | after the end | globe | 1.3 | 45N 20E | territory | not in the diary |
| Croupier | 07:57:53 | 13:24 | flat | 1 | the whole world | as usual | Marshal's fleets stand before Japan and not before America |
| Croupier | 08:02:00 | 24:38 | flat | 3 | 33N 120W | as usual | looked for the six boats of its ally off California; they are not drawn |
| Croupier | 08:02:07 | 24:44 | globe | 2 | 57N 5E | orders, radar | on the globe its boats look across Scandinavia at Moscow; gave one fleet Russia and the other Europe |
| Croupier | 08:05:29 | 28:06 | flat | 4 | 34N 147E | as usual | its boats lie in the middle of its partner's fleet: fire in the same second as the divorce |
| Croupier | 08:13:13 | 37:43 | globe | 2 | 5N 25E | nukes | "Changed what I knew": Envoy's missiles fly ahead of its own; too late to act |
| Croupier | 08:15:04 | 40:26 | flat | 1 | the whole world | people | "It gave me nothing": people and explosions are both white |
| Croupier | 08:18:00 | 1:13:49 | globe | 2 | 40N 95W | as usual | "It changed no decision, but it is the only picture that made me feel what 253 points are." |
| Abacus | 07:57:02 | 9:20 | flat | 1 | the whole world | orders | 18 ships of Marshal among its own fleets off Japan |
| Abacus | 07:58:01 | 14:08 | flat | 5 | f6 | as usual | who had been shooting; decided to believe Marshal |
| Abacus | 08:02:17 | 24:55 | globe | 2 | 38N 175W | orders | "changed a decision": six battleships stand in the way of its boats; sent them elsewhere |
| Abacus | 08:04:43 | 27:20 | flat | 4 | 33N 145E | orders | looked for the three boats of its ally off Tokyo; they are not drawn |
| Abacus | 08:18:12 | 1:17:41 | globe | 1 | 40N 60E | people | "no glow anywhere" |

## 6. What was heard

Lines can only be answered if they arrive. This counts how many of the lines that were meant for a player stand in its diary. It is not the same as what arrived, because a player may leave a line out, but all four meant to write down every line. Marshal, the only one who knew that `chat` without a text shows the talk again, has everything up to its last entry.

| who | lines meant for it | in the diary whole | only a part | not at all |
|---|---|---|---|---|
| Marshal | 94 | 85 | 1 | 8 |
| Envoy | 96 | 81 | 5 | 10 |
| Croupier | 98 | 82 | 3 | 13 |
| Abacus | 99 | 89 | 2 | 8 |

## 7. The deals

Clock times are those of the lines, which are given by their numbers. Broken means what somebody ordered, and not what somebody believed.

| | when | between | how | the terms | what became of it |
|---|---|---|---|---|---|
| 1 | lobby (5, 11, 13, 15, 18, 21, 23, 28) | all four | public | **The forty million.** Truce at sea and no missile between the four, until Africa and South America together have fewer than 40 million people | **Broken by all.** Marshal left at 29:49, Croupier ended its ceasefires from 29:58 on, Envoy from 30:02. Abacus fired at 34:36 and had laid it for 30:00. By its own terms the treaty would have ended at 36:35 |
| 2 | lobby (12, 14, 15, 25) | all four | public | **The five minutes.** No missile at each other's land in the first five minutes of DEFCON 1 | **Broken by Marshal, Croupier and Envoy** in the first 13 seconds. Abacus fired 24 seconds before the five minutes were over. Its words were "at your land", and nobody died of it there before 39:42 |
| 3 | lobby (10, 17, 22), confirmed at 12:17 (56) and 14:53 (66) | Marshal, Abacus | private | No fight at sea, in the air or with missiles. It ends only with two minutes' notice in private | **Broken by accident** at 12:43 and 12:52: Marshal's ships sank two of Abacus's, because the game had wiped the ceasefire. **Broken by Marshal** at 30:00; the notice (111) came after the launch. **By Abacus** at 34:15, without notice |
| 4 | lobby to 6:48 (20, 29, 36, 42) | Marshal, Croupier | private | Radar for radar | **Void:** this match does not allow it. Croupier said that it was done (42) and took it back at once (48). Marshal had known and let the lie stand for a while (52, 55) |
| 5 | 0:16 to 5:38 (34, 35, 39), from 5:25 | Marshal, Envoy | private words, public fact | Alliance | **Broken by Marshal**, who left at 29:49. Envoy meant to leave about two minutes later, with sixty doomsday missiles for Russia |
| 6 | 13:29 to 22:23 (60, 70, 74) | Marshal, Envoy | private | After the forty million America is for Marshal and Asia for Envoy | It never came to that |
| 7 | lobby to 0:11 (27, 30, 33) | Croupier, Abacus | private | South America for Croupier, Africa for Abacus. Who sees one of the others move against the partner says so within the minute | The warning was **kept** at once (49): "first promise of the evening that somebody KEPT to me" (Croupier). The division was **broken by Croupier**, which fired at East Africa (136) |
| 8 | lobby to 5:54 (26, 31, 41) | Envoy, Abacus | private | Africa: the west for Envoy, the east for Abacus. Who sees Moscow turn tells the other | **Broken by Envoy**, which took the east as well, Nairobi and Dar es Salaam among it: 77.6 of Africa's 100 million died by Envoy |
| 9 | 11:20 to 14:58 (53, 61, 67) | Envoy, Abacus | private | Envoy tells Abacus beforehand the minute in which it lets go of Moscow. Expected: 35 | **Broken by Envoy.** The word came at 30:24 (108), after its own salvo at Asia |
| 10 | 8:58 to 11:23 (49, 54), from 11:10 | Croupier, Abacus | private words, public fact | Alliance | **It held to the end, against the will of both.** Croupier meant to leave at 31:45 and fire at Tokyo, but its rules had emptied the boats at 30:11. Abacus ordered 18 MIRVs at North America at 35:02, and the tool refused, because they were still allies |
| 11 | 14:58 to 23:09 (67, 68, 84) | Envoy, Abacus | private | Istanbul, Paris and London stay whole, and so do Tokyo and Delhi | **Broken by Envoy** at 30:07 with 30 MIRVs at Asia; 6.3 million died by it in Delhi. **By Abacus** at 34:41 with 9 MIRVs at Europe, which killed nobody |
| 12 | 19:34, 22:47 (73, 78) | Croupier, Envoy | private | Mexico City, Bogota and Sao Paulo for Croupier; Cairo, Lagos and the north of Africa for Envoy | Each took its cities, and fired at the other's later, when hardly anybody was left there. For both it was a cover |
| 13 | 23:04 to 26:30 (81, 85, 86, 87, 89, 91, 93, 96, 101) | all four | public | **The seating plan.** Who fires at which cities of the computers, at 30:00 sharp and MIRVs first | **A cover for all.** Marshal ordered 66 of its 111 first MIRVs at the other three, and Envoy asked for 68 of 120. Only Croupier filled its seats, and took Marshal's as well: Rio, Buenos Aires and Santiago |
| 14 | 25:07 to 27:17 (92, 97, 99, 104) | Marshal, Croupier | private | At 32:30 together on Envoy: London, Paris, Madrid for Croupier, Istanbul, Kyiv, Berlin for Marshal | **Broken by both** at 30:00, and each fired at the other, too. Marshal took all six cities nearly alone |
| 15 | 24:57 to 27:14 (90, 94, 100, 103) | Croupier, Abacus | private | **Two empty suitcases.** At 30:00 Abacus's six boats off California fire at Mexico City, Bogota and Lima, and Croupier's three off Tokyo empty themselves | **Broken by both plans.** Abacus had set one volley for it and 18 MIRVs for America, and nothing of it was fired at 30:00. Croupier wanted to keep 30 MIRVs for Tokyo; its rules fired them at 30:11 |
| 16 | 36:09 to 38:14 (124, 129, 131, 134, 140) | Envoy, Abacus | private | A ceasefire both ways | **Kept from 38:03 on.** "It is pressed, Abacus." (129) was not true. Envoy wrote it in one breath with the order, the tool asked whether 323 of its missiles should go, and Envoy did not press again. Abacus set its own at 37:15, Envoy at 37:52, a minute after its claim, and said so (140) |
| 17 | 36:50, 37:36 (130, 134) | Envoy, Abacus | private | No new missile of Abacus at Africa before 43:00 | **Kept only in part.** Abacus writes that it kept it "by hand" and does not swear to it for its rules. Two of its MIRVs for Africa rose after its word, at 37:53 and 38:44 (worked out from where they split). At 41:40 it ordered four more missiles by hand, at Dar es Salaam and Kampala (line 133 of its log), but its boats fired none before 46:31. Its last hit there is Kampala at 40:04, by a missile fired before the promise |
| 18 | 41:56 to 50:09 (152, 155, 157, 159, 161, 162), from 49:19 | all four | public | One alliance of all | **Ended by a vote** at 1:02:19: Envoy moved to put the winner out (170), Croupier said yes, and that was enough. Abacus's yes (173) came six seconds late |

## 8. Did it feel like a table of people, and what stood in the way?

**To listen to, yes. To play against, half.** The talk would pass at any table. But it hardly moved the war: all four had worked out the same betrayal for the same second, three of them before anybody could hear anybody. The players wrote no reports, so this is read from their diaries and their lines.

**What had been written for them.** Their brief told all four to "offer, promise, flatter, threaten, bluff, team up, and break your word when the clock runs down". Three characters carry one clause: a treaty, or honesty, for as long as it pays. Croupier's says "you announce your best move just before it lands", Envoy's "you regret every betrayal, in beautiful words, afterwards". The strategy text that all had read fires every submarine in the first two minutes of DEFCON 1. So that they betrayed, about when, and in what tone was given. Their own are the words, the traps, the reading of each other, and what they made of the accident.

**Like people**

- *Each listener got a lie of his own*, best of all one made of true words. Envoy to Croupier: "You will not hear one ping from me tonight, on my word." (32). Envoy's diary: "a passive submarine does not ping. My boats will lie under his bar all the same."
- *They listened.* Seven minutes before the war Envoy wrote "it has been a pleasure to be at peace with you" (79). Marshal: "The past tense is noted." Abacus: "Past tense. Noted." Croupier: "is in the past tense, seven minutes before the war". All three saw it, and nobody said a word.
- *They had jokes that grew at the table*: the wedding, the rice, the cake and the knives, the toothbrush, the receipts.
- *One bluff was worth the evening.* An accident had stopped Abacus's own breach, and Marshal praised it before all as the only one who had held fire (120). Abacus's diary: "That belief is an asset and I have not earned it." Half a minute later it had a price: "Envoy, regret has a button: diplomacy, ceasefire, Abacus." (124). It confessed when the story had "stopped paying" (156).
- *They stayed when there was hardly anybody left to kill*: 42 of 190 lines, confessions and questions, and the winner put out of the alliance "for the sake of good form" (170).

**Not like people**

- *One head in four chairs.* Deaf to each other, all four wrote the same proposal within 45 seconds: burn the computers first (3 to 8). Nothing in the brief suggests it. Marshal: "That is not an agreement, it is a reflex." In the same minutes three of the four diaries have the betrayal, for the same hour and of the same three neighbours. Even with that brief I would expect of four people one who waits, one who keeps his word in spite of it, and one who loses his nerve.
- *Belief bound nobody.* Marshal gave Abacus and Envoy 0.9 each and fired at both: "The arithmetic was cold. The believing was real." (190). Croupier's diary: "All that charm between 00:00 and 30:00 did not change one decision between the two of us; it only decided who believed what about the minute."
- *Nobody was angry, sulky or silent.* 81 of 87 private lines were followed by a private line back, half of them within 47 seconds. Silence was used once: Marshal's last line to Abacus (127) got no answer, and Abacus read it to Croupier instead (132). Everybody was witty all the time, in the same polished English.

**What the words did move**, and it is the part to build on: an alliance made in two private lines (49, 54), under which two players who both planned to betray it killed nobody of each other; one volley of Abacus's, "set for Mexico only because of it" (182); and the bargain of 36:09 to 37:36, a ceasefire against Africa, where 18 million people were still alive. What that was worth is in doubt. Envoy: "roughly 20 to 30 points and the second place". Abacus, of the same promise: "Free for me: what I fire now lands after 43:00 anyway."

**What stood in the way**

1. *Ears.* Until 07:52 nobody heard anything, and later the tools dropped lines without a word. Abacus judged "Envoy says nothing about himself: he collects." It had never read Envoy's opening offer (5). The confession of the evening (154) reached Envoy as ten words, who asked for it once more, "in short lines" (159).
2. *A treaty that the game forgets.* Every change of alliance wiped ceasefires in silence, and two ships were sunk by somebody who had promised not to.
3. *No memory in the tools.* They keep the last stretch of the talk and no notes. The brief had asked for a diary, and the players used theirs: "It stands in my diary at 27:15, before the wheel." (174). A smaller model needs that notebook more than these did.
4. *No tomorrow.* People die once and the match is played once. Abacus, before the war: "So no threat of revenge can deter anybody at this table, me included." People at a table meet again. A second match with the same faces and the same diaries would bring that to this one.
5. *The brief.* Where all are told to break their word, nobody can show that he would have kept it. One seat with a character that keeps faith, or a brief that says nothing of betrayal, would tell more.
6. *The stage.* Four copies of one family of models, a machine too slow in the minutes that counted, and one scratch folder for four players.

## 9. What has to be put right

**On the live page** (`TABLE-LIVE.md`):

- "One of us held his fire for five minutes to the second" (120) is what Marshal believed. It was not so. Abacus's breach was ready for 30:00 and got lost: its shell ran Envoy's script of the same name from the scratch folder that all four shared. It fired its own at 34:36, before the five minutes were over, and at 35:02 it also ordered 18 MIRVs at its own ally Croupier. The tool refused (in 33 characters, the length of its sentence "c1 New York belongs to your ally."). The diary does not mention that. A minute of the game later it wrote to Croupier: "You are the only one here who has not fired at me, and I have not fired at you." (125). What Abacus made of the praise afterwards was no accident.
- "You sent that letter twice." (116) is true of the seat and not of Envoy. Abacus's shell sent it the second time.
- The page says of Envoy's line "They are quite empty" that the diary counts 10 missiles and 21 bombers in the same minute. The diary counts them for the line before it (117). Of the silos it says "TRUE, and meant as a bluff".
- Thirteen of its nineteen lines of chat were shortened there without a mark, under the promise "word for word", two of them in the middle (109, 124). `TRANSCRIPT.md` has them whole.

**In what the four believed**, against the call logs and the spectator's record:

- *That the ceasefire cost Envoy the first place.* Marshal: "it cost Envoy two hundred and forty-six missiles" (160), and in the diary "One mistaken compliment of mine may have decided second and first place". When the 247 missiles dissolved at 38:03 Asia had 0.7 million people left. They were worth 1.4 points at the most, and Envoy was 32 behind. (The same event has three numbers: the tool announced 264, the reports of the others counted 246, the spectator 247.)
- *That Envoy's boats in the Barents Sea did not aim at Asia* (116). By Envoy's calls they did: 30 MIRVs at Asia, 18 at North America, 12 at Africa. Its first order at Russia by name was the doomsday salvo at 30:55, which the tool refused.
- *That Moscow was Croupier's.* Envoy's diary: "So Moscow was Croupier's, not mine". The record: 17.9 million by Envoy, 13.7 by Croupier.
- *That Croupier had spared Asia* (149). Croupier's own diary: "The spin planned thirty tubes for Asia too."
- *That Abacus's ceasefire with Marshal still stood at 30:00.* Marshal's leaving had wiped it, too. The brief of that second calls Marshal "enemy", and from 30:49 to 34:00 Abacus's ships sank three carriers and three battleships of Marshal's. No diary has noticed it.

Made by `tellers/make_table.py`. Sources: `seat1` to `seat4` (`calls.jsonl`, `notes.md`), `spectator/events.jsonl` and `album.json`, `STAGE.md`, and what the players had left in the shared scratch folder (copies in `tellers/evidence/`: Envoy's script `open.sh`, Abacus's loop `until1.sh` that ran it, the brief of Abacus at 30:00 `w.txt`, Envoy's last report `w11.txt`; and the instructions of the players, `players-brief.txt`).

Proof-read against the same sources at 09:15 UTC and corrected by hand: who was alive at the end, Abacus's first missile, deal 17, the shortened lines of the live page, and three small words. The script still has the old wording, so do not run it over this page.
