"""Local paper-trading exchange implementing the BinanceFuturesClient interface.

Uses real public market data (fapi.binance.com) for prices/filters, while orders,
fills, positions and PnL are simulated locally and persisted to
records/auto_trade/paper_state.json. No API keys, no real orders.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any

from pa_agent.config.paths import PROJECT_ROOT
from pa_agent.trading.binance_client import (
    BinanceApiError,
    BinanceFuturesClient,
)

logger = logging.getLogger(__name__)

AUTO_TRADE_DIR = PROJECT_ROOT / "records" / "auto_trade"
PAPER_STATE_PATH = AUTO_TRADE_DIR / "paper_state.json"
_PAPER_LOCK_PATH = AUTO_TRADE_DIR / "paper_state.lock"

_LOCK = threading.RLock()
_PRICES: dict[str, float] = {}
_MONITOR_STARTED = False
_MONITOR_LOCK = threading.Lock()

_ORDER_TYPE_CN = ("限价单", "突破单", "市价单")


def _now_ms() -> int:
    return int(time.time() * 1000)


def _default_state(initial_balance: float) -> dict[str, Any]:
    return {
        "version": 1,
        "initial_balance": float(initial_balance),
        "balance": float(initial_balance),
        "next_order_id": 1000,
        "positions": {},
        "orders": {},
        "income": [],
        "leverage": {},
    }


def _read_state(initial_balance: float = 10000.0) -> dict[str, Any]:
    if not PAPER_STATE_PATH.exists():
        return _default_state(initial_balance)
    try:
        data = json.loads(PAPER_STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "balance" in data:
            return data
    except Exception:  # noqa: BLE001
        pass
    return _default_state(initial_balance)


def _write_state(state: dict[str, Any]) -> None:
    AUTO_TRADE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = PAPER_STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, PAPER_STATE_PATH)


def _acquire_file_lock(fh: Any) -> None:
    """Cross-platform advisory file lock (msvcrt on Windows, fcntl.flock on POSIX)."""
    try:
        import msvcrt
    except ImportError:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        return
    fh.seek(0)
    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)


def _release_file_lock(fh: Any) -> None:
    try:
        import msvcrt
    except ImportError:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return
    fh.seek(0)
    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


class _Txn:
    """Cross-process locked read-modify-write of paper_state.json.

    In-process threads are serialized by the module RLock held for the whole
    transaction; the file byte-lock only guards against other processes.
    """

    def __init__(self, initial_balance: float = 10000.0) -> None:
        self._initial_balance = initial_balance
        self._fh: Any = None
        self._locked_proc = False
        self.state: dict[str, Any] = {}

    def __enter__(self) -> dict[str, Any]:
        _LOCK.acquire()
        self._locked_proc = True
        try:
            AUTO_TRADE_DIR.mkdir(parents=True, exist_ok=True)
            self._fh = open(_PAPER_LOCK_PATH, "a+b")
            self._fh.seek(0, os.SEEK_END)
            if self._fh.tell() == 0:
                self._fh.write(b"0")
                self._fh.flush()
            self._fh.seek(0)
            _acquire_file_lock(self._fh)
            self.state = _read_state(self._initial_balance)
            return self.state
        except BaseException:
            self._release(commit=False)
            raise

    def _release(self, *, commit: bool) -> None:
        try:
            if commit and self._fh is not None:
                _write_state(self.state)
        finally:
            try:
                if self._fh is not None:
                    _release_file_lock(self._fh)
                    self._fh.close()
                    self._fh = None
            except Exception:  # noqa: BLE001
                pass
            if self._locked_proc:
                self._locked_proc = False
                _LOCK.release()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._release(commit=exc_type is None)


# ── simulated matching helpers ────────────────────────────────────────────────


def _cancel_protective_orders(state: dict[str, Any], symbol: str) -> None:
    """Cancel remaining protective orders after a position is closed."""
    for o in state["orders"].values():
        if o.get("symbol") != symbol or o.get("status") != "NEW":
            continue
        if (
            o.get("reduceOnly")
            or o.get("closePosition")
            or o.get("type") in ("STOP_MARKET", "TAKE_PROFIT_MARKET")
        ):
            o["status"] = "CANCELED"


def _apply_fill(
    state: dict[str, Any],
    symbol: str,
    side: str,
    qty: float,
    price: float,
    *,
    reduce_only: bool = False,
) -> float:
    """Apply a simulated fill; returns filled qty (may be less than requested)."""
    if qty <= 0 or price <= 0:
        raise BinanceApiError("无效的模拟成交数量或价格")
    order_dir = "buy" if side.upper() == "BUY" else "sell"
    pos = state["positions"].get(symbol)
    if pos is None:
        if reduce_only:
            raise BinanceApiError("ReduceOnly Order is rejected.", code=-2022)
        state["positions"][symbol] = {
            "symbol": symbol,
            "side": order_dir,
            "qty": float(qty),
            "entry": float(price),
            "leverage": int(state.get("leverage", {}).get(symbol, 5) or 5),
        }
        return float(qty)
    if pos["side"] == order_dir:
        old_qty = float(pos["qty"])
        new_qty = old_qty + float(qty)
        pos["entry"] = (float(pos["entry"]) * old_qty + float(price) * float(qty)) / new_qty
        pos["qty"] = new_qty
        return float(qty)
    # opposite direction -> reduce / close (and flip remainder if any)
    close_qty = min(float(qty), float(pos["qty"]))
    direction_sign = 1.0 if pos["side"] == "buy" else -1.0
    pnl = (float(price) - float(pos["entry"])) * close_qty * direction_sign
    state["balance"] = float(state["balance"]) + pnl
    state["income"].append(
        {
            "time": _now_ms(),
            "income": pnl,
            "incomeType": "REALIZED_PNL",
            "symbol": symbol,
        }
    )
    remaining = float(pos["qty"]) - close_qty
    if remaining <= 1e-12:
        state["positions"].pop(symbol, None)
        _cancel_protective_orders(state, symbol)
    else:
        pos["qty"] = remaining
    remainder_order = float(qty) - close_qty
    if remainder_order > 1e-12 and not reduce_only:
        _apply_fill(state, symbol, side, remainder_order, price, reduce_only=False)
    return close_qty


def _new_order(
    state: dict[str, Any],
    *,
    symbol: str,
    side: str,
    order_type: str,
    orig_qty: str = "",
    price: str = "",
    stop_price: str = "",
    reduce_only: bool = False,
    close_position: bool = False,
    client_order_id: str = "",
) -> dict[str, Any]:
    oid = int(state.get("next_order_id", 1000))
    state["next_order_id"] = oid + 1
    order = {
        "orderId": oid,
        "clientOrderId": client_order_id or f"pa-paper-{oid}",
        "symbol": symbol.upper(),
        "side": side.upper(),
        "type": order_type,
        "price": str(price or "0"),
        "stopPrice": str(stop_price or "0"),
        "origQty": str(orig_qty or ""),
        "executedQty": "0",
        "avgPrice": "0",
        "status": "NEW",
        "reduceOnly": bool(reduce_only),
        "closePosition": bool(close_position),
        "workingType": "MARK_PRICE",
        "time": _now_ms(),
    }
    state["orders"][str(oid)] = order
    return order


def _mark_filled(order: dict[str, Any], fill_price: float, qty: float) -> None:
    order["status"] = "FILLED"
    order["executedQty"] = f"{qty:g}"
    order["avgPrice"] = f"{fill_price:g}"
    order["updateTime"] = _now_ms()


def _process_prices(prices: dict[str, float]) -> None:
    """Match all NEW orders against latest prices (called from monitor thread)."""
    if not prices:
        return
    with _Txn() as state:
        orders = sorted(state["orders"].values(), key=lambda o: int(o.get("orderId", 0)))
        for o in orders:
            if o.get("status") != "NEW":
                continue
            sym = o.get("symbol", "")
            px = prices.get(sym)
            if not px:
                continue
            typ = o.get("type")
            side = o.get("side", "")
            try:
                sp = float(o.get("stopPrice") or 0)
                pr = float(o.get("price") or 0)
                qty = float(o.get("origQty") or 0)
            except (TypeError, ValueError):
                continue
            if typ == "LIMIT":
                if side == "BUY" and px <= pr:
                    fill = min(px, pr)
                    filled = _apply_fill(state, sym, side, qty, fill)
                    _mark_filled(o, fill, filled)
                elif side == "SELL" and px >= pr:
                    fill = max(px, pr)
                    filled = _apply_fill(state, sym, side, qty, fill)
                    _mark_filled(o, fill, filled)
            elif typ == "STOP_MARKET":
                if o.get("closePosition"):
                    pos = state["positions"].get(sym)
                    if not pos:
                        continue
                    is_long = pos["side"] == "buy"
                    if (is_long and px <= sp) or ((not is_long) and px >= sp):
                        qty_to_close = float(pos["qty"])
                        close_side = "SELL" if is_long else "BUY"
                        filled = _apply_fill(state, sym, close_side, qty_to_close, sp, reduce_only=True)
                        _mark_filled(o, sp, filled)
                else:
                    if (side == "BUY" and px >= sp) or (side == "SELL" and px <= sp):
                        filled = _apply_fill(state, sym, side, qty, sp)
                        _mark_filled(o, sp, filled)
            elif typ == "TAKE_PROFIT_MARKET":
                pos = state["positions"].get(sym)
                if not pos:
                    continue
                is_long = pos["side"] == "buy"
                if (is_long and px >= sp) or ((not is_long) and px <= sp):
                    want = qty if qty > 0 else float(pos["qty"])
                    qty_to_close = min(want, float(pos["qty"]))
                    if qty_to_close <= 0:
                        continue
                    close_side = "SELL" if is_long else "BUY"
                    filled = _apply_fill(state, sym, close_side, qty_to_close, sp, reduce_only=True)
                    _mark_filled(o, sp, filled)


def _monitor_loop() -> None:
    pub = BinanceFuturesClient("", "", testnet=False, timeout=8)
    while True:
        try:
            # 账户尚未创建时不能用默认初始资金抢先建立状态文件，
            # 否则会覆盖配置的 paper_initial_balance。
            if not PAPER_STATE_PATH.exists():
                time.sleep(2.0)
                continue
            with _Txn() as state:
                syms = {
                    o.get("symbol", "")
                    for o in state["orders"].values()
                    if o.get("status") == "NEW"
                }
                syms.update(state["positions"].keys())
            for sym in syms:
                if not sym:
                    continue
                try:
                    _PRICES[sym] = float(pub.get_ticker_price(sym))
                except Exception:  # noqa: BLE001
                    pass
            if _PRICES:
                _process_prices(dict(_PRICES))
        except Exception as exc:  # noqa: BLE001
            logger.debug("paper monitor error: %s", exc)
        time.sleep(2.0)


def _ensure_monitor() -> None:
    global _MONITOR_STARTED
    with _MONITOR_LOCK:
        if _MONITOR_STARTED:
            return
        _MONITOR_STARTED = True
        threading.Thread(
            target=_monitor_loop, name="paper-exchange-monitor", daemon=True
        ).start()


def reset_paper_account(initial_balance: float = 10000.0) -> str:
    """Wipe paper positions/orders/income and reset balance."""
    with _Txn(float(initial_balance)) as state:
        state.clear()
        state.update(_default_state(float(initial_balance)))
    _PRICES.clear()
    return f"模拟盘已重置：初始资金 {float(initial_balance):.2f} USDT"


class PaperClient:
    """Drop-in local paper exchange matching the BinanceFuturesClient API."""

    def __init__(self, initial_balance: float = 10000.0, timeout: float = 10.0) -> None:
        self._initial_balance = float(initial_balance or 10000.0)
        self._public = BinanceFuturesClient("", "", testnet=False, timeout=timeout)
        _ensure_monitor()

    # ── market data (real public API) ─────────────────────────────────────────

    def ping(self) -> None:
        return None

    def sync_time(self) -> None:
        return None

    def get_ticker_price(self, symbol: str) -> float:
        px = float(self._public.get_ticker_price(symbol))
        _PRICES[symbol.upper()] = px
        return px

    def get_exchange_filters(self, symbol: str) -> Any:
        return self._public.get_exchange_filters(symbol)

    # ── account ───────────────────────────────────────────────────────────────

    def get_usdt_balance(self) -> dict[str, float]:
        with _Txn(self._initial_balance) as state:
            balance = float(state.get("balance", 0.0))
            margin_used = 0.0
            for pos in state.get("positions", {}).values():
                lev = max(1, int(pos.get("leverage", 1) or 1))
                margin_used += float(pos["qty"]) * float(pos["entry"]) / lev
            return {"balance": round(balance, 8), "available": round(balance - margin_used, 8)}

    def get_positions(self) -> list[dict[str, Any]]:
        with _Txn(self._initial_balance) as state:
            raw = [
                dict(p, leverage=int(state.get("leverage", {}).get(p["symbol"], p.get("leverage", 5)) or 5))
                for p in state.get("positions", {}).values()
            ]
        out: list[dict[str, Any]] = []
        for p in raw:
            sym = p["symbol"]
            px = _PRICES.get(sym)
            if px is None:
                try:
                    px = self.get_ticker_price(sym)
                except Exception:  # noqa: BLE001
                    px = float(p["entry"])
            is_long = p["side"] == "buy"
            amt = float(p["qty"]) if is_long else -float(p["qty"])
            upnl = (px - float(p["entry"])) * float(p["qty"]) * (1 if is_long else -1)
            out.append(
                {
                    "symbol": sym,
                    "position_amt": amt,
                    "entry_price": float(p["entry"]),
                    "mark_price": float(px),
                    "unrealized_pnl": upnl,
                    "leverage": p.get("leverage", 5),
                    "position_side": "BOTH",
                }
            )
        return out

    def get_open_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        with _Txn(self._initial_balance) as state:
            rows = [dict(o) for o in state["orders"].values() if o.get("status") == "NEW"]
        if symbol:
            sym = symbol.upper()
            rows = [o for o in rows if o.get("symbol") == sym]
        rows.sort(key=lambda o: int(o.get("orderId", 0)))
        return rows

    def get_order(
        self,
        symbol: str,
        *,
        order_id: int | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        with _Txn(self._initial_balance) as state:
            if order_id is not None:
                o = state["orders"].get(str(order_id))
                if o is not None:
                    return dict(o)
            if client_order_id:
                for o in state["orders"].values():
                    if o.get("clientOrderId") == client_order_id:
                        return dict(o)
        raise BinanceApiError("Order does not exist.", code=-2013)

    def get_position_mode(self) -> bool:
        return False

    def get_today_realized_pnl(self, symbols: set[str] | None = None) -> float:
        now_s = int(time.time())
        start_ms = (now_s - (now_s % 86400)) * 1000
        allowed = {str(s).upper() for s in symbols} if symbols else None
        with _Txn(self._initial_balance) as state:
            return float(
                sum(
                    float(i.get("income") or 0.0)
                    for i in state.get("income", [])
                    if int(i.get("time") or 0) >= start_ms
                    and (allowed is None or str(i.get("symbol") or "").upper() in allowed)
                )
            )

    # ── trading controls ──────────────────────────────────────────────────────

    def set_leverage(self, symbol: str, leverage: int) -> Any:
        with _Txn(self._initial_balance) as state:
            state.setdefault("leverage", {})[symbol.upper()] = int(leverage)
        return {"leverage": int(leverage), "symbol": symbol.upper()}

    def set_margin_type(self, symbol: str, margin_type: str = "ISOLATED") -> None:
        return None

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
        if order_type_cn not in _ORDER_TYPE_CN:
            raise BinanceApiError(f"不支持的委托类型: {order_type_cn}")
        sym = symbol.upper()
        side = "BUY" if direction == "做多" else "SELL"
        qty = float(quantity)
        if order_type_cn == "市价单":
            tick = self.get_ticker_price(sym)
            with _Txn(self._initial_balance) as state:
                order = _new_order(
                    state, symbol=sym, side=side, order_type="MARKET",
                    orig_qty=quantity, client_order_id=client_order_id,
                )
                filled = _apply_fill(state, sym, side, qty, tick)
                _mark_filled(order, tick, filled)
                return dict(order)
        with _Txn(self._initial_balance) as state:
            if order_type_cn == "限价单":
                return dict(
                    _new_order(
                        state, symbol=sym, side=side, order_type="LIMIT",
                        orig_qty=quantity, price=price, client_order_id=client_order_id,
                    )
                )
            return dict(
                _new_order(
                    state, symbol=sym, side=side, order_type="STOP_MARKET",
                    orig_qty=quantity, stop_price=price, client_order_id=client_order_id,
                )
            )

    def place_stop_loss(
        self,
        *,
        symbol: str,
        direction: str,
        stop_price: str,
        client_order_id: str,
    ) -> dict[str, Any]:
        side = "SELL" if direction == "做多" else "BUY"
        with _Txn(self._initial_balance) as state:
            return dict(
                _new_order(
                    state, symbol=symbol, side=side, order_type="STOP_MARKET",
                    stop_price=stop_price, close_position=True, client_order_id=client_order_id,
                )
            )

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
        with _Txn(self._initial_balance) as state:
            return dict(
                _new_order(
                    state, symbol=symbol, side=side, order_type="TAKE_PROFIT_MARKET",
                    orig_qty=quantity, stop_price=stop_price, reduce_only=True,
                    client_order_id=client_order_id,
                )
            )

    def close_position_market(
        self,
        *,
        symbol: str,
        direction: str,
        quantity: str,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        sym = symbol.upper()
        side = "SELL" if direction == "做多" else "BUY"
        tick = self.get_ticker_price(sym)
        with _Txn(self._initial_balance) as state:
            pos = state["positions"].get(sym)
            if pos is None:
                raise BinanceApiError("ReduceOnly Order is rejected.", code=-2022)
            qty = min(float(quantity), float(pos["qty"]))
            order = _new_order(
                state, symbol=sym, side=side, order_type="MARKET",
                orig_qty=quantity, reduce_only=True,
                client_order_id=client_order_id or "",
            )
            filled = _apply_fill(state, sym, side, qty, tick, reduce_only=True)
            _mark_filled(order, tick, filled)
            return dict(order)

    def cancel_order(
        self,
        symbol: str,
        *,
        order_id: int | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        with _Txn(self._initial_balance) as state:
            target = None
            if order_id is not None:
                target = state["orders"].get(str(order_id))
            if target is None and client_order_id:
                for o in state["orders"].values():
                    if o.get("clientOrderId") == client_order_id:
                        target = o
                        break
            if target is None or target.get("status") != "NEW":
                raise BinanceApiError("Unknown order sent.", code=-2011)
            target["status"] = "CANCELED"
            target["updateTime"] = _now_ms()
            return dict(target)

    def cancel_all_orders(self, symbol: str) -> Any:
        sym = symbol.upper()
        with _Txn(self._initial_balance) as state:
            canceled = 0
            for o in state["orders"].values():
                if o.get("symbol") == sym and o.get("status") == "NEW":
                    o["status"] = "CANCELED"
                    o["updateTime"] = _now_ms()
                    canceled += 1
        return {"symbol": sym, "canceled": canceled}
