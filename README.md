# amaranth-cli

아마란스 그룹웨어(`gwa.soomgo.com`)의 출결을 불러와 근무시간을 계산하는 CLI다.
[bez-soomgo/amaranth-attendance](https://github.com/bez-soomgo/amaranth-attendance) 데스크탑 앱의 조회·계산 기능을 옮겼다(엑셀 열기·저장, 기안 작성은 옮기지 않았다).

## 설치

```sh
pipx install --editable ./amaranth-cli     # amaranth 와 짧은 이름 am 이 ~/.local/bin 에 생긴다
```

로그인 창은 설치된 Google Chrome 으로 띄운다. Chrome 이 없으면 `playwright install chromium` 을 한 번 실행한다.

## 사용

```sh
amaranth                    # = amaranth status: 오늘 + 이번 달 부족/초과 + 주별 요약
amaranth today              # 오늘 출근, 하루 8시간 충족 시각, 월 누적 기준 퇴근 목표와 남은 시간
amaranth month [YYYY-MM]    # 월간 요약 + 주별 + 일별(출근·퇴근·휴게·가산·인정시간)
amaranth week [YYYY-MM-DD]  # 그 날짜가 속한 주(월~일)
amaranth today --arrival 08:40 --bonus   # 출근 시각 직접 입력, 오늘 반차(4시간 가산)로 계산
amaranth status --json      # 모든 조회 명령은 --json 을 지원한다
```

### 출퇴근 기록

```sh
amaranth in               # 출근 기록 (그룹웨어 메인 화면 출퇴근 버튼과 같은 API)
amaranth out              # 퇴근 기록
amaranth in --dry-run     # 웹 출퇴근 허용 여부와 오늘 기록만 확인
```

웹 출퇴근 허용(근태 신청 사용·웹 출퇴근 모두 Y)을 먼저 확인한다. 오늘 같은 기록이 이미 있거나 출근 기록 없이 퇴근하면
기록하지 않고 멈추며, `--force` 를 주면 그대로 기록한다. 기록 요청에 부서 코드가 필요하므로 이 기능 이전에 저장한 세션은
다시 로그인해야 한다.

### 로그인

처음 조회하거나 세션이 만료되면 브라우저 창이 열린다. 그 창에서 로그인하면 창이 닫히고 조회가 이어진다.
사번은 로그인 세션에서 읽으므로 본인 기록만 조회한다.

```sh
amaranth creds set <아이디>   # 비밀번호는 OS 키체인에 저장. 이후 세션 만료 시 창 없이 자동 로그인
amaranth creds clear
amaranth login [--headed]
amaranth logout
```

`--no-login` 을 주면 세션이 없을 때 창을 띄우지 않고 실패한다(스크립트·에이전트용).

### 근태항목 규칙

기본 규칙에 없는 근태항목이 있으면 계산 대신 종료 코드 3과 함께 항목 이름을 알려 준다.

```sh
amaranth rules set 재택근무 general   # general | bonus4h | leave8h | deduct_requested | exclude
amaranth rules list
amaranth rules delete 재택근무
```

## 계산 규칙

원본 앱과 같다.

- `출결구분 == 정상근무` 이고 오늘 이전인 행만 계산한다.
- 인정출근 = max(출근, 08:00). 퇴근이 14:00 보다 늦으면 휴게 1시간을 차감한다.
- `연차`, 또는 출퇴근이 모두 빈 날은 8시간 인정. 반차·생일휴가·단축·건강검진은 4시간 가산. `업무 중 휴게`는 신청 시간만큼, 외출 시간도 추가 차감한다.
- 월 기준 = 근무일수 × 8시간, 부족/초과 = 인정 합계 − 기준.
- 월 누적 기준 퇴근 = 인정출근 + ((근무일수 + 1) × 8시간 − 합계 − 가산), 14:00 을 넘으면 휴게 1시간을 더한다.
- 하루 8시간 충족 = 인정출근 + 8시간(반차면 4시간) + 휴게 1시간(14:00 이후일 때).
- 주별 = 월~일로 묶은 근무·휴가일의 인정 합계와 기준(일수 × 8시간).

## 저장 위치

`~/.config/amaranth-cli/` (`AMARANTH_CONFIG_DIR` 로 바꿀 수 있다)

- `groupware.json`: 세션 토큰·사번·자동 로그인 아이디 (권한 600)
- `item-rules.json`: 사용자 지정 근태 규칙
- 자동 로그인 비밀번호는 OS 키체인(`amaranth-cli.groupware`)에만 저장한다.

## 개발

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

`tests/test_port.py` 는 원본 앱의 Rust 단위 테스트를 옮긴 것이다.
