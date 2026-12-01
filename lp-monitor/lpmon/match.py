"""회사 프로필·과거 지원 이력과 공고를 비교해 적합도를 단계적으로 표시한다.

표시는 '적합 / 일부 충족 / 요건 미달 의심 / 원문 확인 필요' 네 단계이며, 어느 단계든 목록에서 숨기지 않는다.
"""

from __future__ import annotations

import re
from datetime import date

from .classify import FIRST_NOTICE_KINDS, K_CHANGE, K_EVENT, K_REVIEW, normalize_institution

L_FIT = "적합"
L_PARTIAL = "일부 충족"
L_FAIL = "요건 미달 의심"
L_CHECK = "원문 확인 필요"
LEVELS = [L_FIT, L_PARTIAL, L_CHECK, L_FAIL]
LEVEL_ORDER = {L_FIT: 0, L_PARTIAL: 1, L_CHECK: 2, L_FAIL: 3, None: 4}

ALT_TAGS = {"PE", "VC", "부동산", "인프라", "사모대출", "세컨더리", "헤지펀드"}
FOUND_RE = re.compile(r"설립\s*(?:후\s*)?(\d+)\s*년\s*(이내|미만|이하|이상|경과|초과)")


def _num(v) -> float | None:
    try:
        if v is None or v == "":
            return None
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def assess(program: dict, profile: dict, past: list[dict], today: date | None = None) -> tuple[str | None, list[str], int]:
    kind = program.get("kind")
    if kind not in FIRST_NOTICE_KINDS | {K_REVIEW, K_EVENT, K_CHANGE}:
        return None, [], 0
    if not profile or not profile.get("asset_classes"):
        return None, ["회사 프로필 미입력 — '맞춤 설정'에서 입력하면 적합도가 표시됩니다"], 0
    today = today or date.today()
    reasons: list[str] = []
    score = 0
    fail = mismatch = unknown = False

    ours = set(profile.get("asset_classes") or [])
    tags = set(program.get("asset_tags") or [])
    overlap = ours & tags
    if not overlap and "대체(기타)" in tags and ours & ALT_TAGS:
        overlap = {"대체(기타)"}
    if overlap:
        score += 40
        reasons.append("자산군 일치: " + ", ".join(sorted(overlap)))
    elif not tags:
        unknown = True
        reasons.append("공고 자산군 미확인")
    else:
        mismatch = True
        reasons.append(f"자산군 다름 (공고: {', '.join(sorted(tags))} / 우리: {', '.join(sorted(ours))})")

    text = " ".join([program.get("title") or ""] + list(program.get("requirements") or []))
    for kw in profile.get("focus_keywords") or []:
        if kw and kw in text:
            score += 10
            reasons.append(f"관심 키워드 포함: {kw}")

    inst = normalize_institution(program.get("institution") or "")
    hist = [p for p in past if normalize_institution(p.get("lp_institution") or "") == inst]
    if hist:
        best = sorted(hist, key=lambda p: str(p.get("year") or ""), reverse=True)[:3]
        reasons.append("과거 지원 이력: " + "; ".join(
            f"{p.get('year') or ''} {p.get('program_name') or ''} ({p.get('result') or p.get('stage_reached') or '결과 미입력'})".strip()
            for p in best))
        score += 15 if any((p.get("result") or "").startswith("선정") for p in hist) else 5

    min_aum = _num(program.get("min_aum_eok"))
    aum = _num(profile.get("aum_eok"))
    if min_aum is not None:
        if aum is None:
            unknown = True
            reasons.append(f"AUM 요건 {min_aum:,.0f}억 이상 — 프로필에 AUM 입력 필요")
        elif aum < min_aum:
            fail = True
            reasons.append(f"AUM 요건 미달 의심: 요구 {min_aum:,.0f}억 이상 / 우리 {aum:,.0f}억")
        else:
            score += 10
            reasons.append(f"AUM 요건 충족: 요구 {min_aum:,.0f}억 이상 / 우리 {aum:,.0f}억")

    founded = _num(profile.get("founded_year"))
    m = FOUND_RE.search(text)
    if m:
        n, cond = int(m.group(1)), m.group(2)
        if founded is None:
            unknown = True
            reasons.append(f"설립연수 조건({m.group(0)}) — 프로필에 설립연도 입력 필요")
        else:
            age = today.year - int(founded)
            ok = age <= n if cond in ("이내", "이하") else age < n if cond == "미만" else age >= n if cond in ("이상", "경과") else age > n
            if ok:
                reasons.append(f"설립연수 조건 충족 추정({m.group(0)}, 우리 {age}년)")
            else:
                fail = True
                reasons.append(f"설립연수 조건 미달 의심({m.group(0)}, 우리 {age}년)")

    req_unknown = bool(program.get("attachment_only")) or (not program.get("requirements") and min_aum is None)
    if req_unknown:
        reasons.append("자격요건이 첨부파일에만 있거나 미추출 — 원문 확인 필요")

    if fail:
        level = L_FAIL
    elif mismatch:
        level = L_PARTIAL
    elif overlap and not req_unknown and not unknown:
        level = L_FIT
    elif overlap and not req_unknown:
        level = L_PARTIAL
    else:
        level = L_CHECK
    return level, reasons, score
