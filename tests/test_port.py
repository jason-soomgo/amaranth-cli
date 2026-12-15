"""원본 앱(src-tauri)의 Rust 단위 테스트를 옮긴 것. 계산 결과가 원본과 같아야 한다."""

from datetime import date

import pytest

from amaranth_cli import groupware
from amaranth_cli.calc import analyze, plan_today, summarize_weeks
from amaranth_cli.model import IN_PROGRESS, LEAVE, EXCLUDED, NeedsRules, RawRow, Report, Summary
from amaranth_cli.rules import ItemRule, builtin_rule, norm, resolve
from amaranth_cli.timefmt import fmt_clock, fmt_hm, fmt_korean, parse_hm


def d(day: int) -> date:
    return date(2026, 10, day)


def row(day, item, actual_in, actual_out) -> RawRow:
    return RawRow(date=d(day), weekday="금", status="정상근무", item=item,
                  actual_in=actual_in, actual_out=actual_out)


def ready(rows, custom=None) -> Report:
    result = analyze(rows, custom or {}, d(2))
    assert isinstance(result, Report), result
    return result


# time.rs
def test_parse_and_format():
    assert parse_hm("8:05") == 485
    assert parse_hm(" 08:05 ") == 485
    assert parse_hm("08:05:59") == 485
    assert parse_hm("8:60") is None
    assert parse_hm("08:05:60") is None
    assert fmt_hm(485) == "8:05"
    assert fmt_hm(-45) == "-0:45"
    assert fmt_clock(972) == "16:12"
    assert fmt_clock(1500) == "익일 01:00"
    assert fmt_korean(9678) == "161시간 18분"


# rules.rs
def test_rules():
    assert norm(" 업무 중\t휴게 ") == "업무중휴게"
    assert builtin_rule("단축(명절, 연휴 마지막날)") is ItemRule.BONUS_4H
    assert builtin_rule("야간근무") is ItemRule.GENERAL
    custom = {"연차": ItemRule.EXCLUDE}
    assert resolve("연차", custom) is ItemRule.LEAVE_8H
    assert resolve("재택근무", custom) is None


# calc.rs
def test_break_after_two_pm_and_early_arrival():
    report = ready([row(1, "", 480, 840), row(2, "", 470, 841)])
    assert report.rows[0].break_min == 0
    assert report.rows[1].break_min == 60
    assert report.rows[1].recognized_in == "08:00"


def test_half_day_aliases_and_health_check():
    report = ready([
        row(1, "단축(명절,연마지막날)", 480, 840),
        row(2, "단축(명절, 연휴 마지막날)", 480, 840),
        row(2, "건강검진", 611, 781),
    ])
    assert report.rows[0].bonus_min == 240
    assert report.rows[1].bonus_min == 240
    assert report.rows[2].final_min == 410


def test_blank_half_day_is_leave_and_requested_break_deducted():
    half_day = row(1, "오전반차", None, None)
    break_row = row(2, "업무 중 휴게", 503, 1193)
    break_row.req_start, break_row.req_end = 1110, 1170
    report = ready([half_day, break_row])
    assert report.rows[0].kind == LEAVE
    assert report.rows[0].final_min == 480
    assert report.rows[1].final_min == 570
    half_day.item = "연차"
    assert ready([half_day]).rows[0].note == "연차 8시간"


def test_outing_deducted():
    outing = row(1, "", 471, 1036)
    outing.outing_min = 30
    report = ready([outing])
    assert report.rows[0].break_min == 60
    assert report.rows[0].final_min == 466
    assert report.rows[0].note == "외출 0:30 추가 차감"
    assert any("외출 시간을 추가 차감" in note for note in report.notes)


def test_unknown_custom_excluded_future():
    unknown = row(1, "재택근무", 540, 1080)
    result = analyze([unknown], {}, d(2))
    assert isinstance(result, NeedsRules) and result.unknown_items == ["재택근무"]
    report = ready([unknown], {"재택근무": ItemRule.EXCLUDE})
    assert report.rows[0].kind == EXCLUDED
    assert report.summary.work_days == 0
    assert ready([row(3, "", 480, 960)]).rows == []


def test_in_progress_today():
    report = ready([row(2, "", 510, None)])
    assert report.rows[0].kind == IN_PROGRESS
    assert report.in_progress_arrival == "08:30"
    assert not report.in_progress_bonus
    assert report.summary.work_days == 0
    half = ready([row(2, "오전반차", 780, None)])
    assert half.in_progress_arrival == "13:00"
    assert half.in_progress_bonus


# today.rs
def summary(total):
    return Summary(work_days=20, actual_days=18, leave_days=2, target_min=9600, total_min=total,
                   diff_min=total - 9600)


def test_plan_today():
    normal = plan_today(summary(9678), 510, False)
    assert normal.leave_at == "16:12"
    assert normal.break_applied
    half = plan_today(summary(9678), 510, True)
    assert half.leave_at == "11:12"
    assert not half.break_applied
    assert half.half_day_notice
    early = plan_today(summary(9678), 460, False)
    assert early.recognized_in == "08:00"
    assert early.leave_at == "15:42"
    met = plan_today(summary(10200), 510, False)
    assert met.already_met and met.leave_at is None


# groupware.rs
def test_sign_matches_groupware_client():
    assert groupware.sign("tok|1|abc", "0123456789abcdef0123456789abcdef", "1700000000",
                          "/human/hrd0410/selectTab2", "12345") == "GLqVq4/zQzwZ0akjjnN+E9z5/8MW6Qq/s1NAo4K6rSc="


def test_today_arrival():
    today = date(2026, 10, 26)
    request = groupware.today_request("250000", "1000", today)
    assert request["workDt"] == "20261026" and request["coCd"] == "1000"
    body = b'{"resultCode":0,"resultData":{"resultCode":"SUCCESS","comeTm":"202610260815","leaveTm":""}}'
    assert groupware.read_today_arrival(body, today) == 495
    assert groupware.read_today_arrival(b'{"resultCode":0,"resultData":{"comeTm":"202610250815"}}', today) is None
    assert groupware.read_today_arrival(b'{"resultCode":0,"resultData":{"resultCode":"FAIL","comeTm":""}}', today) is None


def test_session_user():
    user = groupware.read_session_user(
        '{"ucUserInfo":{"erpEmpSeq":"250000","compCd":"1000","loginId":"250000","connectIp":"10.0.0.1"},'
        '"erpUserInfo":{"userCode":"250000","companyCode":"1000","deptCode":"D100"}}')
    assert user == ("250000", "1000", "D100", "10.0.0.1")
    fallback = groupware.read_session_user('{"ucUserInfo":{},"erpUserInfo":{"userCode":"250001","companyCode":1000}}')
    assert fallback == ("250001", "1000", "", "")
    client_ip = groupware.read_session_user(
        '{"ucUserInfo":{"erpEmpSeq":"1","compCd":"2","clientIp":"10.0.0.2"},"erpUserInfo":{"deptCode":"D"}}')
    assert client_ip == ("1", "2", "D", "10.0.0.2")
    assert groupware.read_session_user('{"ucUserInfo":{"erpEmpSeq":""}}') is None
    assert groupware.read_session_user("null") is None


def test_month_request():
    start, end = groupware.month_range(date(2026, 2, 14))
    assert (start.isoformat(), end.isoformat()) == ("2026-02-01", "2026-02-28")
    body = groupware.detail_request("250000", start, end)
    assert body["atDtFrom"] == "20260201" and body["atDtTo"] == "20260228" and body["empArr"] == ["250000"]


def test_detail_rows():
    body = '''{"resultCode":0,"resultMsg":"SUCCESS","resultData":[
        {"atDt":"20261001","attresultNm":"정상근무","atNm":"연차","appStartTm":"0900","appEndTm":"1800","comeTm":"","leaveTm":"","outgoworkTm":"0"},
        {"atDt":"20261003","attresultNm":"휴일","atNm":null,"appStartTm":null,"appEndTm":null,"comeTm":"","leaveTm":"","outgoworkTm":"0"},
        {"atDt":"20261006","attresultNm":"정상근무","atNm":null,"appStartTm":null,"appEndTm":null,"comeTm":"0751","leaveTm":"1716","outgoworkTm":"30"}
    ]}'''.encode()
    rows = groupware.read_detail_rows(body)
    assert len(rows) == 3
    assert rows[0].weekday == "목" and rows[0].item == "연차"
    assert (rows[0].req_start, rows[0].req_end) == (540, 1080)
    assert rows[0].actual_in is None and rows[0].outing_min is None
    assert rows[1].status == "휴일" and rows[1].item == ""
    assert (rows[2].actual_in, rows[2].actual_out, rows[2].outing_min) == (471, 1036, 30)


def test_failed_or_empty_response():
    try:
        groupware.read_detail_rows(b'{"resultCode":-1,"resultMsg":"denied"}')
    except groupware.GroupwareError as error:
        assert "denied" in str(error)
    else:
        raise AssertionError("expected failure")
    assert groupware.read_detail_rows(b'{"resultCode":0,"resultData":[]}') == []


# CLI 추가 기능
def test_weeks_group_monday_to_sunday():
    rows = [RawRow(date(2026, 12, day), "", "정상근무", "", actual_in=540, actual_out=1080) for day in (4, 7, 8)]
    report = analyze(rows, {}, date(2026, 12, 15))
    weeks = summarize_weeks(report.rows)
    assert [(week.start.isoformat(), week.work_days) for week in weeks] == [("2026-11-30", 1), ("2026-12-07", 2)]
    assert weeks[1].total_min == 2 * 480 and weeks[1].diff_min == 0


SESSION = groupware.Session("tok", "key", "250000", "1000", "D100", "10.0.0.1")


def test_commute_request():
    assert groupware.commute_request(SESSION, "in") == {
        "type": "WEB", "judgeData": {"empCd": "250000", "deptCd": "D100", "coCd": "1000", "attendFg": "1"},
        "clientIp": "10.0.0.1"}
    assert groupware.commute_request(SESSION, "out")["judgeData"]["attendFg"] == "4"
    no_ip = groupware.Session("tok", "key", "250000", "1000", "D100", "")
    assert "clientIp" not in groupware.commute_request(no_ip, "in")


def test_web_commute_allowed():
    assert groupware.read_web_commute_allowed(b'{"resultCode":0,"resultData":{"atApYn":"Y","webYn":"Y"}}')
    assert not groupware.read_web_commute_allowed(b'{"resultCode":0,"resultData":{"atApYn":"Y","webYn":"N"}}')
    assert not groupware.read_web_commute_allowed(b'{"resultCode":-1}')


def test_today_record_and_commute_result():
    today = date(2026, 12, 15)
    body = b'{"resultCode":0,"resultData":{"comeTm":"202612150912","leaveTm":""}}'
    assert groupware.read_today_record(body, today) == ("09:12", None)
    assert groupware.read_commute_result(
        b'{"resultCode":0,"resultData":{"comeTm":"202612150912","leaveTm":"202612151905"}}', today) == ("09:12", "19:05")
    with pytest.raises(groupware.GroupwareError, match="이미"):
        groupware.read_commute_result('{"resultCode":22021,"resultMsg":"이미 처리"}'.encode(), today)
    with pytest.raises(groupware.GroupwareError, match="500"):
        groupware.read_commute_result(b'{"resultCode":500}', today)
