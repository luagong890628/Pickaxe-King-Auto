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
        route = cf.ROUTES['monster_a']
        self.assertEqual(route[:2], [('N', 550.0, 200), ('L', 500.0, 200)])
        self.assertTrue(all(act[2] == 200 for act in route))
        self.assertIsNot(cf.ROUTES['monster_a'], cf.ROUTES['ice'])
        self.assertEqual(cf.REFRESH['monster_a'], 140.0)   # 冷卻 2 分 20 秒（2026-12-10）

    def test_monster_a_rows_cover_six_rows_with_two_passes_each(self):
        """2026-12-26 實測定案：6 排橫向來回兩趟（底部含第 6 排），排距 170。"""
        route = cf.ROUTES['monster_a']
        self.assertEqual(cf.MONSTER_A_ROWS, 6)
        self.assertEqual(cf.MONSTER_A_ROW_PX, 170.0)
        expected = [('N', 550.0, 200), ('L', 500.0, 200)]
        for i in range(cf.MONSTER_A_ROWS):
            expected += [('R', 1000.0, 200), ('L', 1000.0, 200)]
            if i < cf.MONSTER_A_ROWS - 1:
                expected.append(('S', 170.0, 200))
        self.assertEqual(route, expected)
        self.assertEqual(len(route), 19)
        self.assertEqual(cf.MONSTER_TRIP_SECONDS, 43.6)

    def test_three_islands_sweep_five_single_pass_rows(self):
        """2026-12-26 實測定案：冰雪／鯊魚／松露由南往北，5 排單趟、排距 175。"""
        for area in ("ice", "shark", "truffle"):
            drag = cf.ICE_DRAG if area == "ice" else 300
            with self.subTest(area=area):
                route = cf.ROUTES[area]
                self.assertEqual(route[:2], [('N', cf.ISLAND_ENTRY_N, drag),
                                             ('L', 500.0, drag)])
                self.assertEqual(len(route), 11)          # 進場 2＋5 排＋換排 4
                rows = [px for d, px, _ in route[2:] if d in "LR"]
                steps = [px for d, px, _ in route[2:] if d in "NS"]
                self.assertEqual(rows, [cf.ISLAND_ROW_PX] * 5)
                self.assertEqual(steps, [cf.ISLAND_ROW_STEP] * 4)
                self.assertTrue(all(d in "NS" and px == cf.ISLAND_ROW_STEP
                                    for d, px, _ in route[2:] if d in "NS"))
                self.assertTrue(all(d == "N" for d, _, _ in route[2:] if d in "NS"))
                self.assertTrue(all(act[2] == drag for act in route))
        self.assertEqual(cf.ISLAND_ROWS, 5)
        self.assertEqual(cf.ISLAND_ENTRY_N, 140.0)
        self.assertEqual(cf.ICE_DRAG, 270)
        self.assertLess(cf.speed_of(cf.ICE_DRAG), cf.speed_of(300))
        self.assertEqual(cf.ISLAND_TRIP_SECONDS, 16.0)
        self.assertEqual(cf.DUCK_TRIP_SECONDS, 30.0)

    def test_duck_island_keeps_the_inward_spiral_for_now(self):
        """鴨子島布局不同（落點在西側中段），2026-12-26 先維持螺旋。"""
        self.assertEqual(cf.ROUTES['duck'],
                         [('R', 1000.0, 300), ('N', 250.0, 300),
                          ('L', 850.0, 300), ('S', cf.ISLAND_LOOP_H, 300),
                          ('R', 850.0, 300), ('N', cf.ISLAND_LOOP_H, 300)])
        acts = [a for a in cf.island_actions('duck', max_loops=None)
                if a[0] != cf.ISLAND_RING_MARK]
        self.assertEqual(len(acts), 20)

    def test_island_row_routes_stay_inside_the_field(self):
        """走完一趟不會離開生怪區（x 在區塊寬內、y 距南緣 0～844 內，不踩島外碼頭）。"""
        def walk(route, x, ny):
            """x＝相對中心（東正）；ny＝距南緣往北的距離。"""
            xs, nys = [x], [ny]
            for d, px, _ in route:
                if d == "R":
                    x += px
                elif d == "L":
                    x -= px
                elif d == "N":
                    ny += px
                else:
                    ny -= px
                xs.append(x)
                nys.append(ny)
            return xs, nys

        for area in ("ice", "shark", "truffle"):
            xs, nys = walk(cf.ROUTES[area], 0.0, 0.0)       # 傳送落點＝南緣中央
            self.assertGreaterEqual(min(xs), -500.0, area)
            self.assertLessEqual(max(xs), 500.0, area)
            self.assertGreaterEqual(min(nys), 0.0, area)
            self.assertLessEqual(max(nys), 844.0, area)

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

    def test_ice_island_teleports_and_walks_five_rows_south_to_north(self):
        moves, transfers, rows = self.exercise_run_island('ice')
        self.assertEqual(transfers, [('ice', 100.0)])
        self.assertEqual([(d, px) for _, d, px, _ in moves],
                         [(act[0], act[1]) for act in cf.ROUTES['ice']])
        self.assertEqual(len(moves), 11)
        self.assertTrue(all(drag == cf.ICE_DRAG for _, _, _, drag in moves))
        runtime = [r for r in rows if 'dwell_s' in r]
        self.assertEqual(runtime[-1]['dwell_s'], 11.0)
        self.assertEqual(runtime[-1]['circle'], 5)
        self.assertTrue(any(r.get('big') and '開始採集' in r['note'] for r in rows))

    def test_duck_island_still_walks_the_whole_spiral(self):
        moves, transfers, rows = self.exercise_run_island('duck')
        self.assertEqual(transfers, [('duck', 100.0)])
        expected = [(a[0], a[1]) for a in cf.island_actions('duck', max_loops=None)
                    if a[0] != cf.ISLAND_RING_MARK]
        self.assertEqual([(d, px) for _, d, px, _ in moves], expected)
        self.assertEqual(len(moves), 20)
        self.assertTrue(all(drag == 300 for _, _, _, drag in moves))
        runtime = [r for r in rows if 'dwell_s' in r]
        self.assertEqual(runtime[-1]['dwell_s'], 20.0)
        self.assertEqual(runtime[-1]['circle'], 4)

    def test_monster_island_walks_full_pass_with_200_drag(self):
        moves, transfers, rows = self.exercise_run_island('monster_a')
        self.assertEqual(transfers, [('monster_a', 100.0)])
        self.assertEqual(len(moves), 19)
        self.assertTrue(all(drag == 200 for _, _, _, drag in moves))
        self.assertEqual(rows[-1]['dwell_s'], 19.0)
        # 進場 2 手勢不算排；之後每 3 手勢（東、西、南）一排，共 6 排
        loops = {r['gesture']: (r['circle'], r['loop']) for r in rows if 'gesture' in r}
        self.assertEqual(loops[1], (0, 0))
        self.assertEqual(loops[2], (0, 0))
        self.assertEqual(loops[3], (1, 1))
        self.assertEqual(loops[6], (2, 2))
        self.assertEqual(loops[19], (6, 6))

    def test_island_run_is_not_cut_short_by_wall_clock(self):
        # 走完整個流程才回主迴圈；--minutes 到期也在走完這一趟後才停
        moves, _, _ = self.exercise_run_island('ice', seconds=1000.0)
        self.assertEqual(len(moves), 11)


class FarmFillTest(unittest.TestCase):
    def test_farm_fill_route_is_not_shortened_by_deadline(self):
        # 採收路線固定：先北到第1線，四條線（第1、2排→第2、3排→第3、4排→第4、5排），趟數 5／4／3／5 遞減、第4線保險
        self.assertEqual(cf.FILL_ROUTE["farm"][0], ("N", cf.FARM_START_NORTH_PX))
        self.assertEqual(cf.FILL_ROUTE["farm"][1], ("R", 700.0))
        # 四線 5+4+3+5＝17 趟單程（東向 3+2+2+2＝9 趟、西向 8 趟）
        self.assertEqual([d for d, _ in cf.FILL_ROUTE["farm"]].count("R"), 9)
        self.assertEqual([d for d, _ in cf.FILL_ROUTE["farm"]].count("L"), 8)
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
