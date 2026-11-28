"""登录对话框。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout)

from core import config as cfg
from core.api import ApiError, LeotechAPI

from . import theme


class LoginDialog(QDialog):
    def __init__(self, api: LeotechAPI, parent=None):
        super().__init__(parent)
        self.api = api
        self.token = ""
        self.username = ""
        self.remember = False

        self.setWindowTitle("登录 · 雷优物联网平台")
        self.setFixedWidth(420)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setStyleSheet(theme.QSS)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 22)
        lay.setSpacing(12)

        title = QLabel("设备通道分析")
        title.setStyleSheet(f"font-size:20px;font-weight:700;color:{theme.PRIMARY_DARK};")
        sub = QLabel("使用雷优物联网平台网页端的同一套账号登录")
        sub.setStyleSheet(f"color:{theme.MUTED};font-size:12px;")
        sub.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addSpacing(6)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignLeft)

        self.user_edit = QLineEdit(cfg.load_config().get("last_username", ""))
        self.user_edit.setPlaceholderText("平台账号")
        self.user_edit.setMinimumHeight(36)

        self.pwd_edit = QLineEdit(cfg.get_saved_password())
        self.pwd_edit.setPlaceholderText("登录密码")
        self.pwd_edit.setEchoMode(QLineEdit.Password)
        self.pwd_edit.setMinimumHeight(36)

        form.addRow("账号", self.user_edit)
        form.addRow("密码", self.pwd_edit)
        lay.addLayout(form)

        self.remember_box = QCheckBox("记住密码（本机加密保存）")
        self.remember_box.setChecked(bool(cfg.get_saved_password()))
        self.remember_box.setStyleSheet(f"color:{theme.MUTED};font-size:12px;")
        lay.addWidget(self.remember_box)

        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color:{theme.DANGER};font-size:12px;")
        self.error_label.setWordWrap(True)
        lay.addWidget(self.error_label)

        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self.reject)
        self.ok_btn = QPushButton("登录")
        self.ok_btn.setObjectName("Primary")
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self.do_login)
        row.addWidget(cancel)
        row.addWidget(self.ok_btn)
        lay.addLayout(row)

        base = cfg.load_config().get("base_url", "")
        foot_row = QHBoxLayout()
        foot_row.setSpacing(6)
        foot = QLabel(base.replace("https://", ""))
        foot.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        self.web_btn = QPushButton("打开网页平台")
        self.web_btn.setObjectName("Ghost")
        self.web_btn.setCursor(Qt.PointingHandCursor)
        self.web_btn.setToolTip("在浏览器中打开平台，可用于找回密码或确认账号权限")
        self.web_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(base or "https://app.leotechnology.cn")))
        foot_row.addWidget(foot)
        foot_row.addStretch()
        foot_row.addWidget(self.web_btn)
        lay.addLayout(foot_row)

    def do_login(self) -> None:
        username = self.user_edit.text().strip()
        password = self.pwd_edit.text()
        if not username or not password:
            self.error_label.setText("请填写账号与密码")
            return

        self.ok_btn.setEnabled(False)
        self.ok_btn.setText("登录中…")
        self.error_label.setText("")
        try:
            token = self.api.login(username, password)
        except ApiError as exc:
            self.error_label.setText(f"登录失败：{exc}")
            self.ok_btn.setEnabled(True)
            self.ok_btn.setText("登录")
            return
        except Exception as exc:  # 网络等异常
            self.error_label.setText(f"登录异常：{exc}")
            self.ok_btn.setEnabled(True)
            self.ok_btn.setText("登录")
            return

        self.token = token
        self.username = username
        self.remember = self.remember_box.isChecked()
        self.accept()

    def save_credentials(self) -> None:
        conf = cfg.load_config()
        conf["last_username"] = self.username
        cfg.save_config(conf)
        cfg.save_session(self.token, self.username,
                         self.pwd_edit.text() if self.remember else "")
