# Pickaxe King Auto

自動化《Pickaxe King Island》（Android `com.rogueuniongames.pickaxekingisland`）的素材採集。

**作法是純機械化固定流程**：不偵測畫面、不判斷該砍哪棵樹、不做任何驗證或重試。
固定座標傳送、固定 px 路線走路，走過去遊戲就會自動揮鎬。

## 現況（2026-10-26 改成排程器）

- **不再走「固定一輪三區」**，改成**只去已經刷新的地區**（`REFRESH`）：
  小村莊／起始之地 100 秒（樹重生）、自由農場A 240 秒（作物 4 分鐘）。
  以前固定一輪 98 秒、農場卻要 240 秒才刷新 → 每 2.4 趟就有 1.4 趟白跑。
- 三區都在刷新中就**等到最快好的那一個**（log 會印「等 小村莊 刷新 17s」），
  空下來的時間是留給其他場地的，不是拿去空跑。
- 實測一趟：小村莊 18s（含珍珠 6s → 25s）、起始之地 21s、自由農場A 40s（6 組補時）。
- 模擬 30 分鐘：小村莊 15 次、起始之地 15 次、農場 8 次、珍珠 3 次 → **62% 在做事、37% 空檔**。
  空檔就是還能塞幾個場的額度（`tools/schedule_sim.py`）。
- **傳送石冷卻 12 秒**（使用者確認）：冷卻中再點不會傳送，選單會留在畫面上，
  之後的手勢就打在那個選單上。程式已在 `teleport()` 加保護，間隔不足會先等。
- 珍珠附掛在小村莊（不單獨跑一趟），冷卻 600 秒，去回都用最快拖 720（794px/秒）。
  實測來回後偏移 4～12px，等於精準回到傳送落點。
- 小村莊第 2 個移動動作（北 1000 後的西 150）是刷新排程的第一刀基準；主區依序處理小村莊、起始之地，
  農場只有在 240 秒刷新後才回去，北 600／西 350 進場後，固定執行 4 組東 700 → 西 700 採收循環（FILL_PAIRS=4，總共四組，不是額外組數），不因村莊樹到期中斷；之後用剩餘時間補島到基準後 105 秒。
- 補島**固定順序、不抽選**：冰雪魔像 → 鯊魚 → 怪物島A（鴨子、松露 2026-12-03 起暫停，見下），排除剛離開的那座。
  不看重生時間（那是大約值，見「遊戲事實」）。
  **同一個補空檔窗口內每座島只去一次**（逛完就回主區等樹）：外圈放大後一趟約 18 秒，
  三趟約 54 秒，而島上重生要 100 秒以上，所以再繞回去等於走同一塊空地、收益接近 0。
- **2026-12-03：鴨子島、松露島先暫停**（使用者指示「四島只剩冰雪魔像跟鯊魚」）。暫停寫在
  `ISLANDS_PAUSED`，路線、座標、刷新設定全部保留，只是排程器不會傳送過去；`--dry-run` 會列出「暫停中」。
  要恢復就把該島從 `ISLANDS_PAUSED` 拿掉，不用改路線或座標，也不用動 `ISLANDS` 的順序。
  前兩段進場只走一次，後四段是一個**生怪區滿版的外圈**（實測 1000×844；2026-10-30 實走定案：東/西 1000、南/北 850）。
- 之後是**四段螺旋向內掃描**：方向照 南→東→北→西 循環，每兩段各縮 `ISLAND_SHRINK_PX = 100px`
  （`px = base - 100 × (i // 2)`）。以冰雪島（西北角進）為例：
  ```
  第 1 圈：南 850、東 1000、北 750、西 900
  第 2 圈：南 650、東 800、北 550、西 700
  第 3 圈：南 450、東 600、北 350、西 500
  ```
  為什麼不是「閉合圈每圈縮 10%」——閉合的 4 段矩形一定回到自己出發的角落，
  只縮短四段會貼著原本兩條邊重走（第 2 圈約 1674px 白走）。螺旋不閉合，
  缺口由「上一段少走 100」自然產生，每段都是沒走過的地，也不用多送「往內挪」的手勢。
  前兩段一定會撞牆（南是柵欄、東是水），牆會把位置夾回來，所以螺旋被牆釘住不會累積偏移。
- 每次進島後以 `perf_counter` 計實際停留，至少 12 秒（從傳送載入等待結束起算）；到循環邊界滿 12 秒時：期限已到就結束補島（傳送石冷卻由 `teleport()` 自己等），尚未到期就換下一座沒去過的島。滿版外圈**兩圈**就達到最低停留，可提前換島；未滿 12 秒則繼續當前島的下一圈，不開愛心／選單、不原地睡眠。可去的島都逛過就結束補島回主區，不會原地重複繞。
- 不設剩餘 25 秒或其他進島門檻：即使只剩幾秒，只要還有沒去過的島就換島（新的島是空手可採的），新島仍須待滿 12 秒並走完整圈。補島本身不傳回村，由主流程 `run_area()` 負責唯一一次村莊傳送；傳送冷卻從目的地點擊完成起算，不從點愛心起算。
- `--minutes` 到期不開始下一站；若正在補島，先完成當前圈、最低停留與冷卻，再停止，不額外傳回村。主區仍完成已開始的完整流程。

## 怪物島 A（2026-11-14）

- 補空檔正向順序：冰雪魔像 → 鯊魚 → 怪物島 A（鴨子、松露暫停中）；下一窗口反向，同一窗口每島一次。
- 怪物島 A 傳送點 `(350, 793)`；獨立路線為北 550、西 500，進場與島內拖曳皆為 200。走完四圈向內螺旋後，再沿反方向固定路線往外走一次，共 36 個手勢。
- 北 550 進場、拖曳 200 的向內／向外完整路線已實機試跑；一次共 36 個手勢，最近一次純路線約 60.9 秒。
- `data/monster_a_trial.json` 是先前單段驗收快照，不是正式路線來源；正式設定以 `cycle_fixed.py` 為準。

## 排程怎麼運作

```
REFRESH = {"village": 100, "start": 100, "farm": 240,
           "ice": 0, "shark": 0, "duck": 0, "truffle": 0}   # 秒；島嶼 0＝不設門檻
```

每一步由 `next_stop(now, last, village_first_cut)` 決定去哪；小村莊的第一刀時間是新一輪的權威基準：

1. 只挑**已經刷新**的地區（`now >= 上次開始採集 + REFRESH`）。
2. 多個都好 → 挑**超過自己週期比例最大**的那個（用比例而非絕對秒數，
   否則一趟走得比刷新還久的地區會永遠最超時、把其他區餓死）。
3. 第一刀基準未滿 105 秒時，小村莊不會提前回去；主區都不能去時，主迴圈會用島嶼填空，沒有可安全進入的島就實際睡眠，不 busy-loop。

**補空檔的調配怎麼算**（2026-10-29 由 6 小時執行紀錄統計）：

| 單位 | 實測耗時 |
| --- | --- |
| 一趟島（傳送 → 下一座傳送） | 舊外圈（800×400 級）13.6～15.2s；滿版外圈約 18s（待實機驗證） |
| 島上一圈（滿版 1000×850） | 約 7.3s（3700px ÷ 552px/秒 + 手勢開銷） |
| 小村莊一站 | 18.5s |
| 起始之地一站 | 20.2s |
| 自由農場A 一站 | 40.4s |

所以一個 105 秒窗口扣掉主區跑掉的時間，**剩下多少就塞幾趟島**，但上限是「可去的島各一趟」（現在三座）：
三趟約 54 秒，再繞回第一座時它還沒重生（約 108 秒），等於白走。
逛完就回主區等樹，不會為了把時間填滿而重複繞同一座島。
若某個窗口很短（例如農場剛好插進來，只剩 30 秒），就只跑一趟。

**加新場地**：`ROUTES` 加路線、`LABEL` 加名稱、`REFRESH` 加刷新秒數，排程器自動排進去。
`tests/test_schedule.py` 會擋下「加了路線卻忘了登記刷新時間」的情況。

`--cycles N` 只計小村莊／起始之地／自由農場A（`--cycles 1` ＝三個主區各一次）；島嶼補空檔不增加站數。

## 舊版固定流程（約 112 秒，2026-10-23 以前；保留供對照）

```
1. 點傳送石愛心 (1340,1670) → 等 1.0 秒
2. 選單往上長滑 700px / 600ms → 等 1.3 秒（滑動只是保險，實測選單不會捲動）
3. 點小村莊 (330,1464) → 等 1.0 秒
4. 照 ROUTES["village"] 走 19 段
5. 點愛心 → 滑 → 點起始之地 (720,1434)
6. 往北 425px 到帳篷 → 點 (721,1839) 休息，等 3.2 秒
7. 照 ROUTES["start"] 後 18 段走（＝小村莊第 2 段以後）
8. 不等待，直接下一輪（樹約 100 秒重生，一輪 112 秒剛好繞回來）
```

段與段之間的停頓就是補時：進林前的每區前兩段只停 0.5 秒，樹林內 35 段各停 2.15 秒，
合計把一輪撐到約 112 秒。

> ⚠️ **這套「用停頓撐長一輪」的做法已經廢除**（2026-10-26）。現在由排程器的 `REFRESH`
> 決定什麼時候回去，週期長度不再是靠停頓或補時堆出來的。`SETTLE` 目前全部是 0。

## 路線（`cycle_fixed.py` 的 `VILLAGE`）

小村莊 18 段（2026-10-26 現值，`--dry-run` 可印出含按住毫秒的完整表）：

```
 1 北 1000   4 北 125    7 西 250   10 南 125   13 東 350   16 南 250
 2 西 150    5 東 250    8 北 100   11 東 200   14 南 125   17 東 300
 3 西 300    6 北 125    9 東 350   12 北 150   15 西 250   18 北 100
```

起始之地＝`北 425` + `("REST",)` + `西 450` + `VILLAGE[3:]`（後半對齊小村莊第 4 段起）。

某一段漏砍樹時可寫成三段式只放慢那一段：`("N", 125.0, 150)`。

## 執行

**雙擊 `Pickaxe-King-Auto.bat`：完全不用輸入，它會自動偵測手機，按一個 Enter 就啟動，開始無限循環**（遊戲開著即可），不再預設四小時結束。
偵測由 `pkauto/adb.py` 的 `detect_target()` 負責（啟動器呼叫 `python -m pkauto.adb`），優先序：**無線偵錯的 mDNS 名稱 → 無線 IP:PORT → USB**。mDNS 名稱（`adb-<序號>-<後綴>._adb-tls-connect._tcp`）**跨埠跳動穩定**，所以不需要手輸埠號，也不需要固定埠 5555。實測：3 分鐘內換了 11 個埠，名稱全程不變；埠穩定後用名稱連續 16 次指令全成功。
找不到任何裝置時會停下來並提示要開無線偵錯或接 USB，不會靜默繼續。
自動偵測失敗時（例如手機連 mDNS 廣告都掉掉），啟動器會請你**手動輸入 `IP:PORT` 或序號**（手機的無線偵錯畫面上就有），輸入後先用 `adb -s <target> get-state` 確認狀態是 `device` 才啟動；不是 `device` 會顯示實際狀態並重新詢問，直接按 Enter 則放棄。正常情況仍是完全不用輸入。
2026-12-03 實測：server 開很久之後 `adb mdns services` 會整個變空（手機在線上、ping 通、只是埠已換），這段空窗期再怎麼等也掃不到。現在偵測到「沒有任何在線裝置且 mDNS 空」時會先 `kill-server`／`start-server` 一次重新發現，實測 15–16 秒接回（當時手機的埠從 44643 變成 36021，全程沒有輸入埠號）。
adb 沿用 scrcpy 內附的 `D:/Tools/scrcpy-win64-v3.3.4/adb.exe`（36.0.0），可用 `PKAUTO_ADB` 覆寫。啟動器會先檢查本機 ADB server；若沒有回應，在啟動階段執行一次 `kill-server`／`start-server` 後重新檢查。
2026-12-03（二）：同一個網路下可能還有別台手機開著無線偵錯，所以偵測**只接受序號 `R5GL15085ZJ` 的裝置**（`pkauto.adb.expected_serial()`）。mDNS 名稱（`adb-<序號>-…`）與 USB serial 直接比字串；`IP:PORT` 字面上看不出是哪一台，會先 `adb -s <target> shell getprop ro.serialno` 確認。別台手機的 mDNS 端點**連都不連**（連上去會多一個 transport，之後可能點到別人的手機），在線清單裡挑不到就繼續等、最後報錯，不會退而求其次。錯誤訊息會寫明「沒有序號 R5GL15085ZJ 的裝置（同網段別台已跳過）」，之後才走手動輸入。換手機時改 `DEFAULT_SERIAL`，或臨時設環境變數 `PKAUTO_SERIAL=<序號>`（設成空字串＝不指定裝置）。
採集途中 adb 這一層若斷掉，由 `pkauto/adb.py` 自動恢復並重送那一個指令（見下方說明），不會整個流程中斷。啟動器把偵測到的 target 設為 `ANDROID_SERIAL`；有設定時每個指令都以 `adb -s TARGET` 固定 transport。
停止：先點選執行視窗，再按 Ctrl+C，程式會中止當前流程並關閉 log，不必等整輪跑完。
console 只印開始、輪次、傳送到哪、開始採集（結束時印收工）；逐段細節仍寫在 `captures/*/log.jsonl`，要看即時逐段加 `--verbose`。
若 CMD 詢問是否終止批次工作，輸入 Y 再按 Enter。

```bash
P=./.venv/Scripts/python.exe
$P cycle_fixed.py --minutes 240     # 跑 4 小時
$P cycle_fixed.py --dry-run         # 只印逐段編號與按住毫秒，不動手機
```

調某幾段 px 時不用跑整輪：

```bash
$P run_leg.py village 1 2 --no-measure            # 傳送後只走第 1、2 段
$P run_leg.py village --walk L:100 --no-measure   # 從現位置往西 100px
```

調參工具的 `--settle` 是移動放開後的停頓秒數，`--settle-first` 可單獨指定第一段；
不再疊加主循環的 2.15 秒。需要量測時，畫面顯示與 tune log 共用同一次量測；
長腿拆段會加總位移、取最低分數並合併來源，不另算首尾影像。

**adb 這一層斷掉**時，`pkauto/adb.py` 會重試同一個指令，最多 3 次，每次間隔 1.5 秒。
**恢復方式依錯誤層級分流**：daemon 層級錯誤（`daemon still not running`，server 真的死了）→ `kill-server`／`start-server`（無線 IP:PORT 再 `connect`）；
但**指令逾時**（30 秒，代表 connect 成功、指令已送到 server，只是沒回音）與**本機 loopback connect 逾時**
（`cannot connect to 127.0.0.1:5037 (10060)`，21 秒 SYN 預算用完）都先**只重送、不砍 server**
（server 通常活著；`kill-server` 會毀掉整條診斷 trace，也會把別的 client 在途的指令打成 `rc=255`／空 stderr；
同一次呼叫只用一次寬限，第二次還是這樣才照舊重開）；
裝置暫態（`device offline`／`not found`／`still connecting`／`still authorizing`）→ **只等待重送**，IP:PORT 才補 `connect`，mDNS 名稱交給 adb 自動重連，**不砍 server**（砍掉會摧毀所有 transport，對暫態太重）。
console 會印「ADB 無回應（原因），重啟 adb server 後重試」、「…等待裝置就緒後重試」
或「ADB 無回應（原因），不重啟 server、直接重送」（原因會寫明是 `10060` 還是 `指令逾時 30s`）。

判斷原則是「**指令到底有沒有送到手機**」，不是錯誤字面：

- **沒送到 → 重送安全**：`daemon still not running`／無法連 127.0.0.1:5037、
  `device 'IP:PORT' not found`（實機 `kill-server` 後就是這個）、
  `device offline`（含 `(no transport)`／`(transport offline)`）、`device still connecting`、`device still authorizing`。
  這些全部在 AOSP 的「選 transport」階段就被拒絕，`shell:input swipe` 字串根本沒寫出去（原始碼依據見「已知」）。
- **可能已送到 → 重送會多走**：指令卡到 timeout（滑動與其餘皆 30 秒，遠長於任何一個手勢）。
  目前仍重試最多 3 次，所以那一段最多可能多走 3 次；偏移只影響當前這一站，下一站傳送就歸零。
  實機測試：連續逾時會停下來並印最後一次的原因，之後 adb 仍可正常使用
  （現在第一次逾時只重送，最壞 4 次逾時 ≈ 2 分鐘）。
- **確定已送達、但指令本身失敗**（例如手機回 `sh: xxx: not found`、`error: closed`）→ 不重試，直接停下來顯示原因。

重試滿 3 次仍不行才停下來，錯誤訊息會註明「已重試 3 次、重啟 server N 次仍失敗」。
這不包含遊戲內的傳送成功判斷，仍維持純機械化、不偵測畫面。

## 換算（調參只改 px）

- 移動是搖桿式：**第一次按下的點是搖桿原點，拖越遠走越快；按住時間＝走的時間**。
- **速度表 2026-10-26 重標**（遊戲內跑速變快，舊表整組失效）。現值（px/秒）：
  拖 85→155、250→466、300→552、500→721、1200→866、1800→903、2000～2400→919。
  按住毫秒 = `px ÷ 速度 × 1000`，下限 110ms。
  量法：`test_drag.py --hold 1200`（固定按住、只改拖曳長度）＋ `run_leg.py` 交叉驗證。
- **平台在拖 2000 以後**：2000→917、2100→910、2200→920、2400→915（各 2 筆），
  全在 910～924，差異在誤差內 → 天花板 ≈919px/秒。拖 1800 已是天花板的 98%，
  所以林外（進場段）用 `ENTRY_DRAG=1800`，不必讓手勢橫跨整個螢幕。
  舊表在拖 500 就夾住（541），實測卻一路到 919 → 搖桿沒有在 500 飽和。
- 進場 850px 的按住：1571ms（舊表）→ 981ms（拖 1200）→ **941ms（拖 1800）**。
  實測 850px 走 856px（誤差 0.7%）。林內用 `FOREST_DRAG=200`（372px/秒）。
- **全域速度先不動**：遊戲的跑速與砍速都還會再升、有些路線之後可能整段不必走，
  現在把速度調死會白做 → 漏砍用「停頓」與「單段覆寫」解決，等路線定稿再重標一次。
- **修漏砍的首選是停頓 `SETTLE`，不是降速**：實測每段停 2 秒「樹就都砍掉了」。
  機制是漏的樹在**段終點附近**（走到定點時還差一兩刀，下一段一拉走就永遠不會再砍），
  停下來就留在同一棵樹的攻擊範圍內。停頓不影響移動速度、不位移終點。
- **px 和拖曳是兩個獨立旋鈕**：漏砍時**加停頓**（其次才是調拖曳），**不要加 px**
  （終點會位移，開環路線收不回來）。加了停頓仍漏的那一段就寫單段覆寫 `("N", 125.0, 140)`。
- `SPEED_SCALE` 是給「日後又調速度」用的備援旋鈕，目前 1.0；曲線形狀已被改過，
  所以它不等於整張表等比，只在確定形狀沒變時可用。量法見 `run_leg.py` 開頭。
- **路線 px 不要跟著速度改**：那是地圖幾何，速度變了要改的是按住毫秒。
- **東西向拖曳上限 720px**（`DRAG` 起點 (720,2600)，拖曳終點必須留在 1440 寬的螢幕內）：
  橫向最快 794px/秒（表上 700→791），比縱向的 903 慢約 12%。往南上限 520px（y 到 3120）。
  想再快只能把起點往反方向移（往西改從 x=1140 起手），但那已貼右側 UI 欄，未驗證。
  滑動一律從畫面中央起手，終點落在邊緣不會觸發 Android 的返回手勢。
- 單段按住上限 3000ms，超過就平均拆段。
- **刻意不做靜態補正**：跨場次的實際速度差 ±3.5%（同一條 800px 腿曾量到 771 / 835），
  比平均偏差 1.5% 還大，補了反而在快場次多走。詳見 `cycle_fixed.py` 的註解。

## 設計原則（踩過的坑換來的）

- **走過去就會自動砍**，所以不需要找樹，只需要穩定的走路路線。
- 傳送石位置會浮動、有冷卻，但實測 (1340,1670) 命中 1.00 → 固定點擊即可。
- 選單是固定面板：格子座標固定、直接點；長滑只是保險（screenrecord 逐格分析過，位移 0）。
- 休息對話框固定在 (721,1839) → 直接點，不需偵測。
- 不要點畫面上「很大一塊白色」的東西（那是彈窗／黑市），休息框例外且位置固定。
- 背景程序要殺乾淨：Hermes 的 process kill 只殺外層，python 子程序會活著。
  用 `Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*cycle_fixed*' }` 確認。

## 已知（adb 斷線調查，2026-11-22）

2026-11-21 22:31 那次跑到 111 站、1 小時 34 分後崩潰，錯誤是
`cannot connect to daemon at tcp:5037 ... (10060)`。查證結果（診斷指令碼在 `captures/`，不進版控）：

- **10060 = Windows WSAETIMEDOUT；21 秒是 TCP connect 的 SYN 重試預算（3+6+12）**。
  實測對黑洞 IP 下 `adb connect` 花 21.05 秒回報 10060，與 log 的 21 秒空檔吻合。
- **server 沒有死**：`adb.log`（路徑由 `adb server-status` 指出，跨 session 追加）顯示
  當時的 server PID 6948 從 11-14 一直活到 11-22 16:19，崩潰後 03:48 仍在寫日誌。
- **transport 也沒斷**：那條無線 TLS transport 22:31:10 建立、03:48:58 才 read failed。
- 所以是「**server 活著但暫時不 accept 連線**」，**確切觸發點仍未鎖定**。已排除：
  對外 blocking connect 卡住事件迴圈（黑洞 connect 那 21 秒內 101 次 USB 探測全成功、最慢 0.08s、PID 不變）；
  adb 的 socket flush 逾時（原始碼 `deferred_close` 只有 `fdevent_set_timeout(fde, 1s)` 且事件驅動）；
  電腦睡眠（System log 無 Kernel-Power，`STANDBYIDLE` AC/DC 皆 0）；崩潰當下無任何系統事件。
- **port 跳動不是這次的原因**（崩潰時埠正常），但它是另一個獨立故障源：
  日誌裡出現過 34587／39227／44643 三個不同埠。**已用自動偵測解決**（2026-11-22 實測）：
  mDNS 服務名稱 `adb-<序號>-<後綴>._adb-tls-connect._tcp` 的後綴，在 3 分鐘內 11 次換埠中**全程不變**；
  埠穩定後用該名稱連續 16 次指令全成功。churn 期間的失敗是 `device '…' not found`（52 次）與
  `device offline`（47 次），兩者都是「指令沒送到手機」的暫態，重試即可。
  因此啟動器改用 `detect_target()` 自動偵測，**不再需要固定埠 5555，也不需要手輸埠號**。
- **本機無線 TLS 的長期病歷**：`adb.log` 累計 108 次 `SSL_read failed [invalid library (0)]`、
  10 次 `SSLV3_ALERT_CERTIFICATE_UNKNOWN`、3 次 `SSL_write failed`；
  openscreen mDNS 在 11-08 有 9 次 `WSASendMsg() failed (10065)`／`mdns_sender.cc:46 Error sending packet`。
  upstream 多次修過 mDNS 帶垮 server（33.0.1 Windows mdns crashes、35.0.2 截斷查詢、37.0.3），
  且 **37.0.1 直接刪除 openscreen**（實測 37.0.1 二進位裡 openscreen 字串數 0，36.0.0 是 37）。
  **但這些只是「有病歷的故障面」，不是已證實的崩潰原因**：崩潰當下日誌沒有 mDNS 錯誤、
  TLS transport 也還活著。曾據此升級 37.0.1＋`ADB_MDNS=0`，**因根因未確認已退回**
  （使用者決定：先測試確定根因再實作）。37.0.1 仍裝在 `D:/Tools/platform-tools/`，目前未使用。
- **`device offline` 可以安全重試**（原本以為不行，已修正）。AOSP `android-16.0.0_r1`：
  `transport.cpp` 的 `acquire_one_transport()` 在 `case kCsOffline` 就把 `result = nullptr`；
  `client/adb_client.cpp` 的 `_adb_connect()` 先 `switch_socket_transport()`、失敗即 `return -1`，
  之後才 `SendProtocolString(fd, service)` → 指令字串沒寫出去。
  `sockets.cpp` 的 `smart_socket_enqueue()` 兩個 `device offline (...)` 變體也都在 `connect_to_remote()` 之前。
  中途斷線時用戶端看到的是 EOF／RST／`closed`，不是 `device offline`。37.x 這幾處原始碼未變。
- **21 秒 stall 的根因仍未確認，調查繼續中**。自動偵測只解決了「埠跳動」這個已確認的獨立故障源，
  **不宣稱能解決 stall**。診斷儀表已建好並通過 30 秒 smoke：`captures/stall_watch.py`（每秒測 5037
  accept 延遲＋server CPU 時間，可區分「被阻塞」與「忙等」）、`captures/proxy_load.py`（零重試代理負載，
  不觸碰螢幕）、`captures/overnight_stall_test.py`（編排 traced server，`ADB_TRACE=fdevent,mdns,sockets`）。
  **長時間重現尚未跑**；原本那次是 1h34m 才掛。重試機制保留作為保底（使用者已同意）。
- 其他觀察（**候選嫌疑，沒有證據**連到那次 21 秒）：這台是 Modern Standby（S0，S3 不可用）；
  裝有 SoftEther VPN（`SeLow_x64.sys` 綁 Wi-Fi、`Neo6_x64_VPN.sys` 執行中，VPN 網路卡 Disconnected）
  與 Defender `WdNisDrv`，都是網路堆疊裡的過濾驅動程式。
- 手機是 **Android 17**（`ro.build.version.release`），不是舊文件寫的 16。
- `adb tcpip 5555` 只寫 `service.adb.tcp.port`，**不持久**：重新開機即失效，需接 USB 重下。
  5555 是**明文 adb**，區域網路內任何裝置都能連（無線偵錯至少有 TLS）——這是安全性取捨。

## 已知（2026-11-23 夜間 stall 重現測試結果）

`captures/overnight_stall_test.py`（traced server + `stall_watch` + `proxy_load`）01:01–06:28；
同時 `cycle_fixed.py` 01:01:21 起跑（`--minutes` 未給＝無限），262 站、3.67 小時。

- **stall（server 活著但不 accept）沒有重現**：`stall_watch` 19608 筆、0 次 stalled；
  5037 連線 p99 0.026s，最大 1.56s 是 server 被殺後重啟那一下（04:41:32）。
  原本的故障是跑 1h34m 後出現 21 秒 10060，這次 3.67 小時內沒有出現。
- **04:41:30 的中斷是測試自己造成的**：22:41 啟動的上一支測試（`MINUTES=360`，正好 04:41 到期）
  在 `finally` 執行 `adb kill-server`，把新測試的 traced server（pid 30588）殺掉，
  trace log 最後一行就是 `SS(0): 'host:kill'` → `adb server killed by remote request`。
  同一秒遊戲的 swipe 拿到 `rc=255`／**空 stderr**，而 `pkauto/adb.py` 的 `_not_delivered()` 只看 stderr 字串，
  空字串被判成「可能已送到」→ 不重試 → `_run()` 直接拋 `RuntimeError`。
  遊戲 log 因此最後是 `收工（完成 262 站）`（`finally` 一定會寫）卻**沒有** `使用者停止（Ctrl+C）`，
  且啟動時 `分鐘=null`（無限）→ 不是到期，是例外往外拋（traceback 只印在 console）。
  兩個測試實例從 01:01 起並存：新實例也曾在 01:01 用 `kill-server` 殺掉 22:41 的 server，
  `stall_watch_20261122_224129` 唯一一次 2.04s「stall」就是那一刻。
  **重跑前先確認沒有舊實例**（腳本現在有 lock 擋第二支、並且偵測到 `cycle_fixed.py` 在跑就拒跑／
  收尾時不砍 server；`proxy_load` 連續 300 秒碰不到裝置會記 `device_lost` 並結束，不再灌 1 萬筆重複錯誤）。
  **啟動順序：先跑測試 → 再啟動遊戲；早上先停遊戲 → 再 Ctrl+C 停測試**（不然收尾會保留 traced server）。
- **05:46:50 是手機端消失，不是 host 端**：兩個 transport 同時轉 `offline`，05:48:50 `devices` 清單全空，
  `adb mdns services` 也掃不到服務；之後 945 次 `device offline`、15940 次 `device not found`，
  直到 06:27 手動 Ctrl+C。這段時間 5037 探測一直 0.001s，server 端正常。
  手機側是 adbd 重啟、無線偵錯被關掉或 Wi-Fi 掉，**是哪一種尚未確認**。
- 期間兩次 10 秒級延遲（01:09:52 10.9s、04:45:57 10.8s，rc 皆 0＝成功），同一秒 5037 探測仍 <0.03s
  → 不是 server 阻塞，是 client 端（疑似 mDNS/TLS transport 重建）造成，兩次都自行恢復。**待確認**。
  遊戲 log 的最大空檔 9.0 秒（01:09:44）正好對上第一次。

## 已知（自動偵測回傳「不在線」的 mDNS 名稱，2026-11-23）

- **現象**：`detect_target()` 有時回傳 mDNS 名稱，但那個名稱不在 `adb devices` 裡
  （server 重開後同一支手機只以 `IP:PORT` 註冊；`adb connect <mDNS 名稱>` 也不支援，會當成 host 去解析 port 5555 而失敗）。
  啟動器會印 `Connected: adb-…._tcp`，但之後每一條指令都 `device '…' not found`，重試 3 次後整個流程停掉。
- **修法**：`detect_target()` 只回傳 `devices` 裡狀態真的是 `device` 的 serial。mDNS 分支送出 `connect`
  之後會輪詢確認：名稱在線就回名稱（跨埠較穩），名稱不在線就回實際在線的 `IP:PORT`，兩者都沒上線就報錯。
  迴歸測試：`tests/test_adb.py::DetectTargetTest`。
- **殘留風險（未修，待決定）**：若遊戲 pin 在 `IP:PORT`，而手機中途換埠（重開無線偵錯／adbd 重啟），
  `_not_delivered()` 的重試只會 `connect` 同一個舊埠 → 3 次後仍失敗。pin 在 mDNS 名稱時不受影響。

## 已知（自動偵測在手機在線時仍報「找不到裝置」，2026-11-26）

- **現象**：`captures\overnight_stall_test.bat` 00:11 啟動時報「找不到任何 adb 裝置」，但手機的
  無線偵錯是開著的（00:14 手動 `adb connect 192.168.18.21:42549` 一次就成功）。
  `%TEMP%\adb.log` 顯示那段時間沒有可用的 server（00:11:47 才由測試自己收尾時的 `start-server` 起回來）。
- **根因**：舊版 `detect_target()` 只看 `devices` 的 stdout，server 掛著時錯誤全在 stderr
  （`cannot connect to daemon`）→ 被誤判成「手機沒開」；而且 mDNS 分支整段只掃一次，
  手機晚幾秒才註冊、或註冊的還是舊埠，就直接放棄。
- **修法**：`detect_target()` 在 `wait_s` 內重複「看 devices → 掃 mDNS → connect 新端點」，
  每次都重掃所以換埠能自己跟上；`devices` 帶 daemon 錯誤時先 `restart_server()` 一次；
  失敗訊息附上試過的端點與 adb 錯誤。整晚測試呼叫時 `wait_s=60`；預設值改成 20 秒
  （實測：server 剛被拉起來時，mDNS 要 12.7 秒才把裝置列進 `devices`，12 秒不夠）。
- **同一次的另一個 bug**：`overnight_stall_test.py` 收尾用 `"serial" in locals()` 判斷，
  但 `serial` 早就被綁成 `None` → 對 `None` 送 `adb connect` → `TypeError`，把真正的錯誤訊息蓋掉。
  改成 `if serial:`；traced server 起好後若 20 秒內沒就緒，會重新偵測一次（處理換埠）。
- 迴歸測試：`tests/test_adb.py::DetectTargetTest`（含 mDNS 重掃＋換埠、掛掉的 server 重開）。

## 已知（21 秒 10060 改成「先重送、不砍 server」，2026-11-27）

2026-11-26 整晚紀錄（320 站、4h34m、無例外）逐筆分析後做的改動：

- **那 4 次 21.07 秒／`10060` 不是 server 卡死**：`server_trace` 顯示同一秒 server 還在每秒處理
  其他 client 的請求，被卡住的那條 loopback 連線一直到 21 秒末才出現 `LS(...): created`。
  21.07 秒正好是 Windows TCP `connect()` 的 SYN 重送預算（3+6+12），所以是本機
  `client → 127.0.0.1:5037` 這一段被丟包；server 與手機都正常，`proxy_load` 下一條新連線立刻成功。
- **舊行為的代價**：`_run()` 把 `cannot connect to daemon` 一律當 daemon 層級 → `kill-server`，於是每次事件都
  (a) 殺掉 traced server，`server_trace_20261126_002936.log` 停在 01:05:40 的 `SS(0): 'host:kill'`，
  之後 4.5 小時沒有 trace；(b) 把別的 client 在途的指令打成 `rc=255`／空 stderr
  （`_not_delivered(b"")` 回 False → 直接拋 `RuntimeError`，也就是 2026-11-23 中斷的致命路徑）。
- **修法**：`_loopback_stalled()` 認出「只有本機 loopback connect 逾時、而且 client 沒有連 spawn 都失敗」
  （`cannot connect to 127.0.0.1:5037` ＋ `(10060)`，且不含 `daemon still not running`）；
  第一次**只重送、不砍 server**，同一個指令第二次還是這樣才照舊 `kill-server`／`start-server`。
  `daemon still not running`（server 真的死了）維持立刻重開，`device offline` 等暫態照舊只等待。
  迴歸測試：`tests/test_adb.py::LoopbackStallTest`。
- **指令逾時（30 秒）走同一條寬限**：逾時代表 connect 成功、指令已送到 server，只是沒回音，
  砍 server 同樣會毀掉 trace 並打斷別的 client（剩下的 `rc=255` 風險就在這條）；
  所以第一次逾時也只重送，第二次才重開。代價是 server 真的卡死時多花一次 30 秒才重開
  （有上限：同一次呼叫只用一次寬限，不會無限重試）。
- **殘留**：若連兩次都撞上同一段 loopback 黑洞，最壞多花 21 秒才重開 server（有上限，不會無限重試）。
  遊戲期間若 server 真的被重開，trace 會斷；要讓重開後的 server 也留 trace，
  在啟動遊戲前 `set ADB_TRACE=fdevent,mdns,sockets`（daemon 化的 server 會改寫 `%TEMP%\adb.<pid>.log`）。
- **`captures/stall_watch.py` 的死 pid 盲區**：01:05:42 起它還在量那個已經被殺的 pid，接下來 17,978 筆
  `handles=0` 全是雜訊。現在每筆紀錄都帶 `server_pid`，pid 一死就重新解析並印
  `adb server pid X 已結束 → 改追 Y`，沒有 server 時標成 `（目前沒有 server）`。

## 已知（`tests/test_launcher.py` 在 Freebuff 桌面版全紅，2026-11-27）

- **現象**：`test_launcher` 6 項裡 4 failures + 1 error，且 subprocess 那幾項拿到的 stdout 是空的、回傳碼 1。
- **根因**：那幾項是用 `cmd.exe /d /c launch.bat --dry-run` 起 BAT，靠 cmd 從 cwd 解析裸檔名；
  這台環境有 `NoDefaultCurrentDirectoryInExePath=1`（Freebuff 桌面版注入，不在 registry），
  cmd 因此不用 cwd 找執行檔，直接回「'launch.bat' 不是內部或外部命令、可執行的程式或批次檔。」
  （stderr 是 cp950，所以從 Python 看只有空 stdout + rc=1，很容易誤判成 BAT 壞掉。）
- **修法**：測試改成 `cmd.exe /d /c .\launch.bat --dry-run`；BAT 本身不用改，實際使用時
  （Explorer、或路徑明確呼叫）本來就不靠 cwd 解析。已用 `cmd /c .\launch.bat` 與絕對路徑
  兩種方式確認同一份 BAT 行為一致。
- **全專案掃過的結果**：這台環境下只有「**cwd 裡的裸檔名**」會中，其餘都安全。實測：裸檔名
  `cmd /d /c cycle_fixed.py` → rc=1、stdout 空；相對路徑含目錄（`.venv\Scripts\python.exe`，
  也就是 `DetectFieldGoal.bat` 的寫法）→ rc=0；絕對路徑（`Pickaxe-King-Auto.bat`、
  `overnight_stall_test.bat` 都用 `%~dp0`，`pkauto.adb.adb_path()` 回絕對路徑）→ rc=0；
  PATH 上的裸名（`powershell`、`netstat`、`node`、`npm.cmd`）→ rc=0，因為
  `NoDefaultCurrentDirectoryInExePath` 只管 cwd 那一步，不動 PATH 搜尋。目前沒有任何一處還依賴 cwd 解析。
- **未修的相鄰風險（待確認）**：`captures/overnight_stall_test.py::game_pids()` 把 `OSError`／逾時吞成
  空清單，呼叫端把空清單當成「遊戲沒在跑」→ 照樣 `kill-server`。powershell 在 PATH 上時不會觸發，
  但 PATH 壞掉或撞到那 60 秒逾時，就會靜默地在手勢途中砍 server（正是這支腳本開頭要避免的事）。

## 遊戲事實（使用者確認）

- 角色固定在畫面 **(720,1400)**，畫面跟著角色移動。
- 走過去就會自動揮鎬；樹與石頭一下就砍掉。
- 樹／石頭在生成範圍內隨機長，砍掉後約 **100 秒**重生。
- **四座島（冰雪魔像／鯊魚／鴨子／松露）資源重生約 108～120 秒**（使用者 2026-10-29：冰雪實測 108 秒，
  之後還會再降 → 這是大約值，**不寫死成排程門檻**）。
  島上的生怪區是一個**固定矩形**，四邊是硬邊界（水／柵欄），走過頭會被擋住、位置自動校正。
  **2026-10-29 冰雪魔像島實測：東 1000 × 南 844**（A 西北、B 東北、C 東南、D 西南），
  四座島布局相同、只有傳送落點不同 → 四座外圈共用同一組尺寸。
- **小村莊西側 1080px 有一個「拿珍珠」點，座標與帳篷休息框相同 (721,1839)，冷卻 10 分鐘**
  （使用者 2026-10-26 確認）。東 1080 可精準回到傳送落點 → 這個步驟是純插拔，不影響後續路線。
- **另有「拿黃金樹」步驟，冷卻 5 分鐘**（使用者 2026-10-26 確認）。**已定案不做**：
  位置在林內（北 850 → 東 300 附近），但為了插拔要加小段回頭、誤差會累積，
  使用者判斷效益不高。冷卻中點擊實測「什麼都不會動」，所以日後若要做，
  可以排進路線每輪都點、零成本。
- 兩者都受冷卻限制，不能每輪執行。目前一輪約 84 秒 → 珍珠約 7 輪一次；
  實際輪數要等林內速度定案、週期確定後再算。
- 兩區都要**往北**才有可砍的樹；往南是牛的農場（沒有樹）。
- 可以穿越：樹、石頭、NPC、人物、生物。不能穿越：建築物、河水、黃金樹。
- 生命值歸零才需要休息；目前流程每輪固定回帳篷休息一次（不判斷血量）。

## 結構

```
cycle_fixed.py      唯一主程式：固定座標傳送 + 固定 px 路線 + 固定休息
run_leg.py          調參用：只走指定段並印「目標 vs 實走」
drift_test.py       整趟淨位移量測（比版本好壞用，不在流程裡）
pkauto/adb.py       adb 控制層（截圖／點擊／swipe／按鍵）
pkauto/vision.py    影像工具（只用來量位移，不做物件偵測）
pkauto/measure.py   位移量測（範本＋相位相關交叉驗證）
tests/              合成影像單元測試（不需裝置）
captures/           執行時 log（不進版控）
```

## 速度實驗分支（`experiment/forest-speed`，尚未合併）

- 固定流程回溯點：`main`／`stable-3ebe568`，已推到 origin。
- 路線方向與目標 px、傳送與休息流程不變；取消移動後停頓，依指定速度完成，不為先前 115～120 秒窗口補等待。
- 進場往北拖 600px：兩區第 1 項；600px 尚未標定，暫沿用速度表 500px 的上限時間換算，不能保證實際終點不偏。
- 進場往西拖 250px：小村莊第 2 段、起始之地第 3 項（第 2 項是休息）；目標路線距離仍為 250px。
- 其餘林內段拖 85px，SETTLE=0；只保留傳送開選單／載入與休息動畫等待，不新增輪末補時。
- 手勢仍按段放開、接續送出，長腿超過 3000ms 會拆段；沒有額外 sleep，但不等於全程不放手。
- 本次 600／250／85 配置僅做單元測試及 dry-run，尚未實跑。前次 600／300／90 配置實跑 64.556 秒，不代表本次耗時。
- 未截圖或做位移量測，走位與漏砍待使用者驗收，不代表跨場次保證。
- 同一資料夾的 BAT 跑的是目前 checkout 的分支；要回固定流程，先停止程序再 `git switch main`，不要同時啟動兩支。

## 歷史

先前試過的路線（樹冠偵測、白色瞄準框、目標導向走位、地圖建構、觸控錄製重播、
每場探針校正）全部收在 git 歷史裡。結論：**這個遊戲不需要辨識，固定路線走過去就好。**
