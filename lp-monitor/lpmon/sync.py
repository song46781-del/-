"""PC 2대 운영: 두 PC가 서로의 변경분을 주기적으로 가져와 합친다(둘 중 하나만 켜져 있어도 동작).

- 수집 분담: 주(primary) PC가 켜져 있으면 보조(secondary) PC는 정시 수집을 건너뛰고 동기화로 받는다.
- 병합 규칙: 같은 항목은 '나중에 고친 쪽'이 이긴다. 수집 값과 사람이 입력한 값(지원함·메모 등)은 따로 비교한다.
- 삭제는 실제로 지우지 않고 deleted 표시로 남겨, 다른 PC에서 되살아나지 않게 한다.
- 두 PC 사이 요청은 공유 토큰(LPMON_PEER_TOKEN)과 허용 IP를 모두 확인한다.
"""

from __future__ import annotations

import hmac
import logging
import threading
from typing import Any
from urllib.parse import urlparse

import requests

from .config import settings
from .db import DB, now_iso

log = logging.getLogger(__name__)
TOKEN_HEADER = "X-LPMON-Token"

PROGRAM_COLLECTED = ["title", "kind", "asset_tags", "deadline", "deadline_quote", "event_at", "event_apply_deadline",
                     "event_quote", "scale_text", "slots_text", "requirements", "min_aum_eok", "attachment_only",
                     "needs_review", "first_posted", "updated_at"]
PROGRAM_USER = ["applied", "alert_stages", "our_status", "decline_reason", "memo", "user_updated_at"]
POST_FIELDS = ["title", "url", "post_params", "posted_date", "category_raw", "list_status", "institution", "kind",
               "stage", "asset_tags", "review_reasons", "link_confidence", "detail_status", "detail_text",
               "attachments", "content_hash", "ai_status", "modified_at"]
PAST_FIELDS = ["year", "lp_institution", "program_name", "asset_class", "fund_size_eok", "requested_eok",
               "stage_reached", "result", "memo", "created_at", "updated_at", "deleted"]


def enabled() -> bool:
    return bool(settings.peer_url and settings.peer_token)


def peer_host() -> str:
    if not settings.peer_url:
        return ""
    return urlparse(settings.peer_url).hostname or ""


def token_ok(token: str | None) -> bool:
    return bool(settings.peer_token) and hmac.compare_digest((token or "").encode(), settings.peer_token.encode())


def _session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False  # 사내 프록시 설정이 내부 IP 요청을 가로채지 않도록
    s.headers[TOKEN_HEADER] = settings.peer_token
    return s


def last_collect_at(db: DB) -> str | None:
    r = db.one("SELECT started_at FROM run_log WHERE ok_sources>0 ORDER BY id DESC LIMIT 1")
    return r["started_at"] if r else None


def ping_info(db: DB) -> dict:
    return {"node": settings.node_name, "role": settings.node_role, "now": now_iso(), "last_collect_at": last_collect_at(db)}


def ping_peer(timeout: float = 5) -> dict | None:
    if not enabled():
        return None
    try:
        r = _session().get(f"{settings.peer_url}/peer/ping", timeout=timeout)
        if r.status_code == 200:
            return r.json()
    except (requests.RequestException, ValueError):
        pass
    return None


# ---------------- 내보내기 ----------------
def export(db: DB, since: str | None) -> dict[str, Any]:
    s = since or ""
    stamp = now_iso()  # 조회 전에 찍어야 조회 도중 바뀐 항목이 다음 동기화에서 빠지지 않는다
    progs = {r["id"]: dict(r) for r in db.q(
        "SELECT * FROM programs WHERE updated_at>=? OR COALESCE(user_updated_at,'')>=?", (s, s))}
    posts = [dict(r) for r in db.q("SELECT * FROM posts WHERE COALESCE(modified_at,'')>=?", (s,))]
    alerts = [dict(r) for r in db.q("SELECT * FROM alerts WHERE created_at>=?", (s,))]
    changes = [dict(r) for r in db.q("SELECT * FROM changes WHERE changed_at>=?", (s,))]
    # 내보내는 게시물·알림이 가리키는 사업은 바뀌지 않았어도 함께 보낸다(상대 PC에서 연결할 수 있도록)
    need = {x["program_id"] for x in posts + alerts + changes if x.get("program_id")} - set(progs)
    if need:
        for r in db.q(f"SELECT * FROM programs WHERE id IN ({','.join('?' * len(need))})", tuple(need)):
            progs[r["id"]] = dict(r)
    pkey = {pid: [p["institution"], p["program_key"]] for pid, p in progs.items()}
    post_ids = {x["post_id"] for x in alerts + changes if x.get("post_id")}
    post_key = {p["id"]: [p["source_id"], p["ext_id"]] for p in posts}
    missing = post_ids - set(post_key)
    if missing:
        for r in db.q(f"SELECT id, source_id, ext_id FROM posts WHERE id IN ({','.join('?' * len(missing))})",
                      tuple(missing)):
            post_key[r["id"]] = [r["source_id"], r["ext_id"]]
    for x in posts + alerts + changes:
        x["program_ref"] = pkey.get(x.get("program_id"))
    for x in alerts + changes:
        x["post_ref"] = post_key.get(x.get("post_id"))
    profile = db.get_profile()
    return {
        "node": settings.node_name,
        "now": stamp,
        "programs": list(progs.values()),
        "posts": posts,
        "alerts": alerts,
        "changes": changes,
        "past_applications": [dict(r) for r in db.q("SELECT * FROM past_applications WHERE COALESCE(updated_at,'')>=?", (s,))],
        "allowed_ips": [dict(r) for r in db.q("SELECT * FROM allowed_ips WHERE COALESCE(updated_at,'')>=?", (s,))],
        "holidays": [dict(r) for r in db.q("SELECT * FROM holidays WHERE COALESCE(updated_at,'')>=?", (s,))],
        "profile": profile if profile and profile.get("_updated_at", "") >= s else None,
    }


# ---------------- 가져와 합치기 ----------------
def _newer(a: Any, b: Any) -> bool:
    return (a or "") > (b or "")


def merge(db: DB, data: dict[str, Any]) -> dict[str, int]:
    n = {"programs": 0, "posts": 0, "alerts": 0, "changes": 0, "past": 0, "ips": 0, "holidays": 0, "profile": 0}
    with db.tx() as c:
        def prog_id(ref) -> int | None:
            if not ref:
                return None
            r = c.execute("SELECT id FROM programs WHERE institution=? AND program_key=?", tuple(ref)).fetchone()
            return r["id"] if r else None

        def post_id(ref) -> int | None:
            if not ref:
                return None
            r = c.execute("SELECT id FROM posts WHERE source_id=? AND ext_id=?", tuple(ref)).fetchone()
            return r["id"] if r else None

        for p in data.get("programs", []):
            local = c.execute("SELECT * FROM programs WHERE institution=? AND program_key=?",
                              (p["institution"], p["program_key"])).fetchone()
            if local is None:
                cols = ["institution", "program_key", "created_at"] + PROGRAM_COLLECTED + PROGRAM_USER
                c.execute(f"INSERT INTO programs({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                          tuple(p.get(k) for k in cols))
                n["programs"] += 1
                continue
            if _newer(p.get("updated_at"), local["updated_at"]):
                c.execute(f"UPDATE programs SET {','.join(f'{k}=?' for k in PROGRAM_COLLECTED)} WHERE id=?",
                          (*[p.get(k) for k in PROGRAM_COLLECTED], local["id"]))
                n["programs"] += 1
            if _newer(p.get("user_updated_at"), local["user_updated_at"]):
                c.execute(f"UPDATE programs SET {','.join(f'{k}=?' for k in PROGRAM_USER)} WHERE id=?",
                          (*[p.get(k) for k in PROGRAM_USER], local["id"]))
                n["programs"] += 1

        sources = set()
        for p in data.get("posts", []):
            pid = prog_id(p.get("program_ref"))
            if pid is None:
                continue
            sources.add(p["source_id"])
            local = c.execute("SELECT id, modified_at FROM posts WHERE source_id=? AND ext_id=?",
                              (p["source_id"], p["ext_id"])).fetchone()
            if local is None:
                cols = ["source_id", "ext_id", "first_seen_at", "last_seen_at"] + POST_FIELDS
                c.execute(f"INSERT INTO posts({','.join(cols)}, program_id) VALUES ({','.join('?' * (len(cols) + 1))})",
                          (*[p.get(k) for k in cols], pid))
                n["posts"] += 1
            elif _newer(p.get("modified_at"), local["modified_at"]):
                c.execute(f"UPDATE posts SET {','.join(f'{k}=?' for k in POST_FIELDS)}, program_id=? WHERE id=?",
                          (*[p.get(k) for k in POST_FIELDS], pid, local["id"]))
                n["posts"] += 1
        # 상대 PC가 이미 수집한 게시판은 이 PC가 나중에 대신 수집할 때 '첫 수집(알림 없음)'으로 취급하지 않는다
        for sid in sources:
            c.execute("INSERT OR IGNORE INTO source_status(source_id) VALUES (?)", (sid,))
            c.execute("UPDATE source_status SET baseline_done=1 WHERE source_id=?", (sid,))

        for a in data.get("alerts", []):
            pid, poid = prog_id(a.get("program_ref")), post_id(a.get("post_ref"))
            dup = c.execute("SELECT 1 FROM alerts WHERE alert_type=? AND message=? AND COALESCE(program_id,-1)=COALESCE(?,-1)",
                            (a["alert_type"], a["message"], pid)).fetchone()
            if not dup:
                c.execute("INSERT INTO alerts(created_at, program_id, post_id, alert_type, message) VALUES (?,?,?,?,?)",
                          (a["created_at"], pid, poid, a["alert_type"], a["message"]))
                n["alerts"] += 1

        for ch in data.get("changes", []):
            pid, poid = prog_id(ch.get("program_ref")), post_id(ch.get("post_ref"))
            dup = c.execute("SELECT 1 FROM changes WHERE COALESCE(program_id,-1)=COALESCE(?,-1) AND field=? "
                            "AND COALESCE(old_value,'')=COALESCE(?,'') AND COALESCE(new_value,'')=COALESCE(?,'')",
                            (pid, ch["field"], ch.get("old_value"), ch.get("new_value"))).fetchone()
            if not dup:
                c.execute("INSERT INTO changes(program_id, post_id, changed_at, field, old_value, new_value) VALUES (?,?,?,?,?,?)",
                          (pid, poid, ch["changed_at"], ch["field"], ch.get("old_value"), ch.get("new_value")))
                n["changes"] += 1

        for r in data.get("past_applications", []):
            if not r.get("uid"):
                continue
            local = c.execute("SELECT id, updated_at FROM past_applications WHERE uid=?", (r["uid"],)).fetchone()
            if local is None:
                cols = ["uid"] + PAST_FIELDS
                c.execute(f"INSERT INTO past_applications({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                          tuple(r.get(k) for k in cols))
                n["past"] += 1
            elif _newer(r.get("updated_at"), local["updated_at"]):
                c.execute(f"UPDATE past_applications SET {','.join(f'{k}=?' for k in PAST_FIELDS)} WHERE id=?",
                          (*[r.get(k) for k in PAST_FIELDS], local["id"]))
                n["past"] += 1

        for r in data.get("allowed_ips", []):
            local = c.execute("SELECT id, updated_at FROM allowed_ips WHERE ip=?", (r["ip"],)).fetchone()
            if local is None:
                c.execute("INSERT INTO allowed_ips(ip, label, added_at, updated_at, deleted) VALUES (?,?,?,?,?)",
                          (r["ip"], r.get("label"), r.get("added_at"), r.get("updated_at"), r.get("deleted", 0)))
                n["ips"] += 1
            elif _newer(r.get("updated_at"), local["updated_at"]):
                c.execute("UPDATE allowed_ips SET label=?, updated_at=?, deleted=? WHERE id=?",
                          (r.get("label"), r.get("updated_at"), r.get("deleted", 0), local["id"]))
                n["ips"] += 1

        for r in data.get("holidays", []):
            local = c.execute("SELECT updated_at FROM holidays WHERE day=?", (r["day"],)).fetchone()
            if local is None or _newer(r.get("updated_at"), local["updated_at"]):
                c.execute("INSERT INTO holidays(day, name, updated_at, deleted) VALUES (?,?,?,?) ON CONFLICT(day) DO UPDATE "
                          "SET name=excluded.name, updated_at=excluded.updated_at, deleted=excluded.deleted",
                          (r["day"], r.get("name"), r.get("updated_at"), r.get("deleted", 0)))
                n["holidays"] += 1

    prof = data.get("profile")
    if prof and _newer(prof.get("_updated_at"), db.get_profile().get("_updated_at")):
        db.save_profile({k: v for k, v in prof.items() if k != "_updated_at"}, updated_at=prof["_updated_at"])
        n["profile"] = 1
    return n


def pull(db: DB) -> dict | None:
    """상대 PC에서 지난번 이후 바뀐 내용을 가져와 합친다. 상대 PC가 꺼져 있으면 None."""
    if not enabled():
        return None
    db.set_setting("peer_last_attempt", now_iso())
    since = db.get_setting("peer_since") or ""
    try:
        r = _session().get(f"{settings.peer_url}/peer/export", params={"since": since}, timeout=60)
        if r.status_code != 200:
            db.set_setting("peer_last_error", f"HTTP {r.status_code}")
            return None
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        db.set_setting("peer_last_error", f"연결 안 됨({type(e).__name__})")
        return None
    counts = merge(db, data)
    db.set_setting("peer_since", data.get("now") or since)
    db.set_setting("peer_last_ok", now_iso())
    db.set_setting("peer_name", str(data.get("node") or ""))
    db.set_setting("peer_last_error", "")
    return counts


def peer_status(db: DB) -> dict:
    return {
        "enabled": enabled(),
        "url": settings.peer_url,
        "name": db.get_setting("peer_name") or "다른 PC",
        "last_ok": db.get_setting("peer_last_ok"),
        "last_attempt": db.get_setting("peer_last_attempt"),
        "last_error": db.get_setting("peer_last_error"),
        "online": bool(db.get_setting("peer_last_ok")) and (db.get_setting("peer_last_ok") or "") >= (db.get_setting("peer_last_attempt") or ""),
    }


class SyncThread(threading.Thread):
    daemon = True

    def __init__(self, db: DB):
        super().__init__(name="lpmon-sync")
        self.db = db
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                res = pull(self.db)
                if res and any(res.values()):
                    log.info("동기화: %s", res)
            except Exception:
                log.exception("동기화 오류")
            self._stop.wait(max(30, settings.sync_interval))
