"""Account names and the paths derived from them."""

import pytest

from multi_email_mcp import server
from multi_email_mcp.shared import config


def test_use_derives_paths_from_the_account_name():
    config.use("dad-gmail")
    assert config.ACCOUNT == "dad-gmail"
    assert config.TOKEN.endswith("/multi-email-mcp/tokens/dad-gmail.json")
    assert config.ATTACHMENTS.endswith("/multi-email-mcp/dad-gmail/attachments")
    assert "multi-email-mcp dad-gmail auth" in config.REAUTH


def test_thunderbird_prefix_picks_the_provider_and_the_server_name():
    config.use("dad")
    assert (config.PROVIDER, config.SERVER) == ("gmail", "gmail-dad")
    config.use("thunderbird:yahoo-dad")
    assert (config.PROVIDER, config.SERVER) == ("thunderbird", "yahoo-dad")
    assert config.ACCOUNT == "yahoo-dad"
    assert config.BRIDGE.endswith("/multi-email-mcp/thunderbird/yahoo-dad.json")
    assert "multi-email-mcp thunderbird:yahoo-dad auth" in config.REAUTH


@pytest.mark.parametrize(
    "name",
    ["", "../x", "Dad", "a b", "a/b", "a.json", "yahoo:dad", "thunderbird:"],
)
def test_use_rejects_names_unsafe_in_a_path(name):
    with pytest.raises(ValueError):
        config.use(name)


@pytest.mark.parametrize(
    "argv", [[], ["../x"], ["monash", "bogus"], ["monash", "auth", "extra"]]
)
def test_main_exits_with_usage_on_bad_arguments(monkeypatch, argv):
    monkeypatch.setattr("sys.argv", ["multi-email-mcp", *argv])
    with pytest.raises(SystemExit) as stop:
        server.main()
    assert stop.value.code == config.USAGE


def test_files_may_be_sent_from_the_download_folder_by_default(monkeypatch):
    monkeypatch.delenv("MULTI_EMAIL_MCP_ATTACH_DIRS", raising=False)
    config.use("dad-gmail")
    assert config.ATTACH_DIRS == [config.ATTACHMENTS]


def test_attach_folders_from_the_environment_add_to_the_default(monkeypatch):
    monkeypatch.setenv(
        "MULTI_EMAIL_MCP_ATTACH_DIRS", "/srv/out:~/Documents/tax"
    )
    config.use("dad-gmail")
    download, out, tax = config.ATTACH_DIRS
    assert download == config.ATTACHMENTS and out == "/srv/out"
    assert tax.endswith("/Documents/tax") and "~" not in tax


def test_allowed_resolves_links_and_dots_before_checking(outbox, tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("x")
    (outbox / "link").symlink_to(secret)
    inside = outbox / "rates.pdf"
    assert config.allowed(str(inside)) == str(inside)
    assert config.allowed(str(outbox)) == str(outbox)
    assert config.allowed(str(outbox / "new" / "file.pdf")) is not None
    for path in (secret, outbox / "link", outbox / ".." / "secret"):
        assert config.allowed(str(path)) is None
    assert config.allowed(str(outbox) + "-other/file") is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), ("true", True), ("YES", True), ("on", True)]
    + [("", False), ("0", False), ("false", False), ("no", False)],
)
def test_read_only_follows_the_environment(monkeypatch, value, expected):
    monkeypatch.setenv("MULTI_EMAIL_MCP_READ_ONLY", value)
    config.use("dad-gmail")
    assert config.READ_ONLY is expected


def test_read_only_is_off_when_unset(monkeypatch):
    monkeypatch.delenv("MULTI_EMAIL_MCP_READ_ONLY", raising=False)
    config.use("dad-gmail")
    assert config.READ_ONLY is False
