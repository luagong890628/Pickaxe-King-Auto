"""排程器：主區固定優先、五座島公平輪替，冷卻中的跳過，全部都在冷卻就等最快好的。"""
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
                               "monster_a", "ice", "shark", "duck", "truffle"])

    def test_primary_priority_is_fixed_then_islands_rotate_by_earliest_ready(self):
        # 使用者 2026-12-26：主區固定優先（小村莊 → 起始之地 → 農場B → 農場A）；
        # 主區全冷卻時，島嶼之間「冷卻最早結束（等最久）者先」，不固定順序。
        order = ("village", "start", "farm_b", "farm")
        last = {a: 5000.0 for a in cf.schedule_order()}
        last.update({a: 0.0 for a in order})
        # 冷卻結束時刻：冰雪／鯊魚 4991 最早 → 怪物島A／鴨子／松露 5000（同分照宣告順序）
        last.update({"monster_a": 4860.0, "ice": 4920.0, "shark": 4920.0,
                     "duck": 4880.0, "truffle": 4890.0})
        for expected in order:
            self.assertEqual(cf.next_stop(5000.0, last), (expected, 0.0))
            last[expected] = 5000.0
        for expected in ("ice", "shark", "monster_a", "duck", "truffle"):
            self.assertEqual(cf.next_stop(5000.0, last), (expected, 0.0))
            last[expected] = 5000.0

    def test_island_tie_breaks_by_declaration_order(self):
        # 冷卻結束時刻相同 → 照宣告順序（怪物島A → 冰雪 → 鯊魚 → 鴨子 → 松露）
        last = {a: 5000.0 for a in cf.schedule_order()}
        last.update({"monster_a": 4860.0, "ice": 4929.0, "shark": 4929.0,
                     "duck": 4880.0, "truffle": 4890.0})  # 全部在 5000 同時好
        for expected in ("monster_a", "ice", "shark", "duck", "truffle"):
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
        last = {a: 10000.0 for a in cf.MAIN_ORDER + ("duck", "truffle")}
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
        self.assertEqual(cf.islands_active(),
                         ("monster_a", "ice", "shark", "duck", "truffle"))
        self.assertEqual(cf.schedule_order(), cf.MAIN_ORDER + cf.islands_active())

    def test_duck_and_truffle_cooldowns_are_enforced(self):
        # 鴨子 120 秒、松露 110 秒：冷卻沒到不排，全部冷卻中就等最快好的那一個
        last = {a: 1e9 for a in cf.MAIN_ORDER}
        last.update({"monster_a": 1e9, "ice": 1e9, "shark": 1e9,
                     "duck": 5000.0, "truffle": 5000.0})
        self.assertEqual(cf.next_stop(5109.0, last), ("truffle", 1.0))
        self.assertEqual(cf.next_stop(5110.0, last), ("truffle", 0.0))
        last["truffle"] = 5110.0
        self.assertEqual(cf.next_stop(5119.0, last), ("duck", 1.0))
        self.assertEqual(cf.next_stop(5120.0, last), ("duck", 0.0))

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

    def test_realistic_durations_visit_every_station_without_breaking_cooldown(self):
        # 2026-12-26：真實耗時（農場約 51s、怪物島A 61s、一般島 30s）下，固定島嶼順序
        # 會讓冰雪／鯊魚永遠排不到；公平輪替後 30 分鐘內每個站點（含鴨子／松露）都要走到。
        dur = {"village": 16.4, "start": 18.4, "farm_b": 51.4, "farm": 51.4,
               "monster_a": cf.MONSTER_TRIP_SECONDS,
               "ice": cf.ISLAND_TRIP_SECONDS, "shark": cf.ISLAND_TRIP_SECONDS,
               "duck": cf.ISLAND_TRIP_SECONDS, "truffle": cf.ISLAND_TRIP_SECONDS}
        now, last, counts = 0.0, {}, {a: 0 for a in cf.schedule_order()}
        first_cut = None
        while now < 30 * 60:
            area, wait = cf.next_stop(now, last, first_cut)
            now += wait
            if area in last:
                self.assertGreaterEqual(now, last[area] + cf.REFRESH[area], area)
            if area == "village" and first_cut is None:
                first_cut = now + 5.0
            counts[area] += 1
            last[area] = now
            now += dur[area]
        for a in cf.schedule_order():
            self.assertGreater(counts[a], 0, a)
        # 五座島公平輪替：次數互相差距不超過 1
        island_counts = [counts[a] for a in cf.islands_active()]
        self.assertLessEqual(max(island_counts) - min(island_counts), 1, island_counts)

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
