"""근태항목 처리 규칙."""

from __future__ import annotations

import json
import sys
from enum import Enum
from pathlib import Path


class ItemRule(str, Enum):
    GENERAL = "general"
    BONUS_4H = "bonus4h"
    LEAVE_8H = "leave8h"
    DEDUCT_REQUESTED = "deduct_requested"
    EXCLUDE = "exclude"

    @property
    def label(self) -> str:
        return {
            ItemRule.GENERAL: "일반 근무",
            ItemRule.BONUS_4H: "4시간 가산",
            ItemRule.LEAVE_8H: "8시간 인정(연차)",
            ItemRule.DEDUCT_REQUESTED: "근태신청 시간만큼 추가 차감",
            ItemRule.EXCLUDE: "계산 제외",
        }[self]


def norm(item: str) -> str:
    return "".join(character for character in item if not character.isspace())


def builtin_rule(normalized: str) -> ItemRule | None:
    if normalized in ("", "야간근무"):
        return ItemRule.GENERAL
    if normalized == "연차":
        return ItemRule.LEAVE_8H
    if normalized in ("오전반차", "오후반차", "생일휴가", "건강검진"):
        return ItemRule.BONUS_4H
    if normalized == "업무중휴게":
        return ItemRule.DEDUCT_REQUESTED
    if normalized.startswith("단축"):
        return ItemRule.BONUS_4H
    return None


def resolve(normalized: str, custom: dict[str, ItemRule]) -> ItemRule | None:
    return builtin_rule(normalized) or custom.get(normalized)


def load_rules(path: Path) -> dict[str, ItemRule]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {key: ItemRule(value) for key, value in raw.items()}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        print(f"근태 규칙 파일을 읽을 수 없어 빈 규칙으로 시작합니다: {error}", file=sys.stderr)
        return {}


def save_rules(path: Path, rules: dict[str, ItemRule]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {key: rule.value for key, rule in sorted(rules.items())}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
