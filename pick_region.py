import json
from pathlib import Path

import cv2
import mss
import numpy as np


BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "config.json"


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def screenshot():
    with mss.MSS() as sct:
        monitor = sct.monitors[1]
        img = np.array(sct.grab(monitor))

    return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)


def main():
    cfg = load_config()

    print()
    print("Which region do you want to set?")
    print("1 = profile_xp")
    print("2 = xp_popup")
    print("3 = returning_to_speranza")
    print("4 = round_result")
    print("5 = weapon_status")
    print("6 = lobby_play")
    print("7 = round_result_xp")
    print()

    choice = input("Choice: ").strip()

    mapping = {
        "1": "profile_xp",
        "2": "xp_popup",
        "3": "returning_to_speranza",
        "4": "round_result",
        "5": "weapon_status",
        "6": "lobby_play",
        "7": "round_result_xp"
    }

    region_name = mapping.get(choice)

    if not region_name:
        print("Invalid choice.")
        return

    img = screenshot()

    print()
    print("Drag the region, then press ENTER.")
    print("Press C to cancel.")
    print()

    roi = cv2.selectROI(f"Select region: {region_name}", img, showCrosshair=True, fromCenter=False)
    cv2.destroyAllWindows()

    x, y, w, h = roi

    if w <= 0 or h <= 0:
        print("Cancelled.")
        return

    cfg["regions"][region_name] = {
        "left": int(x),
        "top": int(y),
        "width": int(w),
        "height": int(h)
    }

    save_config(cfg)

    print()
    print(f"Saved {region_name}:")
    print(json.dumps(cfg["regions"][region_name], indent=2))


if __name__ == "__main__":
    main()