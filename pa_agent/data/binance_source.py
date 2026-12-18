"""Binance USDT-M futures K-line data source (public REST, no API key).

本机实验补丁：tvdatafeed 上游仓库已下架、yfinance 常被限流，这里直接用币安公共
合约接口（fapi.binance.com），无需 API Key，只读行情。

Symbol 使用币安原始写法，如 BTCUSDT / ETHUSDT。1m/5m/15m/1h/4h/1d 均原生支持。
"""
from __future__ import annotations

import logging
import time

from pa_agent.data.base import (
    DataSource,
    DataSourceTransientError,
    KlineBar,
    normalize_kline_bar,
)

logger = logging.getLogger(__name__)

DEFAULT_BASE = "https://fapi.binance.com"
_TF_MAP: dict[str, str] = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "1h": "1h",
    "4h": "4h",
    "1d": "1d",
}
_DEFAULT_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
    "DOGEUSDT", "ADAUSDT", "LINKUSDT", "AVAXUSDT", "ZECUSDT",
]


class BinanceSource(DataSource):
    """K-line data from Binance USDⓈ-M public REST endpoints."""

    def __init__(self, base_url: str = DEFAULT_BASE) -> None:
        self._base = base_url.rstrip("/")
        self._symbol = ""
        self._timeframe = ""
        self._connected = False
        self._client = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def connect(self) -> None:
        import httpx

        self._client = httpx.Client(
            timeout=httpx.Timeout(10.0, connect=5.0),
            headers={"User-Agent": "pa-agent-local/1.0"},
        )
        self._connected = True
        logger.info("BinanceSource connected: %s", self._base)

    def disconnect(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                logger.debug("close binance client failed", exc_info=True)
        self._client = None
        self._connected = False
        logger.info("BinanceSource disconnected")

    # ── Discovery ─────────────────────────────────────────────────────────────

    def list_symbols(self) -> list[str]:
        try:
            data = self._get("/fapi/v1/exchangeInfo")
            symbols = [
                item["symbol"]
                for item in data.get("symbols", [])
                if item.get("status") == "TRADING"
                and item.get("quoteAsset") == "USDT"
                and item.get("contractType") == "PERPETUAL"
            ]
            if symbols:
                return sorted(symbols)
        except Exception as exc:  # noqa: BLE001
            logger.warning("binance exchangeInfo failed, using defaults: %s", exc)
        return list(_DEFAULT_SYMBOLS)

    def supported_timeframes(self) -> list[str]:
        return list(_TF_MAP)

    # ── Subscription ──────────────────────────────────────────────────────────

    def subscribe(self, symbol: str, timeframe: str) -> None:
        if timeframe not in _TF_MAP:
            raise ValueError(
                f"Unsupported timeframe: {timeframe!r}. Use one of {list(_TF_MAP)}"
            )
        self._symbol = (symbol or "").strip().upper()
        self._timeframe = timeframe
        logger.info("BinanceSource subscribed: %s %s", self._symbol, self._timeframe)

    def unsubscribe(self) -> None:
        self._symbol = ""
        self._timeframe = ""
        logger.info("BinanceSource unsubscribed")

    # ── Data fetch ────────────────────────────────────────────────────────────

    def latest_snapshot(self, n: int) -> list[KlineBar]:
        """Return *n* bars newest-first; bars[0] is the forming (unclosed) bar."""
        if not self._connected:
            raise DataSourceTransientError("Not connected — call connect() first")
        if not self._symbol or not self._timeframe:
            raise DataSourceTransientError("Not subscribed — call subscribe() first")

        limit = max(2, min(n + 1, 1500))
        rows = self._get(
            "/fapi/v1/klines",
            params={
                "symbol": self._symbol,
                "interval": _TF_MAP[self._timeframe],
                "limit": limit,
            },
        )
        if not isinstance(rows, list) or not rows:
            raise DataSourceTransientError(
                f"Binance returned no data for {self._symbol} {self._timeframe}"
            )

        now_ms = int(time.time() * 1000)
        bars: list[KlineBar] = []
        for row in reversed(rows):
            ts_open = int(row[0])
            close_time = int(row[6])
            bars.append(
                normalize_kline_bar(
                    KlineBar(
                        seq=0,
                        ts_open=ts_open,
                        open=float(row[1]),
                        high=float(row[2]),
                        low=float(row[3]),
                        close=float(row[4]),
                        volume=float(row[5]),
                        amount=float(row[7]),
                        closed=close_time < now_ms,
                    )
                )
            )
        return bars[:n]

    # ── Internals ─────────────────────────────────────────────────────────────

    def _get(self, path: str, params: dict | None = None):
        if self._client is None:
            raise DataSourceTransientError("Not connected — call connect() first")
        try:
            resp = self._client.get(self._base + path, params=params)
        except Exception as exc:  # noqa: BLE001
            raise DataSourceTransientError(f"Binance request failed: {exc}") from exc
        if resp.status_code in (418, 429):
            raise DataSourceTransientError("Binance rate limited (418/429), slow down")
        if resp.status_code >= 400:
            raise DataSourceTransientError(
                f"Binance HTTP {resp.status_code}: {resp.text[:200]}"
            )
        return resp.json()
