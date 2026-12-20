"""개발팀 장애 알림 (md/monitoring.md 4장, SB-0109). 실제로 보내지 않고 '보내려 한 내용'만 본다. DB를 쓰지 않는다."""

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app import alerts
from app.config import settings
from app.errors import install_error_handlers

WEBHOOK = "https://discord.example/api/webhooks/test"


class Sent(list):
    clock: dict


@pytest.fixture
def sent(monkeypatch):
    """알림을 켜고, 전송을 목록에 쌓는 가짜로 바꾼다. 시계는 손으로 움직인다."""
    box = Sent()
    clock = {"t": 1000.0}
    monkeypatch.setattr(settings, "alert_enabled", True)
    monkeypatch.setattr(settings, "alert_discord_webhook_url", WEBHOOK)
    monkeypatch.setattr(settings, "alert_min_interval_seconds", 3600)
    a = alerts.alerter
    monkeypatch.setattr(a, "transport", lambda url, text, timeout: box.append(text))
    monkeypatch.setattr(a, "runner", lambda work: work())
    monkeypatch.setattr(a, "clock", lambda: clock["t"])
    a.reset()
    box.clock = clock
    yield box
    a.reset()


def test_disabled_by_default_sends_nothing(monkeypatch):
    box = []
    monkeypatch.setattr(alerts.alerter, "transport", lambda *args: box.append(args))
    monkeypatch.setattr(alerts.alerter, "runner", lambda work: work())
    alerts.alerter.reset()
    assert settings.alert_enabled is False  # 시험은 항상 꺼진 상태에서 시작한다 (conftest)
    alerts.server_started()
    alerts.job_failed("outbox 전송", RuntimeError("x"))
    assert box == []


def test_enabled_without_webhook_sends_nothing(sent, monkeypatch):
    monkeypatch.setattr(settings, "alert_discord_webhook_url", None)
    alerts.job_failed("회차 보충", RuntimeError("x"))
    assert sent == []


def test_same_error_is_sent_once_per_interval_with_count(sent):
    for _ in range(5):
        alerts.job_failed("회차 보충", RuntimeError("boom"))
    assert len(sent) == 1 and "회차 보충" in sent[0] and "RuntimeError" in sent[0]

    sent.clock["t"] += 3599
    alerts.job_failed("회차 보충", RuntimeError("boom"))
    assert len(sent) == 1

    sent.clock["t"] += 2
    alerts.job_failed("회차 보충", RuntimeError("boom"))
    assert len(sent) == 2 and "같은 오류 5번 더" in sent[1]


def test_new_error_kind_is_sent_immediately(sent):
    alerts.job_failed("회차 보충", RuntimeError("a"))
    alerts.job_failed("회차 보충", ValueError("b"))
    alerts.job_failed("오래된 기록 정리", RuntimeError("c"))
    assert len(sent) == 3


def test_start_and_stop_are_sent_on_change_only(sent):
    alerts.server_started()
    alerts.server_started()
    alerts.server_stopping()
    assert len(sent) == 2
    assert "서버 시작" in sent[0] and "서버 정상 종료" in sent[1]


def test_fr_in_16_db_down_once_then_recovery(sent):
    exc = OperationalError("SELECT 1", {}, Exception("connection refused"))
    alerts.job_succeeded("outbox 전송")  # 처음부터 정상이면 회복 알림 없음
    for _ in range(3):
        alerts.job_failed("outbox 전송", exc)
    alerts.job_succeeded("outbox 전송")
    alerts.job_succeeded("outbox 전송")
    assert len(sent) == 2
    assert "DB 연결 끊김" in sent[0] and "DB 연결 회복" in sent[1]


def test_transport_failure_does_not_raise(sent, monkeypatch):
    def broken(url, text, timeout):
        raise OSError("network down")

    monkeypatch.setattr(alerts.alerter, "transport", broken)
    alerts.job_failed("회차 보충", RuntimeError("x"))  # 예외가 밖으로 나오지 않아야 한다


def test_fr_in_17_unhandled_500_sends_route_template_without_query_or_values(sent):
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/trips/{trip_id}")
    def broken(trip_id: str):
        raise KeyError("secret-value")

    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/trips/T-123?token=abc&student=kim")
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert len(sent) == 1
    text = sent[0]
    assert "GET /trips/{trip_id}" in text and "KeyError" in text
    for leaked in ("T-123", "token", "abc", "kim", "secret-value"):
        assert leaked not in text


def test_app_errors_are_not_alerted(sent):
    from app.errors import AppError

    app = FastAPI()
    install_error_handlers(app)

    @app.get("/x")
    def x():
        raise AppError(404, "RESOURCE_NOT_FOUND", "없음")

    assert TestClient(app).get("/x").status_code == 404
    assert sent == []


def test_background_loop_reports_failure_and_recovery(sent, monkeypatch):
    from app.realtime import server

    calls = {"n": 0}

    async def work():
        calls["n"] += 1
        if calls["n"] <= 2:
            raise OperationalError("SELECT 1", {}, Exception("down"))
        if calls["n"] >= 4:
            raise asyncio.CancelledError

    async def run():
        with pytest.raises(asyncio.CancelledError):
            await server._loop("outbox 전송", 0, work)

    asyncio.run(run())
    assert [("끊김" in t, "회복" in t) for t in sent] == [(True, False), (False, True)]


def test_discord_message_shape(monkeypatch):
    captured = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(request, timeout):
        captured["url"], captured["timeout"] = request.full_url, timeout
        captured["body"], captured["ua"] = request.data.decode("utf-8"), request.get_header("User-agent")
        return Resp()

    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake_urlopen)
    alerts._post_discord(WEBHOOK, "가" * 3000, 3.0)
    import json

    body = json.loads(captured["body"])
    assert captured["url"] == WEBHOOK and captured["timeout"] == 3.0
    assert len(body["content"]) == alerts.DISCORD_LIMIT and captured["ua"].startswith("ShuttleBus")


def test_outbox_backlog_alert_once_and_recovery(sent, db):
    from datetime import datetime, timedelta, timezone

    from app.models.realtime import OutboxEvent
    from app.realtime.server import check_outbox_backlog

    now = datetime(2026, 12, 20, 3, 0, tzinfo=timezone.utc)
    before = check_outbox_backlog(db, now)[0]
    fresh = OutboxEvent(event="e", room="r", payload={}, created_at=now - timedelta(seconds=5), attempts=0)
    old = OutboxEvent(event="e", room="r", payload={}, created_at=now - timedelta(seconds=300), attempts=3)
    db.add_all([fresh, old])
    db.flush()
    stuck, oldest = check_outbox_backlog(db, now)
    assert stuck == before + 1 and oldest >= 300  # 방금 쌓인 것은 적체가 아니다

    alerts.outbox_backlog(stuck, oldest)
    alerts.outbox_backlog(stuck, oldest)
    old.sent_at = now
    db.flush()
    if before == 0:
        alerts.outbox_backlog(*check_outbox_backlog(db, now))
    else:  # 시드에 오래된 미전송 항목이 있으면 해소를 직접 만든다
        alerts.outbox_backlog(0, None)
    assert len(sent) == 2 and "outbox 적체" in sent[0] and "적체 해소" in sent[1]


def test_blank_env_values_mean_unset(monkeypatch):
    """.env.example을 그대로 복사해 빈 칸을 남겨도 기동한다 (2026-12-20 전에는 숫자·참거짓 빈 값에서 실패)."""
    from app.config import Settings

    for name in ("ALERT_ENABLED", "ACCESS_TOKEN_TTL_SECONDS", "ALERT_DISCORD_WEBHOOK_URL", "CORS_ORIGINS"):
        monkeypatch.setenv(name, "")
    s = Settings(_env_file=None)
    assert s.alert_enabled is False and s.access_token_ttl_seconds == 86400
    assert s.alert_discord_webhook_url is None and s.cors_origins == []
