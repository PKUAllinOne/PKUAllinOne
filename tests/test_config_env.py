"""环境分档与启动期校验（core/config）；不连外部服务。"""

import pytest

from core import config


def test_default_env_is_dev(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    assert config.app_env() == "dev"


def test_unknown_env_is_rejected(monkeypatch):
    monkeypatch.setenv("APP_ENV", "stg")
    with pytest.raises(RuntimeError, match="APP_ENV"):
        config.app_env()


@pytest.mark.parametrize("env", ["dev", "ci"])
def test_local_envs_skip_strict_checks(monkeypatch, env):
    monkeypatch.setenv("APP_ENV", env)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://pku:pku@localhost:5432/pku_demo")
    config.assert_runtime_config()  # 不抛即通过


@pytest.mark.parametrize("env", ["staging", "production"])
def test_shared_envs_require_keys_and_own_db(monkeypatch, env):
    monkeypatch.setenv("APP_ENV", env)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://pku:pku@db:5432/pku_demo")
    with pytest.raises(RuntimeError) as caught:
        config.assert_runtime_config()
    message = str(caught.value)
    assert "DEEPSEEK_API_KEY" in message and "SILICONFLOW_API_KEY" in message
    assert "JWT_SECRET" in message
    assert "pku_demo" in message  # 共享环境不能指着开发库


def test_shared_env_passes_with_keys_and_own_db(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("SILICONFLOW_API_KEY", "k")
    monkeypatch.setenv("JWT_SECRET", "k")
    monkeypatch.setenv("DATABASE_URL", "postgresql://pku:pku@db:5432/pku_prod")
    config.assert_runtime_config()


def test_env_float_defaults_and_parses(monkeypatch):
    monkeypatch.delenv("CHAT_RATE_LIMIT", raising=False)
    assert config.env_float("CHAT_RATE_LIMIT", 20.0) == 20.0
    monkeypatch.setenv("CHAT_RATE_LIMIT", "0.2")
    assert config.env_float("CHAT_RATE_LIMIT", 20.0) == 0.2
    monkeypatch.setenv("CHAT_RATE_LIMIT", "abc")
    with pytest.raises(ValueError):
        config.env_float("CHAT_RATE_LIMIT", 20.0)
