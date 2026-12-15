"""분 단위 시각·시간 변환."""

from __future__ import annotations


def parse_hm(value: str) -> int | None:
    parts = value.strip().split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
        second = int(parts[2]) if len(parts) == 3 else 0
    except ValueError:
        return None
    if hour < 0 or not 0 <= minute < 60 or not 0 <= second < 60:
        return None
    return hour * 60 + minute


def fmt_hm(minutes: int) -> str:
    sign = "-" if minutes < 0 else ""
    absolute = abs(minutes)
    return f"{sign}{absolute // 60}:{absolute % 60:02d}"


def fmt_clock(minutes: int) -> str:
    clock = minutes % 1440
    prefix = "익일 " if minutes >= 1440 else ""
    return f"{prefix}{clock // 60:02d}:{clock % 60:02d}"


def fmt_korean(minutes: int) -> str:
    sign = "-" if minutes < 0 else ""
    absolute = abs(minutes)
    return f"{sign}{absolute // 60}시간 {absolute % 60}분"
