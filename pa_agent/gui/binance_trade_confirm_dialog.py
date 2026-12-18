"""币安自动下单确认对话框（倒计时自动取消）."""
from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from pa_agent.trading.auto_trade import TradePlan


class BinanceTradeConfirmDialog(QDialog):
    """Show the computed order plan and wait for the user's confirmation."""

    def __init__(
        self,
        plan: TradePlan,
        *,
        testnet: bool = False,
        paper: bool = False,
        countdown_s: int = 30,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._remaining = max(5, int(countdown_s))
        self.setWindowTitle("币安自动下单确认")
        self.setMinimumWidth(460)
        self._setup_ui(plan, testnet, paper)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)

    def _setup_ui(self, plan: TradePlan, testnet: bool, paper: bool = False) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        if paper:
            env_txt = "模拟盘（本地虚拟资金，不发送真实委托）"
            env_color = "#3fb950"
        elif testnet:
            env_txt = "测试网（模拟资金）"
            env_color = "#3fb950"
        else:
            env_txt = "实盘（真实资金）"
            env_color = "#e6b800"
        env_label = QLabel(f"下单环境：{env_txt}")
        env_label.setStyleSheet(f"color: {env_color}; font-weight: 700;")
        root.addWidget(env_label)

        head = QLabel(
            f"{plan.symbol} · {plan.timeframe or '—'} · {plan.order_type} · {plan.direction}"
            f" · 置信度 {plan.confidence}"
        )
        head.setStyleSheet("font-size: 14px; font-weight: 600;")
        root.addWidget(head)

        price_group = QGroupBox("委托价格")
        pf = QFormLayout(price_group)
        pf.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        pf.addRow("入场价:", QLabel(plan.entry_price_str))
        pf.addRow("止损价:", QLabel(plan.stop_loss_str))
        pf.addRow(
            "止盈 1:",
            QLabel(f"{plan.tp1_price_str}  （数量 {plan.tp1_qty_str or '—'}）"),
        )
        tp2_txt = (
            f"{plan.tp2_price_str}  （数量 {plan.tp2_qty_str}）"
            if plan.tp2_qty_str
            else "—（手数过小，仅挂 TP1 全平）"
        )
        pf.addRow("止盈 2:", QLabel(tp2_txt))
        root.addWidget(price_group)

        size_group = QGroupBox("仓位与风险")
        sf = QFormLayout(size_group)
        sf.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        sf.addRow("下单数量:", QLabel(f"{plan.quantity_str}（名义价值 {plan.notional:.2f} USDT）"))
        sf.addRow("杠杆 / 保证金:", QLabel(f"{plan.leverage}x 逐仓，约 {plan.margin_required:.2f} USDT"))
        sf.addRow("账户可用权益:", QLabel(f"{plan.equity:.2f} USDT"))
        sf.addRow("最大亏损（触发止损）:", QLabel(f"约 {plan.risk_amount:.2f} USDT"))
        sf.addRow("止损距离:", QLabel(f"{plan.stop_distance:g}"))
        root.addWidget(size_group)

        self._countdown_label = QLabel("")
        self._countdown_label.setStyleSheet("color: #e6b800;")
        root.addWidget(self._countdown_label)
        self._update_countdown_text()

        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.button(QDialogButtonBox.StandardButton.Ok).setText("确认下单")
        btn_box.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btn_box.accepted.connect(self._on_confirm)
        btn_box.rejected.connect(self.reject)
        self._ok_button = btn_box.button(QDialogButtonBox.StandardButton.Ok)
        root.addWidget(btn_box)

    def _tick(self) -> None:
        self._remaining -= 1
        if self._remaining <= 0:
            self._timer.stop()
            self.reject()
            return
        self._update_countdown_text()

    def _update_countdown_text(self) -> None:
        self._countdown_label.setText(
            f"{self._remaining} 秒内未确认将自动取消，不会下单。"
        )

    def _on_confirm(self) -> None:
        self._timer.stop()
        self.accept()
