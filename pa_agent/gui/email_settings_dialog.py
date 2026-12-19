"""邮箱 SMTP 通知设置对话框（保存到 config/settings.json 的 email 段）。"""
from __future__ import annotations

import logging

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from pa_agent.config.paths import SETTINGS_JSON_PATH
from pa_agent.config.settings import EmailSettings, Settings, save_settings

logger = logging.getLogger(__name__)


class EmailSettingsDialog(QDialog):
    """配置 SMTP 邮箱通知并发送测试邮件."""

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self.setWindowTitle("邮箱通知设置")
        self.setMinimumWidth(600)
        self._setup_ui()
        self._load_values()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)
        self._enabled_check = QCheckBox("启用邮箱通知（下单信号发送到邮箱）")
        root.addWidget(self._enabled_check)

        group = QGroupBox("SMTP 服务器")
        form = QFormLayout(group)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._host_edit = QLineEdit()
        self._host_edit.setPlaceholderText("smtp.qq.com / smtp.163.com / smtp.gmail.com")
        form.addRow("SMTP 主机:", self._host_edit)

        self._port_spin = QSpinBox()
        self._port_spin.setRange(1, 65535)
        self._port_spin.setValue(465)
        form.addRow("SMTP 端口:", self._port_spin)

        sec_row = QHBoxLayout()
        self._ssl_check = QCheckBox("SSL（常用 465）")
        self._starttls_check = QCheckBox("STARTTLS（常用 587）")
        sec_row.addWidget(self._ssl_check)
        sec_row.addWidget(self._starttls_check)
        sec_row.addStretch(1)
        form.addRow("加密方式:", sec_row)

        self._user_edit = QLineEdit()
        self._user_edit.setPlaceholderText("登录用户名/发件邮箱，如 12345@qq.com")
        form.addRow("用户名:", self._user_edit)

        self._pwd_edit = QLineEdit()
        self._pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._pwd_edit.setPlaceholderText("SMTP 密码/授权码（已保存时留空不改）")
        form.addRow("密码/授权码:", self._pwd_edit)

        self._from_edit = QLineEdit()
        self._from_edit.setPlaceholderText("发件人地址（留空使用用户名）")
        form.addRow("发件人:", self._from_edit)

        self._to_edit = QLineEdit()
        self._to_edit.setPlaceholderText("收件人，多个用逗号分隔")
        form.addRow("收件人:", self._to_edit)

        self._prefix_edit = QLineEdit()
        self._prefix_edit.setPlaceholderText("[PA Agent]")
        form.addRow("主题前缀:", self._prefix_edit)
        root.addWidget(group)

        self._order_only_check = QCheckBox("仅下单信号通知")
        self._order_only_check.setChecked(True)
        root.addWidget(self._order_only_check)

        hint = QLabel(
            "QQ 邮箱需在「设置 → 账户 → POP3/IMAP/SMTP 服务」开启 SMTP 并使用授权码；"
            "配置仅写入本机 config/settings.json（gitignored）。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8b949e;")
        root.addWidget(hint)

        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        root.addWidget(self._status_label)

        btn_row = QHBoxLayout()
        self._test_btn = QPushButton("保存并发送测试邮件")
        self._test_btn.clicked.connect(self._on_test)
        btn_row.addWidget(self._test_btn)
        btn_row.addStretch(1)
        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        box.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        box.accepted.connect(self._on_save)
        box.rejected.connect(self.reject)
        btn_row.addWidget(box)
        root.addLayout(btn_row)

    def _load_values(self) -> None:
        e = self._settings.email
        self._enabled_check.setChecked(bool(e.enabled))
        self._host_edit.setText(e.smtp_host or "")
        self._port_spin.setValue(int(e.smtp_port or 465))
        self._ssl_check.setChecked(bool(e.use_ssl))
        self._starttls_check.setChecked(bool(e.use_starttls))
        self._user_edit.setText(e.username or "")
        self._from_edit.setText(e.from_addr or "")
        self._to_edit.setText(e.to_addrs or "")
        self._prefix_edit.setText(e.subject_prefix or "[PA Agent]")
        self._order_only_check.setChecked(bool(e.notify_on_order_only))
        if e.password:
            self._pwd_edit.setPlaceholderText("已保存（留空不改）")

    def _apply_from_ui(self) -> EmailSettings:
        e = self._settings.email
        pwd = self._pwd_edit.text().strip() or e.password
        if self._ssl_check.isChecked():
            starttls = False
        else:
            starttls = self._starttls_check.isChecked()
        return EmailSettings(
            enabled=self._enabled_check.isChecked(),
            smtp_host=self._host_edit.text().strip(),
            smtp_port=int(self._port_spin.value()),
            use_ssl=self._ssl_check.isChecked(),
            use_starttls=starttls,
            username=self._user_edit.text().strip(),
            password=pwd,
            from_addr=self._from_edit.text().strip(),
            to_addrs=self._to_edit.text().strip(),
            subject_prefix=self._prefix_edit.text().strip() or "[PA Agent]",
            notify_on_order_only=self._order_only_check.isChecked(),
        )

    def _persist(self) -> bool:
        try:
            self._settings.email = self._apply_from_ui()
            save_settings(self._settings, SETTINGS_JSON_PATH)
            return True
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", f"写入设置失败：{exc}")
            return False

    def _on_save(self) -> None:
        if self._persist():
            self.accept()

    def _on_test(self) -> None:
        if not self._persist():
            return
        self._status_label.setStyleSheet("color: #8b949e;")
        self._status_label.setText("正在发送测试邮件…")
        QApplication.processEvents()
        try:
            from pa_agent.notify.email_notifier import send_test_email

            ok, msg = send_test_email(self._settings)
            self._status_label.setStyleSheet("color: #3fb950;" if ok else "color: #f85149;")
            self._status_label.setText(msg)
        except Exception as exc:  # noqa: BLE001
            self._status_label.setStyleSheet("color: #f85149;")
            self._status_label.setText(f"测试失败：{exc}")
