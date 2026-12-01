"""PC 2대 동기화: 내보내기 → 합치기를 두 DB 사이에서 검증(네트워크 없이)."""

from lpmon import sync
from lpmon.db import DB, jd


def _prog(db, key="k1", title="A펀드 위탁운용사 선정 공고", updated="2026-12-01T09:00:00+09:00"):
    with db.tx() as c:
        pid = c.execute("INSERT INTO programs(institution, program_key, title, kind, created_at, updated_at, first_posted) "
                        "VALUES ('국민연금', ?, ?, '위탁운용사 모집', ?, ?, '2026-12-01')", (key, title, updated, updated)).lastrowid
        post = c.execute("INSERT INTO posts(source_id, ext_id, title, url, kind, program_id, first_seen_at, last_seen_at, modified_at) "
                         "VALUES ('nps_bid', 'ZZ1', ?, 'http://x', '위탁운용사 모집', ?, ?, ?, ?)",
                         (title, pid, updated, updated, updated)).lastrowid
        c.execute("INSERT INTO alerts(created_at, program_id, post_id, alert_type, message) VALUES (?,?,?,?,?)",
                  (updated, pid, post, "신규 공고", "[국민연금] " + title))
    return pid


def test_full_then_incremental_sync(tmp_path):
    a, b = DB(tmp_path / "a.db"), DB(tmp_path / "b.db")
    _prog(a)
    with a.tx() as c:
        c.execute("INSERT INTO past_applications(uid, year, lp_institution, created_at, updated_at) VALUES "
                  "('u1', '2025', '국민연금', '2026-12-01T09:00:00+09:00', '2026-12-01T09:00:00+09:00')")
        c.execute("INSERT INTO allowed_ips(ip, label, added_at, updated_at) VALUES ('10.0.0.5', '나', 'x', '2026-12-01T09:00:00+09:00')")
    a.save_profile({"asset_classes": ["PE"]}, updated_at="2026-12-01T09:00:00+09:00")

    sync.merge(b, sync.export(a, None))
    assert b.one("SELECT COUNT(*) FROM programs")[0] == 1
    assert b.one("SELECT COUNT(*) FROM posts")[0] == 1
    assert b.one("SELECT COUNT(*) FROM alerts")[0] == 1
    assert b.one("SELECT ip FROM allowed_ips WHERE ip='10.0.0.5'")
    assert b.get_profile()["asset_classes"] == ["PE"]
    assert b.one("SELECT baseline_done FROM source_status WHERE source_id='nps_bid'")[0] == 1

    # 같은 내용을 다시 합쳐도 중복이 생기지 않음
    sync.merge(b, sync.export(a, None))
    assert b.one("SELECT COUNT(*) FROM alerts")[0] == 1 and b.one("SELECT COUNT(*) FROM posts")[0] == 1


def test_user_and_collected_fields_merge_separately(tmp_path):
    a, b = DB(tmp_path / "a.db"), DB(tmp_path / "b.db")
    _prog(a)
    sync.merge(b, sync.export(a, None))
    # B(후임 PC)에서 지원함 체크(10:00), A(주 PC)는 나중에 수집으로 마감일 갱신(10:05)
    with b.tx() as c:
        c.execute("UPDATE programs SET applied=1, memo='후임', alert_stages=?, user_updated_at='2026-12-01T10:00:00+09:00'",
                  (jd(["최종 선정"]),))
    with a.tx() as c:
        c.execute("UPDATE programs SET deadline='2026-12-20 15:00', updated_at='2026-12-01T10:05:00+09:00'")
    sync.merge(a, sync.export(b, None))
    sync.merge(b, sync.export(a, None))
    for db in (a, b):
        p = db.one("SELECT applied, memo, deadline FROM programs")
        assert p["applied"] == 1 and p["memo"] == "후임" and p["deadline"] == "2026-12-20 15:00"


def test_deletes_do_not_come_back(tmp_path):
    a, b = DB(tmp_path / "a.db"), DB(tmp_path / "b.db")
    with a.tx() as c:
        c.execute("INSERT INTO past_applications(uid, lp_institution, created_at, updated_at) VALUES "
                  "('u1', '국민연금', 'x', '2026-12-01T09:00:00+09:00')")
    sync.merge(b, sync.export(a, None))
    with a.tx() as c:
        c.execute("UPDATE past_applications SET deleted=1, updated_at='2026-12-01T11:00:00+09:00'")
    sync.merge(b, sync.export(a, "2026-12-01T10:00:00+09:00"))
    assert b.one("SELECT deleted FROM past_applications WHERE uid='u1'")[0] == 1
    sync.merge(a, sync.export(b, None))  # 반대 방향으로 합쳐도 되살아나지 않음
    assert a.one("SELECT deleted FROM past_applications WHERE uid='u1'")[0] == 1


def test_peer_endpoints_need_token(tmp_path, monkeypatch):
    import lpmon.web as web
    from fastapi.testclient import TestClient
    from lpmon.config import settings
    db = DB(tmp_path / "w.db")
    monkeypatch.setattr(web, "_db", db)
    monkeypatch.setattr(settings, "peer_url", "http://10.0.0.9:8000")
    monkeypatch.setattr(settings, "peer_token", "s3cret")
    peer = TestClient(web.app, client=("10.0.0.9", 5000))  # 다른 PC IP는 자동 허용
    assert peer.get("/peer/ping").status_code == 403
    assert peer.get("/peer/ping", headers={"X-LPMON-Token": "wrong"}).status_code == 403
    r = peer.get("/peer/ping", headers={"X-LPMON-Token": "s3cret"})
    assert r.status_code == 200 and r.json()["role"] == "primary"
    assert peer.get("/peer/export", headers={"X-LPMON-Token": "s3cret"}).status_code == 200
    other = TestClient(web.app, client=("10.0.0.10", 5000))
    assert other.get("/peer/ping", headers={"X-LPMON-Token": "s3cret"}).status_code == 403  # 허용 IP 아님
