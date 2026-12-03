"""Compatibility entry point: uvicorn server:app --workers 1."""
from src.gpa.api.main import app

__all__ = ["app"]
