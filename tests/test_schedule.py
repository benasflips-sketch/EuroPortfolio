from datetime import UTC, date, datetime, timedelta

from backend.app import schedule
from backend.app.schedule import Planner

NVDA = ("NVDA", "XNGS", "USD")
SAP = ("SAP", "XETR", "EUR")
USD = ("USD", "", None)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def test_trading_hours_follow_each_exchange_and_daylight_saving():
    planner = Planner()
    # Wednesday 2026-12-09: New York is UTC-5, Frankfurt UTC+1.
    assert not planner.is_open(NVDA, at("2026-12-09T14:29"))
    assert planner.is_open(NVDA, at("2026-12-09T14:30"))
    assert not planner.is_open(NVDA, at("2026-12-09T21:00"))
    assert planner.is_open(SAP, at("2026-12-09T08:00"))
    assert not planner.is_open(SAP, at("2026-12-09T16:30"))
    # In July New York is UTC-4, so the session opens an hour earlier in UTC.
    assert planner.is_open(NVDA, at("2026-07-08T13:30"))
    # Weekends are closed; FX trades from Sunday evening in New York until Friday evening.
    assert not planner.is_open(NVDA, at("2026-12-12T15:00"))
    assert not planner.is_open(USD, at("2026-12-12T12:00"))
    assert not planner.is_open(USD, at("2026-12-13T21:59"))
    assert planner.is_open(USD, at("2026-12-13T22:00"))
    assert not planner.is_open(USD, at("2026-12-11T22:00"))


def test_interval_spreads_the_daily_allowance_over_open_sessions():
    planner = Planner()
    stocks = [(f"S{index}", "XNAS", "USD") for index in range(6)]
    now = at("2026-12-09T14:30")
    planner.spend(116, now)
    # Six US stocks over a 6.5-hour session with two FX pairs: about four minutes.
    interval = planner.stock_interval([*stocks, USD, ("GBP", "", None)], now)
    assert 200 <= interval <= 260
    # A small book is refreshed as often as the per-minute limit allows.
    assert planner.stock_interval([NVDA, USD], now) == schedule.MIN_INTERVAL
    planner.exhaust(now)
    assert planner.stock_interval(stocks, now) == schedule.MAX_INTERVAL
    assert planner.credits_left(now) == 0
    assert planner.credits_left(at("2026-12-10T00:00")) == schedule.DAILY_CREDITS


def test_due_targets_skip_closed_markets_after_recording_the_close():
    planner = Planner()
    targets = [NVDA, SAP, USD]
    morning = at("2026-12-09T09:00")  # Xetra open, Nasdaq closed, FX open.
    assert planner.due(targets, morning) == targets
    for target in targets:
        planner.record(target, morning)

    assert planner.due(targets, morning + timedelta(seconds=30)) == []
    assert planner.due(targets, morning + timedelta(minutes=5)) == [SAP]
    assert planner.due(targets, morning + timedelta(minutes=15)) == [SAP, USD]

    # Nasdaq was last checked before Tuesday's close plus grace, so it was due once already;
    # after this check it stays quiet until the session opens.
    planner.record(NVDA, at("2026-12-09T09:15"))
    assert NVDA not in planner.due(targets, at("2026-12-09T14:00"))
    assert NVDA not in planner.due(targets, at("2026-12-09T14:29"))
    assert NVDA in planner.due(targets, at("2026-12-09T14:30"))

    # One more fetch after the close records the closing price, then nothing until the next session.
    planner.record(NVDA, at("2026-12-09T20:58"))
    assert NVDA not in planner.due(targets, at("2026-12-09T21:05"))
    assert NVDA in planner.due(targets, at("2026-12-09T21:10"))
    planner.record(NVDA, at("2026-12-09T21:10"))
    assert NVDA not in planner.due(targets, at("2026-12-10T03:00"))


def test_a_stale_quote_during_the_session_marks_an_exchange_holiday():
    planner = Planner()
    now = at("2026-12-25T15:30")  # Christmas: the session is listed but the exchange is closed.
    planner.record(NVDA, now, date(2026, 12, 24))
    assert not planner.is_open(NVDA, now)
    assert NVDA not in planner.due([NVDA], now + timedelta(hours=2))
    assert planner.is_open(NVDA, at("2026-12-28T15:30"))

    early = Planner()
    early.record(NVDA, at("2026-12-09T14:35"), date(2026, 12, 8))
    assert early.is_open(NVDA, at("2026-12-09T14:40"))


def test_unknown_exchanges_refresh_slowly_all_day():
    planner = Planner()
    target = ("ABC", "XXXX", "EUR")
    now = at("2026-12-09T12:00")
    planner.record(target, now)
    assert planner.due([target], now + timedelta(minutes=29)) == []
    assert planner.due([target], now + timedelta(minutes=30)) == [target]
