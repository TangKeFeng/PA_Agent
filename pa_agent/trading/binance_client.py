"""Binance USDⓈ-M futures REST client (public + HMAC-SHA256 signed private APIs)."""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
import urllib.parse
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Any

logger = logging.getLogger(__name__)

LIVE_BASE_URL = "https://fapi.binance.com"
TESTNET_BASE_URL = "https://testnet.binancefuture.com"

_ORDER_TYPES_CN = ("限价单", "突破单", "市价单")

_ALGO_STATUS_MAP = {
    "NEW": "NEW",
    "TRIGGERING": "NEW",
    "TRIGGERED": "FILLED",
    "FINISHED": "FILLED",
    "FILLED": "FILLED",
    "CANCELED": "CANCELED",
    "CANCELLED": "CANCELED",
    "EXPIRED": "EXPIRED",
    "REJECTED": "REJECTED",
}


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _adapt_algo_order(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize an Algo Order API payload to the /fapi/v1/order shape."""
    if not isinstance(row, dict):
        return {}
    raw_status = str(row.get("algoStatus") or row.get("status") or "").upper()
    status = _ALGO_STATUS_MAP.get(raw_status, raw_status or "NEW")
    qty = row.get("quantity")
    if qty in (None, ""):
        qty = row.get("origQty")
    qty_s = str(qty if qty not in (None, "") else "")
    executed = row.get("actualQty")
    if _safe_float(executed) <= 0:
        executed = row.get("executedQty")
    exec_s = str(executed if executed not in (None, "") else "0")
    if status == "FILLED" and _safe_float(exec_s) <= 0 and qty_s:
        exec_s = qty_s
    close_pos = row.get("closePosition")
    return {
        "orderId": row.get("algoId") or row.get("orderId"),
        "algoId": row.get("algoId"),
        "clientOrderId": row.get("clientAlgoId") or row.get("clientOrderId") or "",
        "symbol": str(row.get("symbol") or ""),
        "side": row.get("side"),
        "positionSide": row.get("positionSide"),
        "type": row.get("orderType") or row.get("type") or "",
        "price": str(row.get("price") or "0"),
        "stopPrice": str(row.get("triggerPrice") or row.get("stopPrice") or "0"),
        "origQty": qty_s,
        "executedQty": exec_s,
        "avgPrice": str(row.get("avgFilledPrice") or row.get("avgPrice") or "0"),
        "status": status,
        "reduceOnly": bool(row.get("reduceOnly")),
        "closePosition": bool(close_pos) and str(close_pos).lower() != "false",
        "workingType": row.get("workingType"),
        "isAlgo": True,
    }


class BinanceApiError(Exception):
    """REST call to Binance failed."""

    def __init__(self, message: str, code: int | None = None, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class SymbolFilters:
    symbol: str
    tick_size: str
    step_size: str
    min_qty: float
    max_qty: float
    min_notional: float


def _dec(value: float | str | Decimal) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def round_qty_down(qty: float | Decimal, step_size: str) -> Decimal:
    step = _dec(step_size)
    if step <= 0:
        return _dec(qty)
    return ((_dec(qty) / step).to_integral_value(rounding=ROUND_DOWN) * step)


def round_price_to_tick(price: float | Decimal, tick_size: str) -> Decimal:
    tick = _dec(tick_size)
    if tick <= 0:
        return _dec(price)
    return ((_dec(price) / tick).to_integral_value(rounding=ROUND_HALF_UP) * tick)


def dec_str(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    return text if text else "0"


class BinanceFuturesClient:
    """Signed REST client for Binance USDⓈ-M futures orders."""

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        *,
        testnet: bool = False,
        timeout: float = 10.0,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._secret = (api_secret or "").strip().encode("utf-8")
        self._base = TESTNET_BASE_URL if testnet else LIVE_BASE_URL
        self._timeout = timeout
        self._time_offset_ms = 0
        self._filters: dict[str, SymbolFilters] = {}
        self._dual_side: bool | None = None

    # ── transport ─────────────────────────────────────────────────────────────

    def _now_ms(self) -> int:
        return int(time.time() * 1000) + self._time_offset_ms

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        signed: bool = False,
    ) -> Any:
        import requests

        query: dict[str, Any] = {k: v for k, v in (params or {}).items() if v is not None}
        headers = {"X-MBX-APIKEY": self._api_key}
        if signed:
            if not self._api_key or not self._secret:
                raise BinanceApiError("未配置币安 API Key / Secret")
            query["recvWindow"] = 5000
            query["timestamp"] = self._now_ms()
            qs = urllib.parse.urlencode(query, doseq=True)
            signature = hmac.new(self._secret, qs.encode("utf-8"), hashlib.sha256).hexdigest()
            url = f"{self._base}{path}?{qs}&signature={signature}"
            request_params = None
        else:
            url = f"{self._base}{path}"
            request_params = query or None
        try:
            resp = requests.request(
                method,
                url,
                params=request_params,
                headers=headers,
                timeout=self._timeout,
            )
        except Exception as exc:  # noqa: BLE001
            raise BinanceApiError(f"币安接口网络请求失败: {exc}") from exc
        if resp.status_code >= 400:
            code: int | None = None
            msg = resp.text[:300]
            try:
                payload = resp.json()
                code = payload.get("code")
                msg = payload.get("msg") or msg
            except Exception:  # noqa: BLE001
                pass
            raise BinanceApiError(
                f"币安接口错误 HTTP {resp.status_code}: {msg} (code={code})",
                code=code,
                status=resp.status_code,
            )
        try:
            return resp.json()
        except ValueError as exc:
            raise BinanceApiError("币安接口返回了非 JSON 数据") from exc

    # ── public endpoints ──────────────────────────────────────────────────────

    def ping(self) -> None:
        self._request("GET", "/fapi/v1/ping")

    def sync_time(self) -> None:
        data = self._request("GET", "/fapi/v1/time")
        if isinstance(data, dict) and "serverTime" in data:
            self._time_offset_ms = int(data["serverTime"]) - int(time.time() * 1000)

    def get_ticker_price(self, symbol: str) -> float:
        data = self._request("GET", "/fapi/v1/ticker/price", {"symbol": symbol})
        return float(data["price"])

    def get_exchange_filters(self, symbol: str) -> SymbolFilters:
        sym = symbol.upper()
        cached = self._filters.get(sym)
        if cached is not None:
            return cached
        data = self._request("GET", "/fapi/v1/exchangeInfo")
        for item in data.get("symbols", []):
            if str(item.get("symbol", "")).upper() != sym:
                continue
            tick_size = "0.01"
            step_size = "0.001"
            min_qty = 0.0
            max_qty = 1e18
            min_notional = 5.0
            for flt in item.get("filters", []):
                ftype = flt.get("filterType")
                if ftype == "PRICE_FILTER":
                    tick_size = str(flt.get("tickSize") or tick_size)
                elif ftype == "LOT_SIZE":
                    step_size = str(flt.get("stepSize") or step_size)
                    min_qty = float(flt.get("minQty") or 0.0)
                    max_qty = float(flt.get("maxQty") or 1e18)
                elif ftype == "MIN_NOTIONAL":
                    try:
                        min_notional = float(flt.get("notional") or min_notional)
                    except (TypeError, ValueError):
                        pass
            result = SymbolFilters(
                symbol=sym,
                tick_size=tick_size,
                step_size=step_size,
                min_qty=min_qty,
                max_qty=max_qty,
                min_notional=min_notional,
            )
            self._filters[sym] = result
            return result
        raise BinanceApiError(f"币安合约不存在该交易对: {sym}")

    # ── account / position endpoints (signed) ─────────────────────────────────

    def get_usdt_balance(self) -> dict[str, float]:
        """Return USDT wallet balance and available balance."""
        for path in ("/fapi/v3/balance", "/fapi/v2/balance"):
            try:
                rows = self._request("GET", path, signed=True)
            except BinanceApiError as exc:
                if exc.status in (404, 400) or exc.code in (-1121,):
                    continue
                raise
            if isinstance(rows, list):
                for item in rows:
                    if str(item.get("asset", "")).upper() == "USDT":
                        return {
                            "balance": float(item.get("balance") or 0.0),
                            "available": float(item.get("availableBalance") or 0.0),
                        }
                return {"balance": 0.0, "available": 0.0}
        raise BinanceApiError("无法读取币安合约账户余额接口")

    def get_positions(self) -> list[dict[str, Any]]:
        rows = self._request("GET", "/fapi/v2/positionRisk", signed=True)
        out: list[dict[str, Any]] = []
        for item in rows or []:
            try:
                amt = float(item.get("positionAmt") or 0.0)
            except (TypeError, ValueError):
                amt = 0.0
            if abs(amt) <= 0:
                continue
            out.append(
                {
                    "symbol": str(item.get("symbol", "")),
                    "position_amt": amt,
                    "entry_price": float(item.get("entryPrice") or 0.0),
                    "mark_price": float(item.get("markPrice") or 0.0),
                    "unrealized_pnl": float(item.get("unRealizedProfit") or 0.0),
                    "leverage": item.get("leverage"),
                    "position_side": str(item.get("positionSide") or "BOTH"),
                }
            )
        return out

    def get_open_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        params = {"symbol": symbol.upper()} if symbol else None
        regular = self._request("GET", "/fapi/v1/openOrders", params, signed=True) or []
        try:
            algo_raw = self._request("GET", "/fapi/v1/openAlgoOrders", params, signed=True) or []
        except BinanceApiError:
            algo_raw = []
        if isinstance(algo_raw, dict):
            algo_raw = algo_raw.get("orders") or algo_raw.get("rows") or []
        algo = [_adapt_algo_order(r) for r in algo_raw if isinstance(r, dict)]
        return list(regular if isinstance(regular, list) else []) + algo

    def get_order(
        self,
        symbol: str,
        *,
        order_id: int | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"symbol": symbol.upper()}
        if order_id is not None:
            params["orderId"] = order_id
        if client_order_id:
            params["origClientOrderId"] = client_order_id
        try:
            return self._request("GET", "/fapi/v1/order", params, signed=True)
        except BinanceApiError as exc:
            if exc.code not in (-2011, -2013):
                raise
            algo_params: dict[str, Any] = {"symbol": symbol.upper()}
            if order_id is not None:
                algo_params["algoId"] = str(order_id)
            if client_order_id:
                algo_params["clientAlgoId"] = client_order_id
            for attempt in range(3):
                try:
                    data = self._request("GET", "/fapi/v1/algoOrder", algo_params, signed=True)
                    return _adapt_algo_order(data if isinstance(data, dict) else {})
                except BinanceApiError as algo_exc:
                    # freshly placed algo orders can briefly return -2013 before becoming queryable
                    if algo_exc.code != -2013 or attempt == 2:
                        raise
                    time.sleep(0.3)

    def cancel_order(
        self,
        symbol: str,
        *,
        order_id: int | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"symbol": symbol.upper()}
        if order_id is not None:
            params["orderId"] = order_id
        if client_order_id:
            params["origClientOrderId"] = client_order_id
        try:
            return self._request("DELETE", "/fapi/v1/order", params, signed=True)
        except BinanceApiError as exc:
            if exc.code not in (-2011, -2013):
                raise
            algo_params: dict[str, Any] = {"symbol": symbol.upper()}
            if order_id is not None:
                algo_params["algoId"] = str(order_id)
            if client_order_id:
                algo_params["clientAlgoId"] = client_order_id
            try:
                data = self._request("DELETE", "/fapi/v1/algoOrder", algo_params, signed=True)
            except BinanceApiError:
                raise exc
            out = dict(data) if isinstance(data, dict) else {}
            out["status"] = "CANCELED"
            out["orderId"] = out.get("algoId") or order_id
            out["clientOrderId"] = out.get("clientAlgoId") or client_order_id or ""
            return out

    def cancel_all_orders(self, symbol: str) -> Any:
        sym = symbol.upper()
        result = self._request("DELETE", "/fapi/v1/allOpenOrders", {"symbol": sym}, signed=True)
        try:
            raw = self._request("GET", "/fapi/v1/openAlgoOrders", {"symbol": sym}, signed=True) or []
        except BinanceApiError:
            raw = []
        if isinstance(raw, dict):
            raw = raw.get("orders") or []
        for item in raw:
            if not isinstance(item, dict) or item.get("algoId") is None:
                continue
            try:
                self._request(
                    "DELETE", "/fapi/v1/algoOrder",
                    {"symbol": sym, "algoId": str(item.get("algoId"))}, signed=True,
                )
            except BinanceApiError as exc:
                logger.warning("cancel algo order %s failed: %s", item.get("algoId"), exc)
        return result

    def get_position_mode(self) -> bool:
        """True = hedge mode (dual side), False = one-way mode."""
        if self._dual_side is not None:
            return self._dual_side
        data = self._request("GET", "/fapi/v1/positionSide/dual", signed=True)
        self._dual_side = bool(data.get("dualSidePosition"))
        return self._dual_side

    def set_leverage(self, symbol: str, leverage: int) -> Any:
        return self._request(
            "POST",
            "/fapi/v1/leverage",
            {"symbol": symbol.upper(), "leverage": int(leverage)},
            signed=True,
        )

    def set_margin_type(self, symbol: str, margin_type: str = "ISOLATED") -> None:
        try:
            self._request(
                "POST",
                "/fapi/v1/marginType",
                {"symbol": symbol.upper(), "marginType": margin_type},
                signed=True,
            )
        except BinanceApiError as exc:
            # -4046: No need to change margin type (already the same)
            if exc.code != -4046:
                raise

    def get_today_realized_pnl(self, symbols: set[str] | None = None) -> float:
        """Sum of today's (UTC) trading income in USDT: realized PnL, funding, fees.

        Non-trading cash flows (deposits, transfers, bonuses, coupons) are excluded
        so the daily-loss breaker only counts trading results.
        When *symbols* is given, only income for those symbols is counted (so
        manual trades on other coins don't trip the strategy's breaker).
        """
        trading_types = {
            "REALIZED_PNL",
            "FUNDING_FEE",
            "COMMISSION",
            "COMMISSION_REBATE",
            "INSURANCE_CLEAR",
            "AUTO_EXCHANGE",
            "DELIVERED_SETTLE",
            "SESSION_SETTLE_PROFIT",
            "FEE_REFUND",
        }
        allowed = {str(s).upper() for s in symbols} if symbols else None
        now_s = int(time.time())
        day_start_s = now_s - (now_s % 86400)
        start_ms = day_start_s * 1000
        total = 0.0
        for _ in range(5):
            rows = self._request(
                "GET",
                "/fapi/v1/income",
                {"startTime": start_ms, "limit": 1000},
                signed=True,
            )
            if not rows:
                break
            for item in rows:
                if str(item.get("incomeType") or "").upper() not in trading_types:
                    continue
                if allowed is not None and str(item.get("symbol") or "").upper() not in allowed:
                    continue
                try:
                    total += float(item.get("income") or 0.0)
                except (TypeError, ValueError):
                    pass
            if len(rows) < 1000:
                break
            last_time = int(rows[-1].get("time") or 0)
            start_ms = max(last_time + 1, start_ms + 1)
        return total

    def get_income_history(
        self,
        *,
        start_time_ms: int | None = None,
        end_time_ms: int | None = None,
        income_type: str | None = None,
        symbol: str | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Raw income ledger entries (REALIZED_PNL / COMMISSION / FUNDING_FEE ...)."""
        params: dict[str, Any] = {"limit": max(1, min(int(limit), 1000))}
        if start_time_ms is not None:
            params["startTime"] = int(start_time_ms)
        if end_time_ms is not None:
            params["endTime"] = int(end_time_ms)
        if income_type:
            params["incomeType"] = str(income_type)
        if symbol:
            params["symbol"] = str(symbol).upper()
        rows = self._request("GET", "/fapi/v1/income", params, signed=True)
        return rows if isinstance(rows, list) else []

    def get_income_paginated(
        self,
        *,
        start_time_ms: int,
        end_time_ms: int | None = None,
        symbol: str | None = None,
        income_type: str | None = None,
        max_pages: int = 25,
    ) -> list[dict[str, Any]]:
        """Fetch all income rows in a time range (Binance returns at most 1000 oldest-first per page)."""
        out: list[dict[str, Any]] = []
        cursor = int(start_time_ms)
        for _ in range(max(1, int(max_pages))):
            rows = self.get_income_history(
                start_time_ms=cursor,
                end_time_ms=end_time_ms,
                income_type=income_type,
                symbol=symbol,
                limit=1000,
            )
            if not rows:
                break
            out.extend(rows)
            if len(rows) < 1000:
                break
            last_time = max(int(r.get("time") or 0) for r in rows)
            next_cursor = last_time + 1
            if end_time_ms is not None and next_cursor > int(end_time_ms):
                break
            if next_cursor <= cursor:
                break
            cursor = next_cursor
        return out

    def get_all_orders(
        self,
        symbol: str,
        *,
        start_time_ms: int | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """All regular orders for a symbol (includes child orders created by triggered algo orders)."""
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "limit": max(1, min(int(limit), 1000)),
        }
        if start_time_ms is not None:
            params["startTime"] = int(start_time_ms)
        rows = self._request("GET", "/fapi/v1/allOrders", params, signed=True)
        return rows if isinstance(rows, list) else []

    def get_all_orders_paginated(
        self,
        symbol: str,
        *,
        start_time_ms: int,
        end_time_ms: int | None = None,
        max_pages: int = 10,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor = int(start_time_ms)
        for _ in range(max(1, int(max_pages))):
            params: dict[str, Any] = {
                "symbol": symbol.upper(),
                "startTime": cursor,
                "limit": 1000,
            }
            if end_time_ms is not None:
                params["endTime"] = int(end_time_ms)
            rows = self._request("GET", "/fapi/v1/allOrders", params, signed=True)
            if not isinstance(rows, list) or not rows:
                break
            out.extend(rows)
            if len(rows) < 1000:
                break
            last_time = max(
                int(r.get("updateTime") or r.get("time") or 0) for r in rows
            )
            next_cursor = last_time + 1
            if end_time_ms is not None and next_cursor > int(end_time_ms):
                break
            if next_cursor <= cursor:
                break
            cursor = next_cursor
        return out

    def get_user_trades_paginated(
        self,
        symbol: str,
        *,
        start_time_ms: int,
        end_time_ms: int | None = None,
        max_pages: int = 10,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor = int(start_time_ms)
        for _ in range(max(1, int(max_pages))):
            params: dict[str, Any] = {
                "symbol": symbol.upper(),
                "startTime": cursor,
                "limit": 1000,
            }
            if end_time_ms is not None:
                params["endTime"] = int(end_time_ms)
            rows = self._request("GET", "/fapi/v1/userTrades", params, signed=True)
            if not isinstance(rows, list) or not rows:
                break
            out.extend(rows)
            if len(rows) < 1000:
                break
            last_time = max(int(r.get("time") or 0) for r in rows)
            next_cursor = last_time + 1
            if end_time_ms is not None and next_cursor > int(end_time_ms):
                break
            if next_cursor <= cursor:
                break
            cursor = next_cursor
        return out

    def get_user_trades(
        self,
        symbol: str,
        *,
        start_time_ms: int | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Account trade fills for a symbol (includes orderId / realizedPnl / commission)."""
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "limit": max(1, min(int(limit), 1000)),
        }
        if start_time_ms is not None:
            params["startTime"] = int(start_time_ms)
        rows = self._request("GET", "/fapi/v1/userTrades", params, signed=True)
        return rows if isinstance(rows, list) else []

    def get_leverage_brackets(self, symbol: str | None = None) -> list[dict[str, Any]]:
        """Leverage bracket table (max initial leverage per symbol)."""
        params = {"symbol": symbol.upper()} if symbol else None
        rows = self._request("GET", "/fapi/v1/leverageBracket", params, signed=True)
        return rows if isinstance(rows, list) else []

    # ── orders ────────────────────────────────────────────────────────────────

    def place_entry_order(
        self,
        *,
        symbol: str,
        direction: str,
        order_type_cn: str,
        quantity: str,
        price: str,
        client_order_id: str,
    ) -> dict[str, Any]:
        if order_type_cn not in _ORDER_TYPES_CN:
            raise BinanceApiError(f"不支持的委托类型: {order_type_cn}")
        side = "BUY" if direction == "做多" else "SELL"
        position_side = _position_side(direction) if self.get_position_mode() else None
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "side": side,
            "quantity": quantity,
            "newClientOrderId": client_order_id,
        }
        if position_side:
            params["positionSide"] = position_side
        if order_type_cn == "市价单":
            params["type"] = "MARKET"
        elif order_type_cn == "限价单":
            params.update({"type": "LIMIT", "price": price, "timeInForce": "GTC"})
        else:  # 突破单 → conditional STOP_MARKET on the Algo Order API
            algo_params: dict[str, Any] = {
                "symbol": symbol.upper(),
                "side": side,
                "type": "STOP_MARKET",
                "quantity": quantity,
                "triggerPrice": price,
                "algoType": "CONDITIONAL",
                "workingType": "CONTRACT_PRICE",
                "clientAlgoId": client_order_id,
            }
            if position_side:
                algo_params["positionSide"] = position_side
            resp = self._request("POST", "/fapi/v1/algoOrder", algo_params, signed=True)
            return _adapt_algo_order(resp)
        return self._request("POST", "/fapi/v1/order", params, signed=True)

    def place_stop_loss(
        self,
        *,
        symbol: str,
        direction: str,
        stop_price: str,
        client_order_id: str,
    ) -> dict[str, Any]:
        """closePosition STOP_MARKET protecting the whole position (Algo Order API)."""
        side = "SELL" if direction == "做多" else "BUY"
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "side": side,
            "type": "STOP_MARKET",
            "triggerPrice": stop_price,
            "closePosition": "true",
            "algoType": "CONDITIONAL",
            "workingType": "MARK_PRICE",
            "clientAlgoId": client_order_id,
        }
        if self.get_position_mode():
            params["positionSide"] = _position_side(direction)
        resp = self._request("POST", "/fapi/v1/algoOrder", params, signed=True)
        return _adapt_algo_order(resp)

    def place_take_profit(
        self,
        *,
        symbol: str,
        direction: str,
        stop_price: str,
        quantity: str,
        client_order_id: str,
    ) -> dict[str, Any]:
        side = "SELL" if direction == "做多" else "BUY"
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "side": side,
            "type": "TAKE_PROFIT_MARKET",
            "triggerPrice": stop_price,
            "quantity": quantity,
            "algoType": "CONDITIONAL",
            "workingType": "MARK_PRICE",
            "clientAlgoId": client_order_id,
        }
        if self.get_position_mode():
            params["positionSide"] = _position_side(direction)
        else:
            params["reduceOnly"] = "true"
        resp = self._request("POST", "/fapi/v1/algoOrder", params, signed=True)
        return _adapt_algo_order(resp)

    def close_position_market(
        self,
        *,
        symbol: str,
        direction: str,
        quantity: str,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        side = "SELL" if direction == "做多" else "BUY"
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "side": side,
            "type": "MARKET",
            "quantity": quantity,
        }
        if client_order_id:
            params["newClientOrderId"] = client_order_id
        if self.get_position_mode():
            params["positionSide"] = _position_side(direction)
        else:
            params["reduceOnly"] = "true"
        return self._request("POST", "/fapi/v1/order", params, signed=True)


def _position_side(direction: str) -> str:
    return "LONG" if direction == "做多" else "SHORT"
