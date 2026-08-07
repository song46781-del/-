"""SQLite 연결과 스키마. 스키마는 파일로 두지 않고 내장해 PyInstaller 배포를 단순화한다."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_types (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    key        TEXT NOT NULL UNIQUE,
    label      TEXT NOT NULL,
    high_risk  INTEGER NOT NULL DEFAULT 0,
    active     INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS step_templates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    type_key   TEXT NOT NULL,
    name       TEXT NOT NULL,
    required   INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_step_templates_type ON step_templates(type_key, sort_order);

CREATE TABLE IF NOT EXISTS recurring_rules (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    title          TEXT NOT NULL,
    type_key       TEXT NOT NULL DEFAULT 'monthly',
    account_ref    TEXT NOT NULL DEFAULT '',
    memo           TEXT NOT NULL DEFAULT '',
    urgent         INTEGER NOT NULL DEFAULT 0,
    source         TEXT NOT NULL DEFAULT 'recurring',
    freq           TEXT NOT NULL,
    freq_value     TEXT,
    due_time       TEXT NOT NULL DEFAULT '17:30',
    holiday_policy TEXT NOT NULL DEFAULT 'prev',
    lead_days      INTEGER NOT NULL DEFAULT 3,
    active         INTEGER NOT NULL DEFAULT 1,
    last_generated TEXT,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    title          TEXT NOT NULL,
    account_ref    TEXT NOT NULL DEFAULT '',
    customer_alias TEXT NOT NULL DEFAULT '',
    type_key       TEXT NOT NULL DEFAULT 'general',
    status         TEXT NOT NULL DEFAULT 'received',
    status_manual  INTEGER NOT NULL DEFAULT 0,
    urgent         INTEGER NOT NULL DEFAULT 0,
    source         TEXT NOT NULL DEFAULT 'phone',
    memo           TEXT NOT NULL DEFAULT '',
    due_at         TEXT,
    received_at    TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    completed_at   TEXT,
    cancelled_at   TEXT,
    deleted_at     TEXT,
    rule_id        INTEGER REFERENCES recurring_rules(id) ON DELETE SET NULL,
    occurrence_key TEXT UNIQUE,
    notion_page_id TEXT,
    sync_state     TEXT NOT NULL DEFAULT 'none',
    sync_error     TEXT,
    synced_at      TEXT,
    snooze_until   TEXT,
    defer_reason   TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status_due ON tasks(status, due_at);
CREATE INDEX IF NOT EXISTS idx_tasks_deleted ON tasks(deleted_at);
CREATE INDEX IF NOT EXISTS idx_tasks_account ON tasks(account_ref);

CREATE TABLE IF NOT EXISTS task_steps (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id    INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    required   INTEGER NOT NULL DEFAULT 1,
    done       INTEGER NOT NULL DEFAULT 0,
    done_at    TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_task_steps_task ON task_steps(task_id, sort_order);

CREATE TABLE IF NOT EXISTS task_history (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id   INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    at        TEXT NOT NULL,
    kind      TEXT NOT NULL,
    detail    TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT
);
CREATE INDEX IF NOT EXISTS idx_task_history_task ON task_history(task_id, id);

CREATE TABLE IF NOT EXISTS task_notifications (
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    kind    TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY (task_id, kind)
);

CREATE TABLE IF NOT EXISTS holidays (
    date   TEXT PRIMARY KEY,
    name   TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user'
);
"""


class Database:
    """얇은 sqlite3 래퍼. 커넥션 하나를 앱 전체가 공유한다(단일 사용자 데스크톱)."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.migrate()

    # -- 스키마 -------------------------------------------------------------
    def migrate(self) -> None:
        self.conn.executescript(SCHEMA_SQL)
        current = self.get_meta("schema_version")
        if current is None:
            self.set_meta("schema_version", str(SCHEMA_VERSION))
        elif int(current) < SCHEMA_VERSION:
            # 향후 버전 업 시 여기에 단계별 ALTER 를 추가한다.
            self.set_meta("schema_version", str(SCHEMA_VERSION))
        self.conn.commit()

    def get_meta(self, key: str) -> str | None:
        row = self.query_one("SELECT value FROM meta WHERE key = ?", (key,))
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    # -- 실행 ---------------------------------------------------------------
    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        cur = self.conn.execute(sql, params)
        self.conn.commit()
        return cur

    def executemany(self, sql: str, seq) -> None:
        self.conn.executemany(sql, seq)
        self.conn.commit()

    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        return list(self.conn.execute(sql, params).fetchall())

    def query_one(self, sql: str, params: tuple = ()):
        return self.conn.execute(sql, params).fetchone()

    def scalar(self, sql: str, params: tuple = (), default=0):
        row = self.conn.execute(sql, params).fetchone()
        if row is None or row[0] is None:
            return default
        return row[0]

    def close(self) -> None:
        try:
            self.conn.commit()
        finally:
            self.conn.close()
