"""acc7 item 2: revenue and gross margin parsed from an 8-K exhibit 99.1 text. Offline, pure parsing."""

import pytest

from woden_data.sources import earnings_release as er

MNST = ("CONDENSED CONSOLIDATED STATEMENTS OF INCOME (In Thousands, Except Per Share Amounts) (Unaudited) "
        "Three-Months Ended Nine-Months Ended September 30, September 30, 2026 2025 2026 2025 "
        "Net sales 1 $ 2,563,053 $ 2,197,139 $ 7,453,817 $ 6,163,290 Cost of sales 1,162,318 972,653 3,340,099 2,714,428 "
        "Gross profit 1 1,400,735 1,224,486 4,113,718 3,448,862 "
        "Gross profit as a percentage of net sales 54.7 % 55.7 % 55.2 % 56.0 %")
AAPL = ("Net sales: Products $ 82,904 $ 73,716 Services 31,573 28,750 Total net sales (1) 114,477 102,466 478,834 416,161 "
        "(In millions, except number of shares) Company gross margin was 47.9 percent, including a favorable impact. "
        "Gross margin 54,820 49,999")


def test_mnst_table_gives_sales_and_gross_margin():
    r = er.parse("<html>" + MNST + "</html>")
    assert r["revenue"]["amount"] == 2_563_053_000 and r["revenue"]["yoyPct"] == 16.7
    assert r["grossMargin"] == {"pct": 54.7, "priorPct": 55.7, "from": "release table (stated)", "grossProfit": 1_400_735_000}
    assert r["notes"] == []


def test_footnote_mark_in_parentheses_is_not_an_amount():
    r = er.parse(AAPL)  # "(In millions" comes after the row in this snippet: units are found anywhere in the text
    assert r["revenue"]["amount"] == 114_477_000_000 and r["revenue"]["prior"] == 102_466_000_000
    assert r["grossMargin"]["pct"] == 47.9 and r["grossMargin"]["grossProfit"] == 54_820_000_000


def test_gross_margin_is_computed_when_the_release_states_no_percent():
    r = er.parse("(In millions) Net revenues $ 1,000 $ 800 Gross profit 400 300")
    assert r["grossMargin"]["pct"] == 40.0 and r["grossMargin"]["priorPct"] == 37.5 and r["grossMargin"]["computed"] is True


def test_prose_only_release_gives_rounded_revenue_and_a_note():
    r = er.parse("<p>Net sales for the third quarter increased 16.7 percent to $2.56 billion. "
                 "Gross profit as a percentage of net sales was 54.7 percent.</p>")
    assert r["revenue"]["amount"] == 2_560_000_000 and r["revenue"]["from"] == "text (rounded)"
    assert r["grossMargin"]["pct"] == 54.7 and any("rounded" in n for n in r["notes"])


def test_release_with_no_gross_profit_has_null_margin_and_a_note():
    r = er.parse("(In millions) Total revenues $ 90,000 $ 85,000 Net income 8,000 7,000")
    assert r["revenue"]["amount"] == 90_000_000_000 and r["grossMargin"] is None
    assert any("no gross" in n for n in r["notes"])


@pytest.mark.parametrize("text", ["", "<p>Dividend declared.</p>", "(In thousands) Interest income 5 6"])
def test_no_numbers_gives_none_not_a_crash(text):
    r = er.parse(text)
    assert r["revenue"] is None and r["grossMargin"] is None and r["notes"]
