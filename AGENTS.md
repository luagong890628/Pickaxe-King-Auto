# Pickaxe King Auto — Project Rules

All general rules in the parent `D:\project\AGENTS.md` apply; this file lists only project-specific items.

## Environment

- Always use this project's `.venv` Python: `.venv\Scripts\python.exe` (never the system Python — it has no cv2).
- Dependencies: see `requirements.txt` (opencv-python, numpy).
- Device: Samsung SM-S9360 (**Android 17**). adb defaults to `D:/Tools/scrcpy-win64-v3.3.4/adb.exe` (36.0.0); override with the `PKAUTO_ADB` environment variable. A newer 37.0.1 is installed at `D:/Tools/platform-tools/` but is deliberately not used yet — see the known-findings section of the README.
- Connection: the launcher needs **no input** in the normal path — `pkauto.adb.detect_target()` auto-detects the phone, preferring the wireless-debugging mDNS name (stable across port changes), then wireless IP:PORT, then USB. No fixed port. Detection accepts **only the phone whose serial is `R5GL15085ZJ`** (`pkauto.adb.expected_serial()`, override with `PKAUTO_SERIAL`, empty string = any device), because other phones on the same network can also have wireless debugging on: mDNS names and USB serials are matched by string, `IP:PORT` targets are confirmed with `getprop ro.serialno`, and other phones' mDNS endpoints are never connected. When auto-detection fails it prompts once for an `IP:PORT` or serial and accepts the target only if `adb -s <target> get-state` reports `device`; that manual path exists solely because a phone can stop advertising mDNS, so detection then has nothing to find.
- Game: `com.rogueuniongames.pickaxekingisland` (Unity).

## Principles

- Every interaction with the phone must be independently replayable: save screenshots to `captures/` (not version-controlled).
- Automated taps are allowed only inside the game's visible play area (`pkauto.vision.PLAY_BOX`): x 260–1140, y 700–2900. Never tap blindly on the left/right UI columns or the top resource bar.
- Prefer measurable signals for screen decisions (phase-correlation displacement, template-match score), and verify them in `tests/` with synthetic images — never guess by eye.
- Movement / gathering logic must be able to answer "where is the character now, where is the target, did this step work"; verify the effect from before/after screenshot differences.

## Current Approach (user decision 2026-10-21: purely mechanical fixed flow)

- The only main program is `cycle_fixed.py`: **no screen detection at all**, everything is fixed coordinates + fixed step counts.
- Current scheduler (2026-12-26): every station has its own cooldown (`REFRESH`). Primary areas run in fixed priority `village → start → farm_b → farm`; only when all primary areas are cooling does the scheduler rotate the five islands (monster_a, ice, shark, duck, truffle), earliest-ready first. A station is skipped until refreshed; when everything is cooling it sleeps until the soonest one. See README for route details (village/start horizontal rows, farm A/B 5-row harvest, monster_a 6 horizontal rows ×2 passes, other islands inward spiral).
- Teleport stone (1340,1670); menu cells in `TILE` (swipe the menu up once to reset it first).
- **Do not reintroduce screen detection**: every previous detection / map / touch-replay approach proved unstable and was removed (see the history section of the README and git history).

## Process Management (learned the hard way)

- **Hermes's process kill only kills the outer process**; the `python.exe` child stays alive → multiple leftover `record_touch.py` processes writing the same JSON → corrupted file, data lost.
- After finishing, always verify with
  `powershell Get-CimInstance Win32_Process | Where CommandLine -like '*Pickaxe*'`
  and only continue once nothing is left over.
- Files recorded over long runs must always be written **atomically** (write `.tmp`, then `os.replace`).

## Tests

```
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Documentation

- `README.md` records the current state and how to operate; write investigation conclusions into its known-findings section.
- Never state unverified conclusions; mark anything uncertain as "to be confirmed".
- **Every image shown to the user must be saved into `captures/`** (the user cannot see the agent's scratch directory); include the full path when reporting. When the user needs to judge a position, draw a grid or annotate coordinates on the image, and list the coordinates as text in the message as well.
