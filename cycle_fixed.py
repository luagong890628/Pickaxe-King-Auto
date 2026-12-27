"""機械化固定流程：主區依固定優先順序、島嶼之間公平輪替，冷卻中的跳過，直到刷新才回去。

全部固定座標、固定路線 px，預設不截圖、不偵測、不量測。

用法：
    python cycle_fixed.py --minutes 240
    python cycle_fixed.py --minutes 5 --dry-run     # 只印流程不動手機
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

from pkauto import adb, measure, vision

# ---- 固定座標 ----
HEART = (1340, 1670)
# 手指向下快速拖曳，將目的地列表歸頂；座標已由使用者確認
MENU_SCROLL_FROM = (720, 850)
MENU_SCROLL_TO = (720, 2250)
MENU_SCROLL_MS = 300
# ---- 傳送選單座標 ----
# 1440×3120 實機選單歸頂後的固定點；2026-11-14 八個新版標記已由使用者確認。
# 標記確認不等同實際傳送驗收；怪物島 A 已授權加入排程。
TILE = {"farm": (350, 1133), "farm_b": (1066, 1133), "village": (350, 2190), "start": (720, 2190),
        "monster_a": (350, 793),  # 怪物島 A
        "ice": (1066, 1480),      # 冰雪魔像島
        "shark": (711, 1480),     # 鯊魚島
        "duck": (1066, 1830),     # 鴨子島
        "truffle": (711, 1830)}   # 松露島
REST_TAP = (721, 1839)                                  # 帳篷休息對話框中心
MAGNET_TAP = (1330, 1855)                               # 休息後點一次；使用者已確認標記

# 傳送石冷卻（使用者 2026-10-26 確認 12 秒）：冷卻中再點不會傳送，選單會留在畫面上，
# 之後的手勢就打在選單上而不是搖桿。實測連續傳送間隔 6 秒時，後續滑動位移量到 0px。
# 目前每區走 24 秒以上，正常不會撞到；這個保護是為了日後再調快或縮短補時時不會靜默失敗。
TELEPORT_COOLDOWN = 12.0
# All island routes keep one second of slack: the game cooldown is 12s,
# while a completed island loop can land close to that boundary.
TELEPORT_COOLDOWN_MARGIN_BY_SOURCE = {"ice": 1.0, "shark": 1.0, "duck": 1.0, "truffle": 1.0, "monster_a": 1.0}
_last_teleport = 0.0
_last_teleport_area = None

# ---- 固定路線 ----
DRAG = (720, 2600)
# 拖曳終點必須留在 1440×3120 螢幕內，所以各方向的拖曳上限不同（起點 x=720、y=2600）：
#   北 2600、南 520、西 720、東 720 → **橫向最快 794px/秒**，比縱向 903 慢約 12%。
#   要橫向再快只能把起點往反方向移（往西從 x=1140 起手），但已貼右側 UI 欄，未驗證。
#   滑動一律從畫面中央起手，終點落在邊緣不會觸發 Android 的返回手勢。
DRAG_LEN = 250         # 拖曳長度＝「搖桿推多遠」＝速度旋鈕（250≈466px/秒）
# 林外（進場段）用最快：拖 1800 已達 903px/秒，再拉到 2200 平台只多 1.8%（2026-10-26 實測）
ENTRY_DRAG = 1500      # 2026-12-13 使用者現場：1800 → 1700 → 1500（第 1 段進場走太多）
#   ⚠️ 這一端速度表幾乎是平的（1200→866、1800→903px/秒），1700 只比 1800 慢約 1%，
#      1000px 同目標只少走約 7px。要明顯縮短進場段，改路線的 px 才有效。
ENTRY_WEST_DRAG = 250  # 進場第二個移動段往西時放慢（150px 短腿求精度，不用滿舵）
FOREST_DRAG = 230      # 林內。2026-12-08 使用者：180 → 200 → 220 → 250 後回定 230（全程同一速度）
#   → 原本拖 150 的慢段已全部改回林內速度，林內只剩這一種（慢段覆寫機制還在，
#   哪一段又漏砍就寫第三個元素，例如 ("L", 300.0, 140)）。
# 速度分二級：進場 1500（903px/秒）｜林內 230。
# 降速同時把一輪撐長，這是修「一輪 < 100 秒樹重生」的主要手段（不靠補時來回）。
# 使用者：遊戲的跑速和砍速都還會再升、有些路線之後可能整段不需要走（可以省），
# 所以現在不要把全域速度調死 → 漏砍一律用「停頓 SETTLE」和「單段覆寫」解決。
# 演進記錄：85（155px/秒，太慢）→ 250（466，明顯漏砍）→ 200（372，位置全對）
#           → 230（2026-12-08 定案，林內全程同一速度）。
#
# **停頓（SETTLE）是修漏砍的主力，不要用降速去補**（2026-10-26 使用者實測）：
#   每段停 2 秒 → 「樹就都砍掉了」。漏的樹在**段終點附近**（走到定點時還差一兩刀，
#   下一段一拉走就永遠不會再砍），停下來的當下人就留在同一棵樹的攻擊範圍內。
#   ⚠️ 我先前一度推論「停頓無效、漏的在段中间」，那是把使用者「會漏一些」誤讀成
#      「停 2 秒後還漏」→ 已更正。以後遇到這類回報要先問清楚是哪一趟。
#
# **px 和拖曳是兩個獨立旋鈕，不要拿一個補另一個**（2026-10-26 使用者提問）：
#   同一條腿的揮鎬次數 ≈ 腿長 ÷ 速度 ÷ 揮鎬週期（揮鎬是自動打最近目標，
#   樹密時會一直換目標，每棵都砍一半 → 所以每棵樹要的是「時間」，不是「距離」）。
#   - 把 px 加長 → 停留時間變長、確實多砍幾刀，但**終點位移**，後續每段都繼承偏移，
#     開環路線沒有視覺修正，偏移收不回來 → px 只能改幾何，不能用來修速度。
#   - 把拖曳變小 → 停留時間變長、終點不變，但會拖長移動本身（輔助槓桿）。
#   - 加 SETTLE → 停留時間變長、終點不變、移動速度不變（**首選槓桿**）。
#   若加了停頓還是有某一段漏砍，別動全域值，直接在該段寫第三個元素覆寫（見 route_act）：
#       ("L", 300.0, 140)   ← 這段拖 140，其餘仍用 FOREST_DRAG
VILLAGE_DRAG = 160     # 小村莊／起始之地橫排拖曳（2026-12-27 使用者：190 → 170 → 160，再慢一些些≈296.8px/秒；
#   190 時小村莊走完約 13.3 秒，還在傳送石冷卻邊緣，使用者要求放慢讓砍樹時間蓋過冷卻）
FARM_DRAG = 180        # 自由農場A／B 採收拖曳（2026-12-03 由 150 改 180＝334px/秒，使用者指定）
# 演進：300（552px/秒）→ 250（466）→ 150（278）→ **180（334）**。
# 農場是 700px 的長腿來回、佔全部距離約一半，所以這裡的速度對一輪長度影響最大。
# 進場段（用 ENTRY_DRAG / ENTRY_WEST_DRAG 的段）。'L' 方向的進場段用 ENTRY_WEST_DRAG。
# 兩區目前都只有第 1 段（往北進林）是進場；起始之地第 2 段是休息，不走。
ENTRY_LEGS = {"village": (1,), "start": (1,), "farm": (1,), "farm_b": (1,)}
# 第 2 段起已經是林內的橫排，用 VILLAGE_DRAG 邊走邊砍（見 route_drag 的 ROW_START）。
# 為什麼不是 400（488px/秒）：2026-10-22 交替實測同一 400px 腿，
#   拖 400 → 395/387/387/392（平均 390、離散 3.9）
#   拖 250 → 392/397/392/395/395（平均 394、離散 2.0）
# 慢一點＝同樣 20ms 抖動只差 7px（vs 10px），精度更好；代價是路線總時長約 +40%。
STEP_PX = 300.0        # step() 沒指定 px 時的預設距離（路線都用 ROUTES 的 px）
# ---- 到點停頓（dwell）：走完一段後原地不動，讓揮鎬把附近的樹打完 ----
# 2026-10-26 使用者實測：**每段停 2 秒，樹就全部砍完了**（原本不停頓會「漏一些」）。
# 機制：揮鎬自動打最近目標，走到定點時常有一棵樹還差一兩刀，下一段一拉走就永遠不會再砍
#       → 停在原地＝留在同一棵樹的攻擊範圍內，把剩下的刀數補完。
# **這是修「漏砍」最划算的槓桿**，因為：
#   1. 終點完全不變（不像加 px 會位移、也不像降速會拖長每段移動）。
#   2. 停下來的時間不是純浪費：輪次本來就必須 >100 秒（樹重生時間），
#      停頓＝原地砍樹，比「補時來回」那種純移動更能把秒數用在刀口上。
# 代價：每段 +秒數。實測小村莊全部 18 段都停 2 秒要多 37.8 秒（17.9s → 55.7s），
#       所以**不要全部停**：使用者逐段看過後只指定需要的段（見 SETTLE_LEGS）。
SETTLE = 0.0           # 沒被 SETTLE_LEGS 指到的段，預設不停（0＝舊行為）
# 哪幾段走完要停多久（秒）。2026-10-26 使用者看完不停頓那一趟後指定的：
#   3 走完→4 之前、5 走完→6 之前、7 走完→8 之前、12 走完（北要走多一點+停頓）、
#   14 走完→15 之前、15 走完→16 之前、17 走完→18 之前
# 秒數：先試 2 秒（確實能把樹砍完），使用者回「2 秒太多，0.5 就夠了」→ 0.5。
#       停頓只需要讓揮鎬補完最後一兩刀，不是停越久越好；0.5 秒≈一到兩次揮鎬。
# 註：使用者原話是「11 北要走多一點」，但第 11 段是東 200、第 12 段才是北 125
#     → 依方向判定為第 12 段。若其實是第 11 段，把 12 改成 11 即可。
# 歷史：2026-10-31 曾在第 3 段（林內第一段，西 300）走完停 0.5 秒補刀；
# 2026-12-08 與 2026-12-13 使用者兩次要求把林內停頓全部移除 → 目前沒有任何一段停頓。
# 機制與單段覆寫保留：日後哪一段又漏砍，直接在對應地區的 dict 加 `段號: 秒數` 即可。
SETTLE_LEGS = {
    "village": {},  # 2026-12-13 使用者：第 1 排走完也不要停（原本 0.2 秒）
    "start": {},    # 起始之地平移過來也一樣不停
    "farm": {},     # 自由農場A 同上
    "farm_b": {},   # 自由農場B 同上（沿用 A 路線）
}
MEASURE = False        # 每段量位移（截圖 0.76s／段）；調 px 要數字時用 --measure
VERBOSE = False        # False＝console 只印大項目（輪次、傳送、休息）；log.jsonl 一律記全部
MEASURE_TEMPLATE = False   # True＝量測一律走範本比對（慢 0.8s/段，但走動中比相位相關可靠）

DIRS = {"N": (0, -1), "S": (0, 1), "L": (-1, 0), "R": (1, 0)}
NAMES = {"N": "北", "S": "南", "L": "西", "R": "東"}

# ---- 自由農場 A／B：進場後照固定順序掃過 5 排作物（不是補時間）----
# 2026-12-26 新增自由農場B：座標 (1066, 1133)，路程與 A 相同（實機實採 43.9 秒全部採完），
# 所以 B 直接共用 A 的採收路線；刷新時間 280 秒（4 分 40 秒，使用者提供）。
# 2026-12-03 使用者：作物從 2 排變 5 排，舊版「第 1、2 排之間來回」只顧得到最上面兩排。
# 揮鎬一次吃前後兩排 → 走在「兩排中間那條線」就顧得到兩排；但**傳送落點只搆得到第 5 排**
# （使用者 2026-12-03 實測），所以第 5 排自己單排掃一趟，上面 4 排再兩排一組：
#   第 5 排（單排）→ 第 3、4 排之間 → 第 1、2 排之間。
# 排距由截圖量測（captures/farm_layout，5 排 y 中心由下往上 1458/1269/1090/889/716）推得。
# 2026-12-27 使用者：揮鎬一次打兩排 → 改走「四條線」，每條線只負責自己那排＋上面一排，
# 上面的線因為下面那排已被前一條線清掉，來回次數可以減少（但**不能只走 1 趟來回**）：
# 2026-12-27 使用者定案：每條線要**走在負責的兩排正中間**（兩排各約 92px，揮鎬才會兩排來回打；
#   就算某排漏砍，下一條線也還打得到它——相鄰兩線共用一排）：
#   第1線 y≈1364（第1、2排中間）→ 第2線 y≈1180（第2、3排中間）→ 第3線 y≈990（第3、4排中間）
#   → 第4線 y≈803（第4、5排中間）。
#   傳送落點在第1排上（y≈1458），所以進場先北 84（實走≈94）到第1線，再依序北 164／170／167。
#   各段 px 都先除以跑速倍率 1.12（實測北移 177/237/81 → 實走 199/253/100，合計 552/495＝1.115；
#   村莊量到 1.13）再取整，讓實際北移等於兩排中心距（94.5／184／190／187px）。水平 700 會被田地邊界夾住。
#   為什麼不能讓線貼著其中一排：實測線貼近某排時（距 10px），那排只要還有殘株，揮鎬就只打它、
#   打不到另一排，往上整串漏砍；置中後兩排都在 92px 內，遠近相同才會交替打。
# 第4線（第4、5排）2026-12-27 使用者：4 趟 → 5 趟（保險）；置中後實測 4 趟偶爾在最上排最右側剩 2 棵，
#   第 5 排只有這條線打得到、沒有下一條線補刀，所以多走一趟（最後收在東端）。
# 為什麼第1線不能減：揮鎬自動打「最近目標」→ 第2排沒清掉時，第2線（距第2排 11px）會一直打第2排，
#   打不到第3排，往上整串漏砍（2026-12-27 實測第1線只走 1 趟來回：第3、4、5排大量漏砍）。
# 為什麼保險加在第4線：第5排（最上排）只有第4線打得到、距離又最遠（182px），是唯一沒有下一條線
#   幫忙補刀的排；第4線多一趟（3→4）同時也能清掉第3線可能殘留的第4排。
# 每條線左右交替（上一條線收在西端就從往東開始），不用回頭；第1線 4 個＋第2、3線各 3 個＋第4線 4 個
# ＝14 個水平手勢（舊版 3 條線 15 個水平手勢，少 1 趟單程）。
FARM_PASSES = {"row12": 4, "row23": 3, "row34": 3, "row45": 5}
FARM_BAND_PX = 700.0
FARM_START_NORTH_PX = 84.0   # 傳送落點（第1排 y≈1458）→ 第1線（y≈1364，第1、2排中間）
FARM_NORTH_PX = 164.0        # 第1線 → 第2線（實走≈184 → y≈1180，第2、3排中間）
FARM_NORTH2_PX = 170.0       # → 第3線（實走≈190 → y≈990，第3、4排中間）
FARM_NORTH3_PX = 167.0       # → 第4線（實走≈187 → y≈803，第4、5排中間）


def _farm_fill_route():
    """四條線的採收路線：先北到第1線，每條線走 FARM_PASSES 指定的單程趟數，方向左右交替。"""
    acts = []
    direction = "R"                      # 進場往西 350 後在西端，第一趟往東
    for key, north in (("row12", FARM_START_NORTH_PX), ("row23", FARM_NORTH_PX),
                       ("row34", FARM_NORTH2_PX), ("row45", FARM_NORTH3_PX)):
        if north:
            acts.append(("N", north))
        for _ in range(FARM_PASSES[key]):
            acts.append((direction, FARM_BAND_PX))
            direction = "L" if direction == "R" else "R"
    return tuple(acts)


_FARM_FILL = _farm_fill_route()
FILL_ROUTE = {"farm": _FARM_FILL, "farm_b": _FARM_FILL}

# ---- 里程模型：距離 → 按住時間（由 SPEED_TABLE 換算） ----
# 同場兩次實測（2026-10-21，run_leg.py village 1 2 --template）：
#   目標 970px / 按住 2809ms → 實走 978px（348px/秒）
#   目標 250px / 按住  847ms → 實走 291px（344px/秒）
# 兩點都落在「≈346px/秒、沒有起步延遲」；更早的「250px 只走 205px」與這兩點不符
# （很可能是那條腿被擋或量測誤差），不採用。
# 若日後短段又出現系統性偏短，先重測再動 STARTUP_MS，不要憑單一筆加補償。
STARTUP_MS = 0

# ---- 搖桿速度表：拖曳長度 → px/秒 ----
# 遊戲機制（使用者 2026-10-21）：第一次按下的點就是搖桿原點，往外拉越遠走越快。
# **2026-10-26 重標**（遊戲內跑速變快，舊表整組失效；舊值見 git 歷史 f92d4ec）。
# 量法：test_drag.py --hold 1200（固定按住、只改拖曳長度）＋ run_leg.py 交叉驗證，
#       每次傳送回小村莊、往北量、往南回；分數 <0.9 或實走≈0（被地形擋）一律不採用。
#   L=85→155px/s（4 筆 152~156）、150→278、250→466（4 筆 463~472）、300→552、
#   400→650、500→721（4 筆 719~729）、700→791、1200→866（5 筆 856~874）、
#   1800→903（3 筆 901~905）
# 平台區（2026-10-26 補測，各 2 筆）：2000→917（919/916）、2100→910（920/900）、
#   2200→920（924/915）、2400→915（910/920）→ 2000 以後都在 910~924，差異在誤差內，
#   天花板 ≈919px/秒。**拖 1800 已達天花板的 98%**，再拉長只是讓手勢橫跨整個螢幕，
#   所以林外取 ENTRY_DRAG=1800；表上 2200/2400 同值 919 是平台，不是量到更高。
# 舊表在 L=500 就夾住（541），但實測拖 1200 仍有 866px/s → 搖桿沒有在 500 飽和，
# 進場段（ENTRY_DRAG）一直是表外值，這次一併納入標定。
# 注意：這是 input swipe（偏移量在按住期間從 0 爬到 L）的平均速度，不是滿舵瞬時速度。
# 速度只跟拖曳長度有關、跟按住時間無關（L=250 在 800/1500/2803ms 都是 341~349px/s）。
# L<85 未標定（沒有任何路線用到），一律夾在 155px/s。
SPEED_TABLE = [(85, 155.0), (150, 278.0), (250, 466.0), (300, 552.0),
               (400, 650.0), (500, 721.0), (700, 791.0), (1200, 866.0),
               (1800, 903.0), (2200, 919.0), (2400, 919.0)]

# ---- 全域速度倍率（給「日後又調速度」用的備援旋鈕，目前 1.0）----
# 上表已經是 2026-10-26 的實測值，正常情況不用動這裡。
# 曲線形狀被改過，所以倍率不等於「整張表等比」：只能在確定形狀沒變時用。
#   實際速度 = 表上速度 × SPEED_SCALE
# 量法（run_leg.py 每段會直接印建議值）：走一段已知 px，實走 ÷ 目標 = k ÷ 目前倍率。
SPEED_SCALE = 1.0


def _table_speed(drag_len: float) -> float:
    """速度表上的值（未套全域倍率）。"""
    if drag_len <= SPEED_TABLE[0][0]:
        return SPEED_TABLE[0][1]
    for (l0, v0), (l1, v1) in zip(SPEED_TABLE, SPEED_TABLE[1:]):
        if drag_len <= l1:
            t = (drag_len - l0) / (l1 - l0)
            return v0 + t * (v1 - v0)
    return SPEED_TABLE[-1][1]


def speed_of(drag_len: float) -> float:
    """拖曳長度 → 目前實際 px/秒（表上速度 × SPEED_SCALE）。"""
    return _table_speed(drag_len) * SPEED_SCALE


# 按住下限。2026-10-21 實測（test_hold.py，固定起點 (720,2600)、拖曳 250px）：
#   500ms→173px、300→112、250→96、200→80、150→51、120→37、100→37、80→24、60→13、40→8、20→0~11
# 也就是**只要拖曳就算移動，沒有「被判成點擊」的門檻**（位移縮到量測解析度內為止）；
# 而且 500ms 會把任何 <173px 的 px 偷偷放大成 173px。下限取 110ms（≈37px）＝
# 讓 110ms 以上都照 px/速度 換算，只有 ≲40px 的段會撞到下限。
MIN_HOLD_MS = 110

# ---- 路線（照順序走；每項是 (方向, px)，("REST",) = 點固定座標休息）----
# 要調走路只改這裡；一段一個方向，距離直接用 px。
# 起始之地＝START_PREFIX + START_ROWS（休息後接小村莊的橫排，只少掉進場北段、第一次換排多 25px）。
# 某一小段漏砍樹時，可在該段加第三個元素覆寫拖曳：(方向, px, 拖曳)，只影響那一段。
# 2026-12-13 使用者同意：小村莊改成「橫排、每排只走一次」（像自由農場A），不再沿同一排來回。
# 數字由舊的鋸齒走法換算（不重新量邊界）：舊路線的水平段落在 y ≈ 950～1400、
# x = -500～+400，所以樹林範圍取寬 900；使用者定案走三排、換排距離平均分散（175 / 175）。
# 2026-12-13 使用者：往東多 50（400 → 450），排長從 900 加到 950，西端才會停在同一條邊。
# 進場北 875 到第 1 排高度，先往東 450 到東端，再每排走一次、換排往北。
# 橫排的三個數字分成常數：東端 450 ＋ 排長 950 ＝ 1400（西端的位置），
# 改一個就要改另一個，西邊才不會少掃或走過頭（tests 有一條把這個關係鎖住）。
VILLAGE_EAST_PX = 450.0      # 傳送後往東到第 1 排東端（2026-12-13 使用者：400 → 450）
VILLAGE_ROW_PX = 950.0       # 每排走多遠（東端多 50，排長也加 50）
VILLAGE_ROW_STEP = 175.0     # 換排距離（2026-12-13 使用者：275 → 150 → 175）
VILLAGE_ROWS = [
    ("R", VILLAGE_EAST_PX),  # 1 往東到第 1 排東端
    ("L", VILLAGE_ROW_PX),   # 2 第 1 排（最低那一排）往西
    ("N", VILLAGE_ROW_STEP), # 3 換排
    ("R", VILLAGE_ROW_PX),   # 4 第 2 排往東
    ("N", VILLAGE_ROW_STEP), # 5 換排
    ("L", VILLAGE_ROW_PX),   # 6 第 3 排往西
]
VILLAGE = [("N", 875.0)] + VILLAGE_ROWS   # 875 往北進林（進場，拖 ENTRY_DRAG）


# 起始之地休息後接同一組橫排，但第 1 排往第 2 排的換排要多走一點，避開小帳篷
# （2026-12-13 使用者現場：只有第一次換排北改成 200，其他每一段都跟小村莊一樣）。
START_TENT_ROW_STEP = 200.0

def _rows_with_first_step(step):
    """複製共享橫排，把**第一個北向換排**換成 step；不靠固定索引，加減段也不會打錯。"""
    rows = list(VILLAGE_ROWS)
    for i, action in enumerate(rows):
        if action[0] == "N":
            rows[i] = ("N", step)
            return rows
    raise ValueError("橫排裡沒有北向換排段，無法套用起始之地的避帳篷距離")

START_ROWS = _rows_with_first_step(START_TENT_ROW_STEP)

# 起始之地只有前 2 段是自己的（北到帳篷 → 休息）。
# 使用者 2026-12-13：「出帳篷就相當於小村莊第一段北出來」→ 休息完不再往西，
# 直接接小村莊的橫排（東 450 就是以東端為起點），只把避帳篷那一段換排改成 200。
# （舊的西 150 + 西 300 已移除：走完西 450 再往東 450 只是回到帳篷，沒到最右邊。）
START_PREFIX = [
    ("N", 450.0),      # 1 往北到帳篷（2026-10-26 由 425 改 450：使用者指定）
    ("REST",),         # 2 點帳篷休息
]


# ---- 島嶼：主區都在冷卻時才輪島嶼；島嶼之間公平輪替 ----
# 使用者 2026-12-26：每個區塊都是去一次、走完整個流程就進入冷卻；
# 冷卻時間沒到就不會再去，直到刷新才輪到它。
# 主區固定優先順序：小村莊 → 起始之地 → 自由農場B → 自由農場A（MAIN_PRIORITY）。
# 島嶼（五座）全部公平輪替：只挑冷卻已結束的島，誰的冷卻最早結束（等最久）誰先去；
# 同時結束（含第一次都沒去過）才照宣告順序（怪物島 A → 冰雪魔像 → 鯊魚 → 鴨子 → 松露）。
# 沒有「補時」或「空檔島」的分別：每座島都有自己的冷卻，冷卻沒到不會排，時間到就進公平輪替。
# 為什麼島嶼不固定順序：主區四站幾乎佔滿時間，島嶼只能吃「主區全冷卻」的空檔；
# 空檔約 295 秒一次，比怪物島A 的 140 秒冷卻長，固定順序會讓怪物島A 每次都排第一，
# 後面的島永遠輪不到（2026-12-26 模擬 30～180 分鐘皆 0 次）。公平輪替後每座島都會走到。
# 鴨子島、松露島 2026-12-26 重新加入排程（冷卻 120／110 秒，使用者提供）；鴨子、松露原本
# 2026-12-03 暫停，現在 ISLANDS_PAUSED 是空的，要再暫停就把島名加進來。
# 路線還空著的島排程器會自動跳過（不會傳送過去發呆）。
ISLANDS = ("monster_a", "ice", "shark", "duck", "truffle")
# 暫停中的島：路線、座標、刷新設定全部保留，但是排程器不會傳送過去。
ISLANDS_PAUSED = ()
ISLAND_ENTRY_LEGS = 2          # 怪物島A／冰雪／鯊魚／松露／鴨子（螺旋）的進場手勢數
ISLAND_ROWS = 5                # 冰雪／鯊魚／松露：5 排橫向（2026-12-26 使用者：少走一排、排距拉大）
ISLAND_SHRINK_PX = 100.0       # 鴨子島仍走螺旋：每個循環的每段距離向內縮 100px
VILLAGE_FIRST_CUT_INTERVAL = 105.0

# 一趟島的實際耗時（傳送 → 下一座傳送）。
# 2026-12-26 橫排實測：6 排（排距 140）時 17.6～18.0s；改成 5 排、排距 175、
#   進場北 140、冰雪拖 270 後重測：冰雪 15.9s、鯊魚 15.4s、松露 14.9s（取約 16 秒；原螺旋約 30 秒）。
# 鴨子島布局不同（傳送落點在西側中段）暫時維持螺旋，仍估約 30 秒、尚未實測。
# 用於 --dry-run、tools/schedule_sim.py 與人工估算；排程判斷只看 REFRESH。
ISLAND_TRIP_SECONDS = 16.0
DUCK_TRIP_SECONDS = 30.0
# 怪物島 A 改成橫排掃描（2026-12-26 使用者實測定案）：
#   進場 2 手勢後走 6 排、每排東 1000 → 西 1000 來回兩趟（怪物血比較厚，單趟會漏），
#   排距 170px，共 19 個手勢（進場 2 ＋ 6×2 ＋ 南 170×5），2026-12-26 實測 43.6 秒。
#   原本的向內四圈螺旋＋反向往外一次是 36 手勢、約 65 秒，已由橫排取代。
MONSTER_TRIP_SECONDS = 43.6

ISLAND_LABEL = {"ice": "冰雪魔像島", "shark": "鯊魚島",
                "duck": "鴨子島", "truffle": "松露島", "monster_a": "怪物島A"}

# 生怪區實測尺寸（東 × 南）。2026-10-29 冰雪魔像島：
#   A 西北、B 東北 = 東 1000；A → D = 南 844。
# 四座島**布局相同、只有傳送落點不同**（使用者 2026-10-26 確認）；鴨子島水平寬度 850。
# 2026-12-26 使用者定案：冰雪／鯊魚／松露改「橫排掃描」（像小村莊、農場、怪物島A），
#   5 排、每排單趟、排距 175px（比打擊範圍約 170px 略大，大概掃過就夠），拖 300（552px/秒）。
#   排長 900 比區塊窄，兩端不硬撞水牆；最後一排停在邊界內側，
#   不會走到區塊以外（不踩到島外碼頭）。
#   傳送落點在**南緣**，先往北 100 進到島內 → 西 500 到西南角 → 5 排由下往上。
# 鴨子島布局比較奇怪（傳送落點在西側中段），2026-12-26 先維持原本的向內螺旋（見 ISLAND_ROUTES）。
ISLAND_ROW_PX = 900.0          # 冰雪／鯊魚／松露每排左右走多遠
ISLAND_ROW_STEP = 175.0        # 排距（往北換排；5 排＝y 140／315／490／665／840，最後一排距北緣 4px）
ISLAND_ENTRY_N = 140.0         # 從南緣傳送落點往北進到島內（2026-12-26 使用者：北 100 → 140 多一些些）
ISLAND_DRAG = 300              # 島內拖曳（552px/秒）
ICE_DRAG = 270                 # 冰雪島走慢一些些（2026-12-26 使用者指定；270 ≈ 500px/秒）
ISLAND_LOOP_H = 850.0          # 鴨子島螺旋：南北向一辺（實測 844 + 6px 保險）

# 怪物島 A（2026-12-26 使用者實測定案）：怪物血比較厚，每排要來回兩趟（單趟會漏）：
#   進場北 550、西 500 → 6 排、每排東 1000 → 西 1000 來回兩趟、排距 170px、南換排，
#   共 19 個手勢，實測 43.6 秒（原螺旋 36 手勢約 65 秒已移除）。
MONSTER_A_ROWS = 6
MONSTER_A_ROW_PX = 170.0     # 排距（6 排涵蓋 0～850px，含最底排）
MONSTER_A_ROW_W = 1000.0     # 每排東西向 1000px（左右是水，走過頭會被夾住）


def _monster_a_row_route():
    """怪物島A：進場北550、西500 → 6 排橫向來回兩趟（每排東1000→西1000），排間南170。"""
    acts = [("N", 550.0, 200), ("L", 500.0, 200)]
    for i in range(MONSTER_A_ROWS):
        acts += [("R", MONSTER_A_ROW_W, 200), ("L", MONSTER_A_ROW_W, 200)]
        if i < MONSTER_A_ROWS - 1:
            acts.append(("S", MONSTER_A_ROW_PX, 200))
    return acts


def _island_row_route(entry, first, row_px, step_px, step_dir, drag=ISLAND_DRAG):
    """進場後 5 排橫向單趟：每排走一次、排間換排（最後一排不換）。

    first＝第一排方向（R／L，之後每排反向）；step_dir＝換排方向（N 由下往上）。
    """
    other = "L" if first == "R" else "R"
    acts = list(entry)
    for i in range(ISLAND_ROWS):
        acts.append((first if i % 2 == 0 else other, row_px, drag))
        if i < ISLAND_ROWS - 1:
            acts.append((step_dir, step_px, drag))
    return acts


def _south_up_entry(drag=ISLAND_DRAG):
    """冰雪／鯊魚／松露的進場：南緣往北 140 進島內、西 500 到西南角。"""
    return [("N", ISLAND_ENTRY_N, drag), ("L", 500.0, drag)]


ISLAND_ROUTES = {
    "monster_a": _monster_a_row_route(),
    "ice": _island_row_route(_south_up_entry(ICE_DRAG), "R", ISLAND_ROW_PX,
                             ISLAND_ROW_STEP, "N", drag=ICE_DRAG),
    "shark": _island_row_route(_south_up_entry(), "R", ISLAND_ROW_PX, ISLAND_ROW_STEP, "N"),
    # 鴨子島：暫時維持向內螺旋（前 2 段進場，後 4 段是外圈；由 island_actions 展開）。
    "duck": [("R", 1000.0, 300), ("N", 250.0, 300),
             ("L", 850.0, 300), ("S", ISLAND_LOOP_H, 300),
             ("R", 850.0, 300), ("N", ISLAND_LOOP_H, 300)],     # 東北角進：西→南→東→北
    "truffle": _island_row_route(_south_up_entry(), "R", ISLAND_ROW_PX, ISLAND_ROW_STEP, "N"),
}

ROUTES = {
    "village": VILLAGE,
    "start": START_PREFIX + START_ROWS,
    "farm_b": [("L", 350.0)],
    "farm": [("L", 350.0)],
    # 自由農場A／B：傳送落點已站在第 5 排上，進場只往西 350 對齊排尾，採作物由 fill_cycle 執行。
    **ISLAND_ROUTES,
}
LABEL = {"village": "小村莊", "start": "起始之地", "farm_b": "自由農場B", "farm": "自由農場A",
         **ISLAND_LABEL}

# ---- 排程：各地區的資源刷新時間（秒）----
# 主區的優先順序寫在下面的 `MAIN_PRIORITY`（不靠這張表的宣告順序）：
#   2026-12-26 使用者：無論如何小村莊＋起始之地優先，再來自由農場B、自由農場A；
#   主區都在冷卻時才輪到島嶼，島嶼之間照「冷卻最早結束（等最久）者先」公平輪替
#   （見 next_stop；使用者同日確認主要目標是每個站點都要走到，不能讓後面的島永遠排不到）。
#   在此之前（2026-12-13）是自由農場A 最重要，只要重生了就先去，
#   但一個區塊一定整條路線走完才換下一個，不會走到一半就傳送。
# 為什麼要這個：以前是「小村莊→起始之地→農場」固定一輪，不管有沒有刷新。
# 以前一輪 98 秒、不管有沒有刷新都走 → **常常白跑一趟**（走過去、什麼都沒有）。
# 改成「只去已經刷新的地區」，空下來的時間拿去打其他場，而不是空跑一趟沒有東西的路線。
# 0 = 隨時可去（沒有刷新限制的地區用）。
REFRESH = {
    "village": 100.0,   # 樹重生（實測約 100 秒）
    "start": 100.0,     # 起始之地與小村莊同一批樹
    "farm": 115.0,      # 自由農場A 作物刷新 1 分 55 秒（使用者 2026-12-10 提供；舊值 240）
    "farm_b": 280.0,    # 自由農場B 作物刷新 4 分 40 秒（使用者 2026-12-26 提供）
    # 島嶼冷卻（怪物島A／冰雪／鯊魚 使用者 2026-12-10 提供；鴨子／松露 2026-12-26 提供）：
    # 冷卻中不排，跟主區同一規則；島嶼之間公平輪替。
    "monster_a": 140.0,  # 2 分 20 秒（一趟約 44 秒）
    "ice": 71.0,         # 1 分 11 秒（一趟約 18 秒）
    "shark": 71.0,       # 1 分 11 秒（一趟約 18 秒）
    "duck": 120.0,       # 2 分鐘（一趟約 30 秒，仍走螺旋；使用者 2026-12-26 提供）
    "truffle": 110.0,    # 1 分 50 秒（一趟約 18 秒；使用者 2026-12-26 提供）
}
# 加新場地時：ROUTES 加路線、LABEL 加名稱、這裡加刷新秒數、MAIN_PRIORITY 加位置，
# 排程器就會自動排進去（漏填 MAIN_PRIORITY 會在 import 時 ValueError）。
MAIN_PRIORITY = ("village", "start", "farm_b", "farm")
MAIN_AREAS = tuple(a for a in REFRESH if a not in ISLANDS)
# 少列或漏列主區 → ValueError，不會默默不排某一區（不想排就加到 ISLANDS_PAUSED 那種地方）。
MAIN_ORDER = tuple(sorted(MAIN_AREAS, key=MAIN_PRIORITY.index))


def _ready_at(area, last):
    """這區下一次可以去的時刻。沒去過 → -inf（永遠最優先）。"""
    return last.get(area, float("-inf")) + REFRESH[area]


def islands_active():
    """排程器真正會去的島：有路線（ROUTES）而且沒被暫停（ISLANDS_PAUSED）。"""
    return tuple(a for a in ISLANDS if ROUTES.get(a) and a not in ISLANDS_PAUSED)


def schedule_order():
    """全部站點的宣告順序（主區固定優先 + 沒暫停、有路線的島）。島嶼之間只是同分時的順序。"""
    return MAIN_ORDER + islands_active()


ISLAND_RING_MARK = "RING"      # 一圈結束的標記（island_actions → run_island）


def island_actions(area, max_loops=4):
    """鴨子島用的向內螺旋：進場一次，然後四段外圈循環、每兩段各縮 100px。"""
    route = ROUTES[area]
    yield from route[:ISLAND_ENTRY_LEGS]
    loop = [route_act(act) for act in route[ISLAND_ENTRY_LEGS:]]
    loop_size = len(loop)
    for i in range((max_loops or 10 ** 6) * loop_size):
        direction, base_px, override = loop[i % loop_size]
        next_px = base_px - ISLAND_SHRINK_PX * (i // 2)
        if next_px <= 0:
            return
        yield (direction, next_px, override)
        if i % loop_size == loop_size - 1:
            yield (ISLAND_RING_MARK,)


def island_dwell_elapsed(start):
    """Return real elapsed island dwell; ``start`` comes from perf_counter."""
    return time.perf_counter() - start


def _teleport_cooldown_margin():
    return TELEPORT_COOLDOWN_MARGIN_BY_SOURCE.get(_last_teleport_area, 0.0)


def _teleport_cooldown_wait(now=None):
    """Seconds until a tap is safe, including the source route's margin."""
    if not _last_teleport:
        return 0.0
    now = time.time() if now is None else now
    return max(0.0, TELEPORT_COOLDOWN + _teleport_cooldown_margin()
               - (now - _last_teleport))


def primary_cycle_limit(cycles):
    """--cycles counts the primary areas, never island stations."""
    return None if cycles is None else cycles * len(MAIN_ORDER)


def next_stop(now, last, village_first_cut=None):
    """排程器：回傳 (地區, 還要等幾秒)。等 0 表示現在就可以去。

    兩層：
    1. **主區**（小村莊、起始之地、自由農場B、自由農場A）照 `MAIN_ORDER` 固定優先，
       只挑刷新時間已到（冷卻結束）的，挑第一個。
    2. 主區全都在冷卻 → 從冷卻已結束的**島嶼**（五座，含鴨子島、松露島）裡挑「冷卻最早結束
       （等最久）」的那座；同時結束（含第一次都沒去過）才照 `schedule_order()` 的宣告順序。
       島嶼不固定順序，否則主區空窗約 295 秒一次、比怪物島A 冷卻 140 秒長，
       排在前面的島每次都會被選走，後面的島永遠輪不到。
    全部站點都在冷卻 → 回傳最快好的那個＋要等多久。
    每個站點去一次、走完整個流程就進入冷卻（REFRESH），冷卻中不會再去。

    village_first_cut：小村莊第一刀時間，未滿 105 秒前不排小村莊。
    last[area] = 上一次「開始採集」的時刻；沒去過視為 -inf（第一次照宣告順序補齊）。
    """
    order = schedule_order()
    ready_at = {}
    for a in order:
        t = _ready_at(a, last)
        if a == "village" and village_first_cut is not None:
            t = max(t, village_first_cut + VILLAGE_FIRST_CUT_INTERVAL)
        ready_at[a] = t
    for a in MAIN_ORDER:
        if ready_at[a] <= now:
            return a, 0.0
    islands_ready = [a for a in islands_active() if ready_at[a] <= now]
    if islands_ready:
        return min(islands_ready, key=lambda a: (ready_at[a], order.index(a))), 0.0
    soonest = min(order, key=lambda a: ready_at[a])
    return soonest, max(0.0, ready_at[soonest] - now)


# 起始之地後段＝小村莊的橫排走法（START_ROWS）→ 停頓點直接沿用。
# 段號要平移 len(START_PREFIX)-1：起始之地第 4 段＝小村莊第 3 段（第 1 排走完）…
# 用平移而不是寫死數字，日後前段再增減段落時對應關係會自動跟上。
def _start_settle(village_settle):
    """把小村莊橫排段（第 3 段起）的停頓設定平移到起始之地的對應段號。"""
    shift = len(START_PREFIX) - 1
    return {n + shift: s for n, s in village_settle.items() if n >= 3}


SETTLE_LEGS["start"] = _start_settle(SETTLE_LEGS["village"])

# 每區從第幾段開始是共用的小村莊橫排（拖 VILLAGE_DRAG）；前面的段是進場或休息。
# 用「第幾段開始」描述，不在 route_drag 裡分區域寫死：前段增減時只改這裡。
ROW_START = {"village": len(VILLAGE) - len(VILLAGE_ROWS) + 1,
             "start": len(START_PREFIX) + 1}


def route_act(act):
    """路線項目正規化 → (方向, px, 拖曳覆寫或 None)。

    路線可以寫成兩種形式：
        ("N", 1000.0)            用該區預設拖曳（route_drag 的公式決定）
        ("N", 1000.0, 150)       這一段強制用拖 150（其餘不動）
    覆寫的用途：**只有某一小段漏砍時，只放慢那一段**，不要為了兩棵樹把整區變慢。
    """
    if act[0] == "REST":
        return "REST", 0.0, None
    if len(act) >= 3:
        return act[0], float(act[1]), float(act[2])
    return act[0], float(act[1]), None


def route_drag(area, leg_number):
    """這一段用多長的拖曳。優先序：單段覆寫 > 該區規則。"""
    d, _, override = route_act(ROUTES[area][leg_number - 1])
    if override is not None:
        return override
    if area in FILL_ROUTE and leg_number not in ENTRY_LEGS[area]:
        return FARM_DRAG
    if leg_number >= ROW_START.get(area, float("inf")):
        return VILLAGE_DRAG
    if leg_number in ENTRY_LEGS[area]:
        return ENTRY_WEST_DRAG if d == "L" else ENTRY_DRAG
    return FOREST_DRAG


def route_settle(area, leg_number):
    """這一段走完原地停多久（秒）。0＝不停。

    停頓＝留在同一棵樹的攻擊範圍內把最後一兩刀補完，是修漏砍最划算的槓桿
    （不動速度、不位移終點）。只有 SETTLE_LEGS 列出的段才停，其餘用 SETTLE。
    """
    return SETTLE_LEGS.get(area, {}).get(leg_number, SETTLE)

# 按住時間校正（2026-10-22 多場實測，固定起點、同方向來回各 5 次）
#   - 同一場內大致成比例；但**同一條腿跨場次差 3.5%**（800px：771 vs 835）＝每場速度不同，
#     這是「每次走出來不太一樣」的主因，靜態係數消不掉（隨機抖動只有 0~9px/段）。
#   - 靜態平均：名目 400px 實走 394（-1.5%）、800px→780（-2.5%）、150~250px→+1~2%。
#     **刻意不加靜態補正**：平均偏差只有 1.5%，補了在快場次反而多走 3%（實測 400 指令→416）。
#   - 已試過「每場探針校正」：南向量測被牛動畫干擾（1800ms 量成 -122px）→ 不可行，不要重做。



def shot():
    return vision.normalize_brightness(adb.screencap())


def hold_ms(px: float, drag_len: float = None) -> int:
    """要走 px 要按住幾毫秒（速度由拖曳長度決定）。"""
    v = speed_of(DRAG_LEN if drag_len is None else drag_len)
    return int(max(MIN_HOLD_MS, px / v * 1000 + STARTUP_MS))



def step(img, d, px=None, drag_len=None, settle=None):
    """一步 = 一次拖曳；距離由按住時間決定（px 預設 STEP_PX）。"""
    px = STEP_PX if px is None else float(px)
    L = DRAG_LEN if drag_len is None else drag_len
    vx, vy = DIRS[d]
    hold = hold_ms(px, L)
    a = math.atan2(vy, vx)
    adb.swipe(DRAG[0], DRAG[1],
              int(DRAG[0] + math.cos(a) * L),
              int(DRAG[1] + math.sin(a) * L), hold)
    pause = SETTLE if settle is None else settle
    if pause:
        time.sleep(pause)
    if not MEASURE:
        return 0.0, 0.0, None, None
    cur = shot()
    if MEASURE_TEMPLATE:                        # 只信範本（舊行為，重複性地形會鎖錯位置）
        sh = vision.shift_by_template(img, cur, threshold=0.6)
        return (sh[0], sh[1], cur, (sh[2], "template")) if sh else (0.0, 0.0, cur, None)
    # 預設：範本＋相位相關交叉驗證（只見 pkauto/measure.py），回傳仍用「畫面位移」的正負號
    m = measure.world_shift(img, cur)           # (角色dx, 角色dy, 分數, 來源)
    if m:
        return -m[0], -m[1], cur, (m[2], m[3])
    return 0.0, 0.0, cur, None


def teleport(area, rec):
    """固定傳送流程；不送 HEART tap 直到來源冷卻安全。"""
    global _last_teleport, _last_teleport_area
    wait = _teleport_cooldown_wait()
    if wait:
        rec({"note": f"等傳送石冷卻 {wait:.1f}s"})
        time.sleep(wait)
    adb.tap(*HEART)
    time.sleep(TELEPORT_WAIT)
    adb.swipe(*MENU_SCROLL_FROM, *MENU_SCROLL_TO, MENU_SCROLL_MS)
    time.sleep(TELEPORT_WAIT)
    adb.tap(*TILE[area])
    _last_teleport = time.time()
    _last_teleport_area = area
    time.sleep(TELEPORT_WAIT)
    rec({"note": f"傳送 {area}", "big": True,
         "show": f"[{LABEL[area]}] 傳送完成"})


REST_WAIT = 3.0          # 點擊休息後等動畫（2026-10-23 由 3.2 改 2 秒；2026-12-26 改回 4 秒；2026-12-27 使用者改 3 秒）
TELEPORT_WAIT = 0.3      # 傳送過程中每個手勢之後等畫面反應（2026-10-26 由 0.5 改 0.3）
# 這三個 0.3 秒是「選單還沒收起來、下一步手勢就打在那個選單上」的保險。
# 出事的話整趟都會歪掉，所以要再往下砍之前，先確認實機連走 20 站都沒失手。


def rest(rec, img, label):
    adb.tap(*REST_TAP)
    time.sleep(REST_WAIT)
    rec({"note": f"{label} 休息（點固定座標）"})
    adb.tap(*MAGNET_TAP)
    rec({"note": f"{label} 磁鐵（點固定座標）"})
    return shot() if MEASURE else img      # 不量位移就不截圖（省 0.76s）


def leg(img, d, px, rec, label, drag_len=None, settle=None):
    """一個路線動作只送一次拖曳，不限制時長、不自動拆段。"""
    if px <= 0:
        return img
    L = DRAG_LEN if drag_len is None else drag_len
    tx, ty, img, measured = step(img, d, px, L, settle)
    note = f"{label} {NAMES[d]} {px:.0f}px（拖 {L:.0f}px）"
    if MEASURE:
        result = {"note": note, "shift": [round(tx), round(ty)],
                  "目標": [round(px * DIRS[d][0]), round(px * DIRS[d][1])]}
        if measured is not None:
            result["score"], result["source"] = measured
        rec(result)
    else:
        rec({"note": note})
    return img


def fill_cycle(area, rec, img):
    """照 FILL_ROUTE 走一次採收路線（自由農場A／B 共用：四條橫線、下排正常趟數、上排遞減）。"""
    for d, px in FILL_ROUTE[area]:
        img = leg(img, d, px, rec, f"{LABEL[area]}採收",
                  drag_len=FARM_DRAG, settle=0)
    return img


# ---- 珍珠（小村莊）：純插拔，冷卻 10 分鐘 ----
# 2026-10-26 使用者實測：從傳送落點往西 1080 → 點 (721,1839) → 往東 1080
# **會精準回到落點**，所以不影響後面的路線，可以插在村莊流程最前面。
# 點擊座標和小屋休息同一個（REST_TAP）；冷卻中點下去不會有反應（跟黃金樹一樣）。
PEARL_WEST = 1080.0        # 往西走多遠（東西向拖曳上限 720px，1080 是分段走的距離，不是拖曳長度）
# 2026-12-27 實測（--pearl-only 連跑 3 次）：去程往西 1080 實際被地形擋在約 950px（拿得到珍珠），
# 回程若也走 1080 會往東多走 124～141px（落在原位東側）。回程改成 950 補回被擋掉的距離。
PEARL_EAST = 950.0         # 回程往東（比去程少 130px，抵銷去程被擋住的距離才會回到原位）
PEARL_DRAG = 720           # 珍珠去回程用最快（東/西向的拖曳硬上限就是 720 → 794px/秒）
# 珍珠只是去拿東西、不需要邊走邊砍，所以不必跟林內一樣慢；
# 1080px 用 720（794px/秒）只要 1.4 秒，用林內的 150（278px/秒）要 3.9 秒。
PEARL_COOLDOWN = 600.0     # 冷卻 10 分鐘
PEARL_WAIT = 0.3           # 點珍珠後等拿取動畫（2026-10-26 由 REST_WAIT 的 2.0 改成 0.3）
# 和帳篷休息分開：休息要等角色躺完（2 秒），珍珠只是點一下就拿走，不用跟著等那麼久。
PEARL_TOLERANCE = 20.0     # --pearl-only 回歸驗證：出發點與回程點允許差幾 px 算「回到原位」
_pearl_at = 0.0            # 上次拿到珍珠的時刻（0＝還沒拿過，第一輪一定去）


def pearl(rec, img, force=False):
    """往西 1080 → 點珍珠 → 往東 1080 回原位。冷卻沒到就跳過、什麼都不做。

    用「距離上次拿到超過冷卻」判斷，不用「每 N 輪」：
    輪次長度會隨路線/速度變動，用輪數會在調整路線後失準。
    force=True 則忽略冷卻（--pearl-only 專用：測試落點時要能連續跑）。
    """
    global _pearl_at
    if not force and _pearl_at and time.time() - _pearl_at < PEARL_COOLDOWN:
        return img
    img = leg(img, "L", PEARL_WEST, rec, "珍珠去程", drag_len=PEARL_DRAG, settle=0)
    adb.tap(*REST_TAP)
    time.sleep(PEARL_WAIT)                   # 等拿取動畫
    img = leg(img, "R", PEARL_EAST, rec, "珍珠回程", drag_len=PEARL_DRAG, settle=0)
    _pearl_at = time.time()
    rec({"note": "拿珍珠", "big": True, "show": "拿珍珠（冷卻 10 分鐘）"})
    return img


def run_area(area, rec, no_pearl=False):
    """Teleport and complete one primary area without checking mid-gesture."""
    teleport(area, rec)
    rec({"note": f"[{LABEL[area]}] 開始採集", "big": True})
    img = shot() if MEASURE else None
    if area == "village" and not no_pearl:
        img = pearl(rec, img)
    first_cut = None
    for i, act in enumerate(ROUTES[area], 1):
        if area == "village" and i == 2:
            # The interval starts immediately before village movement #2,
            # the first harvesting gesture; movement #1 is unrelated travel.
            first_cut = time.time()
        if act[0] == "REST":
            img = rest(rec, img, LABEL[area])
        else:
            d, px, _ = route_act(act)
            img = leg(img, d, px, rec, LABEL[area],
                      drag_len=route_drag(area, i),
                      settle=route_settle(area, i))
    if area in FILL_ROUTE:
        img = fill_cycle(area, rec, img)
    return first_cut, img


def run_island(area, rec):
    """傳送到島嶼，把這一趟的路線完整走完（走完即進入冷卻）。

    怪物島A 6 排來回兩趟（19 手勢、拖 200）；冰雪／鯊魚／松露由南往北 5 排單趟
    （11 手勢、拖 300）；鴨子島布局不同，維持向內螺旋（`island_actions`，20 手勢、拖 300）。
    不中途切斷，下一站由 `next_stop` 決定。
    """
    teleport(area, rec)
    rec({"note": f"[{LABEL[area]}] 開始採集", "big": True})
    img = shot() if MEASURE else None
    island_started = time.perf_counter()
    gesture = 0
    loop_count = 0
    actions = (island_actions(area, max_loops=None) if area == "duck"
               else ROUTES[area])
    for act in actions:
        if act[0] == ISLAND_RING_MARK:
            loop_count += 1
            continue
        d, px, override = route_act(act)
        drag = override if override is not None else ISLAND_DRAG
        img = leg(img, d, px, rec, f"{LABEL[area]}採集",
                  drag_len=drag, settle=0)
        gesture += 1
        dwell = island_dwell_elapsed(island_started)
        if area == "duck":
            loop_now = loop_count
        elif area == "monster_a":
            # 怪物島A：每排兩趟（東、西）＋南換排，3 手勢一排
            loop_now = 0 if gesture <= ISLAND_ENTRY_LEGS else min(
                MONSTER_A_ROWS, (gesture - ISLAND_ENTRY_LEGS + 2) // 3)
        else:
            # 冰雪／鯊魚／松露：每排單趟＋換排，2 手勢一排（最後一排只有 1 手勢）
            loop_now = 0 if gesture <= ISLAND_ENTRY_LEGS else min(
                ISLAND_ROWS, (gesture - ISLAND_ENTRY_LEGS + 1) // 2)
        rec({"note": f"{LABEL[area]}島停留 {dwell:.1f}s，第{gesture}個手勢",
             "island": area, "dwell_s": round(dwell, 3),
             "gesture": gesture, "circle": loop_now, "loop": loop_now})
    return img


def main():
    global MEASURE, VERBOSE, SPEED_SCALE
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=None,
                    help="執行分鐘數（預設無限循環，按 Ctrl+C 停止）")
    ap.add_argument("--cycles", type=int, default=None,
                    help="跑幾輪就停（預設不限；--cycles 1 ＝每個主區各採一次後結束）")
    ap.add_argument("--wait", type=float, default=0,
                    help="每輪之間額外等幾秒（預設 0：靠林內慢走控制週期）")
    ap.add_argument("--verbose", action="store_true",
                    help="console 也印每一段（預設只印輪次、傳送、休息與錯誤）")

    ap.add_argument("--no-pearl", action="store_true",
                    help="不拿珍珠（預設每超過 10 分鐘冷卻就去拿一次）")
    ap.add_argument("--pearl-only", action="store_true",
                    help="只走珍珠路線：傳送到小村莊 → 西 → 點珍珠 → 東 → 結束（忽略冷卻，測落點用）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--measure", action="store_true",
                    help="每段量實際位移（每段多花約 0.8 秒截圖；調 px 時用）")
    ap.add_argument("--speed-scale", type=float, default=None,
                    help="全域速度倍率（遊戲改跑速後用；見 SPEED_SCALE 註解）")
    args = ap.parse_args()
    MEASURE = args.measure
    VERBOSE = args.verbose

    if args.speed_scale is not None:
        if args.speed_scale <= 0:
            ap.error("--speed-scale 必須大於 0")
        SPEED_SCALE = args.speed_scale

    if args.dry_run:
        print(f"速度倍率 {SPEED_SCALE:g}（速度表 2026-10-26 重標；1.0 = 表值即實際值）")
        print(f"進場北走：拖 {ENTRY_DRAG}px；西走：拖 {ENTRY_WEST_DRAG}px；"
              f"林內：拖 {FOREST_DRAG}px → {speed_of(FOREST_DRAG):.1f}px/秒")
        for area in ROUTES:
            print(f"\n[{LABEL[area]}] 傳送落點 {TILE[area]}")
            if not ROUTES[area]:
                print("  （路線還沒填 → 排程器會跳過這個島，不會傳送過去發呆）")
                continue
            for i, act in enumerate(ROUTES[area], 1):
                if act[0] == "REST":
                    print(f"  {i}. 休息（點 {REST_TAP}，等 {REST_WAIT}s）→ 點磁鐵 {MAGNET_TAP}")
                    continue
                d, px, override = route_act(act)
                drag = route_drag(area, i)
                tag = f"（單段覆寫 {override:g}）" if override is not None else ""
                s_ = route_settle(area, i)
                dwell = f"／停 {s_:g}s" if s_ else ""
                print(f"  {i}. {NAMES[d]} {px:.0f}px → 拖 {drag:g}px／按住 {hold_ms(px, drag)}ms{tag}{dwell}")
            if area in FILL_ROUTE:
                print(f"  正式採收（拖 {FARM_DRAG:g}px，不含進場）："
                      + " → ".join(f"{NAMES[d]} {px:.0f}" for d, px in FILL_ROUTE[area]))
        print(f"珍珠：往西 {PEARL_WEST:.0f} → 點 {REST_TAP}（等 {PEARL_WAIT:g}s）→ 往東 {PEARL_EAST:.0f}"
              f"（拖 {PEARL_DRAG}px → {speed_of(PEARL_DRAG):.1f}px/秒，"
              f"冷卻 {PEARL_COOLDOWN/60:.0f} 分鐘；第一輪一定拿）")
        if args.pearl_only:
            print("※ --pearl-only：只傳送到小村莊走珍珠，忽略冷卻，不走任何採集路段")
            return
        print("\n排程（主區固定優先；主區都在冷卻才輪島嶼，島嶼之間冷卻最早結束者先）：")
        print(f"  主區優先順序：{' → '.join(LABEL[a] for a in MAIN_ORDER)}")
        print(f"  島嶼：{' → '.join(LABEL[a] for a in islands_active())}"
              "（第一次照此順序；之後誰冷卻最早結束誰先去，同時結束才照此順序）")
        print("  每個區塊整條路線走完才換下一個（不會走到一半就傳送），走完就進入冷卻")
        for a in REFRESH:
            r = REFRESH[a]
            mark = ""
            if a in ISLANDS:
                if a in ISLANDS_PAUSED:
                    mark = "　← 暫停中（不會去）"
                elif not ROUTES.get(a):
                    mark = "　← 路線待填（跳過）"
            print(f"  {LABEL[a]:8s} 刷新 {r:5.0f}s"
                  + ("（隨時可去）" if r <= 0 else "") + mark)
        print(f"  {'珍珠':8s} 冷卻 {PEARL_COOLDOWN:5.0f}s（附掛在小村莊，不會單獨跑一趟）")
        if ISLANDS_PAUSED:
            print(f"  暫停中：{'、'.join(ISLAND_LABEL[a] for a in ISLANDS_PAUSED)}"
                  f"（路線保留，排程器不會傳送過去）")
        print(f"  全部都在冷卻 → 等最快好的那一個（不空跑）；"
              f"一趟：一般島約 {ISLAND_TRIP_SECONDS:g}s、怪物島A約 {MONSTER_TRIP_SECONDS:g}s")
        print(f"　固定座標：愛心{HEART} 休息{REST_TAP}")
        return

    run = Path("captures") / time.strftime("fixed_%Y%m%d_%H%M%S")
    run.mkdir(parents=True, exist_ok=True)
    log = (run / "log.jsonl").open("w", encoding="utf-8")

    def rec(o):
        o["t"] = time.strftime("%H:%M:%S")
        log.write(json.dumps(o, ensure_ascii=False) + "\n")
        log.flush()
        if VERBOSE or o.get("big"):
            print(o.get("show") or o["note"], flush=True)

    rec({"note": "開始", "big": True, "wait": args.wait, "分鐘": args.minutes,
         "show": "開始（" + ("無限" if args.minutes is None else f"{args.minutes:g} 分鐘") + "）"})
    t0 = time.time()
    deadline = float("inf") if args.minutes is None else t0 + args.minutes * 60

    if args.pearl_only:
        # 只走珍珠：傳送到小村莊落點 → 西 → 點珍珠 → 東 → 結束。
        # 忽略冷卻（測試落點時要能連續跑），不走任何採集路段。
        # **回歸驗證**：去程/回程各 1080px 太長（> 螢幕寬），逐段量位移一定量不到；
        # 所以改成「出發前拍一張、回來再拍一張」直接比對，位移 ≈0 就代表精準回到落點。
        rec({"note": "珍珠單走（忽略冷卻）", "big": True, "show": "珍珠單走（忽略冷卻）"})
        try:
            teleport("village", rec)
            before = shot()
            pearl(rec, before, force=True)
            # 只拍一張容易被動畫（落葉、水波、動物、獎勵提示）干擾而量不到，
            # 所以最多重拍 3 次、取分數最高的那張；分數 <0.9 的結果一律不採信。
            m = None
            for _ in range(3):
                m2 = measure.world_shift(before, shot())
                if m2 and (m is None or m2[2] > m[2]):
                    m = m2
                if m and m[2] >= 0.9:
                    break
            if m is None:
                rec({"note": "落點回歸：量不到", "big": True, "show": "落點回歸：量不到（換幀差異太大）"})
            else:
                dx, dy, score, src = m
                off = math.hypot(dx, dy)
                if score < 0.9:
                    verdict = f"不可信（分數 {score:.2f} 太低）"
                elif off <= PEARL_TOLERANCE:
                    verdict = "回到原位"
                else:
                    verdict = f"偏 {off:.0f}px"
                rec({"note": f"落點回歸：位移 ({dx:+.0f},{dy:+.0f})px 分數 {score:.2f}（{src}）→ {verdict}",
                     "big": True,
                     "show": f"落點回歸：位移 ({dx:+.0f},{dy:+.0f})px 分數 {score:.2f}（{src}）→ {verdict}"})
        except KeyboardInterrupt:
            rec({"note": "使用者停止（Ctrl+C）", "big": True, "show": "使用者停止（Ctrl+C）"})
        finally:
            rec({"note": "收工", "big": True, "show": "收工（珍珠單走）"})
            log.close()
        return

    # --cycles counts only the primary village/start/farm_b/farm stations.
    step_limit = primary_cycle_limit(args.cycles)
    last_visit = {}          # area → 上一次開始採集的時刻
    steps = 0
    last_first_cut = None

    try:
        while time.time() < deadline and (step_limit is None or steps < step_limit):
            now = time.time()
            area, wait = next_stop(now, last_visit, last_first_cut)
            if wait > 0:
                # 所有站點都在冷卻 → 等最快好的那一個，不空跑。
                rec({"note": f"{LABEL[area]} 還沒刷新，等 {wait:.0f}s", "big": True,
                     "show": f"等 {LABEL[area]} 刷新 {wait:.0f}s"})
                end = min(now + wait, deadline)
                while time.time() < end:
                    time.sleep(min(2, end - time.time()))
                continue

            last_visit[area] = time.time()          # 以「開始採集」為冷卻起點（保守）
            if area in ISLANDS:
                rec({"note": f"=== 島嶼：{LABEL[area]} ({time.strftime('%H:%M')}) ===",
                     "big": True, "show": f"=== 島嶼：{LABEL[area]} ==="})
                run_island(area, rec)
                continue

            steps += 1
            rec({"note": f"=== 第 {steps} 站：{LABEL[area]} ({time.strftime('%H:%M')}) ===",
                 "big": True, "show": f"=== 第 {steps} 站：{LABEL[area]} ==="})

            first_cut, _ = run_area(area, rec, args.no_pearl)
            if first_cut is not None:
                last_first_cut = first_cut

            if args.wait:
                time.sleep(args.wait)

    except KeyboardInterrupt:
        rec({"note": "使用者停止（Ctrl+C）", "big": True, "show": "使用者停止（Ctrl+C）"})
    except Exception as exc:
        # 例外會讓程序結束，而 finally 一定會寫「收工」→ 事後只看得到「收工」＋
        # 只印在 console 的 traceback（2026-11-23 那次中斷就是這樣查不到原因）。
        # 這裡把原因寫進 log 再往外拋，行為（中止）不變。
        rec({"note": f"中止：{type(exc).__name__}: {exc}", "big": True,
             "show": f"中止：{type(exc).__name__}: {exc}"})
        raise
    finally:
        rec({"note": "收工", "big": True, "show": f"收工（完成 {steps} 站）",
             "站數": steps, "小時": round((time.time() - t0) / 3600, 2)})
        log.close()


if __name__ == "__main__":
    main()
