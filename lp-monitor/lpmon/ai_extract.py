"""(선택) Claude API로 공고 본문에서 마감·설명회·규모·자격요건을 JSON으로 추출한다.

- ANTHROPIC_API_KEY(또는 ANTHROPIC_AUTH_TOKEN)가 없으면 꺼진다. 키는 코드·DB에 저장하지 않는다.
- 새로 수집된 '공고·설명회·정정·확인 필요' 글에만 쓰고, 하루 호출 수 상한(LPMON_AI_DAILY_LIMIT)을 둔다.
- 본문에 없는 값은 null로 받는다(추정 금지). 규칙 추출값이 있으면 그것을 우선하고, 빈 칸만 채운다.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from .classify import ASSET_RULES
from .config import settings

log = logging.getLogger(__name__)

ASSET_TAGS = [t for t, _ in ASSET_RULES]


def _nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_gp_selection": {"type": "boolean"},
        "deadline": _nullable({"type": "string"}),
        "deadline_quote": _nullable({"type": "string"}),
        "event_at": _nullable({"type": "string"}),
        "event_apply_deadline": _nullable({"type": "string"}),
        "event_quote": _nullable({"type": "string"}),
        "scale_text": _nullable({"type": "string"}),
        "slots_text": _nullable({"type": "string"}),
        "requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"item": {"type": "string"}, "quote": {"type": "string"}},
                "required": ["item", "quote"],
                "additionalProperties": False,
            },
        },
        "min_aum_eok": _nullable({"type": "number"}),
        "asset_tags": {"type": "array", "items": {"type": "string", "enum": ASSET_TAGS}},
        "details_in_attachment_only": {"type": "boolean"},
    },
    "required": ["is_gp_selection", "deadline", "deadline_quote", "event_at", "event_apply_deadline", "event_quote",
                 "scale_text", "slots_text", "requirements", "min_aum_eok", "asset_tags", "details_in_attachment_only"],
    "additionalProperties": False,
}

SYSTEM = (
    "너는 연기금·공제회 등 기관투자자(LP)가 게시한 위탁운용사 선정·출자사업 공고문에서 정보를 뽑는 도구다. "
    "본문에 명시된 내용만 추출하고, 없거나 첨부파일에만 있는 값은 null(목록은 빈 배열)로 둔다. 추정하지 않는다. "
    "날짜는 'YYYY-MM-DD HH:MM'(시각이 없으면 'YYYY-MM-DD')로 쓰고, 연도가 없으면 게시일의 연도를 쓴다. "
    "deadline은 제안서·신청서 접수 마감, event_at은 설명회·간담회 일시, event_apply_deadline은 설명회 참가 신청 마감이다. "
    "각 *_quote와 requirements.quote에는 근거가 된 본문 문장을 그대로 옮긴다. "
    "min_aum_eok는 지원 자격의 최소 운용자산(AUM)·약정총액 요건을 억원 단위 숫자로(여러 리그면 가장 낮은 값). "
    "is_gp_selection은 운용사(GP)를 선정·모집하는 공고이면 true, 자문사·수탁사·용역 선정이면 false."
)


def available() -> bool:
    if not settings.ai_enabled:
        return False
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


_client = None


def _get_client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic()
    return _client


def extract(title: str, posted_date: str | None, body: str, attachments: list[str]) -> tuple[dict | None, str]:
    """(결과, 상태) — 상태: ok / refused / truncated / error:<종류>"""
    import anthropic

    user = (
        f"[게시판 제목]\n{title}\n\n[게시일]\n{posted_date or '미상'}\n\n"
        f"[첨부파일 이름]\n{chr(10).join(attachments) or '없음'}\n\n[본문]\n{body}"
    )
    try:
        resp = _get_client().beta.messages.create(
            model=settings.ai_model,
            max_tokens=8000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # 안전 분류기가 거절하면 서버가 대체 모델로 다시 처리
            system=SYSTEM,
            output_config={"effort": settings.ai_effort, "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.AuthenticationError:
        return None, "error:인증 실패(API 키 확인)"
    except anthropic.RateLimitError:
        return None, "error:요청 한도 초과"
    except anthropic.BadRequestError as e:
        log.warning("AI 요청 오류: %s", e.message)
        return None, "error:요청 형식"
    except anthropic.APIStatusError as e:
        return None, f"error:HTTP {e.status_code}"
    except anthropic.APIConnectionError:
        return None, "error:연결 실패"

    if resp.stop_reason == "refusal":
        return None, "refused"
    if resp.stop_reason == "max_tokens":
        return None, "truncated"
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if not text:
        return None, "error:빈 응답"
    try:
        return json.loads(text), "ok"
    except ValueError:
        return None, "error:JSON 해석 실패"
