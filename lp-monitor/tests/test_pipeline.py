"""가짜 게시판(실제 구조를 본뜬 작은 HTML)으로 수집 → 묶기 → 알림 → 변경 감지 흐름을 검증."""

from datetime import date

import pytest

from lpmon import collect
from lpmon.collect import run_collection
from lpmon.sources import SOURCE_MAP, FetchError, parse_detail, parse_list

KVIC_ROW = ('<tr><td>{no}</td><td><strong>[{cat}]</strong>&nbsp;</td><td></td>'
            '<td class="board-subject subject"><a href="javascript:board_view({id});">{title}</a></td><td>{d}</td></tr>')
KGROWTH_ROW = ('<tr><td>{no}</td><td class="add_tr"><a href="notice_view.asp?page=1&idx={id}&str_type=1&tab=1">{title}</a>'
               '</td><td>{d}</td><td></td></tr>')
NPS_FUND_ROW = ('<tr><td class="no">{no}</td><td class="title"><a href="javascript:fnc_goBbsDetail(\'{id}\', \'BS20240066\');">'
                '{title}</a></td><td class="writer">팀</td><td class="date">{d}</td></tr>')


def page(rows):
    return f"<html><body><table><tbody>{''.join(rows)}</tbody></table></body></html>"


def test_parsers_on_board_shapes():
    kv = parse_list(SOURCE_MAP["kvic"], page([KVIC_ROW.format(no=1, cat="선정결과", id=5246, title="해외VC 펀드 최종 선정결과", d="2026-11-26")]))
    assert kv[0].ext_id == "5246" and kv[0].category_raw == "선정결과" and kv[0].posted_date == "2026-11-26"
    assert kv[0].url.endswith("investment-business-notice?id=5246")
    kg = parse_list(SOURCE_MAP["kgrowth"], page([KGROWTH_ROW.format(no=1, id=1136, title="【선정공고】「A펀드」 위탁운용사 선정계획 공고", d="2026-11-11")]))
    assert kg[0].category_raw == "선정공고" and kg[0].ext_id == "1136"
    nf = parse_list(SOURCE_MAP["nps_fund"], page([NPS_FUND_ROW.format(no=1, id="ZZ1", title="MMF 선정 공고", d="2026/06/04")]))
    assert nf[0].post_params["data"] == {"pstId": "ZZ1", "hmpgBbsCd": "BS20240066", "pageIndex": "1"}
    assert nf[0].posted_date == "2026-06-04"


def test_parse_detail_fields_and_attachments():
    html = ("<html><body><div class='view'><table><tr><th>입찰 마감일시</th><td>2026/04/23 15:00</td></tr></table>"
            "<h3>2026년 국민연금기금 국내 사모투자 위탁운용사 선정 공고</h3><p>※ 첨부한 공고문을 참고하시기 바랍니다.</p>"
            "<p>추가 설명 문장입니다. " + "가" * 200 + "</p>"
            "<a href=\"/fileDown?id=1\">공고문.pdf</a><a href=\"/fileDown?id=1\">다운로드</a></div>"
            "<div>다음글</div></body></html>")
    text, att = parse_detail(html, "2026년 국민연금기금 국내 사모투자 위탁운용사 선정 공고")
    assert "입찰 마감일시: 2026/04/23 15:00" in text
    assert att == ["공고문.pdf"]


class FakeFetcher:
    def __init__(self):
        self.pages = {}

    def fetch(self, url, encoding=None, data=None):
        for k, v in self.pages.items():
            if k in url:
                return v
        raise FetchError("접속 실패: ConnectionError")


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(collect, "_today", lambda: date(2026, 12, 1))
    f = FakeFetcher()
    rows = [KVIC_ROW.format(no=2, cat="접수현황", id=11, title="2026년 LP 성장펀드 3차 출자사업 접수현황", d="2026-11-16"),
            KVIC_ROW.format(no=1, cat="출자계획", id=10, title="2026년 LP 성장펀드 3차 출자사업 계획 공고", d="2026-11-01")]
    f.pages["investment-business-notice?id="] = "<html><body><div class='view'>본문</div></body></html>"
    f.pages["kvic.or.kr/notice/kvic-notice/investment-business-notice"] = page(rows)
    return f


def test_baseline_then_alerts_and_stage_tracking(db, fake):
    r1 = run_collection(db, "test", fetcher=fake, source_ids=["kvic"], use_ai=False)
    assert r1["new_posts"] == 2
    assert db.one("SELECT COUNT(*) FROM alerts")[0] == 0  # 첫 실행은 기준선: 알림 없음
    pid = db.one("SELECT program_id FROM posts WHERE ext_id='10'")[0]
    assert db.one("SELECT program_id FROM posts WHERE ext_id='11'")[0] == pid  # 공고와 접수현황이 한 사업

    detail = ("<html><body><div class='board-view'><h3>2027년 모태펀드 출자사업 계획 공고</h3>"
              "<p>제안서 접수 마감 : 2027.01.15.(금) 16:00</p><p>※ 출자사업 설명회 안내</p><p>일시 : 2026.12.10.(목) 14:00</p>"
              "<p>지원 자격: 운용자산(AUM) 1,000억원 이상</p>" + "<p>" + "나" * 200 + "</p></div></body></html>")
    fake.pages = {"id=30": detail, **fake.pages}
    new_row = KVIC_ROW.format(no=3, cat="출자계획", id=30, title="2027년 모태펀드 출자사업 계획 공고", d="2026-12-01")
    result_row = KVIC_ROW.format(no=4, cat="서류결과", id=31, title="2026년 LP 성장펀드 3차 출자사업 서류심사 결과", d="2026-12-01")
    fake.pages["kvic.or.kr/notice/kvic-notice/investment-business-notice"] = page([result_row, new_row])
    db.set_setting("last_recheck_date", "2026-12-01")
    run_collection(db, "test", fetcher=fake, source_ids=["kvic"], use_ai=False)
    types = [r["alert_type"] for r in db.q("SELECT alert_type FROM alerts")]
    assert "신규 공고" in types and "설명회" in types and "진행 단계" in types
    p = dict(db.one("SELECT * FROM programs WHERE title LIKE '2027년 모태펀드%'"))
    assert p["deadline"] == "2027-01-15 16:00" and p["event_at"] == "2026-12-10 14:00" and p["min_aum_eok"] == 1000

    # 마감 연장 → 변경 알림
    fake.pages["id=30"] = detail.replace("2027.01.15.(금) 16:00", "2027.01.22.(금) 16:00")
    db.set_setting("last_recheck_date", "2026-11-30")
    run_collection(db, "test", fetcher=fake, source_ids=["kvic"], use_ai=False)
    msgs = [r["message"] for r in db.q("SELECT message FROM alerts WHERE alert_type='정정·변경'")]
    assert any("2027-01-15 16:00 → 2027-01-22 16:00" in m for m in msgs)


def test_failures_counted_and_zero_items_flagged(db, fake):
    fake.pages["kvic.or.kr/notice/kvic-notice/investment-business-notice"] = "<html><body>점검 중</body></html>"
    for _ in range(3):
        run_collection(db, "test", fetcher=fake, source_ids=["kvic"], use_ai=False)
    st = db.one("SELECT * FROM source_status WHERE source_id='kvic'")
    assert st["consecutive_failures"] == 3 and "0건" in st["last_error"]
    from lpmon.schedule import health
    assert any(i.startswith("[장애]") and "한국벤처투자" in i for i in health(db)["issues"])
