"""通用界面组件：统计卡片、条形分布、比例条。"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import theme


class StatCard(QFrame):
    """顶部指标卡：标题 + 大数字 + 说明。"""

    def __init__(self, title: str, accent: str = theme.PRIMARY, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumHeight(84)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(1)

        head = QHBoxLayout()
        head.setSpacing(6)
        dot = QLabel("●")
        dot.setStyleSheet(f"color:{accent}; font-size:11px;")
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet(f"color:{theme.MUTED}; font-size:12px;")
        head.addWidget(dot)
        head.addWidget(self.title_label)
        head.addStretch()

        self.value_label = QLabel("—")
        self.value_label.setStyleSheet(f"color:{accent}; font-size:24px; font-weight:700;")
        self.hint_label = QLabel("")
        self.hint_label.setStyleSheet(f"color:{theme.MUTED}; font-size:11px;")

        lay.addLayout(head)
        lay.addWidget(self.value_label)
        lay.addWidget(self.hint_label)

    def set_value(self, value, hint: str = "") -> None:
        self.value_label.setText(str(value))
        self.hint_label.setText(hint)


class BarList(QWidget):
    """横向条形分布图（自绘，无第三方依赖）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: list[tuple[str, int, str]] = []
        self._color = theme.PRIMARY
        self._row_h = 34
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(110)

    def set_data(self, data: list[tuple[str, int, str]], color: str = theme.PRIMARY) -> None:
        self._data = data
        self._color = color
        self.update()

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self._data:
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, "暂无数据")
            return

        w = self.width()
        label_w = min(172, max(90, int(w * 0.36)))
        count_w = 52
        bar_x = label_w + 10
        bar_w = max(40, w - bar_x - count_w - 8)
        max_v = max(v for _, v, _ in self._data) or 1

        n = len(self._data)
        row_h = max(19.0, min(34.0, (self.height() - 4) / n))

        f_label = QFont(theme.FONT, 9)
        f_num = QFont(theme.FONT, 9)
        f_num.setBold(True)

        for i, (label, value, sub) in enumerate(self._data):
            y = i * row_h + 2
            cy = y + (row_h - 9) / 2

            p.setFont(f_label)
            p.setPen(QColor(theme.TEXT))
            fm = QFontMetrics(f_label)
            text = fm.elidedText(label, Qt.ElideMiddle, label_w)
            p.drawText(QRectF(0, y, label_w, row_h), Qt.AlignLeft | Qt.AlignVCenter, text)

            track = QRectF(bar_x, cy, bar_w, 9)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#EEF5F1"))
            p.drawRoundedRect(track, 4.5, 4.5)

            fill_w = max(4.0, bar_w * value / max_v)
            grad = QLinearGradient(bar_x, 0, bar_x + fill_w, 0)
            grad.setColorAt(0, QColor(self._color))
            grad.setColorAt(1, QColor("#5BBE8E") if self._color == theme.PRIMARY else "#8FC3E0")
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(bar_x, cy, fill_w, 9), 4.5, 4.5)

            p.setFont(f_num)
            p.setPen(QColor(theme.PRIMARY_DARK if self._color == theme.PRIMARY else "#3C6E93"))
            p.drawText(QRectF(bar_x + bar_w + 4, y, count_w, row_h),
                       Qt.AlignRight | Qt.AlignVCenter, f"{value}")
        p.end()


class SegmentedBar(QWidget):
    """比例条：用于展示系统/协议构成。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._segments: list[tuple[str, int, str]] = []
        self.setFixedHeight(46)

    def set_segments(self, segments: list[tuple[str, int, str]]) -> None:
        self._segments = [s for s in segments if s[1] > 0]
        self.update()

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        total = sum(v for _, v, _ in self._segments) or 1
        w = self.width()
        x = 0.0
        h = 12.0
        p.setPen(Qt.NoPen)
        for label, value, color in self._segments:
            seg_w = w * value / total
            rect = QRectF(x, 2, max(2.0, seg_w - 2), h)
            p.setBrush(QColor(color))
            p.drawRoundedRect(rect, 5, 5)
            x += seg_w

        # 图例按等分排布，避免短分段文字被裁
        n = max(1, len(self._segments))
        item_w = w / n
        font = QFont(theme.FONT, 9)
        p.setFont(font)
        fm = QFontMetrics(font)
        for i, (label, value, color) in enumerate(self._segments):
            lx = i * item_w
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(QRectF(lx, 22, 7, 7))
            p.setPen(QColor(theme.MUTED))
            txt = f"{label} {value}（{value / total * 100:.0f}%）"
            txt = fm.elidedText(txt, Qt.ElideRight, int(item_w - 16))
            p.drawText(QRectF(lx + 12, 18, item_w - 14, 16), Qt.AlignLeft | Qt.AlignVCenter, txt)
        p.end()


class SectionTitle(QWidget):
    def __init__(self, title: str, sub: str = "", parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 0, 2, 4)
        lay.setSpacing(1)
        t = QLabel(title)
        t.setStyleSheet(f"font-size:14px; font-weight:700; color:{theme.TEXT};")
        lay.addWidget(t)
        if sub:
            s = QLabel(sub)
            s.setStyleSheet(f"font-size:11px; color:{theme.MUTED};")
            lay.addWidget(s)


class CardFrame(QFrame):
    def __init__(self, parent=None, radius: int = 12):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setStyleSheet(
            f"QFrame#Card{{background:{theme.CARD};border:1px solid {theme.BORDER};border-radius:{radius}px;}}"
        )


def hline() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background:{theme.BORDER};border:none;")
    return line


def badge(text: str, color: str, bg: str) -> QLabel:
    lab = QLabel(text)
    lab.setAlignment(Qt.AlignCenter)
    lab.setStyleSheet(
        f"color:{color}; background:{bg}; border-radius:9px; padding:2px 10px; font-size:11px; font-weight:700;"
    )
    return lab


def severity_colors(level: str) -> tuple[str, str]:
    if level == "冲突":
        return theme.DANGER, "#FBEAE8"
    if level == "风险":
        return "#B5761A", "#FDF1E0"
    return theme.MUTED, "#EEF2F0"


def draw_dashed_line(p: QPainter, x1: float, y1: float, x2: float, y2: float) -> None:
    pen = QPen(QColor(theme.BORDER), 1, Qt.DashLine)
    p.setPen(pen)
    p.drawLine(int(x1), int(y1), int(x2), int(y2))


CHECK_STYLES = {
    "ok": ("通过", theme.PRIMARY_DARK, theme.PRIMARY_SOFT, "✓"),
    "info": ("参考", theme.INFO, "#EDF3F8", "i"),
    "warn": ("注意", "#B5761A", "#FDF1E0", "!"),
    "block": ("不可", theme.DANGER, "#FBEAE8", "✕"),
}


class CheckItemRow(QFrame):
    """接入校验的一条检查项：状态徽标 + 标题 + 说明。"""

    def __init__(self, level: str, title: str, detail: str, parent=None):
        super().__init__(parent)
        label, color, bg, mark = CHECK_STYLES.get(level, CHECK_STYLES["info"])
        self.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 5, 0, 5)
        lay.setSpacing(10)

        tag = QLabel(f"{mark} {label}")
        tag.setAlignment(Qt.AlignCenter)
        tag.setFixedWidth(52)
        tag.setStyleSheet(
            f"color:{color};background:{bg};border-radius:7px;"
            f"font-size:11px;font-weight:700;padding:3px 0;"
        )
        lay.addWidget(tag, 0, Qt.AlignTop)

        body = QVBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(1)
        t = QLabel(title)
        t.setStyleSheet(f"color:{theme.TEXT};font-size:12px;font-weight:700;")
        d = QLabel(detail)
        d.setWordWrap(True)
        d.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        body.addWidget(t)
        body.addWidget(d)
        lay.addLayout(body, 1)
