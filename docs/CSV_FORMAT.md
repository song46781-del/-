# CSV 형식 (내보내기 / 가져오기)

인코딩은 **UTF-8 with BOM**. 엑셀에서 바로 열어도 한글이 깨지지 않는다.

## 열 정의

| 열 이름 | 필수 | 설명 |
|---|:--:|---|
| `id` | | 로컬 업무 ID. 가져오기 때는 무시하고 새로 부여한다 |
| `title` | ✔ | 업무 제목. **이 열만 있으면 가져오기가 된다** |
| `account_ref` | | 계좌·식별번호. 5자리 이상 숫자는 가져올 때도 끝 4자리로 마스킹된다 |
| `customer_alias` | | 고객 별칭 |
| `type_key` | | 업무 유형 키 (`maturity_close`, `increase` …). 비우면 `general` |
| `type_label` | | 유형 표시 이름. 내보내기 전용(가져오기 때 참고용) |
| `status` | | `received` / `system_entry` / `handoff` / `assignee` / `external` / `done` / `cancelled` |
| `urgent` | | `1` 이면 긴급 |
| `source` | | `phone` / `messenger` / `verbal` / `email` / `recurring` / `other` |
| `memo` | | 메모 |
| `due_at` | | 처리기한 `YYYY-MM-DD HH:MM:SS` |
| `received_at` `created_at` `updated_at` `completed_at` `cancelled_at` | | 시각 기록 (내보내기 전용) |
| `steps` | | 후속 단계. 형식은 아래 참조 |

## `steps` 열 형식

```
단계명|필수여부|완료여부  를  ;  로 이어붙인다
```

예시:

```
고객 의사 확인|1|1;매도 요청 전달|1|0;전체 매도 체결 확인|1|0
```

- 필수여부 `1` = 필수, `0` = 선택
- 완료여부 `1` = 완료, `0` = 미완료
- `steps` 가 비어 있으면 **업무 유형의 템플릿이 자동 적용**된다

## 최소 예시

제목만 있는 파일도 정상 반입된다.

```csv
title
9250 만기해지 전량매도
3117 증액 입금 확인
```

## 다른 프로그램에서 옮겨올 때

`title` 열만 맞추면 되고, 아래 한글 헤더도 인식한다.

| 인식하는 한글 헤더 | 대응 열 |
|---|---|
| `업무명` | `title` |
| `계좌` | `account_ref` |

## 가져오기 동작

- 한 행이 실패해도 나머지는 계속 반입되며, 실패 사유가 요약되어 표시된다
- 가져오기 **직전에 자동 백업**(`taskmate_…_preimport.db`)이 만들어진다
- 기존 업무를 덮어쓰지 않는다. 항상 **새 업무로 추가**되므로,
  중복이 생기면 휴지통으로 옮긴 뒤 정리한다
