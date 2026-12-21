from datetime import datetime

import pytest

from munshi.clock import ET, is_open
from munshi.commands import HELP, Command, parse


def test_all_documented_examples_round_trip():
    for entry in HELP:
        assert str(parse(entry.lower())) == entry
    assert parse("  brk-b   gp ") == Command("GP", "BRK-B")
    assert parse("cn", "TSLA") == Command("CN", "TSLA")
    assert parse("bt", "IBM") == Command("BT", "IBM")
    assert parse("BT SPY SMA 5 10") == Command("BT", "SPY", 5, 10)


@pytest.mark.parametrize(
    "line",
    [
        "",
        "NVDA",
        "NVDA ?",
        "echo && GP",
        "A/B DES",
        "BT NVDA EMA 10 20",
        "BT SPY SMA 50 50",
        "BT SPY SMA 0 10",
        "BT NVDA SMA 20 1001",
        "ECO x",
    ],
)
def test_bad_inputs(line):
    with pytest.raises(ValueError):
        parse(line)


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        ("2025-03-10 09:29", False),
        ("2025-03-10 09:30", True),
        ("2025-03-10 16:00", False),
        ("2025-11-27 11:00", False),
        ("2025-11-28 12:59", True),
        ("2025-11-28 13:00", False),
        ("2025-11-29 12:00", False),
    ],
)
def test_exchange_hours(day, expected):
    assert is_open(datetime.fromisoformat(day).replace(tzinfo=ET)) == expected
