from lpmon.classify import (K_CHANGE, K_EVENT, K_INVEST, K_PROGRESS, K_RECRUIT, K_REVIEW, K_UNRELATED, S_DOC, S_FINAL,
                            S_NOTICE, S_QNA, S_RECEIPT, classify, normalize_institution, program_key)
from lpmon.extract import extract


def test_kgrowth_stage_titles_group_into_one_program():
    titles = [
        ("【접수현황】「IBK 생산적금융펀드 1호」일반매칭 위탁운용사 접수 현황", S_RECEIPT),
        ("【선정결과】「IBK 생산적금융펀드 1호」일반매칭 위탁운용사 서류심사 결과", S_DOC),
        ("【선정결과】「IBK 생산적금융펀드 1호」일반매칭 위탁운용사 선정 결과", S_FINAL),
    ]
    keys = set()
    for t, stage in titles:
        c = classify(t, t[1:5], "한국성장금융")
        assert c.kind == K_PROGRESS and c.stage == stage
        keys.add(c.program_key)
    assert len(keys) == 1


def test_first_notice_and_reannounce():
    c = classify("【선정공고】「연기금투자풀 펀드」 상장기업 혁신성장펀드 위탁운용사 선정계획 공고", "선정공고", "한국성장금융")
    assert c.kind == K_RECRUIT and c.stage == S_NOTICE and "국내주식" in c.asset_tags  # '연기금'을 '연기'로 오인하지 않음
    c = classify("【선정공고】(재공고)「성장사다리펀드2」 2026년(3차년도) 위탁운용사 선정계획 공고", "선정공고", "한국성장금융")
    assert c.kind == K_RECRUIT and "재공고" in c.flags
    c = classify("상생협력 모펀드 출자사업 계획 공고", "출자계획", "한국벤처투자")
    assert c.kind == K_INVEST


def test_change_event_review_unrelated():
    assert classify("【선정공고】「연기금 국민성장매칭 펀드」 위탁운용사 선정계획 변경 공고", "선정공고", "x").kind == K_CHANGE
    assert classify("[한국성장금융] 2027년 성장사다리펀드 출자사업 설명회 개최 안내", None, "금투협", aggregator=True).kind == K_EVENT
    assert classify("국민연금기금 해외대체 모니터링 자문기관(Fund Administration) 선정", None, "국민연금").kind == K_REVIEW
    assert classify("2027년 본부직원 주중 통근버스 임차용역", None, "국민연금", noisy=True).kind == K_UNRELATED
    assert classify("[공지] 사이버 침해 사고 관련 안내", None, "과기공", noisy=True).kind == K_UNRELATED
    assert classify("상생협력 모펀드 출자사업 질의응답 게시의 건", "질의응답", "한국벤처투자").stage == S_QNA


def test_aggregator_institution_and_alias():
    c = classify("[교직원공제회] 2026년 국내주식 헤지펀드 위탁운용사 선정 공고", None, "금융투자협회", aggregator=True)
    assert c.institution == "한국교직원공제회" and set(c.asset_tags) >= {"국내주식", "헤지펀드"}
    assert normalize_institution("The-K한국교직원공제회") == "한국교직원공제회"


def test_round_numbers_kept_in_key():
    k2, _ = program_key("2026년 LP 성장펀드(Track 2) 2차 출자사업 선정 결과")
    k3, _ = program_key("2026년 LP 성장펀드(Track 2) 3차 출자사업 접수현황")
    assert k2 != k3


def test_extract_deadline_event_scale_requirements():
    text = "\n".join([
        "입찰 마감일시: 2026/04/23 15:00",
        "※ 출자설명회 안내",
        "ㅇ 일 시 : 2026.11.23.(월) 10:00",
        "설명회 참가 신청 : 11.20.(금)까지",
        "총 출자규모 2,000억원 내외, 8개사 내외 선정",
        "지원 자격: 운용자산(AUM) 1조원 이상 또는 약정총액 5,000억원 이상",
    ])
    ex = extract(text, 2026)
    assert ex.deadline == "2026-04-23 15:00"
    assert ex.event_at == "2026-11-23 10:00" and ex.event_apply_deadline == "2026-11-20"
    assert "2,000억원" in ex.scale_text and ex.slots_text.startswith("8개사")
    assert ex.min_aum_eok == 5000


def test_extract_attachment_only_marks_unknown():
    ex = extract("1. 출자사업 계획을 첨부 자료와 같이 공고합니다.\n붙임 1. 공고문", 2026)
    assert ex.deadline is None and ex.attachment_only


def test_extract_short_year_and_korean_date():
    ex = extract("제안서 제출기한 : '26.11.17(화) 16시", 2026)
    assert ex.deadline == "2026-11-17 16:00"
    ex = extract("제출기한 : 2026년 11월 25일(수) 15시", 2026)
    assert ex.deadline == "2026-11-25 15:00"
