"""环境切换与预检对话框：查看交易环境、运行实盘/测试网预检、归档并切换模拟盘/实盘."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pa_agent.config.paths import PROJECT_ROOT, SETTINGS_JSON_PATH
from pa_agent.config.settings import load_settings
from pa_agent.util import switch_env


class _WorkerBridge(QObject):
    done = pyqtSignal(str, str, int)


def _python_exe() -> str:
    exe = Path(sys.executable)
    cand = exe.with_name("python.exe")
    return str(cand if cand.exists() else exe)


def _run_cli(args: list[str], timeout: int = 180) -> tuple[str, int]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        r = subprocess.run(
            [_python_exe(), "-m", "pa_agent.util.switch_env", *args],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (r.stdout or "") + (r.stderr or "")
        return out.strip(), r.returncode
    except subprocess.TimeoutExpired:
        return f"命令执行超时（{timeout}s）", 1
    except Exception as exc:  # noqa: BLE001
        return f"命令执行失败：{exc}", 1


def _stop_self_evolving() -> tuple[str, int]:
    ps = r"""
$conns = Get-NetTCPConnection -State Listen -LocalPort 8777 -ErrorAction SilentlyContinue
$pids = @($conns | Select-Object -ExpandProperty OwningProcess -Unique)
$stopped = @()
foreach ($procId in $pids) {
  $p = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $procId) -ErrorAction SilentlyContinue
  if ($p -and $p.CommandLine -match 'web\.server') {
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    $stopped += $procId
  }
}
Get-CimInstance Win32_Process | Where-Object {
  $_.Name -eq 'python.exe' -and $_.CommandLine -match 'Self-Evolving_Trader.*web\.server'
} | ForEach-Object {
  Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
  $stopped += $_.ProcessId
}
if ($stopped.Count -gt 0) { Write-Output ('STOPPED ' + (($stopped | Select-Object -Unique) -join ',')) }
else { Write-Output 'NOT_RUNNING' }
"""
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return ((r.stdout or "") + (r.stderr or "")).strip(), r.returncode
    except Exception as exc:  # noqa: BLE001
        return f"停止失败：{exc}", 1


class SwitchEnvDialog(QDialog):
    """交易环境切换与实盘预检."""

    settings_reloaded = pyqtSignal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._busy = False
        self._switched = False
        self.setWindowTitle("环境切换与预检")
        self.setMinimumWidth(780)
        self.resize(820, 660)
        self._bridge = _WorkerBridge(self)
        self._bridge.done.connect(self._on_worker_done)
        self._setup_ui()
        self._refresh_status()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        title = QLabel("交易环境切换与预检")
        title.setStyleSheet("font-size: 15px; font-weight: 700;")
        root.addWidget(title)

        hint = QLabel(
            "切换环境会把旧模式的模拟盘/挂单/桥接状态归档后清空，并应用对应默认风控参数；"
            "切换完成后请重启 PA Agent 与 Self-Evolving。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8b949e;")
        root.addWidget(hint)

        self._output = QPlainTextEdit()
        self._output.setReadOnly(True)
        self._output.setFont(QFont("Consolas", 10))
        self._output.setMinimumHeight(320)
        root.addWidget(self._output, 1)

        row_status = QHBoxLayout()
        self._refresh_btn = QPushButton("刷新状态")
        self._refresh_btn.clicked.connect(self._refresh_status)
        row_status.addWidget(self._refresh_btn)
        self._stop_se_btn = QPushButton("停止 Self-Evolving 服务")
        self._stop_se_btn.setStyleSheet("color: #f85149;")
        self._stop_se_btn.clicked.connect(self._on_stop_se)
        row_status.addWidget(self._stop_se_btn)
        row_status.addStretch(1)
        root.addLayout(row_status)
        se_stop_hint = QLabel(
            "提示：停止服务会中断 SE 引擎与桥接；若只想停止 AI 分析并节省 token，"
            "建议在 SE 页面「策略」里逐个市场点「暂停」，不影响已有持仓的保护单监控。"
        )
        se_stop_hint.setWordWrap(True)
        se_stop_hint.setStyleSheet("color: #8b949e; font-size: 11px;")
        root.addWidget(se_stop_hint)

        row_pre = QHBoxLayout()
        row_pre.addWidget(QLabel("预检环境:"))
        self._env_combo = QComboBox()
        self._env_combo.addItem("实盘 (live)", "live")
        self._env_combo.addItem("测试网 (testnet)", "testnet")
        row_pre.addWidget(self._env_combo)
        self._preflight_btn = QPushButton("运行预检")
        self._preflight_btn.clicked.connect(self._on_preflight)
        row_pre.addWidget(self._preflight_btn)
        row_pre.addStretch(1)
        root.addLayout(row_pre)

        row_switch = QHBoxLayout()
        row_switch.addWidget(QLabel("切换环境:"))
        self._to_live_btn = QPushButton("切换为实盘")
        self._to_live_btn.setStyleSheet("color: #f85149;")
        self._to_live_btn.clicked.connect(lambda: self._on_switch("live"))
        row_switch.addWidget(self._to_live_btn)
        self._to_paper_btn = QPushButton("切换为模拟盘")
        self._to_paper_btn.setStyleSheet("color: #3fb950;")
        self._to_paper_btn.clicked.connect(lambda: self._on_switch("paper"))
        row_switch.addWidget(self._to_paper_btn)
        row_switch.addStretch(1)
        root.addLayout(row_switch)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._action_buttons = [
            self._refresh_btn, self._stop_se_btn, self._preflight_btn,
            self._to_live_btn, self._to_paper_btn,
        ]
        self._update_stop_btn()

    def _update_stop_btn(self) -> None:
        self._stop_se_btn.setEnabled(not self._busy and switch_env._port_open(8777))

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for btn in self._action_buttons:
            btn.setEnabled(not busy)
        if not busy:
            self._update_stop_btn()

    def _start_worker(self, kind: str, fn) -> None:
        if self._busy:
            return
        self._set_busy(True)

        def _work() -> None:
            try:
                out, rc = fn()
            except Exception as exc:  # noqa: BLE001
                out, rc = f"执行异常：{exc}", 1
            self._bridge.done.emit(kind, out, rc)

        threading.Thread(target=_work, daemon=True, name=f"switch-env-{kind}").start()

    def _refresh_status(self) -> None:
        self._start_worker("status", lambda: _run_cli(["status"]))

    def _on_preflight(self) -> None:
        env = str(self._env_combo.currentData() or "live")
        self._output.appendPlainText(f"\n=== 正在运行{'测试网' if env == 'testnet' else '实盘'}预检… ===")
        self._start_worker(
            "preflight", lambda: _run_cli(["preflight", "--env", env], timeout=240)
        )

    def _on_stop_se(self) -> None:
        ans = QMessageBox.question(
            self,
            "停止 Self-Evolving",
            "将停止本机 127.0.0.1:8777 上的 Self-Evolving 服务（当前模拟局保存进度会中断）。确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._output.appendPlainText("\n=== 正在停止 Self-Evolving 服务… ===")
        self._start_worker("stop_se", _stop_self_evolving)

    def _on_switch(self, target: str) -> None:
        if switch_env._port_open(8777):
            QMessageBox.warning(
                self,
                "无法切换",
                "检测到 Self-Evolving 服务仍在运行（8777 端口）。\n请先点击「停止 Self-Evolving 服务」后再切换。",
            )
            return
        raw_bt = switch_env._load_raw().get("binance_trading", {}) or {}
        currently_paper = bool(raw_bt.get("paper_mode"))
        if target == "live" and not currently_paper:
            QMessageBox.information(self, "切换环境", "当前已是实盘/测试网模式，无需切换。")
            return
        if target == "paper" and currently_paper:
            QMessageBox.information(self, "切换环境", "当前已是模拟盘模式，无需切换。")
            return
        if target == "live" and not raw_bt.get("api_key_enc"):
            ans = QMessageBox.warning(
                self,
                "尚未配置实盘 API Key",
                "尚未配置实盘 API Key/Secret。切换后需到「币安自动交易设置」填写并测试连接，"
                "完成预检前不要开始自动交易。\n\n确定继续切换为实盘吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        defaults = switch_env.LIVE_DEFAULTS if target == "live" else switch_env.PAPER_DEFAULTS
        lines = [
            f"将切换为{'实盘' if target == 'live' else '模拟盘'}，并自动归档旧模式状态文件与 Self-Evolving 旧局，同时同步白名单币种/周期。",
            "",
            "将应用默认参数：",
            f"  paper_mode={defaults['paper_mode']}, testnet={defaults['testnet']}, confirm_mode={defaults['confirm_mode']}",
            f"  单笔风险={defaults['risk_per_trade_pct']}%, 杠杆={defaults['leverage']}x, 最大持仓={defaults['max_positions']}",
            f"  白名单={defaults['symbols']}",
            "",
            "切换完成后请重启 PA Agent 与 Self-Evolving 使新环境完全生效。",
            "确定继续吗？",
        ]
        ans = QMessageBox.question(
            self,
            "确认切换环境",
            "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        cmd = "to-live" if target == "live" else "to-paper"
        self._output.appendPlainText(f"\n=== 正在切换环境（{cmd}）… ===")
        self._start_worker(f"switch_{target}", lambda: _run_cli([cmd, "--yes", "--force"]))

    def _on_worker_done(self, kind: str, output: str, rc: int) -> None:
        self._set_busy(False)
        text = (output or "").strip()
        if kind == "status":
            self._output.setPlainText(text)
        elif kind == "preflight":
            self._output.appendPlainText(text)
            if rc != 0:
                self._output.appendPlainText(f"（预检返回码 {rc}）")
        elif kind == "stop_se":
            self._output.appendPlainText(text)
            self._refresh_status()
        elif kind.startswith("switch_"):
            self._output.appendPlainText(text)
            if rc == 0:
                try:
                    fresh = load_settings(SETTINGS_JSON_PATH)
                    self._switched = True
                    self.settings_reloaded.emit(fresh)
                except Exception as exc:  # noqa: BLE001
                    self._output.appendPlainText(f"重新读取设置失败：{exc}")
                QMessageBox.information(
                    self,
                    "切换完成",
                    "环境已切换，旧状态与 Self-Evolving 旧局已自动归档重置。\n请重启 PA Agent 后再启动 Self-Evolving 开始交易。",
                )
                self._refresh_status()
