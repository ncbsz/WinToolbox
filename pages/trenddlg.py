# -*- coding: utf-8 -*-
"""历史趋势窗口（H5）：把 `WinToolbox_Data\\state\\trend.jsonl` 的采样画成折线。

从概览页「维护 · 历史趋势」行打开；只读，不写任何东西。
"""

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel,
                               QSizePolicy, QVBoxLayout, QWidget)

import server as S
import theme as T
from ui_base import _center_dialog
from ui_kit import btn

_METRICS = (
    ("cpu", "CPU 使用率", "ACCENT_CPU"),
    ("mem", "内存占用", "ACCENT_MEM"),
    ("disk", "系统盘占用", "ACCENT_DISK"),
)


class _TrendChart(QWidget):
    """单指标折线图（0~100% 纵轴，横轴为时间）。"""

    def __init__(self, title, color, dark, parent=None):
        super().__init__(parent)
        self._title = title
        self._color = QColor(color)
        self._dark = bool(dark)
        self._pts = []          # [(t, v)]
        self._t0 = 0
        self._t1 = 1
        self._stat = None
        self.setMinimumHeight(128)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, pts, t0, t1, stat):
        self._pts = list(pts or [])
        self._t0 = float(t0 or 0)
        self._t1 = float(t1 or (self._t0 + 1))
        if self._t1 <= self._t0:
            self._t1 = self._t0 + 1
        self._stat = stat
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        line = QColor(T.get_color("LINE", self._dark))
        text2 = QColor(T.get_color("TEXT2", self._dark))
        text3 = QColor(T.get_color("TEXT3", self._dark))
        left, top, right, bottom = 40, 30, 12, 20
        pw, ph = max(10, w - left - right), max(10, h - top - bottom)
        p.setPen(QPen(line, 1))
        p.drawRoundedRect(0.5, 0.5, w - 1, h - 1, 8, 8)
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(text2)
        p.drawText(12, 20, self._title)
        st = self._stat or {}
        if st:
            s = "均 %.0f%% · 峰 %.0f%% · 谷 %.0f%%" % (
                st.get("avg", 0), st.get("max", 0), st.get("min", 0))
            fm = p.fontMetrics()
            p.setPen(text3)
            p.drawText(w - 12 - fm.horizontalAdvance(s), 20, s)
        # 网格 + 纵轴刻度
        f2 = QFont(self.font())
        f2.setPixelSize(10)
        p.setFont(f2)
        for pct in (0, 25, 50, 75, 100):
            y = top + ph - ph * pct / 100.0
            p.setPen(QPen(line, 1, Qt.DashLine if pct not in (0, 100) else Qt.SolidLine))
            p.drawLine(left, int(y), left + pw, int(y))
            p.setPen(text3)
            label = "%d%%" % pct
            p.drawText(left - 6 - p.fontMetrics().horizontalAdvance(label),
                       int(y) + 4, label)
        if not self._pts:
            p.setPen(text3)
            p.drawText(left + pw // 2 - 40, top + ph // 2 + 4, "暂无数据")
            return
        # 折线与面积
        path = QPainterPath()
        area = QPainterPath()
        n = len(self._pts)
        for i, (t, v) in enumerate(self._pts):
            x = left + (float(t) - self._t0) / (self._t1 - self._t0) * pw
            y = top + ph - max(0.0, min(100.0, float(v or 0))) * ph / 100.0
            if i == 0:
                path.moveTo(x, y)
                area.moveTo(x, top + ph)
                area.lineTo(x, y)
            else:
                path.lineTo(x, y)
                area.lineTo(x, y)
        area.lineTo(left + (float(self._pts[-1][0]) - self._t0) / (self._t1 - self._t0) * pw,
                    top + ph)
        area.closeSubpath()
        fill = QColor(self._color)
        fill.setAlpha(36)
        p.fillPath(area, fill)
        p.setPen(QPen(self._color, 1.8))
        p.drawPath(path)
        if n == 1:
            p.setBrush(self._color)
            x = left + (float(self._pts[0][0]) - self._t0) / (self._t1 - self._t0) * pw
            y = top + ph - max(0.0, min(100.0, float(self._pts[0][1] or 0))) * ph / 100.0
            p.drawEllipse(int(x) - 2, int(y) - 2, 4, 4)
            p.setBrush(Qt.NoBrush)
        # 横轴时间
        p.setPen(text3)
        fmt = "%H:%M" if (self._t1 - self._t0) <= 2 * 86400 else "%m-%d %H:%M"
        s0 = time.strftime(fmt, time.localtime(self._t0))
        s1 = time.strftime(fmt, time.localtime(self._t1))
        p.drawText(left, h - 6, s0)
        fm = p.fontMetrics()
        p.drawText(left + pw - fm.horizontalAdvance(s1), h - 6, s1)


class TrendDialog(QDialog):
    """历史趋势：近 24 小时 / 近 7 天的 CPU、内存、系统盘占用折线。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SafetyDialog")
        self.setWindowTitle("历史趋势")
        self.setModal(True)
        self.setMinimumWidth(660)
        self.setWindowFlags(Qt.Dialog | Qt.WindowCloseButtonHint)
        dark = False
        try:
            dark = bool(getattr(parent, "win", None) and parent.win.dark)
        except Exception:
            dark = False
        if parent is not None and hasattr(parent, "dark"):
            dark = bool(parent.dark)
        self._dark = dark
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(10)
        head = QHBoxLayout()
        lb = QLabel("每分钟采样一次，只保留最近 14 天。")
        lb.setObjectName("Muted")
        lb.setWordWrap(True)
        head.addWidget(lb, 1)
        self.cb_range = QComboBox()
        self.cb_range.addItems(["近 24 小时", "近 7 天"])
        self.cb_range.currentIndexChanged.connect(lambda *_: self.reload())
        head.addWidget(self.cb_range, 0, Qt.AlignRight)
        v.addLayout(head)
        self.lb_empty = QLabel("暂无采样数据：主程序每运行 1 分钟记录一点，稍后再来看。")
        self.lb_empty.setObjectName("Muted")
        self.lb_empty.setWordWrap(True)
        v.addWidget(self.lb_empty)
        self.charts = {}
        for key, title, accent in _METRICS:
            ch = _TrendChart(title, T.get_color(accent, dark), dark)
            v.addWidget(ch)
            self.charts[key] = ch
        ft = QHBoxLayout()
        ft.addStretch(1)
        b = btn("关闭")
        b.clicked.connect(self.accept)
        ft.addWidget(b)
        v.addLayout(ft)
        self.reload()
        _center_dialog(self)

    def reload(self):
        hours = 24 if self.cb_range.currentIndex() == 0 else 24 * 7
        rows = S.trend_read(hours)
        summ = S.trend_summary(hours) or {}
        if not rows:
            self.lb_empty.setVisible(True)
            for ch in self.charts.values():
                ch.setVisible(False)
            return
        self.lb_empty.setVisible(False)
        t0, t1 = rows[0].get("t") or 0, rows[-1].get("t") or 0
        if t1 <= t0:
            t0 = t1 - 60
        for key, _title, _accent in _METRICS:
            ch = self.charts[key]
            ch.setVisible(True)
            ch.set_data([(r.get("t") or 0, r.get(key) or 0) for r in rows],
                        t0, t1, summ.get(key))
