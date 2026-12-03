"""Parley gateway settings (agent/llm.py).  Owner: B.  No network calls."""
import pytest

from src.gpa.agent.llm import LLMNotConfigured, llm_configured, parley_client, parley_settings

PARLEY = "https://parley.api.mit.edu"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("PARLEY_API_KEY", "PARLEY_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


def test_not_configured_without_base_url(monkeypatch):
    # A key alone must never fall back to the SDK default (api.anthropic.com).
    monkeypatch.setenv("PARLEY_API_KEY", "sk-parley-v1-test")
    assert not llm_configured()
    with pytest.raises(LLMNotConfigured):
        parley_client()


def test_not_configured_without_key(monkeypatch):
    monkeypatch.setenv("PARLEY_BASE_URL", PARLEY)
    assert not llm_configured()


@pytest.mark.parametrize("bad", ["https://api.anthropic.com", "http://parley.api.mit.edu", "parley.api.mit.edu"])
def test_rejects_non_parley_or_insecure_url(monkeypatch, bad):
    monkeypatch.setenv("PARLEY_API_KEY", "sk-parley-v1-test")
    monkeypatch.setenv("PARLEY_BASE_URL", bad)
    with pytest.raises(LLMNotConfigured):
        parley_settings()


@pytest.mark.parametrize("given", [PARLEY, PARLEY + "/", PARLEY + "/v1", PARLEY + "/v1/"])
def test_client_points_at_parley(monkeypatch, given):
    monkeypatch.setenv("PARLEY_API_KEY", "sk-parley-v1-test")
    monkeypatch.setenv("PARLEY_BASE_URL", given)
    client = parley_client()
    assert str(client.base_url).rstrip("/") == PARLEY
    assert client.api_key == "sk-parley-v1-test"


def test_old_anthropic_variable_is_ignored(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-parley-v1-test")
    assert not llm_configured()
