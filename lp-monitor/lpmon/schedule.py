"""평일(공휴일 제외) 지정 시각에 수집을 실행하는 백그라운드 스케줄러와 장애 판정."""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta

from .config import KST, settings
from .db import DB

log = logging.getLogger(__name__)

FAIL_ALERT_THRESHOLD = 3  # 같은 게시판 연속 실패 횟수(하루 4회 실행 기준 약 하루)


def _slots(run_times: list[str]) -> list[tuple[int, int]]:
    out = []
    for t in run_times:
        h, m = t.split(":")
        out.append((int(h), int(m)))
    return sorted(out)


def is_workday(d: date, holidays: set[str]) -> bool:
    return d.weekday() < 5 and d.isoformat() not in holidays


def next_run(now: datetime, run_times: list[str], holidays: set[str]) -> datetime:
    slots = _slots(run_times)
    d = now.date()
    for _ in range(30):
        if is_workday(d, holidays):
            for h, m in slots:
                cand = datetime(d.year, d.month, d.day, h, m, tzinfo=KST)
                if cand > now:
                    return cand
        d += timedelta(days=1)
    raise RuntimeError("30일 안에 실행할 평일이 없습니다(공휴일 설정 확인)")


def prev_slot(now: datetime, run_times: list[str], holidays: set[str]) -> datetime | None:
    slots = _slots(run_times)
    d = now.date()
    for _ in range(30):
        if is_workday(d, holidays):
            for h, m in reversed(slots):
                cand = datetime(d.year, d.month, d.day, h, m, tzinfo=KST)
                if cand <= now:
                    return cand
        d -= timedelta(days=1)
    return None


def health(db: DB, now: datetime | None = None) -> dict:
    """대시보드 상단 경고용 상태."""
    now = now or datetime.now(KST)
    issues: list[str] = []
    rows = [dict(r) for r in db.q("SELECT * FROM source_status")]
    from .sources import SOURCE_MAP
    for r in rows:
        if not r["enabled"]:
            continue
        name = SOURCE_MAP[r["source_id"]].name + " " + SOURCE_MAP[r["source_id"]].board if r["source_id"] in SOURCE_MAP else r["source_id"]
        if r["consecutive_failures"] >= FAIL_ALERT_THRESHOLD:
            issues.append(f"[장애] {name}: {r['consecutive_failures']}회 연속 실패 — {r['last_error']}. 수동 확인 필요")
        elif r["consecutive_failures"] > 0:
            issues.append(f"[경고] {name}: 최근 실패({r['last_error']})")
    last = db.one("SELECT * FROM run_log WHERE trigger IN ('schedule','catch-up') ORDER BY id DESC LIMIT 1")
    ps = prev_slot(now, settings.run_times, db.holidays())
    if settings.scheduler_enabled and ps is not None:
        started = datetime.fromisoformat(last["started_at"]) if last else None
        if (started is None or started < ps - timedelta(minutes=10)) and now - ps > timedelta(minutes=30):
            issues.append(f"[장애] 예정된 수집({ps:%m/%d %H:%M})이 실행되지 않았습니다 — 서버·스케줄러 확인 필요")
    return {"ok": not any(i.startswith("[장애]") for i in issues), "issues": issues,
            "last_run": dict(last) if last else None, "next_run": next_run(now, settings.run_times, db.holidays()).isoformat()}


class Scheduler(threading.Thread):
    daemon = True

    def __init__(self, db: DB):
        super().__init__(name="lpmon-scheduler")
        self.db = db
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def _catch_up(self) -> None:
        """PC가 꺼져 있어 놓친 오늘 회차가 있으면 시작 직후 한 번 실행."""
        now = datetime.now(KST)
        ps = prev_slot(now, settings.run_times, self.db.holidays())
        if ps is None or ps.date() != now.date():
            return
        last = self.db.one("SELECT started_at FROM run_log WHERE trigger IN ('schedule','catch-up') ORDER BY id DESC LIMIT 1")
        if last is None or datetime.fromisoformat(last["started_at"]) < ps:
            self._run("catch-up", slot=ps)

    def _peer_covers(self, trigger: str, slot: datetime | None) -> str | None:
        """다른 PC가 이번 회차를 맡으면 그 이유를 돌려준다(이 PC는 수집하지 않고 동기화로 받음)."""
        from . import sync
        if not sync.enabled():
            return None
        info = sync.ping_peer()
        if not info:
            return None
        if trigger == "schedule" and settings.node_role == "secondary" and info.get("role") == "primary":
            return f"주 PC({info.get('node')})가 켜져 있어 수집을 맡김"
        last = info.get("last_collect_at")
        if trigger == "catch-up" and slot is not None and last and datetime.fromisoformat(last) >= slot:
            return f"다른 PC({info.get('node')})가 이미 이번 회차를 수집함"
        return None

    def _run(self, trigger: str, slot: datetime | None = None) -> None:
        from . import sync
        from .collect import run_collection
        from .db import now_iso
        try:
            reason = self._peer_covers(trigger, slot)
            if reason:
                with self.db.tx() as c:
                    c.execute("INSERT INTO run_log(started_at, finished_at, trigger, note) VALUES (?,?,?,?)",
                              (now_iso(), now_iso(), trigger, reason))
                log.info("수집 생략: %s", reason)
                sync.pull(self.db)
                return
            log.info("수집 시작(%s)", trigger)
            log.info("수집 결과: %s", run_collection(self.db, trigger))
        except Exception:
            log.exception("수집 실행 오류")

    def run(self) -> None:
        self._catch_up()
        while not self._stop.is_set():
            nxt = next_run(datetime.now(KST), settings.run_times, self.db.holidays())
            while not self._stop.is_set():
                remain = (nxt - datetime.now(KST)).total_seconds()
                if remain <= 0:
                    break
                time.sleep(min(remain, 30))
            if self._stop.is_set():
                return
            self._run("schedule", slot=nxt)
