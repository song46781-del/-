"""제목 기반 분류: 유형(①~④), 진행 단계, 자산군 태그, 확인 필요 사유, 기관명, 사업 묶음 키.

원칙: 애매하면 버리지 않고 '확인 필요'로 남긴다. 자산군은 태그만 붙이고 제외하지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# 유형
K_RECRUIT = "위탁운용사 모집"      # ①
K_INVEST = "출자사업·GP 선정"      # ②
K_EVENT = "설명회·세미나"          # ③
K_CHANGE = "정정·연장·취소"        # ④
K_PROGRESS = "진행경과"            # 접수현황·결과·질의응답 등
K_REVIEW = "확인 필요"
K_UNRELATED = "무관 추정"
KINDS = [K_RECRUIT, K_INVEST, K_EVENT, K_CHANGE, K_PROGRESS, K_REVIEW, K_UNRELATED]
FIRST_NOTICE_KINDS = {K_RECRUIT, K_INVEST}

# 진행 단계(순서대로)
S_NOTICE = "공고"
S_CHANGE = "정정·변경"
S_QNA = "질의응답·서식"
S_RECEIPT = "접수현황"
S_DOC = "서류심사"
S_SHORT = "숏리스트·PT"
S_DD = "현장실사"
S_FINAL = "최종 선정"
S_CLOSE = "결성·출자확정"
S_EVENT = "설명회"
STAGES = [S_NOTICE, S_CHANGE, S_QNA, S_RECEIPT, S_DOC, S_SHORT, S_DD, S_FINAL, S_CLOSE]
PROGRESS_STAGES = {S_QNA, S_RECEIPT, S_DOC, S_SHORT, S_DD, S_FINAL, S_CLOSE}

ASSET_RULES: list[tuple[str, str]] = [
    ("국내주식", r"국내\s*주식|코스닥|코스피|중소형\s*(주|펀드)|액티브\s*주식|Active\s*주식|상장\s*기업|상장기업"),
    ("해외주식", r"해외\s*주식|글로벌\s*주식|일본\s*주식|미국\s*주식|선진국\s*주식|신흥국|해외\s*상장"),
    ("채권", r"채권|크레딧|회사채|국공채|MMF|(?<![A-Za-z])CLO(?![A-Za-z])|단기\s*금융"),
    ("PE", r"PEF|(?<![A-Za-z])PE(?![A-Za-z])|사모\s*투자|사모\s*펀드|바이아웃|기업\s*금융|공동\s*투자|메자닌|그로쓰|밸류업"),
    ("VC", r"(?<![A-Za-z])VC(?![A-Za-z])|벤처|창업|모태\s*펀드|엔젤|스타트업|딥테크|초기\s*기업"),
    ("부동산", r"부동산|리츠|(?<![A-Za-z])REITs?(?![A-Za-z])|오피스|물류\s*센터"),
    ("인프라", r"인프라|에너지|신재생|RE100|(?<![A-Za-z])SOC(?![A-Za-z])|해운|항만|북극항로|해양"),
    ("헤지펀드", r"헤지\s*펀드|절대\s*수익"),
    ("사모대출", r"사모\s*대출|Private\s*Debt|대출\s*(전략\s*)?펀드|선순위\s*대출|대출\s*채권|(?<![A-Za-z])PDF(?![A-Za-z])"),
    ("세컨더리", r"세컨더리|Secondary"),
    ("대체(기타)", r"대체\s*투자|해외\s*대체|실물\s*자산"),
]

INVEST_RE = re.compile(
    r"위탁\s*운용|운용사|운용기관|자산운용|(?<![A-Za-z])GP(?![A-Za-z])|출자|펀드|PEF|(?<![A-Za-z])VC(?![A-Za-z])|벤처|헤지|투자풀|"
    r"OCIO|주간\s*운용|MMF|채권|주식|대체\s*투자|부동산|인프라|사모|투자|리츠")
UNRELATED_RE = re.compile(
    r"임차|인쇄|통근\s*버스|단체\s*보험|유지\s*보수|채용|이벤트|당첨|점검|펌웨어|보안\s*패치|개인정보|사칭|사과|DM\s*발송|"
    r"제작|구매|공사|청소|경비|급식|장학|봉투|프린터|서비스\s*사용\s*제한|시스템\s*사용|침해\s*사고|홈페이지")
NOT_GP_RE = re.compile(r"용역|수탁\s*(회사|기관)|펀드\s*평가사|사무\s*관리|자문\s*(기관|사)|회계\s*법인|법률|실사\s*기관|평가\s*기관")
EVENT_RE = re.compile(r"설명회|간담회|세미나|컨퍼런스|포럼|워크숍|(?<![A-Za-z])IR(?![A-Za-z])|데모\s*데이")
# '연기금'의 '연기'는 제외
CHANGE_RE = re.compile(r"정정|변경\s*공고|계획\s*변경|변경|연장|취소|수정\s*게시|철회|연기(?!금)|추가\s*공고")
REANNOUNCE_RE = re.compile(r"재\s*공고")
INVEST_PROGRAM_RE = re.compile(r"출자\s*사업|출자\s*계획|모태\s*펀드|모\s*펀드|자\s*펀드|(?<![A-Za-z])GP(?![A-Za-z])")
RECRUIT_RE = re.compile(r"위탁\s*운용|운용사|운용기관|위탁\s*자산\s*운용|선정|모집")

CATEGORY_STAGE = {
    "선정공고": S_NOTICE, "출자계획": S_NOTICE, "공고": S_NOTICE,
    "제출서식": S_QNA, "질의응답": S_QNA,
    "접수현황": S_RECEIPT, "서류결과": S_DOC,
}

INSTITUTION_ALIASES = [
    ("한국교직원공제회", ["교직원공제회", "The-K", "더케이"]),
    ("행정공제회", ["행정공제회", "지방행정공제회", "POBA"]),
    ("과학기술인공제회", ["과학기술인공제회", "과기공", "SEMA"]),
    ("군인공제회", ["군인공제회"]),
    ("경찰공제회", ["경찰공제회"]),
    ("국민연금", ["국민연금"]),
    ("사학연금", ["사학연금", "사립학교교직원연금"]),
    ("공무원연금", ["공무원연금"]),
    ("한국성장금융", ["한국성장금융", "성장금융"]),
    ("한국벤처투자", ["한국벤처투자", "KVIC"]),
    ("우정사업본부", ["우정사업본부", "우체국금융", "우체국"]),
    ("한국산업은행", ["산업은행", "KDB"]),
    ("건설근로자공제회", ["건설근로자공제회"]),
    ("금융투자협회", ["금융투자협회"]),
]


@dataclass
class Classified:
    kind: str
    stage: str | None
    asset_tags: list[str]
    review_reasons: list[str] = field(default_factory=list)
    institution: str = ""
    program_key: str = ""
    fund_name: str = ""
    flags: list[str] = field(default_factory=list)  # 재공고, 변경 등


def normalize_institution(name: str) -> str:
    n = re.sub(r"\s|\(주\)|㈜", "", name or "")
    for canon, aliases in INSTITUTION_ALIASES:
        if any(a.replace(" ", "") in n for a in aliases):
            return canon
    return (name or "").strip()


def asset_tags(text: str) -> list[str]:
    tags = [tag for tag, pat in ASSET_RULES if re.search(pat, text or "", re.I)]
    return tags


def _strip_prefixes(title: str) -> tuple[str, list[str]]:
    """제목 앞의 [..] / 【..】 머리말을 떼고 목록으로 돌려준다."""
    heads: list[str] = []
    t = title.strip()
    while True:
        m = re.match(r"^\s*[\[【]([^\]】]{1,30})[\]】]\s*", t)
        if not m:
            break
        heads.append(m.group(1).strip())
        t = t[m.end():]
    return t, heads


_KEY_DROP = [
    r"\((?:[^()]*?(?:양식|서식|변경|수정|정정|게시)[^()]*?)\)",
    r"[\[(（]\s*재\s*공고\s*[\])）]", r"재\s*공고",
    r"위탁\s*운용사|운용사|(?<![A-Za-z])GP(?![A-Za-z])|운용기관",
    r"선정\s*계획|선정\s*공고|선정\s*결과|선정\s*결과\s*공고|최종|서류\s*심사|서류\s*평가|정량\s*평가|정성\s*평가|숏\s*리스트|구술\s*심사|현장\s*실사",
    r"결과|접수\s*현황|공고|계획|모집|출자\s*사업|출자|질의\s*응답|게시의\s*건|의\s*건|제출\s*서류|서류|및|서식|수정\s*게시|"
    r"변경|정정|연장|취소|안내|선정|우선\s*협상\s*대상자?|대상자?|관련",
    r"사업\s*설명회|출자\s*설명회|설명회|간담회|세미나|개최|일정",
]


def program_key(title: str) -> tuple[str, str]:
    """사업 묶음 키와 표시용 펀드명. 같은 사업의 공고·현황·결과 제목이 같은 키가 되도록 단계어를 뺀다."""
    t, _ = _strip_prefixes(title)
    fund = ""
    m = re.search(r"「([^」]+)」", t)
    if m:
        fund = m.group(1).strip()
    base = t.replace("「", " ").replace("」", " ")
    for pat in _KEY_DROP:
        base = re.sub(pat, " ", base)
    key = re.sub(r"[^0-9a-zA-Z가-힣]", "", base).lower()
    display = fund or re.sub(r"\s+", " ", base).strip(" -·,")
    return key, display


def _stage(title: str, category: str | None) -> str | None:
    t = title
    cat = (category or "").replace(" ", "")
    if cat == "선정결과" or (not cat and re.search(r"선정\s*결과|결과\s*공고|최종\s*선정|우선\s*협상", t)):
        if re.search(r"서류", t):
            return S_DOC
        if re.search(r"숏\s*리스트|구술|(?<![A-Za-z])PT(?![A-Za-z])|정성\s*평가|정량\s*평가", t):
            return S_SHORT
        if re.search(r"실사", t) and not re.search(r"최종", t):
            return S_DD
        return S_FINAL
    if cat in CATEGORY_STAGE:
        return CATEGORY_STAGE[cat]
    if re.search(r"접수\s*현황|신청\s*현황", t):
        return S_RECEIPT
    if re.search(r"서류\s*(심사|평가)\s*(결과|통과)", t):
        return S_DOC
    if re.search(r"숏\s*리스트|구술\s*심사|정성\s*평가\s*결과|정량\s*평가\s*결과", t):
        return S_SHORT
    if re.search(r"현장\s*실사\s*(결과|대상)", t):
        return S_DD
    if re.search(r"질의\s*응답|Q\s*&\s*A|FAQ|제출\s*서(류|식)", t, re.I):
        return S_QNA
    if re.search(r"결성\s*(완료|확정)|출자\s*확정", t):
        return S_CLOSE
    if re.search(r"선정\s*계획|선정\s*공고|모집\s*공고|출자\s*(사업\s*)?(계획|공고)|공고", t):
        return S_NOTICE
    return None


def classify(title: str, category_raw: str | None = None, default_institution: str = "",
             aggregator: bool = False, noisy: bool = False) -> Classified:
    t_body, heads = _strip_prefixes(title)
    institution = default_institution
    if aggregator:
        for h in heads:
            if not re.fullmatch(r"공지|안내|재공고|정정|긴급|기타|선정공고|접수현황|선정결과|제출서식", h):
                institution = h
                break
    institution = normalize_institution(institution)
    key, fund = program_key(title)
    full = title
    tags = asset_tags(full)
    reasons: list[str] = []
    flags: list[str] = []
    stage = _stage(full, category_raw)
    has_invest = bool(INVEST_RE.search(full))
    if REANNOUNCE_RE.search(full):
        flags.append("재공고")

    if not has_invest:
        if UNRELATED_RE.search(full):
            return Classified(K_UNRELATED, stage, tags, ["일반 공지·조달 공고로 추정"], institution, key, fund, flags)
        if NOT_GP_RE.search(full):
            reasons.append("용역·자문기관·수탁사 등 운용사 대상이 아닐 수 있음")
            return Classified(K_REVIEW, stage, tags, reasons, institution, key, fund, flags)
        if tags:
            reasons.append("자산군 단어는 있으나 운용사 선정 여부 불분명")
            return Classified(K_REVIEW, stage, tags, reasons, institution, key, fund, flags)
        if UNRELATED_RE.search(full) or noisy:
            return Classified(K_UNRELATED, stage, tags, ["투자 관련 키워드 없음"], institution, key, fund, flags)
        reasons.append("투자 관련 키워드 없음 — 제목만으로 판단 불가")
        return Classified(K_REVIEW, stage, tags, reasons, institution, key, fund, flags)

    if EVENT_RE.search(full) and stage in (None, S_NOTICE):
        return Classified(K_EVENT, S_EVENT, tags, reasons, institution, key, fund, flags)

    if NOT_GP_RE.search(full):
        reasons.append("용역·자문기관·수탁사 등 운용사 대상이 아닐 수 있음")

    if stage in PROGRESS_STAGES:
        kind = K_PROGRESS
    elif CHANGE_RE.search(full) and stage in (None, S_NOTICE):
        kind = K_CHANGE
        stage = S_CHANGE
        flags.append("변경")
    elif stage == S_NOTICE or stage is None:
        if INVEST_PROGRAM_RE.search(full):
            kind = K_INVEST
        elif RECRUIT_RE.search(full):
            kind = K_RECRUIT
        else:
            kind = K_REVIEW
            reasons.append("공고 유형을 제목만으로 판단하기 어려움")
        if stage is None and kind != K_REVIEW:
            stage = S_NOTICE
    else:
        kind = K_REVIEW

    if reasons and kind in FIRST_NOTICE_KINDS:
        kind = K_REVIEW
    if kind in FIRST_NOTICE_KINDS and not tags:
        reasons.append("자산군 키워드 없음 — 원문에서 확인")
    if UNRELATED_RE.search(full) and kind not in (K_PROGRESS,):
        reasons.append("일반 공지·조달성 단어 포함")
        if kind in FIRST_NOTICE_KINDS:
            kind = K_REVIEW
    return Classified(kind, stage, tags, reasons, institution, key, fund, flags)
