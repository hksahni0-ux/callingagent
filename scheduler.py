"""
UK timezone-aware call scheduler.

UK contacts are always in Europe/London timezone (auto-handles GMT/BST).
The agent running in India (Asia/Kolkata, UTC+5:30) checks whether the
current UK local time is within the configured calling window before
placing each call.
"""

import datetime
import logging
from typing import Optional

import pytz

import config

logger = logging.getLogger(__name__)

UK_TZ = pytz.timezone("Europe/London")
INDIA_TZ = pytz.timezone("Asia/Kolkata")

# Optional per-region preferred windows (UK local hour, inclusive).
# If a contact has a "best_time" note like "9-11am" it overrides these.
REGION_PREFERRED_WINDOWS: dict[str, tuple[int, int]] = {
    "London":       (9, 17),
    "South East":   (9, 17),
    "South West":   (9, 17),
    "Midlands":     (9, 17),
    "East Anglia":  (9, 17),
    "North West":   (9, 17),
    "North East":   (9, 17),
    "Yorkshire":    (9, 17),
    "Scotland":     (9, 16),   # slightly earlier for some Scottish offices
    "Wales":        (9, 17),
    "Northern Ireland": (9, 16),
}


def uk_now() -> datetime.datetime:
    return datetime.datetime.now(UK_TZ)


def india_now() -> datetime.datetime:
    return datetime.datetime.now(INDIA_TZ)


def is_uk_calling_hours() -> bool:
    """Returns True if current UK time is within configured calling hours."""
    now = uk_now()
    if now.strftime("%A") not in config.CALLING_DAYS:
        return False
    return config.CALLING_HOURS_START <= now.hour < config.CALLING_HOURS_END


def is_good_time_for_contact(contact: dict) -> bool:
    """
    Returns True if it's an appropriate time to call this specific contact
    based on their region and any preferred time window in their record.
    """
    if not is_uk_calling_hours():
        return False

    region = contact.get("region", "").strip()
    best_time_note = contact.get("best_time", "").strip()

    start_h, end_h = _parse_best_time(best_time_note) or _region_window(region)
    current_hour = uk_now().hour

    return start_h <= current_hour < end_h


def seconds_until_calling_hours() -> int:
    """How many seconds until the next UK calling window opens."""
    now = uk_now()
    target = now.replace(
        hour=config.CALLING_HOURS_START, minute=0, second=0, microsecond=0
    )

    # Advance to next weekday if needed
    for _ in range(8):
        if target <= now:
            target += datetime.timedelta(days=1)
        if target.strftime("%A") in config.CALLING_DAYS:
            break
        target += datetime.timedelta(days=1)

    return max(0, int((target - now).total_seconds()))


def next_calling_window_str() -> str:
    secs = seconds_until_calling_hours()
    if secs == 0:
        return "now"
    h, rem = divmod(secs, 3600)
    m = rem // 60
    local_time = india_now() + datetime.timedelta(seconds=secs)
    return (
        f"in {h}h {m}m "
        f"(your time: {local_time.strftime('%H:%M IST')})"
    )


def sort_contacts_by_priority(contacts: list[dict]) -> list[dict]:
    """
    Prioritise contacts whose preferred calling window is open right now,
    then sort by region to batch geographically.
    """
    now_h = uk_now().hour

    def priority(c: dict) -> tuple:
        best = c.get("best_time", "")
        region = c.get("region", "")
        window = _parse_best_time(best) or _region_window(region)
        in_window = 1 if window[0] <= now_h < window[1] else 0
        return (-in_window, region)

    return sorted(contacts, key=priority)


# ── helpers ──────────────────────────────────────────────────────────────────

def _region_window(region: str) -> tuple[int, int]:
    for key, window in REGION_PREFERRED_WINDOWS.items():
        if key.lower() in region.lower():
            return window
    return (config.CALLING_HOURS_START, config.CALLING_HOURS_END)


def _parse_best_time(note: str) -> Optional[tuple[int, int]]:
    """
    Parse strings like "9-11am", "2pm-4pm", "morning", "afternoon".
    Returns (start_hour, end_hour) in 24h or None if unparseable.
    """
    if not note:
        return None
    note_lower = note.lower().strip()
    if "morning" in note_lower:
        return (9, 12)
    if "afternoon" in note_lower:
        return (13, 17)
    if "lunch" in note_lower:
        return (12, 14)

    # Try "HH-HH" or "H-Hpm" style
    import re
    m = re.search(r"(\d{1,2})\s*[-–]\s*(\d{1,2})\s*(am|pm)?", note_lower)
    if m:
        start, end = int(m.group(1)), int(m.group(2))
        if m.group(3) == "pm" and start < 12:
            start += 12
        if m.group(3) == "pm" and end < 12:
            end += 12
        return (start, min(end, 17))

    return None
