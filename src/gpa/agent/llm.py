from __future__ import annotations
import os
import time
from datetime import date
from anthropic import Anthropic
from src.gpa import config

_session_calls = 0
_daily_calls = 0
_daily_reset_date: date | None = None


def _check_daily():
    global _daily_calls, _daily_reset_date
    today = date.today()
    if _daily_reset_date != today:
        _daily_calls = 0
        _daily_reset_date = today


class BudgetExceeded(Exception):
    pass


# ---- MIT Parley gateway ------------------------------------------------------------
# Parley speaks the Anthropic Messages API, so the anthropic SDK is used unchanged; only
# the address and key differ. There is deliberately no default base URL: without
# PARLEY_BASE_URL the client refuses to start, so a Parley key can never be sent to
# api.anthropic.com (the SDK's built-in default).

class LLMNotConfigured(RuntimeError):
    pass


def parley_settings() -> tuple[str, str]:
    """(api_key, base_url) from PARLEY_API_KEY / PARLEY_BASE_URL, validated."""
    key = os.environ.get("PARLEY_API_KEY", "").strip()
    base = os.environ.get("PARLEY_BASE_URL", "").strip().rstrip("/")
    if not key or not base:
        raise LLMNotConfigured("Set PARLEY_API_KEY and PARLEY_BASE_URL to use the LLM.")
    if not base.startswith("https://") or "anthropic.com" in base:
        raise LLMNotConfigured("PARLEY_BASE_URL must be the Parley gateway's https address.")
    # The SDK appends /v1/messages itself; accept the documented .../v1 form too.
    if base.endswith("/v1"):
        base = base[:-3]
    return key, base


def llm_configured() -> bool:
    try:
        parley_settings()
        return True
    except LLMNotConfigured:
        return False


def parley_client(**kwargs) -> Anthropic:
    key, base = parley_settings()
    return Anthropic(api_key=key, base_url=base, **kwargs)


def get_session_calls() -> int:
    return _session_calls


def get_daily_calls() -> int:
    _check_daily()
    return _daily_calls


def reset_session():
    global _session_calls
    _session_calls = 0


class LLMClient:
    def __init__(self, client: Anthropic | None = None):
        self._client = client or parley_client()

    def create(self, system: str, messages: list[dict], tools: list[dict] | None = None, max_tokens: int = 1024):
        global _session_calls, _daily_calls
        _check_daily()

        if _session_calls >= config.MAX_LLM_CALLS_PER_SESSION:
            raise BudgetExceeded("Session LLM call limit reached")
        if _daily_calls >= config.DAILY_LLM_CALL_CAP:
            raise BudgetExceeded("Daily LLM call limit reached")

        kwargs: dict = dict(
            model=config.ANTHROPIC_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
        )
        if tools:
            kwargs["tools"] = tools

        resp = self._client.messages.create(**kwargs)
        _session_calls += 1
        _daily_calls += 1
        return resp
