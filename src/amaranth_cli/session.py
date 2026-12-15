"""세션 저장과 브라우저 로그인.

원본 앱은 웹뷰 로그인 창에서 `oAuthToken`·`signKey` 쿠키와 sessionStorage `userInfo`(사번·회사 코드)를
읽는다. CLI 는 Playwright 로 같은 로그인 화면을 띄워 같은 값을 읽는다. 사번은 로그인 세션에서 읽으므로
본인 기록만 조회한다.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import unquote

from .groupware import ORIGIN, Session, read_session_user

CREDENTIAL_SERVICE = "amaranth-cli.groupware"
AUTO_LOGIN_TIMEOUT = 20
MANUAL_LOGIN_TIMEOUT = 300


def config_dir() -> Path:
    base = os.environ.get("AMARANTH_CONFIG_DIR")
    if base:
        return Path(base)
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "amaranth-cli"


def _settings_path() -> Path:
    return config_dir() / "groupware.json"


def rules_path() -> Path:
    return config_dir() / "item-rules.json"


def _load_settings() -> dict:
    try:
        return json.loads(_settings_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _save_settings(settings: dict) -> None:
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(settings, file, ensure_ascii=False, indent=2)
    os.chmod(path, 0o600)


def load_session() -> Session | None:
    raw = _load_settings().get("session")
    if not raw:
        return None
    try:
        return Session(**raw)
    except TypeError:
        return None


def save_session(session: Session | None) -> None:
    settings = _load_settings()
    if session is None:
        settings.pop("session", None)
    else:
        settings["session"] = asdict(session)
    _save_settings(settings)


# ── 자동 로그인 자격 증명: 아이디는 설정 파일, 비밀번호는 OS 키체인 ──

def saved_login_id() -> str | None:
    return _load_settings().get("loginId")


def save_credentials(login_id: str, password: str) -> None:
    import keyring

    keyring.set_password(CREDENTIAL_SERVICE, login_id, password)
    settings = _load_settings()
    previous = settings.get("loginId")
    if previous and previous != login_id:
        try:
            keyring.delete_password(CREDENTIAL_SERVICE, previous)
        except keyring.errors.PasswordDeleteError:
            pass
    settings["loginId"] = login_id
    _save_settings(settings)


def clear_credentials() -> None:
    import keyring

    settings = _load_settings()
    login_id = settings.pop("loginId", None)
    if login_id:
        try:
            keyring.delete_password(CREDENTIAL_SERVICE, login_id)
        except keyring.errors.PasswordDeleteError:
            pass
    _save_settings(settings)


def load_credentials() -> tuple[str, str] | None:
    login_id = saved_login_id()
    if not login_id:
        return None
    try:
        import keyring

        password = keyring.get_password(CREDENTIAL_SERVICE, login_id)
    except Exception:  # 키체인 백엔드가 없거나 잠겨 있으면 자동 로그인을 건너뛴다
        return None
    return (login_id, password) if password else None


# ── 브라우저 로그인 ──

def _launch(playwright, headless: bool):
    # 설치된 Chrome 을 먼저 쓰고, 없으면 Playwright 가 받은 Chromium 을 쓴다.
    try:
        return playwright.chromium.launch(channel="chrome", headless=headless)
    except Exception:
        try:
            return playwright.chromium.launch(headless=headless)
        except Exception as error:
            raise RuntimeError(
                "브라우저를 실행할 수 없습니다. Google Chrome 을 설치하거나 "
                "`playwright install chromium` 을 실행하세요."
            ) from error


def _read_page_session(context, page) -> Session | None:
    url = page.url
    if "login" in url or not url.startswith(ORIGIN):
        return None
    cookies = {cookie["name"]: unquote(cookie["value"]) for cookie in context.cookies(ORIGIN)}
    token = cookies.get("oAuthToken")
    sign_key = cookies.get("signKey")
    if not token or not sign_key:
        return None
    try:
        user_info = page.evaluate("() => { try { return sessionStorage.getItem('userInfo') || '' } catch (e) { return '' } }")
    except Exception:  # 로그인 직후 페이지 이동 중이면 다음 확인에서 다시 읽는다
        return None
    user = read_session_user(user_info or "")
    if not user:
        return None
    return Session(token, sign_key, *user)


def _auto_fill(page, login_id: str, password: str) -> None:
    # 아이디 입력 → 「다음」 → 비밀번호 칸이 보이면 입력 → 다시 제출 (원본 앱 auto_login_script 와 같은 순서)
    page.wait_for_selector("#reqLoginId", timeout=10_000)
    page.fill("#reqLoginId", login_id)
    page.click("button.loginBtnFlex")
    page.wait_for_selector("#reqLoginPw", state="visible", timeout=10_000)
    page.fill("#reqLoginPw", password)
    page.click("button.loginBtnFlex")


def _browser_login(headless: bool, credentials: tuple[str, str] | None, timeout: int,
                   rejected_token: str | None) -> Session | None:
    from playwright.sync_api import Error as PlaywrightError, sync_playwright

    with sync_playwright() as playwright:
        browser = _launch(playwright, headless)
        try:
            context = browser.new_context(viewport={"width": 1100, "height": 800}, locale="ko-KR")
            page = context.new_page()
            page.goto(f"{ORIGIN}/#/login", wait_until="domcontentloaded")
            if credentials:
                try:
                    _auto_fill(page, *credentials)
                except Exception:
                    if headless:
                        return None
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if page.is_closed():  # 사용자가 로그인 창을 닫았다
                    return None
                try:
                    session = _read_page_session(context, page)
                    if session and session.token != rejected_token:
                        return session
                    page.wait_for_timeout(1000)
                except PlaywrightError:
                    return None
            return None
        finally:
            browser.close()


def login(*, interactive: bool = True, force_headed: bool = False,
          rejected_token: str | None = None) -> Session:
    """저장된 자격 증명이 있으면 창 없이 자동 로그인하고, 실패하면 로그인 창을 띄운다."""
    credentials = load_credentials()
    session = None
    if credentials and not force_headed:
        print("저장된 계정으로 자동 로그인합니다…", file=sys.stderr)
        session = _browser_login(True, credentials, AUTO_LOGIN_TIMEOUT, rejected_token)
    if session is None:
        if not interactive:
            raise RuntimeError("그룹웨어 로그인이 필요합니다. `amaranth login` 을 실행하세요.")
        print(f"브라우저 창에서 그룹웨어에 로그인하세요 (최대 {MANUAL_LOGIN_TIMEOUT // 60}분 대기)…",
              file=sys.stderr)
        session = _browser_login(False, credentials, MANUAL_LOGIN_TIMEOUT, rejected_token)
    if session is None:
        raise RuntimeError("로그인 세션을 읽지 못했습니다. 다시 시도하세요.")
    save_session(session)
    return session
