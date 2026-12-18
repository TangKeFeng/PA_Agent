"""币安合约交易面板：账户/持仓/委托查看 + 手动下单 + 平仓/撤单/紧急全平."""
from __future__ import annotations

import logging
import uuid
from typing import Any, Callable

from PyQt6.QtCore import QObject, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pa_agent.config.settings import Settings
from pa_agent.data.market_defaults import normalize_binance_futures_symbol
from pa_agent.trading.auto_trade import emergency_close_all, make_client
from pa_agent.trading.binance_client import (
    BinanceApiError,
    BinanceFuturesClient,
    dec_str,
    round_price_to_tick,
    round_qty_down,
)

logger = logging.getLogger(__name__)

_REFRESH_INTERVAL_MS = 5000
_PRESET_SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT")


class _PanelBridge(QObject):
    done = pyqtSignal(str, object)


class BinanceTradePanelDialog(QDialog):
    """常驻式交易面板（周期性刷新，后台线程请求，避免卡 UI）."""

    def __init__(
        self,
        settings: Settings,
        parent: QWidget | None = None,
        *,
        force_testnet: bool = False,
        default_symbol: str = "BTCUSDT",
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        bt = getattr(settings, "binance_trading", None)
        self._cfg = bt.model_copy(deep=True) if bt is not None else None
        if self._cfg is not None and force_testnet:
            self._cfg.testnet = True
        self._testnet = bool(getattr(self._cfg, "testnet", False))
        self._paper = bool(getattr(self._cfg, "paper_mode", False))
        from pa_agent.trading.auto_trade import parse_symbol_whitelist

        self._whitelist = (
            parse_symbol_whitelist(getattr(self._cfg, "symbols", ""))
            if self._cfg is not None else []
        )
        ds = normalize_binance_futures_symbol(default_symbol) or "BTCUSDT"
        if self._whitelist and ds not in self._whitelist:
            ds = self._whitelist[0]
        self._default_symbol = ds
        self._busy = False
        self._positions: list[dict[str, Any]] = []
        self._orders: list[dict[str, Any]] = []

        self.setWindowTitle("币安交易面板")
        self.setMinimumSize(860, 640)
        self._setup_ui()

        self._bridge = _PanelBridge(self)
        self._bridge.done.connect(self._on_worker_done)

        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self._refresh(silent=True))
        self._timer.start(_REFRESH_INTERVAL_MS)
        QTimer.singleShot(100, lambda: self._refresh(silent=False))

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        env_txt, env_color = self._env_info()
        scope_txt = f" · 仅白名单 {'/'.join(self._whitelist)}" if self._whitelist else ""
        top = QHBoxLayout()
        self._env_label = QLabel(f"环境：{env_txt}{scope_txt}")
        self._env_label.setStyleSheet(f"color: {env_color}; font-weight: 700;")
        top.addWidget(self._env_label)
        top.addStretch(1)
        self._status_label = QLabel("")
        top.addWidget(self._status_label)
        self._refresh_btn = QPushButton("刷新")
        self._refresh_btn.clicked.connect(lambda: self._refresh(silent=False))
        top.addWidget(self._refresh_btn)
        root.addLayout(top)

        # Account summary
        summary = QGroupBox("账户")
        sf = QFormLayout(summary)
        sf.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        row = QHBoxLayout()
        self._balance_label = QLabel("—")
        self._available_label = QLabel("—")
        self._float_pnl_label = QLabel("—")
        self._equity_label = QLabel("—")
        self._today_pnl_label = QLabel("—")
        row.addWidget(QLabel("USDT 钱包:"))
        row.addWidget(self._balance_label)
        row.addSpacing(12)
        row.addWidget(QLabel("可用:"))
        row.addWidget(self._available_label)
        row.addSpacing(12)
        row.addWidget(QLabel("浮动盈亏:"))
        row.addWidget(self._float_pnl_label)
        row.addSpacing(12)
        row.addWidget(QLabel("总权益:"))
        row.addWidget(self._equity_label)
        row.addSpacing(12)
        row.addWidget(QLabel("今日已实现盈亏:"))
        row.addWidget(self._today_pnl_label)
        row.addStretch(1)
        sf.addRow(row)

        row2 = QHBoxLayout()
        self._ai_cost_label = QLabel("—")
        self._net_profit_label = QLabel("—")
        self._cost_note_label = QLabel("")
        self._cost_note_label.setStyleSheet("color: #8b949e; font-size: 11px;")
        row2.addWidget(QLabel("AI Token 成本:"))
        row2.addWidget(self._ai_cost_label)
        row2.addSpacing(12)
        row2.addWidget(QLabel("扣成本后净利润:"))
        row2.addWidget(self._net_profit_label)
        row2.addSpacing(8)
        row2.addWidget(self._cost_note_label)
        row2.addStretch(1)
        sf.addRow(row2)
        root.addWidget(summary)

        # Positions
        pos_group = QGroupBox("当前持仓")
        pos_layout = QVBoxLayout(pos_group)
        self._pos_table = QTableWidget(0, 8)
        self._pos_table.setHorizontalHeaderLabels(
            ["合约", "方向", "数量", "开仓价", "标记价", "未实现盈亏", "杠杆", "操作"]
        )
        self._pos_table.verticalHeader().setVisible(False)
        self._pos_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._init_table_columns(self._pos_table, 7, 110)
        pos_layout.addWidget(self._pos_table)
        root.addWidget(pos_group, 1)

        # Open orders
        ord_group = QGroupBox("当前委托")
        ord_layout = QVBoxLayout(ord_group)
        self._ord_table = QTableWidget(0, 7)
        self._ord_table.setHorizontalHeaderLabels(
            ["合约", "类型", "方向", "价格/触发价", "数量", "已成交", "操作"]
        )
        self._ord_table.verticalHeader().setVisible(False)
        self._ord_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._init_table_columns(self._ord_table, 6, 92)
        ord_layout.addWidget(self._ord_table)
        root.addWidget(ord_group, 1)

        # Manual order
        manual = QGroupBox("手动下单（不自动附带止损/止盈，请自行管理风险）")
        mf = QFormLayout(manual)
        mf.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        line = QHBoxLayout()
        self._symbol_combo = QComboBox()
        self._symbol_combo.setEditable(True)
        self._symbol_combo.addItems(self._whitelist or list(_PRESET_SYMBOLS))
        self._symbol_combo.setCurrentText(self._default_symbol)
        self._symbol_combo.setMinimumWidth(130)
        line.addWidget(self._symbol_combo)
        line.addWidget(QLabel("方向:"))
        self._direction_combo = QComboBox()
        self._direction_combo.addItems(["做多", "做空"])
        line.addWidget(self._direction_combo)
        line.addWidget(QLabel("类型:"))
        self._type_combo = QComboBox()
        self._type_combo.addItems(["市价单", "限价单", "突破单"])
        self._type_combo.currentIndexChanged.connect(self._sync_price_enabled)
        line.addWidget(self._type_combo)
        line.addWidget(QLabel("价格:"))
        self._price_edit = QLineEdit()
        self._price_edit.setPlaceholderText("限价/突破单填写")
        self._price_edit.setMaximumWidth(120)
        line.addWidget(self._price_edit)
        line.addWidget(QLabel("数量:"))
        self._qty_edit = QLineEdit()
        self._qty_edit.setPlaceholderText("合约数量，如 0.01")
        self._qty_edit.setMaximumWidth(110)
        line.addWidget(self._qty_edit)
        self._submit_btn = QPushButton("下单")
        self._submit_btn.clicked.connect(self._on_manual_submit)
        line.addWidget(self._submit_btn)
        line.addStretch(1)
        mf.addRow(line)
        root.addWidget(manual)
        self._sync_price_enabled()

        bottom = QHBoxLayout()
        self._flat_btn = QPushButton("紧急平仓全部持仓")
        self._flat_btn.setStyleSheet("color: #f85149;")
        self._flat_btn.clicked.connect(self._on_emergency_close)
        bottom.addWidget(self._flat_btn)
        self._stats_btn = QPushButton("盈亏统计图表")
        self._stats_btn.clicked.connect(self._open_pnl_stats)
        bottom.addWidget(self._stats_btn)
        bottom.addStretch(1)
        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(self.reject)
        close_box.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        bottom.addWidget(close_box)
        root.addLayout(bottom)

    @staticmethod
    def _init_table_columns(table: QTableWidget, action_col: int, action_width: int) -> None:
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        # 操作列固定宽度且不随其它列伸缩，始终贴在表格右侧可见，避免按钮被挤窄截字。
        header.setSectionResizeMode(action_col, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(action_col, action_width)
        table.verticalHeader().setDefaultSectionSize(36)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def _open_pnl_stats(self) -> None:
        from pa_agent.gui.binance_pnl_stats_dialog import BinancePnlStatsDialog

        dlg = BinancePnlStatsDialog(self._settings, parent=self)
        dlg.exec()

    def _env_info(self) -> tuple[str, str]:
        if self._paper:
            return "模拟盘（本地虚拟资金，不真实下单）", "#3fb950"
        if self._testnet:
            return "测试网（模拟资金）", "#3fb950"
        return "实盘（真实资金）", "#e6b800"

    def _env_text(self) -> str:
        return self._env_info()[0]

    def _sync_price_enabled(self) -> None:
        self._price_edit.setEnabled(self._type_combo.currentText() != "市价单")

    # ── worker plumbing ───────────────────────────────────────────────────────

    def _run_worker(self, action: str, fn: Callable[[], Any]) -> None:
        import threading

        self._busy = True
        self._refresh_btn.setEnabled(False)
        self._submit_btn.setEnabled(False)

        def _target() -> None:
            try:
                payload: Any = {"ok": True, "data": fn()}
            except Exception as exc:  # noqa: BLE001
                logger.warning("Binance trade panel %s failed: %s", action, exc)
                payload = {"ok": False, "error": str(exc)}
            self._bridge.done.emit(action, payload)

        threading.Thread(
            target=_target, name=f"binance-panel-{action}", daemon=True
        ).start()

    def _on_worker_done(self, action: str, payload: Any) -> None:
        self._busy = False
        self._refresh_btn.setEnabled(True)
        self._submit_btn.setEnabled(True)
        if not isinstance(payload, dict):
            return
        if not payload.get("ok"):
            err = str(payload.get("error") or "未知错误")
            self._status_label.setStyleSheet("color: #f85149;")
            self._status_label.setText(f"操作失败：{err}")
            if action in ("order", "close", "cancel", "flat"):
                QMessageBox.warning(self, "币安交易面板", err)
            return
        data = payload.get("data")
        if action == "refresh":
            self._apply_refresh(data)
        elif action in ("order", "close", "cancel", "flat"):
            msg = data if isinstance(data, str) else "操作成功"
            self._status_label.setStyleSheet("color: #3fb950;")
            self._status_label.setText(msg)
            QMessageBox.information(self, "币安交易面板", msg)
            self._refresh(silent=True)

    def _client(self) -> BinanceFuturesClient:
        if self._cfg is None:
            raise RuntimeError("未找到币安自动交易配置")
        return make_client(self._cfg)

    # ── refresh ───────────────────────────────────────────────────────────────

    def _refresh(self, *, silent: bool) -> None:
        if self._busy:
            return
        if not silent:
            self._status_label.setStyleSheet("color: #8b949e;")
            self._status_label.setText("加载中…")

        def _work() -> dict[str, Any]:
            client = self._client()
            wl = set(self._whitelist)

            def _in_scope(sym: Any) -> bool:
                return (not wl) or str(sym or "").upper() in wl

            bal = client.get_usdt_balance()
            positions = [p for p in client.get_positions() if _in_scope(p.get("symbol"))]
            orders: list[dict[str, Any]] = []
            for _sym in (list(self._whitelist) or [None]):
                orders.extend(client.get_open_orders(_sym))
            try:
                pnl = client.get_today_realized_pnl(symbols=wl if wl else None)
            except Exception:  # noqa: BLE001
                try:
                    pnl = client.get_today_realized_pnl()
                except Exception:  # noqa: BLE001
                    pnl = None
            ai_cost: dict[str, Any] | None = None
            try:
                from pa_agent.util import token_stats as _ts

                ai_cost = _ts.cost_summary()
            except Exception:  # noqa: BLE001
                ai_cost = None
            paper_state: dict[str, Any] | None = None
            if getattr(self._cfg, "paper_mode", False):
                try:
                    from pa_agent.trading import paper_broker as _pb

                    _st = _pb._read_state(
                        float(getattr(self._cfg, "paper_initial_balance", 10000.0) or 10000.0)
                    )
                    paper_state = {"initial": float(_st.get("initial_balance", 0.0) or 0.0)}
                except Exception:  # noqa: BLE001
                    paper_state = None
            return {
                "balance": bal,
                "positions": positions,
                "orders": orders,
                "today_pnl": pnl,
                "ai_cost": ai_cost,
                "paper_state": paper_state,
            }

        self._run_worker("refresh", _work)

    def _apply_refresh(self, data: Any) -> None:
        if not isinstance(data, dict):
            return
        bal = data.get("balance") or {}
        positions = list(data.get("positions") or [])
        balance = float(bal.get("balance") or 0)
        float_pnl = sum(float(p.get("unrealized_pnl") or 0.0) for p in positions)
        self._balance_label.setText(f"{balance:.2f}")
        self._available_label.setText(f"{float(bal.get('available') or 0):.2f}")
        self._float_pnl_label.setText(f"{float_pnl:+.2f}")
        self._float_pnl_label.setStyleSheet(
            "color: #3fb950;" if float_pnl >= 0 else "color: #f85149;"
        )
        self._equity_label.setText(f"{balance + float_pnl:.2f}")
        pnl = data.get("today_pnl")
        if pnl is None:
            self._today_pnl_label.setText("—")
            self._today_pnl_label.setStyleSheet("")
        else:
            self._today_pnl_label.setText(f"{float(pnl):+.2f}")
            self._today_pnl_label.setStyleSheet(
                "color: #3fb950;" if float(pnl) >= 0 else "color: #f85149;"
            )
        ai_cost = data.get("ai_cost")
        paper_state = data.get("paper_state") or {}
        if isinstance(ai_cost, dict):
            total_cny = float(ai_cost.get("total_cost_cny") or 0.0)
            usdt = float(ai_cost.get("total_cost_usdt") or 0.0)
            self._ai_cost_label.setText(
                f"¥{total_cny:.2f}（PA ¥{float(ai_cost.get('pa_cost_cny') or 0):.2f}"
                f" + Self-Evolving ¥{float(ai_cost.get('se_cost_cny') or 0):.2f} ≈ {usdt:.2f} U）"
            )
            initial = float(paper_state.get("initial") or 0.0) if paper_state else 0.0
            if self._paper and initial > 0:
                pnl_usdt = balance + float_pnl - initial
                net = pnl_usdt - usdt
                self._net_profit_label.setText(
                    f"{net:+.2f} U（交易 {pnl_usdt:+.2f} − 成本 {usdt:.2f}）"
                )
                self._net_profit_label.setStyleSheet(
                    "color: #3fb950;" if net >= 0 else "color: #f85149;"
                )
                self._cost_note_label.setText(
                    f"汇率 1U={ai_cost.get('usdcny_rate', 7.2)}¥；SE 历史成本为保守估算"
                )
            else:
                self._net_profit_label.setText("—")
                self._net_profit_label.setStyleSheet("")
                self._cost_note_label.setText(
                    "" if self._paper else "（扣成本净利润仅模拟盘显示）"
                )
        else:
            self._ai_cost_label.setText("—")
            self._net_profit_label.setText("—")
            self._net_profit_label.setStyleSheet("")
        self._positions = positions
        self._orders = list(data.get("orders") or [])
        self._fill_positions_table()
        self._fill_orders_table()
        self._status_label.setStyleSheet("color: #8b949e;")
        self._status_label.setText("已刷新")

    def _fill_positions_table(self) -> None:
        table = self._pos_table
        table.setRowCount(len(self._positions))
        for r, p in enumerate(self._positions):
            amt = float(p["position_amt"])
            direction = "做多" if amt > 0 else "做空"
            upnl = float(p.get("unrealized_pnl") or 0.0)
            vals = [
                str(p["symbol"]),
                direction,
                f"{abs(amt):g}",
                f"{float(p.get('entry_price') or 0):g}",
                f"{float(p.get('mark_price') or 0):g}",
                f"{upnl:+.2f}",
                str(p.get("leverage") or "—"),
            ]
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c == 5:
                    item.setForeground(Qt.GlobalColor.green if upnl >= 0 else Qt.GlobalColor.red)
                table.setItem(r, c, item)
            btn = QPushButton("市价平仓")
            btn.setMinimumWidth(96)
            btn.clicked.connect(lambda _=False, sym=p["symbol"], amt=amt: self._on_close_position(sym, amt))
            table.setCellWidget(r, 7, btn)
        if not self._positions:
            table.setRowCount(1)
            table.setItem(0, 0, QTableWidgetItem("当前无持仓"))
            for c in range(1, 8):
                table.setItem(0, c, QTableWidgetItem(""))

    def _fill_orders_table(self) -> None:
        table = self._ord_table
        table.setRowCount(len(self._orders))
        for r, o in enumerate(self._orders):
            stop_price = str(o.get("stopPrice") or "0")
            price = str(o.get("price") or "0")
            px = stop_price if stop_price not in ("0", "0.0", "") else price
            side = "买入" if str(o.get("side")) == "BUY" else "卖出"
            vals = [
                str(o.get("symbol", "")),
                str(o.get("type", "")),
                side,
                px,
                str(o.get("origQty", "")),
                str(o.get("executedQty", "")),
            ]
            for c, txt in enumerate(vals):
                table.setItem(r, c, QTableWidgetItem(txt))
            btn = QPushButton("撤单")
            btn.setMinimumWidth(76)
            btn.clicked.connect(
                lambda _=False, sym=str(o.get("symbol", "")), oid=o.get("orderId"): self._on_cancel_order(sym, oid)
            )
            table.setCellWidget(r, 6, btn)
        if not self._orders:
            table.setRowCount(1)
            table.setItem(0, 0, QTableWidgetItem("当前无委托"))
            for c in range(1, 7):
                table.setItem(0, c, QTableWidgetItem(""))

    # ── actions ───────────────────────────────────────────────────────────────

    def _on_manual_submit(self) -> None:
        symbol = normalize_binance_futures_symbol(self._symbol_combo.currentText())
        if not symbol:
            QMessageBox.warning(self, "下单", "请输入合约代码，如 BTCUSDT")
            return
        if self._whitelist and symbol not in self._whitelist:
            QMessageBox.warning(
                self, "下单",
                f"{symbol} 不在自动交易白名单（{'/'.join(self._whitelist)}）内，已拦截。",
            )
            return
        direction = self._direction_combo.currentText()
        order_type = self._type_combo.currentText()
        qty_txt = self._qty_edit.text().strip()
        price_txt = self._price_edit.text().strip()
        try:
            qty = float(qty_txt)
        except ValueError:
            QMessageBox.warning(self, "下单", "数量格式不正确")
            return
        if qty <= 0:
            QMessageBox.warning(self, "下单", "数量必须大于 0")
            return
        price = 0.0
        if order_type != "市价单":
            try:
                price = float(price_txt)
            except ValueError:
                QMessageBox.warning(self, "下单", f"{order_type}必须填写价格")
                return
            if price <= 0:
                QMessageBox.warning(self, "下单", "价格必须大于 0")
                return
        env_txt = self._env_text()
        desc = f"{symbol} · {direction} · {order_type} · 数量 {qty:g}"
        if order_type != "市价单":
            desc += f" · 价格 {price:g}"
        ans = QMessageBox.question(
            self,
            "确认手动下单",
            f"环境：{env_txt}\n{desc}\n\n确定发送委托吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        def _work() -> str:
            client = self._client()
            filters = client.get_exchange_filters(symbol)
            ticker = client.get_ticker_price(symbol)
            qty_d = round_qty_down(qty, filters.step_size)
            if qty_d <= 0 or float(qty_d) < filters.min_qty:
                raise ValueError(
                    f"数量 {qty:g} 低于最小手数 {filters.min_qty:g}（步进 {filters.step_size}）"
                )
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
                raise ValueError(
                    f"名义价值 {notional:.2f} USDT 低于交易所最小要求 {filters.min_notional:g} USDT"
                )
            order = client.place_entry_order(
                symbol=symbol,
                direction=direction,
                order_type_cn=order_type,
                quantity=dec_str(qty_d),
                price=price_s,
                client_order_id=f"pa-man-{uuid.uuid4().hex[:12]}",
            )
            return (
                f"委托已提交：{symbol} {direction} {order_type} {dec_str(qty_d)}"
                f"（状态 {order.get('status')}，订单号 {order.get('orderId')}）"
            )

        self._run_worker("order", _work)

    def _on_close_position(self, symbol: str, amt: float) -> None:
        direction = "做多" if amt > 0 else "做空"
        qty = abs(amt)
        env_txt = self._env_text()
        ans = QMessageBox.question(
            self,
            "确认平仓",
            f"环境：{env_txt}\n将撤销 {symbol} 全部挂单并以市价平掉 {direction} 持仓 {qty:g}，确定吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        def _work() -> str:
            client = self._client()
            try:
                client.cancel_all_orders(symbol)
            except BinanceApiError as exc:
                logger.warning("cancel_all_orders before close failed: %s", exc)
            filters = client.get_exchange_filters(symbol)
            qty_d = round_qty_down(qty, filters.step_size)
            if qty_d <= 0:
                raise ValueError("可平数量为 0")
            order = client.close_position_market(
                symbol=symbol,
                direction=direction,
                quantity=dec_str(qty_d),
                client_order_id=f"pa-man-close-{uuid.uuid4().hex[:10]}",
            )
            return f"{symbol} 已市价平仓 {dec_str(qty_d)}（订单号 {order.get('orderId')}）"

        self._run_worker("close", _work)

    def _on_cancel_order(self, symbol: str, order_id: Any) -> None:
        try:
            oid = int(order_id)
        except (TypeError, ValueError):
            return
        ans = QMessageBox.question(
            self,
            "确认撤单",
            f"确定撤销 {symbol} 委托 #{oid} 吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        def _work() -> str:
            client = self._client()
            client.cancel_order(symbol, order_id=oid)
            return f"已撤销 {symbol} 委托 #{oid}"

        self._run_worker("cancel", _work)

    def _on_emergency_close(self) -> None:
        env_txt = self._env_text()
        ans = QMessageBox.warning(
            self,
            "紧急平仓确认",
            f"环境：{env_txt}\n将撤销并市价平掉【自动交易白名单品种】的持仓（其他手工品种不受影响）！\n\n确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        def _work() -> str:
            results = emergency_close_all(self._cfg)
            return "紧急平仓结果：\n" + "\n".join(results)

        self._run_worker("flat", _work)
