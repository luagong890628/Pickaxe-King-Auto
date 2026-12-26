"""排程器：全部站點同一個優先順序，冷卻中的跳過，全部都在冷卻就等最快好的。"""
import unittest

import cycle_fixed as cf


class NextStopTest(unittest.TestCase):
    def test_first_pass_visits_every_zone_once_in_priority_order(self):
        # 都沒去過 → 依 schedule_order（小村莊、起始之地、自由農場B、自由農場A、島嶼）
        last = {}
        now = 1000.0
        got = []
        for _ in range(len(cf.schedule_order())):
            area, wait = cf.next_stop(now, last)
            self.assertEqual(wait, 0.0)
            got.append(area)
            last[area] = now
        self.assertEqual(got, ["village", "start", "farm_b", "farm",
                               "monster_a", "ice", "shark"])

    def test_priority_is_village_start_then_farm_b_then_farm_then_islands(self):
        # 使用者 2026-12-26：小村莊＋起始之地 → 自由農場B → 自由農場A → 怪物島A → 其他島
        order = ("village", "start", "farm_b", "farm", "monster_a", "ice", "shark")
        last = {a: 0.0 for a in order}
        for expected in order:
            self.assertEqual(cf.next_stop(5000.0, last), (expected, 0.0))
            last[expected] = 5000.0

    def test_village_and_start_beat_farm_b_even_when_farm_b_waited_longer(self):
        # 農場B 已經刷新最久（last 最小），小村莊／起始之地也好了 → 仍先小村莊
        last = {a: 4400.0 for a in cf.schedule_order()}
        last.update({"farm_b": 0.0, "farm": 0.0})
        self.assertEqual(cf.next_stop(5000.0, last), ("village", 0.0))
        last["village"] = 5000.0
        self.assertEqual(cf.next_stop(5000.0, last), ("start", 0.0))

    def test_farm_b_cooling_down_is_not_revisited(self):
        # 自由農場B 刷新 280 秒：279 秒時不能回去，滿 280 秒才可以
        last = {a: 10000.0 for a in cf.schedule_order()}
        last.update({"farm_b": 1000.0, "farm": 1000.0})
        area, wait = cf.next_stop(1279.0, last)
        self.assertEqual((area, wait), ("farm", 0.0))
        self.assertEqual(cf.next_stop(1280.0, last), ("farm_b", 0.0))

    def test_cooling_island_is_skipped_until_refresh(self):
        # 剛去過怪物島A（冷卻 140 秒）→ 先輪冰雪魔像島、鯊魚島；三座都在冷卻就等
        last = {a: 10000.0 for a in cf.MAIN_ORDER}
        last["monster_a"] = 100.0
        self.assertEqual(cf.next_stop(200.0, last), ("ice", 0.0))
        last["ice"] = 200.0
        self.assertEqual(cf.next_stop(200.0, last), ("shark", 0.0))
        last["shark"] = 200.0
        area, wait = cf.next_stop(239.0, last)
        self.assertEqual(area, "monster_a")
        self.assertAlmostEqual(wait, 1.0)
        self.assertEqual(cf.next_stop(240.0, last), ("monster_a", 0.0))

    def test_main_order_covers_every_primary_area(self):
        # MAIN_PRIORITY 要剛好列完所有主區，漏列或多列都不行（漏列會 ValueError）
        main = {a for a in cf.REFRESH if a not in cf.ISLANDS}
        self.assertEqual(set(cf.MAIN_PRIORITY), main)
        self.assertEqual(cf.MAIN_ORDER, ("village", "start", "farm_b", "farm"))
        self.assertEqual(cf.islands_active(), ("monster_a", "ice", "shark"))
        self.assertEqual(cf.schedule_order(), cf.MAIN_ORDER + cf.islands_active())

    def test_waits_for_the_soonest_zone_when_all_are_refreshing(self):
        # 全部剛都採完（now=10）：冰雪／鯊魚 71 秒最快好 → 等它們
        last = {a: 0.0 for a in cf.schedule_order()}
        area, wait = cf.next_stop(10.0, last)
        self.assertEqual(area, "ice")
        self.assertAlmostEqual(wait, cf.REFRESH["ice"] - 10.0)

    def test_village_anchor_cannot_bypass_village_refresh(self):
        last = {a: 10000.0 for a in cf.schedule_order()}
        last.update({"village": 1000.0, "start": 1000.0, "farm_b": 0.0, "farm": 0.0})
        area, wait = cf.next_stop(1099.0, last, village_first_cut=1000.0)
        self.assertNotEqual(area, "village")
        self.assertEqual((area, wait), ("farm_b", 0.0))

    def test_long_run_never_revisits_any_zone_before_refresh(self):
        # 使用者 2026-12-26：冷卻沒到就不去該區刷，直到刷新才回去（主區與島嶼都一樣）
        now, last = 0.0, {}
        visited = set()
        for _ in range(1000):
            area, wait = cf.next_stop(now, last)
            self.assertIn(area, cf.schedule_order())
            now += wait
            if area in last:
                self.assertGreaterEqual(now, last[area] + cf.REFRESH[area], area)
            visited.add(area)
            last[area] = now
            now += 18.0
        self.assertEqual(visited, set(cf.schedule_order()))
        self.assertNotIn("duck", visited)
        self.assertNotIn("truffle", visited)

    def test_every_route_has_a_refresh_entry(self):
        # 加新場地時忘了在 REFRESH 登記 → 排程器永遠不會排它，這裡擋下來
        self.assertEqual(set(cf.REFRESH), set(cf.ROUTES))

    def test_refresh_values_match_the_game(self):
        self.assertEqual(cf.REFRESH["farm"], 115.0)     # 作物刷新 1 分 55 秒（2026-12-10）
        self.assertEqual(cf.REFRESH["farm_b"], 280.0)   # 作物刷新 4 分 40 秒（2026-12-26）
        self.assertEqual(cf.REFRESH["village"], 100.0)  # 樹重生約 100 秒
        self.assertEqual(cf.REFRESH["start"], 100.0)
        self.assertEqual(cf.REFRESH["monster_a"], 140.0)
        self.assertEqual(cf.REFRESH["ice"], 71.0)
        self.assertEqual(cf.REFRESH["shark"], 71.0)
        # 珍珠不在 REFRESH：它附掛在小村莊，用 PEARL_COOLDOWN 另外控
        self.assertNotIn("pearl", cf.REFRESH)
        self.assertEqual(cf.PEARL_COOLDOWN, 600.0)


if __name__ == '__main__':
    unittest.main()
