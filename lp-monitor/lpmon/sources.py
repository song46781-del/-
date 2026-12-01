"""감시 게시판 정의와 목록·상세 페이지 파서.

원칙
- 공개 목록 페이지만 읽는다. 로그인·접근 제한이 걸리면 우회하지 않고 오류로 남긴다(수동 확인 대상).
- robots.txt의 Disallow와 Crawl-delay를 지킨다.
"""

from __future__ import annotations

import re
import time
import urllib.robotparser
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup, Tag

from .config import settings

DATE_RE = re.compile(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})")


@dataclass
class ListItem:
    ext_id: str
    title: str
    url: str
    posted_date: str | None = None
    category_raw: str | None = None
    list_status: str | None = None
    post_params: dict | None = None  # 상세가 POST 방식인 게시판(국민연금 기금운용본부)


@dataclass
class Source:
    id: str
    name: str            # 기관명(기본값)
    board: str           # 게시판 이름
    list_url: str
    link_pattern: str    # 게시물 링크(href 또는 javascript)에서 ID를 뽑는 정규식. 그룹1 = ID
    detail_url: Callable[[str, str], str]  # (ext_id, 원래 href) -> 상세 URL
    encoding: str | None = None
    verified: bool = True        # 실제 페이지로 파서를 검증했는지
    enabled_default: bool = True
    note: str = ""
    noisy: bool = False          # 일반 조달·고객 공지가 섞인 게시판
    detail_post: Callable[[str, str], tuple[str, dict]] | None = None
    aggregator: bool = False     # 여러 기관 공고가 모이는 게시판(제목의 [기관명] 사용)
    extra_ids: list[str] = field(default_factory=list)


def _abs(base: str) -> Callable[[str, str], str]:
    return lambda ext_id, href: urljoin(base, href)


SOURCES: list[Source] = [
    Source(
        id="kofia",
        name="금융투자협회",
        board="안내사항(m_212)",
        list_url="https://www.kofia.or.kr/brd/m_212/list.do",
        link_pattern=r"view\.do\?[^\"']*\bseq=(\d+)",
        detail_url=lambda i, h: f"https://www.kofia.or.kr/brd/m_212/view.do?seq={i}",
        verified=False,
        aggregator=True,
        note="여러 공제회·전담운용기관 공고가 모이는 게시판. 해외 클라우드에서는 연결이 끊겨 파서를 실제 페이지로 검증하지 못함 → 국내 서버 첫 실행 때 검증 필요.",
    ),
    Source(
        id="kgrowth",
        name="한국성장금융",
        board="공지사항 > 출자사업공고",
        list_url="https://www.kgrowth.or.kr/notice.asp?str_type=1&tab=1",
        link_pattern=r"notice_view\.asp\?[^\"']*\bidx=(\d+)",
        detail_url=lambda i, h: f"https://www.kgrowth.or.kr/notice_view.asp?idx={i}&str_type=1&tab=1",
        encoding="cp949",
        note="robots.txt Crawl-delay 60초. 제목 앞 【선정공고】【접수현황】【선정결과】 머리말로 단계 판단.",
    ),
    Source(
        id="kvic",
        name="한국벤처투자",
        board="알림마당 > 공지사항 > 출자사업공지",
        list_url="https://www.kvic.or.kr/notice/kvic-notice/investment-business-notice",
        link_pattern=r"board_view\((\d+)\)",
        detail_url=lambda i, h: f"https://www.kvic.or.kr/notice/kvic-notice/investment-business-notice?id={i}",
        note="[출자계획][질의응답][접수현황][서류결과][선정결과] 머리말로 단계 판단.",
    ),
    Source(
        id="nps_fund",
        name="국민연금",
        board="기금운용본부 > 거래기관 선정공고",
        list_url="https://fund.nps.or.kr/impa/dlnginstslctnpbanclist/getOHEF0017M0.do",
        link_pattern=r"fnc_goBbsDetail\('([A-Z0-9]+)'\s*,\s*'([A-Z0-9]+)'\)",
        detail_url=lambda i, h: "https://fund.nps.or.kr/impa/dlnginstslctnpbanclist/getOHEF0017M0.do",
        detail_post=lambda i, bbs: ("https://fund.nps.or.kr/impa/dlnginstslctnpbancdtl/getOHEF0018M0.do",
                                    {"pstId": i, "hmpgBbsCd": bbs, "pageIndex": "1"}),
        note="상세가 POST 방식. 대시보드의 '원문 열기' 버튼이 같은 방식으로 연다.",
    ),
    Source(
        id="nps_bid",
        name="국민연금",
        board="공단 > 연금소식 > 입찰공고",
        list_url="https://www.nps.or.kr/pnsgdnc/bidgdnc/getOHAE0016M0List.do?menuId=MN24000977",
        link_pattern=r"getOHAE0016M1\.do\?[^\"']*\bpstId=([A-Z0-9]+)",
        detail_url=lambda i, h: ("https://www.nps.or.kr/pnsgdnc/bidgdnc/getOHAE0016M1.do?menuId=MN24000977"
                                 f"&pstId={i}&hmpgCd=01&hmpgBbsCd=BS20240014"),
        noisy=True,
        note="일반 조달 공고가 대부분 → '무관 추정'으로 분리(삭제하지 않음). 위탁운용사 선정 공고도 여기 올라옴.",
    ),
    Source(
        id="sema",
        name="과학기술인공제회",
        board="공지사항",
        list_url="https://www.sema.or.kr/sema/bbs/B0000022/list.do?menuNo=200017&optn1=S",
        link_pattern=r"view\.do\?[^\"']*\bnttId=(\d+)",
        detail_url=lambda i, h: f"https://www.sema.or.kr/sema/bbs/B0000022/view.do?nttId={i}&menuNo=200017&optn1=S",
        noisy=True,
        note="고객 공지(시스템 점검·보안 안내)와 섞여 있음.",
    ),
    Source(
        id="ktcu",
        name="한국교직원공제회",
        board="고객센터 > 공지사항",
        list_url="https://www.ktcu.or.kr/PPW-CSB-000101",
        link_pattern=r"PPW-CSB-000101/(\d+)",
        detail_url=lambda i, h: f"https://www.ktcu.or.kr/PPW-CSB-000101/{i}",
        verified=False,
        enabled_default=False,
        noisy=True,
        note="2차 확대 대상. 해외 클라우드에서 연결이 끊겨 검증 못함. 일부 공고는 금투협에도 게시됨.",
    ),
]

SOURCE_MAP = {s.id: s for s in SOURCES}


class FetchError(Exception):
    pass


class Fetcher:
    """사이트별 요청 간격과 robots.txt를 지키는 HTTP 클라이언트."""

    def __init__(self, session: requests.Session | None = None, sleep: Callable[[float], None] = time.sleep):
        self.s = session or requests.Session()
        self.s.headers["User-Agent"] = settings.user_agent
        self.s.headers["Accept-Language"] = "ko-KR,ko;q=0.9"
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.sleep = sleep

    def _robot(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        host = urlparse(url).netloc
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.s.get(f"https://{host}/robots.txt", timeout=settings.request_timeout)
                ctype = r.headers.get("content-type", "")
                if r.status_code == 200 and "html" not in ctype.lower() and "<html" not in r.text[:500].lower():
                    rp.parse(r.text.splitlines())
                else:
                    rp = None  # robots.txt 없음(404 또는 HTML 오류 페이지) → 제한 없음으로 처리
            except requests.RequestException:
                rp = None
            self._robots[host] = rp
        return self._robots[host]

    def crawl_delay(self, url: str) -> float:
        rp = self._robot(url)
        d = rp.crawl_delay("*") if rp else None
        return max(float(d or 0), settings.min_request_interval)

    def _wait(self, url: str) -> None:
        host = urlparse(url).netloc
        delay = self.crawl_delay(url)
        last = self._last.get(host)
        if last is not None:
            remain = delay - (time.monotonic() - last)
            if remain > 0:
                self.sleep(remain)
        self._last[host] = time.monotonic()

    def fetch(self, url: str, encoding: str | None = None, data: dict | None = None) -> str:
        rp = self._robot(url)
        if rp is not None and not rp.can_fetch(settings.user_agent, url):
            raise FetchError("robots.txt에서 금지된 경로라 열지 않음")
        self._wait(url)
        try:
            if data is None:
                r = self.s.get(url, timeout=settings.request_timeout)
            else:
                r = self.s.post(url, data=data, timeout=settings.request_timeout)
        except requests.RequestException as e:
            raise FetchError(f"접속 실패: {type(e).__name__}") from e
        if r.status_code in (401, 403):
            raise FetchError(f"접근 거부(HTTP {r.status_code}) — 우회하지 않음, 수동 확인 대상")
        if r.status_code == 429:
            raise FetchError("요청 과다(HTTP 429) — 다음 실행까지 대기")
        if r.status_code >= 400:
            raise FetchError(f"HTTP {r.status_code}")
        raw = r.content
        if encoding:
            return raw.decode(encoding, errors="replace")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("cp949", errors="replace")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _norm_date(text: str) -> str | None:
    m = DATE_RE.search(text or "")
    if not m:
        return None
    y, mo, d = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def _link_attr(a: Tag) -> str:
    return " ".join(str(a.get(k, "")) for k in ("href", "onclick"))


def parse_list(source: Source, html: str) -> list[ListItem]:
    """게시판 목록 HTML에서 게시물을 뽑는다. 게시판마다 다른 표 구조를 링크 패턴 + 같은 행(tr/li) 기준으로 처리한다."""
    soup = BeautifulSoup(html, "lxml")
    pat = re.compile(source.link_pattern)
    items: dict[str, ListItem] = {}
    for a in soup.find_all("a"):
        attr = _link_attr(a)
        m = pat.search(attr)
        if not m:
            continue
        ext_id = m.group(1)
        title = _clean(a.get_text(" "))
        if not title:
            continue
        row = a.find_parent(["tr", "li"]) or a.parent
        row_text = _clean(row.get_text(" ")) if row else title
        # 게시일: 제목 밖의 날짜(제목 안 날짜는 건너뜀)
        posted = None
        if row is not None:
            for td in row.find_all(["td", "span", "em", "p", "div"], recursive=True):
                if a in td.descendants or td is a:
                    continue
                d = _norm_date(td.get_text(" "))
                if d:
                    posted = d
                    break
        if posted is None:
            posted = _norm_date(row_text.replace(title, " "))
        category = None
        if row is not None:
            strong = [s for s in row.find_all(["strong", "b"]) if a not in s.parents and s is not a and not (a in s.descendants)]
            for s in strong:
                t = _clean(s.get_text())
                if re.fullmatch(r"[\[【].{1,12}[\]】]", t):
                    category = t.strip("[]【】")
                    break
        m2 = re.match(r"^\s*[\[【]([^\]】]{1,12})[\]】]", title)
        if category is None and m2 and source.id in ("kgrowth", "kvic"):
            category = m2.group(1)
        status = None
        sm = re.search(r"(진행중|마감|예정|취소)", row_text.replace(title, " ")) if source.noisy else None
        if sm:
            status = sm.group(1)
        post_params = None
        url = source.detail_url(ext_id, a.get("href", ""))
        if source.detail_post:
            purl, params = source.detail_post(ext_id, m.group(2) if m.lastindex and m.lastindex >= 2 else "")
            post_params = {"url": purl, "data": params}
        key = ext_id
        if key in items:
            # 같은 글이 상단 공지와 목록에 두 번 나오는 경우: 정보가 많은 쪽 유지
            if items[key].posted_date or not posted:
                continue
        items[key] = ListItem(ext_id=ext_id, title=title, url=url, posted_date=posted,
                              category_raw=category, list_status=status, post_params=post_params)
    return list(items.values())


_DROP_TAGS = ("script", "style", "noscript", "header", "footer", "nav", "form", "select", "button", "iframe")
_ATTACH_RE = re.compile(r"(fileDown|download|atchFile|\.hwp|\.hwpx|\.pdf|\.docx?|\.xlsx?|\.zip)", re.I)


_FILE_NAME_RE = re.compile(r"[^/\\]{2,180}?\.(?:hwpx?|pdf|docx?|xlsx?|zip|pptx?)", re.I)
_NAV_LINES = {"다음글", "이전글", "다음 글", "이전 글", "목록", "목록으로"}


def parse_detail(html: str, title: str = "") -> tuple[str, list[str]]:
    """상세 페이지에서 본문 텍스트와 첨부파일명을 뽑는다.

    첨부파일은 이름만 기록하고 내려받지 않는다(여러 기관이 robots.txt로 첨부 경로를 막고 있음).
    """
    soup = BeautifulSoup(html, "lxml")
    attachments: list[str] = []
    for a in soup.find_all("a"):
        attr = _link_attr(a)
        name = _clean(a.get_text(" "))
        if not (_ATTACH_RE.search(attr) or _FILE_NAME_RE.search(name)):
            continue
        m = _FILE_NAME_RE.search(name)
        if not m:  # '바로보기', '다운로드' 같은 버튼 → 바로 앞의 파일명 텍스트 조각을 찾는다
            prev = a.find_previous(string=lambda s: bool(s) and len(s) < 250 and bool(_FILE_NAME_RE.search(s)))
            m = _FILE_NAME_RE.search(_clean(prev)) if prev else None
        if m:
            fname = m.group(0).strip(" -[]")
            if fname not in attachments:
                attachments.append(fname)
    for t in soup.find_all(_DROP_TAGS):
        t.decompose()
    # 표 형식 항목(공고번호, 입찰 마감일시 등)은 위치와 관계없이 '항목: 값'으로 따로 모은다
    fields: list[str] = []
    for th in soup.find_all(["th", "dt"]):
        label = _clean(th.get_text(" "))
        sib = th.find_next_sibling(["td", "dd"])
        if label and sib is not None and len(label) <= 20:
            val = _clean(sib.get_text(" "))
            if val and len(val) <= 200:
                fields.append(f"{label}: {val}")
    candidates = soup.select(
        "[class*=view], [class*=View], [class*=cont], [class*=board], [class*=bbs], [id*=content], article, td")
    # 제목 일부를 포함하고 200자 이상인 영역 중 가장 작은 것(=본문 영역). 없으면 가장 긴 영역.
    key = _clean(title)[:12]
    with_title: list[tuple[int, Tag]] = []
    largest: tuple[int, Tag | None] = (0, None)
    for c in candidates:
        txt = _clean(c.get_text(" "))
        n = len(txt)
        if n > largest[0]:
            largest = (n, c)
        if key and key in txt and n >= 200:
            with_title.append((n, c))
    if with_title:
        # 첨부 목록만 있는 작은 영역이 뽑히지 않도록, 제목을 포함한 영역 중 15,000자 이하에서 가장 큰 것
        sized = [x for x in with_title if x[0] <= 15000] or with_title
        root = max(sized, key=lambda x: x[0])[1]
    else:
        root = largest[1] if largest[1] is not None else (soup.body or soup)
    lines: list[str] = []
    for x in root.get_text("\n").split("\n"):
        x = _clean(x)
        if not x:
            continue
        if x in _NAV_LINES and len(lines) > 3:
            break  # 이전글/다음글 제목이 분류를 오염시키지 않도록 여기서 자른다
        lines.append(x)
    seen = set(lines)
    head = [f for f in fields if f not in seen]
    text = "\n".join(head + lines)
    if not attachments:
        for line in lines:
            m = _FILE_NAME_RE.search(line)
            if m and len(line) < 200:
                fname = m.group(0).strip(" -[]")
                if fname not in attachments:
                    attachments.append(fname)
    return text[:30000], attachments
