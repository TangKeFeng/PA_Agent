"""模拟盘盈亏统计图表窗口：各币种盈亏、资金曲线、每日盈亏、每笔事件、明细表."""
from __future__ import annotations

import logging
from typing import Any

import pyqtgraph as pg
from PyQt6.QtCore import QObject, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pa_agent.config.settings import Settings

logger = logging.getLogger(__name__)

_GREEN = "#3fb950"
_RED = "#f85149"
_MUTED = "#8b949e"


class _PnLWorkerBridge(QObject):
    ready = pyqtSignal(object)


def _set_signed(label: QLabel, value: float, fmt: str = "{:+.2f}") -> None:
    label.setText(fmt.format(value))
    label.setStyleSheet(f"color: {_GREEN if value >= 0 else _RED}; font-weight: 600;")


def _thin_ticks(labels: list[str], values: list[Any], max_ticks: int = 12) -> list[list[tuple[Any, str]]]:
    n = len(labels)
    step = max(1, (n + max_ticks - 1) // max_ticks)
    return [[(i, labels[i]) for i in range(0, n, step)]]


class BinancePnlStatsDialog(QDialog):
    """模拟盘交易盈亏的多维度统计图表."""

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._busy = False
        self.setWindowTitle("盈亏统计图表")
        self.setMinimumSize(1180, 820)
        self._setup_ui()
        self._bridge = _PnLWorkerBridge(self)
        self._bridge.ready.connect(self._on_worker_done)
        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self._refresh(silent=True))
        self._timer.start(5000)
        QTimer.singleShot(100, lambda: self._refresh(silent=False))

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        top = QHBoxLayout()
        self._title = QLabel("交易盈亏统计 & 各币种表现")
        self._title.setStyleSheet("font-size: 15px; font-weight: 700;")
        top.addWidget(self._title)
        top.addStretch(1)
        self._status_label = QLabel("")
        self._status_label.setStyleSheet(f"color: {_MUTED};")
        top.addWidget(self._status_label)
        self._reset_btn = QPushButton("重置盈亏记录")
        self._reset_btn.clicked.connect(self._on_reset_pnl)
        top.addWidget(self._reset_btn)
        self._refresh_btn = QPushButton("刷新")
        self._refresh_btn.clicked.connect(lambda: self._refresh(silent=False))
        top.addWidget(self._refresh_btn)
        root.addLayout(top)

        # summary rows
        row1 = QHBoxLayout()
        self._sum_labels: dict[str, QLabel] = {}
        for key, text in (
            ("equity", "总权益:"),
            ("equity_baseline", "期初权益:"),
            ("period_pnl", "本期盈亏:"),
            ("trade_pnl", "交易盈亏:"),
            ("realized", "已实现:"),
            ("unrealized", "浮动盈亏:"),
            ("max_drawdown", "最大回撤:"),
        ):
            row1.addWidget(QLabel(text))
            lbl = QLabel("—")
            self._sum_labels[key] = lbl
            row1.addWidget(lbl)
            row1.addSpacing(10)
        row1.addStretch(1)
        root.addLayout(row1)

        row2 = QHBoxLayout()
        for key, text in (
            ("events", "平仓事件:"),
            ("win_rate", "胜率:"),
            ("avg_win", "均盈:"),
            ("avg_loss", "均亏:"),
            ("profit_factor", "盈亏比:"),
            ("ai_cost", "AI成本:"),
            ("net_profit", "扣成本净利:"),
            ("period_net", "本期净盈亏(扣AI成本):"),
        ):
            row2.addWidget(QLabel(text))
            lbl = QLabel("—")
            self._sum_labels[key] = lbl
            row2.addWidget(lbl)
            row2.addSpacing(10)
        row2.addStretch(1)
        root.addLayout(row2)

        # charts 2x2
        self._charts = pg.GraphicsLayoutWidget()
        self._charts.setBackground(None)
        self._plot_sym = self._charts.addPlot(row=0, col=0)
        self._plot_curve = self._charts.addPlot(row=0, col=1)
        self._plot_day = self._charts.addPlot(row=1, col=0)
        self._plot_evt = self._charts.addPlot(row=1, col=1)
        for plot in (self._plot_sym, self._plot_curve, self._plot_day, self._plot_evt):
            plot.showGrid(x=False, y=True, alpha=0.2)
            plot.getViewBox().setDefaultPadding(0.12)
        root.addWidget(self._charts, 4)

        # per-symbol table
        self._table = QTableWidget(0, 10)
        self._table.setHorizontalHeaderLabels(
            ["币种", "已实现", "浮动", "合计", "事件数", "胜率", "平均盈利", "平均亏损", "盈亏比", "挂单/持仓"]
        )
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setMaximumHeight(220)
        root.addWidget(self._table, 2)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(self.reject)
        close_box.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        bottom.addWidget(close_box)
        root.addLayout(bottom)

    # ── data loading ──────────────────────────────────────────────────────────

    def _on_reset_pnl(self) -> None:
        try:
            default_base = float(getattr(self._settings.binance_trading, "principal_usdt", 0.0) or 500.0)
            if default_base <= 0:
                default_base = 500.0
        except Exception:  # noqa: BLE001
            default_base = 500.0
        dlg = QDialog(self)
        dlg.setWindowTitle("重置盈亏记录")
        lay = QVBoxLayout(dlg)
        info = QLabel(
            "将以该值作为期初权益并同步投入本金，本期盈亏从 0 开始重新统计。\n"
            "实盘不删除币安历史成交，旧记录不再计入。"
        )
        info.setWordWrap(True)
        lay.addWidget(info)
        form = QFormLayout()
        spin = QDoubleSpinBox()
        spin.setDecimals(2)
        spin.setRange(0.01, 1_000_000_000.0)
        spin.setSingleStep(10.0)
        spin.setValue(default_base)
        form.addRow("期初权益 / 投入本金（USDT）：", spin)
        lay.addLayout(form)
        se_targets: list[tuple[str, QCheckBox, QComboBox]] = []
        try:
            from pa_agent.util import se_control

            se_info = se_control.self_evolving_markets_info()
            se_label = QLabel("当前 Self-Evolving 市场：" + str(se_info.get("summary", "无")))
            se_label.setWordWrap(True)
            lay.addWidget(se_label)
            markets = se_info.get("markets") or []
            by_sym: dict[str, str] = {}
            for m in markets:
                if isinstance(m, dict):
                    sym = str(m.get("symbol") or "").upper()
                    if sym and (sym not in by_sym or m.get("active")):
                        by_sym[sym] = str(m.get("interval") or se_info.get("timeframe", "15m"))
            whitelist = [str(x).upper() for x in (se_info.get("whitelist") or []) if str(x).strip()]
            default_tf = str(se_info.get("timeframe", "15m"))
            if whitelist:
                hint = QLabel("白名单币种同步（勾选后写入 SE；已有该币种/周期则保留，缺失则添加）：")
                hint.setWordWrap(True)
                lay.addWidget(hint)
                grid = QVBoxLayout()
                for sym in whitelist:
                    row = QHBoxLayout()
                    cb = QCheckBox(sym)
                    cb.setChecked(True)
                    combo = QComboBox()
                    combo.addItems(["1m", "5m", "15m", "30m", "1h", "4h"])
                    cur_tf = by_sym.get(sym, default_tf)
                    if combo.findText(cur_tf) >= 0:
                        combo.setCurrentText(cur_tf)
                    row.addWidget(cb)
                    row.addWidget(combo)
                    row.addStretch(1)
                    grid.addLayout(row)
                    se_targets.append((sym, cb, combo))
                lay.addLayout(grid)
        except Exception:  # noqa: BLE001
            pass
        se_check = QCheckBox("同时重置 Self-Evolving（归档当前局并重启，并同步所选币种/周期，不平掉交易所持仓/订单）")
        se_check.setChecked(False)
        lay.addWidget(se_check)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Ok).setText("下一步")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        lay.addWidget(box)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        val = float(spin.value())
        reset_se = se_check.isChecked()
        selections = [
            {"symbol": sym, "interval": combo.currentText()}
            for sym, cb, combo in se_targets if cb.isChecked()
        ]
        lines = [
            f"期初权益与投入本金设为 {val:.2f} U，本期盈亏从 0 开始重算。",
            "实盘不删除币安历史；模拟盘会同时重置模拟账户；AI 成本从当前值重新累计。",
        ]
        if reset_se:
            sel_text = "、".join(f"{x['symbol']} {x['interval']}" for x in selections) or "无"
            lines.append(
                "同时重置 Self-Evolving：会归档当前局、清空桥接状态并重启服务；"
                f"同步所选市场：{sel_text}；不会平掉交易所实际持仓/挂单。"
            )
        lines.append("")
        lines.append("确定吗？")
        ans = QMessageBox.question(
            self,
            "确认重置",
            "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            from pa_agent.config.paths import SETTINGS_JSON_PATH
            from pa_agent.config.settings import save_settings
            from pa_agent.util import pnl_reset

            self._settings.binance_trading.principal_usdt = float(val)
            save_settings(self._settings, SETTINGS_JSON_PATH)
            res = pnl_reset.reset_pnl(
                equity_baseline_override=float(val),
                reset_self_evolving=reset_se,
                self_evolving_markets=selections if reset_se else None,
            )
            QMessageBox.information(self, "重置完成", res.get("message", "已重置"))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "重置失败", str(exc))
            return
        self._refresh(silent=False)

    def _refresh(self, *, silent: bool) -> None:
        if self._busy:
            return
        self._busy = True
        self._refresh_btn.setEnabled(False)
        if not silent:
            self._status_label.setText("加载中…")

        import threading

        def _work() -> Any:
            payload: dict[str, Any]
            try:
                from pa_agent.config.paths import SETTINGS_JSON_PATH
                from pa_agent.config.settings import load_settings
                from pa_agent.util.pnl_stats import build_live_pnl_report, build_pnl_report
                from pa_agent.util import token_stats

                cfg = load_settings(SETTINGS_JSON_PATH).binance_trading
                if getattr(cfg, "paper_mode", False):
                    rep = build_pnl_report()
                else:
                    rep = build_live_pnl_report(cfg)
                try:
                    cost = token_stats.cost_summary()
                except Exception:  # noqa: BLE001
                    cost = None
                payload = {"ok": True, "report": rep, "cost": cost}
            except Exception as exc:  # noqa: BLE001
                logger.exception("pnl stats build failed")
                payload = {"ok": False, "error": str(exc)}
            self._bridge.ready.emit(payload)

        threading.Thread(target=_work, name="pnl-stats-worker", daemon=True).start()

    def _on_worker_done(self, payload: Any) -> None:
        self._busy = False
        self._refresh_btn.setEnabled(True)
        if not isinstance(payload, dict):
            return
        if not payload.get("ok"):
            self._status_label.setStyleSheet(f"color: {_RED};")
            self._status_label.setText(f"加载失败：{payload.get('error')}")
            return
        try:
            self._apply_report(payload.get("report") or {}, payload.get("cost"))
        except Exception as exc:  # noqa: BLE001
            logger.exception("apply pnl report failed")
            self._status_label.setStyleSheet(f"color: {_RED};")
            self._status_label.setText(f"渲染失败：{exc}")

    # ── rendering ─────────────────────────────────────────────────────────────

    def _apply_report(self, rep: dict[str, Any], cost: dict[str, Any] | None) -> None:
        if not rep.get("available"):
            self._status_label.setStyleSheet(f"color: {_MUTED};")
            self._status_label.setText("暂无交易记录")
            return
        t = rep["totals"]
        s = self._sum_labels
        s["equity"].setText(f"{t['equity']:.2f} U")
        eqb = rep.get("equity_baseline")
        s["equity_baseline"].setText(f"{float(eqb):.2f} U" if isinstance(eqb, (int, float)) and eqb > 0 else "—")
        period_pnl = rep.get("period_pnl_usdt")
        if isinstance(period_pnl, (int, float)):
            _set_signed(s["period_pnl"], float(period_pnl), "{:+.2f} U")
        else:
            s["period_pnl"].setText("—")
        _set_signed(s["trade_pnl"], t["trade_pnl"], "{:+.2f} U")
        _set_signed(s["realized"], t["realized"], "{:+.2f}")
        _set_signed(s["unrealized"], t["unrealized"], "{:+.2f}")
        _set_signed(s["max_drawdown"], t["max_drawdown"], "{:+.2f}")
        s["events"].setText(f"{t['events']} 笔")
        s["win_rate"].setText(
            f"{t['win_rate']:.1f}%" if t["win_rate"] is not None else "—"
        )
        _set_signed(s["avg_win"], t["avg_win"], "{:+.2f}")
        _set_signed(s["avg_loss"], t["avg_loss"], "{:+.2f}")
        s["profit_factor"].setText(
            f"{t['profit_factor']}" if t["profit_factor"] is not None else "—"
        )
        if isinstance(cost, dict):
            total_cny = float(cost.get("total_cost_cny") or 0.0)
            usdt = float(cost.get("total_cost_usdt") or 0.0)
            s["ai_cost"].setText(f"¥{total_cny:.2f} ≈ {usdt:.2f} U")
            net = float(t["trade_pnl"]) - usdt
            _set_signed(s["net_profit"], net, "{:+.2f} U")
            period_base = float(period_pnl) if isinstance(period_pnl, (int, float)) else float(t["trade_pnl"])
            _set_signed(s["period_net"], period_base - usdt, "{:+.2f} U")
        else:
            s["ai_cost"].setText("—")
            s["net_profit"].setText("—")
            s["period_net"].setText("—")

        self._draw_symbol_chart(rep["per_symbol"])
        self._draw_curve_chart(rep["curve"])
        self._draw_day_chart(rep["daily"])
        self._draw_event_chart(rep["events"])
        self._fill_table(rep["per_symbol"])

        self._status_label.setStyleSheet(f"color: {_MUTED};")
        scope = f" · {rep.get('scope_note')}" if rep.get("scope_note") else ""
        self._status_label.setText(f"更新于 {rep.get('generated_at', '')}{scope}")

    @staticmethod
    def _empty_plot(plot: pg.PlotItem, title: str) -> None:
        plot.clear()
        plot.setTitle(f"<span style='color:#c9d1d9'>{title}</span>", size="11pt")
        txt = pg.TextItem("暂无数据", anchor=(0.5, 0.5), color=_MUTED)
        plot.addItem(txt)
        txt.setPos(0.5, 0.5)
        plot.hideAxis("left")
        plot.hideAxis("bottom")

    @staticmethod
    def _style_plot(plot: pg.PlotItem, title: str) -> None:
        plot.clear()
        plot.showAxis("left")
        plot.showAxis("bottom")
        pen = pg.mkPen(_MUTED)
        plot.getAxis("left").setPen(pen)
        plot.getAxis("bottom").setPen(pen)
        plot.setTitle(f"<span style='color:#c9d1d9'>{title}</span>", size="11pt")
        plot.showGrid(x=False, y=True, alpha=0.2)
        plot.addItem(
            pg.InfiniteLine(
                pos=0, angle=0,
                pen=pg.mkPen((140, 140, 140, 140), style=Qt.PenStyle.DashLine),
            )
        )

    def _draw_symbol_chart(self, rows: list[dict[str, Any]]) -> None:
        plot = self._plot_sym
        title = "各币种盈亏（已实现+浮动, USDT）"
        if not rows:
            self._empty_plot(plot, title)
            return
        self._style_plot(plot, title)
        labels = [r["symbol"].replace("USDT", "") for r in rows]
        values = [float(r["total"]) for r in rows]
        xs = list(range(len(rows)))
        brushes = [
            pg.mkBrush(63, 185, 80, 200) if v >= 0 else pg.mkBrush(248, 81, 73, 200)
            for v in values
        ]
        plot.addItem(pg.BarGraphItem(x=xs, height=values, width=0.58, brushes=brushes, pen=pg.mkPen(None)))
        plot.getAxis("bottom").setTicks(_thin_ticks(labels, values, 14))
        for x, v in zip(xs, values):
            txt = pg.TextItem(f"{v:+.1f}", anchor=(0.5, 1.0 if v >= 0 else 0.0),
                              color=_GREEN if v >= 0 else _RED)
            plot.addItem(txt)
            txt.setPos(x, v)

    def _draw_curve_chart(self, curve: list[dict[str, Any]]) -> None:
        plot = self._plot_curve
        title = "累计已实现盈亏曲线（USDT）"
        if not curve:
            self._empty_plot(plot, title)
            return
        self._style_plot(plot, title)
        xs = list(range(len(curve)))
        ys = [float(c["cum"]) for c in curve]
        plot.plot(xs, ys, pen=pg.mkPen(_GREEN if ys[-1] >= 0 else _RED, width=2))
        ticks = _thin_ticks([c["time_str"] for c in curve], ys, 6)
        plot.getAxis("bottom").setTicks(ticks)

    def _draw_day_chart(self, daily: list[dict[str, Any]]) -> None:
        plot = self._plot_day
        title = "每日已实现盈亏（USDT）"
        if not daily:
            self._empty_plot(plot, title)
            return
        self._style_plot(plot, title)
        labels = [d["day"][5:] for d in daily]
        values = [float(d["pnl"]) for d in daily]
        xs = list(range(len(daily)))
        brushes = [
            pg.mkBrush(63, 185, 80, 200) if v >= 0 else pg.mkBrush(248, 81, 73, 200)
            for v in values
        ]
        plot.addItem(pg.BarGraphItem(x=xs, height=values, width=0.55, brushes=brushes, pen=pg.mkPen(None)))
        plot.getAxis("bottom").setTicks(_thin_ticks(labels, values, 12))

    def _draw_event_chart(self, events: list[dict[str, Any]]) -> None:
        plot = self._plot_evt
        title = "每笔平仓事件盈亏（USDT）"
        if not events:
            self._empty_plot(plot, title)
            return
        self._style_plot(plot, title)
        labels = [e.get("symbol_short") or e.get("symbol", "") for e in events]
        values = [float(e["pnl"]) for e in events]
        xs = list(range(len(events)))
        brushes = [
            pg.mkBrush(63, 185, 80, 200) if v >= 0 else pg.mkBrush(248, 81, 73, 200)
            for v in values
        ]
        plot.addItem(pg.BarGraphItem(x=xs, height=values, width=0.6, brushes=brushes, pen=pg.mkPen(None)))
        plot.getAxis("bottom").setTicks(_thin_ticks(labels, values, 14))

    def _fill_table(self, rows: list[dict[str, Any]]) -> None:
        tbl = self._table
        tbl.setRowCount(len(rows))
        for r, row in enumerate(rows):
            wr = f"{row['win_rate']:.0f}%" if row.get("win_rate") is not None else "—"
            pf = f"{row['profit_factor']}" if row.get("profit_factor") is not None else "—"
            qty = float(row.get("open_qty") or 0.0)
            pos_txt = f"{'多' if qty > 0 else '空'}{abs(qty):g}" if qty else "—"
            pend = int(row.get("pending") or 0)
            if pend:
                pos_txt = f"挂单{pend} / {pos_txt}" if qty else f"挂单{pend}"
            vals = [
                row["symbol"],
                f"{row['realized']:+.2f}",
                f"{row['unrealized']:+.2f}",
                f"{row['total']:+.2f}",
                str(row["events"]),
                wr,
                f"{row['avg_win']:+.2f}" if row["avg_win"] else "—",
                f"{row['avg_loss']:+.2f}" if row["avg_loss"] else "—",
                pf,
                pos_txt,
            ]
            for c, text in enumerate(vals):
                item = QTableWidgetItem(text)
                if c in (1, 2, 3):
                    try:
                        v = float(text)
                        item.setForeground(QColor(_GREEN if v >= 0 else _RED))
                    except ValueError:
                        pass
                tbl.setItem(r, c, item)
