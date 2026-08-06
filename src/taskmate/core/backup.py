"""백업·복원·CSV. 데이터 유실이 가장 큰 위험이므로 모든 파괴적 동작 전에 백업을 남긴다."""
from __future__ import annotations

import csv
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from .db import Database
from .repo import Repo
from .util import fmt_dt, now, parse_dt

CSV_COLUMNS = [
    "id", "title", "account_ref", "customer_alias", "type_key", "type_label",
    "status", "urgent", "source", "memo", "due_at", "received_at", "created_at",
    "updated_at", "completed_at", "cancelled_at", "steps",
]

#: CSV 의 steps 컬럼 형식:  "단계명|필수(1/0)|완료(1/0)" 를 ';' 로 이어붙임
_STEP_SEP = ";"
_FIELD_SEP = "|"


def backup_db(db: Database, backup_dir: Path, tag: str = "auto", keep: int = 30) -> Path:
    """sqlite backup API 로 무결한 사본을 만든다(파일 복사는 WAL 중 깨질 수 있다)."""
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = backup_dir / f"taskmate_{stamp}_{tag}.db"

    dest = sqlite3.connect(str(target))
    try:
        db.conn.backup(dest)
    finally:
        dest.close()
    prune_backups(backup_dir, keep)
    return target


def prune_backups(backup_dir: Path, keep: int = 30) -> list[Path]:
    files = sorted(Path(backup_dir).glob("taskmate_*.db"), key=lambda p: p.stat().st_mtime,
                   reverse=True)
    removed = []
    for path in files[max(1, keep):]:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            pass
    return removed


def list_backups(backup_dir: Path) -> list[tuple[Path, datetime, int]]:
    result = []
    for path in Path(backup_dir).glob("taskmate_*.db"):
        stat = path.stat()
        result.append((path, datetime.fromtimestamp(stat.st_mtime), stat.st_size))
    return sorted(result, key=lambda item: item[1], reverse=True)


def restore_backup(db_path: Path, backup_path: Path) -> Path:
    """복원 전에 현재 DB 를 'prerestore' 로 남긴다. 되돌릴 길을 항상 열어 둔다."""
    db_path, backup_path = Path(db_path), Path(backup_path)
    safety = db_path.with_name(f"{db_path.stem}_prerestore_{datetime.now():%Y%m%d_%H%M%S}.db")
    if db_path.exists():
        shutil.copy2(db_path, safety)
    for suffix in ("-wal", "-shm"):
        side = db_path.with_name(db_path.name + suffix)
        if side.exists():
            side.unlink()
    shutil.copy2(backup_path, db_path)
    return safety


def should_backup_today(db: Database) -> bool:
    last = db.get_meta("last_daily_backup")
    return (last or "")[:10] != fmt_dt(now())[:10]


def mark_backup_done(db: Database) -> None:
    db.set_meta("last_daily_backup", fmt_dt(now()))


# ------------------------------------------------------------------ CSV
def export_csv(repo: Repo, path: Path, include_closed: bool = True) -> int:
    tasks = repo.open_tasks() + (repo.closed_tasks(limit=100000) if include_closed else [])
    tasks.sort(key=lambda t: t.id)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for task in tasks:
            writer.writerow({
                "id": task.id,
                "title": task.title,
                "account_ref": task.account_ref,
                "customer_alias": task.customer_alias,
                "type_key": task.type_key,
                "type_label": task.type_label,
                "status": task.status,
                "urgent": int(task.urgent),
                "source": task.source,
                "memo": task.memo,
                "due_at": fmt_dt(task.due_at) or "",
                "received_at": fmt_dt(task.received_at) or "",
                "created_at": fmt_dt(task.created_at) or "",
                "updated_at": fmt_dt(task.updated_at) or "",
                "completed_at": fmt_dt(task.completed_at) or "",
                "cancelled_at": fmt_dt(task.cancelled_at) or "",
                "steps": _STEP_SEP.join(
                    _FIELD_SEP.join([s.name, str(int(s.required)), str(int(s.done))])
                    for s in task.steps
                ),
            })
    return len(tasks)


def import_csv(repo: Repo, path: Path) -> tuple[int, list[str]]:
    """제목만 있어도 받아들인다. 실패한 행은 건너뛰고 사유를 모아 돌려준다."""
    created, errors = 0, []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for lineno, row in enumerate(csv.DictReader(fh), start=2):
            title = (row.get("title") or row.get("업무명") or "").strip()
            if not title:
                errors.append(f"{lineno}행: 제목 없음 — 건너뜀")
                continue
            try:
                steps = _parse_steps(row.get("steps") or "")
                task_id = repo.create_task(
                    title,
                    account_ref=row.get("account_ref") or row.get("계좌") or "",
                    customer_alias=row.get("customer_alias") or "",
                    type_key=(row.get("type_key") or "general").strip() or "general",
                    urgent=str(row.get("urgent") or "0").strip() in ("1", "true", "True", "긴급"),
                    source=(row.get("source") or "other").strip() or "other",
                    memo=row.get("memo") or "",
                    due_at=parse_dt(row.get("due_at")),
                    steps=[(name, required) for name, required, _ in steps],
                    apply_template=not steps,
                )
                for index, (_, _, done) in enumerate(steps):
                    if done:
                        task = repo.get(task_id)
                        if task and index < len(task.steps):
                            repo.set_step_done(task.steps[index].id, True)
                status = (row.get("status") or "").strip()
                if status == "done":
                    repo.complete_task(task_id, force=True)
                elif status == "cancelled":
                    repo.cancel_task(task_id, "CSV 가져오기")
                created += 1
            except Exception as exc:  # 한 행의 실패가 전체를 막지 않게 한다
                errors.append(f"{lineno}행: {exc}")
    return created, errors


def _parse_steps(raw: str) -> list[tuple[str, bool, bool]]:
    steps = []
    for chunk in raw.split(_STEP_SEP):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = chunk.split(_FIELD_SEP)
        name = parts[0].strip()
        if not name:
            continue
        required = parts[1].strip() == "1" if len(parts) > 1 else True
        done = parts[2].strip() == "1" if len(parts) > 2 else False
        steps.append((name, required, done))
    return steps
