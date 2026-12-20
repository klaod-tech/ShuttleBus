from pathlib import Path
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


DEV_JWT_SECRET = "dev-only-insecure-secret-change-me"
# .env.example의 자리표시 값도 운영에서 거부한다
PLACEHOLDER_JWT_SECRETS = {DEV_JWT_SECRET, "change-me-to-a-long-random-string"}


class Settings(BaseSettings):
    # 로컬 실행(cd api)도 Compose와 같은 루트 설정을 읽는다.
    # api/.env가 있으면 로컬 재정의를 허용하고 실제 환경변수가 최우선이다.
    model_config = SettingsConfigDict(
        env_file=(Path(__file__).resolve().parents[2] / ".env", Path(__file__).resolve().parents[1] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        # .env.example을 복사해 빈 칸을 남겨도(ACCESS_TOKEN_TTL_SECONDS=) 기동하도록 빈 값은 '설정 안 함'으로 본다.
        # 2026-12-20 이전에는 빈 숫자·참거짓 값에서 기동이 실패했다
        env_ignore_empty=True,
        # 'none'이라고 쓰면 None — 시험값 대신 문서의 보수적 처리로 되돌릴 때 (SB-0112, 2026-12-20)
        env_parse_none_str="none",
    )

    # 로컬 기본값은 .tools의 휴대용 PostgreSQL. Compose에서는 DATABASE_URL로 덮어쓴다.
    database_url: str = "postgresql+psycopg://postgres@localhost:55432/shuttlebus"

    # 서명 비밀값 (01 7장, 서버 전용). 운영에서는 반드시 JWT_SECRET으로 덮어쓴다
    jwt_secret: str = DEV_JWT_SECRET
    access_token_ttl_seconds: int = 86400  # 확정 (01 5장)

    # 08 6장 — 시험값
    observation_grace_seconds: int = 2400
    # 06 3장 — 시험값
    max_skip_stops: int = 3

    # 11 3·5장 — 시험값. 14 4장이 ConfigMap으로 두는 값이라 모듈 상수가 아니라 설정이다 (2026-09-18)
    arrived_freshness_seconds: int = 180
    refresh_after_seconds: int = 30

    # 02 6·12장 — 시험값 (2026-09-15 사용자 승인). 실측 후 교체.
    # None이면 문서의 보수적 처리(검토 대기 보관)를 따른다. 환경변수에 'none'이라고 쓰면 None이고,
    # 비우면 '설정 안 함'이라 아래 시험값이다 (SB-0112, 01 7장)
    realtime_input_window_seconds: int | None = 120
    clock_skew_tolerance_seconds: float | None = 5.0
    pending_input_retention_hours: float | None = 24.0
    clock_check_valid_seconds: int | None = 6 * 3600

    # 13 10장 — 실측 후 확정. None이면 검토 대상 판정을 하지 않는다
    session_review_grace_seconds: int | None = None

    # 경로 조사 적재 시험값 (PLAN-route-data.md ②, 2026-09-22에 모듈 상수에서 이동).
    # 실측 후 07의 max_route_deviation_m 등으로 대체한다. 지구 반경 같은 물리 상수는 코드에 둔다
    survey_tolerance_m: float = 5.0
    survey_max_speed_mps: float = 40.0
    survey_max_deviation_m: float = 30.0
    survey_stop_match_radius_m: float = 150.0
    survey_dwell_speed_mps: float = 1.0
    # 검증 트랙이 경로를 만든 그 기록인지 판정하는 시각 겹침 비율. 겹침률만으로 독립 기록을 보장하지는
    # 못한다 — 출처 트랙 ID 열을 두는 편이 정확하고, 그것은 스키마 승인 사항이다 (REVIEW-2026-09-22 P2)
    survey_same_recording_overlap: float = 0.9
    # 이보다 긴 수신 공백이 있으면 경로를 만들지 않는다 — 안 지나간 길을 이어 그리지 않기 위해 (10 5장)
    survey_max_gap_seconds: float = 30.0
    # 정차로 인정할 최소 지속 시간. 신호대기 한두 점을 정거장 정차로 보지 않기 위한 하한
    survey_min_dwell_seconds: float = 10.0
    # 서로 다른 정차로 보는 거리. 이보다 멀리 떨어진 정차 후보가 둘이면 어느 방문인지 확정하지 않는다
    survey_distinct_dwell_m: float = 30.0

    # 로그인 시도 제한 (IMPROVEMENTS 한계 1, 2026-09-18). 연속 실패가 상한에 닿으면 잠금 시간 동안 거절한다
    login_max_failures: int = 5
    login_lockout_seconds: int = 900

    # 01 4장 — 요청 접수증 보존 기간 (2026-09-18 결정). 재전송 대비용이라 길게 둘 이유가 없다
    idempotency_retention_days: int = 7

    # 12 실시간 전송. REDIS_URL이 없으면 캐시 없이 DB 스냅샷을 읽고 Socket.IO는 단일 프로세스로 돈다
    redis_url: str | None = None
    realtime_workers: bool = True  # outbox 전송·상태 만료 확정 작업을 이 프로세스에서 돌릴지
    outbox_poll_seconds: float = 0.3  # NFR-01 2초 안 전달을 위한 전송 주기
    state_refresh_seconds: float = 30.0  # 시간 경과로 바뀐 상태를 확정하는 주기 (11 refresh_after_seconds와 맞춤)
    # NoDecode: 환경변수 값을 JSON으로 먼저 해석하지 않게 하고 아래 변환기로 쉼표를 나눈다
    socket_cors_origins: Annotated[list[str], NoDecode] = []  # 비우면 cors_origins를 따른다

    # 브라우저 화면의 출처. 비우면 같은 출처만 허용한다. '*'는 쓰지 않는다 (md_frontend/must_do.md S2)
    cors_origins: Annotated[list[str], NoDecode] = []

    # development / production. production이면 기동 시 비밀값을 검사한다
    app_env: str = "development"

    # 개발팀 장애 알림 (md/monitoring.md 4장, SB-0109). 웹훅 주소는 비밀값이라 .env에만 둔다.
    # 꺼져 있거나 웹훅이 없으면 보내지 않는다 — 로컬 개발 기본
    alert_discord_webhook_url: str | None = None
    alert_enabled: bool = False
    # 같은 오류 반복을 다시 알리기까지의 간격. 시험값 3600 (2026-12-20 사용자: 10분은 과함)
    alert_min_interval_seconds: float = 3600
    # 전송 제한 시간. 시험값 3초 — 알림이 늦어도 서비스는 기다리지 않는다
    alert_timeout_seconds: float = 3.0
    # 이보다 오래 안 보낸 outbox 항목이 있으면 적체로 알린다. 시험값 60초 — 정상 전달 목표(NFR-01 2초)의 30배
    alert_outbox_backlog_seconds: float = 60.0

    @field_validator("cors_origins", "socket_cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        """CORS_ORIGINS=http://localhost:3000,http://192.168.0.5:3000 처럼 쉼표로 적을 수 있게 한다."""
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    def check_production_secrets(self) -> None:
        if self.app_env == "production" and (self.jwt_secret in PLACEHOLDER_JWT_SECRETS or len(self.jwt_secret) < 32):
            raise RuntimeError("APP_ENV=production에서는 32자 이상의 JWT_SECRET을 설정해야 합니다.")


settings = Settings()
