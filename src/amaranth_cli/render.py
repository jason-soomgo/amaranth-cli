"""rich 표 출력."""

from __future__ import annotations

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .calc import DAY_MIN, WeekSummary
from .model import EXCLUDED, IN_PROGRESS, INCOMPLETE, LEAVE, WORK, Report
from .service import MonthResult, TodayInfo, WeekResult
from .timefmt import fmt_hm, fmt_korean

console = Console()

KIND_LABEL = {
    WORK: ("근무", "green"),
    LEAVE: ("휴가", "cyan"),
    IN_PROGRESS: ("근무 중", "yellow"),
    INCOMPLETE: ("불완전", "red"),
    EXCLUDED: ("제외", "bright_black"),
}


def _diff(minutes: int | None, *, korean: bool = False) -> Text:
    if minutes is None:
        return Text("-", style="bright_black")
    text = fmt_korean(minutes) if korean else fmt_hm(minutes)
    if minutes > 0:
        return Text(f"+{text}", style="bold green")
    if minutes < 0:
        return Text(text, style="bold red")
    return Text(text, style="bold")


def _hm(minutes: int | None, style: str = "") -> Text:
    if minutes is None:
        return Text("-", style="bright_black")
    return Text(fmt_hm(minutes), style=style)


def _cell(value: str | None, style: str = "") -> Text:
    return Text(value or "-", style=style if value else "bright_black")


def _remaining(minutes: int | None) -> Text:
    if minutes is None:
        return Text("-", style="bright_black")
    if minutes <= 0:
        return Text(f"지남 ({fmt_korean(-minutes)} 전)", style="bold green")
    return Text(f"{fmt_korean(minutes)} 남음", style="bold yellow")


def summary_table(report: Report, title: str) -> Table:
    summary = report.summary
    table = Table(title=title, box=box.ROUNDED, title_style="bold magenta", show_header=True,
                  header_style="bold")
    for column in ("근무일수", "실근무일", "휴가(8h 인정)", "기준 근무", "인정 합계", "부족 / 초과"):
        table.add_column(column, justify="right")
    table.add_row(
        f"{summary.work_days}일", f"{summary.actual_days}일", f"{summary.leave_days}일",
        fmt_korean(summary.target_min), Text(fmt_korean(summary.total_min), style="bold"),
        _diff(summary.diff_min, korean=True),
    )
    return table


def weeks_table(weeks: list[WeekSummary]) -> Table:
    table = Table(title="주별 근무시간", box=box.ROUNDED, title_style="bold magenta", header_style="bold")
    table.add_column("주", justify="left")
    table.add_column("근무", justify="right")
    table.add_column("휴가", justify="right")
    table.add_column("기준", justify="right")
    table.add_column("인정 합계", justify="right")
    table.add_column("부족 / 초과", justify="right")
    table.add_column("", justify="left")
    for week in weeks:
        table.add_row(
            f"{week.start:%m/%d} ~ {week.end:%m/%d}",
            f"{week.work_days}일", f"{week.leave_days}일",
            fmt_hm(week.target_min), Text(fmt_hm(week.total_min), style="bold"),
            _diff(week.diff_min),
            Text("근무 중", style="yellow") if week.in_progress else Text(""),
        )
    return table


def days_table(report: Report, title: str) -> Table:
    table = Table(title=title, box=box.SIMPLE_HEAVY, title_style="bold magenta", header_style="bold",
                  row_styles=["", "on grey11"])
    table.add_column("날짜", no_wrap=True)
    table.add_column("구분", no_wrap=True)
    table.add_column("근태항목")
    table.add_column("출근", justify="right", no_wrap=True)
    table.add_column("인정출근", justify="right", no_wrap=True)
    table.add_column("퇴근", justify="right", no_wrap=True)
    table.add_column("근무", justify="right")
    table.add_column("휴게", justify="right")
    table.add_column("가산", justify="right")
    table.add_column("인정시간", justify="right")
    table.add_column("8h 대비", justify="right")
    table.add_column("비고", overflow="fold")
    for row in report.rows:
        label, color = KIND_LABEL[row.kind]
        weekend = row.weekday in ("토", "일")
        date_style = "bold red" if weekend else "bold"
        day_diff = row.final_min - DAY_MIN if row.final_min is not None and row.kind == WORK else None
        table.add_row(
            Text(f"{row.date[5:]} ({row.weekday})", style=date_style),
            Text(label, style=f"bold {color}"),
            _cell(row.item, color if row.kind != WORK else ""),
            _cell(row.actual_in),
            _cell(row.recognized_in, "cyan"),
            _cell(row.out),
            _hm(row.worked_min),
            _hm(row.break_min or None, "bright_black"),
            _hm(row.bonus_min or None, "cyan"),
            _hm(row.final_min, "bold"),
            _diff(day_diff),
            Text(row.note, style="bright_black"),
        )
    return table


def today_panel(info: TodayInfo) -> Panel:
    table = Table.grid(padding=(0, 2))
    table.add_column(style="bold", justify="right")
    table.add_column()
    source = {"groupware": "그룹웨어", "manual": "직접 입력", "none": ""}[info.arrival_source]
    if info.arrival is None:
        table.add_row("출근", Text("기록 없음", style="red"))
    else:
        table.add_row("출근", Text.assemble((info.arrival, "bold green"), (f"  ({source})", "bright_black")))
        table.add_row("인정출근", Text(info.recognized_in or "-", style="cyan"))
        table.add_row("근태", Text("4시간 가산(반차 등)" if info.bonus else "일반 근무"))
        table.add_row("현재까지 근무", Text(fmt_korean(info.worked_so_far_min or 0), style="bold"))
        table.add_row("하루 8시간 충족" if not info.bonus else "실근무 4h + 가산 4h",
                      Text.assemble((info.eight_hour_leave_at or "-", "bold"), "  ",
                                    _remaining(info.eight_hour_remaining_min)))
        plan = info.plan
        if plan is not None:
            if plan.already_met:
                table.add_row("월 누적 기준 퇴근", Text("이번 달 기준을 이미 채웠습니다", style="bold green"))
            else:
                table.add_row("월 누적 기준 퇴근",
                              Text.assemble((plan.leave_at or "-", "bold magenta"), "  ",
                                            _remaining(info.plan_remaining_min)))
                table.add_row("오늘 필요 실근무",
                              Text(fmt_korean(plan.work_needed_min)
                                   + ("  (휴게 1시간 포함 시각)" if plan.break_applied else ""),
                                   style="bright_black"))
    for notice in info.notices:
        table.add_row("", Text(notice, style="yellow"))
    return Panel(table, title=f"[bold]오늘 {info.date}[/]", border_style="green", box=box.ROUNDED,
                 expand=False)


def shortage_panel(report: Report) -> Panel:
    diff = report.summary.diff_min
    if diff < 0:
        body = Text.assemble(("이번 달 부족 ", "bold"), (fmt_korean(-diff), "bold red"))
    elif diff > 0:
        body = Text.assemble(("이번 달 초과 ", "bold"), (fmt_korean(diff), "bold green"))
    else:
        body = Text("이번 달 기준과 정확히 같습니다", style="bold")
    return Panel(body, border_style="red" if diff < 0 else "green", box=box.ROUNDED, expand=False)


def print_status(result: MonthResult) -> None:
    parts = []
    if result.today:
        parts.append(today_panel(result.today))
    parts += [shortage_panel(result.report), summary_table(result.report, f"{result.month} 월간 요약"),
              weeks_table(result.weeks)]
    console.print(Group(*parts))


def print_month(result: MonthResult) -> None:
    parts = []
    if result.today:
        parts.append(today_panel(result.today))
    parts += [summary_table(result.report, f"{result.month} 월간 요약"), weeks_table(result.weeks),
              days_table(result.report, f"{result.month} 일별 근무시간")]
    console.print(Group(*parts))


def print_week(result: WeekResult) -> None:
    console.print(Group(
        summary_table(result.report, f"{result.start} ~ {result.end} 주간 요약"),
        days_table(result.report, "일별 근무시간"),
    ))


def print_today(result: MonthResult) -> None:
    if result.today is None:
        console.print("[yellow]이번 달 조회일 때만 오늘 정보를 계산합니다.[/]")
        return
    console.print(Group(today_panel(result.today), shortage_panel(result.report)))
