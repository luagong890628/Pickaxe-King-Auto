import itertools
import unittest
from unittest.mock import patch

import cycle_fixed as cf


class IslandOrderTest(unittest.TestCase):
    def test_all_five_islands_in_declaration_order(self):
        """宣告順序：怪物島A → 冰雪魔像島 → 鯊魚島 → 鴨子島 → 松露島（同分時的順序）。"""
        self.assertEqual(cf.islands_active(),
                         ("monster_a", "ice", "shark", "duck", "truffle"))
        self.assertEqual(cf.schedule_order(),
                         ("village", "start", "farm_b", "farm",
                          "monster_a", "ice", "shark", "duck", "truffle"))

    def test_duck_and_truffle_are_in_the_rotation_with_their_cooldowns(self):
        """使用者 2026-12-26：鴨子、松露也排進公平輪替；冷卻 120／110 秒。"""
        self.assertEqual(cf.ISLANDS_PAUSED, ())
        self.assertTrue(cf.ROUTES["duck"] and cf.ROUTES["truffle"])
        self.assertEqual(cf.TILE["duck"], (1066, 1830))
        self.assertEqual(cf.TILE["truffle"], (711, 1830))
        self.assertEqual(cf.REFRESH["duck"], 120.0)
        self.assertEqual(cf.REFRESH["truffle"], 110.0)
        # 暫停機制仍在：把島加回 ISLANDS_PAUSED 就不會排
        with patch.object(cf, "ISLANDS_PAUSED", ("duck",)):
            self.assertNotIn("duck", cf.schedule_order())
            self.assertIn("truffle", cf.schedule_order())

    def test_island_cooldowns_match_the_game(self):
        """使用者提供的島嶼冷卻：怪物島A 140 秒；冰雪、鯊魚 71 秒；鴨子 120、松露 110 秒。"""
        self.assertEqual(cf.REFRESH["monster_a"], 140.0)
        self.assertEqual(cf.REFRESH["ice"], 71.0)
        self.assertEqual(cf.REFRESH["shark"], 71.0)
        self.assertEqual(cf.REFRESH["duck"], 120.0)
        self.assertEqual(cf.REFRESH["truffle"], 110.0)

    def test_island_returns_only_after_its_cooldown(self):
        """冷卻沒到就不會再排到同一座島，直到冷卻結束。"""
        last = {a: 1e9 for a in cf.MAIN_ORDER}      # 主區遠在天邊，只看島嶼
        last.update({a: 0.0 for a in cf.islands_active()})
        now, seen = 0.0, []
        for _ in range(100):
            area, wait = cf.next_stop(now, last)
            self.assertIn(area, cf.islands_active())
            now += wait
            self.assertGreaterEqual(now, last[area] + cf.REFRESH[area], area)
            seen.append(area)
            last[area] = now
            now += 18.0
        for area in cf.islands_active():
            self.assertIn(area, seen)

    def test_skips_islands_without_route(self):
        with patch.dict(cf.ROUTES, {"monster_a": []}, clear=False):
            self.assertEqual(cf.islands_active(), ("ice", "shark", "duck", "truffle"))
            self.assertNotIn("monster_a", cf.schedule_order())
            self.assertEqual(cf.next_stop(0.0, {})[0], "village")


class IslandRouteTest(unittest.TestCase):
    def test_monster_a_is_enabled_as_station_with_independent_route(self):
        self.assertEqual(cf.TILE['monster_a'], (350, 793))
        self.assertEqual(cf.ISLANDS, ('monster_a', 'ice', 'shark', 'duck', 'truffle'))
        self.assertEqual(cf.ROUTES['monster_a'][0], ('N', 550.0, 200))
        self.assertEqual([(d, px) for d, px, _ in cf.ROUTES['monster_a'][1:]],
                         [(d, px) for d, px, _ in cf.ROUTES['ice'][1:]])
        self.assertTrue(all(act[2] == 200 for act in cf.ROUTES['monster_a']))
        self.assertIsNot(cf.ROUTES['monster_a'], cf.ROUTES['ice'])
        self.assertEqual(cf.REFRESH['monster_a'], 140.0)   # 冷卻 2 分 20 秒（2026-12-10）
        actions = [a for a in cf.island_actions('monster_a', max_loops=None)
                   if a[0] != cf.ISLAND_RING_MARK]
        self.assertEqual(actions[0], ('N', 550.0, 200))
        expected = [a for a in cf.island_actions('ice', max_loops=None)
                    if a[0] != cf.ISLAND_RING_MARK]
        self.assertEqual([(d, px) for d, px, _ in actions[1:]],
                         [(d, px) for d, px, _ in expected[1:]])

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
        with patch.object(cf.time, "perf_counter", return_value=112.5):
            self.assertEqual(cf.island_dwell_elapsed(100.0), 12.5)


class RunIslandTest(unittest.TestCase):
    def exercise_run_island(self, area, seconds=1.0):
        now = [100.0]
        moves, transfers, rows = [], [], []

        def move(img, d, px, rec, label, **kw):
            moves.append((label, d, px, kw['drag_len']))
            now[0] += seconds
            return img

        with (patch.object(cf, 'teleport',
                           side_effect=lambda a, rec: transfers.append((a, now[0]))),
              patch.object(cf, 'leg', side_effect=move),
              patch.object(cf.time, 'time', side_effect=lambda: now[0]),
              patch.object(cf.time, 'perf_counter', side_effect=lambda: now[0])):
            cf.run_island(area, rows.append)
        return moves, transfers, rows

    def test_ice_island_teleports_and_walks_whole_spiral_once(self):
        moves, transfers, rows = self.exercise_run_island('ice')
        self.assertEqual(transfers, [('ice', 100.0)])
        expected = [(a[0], a[1]) for a in cf.island_actions('ice', max_loops=None)
                    if a[0] != cf.ISLAND_RING_MARK]
        self.assertEqual([(d, px) for _, d, px, _ in moves], expected)
        self.assertEqual(len(moves), 20)
        self.assertTrue(all(drag == 300 for _, _, _, drag in moves))
        runtime = [r for r in rows if 'dwell_s' in r]
        self.assertEqual(runtime[-1]['dwell_s'], 20.0)
        self.assertEqual(runtime[-1]['circle'], 4)
        self.assertTrue(any(r.get('big') and '開始採集' in r['note'] for r in rows))

    def test_monster_island_walks_full_pass_with_200_drag(self):
        moves, transfers, rows = self.exercise_run_island('monster_a')
        self.assertEqual(transfers, [('monster_a', 100.0)])
        self.assertEqual(len(moves), 36)
        self.assertTrue(all(drag == 200 for _, _, _, drag in moves))
        self.assertEqual(rows[-1]['dwell_s'], 36.0)
        # 進場 2 手勢不算圈；之後每 4 手勢一圈（向內四圈），往外固定記第 4 圈
        loops = {r['gesture']: (r['circle'], r['loop']) for r in rows if 'gesture' in r}
        self.assertEqual(loops[1], (0, 0))
        self.assertEqual(loops[2], (0, 0))
        self.assertEqual(loops[6], (1, 1))
        self.assertEqual(loops[18], (4, 4))
        self.assertEqual(loops[36], (4, 4))

    def test_island_run_is_not_cut_short_by_wall_clock(self):
        # 走完整個流程才回主迴圈；--minutes 到期也在走完這一趟後才停
        moves, _, _ = self.exercise_run_island('ice', seconds=1000.0)
        self.assertEqual(len(moves), 20)


class FarmFillTest(unittest.TestCase):
    def test_farm_fill_route_is_not_shortened_by_deadline(self):
        # 採收路線固定：第 5 排（顧最下兩排）→ 第 3 排單排 → 第 1、2 排那一帶
        self.assertEqual(cf.FILL_ROUTE["farm"][0], ("R", 700.0))
        # 2（第 5 排）＋ 2（第 3 排單排）＋ 4（1、2 排那組）＝ 8 趟東向
        self.assertEqual([d for d, _ in cf.FILL_ROUTE["farm"]].count("R"), 8)
        self.assertEqual(cf.FILL_ROUTE["farm_b"], cf.FILL_ROUTE["farm"])

    def test_farm_fill_executes_the_whole_route_once(self):
        for area in ("farm", "farm_b"):
            with self.subTest(area=area):
                calls = []
                with patch.object(cf, "leg", side_effect=lambda img, d, px, rec, label, **kw:
                                  calls.append((d, px)) or img):
                    cf.fill_cycle(area, lambda _: None, None)
                self.assertEqual(calls, list(cf.FILL_ROUTE[area]))

    def test_farm_complete_area_is_entry_plus_fill_route(self):
        for area in ('farm', 'farm_b'):
            with self.subTest(area=area):
                calls = []
                with (patch.object(cf, 'teleport'), patch.object(cf, 'MEASURE', False),
                      patch.object(cf, 'leg', side_effect=lambda img, d, px, rec, label, **kw:
                                   calls.append((d, px, kw['drag_len'])) or img)):
                    cf.run_area(area, lambda _: None)
                self.assertEqual(calls, [('L', 350.0, cf.ENTRY_WEST_DRAG)] +
                                 [(d, px, cf.FARM_DRAG) for d, px in cf.FILL_ROUTE[area]])

    def test_main_cycles_one_is_primary_four_only(self):
        self.assertEqual(cf.primary_cycle_limit(1), 4)


if __name__ == "__main__":
    unittest.main()
