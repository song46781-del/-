"""상태·유형·경로 정의. DB에는 영문 키를 저장하고 화면에만 한글 라벨을 쓴다."""
from __future__ import annotations

from enum import Enum


class Status(str, Enum):
    RECEIVED = "received"          # 접수
    SYSTEM_ENTRY = "system_entry"  # 전산 입력 대기
    HANDOFF = "handoff"            # 메신저·담당 부서 전달 대기
    ASSIGNEE = "assignee"          # 담당자 처리 대기
    EXTERNAL = "external"          # 고객·외부 회신 대기
    DONE = "done"                  # 완료
    CANCELLED = "cancelled"        # 취소


STATUS_LABELS: dict[str, str] = {
    Status.RECEIVED: "접수",
    Status.SYSTEM_ENTRY: "전산 입력 대기",
    Status.HANDOFF: "전달 대기",
    Status.ASSIGNEE: "담당자 처리 대기",
    Status.EXTERNAL: "외부 회신 대기",
    Status.DONE: "완료",
    Status.CANCELLED: "취소",
}

STATUS_ORDER = [
    Status.RECEIVED, Status.SYSTEM_ENTRY, Status.HANDOFF,
    Status.ASSIGNEE, Status.EXTERNAL, Status.DONE, Status.CANCELLED,
]

#: 화면에서 사라지면 안 되는 상태
OPEN_STATUSES = tuple(
    s.value for s in (Status.RECEIVED, Status.SYSTEM_ENTRY, Status.HANDOFF,
                      Status.ASSIGNEE, Status.EXTERNAL)
)
CLOSED_STATUSES = (Status.DONE.value, Status.CANCELLED.value)


class Source(str, Enum):
    PHONE = "phone"
    MESSENGER = "messenger"
    VERBAL = "verbal"
    EMAIL = "email"
    RECURRING = "recurring"
    OTHER = "other"


SOURCE_LABELS: dict[str, str] = {
    Source.PHONE: "전화",
    Source.MESSENGER: "메신저",
    Source.VERBAL: "구두",
    Source.EMAIL: "이메일",
    Source.RECURRING: "정기업무",
    Source.OTHER: "기타",
}


class SyncState(str, Enum):
    NONE = "none"        # 연동 미사용
    PENDING = "pending"  # 전송 대기
    SYNCED = "synced"
    FAILED = "failed"


SYNC_LABELS: dict[str, str] = {
    SyncState.NONE: "연동 안 함",
    SyncState.PENDING: "동기화 대기",
    SyncState.SYNCED: "동기화됨",
    SyncState.FAILED: "동기화 실패",
}


class Freq(str, Enum):
    WEEKLY = "weekly"                        # 매주 특정 요일
    MONTHLY_DAY = "monthly_day"              # 매월 특정 일
    MONTH_END = "month_end"                  # 매월 말일
    QUARTER_FIRST_BD = "quarter_first_bd"    # 분기 첫 영업일
    QUARTER_LAST_BD = "quarter_last_bd"      # 분기 마지막 영업일
    YEARLY = "yearly"                        # 매년 특정 날짜


FREQ_LABELS: dict[str, str] = {
    Freq.WEEKLY: "매주 특정 요일",
    Freq.MONTHLY_DAY: "매월 특정 일",
    Freq.MONTH_END: "매월 말일",
    Freq.QUARTER_FIRST_BD: "분기 첫 영업일",
    Freq.QUARTER_LAST_BD: "분기 마지막 영업일",
    Freq.YEARLY: "매년 특정 날짜",
}

#: 분기 첫/마지막 영업일은 정의 자체가 영업일 기준이라 공휴일 정책을 덧대지 않는다.
BUSINESS_DAY_FREQS = (Freq.QUARTER_FIRST_BD.value, Freq.QUARTER_LAST_BD.value)

HOLIDAY_POLICY_LABELS: dict[str, str] = {
    "prev": "직전 영업일로 이동",
    "next": "다음 영업일로 이동",
    "keep": "그대로 유지",
}

WEEKDAY_LABELS = ["월", "화", "수", "목", "금", "토", "일"]


class Bucket:
    """메인 목록 정렬 그룹. 숫자가 작을수록 위로 온다."""

    OVERDUE = 0     # 기한 초과
    URGENT = 1      # 긴급
    TODAY = 2       # 오늘 마감
    TOMORROW = 3    # 내일 마감
    WAITING = 4     # 회신·처리 대기
    SCHEDULED = 5   # 일반 예정
    CLOSED = 9      # 완료·취소


BUCKET_LABELS: dict[int, str] = {
    Bucket.OVERDUE: "기한 초과",
    Bucket.URGENT: "긴급",
    Bucket.TODAY: "오늘 마감",
    Bucket.TOMORROW: "내일 마감",
    Bucket.WAITING: "회신·처리 대기",
    Bucket.SCHEDULED: "예정",
    Bucket.CLOSED: "완료·취소",
}


class Color:
    """색상 토큰 키. 실제 색값은 ui/style.py 에서 결정한다."""

    RED = "red"        # 기한 초과 / 긴급 미처리
    ORANGE = "orange"  # 오늘 마감
    YELLOW = "yellow"  # 담당자 회신·처리 대기
    BLUE = "blue"      # 전산 입력 대기
    GRAY = "gray"      # 완료
    NEUTRAL = "neutral"


#: 색만으로 구분하지 않도록 항상 아이콘·텍스트를 함께 쓴다.
COLOR_MARKS: dict[str, tuple[str, str]] = {
    Color.RED: ("🔴", "기한 초과"),
    Color.ORANGE: ("🟠", "오늘 마감"),
    Color.YELLOW: ("🟡", "처리 대기"),
    Color.BLUE: ("🔵", "전산 입력"),
    Color.GRAY: ("⚪", "완료"),
    Color.NEUTRAL: ("⚫", "예정"),
}
