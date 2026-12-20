"""개발팀용 장애 알림 (md/monitoring.md 4장, SB-0109).

서버가 **살아 있는데 고장난 것**을 디스코드 팀 대화방의 장애 알림 봇으로 바로 알린다.
서버가 통째로 죽은 것은 여기서 보낼 수 없으므로 `.github/workflows/uptime.yml`이 바깥에서 잡는다.

규칙
- 꺼져 있으면(`alert_enabled` 거짓 또는 웹훅 없음) 아무것도 하지 않는다. 로컬 개발 기본값이다.
- 요청을 막지 않는다. 전송은 별도 스레드에서 하고, 실패는 로그만 남긴다.
- 내용은 종류·시각·경로 틀·오류 종류만. 요청 본문, 쿼리, 토큰, 학생 정보, 좌표는 넣지 않는다.
- 오류(`error`)는 처음 보는 종류만 바로 보내고, 같은 종류 반복은 `alert_min_interval_seconds` 안에
  다시 보내지 않는다. 다음 알림에 "그동안 N번 더"를 붙인다.
- 상태(`state`: 시작·종료, DB 끊김·회복)는 값이 바뀔 때만 보낸다.

`13` 2장의 "외부 알림"(운영자 업무 알림)과는 다른 것이다.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

from app.config import settings
from app.timeutil import to_seoul

log = logging.getLogger("app.alerts")

DISCORD_LIMIT = 1900  # 디스코드 메시지 한도 2000자보다 조금 작게


def _post_discord(url: str, text: str, timeout: float) -> None:
    body = json.dumps({"content": text[:DISCORD_LIMIT]}, ensure_ascii=False).encode("utf-8")
    # 기본 urllib User-Agent는 디스코드 앞단에서 거절될 수 있어 이름을 붙인다
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "ShuttleBus-alert/1.0"},
    )
    with urllib.request.urlopen(request, timeout=timeout):
        pass


class Alerter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_sent: dict[str, float] = {}
        self._suppressed: dict[str, int] = {}
        self._states: dict[str, str] = {}
        self._executor: ThreadPoolExecutor | None = None
        # 시험에서 바꿔 끼운다: 실제 전송, 실행 방식, 시계
        self.transport: Callable[[str, str, float], None] = _post_discord
        self.runner: Callable[[Callable[[], None]], None] = self._submit
        self.clock: Callable[[], float] = time.monotonic

    # ── 설정 ──────────────────────────────────────────
    @staticmethod
    def enabled() -> bool:
        return bool(settings.alert_enabled and settings.alert_discord_webhook_url)

    def reset(self) -> None:
        with self._lock:
            self._last_sent.clear()
            self._suppressed.clear()
            self._states.clear()

    # ── 보내기 ────────────────────────────────────────
    def error(self, key: str, text: str) -> bool:
        """오류 알림. 같은 key는 간격 안에 한 번만 보낸다. 보냈으면 True."""
        if not self.enabled():
            return False
        now = self.clock()
        with self._lock:
            last = self._last_sent.get(key)
            if last is not None and now - last < settings.alert_min_interval_seconds:
                self._suppressed[key] = self._suppressed.get(key, 0) + 1
                return False
            extra = self._suppressed.pop(key, 0)
            self._last_sent[key] = now
        if extra:
            text += f"\n(이전 알림 뒤 같은 오류 {extra}번 더)"
        self._send("🔴 " + text)
        return True

    def state(self, key: str, value: str, text: str, icon: str = "ℹ️") -> bool:
        """상태 알림. key의 값이 바뀔 때만 보낸다. 보냈으면 True."""
        if not self.enabled():
            return False
        with self._lock:
            if self._states.get(key) == value:
                return False
            self._states[key] = value
        self._send(f"{icon} {text}")
        return True

    def recover(self, key: str, value: str, text: str, icon: str = "🟢") -> bool:
        """앞서 다른 상태였을 때만 회복을 알린다 (처음부터 정상이면 조용히 기록만)."""
        if not self.enabled():
            return False
        with self._lock:
            previous = self._states.get(key)
            self._states[key] = value
        if previous is None or previous == value:
            return False
        self._send(f"{icon} {text}")
        return True

    def _send(self, text: str) -> None:
        stamp = to_seoul(datetime.now(timezone.utc)).strftime("%m/%d %H:%M:%S")
        message = f"**ShuttleBus** [{settings.app_env}] {stamp}\n{text}"
        url, timeout = settings.alert_discord_webhook_url, settings.alert_timeout_seconds

        def work() -> None:
            try:
                self.transport(url, message, timeout)
            except Exception as exc:  # 알림 실패가 서비스를 멈추게 하지 않는다
                log.warning("장애 알림 전송 실패: %s", type(exc).__name__)

        self.runner(work)

    def _submit(self, work: Callable[[], None]) -> None:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="alert")
        self._executor.submit(work)

    def flush(self, timeout: float = 5.0) -> None:
        """종료 직전 남은 알림을 기다린다 (종료 알림이 프로세스와 함께 사라지지 않게)."""
        executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=False)


alerter = Alerter()


# ── 호출하는 곳에서 쓰는 이름들 ──────────────────────────
def is_dependency_error(exc: BaseException) -> str | None:
    """DB·Redis 연결 장애면 대상 이름, 아니면 None. 외부 장애와 코드 오류를 구분한다 (`14` 5장 Liveness)."""
    try:
        from sqlalchemy.exc import DBAPIError, OperationalError

        if isinstance(exc, OperationalError) or (isinstance(exc, DBAPIError) and exc.connection_invalidated):
            return "DB"
    except ImportError:  # pragma: no cover
        pass
    names = {cls.__name__ for cls in type(exc).__mro__}
    module = type(exc).__module__
    if module.startswith("redis") and names & {"ConnectionError", "TimeoutError"}:
        return "Redis"
    return None


def server_started() -> None:
    alerter.state("server", "up", "서버 시작", icon="🟢")


def server_stopping() -> None:
    alerter.state("server", "down", "서버 정상 종료", icon="⚪")
    alerter.flush()


def unhandled_error(method: str, route: str, exc: BaseException) -> None:
    target = is_dependency_error(exc)
    if target:
        dependency_down(target, f"{method} {route}")
        return
    alerter.error(f"http:{method} {route}:{type(exc).__name__}",
                  f"처리하지 못한 오류 (500)\n`{method} {route}` — {type(exc).__name__}")


def job_failed(job: str, exc: BaseException) -> None:
    target = is_dependency_error(exc)
    if target:
        dependency_down(target, f"작업 '{job}'")
        return
    alerter.error(f"job:{job}:{type(exc).__name__}", f"주기 작업 실패: {job} — {type(exc).__name__}")


def job_succeeded(job: str) -> None:
    # 연결이 다시 붙었는지는 그 연결을 쓰는 주기 작업이 성공했을 때 안다.
    # 주기 작업은 모두 DB를 쓰고, Redis(Socket.IO 전달 통로)는 outbox 전송만 쓴다
    alerter.recover("dependency:DB", "up", "DB 연결 회복")
    if job == "outbox 전송":
        alerter.recover("dependency:Redis", "up", "Redis 연결 회복")


def outbox_backlog(stuck: int, oldest_seconds: float | None) -> None:
    """outbox 적체 (`14` 5·7장). 전송 실패는 항목별로 잡혀 주기 작업 실패로 올라오지 않으므로 따로 본다."""
    if stuck:
        alerter.state("outbox", "stuck", f"outbox 적체: {stuck}건이 {int(oldest_seconds or 0)}초 넘게 전송되지 않음", icon="🔴")
    else:
        alerter.recover("outbox", "ok", "outbox 적체 해소")


def dependency_down(target: str, where: str) -> None:
    alerter.state(f"dependency:{target}", "down", f"{target} 연결 끊김 ({where}에서 감지)", icon="🔴")
