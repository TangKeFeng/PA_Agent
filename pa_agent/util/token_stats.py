"""Token usage & cost / net-profit statistics for PA Agent.

Aggregates ``usage_total`` from persisted analysis records under records/,
combines with Self-Evolving Trader's token ledger, estimates CNY cost with
DeepSeek deepseek-flash official pricing, and computes net profit of the paper
trading account (paper PnL minus AI token cost).

Run: python -m pa_agent.util.token_stats
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pa_agent.config.paths import PROJECT_ROOT

RECORDS_DIR = PROJECT_ROOT / "records"
SE_LEDGER = PROJECT_ROOT.parent / "Self-Evolving_Trader" / "web" / ".token_usage.json"
PAPER_STATE_PATH = PROJECT_ROOT / "records" / "auto_trade" / "paper_state.json"
_BJ = ZoneInfo("Asia/Shanghai")
_TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-(\d{2})")

#: USDT(≈USD) -> CNY conversion used to compare paper PnL with CNY AI cost.
USDCNY_RATE = float(os.environ.get("PA_USDCNY_RATE", "7.2") or 7.2)

# DeepSeek official pricing (CNY per 1M tokens), deepseek-flash, 2026-12.
PRICING = {
    "cache_hit": {"peak": 0.04, "offpeak": 0.02},
    "cache_miss": {"peak": 2.0, "offpeak": 1.0},
    "output": {"peak": 8.0, "offpeak": 4.0},
}


def is_peak_time(dt: datetime) -> bool:
    dt = dt.astimezone(_BJ)
    if dt.weekday() >= 5:
        return False
    t = dt.time()
    return (dtime(9, 0) <= t < dtime(12, 0)) or (dtime(14, 0) <= t < dtime(18, 0))


def _cost(cache_hit: int, cache_miss: int, completion: int, *, peak: bool) -> float:
    key = "peak" if peak else "offpeak"
    return (
        max(0, cache_hit) / 1_000_000 * PRICING["cache_hit"][key]
        + max(0, cache_miss) / 1_000_000 * PRICING["cache_miss"][key]
        + max(0, completion) / 1_000_000 * PRICING["output"][key]
    )


def _record_time(path: Path) -> datetime | None:
    m = _TS_RE.search(path.name)
    if not m:
        return None
    try:
        return datetime(
            int(m.group(1)[0:4]), int(m.group(1)[5:7]), int(m.group(1)[8:10]),
            int(m.group(2)), int(m.group(3)), int(m.group(4)), tzinfo=_BJ,
        )
    except ValueError:
        return None


def collect_records() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not RECORDS_DIR.exists():
        return out
    for path in sorted(RECORDS_DIR.rglob("*.json")):
        if "auto_trade" in path.parts:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(data, dict):
            continue
        usage = data.get("usage_total")
        if not (isinstance(usage, dict) and usage):
            continue
        prompt = int(usage.get("prompt_tokens", 0) or 0)
        completion = int(usage.get("completion_tokens", 0) or 0)
        cached = int(usage.get("cached_prompt_tokens", 0) or 0)
        hit = min(max(cached, 0), prompt)
        miss = max(prompt - hit, 0)
        dt = _record_time(path)
        peak = bool(dt and is_peak_time(dt))
        out.append(
            {
                "file": str(path.relative_to(RECORDS_DIR)),
                "symbol": data.get("meta_symbol") or data.get("symbol") or "",
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "cached_prompt_tokens": hit,
                "cache_miss_tokens": miss,
                "peak": peak,
                "cost_cny": round(_cost(hit, miss, completion, peak=peak), 6),
            }
        )
    return out


def report() -> dict[str, Any]:
    rows = collect_records()
    prompt = sum(r["prompt_tokens"] for r in rows)
    completion = sum(r["completion_tokens"] for r in rows)
    cached = sum(r["cached_prompt_tokens"] for r in rows)
    cache_hit = min(cached, prompt)
    cache_miss = max(prompt - cache_hit, 0)
    return {
        "records": len(rows),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cached_prompt_tokens": cache_hit,
        "cache_miss_tokens": cache_miss,
        "total_tokens": prompt + completion,
        "cost_cny": round(sum(r["cost_cny"] for r in rows), 4),
        "cost_cny_offpeak": round(_cost(cache_hit, cache_miss, completion, peak=False), 4),
        "cost_cny_peak": round(_cost(cache_hit, cache_miss, completion, peak=True), 4),
        "per_record": rows,
    }


def self_evolving_summary() -> dict[str, Any]:
    """Read Self-Evolving Trader's persistent token ledger (same machine)."""
    if not SE_LEDGER.exists():
        return {"available": False, "calls": 0, "prompt_tokens": 0,
                "completion_tokens": 0, "cost_cny": 0.0, "legacy_cost_cny": 0.0}
    try:
        data = json.loads(SE_LEDGER.read_text(encoding="utf-8"))
        totals = data.get("totals") or {}
        legacy = data.get("legacy") or {}
        return {
            "available": True,
            "calls": int(totals.get("calls", 0) or 0),
            "prompt_tokens": int(totals.get("prompt", 0) or 0),
            "completion_tokens": int(totals.get("completion", 0) or 0),
            "cost_cny": float(totals.get("cost_cny", 0.0) or 0.0),
            "legacy_cost_cny": float(legacy.get("cost_cny", 0.0) or 0.0),
        }
    except Exception:  # noqa: BLE001
        return {"available": False, "calls": 0, "prompt_tokens": 0,
                "completion_tokens": 0, "cost_cny": 0.0, "legacy_cost_cny": 0.0}


def _baseline_costs() -> tuple[float, float]:
    try:
        from pa_agent.util.pnl_reset import load_baseline

        b = load_baseline()
        return max(0.0, float(b.get("pa_cost_cny", 0.0) or 0.0)), max(0.0, float(b.get("se_cost_cny", 0.0) or 0.0))
    except Exception:  # noqa: BLE001
        return 0.0, 0.0


def cost_summary() -> dict[str, Any]:
    """Combined AI token cost: period (since PnL reset) + all-time cumulative."""
    pa = report()
    se = self_evolving_summary()
    base_pa, base_se = _baseline_costs()
    raw_pa = float(pa["cost_cny"])
    raw_se = float(se["cost_cny"])
    pa_cost = max(0.0, raw_pa - base_pa)
    se_cost = max(0.0, raw_se - base_se)
    total_cny = pa_cost + se_cost
    all_cny = raw_pa + raw_se
    return {
        "pa_cost_cny": round(pa_cost, 4),
        "pa_records": int(pa["records"]),
        "pa_total_tokens": int(pa["total_tokens"]),
        "se_cost_cny": round(se_cost, 4),
        "se_calls": int(se["calls"]),
        "se_total_tokens": int(se["prompt_tokens"]) + int(se["completion_tokens"]),
        "se_available": bool(se["available"]),
        "total_cost_cny": round(total_cny, 4),
        "usdcny_rate": USDCNY_RATE,
        "total_cost_usdt": round(total_cny / USDCNY_RATE, 4),
        "all_pa_cost_cny": round(raw_pa, 4),
        "all_se_cost_cny": round(raw_se, 4),
        "all_total_cost_cny": round(all_cny, 4),
        "all_total_cost_usdt": round(all_cny / USDCNY_RATE, 4),
    }


def paper_account_summary() -> dict[str, Any]:
    """Live paper account equity summary (balance + unrealized PnL)."""
    if not PAPER_STATE_PATH.exists():
        return {"available": False, "initial": 0.0, "balance": 0.0,
                "unrealized": 0.0, "equity": 0.0, "pnl_usdt": 0.0}
    try:
        state = json.loads(PAPER_STATE_PATH.read_text(encoding="utf-8"))
        initial = float(state.get("initial_balance", 0.0) or 0.0)
        balance = float(state.get("balance", 0.0) or 0.0)
        from pa_agent.trading import paper_broker

        client = paper_broker.PaperClient(initial or 10000.0)
        positions = client.get_positions()
        unrealized = sum(float(p.get("unrealized_pnl") or 0.0) for p in positions)
        equity = balance + unrealized
        return {
            "available": True,
            "initial": initial,
            "balance": round(balance, 4),
            "unrealized": round(unrealized, 4),
            "equity": round(equity, 4),
            "pnl_usdt": round(equity - initial, 4),
        }
    except Exception:  # noqa: BLE001
        return {"available": False, "initial": 0.0, "balance": 0.0,
                "unrealized": 0.0, "equity": 0.0, "pnl_usdt": 0.0}


def combined_report() -> dict[str, Any]:
    costs = cost_summary()
    paper = paper_account_summary()
    net_usdt = paper["pnl_usdt"] - costs["total_cost_usdt"] if paper["available"] else 0.0
    return {"costs": costs, "paper": paper, "net_profit_usdt": round(net_usdt, 4)}


def format_report(rep: dict[str, Any] | None = None) -> str:
    r = rep or combined_report()
    c = r["costs"]
    p = r["paper"]
    pa = report()
    lines = [
        "=== AI Token 成本 & 模拟盘净利润 ===",
        f"[PA Agent] {pa['records']} 条分析 | 输入 {pa['prompt_tokens']:,}（缓存命中 {pa['cached_prompt_tokens']:,}）"
        f" | 输出 {pa['completion_tokens']:,} | 成本 ¥{c['pa_cost_cny']:.4f}",
        f"[Self-Evolving] {c['se_calls']} 次调用 | 输入+输出 {c['se_total_tokens']:,} tokens | "
        f"成本 ¥{c['se_cost_cny']:.4f}（含历史保守估算）",
        f"AI 总成本: ¥{c['total_cost_cny']:.4f} ≈ {c['total_cost_usdt']:.4f} USDT（按 1 USDT={c['usdcny_rate']} CNY）",
    ]
    if p["available"]:
        lines += [
            f"模拟盘: 初始 {p['initial']:.2f} | 余额 {p['balance']:.2f} | 浮盈 {p['unrealized']:+.2f} | "
            f"总权益 {p['equity']:.2f} | 交易盈亏 {p['pnl_usdt']:+.2f} U",
            f"扣除 AI 成本后净利润: {r['net_profit_usdt']:+.4f} USDT",
        ]
    else:
        lines.append("模拟盘: 无账户数据")
    for row in pa["per_record"]:
        lines.append(
            f"  {row['file']}: in {row['prompt_tokens']:,} (hit {row['cached_prompt_tokens']:,}), "
            f"out {row['completion_tokens']:,}, 成本 ¥{row['cost_cny']:.4f}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_report())
