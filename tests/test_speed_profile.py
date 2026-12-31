"""進場快、林內慢；路線 px 不變，取消移動後停頓，不連手機。"""
import contextlib
import io
import os
import tempfile
import unittest
from unittest.mock import patch

import cycle_fixed as cf


class SpeedProfileTest(unittest.TestCase):
    def test_main_uses_fast_entry_and_slow_forest_without_settle(self):
        calls = []
        clock = [0.0]

        def leg(img, d, px, rec, label, **kwargs):
            calls.append((d, px, kwargs))
            clock[0] += 1

        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as tmp:
            cwd = os.getcwd()
            try:
                os.chdir(tmp)
                with (patch('sys.argv', ['cycle_fixed.py', '--cycles', '1']),
                      patch.object(cf.time, 'time', side_effect=lambda: clock[0]),
                      patch.object(cf.time, 'sleep', side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)),
                      patch.object(cf, 'teleport'), patch.object(cf, 'rest'),
                      patch.object(cf, 'pearl', side_effect=lambda rec, img: img),
                      patch.object(cf, 'run_island', side_effect=AssertionError('不應進島')),
                      patch.object(cf, 'leg', side_effect=leg),
                      patch.object(cf, 'shot', side_effect=AssertionError('不應截圖')),
                      contextlib.redirect_stdout(io.StringIO())):
                    cf.main()
            finally:
                os.chdir(cwd)
        expected = []
        for a in cf.MAIN_ORDER:
            expected += [(cf.route_act(act)[:2], cf.route_drag(a, i), cf.route_settle(a, i))
                         for i, act in enumerate(cf.ROUTES[a], 1) if act[0] != 'REST']
            # 農場走完進場後，再照 FILL_ROUTE 掃四條橫線（同一組速度、不停頓）
            expected += [((d, px), cf.FARM_DRAG, 0.0) for d, px in cf.FILL_ROUTE.get(a, ())]
        self.assertEqual(len(calls), len(expected))
        for (d, px, kw), (want, drag, settle) in zip(calls, expected):
            self.assertEqual((d, px), want)
            self.assertEqual(kw.get('drag_len', cf.DRAG_LEN), drag)
            self.assertEqual(kw['settle'], settle)

    def test_farm_route_distances_and_per_leg_drag(self):
        # 傳送落點已站在第 5 排，進場只剩往西 350 對齊排尾（'L' 進場段用 ENTRY_WEST_DRAG）
        for area in ('farm', 'farm_b'):
            self.assertEqual(cf.ROUTES[area], [('L', 350.0)])
            self.assertEqual(cf.route_drag(area, 1), cf.ENTRY_WEST_DRAG)
        self.assertEqual(cf.TILE['farm_b'], (1066, 1133))
        self.assertEqual(cf.LABEL['farm_b'], '自由農場B')
        self.assertEqual(cf.FILL_ROUTE['farm_b'], cf.FILL_ROUTE['farm'])

    def test_farm_fill_walks_whole_route_with_farm_drag(self):
        calls = []

        def leg(img, d, px, rec, label, **kwargs):
            calls.append((d, px, kwargs))

        for area in ('farm', 'farm_b'):
            with self.subTest(area=area):
                calls.clear()
                with patch.object(cf, 'leg', side_effect=leg):
                    cf.fill_cycle(area, lambda o: None, None)
                self.assertEqual(
                    [(d, px, kw['drag_len'], kw['settle']) for d, px, kw in calls],
                    [(d, px, cf.FARM_DRAG, 0.0) for d, px in cf.FILL_ROUTE[area]])

    def test_farm_fill_walks_four_centered_lines_with_tapered_passes(self):
        # 四條線（每條走在負責的兩排正中間），趟數往上遞減、第4線維持 5 趟保險：
        #   北84 到第1線（第1、2排中間，5 趟）→ 北164 到第2線（第2、3排，4 趟）
        #   → 北170 到第3線（第3、4排，3 趟）→ 北167 到第4線（第4、5排，5 趟）。
        # 方向自動左右交替，每條線都從上一條收尾那端出發，不用回頭。
        # 四段北移 px 合計 84+164+170+167 = 585px（跑速為表值 1.12 倍 → 實走約 655px：94.5／184／190／187）
        route = cf.FILL_ROUTE['farm']
        self.assertEqual(route[:6], (('N', cf.FARM_START_NORTH_PX), ('R', 700.0), ('L', 700.0),
                                     ('R', 700.0), ('L', 700.0), ('R', 700.0)))
        self.assertEqual(route[6], ('N', cf.FARM_NORTH_PX))
        self.assertEqual(route[7:11], (('L', 700.0), ('R', 700.0), ('L', 700.0), ('R', 700.0)))
        self.assertEqual(route[11], ('N', cf.FARM_NORTH2_PX))
        self.assertEqual(route[12:15], (('L', 700.0), ('R', 700.0), ('L', 700.0)))
        self.assertEqual(route[15], ('N', cf.FARM_NORTH3_PX))
        self.assertEqual(route[16:], (('R', 700.0), ('L', 700.0), ('R', 700.0), ('L', 700.0), ('R', 700.0)))
        self.assertEqual(len(route), 21)
        self.assertEqual(cf.FARM_START_NORTH_PX + cf.FARM_NORTH_PX + cf.FARM_NORTH2_PX + cf.FARM_NORTH3_PX, 585.0)
        self.assertEqual(cf.FARM_PASSES, {"row12": 5, "row23": 4, "row34": 3, "row45": 5})

    def test_long_movement_is_one_gesture_without_sleep(self):
        with (patch.object(cf, 'MEASURE', False), patch.object(cf.adb, 'swipe') as swipe,
              patch.object(cf.time, 'sleep') as sleep):
            cf.leg(None, 'L', 450, lambda o: None, 'test', drag_len=85, settle=0)
        self.assertEqual(swipe.call_count, 1)
        self.assertEqual(swipe.call_args.args[-1], cf.hold_ms(450, 85))
        sleep.assert_not_called()

    def test_dry_run_reports_both_speeds(self):
        out = io.StringIO()
        with patch('sys.argv', ['cycle_fixed.py', '--dry-run']), contextlib.redirect_stdout(out):
            cf.main()
        text = out.getvalue()
        self.assertIn(f'拖 {cf.ENTRY_DRAG}px', text)
        self.assertIn(f'拖 {cf.FOREST_DRAG}px', text)
        sections = text.split('\n[')[1:]
        self.assertEqual(len(sections), len(cf.ROUTES))
        for area, section in zip(('village', 'start', 'farm_b', 'farm'), sections):
            for i, act in enumerate(cf.ROUTES[area], 1):
                if act[0] == 'REST':
                    self.assertIn(f'{i}. 休息（點 {cf.REST_TAP}，等 {cf.REST_WAIT}s）', section)
                    continue
                d, px = cf.route_act(act)[:2]
                drag = cf.route_drag(area, i)
                holds = str(cf.hold_ms(px, drag))
                self.assertIn(f'{i}. {cf.NAMES[d]} {px:.0f}px → 拖 {drag:g}px／按住 {holds}ms', section)
            self.assertIn(str(cf.TILE[area]), section)
        self.assertIn(f'愛心{cf.HEART}', text)
        self.assertIn(f'休息{cf.REST_TAP}', text)


class PerLegDragOverrideTest(unittest.TestCase):
    """單段拖曳覆寫：只放慢漏砍的那一段，其餘維持該區預設。"""

    def setUp(self):
        self.saved = {a: list(cf.ROUTES[a]) for a in ('village', 'start', 'farm_b', 'farm')}

    def tearDown(self):
        for a, v in self.saved.items():
            cf.ROUTES[a][:] = v

    def test_two_element_leg_has_no_override(self):
        self.assertEqual(cf.route_act(('N', 1000.0)), ('N', 1000.0, None))
        self.assertEqual(cf.route_drag('village', 1), cf.ENTRY_DRAG)

    def test_three_element_leg_overrides_route_drag(self):
        # 第 3 段（林內，預設拖 FOREST_DRAG）改成只拖 150
        cf.ROUTES['village'][2] = ('L', 300.0, 150)
        self.assertEqual(cf.route_act(cf.ROUTES['village'][2]), ('L', 300.0, 150.0))
        self.assertEqual(cf.route_drag('village', 3), 150)
        # 隔壁段不受影響
        self.assertEqual(cf.route_drag('village', 4), cf.VILLAGE_DRAG)

    def test_override_beats_entry_drag(self):
        cf.ROUTES['village'][0] = ('N', 1000.0, 600)
        self.assertEqual(cf.route_drag('village', 1), 600)

    def test_rest_entry_normalizes(self):
        self.assertEqual(cf.route_act(('REST',)), ('REST', 0.0, None))

    def test_override_is_used_by_leg_call(self):
        cf.ROUTES['village'][2] = ('L', 300.0, 150)
        calls = []

        def leg(img, d, px, rec, label, **kwargs):
            calls.append((d, px, kwargs['drag_len']))

        with patch.object(cf, 'leg', side_effect=leg):
            for i, act in enumerate(cf.ROUTES['village'], 1):
                d, px, _ = cf.route_act(act)
                cf.leg(None, d, px, lambda o: None, 'v', drag_len=cf.route_drag('village', i))
        self.assertEqual(calls[2], ('L', 300.0, 150))


class PerLegSettleTest(unittest.TestCase):
    """到點停頓：只有 SETTLE_LEGS 指到的段才停，其餘用 SETTLE（預設 0）。"""

    def test_only_listed_legs_pause(self):
        last = len(cf.ROUTES['village'])
        pauses = [n for n in range(1, last + 1) if cf.route_settle('village', n)]
        self.assertEqual(pauses, sorted(cf.SETTLE_LEGS['village']))

    def test_unlisted_leg_uses_global_default(self):
        self.assertEqual(cf.SETTLE, 0.0)
        self.assertEqual(cf.route_settle('village', 1), 0.0)
        self.assertEqual(cf.route_settle('village', len(cf.ROUTES['village'])), 0.0)

    def test_village_row_legs_use_village_drag(self):
        # 2026-12-13：小村莊改成橫排（每排只走一次），只有第 1 段是進場
        for n in range(2, len(cf.ROUTES['village']) + 1):
            self.assertEqual(cf.route_drag('village', n), cf.VILLAGE_DRAG)
        self.assertEqual(cf.route_drag('village', 1), cf.ENTRY_DRAG)
        self.assertLess(cf.speed_of(cf.VILLAGE_DRAG), cf.speed_of(cf.FOREST_DRAG))

    def test_village_is_a_single_pass_row_sweep(self):
        # 每排只往一個方向走一次，而且來回兩排方向相反（不沿同一排來回）
        rows = [act for act in cf.ROUTES['village'] if act[0] in "LR"]
        self.assertEqual([d for d, _ in rows], ['R', 'L', 'R', 'L'])
        self.assertEqual(rows[0], ('R', cf.VILLAGE_EAST_PX))
        # 三排等長，而且東端＋排長要讓西端停在 -500（舊路線的西邊界）
        self.assertEqual({px for _, px in rows[1:]}, {cf.VILLAGE_ROW_PX})
        self.assertEqual(cf.VILLAGE_EAST_PX - cf.VILLAGE_ROW_PX, -500.0)
        # 換排距離平均分散
        steps = [px for d, px in cf.ROUTES['village'] if d == "N"][1:]
        self.assertEqual(steps, [cf.VILLAGE_ROW_STEP, cf.VILLAGE_ROW_STEP])

    def test_no_primary_leg_pauses(self):
        # 2026-12-13 使用者：兩區第 1 排走完的 0.2 秒都移除
        for area in ('village', 'start'):
            pauses = [n for n in range(1, len(cf.ROUTES[area]) + 1)
                      if cf.route_settle(area, n)]
            self.assertEqual(pauses, [], area)

    def test_farm_does_not_pause_yet(self):
        for area in ('farm', 'farm_b'):
            self.assertEqual([n for n in range(1, len(cf.ROUTES[area]) + 1)
                              if cf.route_settle(area, n)], [], area)

    def test_start_route_is_prefix_plus_village_rows(self):
        # 出帳篷就等於小村莊第一段北出來 → 只留北 450 與休息，不再往西
        self.assertEqual([a[:2] for a in cf.ROUTES['start'][:2]],
                         [('N', 450.0), ('REST',)])
        self.assertEqual(cf.ROUTES['start'][2:], cf.START_ROWS)
        # 休息後接同一組橫排，只差在避開小帳篷的第一次換排（北 200）
        self.assertEqual(len(cf.START_ROWS), len(cf.VILLAGE) - 1)
        diffs = [i for i, (a, b) in enumerate(zip(cf.START_ROWS, cf.VILLAGE[1:])) if a != b]
        self.assertEqual(diffs, [2])
        self.assertEqual(cf.START_ROWS[2], ('N', cf.START_TENT_ROW_STEP))

    def test_start_rows_builder_fails_loudly_without_a_north_step(self):
        # 橫排若沒有北向換排，_rows_with_first_step 要報錯，不能默默回傳沒改到的路線
        with patch.object(cf, 'VILLAGE_ROWS', [('R', 450.0), ('L', 950.0)]):
            with self.assertRaises(ValueError):
                cf._rows_with_first_step(cf.START_TENT_ROW_STEP)

    def test_start_rows_use_village_drag(self):
        # 休息後的橫排跟小村莊同一組拖曳；只有北 450 是進場拖曳
        self.assertEqual(cf.route_drag('start', 1), cf.ENTRY_DRAG)
        self.assertEqual(cf.route_drag('village', 1), cf.ENTRY_DRAG)
        for n in range(3, len(cf.ROUTES['start']) + 1):
            self.assertEqual(cf.route_drag('start', n), cf.VILLAGE_DRAG)
        self.assertGreaterEqual(cf.speed_of(cf.ENTRY_WEST_DRAG), cf.speed_of(cf.FOREST_DRAG))

    def test_entry_north_leg_is_the_long_travel_leg(self):
        d, px = cf.route_act(cf.ROUTES['village'][0])[:2]
        self.assertEqual(d, 'N')
        self.assertGreater(px, 500.0)


class PearlTest(unittest.TestCase):
    """珍珠：往西 1080 → 點 (721,1839) → 往東 950 回原位；冷卻 10 分鐘。"""

    def setUp(self):
        self.saved = cf._pearl_at
        cf._pearl_at = 0.0

    def tearDown(self):
        cf._pearl_at = self.saved

    def _run(self, force=False):
        calls = []

        def leg(img, d, px, rec, label, **kw):
            calls.append((d, px, label, kw.get('drag_len')))
            return img

        with (patch.object(cf, 'leg', side_effect=leg),
              patch.object(cf.adb, 'tap') as tap,
              patch.object(cf.time, 'sleep')):
            cf.pearl(lambda o: None, None, force=force)
        return calls, tap

    def test_first_time_takes_pearl_and_returns(self):
        calls, tap = self._run()
        self.assertEqual([(d, px) for d, px, _, _ in calls],
                         [('L', cf.PEARL_WEST), ('R', cf.PEARL_EAST)])
        # 2026-12-27 實測：去程往西被地形擋在約 950px，回程等距 1080 會多走 124～141px；
        # 回程少 130px 才會回到傳送落點（--pearl-only 三次高信心量測 -12／-1／0px）。
        self.assertEqual(cf.PEARL_WEST - cf.PEARL_EAST, 130.0)
        tap.assert_called_once_with(*cf.REST_TAP)
        self.assertGreater(cf._pearl_at, 0)

    def test_skips_while_cooling_down(self):
        cf._pearl_at = cf.time.time()
        calls, tap = self._run()
        self.assertEqual(calls, [])
        tap.assert_not_called()

    def test_takes_again_after_cooldown(self):
        cf._pearl_at = cf.time.time() - (cf.PEARL_COOLDOWN + 1)
        calls, _ = self._run()
        self.assertEqual(len(calls), 2)

    def test_force_ignores_cooldown(self):
        # --pearl-only 測試落點時要能連續跑，所以 force=True 要無視冷卻
        cf._pearl_at = cf.time.time()
        calls, tap = self._run(force=True)
        self.assertEqual([(d, px) for d, px, _, _ in calls],
                         [('L', cf.PEARL_WEST), ('R', cf.PEARL_EAST)])
        tap.assert_called_once_with(*cf.REST_TAP)

    def test_pearl_uses_its_own_short_wait(self):
        # 珍珠只是點一下就拿走，不用像帳篷休息那樣等 2 秒
        self.assertEqual(cf.PEARL_WAIT, 0.3)
        self.assertLess(cf.PEARL_WAIT, cf.REST_WAIT)
        sleeps = []
        with (patch.object(cf, 'leg', side_effect=lambda img, *a, **k: img),
              patch.object(cf.adb, 'tap'),
              patch.object(cf.time, 'sleep', side_effect=sleeps.append)):
            cf.pearl(lambda o: None, None, force=True)
        self.assertEqual(sleeps, [cf.PEARL_WAIT])

    def test_cooldown_is_ten_minutes(self):
        self.assertEqual(cf.PEARL_COOLDOWN, 600.0)

    def test_pearl_runs_at_max_horizontal_speed(self):
        # 珍珠只是去拿東西、不用邊走邊砍 → 用東西向拖曳上限 720（794px/秒）
        self.assertEqual(cf.PEARL_DRAG, 720)
        calls, _ = self._run()
        self.assertEqual([kw for _, _, _, kw in calls], [cf.PEARL_DRAG, cf.PEARL_DRAG])
        # 比林內慢段快得多，而且不能超過東西向拖曳上限
        self.assertGreater(cf.speed_of(cf.PEARL_DRAG), cf.speed_of(cf.FOREST_DRAG))
        self.assertLessEqual(cf.PEARL_DRAG, cf.DRAG[0])


if __name__ == '__main__':
    unittest.main()
