import itertools
import unittest
from unittest.mock import patch

import cycle_fixed as cf


class IslandFillerContractTest(unittest.TestCase):
    def test_priority_order_monster_first(self):
        """使用者 2026-12-08：怪物島A 第一順位；鯊魚島、冰雪魔像島有空才去（鴨子、松露暫停）。"""
        self.assertEqual(cf.islands_active(), ("monster_a", "ice", "shark"))
        self.assertEqual(cf.choose_island(), "monster_a")
        self.assertEqual(cf.choose_island({"monster_a"}), "ice")
        self.assertEqual(cf.choose_island({"monster_a", "ice"}), "shark")
        self.assertEqual(cf.choose_island({"ice"}), "monster_a")   # 怪物島優先序不受排除影齷

    def test_priority_does_not_alternate_between_windows(self):
        """優先序每個窗口都一樣：不會因為上一個窗口的順序而把怪物島擠到最後。"""
        for _ in range(3):
            self.assertEqual(cf.choose_island(), "monster_a")

    def test_island_cooldowns_match_the_game(self):
        """使用者 2026-12-10 提供的島嶼冷卻：怪物島A 2分20秒，冰雪、鯊魚 1分11秒。"""
        self.assertEqual(cf.REFRESH["monster_a"], 140.0)
        self.assertEqual(cf.REFRESH["ice"], 71.0)
        self.assertEqual(cf.REFRESH["shark"], 71.0)

    def test_cooling_island_is_skipped(self):
        """冷卻中的島不排：剛去過怪物島A 就換冰雪，三座都在冷卻就回主區。"""
        now = 200.0
        last = {"monster_a": 100.0}                 # 冷卻到 240 才結束
        self.assertEqual(cf.choose_island(last=last, now=now), "ice")
        last.update({"ice": 190.0, "shark": 190.0})  # 兩座也在冷卻（到 261）
        self.assertIsNone(cf.choose_island(last=last, now=now))
        self.assertEqual(cf.choose_island(last=last, now=240.0), "monster_a")

    def test_island_that_finished_cooling_earliest_goes_first(self):
        """三座都冷卻結束 → 誰結束得最久先去，不看宣告順序。"""
        last = {"monster_a": 100.0, "ice": 200.0, "shark": 150.0}
        now = 400.0          # 冷卻結束時刻：怪物島A 240、鯊魚 221、冰雪 271
        self.assertEqual(cf.choose_island(last=last, now=now), "shark")
        last["shark"] = now
        self.assertEqual(cf.choose_island(last=last, now=now), "monster_a")
        last["monster_a"] = now
        self.assertEqual(cf.choose_island(last=last, now=now), "ice")

    def test_paused_islands_are_never_chosen_but_keep_their_routes(self):
        """鴨子、松露路線留著但不排程；其餘三座照優先序（怪物島A → 冰雪 → 鯊魚）。"""
        self.assertEqual(cf.ISLANDS_PAUSED, ("duck", "truffle"))
        visited, chosen = set(), []
        while True:
            area = cf.choose_island(visited)
            if area is None:
                break
            chosen.append(area)
            visited.add(area)
        self.assertEqual(chosen, ["monster_a", "ice", "shark"])
        self.assertNotIn("duck", chosen)
        self.assertNotIn("truffle", chosen)
        self.assertTrue(cf.ROUTES["duck"] and cf.ROUTES["truffle"])
        self.assertEqual(cf.TILE["duck"], (1066, 1830))
        self.assertEqual(cf.TILE["truffle"], (711, 1830))

    def test_skips_islands_without_route(self):
        with patch.dict(cf.ROUTES, {"monster_a": []}, clear=False):
            self.assertEqual(cf.choose_island({"shark"}), "ice")      # 繞回第一座
            self.assertIsNone(cf.choose_island({"ice", "shark"}))

    def test_returns_none_when_no_island_has_route(self):
        empty = {a: [] for a in cf.ISLANDS}
        with patch.dict(cf.ROUTES, empty, clear=False):
            self.assertIsNone(cf.choose_island())
            self.assertIsNone(cf.choose_island({"ice"}))

    def test_monster_a_uses_200_drag_and_returns_outward_after_four_rings(self):
        actions = cf.island_pass_actions('monster_a')
        self.assertEqual(len(actions), 36)
        self.assertEqual(actions[0], ('N', 550.0, 200))
        self.assertEqual(actions[1], ('L', 500.0, 200))
        self.assertEqual(actions[18], ('R', 300.0, 200.0))
        self.assertEqual(actions[-1], ('S', 550.0, 200))
        self.assertTrue(all(a[2] == 200 for a in actions))

    def test_island_rings_are_spiral(self):
        """四段螺旋：每兩段各縮一個 shrink，沒有額外內移手勢。"""
        acts = list(itertools.islice(cf.island_actions("ice", max_loops=2), 20))
        base = [cf.route_act(a) for a in cf.ISLAND_ROUTES["ice"][cf.ISLAND_ENTRY_LEGS:]]
        self.assertEqual(acts[:2], list(cf.ISLAND_ROUTES["ice"][:cf.ISLAND_ENTRY_LEGS]))
        expected = [(d, px - (i // 2) * cf.ISLAND_SHRINK_PX, override)
                    for i, (d, px, override) in enumerate(base * 2)]
        self.assertEqual(acts[2:6], expected[:4])
        self.assertEqual(acts[6], (cf.ISLAND_RING_MARK,))
        self.assertEqual(acts[7:11], expected[4:8])
        self.assertEqual(acts[11], (cf.ISLAND_RING_MARK,))

    def test_all_islands_use_max_field_loop(self):
        """四座島布局相同：外圈都是實走定案的 ISLAND_LOOP_W × ISLAND_LOOP_H。"""
        w, h = cf.ISLAND_LOOP_W, cf.ISLAND_LOOP_H
        expected_widths = {"duck": [850.0, 850.0]}
        for area in cf.ISLANDS:
            loop = [cf.route_act(a) for a in
                    cf.ISLAND_ROUTES[area][cf.ISLAND_ENTRY_LEGS:]]
            self.assertEqual(len(loop), 4, area)
            self.assertEqual(sorted(p for d, p, _ in loop if d in "NS"), [h, h], area)
            self.assertEqual(sorted(p for d, p, _ in loop if d in "LR"),
                             expected_widths.get(area, [w, w]), area)

    def test_island_dwell_uses_real_elapsed_seconds(self):
        self.assertEqual(cf.ISLAND_MIN_DWELL, 13.0)
        with patch.object(cf.time, "time", return_value=100.0), \
             patch.object(cf.time, "perf_counter", return_value=112.5):
            self.assertEqual(cf.island_dwell_elapsed(100.0), 12.5)

    def test_switch_island_excludes_only_island_just_left(self):
        # 排除的只有剛離開的那座，其他島照優先序挑（不是「下一座」）
        self.assertEqual(cf.choose_island({"ice"}), "monster_a")
        self.assertEqual(cf.choose_island({"monster_a"}), "ice")

    def test_farm_fill_route_is_not_shortened_by_deadline(self):
        # 採收路線固定：4、5 排之間 → 2、3 排之間 → 1、2 排之間
        self.assertEqual(cf.FILL_ROUTE["farm"][0], ("R", 700.0))
        # 2（第 5 排）＋ 4（3、4 排那組）＋ 3（1、2 排那組）＝ 9 趟東向
        self.assertEqual([d for d, _ in cf.FILL_ROUTE["farm"]].count("R"), 9)

    def test_farm_fill_executes_the_whole_route_once(self):
        calls = []
        with patch.object(cf, "leg", side_effect=lambda img, d, px, rec, label, **kw:
                          calls.append((d, px)) or img):
            cf.fill_cycle("farm", lambda _: None, None)
        self.assertEqual(calls, list(cf.FILL_ROUTE["farm"]))

    def test_farm_complete_area_is_entry_plus_fill_route(self):
        calls = []
        with (patch.object(cf, 'teleport'), patch.object(cf, 'MEASURE', False),
              patch.object(cf, 'leg', side_effect=lambda img, d, px, rec, label, **kw:
                           calls.append((d, px, kw['drag_len'])) or img)):
            cf.run_area('farm', lambda _: None)
        self.assertEqual(calls, [('L', 350.0, cf.ENTRY_WEST_DRAG)] +
                         [(d, px, cf.FARM_DRAG) for d, px in cf.FILL_ROUTE['farm']])

    def exercise_filler(self, seconds, deadline, choices, cooldown=lambda: True,
                        visited=None):
        now = [100.0]
        moves, transfers, rows = [], [], []

        def move(img, d, px, rec, label, **kw):
            moves.append((label, d, px))
            now[0] += seconds
            return img

        with (patch.object(cf, 'choose_island', side_effect=choices) as choose,
              patch.object(cf, 'teleport', side_effect=lambda area, rec: transfers.append((area, now[0]))),
              patch.object(cf, 'leg', side_effect=move),
              patch.object(cf, '_teleport_cooldown_ready', side_effect=lambda: cooldown()),
              patch.object(cf.time, 'time', side_effect=lambda: now[0]),
              patch.object(cf.time, 'perf_counter', side_effect=lambda: now[0])):
            worked = cf.run_island_filler(rows.append, deadline, visited)
        return moves, transfers, rows, choose, worked

    def test_few_seconds_left_switches_at_minimum_and_new_island_keeps_minimum(self):
        moves, transfers, rows, choose, worked = self.exercise_filler(
            3.0, 121.0, ['ice', 'shark', None])
        self.assertTrue(worked)
        self.assertEqual(transfers, [('ice', 100.0)])
        self.assertEqual([r for r in rows if r.get('decision')][-1]['decision'], 'return')
        self.assertGreaterEqual(len([m for m in moves if m[0] == '冰雪魔像島補空檔']), 20)
        self.assertEqual(len(choose.call_args_list), 1)   # 走到中心但最低停留尚未滿
        # 註：mock 記的是同一個 set 的參考，事後看內容一定是累積後的，故只驗次數。

    def test_cooldown_unready_continues_complete_loops_without_menu_or_sleep(self):
        checks = iter([False, False, True])
        with patch.object(cf.time, 'sleep', side_effect=AssertionError('stationary wait')):
            moves, transfers, rows, _, _ = self.exercise_filler(
                0.5, 101.0, ['ice', None], cooldown=lambda: next(checks))
        self.assertEqual([a for a, _ in transfers], ['ice'])
        self.assertEqual(len(moves), 20)  # entry2 + 18 spiral gestures before the deadline boundary
        self.assertEqual(rows[-1]['decision'], 'center_before_minimum')

    def test_switch_waits_for_cooldown_by_walking_more_loops(self):
        checks = iter([False, False, True, True])
        moves, transfers, _, _, _ = self.exercise_filler(
            3.0, 145.0, ['ice', 'shark', None], cooldown=lambda: next(checks, True))
        self.assertEqual(transfers, [('ice', 100.0)])
        self.assertEqual(len([m for m in moves if m[0] == '冰雪魔像島補空檔']), 20)

    def test_minimum_dwell_and_log_use_complete_loop_boundary(self):
        moves, transfers, rows, _, _ = self.exercise_filler(1.0, 101.0, ['ice'])
        self.assertEqual(len(moves), 20)  # 2 entry + 18 gestures reach the spiral center
        self.assertEqual([a for a, _ in transfers], ['ice'])
        runtime = [r for r in rows if 'dwell_s' in r]
        self.assertEqual(runtime[-1]['dwell_s'], 20.0)
        self.assertEqual(runtime[-1]['circle'], 4)

    def test_all_islands_used_up_returns_without_reentry(self):
        """可去的島都逛過（choose_island 回 None）→ 直接回主區，不再原地重複繞。"""
        moves, transfers, rows, _, worked = self.exercise_filler(3.0, 200.0, ['ice', None])
        self.assertTrue(worked)
        self.assertEqual(transfers, [('ice', 100.0)])
        self.assertEqual(len(moves), 20)  # 螺旋走到中心後才判斷
        self.assertEqual(rows[-1]['decision'], 'return')

    def test_one_trip_per_island_per_window(self):
        """同一個窗口內每座島只去一次：逛完全部可去的島就回主區（實測一趟約 15 秒）。"""
        now = [100.0]
        transfers = []
        visited = set()
        last = {}

        def move(img, d, px, rec, label, **kw):
            now[0] += 3.0
            return img

        with (patch.object(cf, 'teleport', side_effect=lambda area, rec: transfers.append(area)),
              patch.object(cf, 'leg', side_effect=move),
              patch.object(cf, '_teleport_cooldown_ready', return_value=True),
              patch.object(cf.time, 'time', side_effect=lambda: now[0]),
              patch.object(cf.time, 'perf_counter', side_effect=lambda: now[0])):
            worked = cf.run_island_filler(lambda _: None, 1000.0, visited, last)
            again = cf.run_island_filler(lambda _: None, 1000.0, visited, last)

        self.assertTrue(worked)
        self.assertEqual(transfers, list(cf.islands_active()))     # 每座各一次
        self.assertEqual(set(last), set(cf.islands_active()))      # 進島記下冷卻起點
        self.assertEqual(visited, set(cf.islands_active()))
        self.assertFalse(again)                            # 同一個窗口再問就沒島可去
        self.assertEqual(transfers, list(cf.islands_active()))      # 不會再傳送

    def test_main_cycles_one_is_primary_three_only(self):
        self.assertEqual(cf.primary_cycle_limit(1), 3)

    def test_filler_runs_full_laps_without_adb_and_stops_at_boundary(self):
        calls = []
        now = [90.0]

        def fake_leg(img, d, px, rec, label, **kwargs):
            calls.append((d, px))
            return img

        with (patch.object(cf, "choose_island", return_value="ice"),
              patch.object(cf, "teleport"),
              patch.object(cf, "leg", side_effect=fake_leg),
              patch.object(cf.time, "time", side_effect=lambda: now[0]),
              patch.object(cf.time, "perf_counter", side_effect=lambda: now[0])):
            # The deadline arrives during loop gesture #3. Finish #4 too,
            # rather than leaving the island at a mid-loop coordinate.
            def finish_after_gesture(*args, **kwargs):
                calls.append((args[1], args[2]))
                now[0] += 3.0
                return args[0]
            with patch.object(cf, "leg", side_effect=finish_after_gesture):
                cf.run_island_filler(lambda _: None, 105.0)

        self.assertEqual(len(calls), 20)
        self.assertEqual(calls[:5], [
            ('N', 950.0), ('L', 500.0), ('S', cf.ISLAND_LOOP_H),
            ('R', cf.ISLAND_LOOP_W), ('N', cf.ISLAND_LOOP_H - cf.ISLAND_SHRINK_PX),
        ])
        self.assertEqual(now[0], 150.0)


if __name__ == "__main__":
    unittest.main()
