import json
import re
import time
from pathlib import Path
from queue import Empty, Queue

import cv2
import keyboard
import mss
import numpy as np
import pytesseract
from PIL import Image


APP_VERSION = "0.1.0"
BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "config.json"
LEARNED_PATH = BASE_DIR / "learned_ocr.json"
DEBUG_DIR = BASE_DIR / "debug_captures"
LEARNING_DIR = BASE_DIR / "learning_samples"

DEBUG_DIR.mkdir(exist_ok=True)
LEARNING_DIR.mkdir(exist_ok=True)


DEFAULT_CONFIG = {
    "tesseract_path": "C:\\Program Files\\Tesseract-OCR\\tesseract.exe",
    "ocr_interval_ms": 350,
    "regions": {
        "xp_popup": {"left": 5, "top": 323, "width": 244, "height": 452},
        "returning_to_speranza": {"left": 500, "top": 420, "width": 950, "height": 220},
        "round_result": {"left": 0, "top": 0, "width": 1850, "height": 760},
        "round_result_xp": {"left": 1500, "top": 230, "width": 350, "height": 70},
        "profile_xp": {"left": 1579, "top": 70, "width": 299, "height": 101},
        "weapon_status": {"left": 1491, "top": 744, "width": 429, "height": 289},
        "lobby_play": {"left": 1470, "top": 637, "width": 395, "height": 323},
    },
    "profile": {
        "level": 1,
        "current_xp": 0,
        "needed_xp": 10000,
    },
    "accepted_match_sources": [
        "scavenged",
        "searched",
        "looted",
        "opened",
        "breached",
        "explored",
        "damaged arc",
        "destroyed arc",
        "damaged raider",
        "knocked out raider",
        "knock out raider",
        "raider knocked",
        "raider assist",
        "assist",
    ],
    "accepted_round_sources": [
        "scavenged",
        "searched",
        "looted",
        "explored",
        "time on surface",
        "safer return bonus",
        "safe return bonus",
        "return bonus",
        "damaged arc",
        "destroyed arc",
        "damaged raider",
        "knocked out raider",
        "knock out raider",
    ],
    "debug": {
        "save_processed_images": True,
        "save_learning_samples": True,
    },
}

EMPTY_LEARNED = {
    "accepted_source_variants": [],
    "rejected_text": [],
    "round_results": [],
    "xp_popups": [],
}


def load_json(path, fallback):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else fallback.copy()
    except FileNotFoundError:
        return fallback.copy()
    except Exception:
        return fallback.copy()


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def merge_config(current, defaults):
    changed = False

    if not isinstance(current, dict):
        return json.loads(json.dumps(defaults)), True

    for key, value in defaults.items():
        if key not in current:
            current[key] = json.loads(json.dumps(value))
            changed = True
            continue

        if isinstance(value, dict) and isinstance(current[key], dict):
            current[key], sub_changed = merge_config(current[key], value)
            changed = changed or sub_changed

        if isinstance(value, list) and isinstance(current[key], list):
            for item in value:
                if item not in current[key]:
                    current[key].append(item)
                    changed = True

    return current, changed


def boot_config():
    cfg = load_json(CONFIG_PATH, DEFAULT_CONFIG)
    cfg, changed = merge_config(cfg, DEFAULT_CONFIG)

    if "profile" in cfg.get("regions", {}):
        del cfg["regions"]["profile"]
        changed = True

    if changed:
        save_json(CONFIG_PATH, cfg)
        print("[config] config.json was updated")

    return cfg


def boot_learned():
    learned = load_json(LEARNED_PATH, EMPTY_LEARNED)
    changed = False

    for key, value in EMPTY_LEARNED.items():
        if key not in learned or not isinstance(learned[key], list):
            learned[key] = value.copy()
            changed = True

    if changed:
        save_json(LEARNED_PATH, learned)

    return learned


cfg = boot_config()
learned = boot_learned()
pytesseract.pytesseract.tesseract_cmd = cfg["tesseract_path"]

state = {
    "running": True,
    "tracking_match": False,
    "level": int(cfg["profile"].get("level", 1)),
    "current_xp": int(cfg["profile"].get("current_xp", 0)),
    "needed_xp": int(cfg["profile"].get("needed_xp", 10000)),
    "match_xp": 0,
    "estimated_time_xp": 0,
    "match_started_at": None,
    "last_print": 0,
    "last_returning_detect": 0,
    "last_weapon_check": 0,
    "weapon_hud_seen_count": 0,
    "weapon_hud_missing_count": 0,
    "last_lobby_check": 0,
    "lobby_seen_count": 0,
    "auto_start_blocked_until": 0,
    "last_result_check": 0,
    "result_seen_count": 0,
    "last_saved_result_key": "",
}

recent_xp_events = []
hotkey_actions = Queue()


def clean_number(raw):
    text = str(raw or "").replace(",", "").replace(".", "").replace(" ", "").strip()
    return int(text) if text.isdigit() else None


def grab_region(region_name):
    region = cfg["regions"][region_name]
    monitor = {
        "left": int(region["left"]),
        "top": int(region["top"]),
        "width": int(region["width"]),
        "height": int(region["height"]),
    }

    with mss.MSS() as sct:
        img = np.array(sct.grab(monitor))

    return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)


def preprocess_light_text(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    _, thresh = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY)
    return thresh


def preprocess_yellow_text(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    lower_yellow = np.array([15, 70, 90])
    upper_yellow = np.array([45, 255, 255])
    yellow = cv2.inRange(hsv, lower_yellow, upper_yellow)
    yellow = cv2.resize(yellow, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    kernel = np.ones((2, 2), np.uint8)
    return cv2.dilate(yellow, kernel, iterations=1)


def find_xp_popup_crop(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    lower_yellow = np.array([15, 70, 90])
    upper_yellow = np.array([45, 255, 255])
    mask = cv2.inRange(hsv, lower_yellow, upper_yellow)

    if cv2.countNonZero(mask) < 250:
        return None, mask

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []

    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w * h >= 60:
            boxes.append((x, y, w, h))

    if not boxes:
        return None, mask

    min_x = max(min(x for x, y, w, h in boxes) - 8, 0)
    min_y = max(min(y for x, y, w, h in boxes) - 8, 0)
    max_x = min(max(x + w for x, y, w, h in boxes) + 8, img.shape[1])
    max_y = min(max(y + h for x, y, w, h in boxes) + 8, img.shape[0])

    crop = img[min_y:max_y, min_x:max_x]
    return (crop if crop.size else None), mask


def ocr(img, mode="normal"):
    if mode == "xp_popup":
        popup_crop, mask = find_xp_popup_crop(img)
        if popup_crop is None:
            return "", mask
        processed = preprocess_yellow_text(popup_crop)
        config = "--psm 7 -c tessedit_char_whitelist=XPxp0123456789+.,:-RrOoIiLl "
    elif mode == "digits":
        processed = preprocess_light_text(img)
        config = "--psm 7 -c tessedit_char_whitelist=0123456789,./XPxp "
    else:
        processed = preprocess_light_text(img)
        config = "--psm 6"

    text = pytesseract.image_to_string(Image.fromarray(processed), config=config)
    return text.strip(), processed


def archive_debug_captures():
    files = [p for p in DEBUG_DIR.iterdir() if p.is_file() and p.name.lower() != ".gitkeep"]
    if not files:
        return

    archive_dir = DEBUG_DIR / "archive" / time.strftime("%Y-%m-%d_%H-%M-%S")
    archive_dir.mkdir(parents=True, exist_ok=True)

    for file_path in files:
        target = archive_dir / file_path.name
        if target.exists():
            target = archive_dir / f"{file_path.stem}_{int(time.time() * 1000)}{file_path.suffix}"
        file_path.rename(target)

    print(f"[debug] archived old captures to {archive_dir}")


def save_debug(region_name, mode="normal", archive_first=False):
    if archive_first:
        archive_debug_captures()

    img = grab_region(region_name)
    text, processed = ocr(img, mode=mode)
    ts = int(time.time() * 1000)

    raw_path = DEBUG_DIR / f"{region_name}_{ts}_raw.png"
    cv2.imwrite(str(raw_path), img)

    if cfg.get("debug", {}).get("save_processed_images", True) and processed is not None:
        processed_path = DEBUG_DIR / f"{region_name}_{ts}_processed.png"
        cv2.imwrite(str(processed_path), processed)

    txt_path = DEBUG_DIR / f"{region_name}_{ts}.txt"
    txt_path.write_text(text, encoding="utf-8")

    print(f"[debug] saved {region_name}")
    print(text if text else "(nothing read)")
    print()


def parse_profile_xp(text):
    raw = str(text or "")
    level = None
    current_xp = None
    needed_xp = None

    level_text = raw.upper().replace("O", "0").replace("I", "1")
    level_patterns = [
        r"\bLEVEL\s*([0-9]{1,3})\b",
        r"\bLEV[E3]L\s*([0-9]{1,3})\b",
        r"\bLVL\s*([0-9]{1,3})\b",
    ]

    for pattern in level_patterns:
        match = re.search(pattern, level_text, re.IGNORECASE)
        if match:
            level = clean_number(match.group(1))
            break

    xp_match = re.search(
        r"([0-9][0-9,\.\s]{0,8})\s*/\s*([0-9][0-9,\.\s]{0,8})\s*XP",
        raw,
        re.IGNORECASE,
    )

    if not xp_match:
        xp_match = re.search(r"([0-9][0-9,\.\s]{0,8})\s*/\s*([0-9][0-9,\.\s]{0,8})", raw)

    if xp_match:
        current_xp = clean_number(xp_match.group(1))
        needed_xp = clean_number(xp_match.group(2))

    return level, current_xp, needed_xp


def is_sane_profile_read(level, current_xp, needed_xp):
    if current_xp is None or needed_xp is None:
        return False, "missing XP numbers"
    if needed_xp <= 0:
        return False, "needed XP was zero or negative"
    if current_xp > needed_xp:
        return False, f"current XP {current_xp:,} is above needed XP {needed_xp:,}"
    if level is not None and not (1 <= level <= 500):
        return False, f"level {level} looks wrong"
    return True, "ok"


def parse_xp_popup(text):
    raw = str(text or "").strip()
    if not raw:
        return []

    clean = raw.upper().replace("O", "0").replace("L", "1").replace("|", "1")
    clean = re.sub(r"\s+", " ", clean)

    patterns = [
        r"\bXP\s*[\+\.\-:]?\s*([0-9][0-9,\.]{1,6})",
        r"\bX\s*[\+\.\-:]?\s*([0-9][0-9,\.]{1,6})",
        r"\+\s*([0-9][0-9,\.]{1,6})",
        r"[\.:]\s*([0-9][0-9,\.]{1,6})",
    ]

    for pattern in patterns:
        values = []
        for match in re.finditer(pattern, clean, re.IGNORECASE):
            digits = re.sub(r"[^0-9]", "", match.group(1))
            if digits:
                value = int(digits)
                if 25 <= value < 50000:
                    values.append(value)
        if values:
            return [values[0]]

    for group in re.findall(r"[0-9][0-9,\.]{1,6}", clean):
        digits = re.sub(r"[^0-9]", "", group)
        if digits:
            value = int(digits)
            if 25 <= value < 50000:
                return [value]

    return []


def normalize_ocr_words(text):
    clean = str(text or "").lower()
    for old, new in {"0": "o", "1": "l", "|": "l", "5": "s", "$": "s", "@": "a"}.items():
        clean = clean.replace(old, new)
    clean = re.sub(r"[^a-z\s]", " ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def has_accepted_source(text, source_list_name):
    clean = normalize_ocr_words(text)
    accepted = list(cfg.get(source_list_name, [])) + learned.get("accepted_source_variants", [])

    for source in accepted:
        source_clean = normalize_ocr_words(source)
        if source_clean and source_clean in clean:
            return True, source

    return False, None


def looks_like_valid_low_xp_popup(value_text, context_text, gains):
    if not gains:
        return False

    value = gains[0]
    if not (25 <= value <= 1500):
        return False

    raw = f"{value_text} {context_text}".upper().replace("O", "0").replace("L", "1").replace("|", "1")
    has_xp_marker = "XP" in raw or "X+" in raw or bool(re.search(r"\+\s*[0-9]{2,4}", raw))
    context_clean = normalize_ocr_words(context_text)
    has_source_hint = any(
        word in context_clean
        for word in ["arc", "raider", "scav", "search", "loot", "damage", "damaged", "destroy", "destroyed", "explored"]
    )

    return has_xp_marker or has_source_hint


def clamp_or_repair_popup_value(value, source, raw_text):
    source_clean = normalize_ocr_words(source)
    raw = str(raw_text or "")
    digits = re.sub(r"[^0-9]", "", raw)

    if 3000 <= value <= 4999 and len(digits) >= 4 and digits[0] == "4":
        repaired = int(digits[1:])
        if 25 <= repaired <= 1500:
            print(f"[xp repair] {value:,} -> {repaired:,} from OCR {raw!r}")
            return repaired

    if value >= 3000 and source_clean in ["scavenged", "searched", "looted", "opened", "breached"]:
        print(f"[xp ignored] suspicious {source} value {value:,} from OCR {raw!r}")
        return None

    combat_sources = [
        "damaged arc",
        "destroyed arc",
        "damaged raider",
        "knocked out raider",
        "raider assist",
        "unknown xp popup",
    ]

    if any(src in source_clean for src in combat_sources):
        if 25 <= value <= 2500:
            return value
        print(f"[xp ignored] suspicious combat value {value:,} from OCR {raw!r}")
        return None

    if value > 2500:
        print(f"[xp ignored] suspicious value {value:,} from OCR {raw!r}")
        return None

    return value


def ocr_xp_popup_context(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    _, thresh = cv2.threshold(gray, 125, 255, cv2.THRESH_BINARY)
    text = pytesseract.image_to_string(Image.fromarray(thresh), config="--psm 6")
    return text.strip()


def save_learning_sample(kind, raw_text, parsed=None):
    if not cfg.get("debug", {}).get("save_learning_samples", True):
        return

    entry = {
        "time": int(time.time()),
        "kind": kind,
        "raw_text": str(raw_text or ""),
        "parsed": parsed or {},
    }

    if kind == "xp_popup":
        learned["xp_popups"].append(entry)
        learned["xp_popups"] = learned["xp_popups"][-200:]
    elif kind == "round_result":
        learned["round_results"].append(entry)
        learned["round_results"] = learned["round_results"][-100:]
    else:
        learned["rejected_text"].append(entry)
        learned["rejected_text"] = learned["rejected_text"][-200:]

    save_json(LEARNED_PATH, learned)


def maybe_learn_source_from_round_result(text):
    changed = False

    for line in str(text or "").splitlines():
        if "XP" not in line.upper():
            continue
        if "/" in line or "ROUND TOTAL" in line.upper():
            continue

        label_part = re.sub(r"[0-9,\.\s]+XP.*$", "", line, flags=re.IGNORECASE)
        label_part = normalize_ocr_words(label_part)

        if len(label_part) < 4:
            continue

        known, _ = has_accepted_source(label_part, "accepted_round_sources")
        if known:
            continue

        if label_part not in learned["accepted_source_variants"]:
            learned["accepted_source_variants"].append(label_part)
            learned["accepted_source_variants"] = learned["accepted_source_variants"][-100:]
            changed = True
            print(f"[learned] new XP source variant: {label_part!r}")

    if changed:
        save_json(LEARNED_PATH, learned)


def is_duplicate_xp(value):
    now = time.time()

    while recent_xp_events and now - recent_xp_events[0]["time"] > 4.0:
        recent_xp_events.pop(0)

    for event in recent_xp_events:
        if event["value"] == value and now - event["time"] < 3.0:
            return True

    recent_xp_events.append({"value": value, "time": now})
    return False


def detect_weapon_hud(text):
    clean = str(text or "").upper()

    if any(word in clean for word in ["FILL SQUAD", "SQUAD", "PLAY", "CROSSPLAY", "DESTINATIONS", "SEE DESTINATIONS"]):
        return False

    has_unarmed = "UNARMED" in clean or "UNAR" in clean or "UNARM" in clean
    has_flashlight = "FLASHLIGHT" in clean or "FLASH" in clean or "LIGHT" in clean
    has_hotkeys = re.search(r"\bH\b", clean) is not None and re.search(r"\bF\b", clean) is not None

    return has_unarmed and (has_flashlight or has_hotkeys)


def detect_lobby_play_button(text):
    clean = str(text or "").upper()
    has_play = "PLAY" in clean or "PL4Y" in clean or "PIAY" in clean
    has_squad = "FILL SQUAD" in clean or "SQUAD" in clean
    has_destinations = "SEE DESTINATIONS" in clean or "DESTINATIONS" in clean
    has_crossplay = "CROSSPLAY" in clean or "CROSS" in clean
    return has_play and (has_squad or has_destinations or has_crossplay)


def detect_returning_to_speranza(text):
    clean = str(text or "").upper()
    has_returning = "RETURNING" in clean or "RETURN" in clean or "RETUR" in clean
    has_speranza = "SPERANZA" in clean or "SPER" in clean or "SPERAN" in clean
    return has_returning and has_speranza


def is_round_result_complete(text):
    clean = str(text or "").upper()
    has_round_total = "ROUND TOTAL" in clean or "R0UND TOTAL" in clean
    has_bonus_item = "BONUS ITEM" in clean or "B0NUS ITEM" in clean
    has_merits = "MERITS" in clean or "MER1TS" in clean or "MERLTS" in clean
    return has_round_total and has_bonus_item and has_merits


def looks_like_round_result_screen(text):
    clean = str(text or "").upper()
    has_level = "LEVEL" in clean or "LEV" in clean
    has_round_total = "ROUND TOTAL" in clean or "R0UND TOTAL" in clean
    has_xp_rows = any(row in clean for row in ["SCAVENGED", "DAMAGED ARC", "DESTROYED ARC", "TIME ON SURFACE"])
    return has_level and has_round_total and has_xp_rows


def update_time_on_surface_estimate():
    if not state.get("tracking_match"):
        return

    started = state.get("match_started_at")
    if not started:
        return

    elapsed_seconds = max(0, int(time.time() - started))
    state["estimated_time_xp"] = elapsed_seconds * 3


def print_status(reason=None):
    update_time_on_surface_estimate()

    projected_match_total = state["match_xp"] + state.get("estimated_time_xp", 0)
    projected = state["current_xp"] + projected_match_total
    remaining = max(state["needed_xp"] - projected, 0)

    print()
    print("========== ARC LEVEL TRACKER ==========")
    if reason:
        print(f"Reason:          {reason}")
    print(f"OCR:             {'ON' if state['running'] else 'PAUSED'}")
    print(f"Match tracking:  {'ON' if state['tracking_match'] else 'OFF'}")
    print(f"Level:           {state['level']}")
    print(f"Start XP:        {state['current_xp']:,} / {state['needed_xp']:,}")
    print(f"Popup XP:        +{state['match_xp']:,}")

    if state.get("tracking_match") or state.get("estimated_time_xp", 0):
        print(f"Est. time XP:    +{state.get('estimated_time_xp', 0):,}")

    print(f"Projected XP:    {projected:,} / {state['needed_xp']:,}")
    print(f"XP to next:      {remaining:,}")

    if remaining == 0:
        print("Next level:      reached / should level up after round")

    print("=======================================")
    print()


def save_profile(level, current_xp, needed_xp):
    state["level"] = level
    state["current_xp"] = current_xp
    state["needed_xp"] = needed_xp
    cfg["profile"]["level"] = level
    cfg["profile"]["current_xp"] = current_xp
    cfg["profile"]["needed_xp"] = needed_xp
    save_json(CONFIG_PATH, cfg)


def read_profile_from_hover():
    img = grab_region("profile_xp")
    text, _ = ocr(img, mode="normal")
    level, current_xp, needed_xp = parse_profile_xp(text)

    print("[profile OCR]")
    print(text if text else "(nothing read)")

    changed = False

    if level is not None:
        state["level"] = level
        cfg["profile"]["level"] = level
        changed = True

    if current_xp is not None and needed_xp is not None:
        sane, reason = is_sane_profile_read(level, current_xp, needed_xp)
        if sane:
            state["current_xp"] = current_xp
            state["needed_xp"] = needed_xp
            cfg["profile"]["current_xp"] = current_xp
            cfg["profile"]["needed_xp"] = needed_xp
            changed = True
            print(f"[profile parsed] LEVEL {state['level']} - {current_xp:,}/{needed_xp:,} XP")
        else:
            print(f"[profile] ignored bad read: {reason}")

    if changed:
        save_json(CONFIG_PATH, cfg)
        print_status("profile XP updated")
    else:
        print("[profile] nothing useful was read")


def start_match_tracking(reason="match tracking started"):
    state["tracking_match"] = True
    state["match_xp"] = 0
    state["estimated_time_xp"] = 0
    state["match_started_at"] = time.time()
    recent_xp_events.clear()
    print_status(reason)


def stop_match_tracking(reason="match tracking stopped"):
    update_time_on_surface_estimate()
    state["tracking_match"] = False
    state["auto_start_blocked_until"] = time.time() + 20
    print_status(reason)


def update_xp_popup_tracking():
    img = grab_region("xp_popup")
    value_text, _ = ocr(img, mode="xp_popup")

    if not value_text:
        return

    gains = parse_xp_popup(value_text)
    if not gains:
        save_learning_sample("rejected_popup", value_text)
        return

    context_text = ocr_xp_popup_context(img)
    accepted, source = has_accepted_source(context_text, "accepted_match_sources")

    if not accepted:
        if looks_like_valid_low_xp_popup(value_text, context_text, gains):
            context_clean = normalize_ocr_words(context_text)
            accepted = True
            if "arc" in context_clean:
                source = "damaged arc"
            elif "raid" in context_clean:
                source = "damaged raider"
            elif "scav" in context_clean or "loot" in context_clean or "search" in context_clean:
                source = "scavenged"
            else:
                source = "unknown xp popup"
            print(f"[xp accepted fallback] value={value_text!r} context={context_text!r} source={source!r}")
        else:
            save_learning_sample("rejected_popup", context_text, {"value_text": value_text, "gains": gains})
            if any(word in context_text.lower() for word in ["xp", "scav", "arc", "raid", "surface", "return"]):
                print(f"[xp ignored] value={value_text!r} context={context_text!r}")
            return

    for raw_value in gains:
        value = clamp_or_repair_popup_value(raw_value, source, value_text)
        if value is None or is_duplicate_xp(value):
            continue

        state["match_xp"] += value
        save_learning_sample("xp_popup", context_text, {"value_text": value_text, "value": value, "source": source})
        print(f"[xp popup] +{value:,} XP ({source})")
        print_status("XP popup detected")


def update_returning_detection():
    img = grab_region("returning_to_speranza")
    text, _ = ocr(img, mode="normal")

    if not detect_returning_to_speranza(text):
        return

    now = time.time()
    if now - state["last_returning_detect"] < 3.0:
        stop_match_tracking("RETURNING TO SPERANZA detected")
    else:
        state["last_returning_detect"] = now
        print("[detect] possible RETURNING TO SPERANZA")


def read_round_result_screen(auto=False):
    img = grab_region("round_result")
    text, _ = ocr(img, mode="normal")

    if not auto:
        print("[round result OCR]")
        print(text if text else "(nothing read)")

    if not is_round_result_complete(text):
        if not auto:
            print("[round result] waiting for BONUS ITEM: MERITS before saving")
        return False

    maybe_learn_source_from_round_result(text)
    level, full_current, full_needed = parse_profile_xp(text)

    xp_img = grab_region("round_result_xp")
    xp_text, _ = ocr(xp_img, mode="digits")
    _, crop_current, crop_needed = parse_profile_xp(xp_text)

    if not auto:
        print("[round result XP OCR]")
        print(xp_text if xp_text else "(nothing read)")

    current_xp = crop_current if crop_current is not None else full_current
    needed_xp = crop_needed if crop_needed is not None else full_needed

    if level is None:
        if not auto:
            print("[round result] level was not read")
        return False

    if current_xp is None or needed_xp is None:
        if not auto:
            print("[round result] XP was not read")
        return False

    sane, reason = is_sane_profile_read(level, current_xp, needed_xp)
    if not sane:
        if not auto:
            print(f"[round result] ignored bad read: {reason}")
        return False

    result_key = f"{level}:{current_xp}:{needed_xp}"
    if state.get("last_saved_result_key") == result_key:
        return False

    state["last_saved_result_key"] = result_key
    save_profile(level, current_xp, needed_xp)
    save_learning_sample("round_result", text, {"level": level, "current_xp": current_xp, "needed_xp": needed_xp})

    state["match_xp"] = 0
    state["estimated_time_xp"] = 0
    recent_xp_events.clear()
    print_status("round result updated profile XP")
    return True


def update_auto_round_result_read():
    if state["tracking_match"]:
        return

    now = time.time()
    if now - state["last_result_check"] < 1.0:
        return

    state["last_result_check"] = now
    img = grab_region("round_result")
    text, _ = ocr(img, mode="normal")

    if not looks_like_round_result_screen(text) or not is_round_result_complete(text):
        state["result_seen_count"] = 0
        return

    state["result_seen_count"] += 1
    if state["result_seen_count"] >= 2:
        if read_round_result_screen(auto=True):
            state["result_seen_count"] = 0
            state["auto_start_blocked_until"] = time.time() + 20


def update_auto_lobby_stop():
    if not state["tracking_match"]:
        return

    now = time.time()
    if now - state["last_lobby_check"] < 1.0:
        return

    state["last_lobby_check"] = now
    weapon_text, _ = ocr(grab_region("weapon_status"), mode="normal")
    lobby_text, _ = ocr(grab_region("lobby_play"), mode="normal")

    if detect_weapon_hud(weapon_text):
        state["weapon_hud_missing_count"] = 0
        state["lobby_seen_count"] = 0
        return

    state["weapon_hud_missing_count"] += 1

    if detect_lobby_play_button(lobby_text):
        state["lobby_seen_count"] += 1
    else:
        state["lobby_seen_count"] = 0

    if state["lobby_seen_count"] >= 2:
        stop_match_tracking("lobby PLAY button detected")
        state["weapon_hud_missing_count"] = 0
        state["lobby_seen_count"] = 0


def update_auto_match_start():
    if state["tracking_match"] or time.time() < state.get("auto_start_blocked_until", 0):
        return

    now = time.time()
    if now - state["last_weapon_check"] < 1.0:
        return

    state["last_weapon_check"] = now
    lobby_text, _ = ocr(grab_region("lobby_play"), mode="normal")
    if detect_lobby_play_button(lobby_text):
        state["weapon_hud_seen_count"] = 0
        return

    weapon_text, _ = ocr(grab_region("weapon_status"), mode="normal")
    if detect_weapon_hud(weapon_text):
        state["weapon_hud_seen_count"] += 1
        if state["weapon_hud_seen_count"] >= 2:
            start_match_tracking("auto-detected in-match HUD")
            state["weapon_hud_seen_count"] = 0
    else:
        state["weapon_hud_seen_count"] = 0


def queue_hotkey(action):
    hotkey_actions.put(action)


def register_hotkeys():
    keyboard.add_hotkey("f6", lambda: queue_hotkey("profile"))
    keyboard.add_hotkey("f7", lambda: queue_hotkey("start_match"))
    keyboard.add_hotkey("f8", lambda: queue_hotkey("debug"))
    keyboard.add_hotkey("f9", lambda: queue_hotkey("toggle_ocr"))
    keyboard.add_hotkey("f10", lambda: queue_hotkey("round_result"))


def process_hotkey_actions():
    did_action = False

    while True:
        try:
            action = hotkey_actions.get_nowait()
        except Empty:
            break

        did_action = True

        if action == "profile":
            read_profile_from_hover()
        elif action == "start_match":
            start_match_tracking("manual match tracking started")
        elif action == "debug":
            save_debug("profile_xp", mode="normal", archive_first=True)
            save_debug("xp_popup", mode="xp_popup")
            save_debug("returning_to_speranza", mode="normal")
            save_debug("round_result", mode="normal")
            save_debug("round_result_xp", mode="digits")
            save_debug("weapon_status", mode="normal")
            save_debug("lobby_play", mode="normal")
        elif action == "toggle_ocr":
            state["running"] = not state["running"]
            print_status("OCR toggled")
        elif action == "round_result":
            read_round_result_screen(auto=False)

    return did_action


def main():
    print()
    print(f"ARC Level Tracker v{APP_VERSION}")
    print("----------------------")
    print("F6  = read profile XP from hover popup")
    print("F7  = start/reset match tracking")
    print("F8  = save debug captures")
    print("F9  = pause/resume OCR")
    print("F10 = read round result screen / update real XP")
    print("CTRL+C = quit")
    print()

    print_status("started")
    register_hotkeys()

    while True:
        if process_hotkey_actions():
            time.sleep(0.1)

        if not state["running"]:
            time.sleep(0.1)
            continue

        if state["tracking_match"]:
            update_xp_popup_tracking()
            update_returning_detection()
            update_auto_lobby_stop()
        else:
            update_auto_round_result_read()
            update_auto_match_start()

        now = time.time()
        if now - state["last_print"] > 60:
            state["last_print"] = now
            print_status()

        time.sleep(cfg.get("ocr_interval_ms", 350) / 1000)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
        print("[exit] stopped")
