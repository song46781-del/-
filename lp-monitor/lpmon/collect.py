"""수집 실행: 목록 수집 → 분류 → 사업 묶기 → 상세 추출 → 변경 감지 → 알림 생성.

명령줄에서 한 번 실행:  python -m lpmon.collect --once
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import re
import threading
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Any

from . import ai_extract
from .classify import (FIRST_NOTICE_KINDS, K_CHANGE, K_EVENT, K_PROGRESS, K_REVIEW, K_UNRELATED, S_CHANGE, S_EVENT,
                       S_NOTICE, classify)
from .config import KST, settings
from .db import DB, jd, jl, now_iso
from .extract import extract
from .sources import SOURCE_MAP, SOURCES, Fetcher, FetchError, ListItem, Source, parse_detail, parse_list

log = logging.getLogger(__name__)
_run_lock = threading.Lock()

DETAIL_KINDS = FIRST_NOTICE_KINDS | {K_EVENT, K_CHANGE, K_REVIEW}
BASELINE_DETAIL_DAYS = 45
LINK_WINDOW_DAYS = 400
FUZZY_THRESHOLD = 0.86
PROGRAM_FIELDS = ["deadline", "event_at", "event_apply_deadline", "scale_text", "slots_text", "min_aum_eok"]
FIELD_LABEL = {"deadline": "접수 마감", "event_at": "설명회 일시", "event_apply_deadline": "설명회 신청 마감",
               "scale_text": "규모", "slots_text": "선정 수", "min_aum_eok": "AUM 요건(억원)", "requirements": "자격요건"}


def _today() -> date:
    return datetime.now(KST).date()


def _stable_hash(text: str, attachments: list[str]) -> str:
    """조회수처럼 매번 바뀌는 숫자 줄은 빼고 본문+첨부파일명으로 해시."""
    keep = []
    prev_was_hits = False
    for ln in (text or "").split("\n"):
        s = ln.strip()
        if prev_was_hits and re.fullmatch(r"[\d,]+", s):
            prev_was_hits = False
            continue
        prev_was_hits = "조회" in s
        if "조회" in s or re.fullmatch(r"[\d,\s]+", s):
            continue
        keep.append(s)
    blob = "\n".join(keep) + "\n#" + "|".join(attachments)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class Collector:
    def __init__(self, db: DB, fetcher: Fetcher | None = None, use_ai: bool | None = None, today: date | None = None):
        self.db = db
        self.f = fetcher or Fetcher()
        self.use_ai = ai_extract.available() if use_ai is None else use_ai
        self.today = today or _today()
        self.stats = {"ok_sources": 0, "failed_sources": 0, "new_posts": 0, "changed": 0, "ai_calls": 0}

    # ---------- 공통 ----------
    def alert(self, program_id: int | None, post_id: int | None, alert_type: str, message: str) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO alerts(created_at, program_id, post_id, alert_type, message) VALUES (?,?,?,?,?)",
                      (now_iso(), program_id, post_id, alert_type, message))

    def change(self, program_id: int | None, post_id: int | None, field: str, old: Any, new: Any) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO changes(program_id, post_id, changed_at, field, old_value, new_value) VALUES (?,?,?,?,?,?)",
                      (program_id, post_id, now_iso(), field, None if old is None else str(old),
                       None if new is None else str(new)))
        self.stats["changed"] += 1

    def ensure_status(self, src: Source) -> dict:
        with self.db.tx() as c:
            c.execute("INSERT OR IGNORE INTO source_status(source_id, enabled) VALUES (?, ?)",
                      (src.id, 1 if src.enabled_default else 0))
        return dict(self.db.one("SELECT * FROM source_status WHERE source_id=?", (src.id,)))

    # ---------- 사업 묶기 ----------
    def attach_program(self, cls, item: ListItem, src: Source) -> tuple[int, str]:
        inst = cls.institution or src.name
        key = cls.program_key or f"post:{src.id}:{item.ext_id}"
        posted = item.posted_date or self.today.isoformat()
        since = (date.fromisoformat(posted) - timedelta(days=LINK_WINDOW_DAYS)).isoformat()
        rows = [dict(r) for r in self.db.q(
            "SELECT * FROM programs WHERE institution=? AND (first_posted IS NULL OR first_posted>=?) ORDER BY id DESC",
            (inst, since))]
        if cls.kind != K_UNRELATED:
            exact = [r for r in rows if r["program_key"] == key]
            if exact:
                return exact[0]["id"], "확정"
            if len(key) >= 6:
                best, best_r = None, 0.0
                digits = re.findall(r"\d+", key)
                for r in rows:
                    if r["kind"] == K_UNRELATED or r["program_key"].startswith("post:"):
                        continue
                    # 연도·차수·호수가 다르면(2차 vs 3차) 비슷해도 다른 사업
                    if re.findall(r"\d+", r["program_key"]) != digits:
                        continue
                    ratio = SequenceMatcher(None, key, r["program_key"]).ratio()
                    if ratio > best_r:
                        best, best_r = r, ratio
                if best is not None and best_r >= FUZZY_THRESHOLD:
                    return best["id"], "추정"
        else:
            exact = [r for r in rows if r["program_key"] == key]
            if exact:
                return exact[0]["id"], "확정"
        title = re.sub(r"^\s*(?:[\[【][^\]】]{1,30}[\]】]\s*)+", "", item.title).strip()
        with self.db.tx() as c:
            cur = c.execute(
                "INSERT INTO programs(institution, program_key, title, kind, asset_tags, needs_review, first_posted, "
                "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (inst, key, title, cls.kind, jd(cls.asset_tags), 1 if cls.kind == K_REVIEW else 0,
                 item.posted_date, now_iso(), now_iso()))
            return cur.lastrowid, "신규"

    def _merge_program_from_post(self, program_id: int, cls, item: ListItem) -> None:
        p = dict(self.db.one("SELECT * FROM programs WHERE id=?", (program_id,)))
        tags = sorted(set(jl(p["asset_tags"])) | set(cls.asset_tags))
        updates: dict[str, Any] = {"asset_tags": jd(tags), "updated_at": now_iso()}
        # 결과·현황 글만 먼저 본 사업에 최초 공고가 들어오면 유형·제목을 공고 기준으로 바꾼다
        if cls.kind in FIRST_NOTICE_KINDS and p["kind"] not in FIRST_NOTICE_KINDS:
            updates["kind"] = cls.kind
            updates["title"] = re.sub(r"^\s*(?:[\[【][^\]】]{1,30}[\]】]\s*)+", "", item.title).strip()
        if item.posted_date and (not p["first_posted"] or item.posted_date < p["first_posted"]):
            updates["first_posted"] = item.posted_date
        if cls.kind == K_REVIEW and p["kind"] == K_REVIEW:
            updates["needs_review"] = 1
        sets = ", ".join(f"{k}=?" for k in updates)
        with self.db.tx() as c:
            c.execute(f"UPDATE programs SET {sets} WHERE id=?", (*updates.values(), program_id))

    # ---------- 목록 처리 ----------
    def process_item(self, src: Source, item: ListItem, baseline: bool) -> None:
        row = self.db.one("SELECT * FROM posts WHERE source_id=? AND ext_id=?", (src.id, item.ext_id))
        if row:
            with self.db.tx() as c:
                c.execute("UPDATE posts SET last_seen_at=? WHERE id=?", (now_iso(), row["id"]))
            if row["title"] != item.title:
                self.change(row["program_id"], row["id"], "제목", row["title"], item.title)
                with self.db.tx() as c:
                    c.execute("UPDATE posts SET title=?, modified_at=? WHERE id=?", (item.title, now_iso(), row["id"]))
                if row["kind"] != K_UNRELATED:
                    self.alert(row["program_id"], row["id"], "변경", f"제목 변경: {row['title']} → {item.title}")
            return

        cls = classify(item.title, item.category_raw, src.name, src.aggregator, src.noisy)
        program_id, conf = self.attach_program(cls, item, src)
        self._merge_program_from_post(program_id, cls, item)
        detail_status = "pending" if cls.kind in DETAIL_KINDS else "skipped"
        if baseline and detail_status == "pending" and item.posted_date:
            if date.fromisoformat(item.posted_date) < self.today - timedelta(days=BASELINE_DETAIL_DAYS):
                detail_status = "skipped_old"
        with self.db.tx() as c:
            cur = c.execute(
                "INSERT INTO posts(source_id, ext_id, title, url, post_params, posted_date, category_raw, list_status, "
                "institution, kind, stage, asset_tags, review_reasons, program_id, link_confidence, detail_status, "
                "first_seen_at, last_seen_at, modified_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (src.id, item.ext_id, item.title, item.url, jd(item.post_params) if item.post_params else None,
                 item.posted_date, item.category_raw, item.list_status, cls.institution, cls.kind, cls.stage,
                 jd(cls.asset_tags), jd(cls.review_reasons), program_id, conf, detail_status, now_iso(), now_iso(), now_iso()))
            post_id = cur.lastrowid
        self.stats["new_posts"] += 1
        if baseline:
            return
        inst = cls.institution or src.name
        head = f"[{inst}] {item.title}"
        if cls.kind in FIRST_NOTICE_KINDS:
            self.alert(program_id, post_id, "재공고" if "재공고" in cls.flags else "신규 공고", head)
        elif cls.kind == K_EVENT:
            self.alert(program_id, post_id, "설명회", head)
        elif cls.kind == K_CHANGE:
            self.alert(program_id, post_id, "정정·변경", head)
        elif cls.kind == K_PROGRESS:
            self.alert(program_id, post_id, "진행 단계", f"{head} ({cls.stage})")
        elif cls.kind == K_REVIEW:
            self.alert(program_id, post_id, "확인 필요", f"{head} — {'; '.join(cls.review_reasons)}")
        if conf == "추정":
            self.alert(program_id, post_id, "확인 필요", f"{head} — 기존 사업과 같은 공고로 '추정' 연결됨. 맞는지 확인")

    # ---------- 상세 처리 ----------
    def fetch_detail(self, src: Source, post: dict) -> tuple[str, list[str]]:
        params = jl(post["post_params"]) if post["post_params"] else None
        if params:
            html = self.f.fetch(params["url"], encoding=src.encoding, data=params["data"])
        else:
            html = self.f.fetch(post["url"], encoding=src.encoding)
        return parse_detail(html, post["title"])

    def apply_detail(self, post: dict, text: str, attachments: list[str], baseline: bool, recheck: bool = False) -> None:
        h = _stable_hash(text, attachments)
        if recheck and h == post["content_hash"]:
            with self.db.tx() as c:
                c.execute("UPDATE posts SET last_seen_at=? WHERE id=?", (now_iso(), post["id"]))
            return
        year = int(post["posted_date"][:4]) if post["posted_date"] else self.today.year
        ex = extract(text, year)
        with self.db.tx() as c:
            c.execute("UPDATE posts SET detail_text=?, attachments=?, content_hash=?, detail_status='done', modified_at=? "
                      "WHERE id=?", (text, jd(attachments), h, now_iso(), post["id"]))
        if recheck:
            self.change(post["program_id"], post["id"], "본문", "이전 본문", "본문 또는 첨부파일이 바뀜")
            self.alert(post["program_id"], post["id"], "정정·변경",
                       f"본문·첨부 변경 감지: {post['title']} — 원문 확인 필요")
            with self.db.tx() as c:
                c.execute("UPDATE posts SET ai_status=NULL, modified_at=? WHERE id=?", (now_iso(), post["id"]))
        self.merge_fields(post, {
            "deadline": ex.deadline, "deadline_quote": ex.deadline_quote, "event_at": ex.event_at,
            "event_apply_deadline": ex.event_apply_deadline, "event_quote": ex.event_quote,
            "scale_text": ex.scale_text, "slots_text": ex.slots_text, "min_aum_eok": ex.min_aum_eok,
            "requirements": ex.requirements, "attachment_only": ex.attachment_only,
        }, baseline, only_fill=False)

    def merge_fields(self, post: dict, vals: dict, baseline: bool, only_fill: bool) -> None:
        """상세에서 뽑은 값을 사업에 반영. 바뀐 값은 변경 이력·알림을 남긴다.
        진행경과 글(결과·현황)의 값은 공고 값을 덮어쓰지 않는다."""
        pid = post["program_id"]
        p = dict(self.db.one("SELECT * FROM programs WHERE id=?", (pid,)))
        authoritative = post["stage"] in (S_NOTICE, S_CHANGE, S_EVENT, None) and post["kind"] != K_PROGRESS
        updates: dict[str, Any] = {}
        for f in PROGRAM_FIELDS:
            new = vals.get(f)
            if new is None:
                continue
            old = p[f]
            if old is None:
                updates[f] = new
                if f == "deadline":
                    updates["deadline_quote"] = vals.get("deadline_quote")
                if f == "event_at":
                    updates["event_quote"] = vals.get("event_quote")
                    if not baseline:
                        self.alert(pid, post["id"], "설명회",
                                   f"[{p['institution']}] {p['title']} — 설명회 {new}"
                                   + (f" / 신청 마감 {vals.get('event_apply_deadline')}" if vals.get("event_apply_deadline") else ""))
            elif str(old) != str(new) and authoritative and not only_fill:
                updates[f] = new
                if f == "deadline":
                    updates["deadline_quote"] = vals.get("deadline_quote")
                if f == "event_at":
                    updates["event_quote"] = vals.get("event_quote")
                self.change(pid, post["id"], FIELD_LABEL[f], old, new)
                if not baseline:
                    self.alert(pid, post["id"], "정정·변경",
                               f"[{p['institution']}] {p['title']} — {FIELD_LABEL[f]} 변경: {old} → {new}")
        reqs = vals.get("requirements") or []
        old_reqs = jl(p["requirements"])
        if reqs and not old_reqs:
            updates["requirements"] = jd(reqs)
        elif reqs and reqs != old_reqs and authoritative and not only_fill:
            updates["requirements"] = jd(reqs)
            self.change(pid, post["id"], "자격요건", " / ".join(old_reqs)[:500], " / ".join(reqs)[:500])
            if not baseline:
                self.alert(pid, post["id"], "정정·변경", f"[{p['institution']}] {p['title']} — 자격요건 문구 변경")
        if authoritative and "attachment_only" in vals and vals["attachment_only"] is not None:
            has_any = any(updates.get(f) or p[f] for f in ("deadline", "min_aum_eok")) or reqs or old_reqs
            updates["attachment_only"] = 0 if has_any else (1 if vals["attachment_only"] else 0)
        if vals.get("asset_tags"):
            tags = sorted(set(jl(p["asset_tags"])) | set(vals["asset_tags"]))
            updates["asset_tags"] = jd(tags)
        if updates:
            updates["updated_at"] = now_iso()
            sets = ", ".join(f"{k}=?" for k in updates)
            with self.db.tx() as c:
                c.execute(f"UPDATE programs SET {sets} WHERE id=?", (*updates.values(), pid))

    def run_details(self, src: Source, baseline: bool) -> None:
        rows = [dict(r) for r in self.db.q(
            "SELECT * FROM posts WHERE source_id=? AND detail_status='pending' ORDER BY posted_date DESC, id DESC LIMIT ?",
            (src.id, settings.max_details_per_source))]
        for post in rows:
            try:
                text, att = self.fetch_detail(src, post)
            except FetchError as e:
                with self.db.tx() as c:
                    c.execute("UPDATE posts SET detail_status=?, modified_at=? WHERE id=?", (f"error:{e}"[:120], now_iso(), post["id"]))
                continue
            self.apply_detail(post, text, att, baseline)

    def recheck_details(self, src: Source, limit: int = 3) -> None:
        """하루 한 번: 진행 중 공고(마감 전·마감 미확인)와 지원한 사업의 공고 본문이 바뀌었는지 확인."""
        today = self.today.isoformat()
        rows = [dict(r) for r in self.db.q(
            "SELECT p.* FROM posts p JOIN programs g ON g.id=p.program_id "
            "WHERE p.source_id=? AND p.detail_status='done' AND p.stage IN (?, ?, ?) "
            "AND (g.applied=1 OR substr(COALESCE(g.deadline, ''),1,10)>=? OR (g.deadline IS NULL AND p.posted_date>=?)) "
            "ORDER BY g.applied DESC, p.posted_date DESC LIMIT ?",
            (src.id, S_NOTICE, S_CHANGE, S_EVENT, today, (self.today - timedelta(days=30)).isoformat(), limit))]
        for post in rows:
            try:
                text, att = self.fetch_detail(src, post)
            except FetchError:
                continue
            self.apply_detail(post, text, att, baseline=False, recheck=True)

    # ---------- AI ----------
    def run_ai(self) -> None:
        if not self.use_ai:
            return
        key = f"ai_calls:{self.today.isoformat()}"
        used = int(self.db.get_setting(key, "0") or 0)
        rows = [dict(r) for r in self.db.q(
            "SELECT * FROM posts WHERE detail_status='done' AND ai_status IS NULL AND kind IN (?,?,?,?,?) "
            "ORDER BY posted_date DESC LIMIT 50", tuple(DETAIL_KINDS))]
        for post in rows:
            if used >= settings.ai_daily_limit:
                break
            data, status = ai_extract.extract(post["title"], post["posted_date"], post["detail_text"] or "",
                                              jl(post["attachments"]))
            used += 1
            self.stats["ai_calls"] += 1
            self.db.set_setting(key, str(used))
            with self.db.tx() as c:
                c.execute("UPDATE posts SET ai_status=?, modified_at=? WHERE id=?", (status, now_iso(), post["id"]))
            if not data:
                continue
            reqs = [f"{r.get('item')} — “{r.get('quote')}”" for r in data.get("requirements") or []]
            self.merge_fields(post, {
                "deadline": data.get("deadline"), "deadline_quote": data.get("deadline_quote"),
                "event_at": data.get("event_at"), "event_apply_deadline": data.get("event_apply_deadline"),
                "event_quote": data.get("event_quote"), "scale_text": data.get("scale_text"),
                "slots_text": data.get("slots_text"), "min_aum_eok": data.get("min_aum_eok"),
                "requirements": reqs, "attachment_only": data.get("details_in_attachment_only"),
                "asset_tags": data.get("asset_tags"),
            }, baseline=False, only_fill=True)
            if data.get("is_gp_selection") is False and post["kind"] in FIRST_NOTICE_KINDS:
                self.alert(post["program_id"], post["id"], "확인 필요",
                           f"{post['title']} — AI 판독: 운용사 선정이 아닌 자문·용역 공고일 수 있음")

    # ---------- 게시판 1곳 ----------
    def run_source(self, src: Source, do_recheck: bool) -> None:
        st = self.ensure_status(src)
        if not st["enabled"]:
            return
        baseline = not st["baseline_done"]
        with self.db.tx() as c:
            c.execute("UPDATE source_status SET last_attempt_at=? WHERE source_id=?", (now_iso(), src.id))
        try:
            html = self.f.fetch(src.list_url, encoding=src.encoding)
            items = parse_list(src, html)
            if not items:
                raise FetchError("목록에서 게시물 0건 — 게시판 구조 변경 또는 접근 제한 의심")
            for item in reversed(items):  # 오래된 글부터 넣어야 최초 공고→현황→결과 순으로 묶임
                self.process_item(src, item, baseline)
            self.run_details(src, baseline)
            if do_recheck and not baseline:
                self.recheck_details(src)
        except FetchError as e:
            with self.db.tx() as c:
                c.execute("UPDATE source_status SET consecutive_failures=consecutive_failures+1, last_error=? "
                          "WHERE source_id=?", (str(e), src.id))
            self.stats["failed_sources"] += 1
            return
        except Exception as e:  # 파서 오류 등도 장애로 기록하고 다른 게시판은 계속
            log.exception("source %s failed", src.id)
            with self.db.tx() as c:
                c.execute("UPDATE source_status SET consecutive_failures=consecutive_failures+1, last_error=? "
                          "WHERE source_id=?", (f"처리 오류: {type(e).__name__}: {e}"[:300], src.id))
            self.stats["failed_sources"] += 1
            return
        with self.db.tx() as c:
            c.execute("UPDATE source_status SET last_success_at=?, consecutive_failures=0, last_error=NULL, "
                      "last_count=?, baseline_done=1 WHERE source_id=?", (now_iso(), len(items), src.id))
        self.stats["ok_sources"] += 1


def run_collection(db: DB, trigger: str = "schedule", fetcher: Fetcher | None = None,
                   source_ids: list[str] | None = None, use_ai: bool | None = None) -> dict:
    if not _run_lock.acquire(blocking=False):
        return {"skipped": "이미 수집 중"}
    try:
        col = Collector(db, fetcher, use_ai)
        with db.tx() as c:
            run_id = c.execute("INSERT INTO run_log(started_at, trigger) VALUES (?, ?)", (now_iso(), trigger)).lastrowid
        today = col.today.isoformat()
        do_recheck = db.get_setting("last_recheck_date") != today
        for src in SOURCES:
            if source_ids and src.id not in source_ids:
                continue
            col.run_source(src, do_recheck)
        if do_recheck:
            db.set_setting("last_recheck_date", today)
        try:
            col.run_ai()
        except Exception:
            log.exception("AI 추출 단계 오류")
        s = col.stats
        with db.tx() as c:
            c.execute("UPDATE run_log SET finished_at=?, ok_sources=?, failed_sources=?, new_posts=?, changed=?, "
                      "ai_calls=? WHERE id=?", (now_iso(), s["ok_sources"], s["failed_sources"], s["new_posts"],
                                               s["changed"], s["ai_calls"], run_id))
        return s
    finally:
        _run_lock.release()


def main() -> None:
    ap = argparse.ArgumentParser(description="LP 공고 수집 1회 실행")
    ap.add_argument("--once", action="store_true", help="한 번 수집하고 종료")
    ap.add_argument("--source", action="append", help="특정 게시판만 (예: kgrowth)")
    ap.add_argument("--no-ai", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    db = DB()
    print(run_collection(db, "manual-cli", source_ids=args.source, use_ai=False if args.no_ai else None))


if __name__ == "__main__":
    main()
