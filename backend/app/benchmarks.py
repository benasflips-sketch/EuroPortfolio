"""Index trackers every portfolio is compared against on the Analytics page.

Each index is followed through a large, euro-listed ETF on Xetra, so its returns are
in euros like the portfolio's and its quotes come from the same provider.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Benchmark:
    id: str
    name: str
    ticker: str
    exchange: str
    currency: str


BENCHMARKS = (
    Benchmark("msci_world", "MSCI World", "EUNL", "XETR", "EUR"),
    Benchmark("sp500", "S&P 500", "SXR8", "XETR", "EUR"),
)
