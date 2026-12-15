"""그룹웨어 API 요청·응답 변환. 원본 앱의 attendance/groupware.rs 를 옮겼다."""

from __future__ import annotations

import base64
import calendar
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from .model import RawRow

ORIGIN = "https://gwa.soomgo.com"
DETAIL_PATH = "/human/hrd0410/selectTab2"
TODAY_PATH = "/human/common/judgeTimeManagement/getTodayComeLeaveInfo"
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]


class Unauthorized(RuntimeError):
    """세션이 만료됐거나 거부됐다."""

    def __init__(self) -> None:
        super().__init__("그룹웨어 세션이 거부됐습니다. `amaranth login` 으로 다시 로그인하세요.")


class GroupwareError(RuntimeError):
    pass


@dataclass
class Session:
    token: str
    sign_key: str
    emp_code: str
    company_code: str


def sign(token: str, transaction_id: str, timestamp: str, path: str, sign_key: str) -> str:
    """base64(HMAC-SHA256(signKey, 토큰 + transaction-id + timestamp + 경로))"""
    message = (token + transaction_id + timestamp + path).encode()
    digest = hmac.new(sign_key.encode(), message, hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def month_range(day: date) -> tuple[date, date]:
    last = calendar.monthrange(day.year, day.month)[1]
    return day.replace(day=1), day.replace(day=last)


def detail_request(emp_code: str, start: date, end: date) -> dict[str, Any]:
    return {
        "admin": True,
        "appWorkTm": -1,
        "appWorkTmFlag": "1",
        "atDtFrom": start.strftime("%Y%m%d"),
        "atDtTo": end.strftime("%Y%m%d"),
        "empArr": [emp_code],
        "isIncludeHoliday": True,
        "searchType": "1",
    }


def today_request(emp_code: str, company_code: str, today: date) -> dict[str, Any]:
    return {"empCd": emp_code, "coCd": company_code, "workDt": today.strftime("%Y%m%d")}


def read_session_user(user_info: str) -> tuple[str, str] | None:
    """sessionStorage `userInfo` JSON 에서 (사번, 회사 코드)를 읽는다."""
    try:
        value = json.loads(user_info)
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None

    def text(section: str, key: str) -> str | None:
        field = (value.get(section) or {}).get(key)
        if isinstance(field, bool):
            return None
        if isinstance(field, (int, float)):
            return str(field)
        if isinstance(field, str) and field.strip():
            return field.strip()
        return None

    emp = text("ucUserInfo", "erpEmpSeq") or text("erpUserInfo", "userCode")
    company = text("ucUserInfo", "compCd") or text("erpUserInfo", "companyCode")
    if not emp or not company:
        return None
    return emp, company


def _parse_hhmm(value: str | None, label: str, field: str) -> int | None:
    text = (value or "").strip()
    if not text:
        return None
    if len(text) != 4 or not text.isdigit() or int(text[2:]) >= 60:
        raise GroupwareError(f"{label} {field} 값을 읽을 수 없습니다: '{text}'")
    return int(text[:2]) * 60 + int(text[2:])


def read_today_arrival(body: bytes, today: date) -> int | None:
    """메인 화면의 오늘 출근 기록("YYYYMMDDHHMM")에서 출근 시각(분)을 읽는다."""
    try:
        response = json.loads(body)
    except ValueError:
        return None
    if response.get("resultCode") != 0:
        return None
    come = ((response.get("resultData") or {}).get("comeTm") or "").strip()
    if len(come) != 12 or come[:8] != today.strftime("%Y%m%d"):
        return None
    try:
        return _parse_hhmm(come[8:], "", "")
    except GroupwareError:
        return None


def read_detail_rows(body: bytes) -> list[RawRow]:
    try:
        response = json.loads(body)
    except ValueError as error:
        raise GroupwareError(f"그룹웨어 응답 형식을 인식할 수 없습니다: {error}") from error
    if response.get("resultCode") != 0:
        raise GroupwareError(
            f"그룹웨어 조회에 실패했습니다: {response.get('resultMsg') or ''} (코드 {response.get('resultCode')})"
        )
    rows = []
    for row in response.get("resultData") or []:
        try:
            day = date(int(row["atDt"][:4]), int(row["atDt"][4:6]), int(row["atDt"][6:8]))
        except (KeyError, ValueError, TypeError) as error:
            raise GroupwareError(f"근무일 값을 읽을 수 없습니다: '{row.get('atDt')}'") from error
        label = day.isoformat()
        outing_text = str(row.get("outgoworkTm") or "").strip()
        outing_min = None
        if outing_text:
            if not outing_text.isdigit():
                raise GroupwareError(f"{label} 외출 값을 읽을 수 없습니다: '{outing_text}'")
            outing_min = int(outing_text) or None
        rows.append(RawRow(
            date=day,
            weekday=WEEKDAYS[day.weekday()],
            status=(row.get("attresultNm") or "").strip(),
            item=(row.get("atNm") or "").strip(),
            req_start=_parse_hhmm(row.get("appStartTm"), label, "근태신청 시작"),
            req_end=_parse_hhmm(row.get("appEndTm"), label, "근태신청 종료"),
            outing_min=outing_min,
            actual_in=_parse_hhmm(row.get("comeTm"), label, "실출근"),
            actual_out=_parse_hhmm(row.get("leaveTm"), label, "실퇴근"),
        ))
    return rows


def post(session: Session, path: str, body: dict[str, Any]) -> bytes:
    transaction_id = uuid.uuid4().hex
    timestamp = str(int(time.time()))
    request = urllib.request.Request(
        ORIGIN + path,
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "content-type": "application/json",
            "authorization": f"Bearer {session.token}",
            "timestamp": timestamp,
            "transaction-id": transaction_id,
            "wehago-sign": sign(session.token, transaction_id, timestamp, path, session.sign_key),
            "origin": ORIGIN,
            "referer": f"{ORIGIN}/",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise Unauthorized() from error
        raise GroupwareError(f"그룹웨어 응답 오류: HTTP {error.code}") from error
    except urllib.error.URLError as error:
        raise GroupwareError(f"그룹웨어에 연결할 수 없습니다: {error.reason}") from error


def fetch_detail(session: Session, month: date) -> list[RawRow]:
    start, end = month_range(month)
    return read_detail_rows(post(session, DETAIL_PATH, detail_request(session.emp_code, start, end)))


def fetch_today_arrival(session: Session, today: date) -> int | None:
    try:
        body = post(session, TODAY_PATH, today_request(session.emp_code, session.company_code, today))
    except (GroupwareError, Unauthorized):
        return None
    return read_today_arrival(body, today)
