"""Paper-account PnL analytics: per-symbol stats, daily PnL, equity curve, events.

Data source: records/auto_trade/paper_state.json (+ live mark-to-market via
PaperClient for unrealized PnL). Run: python -m pa_agent.util.pnl_stats
"""
from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from pa_agent.config.paths import PROJECT_ROOT

PAPER_STATE_PATH = PROJECT_ROOT / "records" / "auto_trade" / "paper_state.json"
_BJ = ZoneInfo("Asia/Shanghai")
_INCOME_CACHE: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_INCOME_CACHE_LOCK = threading.Lock()
_INCOME_CACHE_TTL_S = 60.0


def fetch_whitelist_income(
    client: Any,
    whitelist: list[str] | tuple[str, ...],
    *,
    days: int = 30,
    ttl: float = _INCOME_CACHE_TTL_S,
) -> list[dict[str, Any]]:
    """Synthetic income rows (REALIZED_PNL / COMMISSION) for this system's pa- orders only."""
    syms = tuple(sorted({str(s).strip().upper() for s in (whitelist or []) if str(s).strip()}))
    try:
        from pa_agent.util.pnl_reset import reset_at_ms as _reset_at_ms

        baseline_ms = int(_reset_at_ms() or 0)
    except Exception:  # noqa: BLE001
        baseline_ms = 0
    key = (str(getattr(client, "_base", "")), syms, int(days))
    now = time.time()
    with _INCOME_CACHE_LOCK:
        cached = _INCOME_CACHE.get(key)
        if cached is not None and now - cached[0] < ttl:
            rows = list(cached[1])
            if baseline_ms > 0:
                rows = [r for r in rows if int(r.get("time") or 0) >= baseline_ms]
            return rows
    now_ms = int(now * 1000)
    start_ms = now_ms - int(days) * 86400 * 1000
    rows: list[dict[str, Any]] = []
    try:
        if syms and hasattr(client, "get_all_orders_paginated") and hasattr(client, "get_user_trades_paginated"):
            earliest: dict[str, int] = {}
            try:
                from pa_agent.trading import auto_trade

                state = auto_trade._load_state()
                for tr in (state.get("trades") or {}).values():
                    if not isinstance(tr, dict):
                        continue
                    sym = str((tr.get("plan") or {}).get("symbol") or "").upper()
                    if sym not in syms:
                        continue
                    ts = 0
                    raw_ts = tr.get("created_at")
                    if isinstance(raw_ts, str) and raw_ts:
                        try:
                            dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
                            ts = int(dt.timestamp() * 1000)
                        except ValueError:
                            ts = 0
                    if ts > 0:
                        earliest[sym] = min(earliest.get(sym, ts), ts)
            except Exception:  # noqa: BLE001
                earliest = {}
            window_ms = 7 * 86400 * 1000 - 1000
            for sym in syms:
                if sym not in earliest:
                    continue
                sym_start = max(start_ms, earliest[sym] - 3600_000)
                w_start = sym_start
                while w_start <= now_ms:
                    w_end = min(now_ms, w_start + window_ms)
                    orders = client.get_all_orders_paginated(
                        sym, start_time_ms=w_start, end_time_ms=w_end
                    )
                    own_orders = {
                        int(o.get("orderId"))
                        for o in orders
                        if str(o.get("clientOrderId") or "").startswith("pa-")
                        and o.get("orderId") is not None
                    }
                    if own_orders:
                        trades = client.get_user_trades_paginated(
                            sym, start_time_ms=w_start, end_time_ms=w_end
                        )
                        for t in trades:
                            try:
                                if int(t.get("orderId") or 0) not in own_orders:
                                    continue
                                t_ms = int(t.get("time") or 0)
                                realized = float(t.get("realizedPnl") or 0.0)
                                if realized:
                                    rows.append(
                                        {
                                            "symbol": sym,
                                            "incomeType": "REALIZED_PNL",
                                            "income": str(realized),
                                            "time": t_ms,
                                            "tradeId": str(t.get("id") or ""),
                                        }
                                    )
                                commission = float(t.get("commission") or 0.0)
                                if commission:
                                    rows.append(
                                        {
                                            "symbol": sym,
                                            "incomeType": "COMMISSION",
                                            "income": str(-abs(commission)),
                                            "time": t_ms,
                                            "tradeId": str(t.get("id") or ""),
                                        }
                                    )
                            except (TypeError, ValueError):
                                continue
                    if w_end >= now_ms:
                        break
                    w_start = w_end + 1
        else:
            rows = client.get_income_history(start_time_ms=start_ms, end_time_ms=now_ms, limit=1000)
    except Exception:  # noqa: BLE001
        if cached is not None:
            return cached[1]
        raise
    raw_rows = list(rows)
    with _INCOME_CACHE_LOCK:
        _INCOME_CACHE[key] = (now, raw_rows)
    if baseline_ms > 0:
        rows = [r for r in raw_rows if int(r.get("time") or 0) >= baseline_ms]
    return rows


def _day_str(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, _BJ).strftime("%Y-%m-%d")


def _time_str(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, _BJ).strftime("%m-%d %H:%M")


def _ratio_or_none(gross_profit: float, gross_loss: float) -> float | None:
    if gross_loss < 0:
        return round(gross_profit / abs(gross_loss), 3)
    return None


def build_pnl_report(positions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Aggregate per-symbol / daily / event-level PnL from the paper account."""
    empty: dict[str, Any] = {
        "available": False,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "totals": {},
        "per_symbol": [],
        "daily": [],
        "curve": [],
        "events": [],
    }
    if not PAPER_STATE_PATH.exists():
        return empty
    try:
        state = json.loads(PAPER_STATE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return empty
    initial = float(state.get("initial_balance", 0.0) or 0.0)
    balance = float(state.get("balance", 0.0) or 0.0)
    income = sorted(
        (state.get("income") or []), key=lambda x: int(x.get("time") or 0)
    )

    if positions is None:
        try:
            from pa_agent.trading import paper_broker

            positions = paper_broker.PaperClient(initial or 10000.0).get_positions()
        except Exception:  # noqa: BLE001
            positions = []
    positions = positions or []

    per: dict[str, dict[str, Any]] = {}

    def _ensure(symbol: str) -> dict[str, Any]:
        return per.setdefault(
            symbol,
            {
                "symbol": symbol,
                "realized": 0.0,
                "unrealized": 0.0,
                "total": 0.0,
                "events": 0,
                "wins": 0,
                "losses": 0,
                "gross_profit": 0.0,
                "gross_loss": 0.0,
                "pending": 0,
                "open_qty": 0.0,
                "open_entry": 0.0,
            },
        )

    events: list[dict[str, Any]] = []
    for item in income:
        sym = str(item.get("symbol") or "?")
        val = float(item.get("income") or 0.0)
        ts = int(item.get("time") or 0)
        rec = _ensure(sym)
        rec["realized"] += val
        rec["events"] += 1
        if val > 0:
            rec["wins"] += 1
            rec["gross_profit"] += val
        elif val < 0:
            rec["losses"] += 1
            rec["gross_loss"] += val
        events.append(
            {"time": ts, "time_str": _time_str(ts), "symbol": sym,
             "symbol_short": sym.replace("USDT", ""), "pnl": round(val, 2)}
        )

    for p in positions:
        sym = str(p.get("symbol") or "?")
        rec = _ensure(sym)
        rec["unrealized"] += float(p.get("unrealized_pnl") or 0.0)
        rec["open_qty"] += float(p.get("position_amt") or 0.0)
        if not rec["open_entry"]:
            rec["open_entry"] = float(p.get("entry_price") or 0.0)

    for o in (state.get("orders") or {}).values():
        if (
            o.get("status") == "NEW"
            and not o.get("reduceOnly")
            and not o.get("closePosition")
            and o.get("type") in ("LIMIT", "STOP_MARKET")
        ):
            sym = str(o.get("symbol") or "?")
            _ensure(sym)["pending"] += 1

    per_list: list[dict[str, Any]] = []
    for rec in per.values():
        n = rec["events"]
        wins = rec["wins"]
        losses = rec["losses"]
        rec["total"] = rec["realized"] + rec["unrealized"]
        rec["win_rate"] = round(wins / n * 100.0, 1) if n else None
        rec["avg_win"] = rec["gross_profit"] / wins if wins else 0.0
        rec["avg_loss"] = rec["gross_loss"] / losses if losses else 0.0
        rec["profit_factor"] = _ratio_or_none(rec["gross_profit"], rec["gross_loss"])
        for k in ("realized", "unrealized", "total", "gross_profit", "gross_loss",
                  "avg_win", "avg_loss"):
            rec[k] = round(float(rec[k]), 2)
        per_list.append(rec)
    per_list.sort(key=lambda r: r["total"], reverse=True)

    daily_map: dict[str, float] = defaultdict(float)
    daily_cnt: dict[str, int] = defaultdict(int)
    for e in events:
        day = _day_str(e["time"])
        daily_map[day] += e["pnl"]
        daily_cnt[day] += 1
    daily = [
        {"day": d, "pnl": round(daily_map[d], 2), "events": daily_cnt[d]}
        for d in sorted(daily_map)
    ]

    curve: list[dict[str, Any]] = []
    cum = 0.0
    for e in events:
        cum += e["pnl"]
        curve.append(
            {"time": e["time"], "time_str": e["time_str"], "cum": round(cum, 2)}
        )

    peak = 0.0
    max_dd = 0.0
    for pt in curve:
        peak = max(peak, pt["cum"])
        max_dd = min(max_dd, pt["cum"] - peak)

    realized_total = sum(r["realized"] for r in per_list)
    unreal_total = sum(r["unrealized"] for r in per_list)
    equity = balance + unreal_total
    gross_profit = sum(r["gross_profit"] for r in per_list)
    gross_loss = sum(r["gross_loss"] for r in per_list)
    total_events = len(events)
    wins_total = sum(1 for e in events if e["pnl"] > 0)
    totals = {
        "initial": round(initial, 2),
        "balance": round(balance, 2),
        "unrealized": round(unreal_total, 2),
        "equity": round(equity, 2),
        "realized": round(realized_total, 2),
        "trade_pnl": round(equity - initial, 2),
        "events": total_events,
        "wins": wins_total,
        "losses": sum(1 for e in events if e["pnl"] < 0),
        "win_rate": round(wins_total / total_events * 100.0, 1) if total_events else None,
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "avg_win": round(gross_profit / wins_total, 2) if wins_total else 0.0,
        "avg_loss": round(gross_loss / (total_events - wins_total), 2)
        if (total_events - wins_total) else 0.0,
        "profit_factor": _ratio_or_none(gross_profit, gross_loss),
        "max_drawdown": round(max_dd, 2),
    }
    return {
        "available": True,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "totals": totals,
        "per_symbol": per_list,
        "daily": daily,
        "curve": curve,
        "events": events,
    }


_TRADING_INCOME_TYPES = {
    "REALIZED_PNL", "FUNDING_FEE", "COMMISSION", "COMMISSION_REBATE",
    "INSURANCE_CLEAR", "AUTO_EXCHANGE", "DELIVERED_SETTLE",
    "SESSION_SETTLE_PROFIT", "FEE_REFUND",
}


def build_live_pnl_report(cfg: Any) -> dict[str, Any]:
    """Live / testnet PnL report scoped to the strategy whitelist (last 30 days income)."""
    from concurrent.futures import ThreadPoolExecutor

    from pa_agent.trading.auto_trade import make_client, parse_symbol_whitelist

    client = make_client(cfg)
    whitelist = parse_symbol_whitelist(getattr(cfg, "symbols", ""))
    wl = set(whitelist)

    def _in_scope(sym: Any) -> bool:
        return (not wl) or (str(sym or "").upper() in wl)

    def _fetch_positions() -> list[dict[str, Any]]:
        return [p for p in client.get_positions() if _in_scope(p.get("symbol"))]

    def _fetch_orders() -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for _sym in (whitelist or [None]):
            rows.extend(o for o in client.get_open_orders(_sym) if _in_scope(o.get("symbol")))
        return rows

    def _fetch_income() -> list[dict[str, Any]]:
        try:
            return fetch_whitelist_income(client, whitelist, days=30)
        except Exception:  # noqa: BLE001
            return []

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="pnl-live") as pool:
        f_bal = pool.submit(client.get_usdt_balance)
        f_pos = pool.submit(_fetch_positions)
        f_ord = pool.submit(_fetch_orders)
        f_inc = pool.submit(_fetch_income)
        bal = f_bal.result()
        positions_raw = f_pos.result()
        orders_raw = f_ord.result()
        incomes = f_inc.result()
    balance = float(bal.get("balance") or 0.0)

    per: dict[str, dict[str, Any]] = {}

    def _ensure(sym: str) -> dict[str, Any]:
        return per.setdefault(
            sym,
            {"symbol": sym, "realized": 0.0, "unrealized": 0.0, "total": 0.0,
             "events": 0, "wins": 0, "losses": 0, "gross_profit": 0.0,
             "gross_loss": 0.0, "pending": 0, "open_qty": 0.0, "open_entry": 0.0},
        )

    events: list[dict[str, Any]] = []
    daily_map: dict[str, float] = defaultdict(float)
    daily_cnt: dict[str, int] = defaultdict(int)
    for it in incomes:
        typ = str(it.get("incomeType") or "").upper()
        if typ not in _TRADING_INCOME_TYPES:
            continue
        sym = str(it.get("symbol") or "?").upper()
        if not _in_scope(sym):
            continue
        try:
            val = float(it.get("income") or 0.0)
        except (TypeError, ValueError):
            continue
        ts = int(it.get("time") or 0)
        rec = _ensure(sym)
        rec["realized"] += val
        if typ == "REALIZED_PNL":
            rec["events"] += 1
            if val > 0:
                rec["wins"] += 1
                rec["gross_profit"] += val
            elif val < 0:
                rec["losses"] += 1
                rec["gross_loss"] += val
            events.append(
                {"time": ts, "time_str": _time_str(ts), "symbol": sym,
                 "symbol_short": sym.replace("USDT", ""), "pnl": round(val, 2)}
            )
            day = _day_str(ts)
            daily_map[day] += val
            daily_cnt[day] += 1

    for p in positions_raw:
        sym = str(p.get("symbol") or "?").upper()
        rec = _ensure(sym)
        rec["unrealized"] += float(p.get("unrealized_pnl") or 0.0)
        rec["open_qty"] += float(p.get("position_amt") or 0.0)
        if not rec["open_entry"]:
            rec["open_entry"] = float(p.get("entry_price") or 0.0)
    for o in orders_raw:
        if (not o.get("reduceOnly") and not o.get("closePosition")
                and o.get("type") in ("LIMIT", "STOP_MARKET")):
            _ensure(str(o.get("symbol") or "?").upper())["pending"] += 1
    for sym in whitelist:
        _ensure(sym)

    per_list: list[dict[str, Any]] = []
    for rec in per.values():
        n = rec["events"]
        wins = rec["wins"]
        losses = rec["losses"]
        rec["total"] = rec["realized"] + rec["unrealized"]
        rec["win_rate"] = round(wins / n * 100.0, 1) if n else None
        rec["avg_win"] = rec["gross_profit"] / wins if wins else 0.0
        rec["avg_loss"] = rec["gross_loss"] / losses if losses else 0.0
        rec["profit_factor"] = _ratio_or_none(rec["gross_profit"], rec["gross_loss"])
        for k in ("realized", "unrealized", "total", "gross_profit", "gross_loss",
                  "avg_win", "avg_loss"):
            rec[k] = round(float(rec[k]), 2)
        rec["open_qty"] = round(float(rec.get("open_qty") or 0.0), 6)
        per_list.append(rec)
    per_list.sort(key=lambda r: r["total"], reverse=True)

    events.sort(key=lambda e: e["time"])
    daily = [{"day": d, "pnl": round(daily_map[d], 2), "events": daily_cnt[d]}
             for d in sorted(daily_map)]
    curve: list[dict[str, Any]] = []
    cum = 0.0
    for e in events:
        cum += e["pnl"]
        curve.append({"time": e["time"], "time_str": e["time_str"], "cum": round(cum, 2)})
    peak = 0.0
    max_dd = 0.0
    for pt in curve:
        peak = max(peak, pt["cum"])
        max_dd = min(max_dd, pt["cum"] - peak)

    realized_total = sum(r["realized"] for r in per_list)
    unreal_total = sum(r["unrealized"] for r in per_list)
    equity = balance + unreal_total
    trade_pnl_total = realized_total + unreal_total
    base_display = None
    try:
        from pa_agent.util.pnl_reset import equity_baseline

        base_display = equity_baseline()
    except Exception:  # noqa: BLE001
        base_display = None
    display_equity = (base_display + trade_pnl_total) if base_display is not None else equity
    gross_profit = sum(r["gross_profit"] for r in per_list)
    gross_loss = sum(r["gross_loss"] for r in per_list)
    wins_total = sum(1 for e in events if e["pnl"] > 0)
    totals = {
        "initial": round(base_display, 2) if base_display is not None else None,
        "balance": round(balance, 2),
        "available": round(float(bal.get("available") or 0.0), 2),
        "unrealized": round(unreal_total, 2),
        "equity": round(display_equity, 2),
        "exchange_equity": round(equity, 2),
        "realized": round(realized_total, 2),
        "trade_pnl": round(trade_pnl_total, 2),
        "events": len(events),
        "wins": wins_total,
        "losses": sum(1 for e in events if e["pnl"] < 0),
        "win_rate": round(wins_total / len(events) * 100.0, 1) if events else None,
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "avg_win": round(gross_profit / wins_total, 2) if wins_total else 0.0,
        "avg_loss": round(gross_loss / (len(events) - wins_total), 2)
        if (len(events) - wins_total) else 0.0,
        "profit_factor": _ratio_or_none(gross_profit, gross_loss),
        "max_drawdown": round(max_dd, 2),
    }
    return {
        "available": True,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "scope_note": ("仅本系统白名单 " + "/".join(whitelist)) if whitelist else "",
        "totals": totals,
        "per_symbol": per_list,
        "daily": daily,
        "curve": curve,
        "events": events,
    }


def format_report(rep: dict[str, Any] | None = None) -> str:
    r = rep or build_pnl_report()
    if not r.get("available"):
        return "暂无交易数据"
    t = r["totals"]
    init = t.get("initial")
    init_txt = f"{init:.2f}" if isinstance(init, (int, float)) else "—"
    scope = (" · " + r["scope_note"]) if r.get("scope_note") else ""
    lines = [
        f"=== 交易盈亏统计{scope} ===",
        f"初始 {init_txt} | 余额 {t['balance']:.2f} | 浮盈 {t['unrealized']:+.2f} | "
        f"总权益 {t['equity']:.2f} | 交易盈亏 {t['trade_pnl']:+.2f} U",
        f"平仓事件 {t['events']} | 胜率 {t['win_rate']}% | 平均盈利 {t['avg_win']:+.2f} / "
        f"平均亏损 {t['avg_loss']:+.2f} | 盈亏比 {t['profit_factor']} | 最大回撤 {t['max_drawdown']:+.2f}",
        "--- 各币种 ---",
        f"{'币种':<12}{'已实现':>10}{'浮动':>10}{'合计':>10}{'事件':>6}{'胜率':>8}{'盈亏比':>8}{'挂单':>6}",
    ]
    for row in r["per_symbol"]:
        wr = f"{row['win_rate']:.0f}%" if row["win_rate"] is not None else "—"
        pf = f"{row['profit_factor']}" if row["profit_factor"] is not None else "—"
        lines.append(
            f"{row['symbol']:<12}{row['realized']:>+10.2f}{row['unrealized']:>+10.2f}"
            f"{row['total']:>+10.2f}{row['events']:>6}{wr:>8}{pf:>8}{row['pending']:>6}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    from pa_agent.config.paths import SETTINGS_JSON_PATH
    from pa_agent.config.settings import load_settings

    _cfg = load_settings(SETTINGS_JSON_PATH).binance_trading
    if getattr(_cfg, "paper_mode", False):
        print(format_report(build_pnl_report()))
    else:
        try:
            print(format_report(build_live_pnl_report(_cfg)))
        except Exception as _exc:  # noqa: BLE001
            print(f"实盘统计读取失败: {_exc}")
