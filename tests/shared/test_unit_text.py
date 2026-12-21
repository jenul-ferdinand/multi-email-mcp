"""HTML to plain text, and local time."""

from multi_email_mcp.shared import text


def test_html_to_text_keeps_link_targets_and_drops_scripts():
    plain = text.html_to_text(
        '<head><title>t</title></head><p>Pay <a href="https://x.test/p">here'
        "</a></p><script>track()</script><style>p{}</style>"
    )
    assert plain == "Pay here ( https://x.test/p )"


def test_html_to_text_breaks_blocks_and_collapses_space():
    plain = text.html_to_text("<div>one&nbsp; two</div><div>three</div>")
    assert plain == "one two\nthree"


def test_html_to_text_ignores_non_http_links():
    assert text.html_to_text('<a href="mailto:a@b.c">mail</a>') == "mail"


def test_local_time_is_to_the_minute_with_an_offset():
    stamp = text.local_time(1700000000000)
    assert len(stamp) == len("2023-11-15T09:13+11:00")
    assert stamp.startswith("2023-11-1")
