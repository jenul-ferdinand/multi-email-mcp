"""HTML to plain text, and local time."""

import pytest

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


@pytest.mark.parametrize(
    ("html", "plain"),
    [
        ("<tr><td>Due</td><td>$120</td><td>15</td></tr>", "Due $120 15"),
        ("<tr><th>Rates<th>Water<tr><td>120<td>15", "Rates Water\n120 15"),
        (
            "<table><tr><td>120</td></tr><tr><td>15</td></tr></table>Due soon",
            "120\n15\nDue soon",
        ),
        ("<h5>Rates</h5>Due soon", "Rates\nDue soon"),
        ("<p>Rates</p>\r\n<b>Due</b> soon", "Rates\nDue soon"),
        ("<ul><li>Rates<li>Water</ul>Due soon", "Rates\nWater\nDue soon"),
        ("<p>Rates<br><br>Due soon</p>", "Rates\n\nDue soon"),
    ],
)
def test_html_to_text_keeps_cells_and_blocks_apart(html, plain):
    assert text.html_to_text(html) == plain


def test_html_to_text_reads_a_page_that_leaves_its_head_open():
    page = "<head><title>Rates</title><body><p>Due soon"
    assert text.html_to_text(page) == "Due soon"


def test_local_time_is_to_the_minute_with_an_offset():
    stamp = text.local_time(1700000000000)
    assert len(stamp) == len("2023-11-15T09:13+11:00")
    assert stamp.startswith("2023-11-1")
