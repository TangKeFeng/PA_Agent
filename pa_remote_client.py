"""PA 远程手动分析客户端：只调用服务器 /pa/api，不运行本地交易引擎。"""
from __future__ import annotations

import json
import sys
from typing import Any, Callable

import requests
from PyQt6.QtCore import QSettings, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPushButton, QSpinBox, QTextBrowser,
    QVBoxLayout, QWidget,
)

DEFAULT_BASE = "http://43.167.207.99/pa"
TIMEFRAMES = ["1m", "5m", "15m", "30m", "1h", "4h", "1d"]


class ApiError(Exception):
    pass


def _http(base: str, token: str, method: str, path: str, body: dict | None = None) -> dict:
    url = base.rstrip("/") + "/" + path.lstrip("/")
    headers = {"Accept": "application/json", "X-Dash-Token": token}
    try:
        if body is None:
            r = requests.request(method, url, headers=headers, timeout=45)
        else:
            headers["Content-Type"] = "application/json"
            r = requests.request(
                method, url, headers=headers, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                timeout=180,
            )
        data = r.json() if r.content else {}
        if r.status_code >= 400:
            raise ApiError(str(data.get("error") or data.get("message") or f"HTTP {r.status_code}"))
        return data if isinstance(data, dict) else {"data": data}
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(f"连接失败：{exc}") from exc


class Worker(QThread):
    ok = pyqtSignal(object)
    fail = pyqtSignal(str)

    def __init__(self, fn: Callable[[], Any], parent=None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            self.ok.emit(self._fn())
        except Exception as exc:  # noqa: BLE001
            self.fail.emit(str(exc))


def _fmt_price(value: Any) -> str:
    if value is None or value == "":
        return "—"
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _extract_decision(result: dict) -> dict:
    wrap = result.get("stage2_decision") if isinstance(result, dict) else None
    if isinstance(wrap, dict) and isinstance(wrap.get("decision"), dict):
        return wrap["decision"]
    return wrap if isinstance(wrap, dict) else {}


def _format_result(result: dict) -> str:
    dec = _extract_decision(result)
    if not dec:
        return json.dumps(result or {}, ensure_ascii=False, indent=2)[:4000]
    direction = str(dec.get("order_direction") or "—")
    order_type = str(dec.get("order_type") or "不下单")
    lines = [
        f"方向 / 类型：{direction} · {order_type}",
        f"交易置信度：{dec.get('trade_confidence', 0)} · 诊断置信度：{dec.get('diagnosis_confidence', 0)}",
        f"入场：{_fmt_price(dec.get('entry_price'))}　止损：{_fmt_price(dec.get('stop_loss_price'))}",
        f"TP1：{_fmt_price(dec.get('take_profit_price'))}　TP2：{_fmt_price(dec.get('take_profit_price_2'))}",
    ]
    reason = str(dec.get("reasoning") or "").strip()
    if reason:
        lines += ["", "理由：", reason[:1500]]
    return "\n".join(lines)


def _tradable(dec: dict) -> bool:
    return bool(dec) and str(dec.get("order_type") or "不下单") != "不下单" \
        and str(dec.get("order_direction") or "") not in ("", "—")


class RemoteClient(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PA 远程手动分析")
        self.resize(900, 760)
        self.settings = QSettings("MyOK", "PARemoteAnalysisClient")
        self._workers: list[Worker] = []
        self._job_id = ""
        self._last_result: dict | None = None
        self._last_symbol = ""
        self._last_timeframe = ""
        self._poll_busy = False
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1500)
        self._poll_timer.timeout.connect(self.poll_status)
        self._build_ui()
        self._load_saved()
        self._apply_style()

    # ── UI ────────────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        conn = QGroupBox("服务器连接")
        conn_form = QFormLayout(conn)
        self.base_edit = QLineEdit(DEFAULT_BASE)
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.connect_btn = QPushButton("保存并连接")
        self.connect_btn.clicked.connect(self.connect_server)
        conn_form.addRow("服务器地址", self.base_edit)
        conn_form.addRow("访问 Token", self.token_edit)
        conn_form.addRow("", self.connect_btn)
        layout.addWidget(conn)

        market = QGroupBox("行情与手动分析")
        form = QFormLayout(market)
        self.source_combo = QComboBox()
        self.source_combo.currentIndexChanged.connect(lambda *_: self.load_symbols())
        self.symbol_combo = QComboBox()
        self.tf_combo = QComboBox()
        self.tf_combo.addItems(TIMEFRAMES)
        self.tf_combo.setCurrentText("15m")
        self.bars_spin = QSpinBox()
        self.bars_spin.setRange(20, 500)
        self.bars_spin.setValue(100)
        form.addRow("数据源", self.source_combo)
        form.addRow("品种", self.symbol_combo)
        form.addRow("周期", self.tf_combo)
        form.addRow("K 线数量", self.bars_spin)
        buttons = QHBoxLayout()
        self.fetch_btn = QPushButton("获取行情")
        self.fetch_btn.clicked.connect(self.fetch_market)
        self.submit_btn = QPushButton("提交两阶段分析")
        self.submit_btn.clicked.connect(self.submit_analysis)
        self.submit_btn.setEnabled(False)
        buttons.addWidget(self.fetch_btn)
        buttons.addWidget(self.submit_btn)
        form.addRow("", buttons)
        layout.addWidget(market)

        self.preview = QTextBrowser()
        self.preview.setFixedHeight(90)
        self.preview.setPlaceholderText("获取行情后显示最新价、EMA20、ATR14 等")
        layout.addWidget(self.preview)

        status_box = QGroupBox("分析状态")
        status_layout = QVBoxLayout(status_box)
        self.status_label = QLabel("请先连接服务器并获取行情")
        self.result_view = QTextBrowser()
        self.order_btn = QPushButton("按此方案下单（需确认）")
        self.order_btn.setVisible(False)
        self.order_btn.clicked.connect(self.order_from_analysis)
        status_layout.addWidget(self.status_label)
        status_layout.addWidget(self.result_view, 1)
        status_layout.addWidget(self.order_btn)
        layout.addWidget(status_box, 1)

    def _apply_style(self) -> None:
        self.setStyleSheet("""
            QWidget { background: #0d1117; color: #c9d1d9; font-size: 13px; }
            QGroupBox { border: 1px solid #30363d; border-radius: 8px; margin-top: 10px; padding: 10px; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #8b949e; }
            QLineEdit, QComboBox, QSpinBox, QTextBrowser {
                background: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 6px;
            }
            QPushButton { background: #1f6feb; color: white; border: 0; border-radius: 6px; padding: 7px 14px; }
            QPushButton:disabled { background: #21262d; color: #6e7681; }
            QLabel { color: #c9d1d9; }
        """)

    def _run(self, fn: Callable[[], Any], on_ok: Callable[[Any], None], on_err: Callable[[str], None]) -> None:
        worker = Worker(fn, self)
        worker.ok.connect(on_ok)
        worker.fail.connect(on_err)

        def cleanup() -> None:
            if worker in self._workers:
                self._workers.remove(worker)

        worker.finished.connect(cleanup)
        self._workers.append(worker)
        worker.start()

    def _base(self) -> str:
        return self.base_edit.text().strip().rstrip("/") or DEFAULT_BASE

    def _token(self) -> str:
        return self.token_edit.text().strip()

    def _request(self, base: str, token: str, method: str, path: str, body: dict | None = None) -> dict:
        return _http(base, token, method, path, body)

    # ── settings / connection ─────────────────────────────────────────────
    def _load_saved(self) -> None:
        base = str(self.settings.value("base", DEFAULT_BASE) or DEFAULT_BASE)
        token = str(self.settings.value("token", "") or "")
        self._job_id = str(self.settings.value("last_job_id", "") or "")
        self.base_edit.setText(base)
        self.token_edit.setText(token)
        if token:
            self.connect_server()

    def _save_saved(self) -> None:
        self.settings.setValue("base", self._base())
        self.settings.setValue("token", self._token())
        self.settings.setValue("last_job_id", self._job_id)

    def connect_server(self) -> None:
        if not self._token():
            QMessageBox.warning(self, "缺少 Token", "请填写访问 Token。")
            return
        base, token = self._base(), self._token()
        self.connect_btn.setEnabled(False)
        self.status_label.setText("正在连接服务器…")

        def done(data: Any) -> None:
            self.connect_btn.setEnabled(True)
            self._save_saved()
            sources = data.get("sources") if isinstance(data, dict) else None
            self.source_combo.blockSignals(True)
            self.source_combo.clear()
            if isinstance(sources, list):
                for s in sources:
                    if isinstance(s, dict):
                        self.source_combo.addItem(str(s.get("label") or s.get("kind") or ""), str(s.get("kind") or ""))
            if self.source_combo.count() == 0:
                self.source_combo.addItem("币安合约（直连）", "binance_futures")
            self.source_combo.blockSignals(False)
            self.status_label.setText("已连接服务器")
            self.load_symbols()
            self.resume_job()

        self._run(lambda: self._request(base, token, "GET", "/api/market/sources"), done,
                  lambda err: (self.connect_btn.setEnabled(True), self.status_label.setText("连接失败：" + err)))

    def load_symbols(self) -> None:
        if self.source_combo.count() == 0 or not self._token():
            return
        base, token = self._base(), self._token()
        kind = str(self.source_combo.currentData() or "binance_futures")
        self.symbol_combo.clear()
        self.symbol_combo.addItem("加载中…")

        def done(data: Any) -> None:
            self.symbol_combo.clear()
            syms = data.get("symbols") if isinstance(data, dict) else None
            if isinstance(syms, list) and syms:
                self.symbol_combo.addItems([str(x) for x in syms])
                idx = self.symbol_combo.findText("BTCUSDT")
                if idx >= 0:
                    self.symbol_combo.setCurrentIndex(idx)
            else:
                self.symbol_combo.addItem(str(data.get("symbol") or "BTCUSDT") if isinstance(data, dict) else "BTCUSDT")

        self._run(lambda: self._request(base, token, "GET", f"/api/market/symbols?source={kind}"), done,
                  lambda err: self.symbol_combo.addItem("BTCUSDT"))

    def fetch_market(self) -> None:
        if self.symbol_combo.count() == 0:
            QMessageBox.warning(self, "缺少品种", "请先连接服务器并选择数据源/品种。")
            return
        base, token = self._base(), self._token()
        kind = str(self.source_combo.currentData() or "binance_futures")
        sym = self.symbol_combo.currentText().strip()
        tf = self.tf_combo.currentText()
        bars = int(self.bars_spin.value())
        body = {"source": kind, "symbol": sym, "timeframe": tf, "bars": bars}
        self.fetch_btn.setEnabled(False)
        self.submit_btn.setEnabled(False)
        self.preview.setText("正在获取行情…")

        def done(data: Any) -> None:
            self.fetch_btn.setEnabled(True)
            self.submit_btn.setEnabled(True)
            d = data if isinstance(data, dict) else {}
            self.preview.setText(
                f"已获取 {d.get('bars', bars)} 根 · {d.get('symbol', sym)} {d.get('timeframe', tf)}\n"
                f"最新价 {d.get('latest_price', 0)}　EMA20 {d.get('ema20', 0)}\n"
                f"ATR14 {d.get('atr14', 0)}　K线时间 {d.get('last_bar_time', '')}"
            )
            self.status_label.setText("行情已就绪，可提交分析")

        self._run(lambda: self._request(base, token, "POST", "/api/market/fetch", body), done,
                  lambda err: (self.fetch_btn.setEnabled(True), self.preview.setText("获取失败：" + err)))

    # ── analysis ──────────────────────────────────────────────────────────
    def submit_analysis(self) -> None:
        if self.symbol_combo.count() == 0:
            return
        base, token = self._base(), self._token()
        kind = str(self.source_combo.currentData() or "binance_futures")
        sym = self.symbol_combo.currentText().strip()
        tf = self.tf_combo.currentText()
        bars = int(self.bars_spin.value())
        body = {"source": kind, "symbol": sym, "timeframe": tf, "bars": bars}
        self.submit_btn.setEnabled(False)
        self.order_btn.setVisible(False)
        self.result_view.clear()
        self.status_label.setText("正在提交分析任务…")

        def done(data: Any) -> None:
            if not data.get("ok"):
                self.submit_btn.setEnabled(True)
                self.status_label.setText(str(data.get("error") or "提交失败"))
                return
            self._job_id = str(data.get("job_id") or "")
            self._last_symbol, self._last_timeframe = sym, tf
            self._save_saved()
            self.status_label.setText("排队中…")
            self._poll_timer.start()

        self._run(lambda: self._request(base, token, "POST", "/api/analysis/submit", body), done,
                  lambda err: (self.submit_btn.setEnabled(True), self.status_label.setText("提交失败：" + err)))

    def resume_job(self) -> None:
        if not self._job_id:
            return
        base, token = self._base(), self._token()
        self.status_label.setText("恢复上次分析任务…")

        def done(data: Any) -> None:
            if not data.get("ok"):
                self._job_id = ""
                self._save_saved()
                self.status_label.setText("先获取数据，再提交分析")
                return
            self._handle_status(data, from_resume=True)

        self._run(lambda: self._request(base, token, "GET", f"/api/analysis/status?job_id={self._job_id}"), done,
                  lambda err: self.status_label.setText("恢复失败：" + err))

    def poll_status(self) -> None:
        if not self._job_id or self._poll_busy:
            return
        base, token = self._base(), self._token()
        self._poll_busy = True

        def done(data: Any) -> None:
            self._poll_busy = False
            self._handle_status(data, from_resume=False)

        def failed(err: str) -> None:
            self._poll_busy = False
            self.status_label.setText("查询失败：" + err)

        self._run(lambda: self._request(base, token, "GET", f"/api/analysis/status?job_id={self._job_id}"), done, failed)

    def _handle_status(self, data: dict, *, from_resume: bool) -> None:
        st = str(data.get("status") or "")
        stage = str(data.get("stage") or "")
        if st == "done":
            self._poll_timer.stop()
            self.submit_btn.setEnabled(True)
            self.status_label.setText("分析完成")
            result = data.get("result") if isinstance(data.get("result"), dict) else {}
            self._last_result = result
            if result.get("symbol"):
                self._last_symbol = str(result.get("symbol"))
            if result.get("timeframe"):
                self._last_timeframe = str(result.get("timeframe"))
            self.result_view.setPlainText(_format_result(result))
            self.order_btn.setVisible(_tradable(_extract_decision(result)))
            return
        if st == "error":
            self._poll_timer.stop()
            self.submit_btn.setEnabled(True)
            self.status_label.setText("分析失败：" + str(data.get("error") or ""))
            return
        self.submit_btn.setEnabled(False)
        self.status_label.setText(f"{stage or '运行中'}（{st or 'queued'}）…")
        if not self._poll_timer.isActive():
            self._poll_timer.start()
        if from_resume and not self._poll_timer.isActive():
            self._poll_timer.start()

    def order_from_analysis(self) -> None:
        if not self._last_result:
            return
        dec = _extract_decision(self._last_result)
        if not dec:
            return
        if QMessageBox.question(
            self, "确认下单",
            f"将按最近分析方案下单：{self._last_symbol} {self._last_timeframe}\n"
            "会复用服务器白名单、风控、置信度校验和保护单。确定吗？",
        ) != QMessageBox.StandardButton.Yes:
            return
        base, token = self._base(), self._token()
        body = {"symbol": self._last_symbol, "timeframe": self._last_timeframe,
                "decision": dec, "confirm": True}
        self.order_btn.setEnabled(False)

        def done(data: Any) -> None:
            self.order_btn.setEnabled(True)
            msg = str(data.get("message") or data.get("error") or ("已提交" if data.get("ok") else "下单失败"))
            if data.get("ok"):
                QMessageBox.information(self, "下单结果", msg)
                self.order_btn.setVisible(False)
            else:
                QMessageBox.warning(self, "下单失败", msg)

        self._run(lambda: self._request(base, token, "POST", "/api/order/from_analysis", body), done,
                  lambda err: (self.order_btn.setEnabled(True), QMessageBox.warning(self, "下单失败", err)))


def main() -> None:
    app = QApplication(sys.argv)
    win = RemoteClient()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
