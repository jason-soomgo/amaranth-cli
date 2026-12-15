"""amaranth 명령."""

from __future__ import annotations

import argparse
import getpass
import json
import subprocess
import sys

from . import __version__
from .rules import ItemRule, load_rules, norm, save_rules
from .session import clear_credentials, login, rules_path, save_credentials, save_session, saved_login_id
from .timefmt import parse_hm

RULE_CHOICES = [rule.value for rule in ItemRule]


def _print_json(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _arrival(text: str | None) -> int | None:
    if text is None:
        return None
    minutes = parse_hm(text)
    if minutes is None:
        raise ValueError("출근 시각 형식이 올바르지 않습니다 (HH:MM)")
    return minutes


def _bonus(args) -> bool | None:
    if args.bonus:
        return True
    if args.no_bonus:
        return False
    return None


def cmd_status(args) -> None:
    from . import render, service

    result = service.month_result(args.month, arrival=_arrival(args.arrival), bonus=_bonus(args),
                                  interactive=not args.no_login)
    if args.json:
        _print_json(service.to_json(result))
    elif args.command == "month":
        render.print_month(result)
    elif args.command == "today":
        render.print_today(result)
    else:
        render.print_status(result)


def cmd_week(args) -> None:
    from . import render, service

    result = service.week_result(args.date, interactive=not args.no_login)
    if args.json:
        _print_json(service.to_json(result))
    else:
        render.print_week(result)


def cmd_punch(args) -> None:
    from .service import PUNCH_LABEL, punch, to_json

    result = punch(args.command, force=args.force, dry_run=args.dry_run, interactive=not args.no_login)
    if args.json:
        _print_json({"status": "ok", **to_json(result)})
        return
    label = PUNCH_LABEL[result.kind]
    stamp = result.arrival if result.kind == "in" else result.leave
    if result.done:
        print(f"{label} 기록 완료: {stamp or '-'}  (오늘 출근 {result.arrival or '-'} · 퇴근 {result.leave or '-'})")
    else:
        print(f"{label} 가능 (--dry-run, 기록하지 않음)  오늘 출근 {result.arrival or '-'} · 퇴근 {result.leave or '-'}")


def cmd_login(args) -> None:
    session = login(interactive=True, force_headed=args.headed)
    print(f"로그인했습니다 (사번 {session.emp_code}).")


def cmd_logout(args) -> None:
    save_session(None)
    print("저장된 세션을 지웠습니다.")


def _dialog_password(login_id: str) -> str:
    """터미널 입력이 없을 때(Claude Code `!` 등) macOS 대화상자로 비밀번호를 받는다."""
    if sys.platform != "darwin":
        raise ValueError("터미널이 아니라 비밀번호를 입력받을 수 없습니다. --password-stdin 을 쓰세요")
    script = (
        f'display dialog "그룹웨어 비밀번호 ({login_id})\\n키체인에만 저장합니다." '
        'default answer "" with hidden answer with title "amaranth-cli" '
        'buttons {"취소", "저장"} default button "저장" cancel button "취소"\n'
        "text returned of result"
    )
    result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError("비밀번호 입력을 취소했습니다")
    return result.stdout.rstrip("\n")


def _valid_password(password: str) -> bool:
    return bool(password) and password.isprintable()


def cmd_creds(args) -> None:
    if args.action == "set":
        interactive = sys.stdin.isatty()
        login_id = args.login_id or (input("그룹웨어 아이디: ").strip() if interactive else "")
        if not login_id:
            raise ValueError("아이디를 인자로 주세요: amaranth creds set <아이디>")
        if args.password_stdin:
            password = sys.stdin.readline().rstrip("\n")
        else:
            password = getpass.getpass("비밀번호 (키체인에 저장): ") if interactive else ""
            # Claude Code `!` 같은 유사 터미널은 빈 값이나 키 입력 제어 문자열을 넘긴다
            if not _valid_password(password):
                password = _dialog_password(login_id)
        if not _valid_password(password):
            raise ValueError("비밀번호가 비었거나 제어 문자가 섞였습니다. 다시 입력하세요")
        save_credentials(login_id, password)
        print(f"자동 로그인 계정을 저장했습니다: {login_id}")
    elif args.action == "clear":
        clear_credentials()
        print("자동 로그인 계정을 삭제했습니다.")
    else:
        login_id = saved_login_id()
        print(f"자동 로그인 계정: {login_id}" if login_id else "저장된 자동 로그인 계정이 없습니다.")


def cmd_rules(args) -> None:
    path = rules_path()
    rules = load_rules(path)
    if args.action == "set":
        rules[norm(args.item)] = ItemRule(args.rule)
        save_rules(path, rules)
        print(f"'{args.item}' → {ItemRule(args.rule).label}")
    elif args.action == "delete":
        if rules.pop(norm(args.item), None) is None:
            print(f"'{args.item}' 규칙이 없습니다.")
            return
        save_rules(path, rules)
        print(f"'{args.item}' 규칙을 삭제했습니다.")
    elif args.json:
        _print_json({item: rule.value for item, rule in rules.items()})
    else:
        if not rules:
            print("사용자 지정 규칙이 없습니다.")
        for item, rule in rules.items():
            print(f"{item}\t{rule.value}\t{rule.label}")


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="표 대신 JSON 으로 출력")
    common.add_argument("--no-login", action="store_true",
                        help="세션이 없거나 만료돼도 로그인 창을 띄우지 않고 실패")

    today_opts = argparse.ArgumentParser(add_help=False)
    today_opts.add_argument("--arrival", metavar="HH:MM", help="오늘 출근 시각을 직접 지정")
    group = today_opts.add_mutually_exclusive_group()
    group.add_argument("--bonus", action="store_true", help="오늘 근태를 4시간 가산(반차 등)으로 계산")
    group.add_argument("--no-bonus", action="store_true", help="오늘 근태를 일반 근무로 계산")

    parser = argparse.ArgumentParser(prog="amaranth", description="아마란스 그룹웨어 근무시간 조회")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    status = sub.add_parser("status", parents=[common, today_opts],
                            help="오늘 출퇴근 목표 + 이번 달 부족 시간 + 주별 요약 (기본)")
    status.add_argument("month", nargs="?", metavar="YYYY-MM")
    status.set_defaults(func=cmd_status)

    month = sub.add_parser("month", parents=[common, today_opts], help="월별 근무시간 (일별 표 포함)")
    month.add_argument("month", nargs="?", metavar="YYYY-MM")
    month.set_defaults(func=cmd_status)

    today = sub.add_parser("today", parents=[common, today_opts], help="오늘 출근 시각과 퇴근까지 남은 시간")
    today.set_defaults(func=cmd_status, month=None)

    week = sub.add_parser("week", parents=[common], help="주별 근무시간 (월~일)")
    week.add_argument("date", nargs="?", metavar="YYYY-MM-DD", help="그 날짜가 속한 주 (기본: 이번 주)")
    week.set_defaults(func=cmd_week)

    for name, label in (("in", "출근"), ("out", "퇴근")):
        punch_parser = sub.add_parser(name, parents=[common], help=f"그룹웨어에 {label} 기록")
        punch_parser.add_argument("--force", action="store_true", help=f"오늘 {label} 기록이 있어도 다시 기록")
        punch_parser.add_argument("--dry-run", action="store_true", help="허용 여부와 오늘 기록만 확인하고 기록하지 않음")
        punch_parser.set_defaults(func=cmd_punch)

    login_parser = sub.add_parser("login", help="그룹웨어 로그인")
    login_parser.add_argument("--headed", action="store_true", help="자동 로그인 없이 로그인 창을 바로 띄움")
    login_parser.set_defaults(func=cmd_login)
    sub.add_parser("logout", help="저장된 세션 삭제").set_defaults(func=cmd_logout)

    creds = sub.add_parser("creds", help="자동 로그인 계정 (비밀번호는 OS 키체인)")
    creds.add_argument("action", choices=["set", "clear", "show"])
    creds.add_argument("login_id", nargs="?")
    creds.add_argument("--password-stdin", action="store_true", help="비밀번호를 표준 입력 한 줄로 받음")
    creds.set_defaults(func=cmd_creds)

    rules = sub.add_parser("rules", help="근태항목 처리 규칙")
    rules.add_argument("action", choices=["list", "set", "delete"])
    rules.add_argument("item", nargs="?", help="근태항목 이름")
    rules.add_argument("rule", nargs="?", choices=RULE_CHOICES,
                       help="general=일반 근무, bonus4h=4시간 가산, leave8h=8시간 인정, "
                            "deduct_requested=근태신청 시간 차감, exclude=계산 제외")
    rules.add_argument("--json", action="store_true")
    rules.set_defaults(func=cmd_rules)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    commands = {"status", "month", "today", "week", "in", "out", "login", "logout", "creds", "rules"}
    if not argv or (argv[0] not in commands and argv[0] not in ("-h", "--help", "--version")):
        argv.insert(0, "status")
    args = parser.parse_args(argv)
    if args.command == "rules" and args.action in ("set", "delete") and not args.item:
        parser.error("근태항목 이름이 필요합니다")
    if args.command == "rules" and args.action == "set" and not args.rule:
        parser.error(f"규칙이 필요합니다: {', '.join(RULE_CHOICES)}")

    from .service import RulesRequired

    try:
        args.func(args)
    except RulesRequired as error:
        if getattr(args, "json", False):
            _print_json({"status": "needsRules", "unknownItems": error.unknown_items})
        else:
            print(str(error), file=sys.stderr)
            print("규칙을 지정한 뒤 다시 실행하세요: amaranth rules set <항목> "
                  f"<{'|'.join(RULE_CHOICES)}>", file=sys.stderr)
        return 3
    except (ValueError, RuntimeError) as error:
        if getattr(args, "json", False):
            _print_json({"status": "error", "message": str(error)})
        else:
            print(f"오류: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
