"""adb 控制層：截圖、點擊、滑動、按鍵。

adb 路徑預設為 scrcpy 內附版本，可用環境變數 PKAUTO_ADB 覆寫。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

# 全部是「指令根本沒送到手機」的錯誤，重送不會讓角色多走一段（AOSP 原始碼依據見 README「已知」）。
# daemon 層級：server 本身有問題，必須重開。
DAEMON_MARKERS = (
    "daemon still not running",   # server 死了且起不回來
    "daemon not running",         # server 已死，client 這次才把它拉起來
    "cannot connect to daemon",   # 連不上 127.0.0.1:5037
    "failed to check server version",
    "adb server didn't ack",
    "adb server version",
)
# 裝置暫態：transport 還沒就緒。mDNS 會自己重連，等待重送即可，砍掉整個 server 太重。
DEVICE_STATE_MARKERS = (
    "device offline",             # 含 (no transport)／(transport offline) 兩個變體
    "device still connecting",
    "device still authorizing",
)
NOT_DELIVERED_MARKERS = DAEMON_MARKERS + DEVICE_STATE_MARKERS
SERVER_RESTART_ATTEMPTS = 3     # 最多重試幾次
SERVER_RESTART_DELAY = 1.5      # 每次重試前等裝置重新列舉（秒）
MDNS_TLS_SUFFIX = "._adb-tls-connect._tcp"
# 這台手機的序號（設定 → 關於手機 → 狀態）。同網段可能有別台也開無線偵錯，
# 偵測只接受這一台；換手機時改這裡，或設 PKAUTO_SERIAL 覆寫。
DEFAULT_SERIAL = "R5GL15085ZJ"

DEFAULT_ADB = r"D:/Tools/scrcpy-win64-v3.3.4/adb.exe"
CAPTURES = Path(__file__).resolve().parent.parent / "captures"


def adb_path() -> str:
    return os.environ.get("PKAUTO_ADB", DEFAULT_ADB)


def expected_serial() -> str:
    """要用的手機序號；`PKAUTO_SERIAL` 可覆寫，設成空字串代表不指定（接受任何在線裝置）。"""
    return os.environ.get("PKAUTO_SERIAL", DEFAULT_SERIAL).strip()


def _command(args) -> list[str]:
    """組成 ADB 指令；有指定 serial 時固定使用該 transport。"""
    serial = os.environ.get("ANDROID_SERIAL")
    prefix = [adb_path()]
    if serial:
        prefix.extend(["-s", serial])
    return [*prefix, *args]


def shell(cmd: str, timeout: int = 30) -> str:
    """執行 adb shell 指令，回傳 stdout 字串。"""
    return _run(["shell", cmd], timeout=timeout).stdout.decode("utf-8", "replace")


def screen_size() -> tuple[int, int]:
    """回傳 (寬, 高) 像素。"""
    out = shell("wm size")
    for tok in out.split():
        if "x" in tok and tok.replace("x", "").isdigit():
            w, h = tok.split("x")
            return int(w), int(h)
    return 1440, 3120


def _not_delivered(stderr: bytes) -> bool:
    """stderr 是否代表「指令根本沒送到手機」（實機字串見 tests，原始碼依據見 README）。"""
    text = stderr.decode("utf-8", "replace").lower()
    if any(marker in text for marker in NOT_DELIVERED_MARKERS):
        return True
    # server 重開後無線裝置不在清單裡（device 'IP:PORT' not found），指令同樣沒送出；
    # 要求 "device '" 是為了排除手機上指令自己噴的 `sh: xxx: not found`。
    return "device '" in text and "not found" in text


def _needs_server_restart(stderr: bytes) -> bool:
    """只有 daemon 層級錯誤才需要重開 server；裝置暫態交給 mDNS 自己重連。"""
    text = stderr.decode("utf-8", "replace").lower()
    return any(marker in text for marker in DAEMON_MARKERS)


def _loopback_stalled(stderr: bytes) -> bool:
    """本機 client → adb server 那一段 connect 逾時（21 秒 SYN 預算用完，server 通常還活著）。

    只有 `cannot connect to 127.0.0.1:5037 (10060)` 算；`daemon still not running` 是 client
    連 spawn 都失敗（server 真的死了），必須重開。依據見 README「已知（2026-11-27）」。
    """
    text = stderr.decode("utf-8", "replace").lower()
    return ("cannot connect to 127.0.0.1:5037" in text and "(10060)" in text
            and "daemon still not running" not in text)


def reconnect_transport() -> None:
    """裝置暫態的輕量恢復：只補 connect，不砍 server。mDNS 名稱由 adb 自動重連。"""
    serial = os.environ.get("ANDROID_SERIAL")
    if serial and ":" in serial and not serial.endswith("._tcp"):
        try:
            subprocess.run([adb_path(), "connect", serial], capture_output=True, timeout=30)
        except (subprocess.TimeoutExpired, OSError):
            pass


def _devices() -> tuple[list[str], str]:
    """(devices 裡狀態真的是 `device` 的 serial, daemon 錯誤文字)。

    舊版只看 stdout：server 掛著時 `adb devices` 的錯誤全在 stderr，會被誤判成「手機沒開」。
    """
    try:
        r = subprocess.run([adb_path(), "devices"], capture_output=True, timeout=20)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return [], f"{type(exc).__name__}: {exc}"
    online = []
    for line in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            online.append(parts[0])
    # rc=0 但 stderr 有訊息是正常的（`* daemon not running; starting now`＝client 自己把 server 拉起來），
    # 只有非零才是真的連不上 daemon。
    error = r.stderr.decode("utf-8", "replace").strip() if r.returncode else ""
    return online, error


def _mdns_endpoints() -> list[tuple[str, str]]:
    """mDNS 目前註冊的 (名稱別名, IP:PORT)。"""
    try:
        r = subprocess.run([adb_path(), "mdns", "services"], capture_output=True, timeout=20)
    except (subprocess.TimeoutExpired, OSError):
        return []
    found = []
    for line in r.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "_adb-tls-connect._tcp":
            found.append((parts[0] + MDNS_TLS_SUFFIX, parts[2]))
    return found


def _device_serial(target: str) -> str:
    """問手機自己的序號（`IP:PORT` 這種 serial 字面上看不出是哪一台）。"""
    try:
        r = subprocess.run([adb_path(), "-s", target, "shell", "getprop", "ro.serialno"],
                           capture_output=True, timeout=20)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""


def _is_wanted(target: str, wanted: str) -> bool:
    """這台是不是要用的那一台；`wanted` 空字串代表不指定（接受任何在線裝置）。"""
    if not wanted:
        return True
    # mDNS 名稱 `adb-<序號>-<後綴>` 與 USB serial 都直接含序號，不必多問手機。
    return wanted in target or _device_serial(target) == wanted


def _pick_serial(online: list[str], wanted: str = "") -> str | None:
    """優先序：無線偵錯的 mDNS 名稱 → 無線 IP:PORT → USB；`wanted` 有值時只挑那台。"""
    for pick in (lambda s: s.endswith(MDNS_TLS_SUFFIX), lambda s: ":" in s, lambda s: True):
        for serial in online:
            if pick(serial) and _is_wanted(serial, wanted):
                return serial
    return None


def detect_target(wait_s: float = 20.0) -> str:
    """自動找出要用的 transport，使用者不需要輸入埠號。

    優先序：無線偵錯的 mDNS 名稱 → 無線 IP:PORT → USB，且**回傳的一定是 devices
    裡狀態為 `device` 的那一個**。mDNS 名稱跨埠跳動穩定（實測 11 次換埠名稱不變），
    所以它在線時優先用它；名稱不在線時退回 IP:PORT，不要回一個連不到的 serial。

    2026-11-26：整段都改成在 `wait_s` 內**重複**「看 devices → 掃 mDNS → connect 新端點」。
    舊版 mDNS 分支只掃一次，手機晚幾秒才註冊（或報的還是舊埠）就直接放棄，
    但手機其實開著；server 自己掛掉時也只看得到空的 devices（錯誤在 stderr）。

    2026-12-03：server 開很久之後 mDNS 表會變空（手機在線上、指令也都通，只是
    `adb mdns services` 什麼都沒有）——此時手機換埠就永遠找不到。實測重開一次 server
    就重新發現（13 秒內接回），所以「沒有任何在線裝置且 mDNS 空」時先重開一次。

    2026-12-03（二）：同一個網路下可能有別台手機也開著無線偵錯。現在只接受序號為
    `expected_serial()` 的那一台：別台的 mDNS 端點連都不連（連上去會多一個 transport，
    之後可能點到別人的手機），在線清單裡挑不到就繼續等／最後報錯，不會退而求其次。
    """
    deadline = time.monotonic() + wait_s
    wanted = expected_serial()
    tried: list[str] = []
    error = ""
    restarted = False
    while True:
        online, stderr = _devices()
        serial = _pick_serial(online, wanted)
        if serial:
            return serial
        error = stderr or error
        # server 有錯時掃 mDNS 也沒用（而且這條指令可能一起卡住），直接跳過。
        discovered = [] if error else _mdns_endpoints()
        endpoints = [ep for ep in discovered if not wanted or wanted in ep[0]]
        if not restarted and (error or not discovered):
            # `cannot connect to daemon` 或 mDNS 表整個空掉：再怎麼掃都掃不到，重開一次 server。
            # 此刻沒有任何在線裝置，砍掉 transport 沒有代價。
            restart_server()
            restarted = True
            error = ""
            time.sleep(1.0)
            continue
        # 2026-11-23 實測：server 重開後同一個無線裝置只會以 IP:PORT 註冊，名稱別名不存在；
        # 直接回名稱會讓之後每一條指令都 `device '...' not found`，所以一律回 devices 裡在線的那個。
        for _name, endpoint in endpoints:
            if endpoint in tried:
                continue        # 每次都重掃：手機換埠時新埠才會被連上
            tried.append(endpoint)
            subprocess.run([adb_path(), "connect", endpoint], capture_output=True, timeout=30)
        if tried:
            online, _ = _devices()      # 連上不等於馬上列進 devices
            serial = _pick_serial(online, wanted)
            if serial:
                return serial
        if time.monotonic() >= deadline:
            break
        time.sleep(1.0)
    detail = (f"沒有序號 {wanted} 的裝置（同網段別台已跳過）" if wanted
              else "devices 沒有在線裝置")
    detail += f"、mDNS 端點試過 {', '.join(tried)}" if tried else "、mDNS 也掃不到服務"
    if error:
        detail += f"、adb 錯誤：{error.splitlines()[0]}"
    raise RuntimeError("找不到任何 adb 裝置：請確認手機已開啟無線偵錯，或接上 USB 並允許 USB 偵錯"
                       f"（{detail}）")


def restart_server() -> None:
    """重開 adb server（best effort）；無線 serial 必須重新 connect 才接得回。"""
    adb = adb_path()
    serial = os.environ.get("ANDROID_SERIAL")
    commands = [[adb, "kill-server"], [adb, "start-server"]]
    if serial and ":" in serial:
        commands.append([adb, "connect", serial])
    for command in commands:
        try:
            subprocess.run(command, capture_output=True, timeout=30)
        except (subprocess.TimeoutExpired, OSError):
            pass  # 連 adb.exe 都叫不動時不在此處中斷；重試耗盡後由 _run 回報原因


def _run(args, timeout=30):
    """跑一條 adb 指令；沒送到手機就重試。

    重開 server 是重手段，所以**同一次呼叫只用一次寬限**：第一次指令逾時或本機 loopback
    connect 逾時（10060）只重送；daemon 真的死了才立刻重開，裝置暫態只等待（見 README）。
    """
    code = None
    reason = ""
    restarts = 0
    graced = False       # 寬限用掉了沒
    for attempt in range(SERVER_RESTART_ATTEMPTS + 1):
        try:
            result = subprocess.run(_command(args), capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            # connect 成功才會走到逾時 → server 還活著，只是這條指令沒回音
            code, reason = None, f"指令逾時 {timeout}s"
            retry = restart = stall = True
        else:
            if not result.returncode:
                return result
            code = result.returncode
            reason = result.stderr.decode("utf-8", "replace").strip()
            retry = _not_delivered(result.stderr)
            restart = _needs_server_restart(result.stderr)
            stall = _loopback_stalled(result.stderr)
        if not retry or attempt == SERVER_RESTART_ATTEMPTS:
            break
        first = reason.splitlines()[0] if reason else "未知錯誤"
        if stall and not graced:
            # server 沒死：kill-server 會毀掉整條診斷 trace，也會打斷別的 client 正在傳的指令
            # （2026-11-26 的 rc=255／空 stderr）→ 先只重送，真的再犯才重開。
            graced = True
            print(f"ADB 無回應（{first}），不重啟 server、直接重送"
                  f"（{attempt + 1}/{SERVER_RESTART_ATTEMPTS}）", flush=True)
        else:
            print(f"ADB 無回應（{first}），"
                  f"{'重啟 adb server ' if restart else '等待裝置就緒'}後重試"
                  f"（{attempt + 1}/{SERVER_RESTART_ATTEMPTS}）", flush=True)
            if restart:
                restart_server()
                restarts += 1
            else:
                reconnect_transport()
        time.sleep(SERVER_RESTART_DELAY)
    if attempt:
        reason += f"（已重試 {attempt} 次、重啟 server {restarts} 次仍失敗）"
    raise RuntimeError(f"ADB 指令失敗（{code or '逾時'}）：{reason}")


def screencap() -> np.ndarray:
    """回傳目前畫面（BGR ndarray）。

    用 exec-out 直接取 bytes，避免 Windows 上 shell 重導向把 PNG 的 \\n 換成 \\r\\n。
    """
    raw = _run(["exec-out", "screencap", "-p"]).stdout
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError("screencap 解碼失敗（畫面未取得或 adb 無回應）")
    return img


def screencap_to(path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), screencap())
    return path


def save(img: np.ndarray, name: str) -> Path:
    """把影像存到 captures/，回傳路徑。"""
    return _imwrite(CAPTURES / name, img)


def _imwrite(path: Path, img: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img)
    return path


def tap(x: int, y: int) -> None:
    _run(["shell", "input", "tap", str(int(x)), str(int(y))])


def swipe(x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
    _run(["shell", "input", "swipe",
          str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(ms))],
         timeout=max(30, ms / 1000 + 10))


def long_press(x: int, y: int, ms: int = 800) -> None:
    """原地長按（起點終點相同的 swipe）。"""
    swipe(x, y, x, y, ms)


def keyevent(code: int) -> None:
    _run(["shell", "input", "keyevent", str(int(code))])


def current_app() -> str:
    """回傳目前有焦點的視窗（含 package/activity）。"""
    out = _run(["shell", "dumpsys", "window"]).stdout.decode("utf-8", "replace")
    for line in out.splitlines():
        if "mCurrentFocus" in line and "null" not in line:
            return line.strip()
    return ""


if __name__ == "__main__":
    # 給啟動器用：python -m pkauto.adb 印出自動偵測到的 target。
    try:
        print(detect_target())
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
