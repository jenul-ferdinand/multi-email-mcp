import queue

import pytest

from multi_email_mcp import auth, config


@pytest.fixture(autouse=True)
def account(monkeypatch):
    """Every test runs as the account "test", with no cached sign-in."""
    config.use("test")
    monkeypatch.setattr(auth, "_creds", None)
    monkeypatch.setattr(auth, "_service", None)
    monkeypatch.setattr(auth, "_pool", queue.LifoQueue())
