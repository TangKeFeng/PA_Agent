"""币安合约自动交易设置对话框."""
from __future__ import annotations

import logging

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from pa_agent.config.paths import SETTINGS_JSON_PATH
from pa_agent.config.settings import BinanceTradingSettings, Settings, save_settings
from pa_agent.trading.auto_trade import (
    emergency_close_all,
    make_client,
    parse_symbol_whitelist,
)
from pa_agent.trading.binance_client import BinanceApiError, BinanceFuturesClient
from pa_agent.trading.dpapi import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)


class BinanceTradeSettingsDialog(QDialog):
    """填写币安合约 API 密钥与风控参数（密钥 DPAPI 加密保存）."""

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._bt: BinanceTradingSettings = getattr(
            settings, "binance_trading", None
        ) or BinanceTradingSettings()
        self.setWindowTitle("币安自动交易设置")
        self.setMinimumWidth(860)
        self.resize(920, 740)
        self._setup_ui()
        self._load_values()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        root = QVBoxLayout(inner)
        root.setContentsMargins(4, 4, 8, 4)
        root.setSpacing(12)

        warn = QLabel(
            "⚠ 实盘真实资金交易：下单直接发送到币安 USDⓈ-M 合约账户。"
            "请先在币安 API 管理中仅勾选「合约交易」权限、禁用提币，并确认已在测试网充分验证。"
        )
        warn.setWordWrap(True)
        warn.setStyleSheet("color: #e6b800; font-weight: 600;")
        root.addWidget(warn)

        self._enabled_check = QCheckBox("启用币安自动交易（分析给出可执行方案时按设置下单）")
        root.addWidget(self._enabled_check)
        enabled_note = QLabel(
            "说明：关闭此项只停止实盘下单，不会停止 SE 的 AI 分析；要停止 SE 分析并节省 token，"
            "请到 SE 页面「策略」里逐个市场点「暂停」。"
        )
        enabled_note.setWordWrap(True)
        enabled_note.setStyleSheet("color: #8b949e; font-size: 11px;")
        root.addWidget(enabled_note)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("下单确认模式:"))
        self._mode_combo = QComboBox()
        self._mode_combo.addItem("弹窗确认后下单（推荐）", "confirm")
        self._mode_combo.addItem("全自动下单（不弹窗，仅通知）", "auto")
        mode_row.addWidget(self._mode_combo, 1)
        root.addLayout(mode_row)

        env_row = QHBoxLayout()
        self._testnet_check = QCheckBox("使用币安合约测试网（testnet.binancefuture.com）")
        env_row.addWidget(self._testnet_check)
        root.addLayout(env_row)

        paper_row = QHBoxLayout()
        self._paper_check = QCheckBox(
            "模拟盘模式（不发送真实委托，用实时行情本地模拟成交/持仓/盈亏，无需 API Key）"
        )
        self._paper_check.toggled.connect(self._sync_paper_state)
        paper_row.addWidget(self._paper_check)
        paper_row.addSpacing(10)
        paper_row.addWidget(QLabel("模拟初始资金:"))
        self._paper_balance_spin = QDoubleSpinBox()
        self._paper_balance_spin.setRange(100.0, 100_000_000.0)
        self._paper_balance_spin.setDecimals(2)
        self._paper_balance_spin.setSingleStep(1000.0)
        self._paper_balance_spin.setSuffix(" USDT")
        paper_row.addWidget(self._paper_balance_spin)
        paper_row.addStretch(1)
        root.addLayout(paper_row)

        # API credentials (live + testnet stored separately)
        live_group = QGroupBox(
            "实盘 API 凭证（DPAPI 加密保存在本机 settings.json，仅当前 Windows 用户可解密）"
        )
        self._live_group = live_group
        live_form = QFormLayout(live_group)
        live_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._key_edit = QLineEdit()
        self._key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._secret_edit = QLineEdit()
        self._secret_edit.setEchoMode(QLineEdit.EchoMode.Password)
        live_form.addRow("API Key:", self._key_edit)
        live_form.addRow("API Secret:", self._secret_edit)
        hint = QLabel(
            "币安 → 头像 → API 管理 → 创建 API → 选择「系统生成」→ 仅勾选「合约交易」、不勾选提币。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8b949e; font-size: 11px;")
        live_form.addRow("", hint)
        root.addWidget(live_group)

        testnet_group = QGroupBox("测试网 API 凭证（testnet.binancefuture.com，另行注册生成）")
        self._testnet_group = testnet_group
        testnet_form = QFormLayout(testnet_group)
        testnet_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._testnet_key_edit = QLineEdit()
        self._testnet_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._testnet_secret_edit = QLineEdit()
        self._testnet_secret_edit.setEchoMode(QLineEdit.EchoMode.Password)
        testnet_form.addRow("API Key:", self._testnet_key_edit)
        testnet_form.addRow("API Secret:", self._testnet_secret_edit)
        root.addWidget(testnet_group)

        # Risk controls
        risk_group = QGroupBox("风控参数")
        risk_form = QFormLayout(risk_group)
        risk_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._principal_spin = QDoubleSpinBox()
        self._principal_spin.setRange(0.0, 1_000_000_000.0)
        self._principal_spin.setDecimals(2)
        self._principal_spin.setSingleStep(100.0)
        self._principal_spin.setSuffix(" USDT")
        risk_form.addRow("投入本金（仅看板展示）:", self._principal_spin)

        self._risk_spin = QDoubleSpinBox()
        self._risk_spin.setRange(0.1, 10.0)
        self._risk_spin.setDecimals(1)
        self._risk_spin.setSingleStep(0.1)
        self._risk_spin.setSuffix(" %")
        risk_form.addRow("单笔风险比例（占可用权益）:", self._risk_spin)

        self._leverage_spin = QSpinBox()
        self._leverage_spin.setRange(1, 20)
        self._leverage_spin.setSuffix(" x")
        risk_form.addRow("杠杆（逐仓）:", self._leverage_spin)

        self._max_pos_spin = QSpinBox()
        self._max_pos_spin.setRange(1, 10)
        risk_form.addRow("最大同时持仓数:", self._max_pos_spin)

        self._daily_loss_spin = QDoubleSpinBox()
        self._daily_loss_spin.setRange(0.1, 50.0)
        self._daily_loss_spin.setDecimals(1)
        self._daily_loss_spin.setSingleStep(0.1)
        self._daily_loss_spin.setSuffix(" %")
        risk_form.addRow("日亏损熔断（当日已实现亏损达到权益占比后停止下单）:", self._daily_loss_spin)

        self._min_conf_spin = QSpinBox()
        self._min_conf_spin.setRange(0, 100)
        risk_form.addRow("最低交易置信度（trade_confidence）:", self._min_conf_spin)

        self._max_dev_spin = QDoubleSpinBox()
        self._max_dev_spin.setRange(0.1, 20.0)
        self._max_dev_spin.setDecimals(1)
        self._max_dev_spin.setSingleStep(0.1)
        self._max_dev_spin.setSuffix(" %")
        risk_form.addRow("挂单价最大偏离现价:", self._max_dev_spin)

        wl_box = QWidget()
        wl_layout = QVBoxLayout(wl_box)
        wl_layout.setContentsMargins(0, 0, 0, 0)
        wl_layout.setSpacing(6)
        self._symbol_list = QListWidget()
        self._symbol_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self._symbol_list.setMinimumHeight(90)
        self._symbol_list.setMaximumHeight(130)
        wl_layout.addWidget(self._symbol_list)
        wl_rows = QHBoxLayout()
        self._symbol_add_combo = QComboBox()
        self._symbol_add_combo.setEditable(True)
        self._symbol_add_combo.addItems(
            ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT",
             "XAUUSDT", "SOXLUSDT", "ANUUUSDT", "XAUTUSDT", "XAGUSDT"]
        )
        self._symbol_add_combo.setMinimumWidth(140)
        wl_rows.addWidget(self._symbol_add_combo)
        _add_btn = QPushButton("添加")
        _add_btn.clicked.connect(self._on_whitelist_add)
        wl_rows.addWidget(_add_btn)
        _edit_btn = QPushButton("修改选中")
        _edit_btn.clicked.connect(self._on_whitelist_edit)
        wl_rows.addWidget(_edit_btn)
        _del_btn = QPushButton("删除选中")
        _del_btn.clicked.connect(self._on_whitelist_remove)
        wl_rows.addWidget(_del_btn)
        wl_rows.addStretch(1)
        wl_layout.addLayout(wl_rows)
        _wl_hint = QLabel("列表为空 = 不限制品种（谨慎）；白名单内的品种才允许自动/手动下单。")
        _wl_hint.setWordWrap(True)
        _wl_hint.setStyleSheet("color: #8b949e; font-size: 11px;")
        wl_layout.addWidget(_wl_hint)
        risk_form.addRow("品种白名单:", wl_box)
        root.addWidget(risk_group)

        # Test / emergency buttons
        btn_row = QHBoxLayout()
        self._test_btn = QPushButton("测试连接 / 查询余额")
        self._test_btn.clicked.connect(self._on_test_connection)
        btn_row.addWidget(self._test_btn)
        self._flat_btn = QPushButton("紧急平仓全部持仓")
        self._flat_btn.setStyleSheet("color: #f85149;")
        self._flat_btn.clicked.connect(self._on_emergency_close)
        btn_row.addWidget(self._flat_btn)
        self._reset_paper_btn = QPushButton("重置模拟盘")
        self._reset_paper_btn.clicked.connect(self._on_reset_paper)
        btn_row.addWidget(self._reset_paper_btn)
        btn_row.addStretch(1)
        root.addLayout(btn_row)

        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        root.addWidget(self._status_label)

        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        btn_box.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btn_box.accepted.connect(self._on_save)
        btn_box.rejected.connect(self.reject)
        outer.addWidget(btn_box)

    # ── data ──────────────────────────────────────────────────────────────────

    def _load_values(self) -> None:
        bt = self._bt
        self._enabled_check.setChecked(bool(bt.enabled))
        idx = self._mode_combo.findData(bt.confirm_mode)
        self._mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._testnet_check.setChecked(bool(bt.testnet))
        self._paper_check.setChecked(bool(bt.paper_mode))
        self._paper_balance_spin.setValue(float(bt.paper_initial_balance))
        self._principal_spin.setValue(float(getattr(bt, "principal_usdt", 0.0) or 0.0))
        self._sync_paper_state()
        if bt.api_key_enc:
            self._key_edit.setPlaceholderText("已加密保存（留空保持不变）")
        if bt.api_secret_enc:
            self._secret_edit.setPlaceholderText("已加密保存（留空保持不变）")
        if bt.testnet_api_key_enc:
            self._testnet_key_edit.setPlaceholderText("已加密保存（留空保持不变）")
        if bt.testnet_api_secret_enc:
            self._testnet_secret_edit.setPlaceholderText("已加密保存（留空保持不变）")
        self._risk_spin.setValue(float(bt.risk_per_trade_pct))
        self._leverage_spin.setValue(int(bt.leverage))
        self._max_pos_spin.setValue(int(bt.max_positions))
        self._daily_loss_spin.setValue(float(bt.daily_loss_limit_pct))
        self._min_conf_spin.setValue(int(bt.min_confidence))
        self._max_dev_spin.setValue(float(bt.max_price_deviation_pct))
        self._symbol_list.clear()
        for sym in parse_symbol_whitelist(bt.symbols):
            self._symbol_list.addItem(sym)

    # ── whitelist CRUD ────────────────────────────────────────────────────────

    def _whitelist_items(self) -> list[str]:
        return [
            self._symbol_list.item(i).text().strip().upper()
            for i in range(self._symbol_list.count())
            if self._symbol_list.item(i).text().strip()
        ]

    def _on_whitelist_add(self) -> None:
        from pa_agent.data.market_defaults import normalize_binance_futures_symbol

        raw = self._symbol_add_combo.currentText().strip()
        if not raw:
            return
        sym = normalize_binance_futures_symbol(raw)
        if not sym:
            QMessageBox.warning(self, "添加品种", f"品种代码无效：{raw}")
            return
        if sym in self._whitelist_items():
            QMessageBox.information(self, "添加品种", f"{sym} 已在白名单中")
            return
        self._symbol_list.addItem(sym)
        self._symbol_add_combo.setCurrentText("")
        self._symbol_list.scrollToBottom()

    def _on_whitelist_edit(self) -> None:
        from pa_agent.data.market_defaults import normalize_binance_futures_symbol

        items = self._symbol_list.selectedItems()
        if not items:
            QMessageBox.information(self, "修改品种", "请先在列表中选择要修改的品种")
            return
        item = items[0]
        old = item.text()
        text, ok = QInputDialog.getText(self, "修改品种", "新的合约代码：", text=old)
        if not ok:
            return
        sym = normalize_binance_futures_symbol(text)
        if not sym:
            QMessageBox.warning(self, "修改品种", "品种代码无效")
            return
        existing = set(self._whitelist_items())
        existing.discard(old)
        if sym in existing:
            QMessageBox.information(self, "修改品种", f"{sym} 已在白名单中")
            return
        item.setText(sym)

    def _on_whitelist_remove(self) -> None:
        items = self._symbol_list.selectedItems()
        if not items:
            QMessageBox.information(self, "删除品种", "请先在列表中选择要删除的品种")
            return
        for it in items:
            self._symbol_list.takeItem(self._symbol_list.row(it))

    def _sync_paper_state(self, *_args: object) -> None:
        paper = self._paper_check.isChecked()
        self._paper_balance_spin.setEnabled(paper)
        self._testnet_check.setEnabled(not paper)
        self._live_group.setEnabled(not paper)
        self._testnet_group.setEnabled(not paper)

    def _effective_encrypted_keys(self, *, testnet: bool) -> tuple[str, str]:
        """Return encrypted key/secret for *testnet* env using inputs or saved values."""
        if testnet:
            key_in = self._testnet_key_edit.text().strip()
            secret_in = self._testnet_secret_edit.text().strip()
            saved_key, saved_secret = (
                self._bt.testnet_api_key_enc,
                self._bt.testnet_api_secret_enc,
            )
            env_name = "测试网"
        else:
            key_in = self._key_edit.text().strip()
            secret_in = self._secret_edit.text().strip()
            saved_key, saved_secret = self._bt.api_key_enc, self._bt.api_secret_enc
            env_name = "实盘"
        if key_in and secret_in:
            return encrypt_secret(key_in), encrypt_secret(secret_in)
        if key_in or secret_in:
            raise ValueError(f"{env_name} API Key 与 API Secret 需同时填写")
        return saved_key, saved_secret

    def _build_test_client(self) -> BinanceFuturesClient:
        testnet = self._testnet_check.isChecked()
        key_enc, secret_enc = self._effective_encrypted_keys(testnet=testnet)
        key = decrypt_secret(key_enc)
        secret = decrypt_secret(secret_enc)
        if not key or not secret:
            raise ValueError(f"尚未填写{'测试网' if testnet else '实盘'} API Key / Secret")
        client = BinanceFuturesClient(key, secret, testnet=testnet)
        client.ping()
        client.sync_time()
        return client

    def _on_test_connection(self) -> None:
        self._test_btn.setEnabled(False)
        self._status_label.setText("正在连接…")
        QApplication.processEvents()
        try:
            if self._paper_check.isChecked():
                from pa_agent.trading.paper_broker import PaperClient

                client = PaperClient(initial_balance=float(self._paper_balance_spin.value()))
                bal = client.get_usdt_balance()
                positions = client.get_positions()
                self._status_label.setStyleSheet("color: #3fb950;")
                self._status_label.setText(
                    f"模拟盘已就绪：USDT 余额 {bal['balance']:.2f}，可用 {bal['available']:.2f}，当前持仓 {len(positions)} 个（不发送任何真实委托）"
                )
                return
            client = self._build_test_client()
            bal = client.get_usdt_balance()
            try:
                dual = client.get_position_mode()
                mode_txt = "双向持仓" if dual else "单向持仓"
            except Exception:  # noqa: BLE001
                mode_txt = "未知"
            env = "测试网" if self._testnet_check.isChecked() else "实盘"
            self._status_label.setStyleSheet("color: #3fb950;")
            self._status_label.setText(
                f"连接成功（{env}，{mode_txt}）：USDT 余额 {bal['balance']:.2f}，可用 {bal['available']:.2f}"
            )
        except (BinanceApiError, ValueError, Exception) as exc:  # noqa: BLE001
            self._status_label.setStyleSheet("color: #f85149;")
            self._status_label.setText(f"连接失败：{exc}")
        finally:
            self._test_btn.setEnabled(True)

    def _on_reset_paper(self) -> None:
        ans = QMessageBox.warning(
            self,
            "重置模拟盘确认",
            "将清空模拟盘的持仓、委托、盈亏记录并恢复初始资金，确定吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            from pa_agent.trading.paper_broker import reset_paper_account

            msg = reset_paper_account(float(self._paper_balance_spin.value()))
            self._status_label.setStyleSheet("color: #3fb950;")
            self._status_label.setText(msg)
        except Exception as exc:  # noqa: BLE001
            self._status_label.setStyleSheet("color: #f85149;")
            self._status_label.setText(f"重置失败：{exc}")

    def _on_emergency_close(self) -> None:
        ans = QMessageBox.warning(
            self,
            "紧急平仓确认",
            "将撤销并市价平掉【自动交易白名单品种】的持仓（其他手工品种不受影响）！\n\n确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._flat_btn.setEnabled(False)
        self._status_label.setText("正在紧急平仓…")
        QApplication.processEvents()
        try:
            paper = self._paper_check.isChecked()
            temp = self._bt.model_copy(deep=True)
            temp.paper_mode = paper
            temp.paper_initial_balance = float(self._paper_balance_spin.value())
            if not paper:
                testnet = self._testnet_check.isChecked()
                key_enc, secret_enc = self._effective_encrypted_keys(testnet=testnet)
                if testnet:
                    temp.testnet_api_key_enc = key_enc
                    temp.testnet_api_secret_enc = secret_enc
                else:
                    temp.api_key_enc = key_enc
                    temp.api_secret_enc = secret_enc
                temp.testnet = testnet
            results = emergency_close_all(temp)
            self._status_label.setStyleSheet("color: #e6b800;")
            self._status_label.setText("紧急平仓结果：\n" + "\n".join(results))
        except Exception as exc:  # noqa: BLE001
            self._status_label.setStyleSheet("color: #f85149;")
            self._status_label.setText(f"紧急平仓失败：{exc}")
        finally:
            self._flat_btn.setEnabled(True)

    def _on_save(self) -> None:
        try:
            live_key_enc, live_secret_enc = self._effective_encrypted_keys(testnet=False)
            tn_key_enc, tn_secret_enc = self._effective_encrypted_keys(testnet=True)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        testnet = self._testnet_check.isChecked()
        paper = self._paper_check.isChecked()
        if self._enabled_check.isChecked() and not paper:
            key_enc, secret_enc = (
                (tn_key_enc, tn_secret_enc) if testnet else (live_key_enc, live_secret_enc)
            )
            if not key_enc or not secret_enc:
                QMessageBox.warning(
                    self,
                    "缺少 API 凭证",
                    f"当前选择的是{'测试网' if testnet else '实盘'}环境，启用自动交易前必须先填写并保存对应环境的 API Key 与 API Secret（或改勾「模拟盘模式」）。",
                )
                return
        symbols = ",".join(self._whitelist_items())
        if not symbols and self._enabled_check.isChecked():
            ans = QMessageBox.question(
                self,
                "白名单为空",
                "白名单为空表示不限制品种，自动交易可能交易任意合约，确定保存吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        bt = self._bt
        bt.enabled = self._enabled_check.isChecked()
        bt.confirm_mode = str(self._mode_combo.currentData() or "confirm")  # type: ignore[assignment]
        bt.testnet = testnet
        bt.paper_mode = paper
        bt.paper_initial_balance = float(self._paper_balance_spin.value())
        bt.principal_usdt = float(self._principal_spin.value())
        bt.api_key_enc = live_key_enc
        bt.api_secret_enc = live_secret_enc
        bt.testnet_api_key_enc = tn_key_enc
        bt.testnet_api_secret_enc = tn_secret_enc
        bt.risk_per_trade_pct = float(self._risk_spin.value())
        bt.leverage = int(self._leverage_spin.value())
        bt.max_positions = int(self._max_pos_spin.value())
        bt.daily_loss_limit_pct = float(self._daily_loss_spin.value())
        bt.min_confidence = int(self._min_conf_spin.value())
        bt.max_price_deviation_pct = float(self._max_dev_spin.value())
        bt.symbols = symbols
        self._settings.binance_trading = bt
        try:
            save_settings(self._settings, SETTINGS_JSON_PATH)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", f"写入设置失败：{exc}")
            return
        self.accept()
