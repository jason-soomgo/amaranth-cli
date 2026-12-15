"""계산 입력·결과 자료형."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class RawRow:
    date: date
    weekday: str
    status: str
    item: str
    req_start: int | None = None
    req_end: int | None = None
    outing_min: int | None = None
    actual_in: int | None = None
    actual_out: int | None = None


# DayRow.kind 값
WORK = "work"
LEAVE = "leave"
IN_PROGRESS = "inProgress"
INCOMPLETE = "incomplete"
EXCLUDED = "excluded"


@dataclass
class DayRow:
    date: str
    weekday: str
    item: str
    kind: str
    actual_in: str | None
    recognized_in: str | None
    out: str | None
    worked_min: int | None
    break_min: int
    bonus_min: int
    final_min: int | None
    note: str


@dataclass
class Summary:
    work_days: int
    actual_days: int
    leave_days: int
    target_min: int
    total_min: int
    diff_min: int


@dataclass
class Report:
    period: str
    rows: list[DayRow]
    summary: Summary
    notes: list[str]
    in_progress_arrival: str | None = None
    in_progress_bonus: bool = False


@dataclass
class NeedsRules:
    unknown_items: list[str] = field(default_factory=list)


@dataclass
class TodayPlan:
    needed_min: int
    work_needed_min: int
    recognized_in: str
    leave_at: str | None
    break_applied: bool
    already_met: bool
    half_day_notice: bool
