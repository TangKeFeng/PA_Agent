"""盈亏统计基线重置：只影响本地统计，不删除交易所历史。"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from pa_agent.config.paths import PROJECT_ROOT

BASELINE_PATH: Path = PROJECT_ROOT / "records" / "auto_trade" / "pnl_baseline.json"


def load_baseline(path: Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else BASELINE_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def reset_at_ms() -> int:
    try:
        return max(0, int(load_baseline().get("reset_at_ms") or 0))
    except Exception:  # noqa: BLE001
        return 0


def equity_baseline() -> float | None:
    try:
        v = load_baseline().get("equity_baseline")
        if v in (None, ""):
            return None
        f = float(v)
        return f if f > 0 else None
    except Exception:  # noqa: BLE001
        return None


def period_base_equity() -> float | None:
    """用于计算本期盈亏的内部实际权益基准；旧基线没有该字段时回退 equity_baseline。"""
    try:
        b = load_baseline()
        v = b.get("equity_reset_actual", b.get("equity_baseline"))
        if v in (None, ""):
            return None
        f = float(v)
        return f if f > 0 else None
    except Exception:  # noqa: BLE001
        return None


def reset_pnl(
    settings: Any = None,
    *,
    path: Path | None = None,
    equity_baseline_override: float | None = None,
    reset_self_evolving: bool = False,
    self_evolving_markets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """记录当前时间为新统计起点；模拟盘同时清空本地模拟账户。"""
    from pa_agent.config.paths import SETTINGS_JSON_PATH
    from pa_agent.config.settings import load_settings
    from pa_agent.util import token_stats

    s = settings or load_settings(SETTINGS_JSON_PATH)
    pa_raw = token_stats.report()
    se_raw = token_stats.self_evolving_summary()
    now_ms = int(time.time() * 1000)
    extra = ""
    equity_base: float | None = None
    try:
        bt = getattr(s, "binance_trading", None)
        if bt is not None and bool(getattr(bt, "paper_mode", False)):
            from pa_agent.trading import paper_broker

            init = float(getattr(bt, "paper_initial_balance", 10000.0) or 10000.0)
            extra = "；" + str(paper_broker.reset_paper_account(init))
            equity_base = round(init, 4)
        elif bt is not None:
            try:
                from pa_agent.trading.auto_trade import make_client, parse_symbol_whitelist

                client = make_client(bt)
                bal = client.get_usdt_balance()
                wl = set(parse_symbol_whitelist(getattr(bt, "symbols", "")))
                positions = client.get_positions()
                if wl:
                    positions = [p for p in positions if str(p.get("symbol") or "").upper() in wl]
                unreal = sum(float(p.get("unrealized_pnl") or 0.0) for p in positions)
                equity_base = round(float(bal.get("balance") or 0.0) + unreal, 4)
            except Exception as exc:  # noqa: BLE001
                extra = f"；期初权益获取失败：{exc}"
    except Exception as exc:  # noqa: BLE001
        extra = f"；模拟盘重置失败：{exc}"
    actual_equity = equity_base
    if equity_baseline_override is not None:
        try:
            ov = float(equity_baseline_override)
            if ov > 0:
                equity_base = round(ov, 4)
        except (TypeError, ValueError):
            pass
    data = {
        "reset_at_ms": now_ms,
        "reset_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "equity_baseline": equity_base,
        "equity_reset_actual": actual_equity,
        "pa_cost_cny": round(float(pa_raw.get("cost_cny", 0.0) or 0.0), 6),
        "se_cost_cny": round(float(se_raw.get("cost_cny", 0.0) or 0.0), 6),
    }
    p = Path(path) if path else BASELINE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    msg = "盈亏记录已重置（仅统计此刻之后的新记录，不影响交易所历史）"
    if equity_base is not None:
        msg += f"；期初权益 {equity_base:.2f} U"
    se_result: dict[str, Any] | None = None
    if reset_self_evolving:
        try:
            from pa_agent.util import se_control

            se_result = se_control.reset_self_evolving(
                restart_if_running=True,
                markets=self_evolving_markets,
            )
            msg += f"；{se_result.get('message', 'Self-Evolving 已重置')}"
        except Exception as exc:  # noqa: BLE001
            se_result = {"ok": False, "message": f"Self-Evolving 重置失败：{exc}"}
            msg += f"；{se_result['message']}"
    result: dict[str, Any] = {"ok": True, "message": msg + extra, "baseline": data}
    if se_result is not None:
        result["self_evolving"] = se_result
    return result
