"""主窗口：概览 / 网关通道 / 水表防冲突 / 接入校验 / 设备明细。"""
from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog,
                               QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from core import config as cfg
from core.analysis import (LOAD_NEAR, LOAD_NORMAL, LOAD_OVER, SEV_CONFLICT, SEV_INFO, SEV_RISK,
                           AnalysisResult, analyze)
from core.api import ApiError, AuthError, LeotechAPI, Snapshot
from core.checker import (BLOCK, VERDICT_BLOCK, VERDICT_OK, VERDICT_WARN, AccessCheck,
                          check_access, parse_candidate)
from core.exporter import export_excel

from . import theme
from .login_dialog import LoginDialog
from .widgets import BarList, CardFrame, CheckItemRow, SegmentedBar, StatCard, hline


class SyncWorker(QThread):
    progress = Signal(str, int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, api: LeotechAPI, workers: int = 16, parent=None):
        super().__init__(parent)
        self.api = api
        self.workers = workers

    def run(self) -> None:
        try:
            snap = self.api.sync(workers=self.workers,
                                 progress=lambda s, d, t: self.progress.emit(s, d, t))
            self.done.emit(snap)
        except AuthError as exc:
            self.failed.emit("登录已过期：" + str(exc))
        except Exception as exc:
            self.failed.emit(str(exc))


class ChannelDevicesDialog(QDialog):
    """通道内设备清单。"""

    def __init__(self, channel, devices, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{channel.gateway_name} · {channel.channel}")
        self.resize(920, 560)
        self.setStyleSheet(theme.QSS)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)

        head = QLabel(f"{channel.gateway_name} ／ {channel.channel}")
        head.setStyleSheet(f"font-size:16px;font-weight:700;color:{theme.TEXT};")
        sub = QLabel(f"共 {channel.total} 台设备 · 在线 {channel.online} · 离线 {channel.offline}")
        sub.setStyleSheet(f"color:{theme.MUTED};font-size:12px;")
        lay.addWidget(head)
        lay.addWidget(sub)

        table = QTableWidget(len(devices), 6)
        table.setHorizontalHeaderLabels(["设备名称", "系统", "产品型号", "通信地址", "状态", "安装位置"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setAlternatingRowColors(True)
        header = table.horizontalHeader()
        header.setStretchLastSection(True)
        for i, w in enumerate([220, 90, 180, 120, 70]):
            table.setColumnWidth(i, w)

        for r, d in enumerate(sorted(devices, key=lambda x: x.name)):
            values = [d.name, d.system_name, d.product, d.comm_address,
                      "在线" if d.online else "离线", d.location]
            for c, v in enumerate(values):
                item = QTableWidgetItem(str(v))
                if c == 4:
                    item.setForeground(QColor(theme.PRIMARY if d.online else theme.DANGER))
                    item.setTextAlignment(Qt.AlignCenter)
                table.setItem(r, c, item)
        lay.addWidget(table)


class MainWindow(QMainWindow):
    def __init__(self, api: LeotechAPI, snapshot: Snapshot | None = None):
        super().__init__()
        self.api = api
        self.snapshot: Snapshot | None = None
        self.result: AnalysisResult | None = None
        self.worker: SyncWorker | None = None
        self.user_name = ""
        self._from_cache = False
        self.devices: list = []
        self.conflicts: list = []
        self._tree_data: dict = {}
        self._port_rows: list = []
        self._target = None

        self.setWindowTitle("雷优设备通道分析")
        self.resize(1360, 860)
        self.setMinimumSize(1120, 720)
        self.setStyleSheet(theme.QSS)

        self._build_ui()
        self.refresh_account()
        if snapshot is not None:
            self.apply_snapshot(snapshot, from_cache=True)

    # ------------------------------------------------------------------ 界面
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._build_sidebar())

        content = QWidget()
        outer.addWidget(content, 1)
        lay = QVBoxLayout(content)
        lay.setContentsMargins(24, 16, 24, 12)
        lay.setSpacing(12)

        # 顶栏
        top = QHBoxLayout()
        top.setSpacing(12)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title_label = QLabel("概览")
        self.title_label.setObjectName("PageTitle")
        self.sub_label = QLabel("")
        self.sub_label.setObjectName("PageSub")
        titles.addWidget(self.title_label)
        titles.addWidget(self.sub_label)
        top.addLayout(titles)
        top.addStretch()

        self.export_btn = QPushButton("导出 Excel")
        self.export_btn.setObjectName("Ghost")
        self.export_btn.clicked.connect(self.on_export)
        self.export_btn.setEnabled(False)

        self.sync_btn = QPushButton("同步数据")
        self.sync_btn.setObjectName("Primary")
        self.sync_btn.clicked.connect(lambda: self.start_sync())
        top.addWidget(self.export_btn)
        top.addWidget(self.sync_btn)
        lay.addLayout(top)

        # 进度
        self.progress_box = QWidget()
        pbox = QHBoxLayout(self.progress_box)
        pbox.setContentsMargins(0, 0, 0, 0)
        pbox.setSpacing(10)
        self.progress_label = QLabel("")
        self.progress_label.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(220)
        self.progress_bar.setTextVisible(False)
        pbox.addWidget(self.progress_label)
        pbox.addWidget(self.progress_bar)
        pbox.addStretch()
        self.progress_box.setVisible(False)
        lay.addWidget(self.progress_box)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._page_overview())
        self.stack.addWidget(self._page_gateways())
        self.stack.addWidget(self._page_water())
        self.stack.addWidget(self._page_ports())
        self.stack.addWidget(self._page_check())
        self.stack.addWidget(self._page_devices())
        lay.addWidget(self.stack, 1)

        self.status = self.statusBar()
        self.status.showMessage("就绪")

    def _build_sidebar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("Sidebar")
        bar.setFixedWidth(214)
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(16, 22, 16, 16)
        lay.setSpacing(6)

        brand = QLabel("雷优设备通道分析")
        brand.setObjectName("Brand")
        brand.setWordWrap(True)
        sub = QLabel("网关 · 通道 · 水表 · 串口负载")
        sub.setObjectName("BrandSub")
        lay.addWidget(brand)
        lay.addWidget(sub)
        lay.addSpacing(18)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        items = ["概览", "网关通道", "水表防冲突", "串口负载", "接入校验", "设备明细"]
        for i, text in enumerate(items):
            btn = QPushButton(text)
            btn.setObjectName("Nav")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            if i == 0:
                btn.setChecked(True)
            btn.clicked.connect(lambda _, idx=i: self.switch_page(idx))
            self.nav_group.addButton(btn, i)
            lay.addWidget(btn)

        lay.addStretch()

        self.side_user = QLabel("未登录")
        self.side_user.setWordWrap(True)
        self.side_user.setStyleSheet(f"color:{theme.TEXT};font-size:12px;font-weight:700;")
        self.login_btn = QPushButton("登录平台 / 切换账号")
        self.login_btn.setObjectName("Ghost")
        self.login_btn.setCursor(Qt.PointingHandCursor)
        self.login_btn.clicked.connect(self.on_switch_account)
        lay.addWidget(self.side_user)
        lay.addWidget(self.login_btn)
        lay.addSpacing(6)

        self.side_info = QLabel("尚未同步数据")
        self.side_info.setWordWrap(True)
        self.side_info.setStyleSheet(f"color:{theme.MUTED};font-size:11px;line-height:150%;")
        lay.addWidget(hline())
        lay.addSpacing(8)
        lay.addWidget(self.side_info)
        return bar

    # ------------------------------------------------------------- 页面：概览
    def _page_overview(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.card_total = StatCard("设备总数")
        self.card_online = StatCard("在线率", theme.PRIMARY_DARK)
        self.card_gateway = StatCard("网关数量", theme.INFO)
        self.card_channel = StatCard("通道数量", theme.INFO)
        self.card_water = StatCard("水表数量", "#3F9C8F")
        self.card_conflict = StatCard("水表冲突", theme.DANGER)
        for c in (self.card_total, self.card_online, self.card_gateway,
                  self.card_channel, self.card_water, self.card_conflict):
            cards.addWidget(c)
        lay.addLayout(cards)

        mid = QHBoxLayout()
        mid.setSpacing(14)

        left = CardFrame()
        llay = QVBoxLayout(left)
        llay.setContentsMargins(18, 16, 18, 16)
        llay.setSpacing(8)
        t = QLabel("网关设备数量 Top 10")
        t.setStyleSheet(f"font-size:14px;font-weight:700;color:{theme.TEXT};")
        s = QLabel("按网关统计所挂设备数，右侧为数量")
        s.setStyleSheet(f"font-size:11px;color:{theme.MUTED};")
        llay.addWidget(t)
        llay.addWidget(s)
        self.bar_gateway = BarList()
        llay.addWidget(self.bar_gateway, 1)
        mid.addWidget(left, 3)

        right = CardFrame()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(18, 16, 18, 16)
        rlay.setSpacing(10)
        t2 = QLabel("构成分析")
        t2.setStyleSheet(f"font-size:14px;font-weight:700;color:{theme.TEXT};")
        rlay.addWidget(t2)

        lab1 = QLabel("按系统")
        lab1.setStyleSheet(f"font-size:11px;color:{theme.MUTED};")
        rlay.addWidget(lab1)
        self.seg_system = SegmentedBar()
        rlay.addWidget(self.seg_system)

        rlay.addSpacing(6)
        lab2 = QLabel("水表协议")
        lab2.setStyleSheet(f"font-size:11px;color:{theme.MUTED};")
        rlay.addWidget(lab2)
        self.seg_protocol = SegmentedBar()
        rlay.addWidget(self.seg_protocol)

        rlay.addSpacing(6)
        lab3 = QLabel("通道设备密度（Top 5）")
        lab3.setStyleSheet(f"font-size:11px;color:{theme.MUTED};")
        rlay.addWidget(lab3)
        self.bar_channel = BarList()
        rlay.addWidget(self.bar_channel, 1)
        mid.addWidget(right, 2)
        lay.addLayout(mid, 2)

        bottom = CardFrame()
        blay = QVBoxLayout(bottom)
        blay.setContentsMargins(18, 16, 18, 16)
        blay.setSpacing(8)
        head = QHBoxLayout()
        t3 = QLabel("待处理事项")
        t3.setStyleSheet(f"font-size:14px;font-weight:700;color:{theme.TEXT};")
        self.overview_hint = QLabel("")
        self.overview_hint.setStyleSheet(f"font-size:11px;color:{theme.MUTED};")
        more = QPushButton("查看全部 →")
        more.setObjectName("Ghost")
        more.setCursor(Qt.PointingHandCursor)
        more.clicked.connect(lambda: self.switch_page(2))
        head.addWidget(t3)
        head.addWidget(self.overview_hint)
        head.addStretch()
        head.addWidget(more)
        blay.addLayout(head)

        self.todo_table = self._make_table(["级别", "类型", "网关", "通道", "涉及设备"],
                                           [64, 132, 236, 92])
        self.todo_table.setMinimumHeight(130)
        self.todo_table.horizontalHeader().setStretchLastSection(True)
        blay.addWidget(self.todo_table)
        lay.addWidget(bottom, 1)
        return page

    # ------------------------------------------------------- 页面：网关通道
    def _page_gateways(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.gw_search = QLineEdit()
        self.gw_search.setPlaceholderText("搜索网关或通道…")
        self.gw_search.setFixedWidth(260)
        self.gw_search.textChanged.connect(self._filter_tree)
        expand_btn = QPushButton("全部展开")
        expand_btn.setObjectName("Ghost")
        expand_btn.clicked.connect(lambda: self.tree.expandAll())
        collapse_btn = QPushButton("全部折叠")
        collapse_btn.setObjectName("Ghost")
        collapse_btn.clicked.connect(lambda: self.tree.collapseAll())
        self.gw_hint = QLabel("双击通道可查看该通道下的设备清单")
        self.gw_hint.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        bar.addWidget(self.gw_search)
        bar.addWidget(expand_btn)
        bar.addWidget(collapse_btn)
        bar.addStretch()
        bar.addWidget(self.gw_hint)
        lay.addLayout(bar)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(["网关 / 通道", "设备数", "配电", "给水", "负载", "在线率"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setRootIsDecorated(True)
        self.tree.itemDoubleClicked.connect(self._open_channel)
        for i in (1, 2, 3, 4, 5):
            self.tree.headerItem().setTextAlignment(i, Qt.AlignCenter)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for i, w in enumerate([104, 86, 86, 92, 96], start=1):
            header.setSectionResizeMode(i, QHeaderView.Fixed)
            self.tree.setColumnWidth(i, w)
        lay.addWidget(self.tree, 1)
        return page

    # ----------------------------------------------------- 页面：水表防冲突
    def _page_water(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        chips = QHBoxLayout()
        chips.setSpacing(12)
        self.chip_conflict = StatCard("水表冲突", theme.DANGER)
        self.chip_risk = StatCard("风险项", theme.WARN)
        self.chip_info = StatCard("提示项", theme.MUTED)
        self.chip_checked = StatCard("受检水表", "#3F9C8F")
        for c in (self.chip_conflict, self.chip_risk, self.chip_info, self.chip_checked):
            chips.addWidget(c)
        lay.addLayout(chips)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.water_filter = QComboBox()
        self.water_filter.addItems(["全部级别", "仅看冲突", "仅看风险", "仅看提示"])
        self.water_filter.setFixedWidth(130)
        self.water_filter.currentIndexChanged.connect(self._filter_water)
        self.water_search = QLineEdit()
        self.water_search.setPlaceholderText("搜索网关 / 通道 / 设备名…")
        self.water_search.setFixedWidth(240)
        self.water_search.textChanged.connect(self._filter_water)
        rule = QLabel("判定：同网关同串口下 Modbus 从站地址唯一（地址 = 表号末两位按 16 进制换算）")
        rule.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        rule.setToolTip("Modbus 水表：commAddress 即从站地址，由水表号末两位按十六进制解析。\n"
                        "例：表号 …0959 → 末两位 59 → 0x59 → 地址 89。\n"
                        "CJT188 水表：commAddress 为 10 位表地址，本身唯一。")
        bar.addWidget(self.water_filter)
        bar.addWidget(self.water_search)
        bar.addStretch()
        bar.addWidget(rule)
        lay.addLayout(bar)

        self.water_table = self._make_table(
            ["级别", "类型", "网关", "通道", "地址", "涉及设备"],
            [64, 132, 240, 92, 110])
        self.water_table.horizontalHeader().setStretchLastSection(True)
        self.water_table.itemSelectionChanged.connect(self._show_conflict_detail)
        lay.addWidget(self.water_table, 1)

        self.water_detail = QLabel("选中上方任一行，查看该条问题的完整说明")
        self.water_detail.setWordWrap(True)
        self.water_detail.setMinimumHeight(62)
        self.water_detail.setStyleSheet(
            f"background:{theme.CARD};border:1px solid {theme.BORDER};border-radius:10px;"
            f"padding:10px 14px;color:{theme.MUTED};font-size:12px;"
        )
        lay.addWidget(self.water_detail)
        return page

    # --------------------------------------------------------- 页面：串口负载
    def _page_ports(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.card_port_total = StatCard("串口总数", theme.INFO)
        self.card_port_over = StatCard("超限串口", theme.DANGER)
        self.card_port_near = StatCard("接近上限", theme.WARN)
        self.card_port_max = StatCard("最高负载", theme.PRIMARY_DARK)
        for c in (self.card_port_total, self.card_port_over,
                  self.card_port_near, self.card_port_max):
            cards.addWidget(c)
        lay.addLayout(cards)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        lab = QLabel("单串口设备上限")
        lab.setStyleSheet(f"color:{theme.MUTED};font-size:12px;")
        self.port_limit = QSpinBox()
        self.port_limit.setRange(4, 247)
        self.port_limit.setFixedWidth(78)
        self.port_limit.setValue(int(cfg.load_config().get("channel_limit", 32)))
        self.port_limit.setToolTip("超过该值即提示「端口设备超限」；Modbus 地址空间上限为 247。")
        self.port_limit.valueChanged.connect(self._on_limit_changed)

        self.port_filter = QComboBox()
        self.port_filter.addItems(["全部串口", "仅看超限", "仅看接近上限", "仅看正常"])
        self.port_filter.setFixedWidth(130)
        self.port_filter.currentIndexChanged.connect(self._filter_ports)
        self.port_search = QLineEdit()
        self.port_search.setPlaceholderText("搜索网关 / 串口…")
        self.port_search.setFixedWidth(230)
        self.port_search.textChanged.connect(self._filter_ports)

        self.port_hint = QLabel("")
        self.port_hint.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        self.port_hint.setToolTip(
            "默认 32 台来自 RS485 单段标准节点数（1 单位负载收发器）。\n"
            "设备越多，网关轮询一轮的时间越长，采集超时与掉线概率越高。\n"
            "现场可按网关型号、波特率与采集周期调整该上限。")
        bar.addWidget(lab)
        bar.addWidget(self.port_limit)
        bar.addWidget(self.port_filter)
        bar.addWidget(self.port_search)
        bar.addStretch()
        bar.addWidget(self.port_hint)
        lay.addLayout(bar)

        self.port_table = self._make_table(
            ["状态", "网关", "串口", "设备数", "上限", "负载率", "Modbus", "CJT188", "余量", "建议"],
            [72, 264, 90, 70, 60, 70, 76, 72, 60])
        self.port_table.horizontalHeader().setStretchLastSection(True)
        self.port_table.itemDoubleClicked.connect(self._open_port_channel)
        lay.addWidget(self.port_table, 1)

        foot = QLabel("判定口径：同一网关同一串口下的设备总数（配电 + 给水）与上限比较；"
                      "达到上限 80% 提示接近上限，超过上限提示端口设备超限。双击行可查看该串口设备清单。")
        foot.setWordWrap(True)
        foot.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        lay.addWidget(foot)
        return page

    def _on_limit_changed(self, value: int) -> None:
        conf = cfg.load_config()
        conf["channel_limit"] = int(value)
        cfg.save_config(conf)
        if self.result:
            self.result.set_channel_limit(int(value))
            self._update_side_info()
            self._refresh_ports(self.result)
            self._refresh_tree(self.result)
            self._refresh_overview(self.result)
            if self._target is None:
                self._render_check(None)
            else:
                self._do_check()

    def _refresh_ports(self, res: AnalysisResult) -> None:
        self.port_limit.blockSignals(True)
        self.port_limit.setValue(res.channel_limit)
        self.port_limit.blockSignals(False)

        over = res.overloaded_channels()
        near = res.near_limit_channels()
        top = res.max_channel()
        self.card_port_total.set_value(len(res.channels),
                                       f"平均每串口 {res.total_devices / max(1, len(res.channels)):.1f} 台")
        self.card_port_over.set_value(len(over),
                                      f"共超出 {sum(c.total - c.limit for c in over)} 台" if over else "全部在限值内")
        self.card_port_near.set_value(len(near), f"已达上限 {res.warn_ratio * 100:.0f}%")
        self.card_port_max.set_value(f"{top.total}/{top.limit}" if top else "—",
                                     f"{top.gateway_name.split('_')[-1]} · {top.channel}" if top else "")

        total = len(res.channels)
        self.port_hint.setText(
            f"上限 {res.channel_limit} 台/串口　·　{total} 个串口中 {len(over)} 个超限、{len(near)} 个接近上限")

        self._port_rows = sorted(res.channels, key=lambda c: c.total, reverse=True)
        self.port_table.setSortingEnabled(False)
        self.port_table.setRowCount(len(self._port_rows))
        for r, c in enumerate(self._port_rows):
            if c.load_level == LOAD_OVER:
                color, bg = theme.DANGER, "#FBEAE8"
            elif c.load_level == LOAD_NEAR:
                color, bg = "#B5761A", "#FDF1E0"
            else:
                color, bg = theme.PRIMARY, None
            if c.load_level == LOAD_OVER:
                advice = f"建议迁出 {c.total - c.limit} 台"
            elif c.load_level == LOAD_NEAR:
                advice = "余量紧张" if c.spare else "已满，不可再加"
            else:
                advice = f"可再加 {c.spare} 台"
            self.port_table.setItem(r, 0, self._item(c.load_level, color, bold=True, center=True, bg=bg))
            self.port_table.setItem(r, 1, self._item(c.gateway_name))
            self.port_table.setItem(r, 2, self._item(c.channel, center=True))
            self.port_table.setItem(r, 3, self._item(str(c.total), color if c.load_level != LOAD_NORMAL else None,
                                                    bold=c.load_level != LOAD_NORMAL, center=True))
            self.port_table.setItem(r, 4, self._item(str(c.limit), theme.MUTED, center=True))
            self.port_table.setItem(r, 5, self._item(f"{c.load_ratio}%", color, bold=True, center=True))
            self.port_table.setItem(r, 6, self._item(str(c.modbus), theme.MUTED, center=True))
            self.port_table.setItem(r, 7, self._item(str(c.cjt), theme.MUTED, center=True))
            left = c.spare
            self.port_table.setItem(r, 8, self._item(f"+{left}" if left > 0 else str(left),
                                                    theme.PRIMARY if left > 0 else theme.DANGER,
                                                    center=True))
            self.port_table.setItem(r, 9, self._item(advice, theme.MUTED if c.load_level == LOAD_NORMAL else color))
            self.port_table.setRowHeight(r, 30)
        self._filter_ports()

    def _filter_ports(self) -> None:
        if not hasattr(self, "_port_rows"):
            return
        mode = self.port_filter.currentIndex()
        q = self.port_search.text().strip().lower()
        for r, c in enumerate(self._port_rows):
            ok_level = (mode == 0
                        or (mode == 1 and c.load_level == LOAD_OVER)
                        or (mode == 2 and c.load_level == LOAD_NEAR)
                        or (mode == 3 and c.load_level == LOAD_NORMAL))
            ok_text = (not q) or q in c.gateway_name.lower() or q in c.channel.lower()
            self.port_table.setRowHidden(r, not (ok_level and ok_text))

    def _open_port_channel(self, item: QTableWidgetItem) -> None:
        r = item.row()
        if not hasattr(self, "_port_rows") or r >= len(self._port_rows):
            return
        ch = self._port_rows[r]
        ChannelDevicesDialog(ch, ch.devices, self).exec()

    # --------------------------------------------------------- 页面：设备明细
    def _page_devices(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.dev_search = QLineEdit()
        self.dev_search.setPlaceholderText("搜索设备名称 / ID / 网关 / 通道…")
        self.dev_search.setFixedWidth(280)
        self.dev_search.textChanged.connect(self._filter_devices)
        self.dev_system = QComboBox()
        self.dev_system.addItems(["全部系统", "配电系统", "给水系统"])
        self.dev_system.setFixedWidth(120)
        self.dev_system.currentIndexChanged.connect(self._filter_devices)
        self.dev_count = QLabel("")
        self.dev_count.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        bar.addWidget(self.dev_search)
        bar.addWidget(self.dev_system)
        bar.addStretch()
        bar.addWidget(self.dev_count)
        lay.addLayout(bar)

        self.dev_table = self._make_table(
            ["设备名称", "网关", "通道", "系统", "通信地址", "状态"],
            [300, 210, 88, 88, 110, 62])
        header = self.dev_table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for i in range(1, 6):
            header.setSectionResizeMode(i, QHeaderView.Fixed)
        lay.addWidget(self.dev_table, 1)
        return page

    # ------------------------------------------------------- 页面：接入校验
    def _page_check(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        # ---------------- 左：输入 ----------------
        left = CardFrame()
        left.setFixedWidth(396)
        L = QVBoxLayout(left)
        L.setContentsMargins(18, 16, 18, 16)
        L.setSpacing(8)

        t = QLabel("接入前校验")
        t.setStyleSheet(f"font-size:14px;font-weight:700;color:{theme.TEXT};")
        s = QLabel("在既有设备的通讯线路上加一只水表前，先确认串口能不能接、地址会不会撞。")
        s.setWordWrap(True)
        s.setStyleSheet(f"font-size:11px;color:{theme.MUTED};")
        L.addWidget(t)
        L.addWidget(s)
        L.addSpacing(4)

        L.addWidget(self._step_title("① 目标设备（要接在这台设备的线路上）"))
        self.chk_search = QLineEdit()
        self.chk_search.setPlaceholderText("输入设备名称或编号，如 永民手作")
        self.chk_search.textChanged.connect(self._search_targets)
        L.addWidget(self.chk_search)

        self.chk_list = QListWidget()
        self.chk_list.setFixedHeight(128)
        self.chk_list.setWordWrap(False)
        self.chk_list.setTextElideMode(Qt.ElideRight)
        self.chk_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chk_list.currentItemChanged.connect(self._on_target_selected)
        self.chk_list.itemDoubleClicked.connect(lambda _: self.chk_number.setFocus())
        L.addWidget(self.chk_list)

        self.chk_target_info = QLabel("尚未选择目标设备")
        self.chk_target_info.setWordWrap(True)
        self.chk_target_info.setStyleSheet(
            f"background:{theme.PRIMARY_SOFT};color:{theme.PRIMARY_DARK};"
            f"border-radius:8px;padding:8px 10px;font-size:11px;")
        L.addWidget(self.chk_target_info)

        L.addSpacing(4)
        L.addWidget(self._step_title("② 新水表协议"))
        self.chk_proto = QComboBox()
        self.chk_proto.addItems(["Modbus", "CJT188"])
        self.chk_proto.currentIndexChanged.connect(self._update_number_hint)
        L.addWidget(self.chk_proto)

        L.addWidget(self._step_title("③ 新水表表号"))
        self.chk_number = QLineEdit()
        self.chk_number.setPlaceholderText("填写水表号，如 2308026004C")
        self.chk_number.textChanged.connect(self._update_number_hint)
        self.chk_number.returnPressed.connect(self._do_check)
        L.addWidget(self.chk_number)

        self.chk_number_hint = QLabel("Modbus 取末两位按 16 进制换算地址；CJT188 取末 8 位作表地址")
        self.chk_number_hint.setWordWrap(True)
        self.chk_number_hint.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        L.addWidget(self.chk_number_hint)

        L.addStretch()

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.chk_clear = QPushButton("清空")
        self.chk_clear.setObjectName("Ghost")
        self.chk_clear.clicked.connect(self._clear_check)
        self.chk_run = QPushButton("开始校验")
        self.chk_run.setObjectName("Primary")
        self.chk_run.clicked.connect(self._do_check)
        btns.addWidget(self.chk_clear)
        btns.addWidget(self.chk_run, 1)
        L.addLayout(btns)
        lay.addWidget(left)

        # ---------------- 右：结论 ----------------
        right = CardFrame()
        R = QVBoxLayout(right)
        R.setContentsMargins(18, 16, 18, 16)
        R.setSpacing(10)

        self.chk_result = QFrame()
        self.chk_result.setObjectName("Verdict")
        v = QVBoxLayout(self.chk_result)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(2)
        self.chk_verdict = QLabel("等待校验")
        self.chk_summary = QLabel("在左侧选中目标设备、填写新表信息后，点「开始校验」。")
        self.chk_summary.setWordWrap(True)
        v.addWidget(self.chk_verdict)
        v.addWidget(self.chk_summary)
        R.addWidget(self.chk_result)

        self.chk_meta = QLabel("")
        self.chk_meta.setWordWrap(True)
        self.chk_meta.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        R.addWidget(self.chk_meta)

        self.chk_scroll = QScrollArea()
        self.chk_scroll.setWidgetResizable(True)
        self.chk_scroll.setFrameShape(QFrame.NoFrame)
        self.chk_scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        holder = QWidget()
        holder.setStyleSheet("background:transparent;")
        self.chk_items_lay = QVBoxLayout(holder)
        self.chk_items_lay.setContentsMargins(0, 0, 0, 0)
        self.chk_items_lay.setSpacing(0)
        self.chk_items_lay.addStretch()
        self.chk_scroll.setWidget(holder)
        R.addWidget(self.chk_scroll, 1)

        lay.addWidget(right, 1)
        self._render_check(None)
        return page

    @staticmethod
    def _step_title(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setStyleSheet(f"font-size:11px;font-weight:700;color:{theme.MUTED};")
        return lab

    # ------------------------------------------------------- 接入校验：交互
    def _search_targets(self, text: str) -> None:
        self.chk_list.clear()
        q = (text or "").strip().lower()
        if not self.result or not q:
            return
        hits = [d for d in self.result.devices
                if q in d.name.lower() or q in d.device_id.lower()
                or q in d.gateway_name.lower() or q in d.channel.lower()]
        hits.sort(key=lambda d: (0 if q in d.name.lower() else 1, d.name))
        for d in hits[:60]:
            it = QListWidgetItem(f"{d.name}　—　{d.channel} · {d.system_name or '—'}")
            it.setData(Qt.UserRole, d)
            it.setToolTip(f"{d.name}\n网关：{d.gateway_name}\n串口：{d.channel}\n"
                          f"系统：{d.system_name or '—'}\n协议：{d.protocol or '—'}\n"
                          f"表号：{d.number or '—'}")
            self.chk_list.addItem(it)

    def _on_target_selected(self, cur, prev=None) -> None:
        self._target = cur.data(Qt.UserRole) if cur else None
        d = self._target
        if d is None:
            self.chk_target_info.setText("尚未选择目标设备")
            return
        if self.result:
            same = [x for x in self.result.devices
                    if x.gateway_id == d.gateway_id and x.channel == d.channel]
            water = sum(1 for x in same if x.is_water)
            self.chk_target_info.setText(
                f"网关：{d.gateway_name}\n串口：{d.channel}　·　该串口共 {len(same)} 台"
                f"（给水 {water} / 配电 {len(same) - water}）")
        if d.protocol in ("Modbus", "CJT188"):
            self.chk_proto.setCurrentText(d.protocol)
        self._render_check(None)

    def _update_number_hint(self) -> None:
        txt = self.chk_number.text().strip()
        proto = self.chk_proto.currentText()
        self._render_check(None)
        if not txt:
            self.chk_number_hint.setText(
                "Modbus 取末两位按 16 进制换算地址；CJT188 取末 8 位作表地址")
            self.chk_number_hint.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
            return
        cand = parse_candidate(proto, txt)
        if cand.error:
            self.chk_number_hint.setText(cand.error)
            self.chk_number_hint.setStyleSheet(f"color:{theme.DANGER};font-size:11px;")
        else:
            label = "从站地址" if proto == "Modbus" else "表地址"
            self.chk_number_hint.setText(f"→ {label} {cand.address_text}")
            self.chk_number_hint.setStyleSheet(
                f"color:{theme.PRIMARY_DARK};font-size:11px;font-weight:700;")

    def _clear_check(self) -> None:
        self.chk_search.clear()
        self.chk_list.clear()
        self.chk_number.clear()
        self._target = None
        self.chk_target_info.setText("尚未选择目标设备")
        self._update_number_hint()
        self._render_check(None)

    def _do_check(self) -> None:
        if not self.result:
            QMessageBox.information(self, "提示", "还没有数据，请先点右上角「同步数据」。")
            return
        if getattr(self, "_target", None) is None:
            QMessageBox.information(self, "提示", "请先在左侧搜索并选中目标设备。")
            return
        number = self.chk_number.text().strip()
        if not number:
            QMessageBox.information(self, "提示", "请填写新水表的水表号。")
            return
        chk = check_access(self.result, self._target, self.chk_proto.currentText(), number)
        self._render_check(chk)

    def _render_check(self, chk: AccessCheck | None) -> None:
        palette = {
            VERDICT_OK: (theme.PRIMARY_DARK, theme.PRIMARY_SOFT, "#CDE8DA"),
            VERDICT_WARN: ("#B06A12", "#FDF1E0", "#F0D9B5"),
            VERDICT_BLOCK: (theme.DANGER, "#FBEAE8", "#F3CFCB"),
        }
        if chk is None:
            fg, bg, bd = theme.MUTED, "#F1F5F3", theme.BORDER
            verdict, summary = "等待校验", "在左侧选中目标设备、填写新表信息后，点「开始校验」。"
        else:
            fg, bg, bd = palette.get(chk.verdict, (theme.MUTED, "#F1F5F3", theme.BORDER))
            verdict, summary = chk.verdict, chk.summary

        self.chk_result.setStyleSheet(
            f"QFrame#Verdict{{background:{bg};border:1px solid {bd};border-radius:10px;}}")
        self.chk_verdict.setText(verdict)
        self.chk_verdict.setStyleSheet(f"color:{fg};font-size:22px;font-weight:700;")
        self.chk_summary.setText(summary)
        self.chk_summary.setStyleSheet(f"color:{fg};font-size:12px;")

        if chk is None:
            self.chk_meta.setText("")
        else:
            cand = chk.candidate
            self.chk_meta.setText(
                f"目标串口：{chk.gateway_name} · {chk.channel}　→　新表 "
                f"{cand.protocol} {cand.number}　＝　地址 {cand.address_text or '未算出'}")

        # 清空旧检查项（保留末尾 stretch）；先 setParent(None) 立即移出显示，避免残影
        while self.chk_items_lay.count() > 1:
            item = self.chk_items_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        if chk is None:
            return

        for i in chk.items:
            self._add_check_row(i.level, i.title, i.detail)
        if chk.conflicts:
            names = "、".join(
                f"{d.name}（表号 {d.number or '—'} / 地址 {d.comm_address or '—'}）"
                for d in chk.conflicts)
            self._add_check_row("info", "占用该地址的既有水表", names)
        if chk.suggestions:
            self._add_check_row(
                "info", "可用的替代地址",
                "该串口下尚未占用的 Modbus 地址：" +
                " / ".join(str(a) for a in chk.suggestions) +
                "（换地址后需同步修改表内拨码或参数）")

    def _add_check_row(self, level: str, title: str, detail: str) -> None:
        row = CheckItemRow(level, title, detail)
        self.chk_items_lay.insertWidget(self.chk_items_lay.count() - 1, row)

    # ------------------------------------------------------------------ 工具
    def _make_table(self, headers: list[str], widths: list[int]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.setWordWrap(False)
        header = table.horizontalHeader()
        header.setHighlightSections(False)
        header.setStretchLastSection(True)
        for i, title in enumerate(headers):
            item = table.horizontalHeaderItem(i)
            if item is not None and len(title) <= 4 and i > 0:
                item.setTextAlignment(Qt.AlignCenter)
        for i, w in enumerate(widths):
            table.setColumnWidth(i, w)
            header.setSectionResizeMode(i, QHeaderView.Interactive)
        return table

    @staticmethod
    def _item(text, color: str | None = None, bold: bool = False,
              center: bool = False, bg: str | None = None) -> QTableWidgetItem:
        it = QTableWidgetItem(str(text))
        if color:
            it.setForeground(QColor(color))
        if bold:
            f = QFont(theme.FONT, 9)
            f.setBold(True)
            it.setFont(f)
        if bg:
            it.setBackground(QColor(bg))
        if center:
            it.setTextAlignment(Qt.AlignCenter)
        return it

    def switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        btn = self.nav_group.button(index)
        if btn:
            btn.setChecked(True)
        titles = ["概览", "网关通道分析", "水表防冲突检测", "串口负载分析", "水表接入校验", "设备明细"]
        self.title_label.setText(titles[index])

    # ------------------------------------------------------------------ 同步
    def start_sync(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        self.sync_btn.setEnabled(False)
        self.sync_btn.setText("同步中…")
        self.export_btn.setEnabled(False)
        self.progress_box.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.progress_label.setText("正在连接平台…")

        conf = cfg.load_config()
        self.worker = SyncWorker(self.api, workers=int(conf.get("detail_workers", 16)))
        self.worker.progress.connect(self.on_progress)
        self.worker.done.connect(self.on_synced)
        self.worker.failed.connect(self.on_sync_failed)
        self.worker.start()

    def on_progress(self, stage: str, done: int, total: int) -> None:
        if total > 1:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(done)
            self.progress_label.setText(f"{stage} {done}/{total}")
        else:
            self.progress_bar.setRange(0, 0)
            self.progress_label.setText(stage)

    def on_synced(self, snap: Snapshot) -> None:
        self._reset_sync_ui()
        self.apply_snapshot(snap, from_cache=False)
        self._save_cache(snap)
        self.status.showMessage(f"同步完成 · {snap.saved_at}")

    @staticmethod
    def _save_cache(snap: Snapshot) -> None:
        """落盘缓存，供下次启动秒开、断网时可看历史数据。"""
        try:
            cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = cfg.CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(snap.to_json(), ensure_ascii=False), encoding="utf-8")
            tmp.replace(cfg.CACHE_FILE)
        except Exception:
            pass

    def on_sync_failed(self, message: str) -> None:
        self._reset_sync_ui()
        if "登录" in message or "token" in message.lower():
            ret = QMessageBox.question(self, "登录状态失效", "登录已过期，是否重新登录？",
                                       QMessageBox.Yes | QMessageBox.No)
            if ret == QMessageBox.Yes and self.relogin():
                self.start_sync()
            return
        QMessageBox.warning(self, "同步失败", message)
        self.status.showMessage("同步失败")

    def _reset_sync_ui(self) -> None:
        self.sync_btn.setEnabled(True)
        self.sync_btn.setText("同步数据")
        self.progress_box.setVisible(False)
        self.export_btn.setEnabled(self.result is not None)

    def relogin(self) -> bool:
        dlg = LoginDialog(self.api, self)
        if dlg.exec() == QDialog.Accepted:
            dlg.save_credentials()
            self.user_name = dlg.username
            self.refresh_account()
            return True
        return False

    def refresh_account(self) -> None:
        """侧边栏账号显示。"""
        name = self.user_name
        if not name and self.api.token:
            name = self.api.token[:8] + "…"
        self.side_user.setText(f"账号：{name}" if name else "未登录")

    def on_switch_account(self) -> None:
        """手动登录 / 切换账号：登录成功后重新同步数据。"""
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "正在同步", "请等当前同步完成后再切换账号。")
            return
        ret = QMessageBox.question(
            self, "登录平台",
            "将使用雷优物联网平台（app.leotechnology.cn）的账号登录。\n"
            "登录成功后会重新拉取一次全量数据，是否继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if ret != QMessageBox.Yes:
            return
        if self.relogin():
            self.status.showMessage("登录成功，开始同步…")
            self.start_sync()

    # ------------------------------------------------------------------ 刷新
    def apply_snapshot(self, snap: Snapshot, from_cache: bool = False) -> None:
        self.snapshot = snap
        self._from_cache = from_cache
        conf = cfg.load_config()
        res = analyze(snap,
                      channel_limit=int(conf.get("channel_limit", 32)),
                      warn_ratio=float(conf.get("channel_warn_ratio", 0.8)))
        self.result = res
        self.export_btn.setEnabled(True)
        self.sub_label.setText(
            f"数据时间 {res.saved_at or '—'}　·　{res.total_devices} 台设备 / "
            f"{len(res.gateways)} 个网关 / {len(res.channels)} 个通道"
        )
        self._update_side_info()
        self.refresh_account()
        self._refresh_overview(res)
        self._refresh_tree(res)
        self._refresh_water(res)
        self._refresh_ports(res)
        self._refresh_devices(res)
        # 数据变了，接入校验的目标与结论都要重来
        self.chk_search.clear()
        self.chk_list.clear()
        self._target = None
        self.chk_target_info.setText("尚未选择目标设备")
        self._render_check(None)

    def _update_side_info(self) -> None:
        res = self.result
        if res is None:
            return
        self.side_info.setText(
            f"数据时间：{res.saved_at or '—'}\n"
            f"来源：{'本地缓存' if self._from_cache else '实时同步'}\n"
            f"串口上限：{res.channel_limit} 台/串口"
        )

    def _refresh_overview(self, res: AnalysisResult) -> None:
        self.card_total.set_value(res.total_devices, f"配电 {res.power_devices} · 给水 {res.water_devices}")
        self.card_online.set_value(f"{res.online_rate}%", f"在线 {res.online_devices} 台")
        self.card_gateway.set_value(len(res.gateways), f"平均每网关 {res.total_devices / max(1, len(res.gateways)):.1f} 台")
        self.card_channel.set_value(len(res.channels),
                                    f"超限 {len(res.overloaded_channels())} 个 · 接近 {len(res.near_limit_channels())} 个")
        self.card_water.set_value(res.water_devices, f"Modbus {res.modbus_count} · CJT188 {res.cjt_count}")
        conflicts = res.conflicted_count()
        self.card_conflict.set_value(conflicts, f"风险 {res.risky_count()} 项")

        self.bar_gateway.set_data([(g.name, g.total, "") for g in res.gateways[:10]])
        self.bar_channel.set_data(
            [(f"{c.gateway_name.split('_')[-1]}/{c.channel}", c.total, "") for c in res.top_channels(5)],
            color=theme.INFO)
        self.seg_system.set_segments([("配电系统", res.power_devices, theme.PRIMARY),
                                      ("给水系统", res.water_devices, "#3F9C8F")])
        self.seg_protocol.set_segments([("Modbus", res.modbus_count, "#4E9E7B"),
                                        ("CJT188", res.cjt_count, "#8CC9A9")])

        todo = res.port_alerts() + [c for c in res.conflicts if c.level in (SEV_CONFLICT, SEV_RISK)]
        todo = todo[:3]
        self.todo_table.setRowCount(len(todo))
        for r, c in enumerate(todo):
            color, bg = (theme.DANGER, "#FBEAE8") if c.level == SEV_CONFLICT else ("#B5761A", "#FDF1E0")
            self.todo_table.setItem(r, 0, self._item(c.level, color, bold=True, center=True, bg=bg))
            self.todo_table.setItem(r, 1, self._item(c.kind))
            self.todo_table.setItem(r, 2, self._item(c.gateway_name))
            self.todo_table.setItem(r, 3, self._item(c.channel))
            self.todo_table.setItem(r, 4, self._item(c.devices))
        over = len(res.overloaded_channels())
        parts = [f"水表冲突 {res.conflicted_count()} 项", f"风险 {res.risky_count()} 项"]
        if over:
            parts.append(f"串口超限 {over} 个")
        self.overview_hint.setText("　·　".join(parts) if todo else "暂无待处理事项")

    def _refresh_tree(self, res: AnalysisResult) -> None:
        self.tree.clear()
        self._tree_data: dict[tuple[str, str], object] = {}
        by_gateway: dict[str, list] = {}
        for ch in res.channels:
            by_gateway.setdefault(ch.gateway_id, []).append(ch)

        gw_index = {g.gateway_id: g for g in res.gateways}
        for gw in res.gateways:
            name_text = gw.name if gw.online else f"{gw.name}　⚠ 网关离线"
            gw_chs = by_gateway.get(gw.gateway_id, [])
            gw_over = sum(1 for c in gw_chs if c.total > c.limit)
            load_text = f"{gw_over} 超限" if gw_over else "正常"
            top = QTreeWidgetItem([name_text, str(gw.total), str(gw.power), str(gw.water),
                                   load_text, f"{gw.online_rate}%"])
            f = QFont(theme.FONT, 9)
            f.setBold(True)
            top.setFont(0, f)
            status = "在线" if gw.online else "离线"
            top.setForeground(0, QColor(theme.WARN if not gw.online else theme.TEXT))
            if gw_over:
                top.setForeground(4, QColor(theme.DANGER))
            if gw.online_rate < 100:
                top.setForeground(5, QColor(theme.WARN))
            top.setToolTip(0, f"{gw.name}\n网关ID：{gw.gateway_id}\n型号：{gw.gtype or '—'}\n状态：{status}"
                              f"\n设备 {gw.total} 台 · 通道 {gw.channel_count} 个")
            for i in (1, 2, 3, 4, 5):
                top.setTextAlignment(i, Qt.AlignCenter)
            top.setData(0, Qt.UserRole, ("gateway", gw.gateway_id, ""))
            self.tree.addTopLevelItem(top)

            for ch in sorted(gw_chs, key=lambda x: x.channel):
                child = QTreeWidgetItem([f"    {ch.channel}", str(ch.total), str(ch.power),
                                         str(ch.water), f"{ch.total}/{ch.limit}", f"{ch.online_rate}%"])
                for i in (1, 2, 3, 4, 5):
                    child.setTextAlignment(i, Qt.AlignCenter)
                child.setForeground(0, QColor(theme.MUTED))
                if ch.load_level == LOAD_OVER:
                    child.setForeground(4, QColor(theme.DANGER))
                    f2 = QFont(theme.FONT, 9)
                    f2.setBold(True)
                    child.setFont(4, f2)
                elif ch.load_level == LOAD_NEAR:
                    child.setForeground(4, QColor(theme.WARN))
                if ch.offline:
                    child.setForeground(5, QColor(theme.WARN))
                child.setToolTip(0, f"{ch.gateway_name} · {ch.channel}\n设备 {ch.total} 台"
                                    f"（配电 {ch.power} / 给水 {ch.water}）\n在线 {ch.online} · 离线 {ch.offline}"
                                    f"\n负载 {ch.total}/{ch.limit}（{ch.load_ratio}%，{ch.load_level}）")
                child.setData(0, Qt.UserRole, ("channel", gw.gateway_id, ch.channel))
                self._tree_data[(gw.gateway_id, ch.channel)] = ch
                top.addChild(child)

        self.tree.expandAll()

    def _open_channel(self, item: QTreeWidgetItem, column: int) -> None:
        data = item.data(0, Qt.UserRole)
        if not data or data[0] != "channel":
            return
        ch = self._tree_data.get((data[1], data[2]))
        if ch:
            ChannelDevicesDialog(ch, ch.devices, self).exec()

    def _filter_tree(self, text: str) -> None:
        text = text.strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            top_match = text in top.text(0).lower()
            child_hit = False
            for j in range(top.childCount()):
                child = top.child(j)
                match = not text or text in child.text(0).lower()
                child.setHidden(bool(text) and not match)
                child_hit = child_hit or match
            top.setHidden(bool(text) and not (top_match or child_hit))
            if text and (top_match or child_hit):
                top.setExpanded(True)

    def _refresh_water(self, res: AnalysisResult) -> None:
        self.chip_conflict.set_value(res.conflicted_count(), "同串口 Modbus 地址重复")
        self.chip_risk.set_value(res.risky_count(), "表号缺失 / 换算不一致")
        self.chip_info.set_value(sum(1 for c in res.conflicts if c.level == SEV_INFO), "同口混挂协议")
        self.chip_checked.set_value(res.water_devices, f"Modbus {res.modbus_count} · CJT188 {res.cjt_count}")

        self.conflicts = res.conflicts
        self.water_table.setRowCount(len(res.conflicts))
        for r, c in enumerate(res.conflicts):
            color, bg = (theme.DANGER, "#FBEAE8") if c.level == SEV_CONFLICT else \
                ("#B5761A", "#FDF1E0") if c.level == SEV_RISK else (theme.MUTED, "#F2F6F4")
            self.water_table.setItem(r, 0, self._item(c.level, color, bold=True, center=True, bg=bg))
            self.water_table.setItem(r, 1, self._item(c.kind))
            self.water_table.setItem(r, 2, self._item(c.gateway_name))
            self.water_table.setItem(r, 3, self._item(c.channel, center=True))
            self.water_table.setItem(r, 4, self._item(c.address, center=True))
            dev_item = self._item(c.devices)
            dev_item.setToolTip(c.devices)
            self.water_table.setItem(r, 5, dev_item)
            self.water_table.setRowHeight(r, 30)
        self._filter_water()

        if self.water_table.rowCount() and self.water_table.rowCount() > 0:
            self.water_table.selectRow(0)
        self._show_conflict_detail()

    def _show_conflict_detail(self) -> None:
        conflicts = getattr(self, "conflicts", [])
        row = self.water_table.currentRow()
        if row < 0 or row >= len(conflicts):
            self.water_detail.setText("选中上方任一行，查看该条问题的完整说明")
            self.water_detail.setStyleSheet(
                f"background:{theme.CARD};border:1px solid {theme.BORDER};border-radius:10px;"
                f"padding:10px 14px;color:{theme.MUTED};font-size:12px;"
            )
            return
        c = conflicts[row]
        accent = theme.DANGER if c.level == SEV_CONFLICT else "#B5761A" if c.level == SEV_RISK else theme.MUTED
        self.water_detail.setText(
            f"<span style='color:{accent};font-weight:700;'>[{c.level}] {c.kind}</span>"
            f"<span style='color:{theme.MUTED};'>　{c.gateway_name} · {c.channel} · 地址 {c.address}</span><br>"
            f"<span style='color:{theme.TEXT};'>{c.detail}</span>"
        )
        self.water_detail.setStyleSheet(
            f"background:{theme.CARD};border:1px solid {theme.BORDER};border-left:3px solid {accent};"
            f"border-radius:10px;padding:10px 14px;font-size:12px;"
        )

    def _filter_water(self) -> None:
        level_map = {1: SEV_CONFLICT, 2: SEV_RISK, 3: SEV_INFO}
        want = level_map.get(self.water_filter.currentIndex())
        text = self.water_search.text().strip().lower()
        for r in range(self.water_table.rowCount()):
            level_item = self.water_table.item(r, 0)
            level = level_item.text() if level_item else ""
            ok_level = not want or level == want
            if text:
                row_text = " ".join(self.water_table.item(r, c).text() if self.water_table.item(r, c) else ""
                                    for c in range(self.water_table.columnCount())).lower()
                ok_level = ok_level and text in row_text
            self.water_table.setRowHidden(r, not ok_level)

    def _refresh_devices(self, res: AnalysisResult) -> None:
        self.devices = res.devices
        self.dev_table.setRowCount(len(res.devices))
        for r, d in enumerate(res.devices):
            name_item = self._item(d.name)
            name_item.setToolTip(f"设备ID：{d.device_id}\n产品型号：{d.product}\n"
                                 f"安装位置：{d.location or '—'}")
            self.dev_table.setItem(r, 0, name_item)
            self.dev_table.setItem(r, 1, self._item(d.gateway_name))
            self.dev_table.setItem(r, 2, self._item(d.channel, center=True))
            self.dev_table.setItem(r, 3, self._item(d.system_name, center=True))
            self.dev_table.setItem(r, 4, self._item(d.comm_address, center=True))
            self.dev_table.setItem(r, 5, self._item("在线" if d.online else "离线",
                                                    theme.PRIMARY if d.online else theme.DANGER, center=True))
        self.dev_count.setText(f"共 {len(res.devices)} 台")
        self._filter_devices()

    def _filter_devices(self) -> None:
        text = self.dev_search.text().strip().lower()
        sys_idx = self.dev_system.currentIndex()
        shown = 0
        for r in range(self.dev_table.rowCount()):
            d = self.devices[r]
            ok_text = True
            if text:
                hay = " ".join([d.name, d.device_id, d.gateway_name, d.channel, d.product,
                                d.comm_address]).lower()
                ok_text = text in hay
            ok_sys = sys_idx == 0 or (sys_idx == 1 and d.system == 1) or (sys_idx == 2 and d.system == 2)
            hide = not (ok_text and ok_sys)
            self.dev_table.setRowHidden(r, hide)
            shown += 0 if hide else 1
        self.dev_count.setText(f"显示 {shown} / {len(self.devices)} 台")

    # ------------------------------------------------------------------ 导出
    def on_export(self) -> None:
        if not self.result:
            return
        default = f"设备通道分析_{time.strftime('%Y%m%d_%H%M')}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "导出 Excel", str(Path.home() / "Desktop" / default),
                                              "Excel 文件 (*.xlsx)")
        if not path:
            return
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            export_excel(self.result, path)
            QApplication.restoreOverrideCursor()
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self.status.showMessage(f"已导出：{path}")
        ret = QMessageBox.question(self, "导出完成", f"已保存到：\n{path}\n\n是否打开所在文件夹？",
                                   QMessageBox.Yes | QMessageBox.No)
        if ret == QMessageBox.Yes:
            import subprocess
            subprocess.Popen(["explorer", "/select,", str(Path(path))])
