"""설정 접근. DB 는 문자열만 저장하고 여기서 형변환한다."""
from __future__ import annotations

from .db import Database
from .seed import DEFAULT_SETTINGS


class Settings:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._cache: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        self._cache = {r["key"]: r["value"] for r in self.db.query("SELECT key, value FROM settings")}

    def get(self, key: str, default: str | None = None) -> str:
        if key in self._cache:
            return self._cache[key]
        return DEFAULT_SETTINGS.get(key, default if default is not None else "")

    def get_int(self, key: str, default: int = 0) -> int:
        try:
            return int(str(self.get(key)).strip())
        except (TypeError, ValueError):
            return default

    def get_bool(self, key: str, default: bool = False) -> bool:
        value = str(self.get(key)).strip().lower()
        if value in ("1", "true", "yes", "on"):
            return True
        if value in ("0", "false", "no", "off"):
            return False
        return default

    def set(self, key: str, value) -> None:
        text = "1" if value is True else "0" if value is False else str(value)
        self.db.execute(
            "INSERT INTO settings(key, value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, text),
        )
        self._cache[key] = text

    def set_many(self, values: dict) -> None:
        for key, value in values.items():
            self.set(key, value)

    def as_dict(self) -> dict[str, str]:
        merged = dict(DEFAULT_SETTINGS)
        merged.update(self._cache)
        return merged
