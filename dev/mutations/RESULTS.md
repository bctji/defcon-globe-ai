# Which wrong changes do the tests notice?

The code of the package was changed on purpose, one small mistake at a time (a comparison turned round, a boundary moved, a branch removed, a default or a word swapped, a wrong
field), and the offline suite (`tests/unit`, `tests/recorded`) was run on each. A mistake that no test notices is a gap. For every gap that matters there is now a test in
`ai/tests/unit/test_more_*.py` or `ai/tests/recorded/test_more_*.py`, which fails with the mistake and passes without it.

How to read the tables:

- The changes were chosen from the code by the harm that they would do, before anybody knew which of them the tests notice. So the share that survived says how well the code was held
  where it matters, and not how well it is held on the whole.
- *noticed before by*: the first test that failed with the change, as the suite was at commit `56b33c6`. **nobody**: the change survived the suite. A survivor was tried against every
  test that runs the changed line, or against all tests where the line is run at import.
- *(golden text)*: only the comparison with a golden file noticed it. That counts as noticed, but golden files are written anew with one command, so the bad ones got a test as well.
- *now by*: the new test. *open*: no test was written, and why.
- Line numbers are those of commit `56b33c6`. The changes were made in scratch copies. None of them was ever in the repository.
- Changes that turned out to alter nothing at all, or that kept the package from loading, were replaced by others and are not listed.

## All modules

| module | changes | noticed | of these by a golden text only | survived | share that survived | noticed now | open | new tests | defects |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| doctrine | 32 | 24 | 4 | 8 | 25% | 8 | 0 | 7 | 0 |
| autopilot | 44 | 14 | 7 | 30 | 68% | 30 | 0 | 37 | 3 |
| arsenal | 19 | 15 | 0 | 4 | 21% | 4 | 0 | 4 | 0 |
| logbook | 24 | 9 | 1 | 15 | 62% | 14 | 1 | 9 | 1 |
| **all** | 119 | 62 | 12 | 57 | 48% | 56 | 1 | 57 | 4 |

## doctrine

`doctrine.py`: 32 changes, 24 noticed, 8 survived, 8 of these are noticed now.

| # | where | the change | what goes wrong then | noticed before by | now by |
|--:|---|---|---|---|---|
| 1 | doctrine.py:69 | `_doc("release")] = "at_once"` → `_doc("release")] = "when_attacked"` | without orders we wait to be attacked | test_doctrine: test_the_old_number_still_says_how_fierce_we_are |  |
| 2 | doctrine.py:74 | `_doc("doomsday")] = "reserve"` → `_doc("doomsday")] = "at_once"` | without orders the doomsday missiles go first | test_orders_in_force: test_without_orders_the_submarines_fire_their_mirvs_and_the_silos_defend |  |
| 3 | doctrine.py:77 | `_doc("fleets")] = "between"` → `_doc("fleets")] = "coasts"` | without orders the warships go to the enemy's coast | test_commands: test_a_session_at_a_shell (golden text) |  |
| 4 | doctrine.py:78 | `_doc("fighters")] = "scout"` → `_doc("fighters")] = "guard"` | without orders the fighters guard | test_doctrine_matches: test_without_orders_it_fights |  |
| 5 | doctrine.py:80 | `_doc("ending")] = "fire_everything"` → `_doc("ending")] = "keep_defending"` | without orders nothing is fired at the end | test_commands: test_a_session_at_a_shell (golden text) |  |
| 6 | doctrine.py:40 | `"reserve": "keep them for silos that begin to fire, and for the end", "never": "never fire them"}),` → `"reserve": "never fire them", "never": "keep them for silos that begin to fire, and for the end"}),` | the meanings of mirv=reserve and mirv=never are swapped in what models read | test_commands: test_a_session_at_a_shell (golden text) |  |
| 7 | doctrine.py:44 | `"half": "half fire, the others defend", "all_out": "all fire, and defend when they are empty"` → `"half": "all fire, and defend when they are empty", "all_out": "half fire, the others defend"` | the meanings of silos=half and silos=all_out are swapped in what models read | test_doctrine: test_the_orders_in_plain_words |  |
| 8 | doctrine.py:29 | `DEAD_HAND_AFTER = 300.0` → `DEAD_HAND_AFTER = 360.0` | the dead hand waits a minute longer | test_doctrine: test_the_report_tells_the_whole_rule_of_the_dead_hand |  |
| 9 | doctrine.py:95 | `if key in LISTS and value is not None:` → `if key in LISTS and value:` | an empty list or text for first/spare is not tidied | **nobody** | test_every_way_to_name_nobody_takes_the_order_back |
| 10 | doctrine.py:100 | `r"[tce]\d+"` → `r"[tceu]\d+"` | our own units (u12) are taken for targets | **nobody** | test_only_what_can_be_hit_is_a_target |
| 11 | doctrine.py:100 | `r"[tce]\d+", word)]` → `r"[tce]\d*", word)]` | a letter without a number is taken for a target | **nobody** | test_only_what_can_be_hit_is_a_target |
| 12 | doctrine.py:104 | `orders[key] = list(dict.fromkeys(orders[key]))` → `orders[key] = sorted(set(orders[key]))` | the order of `first` is lost: they are sorted by name | test_doctrine: test_an_update_changes_only_what_it_names |  |
| 13 | doctrine.py:106 | `both = [word for word in result.first if word in result.spare]` → `both = [word for word in orders.get("first", []) if word in orders.get("spare", [])]` | a target that is spared already can be named first in a later order | **nobody** | test_nobody_is_spared_and_hit_first_by_two_orders_one_after_the_other |
| 14 | doctrine.py:98 | `orders = check(tidy, schema(names))` → `orders = check(tidy, schema())` | names are not held against those that there are | test_doctrine: test_names_can_be_held_against_those_that_there_are |  |
| 15 | doctrine.py:119 | `if fierceness < 0.5:` → `if fierceness <= 0.5:` | the usual fierceness waits to be attacked | test_doctrine: test_the_old_number_still_says_how_fierce_we_are |  |
| 16 | doctrine.py:121 | `return cls(silos="all_out", doomsday="at_once") if fierceness > 0.5 else` → `return cls(silos="all_out") if fierceness > 0.5 else` | the fiercest player keeps its doomsday missiles | **nobody** | test_the_fiercest_keep_nothing_back |
| 17 | doctrine.py:133 | `except ValueError as error:` → `except TypeError as error:` | a file that is not JSON ends in a traceback | test_doctrine: test_there_and_back_through_a_file |  |
| 18 | doctrine.py:146 | `if value == getattr(_USUAL, entry.name):` → `if value == getattr(_USUAL, entry.name) or value in ("off", "stay"):` | fighters=stay and bombers=stay are not told | test_commands: test_orders_from_another_window_arrive_while_the_autopilot_plays (golden text) |  |
| 19 | doctrine.py:149 | `', then '.join(map(name_of, value)` → `', '.join(map(name_of, value)` | the report does not say that the order of `first` counts | test_doctrine: test_the_orders_in_plain_words |  |
| 20 | doctrine.py:194 | `if status.phase != "playing":` → `if status.phase == "finished":` | moments are told in the lobby | **nobody** | test_nobody_is_asked_for_orders_when_no_match_is_played |
| 21 | doctrine.py:27 | `LAST_WORD = 120.0` → `LAST_WORD = 60.0` | the opening is asked for only a minute before DEFCON 1 | test_doctrine: test_the_moments_of_a_match_in_their_order |  |
| 22 | doctrine.py:201 | `for team in board.enemies() if state.defcon == 1 else []:` → `for team in board.enemies():` | silos that fire are told of before DEFCON 1 | test_small_commander: test_only_the_orders_that_matter_now_are_asked_for |  |
| 23 | doctrine.py:203 | `if silo.state not in (None, "defend")]` → `if silo.state != "defend"]` | a silo whose state we do not know counts as firing | **nobody** | test_a_silo_of_which_we_only_know_the_place_is_not_said_to_fire |
| 24 | doctrine.py:202 | `in state.enemies if enemy.type == "silo" and enemy.team == team.id]` → `in state.enemies if enemy.type == "silo"]` | the silos of all enemies are told as those of each | test_doctrine: test_silos_that_begin_to_fire_are_a_moment_for_each_enemy |  |
| 25 | doctrine.py:211 | `board.time - begun < 4 * FIRST_EXCHANGE` → `board.time - begun < 5 * FIRST_EXCHANGE` | the first exchange is asked about later, too | **nobody** | test_the_first_exchange_is_no_news_any_more_after_a_while |
| 26 | doctrine.py:210 | `(board.time - DEFCON_1) / 60:.0f} minutes, and we` → `board.time / 60:.0f} minutes, and we` | the time since DEFCON 1 is told from the beginning of the match | test_doctrine: test_nothing_is_said_of_missiles_that_nobody_has_seen |  |
| 27 | doctrine.py:228 | `event.event in ("arrived", "lost") and event.data.get("type") == "nuke"` → `event.event in ("arrived", "lost")` | a lost ship counts as the first missile | test_orders_in_force: test_what_a_moment_says_of_the_first_exchange_is_true |  |
| 28 | doctrine.py:231 | `return min(seen, default=None)` → `return max(seen, default=None)` | the exchange begins at the last missile and not at the first | test_doctrine: test_the_first_exchange_is_told_in_numbers |  |
| 29 | doctrine.py:237 | `ours = sum(team == board.me for _, team in` → `ours = sum(team != board.me for _, team in` | the enemy's hit cities are told as ours | test_orders_in_force: test_what_a_moment_says_of_the_first_exchange_is_true |  |
| 30 | doctrine.py:238 | `people = [f"we {board.state.me.population / 1e6:.0f}M"]` → `people = [f"we {board.state.me.population_start / 1e6:.0f}M"]` | our people at the start are told as those who are left | test_orders_in_force: test_what_a_moment_says_of_the_first_exchange_is_true |  |
| 31 | doctrine.py:220 | `{left * geo.SUB_SPEED:.0f} degrees and a ship {left * geo.SHIP_SPEED:.0f}` → `{left * geo.SHIP_SPEED:.0f} degrees and a ship {left * geo.SUB_SPEED:.0f}` | how far submarines and ships come is swapped | test_doctrine: test_how_far_ships_come_is_worked_out_for_the_time_that_is_left |  |
| 32 | doctrine.py:213 | `tatus.next_defcon_in is not None and status.next_defcon_in <= LAST_WORD:` → `tatus.next_defcon_in is not None and status.next_defcon_in < 0:` | nobody is asked before DEFCON 1 | test_doctrine: test_a_moment_asks_only_for_orders_that_there_are |  |

## autopilot

`autopilot.py`: 44 changes, 14 noticed, 30 survived, 30 of these are noticed now.

| # | where | the change | what goes wrong then | noticed before by | now by |
|--:|---|---|---|---|---|
| 1 | autopilot.py:69 | `launch.team in hostile and board.arrival(launch)[1] > board.time for launch` → `launch.team in hostile and board.arrival(launch)[0] > board.time for launch` | a launch is forgotten when the first of its missiles could be here, and the silos stop defending against the later ones | test_threats_board: test_a_launch_counts_for_as_long_as_a_missile_from_there_can_take |  |
| 2 | autopilot.py:78 | `self.toolbox.touched.get(silo.id, -1e9) < 45` → `self.toolbox.touched.get(silo.id, -1e9) < 450` | silos that were ordered to fire and have done so do not defend for seven minutes | test_reflexes: test_silos_without_orders_go_back_to_defence |  |
| 3 | autopilot.py:99 | `speed = geo.FIGHTER_SPEED if plane.type == "fighter" else geo.BOMBER_SPEED` → `speed = geo.BOMBER_SPEED if plane.type == "fighter" else geo.FIGHTER_SPEED` | fighters are called home with the reserve of slow bombers | test_commands: test_orders_from_another_window_arrive_while_the_autopilot_plays (golden text) | test_aircraft_turn_back_while_the_fuel_is_enough |
| 4 | autopilot.py:100 | `reserve = 3.0 + 2.0 * speed * (self.board.status.speed or 1)` → `reserve = 3.0 + 2.0 * speed` | at 20 times the speed aircraft are called home too late and fall into the sea | test_commands: test_orders_from_another_window_arrive_while_the_autopilot_plays (golden text) | test_aircraft_turn_back_while_the_fuel_is_enough |
| 5 | autopilot.py:101 | `if plane.fuel > home + reserve or plane.fuel < home * 0.8:` → `if plane.fuel > home + reserve:` | aircraft that cannot get home any more are sent there all the same | test_reflexes: test_aircraft_go_home_while_they_still_can |  |
| 6 | autopilot.py:103 | `"bomber" and plane.nukes and plane.state == "launch":` → `"bomber" and plane.nukes and plane.state == "bombers":` | a bomber on its way to its target is called home with its missile | **nobody** | test_a_bomber_with_a_missile_for_its_target_is_not_called_home |
| 7 | autopilot.py:91 | `if id in flying and self.board.unit(base)}` → `if id in flying}` | aircraft whose base was destroyed under them are not sent to another one | **nobody** | test_aircraft_get_another_base_when_theirs_is_gone |
| 8 | autopilot.py:115 | `if status.next_defcon_in > max(45.0, 6.0 * (status.speed` → `if status.next_defcon_in > min(45.0, 6.0 * (status.speed` | what is left is placed six seconds before DEFCON 3 at normal speed, which is too late | **nobody** (no test runs this line) | test_what_nobody_has_placed_is_placed_just_before_defcon_3 |
| 9 | autopilot.py:113 | `if status.defcon != 4 or status.next_defcon_in` → `if status.defcon > 4 or status.next_defcon_in` | the reflexes try to build at every later DEFCON, where the game refuses it | **nobody** | test_reflexes_build_only_at_defcon_4 |
| 10 | autopilot.py:160 | `if orders.dead_hand == "armed" != before.dead_hand and self.board.time > 0:` → `if orders.dead_hand == "armed" and self.board.time > 0:` | orders that the commander did not give (the same orders, read again) count as a sign of life | **nobody** | test_the_same_orders_read_once_more_are_no_sign_of_life |
| 11 | autopilot.py:162 | `if (before.submarines, before.fleets, before.first, before.spare) != (orders.submarines, orders.fleets, order…` → `if (before.submarines, before.fleets) != (orders.submarines, orders.fleets):` | fleets go on to the old enemy when another one comes first now | **nobody** | test_fleets_turn_to_whoever_comes_first_now and 1 more |
| 12 | autopilot.py:175 | `if defcon > 3:` → `if defcon > 4:` | nothing is built at DEFCON 4 any more | **nobody** | test_the_rules_build_as_long_as_the_game_lets_them |
| 13 | autopilot.py:178 | `if defcon <= 3:` → `if defcon < 3:` | no scout flies before DEFCON 2 | test_doctrine_matches: test_what_is_ordered_at_every_stage (golden text) | test_scouts_fly_from_defcon_3_on and 2 more |
| 14 | autopilot.py:172 | `when) for id, when in touched.items() if self._ours.get(id) != when)` → `when) for id, when in touched.items() if id not in self._ours)` | a unit that we have used before is taken out of the commander's hands | **nobody** | test_a_unit_that_the_rules_have_used_is_the_commanders_as_soon_as_he_orders_it |
| 15 | autopilot.py:192 | `except (ToolFailure, ApiError) as error: # A` → `except ToolFailure as error: # A` | one refusal of the game ends the step, and all that would have come after it | **nobody** | test_a_refusal_of_the_game_does_not_end_the_step |
| 16 | autopilot.py:28 | `HANDS_OFF = 600.0` → `HANDS_OFF = 60.0` | what the commander ordered by hand is overruled after a minute | **nobody** | test_a_unit_that_the_rules_have_used_is_the_commanders_as_soon_as_he_orders_it |
| 17 | autopilot.py:209 | `return max(self._land_hit, self.heard if self.heard is not None else 0.0) + DEAD_HAND_AFTER` → `return min(self._land_hit, self.heard if self.heard is not None else self._land_hit) + DEAD_HAND_AFTER` | the dead hand strikes five minutes after the last word, although our land was hit a moment ago | test_orders_in_force: test_a_word_from_the_commander_stops_the_clock |  |
| 18 | autopilot.py:235 | `self._wounds[event.data["by"]] += 1 + int(event.data.get("deaths") or 0)` → `self._wounds[event.data["by"]] += 1` | the dead hand goes first at who hit most often, not at who killed most | **nobody** | test_the_dead_hand_goes_first_at_who_killed_most_and_not_at_who_hit_most_often |
| 19 | autopilot.py:228 | `(event.event == "lost" and event.data.get("type") in BUILDINGS)` → `(event.event == "lost")` | a ship that was sunk starts the clock of the dead hand | test_doctrine_matches: test_the_dead_hand_strikes_back_for_whoever_is_not_there |  |
| 20 | autopilot.py:246 | `[id for id, _ in self._wounds.most_common() if id in foes]` → `[id for id, _ in self._wounds.most_common()]` | an ally whose missile went astray is a target of the dead hand | **nobody** | test_a_missile_of_an_ally_that_went_astray_is_no_reason_to_strike_at_him |
| 21 | autopilot.py:255 | `if foes[id].we_ceasefire:` → `if not foes[id].we_ceasefire:` | a ceasefire with the guilty is not ended, and our units do not fire at them | **nobody** | test_the_dead_hand_ends_a_ceasefire_with_whoever_hit_us |
| 22 | autopilot.py:251 | `self._taken = {} self._next.pop("strike", None)` → `self._next.pop("strike", None)` | units that the commander had ordered by hand do not take part in the strike of the dead hand | **nobody** | test_everything_that_is_left_takes_part_also_what_the_commander_had_ordered_by_hand |
| 23 | autopilot.py:251 | `self._taken = {} self._next.pop("strike", None)` → `self._taken = {}` | the strike of the dead hand waits until the next round of the rules | test_orders_in_force: test_the_dead_hand_strikes_when_nobody_has_spoken_for_five_minutes |  |
| 24 | autopilot.py:275 | `self.toolbox.place(kind, min(left[kind], PLACES_AT_ONCE))` → `self.toolbox.place(kind, left[kind])` | with three territories more is asked for at once than the game suggests, and nothing is built | **nobody** | test_more_of_a_kind_than_the_game_suggests_at_once_is_placed_in_two_goes |
| 25 | autopilot.py:319 | `return sorted(enemies, key=lambda team: -team.population)` → `return sorted(enemies, key=lambda team: team.population)` | after DEFCON 1 the rules turn to the enemy with the fewest people left | **nobody** (no test runs this line) | test_warships_turn_to_the_enemy_with_most_people_left |
| 26 | autopilot.py:306 | `return min((first.index(name) for name` → `return max((first.index(name) for name` | a city that was named before its team has to wait until the team has its turn | **nobody** | test_a_city_that_is_named_before_its_team_comes_before_it |
| 27 | autopilot.py:333 | `fleet.moving and fleet.id not in self._sent and all(id in free for id in fleet.units)` → `fleet.moving and fleet.id not in self._sent and any(id in free for id in fleet.units)` | a fleet that the commander has just sent somewhere is sent somewhere else | **nobody** | test_a_fleet_that_the_commander_has_sent_somewhere_is_left_alone and 1 more |
| 28 | autopilot.py:367 | `if check.get("ok") and (check.get("eta") or 0) < 1.1 * time:` → `if check.get("ok"):` | submarines set out for seas that they reach long after DEFCON 1 | **nobody** | test_submarines_do_not_set_out_for_seas_that_they_reach_too_late |
| 29 | autopilot.py:380 | `left *= 1 - 0.7 * _near(geo.distance(lon, lat, city.lon, city.lat))` → `left *= 1` | all fleets go to the same coast | **nobody** | test_the_second_fleet_goes_to_other_people_than_the_first |
| 30 | autopilot.py:400 | `if known[team.id] < SILOS_EACH * max(1, len(team.territories))]` → `if known[team.id] < SILOS_EACH]` | an enemy with three territories is not scouted any more when a third of its silos is known | **nobody** | test_whoever_has_three_territories_has_eighteen_silos |
| 31 | autopilot.py:403 | `self._looked.clear()` → `return None` | when every city was flown over once, nobody looks for silos any more | **nobody** (no test runs this line) | test_scouts_fly_again_when_every_city_was_seen |
| 32 | autopilot.py:435 | `near.lat, bomber.lon, bomber.lat) < FIGHTER_WAY / 2:` → `near.lat, bomber.lon, bomber.lat) < FIGHTER_WAY * 2:` | fighters are sent at bombers that they cannot reach | **nobody** (no test runs this line) | test_fighters_are_sent_only_at_bombers_that_they_can_reach |
| 33 | autopilot.py:446 | `if base is None or ship is None or way > 60:` → `if base is None or ship is None or way > 160:` | bombers hunt ships from which they do not come back | **nobody** (no test runs this line) | test_bombers_hunt_only_ships_from_which_they_come_back |
| 34 | autopilot.py:461 | `late = ending or since > LATE` → `late = ending` | without a victory timer the end never comes near, and what was kept for it stays in the silos | **nobody** | test_the_end_comes_near_without_a_victory_timer_too |
| 35 | autopilot.py:472 | `everything = everything and (ending and not self._much_incoming() or self.dead_hand_fired is` → `everything = everything and (ending or self.dead_hand_fired is` | at the end the silos stop defending while many missiles are coming down | **nobody** | test_silos_defend_to_the_last_while_many_missiles_come_in |
| 36 | autopilot.py:482 | `idle = [gun for gun in guns if gun.type == "silo" and gun.state != "defend" and not gun.queue and gun.id not …` → `idle = []` | silos that have nothing left to fire at do not go back to defence | **nobody** | test_silos_that_have_nothing_to_do_go_back_to_defence |
| 37 | autopilot.py:505 | `"when_attacked": attacked or ending, "after_their_silos": silos_fire or ending, "hold": False}` → `"when_attacked": attacked, "after_their_silos": silos_fire, "hold": False}` | who waits to be attacked fires nothing at the end of a match in which nobody has attacked | **nobody** | test_whoever_waits_fires_at_the_end_even_if_nothing_has_come |
| 38 | autopilot.py:529 | `prospect.coming.update(falls[aim.id])` → `prospect.coming.update([aim.id])` | the nine other warheads of a MIRV are not counted, and the next ones go to the same cities | test_doctrine_matches: test_what_is_ordered_at_every_stage (golden text) | test_all_ten_warheads_of_a_mirv_are_counted |
| 39 | autopilot.py:538 | `self._aimed += [(self.board.time + 60 + 1.15 * after, hit)` → `self._aimed += [(self.board.time + after - 60, hit)` | missiles are forgotten a minute before they come down, and their targets are fired at again | test_doctrine_matches: test_what_is_ordered_at_every_stage (golden text) | test_a_target_is_not_fired_at_again_before_the_missiles_are_down_and_is_after_that |
| 40 | autopilot.py:547 | `if min(base.bombers or 0, base.nukes or 0) > base.queue]` → `if (base.bombers or 0) > base.queue]` | bombers without a missile are sent on a strike | **nobody** | test_what_the_submarines_do_is_told_also_when_the_bombers_have_no_missiles |
| 41 | autopilot.py:575 | `= [(when, id) for when, id in self._aimed if when > self.board.time]` → `= [(when, id) for when, id in self._aimed]` | a city that was missed once is thought to be hit for ever | test_doctrine_matches: test_what_is_ordered_at_every_stage (golden text) | test_a_target_is_not_fired_at_again_before_the_missiles_are_down_and_is_after_that |
| 42 | autopilot.py:576 | `return Counter(id for _, id in self._aimed) \| Counter(self.board.on_the_way()` → `return Counter(id for _, id in self._aimed) + Counter(self.board.on_the_way()` | every missile in the air is counted twice, and its target gets too few | test_doctrine_matches: test_what_is_ordered_at_every_stage (golden text) | test_a_missile_is_counted_once_whether_it_was_ordered_or_is_in_the_air |
| 43 | autopilot.py:605 | `return -1.0 if any(id in self.spared for id in hits) else sum(self.worth(id) for id` → `return sum(self.worth(id) for id` | MIRVs are fired whose warheads hit those whom the orders spare | **nobody** | test_no_mirv_is_fired_whose_warheads_would_hit_somebody_whom_we_spare |
| 44 | autopilot.py:579 | `self.board.tracks.values()) > 6` → `self.board.tracks.values()) > 60` | sixty missiles at us are not thought to be many | test_threats_board: test_one_mirv_is_much |  |

Defects found in autopilot, each held by a strict expected failure:

- `autopilot.py:336-341`: a fleet counts as sent before the order is given. When the game refuses it (the match was paused in that moment), nobody ever sends this fleet again, and it stays in port for the whole match, although `_due` says that a refusal is no reason to give up (`test_a_fleet_is_sent_again_when_the_game_has_refused_it_once` in `tests/unit/test_more_autopilot.py`)
- `autopilot.py:400-403`: the second round of the scouts waits until every city of the enemy was flown over, also those that no fighter reaches. In the recorded matches these are 19 to 41 of 50, so that every city in reach is looked at once, and then nobody looks for silos any more (`test_scouts_fly_again_although_one_city_is_out_of_reach` in `tests/unit/test_more_autopilot.py`)
- `autopilot.py:470-479`: once the dead hand has struck, `everything` is true for the rest of the match, whatever is ordered later. A commander who is back and says `silos=defend` reads that all silos defend, and they go on firing (`test_the_silos_defend_again_when_the_commander_is_back_and_says_so` in `tests/unit/test_more_autopilot.py`)

## arsenal

`arsenal.py`: 19 changes, 15 noticed, 4 survived, 4 of these are noticed now.

| # | where | the change | what goes wrong then | noticed before by | now by |
|--:|---|---|---|---|---|
| 1 | arsenal.py:23 | `HITS_NEEDED = {"silo": 5,` → `HITS_NEEDED = {"silo": 4,` | four missiles are thought to be enough for a silo, which stands five | test_board_questions: test_damaged_buildings_are_told_with_the_hits_that_they_still_stand |  |
| 2 | arsenal.py:23 | `"airbase": 2, "radar": 1}` → `"airbase": 1, "radar": 1}` | one missile is thought to be enough for an airbase, which stands two | test_board_questions: test_damaged_buildings_are_told_with_the_hits_that_they_still_stand |  |
| 3 | arsenal.py:21 | `WARHEADS = 10` → `WARHEADS = 9` | a MIRV is counted with nine warheads | test_tools_arsenal: test_the_warheads_go_where_the_game_sent_them |  |
| 4 | arsenal.py:43 | `if unit.id in self._extra and unit.state != EXTRA.get(unit.type)}` → `if unit.id in self._extra}` | a submarine that fires its MIRVs is still told with all ten | **nobody** | test_what_was_fired_is_gone_when_the_submarine_hides_again |
| 5 | arsenal.py:43 | `if unit.id in self._extra and unit.state != EXTRA.get(unit.type)}` → `if unit.id in self._extra and unit.state == EXTRA.get(unit.type)}` | the game is asked about every silo and submarine at every look | test_tools_arsenal: test_the_game_is_asked_again_only_when_something_may_have_changed |  |
| 6 | arsenal.py:50 | `waiting = unit.queue if unit.state == "launch" else 0` → `waiting = unit.queue` | orders for MIRVs are taken off the ordinary missiles | test_tools_arsenal: test_two_magazines_and_what_waits_in_them |  |
| 7 | arsenal.py:50 | `waiting = unit.queue if unit.state == "launch" else 0` → `waiting = 0` | missiles that have orders already are counted as free | test_tools_arsenal: test_two_magazines_and_what_waits_in_them |  |
| 8 | arsenal.py:51 | `launch = max(0, (unit.nukes or 0) - waiting)` → `launch = (unit.nukes or 0) - waiting` | a unit with more orders than missiles has less than none, and takes them off the others in the sum | **nobody** | test_a_silo_has_never_less_than_nothing |
| 9 | arsenal.py:52 | `if unit.state != extra and unit.id in self._extra:` → `if unit.id in self._extra:` | a silo that has just begun with its doomsday missiles is told with what it had before | **nobody** | test_a_silo_that_has_begun_with_its_doomsday_missiles_is_asked_at_once |
| 10 | arsenal.py:57 | `return Magazine()` → `return Magazine(launch, 0)` | a submarine that has just been sunk still has its missiles | test_tools_arsenal: test_an_old_game_has_no_second_magazine_and_a_dead_unit_has_nothing |  |
| 11 | arsenal.py:58 | `left = max(0, state.left) if state else 0` → `left = max(0, state.left - unit.queue) if state else 0` | orders are taken off the second magazine twice | test_tools_arsenal: test_two_magazines_and_what_waits_in_them |  |
| 12 | arsenal.py:59 | `if unit.state != extra:` → `if unit.state == extra:` | the game is asked anew each time, and what is being fired is remembered | test_tools_arsenal: test_the_game_is_asked_again_only_when_something_may_have_changed |  |
| 13 | arsenal.py:72 | `for city in sorted(cities, key=lambda city: city.id):` → `for city in cities:` | where a MIRV comes down depends on the order in which the cities are given | **nobody** | test_the_order_of_the_cities_makes_no_difference |
| 14 | arsenal.py:74 | `if far < row[index + 1][0]), max(0, len(row) - 1))` → `if far < row[index][0]), len(row))` | the nine nearest cities are taken, which is not quite what the game does | test_tools_arsenal: test_the_warheads_go_where_the_game_sent_them |  |
| 15 | arsenal.py:77 | `for index in range(WARHEADS - 1)] if first` → `for index in range(WARHEADS)] if first` | a MIRV is told to hit eleven places | test_tools_arsenal: test_a_mirv_always_has_nine_more_warheads |  |
| 16 | arsenal.py:77 | `return [first[index % len(first)] for index in range(WARHEADS - 1)] if first else []` → `return first` | with few cities, those that get two warheads of a MIRV are told with one | test_tools_arsenal: test_a_mirv_always_has_nine_more_warheads |  |
| 17 | arsenal.py:85 | `return [geo.nuke_time(arc), *(split +` → `return [split, *(split +` | the warhead for the target is told to come down when the MIRV splits | test_tools_arsenal: test_and_when |  |
| 18 | arsenal.py:85 | `*(split + geo.nuke_time(` → `*(geo.nuke_time(` | the nine others are told to come down before they can, by the first half of the way | test_tools_arsenal: test_and_when |  |
| 19 | arsenal.py:84 | `middle = geo.between(*start, *target, SPLIT_AT)` → `middle = start` | the nine others are thought to start where the submarine is | test_tools_arsenal: test_and_when |  |

## logbook

`logbook.py`: 24 changes, 9 noticed, 15 survived, 14 of these are noticed now.

| # | where | the change | what goes wrong then | noticed before by | now by |
|--:|---|---|---|---|---|
| 1 | logbook.py:90 | `time.gmtime()` → `time.localtime()` | the hour is that of the computer and not that of Greenwich, so the album finds another recording or none | **nobody** | test_the_hour_is_that_of_greenwich |
| 2 | logbook.py:39 | `known = id == board.me or board.team(id) is not None or any(seat.id == id for seat in board.status.teams)` → `known = True` | a team that is not in the match gets a name, and a wrong order passes | test_commands: test_a_session_at_a_shell (golden text) | test_who_is_not_there_is_told_as_he_was_named |
| 3 | logbook.py:43 | `f"{ref('e', id)} {enemy.type}", "lon": enemy.lon, "lat": enemy.lat} if enemy else None` → `f"{ref('e', id)} {enemy.type}", "lon": enemy.lat, "lat": enemy.lon} if enemy else None` | buildings that were named in an order lie somewhere else on the map | **nobody** | test_what_was_named_in_an_order_is_told_with_its_name_and_its_place |
| 4 | logbook.py:43 | `return {"name": f"{ref('e', id)} {enemy.type}", "lon"` → `return {"name": f"{ref('e', id)}", "lon"` | a building that was named is told without what it is | **nobody** | test_what_was_named_in_an_order_is_told_with_its_name_and_its_place |
| 5 | logbook.py:50 | `return str(found["name"]) if found else short` → `return str(found["name"]) if found else ""` | a target that is gone leaves a hole in the sentence | test_logbook: test_an_order_that_is_refused_is_not_written | test_who_is_not_there_is_told_as_he_was_named |
| 6 | logbook.py:63 | `elif field == "first":` → `elif field == "spare":` | taking back `first` is not told | test_logbook: test_an_order_that_is_taken_back_is_said_too |  |
| 7 | logbook.py:82 | `self._begun, self.number = False, 0` → `self._begun = False` | orders are counted on from the last match | test_logbook: test_every_match_begins_with_a_line_of_its_own |  |
| 8 | logbook.py:89 | `seat in status.teams if seat.id is not None and seat.id >= 0]` → `seat in status.teams if seat.id is not None]` | spectators are written down as a team | **nobody** | *open*: cannot happen: the game lists spectators apart from the teams |
| 9 | logbook.py:91 | `"me": f"t{board.me}" if board.me is not None and board.me >= 0 else None` → `"me": f"t{board.me}"` | somebody who only watches is team t-1 or tNone | **nobody** | test_who_only_watches_has_no_team |
| 10 | logbook.py:92 | `list(seat.territories) for seat in seats}` → `list(seat.territories) for seat in seats[1:]}` | the lands of the first team are missing | **nobody** | test_the_line_of_a_match_has_all_that_its_story_needs |
| 11 | logbook.py:92 | `"replays": self.replays,` → `"replays": None,` | nobody finds the recording that belongs to the logbook | **nobody** | test_the_line_of_a_match_has_all_that_its_story_needs |
| 12 | logbook.py:93 | `"orders": (orders or Doctrine()).to_dict()})` → `"orders": Doctrine().to_dict()})` | a match that begins under orders is told as one without | **nobody** | test_the_line_of_a_match_has_all_that_its_story_needs |
| 13 | logbook.py:97 | `with self.path.open("a", encoding="utf-8")` → `with self.path.open("w", encoding="utf-8")` | every line wipes out all that was written before | test_logbook: test_an_order_is_written_with_what_changed_and_all_that_holds |  |
| 14 | logbook.py:96 | `self.path.parent.mkdir(parents=True, exist_ok=True)` → `self.path.parent.mkdir(exist_ok=True)` | no logbook where two folders are missing | **nobody** | test_the_line_of_a_match_has_all_that_its_story_needs |
| 15 | logbook.py:98 | `ensure_ascii=False) + "\n" for line in lines) self.trouble = None` → `ensure_ascii=False) + "\n" for line in lines)` | a trouble that is over is told for ever | **nobody** | test_a_trouble_that_is_over_is_not_told_any_more |
| 16 | logbook.py:100 | `except OSError as error:` → `except PermissionError as error:` | a full disk ends the match | test_logbook: test_a_logbook_that_cannot_be_written_does_not_disturb_the_match |  |
| 17 | logbook.py:106 | `self.number += 1 places` → `places` | all orders have the number 0 | test_logbook: test_an_order_is_written_with_what_changed_and_all_that_holds |  |
| 18 | logbook.py:107 | `for short in [*orders.first, *orders.spare] if` → `for short in [*orders.first] if` | who was spared is not on the map | **nobody** | test_what_was_named_in_an_order_is_told_with_its_name_and_its_place |
| 19 | logbook.py:108 | `{"kind": "order", "time": round(board.time if at is None else at, 1)` → `{"kind": "order", "time": round(board.time, 1)` | the order of the dead hand is written with the time at which its step ended | **nobody** | test_a_step_that_took_a_minute_is_written_with_the_time_at_which_it_began |
| 20 | logbook.py:118 | `else "act", "time": round(board.time if at is None else at, 1)` → `else "act", "time": round(board.time, 1)` | what the rules did is written with the time at which their step ended | **nobody** | test_a_step_that_took_a_minute_is_written_with_the_time_at_which_it_began |
| 21 | logbook.py:118 | `if text.startswith("DEAD HAND") else "act"` → `if text.startswith("Dead hand") else "act"` | the strike of the dead hand is one line among many | test_logbook: test_the_strike_of_the_dead_hand_is_a_line_of_its_own_kind |  |
| 22 | logbook.py:132 | `continue` → `break` | after one broken line the rest of the logbook is not read | **nobody** | test_what_is_broken_is_left_out_and_the_rest_is_read |
| 23 | logbook.py:133 | `if isinstance(entry, dict): entries.append(entry)` → `entries.append(entry)` | a line that is a number or a text reaches whoever reads the logbook, and ends his program | **nobody** | test_what_is_broken_is_left_out_and_the_rest_is_read |
| 24 | logbook.py:137 | `entries = entries[starts[-1]:] if starts else entries` → `entries = entries[starts[0]:] if starts else entries` | the story of the last match has all others in it | test_logbook: test_every_match_begins_with_a_line_of_its_own |  |

Defects found in logbook, each held by a strict expected failure:

- `logbook.py:86-101`: the line of the match counts as written before it is. If that one time the disk is full or the folder is not there, the match has no line of its own for ever, and `read(last_match=True)` gives its orders to the match before it (`test_a_match_whose_first_line_could_not_be_written_gets_it_later` in `tests/unit/test_more_logbook.py`)
