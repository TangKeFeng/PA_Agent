"""Real Binance USDⓈ-M futures auto-trading for PA Agent.

Safety model:
- disabled by default; requires API key + explicit enable toggle in settings
- plan validation: whitelist, confidence gate, direction/SL/TP price sanity, deviation vs market price
- position size from per-trade risk budget (equity × risk%), capped by leverage margin
- daily realized-loss circuit breaker (Binance income API)
- fills get an exchange-side STOP_MARKET (closePosition) + split TP1/TP2 reduce-only orders
- pending limit/stop entries are monitored and bracketed on fill
- if SL placement fails after a fill, the position is flattened immediately
- every action persisted to records/auto_trade/state.json and auto_trade_log.jsonl
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from pa_agent.config.paths import PROJECT_ROOT
from pa_agent.data.market_defaults import normalize_binance_futures_symbol
from pa_agent.trading.binance_client import (
    BinanceApiError,
    BinanceFuturesClient,
    dec_str,
    round_price_to_tick,
    round_qty_down,
)
from pa_agent.trading.dpapi import decrypt_secret

logger = logging.getLogger(__name__)

AUTO_TRADE_DIR: Path = PROJECT_ROOT / "records" / "auto_trade"
STATE_PATH: Path = AUTO_TRADE_DIR / "state.json"
LOG_PATH: Path = AUTO_TRADE_DIR / "auto_trade_log.jsonl"

_ORDER_TYPES = ("限价单", "突破单", "市价单")
_DIRECTIONS = ("做多", "做空")

_STATE_LOCK = threading.RLock()
_MONITOR_LOCK = threading.Lock()
_MONITORS: dict[str, threading.Thread] = {}


class TradeBlocked(Exception):
    """Validation / pre-check rejected the trade (message is user-facing)."""


@dataclass
class TradePlan:
    trade_id: str
    symbol: str
    timeframe: str
    order_type: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    confidence: int
    quantity: float
    quantity_str: str
    tp1_qty: float
    tp2_qty: float
    tp1_qty_str: str
    tp2_qty_str: str
    entry_price_str: str
    stop_loss_str: str
    tp1_price_str: str
    tp2_price_str: str
    risk_amount: float
    notional: float
    margin_required: float
    leverage: int
    equity: float
    stop_distance: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TradePlan":
        return cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})


# ── helpers ───────────────────────────────────────────────────────────────────


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def parse_symbol_whitelist(text: str) -> list[str]:
    out: list[str] = []
    for part in str(text or "").replace("，", ",").split(","):
        sym = normalize_binance_futures_symbol(part)
        if sym and sym not in out:
            out.append(sym)
    return out


def log_event(event: str, trade_id: str | None = None, **data: Any) -> None:
    try:
        AUTO_TRADE_DIR.mkdir(parents=True, exist_ok=True)
        record = {"ts": _now_iso(), "event": event, "trade_id": trade_id}
        record.update(data)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    except Exception as exc:  # noqa: BLE001
        logger.debug("auto_trade log write failed: %s", exc)


def _load_state() -> dict[str, Any]:
    with _STATE_LOCK:
        if not STATE_PATH.exists():
            return {"trades": {}}
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {"trades": {}}
        if not isinstance(data, dict) or not isinstance(data.get("trades"), dict):
            return {"trades": {}}
        return data


def _save_state(state: dict[str, Any]) -> None:
    with _STATE_LOCK:
        AUTO_TRADE_DIR.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(state, ensure_ascii=False, indent=1, default=str)
        tmp = STATE_PATH.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")
        # Windows 下杀毒/索引器可能短暂占用刚写入的文件，os.replace 会报拒绝访问
        for attempt in range(5):
            try:
                os.replace(tmp, STATE_PATH)
                return
            except PermissionError:
                if attempt == 4:
                    break
                time.sleep(0.05)
        STATE_PATH.write_text(payload, encoding="utf-8")
        try:
            tmp.unlink()
        except OSError:
            pass


def _upsert_trade(trade: dict[str, Any]) -> None:
    with _STATE_LOCK:
        state = _load_state()
        state["trades"][trade["trade_id"]] = trade
        _save_state(state)


def _update_trade_fields(trade_id: str, **fields: Any) -> None:
    with _STATE_LOCK:
        state = _load_state()
        trade = state["trades"].get(trade_id)
        if trade is None:
            return
        trade.update(fields)
        _save_state(state)


def get_trade(trade_id: str) -> dict[str, Any] | None:
    return _load_state()["trades"].get(trade_id)


def make_client(cfg: Any) -> BinanceFuturesClient:
    if bool(getattr(cfg, "paper_mode", False)):
        from pa_agent.trading.paper_broker import PaperClient

        return PaperClient(  # type: ignore[return-value]
            initial_balance=float(getattr(cfg, "paper_initial_balance", 10000.0) or 10000.0)
        )
    use_testnet = bool(getattr(cfg, "testnet", False))
    key_field = "testnet_api_key_enc" if use_testnet else "api_key_enc"
    secret_field = "testnet_api_secret_enc" if use_testnet else "api_secret_enc"
    decrypt_err: Exception | None = None
    try:
        key = decrypt_secret(getattr(cfg, key_field, "") or "")
        secret = decrypt_secret(getattr(cfg, secret_field, "") or "")
    except Exception as exc:  # noqa: BLE001
        decrypt_err = exc
        key = secret = ""
    if not key or not secret:
        # Headless / Linux fallback: API keys from environment variables
        env_prefix = "BINANCE_TESTNET_" if use_testnet else "BINANCE_"
        key = key or (os.environ.get(env_prefix + "API_KEY") or "").strip()
        secret = secret or (os.environ.get(env_prefix + "API_SECRET") or "").strip()
    if not key or not secret:
        env_name = "测试网" if use_testnet else "实盘"
        hint = (
            f"币安 API 密钥解密失败：{decrypt_err}；"
            if decrypt_err is not None
            else ""
        )
        raise TradeBlocked(
            f"{hint}未配置币安{env_name} API Key / Secret，请在「币安自动交易设置」填写"
            "（Linux 无界面环境也可设置环境变量 BINANCE_API_KEY / BINANCE_API_SECRET）"
        )
    client = BinanceFuturesClient(key, secret, testnet=use_testnet)
    try:
        client.ping()
        client.sync_time()
    except BinanceApiError as exc:
        raise TradeBlocked(f"币安接口连接失败：{exc}") from exc
    return client


# ── plan preparation ──────────────────────────────────────────────────────────


def prepare_trade_plan(
    decision: dict[str, Any],
    symbol: str,
    timeframe: str,
    cfg: Any,
    client: BinanceFuturesClient | None = None,
) -> TradePlan:
    """Validate the AI decision and compute an executable, risk-sized order plan."""
    sym = normalize_binance_futures_symbol(symbol)
    if not sym:
        raise TradeBlocked("未识别到交易品种")
    whitelist = parse_symbol_whitelist(getattr(cfg, "symbols", ""))
    if whitelist and sym not in whitelist:
        raise TradeBlocked(f"{sym} 不在自动交易白名单（当前：{', '.join(whitelist)}）")

    order_type = str(decision.get("order_type") or "").strip()
    if order_type not in _ORDER_TYPES:
        raise TradeBlocked(f"决策不是可执行委托（{order_type or '空'}）")
    direction = str(decision.get("order_direction") or "").strip()
    if direction not in _DIRECTIONS:
        raise TradeBlocked(f"方向无效：{direction or '空'}")

    try:
        entry = float(decision["entry_price"])
        stop_loss = float(decision["stop_loss_price"])
        tp1 = float(decision["take_profit_price"])
        tp2 = float(decision["take_profit_price_2"])
    except (KeyError, TypeError, ValueError) as exc:
        raise TradeBlocked("入场/止损/止盈价格字段缺失或不是数字") from exc
    if min(entry, stop_loss, tp1, tp2) <= 0:
        raise TradeBlocked("入场/止损/止盈价格必须大于 0")

    try:
        confidence = int(float(decision.get("trade_confidence")))
    except (TypeError, ValueError):
        confidence = 0
    min_conf = int(getattr(cfg, "min_confidence", 0) or 0)
    if confidence < min_conf:
        raise TradeBlocked(f"交易置信度 {confidence} 低于自动下单门槛 {min_conf}")

    if direction == "做多":
        if not (stop_loss < entry and tp1 > entry and tp2 > entry):
            raise TradeBlocked(
                f"做多方案价格关系不合理：需 止损 {stop_loss:g} < 入场 {entry:g} < 止盈 {tp1:g}/{tp2:g}"
            )
        if tp2 < tp1:
            raise TradeBlocked("做多方案第二止盈低于第一止盈，已拦截")
    else:
        if not (stop_loss > entry and tp1 < entry and tp2 < entry):
            raise TradeBlocked(
                f"做空方案价格关系不合理：需 止损 {stop_loss:g} > 入场 {entry:g} > 止盈 {tp1:g}/{tp2:g}"
            )
        if tp2 > tp1:
            raise TradeBlocked("做空方案第二止盈高于第一止盈，已拦截")

    if client is None:
        client = make_client(cfg)
    try:
        filters = client.get_exchange_filters(sym)
        market_price = float(client.get_ticker_price(sym))
        equity_info = client.get_usdt_balance()
    except BinanceApiError as exc:
        raise TradeBlocked(f"币安接口查询失败：{exc}") from exc
    equity = float(equity_info.get("available") or 0.0)
    if equity <= 0:
        raise TradeBlocked("币安合约账户 USDT 可用余额为 0，无法自动下单")
    if market_price <= 0:
        raise TradeBlocked("无法获取最新市价")

    max_dev = float(getattr(cfg, "max_price_deviation_pct", 3.0) or 3.0)
    deviation_pct = abs(entry - market_price) / market_price * 100.0
    if order_type != "市价单":
        if deviation_pct > max_dev:
            raise TradeBlocked(
                f"{order_type}入场价 {entry:g} 偏离现价 {market_price:g} 达 {deviation_pct:.2f}%（上限 {max_dev:g}%）"
            )
        if order_type == "突破单":
            if direction == "做多" and entry < market_price * 0.999:
                raise TradeBlocked(
                    f"做多突破单入场价 {entry:g} 低于现价 {market_price:g}，会立即触发成交，已拦截"
                )
            if direction == "做空" and entry > market_price * 1.001:
                raise TradeBlocked(
                    f"做空突破单入场价 {entry:g} 高于现价 {market_price:g}，会立即触发成交，已拦截"
                )

    ref_entry = market_price if order_type == "市价单" else entry
    if direction == "做多" and not (stop_loss < ref_entry < tp1):
        raise TradeBlocked("现价已越过止损或第一止盈，计划失效")
    if direction == "做空" and not (tp1 < ref_entry < stop_loss):
        raise TradeBlocked("现价已越过止损或第一止盈，计划失效")

    risk_pct = float(getattr(cfg, "risk_per_trade_pct", 1.0) or 1.0)
    leverage = int(getattr(cfg, "leverage", 5) or 5)
    risk_amount = equity * risk_pct / 100.0
    stop_distance = abs(ref_entry - stop_loss)
    if stop_distance <= 0:
        raise TradeBlocked("止损距离为 0，无法计算仓位")

    raw_qty = risk_amount / stop_distance
    max_notional = equity * leverage * 0.95
    qty_cap = min(raw_qty, max_notional / ref_entry, filters.max_qty)
    qty_d = round_qty_down(qty_cap, filters.step_size)
    if qty_d <= 0 or float(qty_d) < filters.min_qty:
        raise TradeBlocked(
            f"按风险 {risk_pct:g}%（{risk_amount:.2f} USDT）计算的手数 {float(qty_d):g} 低于交易所最小手数 "
            f"{filters.min_qty:g}；可提高风险比例或检查止损距离"
        )
    notional = float(qty_d) * ref_entry
    if notional < filters.min_notional:
        raise TradeBlocked(
            f"订单名义价值 {notional:.2f} USDT 低于交易所最小要求 {filters.min_notional:g} USDT"
        )

    entry_d = round_price_to_tick(ref_entry, filters.tick_size)
    sl_d = round_price_to_tick(stop_loss, filters.tick_size)
    tp1_d = round_price_to_tick(tp1, filters.tick_size)
    tp2_d = round_price_to_tick(tp2, filters.tick_size)

    if direction == "做多":
        if not (sl_d < entry_d < tp1_d):
            raise TradeBlocked("价格按最小跳动取整后关系异常，已拦截")
    else:
        if not (sl_d > entry_d > tp1_d):
            raise TradeBlocked("价格按最小跳动取整后关系异常，已拦截")

    # Split TP1/TP2 (half at TP1, remainder at TP2); fall back to single TP1 for tiny size
    half_d = round_qty_down(float(qty_d) / 2.0, filters.step_size)
    rem_d = qty_d - half_d
    can_split = (
        half_d > 0
        and rem_d > 0
        and float(half_d) >= filters.min_qty
        and float(rem_d) >= filters.min_qty
        and float(half_d) * float(tp1_d) >= filters.min_notional
        and float(rem_d) * float(tp2_d) >= filters.min_notional
    )
    if can_split:
        tp1_qty_d, tp2_qty_d = half_d, rem_d
    else:
        tp1_qty_d, tp2_qty_d = qty_d, Decimal("0")

    return TradePlan(
        trade_id=uuid.uuid4().hex[:16],
        symbol=sym,
        timeframe=str(timeframe or ""),
        order_type=order_type,
        direction=direction,
        entry_price=float(entry_d),
        stop_loss=float(sl_d),
        take_profit_1=float(tp1_d),
        take_profit_2=float(tp2_d),
        confidence=confidence,
        quantity=float(qty_d),
        quantity_str=dec_str(qty_d),
        tp1_qty=float(tp1_qty_d),
        tp2_qty=float(tp2_qty_d),
        tp1_qty_str=dec_str(tp1_qty_d),
        tp2_qty_str=dec_str(tp2_qty_d) if tp2_qty_d > 0 else "",
        entry_price_str=dec_str(entry_d),
        stop_loss_str=dec_str(sl_d),
        tp1_price_str=dec_str(tp1_d),
        tp2_price_str=dec_str(tp2_d),
        risk_amount=risk_amount,
        notional=notional,
        margin_required=notional / max(1, leverage),
        leverage=leverage,
        equity=equity,
        stop_distance=stop_distance,
    )


def _revalidate_against_market(plan: TradePlan, cfg: Any, market_price: float) -> None:
    """Re-check the plan against the latest price right before sending the order."""
    if market_price <= 0:
        raise TradeBlocked("无法获取最新市价")
    if plan.direction == "做多":
        if not (plan.stop_loss < market_price < plan.take_profit_1):
            raise TradeBlocked(
                f"现价 {market_price:g} 已越过止损/第一止盈（{plan.stop_loss:g}/{plan.take_profit_1:g}），计划失效"
            )
    else:
        if not (plan.take_profit_1 < market_price < plan.stop_loss):
            raise TradeBlocked(
                f"现价 {market_price:g} 已越过止损/第一止盈（{plan.stop_loss:g}/{plan.take_profit_1:g}），计划失效"
            )
    if plan.order_type != "市价单":
        dev = abs(plan.entry_price - market_price) / market_price * 100.0
        max_dev = float(getattr(cfg, "max_price_deviation_pct", 3.0) or 3.0)
        if dev > max_dev:
            raise TradeBlocked(f"下单前复核：入场价偏离现价 {dev:.2f}% 超过上限 {max_dev:g}%")


# ── execution ─────────────────────────────────────────────────────────────────


def execute_trade(
    plan: TradePlan,
    cfg: Any,
    client: BinanceFuturesClient | None = None,
) -> dict[str, Any]:
    """Run pre-checks and send the entry order. Returns result dict, never raises."""
    try:
        if client is None:
            client = make_client(cfg)

        equity_info = client.get_usdt_balance()
        equity = float(equity_info.get("available") or 0.0)
        if equity <= 0:
            raise TradeBlocked("币安合约账户 USDT 可用余额为 0")

        whitelist = parse_symbol_whitelist(getattr(cfg, "symbols", ""))
        if bool(getattr(cfg, "paper_mode", False)):
            daily_pnl = client.get_today_realized_pnl(symbols=set(whitelist) if whitelist else None)
        else:
            # Live: only this system's own tracked orders count (manual trades on the
            # same account/symbols must not trip the strategy's breaker).
            daily_pnl = _today_own_realized_pnl(client)
        loss_limit = equity * float(getattr(cfg, "daily_loss_limit_pct", 2.0) or 2.0) / 100.0
        if daily_pnl <= -loss_limit:
            raise TradeBlocked(
                f"触发日亏损熔断：本系统今日已实现盈亏 {daily_pnl:.2f} USDT ≤ -{loss_limit:.2f} USDT"
            )

        positions = client.get_positions()
        if any(p["symbol"] == plan.symbol for p in positions):
            raise TradeBlocked(f"{plan.symbol} 已有持仓，不重复开仓")
        max_pos = int(getattr(cfg, "max_positions", 1) or 1)
        scoped_positions = [
            p for p in positions
            if not whitelist or str(p.get("symbol") or "") in whitelist
        ]
        if len(scoped_positions) >= max_pos:
            raise TradeBlocked(
                f"白名单品种当前持仓 {len(scoped_positions)} 个，已达上限 {max_pos}"
            )
        open_orders = client.get_open_orders(plan.symbol)
        if open_orders:
            raise TradeBlocked(f"{plan.symbol} 已有 {len(open_orders)} 笔未成交委托，请先撤销后再下单")

        market_price = client.get_ticker_price(plan.symbol)
        _revalidate_against_market(plan, cfg, market_price)

        try:
            client.set_margin_type(plan.symbol, "ISOLATED")
        except BinanceApiError as exc:
            logger.warning("set_margin_type failed (continuing): %s", exc)
        try:
            client.set_leverage(plan.symbol, plan.leverage)
        except BinanceApiError as exc:
            raise TradeBlocked(f"设置杠杆失败：{exc}") from exc

        entry_cid = f"pa-{plan.trade_id}-e"
        trade_record = {
            "trade_id": plan.trade_id,
            "plan": plan.to_dict(),
            "status": "entry_submitting",
            "entry_client_order_id": entry_cid,
            "testnet": bool(getattr(cfg, "testnet", False)),
            "created_at": _now_iso(),
        }
        _upsert_trade(trade_record)
        log_event("entry_submitting", plan.trade_id, plan=plan.to_dict())

        try:
            order = client.place_entry_order(
                symbol=plan.symbol,
                direction=plan.direction,
                order_type_cn=plan.order_type,
                quantity=plan.quantity_str,
                price=plan.entry_price_str,
                client_order_id=entry_cid,
            )
        except BinanceApiError as exc:
            _update_trade_fields(plan.trade_id, status="entry_rejected", error=str(exc))
            log_event("entry_rejected", plan.trade_id, error=str(exc))
            return {"ok": False, "message": f"下单失败：{exc}"}

        order_id = order.get("orderId")
        status = str(order.get("status") or "")
        _update_trade_fields(
            plan.trade_id,
            status="entry_pending",
            entry_order_id=order_id,
            entry_order_status=status,
        )
        log_event("entry_order_placed", plan.trade_id, order=order)

        try:
            filled = float(order.get("executedQty") or 0.0)
        except (TypeError, ValueError):
            filled = 0.0
        if status == "FILLED" and filled > 0:
            bracket = _finalize_entry_fill(client, plan.trade_id, filled)
            if bracket.get("ok"):
                return {
                    "ok": True,
                    "message": (
                        f"已开仓并挂好保护单：{plan.symbol} {plan.direction} {plan.quantity_str} "
                        f"@ {order.get('avgPrice') or plan.entry_price_str}；{bracket.get('message', '')}"
                    ),
                    "order": order,
                    "bracket": bracket,
                    "market_price": market_price,
                }
            return {"ok": False, "message": bracket.get("message", "开仓后挂保护单失败"), "order": order}

        _ensure_monitor(plan.trade_id, cfg)
        if status == "PARTIALLY_FILLED":
            msg = (
                f"开仓委托部分成交（{order.get('executedQty')}/{plan.quantity_str}），"
                "全部成交后自动挂止损/止盈"
            )
        else:
            msg = (
                f"{plan.order_type}已挂单：{plan.symbol} {plan.direction} {plan.quantity_str} "
                f"@ {plan.entry_price_str}，成交后自动挂止损/止盈"
            )
        return {"ok": True, "message": msg, "order": order, "market_price": market_price}
    except TradeBlocked as exc:
        return {"ok": False, "message": str(exc)}
    except BinanceApiError as exc:
        return {"ok": False, "message": f"币安接口调用失败：{exc}"}
    except Exception as exc:  # noqa: BLE001
        logger.exception("execute_trade failed")
        return {"ok": False, "message": f"执行异常：{exc}"}


def _today_own_realized_pnl(client: Any) -> float:
    """Today's (UTC) realized PnL - fees for orders placed by this system only."""
    if not hasattr(client, "get_user_trades"):
        return 0.0
    try:
        state = _load_state()
    except Exception:  # noqa: BLE001
        return 0.0
    order_ids: set[int] = set()
    symbol_prefixes: dict[str, list[str]] = {}
    symbols: set[str] = set()
    for tid, tr in (state.get("trades") or {}).items():
        if not isinstance(tr, dict):
            continue
        try:
            sym = str((tr.get("plan") or {}).get("symbol") or "").upper()
            if not sym:
                continue
            symbols.add(sym)
            symbol_prefixes.setdefault(sym, []).append(f"pa-{tid}")
            for key in ("entry_order_id", "sl_order_id", "close_order_id"):
                val = tr.get(key)
                if val is not None:
                    order_ids.add(int(val))
            for val in (tr.get("tp_orders") or []):
                if val is not None:
                    order_ids.add(int(val))
            for val in (tr.get("tp_order_ids") or []):
                if val is not None:
                    order_ids.add(int(val))
        except Exception:  # noqa: BLE001
            continue
    if not symbols:
        return 0.0
    now_s = int(time.time())
    day_start_ms = (now_s - (now_s % 86400)) * 1000
    total = 0.0
    for sym in symbols:
        own_ids = set(order_ids)
        prefixes = tuple(symbol_prefixes.get(sym) or ())
        # Triggered algo orders fill as child regular orders that inherit the algo clientOrderId
        # (e.g. pa-<trade_id>-e / -sl / -tp1), so map those child orderIds as well.
        if prefixes and hasattr(client, "get_all_orders"):
            try:
                all_orders = client.get_all_orders(sym, start_time_ms=day_start_ms, limit=1000)
            except Exception:  # noqa: BLE001
                all_orders = []
            for o in all_orders:
                cid = str(o.get("clientOrderId") or "")
                if cid and cid.startswith(prefixes):
                    try:
                        own_ids.add(int(o.get("orderId")))
                    except (TypeError, ValueError):
                        pass
        try:
            rows = client.get_user_trades(sym, start_time_ms=day_start_ms, limit=1000)
        except Exception:  # noqa: BLE001
            continue
        for row in rows:
            try:
                if int(row.get("orderId") or 0) not in own_ids:
                    continue
                total += float(row.get("realizedPnl") or 0.0) - abs(float(row.get("commission") or 0.0))
            except (TypeError, ValueError):
                continue
    return total


def _claim_bracket(trade_id: str, filled: float) -> dict[str, Any] | None:
    """Atomically claim the right to place protection orders for a filled entry.

    Monitor thread, cancel path and execute path can all observe the same fill;
    only the first claimer may place the bracket.
    """
    with _STATE_LOCK:
        state = _load_state()
        trade = state["trades"].get(trade_id)
        if trade is None:
            return None
        if trade.get("status") in ("bracketing", "open", "flattened", "closed"):
            return None
        trade["status"] = "bracketing"
        trade["filled_qty"] = filled
        _save_state(state)
        return trade


def _finalize_entry_fill(client: BinanceFuturesClient, trade_id: str, filled: float) -> dict[str, Any]:
    """Place SL/TP for a filled entry exactly once, regardless of who noticed the fill."""
    trade = _claim_bracket(trade_id, filled)
    if trade is None:
        return {"ok": True, "message": "入口单成交已由其他流程处理，跳过重复挂保护单"}
    try:
        return _place_bracket(client, trade, filled)
    except Exception as exc:  # noqa: BLE001
        logger.exception("finalize entry fill failed")
        plan = TradePlan.from_dict(trade["plan"])
        flatten = _flatten_position(client, plan, filled)
        _update_trade_fields(
            trade_id, status="flattened", error=str(exc), flatten=flatten, closed_at=_now_iso()
        )
        log_event("bracket_exception_flatten", trade_id, error=str(exc), flatten=flatten)
        msg = f"挂保护单异常（{exc}），已尝试市价平仓"
        if isinstance(flatten, dict) and flatten.get("error"):
            msg += f"；平仓也失败：{flatten['error']} —— 请立刻到币安手动处理！"
        return {"ok": False, "message": msg}


def _place_bracket(
    client: BinanceFuturesClient,
    trade: dict[str, Any],
    filled: float,
) -> dict[str, Any]:
    """Place SL (closePosition) and TP1/TP2 reduce-only orders after entry fill."""
    plan = TradePlan.from_dict(trade["plan"])
    tid = plan.trade_id

    # SL first — most important
    sl_cid = f"pa-{tid}-sl"
    sl_order = None
    last_exc: Exception | None = None
    for _ in range(3):
        try:
            sl_order = client.place_stop_loss(
                symbol=plan.symbol,
                direction=plan.direction,
                stop_price=plan.stop_loss_str,
                client_order_id=sl_cid,
            )
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            # 重启恢复等场景可能已有同 clientOrderId 的止损单，先尝试复用而不是重复挂失败
            try:
                existing = client.get_order(plan.symbol, client_order_id=sl_cid)
                if str(existing.get("status") or "") == "NEW":
                    sl_order = existing
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1.0)
    if sl_order is None:
        flatten = _flatten_position(client, plan, filled)
        msg = f"止损单挂单失败（{last_exc}），已立即市价平仓防裸仓"
        if isinstance(flatten, dict) and flatten.get("error"):
            msg += f"；但平仓也失败：{flatten['error']} —— 请立刻到币安手动处理！"
        _update_trade_fields(
            tid, status="flattened", error=str(last_exc), flatten=flatten, closed_at=_now_iso()
        )
        log_event("sl_failed_flatten", tid, error=str(last_exc), flatten=flatten)
        return {"ok": False, "message": msg}

    # TP split recomputed from actual filled quantity
    tp_errors: list[str] = []
    tp_orders: list[dict[str, Any]] = []
    try:
        filters = client.get_exchange_filters(plan.symbol)
        filled_d = round_qty_down(filled, filters.step_size)
        half_d = round_qty_down(float(filled_d) / 2.0, filters.step_size)
        rem_d = filled_d - half_d
        split_ok = (
            half_d > 0
            and rem_d > 0
            and float(half_d) >= filters.min_qty
            and float(rem_d) >= filters.min_qty
            and float(half_d) * plan.take_profit_1 >= filters.min_notional
            and float(rem_d) * plan.take_profit_2 >= filters.min_notional
        )
        tp_legs: list[tuple[str, str, str]] = []
        if split_ok:
            tp_legs.append((dec_str(half_d), plan.tp1_price_str, f"pa-{tid}-tp1"))
            tp_legs.append((dec_str(rem_d), plan.tp2_price_str, f"pa-{tid}-tp2"))
        else:
            tp_legs.append((dec_str(filled_d), plan.tp1_price_str, f"pa-{tid}-tp1"))
    except Exception as exc:  # noqa: BLE001
        tp_errors.append(f"TP 计算失败: {exc}")
        tp_legs = []

    for qty_str, tp_price_str, cid in tp_legs:
        try:
            tp_order = client.place_take_profit(
                symbol=plan.symbol,
                direction=plan.direction,
                stop_price=tp_price_str,
                quantity=qty_str,
                client_order_id=cid,
            )
            tp_orders.append(tp_order)
        except Exception as exc:  # noqa: BLE001
            tp_errors.append(f"{cid}: {exc}")
            logger.warning("TP order placement failed: %s", exc)

    _update_trade_fields(
        tid,
        status="open",
        filled_qty=filled,
        sl_order_id=sl_order.get("orderId"),
        tp_orders=[o.get("orderId") for o in tp_orders],
        tp_errors=tp_errors,
        opened_at=_now_iso(),
    )
    log_event(
        "bracket_placed",
        tid,
        filled_qty=filled,
        sl=sl_order,
        tp_orders=tp_orders,
        tp_errors=tp_errors,
    )
    msg = f"成交 {filled:g}，止损 {plan.stop_loss_str} 已挂"
    if tp_orders:
        msg += f"，止盈单 {len(tp_orders)} 笔已挂"
    if tp_errors:
        msg += f"；部分止盈挂单失败：{'; '.join(tp_errors)}"
    return {"ok": True, "message": msg, "sl": sl_order, "tp_orders": tp_orders, "tp_errors": tp_errors}


def _flatten_position(
    client: BinanceFuturesClient,
    plan: TradePlan,
    quantity: float,
) -> dict[str, Any]:
    try:
        filters = client.get_exchange_filters(plan.symbol)
        qty_d = round_qty_down(quantity, filters.step_size)
        if qty_d <= 0:
            return {"error": "可平数量为 0"}
        order = client.close_position_market(
            symbol=plan.symbol,
            direction=plan.direction,
            quantity=dec_str(qty_d),
            client_order_id=f"pa-{plan.trade_id}-flat",
        )
        return {"order": order}
    except Exception as exc:  # noqa: BLE001
        logger.error("Emergency flatten failed: %s", exc)
        return {"error": str(exc)}


# ── pending-entry monitor ─────────────────────────────────────────────────────


def _ensure_monitor(trade_id: str, cfg: Any) -> None:
    with _MONITOR_LOCK:
        existing = _MONITORS.get(trade_id)
        if existing is not None and existing.is_alive():
            return
        try:
            cfg_snapshot = cfg.model_copy(deep=True)
        except Exception:  # noqa: BLE001
            cfg_snapshot = cfg
        thread = threading.Thread(
            target=_monitor_entry_loop,
            args=(trade_id, cfg_snapshot),
            daemon=True,
            name=f"binance-trade-{trade_id[:8]}",
        )
        _MONITORS[trade_id] = thread
        thread.start()


def _executed_qty(order: dict[str, Any]) -> float:
    try:
        return float(order.get("executedQty") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _open_position_qty(client: Any, symbol: str, direction: str | None = None) -> float:
    """Absolute size of an open position matching *direction* (fallback fill check)."""
    try:
        positions = client.get_positions()
    except Exception:  # noqa: BLE001
        return 0.0
    for p in positions:
        if str(p.get("symbol") or "").upper() != symbol.upper():
            continue
        try:
            amt = float(p.get("position_amt") or 0.0)
        except (TypeError, ValueError):
            continue
        if direction == "做多" and amt > 0:
            return amt
        if direction == "做空" and amt < 0:
            return abs(amt)
        if direction is None and abs(amt) > 0:
            return abs(amt)
    return 0.0


def _settle_terminal_entry(client: BinanceFuturesClient, trade_id: str, order: dict[str, Any]) -> str:
    """Apply an exchange-terminal entry order state to the local trade record.

    Any positive executedQty (full fill, or partial fill followed by cancel/expiry)
    must receive protection orders; only a zero-fill terminal state is a plain cancel.
    """
    status = str(order.get("status") or "")
    filled = _executed_qty(order)
    if status == "FILLED" and filled > 0:
        _finalize_entry_fill(client, trade_id, filled)
        return "filled"
    if filled > 0:
        bracket = _finalize_entry_fill(client, trade_id, filled)
        log_event(
            "entry_terminal_with_fill",
            trade_id,
            status=status,
            filled=filled,
            ok=bool(bracket.get("ok")),
            message=bracket.get("message"),
        )
        return "partial_filled"
    _update_trade_fields(
        trade_id,
        status="entry_canceled",
        entry_order_status=status,
        closed_at=_now_iso(),
    )
    log_event("entry_canceled", trade_id, status=status)
    return "canceled"


def _monitor_entry_loop(trade_id: str, cfg: Any) -> None:
    client: BinanceFuturesClient | None = None
    errors = 0
    not_found = 0
    while True:
        trade = get_trade(trade_id)
        if not trade or trade.get("status") not in ("entry_pending", "entry_submitting"):
            break
        symbol = str(trade.get("plan", {}).get("symbol") or "")
        delay = 2.0
        try:
            if client is None:
                client = make_client(cfg)
            order_id = trade.get("entry_order_id")
            cid = str(trade.get("entry_client_order_id") or "")
            try:
                if order_id is not None:
                    order = client.get_order(symbol, order_id=int(order_id))
                else:
                    order = client.get_order(symbol, client_order_id=cid)
            except BinanceApiError as exc:
                if exc.code == -2013:
                    # Algo order may no longer be queryable once triggered; check position directly
                    direction = str((trade.get("plan") or {}).get("direction") or "")
                    pos_qty = _open_position_qty(client, symbol, direction)
                    if pos_qty > 0:
                        _finalize_entry_fill(client, trade_id, pos_qty)
                        break
                    not_found += 1
                    if not_found >= 10 and order_id is not None and cid:
                        # 订单号查不到时退回用 clientOrderId 再确认一次，避免误判失联
                        try:
                            order = client.get_order(symbol, client_order_id=cid)
                        except BinanceApiError:
                            order = None
                        if order is not None:
                            not_found = 0
                        else:
                            _update_trade_fields(
                                trade_id, status="entry_unknown", error=str(exc), closed_at=_now_iso()
                            )
                            log_event("entry_unknown", trade_id, error=str(exc))
                            break
                    elif not_found >= 10:
                        _update_trade_fields(
                            trade_id, status="entry_unknown", error=str(exc), closed_at=_now_iso()
                        )
                        log_event("entry_unknown", trade_id, error=str(exc))
                        break
                    else:
                        time.sleep(3.0)
                        continue
                else:
                    raise
            errors = 0
            not_found = 0
            status = str(order.get("status") or "")
            if status == "FILLED":
                filled = _executed_qty(order)
                if filled <= 0:
                    filled = _open_position_qty(client, symbol, str((trade.get("plan") or {}).get("direction") or ""))
                if filled <= 0:
                    filled = float(trade["plan"].get("quantity") or 0.0)
                _finalize_entry_fill(client, trade_id, filled)
                break
            if status in ("CANCELED", "EXPIRED", "REJECTED", "EXPIRED_IN_MATCH"):
                _settle_terminal_entry(client, trade_id, order)
                break
            _update_trade_fields(trade_id, entry_order_status=status)
            delay = 2.0 if status in ("NEW", "PARTIALLY_FILLED") else 5.0
        except Exception as exc:  # noqa: BLE001
            errors += 1
            logger.warning("Trade monitor %s error: %s", trade_id, exc)
            delay = min(5.0 * errors, 30.0)
        time.sleep(delay)


def resume_pending_trades(cfg: Any) -> None:
    """Resume monitoring of pending entry orders after app restart (called at startup)."""
    try:
        if not getattr(cfg, "enabled", False):
            return
        if not bool(getattr(cfg, "paper_mode", False)):
            if bool(getattr(cfg, "testnet", False)):
                key_ok = bool(
                    getattr(cfg, "testnet_api_key_enc", "")
                    and getattr(cfg, "testnet_api_secret_enc", "")
                )
            else:
                key_ok = bool(getattr(cfg, "api_key_enc", "") and getattr(cfg, "api_secret_enc", ""))
            if not key_ok:
                return
        state = _load_state()
        for tid, trade in state.get("trades", {}).items():
            status = trade.get("status")
            if status in ("entry_pending", "entry_submitting"):
                logger.info("Resuming pending auto-trade monitor: %s", tid)
                _ensure_monitor(tid, cfg)
            elif status == "bracketing":
                # 上次进程在挂保护单中途退出：退回监控态，由监控线程按真实订单状态重新补挂
                logger.info("Recovering interrupted bracket for trade: %s", tid)
                _update_trade_fields(tid, status="entry_pending", recovered_from="bracketing")
                _ensure_monitor(tid, cfg)
    except Exception as exc:  # noqa: BLE001
        logger.warning("resume_pending_trades failed: %s", exc)


# ── emergency close-all ───────────────────────────────────────────────────────


def emergency_close_all(cfg: Any) -> list[str]:
    """Cancel symbol orders and market-close every open position."""
    results: list[str] = []
    try:
        client = make_client(cfg)
        positions = client.get_positions()
    except Exception as exc:  # noqa: BLE001
        return [f"操作失败：{exc}"]
    whitelist = set(parse_symbol_whitelist(getattr(cfg, "symbols", "")))
    if whitelist:
        positions = [p for p in positions if str(p.get("symbol") or "").upper() in whitelist]
    if not positions:
        return ["白名单内当前无持仓"]
    for pos in positions:
        sym = pos["symbol"]
        amt = float(pos["position_amt"])
        direction = "做多" if amt > 0 else "做空"
        try:
            client.cancel_all_orders(sym)
        except Exception as exc:  # noqa: BLE001
            results.append(f"{sym}: 撤单警告 {exc}")
        try:
            filters = client.get_exchange_filters(sym)
            qty_d = round_qty_down(abs(amt), filters.step_size)
            if qty_d <= 0:
                results.append(f"{sym}: 持仓数量过小无法平仓")
                continue
            client.close_position_market(
                symbol=sym,
                direction=direction,
                quantity=dec_str(qty_d),
                client_order_id=f"pa-flat-{uuid.uuid4().hex[:12]}",
            )
            results.append(f"{sym}: 已市价平仓 {dec_str(qty_d)}")
            log_event("emergency_flatten", symbol=sym, qty=dec_str(qty_d), direction=direction)
        except Exception as exc:  # noqa: BLE001
            results.append(f"{sym}: 平仓失败 {exc}")
    return results


# ── external bridge helpers (used by Self-Evolving integration) ───────────────


def cancel_pending_trade(cfg: Any, trade_id: str) -> str:
    """Cancel a still-pending entry order placed for *trade_id*.

    The order may fill (fully or partially) while the cancel is in flight; the
    final exchange-reported order state decides whether protection orders must
    be placed for the executed quantity instead of marking the trade canceled.
    """
    trade = get_trade(trade_id)
    if not trade:
        return f"未找到交易记录 {trade_id}"
    if trade.get("status") not in ("entry_pending", "entry_submitting", "entry_unknown"):
        return f"当前状态 {trade.get('status')}，无需撤单"
    plan = TradePlan.from_dict(trade["plan"])
    client = make_client(cfg)
    oid = trade.get("entry_order_id")
    cid = str(trade.get("entry_client_order_id") or "")

    def _query() -> dict[str, Any] | None:
        try:
            if oid is not None:
                return client.get_order(plan.symbol, order_id=int(oid))
            return client.get_order(plan.symbol, client_order_id=cid)
        except BinanceApiError as exc:
            if exc.code == -2013 and oid is not None and cid:
                try:
                    return client.get_order(plan.symbol, client_order_id=cid)
                except BinanceApiError:
                    return None
            if exc.code == -2013:
                return None
            raise

    order = _query()
    if order is None:
        pos_qty = _open_position_qty(client, plan.symbol, plan.direction)
        if pos_qty > 0:
            bracket = _finalize_entry_fill(client, trade_id, pos_qty)
            log_event(
                "cancel_found_filled_by_position",
                trade_id,
                symbol=plan.symbol,
                filled=pos_qty,
                ok=bool(bracket.get("ok")),
                message=bracket.get("message"),
            )
            return f"入口单已成交（撤单竞态），不再撤单：{bracket.get('message', '')}"
    if order is not None:
        status = str(order.get("status") or "")
        filled = _executed_qty(order)
        if status == "FILLED":
            filled = filled or plan.quantity
            bracket = _finalize_entry_fill(client, trade_id, filled)
            log_event(
                "cancel_found_filled",
                trade_id,
                symbol=plan.symbol,
                filled=filled,
                ok=bool(bracket.get("ok")),
                message=bracket.get("message"),
            )
            return f"入口单已成交（撤单竞态），不再撤单：{bracket.get('message', '')}"
        if status in ("CANCELED", "EXPIRED", "REJECTED", "EXPIRED_IN_MATCH"):
            _settle_terminal_entry(client, trade_id, order)
            return f"入口单已是 {status}，已按实际成交情况处理"

    try:
        if oid is not None:
            client.cancel_order(plan.symbol, order_id=int(oid))
        else:
            client.cancel_order(plan.symbol, client_order_id=cid)
    except BinanceApiError as exc:
        if exc.code not in (-2011, -2013):
            raise
        log_event("cancel_order_not_cancelable", trade_id, code=exc.code, error=str(exc))

    # 撤单后再查一次最终状态：与撤单赛跑的成交仍须按 executedQty 补挂保护单
    order = _query()
    if order is None:
        pos_qty = _open_position_qty(client, plan.symbol, plan.direction)
        if pos_qty > 0:
            bracket = _finalize_entry_fill(client, trade_id, pos_qty)
            log_event(
                "cancel_raced_with_fill_by_position",
                trade_id,
                symbol=plan.symbol,
                filled=pos_qty,
                ok=bool(bracket.get("ok")),
                message=bracket.get("message"),
            )
            return f"撤单时发现已成交 {pos_qty:g}，已补挂保护单：{bracket.get('message', '')}"
        _update_trade_fields(
            trade_id,
            status="entry_unknown",
            error="撤单后无法确认订单状态",
            closed_at=_now_iso(),
        )
        log_event("cancel_unknown", trade_id, symbol=plan.symbol)
        return f"已发出撤销请求但无法确认 {plan.symbol} 入口单状态，请检查持仓与委托"
    status = str(order.get("status") or "")
    filled = _executed_qty(order)
    if status in ("CANCELED", "EXPIRED", "REJECTED", "EXPIRED_IN_MATCH", "FILLED"):
        if filled > 0:
            filled = filled or plan.quantity
            bracket = _finalize_entry_fill(client, trade_id, filled)
            log_event(
                "cancel_raced_with_fill",
                trade_id,
                status=status,
                filled=filled,
                ok=bool(bracket.get("ok")),
                message=bracket.get("message"),
            )
            return f"撤单时发现已成交 {filled:g}，已补挂保护单：{bracket.get('message', '')}"
        _update_trade_fields(
            trade_id,
            status="entry_canceled",
            entry_order_status=status,
            closed_at=_now_iso(),
        )
        log_event("cancel_pending_by_bridge", trade_id, symbol=plan.symbol)
        return f"已撤销 {plan.symbol} 未成交入口单"
    _update_trade_fields(trade_id, entry_order_status=status)
    return f"撤单请求已发送，{plan.symbol} 入口单仍处于 {status}，继续监控"


def _replace_stop_loss(
    client: Any,
    trade_id: str,
    plan: TradePlan,
    new_sl: Decimal,
    remaining: Decimal,
) -> tuple[str, str]:
    """Swap the open trade's protective SL order to *new_sl*; never leave the position unprotected.

    Returns (status, message): status in ("replaced", "restored", "flattened", "flatten_failed").
    """
    trade = get_trade(trade_id) or {}
    old_sl_id = trade.get("sl_order_id")
    old_plan = trade.get("plan") or {}
    old_sl_str = str(old_plan.get("stop_loss_str") or plan.stop_loss_str)
    stamp = int(time.time() * 1000) % 100000000

    if old_sl_id is not None:
        try:
            client.cancel_order(plan.symbol, order_id=int(old_sl_id))
        except BinanceApiError as exc:
            if exc.code not in (-2011, -2013):
                logger.warning("cancel old SL %s failed: %s", old_sl_id, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("cancel old SL %s failed: %s", old_sl_id, exc)

    new_order = None
    last_exc: Exception | None = None
    for _ in range(3):
        try:
            new_order = client.place_stop_loss(
                symbol=plan.symbol,
                direction=plan.direction,
                stop_price=dec_str(new_sl),
                client_order_id=f"pa-{trade_id}-sl{stamp}"[:36],
            )
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            time.sleep(1.0)
    if new_order is not None:
        with _STATE_LOCK:
            state = _load_state()
            t = state["trades"].get(trade_id)
            if t is not None:
                t["sl_order_id"] = new_order.get("orderId")
                t["plan"]["stop_loss"] = float(new_sl)
                t["plan"]["stop_loss_str"] = dec_str(new_sl)
                _save_state(state)
        return "replaced", f"止损已更新为 {dec_str(new_sl)}"

    restore = None
    try:
        restore = client.place_stop_loss(
            symbol=plan.symbol,
            direction=plan.direction,
            stop_price=old_sl_str,
            client_order_id=f"pa-{trade_id}-slr{stamp}"[:36],
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("restore old SL failed: %s", exc)
    if restore is not None:
        _update_trade_fields(trade_id, sl_order_id=restore.get("orderId"))
        log_event("sl_sync_failed_restored", trade_id, old_sl=old_sl_str, error=str(last_exc))
        return (
            "restored",
            f"止损更新为 {dec_str(new_sl)} 失败（{last_exc}），已恢复原止损 {old_sl_str}",
        )

    flatten = _flatten_position(client, plan, float(remaining))
    ok = isinstance(flatten, dict) and not flatten.get("error")
    fields: dict[str, Any] = {"flatten": flatten, "error": f"stop sync failed: {last_exc}"}
    if ok:
        fields["status"] = "flattened"
        fields["closed_at"] = _now_iso()
    _update_trade_fields(trade_id, **fields)
    log_event("sl_sync_failed_flatten", trade_id, error=str(last_exc), flatten=flatten)
    if ok:
        return "flattened", f"止损更新失败（{last_exc}）且无法恢复，已市价平仓防裸仓"
    return (
        "flatten_failed",
        f"止损更新失败（{last_exc}）且恢复/平仓均失败：{flatten.get('error')}，请立即到币安手动处理！",
    )


def sync_take_profits(
    cfg: Any,
    trade_id: str,
    tp1_price: float,
    tp2_price: float,
    half_closed: bool,
    sl_price: float | None = None,
) -> str:
    """Replace protective TP (and optionally SL) orders of an open trade with new targets."""
    trade = get_trade(trade_id)
    if not trade:
        return f"未找到交易记录 {trade_id}"
    if trade.get("status") != "open":
        return f"当前状态 {trade.get('status')}，跳过止盈同步"
    plan = TradePlan.from_dict(trade["plan"])
    client = make_client(cfg)
    is_long = plan.direction == "做多"
    positions = [
        p for p in client.get_positions()
        if p["symbol"] == plan.symbol and (p["position_amt"] > 0) == is_long
    ]
    if not positions:
        return f"{plan.symbol} 已无持仓，跳过止盈同步"
    remaining = sum(abs(p["position_amt"]) for p in positions)
    filters = client.get_exchange_filters(plan.symbol)
    rem_d = round_qty_down(remaining, filters.step_size)
    if rem_d <= 0:
        return "剩余持仓数量过小，跳过止盈同步"
    tp1_d = round_price_to_tick(tp1_price, filters.tick_size)
    tp2_d = round_price_to_tick(tp2_price, filters.tick_size)
    errors: list[str] = []

    new_sl_d: Decimal | None = None
    if sl_price is not None and float(sl_price) > 0:
        cand = round_price_to_tick(sl_price, filters.tick_size)
        try:
            market = float(client.get_ticker_price(plan.symbol))
        except Exception as exc:  # noqa: BLE001
            market = 0.0
            logger.warning("SL sync: ticker fetch failed: %s", exc)
        if market <= 0:
            errors.append("SL跳过：无法获取现价")
        elif (is_long and float(cand) >= market) or ((not is_long) and float(cand) <= market):
            errors.append(f"SL跳过：新止损 {dec_str(cand)} 不在现价 {market:g} 的保护侧")
        else:
            sl_status, sl_msg = _replace_stop_loss(client, trade_id, plan, cand, rem_d)
            if sl_status == "replaced":
                new_sl_d = cand
            else:
                errors.append(sl_msg)
                if sl_status in ("flattened", "flatten_failed"):
                    log_event("tp_sync_aborted_sl_failure", trade_id, sl_msg=sl_msg)
                    return sl_msg

    for oid in trade.get("tp_orders") or []:
        try:
            client.cancel_order(plan.symbol, order_id=int(oid))
        except BinanceApiError as exc:
            if exc.code not in (-2011, -2013):
                logger.warning("cancel old TP failed: %s", exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("cancel old TP failed: %s", exc)

    legs: list[tuple[str, str, str]] = []
    if half_closed:
        legs.append((dec_str(rem_d), dec_str(tp2_d), "2"))
    else:
        half_d = round_qty_down(float(rem_d) / 2.0, filters.step_size)
        rest_d = rem_d - half_d
        split_ok = (
            half_d > 0
            and rest_d > 0
            and float(half_d) >= filters.min_qty
            and float(rest_d) >= filters.min_qty
            and float(half_d) * float(tp1_d) >= filters.min_notional
            and float(rest_d) * float(tp2_d) >= filters.min_notional
        )
        if split_ok:
            legs.append((dec_str(half_d), dec_str(tp1_d), "1"))
            legs.append((dec_str(rest_d), dec_str(tp2_d), "2"))
        else:
            legs.append((dec_str(rem_d), dec_str(tp1_d), "1"))

    new_ids: list[Any] = []
    stamp = int(time.time() * 1000) % 100000000
    for qty_s, px_s, suffix in legs:
        cid = f"pa-{trade_id}-t{suffix}{stamp}"[:36]
        try:
            order = client.place_take_profit(
                symbol=plan.symbol,
                direction=plan.direction,
                stop_price=px_s,
                quantity=qty_s,
                client_order_id=cid,
            )
            new_ids.append(order.get("orderId"))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"TP{suffix}: {exc}")

    with _STATE_LOCK:
        state = _load_state()
        t = state["trades"].get(trade_id)
        if t is not None:
            t["tp_orders"] = new_ids
            t["plan"]["take_profit_1"] = float(tp1_d)
            t["plan"]["take_profit_2"] = float(tp2_d)
            t["plan"]["tp1_price_str"] = dec_str(tp1_d)
            t["plan"]["tp2_price_str"] = dec_str(tp2_d)
            if new_sl_d is not None:
                t["plan"]["stop_loss"] = float(new_sl_d)
                t["plan"]["stop_loss_str"] = dec_str(new_sl_d)
            _save_state(state)
    log_event(
        "tp_synced_by_bridge",
        trade_id,
        tp1=dec_str(tp1_d),
        tp2=dec_str(tp2_d),
        sl=dec_str(new_sl_d) if new_sl_d is not None else None,
        half_closed=half_closed,
        order_ids=new_ids,
        errors=errors,
    )
    msg = f"止盈已同步 TP1={dec_str(tp1_d)} TP2={dec_str(tp2_d)}"
    if new_sl_d is not None:
        msg += f" 止损={dec_str(new_sl_d)}"
    if errors:
        msg += f"（部分失败：{'; '.join(errors)}）"
    return msg


def close_tracked_trade(cfg: Any, trade_id: str, reason: str = "bridge_episode_done") -> str:
    """Cancel protection orders and flatten the remaining position of *trade_id*."""
    trade = get_trade(trade_id)
    if not trade:
        return f"未找到交易记录 {trade_id}"
    status = trade.get("status")
    if status in ("entry_pending", "entry_submitting"):
        msg = cancel_pending_trade(cfg, trade_id)
        latest = get_trade(trade_id) or {}
        if latest.get("status") == "open":
            return f"{msg}；{close_tracked_trade(cfg, trade_id, reason=reason)}"
        return msg
    if status != "open":
        return f"当前状态 {status}，无需平仓"
    plan = TradePlan.from_dict(trade["plan"])
    client = make_client(cfg)
    tracked_ids = [trade.get("sl_order_id")] + list(trade.get("tp_orders") or [])
    for oid in tracked_ids:
        if oid is None:
            continue
        try:
            client.cancel_order(plan.symbol, order_id=int(oid))
        except BinanceApiError as exc:
            if exc.code not in (-2011, -2013):
                logger.warning("cancel tracked order %s failed: %s", oid, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("cancel tracked order %s failed: %s", oid, exc)

    is_long = plan.direction == "做多"
    matching = [
        p for p in client.get_positions()
        if p["symbol"] == plan.symbol and (p["position_amt"] > 0) == is_long
    ]
    detail = "已无剩余持仓"
    close_order_id: Any = None
    if matching:
        qty = sum(abs(p["position_amt"]) for p in matching)
        filters = client.get_exchange_filters(plan.symbol)
        qty_d = round_qty_down(qty, filters.step_size)
        if qty_d > 0:
            close_order = client.close_position_market(
                symbol=plan.symbol,
                direction=plan.direction,
                quantity=dec_str(qty_d),
                client_order_id=f"pa-{trade_id}-end-{int(time.time()) % 100000}"[:36],
            )
            if isinstance(close_order, dict):
                close_order_id = close_order.get("orderId")
            detail = f"已市价平仓 {dec_str(qty_d)}"
    fields: dict[str, Any] = {
        "status": "closed", "closed_at": _now_iso(), "close_reason": reason
    }
    if close_order_id is not None:
        fields["close_order_id"] = close_order_id
    _update_trade_fields(trade_id, **fields)
    log_event("closed_by_bridge", trade_id, reason=reason, detail=detail)
    return f"{plan.symbol} {detail}，保护单已撤"
