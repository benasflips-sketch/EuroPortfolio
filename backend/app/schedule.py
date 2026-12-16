"""Decide which quotes are worth a provider credit right now.

The free Twelve Data plan allows 800 credits a day and one credit buys one quote or one
exchange rate. Instead of refreshing everything on a fixed timer, spend credits on listings
whose exchange is trading, fetch each closed listing once after its close, refresh FX less
often, and pace the rest so the daily allowance lasts until it resets at midnight UTC.
Exchange holidays are not listed: a listing that returns an old quote during its session is
treated as closed for the rest of that day.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from math import ceil
from zoneinfo import ZoneInfo

from .providers import TwelveDataProvider

Target = tuple[str, str, str | None]

DAILY_CREDITS = 800
MIN_INTERVAL = 60
MAX_INTERVAL = 30 * 60
FX_INTERVAL = 15 * 60
UNKNOWN_INTERVAL = 30 * 60
CLOSE_GRACE = timedelta(minutes=10)
HOLIDAY_GRACE = timedelta(minutes=30)


@dataclass(frozen=True)
class Session:
    zone: ZoneInfo
    opens: time
    closes: time


def _session(zone: str, opens: str, closes: str) -> Session:
    return Session(ZoneInfo(zone), time.fromisoformat(opens), time.fromisoformat(closes))


_US = _session("America/New_York", "09:30", "16:00")
_EURONEXT = _session("Europe/Paris", "09:00", "17:30")
SESSIONS: dict[str, Session] = {
    **dict.fromkeys(("XNAS", "XNGS", "XNMS", "XNCM", "XNYS", "ARCX", "XASE", "BATS"), _US),
    "XTSE": _session("America/Toronto", "09:30", "16:00"),
    "XETR": _session("Europe/Berlin", "09:00", "17:30"),
    "XFRA": _session("Europe/Berlin", "08:00", "22:00"),
    "XLON": _session("Europe/London", "08:00", "16:30"),
    **dict.fromkeys(("XAMS", "XPAR", "XBRU", "XLIS"), _EURONEXT),
    "XDUB": _session("Europe/Dublin", "08:00", "16:30"),
    "XMIL": _session("Europe/Rome", "09:00", "17:30"),
    "XMAD": _session("Europe/Madrid", "09:00", "17:30"),
    "XSWX": _session("Europe/Zurich", "09:00", "17:30"),
    "XWBO": _session("Europe/Vienna", "09:00", "17:30"),
    "XSTO": _session("Europe/Stockholm", "09:00", "17:30"),
    "XCSE": _session("Europe/Copenhagen", "09:00", "17:00"),
    "XHEL": _session("Europe/Helsinki", "10:00", "18:30"),
    "XOSL": _session("Europe/Oslo", "09:00", "16:20"),
    "XTKS": _session("Asia/Tokyo", "09:00", "15:30"),
    "XASX": _session("Australia/Sydney", "10:00", "16:00"),
}
# Spot FX trades around the clock from Sunday 17:00 to Friday 17:00 in New York.
_FX_ZONE = ZoneInfo("America/New_York")
_FX_CUTOFF = time(17)


def _sessions_around(session: Session, now: datetime) -> list[tuple[datetime, datetime]]:
    """Weekday sessions from the day before to the day after the exchange's local date."""
    local = now.astimezone(session.zone).date()
    days = (local + timedelta(days=offset) for offset in (-3, -2, -1, 0, 1))
    return [
        (datetime.combine(day, session.opens, session.zone), datetime.combine(day, session.closes, session.zone))
        for day in days if day.weekday() < 5
    ]


def _fx_open(now: datetime) -> bool:
    local = now.astimezone(_FX_ZONE)
    day, clock = local.weekday(), local.time()
    return not (day == 5 or (day == 4 and clock >= _FX_CUTOFF) or (day == 6 and clock < _FX_CUTOFF))


def _fx_last_close(now: datetime) -> datetime:
    local = now.astimezone(_FX_ZONE)
    friday = local.date() - timedelta(days=(local.weekday() - 4) % 7)
    close = datetime.combine(friday, _FX_CUTOFF, _FX_ZONE)
    return close if close <= now else close - timedelta(days=7)


def _end_of_credit_day(now: datetime) -> datetime:
    return datetime.combine(now.astimezone(UTC).date() + timedelta(days=1), time(), UTC)


def _overlap(start: datetime, end: datetime, now: datetime, limit: datetime) -> float:
    return max(0.0, (min(end, limit) - max(start, now)).total_seconds())


class Planner:
    """Tracks what was fetched when, and how many credits today's refreshes have used."""

    def __init__(self, daily_credits: int = DAILY_CREDITS):
        self.daily_credits = daily_credits
        self.fetched: dict[Target, datetime] = {}
        self.quiet: dict[Target, date] = {}
        self.credit_day: date | None = None
        self.used = 0

    def reset(self) -> None:
        self.fetched.clear()
        self.quiet.clear()

    def _roll(self, now: datetime) -> None:
        day = now.astimezone(UTC).date()
        if self.credit_day != day:
            self.credit_day, self.used = day, 0

    def spend(self, credits: int, now: datetime) -> None:
        self._roll(now)
        self.used += credits

    def exhaust(self, now: datetime) -> None:
        self._roll(now)
        self.used = max(self.used, self.daily_credits)

    def credits_left(self, now: datetime) -> int:
        self._roll(now)
        return max(0, self.daily_credits - self.used)

    @staticmethod
    def session(target: Target) -> Session | None:
        _, exchange, _ = target
        return SESSIONS.get(TwelveDataProvider.mic(exchange) or "") if exchange else None

    def is_open(self, target: Target, now: datetime) -> bool:
        if not target[1]:
            return _fx_open(now)
        session = self.session(target)
        if session is None:
            return True
        if self.quiet.get(target) == now.astimezone(session.zone).date():
            return False
        return any(opens <= now < closes for opens, closes in _sessions_around(session, now))

    def _last_close(self, target: Target, now: datetime) -> datetime | None:
        if not target[1]:
            return _fx_last_close(now)
        session = self.session(target)
        if session is None:
            return None
        closes = [close for _, close in _sessions_around(session, now) if close <= now]
        return max(closes, default=None)

    def stock_interval(self, targets: list[Target], now: datetime) -> int:
        """Seconds between quotes of a trading listing that keeps today's credits in budget."""
        limit = _end_of_credit_day(now)
        demand = 0.0
        reserve = 0
        for target in targets:
            if not target[1]:
                if _fx_open(now):
                    reserve += ceil((limit - now).total_seconds() / FX_INTERVAL) + 1
                continue
            session = self.session(target)
            if session is None:
                reserve += ceil((limit - now).total_seconds() / UNKNOWN_INTERVAL)
                continue
            if self.quiet.get(target) == now.astimezone(session.zone).date():
                continue
            for opens, closes in _sessions_around(session, now):
                seconds = _overlap(opens, closes, now, limit)
                if seconds:
                    demand += seconds
                    reserve += 1  # the fetch after the close
        available = self.credits_left(now) - reserve
        if demand == 0:
            return MIN_INTERVAL
        if available <= 0:
            return MAX_INTERVAL
        return max(MIN_INTERVAL, min(MAX_INTERVAL, ceil(demand / available)))

    def due(self, targets: list[Target], now: datetime) -> list[Target]:
        """Targets that need a fresh observation, the stalest first."""
        interval = self.stock_interval(targets, now)
        due = []
        for target in targets:
            last = self.fetched.get(target)
            if last is None:
                due.append(target)
            elif self.is_open(target, now):
                every = FX_INTERVAL if not target[1] else UNKNOWN_INTERVAL if self.session(target) is None else interval
                if (now - last).total_seconds() >= every:
                    due.append(target)
            else:
                # Once a market closes, fetch one more time to record the closing price.
                close = self._last_close(target, now)
                if close is not None and last < close + CLOSE_GRACE <= now:
                    due.append(target)
        epoch = datetime.min.replace(tzinfo=UTC)
        return sorted(due, key=lambda target: self.fetched.get(target, epoch))

    def record(self, target: Target, now: datetime, observed: date | None = None) -> None:
        """Note a fetch. A stale quote during the session means the exchange is closed today."""
        self.fetched[target] = now
        session = self.session(target) if target[1] else None
        if session is None or observed is None:
            return
        local_day = now.astimezone(session.zone).date()
        opens = datetime.combine(local_day, session.opens, session.zone)
        if observed < local_day and self.is_open(target, now) and now >= opens + HOLIDAY_GRACE:
            self.quiet[target] = local_day


VENUE_NAMES: dict[str, tuple[str, str]] = {
    "XNAS": ("Nasdaq", "New York"), "XNYS": ("NYSE", "New York"), "ARCX": ("NYSE Arca", "New York"),
    "XASE": ("NYSE American", "New York"), "BATS": ("Cboe", "Chicago"), "XTSE": ("TSX", "Toronto"),
    "XETR": ("Xetra", "Frankfurt"), "XFRA": ("Börse Frankfurt", "Frankfurt"), "XLON": ("LSE", "London"),
    "XAMS": ("Euronext", "Amsterdam"), "XPAR": ("Euronext", "Paris"), "XBRU": ("Euronext", "Brussels"),
    "XLIS": ("Euronext", "Lisbon"), "XDUB": ("Euronext", "Dublin"), "XMIL": ("Borsa Italiana", "Milan"),
    "XMAD": ("BME", "Madrid"), "XSWX": ("SIX", "Zurich"), "XWBO": ("Wiener Börse", "Vienna"),
    "XSTO": ("Nasdaq", "Stockholm"), "XCSE": ("Nasdaq", "Copenhagen"), "XHEL": ("Nasdaq", "Helsinki"),
    "XOSL": ("Oslo Børs", "Oslo"), "XTKS": ("Tokyo SE", "Tokyo"), "XASX": ("ASX", "Sydney"),
}


def market_sessions(exchanges, now: datetime | None = None) -> list[dict]:
    """Opening state of each venue the portfolio holds, for the overview's Markets card.

    Holidays are not known in advance, so a venue can show as open on a public holiday.
    """
    now = now or datetime.now(UTC)
    venues = []
    for exchange in exchanges:
        venue = TwelveDataProvider.venue(exchange or "")
        if venue and venue not in venues and venue in SESSIONS:
            venues.append(venue)
    result = []
    for venue in venues:
        session = SESSIONS[venue]
        windows = _sessions_around(session, now)
        current = next(((opens, closes) for opens, closes in windows if opens <= now < closes), None)
        upcoming = None
        if current is None:
            local = now.astimezone(session.zone).date()
            for offset in range(8):
                day = local + timedelta(days=offset)
                if day.weekday() >= 5:
                    continue
                opens = datetime.combine(day, session.opens, session.zone)
                if opens > now:
                    upcoming = opens, datetime.combine(day, session.closes, session.zone)
                    break
        opens, closes = current or upcoming
        name, city = VENUE_NAMES.get(venue, (venue, ""))
        length = (closes - opens).total_seconds()
        result.append({
            "mic": venue, "name": name, "city": city, "open": current is not None,
            "opens_at": opens.astimezone(UTC).isoformat(), "closes_at": closes.astimezone(UTC).isoformat(),
            "progress": round(min(1, max(0, (now - opens).total_seconds() / length)), 4) if current else 0,
        })
    return sorted(result, key=lambda row: (not row["open"], row["name"], row["city"]))
