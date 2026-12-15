"""근무시간 계산. 원본 앱(src-tauri/src/attendance/calc.rs·today.rs)의 규칙을 그대로 옮겼다."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .model import (
    EXCLUDED,
    IN_PROGRESS,
    INCOMPLETE,
    LEAVE,
    WORK,
    DayRow,
    NeedsRules,
    RawRow,
    Report,
    Summary,
    TodayPlan,
)
from .rules import ItemRule, builtin_rule, norm, resolve
from .timefmt import fmt_clock, fmt_hm

DAY_MIN = 480
EARLIEST_IN = 480  # 08:00
BREAK_AFTER = 840  # 14:00

STANDARD_NOTES = [
    "인정출근: 08:00 이전 출근은 08:00으로 조정",
    "휴게: 퇴근이 14:00 이후면 1시간 차감 (14:00 이전 퇴근은 차감 없음)",
    "4시간 가산: 오전반차·오후반차·생일휴가·단축(명절, 연휴 마지막날)·건강검진 (휴게 차감은 일반 근무와 동일)",
    "연차 또는 출퇴근 기록 없음: 8시간 인정 (근무일 포함)",
    "업무 중 휴게: 근태신청 시간만큼 추가 차감",
    "기준 근무시간: 근무일수 × 8시간",
]


def _clock(minutes: int | None) -> str | None:
    return None if minutes is None else fmt_clock(minutes)


def _append(note: str, extra: str) -> str:
    return extra if not note else f"{note} · {extra}"


def _period(rows: list[RawRow]) -> str:
    if not rows:
        return ""
    first = min(row.date for row in rows).strftime("%Y-%m")
    last = max(row.date for row in rows).strftime("%Y-%m")
    return first if first == last else f"{first} ~ {last}"


def analyze(rows: list[RawRow], custom: dict[str, ItemRule], today: date) -> Report | NeedsRules:
    unknown_items: list[str] = []
    unknown_norms: set[str] = set()
    resolved: list[tuple[RawRow, str, ItemRule]] = []
    for row in rows:
        if row.status != "정상근무" or row.date > today:
            continue
        normalized = norm(row.item)
        rule = resolve(normalized, custom)
        if rule is not None:
            resolved.append((row, normalized, rule))
        elif normalized not in unknown_norms:
            unknown_norms.add(normalized)
            unknown_items.append(row.item.strip())
    if unknown_items:
        return NeedsRules(unknown_items)

    day_rows: list[DayRow] = []
    actual_days = leave_days = total_min = 0
    in_progress_arrival: str | None = None
    in_progress_bonus = False
    custom_notes: list[str] = []
    noted_custom: set[str] = set()
    outing_used = False

    for row, normalized, rule in resolved:
        is_custom = builtin_rule(normalized) is None and normalized in custom
        if is_custom and normalized not in noted_custom:
            noted_custom.add(normalized)
            custom_notes.append(f"사용자 지정 '{row.item.strip()}': {rule.label}")
        date_text = row.date.strftime("%Y-%m-%d")
        item = row.item.strip()
        actual_in = _clock(row.actual_in)
        out_text = _clock(row.actual_out)
        recognized_in = None if row.actual_in is None else fmt_clock(max(row.actual_in, EARLIEST_IN))
        both_blank = row.actual_in is None and row.actual_out is None
        custom_day_note = f"사용자 지정: {rule.label}"

        if rule is ItemRule.EXCLUDE:
            day_rows.append(DayRow(date_text, row.weekday, item, EXCLUDED, actual_in, recognized_in,
                                   out_text, None, 0, 0, None, "계산 제외(사용자 지정)"))
            continue

        if rule is ItemRule.LEAVE_8H or both_blank:
            leave_days += 1
            total_min += DAY_MIN
            note = "연차 8시간" if normalized == "연차" else "출퇴근 기록 없음 → 연차 8시간"
            if is_custom:
                note = _append(note, custom_day_note)
            day_rows.append(DayRow(date_text, row.weekday, item, LEAVE, None, None, None, None,
                                   0, 0, DAY_MIN, note))
            continue

        if row.actual_in is None or row.actual_out is None:
            in_progress = row.date == today and row.actual_in is not None
            if in_progress:
                in_progress_arrival = fmt_clock(row.actual_in)
                in_progress_bonus = rule is ItemRule.BONUS_4H
            day_rows.append(DayRow(
                date_text, row.weekday, item, IN_PROGRESS if in_progress else INCOMPLETE,
                actual_in, recognized_in, out_text, None, 0, 0, None,
                "오늘 근무 중 — 계산 제외" if in_progress else "출퇴근 기록 불완전 — 계산 제외",
            ))
            continue

        out_min = row.actual_out
        if out_min < row.actual_in:
            out_min += 1440
        recognized_min = max(row.actual_in, EARLIEST_IN)
        worked_min = max(out_min - recognized_min, 0)
        break_min = 60 if out_min > BREAK_AFTER else 0
        additional_break = 0
        missing_request = False
        if rule is ItemRule.DEDUCT_REQUESTED:
            if row.req_start is not None and row.req_end is not None:
                additional_break = row.req_end - row.req_start
            else:
                missing_request = True
        break_min += additional_break
        outing_min = row.outing_min or 0
        bonus_min = 240 if rule is ItemRule.BONUS_4H else 0
        final_min = worked_min - break_min - outing_min + bonus_min
        total_min += final_min
        actual_days += 1

        note = ""
        if rule is ItemRule.DEDUCT_REQUESTED:
            note = _append(note, "근태신청 시간 없음 — 추가 차감 0" if missing_request
                           else f"업무 중 휴게 {fmt_hm(additional_break)} 추가 차감")
        if outing_min > 0:
            outing_used = True
            note = _append(note, f"외출 {fmt_hm(outing_min)} 추가 차감")
        if is_custom:
            note = _append(note, custom_day_note)
        day_rows.append(DayRow(date_text, row.weekday, item, WORK, actual_in, fmt_clock(recognized_min),
                               fmt_clock(out_min), worked_min, break_min, bonus_min, final_min, note))

    work_days = actual_days + leave_days
    target_min = work_days * DAY_MIN
    notes = list(STANDARD_NOTES)
    if outing_used:
        notes.append("외출: 엑셀의 제외시간 > 외출 시간을 추가 차감")
    notes.extend(custom_notes)
    return Report(
        period=_period(rows),
        rows=day_rows,
        summary=Summary(work_days, actual_days, leave_days, target_min, total_min, total_min - target_min),
        notes=notes,
        in_progress_arrival=in_progress_arrival,
        in_progress_bonus=in_progress_bonus,
    )


def plan_today(summary: Summary, arrival_min: int, bonus: bool) -> TodayPlan:
    """월 누적 부족/초과까지 반영한 오늘 퇴근 목표 (원본 앱의 「오늘 퇴근 목표」)."""
    needed_min = (summary.work_days + 1) * DAY_MIN - summary.total_min
    work_needed_min = needed_min - (240 if bonus else 0)
    recognized_min = max(arrival_min, EARLIEST_IN)
    already_met = work_needed_min <= 0
    leave_min = recognized_min + work_needed_min
    break_applied = not already_met and leave_min > BREAK_AFTER
    if break_applied:
        leave_min += 60
    return TodayPlan(
        needed_min=needed_min,
        work_needed_min=work_needed_min,
        recognized_in=fmt_clock(recognized_min),
        leave_at=None if already_met else fmt_clock(leave_min),
        break_applied=break_applied,
        already_met=already_met,
        half_day_notice=bonus,
    )


def eight_hour_leave(arrival_min: int, bonus: bool) -> int:
    """누적과 무관하게 오늘 하루 8시간(반차면 4시간)을 채우는 퇴근 시각(분)."""
    leave_min = max(arrival_min, EARLIEST_IN) + DAY_MIN - (240 if bonus else 0)
    if leave_min > BREAK_AFTER:
        leave_min += 60
    return leave_min


@dataclass
class WeekSummary:
    start: date
    end: date
    work_days: int
    leave_days: int
    target_min: int
    total_min: int
    diff_min: int
    in_progress: bool


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def summarize_weeks(rows: list[DayRow]) -> list[WeekSummary]:
    """일별 행을 월~일 주 단위로 묶는다. 근무·연차 행만 합계에 들어간다."""
    buckets: dict[date, list[DayRow]] = {}
    for row in rows:
        day = date.fromisoformat(row.date)
        buckets.setdefault(week_start(day), []).append(row)
    weeks = []
    for start in sorted(buckets):
        items = buckets[start]
        counted = [row for row in items if row.kind in (WORK, LEAVE)]
        total = sum(row.final_min or 0 for row in counted)
        target = len(counted) * DAY_MIN
        weeks.append(WeekSummary(
            start=start,
            end=start + timedelta(days=6),
            work_days=sum(1 for row in counted if row.kind == WORK),
            leave_days=sum(1 for row in counted if row.kind == LEAVE),
            target_min=target,
            total_min=total,
            diff_min=total - target,
            in_progress=any(row.kind == IN_PROGRESS for row in items),
        ))
    return weeks
