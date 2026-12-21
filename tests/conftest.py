import pytest

from multi_email_mcp.shared import config


@pytest.fixture(autouse=True)
def account(monkeypatch):
    """Every test runs as the Gmail account "test", in full mode."""
    monkeypatch.delenv("MULTI_EMAIL_MCP_READ_ONLY", raising=False)
    monkeypatch.delenv("MULTI_EMAIL_MCP_ATTACH_DIRS", raising=False)
    config.use("test")


@pytest.fixture
def outbox(tmp_path, monkeypatch):
    """A folder the server may send files from, holding one PDF."""
    folder = tmp_path / "outbox"
    folder.mkdir()
    (folder / "rates.pdf").write_bytes(b"%PDF-1.7")
    monkeypatch.setattr(config, "ATTACH_DIRS", [str(folder)])
    return folder
