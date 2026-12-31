import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cycle_fixed as cf


ADB_OVERHEAD = 0.44      # 保守取舊值（plan.py 2026-12-26 實測校正為 0.26s／次）
# 2026-12-26：舊版測試的 swipe 只推進按住時間（等於 0 開銷），會讓島嶼行程比實際短、
# 時序壓線通過；這裡把開銷算進去，測試才反映實機節奏（島嶼一趟約 30s、怪物島A 約 61s）。


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class SchedulerIntegrationTest(unittest.TestCase):
    def setUp(self):
        cf._last_teleport = 0.0
        cf._last_teleport_area = None

    def tearDown(self):
        cf._last_teleport = 0.0
        cf._last_teleport_area = None

    def run_main(self, minutes, run_area, run_island=None):
        clock = FakeClock()
        stations, islands = [], []

        def area(area, rec, no_pearl=False):
            stations.append((area, clock.now))
            return run_area(area, rec, no_pearl, clock)

        def island(area, rec):
            islands.append((area, clock.now))
            if run_island is None:
                clock.now += 10.0
            else:
                run_island(area, rec, clock)

        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.getcwd()
            try:
                os.chdir(tmp)
                with (patch('sys.argv', ['cycle_fixed.py', '--minutes', str(minutes)]),
                      patch.object(cf.time, 'time', side_effect=clock.time),
                      patch.object(cf.time, 'sleep', side_effect=clock.sleep),
                      patch.object(cf, 'run_area', side_effect=area),
                      patch.object(cf, 'run_island', side_effect=island),
                      contextlib.redirect_stdout(io.StringIO())):
                    cf.main()
                log_path = next(Path('captures').glob('*/log.jsonl'))
                rows = [json.loads(line) for line in log_path.read_text(encoding='utf-8').splitlines()]
            finally:
                os.chdir(cwd)
        return clock, stations, islands, rows

    def test_village_first_cut_anchor_enforces_105_seconds_with_pearl_skip(self):
        def run_area(area, rec, no_pearl, clock):
            # village first-cut is at station start + 5s; other work is short.
            clock.now += 5.0 if area == 'village' else 10.0
            return (clock.now if area == 'village' else None), None

        clock, stations, islands, _ = self.run_main(2.2, run_area)
        villages = [t for a, t in stations if a == 'village']
        self.assertGreaterEqual(len(villages), 2)
        self.assertGreaterEqual(villages[1] - (villages[0] + 5.0), 105.0)
        self.assertEqual([a for a, _ in stations[:3]], ['village', 'start', 'farm_b'])
        # 主站都在冷卻時，島嶼照優先序接著跑，不用等空檔窗口
        self.assertEqual([a for a, _ in islands[:2]], ['monster_a', 'ice'])

    def test_every_zone_respects_cooldown_including_islands(self):
        def run_area(area, rec, no_pearl, clock):
            clock.now += 10.0
            return (clock.now if area == 'village' else None), None

        clock, stations, islands, _ = self.run_main(8.0, run_area)
        hits = stations + islands
        by_area = {}
        for area, at in hits:
            if area in by_area:
                self.assertGreaterEqual(at - by_area[area], cf.REFRESH[area], area)
            by_area[area] = at
        for area in cf.schedule_order():
            self.assertIn(area, by_area, area)

    def test_no_ready_zone_sleeps_instead_of_spinning(self):
        # 五座島都有冷卻；先暫停全部島，才測得到「全站都在冷卻」的等待分支。
        def run_area(area, rec, no_pearl, clock):
            clock.now += 10.0
            return (clock.now if area == 'village' else None), None

        with patch.object(cf, 'ISLANDS_PAUSED', ('duck', 'truffle')):
            clock, stations, islands, _ = self.run_main(1.5, run_area)
        self.assertLess(len(stations), 5)
        self.assertTrue(any(seconds > 0 for seconds in clock.sleeps))
        self.assertLess(len(clock.sleeps), 100)

    def real_main_events(self, minutes):
        clock = FakeClock()
        clock.now = 100.0
        events = []

        def tap(x, y):
            events.append(('tap', (x, y), clock.now))

        def swipe(*args):
            events.append(('swipe', args, clock.now))
            clock.now += args[-1] / 1000 + ADB_OVERHEAD

        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.getcwd()
            try:
                os.chdir(tmp)
                with (patch('sys.argv', ['cycle_fixed.py', '--minutes', str(minutes), '--no-pearl']),
                      patch.object(cf, '_last_teleport', 0.0),
                      patch.object(cf, '_last_teleport_area', None),
                      patch.object(cf.time, 'time', side_effect=clock.time),
                      patch.object(cf.time, 'perf_counter', side_effect=clock.time),
                      patch.object(cf.time, 'sleep', side_effect=clock.sleep),
                      patch.object(cf.adb, 'tap', side_effect=tap),
                      patch.object(cf.adb, 'swipe', side_effect=swipe),
                      patch.object(cf.adb, 'screencap', side_effect=AssertionError('no phone')),
                      contextlib.redirect_stdout(io.StringIO())):
                    cf.main()
            finally:
                os.chdir(cwd)
        return clock, events

    def assert_transfers_follow_cooldown(self, events):
        area_of = {tile: area for area, tile in cf.TILE.items()}
        last_heart, pending = {}, None
        for kind, point, at in events:
            if kind != 'tap':
                continue
            if point == cf.HEART:
                pending = at
            elif point in area_of:
                area = area_of[point]
                if area in last_heart:
                    self.assertGreaterEqual(pending - last_heart[area],
                                            cf.REFRESH[area], area)
                last_heart[area] = pending

    def test_real_main_minutes_expiry_on_island_stops_without_village_transfer(self):
        # 8 分鐘：到期（580s）落在鯊魚島那一趟（568.3s 出發），走完島上流程就停
        # （2026-12-27 農場改四線遞減 5/4/3/5 趟、21 手勢後，農場每趟縮短約 8 秒，整條時間軸提前）
        clock, events = self.real_main_events(8.0)
        transfers = [(point, at) for kind, point, at in events
                     if kind == 'tap' and point in cf.TILE.values()]
        deadline = 100.0 + 480.0
        self.assertGreaterEqual(clock.now, deadline)
        self.assertLess(clock.now, deadline + cf.ISLAND_TRIP_SECONDS)
        # 4 次小村莊站，島嶼不會多傳送回村
        self.assertEqual(sum(point == cf.TILE['village'] for point, _ in transfers), 4)
        self.assertEqual(transfers[-1][0], cf.TILE['shark'])
        self.assert_transfers_follow_cooldown(events)
        movement = [args for kind, args, _ in events if kind == 'swipe' and args[:2] == cf.DRAG]
        drag = cf.DRAG[0], cf.DRAG[1]
        lengths = {cf.route_act(a)[2] for area in cf.ISLANDS for a in cf.ROUTES[area]}
        legal = {(drag[0] + dx, drag[1] + dy)
                 for length in lengths
                 for dx, dy in ((length, 0), (-length, 0), (0, length), (0, -length))}
        self.assertIn(movement[-1][2:4], legal)

    def test_real_main_rotates_every_zone_and_respects_cooldowns(self):
        # 15 分鐘（含 adb 開銷）：村莊→起始→農場B→農場 → 村莊→起始→怪物島A→農場 →
        # 村莊→起始→冰雪→農場B→農場 → 村莊→起始→鯊魚→鴨子→農場 → 村莊→起始→松露→農場B→農場 →
        # 村莊→起始→怪物島A→農場 → 村莊→起始→冰雪。
        # 每區都只在冷卻結束後才再傳送過去；9 個站點（含鴨子、松露）都要走到。
        clock, events = self.real_main_events(15.0)
        hits = [(point, at) for kind, point, at in events
                if kind == 'tap' and point in cf.TILE.values()]
        transfers = [point for point, _ in hits]
        village = cf.TILE['village']
        self.assertEqual(transfers.count(village), 7)
        self.assertFalse(any(a == b == village for a, b in zip(transfers, transfers[1:])))
        for area in cf.schedule_order():
            self.assertIn(cf.TILE[area], transfers, area)
        # 第一次出場照優先序：小村莊 → 起始之地 → 農場B → 農場A
        self.assertEqual(transfers[:4], [cf.TILE[a] for a in cf.MAIN_ORDER])
        self.assert_transfers_follow_cooldown(events)
        self.assertFalse(any(s > 14 for s in clock.sleeps if s != cf.REST_WAIT))


if __name__ == '__main__':
    unittest.main()
