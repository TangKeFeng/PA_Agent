"""Standalone launch of the trade confirmation dialog for external bridges.

Reads JSON ``{"plan": {...}, "testnet": bool, "countdown_s": int}`` from stdin.
Exit code 0 = user confirmed, 1 = cancelled / timed out.
"""
from __future__ import annotations

import json
import sys


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:  # noqa: BLE001
        return 1
    plan_data = payload.get("plan") or {}
    try:
        from pa_agent.trading.auto_trade import TradePlan

        plan = TradePlan.from_dict(plan_data)
    except Exception:  # noqa: BLE001
        return 1

    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication

    from pa_agent.gui.binance_trade_confirm_dialog import BinanceTradeConfirmDialog

    app = QApplication(sys.argv)
    dlg = BinanceTradeConfirmDialog(
        plan,
        testnet=bool(payload.get("testnet")),
        paper=bool(payload.get("paper")),
        countdown_s=int(payload.get("countdown_s") or 30),
    )
    dlg.setWindowTitle("Self-Evolving 实盘下单确认")
    dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    dlg.raise_()
    return 0 if dlg.exec() else 1


if __name__ == "__main__":
    raise SystemExit(main())
