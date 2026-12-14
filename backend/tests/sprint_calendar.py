"""Relative calendars for the two seed sprints (fixture-owned, date-robust).

`db.DEFAULT_SPRINTS` ships a fixed calendar ("Sprint 14" = 2026-11-23,
"Sprint 15" = 2026-12-07). Once those windows end, every GET /api/sprints
date-converges them to 'closed' and the closed-target guard 400s every test
that creates a task on a seed sprint. The fixture layer therefore re-anchors
both seed sprint rows to today (see conftest `_reanchor_seed_sprints`):
"Sprint 14" is the sprint whose window contains today (active) and
"Sprint 15" the next one (planned, open).

Tests that need the seed dates/statuses import them from here instead of
hardcoding a calendar that goes stale. `working_day_end` is an independent
oracle for the Nth-working-day end-date rule (the app's own implementation
lives in db.sprint_end_date; this copy keeps the assertions independent).
"""
from datetime import date, timedelta
from typing import Dict, Optional

ACTIVE_SPRINT = "Sprint 14"
UPCOMING_SPRINT = "Sprint 15"
LENGTH_DAYS = 14
LEAD_DAYS = 7  # Sprint 14 starts a week before today
GAP_DAYS = 1  # Sprint 15 starts the day after Sprint 14 ends


def working_day_end(start_date: str, length_days: int) -> str:
    """End date of a sprint window: the Nth working day (Mon-Fri)."""
    current = date.fromisoformat(start_date)
    if current.weekday() == 5:  # Saturday -> Monday
        current += timedelta(days=2)
    elif current.weekday() == 6:  # Sunday -> Monday
        current += timedelta(days=1)
    remaining = length_days - 1
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current.isoformat()


def future_start(days_ahead: int = 28) -> str:
    """ISO date `days_ahead` days from today (scratch sprint windows)."""
    return (date.today() + timedelta(days=days_ahead)).isoformat()


def windows(today: Optional[date] = None) -> Dict[str, Dict[str, object]]:
    """Seed sprint rows re-anchored to `today` (defaults to date.today())."""
    today = today or date.today()
    start14 = today - timedelta(days=LEAD_DAYS)
    end14 = working_day_end(start14.isoformat(), LENGTH_DAYS)
    start15 = date.fromisoformat(end14) + timedelta(days=GAP_DAYS)
    return {
        ACTIVE_SPRINT: {
            "startDate": start14.isoformat(),
            "endDate": end14,
            "lengthDays": LENGTH_DAYS,
            "status": "active",
        },
        UPCOMING_SPRINT: {
            "startDate": start15.isoformat(),
            "endDate": working_day_end(start15.isoformat(), LENGTH_DAYS),
            "lengthDays": LENGTH_DAYS,
            "status": "planned",
        },
    }
