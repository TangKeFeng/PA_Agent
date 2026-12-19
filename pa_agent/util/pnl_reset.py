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


def reset_pnl(settings: Any = None, *, path: Path | None = None) -> dict[str, Any]:
    """记录当前时间为新统计起点；模拟盘同时清空本地模拟账户。"""
    from pa_agent.config.paths import SETTINGS_JSON_PATH
    from pa_agent.config.settings import load_settings
    from pa_agent.util import token_stats

    s = settings or load_settings(SETTINGS_JSON_PATH)
    pa_raw = token_stats.report()
    se_raw = token_stats.self_evolving_summary()
    now_ms = int(time.time() * 1000)
    data = {
        "reset_at_ms": now_ms,
        "reset_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "pa_cost_cny": round(float(pa_raw.get("cost_cny", 0.0) or 0.0), 6),
        "se_cost_cny": round(float(se_raw.get("cost_cny", 0.0) or 0.0), 6),
    }
    extra = ""
    try:
        bt = getattr(s, "binance_trading", None)
        if bt is not None and bool(getattr(bt, "paper_mode", False)):
            from pa_agent.trading import paper_broker

            init = float(getattr(bt, "paper_initial_balance", 10000.0) or 10000.0)
            extra = "；" + str(paper_broker.reset_paper_account(init))
    except Exception as exc:  # noqa: BLE001
        extra = f"；模拟盘重置失败：{exc}"
    p = Path(path) if path else BASELINE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "message": "盈亏记录已重置（仅统计此刻之后的新记录，不影响交易所历史）" + extra,
        "baseline": data,
    }
