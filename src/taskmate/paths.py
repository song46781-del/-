"""애플리케이션 데이터 경로. 인터넷·레지스트리 없이도 동작해야 한다."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "TaskMate"
APP_TITLE = "업무 요청 관리"


def _base_dir() -> Path:
    override = os.environ.get("TASKMATE_HOME")
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        root = os.environ.get("APPDATA") or os.path.expanduser("~")
        return Path(root) / APP_NAME
    return Path(os.path.expanduser("~")) / ".taskmate"


BASE_DIR = _base_dir()
DB_PATH = BASE_DIR / "taskmate.db"
BACKUP_DIR = BASE_DIR / "backups"
LOG_PATH = BASE_DIR / "taskmate.log"


def ensure_dirs() -> None:
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)


def resource_path(*parts: str) -> Path:
    """PyInstaller onefile 로 묶였을 때도 동작하는 리소스 경로."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base).joinpath(*parts)
    return Path(__file__).resolve().parent.joinpath(*parts)
