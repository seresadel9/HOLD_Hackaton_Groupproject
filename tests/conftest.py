import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))


import pytest


@pytest.fixture(autouse=True)
def _no_demo_email(monkeypatch):
    """Demo email mode is an operator setting from .env. Tests must not inherit it (otherwise a
    developer's local DEMO_EMAIL_TO turns 'simulated' into real sends); tests that need it set it."""
    monkeypatch.delenv("DEMO_EMAIL_TO", raising=False)


import pytest


@pytest.fixture(autouse=True)
def _no_demo_email(monkeypatch):
    """Demo email mode is an operator setting from .env. Tests must not inherit it (otherwise a
    developer's local DEMO_EMAIL_TO turns 'simulated' into real sends); tests that need it set it."""
    monkeypatch.delenv("DEMO_EMAIL_TO", raising=False)
