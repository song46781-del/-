"""Notion 단방향(로컬 → Notion) 동기화.

선택 기능이다. 이 모듈에서 예외가 나더라도 로컬 데이터는 이미 커밋된 상태이며,
호출 측은 실패를 `sync_state='failed'` 로만 기록한다.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from .enums import SOURCE_LABELS, STATUS_LABELS
from .models import Task
from .repo import Repo
from .util import fmt_dt, mask_account_ref, parse_dt

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
TIMEOUT = 15

PROP_TITLE = "업무명"
PROP_ACCOUNT = "계좌 식별번호"
PROP_TYPE = "업무 유형"
PROP_SOURCE = "요청 경로"
PROP_URGENT = "긴급 여부"
PROP_DUE = "처리기한"
PROP_STATUS = "상태"
PROP_STEPS = "후속 단계"
PROP_MEMO = "메모"
PROP_CREATED = "등록일"
PROP_COMPLETED = "완료일"
PROP_LOCAL_ID = "로컬 업무 ID"


class NotionError(Exception):
    pass


@dataclass
class SyncResult:
    ok: int = 0
    failed: int = 0
    errors: list[str] = None

    def __post_init__(self):
        if self.errors is None:
            self.errors = []


class NotionClient:
    def __init__(self, token: str, database_id: str) -> None:
        self.token = (token or "").strip()
        self.database_id = (database_id or "").strip().replace("-", "")

    @property
    def configured(self) -> bool:
        return bool(self.token and self.database_id)

    # -- 저수준 -------------------------------------------------------------
    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        if not self.token:
            raise NotionError("Notion API 토큰이 설정되지 않았습니다.")
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(f"{API}{path}", data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Notion-Version", VERSION)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = json.loads(exc.read().decode("utf-8")).get("message", "")
            except Exception:
                pass
            raise NotionError(f"HTTP {exc.code} {body}".strip()) from exc
        except urllib.error.URLError as exc:
            raise NotionError(f"네트워크 오류: {exc.reason}") from exc
        except TimeoutError as exc:
            raise NotionError("응답 시간 초과") from exc

    # -- 연결 확인 ----------------------------------------------------------
    def test(self) -> str:
        if not self.configured:
            raise NotionError("토큰과 데이터베이스 ID 를 모두 입력해 주세요.")
        info = self._request("GET", f"/databases/{self.database_id}")
        title = "".join(part.get("plain_text", "") for part in info.get("title", []))
        props = ", ".join(info.get("properties", {}).keys())
        return f"연결 성공: {title or '(제목 없음)'}\n속성: {props}"

    # -- 매핑 ---------------------------------------------------------------
    def properties_for(self, task: Task) -> dict:
        steps = " / ".join(
            ("✔ " if s.done else "☐ ") + s.name for s in task.steps
        )[:1900]
        props: dict = {
            PROP_TITLE: {"title": [{"text": {"content": task.title[:200]}}]},
            PROP_ACCOUNT: _text(task.account_ref),
            PROP_TYPE: _select(task.type_label or task.type_key),
            PROP_SOURCE: _select(SOURCE_LABELS.get(task.source, task.source)),
            PROP_URGENT: _select("긴급" if task.urgent else "일반"),
            PROP_STATUS: _select(STATUS_LABELS.get(task.status, task.status)),
            PROP_STEPS: _text(steps),
            PROP_MEMO: _text(task.memo[:1900]),
            PROP_LOCAL_ID: {"number": task.id},
        }
        if task.due_at:
            props[PROP_DUE] = {"date": {"start": task.due_at.isoformat(timespec="minutes")}}
        if task.created_at:
            props[PROP_CREATED] = {"date": {"start": task.created_at.isoformat(timespec="minutes")}}
        props[PROP_COMPLETED] = (
            {"date": {"start": task.completed_at.isoformat(timespec="minutes")}}
            if task.completed_at else {"date": None}
        )
        return props

    def push(self, task: Task) -> str:
        """생성 또는 갱신 후 Notion 페이지 ID 를 돌려준다."""
        props = self.properties_for(task)
        if task.notion_page_id:
            try:
                self._request("PATCH", f"/pages/{task.notion_page_id}", {"properties": props})
                return task.notion_page_id
            except NotionError as exc:
                # 페이지가 지워졌으면 새로 만든다.
                if "404" not in str(exc):
                    raise
        page = self._request("POST", "/pages", {
            "parent": {"database_id": self.database_id},
            "properties": props,
        })
        page_id = page.get("id")
        if not page_id:
            raise NotionError("페이지 ID 를 받지 못했습니다.")
        return page_id

    def query_all(self, limit: int = 500) -> list[dict]:
        results, cursor = [], None
        while len(results) < limit:
            payload = {"page_size": 100}
            if cursor:
                payload["start_cursor"] = cursor
            data = self._request("POST", f"/databases/{self.database_id}/query", payload)
            results.extend(data.get("results", []))
            if not data.get("has_more"):
                break
            cursor = data.get("next_cursor")
        return results[:limit]


def sync_pending(repo: Repo, client: NotionClient, limit: int = 50) -> SyncResult:
    """대기·실패 건을 순서대로 밀어 올린다. 한 건 실패가 나머지를 막지 않는다."""
    result = SyncResult()
    if not client.configured:
        result.errors.append("Notion 설정이 완료되지 않았습니다.")
        return result
    for task in repo.pending_sync(limit=limit):
        try:
            page_id = client.push(task)
            repo.set_sync_result(task.id, True, page_id=page_id)
            result.ok += 1
        except NotionError as exc:
            repo.set_sync_result(task.id, False, error=str(exc))
            result.errors.append(f"{task.label()}: {exc}")
            result.failed += 1
        except Exception as exc:  # 예기치 못한 오류도 로컬을 망가뜨리지 않는다
            repo.set_sync_result(task.id, False, error=repr(exc))
            result.errors.append(f"{task.label()}: {exc!r}")
            result.failed += 1
    return result


def import_from_notion(repo: Repo, client: NotionClient, limit: int = 500) -> tuple[int, list[str]]:
    """기존 Notion DB 를 로컬로 1회 수입한다(마이그레이션용).

    페이지 ID 를 매핑에 남기므로 이후 동기화에서 중복 생성되지 않는다.
    """
    imported, errors = 0, []
    existing = {
        row["notion_page_id"] for row in
        repo.db.query("SELECT notion_page_id FROM tasks WHERE notion_page_id IS NOT NULL")
    }
    for page in client.query_all(limit=limit):
        page_id = page.get("id")
        if not page_id or page_id in existing:
            continue
        props = page.get("properties", {})
        title = _plain(props.get(PROP_TITLE))
        if not title:
            continue
        try:
            task_id = repo.create_task(
                title,
                account_ref=mask_account_ref(_plain(props.get(PROP_ACCOUNT))),
                memo=_plain(props.get(PROP_MEMO)),
                urgent=_plain(props.get(PROP_URGENT)) == "긴급",
                source="other",
                due_at=parse_dt((props.get(PROP_DUE, {}).get("date") or {}).get("start", "")[:16]
                                .replace("T", " ")),
                apply_template=False,
            )
            repo.db.execute(
                "UPDATE tasks SET notion_page_id = ?, sync_state = 'synced', synced_at = ? "
                "WHERE id = ?",
                (page_id, fmt_dt(repo.get(task_id).created_at), task_id),
            )
            imported += 1
        except Exception as exc:
            errors.append(f"{title}: {exc}")
    return imported, errors


# ------------------------------------------------------------------ 헬퍼
def _text(value: str | None) -> dict:
    return {"rich_text": [{"text": {"content": (value or "")[:1900]}}] if value else []}


def _select(value: str | None) -> dict:
    return {"select": {"name": value[:100]} if value else None}


def _plain(prop: dict | None) -> str:
    if not prop:
        return ""
    for key in ("title", "rich_text"):
        if key in prop:
            return "".join(part.get("plain_text", "") for part in prop[key])
    if "select" in prop and prop["select"]:
        return prop["select"].get("name", "")
    return ""
