# -*- coding: utf-8 -*-
"""从 app.py 拆出的「自绘 UI 小件 + 样式助手」。
"""
import os
import i18n
import theme as T
from PySide6.QtCore import (QEasingCurve, QObject, QPointF, QPropertyAnimation, QVariantAnimation, Qt, Signal, QSize, Property, QRect, QRectF)
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient, QPixmap, QFont, QIcon, QFontMetrics, QRegion, QTextDocument)
from PySide6.QtWidgets import (QWidget, QLabel, QHBoxLayout, QVBoxLayout, QFrame, QScrollArea, QApplication, QMainWindow, QProgressBar, QToolTip)

# 应用元信息：与 ui_base.APP_NAME / APP_VER 保持一致。ui_base 会 import 本模块，
# 这里不能再反向 import ui_base（循环依赖），故版本号走零依赖的 version.py。
# ⚠️ 版本号**唯一真源**是 version.py —— 1.5→1.6 那次各模块各自硬编码一份，
#    漏改了这里，导致启动闪屏显示「v1.5」而主界面标题栏显示「v1.6」（QA 复核发现）。
#    现在统一 `from version import APP_VER`，审计 ㊷-b 守住「version.py 是唯一字面量源」。
from version import APP_VER

_APP_NAME = "win系统工具箱"
_APP_VER = APP_VER

def tween_dur(delta, lo=140, hi=260, base=110, k=2.4):
    """数值补间时长 —— **文字与条形共用**，这是"同时到位"的前提。

    ⚠️ 曾经两边各写一套（`120 + delta*3.0` 与 `140 + delta*2.2`），同一时刻算出来
    能差 20~30ms（幅度大时更明显），肉眼就是"数字先停住、进度条还在追"。
    现在只有这一个公式：小变化快落定，大变化略拉长，上限压到 260ms
    （超过 260 就跟不上"每秒刷新一次"的节奏了）。
    """
    return max(lo, min(hi, int(base + abs(delta) * k)))


class NumberTween(QObject):
    """把一个数值平滑过渡到目标（大号指标数字用，避免每秒硬切导致跳动）。"""

    def __init__(self, label, formatter, dur=180, parent=None):
        super().__init__(parent or label)
        self.lb = label
        self.fmt = formatter
        self._cur = None
        self._a = QVariantAnimation(self)
        self._a.setDuration(dur)
        self._a.setEasingCurve(QEasingCurve.OutCubic)   # 出场缓动
        self._a.valueChanged.connect(self._on_tick)

    def to(self, v):
        """平滑过渡到 v（None 直接显示占位符）。
        """
        if v is None:
            self._a.stop()
            self._cur = None
            self.lb.setText("—")
            return
        v = float(v)
        start = self._cur if self._cur is not None else v
        delta = abs(v - start)
        self._a.stop()
        if delta < 0.5:                      # 显示上没有可感知的变化
            self._cur = v
            self.lb.setText(self.fmt(v))
            return
        self._a.setDuration(tween_dur(delta))
        self._a.setStartValue(start)
        self._a.setEndValue(v)
        self._a.start()

    def set_now(self, v):
        """不做动画直接落值（首次进入页面时用，避免从 0 冲上去）。"""
        self._a.stop()
        self._cur = None if v is None else float(v)
        self.lb.setText("—" if v is None else self.fmt(float(v)))

    def _on_tick(self, v):
        self._cur = float(v)
        self.lb.setText(self.fmt(float(v)))

class BarTween(QObject):
    """进度条数值补间：宽度平滑生长，而不是每秒硬跳。
    """

    def __init__(self, bar, dur=180, parent=None):
        super().__init__(parent or bar)
        self.bar = bar
        self._prop = b"pct" if hasattr(bar, "pct") else b"value"
        self._a = QPropertyAnimation(bar, self._prop, self)
        self._a.setDuration(dur)
        self._a.setEasingCurve(QEasingCurve.OutCubic)

    def _cur(self):
        return int(self.bar.pct) if self._prop == b"pct" else int(self.bar.value())

    def to(self, v):
        v = int(max(0, min(100, round(v or 0))))
        cur = self._cur()
        if cur == v:
            return
        self._a.stop()
        # 与文字用同一个时长公式（见 tween_dur 的说明），否则两者永远差半拍
        self._a.setDuration(tween_dur(v - cur))
        self._a.setStartValue(cur)
        self._a.setEndValue(v)
        self._a.start()

class Sparkline(QWidget):
    """迷你折线（网络指标卡）：保存最近 N 个采样点，按窗口内最大值自适应缩放。
    """

    def __init__(self, parent=None, color=None, dark=False, points=52, height=40,
                 accent="ACCENT_NET", zero_base=True):
        super().__init__(parent)
        self._buf = []
        self._cap = int(points)
        self._dark = dark
        self._accent = accent
        self._fixed_color = color
        self._color = color or T.get_color(accent, dark)
        self._zero_base = bool(zero_base)
        self.setMinimumHeight(int(height))
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_dark(self, dark):
        self._dark = bool(dark)
        self._color = self._fixed_color or T.get_color(self._accent, self._dark)
        self.update()

    def push(self, v):
        try:
            v = float(v or 0.0)
        except (TypeError, ValueError):
            v = 0.0
        v = max(0.0, v)
        self._buf.append(v)
        if len(self._buf) > self._cap:
            del self._buf[:len(self._buf) - self._cap]
        self.update()

    def clear(self):
        self._buf = []
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        if w < 8 or h < 8:
            return
        pad = 3
        # 基线（底部一条很淡的参考线，让空图不至于像坏了）
        pen = QPen(QColor(T.get_color("TRACK", self._dark)), 1.0)
        p.setPen(pen)
        p.drawLine(pad, h - pad, w - pad, h - pad)
        if len(self._buf) < 2:
            return
        # zero_base=True（默认，网络/CPU 等 0 起点指标）：从 0 铺满，适合「占用率/速率」。
        # zero_base=False（电池损耗% 等小变化指标）：按当前窗口 min/max 自适应，
        # 否则损耗 3%→5% 在 0~100 的轴上永远贴底，看起来像没变化。
        if self._zero_base:
            lo, hi = 0.0, max(self._buf) or 1.0
        else:
            lo = min(self._buf)
            hi = max(self._buf)
            if hi <= 0:
                hi = 1.0
            if hi - lo < 1e-6:
                lo -= 0.5
                hi += 0.5
        if hi <= 0:
            hi = 1.0
        # 点数还没攒够时按现有数量铺满整宽（否则起初只有右边一小段线，像坏了）；
        # 攒满容量后转为固定步长的滚动视图。
        n = len(self._buf)
        span = max(1, (self._cap if n >= self._cap else n) - 1)
        step = (w - 2 * pad) / float(span)
        off = 0.0 if n < self._cap else 0.0
        pts = []
        for i, v in enumerate(self._buf):
            x = pad + off + i * step
            y = (h - pad) - (v - lo) / (hi - lo) * (h - 2 * pad)
            pts.append(QPointF(x, y))
        # 面积：折线下方铺一层极淡的同色（效果图的"发光"感，成本只有一次填充）
        area = QPolygonF(pts + [QPointF(pts[-1].x(), h - pad), QPointF(pts[0].x(), h - pad)])
        g = QLinearGradient(0, 0, 0, h)
        c1 = QColor(self._color); c1.setAlpha(70)
        c2 = QColor(self._color); c2.setAlpha(0)
        g.setColorAt(0.0, c1); g.setColorAt(1.0, c2)
        p.setPen(Qt.NoPen); p.setBrush(QBrush(g))
        p.drawPolygon(area)
        pen = QPen(QColor(self._color), 1.8)
        pen.setJoinStyle(Qt.RoundJoin); pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen); p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF(pts))

def page_active(page):
    """这个页面现在该不该跑 1 秒轮询。

    注意 `QWidget.isVisible()` 在「窗口被最小化」时**仍然是 True** ——
    只判断它的话，程序收进任务栏后后台照样每秒起线程、跑 nvidia-smi 与 PowerShell，
    老机器上就是"关了窗口还在吃 CPU"。这里额外看窗口是否最小化/隐藏。
    """
    try:
        if not page.isVisible():
            return False
        win = page.window()
        if win is None:
            return True
        return not (win.isMinimized() or win.isHidden())
    except Exception:
        return False

def restyle(w, obj_name):
    """只在 objectName 真的变化时才 unpolish/polish。
    """
    if getattr(w, "_wt_style_name", None) == obj_name:
        return
    w._wt_style_name = obj_name
    w.setObjectName(obj_name)
    w.style().unpolish(w)
    w.style().polish(w)

def _cls(bar, v, base=""):
    if v is not None and v > 85:
        nm = "Err"
    elif v is not None and v > 65:
        nm = "Warn"
    else:
        nm = base
    restyle(bar, nm)

def _set(card_tuple, val_text, sub_text, size=None):
    val, sub, bar = card_tuple
    val.setText(val_text)
    sub.setText(sub_text)
    # 动态文本可能换行行数变化，重新校正高度避免被裁
    fit_label(val)
    fit_label(sub)

class HueBar(QWidget):
    """横向色相条（彩虹渐变）：单击 / 拖动选任意主题色。
    """

    preview = Signal(str)
    picked = Signal(str)

    def __init__(self, parent=None, sat=205, val=232):
        super().__init__(parent)
        self._sat, self._val = sat, val
        self._hue = 210
        self.setFixedHeight(28)
        self.setMinimumWidth(220)
        self.setCursor(Qt.PointingHandCursor)

    def hue(self):
        return self._hue

    def set_hue(self, h):
        """外部同步：当前主题色变化时把指示器移到对应色相。"""
        if h is None or h < 0:
            return
        self._hue = max(0, min(359, int(h)))
        self.update()

    def _hue_at(self, x):
        w = max(1, self.width())
        return max(0, min(359, int(round((x / float(w)) * 359.0))))

    def _apply_x(self, x, final):
        self._hue = self._hue_at(x)
        self.update()
        hexv = QColor.fromHsv(self._hue, self._sat, self._val).name()
        (self.picked if final else self.preview).emit(hexv)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._apply_x(e.position().x(), False)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._apply_x(e.position().x(), False)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._apply_x(e.position().x(), True)

    def paintEvent(self, _e):
        from PySide6.QtGui import QBrush
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        rad = h / 2.0
        clip = QPainterPath()
        clip.addRoundedRect(0.5, 0.5, w - 1.0, h - 1.0, rad, rad)
        p.setClipPath(clip)
        grad = QLinearGradient(0, 0, w, 0)
        for deg in range(0, 361, 15):          # 每 15° 一个色停，形成连续彩虹
            grad.setColorAt(min(1.0, deg / 360.0),
                            QColor.fromHsv(deg % 360, self._sat, self._val))
        p.fillRect(0, 0, w, h, QBrush(grad))
        p.setClipping(False)
        # 指示器：白圈 + 当前色圆点，位置对应色相
        x = (self._hue / 359.0) * (w - 1)
        p.setPen(QPen(QColor(255, 255, 255), 3))
        p.setBrush(QColor.fromHsv(self._hue, self._sat, self._val))
        p.drawEllipse(QPointF(x, h / 2.0), rad - 2.0, rad - 2.0)
        p.setPen(QPen(QColor(0, 0, 0, 55), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(x, h / 2.0), rad - 2.0, rad - 2.0)
        p.end()


# --- 富文本高度测量（fit_label 及其两个内部助手）---
# `_set()` 会调 `fit_label`，所以这几个必须和它在一起。
def _rich_text_lines(lb, width):
    """用 QTextDocument 测量富文本在给定宽度下占多少行。"""
    try:
        from PySide6.QtGui import QTextDocument
        doc = QTextDocument()
        doc.setDefaultFont(lb.font())
        doc.setHtml(lb.text())
        doc.setTextWidth(max(40, width))
        n, blk = 0, doc.begin()
        while blk.isValid():
            n += 1
            blk = blk.next()
        return max(1, n)
    except Exception:
        return 0


def _rich_text_height(lb, width):
    """富文本 QLabel 的目标高度 = 行数 × 实际字体行高。
    """
    lines = _rich_text_lines(lb, width)
    if lines <= 0:
        return 0
    return lines * lb.fontMetrics().height() + 1


def fit_label(lb):
    """按当前实际字体度量，给 QLabel 设定不低于字体高度的最小高度。"""
    try:
        txt = lb.text()
        if not txt:
            return
        fm = lb.fontMetrics()
        if lb.wordWrap():
            w = lb.width() if lb.width() > 0 else lb.sizeHint().width()
            need = _rich_text_height(lb, w)
            if need <= 0:
                need = fm.height() + 2
        else:
            need = fm.height() * (txt.count("\n") + 1) + 2
        if lb.minimumHeight() < need:
            lb.setMinimumHeight(need)
        lb.updateGeometry()
    except Exception:
        pass


class SplashWindow(QWidget):
    """启动时的加载窗口：外观尺寸与主窗口一致，显示系统信息与进度。"""

    def __init__(self, dark=False, scale=1.0, font_base=13.0,
                 size=(1180, 780), screen_size=(1920, 1080)):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("%s 正在启动…" % _APP_NAME)
        self.setStyleSheet(T.build_qss(dark, scale, font_base))
        self._dark = dark
        self._size = size
        self._center_on(screen_size)

        # 圆角外壳
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        shell = QFrame(); shell.setObjectName("Shell")
        outer.addWidget(shell)
        root = QVBoxLayout(shell)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 标题栏（同主窗口高度，保证两窗口视觉一致）
        tb = QWidget(); tb.setObjectName("TitleBar"); tb.setFixedHeight(max(30, int(44 * scale)))
        tl = QHBoxLayout(tb); tl.setContentsMargins(16, 0, 16, 0); tl.setSpacing(8)
        ico = QLabel(); ico.setPixmap(self._make_icon().pixmap(20, 20))
        tl.addWidget(ico)
        ttext = QLabel("%s v%s" % (_APP_NAME, _APP_VER))
        ttext.setObjectName("TitleText")
        tl.addWidget(ttext); tl.addStretch(1)
        root.addWidget(tb)

        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(40, 0, 40, 0)
        bv.addStretch(1)

        logo = QLabel("W"); logo.setObjectName("Logo")
        logo.setFixedSize(int(64 * scale), int(64 * scale))
        lg = QHBoxLayout(); lg.addStretch(1); lg.addWidget(logo); lg.addStretch(1)
        logo.setStyleSheet(
            'QLabel#Logo { background: %s; color: #fff; font-size: %dpx; font-weight: 700;'
            ' border-radius: %dpx; }'
            % (T.get_color("BLUE", dark), int(34 * scale), int(14 * scale)))
        bv.addLayout(lg)
        bv.addSpacing(int(16 * scale))

        name = QLabel(_APP_NAME); name.setObjectName("PageTitle")
        name.setAlignment(Qt.AlignCenter)
        ng = QHBoxLayout(); ng.addStretch(1); ng.addWidget(name); ng.addStretch(1)
        bv.addLayout(ng)
        sub = QLabel("v%s" % _APP_VER); sub.setObjectName("Muted3")
        sub.setAlignment(Qt.AlignCenter)
        sg = QHBoxLayout(); sg.addStretch(1); sg.addWidget(sub); sg.addStretch(1)
        bv.addLayout(sg)
        bv.addSpacing(int(26 * scale))

        # 系统信息行
        self.info_lb = QLabel(self._sys_text(screen_size))
        self.info_lb.setObjectName("Muted")
        self.info_lb.setAlignment(Qt.AlignCenter)
        self.info_lb.setWordWrap(True)
        bv.addWidget(self.info_lb)
        bv.addSpacing(int(18 * scale))

        # 进度条
        bar_wrap = QWidget()
        bw = QVBoxLayout(bar_wrap); bw.setContentsMargins(0, 0, 0, 0)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100); self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(max(6, int(6 * scale)))
        bw.addWidget(self.bar)
        wrap_h = QHBoxLayout(); wrap_h.addStretch(1)
        wrap_h.addWidget(bar_wrap, 6); wrap_h.addStretch(1)
        bv.addLayout(wrap_h)
        bv.addSpacing(int(10 * scale))

        self.step_lb = QLabel("正在读取系统信息…")
        self.step_lb.setObjectName("Muted3")
        self.step_lb.setAlignment(Qt.AlignCenter)
        bv.addWidget(self.step_lb)

        bv.addStretch(1)
        root.addWidget(body, 1)

    # ---- helpers ----
    def _make_icon(self):
        pm = QPixmap(64, 64); pm.fill(Qt.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen); p.setBrush(QColor(T.get_color("BLUE", self._dark)))
        p.drawRoundedRect(2, 2, 60, 60, 14, 14)
        f = QFont("Segoe UI Variable Display", 34); f.setBold(True)
        p.setFont(f); p.setPen(QColor("white"))
        p.drawText(pm.rect(), Qt.AlignCenter, "W")
        p.end()
        return QIcon(pm)

    def _sys_text(self, screen_size):
        return ("正在检测显示器与缩放设置…"
                if not screen_size else
                "分辨率 %d × %d" % (screen_size[0], screen_size[1]))

    def _center_on(self, screen_size):
        """把启动窗口居中到主屏（两边都按**逻辑像素**算）。
        """
        w, h = self._size
        try:
            g = QApplication.primaryScreen().availableGeometry()
            sw, sh = g.width(), g.height()
        except Exception:
            sw, sh = screen_size
        self.setGeometry(max(0, (sw - w) // 2), max(0, (sh - h) // 2), w, h)

    def clip_round(self):
        path = QPainterPath()
        path.addRoundedRect(QRect(0, 0, self.width(), self.height()), 12, 12)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def resizeEvent(self, e):
        self.clip_round()
        super().resizeEvent(e)

    # ---- 由主线程按步推进 ----
    def step(self, pct, text, sysinfo=None):
        self.bar.setValue(int(max(0, min(100, pct))))
        if text:
            self.step_lb.setText(text)
        if sysinfo:
            self.info_lb.setText(
                "分辨率 %d × %d　·　系统缩放 %d%%　·　DPI %d"
                % (sysinfo["screen_w"], sysinfo["screen_h"],
                   round(sysinfo["scale"] * 100), sysinfo["dpi"]))
        QApplication.processEvents()


# 异步任务：把耗时的系统调用挪出 UI 线程




























# 字体度量校正：QSS 的 font-size 不会刷新 QFontMetrics 的布局缓存，
# 导致 QLabel 的 sizeHint 偏小、文字被裁。应用 QSS 后调用本函数修正。


# ---------------- 右栏键值行：完整名字优先，放不下先缩字号 ----------------
# 13px 与 QSS 的 QLabel#KVVal 一致（放得下时和其他行同字号），之后逐级下探；
# 再小就不可读，宁可省略（见 elide_keep_words）。


































# ---------------- 纯 Windows 原生的文件动作 ----------------
#
# 为什么要自己列一遍、而不直接把 Shell 的右键菜单拉出来（IContextMenu）：
# 那会把用户机器上装的所有 Shell 扩展（网盘客户端、压缩工具、编辑器、聊天软件）
# 一起塞进菜单里 —— 用户明确要求「不要第三方应用所带的选项，只要系统原生的」。
# 下面每一项都是资源管理器里能做到的**同一件事**，用系统自带的方式实现。


class FramelessWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._dragging = False
        self._drag_off = None

    # ---- 裁剪圆角 ----
    def _clip(self):
        if self.isMaximized() or self.isFullScreen():
            self.clearMask()
        else:
            r = QRect(0, 0, self.width(), self.height())
            path = QPainterPath()
            path.addRoundedRect(r, 12, 12)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def resizeEvent(self, e):
        self._clip()
        super().resizeEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            pos = e.position().toPoint()
            if self.isFullScreen():
                return
            if self._on_draggable_area(pos):
                self._dragging = True
                self._drag_off = e.globalPosition().toPoint() - \
                    self.frameGeometry().topLeft()

    def _on_draggable_area(self, pos):
        """精准判断：按住标题栏（按钮以外）即可拖动窗口。
        """
        tb = self.findChild(QWidget, "TitleBar")
        if tb is None:
            return False
        if not tb.geometry().contains(pos):
            return False
        w = self.childAt(pos)
        while w is not None and w is not self:
            if w.objectName() in ("TitleBtn", "TitleBtnClose", "SearchBox"):
                return False          # 点在窗口按钮 / 搜索框上 -> 交给控件本身
            if w is tb:
                return True           # 位于标题栏内 -> 可拖动
            w = w.parentWidget()
        # 父链未到达标题栏（命中的是标题栏的直接背景）视为可拖动
        return True

    def mouseMoveEvent(self, e):
        if self._dragging and self._drag_off is not None:
            if self.isFullScreen():
                return
            self.move(e.globalPosition().toPoint() - self._drag_off)

    def mouseReleaseEvent(self, e):
        self._dragging = False
        self._drag_off = None

    def mouseDoubleClickEvent(self, e):
        if self._on_draggable_area(e.position().toPoint()):
            self.toggle_maximized()

    def toggle_maximized(self):
        """最大化 / 还原。
        """
        if self._is_max or self.isMaximized():
            self.showNormal()
            self._is_max = False
        else:
            self.showMaximized()
            self._is_max = True
        self._sync_max_flag()

    def _sync_max_flag(self):
        on = bool(self._is_max or self.isMaximized())
        if getattr(self, "btn_full", None) is not None:
            self.btn_full.setText("❐" if on else "□")
        sh = self.findChild(QFrame, "Shell")
        for w in (sh, self.findChild(QWidget, "TitleBar"),
                  self.findChild(QFrame, "Nav")):
            if w is not None:
                w.setProperty("maximized", on)
                w.style().unpolish(w)
                w.style().polish(w)
        self._clip()


# 自绘仪表控件（概览页效果图版式：环形进度 / 迷你折线 / 五轴雷达）
# 全部是"只画不存"的轻量控件：不建常驻定时器、不装特效层，
# 有数据更新时 update() 一次，动画交给外层的 BarTween（QPropertyAnimation）。
class RingGauge(QWidget):
    """环形进度（CPU 指标卡右侧的圆环）。
    """

    def __init__(self, parent=None, size=58, color=None, dark=False, warn=None, err=None,
                 accent="ACCENT_CPU"):
        super().__init__(parent)
        self._v = 0
        self._size = int(size)
        self._dark = dark
        self._accent = accent
        self._fixed_color = color          # 显式指定就固定（主题切换也不动它）
        self._color = color or T.get_color(accent, dark)
        self._warn = warn or T.get_color("WARN", dark)
        self._err = err or T.get_color("ERR", dark)
        self.setFixedSize(self._size, self._size)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_dark(self, dark):
        """主题切换：颜色是构造时取好的，这里按原色键重取并重画。"""
        self._dark = bool(dark)
        self._color = self._fixed_color or T.get_color(self._accent, self._dark)
        self._warn = T.get_color("WARN", self._dark)
        self._err = T.get_color("ERR", self._dark)
        self.update()

    def get_pct(self):
        return self._v

    def set_pct(self, v):
        v = int(max(0, min(100, round(v or 0))))
        if v != self._v:
            self._v = v
            self.update()

    # 这样把进度条换成环形时，调用方（_cls、测试、别的页面）都不用改。
    pct = Property(int, get_pct, set_pct)

    def value(self):
        return self._v

    def setValue(self, v):
        self.set_pct(v)

    def _stroke(self):
        if self._v > 85:
            return self._err
        if self._v > 65:
            return self._warn
        return self._color

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = min(self.width(), self.height())
        pen_w = max(3.0, w * 0.115)                 # 环宽随尺寸走
        pad = pen_w / 2.0 + 0.5
        rect = QRect(int(pad), int(pad), int(w - 2 * pad), int(w - 2 * pad))
        pen = QPen(QColor(T.get_color("TRACK", self._dark)), pen_w)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(rect)
        if self._v <= 0:
            return
        pen.setColor(QColor(self._stroke()))
        p.setPen(pen)
        # 12 点方向起、顺时针（Qt 的起始角逆时针计数，故用 -span）
        p.drawArc(rect, 90 * 16, int(-360 * 16 * (self._v / 100.0)))


class CardScroll(QScrollArea):
    """卡片内部的垂直滚动区：让"内容很高"的卡不再把整页顶出视口。
    """

    def __init__(self, parent=None, hint_ratio=0.55, hint_min=96):
        super().__init__(parent)
        self._ratio = hint_ratio
        self._hint_min = hint_min

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(s.width(), max(self._hint_min, int(s.height() * self._ratio)))


class RadarChart(QWidget):
    """五轴雷达（性能状态卡）：处理器 / 内存 / 显卡 / 磁盘 / 网络。
    """

    def __init__(self, parent=None, dark=False, color=None, labels=None, size=200,
                 accent="BLUE"):
        super().__init__(parent)
        self._vals = [0.0] * 5
        self._dark = dark
        self._accent = accent
        self._fixed_color = color
        self._color = color or T.get_color(accent, dark)
        self._labels = labels or ["处理器", "内存", "显卡", "磁盘", "网络"]
        self.setMinimumSize(int(size), int(size))
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_dark(self, dark):
        self._dark = bool(dark)
        self._color = self._fixed_color or T.get_color(self._accent, self._dark)
        self.update()

    def set_values(self, vals):
        out = []
        for i in range(5):
            try:
                v = float(vals[i]) if i < len(vals) else 0.0
            except (TypeError, ValueError):
                v = 0.0
            out.append(max(0.0, min(100.0, v)))
        if [round(x, 1) for x in out] != [round(x, 1) for x in self._vals]:
            self._vals = out
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        side = min(w, h)
        if side < 40:
            return
        cx, cy = w / 2.0, h / 2.0
        R = side * 0.34                       # 留出标签的位置
        import math
        ang = [-math.pi / 2 + i * 2 * math.pi / 5 for i in range(5)]

        def pt(i, r):
            return QPointF(cx + math.cos(ang[i]) * r, cy + math.sin(ang[i]) * r)

        grid = QColor(T.get_color("LINE2", self._dark))
        grid.setAlpha(150)
        for frac in (0.25, 0.5, 0.75, 1.0):
            poly = QPolygonF([pt(i, R * frac) for i in range(5)])
            p.setPen(QPen(grid, 1.0)); p.setBrush(Qt.NoBrush)
            p.drawPolygon(poly)
        for i in range(5):                    # 轴线
            p.setPen(QPen(grid, 1.0))
            p.drawLine(QPointF(cx, cy), pt(i, R))

        c = QColor(self._color)
        fill = QColor(c); fill.setAlpha(70)
        p.setPen(QPen(c, 2.0)); p.setBrush(QBrush(fill))
        p.drawPolygon(QPolygonF([pt(i, R * (self._vals[i] / 100.0)) for i in range(5)]))

        p.setPen(QColor(T.get_color("TEXT3", self._dark)))
        f = QFont(); f.setPointSizeF(8.0); p.setFont(f)
        for i in range(5):
            label = i18n.translate(self._labels[i], loose=True)
            anchor = pt(i, R * 1.22)
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(label)
            x = anchor.x() - tw / 2.0
            y = anchor.y() + fm.height() * 0.3
            p.drawText(QPointF(x, y), label)


def _treemap_fmt(n):
    """字节数 → 可读文本（只给 TreemapView tooltip 用，避免反向依赖 ui_kit）。"""
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (int(n), unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024
    return "0 B"


def _elide_name(text, fm, avail):
    """按像素宽度裁名字，超长用省略号（treemap 块内文字）。"""
    if avail < 12 or not text:
        return ""
    if fm.horizontalAdvance(text) <= avail:
        return text
    t = text
    while t and fm.horizontalAdvance(t + "…") > avail:
        t = t[:-1]
    return t + "…"


class TreemapView(QWidget):
    """磁盘空间矩形树图（QPainter 自绘，squarified treemap）。

    只读展示：悬停 tooltip（名称/大小/占比）、单击下钻（`node_clicked`）、
    右键弹菜单（`node_menu`，菜单由页面用 reveal_in_explorer / copy_text 组装，
    这样本件不反向依赖 ui_base）。颜色按 size 占当前层最大值比例做同色系深浅渐变。
    """
    node_clicked = Signal(str)
    node_menu = Signal(str)

    def __init__(self, parent=None, dark=False):
        super().__init__(parent)
        self._dark = bool(dark)
        self._accent = "ACCENT_DISK"
        self._nodes = []
        self._rects = []
        self._total = 0
        self._calc_key = None
        self.setMinimumHeight(260)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_dark(self, dark):
        self._dark = bool(dark)
        self.update()

    def set_data(self, nodes):
        """nodes=[{path, name, bytes, files}, ...]（当前层的直接子项）。"""
        self._nodes = [n for n in (nodes or []) if int(n.get("bytes") or 0) > 0]
        self._total = sum(int(n.get("bytes") or 0) for n in self._nodes)
        self._calc_key = None
        self.update()

    def set_breadcrumb(self, parts):
        self._breadcrumb = list(parts or [])
        self.update()

    def _recalc(self):
        w, h = self.width(), self.height()
        if w < 10 or h < 10 or not self._nodes:
            self._rects = []
            self._calc_key = (w, h, 0)
            return
        from services.disk import squarify_layout
        pad = 1.0
        items = [(i, int(n.get("bytes") or 0)) for i, n in enumerate(self._nodes)]
        rects = squarify_layout(items, pad, pad, float(w - 2 * pad),
                                float(h - 2 * pad))
        self._rects = [(r, self._nodes[r["key"]]) for r in rects]
        self._calc_key = (w, h, len(self._nodes))

    def _at(self, pos):
        for (r, node) in self._rects:
            if r["x"] <= pos.x() <= r["x"] + r["w"] and \
                    r["y"] <= pos.y() <= r["y"] + r["h"]:
                return r, node
        return None, None

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        if w < 8 or h < 8:
            return
        p.fillRect(self.rect(), QColor(T.get_color("CARD2", self._dark)))
        if not self._nodes:
            p.setPen(QColor(T.get_color("TEXT3", self._dark)))
            f = QFont(); f.setPointSizeF(9.5); p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter, i18n.translate("点「扫描」生成空间树图"))
            return
        key = (w, h, len(self._nodes))
        if self._calc_key != key or not self._rects:
            self._recalc()
        base = QColor(T.get_color(self._accent, self._dark))
        maxv = max(int(n.get("bytes") or 0) for n in self._nodes) or 1
        border = QColor(T.get_color("BG", self._dark))
        textc = QColor(T.get_color("TEXT", self._dark))
        for (r, node) in self._rects:
            ratio = float(int(node.get("bytes") or 0)) / maxv
            c = QColor(base)
            c.setAlpha(int(80 + 150 * ratio))
            p.setPen(QPen(border, 1))
            p.setBrush(QBrush(c))
            x, y, rw, rh = r["x"], r["y"], max(0.0, r["w"] - 1), max(0.0, r["h"] - 1)
            p.drawRect(QRectF(x, y, rw, rh))
            if rw >= 34 and rh >= 18:
                f = QFont(); f.setPointSizeF(8.5); p.setFont(f)
                p.setPen(textc)
                name = node.get("name") or os.path.basename(node.get("path") or "")
                txt = _elide_name(name or "", p.fontMetrics(), int(rw) - 6)
                if rh >= 32:                    # 两行：名称 + 大小（小一号、淡一点）
                    p.drawText(QRectF(x + 3, y + 2, max(0, rw - 6), 14),
                               Qt.AlignLeft | Qt.AlignTop, txt)
                    f2 = QFont(); f2.setPointSizeF(7.5); p.setFont(f2)
                    p.setPen(QColor(T.get_color("TEXT2", self._dark)))
                    p.drawText(QRectF(x + 3, y + 15, max(0, rw - 6), 13),
                               Qt.AlignLeft | Qt.AlignTop,
                               _treemap_fmt(node.get("bytes")))
                else:
                    p.drawText(QRectF(x + 3, y + 3, max(0, rw - 6), max(0, rh - 6)),
                               Qt.AlignLeft | Qt.AlignTop, txt)

    def mouseMoveEvent(self, e):
        if not self._rects:
            return
        r, node = self._at(e.position())
        if node is None:
            QToolTip.hideText()
            return
        name = node.get("name") or os.path.basename(node.get("path") or "")
        pct = (int(node.get("bytes") or 0) * 100.0 / self._total) if self._total else 0.0
        tip = i18n.translate("%s\n%s（%.1f%%）· %d 个文件" % (
            name, _treemap_fmt(node.get("bytes")), pct, int(node.get("files") or 0)),
            loose=True)
        QToolTip.showText(e.globalPosition().toPoint(), tip, self)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            r, node = self._at(e.position())
            if node is not None:
                self.node_clicked.emit(node.get("path") or "")

    def contextMenuEvent(self, e):
        r, node = self._at(e.position())
        if node is not None:
            self.node_menu.emit(node.get("path") or "")


class TrendChart(QWidget):
    """三块折线（内存 / 句柄 / 线程）：泄漏监控用。分三块自适应缩放 + 图例标题，
    句柄读不到时该块留空标注（不画假曲线）。

    两种数据形态：
      · `set_series(samples)` —— 单进程（v1.7 P0）；
      · `set_groups(groups)`  —— 多进程对比（v1.7 P2）：每块里一个进程一条线，
        各进程颜色不同（颜色由调用方给调色板名，深浅色主题都从 theme 取）。
    """
    def __init__(self, parent=None, dark=False):
        super().__init__(parent)
        self._dark = bool(dark)
        self._samples = []
        self._groups = []
        self._handles_missing = False
        self.setMinimumHeight(200)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_dark(self, dark):
        self._dark = bool(dark)
        self.update()

    def set_series(self, samples):
        self._samples = list(samples or [])
        self._groups = []                   # 切回单进程形态
        self.update()

    def set_groups(self, groups):
        """多进程：groups=[{name, color(调色板键名), samples:[{mem,handles,threads}]}]。"""
        self._groups = [g for g in (groups or []) if isinstance(g, dict)]
        self._samples = []                  # 多进程形态下不再用单序列
        self.update()

    def set_handles_missing(self, flag):
        self._handles_missing = bool(flag)
        self.update()

    def _series(self, key):
        return [int(x.get(key) or 0) for x in self._samples
                if x.get(key) is not None]

    def _lines(self, key, accent):
        """当前块要画的线：[(调色板键名, [值])]。多进程每进程一条，单进程一条。"""
        if self._groups:
            out = []
            for g in self._groups:
                vals = [int(x.get(key) or 0) for x in (g.get("samples") or [])
                        if x.get(key) is not None]
                out.append((g.get("color") or accent, vals))
            return out
        return [(accent, self._series(key))]

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        if w < 8 or h < 8:
            return
        p.fillRect(self.rect(), QColor(T.get_color("CARD2", self._dark)))
        blocks = [("内存", "mem", "ACCENT_MEM"),
                  ("句柄", "handles", "ACCENT_NET"),
                  ("线程", "threads", "ACCENT_CPU")]
        n = len(blocks)
        gap = 6
        bw = (w - gap * (n - 1)) / n
        pad = 4
        for i, (label, key, accent) in enumerate(blocks):
            x0 = i * (bw + gap)
            area = QRectF(x0, 0, bw, h)
            lines = self._lines(key, accent)
            if self._groups:
                missing = (key == "handles"
                           and not any(v for _c, v in lines))
            else:
                # 单进程沿用 P0 判据：句柄读不到或还没采到点 → 明写「读不到」
                missing = (key == "handles"
                           and (self._handles_missing or not lines[0][1]))
            if missing:
                p.setPen(QColor(T.get_color("TEXT3", self._dark)))
                f = QFont(); f.setPointSizeF(8.5); p.setFont(f)
                p.drawText(area.adjusted(6, 18, -6, -6), Qt.AlignCenter,
                           i18n.translate("%s\n读不到（系统进程 / 无权限）" % label, loose=True))
                continue
            f = QFont(); f.setPointSizeF(8.5); f.setBold(True); p.setFont(f)
            p.setPen(QColor(T.get_color("TEXT3", self._dark)))
            # 多进程时标题不带数字（一个块里好几条线，标一个数会误导）
            title = label
            if lines and lines[0][1] and not self._groups:
                vals0 = lines[0][1]
                title += ("  %s" % _treemap_fmt(vals0[-1])) if key == "mem" \
                    else ("  %d" % vals0[-1])
            elif self._groups:
                title += i18n.translate("  %d 条" % len([1 for _c, v in lines if v]), loose=True)
            p.drawText(QRectF(x0 + 6, 4, bw - 12, 16),
                       Qt.AlignLeft | Qt.AlignVCenter, title)
            all_vals = [v for _c, vals in lines for v in vals]
            if len(all_vals) < 2:
                continue
            cy0, cy1 = 24.0, h - 10.0
            lo, hi = min(all_vals), max(all_vals)
            if hi <= lo:
                hi = lo + 1
            for color_name, vals in lines:
                if len(vals) < 2:
                    continue
                color = QColor(T.get_color(color_name, self._dark))
                step = (bw - 2 * pad) / max(1, len(vals) - 1)
                pts = []
                for j, v in enumerate(vals):
                    x = x0 + pad + j * step
                    y = cy1 - (v - lo) / (hi - lo) * (cy1 - cy0)
                    pts.append(QPointF(x, y))
                p.setPen(QPen(color, 1.6)); p.setBrush(Qt.NoBrush)
                p.drawPolyline(QPolygonF(pts))



class AtmosphereArea(QWidget):

    """内容区底：Mica 风格氛围层（替代纯平底色）。
    """

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("ContentArea")
        self._pm = None
        self._key = None

    def _render(self):
        w, h = max(1, self.width()), max(1, self.height())
        dark = bool(getattr(self.win, "dark", False))
        accent = T.get_color("BLUE", dark)
        # 按真实 DPR 生成物理像素位图（setDevicePixelRatio 后 painter 用逻辑坐标
        # w×h 绘制）；原来固定 w×h 位图，高 DPI 屏放大 1.5 倍发虚/锯齿。
        try:
            dpr = float(self.devicePixelRatioF() or 1.0)
        except Exception:
            dpr = 1.0
        if dpr < 0.5:
            dpr = 1.0
        pm = QPixmap(max(1, int(round(w * dpr))), max(1, int(round(h * dpr))))
        pm.setDevicePixelRatio(dpr)
        # 基底色 = 实心主题色。这里是**内容区真正的底色**（QSS 里
        # `QWidget#ContentArea` 是 transparent，靠这层自绘）。
        pm.fill(QColor(T.get_color("BG", dark)))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        r, g, b = T.hex_to_rgb(accent)
        # 主光：左上角溢出。透明度压得很低 —— Mica 的要点是「几乎察觉不到的色彩倾向」，
        # 浓了就成了廉价渐变（深色下尤其明显）。
        halo = QRadialGradient(QPointF(w * 0.04, -h * 0.22), max(w, h) * 0.85)
        halo.setColorAt(0.00, QColor(r, g, b, 22 if dark else 8))
        halo.setColorAt(0.55, QColor(r, g, b, 8 if dark else 3))
        halo.setColorAt(1.00, QColor(r, g, b, 0))
        p.fillRect(0, 0, w, h, QBrush(halo))
        # 副光：右下角反向，制造纵深
        halo2 = QRadialGradient(QPointF(w * 1.04, h * 1.08), max(w, h) * 0.7)
        halo2.setColorAt(0.00, QColor(r, g, b, 12 if dark else 7))
        halo2.setColorAt(1.00, QColor(r, g, b, 0))
        p.fillRect(0, 0, w, h, QBrush(halo2))
        # 顶部受光高光（模拟窗口迎光面）
        top = QLinearGradient(0, 0, 0, 130)
        top.setColorAt(0.0, QColor(255, 255, 255, 8 if dark else 22))
        top.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(0, 0, w, 130, QBrush(top))
        p.end()
        self._pm = pm
        self._key = (w, h, dark, accent, dpr)

    def paintEvent(self, e):
        dark = bool(getattr(self.win, "dark", False))
        try:
            dpr = float(self.devicePixelRatioF() or 1.0)
        except Exception:
            dpr = 1.0
        key = (self.width(), self.height(), dark, T.get_color("BLUE", dark), dpr)
        if self._pm is None or self._key != key:
            self._render()
        if self._pm is not None:
            QPainter(self).drawPixmap(0, 0, self._pm)

    def resizeEvent(self, e):
        self._pm = None                     # 尺寸变了，重画氛围层
        super().resizeEvent(e)


# 页面基类


# 1. 概览（问题5：加 GPU / 磁盘 / 温度）
# 概览「详细信息」表的行 —— 顺序即显示顺序（对齐效果图）




# 2. 系统优化（问题4：两级结构；问题3：勾选状态持久化）


# 4. 软件管理






# 5.5 CPU 调试（大小核调度 / 进程亲和 / 优先级）



# 5. 显卡伪装（独立大类）




# 5. 启动与服务
