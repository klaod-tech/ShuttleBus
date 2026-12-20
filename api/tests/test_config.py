from pathlib import Path

from app.config import Settings


def test_env_files_are_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    root_env = tmp_path / ".env"
    api_env = tmp_path / "api" / ".env"
    api_env.parent.mkdir()
    root_env.write_text("CORS_ORIGINS=http://localhost:3000\n", encoding="utf-8")
    monkeypatch.setitem(Settings.model_config, "env_file", (root_env, api_env))
    monkeypatch.chdir(api_env.parent)
    assert Settings().cors_origins == ["http://localhost:3000"]
    api_env.write_text("CORS_ORIGINS=http://localhost:3001\n", encoding="utf-8")
    assert Settings().cors_origins == ["http://localhost:3001"]
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3002")
    assert Settings().cors_origins == ["http://localhost:3002"]


def test_default_env_paths_point_to_repository_and_api():
    root = Path(__file__).resolve().parents[2]
    assert Settings.model_config["env_file"] == (root / ".env", root / "api" / ".env")


def test_none_word_selects_conservative_processing(monkeypatch):
    """'none'(소문자)이면 None — 시험값 대신 문서의 보수적 처리로 되돌린다 (SB-0112). 빈 값은 시험값."""
    import pytest
    from pydantic import ValidationError

    monkeypatch.setenv("REALTIME_INPUT_WINDOW_SECONDS", "none")
    monkeypatch.setenv("CLOCK_SKEW_TOLERANCE_SECONDS", "")
    s = Settings(_env_file=None)
    assert s.realtime_input_window_seconds is None
    assert s.clock_skew_tolerance_seconds == 5.0

    # None을 받지 않는 설정에 'none'을 쓰면 조용히 넘어가지 않고 기동이 실패한다
    monkeypatch.setenv("ACCESS_TOKEN_TTL_SECONDS", "none")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
