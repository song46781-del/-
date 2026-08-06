"""앱 전역 컨텍스트. UI 가 DB·설정·달력을 한 곳에서 얻도록 묶는다."""
from __future__ import annotations

from pathlib import Path

from .. import paths
from .backup import backup_db, mark_backup_done, should_backup_today
from .db import Database
from .holidays import HolidayCalendar
from .notion import NotionClient
from .recurrence import generate_due
from .repo import Repo
from .seed import seed_if_empty
from .settings import Settings


class AppContext:
    def __init__(self, db_path: str | Path | None = None) -> None:
        paths.ensure_dirs()
        self.db = Database(db_path or paths.DB_PATH)
        seed_if_empty(self.db)
        self.settings = Settings(self.db)
        self.repo = Repo(self.db)
        self.calendar = HolidayCalendar(self.db)

    # -- 시작 시 정리 작업 ---------------------------------------------------
    def startup_tasks(self) -> dict:
        """반복 업무 생성, 휴지통 정리, 하루 1회 백업을 한 번에 처리한다."""
        report = {"generated": [], "purged": 0, "backup": None, "errors": []}
        try:
            report["generated"] = generate_due(self.repo, self.calendar)
        except Exception as exc:
            report["errors"].append(f"반복 업무 생성 실패: {exc}")
        try:
            report["purged"] = self.repo.purge_trash(self.settings.get_int("trash_keep_days", 30))
        except Exception as exc:
            report["errors"].append(f"휴지통 정리 실패: {exc}")
        try:
            if should_backup_today(self.db):
                report["backup"] = str(self.backup("daily"))
                mark_backup_done(self.db)
        except Exception as exc:
            report["errors"].append(f"자동 백업 실패: {exc}")
        return report

    # -- 백업 ---------------------------------------------------------------
    @property
    def backup_dir(self) -> Path:
        configured = self.settings.get("backup_dir", "").strip()
        return Path(configured) if configured else paths.BACKUP_DIR

    def backup(self, tag: str = "auto") -> Path:
        return backup_db(self.db, self.backup_dir, tag=tag,
                         keep=self.settings.get_int("backup_keep", 30))

    # -- Notion -------------------------------------------------------------
    def notion_client(self) -> NotionClient | None:
        if not self.settings.get_bool("notion_enabled"):
            return None
        client = NotionClient(self.settings.get("notion_token"),
                              self.settings.get("notion_db_id"))
        return client if client.configured else None

    def close(self) -> None:
        self.db.close()
