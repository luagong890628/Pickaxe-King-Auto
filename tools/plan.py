"""估算各區一趟要多久（用路線設定 + 實測 adb 每次拖曳的額外開銷）。

跑法：python tools/plan.py
用途：排程規劃（各地區刷新時間 vs 一趟耗時），不要拿來當精確計時。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cycle_fixed as cf

OVERHEAD = 0.26      # 每次拖曳除按住時間外的額外開銷（2026-12-26 實測校正：農場 4.0s/18 次≈0.22、怪物島A 5.7s/19 次≈0.30）
TELEPORT = 1.4       # 傳送（點愛心→選單→點目的地→等待）約 1.4 秒（2026-12-26：run_leg 傳送後再睡 2.5s，首段於 3.91s 按下）
REST = cf.REST_WAIT


def area_seconds(area):
    t = TELEPORT
    for i, act in enumerate(cf.ROUTES[area], 1):
        if act[0] == "REST":
            t += REST + OVERHEAD
            continue
        d, px, _ = cf.route_act(act)
        t += cf.hold_ms(px, cf.route_drag(area, i)) / 1000 + OVERHEAD
    if area in cf.FILL_ROUTE:
        for d, px in cf.FILL_ROUTE[area]:
            t += cf.hold_ms(px, cf.FARM_DRAG) / 1000 + OVERHEAD
    return t


if __name__ == "__main__":
    pearl = cf.PEARL_WEST / cf.speed_of(cf.PEARL_DRAG) + cf.PEARL_EAST / cf.speed_of(cf.PEARL_DRAG) + cf.PEARL_WAIT + 2 * OVERHEAD
    total = 0.0
    for a in cf.MAIN_ORDER:
        s = area_seconds(a)
        total += s
        print(f"{cf.LABEL[a]:8s} {s:6.1f}s")
    print(f"{'珍珠':8s} {pearl:6.1f}s（附掛在小村莊）")
    print(f"一趟全區 ≈ {total + pearl:.0f}s（不含珍珠 {total:.0f}s）")
