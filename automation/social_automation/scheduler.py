# -*- coding: utf-8 -*-
"""
tools/social_automation/scheduler.py
------------------------------------
Purpose:
    Deterministic schedule planner for social media clips.
    Calculates publication slots adhering strictly to optimal frequency rules:
    - Maximum 2 videos per day per platform.
    - Spaced by 6 hours (default: 12:30 and 18:30).
    - Timezone-aware (default: Africa/Lagos).
"""

from __future__ import annotations
import json
from datetime import datetime, timedelta, time
from pathlib import Path
from typing import Any, List, Dict

from .timezones import get_zone

# Standard optimal daily posting slots
DEFAULT_SLOTS = [
    time(12, 30),  # Slot 1: Mid-day peak (12:30 PM)
    time(18, 30),  # Slot 2: Evening peak (06:30 PM)
]
CONFIG_PATH = Path(__file__).with_name("tiktok_config.json")


def configured_slots() -> list[time]:
    """Load local TikTok post times instead of hard-coding user preferences."""
    if CONFIG_PATH.is_file():
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        values = config.get("slots")
        if isinstance(values, list) and values:
            return [time.fromisoformat(value) for value in values]
    return DEFAULT_SLOTS

def calculate_schedule_slots(
    clips: List[Dict[str, Any]],
    slots: List[time] | None = None,
    timezone_str: str = "Africa/Lagos",
    start_date: datetime | None = None,
    reserved_slots: set[str] | None = None,
) -> List[Dict[str, Any]]:
    """
    Distributes a list of video clips into consecutive time slots.
    
    Args:
        clips: List of clip dictionaries (must include at least an id/title).
        slots: Daily times for posting. Defaults to [12:30, 18:30] (2 posts/day).
        timezone_str: IANA timezone name.
        start_date: Starting datetime. Defaults to current time in specified timezone.
        
    Returns:
        List of clips augmented with schedule timestamps and slot metadata.
    """
    tz = get_zone(timezone_str)
    now = start_date or datetime.now(tz)
    slots = slots or configured_slots()
    reserved_slots = reserved_slots or set()
    slots_per_day = len(slots)
    
    scheduled_items = []
    
    # Determine the first available slot today or tomorrow
    current_date = now.date()
    current_slot_idx = 0
    
    # Start with the next slot at least 15 minutes ahead and not already reserved.
    found_first_slot = False
    for i, s in enumerate(slots):
        slot_dt = datetime.combine(current_date, s).replace(tzinfo=tz)
        slot_key = slot_dt.strftime("%Y-%m-%d %H:%M")
        if slot_dt > now + timedelta(minutes=15) and slot_key not in reserved_slots:
            current_slot_idx = i
            found_first_slot = True
            break
            
    if not found_first_slot:
        current_date += timedelta(days=1)
        current_slot_idx = 0
        while datetime.combine(current_date, slots[current_slot_idx]).replace(tzinfo=tz).strftime("%Y-%m-%d %H:%M") in reserved_slots:
            current_slot_idx += 1
            if current_slot_idx >= slots_per_day:
                current_slot_idx = 0
                current_date += timedelta(days=1)

    for idx, clip in enumerate(clips):
        target_slot_time = slots[current_slot_idx]
        scheduled_dt = datetime.combine(current_date, target_slot_time).replace(tzinfo=tz)
        if scheduled_dt > now + timedelta(days=10):
            raise ValueError("No TikTok Studio slots remain within the 10-day scheduling window.")
        
        scheduled_items.append({
            **clip,
            "order": idx + 1,
            "scheduled_datetime": scheduled_dt.isoformat(),
            "scheduled_date_str": scheduled_dt.strftime("%Y-%m-%d"),
            "scheduled_time_str": scheduled_dt.strftime("%H:%M"),
            "day_number": (current_date - now.date()).days + 1,
            "slot_index": current_slot_idx + 1,
            "timezone": timezone_str
        })
        
        # Advance to the next slot
        current_slot_idx += 1
        if current_slot_idx >= slots_per_day:
            current_slot_idx = 0
            current_date += timedelta(days=1)
        while datetime.combine(current_date, slots[current_slot_idx]).replace(tzinfo=tz).strftime("%Y-%m-%d %H:%M") in reserved_slots:
            current_slot_idx += 1
            if current_slot_idx >= slots_per_day:
                current_slot_idx = 0
                current_date += timedelta(days=1)
            
    return scheduled_items

if __name__ == "__main__":
    # Self-test demonstration
    sample_clips = [{"id": f"clip_{i}", "title": f"Mawitha Part {i}"} for i in range(1, 7)]
    planned = calculate_schedule_slots(sample_clips)
    print("Schedule demonstration (2 posts/day):")
    for item in planned:
        print(f"[{item['order']}] {item['title']} -> {item['scheduled_date_str']} at {item['scheduled_time_str']} (Day {item['day_number']}, Slot {item['slot_index']})")
