# CI — PR마다 자동 검증

- 분야: 인프라
- 작업: SB-0113

작성일: 2026-12-20. CLAUDE.md 4장 '검증'에 적힌 명령을 GitHub Actions(`.github/workflows/ci.yml`)가 PR마다 돌린다. **새 규칙을 만들지 않고 이미 하던 검증만 옮겼다.** 검증 규칙의 정본은 계속 CLAUDE.md 4장이다.

## 요청과 완료 기준

TeamProjectBase 템플릿을 ShuttleBus에 모의 적용한 PR #1(2026-12-11, 병합하지 않음)에서 다섯 작업이 모두 통과한 구성을 그대로 `develop`에 넣는다. 완료 기준: `develop`으로 가는 PR에서 다섯 작업이 돌고 초록이다.

## 1. 작업 구성

| 작업 | 무엇을 | CLAUDE.md 4장의 어느 줄 |
|---|---|---|
| 서버 시험 | PostgreSQL 컨테이너를 띄우고 `python -m pytest` (마이그레이션 왕복 `test_p0_schema` 포함) | 서버, 마이그레이션 |
| 스키마 SQL + ERD | `alembic upgrade head --sql`(DB 없이) → Mermaid ERD(`erd.svg`) + 세로형 배치 ERD(`erd-layout.svg`). 결과물 `erd`로 내려받는다 | 없음 — 보고서·구조 확인용 결과물. 실패하면 마이그레이션 SQL이 깨진 것 |
| 화면 | `npm ci` → `typecheck` → `lint` → `test` | 화면 |
| 관리판 | `work.py check` + 관리판 시험 | 관리판 |
| 비밀 키 | gitleaks(커밋 기록 전체) + 커밋된 `.env` 검사 | `00` 비밀값 규칙, CLAUDE.md 5장 |

- 실행 조건: 모든 PR, `main`·`develop`에 push.
- 권한: `GITHUB_TOKEN`은 읽기만(`contents: read`). 공개 저장소라 검사 작업이 저장소를 바꿀 수 없게 했다 (2026-12-20 리뷰).
- 서비스 감시(`uptime.yml`)는 별개다 — [서비스 감시와 알림](monitoring.md).

## 2. 한계

| 한계 | 내용 |
|---|---|
| 문서 검사 | CLAUDE.md 4장 '문서: 링크·FR ID 중복/공백·장 참조 검사'는 스크립트가 없어 넣지 못했다. 손으로 하는 검사로 남는다 |
| 화면 | `web/`은 참고 구현이다(CLAUDE.md 7장). 화면 작업이 실패해도 원인은 대개 API 타입(`web/lib/api.ts`)이다 |
| 필수 검사 | Branch protection에서 이 작업들을 필수로 걸지는 사용자가 정한다 |
| 로컬 우선 | CI는 확인을 한 번 더 할 뿐이다. 카드 완료 근거(CLAUDE.md 8장)는 여전히 실제로 돌린 검증이다 |

## 진행 기록

- 2026-12-11: 모의 적용 PR #1 — 다섯 작업 모두 통과(초안, 병합하지 않음).
- 2026-12-20: 감시(SB-0109) 병합 뒤 같은 구성을 `develop` 위로 옮김. 머리 주석만 바꿨다.

## 검증과 남은 사항

- 로컬에서 각 작업의 명령을 그대로 돌림 (2026-12-20): 서버 pytest 242개 통과, 스키마 SQL → ERD 표 32·관계 59·경고 0, 세로형 ERD 3476×3497, 화면 typecheck·lint 통과·시험 6개 통과, 관리판 check PASS·시험 통과, 커밋된 `.env` 없음, actionlint 통과.
- gitleaks는 이 환경에 Docker가 없어 돌리지 못했다 — PR의 CI 결과로 확인한다.
- PR #1(`chore/ci-trial`)은 이 문서가 병합되면 닫는다.
