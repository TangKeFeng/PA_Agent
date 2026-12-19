"""原 PA Agent GUI 的远程分析模式：服务器提交/轮询，本地只负责图表渲染。"""
from __future__ import annotations

import json
import time
from typing import Any

import requests
from PyQt6.QtCore import QSettings, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout,
)

DEFAULT_BASE = "http://192.168.31.98:8080/pa"
_ORG = "MyOK"
_APP = "PARemoteAnalysisGUI"


def load_config() -> dict[str, Any]:
    s = QSettings(_ORG, _APP)
    return {
        "enabled": str(s.value("enabled", "false")).lower() == "true",
        "base": str(s.value("base", DEFAULT_BASE) or DEFAULT_BASE),
        "token": str(s.value("token", "") or ""),
    }


def save_config(enabled: bool, base: str, token: str) -> None:
    s = QSettings(_ORG, _APP)
    s.setValue("enabled", "true" if enabled else "false")
    s.setValue("base", base.strip() or DEFAULT_BASE)
    s.setValue("token", token.strip())
    s.sync()


def remote_enabled() -> bool:
    cfg = load_config()
    return bool(cfg["enabled"] and cfg["token"] and cfg["base"])


def _http(base: str, token: str, method: str, path: str, body: dict | None = None) -> dict:
    url = base.rstrip("/") + "/" + path.lstrip("/")
    headers = {"Accept": "application/json", "X-Dash-Token": token}
    if body is None:
        r = requests.request(method, url, headers=headers, timeout=45)
    else:
        headers["Content-Type"] = "application/json"
        r = requests.request(method, url, headers=headers,
                             data=json.dumps(body, ensure_ascii=False).encode("utf-8"), timeout=60)
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise RuntimeError(str(data.get("error") or data.get("message") or f"HTTP {r.status_code}"))
    return data if isinstance(data, dict) else {"data": data}


class RemoteAnalysisWorker(QThread):
    status = pyqtSignal(str)
    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, base: str, token: str, source: str, symbol: str,
                 timeframe: str, bars: int, parent=None) -> None:
        super().__init__(parent)
        self.base, self.token = base, token
        self.source, self.symbol = source, symbol
        self.timeframe, self.bars = timeframe, bars

    def run(self) -> None:
        try:
            data = _http(self.base, self.token, "POST", "/api/analysis/submit", {
                "source": self.source, "symbol": self.symbol,
                "timeframe": self.timeframe, "bars": self.bars,
            })
            if not data.get("ok"):
                self.failed.emit(str(data.get("error") or "提交失败"))
                return
            job_id = str(data.get("job_id") or "")
            last_stage = ""
            for _ in range(600):
                time.sleep(1.5)
                st = _http(self.base, self.token, "GET", f"/api/analysis/status?job_id={job_id}")
                if not st.get("ok"):
                    self.failed.emit(str(st.get("error") or "任务查询失败"))
                    return
                status = str(st.get("status") or "")
                stage = str(st.get("stage") or status)
                if stage != last_stage:
                    last_stage = stage
                    self.status.emit(stage)
                if status == "done":
                    result = st.get("result") or {}
                    exc = result.get("exception") if isinstance(result, dict) else None
                    if exc:
                        detail = str(exc.get("message") or exc.get("error") or exc) if isinstance(exc, dict) else str(exc)
                        self.failed.emit(f"分析失败：{detail}")
                        return
                    dec = result.get("stage2_decision") if isinstance(result, dict) else None
                    if isinstance(dec, dict) and dec:
                        self.finished.emit(dec)
                    else:
                        self.failed.emit("分析完成但未返回决策数据")
                    return
                if status == "error":
                    self.failed.emit(str(st.get("error") or "分析失败"))
                    return
            self.failed.emit("分析超时")
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class RemoteAnalysisDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("远程分析设置")
        cfg = load_config()
        self.enabled = QCheckBox("启用远程服务器分析")
        self.enabled.setChecked(bool(cfg["enabled"]))
        self.base_edit = QLineEdit(str(cfg["base"]))
        self.token_edit = QLineEdit(str(cfg["token"]))
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout()
        form.addRow("", self.enabled)
        form.addRow("服务器地址", self.base_edit)
        form.addRow("访问 Token", self.token_edit)
        test_btn = QPushButton("测试连接")
        test_btn.clicked.connect(self._test)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        box.accepted.connect(self._save)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(test_btn)
        lay.addWidget(QLabel("启用后，提交分析会调用服务器，本地只负责图表展示；不会触达服务器以外的 AI。"))
        lay.addWidget(box)

    def _test(self) -> None:
        try:
            _http(self.base_edit.text().strip(), self.token_edit.text().strip(),
                  "GET", "/api/market/sources")
            QMessageBox.information(self, "连接成功", "服务器接口可访问。")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "连接失败", str(exc))

    def _save(self) -> None:
        save_config(self.enabled.isChecked(), self.base_edit.text(), self.token_edit.text())
        self.accept()
