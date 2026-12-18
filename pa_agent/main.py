"""Application entry point for PA Agent."""
from __future__ import annotations

import logging
import sys

from PyQt6.QtWidgets import QApplication

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    # Early diagnostics before Qt / heavy imports: crash dumps + file logging.
    from pa_agent.util.crash_diagnostics import enable_crash_diagnostics, log_startup_diagnostics
    from pa_agent.util.logging import configure_logging

    enable_crash_diagnostics()
    configure_logging()
    log_startup_diagnostics()

    argv = list(sys.argv if argv is None else argv)
    app = QApplication(argv)
    app.setApplicationName("PA Agent")

    from pa_agent.gui.theme import apply_theme
    apply_theme(app)

    logger.info("PA Agent starting up")

    # Bootstrap all components (settings, data source, AI client, etc.)
    from pa_agent.app_context import AppContext
    ctx = AppContext.bootstrap()

    # Update logging with the real API key now that settings are loaded
    if ctx.settings is not None:
        from pa_agent.util.logging import configure_logging, update_api_key
        configure_logging(api_key=ctx.settings.provider.api_key)
        from pa_agent.util.crash_diagnostics import log_startup_diagnostics
        log_startup_diagnostics()

    # Build and show the main window
    from pa_agent.gui.main_window import MainWindow
    window = MainWindow(ctx)
    window.show()

    # 恢复未成交的币安自动交易挂单监控（成交后自动补挂止损/止盈）
    try:
        bt_cfg = getattr(getattr(ctx, "settings", None), "binance_trading", None)
        if bt_cfg is not None and getattr(bt_cfg, "enabled", False):
            import threading

            from pa_agent.trading.auto_trade import resume_pending_trades

            threading.Thread(
                target=resume_pending_trades,
                args=(bt_cfg.model_copy(deep=True),),
                daemon=True,
                name="binance-trade-resume",
            ).start()
    except Exception as exc:  # noqa: BLE001
        logger.warning("resume pending auto trades failed: %s", exc)

    logger.info("Main window shown")
    code = app.exec()

    # 退出前处理仍在运行的线程：先给宽限，仍有顽固线程就直接绕开解释器收尾。
    from pa_agent.util.qt_threads import drain_parked, hard_exit

    if drain_parked(4.0) > 0:
        hard_exit(code)
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
