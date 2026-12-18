"""Binance USDT-M perpetual futures K-line source (public REST, no API key).

Uses the public market-data endpoints under https://fapi.binance.com:
    GET /fapi/v1/ping          connectivity check
    GET /fapi/v1/klines        OHLCV bars (newest bar = forming bar)
    GET /fapi/v1/exchangeInfo  symbol list (USDT perpetuals, TRADING)

No credentials required; read-only public endpoints.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from pa_agent.data.base import (
    DataSource,
    DataSourceTransientError,
    KlineBar,
    normalize_kline_bar,
)

logger = logging.getLogger(__name__)

FAPI_BASE_URL = "https://fapi.binance.com"
TESTNET_FAPI_BASE_URL = "https://testnet.binancefuture.com"

_SUPPORTED_TIMEFRAMES: tuple[str, ...] = (
    "1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w",
)

_PRESET_SYMBOLS: tuple[str, ...] = (
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT",
    "ADAUSDT", "LINKUSDT", "AVAXUSDT", "LTCUSDT", "SUIUSDT", "1000PEPEUSDT",
)

_SYMBOL_RE = re.compile(r"^[A-Z0-9]{3,24}$")
_SYMBOL_CACHE_TTL_S = 600.0
_REQUEST_TIMEOUT_S = 10.0


def normalize_futures_symbol(symbol: str) -> str:
    """Normalize user input to a Binance futures symbol (e.g. BTCUSDT.P → BTCUSDT)."""
    s = (symbol or "").strip().upper().replace("/", "").replace("-", "").replace("_", "")
    s = re.sub(r"(\.P|\.PERP|PERP)$", "", s)
    return re.sub(r"[^A-Z0-9]", "", s)


def _f(row: list, idx: int) -> float:
    try:
        return float(row[idx])
    except (TypeError, ValueError, IndexError):
        return 0.0


class BinanceFuturesSource(DataSource):
    """Live K-line data for Binance USDT-M perpetual futures."""

    def __init__(self, base_url: str = FAPI_BASE_URL) -> None:
        self._base_url = (base_url or FAPI_BASE_URL).rstrip("/")
        self._symbol: str = ""
        self._timeframe: str = ""
        self._connected = False
        self._symbols_cache: list[str] | None = None
        self._symbols_cache_time = 0.0

    # ── HTTP ──────────────────────────────────────────────────────────────────

    def _get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        timeout: float = _REQUEST_TIMEOUT_S,
    ) -> Any:
        import requests

        try:
            resp = requests.get(
                self._base_url + path,
                params=params,
                timeout=timeout,
                headers={"User-Agent": "PA-Agent/1.0"},
            )
        except Exception as exc:  # noqa: BLE001
            raise DataSourceTransientError(f"币安合约接口请求失败: {exc}") from exc
        if resp.status_code != 200:
            detail = ""
            try:
                payload = resp.json()
                detail = f"（{payload.get('code')}: {payload.get('msg')}）"
            except Exception:  # noqa: BLE001
                pass
            raise DataSourceTransientError(
                f"币安合约接口 HTTP {resp.status_code}{detail}"
            )
        try:
            return resp.json()
        except ValueError as exc:
            raise DataSourceTransientError("币安合约接口返回了非 JSON 数据") from exc

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def connect(self) -> None:
        try:
            self._get("/fapi/v1/ping", timeout=6)
        except DataSourceTransientError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DataSourceTransientError(f"币安合约行情连接失败: {exc}") from exc
        self._connected = True
        logger.info("BinanceFuturesSource connected")

    def disconnect(self) -> None:
        self._connected = False
        logger.info("BinanceFuturesSource disconnected")

    # ── Discovery ─────────────────────────────────────────────────────────────

    def list_symbols(self) -> list[str]:
        now = time.monotonic()
        if (
            self._symbols_cache
            and now - self._symbols_cache_time < _SYMBOL_CACHE_TTL_S
        ):
            return list(self._symbols_cache)
        try:
            payload = self._get("/fapi/v1/exchangeInfo", timeout=6)
            symbols = [
                str(item.get("symbol", "")).upper()
                for item in payload.get("symbols", [])
                if item.get("contractType") == "PERPETUAL"
                and item.get("quoteAsset") == "USDT"
                and item.get("status") == "TRADING"
            ]
        except DataSourceTransientError as exc:
            logger.debug("Binance exchangeInfo failed, using presets: %s", exc)
            symbols = []
        if symbols:
            preset_set = set(_PRESET_SYMBOLS)
            ordered = [s for s in _PRESET_SYMBOLS if s in symbols]
            ordered += sorted(s for s in symbols if s not in preset_set)
            self._symbols_cache = ordered
            self._symbols_cache_time = now
            return list(ordered)
        return list(_PRESET_SYMBOLS)

    def supported_timeframes(self) -> list[str]:
        return list(_SUPPORTED_TIMEFRAMES)

    # ── Subscription ──────────────────────────────────────────────────────────

    def subscribe(self, symbol: str, timeframe: str) -> None:
        if timeframe not in _SUPPORTED_TIMEFRAMES:
            raise ValueError(
                "币安合约支持周期: " + " / ".join(_SUPPORTED_TIMEFRAMES)
            )
        sym = normalize_futures_symbol(symbol)
        if not sym or not _SYMBOL_RE.match(sym):
            raise ValueError("币安合约品种无效，请输入如 BTCUSDT / ETHUSDT")
        self._symbol = sym
        self._timeframe = timeframe
        logger.info("BinanceFuturesSource subscribed: %s %s", sym, timeframe)

    def unsubscribe(self) -> None:
        self._symbol = ""
        self._timeframe = ""
        logger.info("BinanceFuturesSource unsubscribed")

    def is_symbol_available(self, symbol: str) -> bool:
        sym = normalize_futures_symbol(symbol)
        return bool(sym) and bool(_SYMBOL_RE.match(sym))

    # ── Snapshot ──────────────────────────────────────────────────────────────

    def latest_snapshot(self, n: int) -> list[KlineBar]:
        if not self._connected:
            raise DataSourceTransientError("币安合约未连接")
        if not self._symbol or not self._timeframe:
            raise DataSourceTransientError("币安合约未订阅品种/周期")

        limit = max(1, min(int(n), 1500))
        rows = self._get(
            "/fapi/v1/klines",
            {"symbol": self._symbol, "interval": self._timeframe, "limit": limit},
        )
        if not isinstance(rows, list) or not rows:
            raise DataSourceTransientError(f"币安合约未返回数据: {self._symbol}")

        now_ms = time.time() * 1000.0
        bars: list[KlineBar] = []
        for i, row in enumerate(reversed(rows)):
            if not isinstance(row, list) or len(row) < 7:
                continue
            open_ms = int(row[0])
            close_time_ms = int(row[6])
            bars.append(
                normalize_kline_bar(
                    KlineBar(
                        seq=i + 1,
                        ts_open=float(open_ms),
                        open=_f(row, 1),
                        high=_f(row, 2),
                        low=_f(row, 3),
                        close=_f(row, 4),
                        volume=_f(row, 5),
                        amount=_f(row, 7),
                        closed=now_ms > close_time_ms,
                    )
                )
            )
            if len(bars) >= n:
                break
        if not bars:
            raise DataSourceTransientError(f"币安合约未返回有效 K 线: {self._symbol}")
        return bars
