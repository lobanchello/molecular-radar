"""Pure queue policy tests; no credentials, Postgres or Redis required."""

from datetime import UTC, datetime

import pytest

from radar.queue.retry import parse_retry_after, retry_delay


@pytest.mark.parametrize(("attempt", "expected"), [(1, 5), (2, 10), (3, 20), (10, 120)])
def test_backoff_cap(attempt, expected):
    assert retry_delay(attempt, 5, 120, rng=lambda low, high: high) == expected


def test_jitter_bounds():
    assert retry_delay(1, 5, 120, rng=lambda low, high: low) == 0
    for _ in range(50):
        assert 0 <= retry_delay(3, 5, 120) <= 20


def test_retry_after_not_capped():
    assert retry_delay(1, 5, 120, 180, rng=lambda a, b: b) == 180


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("15", 15),
        ("0", 0),
        ("-1", 0),
        ("NaN", None),
        ("Infinity", None),
        ("invalid", None),
        (None, None),
    ],
)
def test_parse_retry_after(value, expected):
    assert parse_retry_after(value) == expected


def test_http_date_retry_after():
    assert (
        parse_retry_after(
            "Tue, 01 Dec 2026 12:00:30 GMT", datetime(2026, 12, 1, 12, tzinfo=UTC)
        )
        == 30
    )


@pytest.mark.parametrize("args", [(0, 5, 120), (1, 0, 120), (1, 5, 3)])
def test_invalid_policy(args):
    with pytest.raises(ValueError):
        retry_delay(*args)
