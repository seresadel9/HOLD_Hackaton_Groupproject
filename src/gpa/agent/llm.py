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
        if client is None:
            kwargs = {"api_key": os.environ.get("PARLEY_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")}
            base_url = os.environ.get("PARLEY_BASE_URL")
            if base_url:
                kwargs["base_url"] = base_url
            client = Anthropic(**kwargs)
        self._client = client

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
