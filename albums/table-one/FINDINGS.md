# Table one: what the tools and the engine lacked

From the four diaries, `STAGE.md`, the call logs and the spectator's record of the match of 25 December 2026. Findings that are the same are one. The engine stands first, then the tools with the worst first, then two that no diary has. "Worst" is my weighing of what it did in this match, to the talk before all and then to the war. Numbers in brackets are lines of `TRANSCRIPT.md`; calls are lines of `seatN/calls.jsonl`.

The players had the tools of commit 8a64e39 from 07:52 on. The owner of the tools read along and has mended much since. The column "on main" is what I read in the code of main at eef709a, 08:49 UTC; I have run nothing.

## At a glance

| | finding | what it did in this match | on the owner's list in `STAGE.md` | on main | where |
|---|---|---|---|---|---|
| 1 | A ceasefire destroys the missiles of whoever sets it | 247 of Envoy's and 18 of Abacus's dissolved | no (it is in `ENGINE_NOTES.md` since an earlier match) | the tool asks before it does it | ENGINE |
| 2 | Whoever keeps a ceasefire has no defence against the one who breaks it | none here, see below | **yes** | the tools and the rules say it (f659c5a) | ENGINE |
| 3 | A change of alliance wipes ceasefires in silence, and on both sides | two ships of Abacus, a treaty of all four, and one ceasefire that nobody missed | **yes** | mended in the tools (6b80b22, 3af5148): set again before DEFCON 1, told in every report; the engine is as it was | ENGINE; `toolbox.py`, `autopilot.py`, `mcp_server.py` |
| 4 | Lines of the talk were dropped, and nobody was told | every player missed something; one judged another by a cut line; the confession arrived as ten words | **partly**: "the brief showed only the last four lines of the chat" | mended (6b80b22): all lines, each in one piece, and a note when more than twelve are waiting | `mcp_server.py` (`Told.brief`, `said_meanwhile`), `player/brief.py` (`chat`), `alarm.py` |
| 5 | `strike` refused sixty doomsday missiles with a false reason | Envoy's second salvo came about two and a half minutes late; the one fault of a tool that may have cost somebody the first place | **yes** | mended (6b80b22) | `toolbox.py` (`_launchers`, `_nobody_fires`) |
| 6 | Boats "in your hand" were emptied by the rules at 30:00 | Croupier's own salvo: three of four strikes refused, its thirty MIRVs for Tokyo gone | no | mended: the brief says it (6b80b22), and an order `turn="t1 t3 at 30:00"` does what all four had written shell scripts for (3de9335) | `mcp_server.py` (`_in_hand`), `autopilot.py` (`_give_back`) |
| 7 | An ally left, and nothing said so | Envoy's plan for Moscow rested on an alliance that was over | no | mended (6b80b22): a change of alliance wakes whoever waits, whatever he waits for | `alarm.py`, `mcp_server.py` (`wait`) |
| 8 | The talk cannot be read again once the war has begun | two of the four wanted to read back and believed that there was no way; the way that there is held 129 of 262 lines at the end | no | open at 08:49, mended since (dee4aeb, on main at 09:07) | `toolbox.py` (`_said_so_far`), `board.py` |
| 9 | Nobody was told that the speed had changed, nor who wanted it | a plan by the wall clock was five minutes off; a minute of public guessing | **yes** | mended (6b80b22) | `mcp_server.py` (`_clock`) |
| 10 | What an ally has stands in no text, and one sentence denies it | three players saw it in a picture first; none could check "three of my boats are at Tokyo" | **yes**: "an ally's units are in no text, only in the pictures" | mostly mended (60e600b, 6b80b22); **one contradiction is left** | `player/brief.py` (`standing`); submarines: ENGINE |
| 11 | A fleet is told where it sails, and not into whom | four times a picture changed where submarines went or when they fired | no | half mended: the brief counts the foreign ships within 10 degrees of where a fleet **lies** (6b80b22); where it is **going** is **open** | `mcp_server.py` (`_at_sea`), `toolbox.py` (`order`) |
| 12 | `options` shows old targets as the next ones | Marshal cancelled what its silos were to fire and aimed anew | **yes** | mended (6b80b22) | `toolbox.py` (`waiting`, `gave`) |
| 13 | "He killed N million of yours" went down, and ended at none | a wrong enemy list in every late brief | no | mended (`board.hits`, 76141d7) | `board.py` (`killed`) |
| 14 | A promise does not bind one's own rules, and they do not say whom they shot at | Abacus cannot say whether it kept its word | no | **open** | `autopilot.py` (`_volley`), `doctrine.py` (`spare`) |
| 15 | Sharing radar was offered and is impossible in this match | two deals about nothing (radar for radar) | no | mended (6b80b22): the lobby and the first report say it | `session.py` (`radar_rule`), `toolbox.py` |
| 16 | Missiles that a ceasefire dissolves were "destroyed by somebody" | Croupier read the most telling line of the war and did not understand it | no | mended (3af5148) | `report.py` |
| 17 | "You lost 1 battleship", and not to whom | Abacus learned from a picture that its treaty partner was shooting | no | **open** in the brief (the full report names him) | `player/brief.py` (`news`) |
| 18 | The rules go on firing at the dead, and at what they cannot reach in time | a dozen useless reports; bombers sent past the end of the match | no | partly: after three vain tries only every tenth (`_in_vain`); arrival before the end is in work in `agent/tools` | `autopilot.py` (`_volley`, `_bombers`), `gunnery.py` |
| 19 | Nine bombers refused before DEFCON 1, one after the other | nine calls in two minutes of the peace | no | mended (6b80b22): the answer says from how far it could | `toolbox.py` (`plain`) |
| 20 | Votes: over, unseen, and answered without a reason | small, but all at a table of four | no | the first mended (6b80b22); the second is the ENGINE; the third **open** | `toolbox.py` (`diplomacy`), `alarm.py`; ENGINE |
| 21 | One's own missiles to a city are counted, those of others are not | Croupier saw only in a picture that Envoy would take its cities first | no | partly: what allies fire at is counted (60e600b); for all others **open** | `report.py` (targets, "your missiles in the air") |
| 22 | The rules move boats away from the coast of a ceasefire partner, and do not say so | Croupier had to sail a pack back by hand | no | helped by `turn`, which keeps them near whoever is named; else **open** | `autopilot.py` (`_sail`) |
| 23 | The pictures: one colour for two players, and a layer that is blind in a war | Marshal looked for itself in the wrong colour; Croupier's look at the people gave nothing | no | **open** | `eyes.py` (`LABELS`); colours and layers: ENGINE |
| 24 | Answers carry no clock | one false number told to the whole table | no | partly: a change of speed is told with the real seconds that are left | `mcp_server.py` |
| 25 | A server that is started anew in a running seat keeps no logbook | the orders and the acts of the rules of all four seats are lost for the story | no (found on disk, in no diary) | **open** | `mcp_server.py` (`MatchTools._new_match`), `cockpit.py` |
| 26 | The question before a ceasefire counts differently from what happens | none | no (found in the record) | open, small | `toolbox.py` (`_flying_to`) |

**Still open, whole or in part:** 10, 11, 14, 17, 18, 20, 21, 22, 23, 24, 25, 26. If only one was to be done, it was **8**, because a table of talkers needs the talk, and it has been done since: see there.

**All seven points of the owner's list are here:** the change of alliance (3), old targets in `options` (12), the refused doomsday missiles (5), four lines of chat (4), the speed (9), the ally's units (10), and the ceasefire without defence (2).

## The engine

It is tempting to say that the first two decided this match. They are facts and traps, and nobody at the table knew the second. But by the record neither of them moved a place here. What decided the match was who hit whom first: three seats fired within 2.4 seconds, and the fourth had its orders swallowed by the accident of the stage. If anything in the tools moved a place, it was finding 5.

### 1. A ceasefire destroys the missiles of whoever sets it

*On the owner's list:* no (it is in `ENGINE_NOTES.md` since an earlier match). *On main:* the tool asks before it does it. *Where:* ENGINE.

Envoy set its ceasefire with Abacus at 37:52, and at 38:03 247 of its missiles were gone. The engine gives the one who loses them no event.

*Evidence.* Envoy, 36:50: "323 missiles of yours are on the way to t5 Abacus, and a ceasefire destroys them in the air. Call this again if you want that." Envoy, 37:58: "264 missiles on the way to him destroy themselves." The spectator counted 247, the reports of the others 246.

*What it was worth here.* At 38:03 Asia had 0.7 million people left, so the 247 missiles could have brought 1.4 points at the most, and Envoy finished 32 behind Marshal. At 36:48, when Envoy looked at the same question and let it be, Asia had 15 million, and it would have been dear.

*Keep the question.* Envoy: "this question is the best dialogue in the whole game". Abacus: "Very good design." Here the answer of a tool changed what a player did with its word.

### 2. Whoever keeps a ceasefire has no defence against the one who breaks it

*On the owner's list:* **yes**. *On main:* the tools and the rules say it (f659c5a). *Where:* ENGINE.

The owner of the tools measured it tonight with two clients: of 8 missiles at a silo beside five silos in defence 0 were shot down with a ceasefire in force, twice, and 5 and 6 of 8 without one. Ships the same (`ENGINE_NOTES.md`). None of the four knew it when they set their ceasefires.

*It decided nothing in this match.* At 30:00 nobody who was hit still had a ceasefire with the one who hit him. Marshal, Croupier and Envoy had ended theirs in the same seconds. Abacus had not, but **Marshal's leaving at 29:49 had wiped Abacus's ceasefire with Marshal** (finding 3). Abacus's brief of 30:00 says so in one word: `t0 "Marshal", a human, holds Russia, enemy`, and three lines further `t3 "Envoy", a human, holds Europe, you have a ceasefire with him` (`tellers/evidence/w.txt`). Its ships fired from then on and sank three carriers and three battleships of Marshal's by 34:00. Marshal killed 68.8 of the 99.7 million dead of Asia. The ceasefire with Envoy did stand, until 34:34; Envoy's first warhead came down in Asia at 35:23.

*What the record shows instead* is that nobody stopped a first salvo of MIRVs. Between 30:00 and 34:00 all six sides together shot down fourteen missiles.

### 3. A change of alliance wipes ceasefires in silence, and on both sides

*On the owner's list:* **yes**. *On main:* mended in the tools (6b80b22, 3af5148): set again before DEFCON 1, told in every report; the engine is as it was. *Where:* ENGINE; `toolbox.py`, `autopilot.py`, `mcp_server.py`.

Whoever joins or leaves an alliance loses all his ceasefires, and everybody else loses the one with him. All four ran into it, at 5:25 and at 11:10. At 12:43 and 12:52 Marshal's ships sank a battleship and a carrier of Abacus, with which Marshal had a treaty and, as it believed, a ceasefire.

*Evidence.* Marshal: "joining the alliance silently wiped my ceasefires with Croupier and Abacus." Envoy, 12:19: "my ceasefire with him was silently gone." Abacus to all: "joining an alliance silently erases ceasefires" (57). The fourth case is in no diary: at 29:49 Marshal's leaving wiped Abacus's ceasefire with it as well (finding 2).

*For the engine:* keep the ceasefires with those whom the change does not concern, or send an event.

## The tools

### 4. Lines of the talk were dropped, and nobody was told

*On the owner's list:* **partly**: "the brief showed only the last four lines of the chat". *On main:* mended (6b80b22): all lines, each in one piece, and a note when more than twelve are waiting. *Where:* `mcp_server.py` (`Told.brief`, `said_meanwhile`), `player/brief.py` (`chat`), `alarm.py`.

Three limits, none of them announced: an answer in the lobby brought the last **twelve pieces** of the talk (a long line is two or three pieces), the brief of a commander the last **four**, and "Woken by" the first **sixty letters** of each. What fell out was marked as read.

*Evidence.* Croupier, 7:53: "the head never reached me". Croupier, 26:36, on a private line of Marshal: "the full line never came in the CHAT part". Abacus, 38:30, on three private lines of Envoy: "They are lost. I had to ask him to write again." Envoy, 43:58: "The first three or more lines exist nowhere any more". Marshal: "The most important sentence of the evening was the one that fell out."

*What it did.* The twelve pieces that Abacus got at 07:53 begin after Envoy's opening offer (5). Abacus wrote "Envoy says nothing about himself: he collects." Of 94 to 99 lines meant for each player 8 to 13 are in its diary not at all and 1 to 5 in part (`TABLE.md`, section 6).

### 5. `strike` refused sixty doomsday missiles with a false reason

*On the owner's list:* **yes**. *On main:* mended (6b80b22). *Where:* `toolbox.py` (`_launchers`, `_nobody_fires`).

At 30:55 Envoy ordered all sixty at Russia. The answer contradicts itself: "No unit can launch: there are no missiles left of that kind. Left to fire: ... 60 doomsday missiles in silos". The silos still had orders from the rules. The true reason came with the second try at 32:06: "Left out, because they still have to fire what you ordered before, and another state would throw that away". Envoy: "I had ordered nothing: the RULES had."

*What it did.* These missiles need 105 to 230 seconds (Envoy's own figure). Ordered at 30:55 they would have begun to land at 32:40, when Moscow and Saint Petersburg had 35 million people, ordered at 32:26 at 34:11, when they had 0.1. In between Croupier killed 16.6 million there, which are 33 points, and Envoy finished 32 behind Marshal. That is the most it can have cost, not what it did cost.

### 6. Boats "in your hand" were emptied by the rules at 30:00

*On the owner's list:* no. *On main:* mended: the brief says it (6b80b22), and an order `turn="t1 t3 at 30:00"` does what all four had written shell scripts for (3de9335). *Where:* `mcp_server.py` (`_in_hand`), `autopilot.py` (`_give_back`).

Croupier had placed its twelve submarines by hand. The brief told it "IN YOUR HAND ... at the latest 00:38:42: f0, f1, f2, f3". But the rules take back every boat that has no missiles waiting when DEFCON 1 begins, and they had orders to fire at once (Croupier had lifted its `hold` at 24:17). They took "ALL MIRVs of all four packs in the first seconds of DEFCON 1".

*What it did.* The alliance of Croupier and Abacus held to the end because of it: "I NEVER LEFT THE ALLIANCE AND NEVER FIRED AT ASIA".

### 7. An ally left, and nothing said so

*On the owner's list:* no. *On main:* mended (6b80b22): a change of alliance wakes whoever waits, whatever he waits for. *Where:* `alarm.py`, `mcp_server.py` (`wait`).

Marshal left at 29:49. Envoy was waiting for DEFCON 1 and nothing else. Envoy, 30:00: "No tool woke me for it: I only saw the word 'enemy'." Its plan had been to keep the alliance until about 31:50, under the guns of the ally whose ships stood around its boats.

*Partly its own doing:* Envoy's script showed it only the first six lines of that brief (`| head -6` in `open.sh`), and the news stands further down.

### 8. The talk cannot be read again once the war has begun

*On the owner's list:* no. *On main:* open at 08:49, mended since (dee4aeb, on main at 09:07): by the code the board keeps the lines of the chat by themselves, `chat` without a text shows the last 60 of the whole talk, and `chat(to="t1")` those with one player. *Where:* `toolbox.py` (`_said_so_far`), `board.py`.

`chat` without a text shows the talk so far, and only Marshal found it (7 times). But it reads the last 2,000 events of the game, and a war fills those in minutes. Marshal's last look says "the last 40 of 129 lines" (`tellers/evidence/chat_all.txt`). The whole talk would have been 262. The oldest line of anybody else that was still there is from 37:53. Every promise of the peace was gone.

*Evidence.* Envoy, 38:40: "there is no way to read the last ten lines of the chat again." Abacus, 36:49: "there is no way to re-read the chat". Both had read the list of tools at 07:49 from the old servers, which had no such thing. A client that connects anew would have seen it.

*Proposal.* Keep the lines in a list of their own, as `board.hits` does for the hits since today. `CHANGES.md` and the text of `chat` promise "the whole conversation again", and that is not true in a long war. For a small model this is the difference between a treaty and a rumour. (A tape and a notebook for the package's own player are on `agent/memory`, eb2590a. They are not on main and not behind these tools.)

### 9. Nobody was told that the speed had changed, nor who wanted it

*On the owner's list:* **yes**. *On main:* mended (6b80b22). *Where:* `mcp_server.py` (`_clock`).

*Evidence.* Envoy, 23:08: "my plan by the wall clock would have been five minutes early. I noticed it only at the clock in a picture." Marshal, 37:20: "no tool tells me who". In public: 133, 135, 137, 142.

*Praise, from three of them:* `set_speed` does name the brake. Abacus: "GOOD: the tool names who holds the clock."

### 10. What an ally has stands in no text, and one sentence denies it

*On the owner's list:* **yes**: "an ally's units are in no text, only in the pictures". *On main:* mostly mended (60e600b, 6b80b22); **one contradiction is left**. *Where:* `player/brief.py` (`standing`); submarines: ENGINE.

*Evidence.* Envoy, 14:36, about six silos in its ally's land: "So the picture showed me the inside of my friend's house, and the words had denied it." Marshal, 23:04: "his silos exist in no text, only here". Envoy, 25:44, three boats in a ring of six ships of its ally: "No list had told me that". Croupier, 28:06: "never that I stand in my partner's living room."

*What is left.* The brief now has a line `YOUR ALLY t0 Marshal has, as far as you see: 6 silos ...`. But `standing` still writes for every team, allies too, "You have seen none of his silos.", because `board.shown` counts only `state.enemies`. Both sentences stand in one brief.

*For the engine:* an ally's submarines are drawn and listed nowhere. Envoy, 22:55: "ask whether that is meant". Croupier and Abacus each looked at a picture for boats that the other had named (24:38, 27:20) and could not tell a lie from a blind spot. If it is meant, it is a good rule for a table of liars, and the tools say it now.

### 11. A fleet is told where it sails, and not into whom

*On the owner's list:* no. *On main:* half mended: the brief counts the foreign ships within 10 degrees of where a fleet **lies** (6b80b22); where it is **going** is **open**. *Where:* `mcp_server.py` (`_at_sea`), `toolbox.py` (`order`).

A submarine that comes up to fire within the guns of a battleship is lost. Marshal, 23:04: "My Atlantic boats were sailing into the middle of Envoy's battle fleet (e219 to e224, 48 to 53N), which I had not understood from 'Northeast Atlantic'." Abacus, 24:55: six battleships of the South American computer on the way of its boats; "In the text list they were six positions among fifty." Envoy at 25:44 and Croupier at 28:06 found their boats inside the fleets of others.

*Proposal.* The answer to a move, and the line of the fleet, say who stands near the goal: "to Northeast Atlantic, where 6 ships of t3 lie".

### 12. `options` shows old targets as the next ones

*On the owner's list:* **yes**. *On main:* mended (6b80b22). *Where:* `toolbox.py` (`waiting`, `gave`).

*Evidence.* Marshal, 34:40: "12 orders waiting: c141 Cairo 3, c66 Istanbul 3, e282 silo 4", and "About 40 silo missiles flew at corpses and dead silos before I saw it." The two sources differ: Marshal took the list for the truth, the owner of the tools says that the list was old and the rules had aimed well. The call log has the cancellation at 35:14 and the new salvo at 35:16, and cannot decide it.

### 13. "He killed N million of yours" went down, and ended at none

*On the owner's list:* no. *On main:* mended (`board.hits`, 76141d7). *Where:* `board.py` (`killed`).

Abacus: for Marshal "it said 39.9 (36:49), 29.9 (37:38), 26.6 (38:01), 17.4 (38:30), 14.8 (40:34), 15.0 (42:07), 9.9 (44:05), 6.2 (50:05), 0.4 (56:49). The dead do not come back". It is the same buffer of 2,000 events as in finding 8. Envoy's last brief, at 1:35:41, says of Marshal "He has killed none of yours." (`tellers/evidence/w10.txt`). Marshal had killed 94 of its 100 million.

### 14. A promise does not bind one's own rules, and they do not say whom they shot at

*On the owner's list:* no. *On main:* **open**. *Where:* `autopilot.py` (`_volley`), `doctrine.py` (`spare`).

Abacus had promised no new missile at Africa before 43:00. Abacus, at the end: "my standing orders went on firing (38:14: 5 MIRVs 'at 1 target', 38:36: 1 MIRV and 4 missiles 'at 1 target'), I had not told them to spare t1, and the tool did not say which target. So I cannot swear that I kept it."

*Proposal.* Name the targets, or at least the teams, in what the rules report. And let `spare` end at a time, as `turn` begins at one: `spare="t1 until 43:00"`. A deal with a number in it is then one order.

### 15. Sharing radar was offered and is impossible in this match

*On the owner's list:* no. *On main:* mended (6b80b22): the lobby and the first report say it. *Where:* `session.py` (`radar_rule`), `toolbox.py`.

All four were refused: "Nobody can choose with whom to share radar in this match (option RadarSharing)." Envoy: "promises that nobody at this table CAN keep, and nothing in the lobby or the briefing told us." Marshal: "the table had already traded in radar." An alliance does share it.

### 16. Missiles that a ceasefire dissolves were "destroyed by somebody"

*On the owner's list:* no. *On main:* mended (3af5148). *Where:* `report.py`.

Croupier: "my report had said 'by somebody: 246 missile of t3' and I had not understood it". Marshal had the same words in its report of 40:30 and names them only after Abacus's confession.

### 17. "You lost 1 battleship", and not to whom

*On the owner's list:* no. *On main:* **open** in the brief (the full report names him). *Where:* `player/brief.py` (`news`).

Abacus, 14:08, on its picture of the fight: it "showed WHO was shooting". "The text had only said 'you lost 1 battleship'."

*Proposal.* "you lost 1 battleship to t0", and when there is or was a ceasefire with t0, say that in the same sentence.

### 18. The rules go on firing at the dead, and at what they cannot reach in time

*On the owner's list:* no. *On main:* partly: after three vain tries only every tenth (`_in_vain`); arrival before the end is in work in `agent/tools`. *Where:* `autopilot.py` (`_volley`, `_bombers`), `gunnery.py`.

*Evidence.* Abacus: "my rules shoot at a dead city for ever", "more than twelve times", and bombers "when the match ends in 1260 to 960 s" that would need 2113 to 2221. Croupier, 1:13:49: "my bombers still fly to Africa for radar stations". Envoy's last brief lists "Nothing was fired." six times as the news of its rules.

### 19. Nine bombers refused before DEFCON 1, one after the other

*On the owner's list:* no. *On main:* mended (6b80b22): the answer says from how far it could. *Where:* `toolbox.py` (`plain`).

Abacus, 24:01: "This one would arrive in 0 seconds and turn back. Send it in 359 s. Send it in 359 s." The sentence is doubled, and it does not say that a farther target would do. Abacus found that out by trying (calls 68 to 86 of its log). It adds that by the rules text a bomber never fires sooner than 240 seconds after it was sent, so that one sent at 26:00 would have been in time. Not checked here.

### 20. Votes: over, unseen, and answered without a reason

*On the owner's list:* no. *On main:* the first mended (6b80b22); the second is the ENGINE; the third **open**. *Where:* `toolbox.py` (`diplomacy`), `alarm.py`; ENGINE.

(a) Abacus voted six seconds after the brief had shown the vote as open and got "There is no vote 6." (b) Whoever is to be thrown out does not see the vote. Marshal: "not that a vote about me was open, nor who moved it." Croupier: "the one who is kicked is not asked and hears it as a done thing". (c) Marshal: "My own motion to join HIM ended with 'no', because he had left for alliance 4 while it was open." The answer was the same as if somebody had refused it. "t3 is in another alliance now, ask there" would have helped.

*Praise.* Between players who answer, joining and throwing out took 20 to 25 real seconds and did what the texts say.

### 21. One's own missiles to a city are counted, those of others are not

*On the owner's list:* no. *On main:* partly: what allies fire at is counted (60e600b); for all others **open**. *Where:* `report.py` (targets, "your missiles in the air").

Croupier, 37:43: "The text only says how many of MINE are on the way to each city ('12 to c143'), never that somebody else's arrive first." The threat board of the engine tells it only for one's own places; from `state.nukes` it could be estimated for others, as far as one's radar sees them.

### 22. The rules move boats away from the coast of a ceasefire partner, and do not say so

*On the owner's list:* no. *On main:* helped by `turn`, which keeps them near whoever is named; else **open**. *Where:* `autopilot.py` (`_sail`).

Croupier, 24:20: "the rules read the ceasefire as 'no target there'." For somebody who means his ceasefire that is right. The answer to `ceasefire` could say it.

### 23. The pictures: one colour for two players, and a layer that is blind in a war

*On the owner's list:* no. *On main:* **open**. *Where:* `eyes.py` (`LABELS`); colours and layers: ENGINE.

(a) Allies share one colour, and the colours change when alliances do. Marshal, 18:34: "I can no longer tell them apart by colour." Marshal, 36:59: "I looked for myself in the wrong colour." I have looked at the pictures: in the legend of 18:34 Croupier and Abacus have the same orange, and Abacus was turquoise before. The caption of the tool says "Each has the colour of its team", which is wrong as soon as there is an alliance. One sentence with the short names of each ally would do. (Abacus read it as information: "the picture shows the alliance by colour.")

(b) Croupier, 40:26, layer `people`: "living people glow white and explosions are white discs". After the war the same layer said "faster than any list" that nobody was left. The tool could say when it is of use.

(c) No picture says when a missile lands (Envoy, 36:04). (d) The flat map cuts the Pacific and hides who is near whom in the north. Five of eleven looks at the globe decided something. The text of `look` calls the globe "truer near the poles"; it could say: for submarines and silos in the north, and for the Pacific, look at the globe.

### 24. Answers carry no clock

*On the owner's list:* no. *On main:* partly: a change of speed is told with the real seconds that are left. *Where:* `mcp_server.py`.

Abacus told all that its ceasefires were "Entered at 40 seconds" (40); it was nearer to two minutes, "my clock was behind". An order, a strike or a line of chat is answered without the time. The clock in front of every answer would cost eight letters.

## Found in the record, in no diary

### 25. A server that is started anew in a running seat keeps no logbook

*On the owner's list:* no (found on disk, in no diary). *On main:* **open**. *Where:* `mcp_server.py` (`MatchTools._new_match`), `cockpit.py`.

`seatN/home/seats/logbook-519N.jsonl` end at 07:50 and 07:51, before the servers were replaced. The new servers wrote nothing for an hour and 39 minutes of the match. `keep_logbook` is only called when a match is hosted, joined or left through that server, and the seats were in the lobby already. A coding harness that restarts its MCP server in the middle of a match does the same. The album of a match, which takes its chapters from the logbook, has none then.

*Proposal.* Call it also at the first tool call that finds the seat in a lobby or a match.

### 26. The question before a ceasefire counts differently from what happens

*On the owner's list:* no (found in the record). *On main:* open, small. *Where:* `toolbox.py` (`_flying_to`).

It announced 264 for Envoy and 14, then 15, for Abacus. The spectator counted 247 and 18. Part of it is the time that passes, part may be warheads of MIRVs, which do not dissolve. I have not looked further.

## Opening a table: the nine findings of `STAGE.md`

| `STAGE.md` | what | on main |
|---|---|---|
| 1 | `host_match` had no room for more than one friend | mended (8a64e39) |
| 2 | whoever finds no seat was told that the match is running | mended (8a64e39) |
| 3 | `lobby` hid who only watches | mended ("only watching: ...") |
| 4 | nobody heard anybody before the match. Marshal: "the lobby does not show me what they say"; Envoy: "I cannot tell 'nobody spoke' from 'the tool does not show what was said'." | mended (8a64e39, at 07:52 in this match) |
| 5 | private lines in the lobby refused with "There is no other team in this match.", ten times | mended (8a64e39, the same) |
| 6 | models are called "human" | mended (8a64e39 in the lobby, a699e4d in the brief: "who can talk") |
| 7 | the text of `set_speed` kept models from using it | mended in the server's own tool (`while_thinking`); the text in `toolbox.py` still says that the speed is for humans to choose |
| 8 | a pause is allowed as soon as computers play, also when others sit there | mended (taken back when the host is ready and others are there) |
| 9 | joining a full lobby makes one a spectator | a fact of the engine, in the notes |

One more from the diaries: a `wait` of 10 seconds in the lobby took 25 (Marshal, 07:50: "came back after 25 real seconds with nothing but the lobby list"). Mended (6b80b22).

## The stage, not the tools

- **One scratch folder for four players.** Abacus's loop `until1.sh` ends with `bash $S/open.sh`; it had written that file at 08:04:39, and Envoy wrote its own of the same name at 08:05:44. Each seat needs a folder of its own.
- **Whoever waits in a loop of the shell is deaf.** From 27:44 to 30:00 Abacus sat in a script that waited for DEFCON 1 alone. Three lines of those minutes are not in its diary (105, 106, 107), Croupier's announcement of the great spin among them. The new order `turn` takes away the reason for such scripts.
- **Output that a script cuts is lost.** Envoy kept six lines of its briefs, Abacus sixty of its reports (Abacus, 36:49: "My own fault"). With finding 8 mended they could read it again.
- **New tools need to be announced.** The servers were replaced after the players had read the list of tools. Only Marshal looked again.
- **The machine was too slow in the war**: a load of 18 to 23 on four processors, the game at 0.7x when it was asked for 1x, single calls of 12 to 26 seconds. Croupier: "Each call took 5 to 7 REAL seconds, because the server was suddenly slow; before it was 1.3."

## What worked, and should stay as it is

- The question before a ceasefire destroys one's own missiles (Envoy, Abacus).
- `set_speed` names whoever holds the clock (Marshal, Envoy, Abacus).
- Private lines, from the moment they were let through: 87 of 190 lines. The engine shows them to nobody else, not even to the spectator.
- The answer of `strike` for MIRVs: how many warheads come down on which city, and when (`tellers/evidence/marshal-s1.txt`). Marshal's whole turn, 111 MIRVs and 59 doomsday missiles, took 21 real seconds.
- `options` with "left out, because you have a ceasefire there". Marshal: "That small line made me look."
- Joining, leaving and throwing out, between players who answer.

Made by `tellers/make_findings.py`. Proof-read at 09:15 UTC and corrected by hand: finding 8 is mended by now, and a remark about an earlier version of `STORY.md` is gone. The script still has the old wording.
