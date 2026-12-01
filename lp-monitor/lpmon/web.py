"""IP 제한 웹 대시보드(FastAPI).

실행: uvicorn lpmon.web:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import csv
import io
import ipaddress
import logging
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from . import ai_extract, sync
from .classify import (FIRST_NOTICE_KINDS, K_CHANGE, K_EVENT, K_INVEST, K_PROGRESS, K_RECRUIT, K_REVIEW, K_UNRELATED,
                       KINDS, STAGES, ASSET_RULES, normalize_institution)
from .config import KST, settings
from .db import DB, jd, jl, new_uid, now_iso
from .match import LEVEL_ORDER, LEVELS, assess
from .schedule import Scheduler, health
from .sources import SOURCE_MAP, SOURCES

log = logging.getLogger(__name__)
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
ASSET_TAGS = [t for t, _ in ASSET_RULES] + ["미분류"]
OUR_STATUSES = ["지원 검토", "지원 준비", "제출 완료", "서류 통과", "숏리스트·PT", "현장실사", "최종 선정", "탈락",
                "지원 포기", "결과 미게시(수동 확인)"]
LEAGUES = ["루키", "소형", "중형", "대형"]

TABS = {
    "first": ("최초 공고", [K_RECRUIT, K_INVEST]),
    "event": ("설명회·세미나", [K_EVENT]),
    "change": ("정정·변경", [K_CHANGE]),
    "review": ("확인 필요", [K_REVIEW]),
    "progress": ("진행경과", [K_PROGRESS]),
    "unrelated": ("무관 추정", [K_UNRELATED]),
    "all": ("전체", KINDS),
}

_db: DB | None = None
_scheduler: Scheduler | None = None
_syncer: sync.SyncThread | None = None


def get_db() -> DB:
    global _db
    if _db is None:
        _db = DB()
    return _db


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scheduler, _syncer
    db = get_db()
    if sync.enabled():
        _syncer = sync.SyncThread(db)  # 켜지자마자 다른 PC의 변경분을 먼저 받아 온다
        _syncer.start()
    if settings.scheduler_enabled:
        _scheduler = Scheduler(db)
        _scheduler.start()
    yield
    if _scheduler:
        _scheduler.stop()
    if _syncer:
        _syncer.stop()


app = FastAPI(title="LP 공고 알림", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


# ---------------- 접근 제어 ----------------
def _in_list(ip: str, entries: list[str]) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for e in entries:
        try:
            if addr in ipaddress.ip_network(e.strip(), strict=False):
                return True
        except ValueError:
            continue
    return False


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    if settings.trusted_proxies and _in_list(peer, settings.trusted_proxies):
        xff = request.headers.get("x-forwarded-for", "")
        chain = [x.strip() for x in xff.split(",") if x.strip()]
        for ip in reversed(chain):  # 오른쪽(가까운 프록시)부터, 신뢰 프록시가 아닌 첫 주소가 실제 접속자
            if not _in_list(ip, settings.trusted_proxies):
                return ip
    return peer


def ip_allowed(ip: str) -> bool:
    entries = [r["ip"] for r in get_db().q("SELECT ip FROM allowed_ips WHERE deleted=0")]
    if settings.allow_localhost:
        entries += ["127.0.0.1/32", "::1/128"]
    host = sync.peer_host()
    if host:
        try:
            entries.append(str(ipaddress.ip_address(host)))  # 다른 PC(주소가 IP로 적힌 경우)는 자동 허용
        except ValueError:
            pass
    return _in_list(ip, entries)


@app.middleware("http")
async def access_guard(request: Request, call_next):
    ip = client_ip(request)
    if not ip_allowed(ip):
        html = TEMPLATES.get_template("denied.html").render(ip=ip)
        return HTMLResponse(html, status_code=403)
    if request.method == "POST":
        # 다른 사이트에서 몰래 보내는 요청(CSRF) 차단: 같은 호스트에서 온 폼만 허용
        origin = request.headers.get("origin") or request.headers.get("referer") or ""
        host = request.headers.get("host", "")
        if not origin or urlparse(origin).netloc != host:
            return HTMLResponse("요청 출처를 확인할 수 없어 거부했습니다.", status_code=403)
    request.state.client_ip = ip
    return await call_next(request)


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    db = get_db()
    ctx.setdefault("health", health(db))
    ctx["request"] = request
    ctx["client_ip"] = getattr(request.state, "client_ip", "")
    ctx["ai_on"] = ai_extract.available()
    ctx["peer"] = sync.peer_status(db)
    ctx["node_name"] = settings.node_name
    ctx["node_role"] = "주 PC" if settings.node_role != "secondary" else "보조 PC"
    return TEMPLATES.TemplateResponse(request, name, ctx)


def back(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


# ---------------- 데이터 조립 ----------------
def _program_dicts(where: str = "1=1", params: tuple = ()) -> list[dict]:
    db = get_db()
    profile = db.get_profile()
    past = [dict(r) for r in db.q("SELECT * FROM past_applications WHERE deleted=0")]
    rows = [dict(r) for r in db.q(f"SELECT * FROM programs WHERE {where}", params)]
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    posts = {}
    for p in db.q(f"SELECT id, program_id, source_id, title, url, post_params, posted_date, stage, kind, link_confidence, "
                  f"review_reasons FROM posts WHERE program_id IN ({','.join('?' * len(ids))}) ORDER BY posted_date, id",
                  tuple(ids)):
        posts.setdefault(p["program_id"], []).append(dict(p))
    today = datetime.now(KST).date()
    for r in rows:
        r["asset_tags"] = jl(r["asset_tags"])
        r["requirements"] = jl(r["requirements"])
        r["alert_stages"] = jl(r["alert_stages"])
        r["posts"] = posts.get(r["id"], [])
        r["sources"] = sorted({p["source_id"] for p in r["posts"]})
        r["latest_stage"] = r["posts"][-1]["stage"] if r["posts"] else None
        r["latest_posted"] = max((p["posted_date"] or "" for p in r["posts"]), default=r["first_posted"] or "")
        r["review_reasons"] = sorted({x for p in r["posts"] for x in jl(p["review_reasons"])})
        r["uncertain_link"] = any(p["link_confidence"] == "추정" for p in r["posts"])
        r["level"], r["level_reasons"], r["score"] = assess(r, profile, past, today)
        if not r["asset_tags"] and r["kind"] in FIRST_NOTICE_KINDS:
            r["asset_tags"] = ["미분류"]  # 화면 표시용(적합도 계산 뒤에 붙임)
        r["dday"] = None
        if r["deadline"]:
            try:
                r["dday"] = (date.fromisoformat(r["deadline"][:10]) - today).days
            except ValueError:
                pass
    return rows


def _source_label(sid: str) -> str:
    s = SOURCE_MAP.get(sid)
    return f"{s.name} {s.board}" if s else sid


TEMPLATES.env.globals.update(source_label=_source_label, STAGES=STAGES, LEVELS=LEVELS, ASSET_TAGS=ASSET_TAGS,
                             OUR_STATUSES=OUR_STATUSES, KINDS=KINDS, LEAGUES=LEAGUES, TABS=TABS)


# ---------------- 화면 ----------------
@app.get("/", response_class=HTMLResponse)
def index(request: Request, tab: str = "first", tag: str = "", level: str = "", inst: str = "", q: str = "",
          sort: str = "posted", open_only: str = ""):
    label, kinds = TABS.get(tab, TABS["first"])
    rows = _program_dicts(f"kind IN ({','.join('?' * len(kinds))})", tuple(kinds))
    today = datetime.now(KST).date().isoformat()
    if tag:
        rows = [r for r in rows if tag in r["asset_tags"]]
    if level:
        rows = [r for r in rows if (r["level"] or "") == level]
    if inst:
        rows = [r for r in rows if r["institution"] == inst]
    if q:
        rows = [r for r in rows if q in r["title"] or q in r["institution"]]
    if open_only:
        rows = [r for r in rows if not r["deadline"] or r["deadline"][:10] >= today]
    if sort == "deadline":
        rows.sort(key=lambda r: (r["deadline"] is None or r["deadline"][:10] < today, r["deadline"] or "9999"))
    elif sort == "fit":
        rows.sort(key=lambda r: (LEVEL_ORDER.get(r["level"], 4), -r["score"], r["latest_posted"]), reverse=False)
    else:
        rows.sort(key=lambda r: r["latest_posted"] or "", reverse=True)
    counts = {k: get_db().one(f"SELECT COUNT(*) FROM programs WHERE kind IN ({','.join('?' * len(v[1]))})",
                              tuple(v[1]))[0] for k, v in TABS.items()}
    insts = sorted({r["institution"] for r in _program_dicts()})
    recent_alerts = [dict(a) for a in get_db().q(
        "SELECT a.*, g.applied, g.alert_stages FROM alerts a LEFT JOIN programs g ON g.id=a.program_id "
        "ORDER BY a.id DESC LIMIT 60")]
    recent_alerts = [a for a in recent_alerts if _alert_visible(a)][:15]
    return render(request, "index.html", rows=rows, tab=tab, tab_label=label, counts=counts, tag=tag, level=level,
                  inst=inst, q=q, sort=sort, open_only=open_only, insts=insts, today=today, alerts=recent_alerts)


def _alert_visible(a: dict, show_all_stages: bool = False) -> bool:
    """진행 단계 알림은 '지원함'으로 표시하고 그 단계를 고른 사업만 보여준다(선택 단계가 없으면 전체)."""
    if a["alert_type"] != "진행 단계" or show_all_stages:
        return True
    if not a.get("applied"):
        return False
    stages = jl(a.get("alert_stages"))
    if not stages:
        return True
    return any(s in a["message"] for s in stages)


@app.get("/alerts", response_class=HTMLResponse)
def alerts(request: Request, kind: str = "", all_stages: str = "", days: int = 30):
    since = datetime.now(KST).date().toordinal() - max(1, min(days, 365))
    since_iso = date.fromordinal(since).isoformat()
    rows = [dict(a) for a in get_db().q(
        "SELECT a.*, g.applied, g.alert_stages, g.institution, g.title AS program_title FROM alerts a "
        "LEFT JOIN programs g ON g.id=a.program_id WHERE a.created_at>=? ORDER BY a.id DESC", (since_iso,))]
    rows = [a for a in rows if _alert_visible(a, bool(all_stages))]
    if kind:
        rows = [a for a in rows if a["alert_type"] == kind]
    types = ["신규 공고", "재공고", "설명회", "정정·변경", "진행 단계", "확인 필요"]
    return render(request, "alerts.html", rows=rows, kind=kind, all_stages=all_stages, days=days, types=types)


@app.get("/program/{pid}", response_class=HTMLResponse)
def program(request: Request, pid: int):
    rows = _program_dicts("id=?", (pid,))
    if not rows:
        return HTMLResponse("없는 공고입니다.", status_code=404)
    db = get_db()
    changes = [dict(c) for c in db.q("SELECT * FROM changes WHERE program_id=? ORDER BY id DESC", (pid,))]
    alerts_ = [dict(a) for a in db.q("SELECT * FROM alerts WHERE program_id=? ORDER BY id DESC", (pid,))]
    for p in rows[0]["posts"]:
        p["params"] = jl(p["post_params"]) if p["post_params"] else None
    return render(request, "program.html", p=rows[0], changes=changes, alerts=alerts_)


@app.post("/program/{pid}/apply")
def program_apply(pid: int, applied: str = Form(""), alert_stages: list[str] = Form([]), our_status: str = Form(""),
                  decline_reason: str = Form(""), memo: str = Form("")):
    with get_db().tx() as c:
        c.execute("UPDATE programs SET applied=?, alert_stages=?, our_status=?, decline_reason=?, memo=?, user_updated_at=? "
                  "WHERE id=?", (1 if applied else 0, jd([s for s in alert_stages if s in STAGES]), our_status or None,
                                 decline_reason or None, memo or None, now_iso(), pid))
    return back(f"/program/{pid}")


@app.get("/applied", response_class=HTMLResponse)
def applied(request: Request):
    rows = _program_dicts("applied=1")
    today = datetime.now(KST).date()
    for r in rows:
        stale = False
        if r["deadline"]:
            try:
                past_days = (today - date.fromisoformat(r["deadline"][:10])).days
                stale = past_days > 30 and r["latest_stage"] in (None, "공고", "정정·변경", "질의응답·서식", "접수현황")
            except ValueError:
                pass
        r["stale"] = stale
    rows.sort(key=lambda r: r["latest_posted"] or "", reverse=True)
    return render(request, "applied.html", rows=rows)


@app.get("/program-new", response_class=HTMLResponse)
def program_new_form(request: Request):
    return render(request, "program_new.html")


@app.post("/program-new")
def program_new(institution: str = Form(...), title: str = Form(...), kind: str = Form(K_RECRUIT),
                asset_tags: list[str] = Form([]), deadline: str = Form(""), event_at: str = Form(""),
                scale_text: str = Form(""), requirements: str = Form(""), memo: str = Form(""),
                received_via: str = Form("이메일")):
    db = get_db()
    inst = normalize_institution(institution.strip())
    reqs = [x.strip() for x in requirements.splitlines() if x.strip()]
    with db.tx() as c:
        cur = c.execute(
            "INSERT INTO programs(institution, program_key, title, kind, asset_tags, deadline, event_at, scale_text, "
            "requirements, first_posted, created_at, updated_at, memo, user_updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (inst, f"manual:{now_iso()}:{title.strip()}", title.strip(), kind if kind in KINDS else K_RECRUIT,
             jd([t for t in asset_tags if t in ASSET_TAGS]), deadline.replace("T", " ") or None,
             event_at.replace("T", " ") or None, scale_text or None, jd(reqs),
             datetime.now(KST).date().isoformat(), now_iso(), now_iso(),
             (f"[수동 등록·{received_via}] " + memo).strip(), now_iso()))
        pid = cur.lastrowid
        c.execute("INSERT INTO alerts(created_at, program_id, alert_type, message) VALUES (?,?,?,?)",
                  (now_iso(), pid, "신규 공고", f"[{inst}] {title.strip()} (수동 등록·{received_via})"))
    return back(f"/program/{pid}")


# ---------------- 맞춤 설정(회사 프로필·과거 지원 이력) ----------------
@app.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request, msg: str = ""):
    db = get_db()
    past = [dict(r) for r in db.q("SELECT * FROM past_applications WHERE deleted=0 ORDER BY year DESC, id DESC")]
    return render(request, "profile.html", profile=db.get_profile(), past=past, msg=msg)


@app.post("/profile")
def profile_save(company_name: str = Form(""), aum_eok: str = Form(""), founded_year: str = Form(""),
                 asset_classes: list[str] = Form([]), leagues: list[str] = Form([]), focus_keywords: str = Form(""),
                 notes: str = Form("")):
    get_db().save_profile({
        "company_name": company_name.strip(), "aum_eok": aum_eok.replace(",", "").strip(),
        "founded_year": founded_year.strip(), "asset_classes": [a for a in asset_classes if a in ASSET_TAGS],
        "leagues": [x for x in leagues if x in LEAGUES],
        "focus_keywords": [k.strip() for k in focus_keywords.replace("\n", ",").split(",") if k.strip()],
        "notes": notes.strip(),
    })
    return back("/profile?msg=저장했습니다")


def _num_or_none(v: str):
    v = (v or "").replace(",", "").replace("억", "").strip()
    try:
        return float(v) if v else None
    except ValueError:
        return None


@app.post("/profile/past/add")
def past_add(year: str = Form(""), lp_institution: str = Form(...), program_name: str = Form(""),
             asset_class: str = Form(""), fund_size_eok: str = Form(""), requested_eok: str = Form(""),
             stage_reached: str = Form(""), result: str = Form(""), memo: str = Form("")):
    with get_db().tx() as c:
        c.execute("INSERT INTO past_applications(year, lp_institution, program_name, asset_class, fund_size_eok, "
                  "requested_eok, stage_reached, result, memo, created_at, uid, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (year.strip(), normalize_institution(lp_institution.strip()), program_name.strip(), asset_class,
                   _num_or_none(fund_size_eok), _num_or_none(requested_eok), stage_reached.strip(), result.strip(),
                   memo.strip(), now_iso(), new_uid(), now_iso()))
    return back("/profile?msg=추가했습니다")


@app.post("/profile/past/paste")
def past_paste(text: str = Form("")):
    """엑셀에서 복사해 붙여넣기(탭 구분). 열 순서: 연도, LP기관, 사업명, 자산군, 결성규모(억), 신청금액(억), 도달 단계, 결과, 메모"""
    n = 0
    with get_db().tx() as c:
        for line in text.splitlines():
            cols = [x.strip() for x in line.split("\t")]
            if len(cols) < 2 or not cols[1] or cols[1] in ("LP기관", "기관"):
                continue
            cols += [""] * (9 - len(cols))
            c.execute("INSERT INTO past_applications(year, lp_institution, program_name, asset_class, fund_size_eok, "
                      "requested_eok, stage_reached, result, memo, created_at, uid, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (cols[0], normalize_institution(cols[1]), cols[2], cols[3], _num_or_none(cols[4]),
                       _num_or_none(cols[5]), cols[6], cols[7], cols[8], now_iso(), new_uid(), now_iso()))
            n += 1
    return back(f"/profile?msg={n}건을 추가했습니다")


@app.post("/profile/past/{rid}/delete")
def past_delete(rid: int):
    with get_db().tx() as c:
        c.execute("UPDATE past_applications SET deleted=1, updated_at=? WHERE id=?", (now_iso(), rid))
    return back("/profile?msg=삭제했습니다")


# ---------------- 설정 ----------------
@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, msg: str = ""):
    db = get_db()
    ips = [dict(r) for r in db.q("SELECT * FROM allowed_ips WHERE deleted=0 ORDER BY id")]
    status = {r["source_id"]: dict(r) for r in db.q("SELECT * FROM source_status")}
    srcs = []
    for s in SOURCES:
        st = status.get(s.id, {"enabled": 1 if s.enabled_default else 0})
        srcs.append({"src": s, "st": st})
    hols = [dict(r) for r in db.q("SELECT * FROM holidays WHERE deleted=0 ORDER BY day")]
    runs = [dict(r) for r in db.q("SELECT * FROM run_log ORDER BY id DESC LIMIT 15")]
    return render(request, "settings.html", ips=ips, srcs=srcs, hols=hols, runs=runs, msg=msg,
                  export_on=db.get_setting("export_enabled", "0") == "1", run_times=settings.run_times,
                  sync_interval=settings.sync_interval)


@app.post("/settings/ip/add")
def ip_add(request: Request, ip: str = Form(...), label: str = Form("")):
    ip = ip.strip()
    try:
        ipaddress.ip_network(ip, strict=False)
    except ValueError:
        return back("/settings?msg=IP 형식이 올바르지 않습니다")
    with get_db().tx() as c:
        c.execute("INSERT INTO allowed_ips(ip, label, added_at, updated_at, deleted) VALUES (?,?,?,?,0) "
                  "ON CONFLICT(ip) DO UPDATE SET label=excluded.label, updated_at=excluded.updated_at, deleted=0",
                  (ip, label.strip(), now_iso(), now_iso()))
    return back("/settings?msg=허용 IP를 추가했습니다")


@app.post("/settings/ip/{rid}/delete")
def ip_delete(request: Request, rid: int):
    db = get_db()
    row = db.one("SELECT ip FROM allowed_ips WHERE id=? AND deleted=0", (rid,))
    rest = [r["ip"] for r in db.q("SELECT ip FROM allowed_ips WHERE id!=? AND deleted=0", (rid,))]
    me = getattr(request.state, "client_ip", "")
    local_ok = settings.allow_localhost and _in_list(me, ["127.0.0.1/32", "::1/128"])
    if row and not _in_list(me, rest) and not local_ok:
        return back("/settings?msg=지금 접속한 IP를 막게 되어 삭제하지 않았습니다. 다른 허용 IP를 먼저 추가하세요")
    with db.tx() as c:
        c.execute("UPDATE allowed_ips SET deleted=1, updated_at=? WHERE id=?", (now_iso(), rid))
    return back("/settings?msg=삭제했습니다")


@app.post("/settings/source/{sid}/toggle")
def source_toggle(sid: str):
    if sid not in SOURCE_MAP:
        return back("/settings")
    db = get_db()
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO source_status(source_id, enabled) VALUES (?, ?)",
                  (sid, 1 if SOURCE_MAP[sid].enabled_default else 0))
        c.execute("UPDATE source_status SET enabled=1-enabled WHERE source_id=?", (sid,))
    return back("/settings?msg=게시판 사용 여부를 바꿨습니다")


@app.post("/settings/holiday/add")
def holiday_add(day: str = Form(...), name: str = Form("")):
    try:
        date.fromisoformat(day)
    except ValueError:
        return back("/settings?msg=날짜 형식(YYYY-MM-DD)을 확인하세요")
    with get_db().tx() as c:
        c.execute("INSERT INTO holidays(day, name, updated_at, deleted) VALUES (?, ?, ?, 0) "
                  "ON CONFLICT(day) DO UPDATE SET name=excluded.name, updated_at=excluded.updated_at, deleted=0",
                  (day, name.strip(), now_iso()))
    return back("/settings?msg=휴무일을 추가했습니다")


@app.post("/settings/holiday/{day}/delete")
def holiday_delete(day: str):
    with get_db().tx() as c:
        c.execute("UPDATE holidays SET deleted=1, updated_at=? WHERE day=?", (now_iso(), day))
    return back("/settings?msg=삭제했습니다")


@app.post("/settings/export/toggle")
def export_toggle():
    db = get_db()
    db.set_setting("export_enabled", "0" if db.get_setting("export_enabled", "0") == "1" else "1")
    return back("/settings?msg=내려받기 설정을 바꿨습니다")


@app.post("/settings/run-now")
def run_now():
    from .collect import run_collection
    threading.Thread(target=run_collection, args=(get_db(), "manual"), daemon=True).start()
    return back("/settings?msg=수집을 시작했습니다. 한국성장금융은 요청 간격(60초) 때문에 몇 분 걸릴 수 있습니다")


@app.get("/export.csv")
def export_csv():
    db = get_db()
    if db.get_setting("export_enabled", "0") != "1":
        return HTMLResponse("내려받기가 꺼져 있습니다(설정에서 켤 수 있음).", status_code=403)
    rows = _program_dicts(f"kind IN ({','.join('?' * 5)})", (K_RECRUIT, K_INVEST, K_EVENT, K_CHANGE, K_REVIEW))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["기관", "공고명", "유형", "자산군", "게시일", "접수 마감", "설명회 일시", "규모", "적합도", "지원 여부",
                "진행 상태", "불가 사유", "메모", "원문"])
    for r in rows:
        w.writerow([r["institution"], r["title"], r["kind"], "/".join(r["asset_tags"]), r["first_posted"] or "",
                    r["deadline"] or "원문 확인 필요", r["event_at"] or "", r["scale_text"] or "원문 확인 필요",
                    r["level"] or "", "지원" if r["applied"] else "", r["our_status"] or "", r["decline_reason"] or "",
                    r["memo"] or "", r["posts"][0]["url"] if r["posts"] else ""])
    data = "﻿" + buf.getvalue()  # 엑셀에서 한글이 깨지지 않도록 BOM
    return Response(data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=lp_notices.csv"})


@app.get("/health")
def health_json():
    return JSONResponse(health(get_db()))


# ---------------- PC 2대 동기화 ----------------
@app.post("/settings/sync-now")
def sync_now():
    res = sync.pull(get_db())
    return back("/settings?msg=" + ("동기화했습니다" if res is not None else "다른 PC에 연결하지 못했습니다(꺼져 있거나 주소·토큰 확인)"))


@app.get("/peer/ping")
def peer_ping(request: Request):
    if not sync.token_ok(request.headers.get(sync.TOKEN_HEADER)):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return JSONResponse(sync.ping_info(get_db()))


@app.get("/peer/export")
def peer_export(request: Request, since: str = ""):
    if not sync.token_ok(request.headers.get(sync.TOKEN_HEADER)):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return JSONResponse(sync.export(get_db(), since or None))
