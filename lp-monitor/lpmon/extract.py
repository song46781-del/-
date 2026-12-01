"""상세 본문에서 마감일·설명회 일정·규모·핵심 요건을 규칙으로 뽑는다.

찾지 못한 값은 None으로 둔다(화면에서는 '원문 확인 필요'). 추정하지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

DT_RE = re.compile(
    r"(?:(20\d{2})|['’‘](\d{2}))\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?\s*\.?\s*"
    r"(?:\(\s*[월화수목금토일]\s*\)\s*)?(?:(오전|오후)\s*)?"
    r"(?:(\d{1,2})\s*(?:시|:)\s*(?:(\d{2})\s*분?)?)?"
)
# 연도 없는 '11.23.(월) 10:00' 형태
MD_RE = re.compile(
    r"(?<![\d.])(\d{1,2})\s*[./월]\s*(\d{1,2})\s*일?\s*\.?\s*\(\s*[월화수목금토일]\s*\)\s*"
    r"(?:(오전|오후)\s*)?(?:(\d{1,2})\s*(?:시|:)\s*(?:(\d{2})\s*분?)?)?"
)

DEADLINE_KW = re.compile(
    r"마감|접수\s*기한|제출\s*기한|접수\s*기간|제출\s*기간|접수\s*일시|제출\s*일시|접수\s*일정|신청\s*기간|신청\s*기한|"
    r"입찰\s*마감|제안서\s*(접수|제출)|까지\s*(접수|제출)")
EVENT_KW = re.compile(r"설명회|간담회|세미나|컨퍼런스|포럼|워크숍")
REQ_KW = re.compile(
    r"자격|요건|(?<![A-Za-z])AUM(?![A-Za-z])|운용\s*자산|약정\s*(총)?액|운용\s*규모|설립|운용\s*인력|핵심\s*운용\s*인력|"
    r"출자\s*확약|결성\s*예정|트랙\s*레코드|투자\s*의무|주목적|제외\s*대상|배제")
SCALE_RE = re.compile(
    r"(?:총\s*)?(?:약\s*)?(?:USD\s*)?[\d][\d,\.]*\s*(?:조|억|백만|천만|Mil(?:lion)?|M)\s*(?:원|달러|USD)?\s*(?:이내|내외|규모|이상|안팎)?",
    re.I)
SCALE_CTX = re.compile(r"출자|규모|약정|위탁|결성|배정|투자\s*금액|선정\s*금액")
SLOTS_RE = re.compile(r"(\d+)\s*개\s*(?:사|社|운용사|펀드|기관)\s*(?:이내|내외|안팎|내외로)?")
AUM_RE = re.compile(
    r"(?:AUM|운용\s*자산|약정\s*(?:총)?액|운용\s*규모|운용\s*중인\s*펀드[^\d]{0,20})[^\d]{0,40}?([\d][\d,\.]*)\s*(조|억)\s*원?\s*이상")
ATTACH_HINT = re.compile(r"첨부|붙임|공고문\s*(을|를)?\s*참(고|조)|별첨")


def _to_dt(groups: tuple, default_year: int | None) -> datetime | None:
    y4, y2, mo, d, ampm, hh, mm = groups
    year = int(y4) if y4 else (2000 + int(y2) if y2 else default_year)
    if year is None:
        return None
    try:
        hour = int(hh) if hh else 0
        if ampm == "오후" and hour < 12:
            hour += 12
        return datetime(year, int(mo), int(d), hour, int(mm) if mm else 0)
    except ValueError:
        return None


def find_datetimes(text: str, default_year: int | None = None) -> list[tuple[datetime, bool]]:
    """(일시, 시각 포함 여부) 목록을 문장 순서대로."""
    out: list[tuple[int, datetime, bool]] = []
    spans = []
    for m in DT_RE.finditer(text):
        dt = _to_dt(m.groups(), default_year)
        if dt:
            out.append((m.start(), dt, bool(m.group(6))))
            spans.append((m.start(), m.end()))
    if default_year:
        for m in MD_RE.finditer(text):
            if any(s <= m.start() < e for s, e in spans):
                continue
            mo, d, ampm, hh, mm = m.groups()
            dt = _to_dt((str(default_year), None, mo, d, ampm, hh, mm), default_year)
            if dt:
                out.append((m.start(), dt, bool(hh)))
    out.sort(key=lambda x: x[0])
    return [(dt, has_t) for _, dt, has_t in out]


def fmt_dt(dt: datetime, has_time: bool) -> str:
    return dt.strftime("%Y-%m-%d %H:%M") if has_time else dt.strftime("%Y-%m-%d")


@dataclass
class Extracted:
    deadline: str | None = None
    deadline_quote: str | None = None
    event_at: str | None = None
    event_apply_deadline: str | None = None
    event_quote: str | None = None
    scale_text: str | None = None
    slots_text: str | None = None
    requirements: list[str] = field(default_factory=list)
    min_aum_eok: float | None = None
    attachment_only: bool = False


def extract(text: str, posted_year: int | None = None) -> Extracted:
    ex = Extracted()
    if not text:
        ex.attachment_only = True
        return ex
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]

    # 1) 접수 마감: 키워드가 있는 줄(없으면 다음 줄)의 날짜 중 마지막(기간 'A ~ B'의 B)
    for i, ln in enumerate(lines):
        if not DEADLINE_KW.search(ln) or (EVENT_KW.search(ln) and "신청" not in ln):
            continue
        window = ln if DT_RE.search(ln) else " ".join(lines[i:i + 2])
        dts = find_datetimes(window, posted_year)
        if dts:
            dt, has_t = dts[-1]
            ex.deadline = fmt_dt(dt, has_t)
            ex.deadline_quote = window[:160]
            break

    # 2) 설명회: 키워드 줄과 이후 3줄에서 일시
    for i, ln in enumerate(lines):
        if not EVENT_KW.search(ln):
            continue
        window_lines = lines[i:i + 4]
        window = " / ".join(window_lines)
        dts = find_datetimes(window, posted_year)
        if dts:
            dt, has_t = dts[0]
            ex.event_at = fmt_dt(dt, has_t)
            ex.event_quote = window[:200]
            for wl in window_lines:
                if "신청" in wl and ("마감" in wl or "까지" in wl):
                    d2 = find_datetimes(wl, posted_year)
                    if d2:
                        ex.event_apply_deadline = fmt_dt(*d2[-1])
            break

    # 3) 규모·선정 수
    for ln in lines:
        if SCALE_CTX.search(ln):
            m = SCALE_RE.search(ln)
            if m and not ex.scale_text:
                ex.scale_text = ln[:120]
        m2 = SLOTS_RE.search(ln)
        if m2 and not ex.slots_text:
            ex.slots_text = m2.group(0)
        if ex.scale_text and ex.slots_text:
            break

    # 4) 핵심 요건 줄
    for ln in lines:
        if REQ_KW.search(ln) and 6 <= len(ln) <= 240 and ln not in ex.requirements:
            ex.requirements.append(ln[:200])
        if len(ex.requirements) >= 8:
            break
    aums = []
    for ln in ex.requirements:
        for m in AUM_RE.finditer(ln):
            try:
                v = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            aums.append(v * 10000 if m.group(2) == "조" else v)
    if aums:
        ex.min_aum_eok = min(aums)

    ex.attachment_only = (ex.deadline is None and not ex.requirements and bool(ATTACH_HINT.search(text)))
    return ex
