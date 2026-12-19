"""Mobile control helpers for trading actions and settings (used by mobile_dashboard)."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any

logger = logging.getLogger(__name__)


def _load_settings():
    from pa_agent.config.paths import SETTINGS_JSON_PATH
    from pa_agent.config.settings import load_settings

    return load_settings(SETTINGS_JSON_PATH)


def _save_settings(settings: Any) -> None:
    from pa_agent.config.paths import SETTINGS_JSON_PATH
    from pa_agent.config.settings import save_settings

    save_settings(settings, SETTINGS_JSON_PATH)


def _mask(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    if len(v) <= 8:
        return "****"
    return v[:3] + "****" + v[-4:]


def trading_public(settings: Any | None = None) -> dict[str, Any]:
    s = settings or _load_settings()
    bt = s.binance_trading
    data = bt.model_dump(exclude={"api_key_enc", "api_secret_enc", "testnet_api_key_enc", "testnet_api_secret_enc"})
    data["api_key_configured"] = bool(bt.api_key_enc and bt.api_secret_enc)
    data["testnet_key_configured"] = bool(bt.testnet_api_key_enc and bt.testnet_api_secret_enc)
    return data


def update_trading_settings(body: dict[str, Any]) -> dict[str, Any]:
    from pa_agent.trading.dpapi import encrypt_secret

    settings = _load_settings()
    bt = settings.binance_trading
    updates = bt.model_dump()
    simple_fields = (
        "enabled", "testnet", "paper_mode", "paper_initial_balance", "principal_usdt",
        "confirm_mode", "risk_per_trade_pct", "leverage", "max_positions",
        "daily_loss_limit_pct", "min_confidence", "max_price_deviation_pct",
    )
    for key in simple_fields:
        if key in body:
            updates[key] = body[key]
    if "symbols" in body:
        raw = body["symbols"]
        if isinstance(raw, list):
            syms = [str(x).strip().upper() for x in raw if str(x).strip()]
            updates["symbols"] = ",".join(dict.fromkeys(syms))
        else:
            updates["symbols"] = str(raw or "")
    if body.get("api_key") and body.get("api_secret"):
        updates["api_key_enc"] = encrypt_secret(str(body["api_key"]).strip())
        updates["api_secret_enc"] = encrypt_secret(str(body["api_secret"]).strip())
    if body.get("testnet_api_key") and body.get("testnet_api_secret"):
        updates["testnet_api_key_enc"] = encrypt_secret(str(body["testnet_api_key"]).strip())
        updates["testnet_api_secret_enc"] = encrypt_secret(str(body["testnet_api_secret"]).strip())
    try:
        new_bt = type(bt)(**updates)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"参数错误：{exc}") from exc
    settings.binance_trading = new_bt
    _save_settings(settings)
    return trading_public(settings)


def update_provider_settings(body: dict[str, Any]) -> dict[str, Any]:
    settings = _load_settings()
    prov = settings.provider
    updates = prov.model_dump()
    for key in ("model", "base_url", "thinking", "reasoning_effort", "context_window"):
        if key in body:
            updates[key] = body[key]
    if body.get("api_key"):
        updates["api_key"] = str(body["api_key"]).strip()
    if body.get("backup_glm_api_key") is not None:
        updates["backup_glm_api_key"] = str(body.get("backup_glm_api_key") or "").strip()
    try:
        new_prov = type(prov)(**updates)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"参数错误：{exc}") from exc
    settings.provider = new_prov
    _save_settings(settings)
    return provider_public(settings)


def provider_public(settings: Any | None = None) -> dict[str, Any]:
    s = settings or _load_settings()
    p = s.provider
    return {
        "model": p.model,
        "base_url": p.base_url,
        "key_mask": _mask(p.api_key),
        "has_key": bool(p.api_key),
        "thinking": p.thinking,
        "reasoning_effort": p.reasoning_effort,
        "context_window": p.context_window,
        "backup_glm_key_mask": _mask(p.backup_glm_api_key),
        "has_backup_glm_key": bool(p.backup_glm_api_key),
        "source": "pa_agent",
    }


def general_public(settings: Any | None = None) -> dict[str, Any]:
    s = settings or _load_settings()
    return s.general.model_dump()


_GENERAL_NUMERIC_INT = (
    "analysis_bar_count", "refresh_interval_ms", "decision_flow_play_seconds",
    "incremental_max_new_bars", "decision_flow_default_zoom_pct",
    "stream_pane_font_pt", "chart_seq_label_font_pt",
    "decision_confidence_threshold", "structure_flip_cooldown_bars",
)
_GENERAL_FLOAT = ("context_warning_threshold_pct",)
_GENERAL_BOOL = (
    "decision_flow_auto_play", "alert_on_order_opportunity",
    "auto_resume_chart_after_analysis", "keep_analysis",
    "cancel_keep_analysis_on_retry", "enable_next_bar_prediction",
)
_GENERAL_STR = ("last_data_source", "last_symbol", "last_timeframe", "decision_stance",
                "kline_adjust", "last_tradingview_exchange")


def update_general_settings(body: dict[str, Any]) -> dict[str, Any]:
    settings = _load_settings()
    g = settings.general
    updates = g.model_dump()
    for key in _GENERAL_NUMERIC_INT:
        if key in body:
            updates[key] = int(body[key])
    for key in _GENERAL_FLOAT:
        if key in body:
            updates[key] = float(body[key])
    for key in _GENERAL_BOOL:
        if key in body:
            updates[key] = bool(body[key])
    for key in _GENERAL_STR:
        if key in body and body[key] is not None:
            updates[key] = str(body[key])
    try:
        settings.general = type(g)(**updates)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"参数错误：{exc}") from exc
    _save_settings(settings)
    return general_public(settings)


def feishu_public(settings: Any | None = None) -> dict[str, Any]:
    s = settings or _load_settings()
    f = s.feishu
    return {
        "enabled": f.enabled,
        "webhook_mask": _mask(f.webhook_url),
        "has_webhook": bool(f.webhook_url),
        "secret_configured": bool(f.secret),
        "app_id": f.app_id,
        "has_app_secret": bool(f.app_secret),
        "notify_on_order_only": f.notify_on_order_only,
    }


def update_feishu_settings(body: dict[str, Any]) -> dict[str, Any]:
    settings = _load_settings()
    f = settings.feishu
    updates = f.model_dump()
    if "enabled" in body:
        updates["enabled"] = bool(body["enabled"])
    if "notify_on_order_only" in body:
        updates["notify_on_order_only"] = bool(body["notify_on_order_only"])
    if body.get("webhook_url") is not None:
        updates["webhook_url"] = str(body.get("webhook_url") or "").strip()
    if body.get("secret"):
        updates["secret"] = str(body["secret"]).strip()
    if body.get("app_id") is not None:
        updates["app_id"] = str(body.get("app_id") or "").strip()
    if body.get("app_secret"):
        updates["app_secret"] = str(body["app_secret"]).strip()
    try:
        settings.feishu = type(f)(**updates)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"参数错误：{exc}") from exc
    _save_settings(settings)
    return feishu_public(settings)


def email_public(settings: Any | None = None) -> dict[str, Any]:
    from pa_agent.notify.email_notifier import email_is_active

    s = settings or _load_settings()
    e = s.email
    return {
        "enabled": e.enabled,
        "active": bool(email_is_active(s)),
        "smtp_host": e.smtp_host,
        "smtp_port": e.smtp_port,
        "use_ssl": e.use_ssl,
        "use_starttls": e.use_starttls,
        "username": e.username,
        "password_configured": bool(e.password),
        "from_addr": e.from_addr,
        "to_addrs": e.to_addrs,
        "subject_prefix": e.subject_prefix,
        "notify_on_order_only": e.notify_on_order_only,
    }


def update_email_settings(body: dict[str, Any]) -> dict[str, Any]:
    settings = _load_settings()
    e = settings.email
    updates = e.model_dump()
    for key in ("enabled", "use_ssl", "use_starttls", "notify_on_order_only"):
        if key in body:
            updates[key] = bool(body[key])
    for key in ("smtp_host", "username", "from_addr", "to_addrs", "subject_prefix"):
        if key in body and body[key] is not None:
            updates[key] = str(body[key]).strip()
    if "smtp_port" in body:
        try:
            updates["smtp_port"] = int(body["smtp_port"])
        except (TypeError, ValueError) as exc:
            raise ValueError("SMTP 端口格式不正确") from exc
    if body.get("password"):
        updates["password"] = str(body["password"]).strip()
    try:
        settings.email = type(e)(**updates)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"参数错误：{exc}") from exc
    _save_settings(settings)
    return email_public(settings)


def reset_pnl_records(body: dict[str, Any] | None = None) -> dict[str, Any]:
    from pa_agent.util import pnl_reset

    body = body if isinstance(body, dict) else {}
    raw_eb = body.get("equity_baseline", body.get("initial_equity"))
    override = None
    if raw_eb not in (None, ""):
        try:
            override = float(raw_eb)
        except (TypeError, ValueError) as exc:
            raise ValueError("期初权益格式不正确") from exc
        if override <= 0:
            raise ValueError("期初权益必须大于 0")
    raw_principal = body.get("principal_usdt", body.get("principal"))
    if raw_principal in (None, "") and override is not None:
        raw_principal = override
    if raw_principal not in (None, ""):
        try:
            principal = float(raw_principal)
        except (TypeError, ValueError) as exc:
            raise ValueError("投入本金格式不正确") from exc
        if principal <= 0:
            raise ValueError("投入本金必须大于 0")
        settings = _load_settings()
        if float(getattr(settings.binance_trading, "principal_usdt", 0.0) or 0.0) != principal:
            settings.binance_trading.principal_usdt = principal
            _save_settings(settings)
    reset_se = body.get("reset_self_evolving") is True or str(
        body.get("reset_self_evolving", "")
    ).strip().lower() in ("1", "true", "yes", "on")
    se_markets = body.get("self_evolving_markets", body.get("se_markets"))
    if not isinstance(se_markets, list):
        se_markets = None
    else:
        se_markets = [
            {"symbol": str(x.get("symbol") or ""), "interval": str(x.get("interval") or "")}
            for x in se_markets
            if isinstance(x, dict) and str(x.get("symbol") or "").strip()
        ] or None
    return pnl_reset.reset_pnl(
        equity_baseline_override=override,
        reset_self_evolving=reset_se,
        self_evolving_markets=se_markets,
    )


def send_email_test() -> dict[str, Any]:
    from pa_agent.notify.email_notifier import send_test_email

    settings = _load_settings()
    ok, msg = send_test_email(settings)
    if not ok:
        raise RuntimeError(msg)
    return {"ok": True, "message": msg}


def list_trades(limit: int = 40) -> list[dict[str, Any]]:
    from pa_agent.trading import auto_trade

    try:
        state = auto_trade._load_state()
    except Exception:  # noqa: BLE001
        return []
    rows: list[dict[str, Any]] = []
    for tid, tr in (state.get("trades") or {}).items():
        if not isinstance(tr, dict):
            continue
        plan = tr.get("plan") or {}
        rows.append({
            "trade_id": tid,
            "symbol": str(plan.get("symbol") or ""),
            "direction": str(plan.get("direction") or ""),
            "status": str(tr.get("status") or ""),
            "order_type": str(plan.get("order_type") or ""),
            "entry_price": plan.get("entry_price"),
            "stop_loss": plan.get("stop_loss"),
            "take_profit_1": plan.get("take_profit_1"),
            "take_profit_2": plan.get("take_profit_2"),
            "quantity": float(plan.get("quantity") or 0.0),
            "quantity_str": str(plan.get("quantity_str") or ""),
            "leverage": plan.get("leverage"),
            "created_at": tr.get("created_at") or "",
            "closed_at": tr.get("closed_at") or "",
            "error": tr.get("error") or "",
        })
    rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    return rows[:limit]


def _cfg():
    return _load_settings().binance_trading


def _ensure_whitelist(cfg: Any, symbol: str) -> str:
    from pa_agent.data.market_defaults import normalize_binance_futures_symbol
    from pa_agent.trading.auto_trade import parse_symbol_whitelist

    sym = normalize_binance_futures_symbol(symbol) or str(symbol or "").strip().upper()
    if not sym:
        raise ValueError("品种代码无效")
    wl = parse_symbol_whitelist(getattr(cfg, "symbols", ""))
    if wl and sym not in wl:
        raise ValueError(f"{sym} 不在自动交易白名单（{', '.join(wl)}）内，已拦截")
    return sym


def _client(cfg: Any):
    from pa_agent.trading.auto_trade import make_client

    return make_client(cfg)


def cancel_order(symbol: str, order_id: Any) -> dict[str, Any]:
    cfg = _cfg()
    sym = _ensure_whitelist(cfg, symbol)
    try:
        oid = int(order_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("订单号无效") from exc
    client = _client(cfg)
    client.cancel_order(sym, order_id=oid)
    return {"ok": True, "message": f"已撤销 {sym} 委托 #{oid}"}


def close_position(symbol: str, reason: str = "mobile_close") -> dict[str, Any]:
    from pa_agent.trading import auto_trade
    from pa_agent.trading.binance_client import BinanceApiError, dec_str, round_qty_down

    cfg = _cfg()
    sym = _ensure_whitelist(cfg, symbol)
    state = auto_trade._load_state()
    tracked = []
    for tid, tr in (state.get("trades") or {}).items():
        if not isinstance(tr, dict):
            continue
        plan = tr.get("plan") or {}
        if str(plan.get("symbol") or "").upper() == sym and tr.get("status") in (
            "entry_pending", "entry_submitting", "open", "bracketing"
        ):
            tracked.append((str(tr.get("created_at") or ""), tid))
    if tracked:
        tracked.sort(reverse=True)
        tid = tracked[0][1]
        msg = auto_trade.close_tracked_trade(cfg, tid, reason=reason)
        return {"ok": True, "message": msg, "trade_id": tid}

    client = _client(cfg)
    positions = [p for p in client.get_positions() if str(p.get("symbol") or "").upper() == sym]
    if not positions:
        return {"ok": True, "message": f"{sym} 当前无持仓"}
    try:
        client.cancel_all_orders(sym)
    except BinanceApiError as exc:
        logger.warning("cancel_all_orders before close failed: %s", exc)
    filters = client.get_exchange_filters(sym)
    closed = []
    for p in positions:
        amt = float(p.get("position_amt") or 0.0)
        if abs(amt) <= 0:
            continue
        direction = "做多" if amt > 0 else "做空"
        qty_d = round_qty_down(abs(amt), filters.step_size)
        if qty_d <= 0:
            continue
        order = client.close_position_market(
            symbol=sym,
            direction=direction,
            quantity=dec_str(qty_d),
            client_order_id=f"pa-mob-close-{uuid.uuid4().hex[:10]}",
        )
        closed.append(f"{direction} {dec_str(qty_d)}（#{order.get('orderId')}）")
    if not closed:
        return {"ok": True, "message": f"{sym} 可平数量为 0"}
    return {"ok": True, "message": f"{sym} 已市价平仓：" + "、".join(closed)}


def emergency_close() -> dict[str, Any]:
    from pa_agent.trading import auto_trade

    cfg = _cfg()
    lines = auto_trade.emergency_close_all(cfg)
    return {"ok": True, "message": "\n".join(lines), "lines": lines}


def manual_order(body: dict[str, Any]) -> dict[str, Any]:
    from pa_agent.trading.binance_client import (
        BinanceApiError,
        dec_str,
        round_price_to_tick,
        round_qty_down,
    )

    cfg = _cfg()
    sym = _ensure_whitelist(cfg, str(body.get("symbol") or ""))
    direction = str(body.get("direction") or "做多")
    if direction in ("long", "LONG", "BUY", "buy"):
        direction = "做多"
    elif direction in ("short", "SHORT", "SELL", "sell"):
        direction = "做空"
    if direction not in ("做多", "做空"):
        raise ValueError("方向必须是 做多/做空")
    order_type = str(body.get("order_type") or body.get("type") or "市价单")
    alias = {"MARKET": "市价单", "LIMIT": "限价单", "STOP": "突破单", "STOP_MARKET": "突破单"}
    order_type = alias.get(order_type.upper(), order_type)
    if order_type not in ("市价单", "限价单", "突破单"):
        raise ValueError("委托类型不支持")
    try:
        qty = float(body.get("quantity") or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("数量格式不正确") from exc
    if qty <= 0:
        raise ValueError("数量必须大于 0")
    price = 0.0
    if order_type != "市价单":
        try:
            price = float(body.get("price") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{order_type}必须填写价格") from exc
        if price <= 0:
            raise ValueError("价格必须大于 0")

    client = _client(cfg)
    need_set_lev = body.get("leverage")
    if need_set_lev is not None:
        try:
            lev = int(need_set_lev)
            try:
                client.set_margin_type(sym, "ISOLATED")
            except Exception:  # noqa: BLE001
                pass
            client.set_leverage(sym, lev)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"设置杠杆失败：{exc}") from exc
    filters = client.get_exchange_filters(sym)
    ticker = client.get_ticker_price(sym)
    qty_d = round_qty_down(qty, filters.step_size)
    if qty_d <= 0 or float(qty_d) < filters.min_qty:
        raise ValueError(f"数量 {qty:g} 低于最小手数 {filters.min_qty:g}（步进 {filters.step_size}）")
    if order_type != "市价单":
        price_d = round_price_to_tick(price, filters.tick_size)
        if order_type == "突破单":
            if direction == "做多" and float(price_d) < ticker * 0.999:
                raise ValueError(f"做多突破单触发价需高于现价 {ticker:g}")
            if direction == "做空" and float(price_d) > ticker * 1.001:
                raise ValueError(f"做空突破单触发价需低于现价 {ticker:g}")
        price_s = dec_str(price_d)
    else:
        price_s = dec_str(round_price_to_tick(ticker, filters.tick_size))
    notional = float(qty_d) * (price if order_type != "市价单" else ticker)
    if notional < filters.min_notional:
        raise ValueError(f"名义价值 {notional:.2f} USDT 低于交易所最小要求 {filters.min_notional:g} USDT")
    try:
        order = client.place_entry_order(
            symbol=sym,
            direction=direction,
            order_type_cn=order_type,
            quantity=dec_str(qty_d),
            price=price_s,
            client_order_id=f"pa-man-{uuid.uuid4().hex[:12]}",
        )
    except BinanceApiError as exc:
        raise ValueError(f"下单失败：{exc}") from exc
    return {
        "ok": True,
        "message": f"委托已提交：{sym} {direction} {order_type} {dec_str(qty_d)}（状态 {order.get('status')}，订单号 {order.get('orderId')}）",
        "order": order,
    }


def modify_trade(body: dict[str, Any]) -> dict[str, Any]:
    from pa_agent.trading import auto_trade

    cfg = _cfg()
    trade_id = str(body.get("trade_id") or "").strip()
    if not trade_id:
        raise ValueError("缺少 trade_id")
    trade = auto_trade.get_trade(trade_id)
    if not trade:
        raise ValueError(f"未找到交易记录 {trade_id}")
    if trade.get("status") != "open":
        raise ValueError(f"当前状态 {trade.get('status')}，无法修改保护单")
    plan = trade.get("plan") or {}
    tp1 = float(body.get("tp1") or plan.get("take_profit_1") or 0)
    tp2 = float(body.get("tp2") or plan.get("take_profit_2") or 0)
    if tp1 <= 0 or tp2 <= 0:
        raise ValueError("止损/止盈价格必须大于 0")
    sl_raw = body.get("stop_loss")
    sl = float(sl_raw) if sl_raw not in (None, "") else None
    if sl is not None and sl <= 0:
        raise ValueError("止损价格必须大于 0")
    client = _client(cfg)
    sym = str(plan.get("symbol") or "")
    is_long = str(plan.get("direction") or "做多") == "做多"
    remaining = sum(
        abs(float(p.get("position_amt") or 0))
        for p in client.get_positions()
        if str(p.get("symbol") or "").upper() == sym.upper()
        and ((float(p.get("position_amt") or 0) > 0) == is_long)
    )
    orig_qty = float(plan.get("quantity") or trade.get("filled_qty") or 0)
    half_closed = bool(orig_qty > 0 and remaining > 0 and remaining <= orig_qty * 0.6)
    msg = auto_trade.sync_take_profits(cfg, trade_id, tp1, tp2, half_closed, sl_price=sl)
    return {"ok": True, "message": msg}


def reset_paper(initial_balance: Any = None) -> dict[str, Any]:
    from pa_agent.trading import paper_broker

    cfg = _cfg()
    if not bool(getattr(cfg, "paper_mode", False)):
        raise ValueError("当前不是模拟盘模式，不能重置模拟盘")
    try:
        init = float(initial_balance) if initial_balance not in (None, "") else float(getattr(cfg, "paper_initial_balance", 10000.0) or 10000.0)
    except (TypeError, ValueError) as exc:
        raise ValueError("初始资金格式不正确") from exc
    if init < 100:
        raise ValueError("模拟盘初始资金不能小于 100")
    msg = paper_broker.reset_paper_account(init)
    return {"ok": True, "message": msg}


def execute_plan_from_analysis(body: dict[str, Any]) -> dict[str, Any]:
    from pa_agent.trading import auto_trade

    cfg = _cfg()
    decision = body.get("decision")
    if not isinstance(decision, dict):
        raise ValueError("缺少分析决策对象 decision")
    symbol = str(body.get("symbol") or "")
    timeframe = str(body.get("timeframe") or "")
    try:
        plan = auto_trade.prepare_trade_plan(decision, symbol, timeframe, cfg)
    except auto_trade.TradeBlocked as exc:
        raise ValueError(str(exc)) from exc
    result = auto_trade.execute_trade(plan, cfg)
    out = {
        "ok": bool(result.get("ok")),
        "message": str(result.get("message") or ""),
        "trade_id": plan.trade_id,
        "plan": {
            "symbol": plan.symbol,
            "direction": plan.direction,
            "order_type": plan.order_type,
            "quantity": plan.quantity_str,
            "entry": plan.entry_price_str,
            "stop_loss": plan.stop_loss_str,
            "tp1": plan.tp1_price_str,
            "tp2": plan.tp2_price_str,
            "leverage": plan.leverage,
        },
    }
    if result.get("order") is not None:
        out["order"] = result.get("order")
    return out


_PNL_CACHE: dict[str, Any] = {"key": None, "ts": 0.0, "data": None}
_PNL_CACHE_TTL_S = 8.0
_PNL_LOCK = threading.Lock()


def clear_pnl_cache() -> None:
    with _PNL_LOCK:
        _PNL_CACHE["key"] = None
        _PNL_CACHE["ts"] = 0.0
        _PNL_CACHE["data"] = None


def pnl_payload() -> dict[str, Any]:
    from pa_agent.util import pnl_reset, pnl_stats, token_stats

    cfg = _cfg()
    cache_key = (
        bool(getattr(cfg, "paper_mode", False)), bool(getattr(cfg, "testnet", False)),
        str(getattr(cfg, "symbols", "")), float(getattr(cfg, "principal_usdt", 0.0) or 0.0),
        pnl_reset.reset_at_ms(),
    )
    now = time.time()
    with _PNL_LOCK:
        cached = _PNL_CACHE.get("data")
        if cached is not None and _PNL_CACHE.get("key") == cache_key and now - float(_PNL_CACHE.get("ts") or 0) < _PNL_CACHE_TTL_S:
            return cached
    with _PNL_LOCK:
        now = time.time()
        cached = _PNL_CACHE.get("data")
        if cached is not None and _PNL_CACHE.get("key") == cache_key and now - float(_PNL_CACHE.get("ts") or 0) < _PNL_CACHE_TTL_S:
            return cached
        rep: Any = None
        try:
            if bool(getattr(cfg, "paper_mode", False)):
                rep = pnl_stats.build_pnl_report()
            else:
                rep = pnl_stats.build_live_pnl_report(cfg)
            if isinstance(rep, dict):
                totals = rep.get("totals")
                if not isinstance(totals, dict):
                    totals = {}
                    rep["totals"] = totals
                trade_pnl = float(totals.get("trade_pnl", 0.0) or 0.0)
                try:
                    cost = token_stats.cost_summary()
                except Exception:  # noqa: BLE001
                    cost = {}
                total_cost_usdt = float(cost.get("total_cost_usdt", 0.0) or 0.0)
                rep["cost"] = {
                    "total_cost_cny": round(float(cost.get("total_cost_cny", 0.0) or 0.0), 2),
                    "total_cost_usdt": round(total_cost_usdt, 2),
                    "pa_cost_cny": round(float(cost.get("pa_cost_cny", 0.0) or 0.0), 2),
                    "se_cost_cny": round(float(cost.get("se_cost_cny", 0.0) or 0.0), 2),
                    "usdcny_rate": cost.get("usdcny_rate", 7.2),
                    "all_pa_cost_cny": round(float(cost.get("all_pa_cost_cny", 0.0) or 0.0), 2),
                    "all_se_cost_cny": round(float(cost.get("all_se_cost_cny", 0.0) or 0.0), 2),
                    "all_total_cost_cny": round(float(cost.get("all_total_cost_cny", 0.0) or 0.0), 2),
                    "all_total_cost_usdt": round(float(cost.get("all_total_cost_usdt", 0.0) or 0.0), 2),
                }
                rep["net_profit_usdt"] = round(trade_pnl - total_cost_usdt, 2)
                principal = float(getattr(cfg, "principal_usdt", 0.0) or 0.0)
                rep["return_pct"] = round(rep["net_profit_usdt"] / principal * 100.0, 2) if principal > 0 else None
                try:
                    from pa_agent.util.pnl_reset import equity_baseline, load_baseline

                    rep["baseline"] = load_baseline()
                    eqb = equity_baseline()
                    rep["equity_baseline"] = eqb
                    if eqb is not None:
                        rep["period_pnl_usdt"] = round(trade_pnl, 2)
                    else:
                        rep["period_pnl_usdt"] = None
                except Exception:  # noqa: BLE001
                    rep["baseline"] = {}
                    rep["equity_baseline"] = None
                    rep["period_pnl_usdt"] = None
                try:
                    from pa_agent.util import se_control

                    rep["self_evolving"] = se_control.self_evolving_markets_info()
                except Exception:  # noqa: BLE001
                    rep["self_evolving"] = {}
                period_pnl_val = rep.get("period_pnl_usdt")
                base_pnl = float(period_pnl_val) if isinstance(period_pnl_val, (int, float)) else trade_pnl
                rep["period_cost_usdt"] = round(total_cost_usdt, 2)
                rep["period_net_profit_usdt"] = round(base_pnl - total_cost_usdt, 2)
            return rep
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "error": str(exc), "totals": {}, "per_symbol": [], "daily": [], "curve": [], "events": []}
        finally:
            if isinstance(rep, dict):
                _PNL_CACHE["key"] = cache_key
                _PNL_CACHE["ts"] = time.time()
                _PNL_CACHE["data"] = rep
