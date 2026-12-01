"""환경변수 기반 설정. 비밀값(API 키 등)은 코드나 DB에 저장하지 않는다."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """lp-monitor/.env 가 있으면 읽는다. 이미 설정된 환경변수가 우선."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on", "y")


def _list(name: str) -> list[str]:
    v = os.environ.get(name, "")
    return [x.strip() for x in v.split(",") if x.strip()]


@dataclass
class Settings:
    db_path: Path = field(default_factory=lambda: Path(os.environ.get("LPMON_DB", BASE_DIR / "data" / "lpmon.db")))
    # 최초 실행 시 허용 IP 목록(쉼표 구분, CIDR 가능). 이후에는 웹 설정 화면에서 관리.
    bootstrap_allowed_ips: list[str] = field(default_factory=lambda: _list("LPMON_ALLOWED_IPS"))
    # 리버스 프록시(로드밸런서) 뒤에 둘 때만 그 프록시 IP를 적는다. 여기 적힌 곳에서 온 요청만 X-Forwarded-For를 믿는다.
    trusted_proxies: list[str] = field(default_factory=lambda: _list("LPMON_TRUSTED_PROXIES"))
    # 내 PC에서 시험할 때만 1. 서버 운영 시에는 0(기본)으로 둔다.
    allow_localhost: bool = field(default_factory=lambda: _bool("LPMON_ALLOW_LOCALHOST", False))
    # 확인 시각(한국시간, 평일·공휴일 제외)
    run_times: list[str] = field(default_factory=lambda: _list("LPMON_RUN_TIMES") or ["08:30", "13:00", "15:00", "17:20"])
    scheduler_enabled: bool = field(default_factory=lambda: _bool("LPMON_SCHEDULER", True))
    user_agent: str = field(default_factory=lambda: os.environ.get("LPMON_USER_AGENT", "Mozilla/5.0 (compatible; LPNoticeMonitor/0.1; internal use)"))
    request_timeout: int = 30
    # 같은 사이트에 연속 요청할 때 최소 간격(초). robots.txt의 Crawl-delay가 더 길면 그것을 따른다.
    min_request_interval: float = 3.0
    # 새 글 상세 페이지를 한 번 실행에 게시판당 최대 몇 건까지 열지
    max_details_per_source: int = 8
    # AI 요건 추출: API 키가 있고 이 값이 켜져 있을 때만 사용
    ai_enabled: bool = field(default_factory=lambda: _bool("LPMON_AI_ENABLED", True))
    ai_model: str = field(default_factory=lambda: os.environ.get("LPMON_AI_MODEL", "claude-opus-5-5"))
    ai_effort: str = field(default_factory=lambda: os.environ.get("LPMON_AI_EFFORT", "low"))
    ai_daily_limit: int = field(default_factory=lambda: int(os.environ.get("LPMON_AI_DAILY_LIMIT", "30")))
    # PC 2대 운영: 둘 중 하나만 켜져 있어도 동작. 두 PC의 토큰은 같아야 한다.
    node_name: str = field(default_factory=lambda: os.environ.get("LPMON_NODE_NAME", "이 PC"))
    node_role: str = field(default_factory=lambda: os.environ.get("LPMON_NODE_ROLE", "primary").strip().lower())
    peer_url: str = field(default_factory=lambda: os.environ.get("LPMON_PEER_URL", "").strip().rstrip("/"))
    peer_token: str = field(default_factory=lambda: os.environ.get("LPMON_PEER_TOKEN", "").strip())
    sync_interval: int = field(default_factory=lambda: int(os.environ.get("LPMON_SYNC_INTERVAL", "180")))


settings = Settings()
