"""Sandbox-only delivery adapter. No network, no credentials.  Owner: C.

Today services/delivery.approve() handles channel == "mock" inline. TODO(C): route
mock sends through this adapter so every channel shares one interface:

    send(address: str, body: str) -> str      # returns a provider/receipt id

A mock send must be recorded as "simulated", never "delivered".
"""
import uuid


def send(address: str, body: str) -> str:
    return f"simulated-{uuid.uuid4().hex[:12]}"
