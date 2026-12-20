"""Account names and the paths derived from them."""

import pytest

from multi_email_mcp import config, server


def test_use_derives_paths_from_the_account_name():
    config.use("dad-gmail")
    assert config.ACCOUNT == "dad-gmail"
    assert config.TOKEN.endswith("/multi-email-mcp/tokens/dad-gmail.json")
    assert config.ATTACHMENTS.endswith("/multi-email-mcp/dad-gmail/attachments")
    assert "multi-email-mcp dad-gmail auth" in config.REAUTH


@pytest.mark.parametrize("name", ["", "../x", "Dad", "a b", "a/b", "a.json"])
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
