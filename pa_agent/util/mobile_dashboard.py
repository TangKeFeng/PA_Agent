"""Mobile-friendly web dashboard for the PA Agent paper trading account.

Serves a small H5 page + JSON API (positions / open orders / equity / PnL /
AI cost) using only the standard library HTTP server. Access is protected by
a token (?token=... on first visit, stored in localStorage and sent via
X-Dash-Token header).

Run standalone:  python -m pa_agent.util.mobile_dashboard [--port 8899]
"""
from __future__ import annotations

import argparse
import json
import logging
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from pa_agent.config.paths import PROJECT_ROOT

logger = logging.getLogger(__name__)

TOKEN_FILE = PROJECT_ROOT / "records" / "auto_trade" / ".dash_token"
DEFAULT_PORT = 8899

_SERVER_LOCK = threading.Lock()
_SERVER: ThreadingHTTPServer | None = None
_THREAD: threading.Thread | None = None
_CACHE_LOCK = threading.Lock()
_CACHE: tuple[float, dict[str, Any]] = (0.0, {})
_CACHE_TTL_S = 15.0
_SUMMARY_WORKER_STOP = threading.Event()
_SUMMARY_WORKER: threading.Thread | None = None
_SUMMARY_WORKER_LOCK = threading.Lock()
_PNL_WORKER_STOP = threading.Event()
_PNL_WORKER: threading.Thread | None = None
_PNL_WORKER_LOCK = threading.Lock()


def get_token() -> str:
    import os

    env = (os.environ.get("PA_DASH_TOKEN") or "").strip()
    if env:
        return env
    try:
        if TOKEN_FILE.exists():
            tok = TOKEN_FILE.read_text(encoding="utf-8").strip()
            if tok:
                return tok
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        tok = secrets.token_urlsafe(18)
        TOKEN_FILE.write_text(tok, encoding="utf-8")
        return tok
    except Exception:  # noqa: BLE001
        return secrets.token_urlsafe(18)


_TRADING_INCOME_TYPES = {
    "REALIZED_PNL", "FUNDING_FEE", "COMMISSION", "COMMISSION_REBATE",
    "INSURANCE_CLEAR", "AUTO_EXCHANGE", "DELIVERED_SETTLE",
    "SESSION_SETTLE_PROFIT", "FEE_REFUND",
}


def _live_summary(cfg: Any) -> dict[str, Any]:
    """Live / testnet account snapshot via signed Binance API."""
    from concurrent.futures import ThreadPoolExecutor

    from pa_agent.trading.auto_trade import make_client
    from pa_agent.util import token_stats

    client = make_client(cfg)
    whitelist = [
        s.strip().upper()
        for s in str(getattr(cfg, "symbols", "")).replace("，", ",").split(",")
        if s.strip()
    ]

    def _in_scope(sym: Any) -> bool:
        return (not whitelist) or (str(sym or "").upper() in whitelist)

    def _fetch_positions() -> list[dict[str, Any]]:
        return [p for p in client.get_positions() if _in_scope(p.get("symbol"))]

    def _fetch_orders() -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for _sym in (whitelist or [None]):
            rows.extend(o for o in client.get_open_orders(_sym) if _in_scope(o.get("symbol")))
        return rows

    def _fetch_income() -> list[dict[str, Any]]:
        try:
            from pa_agent.util.pnl_stats import fetch_whitelist_income

            return fetch_whitelist_income(client, whitelist, days=30)
        except Exception:  # noqa: BLE001
            return []

    # 展开为并行请求，避免 3 个品种挂单等串行查询把 5 秒刷新拖慢到 10 秒。
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="dash-summary") as pool:
        f_bal = pool.submit(client.get_usdt_balance)
        f_pos = pool.submit(_fetch_positions)
        f_ord = pool.submit(_fetch_orders)
        f_inc = pool.submit(_fetch_income)
        bal = f_bal.result()
        positions_raw = f_pos.result()
        orders_raw = f_ord.result()
        incomes = f_inc.result()

    per: dict[str, dict[str, Any]] = {}

    def ensure(sym: str) -> dict[str, Any]:
        return per.setdefault(
            sym,
            {"symbol": sym, "realized": 0.0, "unrealized": 0.0, "total": 0.0,
             "events": 0, "wins": 0, "gross_profit": 0.0, "gross_loss": 0.0,
             "pending": 0, "open_qty": 0.0},
        )

    events: list[float] = []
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
        rec = ensure(sym)
        rec["realized"] += val
        if typ == "REALIZED_PNL":
            rec["events"] += 1
            events.append(val)
            if val > 0:
                rec["wins"] += 1
                rec["gross_profit"] += val
            elif val < 0:
                rec["gross_loss"] += val

    for p in positions_raw:
        sym = str(p.get("symbol") or "?")
        rec = ensure(sym)
        rec["unrealized"] += float(p.get("unrealized_pnl") or 0.0)
        rec["open_qty"] += float(p.get("position_amt") or 0.0)
    for o in orders_raw:
        if (not o.get("reduceOnly") and not o.get("closePosition")
                and o.get("type") in ("LIMIT", "STOP_MARKET")):
            ensure(str(o.get("symbol") or "?"))["pending"] += 1

    positions = []
    for p in positions_raw:
        amt = float(p.get("position_amt") or 0.0)
        positions.append(
            {"symbol": p["symbol"], "side": "做多" if amt > 0 else "做空",
             "qty": round(abs(amt), 6), "entry": float(p.get("entry_price") or 0.0),
             "mark": float(p.get("mark_price") or 0.0),
             "upnl": round(float(p.get("unrealized_pnl") or 0.0), 2),
             "leverage": p.get("leverage")}
        )
    orders = []
    for o in orders_raw:
        typ = str(o.get("type") or "")
        px = o.get("stopPrice") if typ != "LIMIT" else o.get("price")
        orders.append(
            {"order_id": o.get("orderId"), "symbol": o.get("symbol"), "type": typ,
             "side": "买入" if o.get("side") == "BUY" else "卖出",
             "price": str(px or ""), "qty": str(o.get("origQty") or ""),
             "executed": str(o.get("executedQty") or "0"),
             "reduce": bool(o.get("reduceOnly") or o.get("closePosition"))}
        )

    per_symbol = []
    for rec in per.values():
        n = rec["events"]
        wins = rec["wins"]
        losses = max(0, n - wins) if n else 0
        total = rec["realized"] + rec["unrealized"]
        per_symbol.append(
            {"symbol": rec["symbol"], "realized": round(rec["realized"], 2),
             "unrealized": round(rec["unrealized"], 2), "total": round(total, 2),
             "events": n, "win_rate": round(wins / n * 100.0, 1) if n else None,
             "pending": rec["pending"], "open_qty": round(rec["open_qty"], 6)}
        )
    per_symbol.sort(key=lambda r: r["total"], reverse=True)

    realized_total = sum(r["realized"] for r in per_symbol)
    unrealized_total = sum(r["unrealized"] for r in per_symbol)
    balance = float(bal.get("balance") or 0.0)
    equity = balance + unrealized_total
    wins_n = sum(1 for v in events if v > 0)
    gross_profit = sum(v for v in events if v > 0)
    gross_loss = sum(v for v in events if v < 0)
    cost = token_stats.cost_summary()
    total_cost_usdt = float(cost.get("total_cost_usdt", 0.0) or 0.0)
    trade_pnl = realized_total + unrealized_total

    if whitelist:
        have = {r["symbol"] for r in per_symbol}
        for sym in sorted(set(whitelist) - have):
            per_symbol.append(
                {"symbol": sym, "realized": 0.0, "unrealized": 0.0, "total": 0.0,
                 "events": 0, "win_rate": None, "pending": 0, "open_qty": 0.0}
            )
        per_symbol.sort(key=lambda r: r["total"], reverse=True)
        scope_note = "仅本系统白名单 " + "/".join(whitelist)
    else:
        scope_note = ""

    env_name = "测试网" if getattr(cfg, "testnet", False) else "实盘"
    net_profit = trade_pnl - total_cost_usdt
    principal = float(getattr(cfg, "principal_usdt", 0.0) or 0.0)
    eqb = None
    period_pnl = None
    display_equity = equity
    try:
        from pa_agent.util.pnl_reset import equity_baseline

        eqb = equity_baseline()
        if eqb is not None:
            # 系统口径：总权益 = 重置输入的期初权益 + 重置后系统已实现/浮动盈亏
            period_pnl = round(trade_pnl, 2)
            display_equity = round(eqb + period_pnl, 2)
    except Exception:  # noqa: BLE001
        pass
    period_net_profit = round(
        (period_pnl if period_pnl is not None else trade_pnl) - total_cost_usdt, 2
    )
    return {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": f"{env_name}（近30日已实现+浮动）",
        "scope_note": scope_note,
        "account": {
            "initial": None,
            "principal": round(principal, 2),
            "balance": round(balance, 2),
            "available": round(float(bal.get("available") or 0.0), 2),
            "unrealized": round(unrealized_total, 2),
            "equity": round(display_equity, 2),
            "exchange_equity": round(equity, 2),
            "realized": round(realized_total, 2),
            "trade_pnl": round(trade_pnl, 2),
            "events": len(events),
            "win_rate": round(wins_n / len(events) * 100.0, 1) if events else None,
            "profit_factor": round(gross_profit / abs(gross_loss), 3) if gross_loss < 0 else None,
            "max_drawdown": None,
        },
        "positions": positions,
        "orders": orders,
        "per_symbol": per_symbol,
        "cost": {
            "total_cost_cny": round(float(cost.get("total_cost_cny", 0.0) or 0.0), 2),
            "total_cost_usdt": round(total_cost_usdt, 2),
            "pa_cost_cny": round(float(cost.get("pa_cost_cny", 0.0) or 0.0), 2),
            "se_cost_cny": round(float(cost.get("se_cost_cny", 0.0) or 0.0), 2),
            "usdcny_rate": cost.get("usdcny_rate", 7.2),
            "all_pa_cost_cny": round(float(cost.get("all_pa_cost_cny", 0.0) or 0.0), 2),
            "all_se_cost_cny": round(float(cost.get("all_se_cost_cny", 0.0) or 0.0), 2),
            "all_total_cost_cny": round(float(cost.get("all_total_cost_cny", 0.0) or 0.0), 2),
            "all_total_cost_usdt": round(float(cost.get("all_total_cost_usdt", 0.0) or 0.0), 2),
        },
        "net_profit_usdt": round(net_profit, 2),
        "period_net_profit_usdt": period_net_profit,
        "return_pct": round(net_profit / principal * 100.0, 2) if principal > 0 else None,
        "equity_baseline": eqb,
        "period_pnl_usdt": period_pnl,
    }


def build_summary(*, force: bool = False) -> dict[str, Any]:
    """Collect account snapshot for the mobile page (cached, refreshed by worker)."""
    global _CACHE
    now = time.time()
    with _CACHE_LOCK:
        if not force and _CACHE[1] and now - _CACHE[0] < _CACHE_TTL_S:
            return _CACHE[1]
    from pa_agent.config.paths import SETTINGS_JSON_PATH
    from pa_agent.config.settings import load_settings
    from pa_agent.trading import paper_broker
    from pa_agent.util import pnl_stats, token_stats

    cfg = load_settings(SETTINGS_JSON_PATH).binance_trading
    if not getattr(cfg, "paper_mode", False):
        try:
            summary = _live_summary(cfg)
        except Exception as exc:  # noqa: BLE001
            summary = {
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "mode": "实盘/测试网（连接失败）",
                "error": str(exc),
                "account": {"initial": None, "balance": 0, "available": 0, "unrealized": 0,
                            "equity": 0, "realized": 0, "trade_pnl": 0, "events": 0,
                            "win_rate": None, "profit_factor": None, "max_drawdown": None},
                "positions": [], "orders": [], "per_symbol": [],
                "cost": {"total_cost_cny": 0, "total_cost_usdt": 0, "pa_cost_cny": 0,
                         "se_cost_cny": 0, "usdcny_rate": 7.2,
                         "all_pa_cost_cny": 0, "all_se_cost_cny": 0,
                         "all_total_cost_cny": 0, "all_total_cost_usdt": 0},
                "net_profit_usdt": 0,
                "period_net_profit_usdt": None,
                "return_pct": None,
            }
        with _CACHE_LOCK:
            _CACHE = (time.time(), summary)
        return summary
    initial = float(getattr(cfg, "paper_initial_balance", 10000.0) or 10000.0)
    client = paper_broker.PaperClient(initial)
    balance = client.get_usdt_balance()
    positions_raw = client.get_positions()
    orders_raw = client.get_open_orders()
    rep = pnl_stats.build_pnl_report(positions=positions_raw)
    cost = token_stats.cost_summary()

    positions = []
    for p in positions_raw:
        amt = float(p.get("position_amt") or 0.0)
        positions.append(
            {
                "symbol": p["symbol"],
                "side": "做多" if amt > 0 else "做空",
                "qty": round(abs(amt), 6),
                "entry": float(p.get("entry_price") or 0.0),
                "mark": float(p.get("mark_price") or 0.0),
                "upnl": round(float(p.get("unrealized_pnl") or 0.0), 2),
                "leverage": p.get("leverage"),
            }
        )
    orders = []
    for o in orders_raw:
        typ = str(o.get("type") or "")
        px = o.get("stopPrice") if typ != "LIMIT" else o.get("price")
        orders.append(
            {
                "order_id": o.get("orderId"),
                "symbol": o.get("symbol"),
                "type": typ,
                "side": "买入" if o.get("side") == "BUY" else "卖出",
                "price": str(px or ""),
                "qty": str(o.get("origQty") or ""),
                "executed": str(o.get("executedQty") or "0"),
                "reduce": bool(o.get("reduceOnly") or o.get("closePosition")),
            }
        )

    totals = rep.get("totals") if rep.get("available") else {}
    trade_pnl = float(totals.get("trade_pnl", 0.0) or 0.0)
    total_cost_usdt = float(cost.get("total_cost_usdt", 0.0) or 0.0)
    _paper_net = trade_pnl - total_cost_usdt
    per_symbol = []
    for r in rep.get("per_symbol", []) if rep.get("available") else []:
        per_symbol.append(
            {
                "symbol": r["symbol"],
                "realized": r["realized"],
                "unrealized": r["unrealized"],
                "total": r["total"],
                "events": r["events"],
                "win_rate": r["win_rate"],
                "pending": r.get("pending", 0),
                "open_qty": r.get("open_qty", 0.0),
            }
        )

    summary = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "模拟盘（本地虚拟资金）" if getattr(cfg, "paper_mode", False) else "实盘/测试网（页面仅展示模拟盘记录）",        "account": {
            "initial": round(initial, 2),
            "principal": round(initial, 2),
            "balance": round(float(balance.get("balance") or 0.0), 2),
            "available": round(float(balance.get("available") or 0.0), 2),
            "unrealized": round(float(totals.get("unrealized", 0.0) or 0.0), 2),
            "equity": round(float(totals.get("equity", 0.0) or 0.0), 2),
            "realized": round(float(totals.get("realized", 0.0) or 0.0), 2),
            "trade_pnl": round(trade_pnl, 2),
            "events": int(totals.get("events", 0) or 0),
            "win_rate": totals.get("win_rate"),
            "profit_factor": totals.get("profit_factor"),
            "max_drawdown": totals.get("max_drawdown"),
        },
        "positions": positions,
        "orders": orders,
        "per_symbol": per_symbol,
        "cost": {
            "total_cost_cny": round(float(cost.get("total_cost_cny", 0.0) or 0.0), 2),
            "total_cost_usdt": round(total_cost_usdt, 2),
            "pa_cost_cny": round(float(cost.get("pa_cost_cny", 0.0) or 0.0), 2),
            "se_cost_cny": round(float(cost.get("se_cost_cny", 0.0) or 0.0), 2),
            "usdcny_rate": cost.get("usdcny_rate", 7.2),
            "all_pa_cost_cny": round(float(cost.get("all_pa_cost_cny", 0.0) or 0.0), 2),
            "all_se_cost_cny": round(float(cost.get("all_se_cost_cny", 0.0) or 0.0), 2),
            "all_total_cost_cny": round(float(cost.get("all_total_cost_cny", 0.0) or 0.0), 2),
            "all_total_cost_usdt": round(float(cost.get("all_total_cost_usdt", 0.0) or 0.0), 2),
        },
        "net_profit_usdt": round(_paper_net, 2),
        "period_net_profit_usdt": round(_paper_net, 2),
        "return_pct": round(_paper_net / initial * 100.0, 2) if initial > 0 else None,
        "equity_baseline": None,
        "period_pnl_usdt": None,
    }
    try:
        from pa_agent.util.pnl_reset import equity_baseline, period_base_equity

        eqb = equity_baseline()
        pbase = period_base_equity()
        if eqb is not None:
            summary["equity_baseline"] = eqb
        if pbase is not None:
            pp = round(float(totals.get("equity", 0.0) or 0.0) - pbase, 2)
            summary["period_pnl_usdt"] = 0.0 if abs(pp) < 0.005 else pp
            summary["period_net_profit_usdt"] = round(summary["period_pnl_usdt"] - total_cost_usdt, 2)
    except Exception:  # noqa: BLE001
        pass
    with _CACHE_LOCK:
        _CACHE = (time.time(), summary)
    return summary


_HTML = """<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>PA Agent 持仓看板</title>
<style>
:root{color-scheme:dark}
body{margin:0;padding:12px 10px 30px;background:#0d1117;color:#c9d1d9;font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;font-size:14px}
h1{font-size:17px;margin:4px 0 2px}
.sub{color:#8b949e;font-size:12px;margin-bottom:10px}
.card{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:10px 12px;margin-bottom:10px}
.card h2{font-size:13px;color:#8b949e;margin:0 0 8px;font-weight:600}
.grid{display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px 8px}
.kv .k{color:#8b949e;font-size:11px}
.kv .v{font-size:15px;font-weight:600;margin-top:1px}
.up{color:#3fb950}.down{color:#f85149}.muted{color:#8b949e}
table{width:100%;border-collapse:collapse;font-size:12px}
th{color:#8b949e;font-weight:500;text-align:right;padding:4px 2px;border-bottom:1px solid #30363d;white-space:nowrap}
td{padding:6px 2px;border-bottom:1px solid #21262d;text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}
.tag{display:inline-block;padding:1px 5px;border-radius:4px;font-size:11px;background:#21262d;color:#8b949e;margin-left:4px}
.empty{color:#8b949e;text-align:center;padding:10px 0}
#msg{display:none;background:#161b22;border:1px solid #30363d;border-radius:10px;padding:14px;margin-bottom:10px}
#msg input{width:100%;box-sizing:border-box;padding:8px;border-radius:6px;border:1px solid #30363d;background:#0d1117;color:#c9d1d9;margin:8px 0}
#msg button{width:100%;padding:8px;border-radius:6px;border:0;background:#1f6feb;color:#fff;font-size:14px}
</style></head><body>
<h1>PA Agent 持仓看板 <span id="mode" class="tag"></span></h1>
<div class="sub">更新：<span id="ts">—</span> · 每 5 秒自动刷新</div>
<div id="msg"><div>需要访问口令：</div><input id="tok" placeholder="输入口令"><button onclick="saveTok()">确定</button></div>
<div id="app" style="display:none">
<div class="card"><h2>账户</h2><div class="grid">
<div class="kv"><div class="k">投入本金</div><div class="v" id="principal">—</div></div>
<div class="kv"><div class="k">收益率</div><div class="v" id="return_pct">—</div></div>
<div class="kv"><div class="k">总权益</div><div class="v" id="equity">—</div></div>
<div class="kv"><div class="k">交易盈亏</div><div class="v" id="trade_pnl">—</div></div>
<div class="kv"><div class="k">浮动盈亏</div><div class="v" id="unrealized">—</div></div>
<div class="kv"><div class="k">已实现</div><div class="v" id="realized">—</div></div>
<div class="kv"><div class="k">余额 / 可用</div><div class="v" id="bal" style="font-size:12px">—</div></div>
<div class="kv"><div class="k">AI成本 → 净利</div><div class="v" id="net" style="font-size:12px">—</div></div>
<div class="kv"><div class="k">本期净盈亏(扣AI成本)</div><div class="v" id="period_net" style="font-size:12px">—</div></div>
</div></div>
<div class="card"><h2>当前持仓 (<span id="posn">0</span>)</h2><div id="pos"></div></div>
<div class="card"><h2>当前挂单 (<span id="ordn">0</span>)</h2><div id="ord"></div></div>
<div class="card"><h2>各币种盈亏 <span id="symnote" class="tag"></span></h2><div id="sym"></div></div>
</div>
<script>
const params=new URLSearchParams(location.search);
if(params.get('token'))localStorage.setItem('pa_dash_token',params.get('token'));
function tok(){return localStorage.getItem('pa_dash_token')||''}
function saveTok(){localStorage.setItem('pa_dash_token',document.getElementById('tok').value.trim());location.reload()}
function cls(v){return v>=0?'up':'down'}
function fmt(v){return (v>=0?'+':'')+Number(v).toFixed(2)}
function money(v){return Number(v).toFixed(2)}
function table(head,rows){
 if(!rows.length)return '<div class="empty">暂无</div>';
 let h='<table><tr>'+head.map(x=>'<th>'+x+'</th>').join('')+'</tr>';
 for(const r of rows)h+='<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>';
 return h+'</table>';
}
function short(s){return String(s).replace('USDT','').replace('币安永续','')}
function render(d){
 document.getElementById('app').style.display='block';
 document.getElementById('msg').style.display='none';
 document.getElementById('mode').textContent=d.mode+(d.scope_note?' · '+d.scope_note:'');
 document.getElementById('symnote').textContent=d.scope_note||'';
 document.getElementById('ts').textContent=d.error?('错误: '+d.error):d.ts;
 const a=d.account;
 const pr=document.getElementById('principal');
 const pv=(a.principal!=null?a.principal:a.initial);
 pr.textContent=(pv!=null&&Number(pv)>0)?money(pv)+' U':'—';
 const rp=document.getElementById('return_pct');
 if(d.return_pct==null){rp.textContent='—';rp.className='v';}
 else{rp.textContent=fmt(d.return_pct)+'%';rp.className='v '+cls(d.return_pct);}
 const e=document.getElementById('equity');e.textContent=money(a.equity);
 const tp=document.getElementById('trade_pnl');tp.textContent=fmt(a.trade_pnl);tp.className='v '+cls(a.trade_pnl);
 const u=document.getElementById('unrealized');u.textContent=fmt(a.unrealized);u.className='v '+cls(a.unrealized);
 const r=document.getElementById('realized');r.textContent=fmt(a.realized);r.className='v '+cls(a.realized);
 document.getElementById('bal').textContent=money(a.balance)+' / '+money(a.available);
 const n=document.getElementById('net');n.textContent='¥'+d.cost.total_cost_cny+' → '+fmt(d.net_profit_usdt)+' U';n.className='v '+cls(d.net_profit_usdt);
 const pn=document.getElementById('period_net');if(d.period_net_profit_usdt==null){pn.textContent='—';pn.className='v';}else{pn.textContent=fmt(d.period_net_profit_usdt)+' U';pn.className='v '+cls(d.period_net_profit_usdt);}
 const posRows=d.positions.map(p=>[short(p.symbol)+' <span class="tag">'+p.side+' '+p.leverage+'x</span>',p.qty,p.entry,p.mark,'<span class="'+cls(p.upnl)+'">'+fmt(p.upnl)+'</span>']);
 document.getElementById('posn').textContent=d.positions.length;
 document.getElementById('pos').innerHTML=table(['品种','数量','开仓','标记','浮盈'],posRows);
 const ordRows=d.orders.map(o=>[short(o.symbol),o.type,o.side,o.price,o.qty+(o.reduce?' <span class="tag">保护</span>':'')]);
 document.getElementById('ordn').textContent=d.orders.length;
 document.getElementById('ord').innerHTML=table(['品种','类型','方向','价/触发','数量'],ordRows);
 const symRows=d.per_symbol.map(s=>[short(s.symbol)+'<span class="tag">'+s.events+'笔</span>',fmt(s.realized),fmt(s.unrealized),'<span class="'+cls(s.total)+'">'+fmt(s.total)+'</span>',s.win_rate==null?'—':s.win_rate+'%']);
 document.getElementById('sym').innerHTML=table(['品种','已实现','浮动','合计','胜率'],symRows);
}
async function load(){
 if(!tok()){document.getElementById('msg').style.display='block';return}
 try{
  const r=await fetch('api/summary',{headers:{'X-Dash-Token':tok()}});
  if(r.status===401){document.getElementById('msg').style.display='block';return}
  const d=await r.json();render(d);
 }catch(e){document.getElementById('ts').textContent='连接中断，重试中…'}
}
if(tok()){document.getElementById('msg').style.display='none'}
load();setInterval(load,5000);
</script></body></html>"""


def _safe_build_summary() -> dict[str, Any]:
    last_exc: Exception | None = None
    for _ in range(4):
        try:
            return build_summary()
        except OSError as exc:
            last_exc = exc
            time.sleep(0.25)
    raise last_exc if last_exc is not None else RuntimeError("summary failed")


def _invalidate_summary_cache() -> None:
    global _CACHE
    with _CACHE_LOCK:
        _CACHE = (0.0, {})


def _summary_worker_loop() -> None:
    while not _SUMMARY_WORKER_STOP.is_set():
        try:
            build_summary(force=True)
        except Exception as exc:  # noqa: BLE001
            logger.debug("summary refresh failed: %s", exc)
        _SUMMARY_WORKER_STOP.wait(1.0)


def _start_summary_worker() -> None:
    global _SUMMARY_WORKER
    with _SUMMARY_WORKER_LOCK:
        if _SUMMARY_WORKER is not None and _SUMMARY_WORKER.is_alive():
            return
        _SUMMARY_WORKER_STOP.clear()
        _SUMMARY_WORKER = threading.Thread(
            target=_summary_worker_loop, name="pa-summary-refresh", daemon=True
        )
        _SUMMARY_WORKER.start()


def _pnl_worker_loop() -> None:
    while not _PNL_WORKER_STOP.is_set():
        try:
            from pa_agent.util import mobile_trading as mt

            mt.pnl_payload()
        except Exception as exc:  # noqa: BLE001
            logger.debug("pnl prewarm failed: %s", exc)
        _PNL_WORKER_STOP.wait(1.0)


def _start_pnl_worker() -> None:
    global _PNL_WORKER
    with _PNL_WORKER_LOCK:
        if _PNL_WORKER is not None and _PNL_WORKER.is_alive():
            return
        _PNL_WORKER_STOP.clear()
        _PNL_WORKER = threading.Thread(
            target=_pnl_worker_loop, name="pa-pnl-prewarm", daemon=True
        )
        _PNL_WORKER.start()


class _Handler(BaseHTTPRequestHandler):
    server_version = "PADash/2.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _token_ok(self, *, allow_query: bool = True) -> bool:
        want = get_token()
        got = (self.headers.get("X-Dash-Token") or "").strip()
        if not got and allow_query:
            qs = parse_qs(urlparse(self.path).query)
            got = (qs.get("token") or [""])[0].strip()
        return bool(got) and secrets.compare_digest(got, want)

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:  # noqa: BLE001
            pass

    def _send_json(self, code: int, obj: Any) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > 1_000_000:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError("请求体不是合法 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path in ("/", "/index.html"):
            self._send(200, _HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/apk":
            if not self._token_ok(allow_query=True):
                self._send_json(401, {"ok": False, "error": "unauthorized"})
                return
            import os
            from pa_agent.config.paths import PROJECT_ROOT

            apk_path = Path(os.environ.get("PA_APK_PATH") or (PROJECT_ROOT / "android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"))
            if not apk_path.is_file():
                self._send_json(404, {"ok": False, "error": "APK 尚未构建"})
                return
            data = apk_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", 'attachment; filename="PA-Control-debug.apk"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(data)
            except Exception:  # noqa: BLE001
                pass
            return
        if not path.startswith("/api/"):
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        if not self._token_ok(allow_query=True):
            self._send_json(401, {"ok": False, "error": "unauthorized"})
            return
        try:
            if path == "/api/summary":
                self._send_json(200, _safe_build_summary())
                return
            if path == "/api/control/state":
                from pa_agent.util import mobile_control as mc

                self._send_json(200, mc.full_state(_safe_build_summary()))
                return
            if path == "/api/market/sources":
                from pa_agent.util import mobile_control as mc

                self._send_json(200, {"ok": True, "sources": mc.market_sources()})
                return
            if path == "/api/market/symbols":
                from pa_agent.util import mobile_control as mc

                source = (qs.get("source") or [""])[0] or "binance_futures"
                self._send_json(200, mc.market_symbols(source))
                return
            if path == "/api/pnl":
                from pa_agent.util import mobile_trading as mt

                self._send_json(200, mt.pnl_payload())
                return
            if path == "/api/trades":
                from pa_agent.util import mobile_trading as mt

                self._send_json(200, {"ok": True, "trades": mt.list_trades()})
                return
            if path == "/api/settings":
                from pa_agent.util import mobile_control as mc
                from pa_agent.util import mobile_trading as mt

                s = mt._load_settings()
                self._send_json(200, {
                    "ok": True,
                    "trading": mt.trading_public(s),
                    "provider": mt.provider_public(s),
                    "general": mt.general_public(s),
                    "feishu": mt.feishu_public(s),
                    "email": mt.email_public(s),
                    "market_sources": mc.market_sources(),
                })
                return
            if path == "/api/se/markets":
                from pa_agent.util import mobile_control as mc

                self._send_json(200, mc.se_markets())
                return
            if path == "/api/analysis/status":
                from pa_agent.util import mobile_control as mc

                job_id = (qs.get("job_id") or [""])[0] or None
                self._send_json(200, mc.analysis_status(job_id))
                return
            self._send_json(404, {"ok": False, "error": "接口不存在"})
        except Exception as exc:  # noqa: BLE001
            logger.exception("dashboard GET %s failed", path)
            self._send_json(500, {"ok": False, "error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if not path.startswith("/api/"):
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        if not self._token_ok(allow_query=False):
            self._send_json(401, {"ok": False, "error": "unauthorized"})
            return
        try:
            body = self._read_json()
            confirm_required = path in (
                "/api/order/cancel", "/api/position/close", "/api/emergency_close",
                "/api/order/manual", "/api/trade/modify", "/api/env/switch", "/api/se/stop",
                "/api/se/trade", "/api/paper/reset", "/api/order/from_analysis", "/api/pnl/reset",
            )
            if confirm_required and body.get("confirm") is not True:
                raise ValueError("该操作需要二次确认（confirm=true）")
            from pa_agent.util import mobile_control as mc
            from pa_agent.util import mobile_trading as mt

            if path == "/api/market/fetch":
                res = mc.fetch_market_data(
                    str(body.get("source") or "binance_futures"),
                    str(body.get("symbol") or ""),
                    str(body.get("timeframe") or "15m"),
                    int(body.get("bars") or 100),
                )
                self._send_json(200, {"ok": True, **res})
            elif path == "/api/analysis/submit":
                res = mc.submit_analysis(
                    str(body.get("source") or "binance_futures"),
                    str(body.get("symbol") or ""),
                    str(body.get("timeframe") or "15m"),
                    int(body.get("bars") or 100),
                )
                self._send_json(200, res)
            elif path == "/api/se/toggle":
                res = mc.se_toggle(body.get("market_id"))
                self._send_json(200, res)
            elif path == "/api/se/trade":
                res = mc.se_set_trade(body.get("market_id"), body.get("trade_enabled"))
                self._send_json(200, res)
            elif path == "/api/se/stop":
                res = mc.stop_self_evolving()
                self._send_json(200, res)
            elif path == "/api/env/preflight":
                res = mc.env_preflight(str(body.get("env") or "live"))
                self._send_json(200, res)
            elif path == "/api/env/switch":
                res = mc.env_switch(str(body.get("target") or ""))
                _invalidate_summary_cache()
                self._send_json(200, res)
            elif path == "/api/order/cancel":
                res = mt.cancel_order(str(body.get("symbol") or ""), body.get("order_id"))
                _invalidate_summary_cache()
                self._send_json(200, res)
            elif path == "/api/position/close":
                res = mt.close_position(str(body.get("symbol") or ""))
                _invalidate_summary_cache()
                self._send_json(200, res)
            elif path == "/api/emergency_close":
                res = mt.emergency_close()
                _invalidate_summary_cache()
                self._send_json(200, res)
            elif path == "/api/order/manual":
                res = mt.manual_order(body)
                _invalidate_summary_cache()
                self._send_json(200, res)
            elif path == "/api/trade/modify":
                res = mt.modify_trade(body)
                _invalidate_summary_cache()
                self._send_json(200, res)
            elif path == "/api/paper/reset":
                res = mt.reset_paper(body.get("initial_balance"))
                _invalidate_summary_cache()
                self._send_json(200, res)
            elif path == "/api/pnl/reset":
                res = mt.reset_pnl_records(body)
                mt.clear_pnl_cache()
                _invalidate_summary_cache()
                self._send_json(200, res)
            elif path == "/api/order/from_analysis":
                res = mt.execute_plan_from_analysis(body)
                _invalidate_summary_cache()
                self._send_json(200, res)
            elif path == "/api/settings/trading":
                res = mt.update_trading_settings(body)
                _invalidate_summary_cache()
                self._send_json(200, {"ok": True, "trading": res})
            elif path == "/api/settings/provider":
                res = mt.update_provider_settings(body)
                self._send_json(200, {"ok": True, "provider": res})
            elif path == "/api/settings/general":
                res = mt.update_general_settings(body)
                self._send_json(200, {"ok": True, "general": res})
            elif path == "/api/settings/feishu":
                res = mt.update_feishu_settings(body)
                self._send_json(200, {"ok": True, "feishu": res})
            elif path == "/api/settings/email":
                res = mt.update_email_settings(body)
                self._send_json(200, {"ok": True, "email": res})
            elif path == "/api/email/test":
                res = mt.send_email_test()
                self._send_json(200, res)
            else:
                self._send_json(404, {"ok": False, "error": "接口不存在"})
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except RuntimeError as exc:
            self._send_json(502, {"ok": False, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            logger.exception("dashboard POST %s failed", path)
            self._send_json(500, {"ok": False, "error": str(exc)})


def start(port: int = DEFAULT_PORT, host: str = "0.0.0.0") -> tuple[int, str]:
    """Start the dashboard server in a daemon thread (idempotent)."""
    global _SERVER, _THREAD
    with _SERVER_LOCK:
        if _SERVER is not None:
            bound = _SERVER.server_address[1]
            return int(bound), get_token()
        try:
            httpd = ThreadingHTTPServer((host, int(port)), _Handler)
        except OSError:
            # Port already served (e.g. standalone process started by shortcut)
            return int(port), get_token()
        httpd.daemon_threads = True
        bound = int(httpd.server_address[1])
        t = threading.Thread(target=httpd.serve_forever, name="pa-mobile-dashboard", daemon=True)
        t.start()
        _SERVER, _THREAD = httpd, t
        _start_summary_worker()
        _start_pnl_worker()
        logger.info("Mobile dashboard listening on http://%s:%s/", host, bound)
        return bound, get_token()


def main() -> None:
    ap = argparse.ArgumentParser(description="PA Agent mobile dashboard")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()
    port, token = start(args.port, args.host)
    print(f"Dashboard: http://127.0.0.1:{port}/?token={token}", flush=True)
    print("Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
