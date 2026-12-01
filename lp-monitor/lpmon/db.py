"""SQLite 저장소. 공고 후보(자동 수집)와 담당자 입력(지원 여부·이력)을 한 DB에 두되 테이블을 분리한다."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from .config import KST, settings

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS source_status (
    source_id TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_attempt_at TEXT,
    last_success_at TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    last_count INTEGER,
    baseline_done INTEGER NOT NULL DEFAULT 0
);

-- 사업(=공고 묶음). 같은 사업의 선정공고·정정·접수현황·결과, 금투협 중복 게시를 한 건으로 묶는다.
CREATE TABLE IF NOT EXISTS programs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    institution TEXT NOT NULL,
    program_key TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    asset_tags TEXT NOT NULL DEFAULT '[]',
    deadline TEXT,
    deadline_quote TEXT,
    event_at TEXT,
    event_apply_deadline TEXT,
    event_quote TEXT,
    scale_text TEXT,
    slots_text TEXT,
    requirements TEXT NOT NULL DEFAULT '[]',
    min_aum_eok REAL,
    attachment_only INTEGER NOT NULL DEFAULT 0,
    needs_review INTEGER NOT NULL DEFAULT 0,
    first_posted TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    -- 담당자 입력
    applied INTEGER NOT NULL DEFAULT 0,
    alert_stages TEXT NOT NULL DEFAULT '[]',
    our_status TEXT,
    decline_reason TEXT,
    memo TEXT,
    UNIQUE(institution, program_key)
);

CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    ext_id TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    post_params TEXT,
    posted_date TEXT,
    category_raw TEXT,
    list_status TEXT,
    institution TEXT,
    kind TEXT NOT NULL,
    stage TEXT,
    asset_tags TEXT NOT NULL DEFAULT '[]',
    review_reasons TEXT NOT NULL DEFAULT '[]',
    program_id INTEGER REFERENCES programs(id),
    link_confidence TEXT,
    detail_status TEXT NOT NULL DEFAULT 'pending',
    detail_text TEXT,
    attachments TEXT NOT NULL DEFAULT '[]',
    content_hash TEXT,
    ai_status TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    UNIQUE(source_id, ext_id)
);
CREATE INDEX IF NOT EXISTS idx_posts_program ON posts(program_id);

CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    program_id INTEGER,
    post_id INTEGER,
    changed_at TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    program_id INTEGER,
    post_id INTEGER,
    alert_type TEXT NOT NULL,
    message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at);

CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS past_applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    year TEXT,
    lp_institution TEXT NOT NULL,
    program_name TEXT,
    asset_class TEXT,
    fund_size_eok REAL,
    requested_eok REAL,
    stage_reached TEXT,
    result TEXT,
    memo TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS allowed_ips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ip TEXT NOT NULL UNIQUE,
    label TEXT,
    added_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS holidays (
    day TEXT PRIMARY KEY,
    name TEXT
);

CREATE TABLE IF NOT EXISTS run_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    trigger TEXT NOT NULL,
    ok_sources INTEGER DEFAULT 0,
    failed_sources INTEGER DEFAULT 0,
    new_posts INTEGER DEFAULT 0,
    changed INTEGER DEFAULT 0,
    ai_calls INTEGER DEFAULT 0,
    note TEXT
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

# 2026~2027 공휴일 초기값. 정부 발표·회사 휴무 기준과 다를 수 있어 설정 화면에서 고칠 수 있다.
DEFAULT_HOLIDAYS = {
    "2026-01-01": "신정", "2026-02-16": "설날 연휴", "2026-02-17": "설날", "2026-02-18": "설날 연휴",
    "2026-03-02": "삼일절 대체공휴일", "2026-05-01": "노동절(회사 휴무 여부 확인)", "2026-05-05": "어린이날",
    "2026-05-25": "부처님오신날 대체공휴일", "2026-06-03": "지방선거일", "2026-08-17": "광복절 대체공휴일",
    "2026-09-24": "추석 연휴", "2026-09-25": "추석", "2026-10-05": "개천절 대체공휴일", "2026-10-09": "한글날",
    "2026-12-25": "성탄절",
    "2027-01-01": "신정", "2027-02-05": "설날 연휴", "2027-02-08": "설날 대체공휴일", "2027-03-01": "삼일절",
    "2027-05-05": "어린이날", "2027-05-13": "부처님오신날", "2027-08-16": "광복절 대체공휴일",
    "2027-09-14": "추석 연휴", "2027-09-15": "추석", "2027-09-16": "추석 연휴", "2027-10-04": "개천절 대체공휴일",
    "2027-10-11": "한글날 대체공휴일", "2027-12-27": "성탄절 대체공휴일",
}


# PC 2대 동기화용 컬럼. 기존 DB에도 실행 시 자동으로 추가된다.
MIGRATIONS: list[tuple[str, str, str]] = [
    ("posts", "modified_at", "TEXT"),
    ("programs", "user_updated_at", "TEXT"),
    ("past_applications", "uid", "TEXT"),
    ("past_applications", "updated_at", "TEXT"),
    ("past_applications", "deleted", "INTEGER NOT NULL DEFAULT 0"),
    ("allowed_ips", "updated_at", "TEXT"),
    ("allowed_ips", "deleted", "INTEGER NOT NULL DEFAULT 0"),
    ("holidays", "updated_at", "TEXT"),
    ("holidays", "deleted", "INTEGER NOT NULL DEFAULT 0"),
]
SEED_TIME = "2000-01-01T00:00:00+09:00"  # 초기값은 아주 오래된 시각 → 사람이 고친 값이 동기화에서 항상 이긴다


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def new_uid() -> str:
    import uuid
    return uuid.uuid4().hex


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


class DB:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or settings.db_path)
        self.conn = _connect(self.path)
        with _lock:
            self.conn.executescript(SCHEMA)
            self.conn.commit()
        self._migrate()
        self._seed()

    def _migrate(self) -> None:
        with self.tx() as c:
            for table, col, ddl in MIGRATIONS:
                cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
                if col not in cols:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
            for r in c.execute("SELECT id, created_at FROM past_applications WHERE uid IS NULL").fetchall():
                c.execute("UPDATE past_applications SET uid=?, updated_at=COALESCE(updated_at, ?) WHERE id=?",
                          (new_uid(), r["created_at"], r["id"]))
            c.execute("UPDATE allowed_ips SET updated_at=added_at WHERE updated_at IS NULL")
            c.execute("UPDATE holidays SET updated_at=? WHERE updated_at IS NULL", (SEED_TIME,))
            c.execute("UPDATE posts SET modified_at=last_seen_at WHERE modified_at IS NULL")
            c.execute("UPDATE programs SET user_updated_at=updated_at WHERE user_updated_at IS NULL "
                      "AND (applied=1 OR our_status IS NOT NULL OR memo IS NOT NULL OR decline_reason IS NOT NULL)")
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_past_uid ON past_applications(uid)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_posts_modified ON posts(modified_at)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_programs_updated ON programs(updated_at)")

    def _seed(self) -> None:
        with self.tx() as c:
            if c.execute("SELECT COUNT(*) FROM holidays").fetchone()[0] == 0:
                c.executemany("INSERT INTO holidays(day, name, updated_at) VALUES (?, ?, ?)",
                              [(d, n, SEED_TIME) for d, n in DEFAULT_HOLIDAYS.items()])
            if c.execute("SELECT COUNT(*) FROM allowed_ips").fetchone()[0] == 0:
                for ip in settings.bootstrap_allowed_ips:
                    c.execute("INSERT OR IGNORE INTO allowed_ips(ip, label, added_at, updated_at) VALUES (?, ?, ?, ?)",
                              (ip, "초기 설정", now_iso(), now_iso()))

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with _lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def q(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with _lock:
            return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with _lock:
            return self.conn.execute(sql, params).fetchone()

    # --- 앱 설정(키-값) ---
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.one("SELECT value FROM app_settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO app_settings(key, value) VALUES(?, ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # --- 회사 프로필 ---
    def get_profile(self) -> dict[str, Any]:
        row = self.one("SELECT data FROM profile WHERE id=1")
        return json.loads(row["data"]) if row else {}

    def save_profile(self, data: dict[str, Any], updated_at: str | None = None) -> None:
        data = {**data, "_updated_at": updated_at or now_iso()}
        with self.tx() as c:
            c.execute("INSERT INTO profile(id, data) VALUES(1, ?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                      (json.dumps(data, ensure_ascii=False),))

    def holidays(self) -> set[str]:
        return {r["day"] for r in self.q("SELECT day FROM holidays WHERE deleted=0")}


def jl(value: str | None) -> Any:
    """JSON 문자열 컬럼을 파이썬 값으로."""
    if not value:
        return []
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return []


def jd(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
