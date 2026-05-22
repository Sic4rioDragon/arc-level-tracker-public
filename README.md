# ARC Level Tracker

A lightweight local OCR tracker for ARC Raiders level progress.

It reads the visible game UI from your screen, estimates match XP while you are in a raid, and updates your saved level/XP from the post-match result screen.

## What it does

- Reads profile XP from the hover popup.
- Starts match tracking automatically when the in-match HUD is detected.
- Tracks visible XP popups during a match.
- Estimates Time on Surface XP while tracking is active.
- Stops tracking when `RETURNING TO SPERANZA` or the lobby UI is detected.
- Reads the post-match result screen once `BONUS ITEM: MERITS` is visible.
- Saves updated level and XP to `config.json`.
- Includes a region picker for non-default UI positions.

The default regions are tuned for 1920x1080 / 1080p.

## What it does not do

- It does not read memory.
- It does not read game files.
- It does not use network traffic or game APIs.
- It does not press keys or automate gameplay.

It only screenshots small screen regions and runs OCR on them.

## Requirements

- Windows
- Python 3.10 or newer
- Tesseract OCR installed at:

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

If Tesseract is installed somewhere else, update this value in `config.json`:

```json
"tesseract_path": "C:\\Program Files\\Tesseract-OCR\\tesseract.exe"
```

## Quick setup

1. Download or clone this repository.
2. Run:

```text
setup.bat
```

3. After setup, start the tracker with:

```text
run.bat
```

`setup.bat` creates the virtual environment and installs the Python packages. You only need to run it again when requirements change.

## Hotkeys

| Key | Action |
|---|---|
| `F6` | Read profile XP from the hover popup |
| `F7` | Start/reset match tracking manually |
| `F8` | Save debug screenshots and OCR text |
| `F9` | Pause/resume OCR |
| `F10` | Read post-match result screen |
| `CTRL+C` | Quit |

If hotkeys do not register while ARC Raiders is focused, try running `run.bat` as administrator.

## Normal usage

### Before or after a match

Hover your profile level/name so the XP popup is visible, then press `F6`.

Example popup:

```text
LEVEL 15
18,455/24,000 XP
```

The tracker saves that as the current profile state.

### During a match

The tracker should auto-start when it sees the bottom-right in-match HUD, such as `UNARMED` and `FLASHLIGHT`.

You can also press `F7` to start manually.

While tracking, the terminal shows:

```text
Popup XP
Estimated time XP
Projected XP
XP to next level
```

### After a match

The tracker tries to update itself automatically from the result screen once the full XP list is visible, including `BONUS ITEM: MERITS`.

You can also press `F10` on the result screen.

The result screen is treated as the real source of truth, because live XP popups are only a best-effort estimate.

## Region picker

Run:

```text
pick_region.bat
```

Choose the region you want to adjust, drag a box around it, then press Enter.

The picker saves directly to:

```text
config.json
```

Regions:

| Number | Region | What to select |
|---|---|---|
| `1` | `profile_xp` | The hover popup showing `LEVEL` and `current/needed XP` |
| `2` | `xp_popup` | The left-side in-match XP popup area |
| `3` | `returning_to_speranza` | The center `RETURNING TO SPERANZA` text |
| `4` | `round_result` | The whole post-match result panel, including level and all XP rows |
| `5` | `weapon_status` | Bottom-right in-match HUD showing `UNARMED`, `FLASHLIGHT`, etc. |
| `6` | `lobby_play` | Bottom-right lobby panel with `SEE DESTINATIONS`, `FILL SQUAD`, `PLAY` |
| `7` | `round_result_xp` | Only the small `current/needed XP` text on the result screen |

`round_result` should be large. `round_result_xp` should be tight.

## Files and folders

| Path | Purpose |
|---|---|
| `main.py` | Main tracker |
| `pick_region.py` | Region picker |
| `config.json` | Regions, saved profile state, and OCR settings |
| `learned_ocr.json` | Small local OCR learning/history file |
| `debug_captures/` | Debug screenshots from `F8` |
| `learning_samples/` | Optional OCR learning samples |

Debug captures are moved into `debug_captures/archive/<timestamp>/` whenever a new `F8` batch is saved.

## Troubleshooting

### The tracker starts in the lobby

Re-pick region `5 = weapon_status` so it only covers the in-match bottom-right HUD. It should not include the lobby `FILL SQUAD` or `PLAY` panel.

### The tracker does not stop in the lobby

Re-pick region `6 = lobby_play` and include the full bottom-right lobby panel, not only the yellow `PLAY` button.

### The result screen does not update level/XP

Use `F8` on the result screen and check the files in `debug_captures/`.

Then re-pick:

- `4 = round_result` around the full result panel
- `7 = round_result_xp` tightly around the `current/needed XP` text

### The live XP estimate is too high or too low

Live popup tracking is best-effort OCR. The result screen should correct the saved level/XP after the match.

## Notes

This project is intended as a local screen-reading helper. Keep it simple, keep it local, and do not use it to automate gameplay.
