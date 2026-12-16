"""Expected dividends from provider dividend dates.

Announced ex-dates are used as given. Payments seen in the last twelve months are assumed to
repeat a year later unless an announcement already covers them; those are marked estimated.
"""

from datetime import date, timedelta
from decimal import Decimal

ZERO = Decimal(0)
HORIZON = timedelta(days=365)
MATCH_WINDOW = 25


def _decimal(value) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except ArithmeticError:
        return None


def forecast(holdings: list[dict], cache: dict, today: date, status: str) -> dict:
    """Upcoming payments per holding in the base currency.

    cache maps (ticker, exchange) to a list of {"ex_date", "amount", "currency"} rows.
    """
    if status != "available":
        return {"status": status, "upcoming": [], "monthly": [], "annual": None, "yield": None, "next": None}
    upcoming = []
    total_value = ZERO
    for holding in holdings:
        value, price, quantity = (_decimal(holding.get(name)) for name in ("value", "price", "quantity"))
        if value is not None:
            total_value += value
        rows = cache.get((holding["ticker"], holding["exchange"]))
        if not rows or not value or not price or not quantity:
            continue
        to_base = value / (price * quantity)
        announced = [row for row in rows if today <= row["ex_date"] <= today + HORIZON]
        recent = [row for row in rows if today - HORIZON < row["ex_date"] <= today]
        entries = [(row["ex_date"], row["amount"], False) for row in announced]
        for row in recent:
            expected = row["ex_date"] + HORIZON
            if expected <= today or any(abs((day - expected).days) <= MATCH_WINDOW for day, _, _ in entries):
                continue
            entries.append((expected, row["amount"], True))
        for ex_date, per_share, estimated in entries:
            upcoming.append({
                "ticker": holding["ticker"], "exchange": holding["exchange"], "name": holding.get("name") or "",
                "ex_date": ex_date, "per_share": per_share, "currency": holding["currency"],
                "quantity": quantity, "amount": per_share * quantity * to_base, "estimated": estimated,
            })
    upcoming.sort(key=lambda row: (row["ex_date"], row["ticker"]))
    monthly: dict[str, Decimal] = {}
    for row in upcoming:
        month = row["ex_date"].isoformat()[:7]
        monthly[month] = monthly.get(month, ZERO) + row["amount"]
    annual = sum((row["amount"] for row in upcoming), ZERO)
    return {
        "status": status, "upcoming": upcoming,
        "monthly": [{"month": month, "amount": amount} for month, amount in sorted(monthly.items())],
        "annual": annual, "yield": annual / total_value if total_value else None,
        "next": upcoming[0] if upcoming else None,
    }


def demo_rows(transactions: list[dict], holdings: list[dict], today: date) -> dict:
    """Per-share dividend history for the fictional demo, derived from its own ledger."""
    quantities = {(row["ticker"], row["exchange"]): _decimal(row["quantity"]) for row in holdings}
    cache: dict = {}
    for tx in transactions:
        key = tx.get("ticker"), tx.get("exchange")
        quantity = quantities.get(key)
        amount = _decimal(tx.get("amount"))
        if tx.get("type") != "dividend" or not quantity or not amount:
            continue
        day = date.fromisoformat(str(tx["date"])[:10])
        if day > today - HORIZON:
            cache.setdefault(key, []).append({"ex_date": day, "amount": amount / quantity, "currency": tx.get("currency")})
    return cache
