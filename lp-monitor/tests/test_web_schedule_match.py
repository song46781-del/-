from datetime import date, datetime

import pytest

from lpmon.config import KST
from lpmon.match import L_CHECK, L_FAIL, L_FIT, L_PARTIAL, assess
from lpmon.schedule import next_run


def test_next_run_skips_weekend_and_holiday():
    times = ["08:30", "13:00", "15:00", "17:20"]
    fri_evening = datetime(2026, 12, 4, 17, 30, tzinfo=KST)  # 금요일 17:30
    assert next_run(fri_evening, times, set()) == datetime(2026, 12, 7, 8, 30, tzinfo=KST)
    before_xmas = datetime(2026, 12, 24, 18, 0, tzinfo=KST)  # 12/25(금) 휴무
    assert next_run(before_xmas, times, {"2026-12-25"}) == datetime(2026, 12, 28, 8, 30, tzinfo=KST)
    assert next_run(datetime(2026, 12, 1, 13, 0, tzinfo=KST), times, set()).hour == 15


def test_assess_levels():
    prof = {"asset_classes": ["VC"], "aum_eok": "800", "founded_year": "2019"}
    base = {"kind": "출자사업·GP 선정", "title": "모태펀드 출자사업", "institution": "한국벤처투자"}
    lv, _, _ = assess({**base, "asset_tags": ["VC"], "requirements": ["AUM 1,000억원 이상"], "min_aum_eok": 1000}, prof, [])
    assert lv == L_FAIL
    lv, _, _ = assess({**base, "asset_tags": ["VC"], "requirements": ["AUM 500억원 이상"], "min_aum_eok": 500}, prof, [])
    assert lv == L_FIT
    lv, _, _ = assess({**base, "asset_tags": ["채권"], "requirements": ["x"], "min_aum_eok": None}, prof, [])
    assert lv == L_PARTIAL
    lv, _, _ = assess({**base, "asset_tags": [], "requirements": [], "attachment_only": 1}, prof, [])
    assert lv == L_CHECK
    lv, reasons, _ = assess({**base, "asset_tags": ["VC"], "requirements": [], "attachment_only": 1}, prof,
                            [{"lp_institution": "한국벤처투자", "year": "2025", "program_name": "1차 정시", "result": "탈락"}])
    assert lv == L_CHECK and any("과거 지원 이력" in r for r in reasons)
    assert assess({**base, "asset_tags": ["VC"]}, {}, [])[0] is None  # 프로필 미입력


@pytest.fixture
def client(db, monkeypatch):
    import lpmon.web as web
    from fastapi.testclient import TestClient
    monkeypatch.setattr(web, "_db", db)
    with db.tx() as c:
        c.execute("INSERT INTO allowed_ips(ip, label, added_at) VALUES ('203.0.113.7', 'me', 'x')")
    return web, TestClient(web.app, client=("203.0.113.7", 5000), base_url="http://dash.local")


def test_ip_allowlist_and_csrf(client):
    web, ok = client
    from fastapi.testclient import TestClient
    bad = TestClient(web.app, client=("198.51.100.9", 5000), base_url="http://dash.local")
    r = bad.get("/")
    assert r.status_code == 403 and "198.51.100.9" in r.text
    assert ok.get("/").status_code == 200
    assert ok.post("/settings/ip/add", data={"ip": "198.51.100.0/24"}).status_code == 403  # 출처 헤더 없음
    assert ok.post("/settings/ip/add", data={"ip": "198.51.100.0/24"}, headers={"origin": "http://evil.example"}).status_code == 403
    r = ok.post("/settings/ip/add", data={"ip": "198.51.100.0/24"}, headers={"origin": "http://dash.local"}, follow_redirects=False)
    assert r.status_code == 303 and bad.get("/").status_code == 200


def test_cannot_delete_own_ip(client, db):
    web, ok = client
    rid = db.one("SELECT id FROM allowed_ips WHERE ip='203.0.113.7'")[0]
    r = ok.post(f"/settings/ip/{rid}/delete", headers={"origin": "http://dash.local"}, follow_redirects=False)
    assert "%EB%A7%89%EA%B2%8C" in r.headers["location"]  # '막게' — 삭제 거부 메시지
    assert db.one("SELECT COUNT(*) FROM allowed_ips")[0] == 1


def test_xff_only_trusted_from_proxy(client, monkeypatch):
    web, ok = client
    from lpmon.config import settings
    r = ok.get("/", headers={"x-forwarded-for": "198.51.100.9"})
    assert r.status_code == 200  # 신뢰 프록시 미설정 → XFF 무시, 실제 접속 IP(허용) 기준
    monkeypatch.setattr(settings, "trusted_proxies", ["203.0.113.7/32"])
    r = ok.get("/", headers={"x-forwarded-for": "198.51.100.9"})
    assert r.status_code == 403  # 프록시 뒤 실제 접속자(미허용) 기준


def test_manual_program_and_profile_paste(client, db):
    web, ok = client
    h = {"origin": "http://dash.local"}
    r = ok.post("/program-new", data={"institution": "교직원공제회", "title": "메일로 받은 PE 공고", "kind": "위탁운용사 모집",
                                      "asset_tags": ["PE"], "deadline": "2026-12-20T15:00"}, headers=h, follow_redirects=False)
    assert r.status_code == 303
    p = db.one("SELECT * FROM programs WHERE title='메일로 받은 PE 공고'")
    assert p["institution"] == "한국교직원공제회" and p["deadline"] == "2026-12-20 15:00"
    tsv = "연도\tLP기관\t사업명\n2025\t국민연금\t국내 사모투자\tPE\t3,000\t500\t숏리스트·PT\t탈락\t"
    ok.post("/profile/past/paste", data={"text": tsv}, headers=h)
    row = db.one("SELECT * FROM past_applications")
    assert row["lp_institution"] == "국민연금" and row["fund_size_eok"] == 3000 and row["result"] == "탈락"
    assert ok.get("/export.csv").status_code == 403  # 기본은 내려받기 꺼짐
