"""최초 실행 시 기본 데이터. 사용자는 설정 화면에서 전부 수정할 수 있다."""
from __future__ import annotations

from .db import Database

# (key, label, high_risk)  high_risk 는 15항 "고위험 업무" 분류
DEFAULT_TASK_TYPES: list[tuple[str, str, int]] = [
    ("buy", "투자일임 매수", 1),
    ("sell", "투자일임 매도", 1),
    ("increase", "증액", 0),
    ("withdraw", "출금", 1),
    ("maturity_close", "만기해지", 1),
    ("early_close", "중도해지", 1),
    ("fee_refund", "수수료 환급", 1),
    ("subscription_cancel", "청약철회", 1),
    ("documents", "서류 수취", 0),
    ("system_entry", "전산 입력", 0),
    ("dept_handoff", "담당 부서 전달", 0),
    ("assignee_check", "담당자 처리 확인", 0),
    ("general", "일반 업무", 0),
    ("monthly", "월간 반복 업무", 0),
    ("quarterly", "분기 반복 업무", 0),
]

# type_key -> [(단계명, 필수여부)]
DEFAULT_STEP_TEMPLATES: dict[str, list[tuple[str, int]]] = {
    "maturity_close": [
        ("고객 의사 확인", 1),
        ("매도 요청 전달", 1),
        ("전체 매도 체결 확인", 1),
        ("출금 일정 등록", 1),
        ("출금 완료 확인", 1),
    ],
    "early_close": [
        ("고객 의사 확인", 1),
        ("수수료 확인", 1),
        ("매도 요청 전달", 1),
        ("해지 서류 확인", 1),
        ("전산 해지 처리", 1),
        ("환급·출금 확인", 1),
    ],
    "increase": [
        ("입금 확인", 1),
        ("증액 정보 전산 입력", 1),
        ("운용팀 전달", 1),
        ("매수 여부 확인", 1),
    ],
    "fee_refund": [
        ("환급금 계산", 1),
        ("내부 기안", 1),
        ("출납 부서 전달", 1),
        ("지급 여부 확인", 1),
    ],
    "buy": [
        ("고객 의사 확인", 1),
        ("매수 요청 전달", 1),
        ("매수 체결 확인", 1),
        ("전산 입력", 1),
    ],
    "sell": [
        ("고객 의사 확인", 1),
        ("매도 요청 전달", 1),
        ("매도 체결 확인", 1),
        ("전산 입력", 1),
    ],
    "withdraw": [
        ("출금 계좌 확인", 1),
        ("출금 요청 전달", 1),
        ("출금 완료 확인", 1),
    ],
    "subscription_cancel": [
        ("고객 의사 확인", 1),
        ("철회 서류 수취", 1),
        ("담당 부서 전달", 1),
        ("환급 처리 확인", 1),
    ],
    "documents": [
        ("서류 수취", 1),
        ("서류 내용 확인", 1),
        ("전산 입력", 0),
    ],
    "system_entry": [("전산 입력", 1), ("입력 내용 확인", 1)],
    "dept_handoff": [("담당 부서 전달", 1), ("접수 확인", 1)],
    "assignee_check": [("담당자 확인", 1)],
    "monthly": [("자료 확인", 1), ("처리", 1), ("결과 보고", 0)],
    "quarterly": [("자료 확인", 1), ("처리", 1), ("결과 보고", 0)],
    "general": [],
}

DEFAULT_SETTINGS: dict[str, str] = {
    "work_start": "08:30",
    "work_end": "17:30",
    "default_source": "phone",
    "default_due": "today",          # today | tomorrow | plus2h
    "default_due_time": "17:30",
    "notify_enabled": "1",
    "notify_pre_min": "30",
    "notify_over1_min": "30",
    "notify_over2_min": "120",
    "notify_eod_min": "30",          # 근무 종료 N분 전
    "notify_stalled_hours": "24",    # 담당자 처리 대기 지속 시간
    "urgent_sound": "system",        # system | none | <wav 경로>
    "popup_on_notify": "1",
    "mini_visible": "0",
    "mini_always_on_top": "1",
    "hotkey": "Ctrl+Shift+Space",
    "autostart": "0",
    "warn_exit_high_risk": "1",
    "backup_dir": "",
    "backup_keep": "30",
    "notion_enabled": "0",
    "notion_token": "",
    "notion_db_id": "",
    "notion_auto_sync": "1",
    "recurrence_lead_days": "3",
    "trash_keep_days": "30",
}

#: 내장 한국 공휴일(2026~2027). 음력 기반 명절은 확정 발표와 다를 수 있으므로
#: 설정 › 공휴일 화면에서 사용자가 직접 수정·추가할 수 있게 했다.
BUILTIN_HOLIDAYS: list[tuple[str, str]] = [
    # 2026
    ("2026-01-01", "신정"),
    ("2026-02-16", "설날 연휴"),
    ("2026-02-17", "설날"),
    ("2026-02-18", "설날 연휴"),
    ("2026-03-01", "삼일절"),
    ("2026-03-02", "삼일절 대체공휴일"),
    ("2026-05-05", "어린이날"),
    ("2026-05-24", "부처님오신날"),
    ("2026-05-25", "부처님오신날 대체공휴일"),
    ("2026-06-03", "지방선거"),
    ("2026-06-06", "현충일"),
    ("2026-08-15", "광복절"),
    ("2026-08-17", "광복절 대체공휴일"),
    ("2026-09-24", "추석 연휴"),
    ("2026-09-25", "추석"),
    ("2026-09-26", "추석 연휴"),
    ("2026-09-28", "추석 대체공휴일"),
    ("2026-10-03", "개천절"),
    ("2026-10-05", "개천절 대체공휴일"),
    ("2026-10-09", "한글날"),
    ("2026-12-25", "성탄절"),
    # 2027
    ("2027-01-01", "신정"),
    ("2027-02-06", "설날 연휴"),
    ("2027-02-07", "설날"),
    ("2027-02-08", "설날 연휴"),
    ("2027-02-09", "설날 대체공휴일"),
    ("2027-03-01", "삼일절"),
    ("2027-05-05", "어린이날"),
    ("2027-05-13", "부처님오신날"),
    ("2027-06-06", "현충일"),
    ("2027-08-15", "광복절"),
    ("2027-08-16", "광복절 대체공휴일"),
    ("2027-09-14", "추석 연휴"),
    ("2027-09-15", "추석"),
    ("2027-09-16", "추석 연휴"),
    ("2027-10-03", "개천절"),
    ("2027-10-04", "개천절 대체공휴일"),
    ("2027-10-09", "한글날"),
    ("2027-12-25", "성탄절"),
]


def seed_if_empty(db: Database) -> None:
    """비어 있는 항목만 채운다. 사용자가 지운 항목을 되살리지 않도록 1회성 플래그를 쓴다."""
    if db.get_meta("seeded") == "1":
        _seed_settings(db)
        return

    for order, (key, label, high_risk) in enumerate(DEFAULT_TASK_TYPES):
        db.execute(
            "INSERT OR IGNORE INTO task_types(key, label, high_risk, active, sort_order) "
            "VALUES(?,?,?,1,?)",
            (key, label, high_risk, order),
        )
    for type_key, steps in DEFAULT_STEP_TEMPLATES.items():
        for order, (name, required) in enumerate(steps):
            db.execute(
                "INSERT INTO step_templates(type_key, name, required, sort_order) VALUES(?,?,?,?)",
                (type_key, name, required, order),
            )
    db.executemany(
        "INSERT OR IGNORE INTO holidays(date, name, source) VALUES(?,?,'builtin')",
        BUILTIN_HOLIDAYS,
    )
    _seed_settings(db)
    db.set_meta("seeded", "1")


def _seed_settings(db: Database) -> None:
    db.executemany(
        "INSERT OR IGNORE INTO settings(key, value) VALUES(?,?)",
        list(DEFAULT_SETTINGS.items()),
    )
