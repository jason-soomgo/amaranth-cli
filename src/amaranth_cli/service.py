"""세션 재시도·조회·계산을 묶는다. 출력 형식과 무관한 결과 자료를 만든다."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable, TypeVar

from . import groupware
from .calc import DAY_MIN, EARLIEST_IN, BREAK_AFTER, analyze, eight_hour_leave, plan_today, summarize_weeks
from .groupware import Session, Unauthorized
from .model import NeedsRules, RawRow, Report, TodayPlan
from .rules import load_rules
from .session import load_session, login, rules_path, save_session
from .timefmt import fmt_clock

T = TypeVar("T")


class RulesRequired(Exception):
    def __init__(self, unknown_items: list[str]):
        super().__init__("처리 규칙이 없는 근태항목이 있습니다: " + ", ".join(unknown_items))
        self.unknown_items = unknown_items


def with_session(call: Callable[[Session], T], interactive: bool) -> T:
    session = load_session() or login(interactive=interactive)
    try:
        return call(session)
    except Unauthorized:
        save_session(None)
        session = login(interactive=interactive, rejected_token=session.token)
        return call(session)


def now() -> datetime:
    return datetime.now()


def resolve_month(text: str | None) -> date:
    current = now().date().replace(day=1)
    if text is None:
        return current
    try:
        month = datetime.strptime(text, "%Y-%m").date()
    except ValueError as error:
        raise ValueError("조회할 달 형식이 올바르지 않습니다 (YYYY-MM)") from error
    if month > current:
        raise ValueError("이번 달 이후는 조회할 수 없습니다")
    return month


def _analyze(rows: list[RawRow], today: date) -> Report:
    result = analyze(rows, load_rules(rules_path()), today)
    if isinstance(result, NeedsRules):
        raise RulesRequired(result.unknown_items)
    return result


@dataclass
class TodayInfo:
    date: str
    arrival: str | None
    arrival_source: str  # groupware | manual | none
    recognized_in: str | None = None
    bonus: bool = False
    worked_so_far_min: int | None = None
    eight_hour_leave_at: str | None = None
    eight_hour_remaining_min: int | None = None
    plan: TodayPlan | None = None
    plan_remaining_min: int | None = None
    notices: list[str] = field(default_factory=list)


@dataclass
class MonthResult:
    month: str
    report: Report
    weeks: list
    today: TodayInfo | None


def _today_info(report: Report, today_arrival: int | None, arrival_override: int | None,
                bonus_override: bool | None, current: datetime) -> TodayInfo:
    today = current.date()
    arrival = arrival_override
    source = "manual" if arrival is not None else "none"
    if arrival is None and report.in_progress_arrival:
        hour, minute = report.in_progress_arrival.split(":")
        arrival, source = int(hour) * 60 + int(minute), "groupware"
    if arrival is None and today_arrival is not None:
        arrival, source = today_arrival, "groupware"
    bonus = report.in_progress_bonus if bonus_override is None else bonus_override
    info = TodayInfo(date=today.isoformat(), arrival=None if arrival is None else fmt_clock(arrival),
                     arrival_source=source, bonus=bonus)
    if arrival is None:
        info.notices.append("오늘 출근 기록이 없습니다. `--arrival HH:MM` 으로 직접 넣을 수 있습니다.")
        return info

    now_min = current.hour * 60 + current.minute
    recognized = max(arrival, EARLIEST_IN)
    info.recognized_in = fmt_clock(recognized)
    worked = max(now_min - recognized, 0) - (60 if now_min > BREAK_AFTER else 0)
    info.worked_so_far_min = max(worked, 0)

    eight = eight_hour_leave(arrival, bonus)
    info.eight_hour_leave_at = fmt_clock(eight)
    info.eight_hour_remaining_min = eight - now_min

    plan = plan_today(report.summary, arrival, bonus)
    info.plan = plan
    if plan.leave_at:
        leave_min = recognized + plan.work_needed_min + (60 if plan.break_applied else 0)
        info.plan_remaining_min = leave_min - now_min
    if bonus:
        info.notices.append("14:00 이전에 퇴근하면 휴게 1시간이 차감되지 않습니다.")
    return info


def _fetch_month_rows(month: date, want_today: bool, interactive: bool) -> tuple[list[RawRow], int | None]:
    today = now().date()

    def call(session: Session):
        rows = groupware.fetch_detail(session, month)
        arrival = groupware.fetch_today_arrival(session, today) if want_today else None
        return rows, arrival

    return with_session(call, interactive)


def month_result(month_text: str | None = None, *, arrival: int | None = None, bonus: bool | None = None,
                 interactive: bool = True) -> MonthResult:
    month = resolve_month(month_text)
    current = now()
    is_current = month == current.date().replace(day=1)
    rows, today_arrival = _fetch_month_rows(month, is_current, interactive)
    report = _analyze(rows, current.date())
    # 출결 상세에는 오늘 행이 없으므로 메인 화면의 오늘 출근 기록으로 채운다 (원본 앱과 같다).
    if (today_arrival is not None and report.in_progress_arrival is None
            and not any(row.date == current.date() for row in rows)):
        report.in_progress_arrival = fmt_clock(today_arrival)
    report.period = month.strftime("%Y-%m")
    today = _today_info(report, today_arrival, arrival, bonus, current) if is_current else None
    return MonthResult(month=report.period, report=report, weeks=summarize_weeks(report.rows), today=today)


@dataclass
class WeekResult:
    start: str
    end: str
    report: Report


def week_result(day_text: str | None = None, *, interactive: bool = True) -> WeekResult:
    current = now()
    day = current.date() if day_text is None else date.fromisoformat(day_text)
    if day > current.date():
        raise ValueError("오늘 이후 주는 조회할 수 없습니다")
    start = day - timedelta(days=day.weekday())
    end = start + timedelta(days=6)
    months = sorted({start.replace(day=1), min(end, current.date()).replace(day=1)})

    def call(session: Session):
        rows: list[RawRow] = []
        for month in months:
            rows.extend(groupware.fetch_detail(session, month))
        return rows

    rows = [row for row in with_session(call, interactive) if start <= row.date <= end]
    report = _analyze(rows, current.date())
    report.period = f"{start.isoformat()} ~ {end.isoformat()}"
    return WeekResult(start=start.isoformat(), end=end.isoformat(), report=report)


@dataclass
class PunchResult:
    kind: str  # in | out
    done: bool  # False 면 --dry-run 으로 확인만 했다
    arrival: str | None
    leave: str | None


PUNCH_LABEL = {"in": "출근", "out": "퇴근"}


def punch(kind: str, *, force: bool = False, dry_run: bool = False, interactive: bool = True) -> PunchResult:
    """메인 화면 출퇴근 포틀릿과 같은 순서로 웹 출퇴근 허용을 확인하고 기록한다."""
    today = now().date()

    def call(session: Session) -> PunchResult:
        if not session.dept_code:
            raise ValueError("로그인 세션에 부서 코드가 없습니다. `amaranth login` 으로 다시 로그인하세요.")
        if not groupware.web_commute_allowed(session):
            raise ValueError("이 계정은 그룹웨어 웹 출퇴근이 허용되지 않았습니다.")
        arrival, leave = groupware.fetch_today_record(session, today)
        existing = arrival if kind == "in" else leave
        if existing and not force:
            raise ValueError(f"오늘 {PUNCH_LABEL[kind]} 기록({existing})이 이미 있습니다. "
                             "다시 기록하려면 --force 를 붙이세요.")
        if kind == "out" and not arrival and not force:
            raise ValueError("오늘 출근 기록이 없습니다. 그래도 퇴근을 기록하려면 --force 를 붙이세요.")
        if dry_run:
            return PunchResult(kind, False, arrival, leave)
        arrival, leave = groupware.register_commute(session, kind, today)
        return PunchResult(kind, True, arrival, leave)

    return with_session(call, interactive)


def to_json(value) -> dict:
    def convert(item):
        if isinstance(item, date):
            return item.isoformat()
        if isinstance(item, dict):
            return {key: convert(sub) for key, sub in item.items()}
        if isinstance(item, list):
            return [convert(sub) for sub in item]
        return item

    return convert(asdict(value))


__all__ = ["DAY_MIN", "MonthResult", "PunchResult", "punch", "RulesRequired", "TodayInfo", "WeekResult", "month_result",
           "resolve_month", "to_json", "week_result", "with_session"]
