"""Dades de mercat: preus, historial, notícies, fonaments i tipus de canvi.

Les implementacions reals (yfinance, ccxt, Finnhub) s'importen de manera diferida perquè els
tests puguin fer servir fakes sense xarxa.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

import httpx

log = logging.getLogger(__name__)


@dataclass
class Bar:
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class Quote:
    price: Decimal
    currency: str


@dataclass
class NewsItem:
    title: str
    summary: str
    source: str
    published_at: datetime | None
    url: str | None = None


class MarketData(Protocol):
    def history(self, symbol: str, asset_class: str, days: int = 300) -> list[Bar]: ...
    def quote(self, symbol: str, asset_class: str) -> Quote: ...
    def news(self, symbol: str, asset_class: str, limit: int = 10) -> list[NewsItem]: ...
    def fundamentals(self, symbol: str) -> dict[str, Any]: ...
    def eur_per_unit(self, currency: str) -> Decimal: ...


FUNDAMENTAL_KEYS = [
    "longName", "sector", "industry", "marketCap", "trailingPE", "forwardPE", "pegRatio",
    "priceToBook", "profitMargins", "operatingMargins", "returnOnEquity", "revenueGrowth",
    "earningsGrowth", "debtToEquity", "currentRatio", "freeCashflow", "dividendYield",
    "beta", "recommendationKey", "targetMeanPrice", "fiftyTwoWeekHigh", "fiftyTwoWeekLow",
    "totalAssets", "category", "fundFamily", "netExpenseRatio", "ytdReturn",
]


class LiveMarketData:
    """yfinance per a accions/ETF/FX, ccxt (Kraken, dades públiques) per a cripto,
    Finnhub (opcional) per a notícies."""

    def __init__(self, finnhub_api_key: str = "", crypto_exchange: str = "kraken"):
        self.finnhub_api_key = finnhub_api_key
        self._crypto_exchange_id = crypto_exchange
        self._exchange: Any = None
        self._fx_cache: dict[str, tuple[datetime, Decimal]] = {}

    # --- cripto ---
    def _ex(self) -> Any:
        if self._exchange is None:
            import ccxt

            self._exchange = getattr(ccxt, self._crypto_exchange_id)({"enableRateLimit": True})
        return self._exchange

    def history(self, symbol: str, asset_class: str, days: int = 300) -> list[Bar]:
        if asset_class == "crypto":
            since = int((datetime.now(UTC) - timedelta(days=days)).timestamp() * 1000)
            rows = self._ex().fetch_ohlcv(symbol, timeframe="1d", since=since, limit=days)
            return [
                Bar(datetime.fromtimestamp(r[0] / 1000, UTC).date(), r[1], r[2], r[3], r[4], r[5] or 0.0)
                for r in rows
            ]
        import yfinance as yf

        df = yf.Ticker(symbol).history(period=f"{max(days, 30)}d", interval="1d", auto_adjust=True)
        return [
            Bar(idx.date(), float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"]), float(r["Volume"]))
            for idx, r in df.iterrows()
        ]

    def quote(self, symbol: str, asset_class: str) -> Quote:
        if asset_class == "crypto":
            t = self._ex().fetch_ticker(symbol)
            price = t.get("last") or t.get("close")
            return Quote(Decimal(str(price)), symbol.split("/")[-1])
        import yfinance as yf

        fi = yf.Ticker(symbol).fast_info
        return Quote(Decimal(str(fi["lastPrice"])), str(fi.get("currency") or "USD").upper())

    def news(self, symbol: str, asset_class: str, limit: int = 10) -> list[NewsItem]:
        try:
            if self.finnhub_api_key and asset_class != "crypto":
                return self._finnhub_news(symbol, limit)
            return self._yahoo_news(symbol if asset_class != "crypto" else self._yahoo_crypto(symbol), limit)
        except Exception as exc:  # les notícies no són crítiques
            log.warning("No s'han pogut obtenir notícies de %s: %s", symbol, exc)
            return []

    @staticmethod
    def _yahoo_crypto(symbol: str) -> str:
        base, quote = symbol.split("/")
        return f"{base}-{quote}"

    def _finnhub_news(self, symbol: str, limit: int) -> list[NewsItem]:
        today = date.today()
        r = httpx.get(
            "https://finnhub.io/api/v1/company-news",
            params={"symbol": symbol, "from": (today - timedelta(days=10)).isoformat(), "to": today.isoformat()},
            headers={"X-Finnhub-Token": self.finnhub_api_key},
            timeout=20,
        )
        r.raise_for_status()
        return [
            NewsItem(
                title=n.get("headline", ""),
                summary=n.get("summary", ""),
                source=n.get("source", "finnhub"),
                published_at=datetime.fromtimestamp(n["datetime"], UTC) if n.get("datetime") else None,
                url=n.get("url"),
            )
            for n in r.json()[:limit]
        ]

    def _yahoo_news(self, ticker: str, limit: int) -> list[NewsItem]:
        import yfinance as yf

        out: list[NewsItem] = []
        for n in (yf.Ticker(ticker).news or [])[:limit]:
            c = n.get("content", n)
            pub = c.get("pubDate") or c.get("providerPublishTime")
            published = None
            if isinstance(pub, str):
                published = datetime.fromisoformat(pub.replace("Z", "+00:00"))
            elif isinstance(pub, (int, float)):
                published = datetime.fromtimestamp(pub, UTC)
            provider = c.get("provider") or {}
            out.append(
                NewsItem(
                    title=c.get("title", ""),
                    summary=c.get("summary", "") or c.get("description", ""),
                    source=provider.get("displayName", "yahoo") if isinstance(provider, dict) else str(provider),
                    published_at=published,
                )
            )
        return out

    def fundamentals(self, symbol: str) -> dict[str, Any]:
        import yfinance as yf

        info = yf.Ticker(symbol).info or {}
        return {k: info[k] for k in FUNDAMENTAL_KEYS if info.get(k) is not None}

    def eur_per_unit(self, currency: str) -> Decimal:
        currency = currency.upper()
        if currency == "EUR":
            return Decimal(1)
        cached = self._fx_cache.get(currency)
        now = datetime.now(UTC)
        if cached and now - cached[0] < timedelta(hours=1):
            return cached[1]
        import yfinance as yf

        # EURUSD=X = dòlars per euro
        rate = Decimal(str(yf.Ticker(f"EUR{currency}=X").fast_info["lastPrice"]))
        value = Decimal(1) / rate
        self._fx_cache[currency] = (now, value)
        return value


# --- Indicadors tècnics (sense dependències externes) ---


def _sma(values: list[float], n: int) -> float | None:
    return sum(values[-n:]) / n if len(values) >= n else None


def _ema_series(values: list[float], n: int) -> list[float]:
    if not values:
        return []
    k = 2 / (n + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def _rsi(closes: list[float], n: int = 14) -> float | None:
    if len(closes) <= n:
        return None
    gains, losses = 0.0, 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    avg_g, avg_l = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_g = (avg_g * (n - 1) + max(d, 0)) / n
        avg_l = (avg_l * (n - 1) + max(-d, 0)) / n
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return 100 - 100 / (1 + rs)


def _atr(bars: list[Bar], n: int = 14) -> float | None:
    if len(bars) <= n:
        return None
    trs = [
        max(b.high - b.low, abs(b.high - p.close), abs(b.low - p.close))
        for p, b in zip(bars[:-1], bars[1:], strict=True)
    ]
    return sum(trs[-n:]) / n


def _ret(closes: list[float], n: int) -> float | None:
    if len(closes) <= n or closes[-n - 1] == 0:
        return None
    return (closes[-1] / closes[-n - 1] - 1) * 100


def indicators(bars: list[Bar]) -> dict[str, Any]:
    closes = [b.close for b in bars]
    if not closes:
        return {}
    ema12, ema26 = _ema_series(closes, 12), _ema_series(closes, 26)
    macd = [a - b for a, b in zip(ema12, ema26, strict=True)]
    signal = _ema_series(macd, 9)
    last = closes[-1]
    window = closes[-252:]
    vols = [b.volume for b in bars]

    def r(x: float | None, nd: int = 2) -> float | None:
        return round(x, nd) if x is not None else None

    atr = _atr(bars)
    return {
        "last_close": r(last, 4),
        "last_date": bars[-1].day.isoformat(),
        "sma20": r(_sma(closes, 20), 4),
        "sma50": r(_sma(closes, 50), 4),
        "sma200": r(_sma(closes, 200), 4),
        "rsi14": r(_rsi(closes)),
        "macd": r(macd[-1], 4) if len(closes) >= 26 else None,
        "macd_signal": r(signal[-1], 4) if len(closes) >= 35 else None,
        "atr14": r(atr, 4),
        "atr14_pct": r(atr / last * 100) if atr and last else None,
        "return_5d_pct": r(_ret(closes, 5)),
        "return_20d_pct": r(_ret(closes, 20)),
        "return_60d_pct": r(_ret(closes, 60)),
        "high_52w": r(max(window), 4),
        "low_52w": r(min(window), 4),
        "dist_from_52w_high_pct": r((last / max(window) - 1) * 100),
        "avg_volume_20d": r(_sma(vols, 20), 0),
        "recent_closes": [round(c, 4) for c in closes[-15:]],
    }
