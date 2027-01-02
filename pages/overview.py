# -*- coding: utf-8 -*-
"""概览页面。
"""

import os
import re
import time
import json
import queue
import threading
from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import (QBrush, QColor, QFontMetrics, QFont, QIcon, QPixmap, QPainter,
                           QPen, QPainterPath)
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QCheckBox, QComboBox,
                               QSpinBox, QLineEdit, QTableWidget,
                               QTableWidgetItem, QFrame, QScrollArea,
                               QGridLayout, QMenu, QProgressBar, QSizePolicy,
                               QTabWidget, QListWidget, QListWidgetItem,
                               QDialog, QMessageBox, QTextBrowser, QSplitter,
                               QRadioButton, QGroupBox, QDialogButtonBox)
from ui_base import (DETAIL_ROWS, notice_html, CAT_ICON, CAT_NAME,
                     _profile_reg_count)
from ui_base import native_file_menu, open_power_control, set_startup, show_file_properties
import theme as T
import ui_icons as _UI
import server as S
from ui_base import (Page, Tasks, ScanCtl, warn, info, confirm, confirm_ex,
                     batch_run, safety_confirm, plain_name, fit_labels,
                     fit_wrap_height,
                     fit_kv_text, elide_keep_words, copy_text, attach_reveal,
                     attach_row_menu, reveal_in_explorer, file_icon,
                     open_with_default, exe_from_cmd, _row_menu, _table_tsv,
                     health_weights_get)
from ui_kit import (btn, card, notice, pill, make_table, fill_table, picked_key,
                    picked_keys, fmt_bytes, fmt_pct, fmt_mbps, fmt_rate,
                    fmt_linkspeed, fmt_uptime, fmt_temp, fmt_ghz, SortItem,
                    _sort_num, select_all_button, is_dgpu, gpu_short,
                    short_cpu_name, short_hw_name, gpu_model_short,
                    ProgressSpin, running, fade_in)
from ui_widgets import (NumberTween, BarTween, Sparkline, HueBar, page_active,
                        restyle, _cls, _set, _rich_text_lines,
                        _rich_text_height, fit_label)
import html
import io
import platform
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QButtonGroup, QColorDialog, QSlider, QFileDialog
from server import disks
from ui_base import (APP_NAME, AUTHOR, GITHUB_URL, IS_ADMIN,
                     SETTINGS_FILE, _center_dialog, settings_load, settings_save)
from version import APP_VER
from ui_kit import QEvent, mono_digits

# 仪表盘版式（宽屏 ≥3 列）：CPU 占 2×2 主卡，GPU / 内存竖排在右列，底部一行 网络/垃圾/磁盘。
# ⚠️ 为什么不是 3 行高：CPU 卡最小宽度需求（56px 数字 + 折线）配上 3 行跨度后，
#    grid 会把第 3 列的宽度压到 0 —— 右侧 GPU/内存/磁盘整排消失（踩过一次，截图才看出来）。
#    2 行是 1280 宽下的稳定点。
_METRIC_DASH = {
    "cpu":   (0, 0, 2, 2),
    "gpu":   (0, 2, 1, 1),
    "mem":   (1, 2, 1, 1),
    "ping":  (2, 0, 1, 1),
    "trash": (2, 1, 1, 1),
    "diskc": (2, 2, 1, 1),
}


def _metric_pos(key, i, cols):
    """指标卡的 (行, 列, 跨行, 跨列)。宽屏走仪表盘版式，窄屏退回普通网格。"""
    if cols >= 3:
        return _METRIC_DASH.get(key, (i // cols, i % cols, 1, 1))
    return (i // cols, i % cols, 1, 1)


# ---- 指标卡片排序 / 隐藏（#15）----
_METRIC_SPECS = (
    ("cpu",   "CPU",       "%",  "cpu",  "ACCENT_CPU", "cputune"),
    ("mem",   "内存",      "",   "mem",  "ACCENT_MEM", "perf"),
    ("gpu",   "GPU",       "",   "gpu",  "ACCENT_GPU", "gpu"),
    ("diskc", "磁盘",       "%",  "disk", "ACCENT_DISK", "cleanup"),
    ("ping",  "网络",    "Mbps", "net",  "ACCENT_NET", "network"),
    ("trash", "垃圾待清理", "",  "warn", "WARN",       "cleanup"),
)
_OV_DEFAULT_ORDER = [s[0] for s in _METRIC_SPECS]
_METRIC_LABELS = {s[0]: s[1] for s in _METRIC_SPECS}


def _ov_layout_path():
    return os.path.join(S.DATA_ROOT, "state", "overview_layout.json")


def _ov_layout_load():
    """读概览卡片布局 → (order, hidden)。缺 / 坏 / 越界一律回默认（全显示、默认顺序）。"""
    order, hidden = list(_OV_DEFAULT_ORDER), []
    try:
        with open(_ov_layout_path(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            o = [k for k in (d.get("order") or []) if k in _OV_DEFAULT_ORDER]
            o += [k for k in _OV_DEFAULT_ORDER if k not in o]
            h = [k for k in (d.get("hidden") or []) if k in _OV_DEFAULT_ORDER]
            if len(h) >= len(o):
                h = h[:len(o) - 1]           # 至少留一张卡
            order, hidden = o, h
    except (OSError, ValueError):
        pass                                # 刻意静默：没配过 / 文件坏 → 默认布局
    return order, hidden


def _ov_layout_save(order, hidden):
    p = _ov_layout_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"order": list(order), "hidden": list(hidden)}, f, ensure_ascii=False)
        os.replace(tmp, p)                  # 原子写
        return True
    except OSError:
        return False


class _CardLayoutDialog(QDialog):
    """概览指标卡：排序（上移/下移）+ 显示/隐藏（勾选）。"""

    def __init__(self, parent, order, hidden):
        super().__init__(parent)
        self.setWindowTitle("概览卡片设置")
        self.resize(360, 420)
        self._result = None
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)
        tip = QLabel("勾选 = 显示，取消勾选 = 隐藏；上移 / 下移调整顺序。")
        tip.setObjectName("Muted")
        tip.setWordWrap(True)
        root.addWidget(tip)
        self.lw = QListWidget()
        self._fill(order, hidden)
        root.addWidget(self.lw, 1)
        hb = QHBoxLayout()
        hb.addWidget(btn("上移", on_click=lambda: self._move(-1)))
        hb.addWidget(btn("下移", on_click=lambda: self._move(1)))
        hb.addWidget(btn("恢复默认", on_click=self._reset))
        hb.addStretch(1)
        root.addLayout(hb)
        hb2 = QHBoxLayout()
        hb2.addStretch(1)
        hb2.addWidget(btn("取消", on_click=self.reject))
        hb2.addWidget(btn("保存", "Primary", on_click=self._save_ok))
        root.addLayout(hb2)

    def _fill(self, order, hidden):
        while self.lw.count():
            self.lw.takeItem(0)
        for k in order:
            it = QListWidgetItem(_METRIC_LABELS.get(k, k))
            it.setData(Qt.UserRole, k)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked if k in hidden else Qt.Checked)
            self.lw.addItem(it)

    def _move(self, delta):
        r = self.lw.currentRow()
        nr = r + delta
        if r < 0 or nr < 0 or nr >= self.lw.count():
            return
        it = self.lw.takeItem(r)
        self.lw.insertItem(nr, it)
        self.lw.setCurrentRow(nr)

    def _reset(self):
        self._fill(_OV_DEFAULT_ORDER, ())

    def _save_ok(self):
        order, hidden = [], []
        for i in range(self.lw.count()):
            it = self.lw.item(i)
            k = it.data(Qt.UserRole)
            if not k:
                continue
            order.append(k)
            if it.checkState() != Qt.Checked:
                hidden.append(k)
        if order and len(hidden) >= len(order):
            hidden = hidden[:len(order) - 1]      # 至少留一张卡
        self._result = (order, hidden)
        self.accept()


class _RefRow(QFrame):
    """参考 A（Win11 设置式）分组列表行：整行可点。"""

    def __init__(self, on_click=None):
        super().__init__()
        self.setObjectName("RefRow")
        self._cb = on_click
        self.setAttribute(Qt.WA_Hover, True)
        if on_click is not None:
            self.setCursor(Qt.PointingHandCursor)
            self.setProperty("clickable", "true")

    def mouseReleaseEvent(self, ev):
        if self._cb is not None and ev.button() == Qt.LeftButton:
            self._cb()
        super().mouseReleaseEvent(ev)


class _RefSwitch(QWidget):
    """参考 A 的开关（月光模式）：40×22 圆角轨道 + 白圆点。"""

    toggled = Signal(bool)

    def __init__(self, parent=None, checked=False):
        super().__init__(parent)
        self._on = bool(checked)
        self._dark = False
        self.setFixedSize(40, 22)
        self.setCursor(Qt.PointingHandCursor)

    def isChecked(self):
        return self._on

    def setChecked(self, on):
        on = bool(on)
        if on != self._on:
            self._on = on
            self.update()

    def set_dark(self, dark):
        if bool(dark) != self._dark:
            self._dark = bool(dark)
            self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.isEnabled():
            self._on = not self._on
            self.update()
            self.toggled.emit(self._on)
        super().mouseReleaseEvent(ev)

    def paintEvent(self, _ev):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            track = QColor(T.get_color("BLUE", self._dark)) if self._on \
                else QColor("#4A5563" if self._dark else "#C9C9C9")
            p.setPen(Qt.NoPen)
            p.setBrush(track)
            p.drawRoundedRect(self.rect(), 11, 11)
            p.setBrush(QColor("#FFFFFF"))
            x = self.width() - 19 if self._on else 3
            p.drawEllipse(x, 3, 16, 16)
        finally:
            p.end()


class _RefSpark(QWidget):
    """参考 A 的迷你折线：主值实线 + 温度虚线（两条各自独立归一化）。"""

    def __init__(self, parent=None, c1="#0067C0", c2="#B45309", points=40, height=24, width=86):
        super().__init__(parent)
        self._a, self._b = [], []
        self._cap = int(points)
        self._c1, self._c2 = c1, c2
        self.setFixedSize(width, height)

    def set_colors(self, c1, c2):
        self._c1, self._c2 = c1, c2
        self.update()

    def push(self, a=None, b=None):
        try:
            if a is not None:
                self._a.append(float(a))
                self._a = self._a[-self._cap:]
            if b is not None:
                self._b.append(float(b))
                self._b = self._b[-self._cap:]
            self.update()
        except (TypeError, ValueError):
            pass

    @staticmethod
    def _norm(buf):
        if len(buf) < 2:
            return []
        lo, hi = min(buf), max(buf)
        span = hi - lo
        if span < 1e-6:
            lo, span = lo - 0.5, 1.0
        return [(v - lo) / span for v in buf]

    def paintEvent(self, _ev):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            w, h = self.width(), self.height()
            for buf, col, dashed in ((self._a, self._c1, False), (self._b, self._c2, True)):
                ns = self._norm(buf)
                if len(ns) < 2:
                    continue
                pen = QPen(QColor(col))
                pen.setWidthF(1.1 if dashed else 1.4)
                if dashed:
                    pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                path = QPainterPath()
                n = len(ns)
                for i, v in enumerate(ns):
                    x = 1.0 + (w - 2.0) * i / (n - 1)
                    y = 2.0 + (h - 4.0) * (1.0 - v)
                    if i == 0:
                        path.moveTo(x, y)
                    else:
                        path.lineTo(x, y)
                p.drawPath(path)
        finally:
            p.end()


class OverviewPage(Page):
    title = "概览"

    def __init__(self, win):
        super().__init__(win)
        # 整页滚动（与电源/优化页同款）：hero+6 指标卡+快捷入口的最小需求高度
        # 超过小窗口可视区 —— 不滚动的话右栏「安全状态/最近操作」在窗口模式下被裁掉。
        _outer = QVBoxLayout(self)
        _outer.setContentsMargins(0, 0, 0, 0); _outer.setSpacing(0)
        self.page_scroll = QScrollArea()
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setFrameShape(QFrame.NoFrame)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        _body = QWidget()
        root = QVBoxLayout(_body)
        # 一屏版式：所有间距按「刚好放得下」收紧（内容高度 ≈ 视口高度）
        # 1280×690 这类小窗也要一屏放下：再压一档留白，给「数据到达后行高变化」留余量。
        # 2026 一屏改造：实测 1280×720（内视口 590）下内容自然高曾到 670 —— Qt 会把
        # 超出部分压进视口（页面 minimumSizeHint 只有 60，几乎没有下限），看起来就是
        # 「内容被压扁 / 底部被裁」。整页留白 2px → 1px，段间距 4 → 3，配合下方各卡片
        # 内边距一起把自然高压到 ~583，1280×720 起即可整屏放下且不被压缩。
        root.setContentsMargins(18, 1, 18, 1)
        root.setSpacing(3)
        self.page_scroll.setWidget(_body)
        _outer.addWidget(self.page_scroll)

        self.cards = {}          # 兼容旧接口 {key: (val, sub, bar|None)}
        self.metrics = {}        # 主指标（大号数字）
        self._anim_parts = []    # 参与入场动画的容器

        # ---- hero 健康分卡（方案 .hero）：大分数下挂小标 + 一句结论 + 状态药丸同行 ----
        hero = QFrame(); hero.setObjectName("HeroCard")
        hero.setCursor(Qt.PointingHandCursor)
        hero.installEventFilter(self)
        # 上下内边距 6 → 4：hero 卡高 59 → 55，一屏改造省下的 4px（卡内上下各 2px）。
        hl2 = QHBoxLayout(hero); hl2.setContentsMargins(14, 4, 14, 4); hl2.setSpacing(14)
        _sw = QVBoxLayout(); _sw.setSpacing(0)
        self.hero_score = QLabel("—"); self.hero_score.setObjectName("HeroScore")
        _sl = QLabel("系统健康分"); _sl.setObjectName("HeroSub")
        _sl.setAlignment(Qt.AlignHCenter)
        _sw.addWidget(self.hero_score); _sw.addWidget(_sl)
        hl2.addLayout(_sw, 0)
        _hw = QVBoxLayout(); _hw.setSpacing(5)
        self.hero_desc = QLabel("正在评估本机状态…"); self.hero_desc.setObjectName("HeroDesc")
        self.hero_desc.setWordWrap(True)
        _hp = QHBoxLayout(); _hp.setSpacing(6)
        self.hero_pills = {k: pill("…", "") for k in ("defender", "update", "disk")}
        for k in ("defender", "update", "disk"):
            _hp.addWidget(self.hero_pills[k])
        _hp.addStretch(1)
        # 「去优化 →」：hero 只报结论，用户下一步动作是去优化页看能改什么
        self._go_opt = btn("去优化 →", on_click=lambda: self.win.goto("optimize"))
        self._go_opt.setToolTip("跳到「系统优化」页，看哪些项可以改")
        _hp.addWidget(self._go_opt)
        _hw.addWidget(self.hero_desc); _hw.addLayout(_hp); _hw.addStretch(1)
        hl2.addLayout(_hw, 1)
        # 概览报告：把当前页已读到的所有检测结果导出成单文件 HTML（纯只读、零新增探测）
        self._btn_report = btn("导出概览报告", on_click=self.export_report)
        self._btn_report.setToolTip("把当前检测结果导出成 HTML 报告（可直接打印成 PDF）")
        hl2.addWidget(self._btn_report, 0, Qt.AlignVCenter)
        self._btn_cards = btn("卡片…", on_click=self.open_card_settings,
                              tip="排序 / 隐藏概览页的指标卡片（重启后保持）")
        hl2.addWidget(self._btn_cards, 0, Qt.AlignVCenter)
        self._hero_disk = None
        self._hero_disk_name = "系统盘"
        root.addWidget(hero)
        self._anim_parts.append(hero)

        # 功能自检入口：一眼看到本机功能健康度，点进「功能自检」页（probe）
        _feat = QFrame(); _feat.setObjectName("CatCard")
        _feat.setCursor(Qt.PointingHandCursor)
        _feat.installEventFilter(self)
        _fl = QHBoxLayout(_feat); _fl.setContentsMargins(14, 5, 14, 5); _fl.setSpacing(8)
        self._feat_label = QLabel("功能自检：检测中…")
        self._feat_label.setObjectName("Muted")
        _fl.addWidget(self._feat_label, 1)
        _fl.addWidget(btn("查看全部 →", on_click=lambda: self.win.goto("probe")))
        root.addWidget(_feat)
        self._feat_frame = _feat

        # 热节流实时提醒：低频检查（60s），检测到降频才显示，不常驻不弹窗
        self.lb_throttle = QLabel("")
        self.lb_throttle.setObjectName("Muted")
        self.lb_throttle.setWordWrap(True)
        self.lb_throttle.setVisible(False)
        root.addWidget(self.lb_throttle)
        self._throttle_last = 0.0

        # 点卡片直达对应功能页（hero 文案承诺的「点指标卡可跳」）。
        self._card_goto = {}     # {id(卡片frame): 功能页 key}，eventFilter 里查
        self._card_goto[id(hero)] = "healthcheck"   # 点健康分卡 → 体检页看扣分明细
        self._card_goto[id(self._feat_frame)] = "probe"  # 点功能自检条 → 自检页看每项能不能用
        grid = QGridLayout(); grid.setSpacing(6)
        self._grid = grid
        self._metric_cols = 0    # 当前列数（3 或 2），_relayout_metrics 维护
        # 卡片排序 / 隐藏（#15）：读 state/overview_layout.json；没配过 = 默认顺序全显示
        self._layout_order, self._layout_hidden = _ov_layout_load()
        self._custom_layout = (bool(self._layout_hidden)
                               or self._layout_order != list(_OV_DEFAULT_ORDER))
        self._metric_order = [k for k in self._layout_order if k not in self._layout_hidden]
        metric_frames = []
        for key, label, unit, cls, acc, goto_key in _METRIC_SPECS:
            f = QFrame(); f.setObjectName("StatCard")
            f.setProperty("metric", cls)      # QSS 域色顶线
            # 宽度由网格 columnStretch 均分，但**保留内容最小宽**（不要设 Ignored）：
            # 设了 Ignored 卡片会被压到比内容还窄，右侧的 meta / 折线直接被裁掉
            # （截图里 GPU 的「48」、内存的「2 条」就是这么消失的）。
            # 「格子跳」的真正根因是右栏弹性宽度（已改成 setFixedWidth），不是这里。
            f.setCursor(Qt.PointingHandCursor)
            f.installEventFilter(self)
            self._card_goto[id(f)] = goto_key
            cl = QVBoxLayout(f)
            # 卡片内行距：6→4 之间原为 3px，标题/数字/明细/折线四层挤在一起（用户反馈
            # 「大数字与单位、说明之间偏挤」），放到 5px 让每层有呼吸空间。
            # 一屏改造再收一档：上下内边距 6/7 → 5/5、行距 5 → 4。6 张卡同时参与
            # 网格行高（CPU 主卡跨 2 行、第三行取 diskc 的最大值），每卡省 ~7px 就能
            # 让 1280×720 整屏放下；4px 仍大于原来「偏挤」的 3px，不至于回到拥挤。
            cl.setContentsMargins(12, 5, 12, 5); cl.setSpacing(4)
            head = QHBoxLayout(); head.setContentsMargins(0, 0, 0, 0); head.setSpacing(6)
            dot = QLabel(); dot.setObjectName("MetricDot"); dot.setProperty("metric", cls)
            head.addWidget(dot)
            k = QLabel(label); k.setObjectName("MetricK")
            head.addWidget(k)
            pick = None
            if key in ("gpu", "ping"):
                # 显卡 / 网卡切换：小号下拉挂在标题行右端（填充逻辑在对应数据回调里）
                pick = QComboBox()
                pick.setObjectName("GPUPick" if key == "gpu" else "NetPick")
                pick.setSizeAdjustPolicy(QComboBox.AdjustToContents)
                # ⚠️ 必须限宽：显卡全名（NVIDIA GeForce RTX 3050 Laptop GPU）按内容撑到
                # 350px+，会把网格第 3 列顶到 1466px（超过 viewport 1210），右侧
                # GPU/内存/磁盘 整排被挤出视口 —— 界面上看起来就是「布局崩了」。
                pick.setMaximumWidth(int(150 * (getattr(win, "scale", 1.0) or 1.0)))
                pick.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
                pick.currentIndexChanged.connect(lambda _i, _k=key: self._on_metric_pick(_k))
                pick.setToolTip("切换要监测的显卡" if key == "gpu" else "切换要监测的网卡")
            head.addStretch(1)
            if pick is not None:
                head.addWidget(pick)
            cl.addLayout(head)
            # 数字行：大数字 + 单位（左），meta 说明（右对齐，方案的 .mut.mono）
            # 层间距 4→7：23px 的大数字和 12px 的单位贴在一起时像连写的「38%」，
            # 用户反馈「大数字与单位/说明偏挤」，这里把两者拉开，右侧 meta 也留出空隙。
            num = QHBoxLayout(); num.setContentsMargins(0, 0, 0, 0); num.setSpacing(5)
            v = QLabel("—"); v.setObjectName("MetricV")
            # 等宽数字：9% → 28% 时宽度不变，卡片里的数字不抖（见 ui_kit.mono_digits）
            mono_digits(v)
            # QSS 字号 23px 的行高要在布局前锁死，否则底部被裁（"5" 变 ":" 的假象）
            v.setMinimumHeight(int(30 * (getattr(win, "scale", 1.0) or 1.0)))
            u = QLabel(unit); u.setObjectName("MetricU")
            u.setAlignment(Qt.AlignLeft | Qt.AlignBottom)
            meta = QLabel(""); meta.setObjectName("MetricMeta")
            meta.setAlignment(Qt.AlignRight | Qt.AlignBottom)
            # ⚠️ 不参与最小宽度：meta 是右对齐的小字（"2 条 DDR4" / "独显 · 3%"），
            # 数据到达后文字一长就把卡片顶宽 → 同排卡片宽度不一致 → 视觉上「格子跳」。
            # 它是辅助信息，宽度不够时宁可压缩/省略，也不能反过来推动卡片。
            meta.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            mono_digits(meta)          # meta 里有温度/频率，同样要等宽
            # meta 单独一行（右对齐）：挤在数字行里会和数字抢宽度，卡片一窄就被裁掉
            # 半截（截图里 GPU 的「6」、内存的「2」都是这么没的）。独立成行后
            # 卡再窄也只是换行，不会一个字符一个字符地裁。
            num.addWidget(v); num.addWidget(u); num.addStretch(1)
            cl.addLayout(num)
            meta.setAlignment(Qt.AlignRight)
            cl.addWidget(meta)
            # CPU 作为主卡（2×2），折线要拉高才有「仪表盘」的感觉；其它按原高度
            # 一屏改造：CPU 折线「下限」92 → 44。折线没有 sizeHint（只有 minimumHeight），
            # 所以这个值只是它在小窗口下的**地板**，不是固定高度 —— 窗口变大时它会吃掉
            # 全部富余空间（见下面 addWidget(spark, 1) 的 stretch），1280×800 下实测仍有
            # 100px 以上，视觉和改造前一致；而 1280×720 下这 48px 正是一屏能否放下的关键。
            # diskc 12 → 10：磁盘卡是网格第三行的行高来源，同步收 2px。
            _sh = {"diskc": 10, "cpu": 44}.get(key, 20)
            spark = Sparkline(f, accent=acc, dark=win.dark, height=_sh)
            spark.setToolTip("近期走势")
            clk_spark = None
            if key == "gpu":
                # GPU 卡第二条折线：核心频率（MHz），显示在主温度折线下方
                clk_spark = Sparkline(f, accent=acc, dark=win.dark, height=8)
                clk_spark.setToolTip("GPU 核心频率走势（MHz）")
            if key == "diskc":
                # 每块物理磁盘各自的「已用 / 总」（用户要的 100 / 512 口径）
                self.disk_lines = QLabel(""); self.disk_lines.setObjectName("DiskLines")
                self.disk_lines.setWordWrap(True)   # 盘多/卡窄时折第二行，别裁字
                # 控制（见 _fit_disk_lines），所以这里固定用 RichText 格式。
                self.disk_lines.setTextFormat(Qt.RichText)
                self.disk_lines.setToolTip("每块物理磁盘的已用 / 总容量")
                self._disk_line_items = []          # 原始条目，宽度变化时重新排版
                cl.addWidget(self.disk_lines)
            # stretch=1：卡片在窗口变高时多出来的空间**全部给折线**。
            # 不加这个 stretch 时，富余空间会按 sizePolicy 平摊给卡内每一层 ——
            # 实测 1280×800 下标题行 h=38（本来 15）、meta 行 h=39（本来 13），
            # 卡片变成「每层之间都空一大截」的散架样子。加了之后富余只进折线，
            # 其余各层保持自然高度，1280×800 起与改造前的观感一致。
            cl.addWidget(spark, 1)
            if key == "gpu" and clk_spark is not None:
                cl.addWidget(clk_spark)
            if key == "cpu":
                # CPU 大卡底部：Top 3 吃 CPU 的进程 —— 占 2/3 屏宽的主卡只放一条折线太浪费，
                # 而且「现在到底是哪个进程在跑」是概览页最该回答的问题。
                self.top3_lb = QLabel("")
                self.top3_lb.setObjectName("Top3Procs")
                self.top3_lb.setTextFormat(Qt.RichText)
                # ⚠️ 必须 wordWrap + Ignored：单行富文本的 minimumSizeHint 会按「整行不换行」
                # 算（实测 1424px！），直接把网格第 3 列顶出 viewport —— 右侧 GPU/内存/磁盘
                # 整排消失，看起来像布局崩了。允许换行 + 让布局忽略它的宽度需求才安全。
                self.top3_lb.setWordWrap(True)
                self.top3_lb.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                self.top3_lb.setToolTip("当前 CPU 占用最高的三个进程（每 3 秒刷新）")
                cl.addWidget(self.top3_lb)
            if key in ("mem", "trash"):
                fmt = lambda x: "%.1f" % x
            elif key == "ping":
                # 速率跨 3 个数量级：低速保留两位，别把 0.05 Mbps 显示成 "0"
                fmt = lambda x: ("%.2f" % x) if x < 10 else ("%.1f" % x)
            else:
                fmt = lambda x: "%.0f" % x
            self.metrics[key] = {
                "val": v, "unit": u, "meta": meta, "sub": meta,   # sub=meta 别名：旧喂值代码不用改
                "bar": None, "bar_tween": None, "spark": spark, "cell": f, "pick": pick,
                "clk_spark": clk_spark,
                "cls": cls,
                "tween": NumberTween(v, fmt, parent=self),
            }
            if key in self._metric_order:          # 被隐藏的卡照常建（数据更新不崩），只是不进网格
                grid.addWidget(f, *self._mpos(key, self._metric_order.index(key), 3))
                metric_frames.append(f)
        for _c in range(3):
            grid.setColumnStretch(_c, 1)
        self._metric_cols = 3
        self._anim_parts += metric_frames

        # ---- 详细信息（键值行：多显卡 / 多磁盘 / 多声卡 / 多网卡 逐条列出） + 存储，并排 ----
        self.gpu_metric_sel = ""     # 显卡指标卡选中的显卡名（"" = 默认独显）
        self.net_sel = ""            # 网络指标卡选中的网卡名（"" = 第一张在线网卡）
        self._detail = {}            # {key: QLabel}
        self._sys_line = None        # 操作系统 · 运行时长 · 当前用户（合一行）
        self._gpu_names_sig = None
        self._net_names_sig = None
        self._net_cur = None
        self._gpus = []
        self._mons = []
        self._ex = {}
        self._vram = {}
        self._oem = ""

        # ---- 两栏骨架（方案 .cols）：左（指标卡网格 + 快捷入口弹性卡） + 右 316px 信息栏 ----
        # v1.7 按方案收拢：左栏只有 hero 下的 6 张指标卡和快捷入口；原「详细信息」表 /
        # 「性能状态」雷达 / 「存储分析」三块按方案移出概览页。标签对象保留为隐藏桩，
        # refresh/tick_perf 里对它们的喂值代码全部照旧工作（QLabel 不进布局即不可见），
        # 硬件明细以后要在别的页复用时不至于重写读取链。
        cols = QHBoxLayout(); cols.setSpacing(12)
        _left = QVBoxLayout(); _left.setSpacing(12)
        _left.addLayout(grid, 2)

        mid = QHBoxLayout(); mid.setSpacing(12)   # 兼容旧局部名（已无内容）
        # 隐藏桩容器：原「详细信息/存储分析」的喂值目标全部挂它名下，
        # 不进可视布局 —— 读写代码照旧，界面上不再出现（方案把它们移出了概览页）。
        self._stub = QWidget(); self._stub.hide()
        g = QGridLayout(); g.setHorizontalSpacing(14); g.setVerticalSpacing(4)
        g.setColumnMinimumWidth(0, 52)
        g.setColumnStretch(1, 1)
        self._sys_line = QLabel("—", self._stub); self._sys_line.setObjectName("KVSub")
        self._sys_line.setWordWrap(True)
        for i, (key, label) in enumerate(DETAIL_ROWS, start=1):
            v = QLabel("—", self._stub); v.setObjectName("KVVal"); v.setWordWrap(True)
            self._detail[key] = v
        # 硬件信息读取失败时的提示目标（load_fail 写它；不可见即无操作）
        self.lb_hw_fail = QLabel("", self._stub)
        self.lb_hw_fail.setObjectName("Muted")
        self.lb_hw_fail.setWordWrap(True)
        self.diskio_val = QLabel("—", self._stub); self.diskio_val.setObjectName("MetricSub")
        self.disk_box = QVBoxLayout(self._stub); self.disk_box.setSpacing(5)
        # ⚠️ QWidget 只能有一个 layout：二次 QVBoxLayout(self._stub) 会被 Qt 忽略
        # 并打 "already has a layout" 警告，且 diskact_box 里加的磁盘活动行会变孤儿
        # （无父 widget、不参与布局，只泄漏不显示）。给个独立隐藏子容器承载它。
        self._diskact_stub = QWidget(self._stub); self._diskact_stub.hide()
        self.diskact_box = QVBoxLayout(self._diskact_stub); self.diskact_box.setSpacing(3)

        act_card, av = card("快捷入口")
        act_card.setToolTip("点任意一张大卡直达对应功能页；脚注显示当前进度数据。")
        # 一屏改造：上下内边距 8 → 5、标题与格子的间距 8 → 6、格子之间 8 → 6。
        # 快捷入口整块是左栏「网格 + 本卡」的第二个成员，它的自然高低直接决定页面总高
        # （实测由 155 → 139，省 16px）。格子本身内容不变，只收外圈留白。
        av.setContentsMargins(16, 5, 16, 5); av.setSpacing(6)
        _hub_g = QGridLayout(); _hub_g.setSpacing(6)
        self.hub_fts = {}        # {key: ft QLabel}，_hub_ft_refresh 里更新数据脚注

        def _hub_card(key, col, ic, color, title, desc):
            f = QFrame(); f.setObjectName("HubCell")
            f.setCursor(Qt.PointingHandCursor)
            f.installEventFilter(self)
            self._card_goto[id(f)] = {"cleanup": "cleanup", "power": "power",
                                      "gpuspoof": "gpu", "netdiag": "network"}.get(key, key)
            # 格子内边距 9 → 5（上下各省 4px）：三格并排齐高，格子高 91 → 83，
            # 快捷入口卡随之再省 8px。图标/标题/说明/脚注之间的 2px 行距保持不变。
            fv = QVBoxLayout(f); fv.setContentsMargins(12, 5, 12, 5); fv.setSpacing(2)
            # 图标两种来源：ui_icons 里的 key → 画成彩色位图；其它字符（✦ ⚡ ◈）→ 原样
            ic_lb = QLabel(); ic_lb.setObjectName("HubIcon")
            _pm = None
            try:
                if ic in _UI._DRAW:
                    _pm = _UI.pixmap(ic, color, 30, 2.0)
            except Exception:
                _pm = None
            if _pm is not None:
                ic_lb.setPixmap(_pm)
            else:
                ic_lb.setText(ic)
                ic_lb.setStyleSheet("color: %s; background: transparent;" % color)
            nm = QLabel(title); nm.setObjectName("HubNm")
            ds = QLabel(desc); ds.setObjectName("HubDesc"); ds.setWordWrap(True)
            ft = QLabel(""); ft.setObjectName("HubFt"); ft.setWordWrap(True)
            fv.addStretch(1)            # 垂直居中：全屏时卡被拉高，内容别堆在顶上
            fv.addWidget(ic_lb); fv.addWidget(nm); fv.addWidget(ds); fv.addWidget(ft)
            fv.addStretch(1)
            self.hub_fts[key] = ft
            _hub_g.addWidget(f, 0, col)

        _hub_card("cleanup", 0, "cleanup", T.get_color("OK", win.dark),
                  "垃圾清理", "先备份，再清理")
        _hub_card("power", 1, "power", T.get_color("WARN", win.dark),
                  "电源管理", "计划与处理器参数")
        _hub_card("gpuspoof", 2, "gpu", T.get_color("ACCENT_GPU", win.dark),
                  "显卡伪装", "四处写入显示名")
        _hub_card("netdiag", 3, "network", T.get_color("ACCENT_NET", win.dark),
                  "网络诊断", "DNS / 网关 / 连通性")
        for _c in range(4):
            _hub_g.setColumnStretch(_c, 1)
        av.addLayout(_hub_g)
        av.addStretch(1)
        _left.addWidget(act_card, 1)
        self._anim_parts.append(act_card)

        # ---- 右栏（方案 .colR）：系统信息 / 安全状态 / 最近操作 ----
        # 数据源全部现成：refresh 的 sysinfo 任务、_sec_work 状态组、
        # journal_load 本地 JSON（<1ms，同步读即可，不起后台任务）。
        right_w = QWidget()
        right_w.setProperty("sidecol", True)   # 右栏 kv 行加虚线分隔（方案的 .kv）
        rv2 = QVBoxLayout(right_w)
        # 一屏改造：卡间距 4 → 3（三张卡 = 省 2px）。右栏高度 355 仍低于左栏，
        # 正常情况下不是页面高度的决定项；但 800×600 这类窄窗口下右栏会反超，
        # 顺手收一档不影响任何视觉层次。
        rv2.setContentsMargins(0, 0, 0, 0); rv2.setSpacing(3)
        # 弹性宽度（曾固定 316 → 窄窗口时把左栏挤到横向溢出、右栏被裁掉一半）
        # 上限放到 316：1080 窗口下值列能拿到 ~180px，「RTX 3050 Laptop GPU」这类
        # 完整型号名放得下（不再需要缩写）。下限 208 保 800×600 小屏压得进去。
        _sc = getattr(win, "scale", 1.0) or 1.0
        # ⚠️ 固定宽度，不要用 min/max 弹性：
        # 原来 min 208 / max 316 + Preferred 策略，右栏会随内容在 208~316 之间伸缩，
        # 左栏（指标卡网格）宽度只能反向跟着变 —— 数据每秒刷新 → 右栏文字长度变 →
        # 整个左栏宽一点点挪，用户看到的就是「格子在跳」。
        # 260 是折中值：1080 窗口下系统/显卡型号放得下，800 宽也压得进去。
        _rw = int(240 * _sc)
        right_w.setFixedWidth(_rw)

        sys_card, sysv = card("系统信息")
        sysv.setContentsMargins(16, 4, 16, 4); sysv.setSpacing(1)
        self.si_rows = {}
        for _k, _lab in (("sys", "系统"), ("cpu", "处理器"), ("mem", "内存"),
                         ("gpu", "显卡"), ("up", "运行时长")):
            _kl = QLabel(_lab); _kl.setObjectName("KVKey")
            _vl = QLabel("—"); _vl.setObjectName("KVVal")
            _vl.setWordWrap(False)   # 右栏窄：值一律单行（放不下先缩字号，见 fit_kv_text）
            _vl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            # 键值同一行（方案的 .kv）：上下两行会把右栏撑到 500+，小窗口就顶出去
            _row = QHBoxLayout(); _row.setContentsMargins(0, 0, 0, 0); _row.setSpacing(8)
            _row.addWidget(_kl, 0, Qt.AlignTop)
            # ⚠️ 这里原来还有 `_row.addStretch(1)`，它和值标签同权重（都是 1）→
            # 剩余宽度被对半分，1080 窗口下值列只有 ~87px，「RTX 3050 Laptop GPU」
            # 必然被裁（上一版因此把 Laptop 缩成 L）。去掉 stretch 后值列吃满整行
            # 剩余宽度（~180px），靠标签自身的右对齐保持视觉上的「值靠右」。
            _row.addWidget(_vl, 1)
            sysv.addLayout(_row)
            self.si_rows[_k] = _vl
        self._si_gpu_full = ""  # 显卡全名（卡宽变化后要重排，见 _refit_si_rows）
        self._scl_txt = ""      # 屏幕缩放：并入「系统」行 tooltip（右栏窄，不单占一行）
        try:
            import ctypes as _ct
            _dpi = _ct.windll.user32.GetDpiForSystem()
            self._scl_txt = "%d%%" % round(_dpi * 100.0 / 96.0)
        except Exception:
            pass
        rv2.addWidget(sys_card)

        sec_card, secv = card("安全状态")
        # 一屏改造：上下内边距 8 → 6（四行判定表本身不动）。右栏三张卡的留白同步收一档，
        # 800×600 这类右栏反超窗口高度的情况下同样受益。
        secv.setContentsMargins(16, 6, 16, 6); secv.setSpacing(3)
        self.sec_pills = {}
        _sec = QGridLayout(); _sec.setHorizontalSpacing(8); _sec.setVerticalSpacing(4)
        for _r, (_k, _lab) in enumerate((("defender", "Defender 实时保护"),
                                         ("update", "Windows 更新"),
                                         ("firewall", "防火墙"),
                                         ("uac", "UAC"))):
            _kl = QLabel(_lab); _kl.setObjectName("KVKey")
            _p = pill("…", "")
            self.sec_pills[_k] = _p
            _sec.addWidget(_kl, _r, 0)
            _sec.addWidget(_p, _r, 1, Qt.AlignRight)
        secv.addLayout(_sec)
        sec_card.setToolTip("四层判定实时读取（Defender 走 Get-MpComputerStatus、更新查服务与\n"
                            "策略、防火墙查三份配置文件、UAC 查注册表 EnableLUA）。\n"
                            "要改这些状态：进「系统优化」页的对应开关。")
        rv2.addWidget(sec_card)

        # ---- 内存清理（用户要求：概览页直接点一下就释放内存，与大页面同一后端）----
        # 后端走 S.release_working_set_all（与「CPU 调校」页「释放全部进程工作集」同一个函数），
        # 不另写一套逻辑。数值由 tick() 每秒同步，不额外起定时器。
        memc_card, memcv = card("内存清理")
        memcv.setContentsMargins(16, 6, 16, 6); memcv.setSpacing(5)
        self.memc_lab = QLabel("内存占用 —")
        self.memc_lab.setObjectName("KVVal")
        self.memc_lab.setWordWrap(True)
        self.memc_bar = QProgressBar()
        self.memc_bar.setRange(0, 100)
        self.memc_bar.setValue(0)
        self.memc_bar.setTextVisible(False)
        self.memc_bar.setFixedHeight(6)
        memcv.addWidget(self.memc_lab)
        memcv.addWidget(self.memc_bar)
        # 按钮层级：右栏卡片里的动作不算「本页主操作」，用默认样式，
        # 免得和页面级的 Primary（如「应用所选」「整理」）抢视觉
        memcv.addWidget(btn("释放内存", on_click=self.free_mem_all))
        memc_card.setToolTip("释放后台进程的工作集（EmptyWorkingSet）。\n"
                             "会跳过前台程序 / 系统关键进程 / 8MB 以下小进程，\n"
                             "正在用的东西不受影响；被换出的数据下次访问要从磁盘读回。")
        rv2.addWidget(memc_card)

        # 原右栏第三张卡（journal 两行摘要）已移除（2026-10-26 用户要求）。
        # 右栏现在只剩：系统信息 / 安全状态 / 内存清理 三张。


        cols.addLayout(_left, 1)
        cols.addWidget(right_w, 0, Qt.AlignTop)
        _cw = QWidget()
        _cw.setLayout(cols)
        _cw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        root.addWidget(_cw, 1)      # 全屏时框格占满页面（用户要求，不再限宽居中）

        self.mem_pct = 0.0
        self._net = {}
        self._net_rx = None
        self._net_tx = None
        self._cpu_base = ""      # 「12 核 / 16 线程」，refresh 填充
        self._cpu_model = ""     # CPU 型号简称，refresh 填充
        self._cpu_full = ""      # CPU 全名（详细信息表用），refresh 填充
        self._cpu_cores = ""     # 「12核/16线程」（紧凑版，指标条用），refresh 填充
        self._cpu_mhz = 0        # CPU 标称基准频率(MHz)，refresh 填充
        self._cpu_temp = None    # 实时 CPU 温度，tick_perf 填充
        # 控件复用缓存：结构不变时只更新数值，避免每秒重建导致的闪烁
        self._disk_rows = []
        self._disk_rows_sig = None
        self._mem_mods = []      # 内存条明细，refresh 填充
        self._os_txt = ""        # 操作系统一行
        self._sys_tip = ""
        self._user = ""
        self._host = ""
        self._up_base = None     # 运行时长基准：(读到时的秒数, 读到的本地时刻)
        self._up_txt = ''        # 上一次渲染的运行时长文本（变了才重绘）
        # 1s：CPU / 内存（纯 ctypes，零开销）
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        # 1s：温度 / GPU / 磁盘（服务端 PDH 实时采样，开销 <1ms）
        self._temp_timer = QTimer(self)
        self._temp_timer.setInterval(1000)
        self._temp_timer.timeout.connect(self.tick_perf)
        self._temp_timer.start()
        # 2s：当前上网网卡的实时速率（名称/链路/上下行；不做 ICMP 探测）
        self._net_timer = QTimer(self)
        self._net_timer.setInterval(2000)
        self._net_timer.timeout.connect(self._load_net_rates)
        self._net_timer.start()
        # 3s：CPU 大卡底部的 Top 3 进程。procs_fast 要遍历全部进程（几十毫秒），
        # 所以走后台线程 + 低频，别塞进 1s 的 tick 里。
        self._top3_timer = QTimer(self)
        self._top3_timer.setInterval(3000)
        self._top3_timer.timeout.connect(self._refresh_top3)
        self._top3_timer.start()
        # 构造时就锁一次数值标签宽度（一次性定死，之后不再改动，也不留每秒自愈定时器）。
        self._fix_metric_widths()
        self.tick()
        self.tick_perf()
        # v1.8 UI 参考 A：Win11 设置式分组列表（旧仪表盘隐藏但数据链照跑）
        self._ref_build()

    def _refresh_top3(self):
        """拉进程快照 → 排序取 CPU 前 3 → 填进 CPU 大卡底部。"""
        # 页面不可见/窗口最小化时别再起线程（procs_fast 要遍历全部进程，
        # 比 tick 的纯 ctypes 读贵得多；其余三个定时器回调都有这层判断，这里补齐）。
        if not page_active(self):
            return
        lb = getattr(self, "top3_lb", None)
        if lb is None:
            return
        try:
            Tasks.run(self, lambda: S.procs_fast(80), self._got_top3,
                      on_fail=lambda m: None)  # 刻意静默：1 秒轮询，不能弹框
        except Exception:
            pass

    def _got_top3(self, rows):
        lb = getattr(self, "top3_lb", None)
        if lb is None:
            return
        rows = [r for r in (rows or []) if (r.get("cpu") or 0) > 0.05]
        rows.sort(key=lambda r: -(r.get("cpu") or 0))
        if not rows:
            lb.setText("")
            fit_wrap_height(lb)
            return
        _c1 = T.get_color("TEXT2", self.win.dark)
        _c2 = T.get_color("TEXT3", self.win.dark)
        _parts = []
        for r in rows[:3]:
            nm = (r.get("name") or "?")[:16]
            _parts.append(
                '<span style="color:%s">%s</span> '
                '<span style="color:%s">%.0f%%</span>' % (_c2, nm, _c1, r["cpu"]))
        lb.setText("　".join(_parts))
        fit_wrap_height(lb)          # 文字变化后重算换行高度（否则第二行被裁）

    def _fix_metric_widths(self):
        """一次性把数值标签的最小宽度锁到「最宽可能值」，之后不再改动。

        为什么不能按当前文字动态锁（原来的写法）：
        数字每秒在变（7% → 12% → 100%），按当前文字设 minimumWidth 会让卡片宽度
        跟着每秒变一次 —— 用户看到的就是「格子一直在跳」。而且不同卡片的数字长度
        不同，会把并排的卡片撑成不等宽。
        做法：按 "8888.88" 这种极端样本算一次宽度，一次性定死。
        附带修掉一个错误：原实现末尾调 `_load_net_rates()`，等于把 2 秒的网络刷新
        变成了 1 秒双触发（它自己有 `_net_timer`），这条路径一并删掉。
        """
        try:
            for _k, _m in self.metrics.items():
                _lb = _m.get("val")
                if _lb is None or getattr(_lb, "_w_locked", False):
                    continue
                # ⚠️ 不能用 fontMetrics() 量：这个方法在构造期就被调用，那时 QSS 还没
                # 应用（数字还是默认 13px），量出来的宽度比实际小一半 → 数字被卡片裁掉
                # （截图里 GPU 的 "1"、内存的 "2" 就是这么没的）。
                # CPU 主卡数字 56px、其它卡 23px，按品种给固定值最稳。
                _w = 168 if _k == "cpu" else 96
                _lb.setMinimumWidth(_w)
                _lb._w_locked = True
        except (AttributeError, RuntimeError):
            pass

    def first_show(self):
        """首次进入：一次编排好的入场序列（卡片错峰 70ms 淡入）。
        """
        if not self.loaded:
            self.loaded = True
            self.refresh()
            for i, w in enumerate(self._anim_parts):
                fade_in(w, 0, 200)

    def _sec_unread(self):
        """状态读取失败：可见反馈（药丸变「读取不到」），不算静默失败点。"""
        for _p in self.sec_pills.values():
            _p.setText("读取不到"); _p.setObjectName("Pill")
            _st = _p.style(); _st.unpolish(_p); _st.polish(_p)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout_metrics()
        self._fit_disk_lines()      # 卡宽变了 → 磁盘明细重新装箱（行数/行高都要跟着变）
        self._refit_si_rows()       # 右栏宽度变了 → 长硬件名重新决定字号/省略
        # ⚠️ 补一拍：resizeEvent 这一刻 page_scroll.viewport() 还是旧宽度，
        # _relayout_metrics 会按上一档列数排 —— 760 宽下会短暂横向溢出 70~107px，
        # 手动 resize 一次才自愈。用单次定时器在布局写回后重算（同 _fit_disk_lines）。
        if not getattr(self, "_metric_rl_pending", False):
            self._metric_rl_pending = True
            QTimer.singleShot(120, self._relayout_metrics_later)
        QTimer.singleShot(0, self._refit_wrap_labels)

    def _refit_wrap_labels(self):
        """窗口宽度变了 → 重算动态换行标签（Top3 进程 / 内存占用）的最小高度。"""
        for _n in ("top3_lb", "memc_lab"):
            lb = getattr(self, _n, None)
            if lb is not None:
                fit_wrap_height(lb)

    def _relayout_metrics_later(self):
        self._metric_rl_pending = False
        self._relayout_metrics()

    def _refit_si_rows(self):
        """右栏宽度变了 → 重新排长硬件名（显卡 / 处理器）。

        `fit_kv_text` 是按当前宽度决定「用几号字 / 要不要省略」的，所以 resize 后
        必须重跑：否则拉宽窗口后字号仍停在 10px（字白白变小），缩小窗口后又会溢出。
        ⚠️ resizeEvent 这一刻子控件的新宽度还没被布局写入（width() 还是旧值），
        所以再用一个 0ms 单次定时器补一次 —— 用最终宽度重算，最后一帧才不会差几像素。
        """
        rows = getattr(self, "si_rows", None)
        if not rows:
            return
        fit_kv_text(rows.get("gpu"), getattr(self, "_si_gpu_full", ""))
        fit_kv_text(rows.get("cpu"),
                    getattr(self, "_cpu_model", "") or getattr(self, "_cpu_base", ""))
        _t = getattr(self, "_si_refit_timer", None)
        if _t is None:                     # 单次定时器防抖：连续 resize 只补最后一拍
            _t = QTimer(self)
            _t.setSingleShot(True)
            _t.setInterval(0)
            _t.timeout.connect(self._refit_si_rows_now)
            self._si_refit_timer = _t
        _t.start()

    def _refit_si_rows_now(self):
        """定时器回调：按布局完成后的最终宽度再校一次（控件可能已销毁，异常吞掉）。"""
        try:
            rows = getattr(self, "si_rows", None) or {}
            fit_kv_text(rows.get("gpu"), getattr(self, "_si_gpu_full", ""))
            fit_kv_text(rows.get("cpu"),
                        getattr(self, "_cpu_model", "") or getattr(self, "_cpu_base", ""))
        except (RuntimeError, AttributeError):
            pass

    def _fit_disk_lines(self):
        """磁盘明细排版入口：先按当前状态排一次，再用 0ms 单次定时器补排一拍。
        ⚠️ **必须补一拍**（QA 复验发现的缺陷）：`resizeEvent` 触发本函数时，子控件的
        新宽度还没被布局写入（`lb.width()` 拿的是**旧窗口**下的宽度），直接按它装箱会
        算错行数（实测 910×620 该 2 行却排 3 行、760×540 该 2 行却排 1 行，且之后
        再没有任何时机自动纠正 —— 跨页 resize 回来也停在错的行数）。
        做法与 `_refit_si_rows()` 一致：立刻排一次（响应及时），再挂 0ms 单次定时器
        用布局完成后的最终宽度重排一次（自愈）。定时器同时起到防抖作用。

        """
        self._fit_disk_lines_now()
        _t = getattr(self, "_disk_lines_timer", None)
        if _t is None:                       # 单次定时器防抖：连续 resize 只补最后一拍
            _t = QTimer(self)
            _t.setSingleShot(True)
            _t.setInterval(0)
            _t.timeout.connect(self._fit_disk_lines_now)
            self._disk_lines_timer = _t
        _t.start()

    def _fit_disk_lines_now(self):
        """真正排版：按**当前**（布局完成后的）宽度把条目装箱成 1~3 行。
        """
        try:
            lb = getattr(self, "disk_lines", None)
            if lb is None:
                return
            items = list(getattr(self, "_disk_line_items", None) or [])
            if not items:
                lb.setText("")
                lb.setMinimumHeight(0)
                return
            fm = lb.fontMetrics()
            sep = "　 "                          # 全角空格 + 半角空格：条目之间留白
            # 行盒高度用 lineSpacing()（真实行距）而不是 height()（字身高度）：
            # 富文本 line-height:150% 的行盒 = lineSpacing × 1.5。这两个度量并不总是相等
            # （本机 10px 字体时 height=11 / lineSpacing=12，用 height 算每行少 2px，
            #  两行就装不下、第二行被切）；11px 字体下二者同为 13 → 20px/行。
            line_h = max(12, int(round(fm.lineSpacing() * 1.5)))
            avail = lb.width() if lb.width() > 0 else (lb.sizeHint().width() or 160)
            avail = max(80, avail - 2)           # 留 2px 给边框内的空隙
            rows, cur, cur_w = [], [], 0
            overflow = False                     # 有「单条就超宽 / 末行被合并」→ 多留一行
            for it in items:
                w = fm.horizontalAdvance(it)
                if w + 2 > avail:                # 单条比一行还宽：它自己会折成两行
                    overflow = True
                need = w if not cur else w + fm.horizontalAdvance(sep)
                if cur and cur_w + need > avail:  # 这一行装不下了 → 换行
                    rows.append(cur)
                    cur, cur_w = [it], w
                else:
                    cur.append(it)
                    cur_w += need
            if cur:
                rows.append(cur)
            if len(rows) > 3:                    # 盘太多：末行合并，靠自动折行兜底
                rows = rows[:2] + [sum(rows[2:], [])]
                overflow = True
            html = "".join(
                '<div style="line-height:150%%">%s</div>' % sep.join(r)
                for r in rows)
            if lb.text() != html:
                lb.setText(html)
            _full = list(getattr(self, "_disk_line_full", None) or [])
            lb.setToolTip("　".join(_full) if _full else "每块物理磁盘的已用 / 总容量")
            # 高度按「装箱行数 + 折行余量」算：少算一行时多出来的那行会被卡片压掉
            lb.setMinimumHeight(line_h * (len(rows) + (1 if overflow else 0)) + 2)
            lb.setToolTip("每块物理磁盘的已用 / 总容量：\n" + "\n".join(items))
            lb.updateGeometry()
        except (RuntimeError, AttributeError):
            pass                                 # 定时器回调时页面可能已被销毁

    def _mpos(self, key, i, cols):
        """指标卡的网格位置（#15）：自定义过排序/隐藏就不再套宽屏 2×2 仪表盘版式，
        统一按顺序普通网格排（不然重排后位置仍被 _METRIC_DASH 钉死，识别不出顺序变化）。"""
        if cols >= 3 and not self._custom_layout:
            return _METRIC_DASH.get(key, (i // cols, i % cols, 1, 1))
        return (i // cols, i % cols, 1, 1)

    def open_card_settings(self):
        """概览卡片设置（#15）：勾选显示 / 隐藏 + 上移 / 下移，落 state/overview_layout.json。"""
        dlg = _CardLayoutDialog(self, list(self._layout_order), set(self._layout_hidden))
        if dlg.exec() != QDialog.Accepted or not dlg._result:
            return
        order, hidden = dlg._result
        self._apply_layout(order, hidden)
        if not _ov_layout_save(self._layout_order, sorted(self._layout_hidden)):
            warn(self, "保存失败", "布局没写进 WinToolbox_Data\\state\\overview_layout.json（目录不可写？）")

    def _apply_layout(self, order, hidden):
        """应用新的卡片顺序/隐藏并立即重排（也用于初始化后的恢复）。"""
        allk = list(_OV_DEFAULT_ORDER)
        o = [k for k in order if k in allk]
        o += [k for k in allk if k not in o]
        hid = set(hidden)
        h = [k for k in o if k in hid]
        if len(h) >= len(o):
            h = h[:-1]                          # 至少留一张卡
        self._layout_order = o
        self._layout_hidden = set(h)
        self._custom_layout = bool(h) or o != allk
        self._metric_order = [k for k in o if k not in self._layout_hidden]
        for k in allk:
            cell = self.metrics[k]["cell"]
            self._grid.removeWidget(cell)
            cell.setVisible(k not in self._layout_hidden)
        self._metric_cols = -1                  # 强制 _relayout_metrics 走一遍重排
        self._relayout_metrics()
        QTimer.singleShot(120, self._relayout_metrics_later)

    def _relayout_metrics(self):
        """响应式列数：宽屏 3 列 / 中屏 2 列 / 小屏（800×600 一类）1 列。
        左右并排根本放不下，降到 1 列，高度由整页滚动兜底。"""
        try:
            w = self.page_scroll.viewport().width()
        except (AttributeError, RuntimeError):
            return
        if w <= 0:
            return
        _sc = getattr(self.win, "scale", 1.0) or 1.0
        if w < int(620 * _sc):
            cols = 1
        elif w < int(800 * _sc):
            cols = 2
        else:
            cols = 3
        if cols == self._metric_cols:
            return
        self._metric_cols = cols
        for i, k in enumerate(self._metric_order):
            cell = self.metrics[k]["cell"]
            self._grid.removeWidget(cell)
            self._grid.addWidget(cell, *self._mpos(k, i, cols))
        for c in range(3):
            self._grid.setColumnStretch(c, 1 if c < cols else 0)

    # ---------------- v1.8 UI 参考 A：Win11 设置式分组列表 ----------------
    def _ref_build(self):
        """按 docs/UI参考-A-带温度曲线.png 重做概览可视层（2027-01-02）。

        旧仪表盘（hero / 6 指标卡 / 快捷入口 / 右栏）整块隐藏但**照常跑数据链**
        （定时器、#15 卡片设置、体检、安全读数全部照旧）；新 UI 在 _ref_sync()
        里搬旧控件的文字 + 温度/占用曲线，数据源零改动。
        """
        try:
            self.page_scroll.setVisible(False)
        except Exception:
            pass
        outer = self.layout()
        if outer is None:
            return
        sc = QScrollArea(self)
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(); body.setObjectName("RefBody")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(40, 16, 40, 24); lay.setSpacing(0)
        sc.setWidget(body)
        outer.addWidget(sc, 1)
        self._ref_scroll = sc
        ref = {}
        self._ref = ref
        dark = bool(getattr(self.win, "dark", False))
        icon_col = T.get_color("TEXT2", dark)

        def _icon(name):
            lb = QLabel(); lb.setObjectName("RefIcon"); lb.setFixedSize(20, 20)
            try:
                lb.setPixmap(_UI.pixmap(name, icon_col, 20, 1.5))
            except Exception:
                pass
            return lb

        def make_row(icon_name, title, sub="—", value="", chev=True, click=None, last=False):
            f = _RefRow(click)
            if last:
                f.setProperty("last", "true")
            h = QHBoxLayout(f)
            h.setContentsMargins(16, 9, 16, 9); h.setSpacing(14)
            h.addWidget(_icon(icon_name))
            tv = QVBoxLayout(); tv.setSpacing(3)
            tt = QLabel(title); tt.setObjectName("RefTT")
            ts = QLabel(sub); ts.setObjectName("RefTS"); ts.setWordWrap(True)
            tv.addWidget(tt); tv.addWidget(ts)
            h.addLayout(tv, 1)
            row = {"frame": f, "h": h, "title": tt, "sub": ts}
            if value:
                v = QLabel(value); v.setObjectName("RefVal")
                h.addWidget(v)
                row["val"] = v
            if chev:
                ch = QLabel("›"); ch.setObjectName("RefChev")
                h.addWidget(ch)
                row["chev"] = ch
            return row

        def begin_card():
            f = QFrame(); f.setObjectName("RefCard")
            v = QVBoxLayout(f); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)
            lay.addWidget(f)
            return v

        def glab(t, first=False):
            if not first:
                lay.addSpacing(12)
            lb = QLabel(t); lb.setObjectName("RefGLab")
            lay.addWidget(lb); lay.addSpacing(6)

        # 顶部：面包屑 + 大标题（参考 A；TopBar 在概览页由 app.goto 隐藏）
        crumb = QLabel("系统 › 概览"); crumb.setObjectName("RefCrumb")
        lay.addWidget(crumb)
        h1 = QLabel("系统概览"); h1.setObjectName("RefH1")
        lay.addWidget(h1)
        lay.addSpacing(14)
        # ===== 设备状态 =====
        glab("设备状态", first=True)
        c1 = begin_card()
        r = make_row("performance", "处理器", "—", chev=False,
                     click=lambda: self.win.goto("cputune"))
        sp_cpu = _RefSpark(r["frame"], c1=T.get_color("ACCENT_CPU", dark), c2="#B45309")
        r["h"].addWidget(sp_cpu)
        v = QLabel("—"); v.setObjectName("RefVal"); r["h"].addWidget(v)
        ch = QLabel("›"); ch.setObjectName("RefChev"); r["h"].addWidget(ch)
        c1.addWidget(r["frame"])
        ref.update({"cpu_sub": r["sub"], "cpu_val": v, "spark_cpu": sp_cpu})

        r = make_row("memory", "内存", "—", "—", click=lambda: self.win.goto("performance"))
        c1.addWidget(r["frame"])
        ref.update({"mem_sub": r["sub"], "mem_val": r["val"]})

        r = make_row("gpu", "显卡", "—", chev=False, click=lambda: self.win.goto("gpu"))
        sp_gpu = _RefSpark(r["frame"], c1=T.get_color("OK", dark), c2="#B45309")
        r["h"].addWidget(sp_gpu)
        v2 = QLabel("—"); v2.setObjectName("RefVal"); r["h"].addWidget(v2)
        ch2 = QLabel("›"); ch2.setObjectName("RefChev"); r["h"].addWidget(ch2)
        c1.addWidget(r["frame"])
        ref.update({"gpu_sub": r["sub"], "gpu_val": v2, "spark_gpu": sp_gpu})

        r = make_row("system", "存储", "—", "—", click=lambda: self.win.goto("cleanup"), last=True)
        c1.addWidget(r["frame"])
        ref.update({"disk_sub": r["sub"], "disk_val": r["val"]})

        # ===== 维护 =====
        glab("维护")
        c2 = begin_card()
        r = make_row("goal", "系统体检", "—", chev=False,
                     click=lambda: self.win.goto("healthcheck"))
        pill_lb = QLabel("—"); pill_lb.setObjectName("RefPill")
        r["h"].addWidget(pill_lb)
        ch3 = QLabel("›"); ch3.setObjectName("RefChev"); r["h"].addWidget(ch3)
        c2.addWidget(r["frame"])
        ref.update({"health_sub": r["sub"], "health_pill": pill_lb})

        r = make_row("cleanup", "垃圾清理", "—", "扫描", click=lambda: self.win.goto("cleanup"))
        c2.addWidget(r["frame"]); ref.update({"clean_sub": r["sub"]})

        r = make_row("sliders", "系统优化", "—", "打开", click=lambda: self.win.goto("optimize"))
        c2.addWidget(r["frame"]); ref.update({"opt_sub": r["sub"]})

        r = make_row("tools", "系统快照", "点击查看 / 回滚系统快照", "打开",
                     click=lambda: self.win.goto("snapshot"))
        c2.addWidget(r["frame"])

        r = make_row("performance", "历史趋势", "近 24 小时 CPU / 内存 / 磁盘占用", "查看",
                     click=self._open_trends, last=True)
        c2.addWidget(r["frame"])

        # ===== 外观 =====
        glab("外观")
        c3 = begin_card()
        r = make_row("power", "月光模式", "关闭时为日光（浅色）", chev=False)
        sw = _RefSwitch(r["frame"], checked=dark)
        r["h"].addWidget(sw)
        c3.addWidget(r["frame"])
        sw.toggled.connect(self._ref_on_theme)
        ref.update({"theme_sub": r["sub"], "sw": sw})

        r = make_row("settings", "界面语言", "简体中文",
                     click=lambda: self.win.goto("settings"), last=True)
        c3.addWidget(r["frame"])
        ref.update({"lang_sub": r["sub"]})

        # ===== 底部松手（参考 A 无底部按钮栏：体检/导出入口在「系统体检」行与右键/导出报告已有）
        lay.addStretch(1)
        self._ref_sync()

    def _open_trends(self):
        """历史趋势窗口（H5）：读 state\\trend.jsonl 画 CPU / 内存 / 系统盘折线。"""
        try:
            from pages.trenddlg import TrendDialog
            TrendDialog(self).exec()
        except Exception as e:                 # noqa: BLE001 对话框打不开不能掀翻概览页
            print("[overview] TrendDialog: %r" % (e,))

    def _ref_on_theme(self, on):
        """参考 A 的月光开关：切浅色 / 深色主题。"""
        try:
            self.win.set_theme_mode("dark" if on else "light")
        except Exception:
            pass

    def _ref_sync(self):
        """把旧仪表盘控件的文字同步进参考 A 新 UI（1s 心跳尾部调用；不做任何 IO）。"""
        r = getattr(self, "_ref", None)
        if not r:
            return

        def _t(w):
            try:
                return (w.text() or "").strip()
            except Exception:
                return ""
        try:
            m = self.metrics
            # 处理器
            cv, cu = _t(m["cpu"]["val"]), _t(m["cpu"]["unit"])
            s = (cv + cu) if cv and cv != "—" else "—"
            ct = getattr(self, "_cpu_temp", None)
            try:
                if ct is not None:
                    s += " · %.0f°C" % float(ct)
            except Exception:
                pass
            r["cpu_val"].setText(s)
            _csub = _t(m["cpu"]["meta"])
            if not getattr(self, "_ref_cpu_name", ""):
                try:
                    self._ref_cpu_name = (S.sys_basic() or {}).get("cpu") or ""
                except Exception:
                    self._ref_cpu_name = ""
            if self._ref_cpu_name:
                _csub = self._ref_cpu_name
            r["cpu_sub"].setText(_csub or "—")
            try:
                if cv and cv != "—":
                    r["spark_cpu"].push(float(cv), ct if ct is not None else None)
            except Exception:
                pass
            # 内存
            mv, mu = _t(m["mem"]["val"]), _t(m["mem"]["unit"])
            mp = getattr(self, "mem_pct", None)
            try:
                if mv and mv != "—" and mp is not None:
                    s = "%s GB 已用（%.0f%%）" % (mv, float(mp))
                elif mv and mv != "—":
                    s = "%s %s" % (mv, mu)
                else:
                    s = "—"
            except Exception:
                s = "%s %s" % (mv, mu)
            r["mem_val"].setText(s)
            try:
                _ml = self._mem_line()
                if _ml and _ml != "—":
                    r["mem_sub"].setText(_ml)
            except Exception:
                pass
            # 显卡
            gv, gu, gm = _t(m["gpu"]["val"]), _t(m["gpu"]["unit"]), _t(m["gpu"]["meta"])
            _use, _gt = None, None
            try:
                _uv = getattr(self, "_v_gpu", None)
                if _uv is not None:
                    _use = float(_uv)
            except Exception:
                _use = None
            try:
                if gv and gv != "—":
                    _gt = float(gv)
            except Exception:
                _gt = None
            if _use is not None and _gt is not None:
                r["gpu_val"].setText("%.0f%% · %.0f°C" % (_use, _gt))
            elif _gt is not None:
                r["gpu_val"].setText("%.0f°C" % _gt)
            elif _use is not None:
                r["gpu_val"].setText("%.0f%%" % _use)
            else:
                r["gpu_val"].setText("—")
            try:
                r["spark_gpu"].push(_use, _gt)
            except Exception:
                pass
            try:
                # 显卡副标题显示真实型号（2027-01-02 用户反馈：之前显示成下拉项「GPU0」）
                _gn = str(getattr(self, "gpu_metric_sel", "") or "").strip()
                if not _gn:
                    pk = m["gpu"].get("pick")
                    _gn = ((pk.currentText() if pk is not None else "") or "").strip()
                if _gn and _gn != "—":
                    r["gpu_sub"].setText(_gn)
            except Exception:
                pass
            # 存储
            dv, du, dm = _t(m["diskc"]["val"]), _t(m["diskc"]["unit"]), _t(m["diskc"]["meta"])
            r["disk_val"].setText(("C: %s%%" % dv) if dv and dv != "—" else "—")
            try:
                _dl = self._disk_line()
                if _dl and _dl != "—":
                    r["disk_sub"].setText(_dl)
            except Exception:
                pass
            # 维护 · 系统体检
            r["health_sub"].setText(_t(self.hero_desc) or "—")
            _grade = ""
            try:
                _grade = str((S.last_health_result() or {}).get("grade") or "").strip()
            except Exception:
                _grade = ""
            if _grade:
                r["health_pill"].setText(_grade)
            else:
                hs = _t(self.hero_score)
                r["health_pill"].setText(hs if hs in ("", "—") else hs + " 分")
            # 维护 · 垃圾清理
            r["clean_sub"].setText(_t(self.hub_fts.get("cleanup")) or "—")
            # 维护 · 系统优化（规则数只算一次，读到就填）
            if _t(r["opt_sub"]) in ("", "—"):
                try:
                    rules = S.load_rules() or []
                    applied = S.optimize_applied_list() or []
                    if rules:
                        r["opt_sub"].setText("%d 条规则 · 已配置 %d 项" % (
                            len(rules), len(applied)))
                except Exception:
                    pass
            # 外观
            dark = bool(getattr(self.win, "dark", False))
            sw = r["sw"]
            sw.set_dark(dark)
            if sw.isChecked() != dark:
                sw.setChecked(dark)
            r["theme_sub"].setText("开启后为月光（深色）" if dark else "关闭时为日光（浅色）")
            lang = "zh"
            try:
                lang = str((self.win.settings or {}).get("lang", "zh")).lower()
            except Exception:
                pass
            r["lang_sub"].setText("English" if lang == "en" else "简体中文")
        except Exception:
            pass

    def eventFilter(self, obj, ev):
        """指标卡 / 快捷入口大卡点击直达对应功能页（方案：点卡片直达）。"""
        if ev.type() == QEvent.MouseButtonRelease:
            key = self._card_goto.get(id(obj))
            if key:
                self.win.goto(key)
                return True
        return super().eventFilter(obj, ev)

    def free_mem_all(self):
        """释放内存：释放所有可访问进程的工作集。

        与大页面同一后端：S.release_working_set_all（「CPU 调校」页
        「释放全部进程工作集」调的就是它），不另写一套逻辑。
        ⚠️ 保护规则在 server 侧（protect=True）：跳过本程序、前台窗口进程、
        系统关键进程、<8MB 小进程 —— 保证「正在用的东西不受影响」。
        先 tick() 刷新数字再弹模态 —— 模态会阻塞事件循环，反过来就看不到新数值。
        """
        if not confirm(self, "释放内存",
                       "将释放后台进程的工作集，跳过前台程序、系统关键进程和 8MB 以下的小进程。\n\n"
                       "说明：内存数字会立刻下降，但换出的数据下次访问要从磁盘读回，可能短暂变慢。"):
            return
        self.win.busy("正在释放内存…")

        def done(r):
            r = r or {}
            self.win.idle()
            self.tick()                  # 先刷新数字，再弹模态（模态阻塞事件循环）
            info(self, "已释放 %d 个进程的工作集。\n\n"
                       "保护跳过 %d 个（前台程序 / 系统关键进程 / 小进程）\n"
                       "无权限跳过 %d 个"
                       % (r.get("done", 0), r.get("protected", 0),
                          r.get("skipped", 0)), "内存清理完成")

        Tasks.run(self, S.release_working_set_all, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _load_net_rates(self):
        """2s 一次：当前上网网卡的实时收发速率（名称/链路/上下行，不做 ICMP 探测）。
        """
        if not page_active(self):
            return
        Tasks.run(self, S.net_info, self._got_net_rates,
                  on_fail=lambda *_: self._net_unread())

    def _net_unread(self):
        mt = self.metrics.get("ping")
        if mt is not None:
            mt["sub"].setText("网卡信息读取不到")

    def _got_smart(self, rows):
        """物理磁盘健康（SMART）结果：磁盘卡 tooltip 用。非管理员时温度/通电时间为 None。"""
        self._smart = rows or []

    def _got_net_rates(self, d):
        d = d or {}
        self._net = d
        items = d.get("items") or []
        # 网卡名单变了才重建下拉（每秒重建会闪）；填完再按 net_sel 取值
        sig = tuple((x.get("name"), x.get("up")) for x in items)
        if sig != getattr(self, "_net_names_sig", None):
            self._net_names_sig = sig
            pick = (self.metrics.get("ping") or {}).get("pick")
            if pick is not None:
                pick.blockSignals(True)
                pick.clear()
                for x in items:
                    pick.addItem(self._net_pick_label(x), x.get("name"))
                ix = pick.findData(self.net_sel)
                if ix < 0:
                    ix = 0
                if items:
                    pick.setCurrentIndex(ix)
                    self.net_sel = pick.itemData(ix)
                pick.blockSignals(False)
        if self.net_sel:
            cur = next((x for x in items if x.get("name") == self.net_sel), None) \
                  or (d.get("primary") or {})
        else:
            cur = d.get("primary") or {}
            if not cur and items:
                cur = items[0]
        # primary 只有静态字段（名称/类型/链路），实时速率在 items 里 —— 按名字合并
        hit = next((x for x in items if x.get("name") == cur.get("name")), None) or {}
        if hit:
            cur = dict(cur)
            for _k in ("rx_mbps", "tx_mbps", "link_mbps", "up", "kind", "desc"):
                if hit.get(_k) is not None:
                    cur[_k] = hit.get(_k)
        self._net_cur = cur
        self._netdiag_ft()     # 网络诊断卡脚注跟着网卡数据一起刷新（2s）
        mt = self.metrics.get("ping")
        if mt is None or not cur.get("name"):
            return
        rx, tx = cur.get("rx_mbps"), cur.get("tx_mbps")
        if rx is None and tx is None:
            _nm = short_hw_name(cur.get("name") or "")
            if not cur.get("up", True):
                mt["sub"].setText("%s · 未连接" % _nm)
            elif d.get("warming"):
                mt["sub"].setText("%s · 采样准备中…" % _nm)
            else:
                # 该网卡没有 PDH 计数器（虚拟 / RNDIS 共享常见）：明确告知，别一直转圈
                mt["sub"].setText("%s · 无实时采样" % _nm)
            return
        total = float(rx or 0) + float(tx or 0)          # Mbps
        mt["tween"].to(total)
        mt["spark"].push(total)                           # 与数字同口径（Mbps）
        mt["sub"].setText(short_hw_name(cur.get("name") or "网络"))

    # ---------- 概览报告 ----------
    _REPORT_METRICS = (("cpu", "处理器占用"), ("mem", "内存已用"), ("gpu", "显卡温度"),
                       ("diskc", "磁盘占用"), ("ping", "网络速率"), ("trash", "垃圾待清理"))
    _REPORT_SI = (("sys", "操作系统"), ("cpu", "处理器"), ("mem", "内存"),
                  ("gpu", "显卡"), ("up", "运行时长"))
    _REPORT_SEC = (("defender", "Defender 实时保护"), ("update", "Windows 更新"),
                   ("firewall", "防火墙"), ("uac", "UAC"))

    def export_report(self):
        """概览报告：把页面已读到的结果导出成单文件 HTML（不新起任何探测）。"""
        try:
            _dir = os.path.join(os.path.expanduser("~"), "Desktop")
            if not os.path.isdir(_dir):
                _dir = os.path.expanduser("~")
            _name = "win系统工具箱概览报告-%s.html" % time.strftime("%Y%m%d-%H%M")
            path, _ = QFileDialog.getSaveFileName(self, "导出概览报告",
                                                  os.path.join(_dir, _name),
                                                  "HTML 报告 (*.html)")
        except Exception:
            return
        if not path:
            return
        try:
            html = self._report_html()
            with open(path, "w", encoding="utf-8") as f:
                f.write(html)
        except OSError as e:
            return warn(self, "导出失败", "写入文件失败：\n%s" % e)
        info(self, "报告已导出",
             "已保存到：\n%s\n\n可以直接用浏览器打开，或按 Ctrl+P 打印成 PDF。" % path)

    def _report_html(self):
        """概览报告 HTML：浅色、单文件、内联样式，打印友好。"""
        def esc(v):
            return (str(v if v not in (None, "") else "—")
                    .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

        def row(k, v):
            return ('<tr><th>%s</th><td>%s</td></tr>' % (esc(k), esc(v)))

        _score = self.hero_score.text()
        _desc = self.hero_desc.text()
        _notes = []

        # 指标卡
        _mt = []
        for k, label in self._REPORT_METRICS:
            m = self.metrics.get(k) or {}
            _v = (m.get("val").text() if m.get("val") is not None else "—")
            _u = (m.get("unit").text() if m.get("unit") is not None else "")
            _meta = (m.get("sub").text() if m.get("sub") is not None else "")
            if _v in ("—", ""):
                _cell = esc(_meta) if _meta else "—"      # 没数值就只显示说明，别出「— —」
            else:
                _cell = "%s %s%s" % (esc(_v), esc(_u),
                                     ("（%s）" % _meta) if _meta else "")
            _mt.append(row(label, _cell))

        # 系统信息
        _si = [row(label, (self.si_rows.get(k).text() if self.si_rows.get(k) is not None else "—"))
               for k, label in self._REPORT_SI]

        # 磁盘分区 + 健康
        _dk = []
        for x in (getattr(self, "_all_disks", None) or []):
            _dk.append(row((x.get("drive") or "?").rstrip("\\/"),
                           "共 %s · 已用 %.0f%% · 剩 %s" % (
                               fmt_bytes(x.get("total") or 0),
                               float(x.get("percent") or 0),
                               fmt_bytes(x.get("free") or 0))))
        _sm = []
        for x in (getattr(self, "_smart", None) or []):
            # ⚠️ 读不到磨损（health_pct=None）时**一个档位都不给、也不给任何提示**：
            # 此时的 verdict 只是 WMI HealthStatus 推出来的「良好 / 注意」，那是
            # 系统自己判断的，不是我们从盘上测到的数据 —— 不能拿它冒充健康度。
            # 档位统一由下面「健康度 %d%% · 档位（磨损 %d%%）」那一行带出（只出现一次）；
            # 读不到就彻底安静，和磁盘卡 tooltip、概览折线行三处口径保持一致。
            _bits = []
            for _k in ("media", "bus"):
                if x.get(_k):
                    _bits.append(x[_k])
            if x.get("temp") is not None:
                _bits.append("%.0f °C" % float(x["temp"]))
            if x.get("hours") is not None:
                _bits.append("通电 %d 小时" % int(x["hours"]))
            # 按 CrystalDiskInfo 的口径说「健康度」（= 100 − 磨损）：用户关心的是
            # 「还能用多久」，而不是「已经磨掉多少」；磨损值留在括号里便于对照。
            if x.get("health_pct") is not None:
                _trend = ""
                _dl = x.get("hist_delta")
                if _dl is not None and abs(int(_dl)) >= 1:
                    # 负数 = 健康度在往下走（磨损累积），正数一般只是维修/换盘
                    _trend = "，%d 天内 %+d%%" % (int(x.get("hist_span_d") or 1), int(_dl))
                _bits.append("健康度 %d%% · %s（磨损 %d%%%s）"
                             % (int(x["health_pct"]), x.get("verdict") or "—",
                                int(x.get("wear") or 0), _trend))
            elif x.get("wear") is not None:
                _w = int(x["wear"])
                _bits.append("磨损 %d%%（剩 %d%%）" % (_w, max(0, 100 - _w)))
            # 读不到磨损（既没有 health_pct 也没有 wear）时**什么都不加**：
            # 不写「良好」这类档位，也不写「以管理员运行可读」这种提示 ——
            # 用户的要求是「没有读到数据就不要自己判断 / 不要显示」。
            if x.get("spare") is not None:
                _bits.append("备件 %d%%" % int(x["spare"]))
            if x.get("media_err"):
                _bits.append("介质错误 %d" % int(x["media_err"]))
            # ATA 直读独有的两项（0xC5 / 0xC6）：待映射 = 读不稳但还没替换，
            # 不可校正 = 连离线扫描都读不出来。有值就必须让用户看见。
            if x.get("pending"):
                _bits.append("待映射扇区 %d" % int(x["pending"]))
            if x.get("uncorr"):
                _bits.append("不可校正 %d" % int(x["uncorr"]))
            if x.get("predict_fail"):
                # 这个标记是**全局**的（MSStorageDriver_FailurePredictStatus 的
                # InstanceName 对不上物理盘号），所以写明「某块盘」，别让人以为每块都坏了
                _bits.append("SMART 预测失败（某块盘）")
            _sm.append(row(x.get("name") or "磁盘", " · ".join(_bits)))

        # 安全状态
        _sec = []
        for k, label in self._REPORT_SEC:
            p = (self.sec_pills or {}).get(k)
            _sec.append(row(label, p.text() if p is not None else "—"))

        # 垃圾待清理：只读「本次运行」的实时统计（`Win._junk_live`），三态显示。
        # **不**回落到 settings["last_clean"] —— 那是上次扫描/清理留下的历史记录，
        # 报告里写它就成了「把上一次的数据当成现在」，正是要修的 bug。
        _js, _lv = self._junk_state()
        if _js == "pending":
            _trash = "正在统计…"
        elif _js == "failed":
            _trash = "统计失败"
        else:
            _trash = "%s · %d 项 · %s" % (_lv.get("ts") or "—",
                                          _lv.get("n") or 0,
                                          fmt_bytes(_lv.get("total") or 0))

        # 健康结论 → 建议项
        if _desc and "良好" not in _desc:
            _notes.append(_desc)
        try:
            if int(float(str(_score).strip())) < 80:
                _notes.append("健康分偏低（%s），建议按上面的异常项逐条处理。" % _score)
        except (TypeError, ValueError):
            pass

        _css = """
body{font-family:"Segoe UI","Microsoft YaHei",sans-serif;background:#F5F7FA;color:#111;
     margin:0;padding:28px;line-height:1.6}
.wrap{max-width:860px;margin:0 auto;background:#fff;border:1px solid #E3E8EF;
      border-radius:12px;padding:28px 30px}
h1{font-size:22px;margin:0 0 4px}
.mut{color:#6B7280;font-size:12px}
.score{font-size:40px;font-weight:800;color:#2563EB;line-height:1}
.card{border:1px solid #E3E8EF;border-radius:10px;padding:14px 16px;margin-top:18px}
.card h2{font-size:14px;margin:0 0 10px;color:#374151}
table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;color:#6B7280;font-weight:500;width:150px;padding:5px 0;
   vertical-align:top}
td{padding:5px 0;border-bottom:1px dashed #EEF2F7}
tr:last-child td{border-bottom:none}
.note{background:#FFF8E6;border:1px solid #F5D98B;border-radius:8px;
      padding:10px 14px;margin-top:16px;font-size:13px}
footer{color:#9CA3AF;font-size:11px;margin-top:22px;text-align:center}
"""
        return """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>win系统工具箱 概览报告</title><style>%s</style></head><body><div class="wrap">
<h1>系统概览报告</h1><div class="mut">生成时间 %s · win系统工具箱 v%s · %s</div>
<div class="card"><h2>健康评分</h2>
<div class="score">%s</div><div class="mut" style="margin-top:6px">%s</div></div>
<div class="card"><h2>实时指标</h2><table>%s</table></div>
<div class="card"><h2>系统信息</h2><table>%s</table></div>
<div class="card"><h2>磁盘分区</h2><table>%s</table></div>
%s
<div class="card"><h2>安全状态</h2><table>%s</table></div>
<div class="card"><h2>垃圾待清理</h2><table>%s</table></div>
%s
<footer>本报告由 win系统工具箱 生成，全部为只读检测结果；未修改系统任何设置。</footer>
</div></body></html>""" % (
            _css, time.strftime("%Y-%m-%d %H:%M"), esc(APP_VER),
            esc(getattr(self.win, "_host", "") or ""),
            esc(_score), esc(_desc), "".join(_mt), "".join(_si), "".join(_dk),
            ('<div class="card"><h2>磁盘健康（SMART）</h2><table>%s</table></div>'
             % "".join(_sm)) if _sm else "",
            "".join(_sec),
            row("本次统计", _trash),
            ('<div class="note"><b>建议</b><br>%s</div>'
             % "<br>".join(esc(x) for x in _notes)) if _notes else "")

    def _set_card_tip(self, key, html):
        """卡片级悬停提示写全卡：卡片本体 + 数字/单位/说明/走势线（子控件不给会吞提示）。"""
        mt = self.metrics.get(key)
        if not mt:
            return
        for w in (mt.get("cell"), mt.get("val"), mt.get("unit"),
                  mt.get("meta"), mt.get("spark")):
            if w is not None:
                w.setToolTip(html)

    def _refresh_card_tips(self):
        """资源监测 6 张卡的悬停提示：具体硬件参数（每秒拼字符串，开销可忽略）。"""
        # ---- CPU ----
        _t = getattr(self, "_cpu_temp", None)
        _fr = ("%.2f GHz" % (self._cpu_mhz / 1000.0)) if self._cpu_mhz else "未知"
        self._set_card_tip("cpu",
            "<b>处理器</b><br>%s<br>%s　基准 %s<br>当前占用 %.0f%%%s"
            % (getattr(self, "_cpu_full", "") or "读取中…",
               getattr(self, "_cpu_base", "") or "—", _fr,
               float(getattr(self, "_v_cpu", 0) or 0),
               ("<br>实时温度 %.0f °C（ACPI / WMI 热区）" % _t) if _t is not None
               else "<br>实时温度：该硬件未提供"))
        # ---- 内存 ----
        try:
            _m = S.mem_status()
            _rows = ["<b>内存</b>",
                     "已用 %s / 共 %s（%d%%）" % (
                         fmt_bytes(_m.ullTotalPhys - _m.ullAvailPhys),
                         fmt_bytes(_m.ullTotalPhys), _m.dwMemoryLoad),
                     "可用 %s" % fmt_bytes(_m.ullAvailPhys)]
            if _m.ullTotalPageFile:
                _rows.append("提交 %s / %s" % (
                    fmt_bytes(_m.ullTotalPageFile - _m.ullAvailPageFile),
                    fmt_bytes(_m.ullTotalPageFile)))
            _mods = getattr(self, "_mem_mods", None) or []
            if _mods:
                _agg = {}
                for x in _mods:
                    _k = (x.get("capacity"), x.get("speed"), x.get("type"),
                          x.get("manufacturer"))
                    _agg[_k] = _agg.get(_k, 0) + 1
                for (cap, spd, typ, man), cnt in _agg.items():
                    _rows.append("内存条 %s %s %s %s%s" % (
                        fmt_bytes(cap) if cap else "", typ or "",
                        ("%d MHz" % spd) if spd else "",
                        S.vendor_cn(man) or "", (" ×%d" % cnt) if cnt > 1 else ""))
            self._set_card_tip("mem", "<br>".join(_rows))
        except Exception:
            pass
        # ---- GPU ----
        _gpus = getattr(self, "_gpus", None) or []
        _sel = next((g for g in _gpus if g.get("name") == self.gpu_metric_sel), None)
        if _sel is None and _gpus:      # 兜底：没选定就取独显（其次第一块）
            _dgs = [g for g in _gpus if is_dgpu(g.get("name"))]
            _sel = max(_dgs or _gpus, key=lambda g: (g.get("util") or 0))
        if _sel is not None:
            _nm = _sel.get("name") or ""
            _vb = (getattr(self, "_vram", None) or {}).get(_nm) or 0
            _rows = ["<b>显卡</b>", _nm,
                     "%s%s" % ("独显" if is_dgpu(_nm) else "核显",
                               ("　显存 %s" % fmt_bytes(_vb)) if _vb else "")]
            _rows.append("占用 %.0f%%%s" % (
                float(_sel.get("util") or 0),
                ("　温度 %.0f °C" % _sel["temp"]) if _sel.get("temp") is not None else ""))
            if len(_gpus) > 1:
                _rows.append("本机共 %d 块显卡（卡片标题旁下拉可切换）" % len(_gpus))
            self._set_card_tip("gpu", "<br>".join(_rows))
        # ---- 磁盘（整盘汇总：所有分区合起来算占用）----
        _ds = getattr(self, "_all_disks", None) or []
        if _ds:
            _tot = sum(int(x.get("total") or 0) for x in _ds)
            _free = sum(int(x.get("free") or 0) for x in _ds)
            try:
                _pct = 100.0 * (_tot - _free) / _tot
            except ZeroDivisionError:
                _pct = 0.0
            _rows = ["<b>全部磁盘</b>",
                     "总容量 %s　已用 %s（%.0f%%）" % (
                         fmt_bytes(_tot), fmt_bytes(_tot - _free), _pct),
                     "剩余 %s　共 %d 个分区" % (fmt_bytes(_free), len(_ds))]
            _va = getattr(self, "_v_disk", None)
            if _va is not None:
                _rows.append("实时活动率 %.0f%%" % float(_va))
            # 物理磁盘健康（SMART）：健康状态/介质/总线/温度/通电时长/磨损
            _sm = getattr(self, "_smart", None) or []
            if _sm:
                _rows.append("　")
                _rows.append("<b>磁盘健康</b>")
                for x in _sm[:6]:
                    # 读不到磨损时不给「良好」这类档位（见上面概览报告的说明）：
                    # verdict 是 WMI HealthStatus 推出来的，不是测得的数据。
                    # 有数据时档位由下面「健康度 %d%% · 档位（磨损 %d%%）」带出，
                    # 这里再拼一次就会出现「良好 … 健康度 87% · 良好」的重复。
                    _bits = []
                    for _k in ("media", "bus"):
                        if x.get(_k):
                            _bits.append(x[_k])
                    _line = short_hw_name(x.get("name") or "磁盘")[:22]
                    if _bits:
                        _line += "　%s" % " · ".join(_bits)
                    if x.get("temp") is not None:
                        _line += "　%.0f °C" % float(x["temp"])
                    if x.get("hours") is not None:
                        _line += "　通电 %d 小时" % int(x["hours"])
                    if x.get("health_pct") is not None:
                        _line += "　健康度 %d%% · %s（磨损 %d%%）" % (
                            int(x["health_pct"]), x.get("verdict") or "—",
                            int(x.get("wear") or 0))
                    elif x.get("wear") is not None:
                        _w = int(x["wear"])
                        _line += "　磨损 %d%%（剩 %d%%）" % (_w, max(0, 100 - _w))
                    if x.get("spare") is not None:
                        _line += "　备件 %d%%" % int(x["spare"])
                    # SMART 关键属性：介质错误（NVMe 介质错误 / ATA 0x05 重映射）、
                    # 待映射（ATA 0xC5）、不可校正（ATA 0xC6）。磁盘卡 tooltip 是用户
                    # 最常看的地方，这三项必须和概览报告同步显示（两份代码各写一次）。
                    if x.get("media_err"):
                        _line += "　介质错误 %d" % int(x["media_err"])
                    if x.get("pending"):
                        _line += "　待映射 %d" % int(x["pending"])
                    if x.get("uncorr"):
                        _line += "　不可校正 %d" % int(x["uncorr"])
                    _rows.append(_line)
            self._set_card_tip("diskc", "<br>".join(_rows))
        else:
            _hd = getattr(self, "_hero_disk", None)
            if _hd and _hd[1]:
                try:
                    _pct = (1.0 - float(_hd[0]) / float(_hd[1])) * 100.0
                except (ZeroDivisionError, TypeError):
                    _pct = 0.0
                self._set_card_tip("diskc",
                    "<b>磁盘</b><br>共 %s　已用 %.0f%%<br>剩余 %s<br>（清单读取中…）"
                    % (fmt_bytes(_hd[1]), _pct, fmt_bytes(_hd[0])))
        # ---- 网络（当前上网网卡的名称与参数，不做探测）----
        _nc = getattr(self, "_net_cur", None) or {}
        if _nc.get("name"):
            try:
                _lm = float(_nc.get("link_mbps") or 0)
            except (TypeError, ValueError):
                _lm = 0.0
            _rx = _nc.get("rx_mbps")
            _tx = _nc.get("tx_mbps")
            _rows = ["<b>当前网卡</b>",
                     _nc.get("name") or "—",
                     "类型 %s%s" % (_nc.get("kind") or "以太网",
                                   ("　链路 %s" % fmt_linkspeed(_lm)) if _lm else ""),
                     "下行 %s　上行 %s" % (fmt_rate(_rx), fmt_rate(_tx))]
            if not _nc.get("up", True):
                _rows.append("状态 未连接")
            self._set_card_tip("ping", "<br>".join(_rows))
        else:
            self._set_card_tip("ping", "<b>网络</b><br>网卡信息读取中…")
        # ---- 垃圾待清理 ----
        self._set_card_tip("trash", self._trash_tip_html())

    def _got_pwact(self, r):
        """当前生效电源计划名 → 快捷入口「电源管理」卡脚注。
        直接显示又长又难看 —— 按 GUID 换成中文名。"""
        r = r or {}
        nm = (r.get("name") or "").strip()
        _g = (r.get("guid") or "").lower()
        if ("%" in nm) or ("powrprof" in nm.lower()) or ("dll," in nm.lower()):
            nm = {"8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "高性能",
                  "381b4222-f694-41f0-9685-ff5bb260df2e": "平衡",
                  "a1841308-3541-4fab-bc81-f71556f20b4a": "节能",
                  "e9a42b02-d5df-448d-aa00-03f14749eb61": "卓越性能"}.get(_g, "系统内置计划")
        self._pw_name = nm
        ft = (getattr(self, "hub_fts", None) or {}).get("power")
        if ft is not None:
            ft.setText("当前 %s" % (self._pw_name or (r.get("error") or "读取不到")))

    def _junk_state(self):
        """本次运行的垃圾统计状态 → `(state, data)`，state 只有三种。
        """
        d = getattr(self.win, "_junk_live", None)
        if not isinstance(d, dict):
            return "pending", {}
        if d.get("failed"):
            return "failed", d
        return "ok", d

    def _trash_tip_html(self):
        """「垃圾待清理」卡的悬停提示（与卡片数字同一状态源，不会各说一套）。"""
        state, lv = self._junk_state()
        if state == "pending":
            return ("<b>垃圾待清理</b><br>正在统计…"
                    "<br>点卡片进入清理页可立即扫描")
        if state == "failed":
            return ("<b>垃圾待清理</b><br>统计失败（可能是权限或磁盘忙）"
                    "<br>点卡片进入清理页重试")
        _cats = ("　%d 类" % lv["cats"]) if lv.get("cats") else ""
        return ("<b>垃圾待清理</b><br>本次统计 %s<br>%d 项 · 共 %s%s"
                "<br>点卡片进入清理页"
                % (lv.get("ts") or "—", lv.get("n") or 0,
                   fmt_bytes(lv.get("total") or 0), _cats))

    def _hub_ft_refresh(self):
        """快捷入口脚注 + 「垃圾待清理」卡：内存读本次实时统计，零开销。
        所以**必须幂等**：`NumberTween.to()` 自带「变化不可感知就直接落值」的
        判断（见 ui_widgets.NumberTween），重复喂同一个值不会来回闪。

        """
        fts = getattr(self, "hub_fts", None) or {}
        state, lv = self._junk_state()
        mt = self.metrics.get("trash")
        if mt is None:
            return
        ft = fts.get("cleanup")
        if state == "ok":
            _tot = int(lv.get("total") or 0)
            # 数字与单位都取自 fmt_bytes —— 与 tooltip / 概览报告**同一个来源**，
            # 否则会出现「卡上 0.0 MB、提示里 0 B」这种同一件事两种单位。
            # fmt_bytes 的 B 档用整数（"0 B"），KB/MB/GB 用一位小数。
            _num, _unit = fmt_bytes(_tot).split(" ")
            mt["unit"].setText(_unit)
            if _unit == "B":
                # 字节数走整数直写：NumberTween 的格式器是 "%.1f"，会把 0 写成
                # "0.0"，与 fmt_bytes 的 "0 B" 对不上。to(None) 先停动画并清掉
                # 内部当前值（下次进 KB 档时不会从旧值滑过来），再直写文字。
                mt["tween"].to(None)
                mt["val"].setText(_num)
            else:
                mt["tween"].to(float(_num))
            mt["sub"].setText((" · ".join(
                [x for x in ("%d 项" % (lv.get("n") or 0),
                             ("%d 类" % lv["cats"]) if lv.get("cats") else "") if x])))
            _g = _tot / 1024.0 ** 3
            mt["spark"].push(min(_g if _g >= 1.0 else _g * 1024.0, 10.0))
            if ft is not None:
                ft.setText("本次统计 %s · %s" % (lv.get("ts") or "—",
                                                 fmt_bytes(_tot)))
        elif state == "failed":
            # 统计失败：既不填 0（会被当成「没垃圾」），也不沿用旧值
            mt["unit"].setText("")
            mt["tween"].to(None)          # to(None) = 停动画并显示「—」
            mt["sub"].setText("统计失败 · 点卡片重试")
            if ft is not None:
                ft.setText("统计失败 · 点卡片重试")
        else:
            # 还没统计完：显示占位符 —— **不能** tween 到 0，「0 B」会被当成
            # 「没有垃圾可清理」，那是另一种撒谎（用户以为干净了）。
            mt["unit"].setText("")
            mt["tween"].to(None)          # to(None) = 停动画并显示「—」
            mt["sub"].setText("正在统计 · 点卡片立即扫描")
            if ft is not None:
                ft.setText("正在统计… · 点卡片立即扫描")
        # 悬停提示与数字同源：一次刷新到位，否则预扫完成后数字变了、
        # tooltip 还停在「正在统计…」（两份代码各写一遍必踩）。
        self._set_card_tip("trash", self._trash_tip_html())
        _ngpus = len(getattr(self, "_gpus", None) or [])
        ftg = fts.get("gpuspoof")
        if ftg is not None and _ngpus:
            ftg.setText("检测到 %d 块显卡 · 改名可还原" % _ngpus)
        self._netdiag_ft()

    def _netdiag_ft(self):
        """「网络诊断」卡脚注：当前上网网卡名（诊断动作本身在 network 页）。"""
        ftn = (getattr(self, "hub_fts", None) or {}).get("netdiag")
        if ftn is None:
            return
        _nc = getattr(self, "_net_cur", None) or {}
        _nm = _nc.get("name")
        if _nm:
            ftn.setText("当前 %s" % short_hw_name(_nm))
        elif getattr(self, "_net_names_sig", None) is None:
            ftn.setText("正在读取…")
        else:
            ftn.setText("未连接")

    def _sec_work(self):
        d = u = fw = ua = None
        try:
            d = S.defender_status()
        except Exception:
            pass
        try:
            u = S.update_status()
        except Exception:
            pass
        try:
            fw = S.firewall_status()
        except Exception:
            pass
        try:
            ua = S.uac_status()
        except Exception:
            pass
        return d, u, fw, ua

    def _got_sec(self, r):
        d, u, fw, ua = r
        def _set(k, txt, name):
            p = self.sec_pills.get(k)
            if p is None:
                return
            p.setText(txt); p.setObjectName(name)
            _st = p.style(); _st.unpolish(p); _st.polish(p)
            # 状态标签文案会变长（"已暂停" → "已按预期关闭"）：把最小宽同步到
            # 新文字需要的宽度（含 QSS padding），否则被行内布局压扁显示不全。
            try:
                p.setMinimumWidth(0)
                p.setMinimumWidth(p.sizeHint().width())
            except Exception:
                pass
        off = (d or {}).get("effectively_off")
        if off is True:
            _set("defender", "已按预期关闭", "PillOk")
        elif off is False:
            _set("defender", "实时保护运行中", "PillErr")
        else:
            _set("defender", "读取不到", "Pill")
        paused = (u or {}).get("paused")
        if paused is True:
            _set("update", "已暂停", "PillOk")
        elif paused is False:
            _set("update", "未暂停", "PillWarn")
        else:
            _set("update", "读取不到", "Pill")
        if fw is True:
            _set("firewall", "已开启", "PillOk")
        elif fw is False:
            _set("firewall", "有配置被关闭", "PillErr")
        else:
            _set("firewall", "读取不到", "Pill")
        if ua is True:
            _set("uac", "已开启", "PillOk")
        elif ua is False:
            _set("uac", "已关闭", "PillWarn")
        else:
            _set("uac", "读取不到", "Pill")
        # hero 健康分（v1.6 对齐效果图）：防火墙/UAC 参与扣分
        self._fw_ok = fw if isinstance(fw, bool) else None
        self._ua_ok = ua if isinstance(ua, bool) else None
        self._update_hero()

    def _got_featprobe(self, rows):
        """概览页「功能自检」入口：汇总 feature_probe 结果为一句健康度。"""
        rows = rows or []
        if not rows:
            return
        usable = sum(1 for r in rows if r.get("state") in ("ok", "need_reboot"))
        unavail = len(rows) - usable
        lb = getattr(self, "_feat_label", None)
        if lb is None:
            return
        if unavail:
            lb.setText("功能自检：%d 项可用 · %d 项不可用（点进查看原因）" % (usable, unavail))
            lb.setObjectName("PillWarn")
        else:
            lb.setText("功能自检：%d 项全部可用" % usable)
            lb.setObjectName("PillOk")
        _st = lb.style(); _st.unpolish(lb); _st.polish(lb)

    def _update_hero(self):
        """hero 健康分卡：体检完显示最新体检得分；体检中显示「体检中」。"""
        if not hasattr(self, "hero_score"):
            return
        last = S.last_health_result()

        # ---- 状态药丸照常更新（概览页实时状态，与体检口径无关）----
        hp = self.hero_pills["disk"]
        dfree = getattr(self, "_hero_disk", None)
        pct = None
        if dfree and dfree[1]:
            try:
                pct = dfree[0] / dfree[1] * 100.0
            except ZeroDivisionError:
                pct = 100.0
            hp.setText("%s 剩 %s" % (self._hero_disk_name, fmt_bytes(dfree[0])))
            hp.setObjectName("PillWarn" if pct < 20 else "PillOk")
        else:
            hp.setText("磁盘待读取"); hp.setObjectName("Pill")
        # hero 药丸没有行标签，必须带主语（右栏安全状态卡有标签所以可以简写）
        _subjects = {"defender": "Defender", "update": "Windows 更新"}
        for k in ("defender", "update"):
            p = self.sec_pills.get(k)
            if p is not None:
                hpx = self.hero_pills[k]
                hpx.setText("%s%s" % (_subjects[k],
                                      ("：" + p.text()) if p.text() not in ("…", "") else p.text()))
                hpx.setObjectName(p.objectName())
        for hpx in self.hero_pills.values():
            _st = hpx.style(); _st.unpolish(hpx); _st.polish(hpx)

        # ---- 分数与结论：体检优先，否则轻量估算 ----
        if last and last.get("score") is not None:
            self.hero_score.setText(str(int(last["score"])))
            n = len(last.get("issues") or [])
            self.hero_desc.setText(
                "体检 %d 分（%s）· %s"
                % (int(last["score"]), last.get("grade") or "-",
                   ("发现 %d 个问题" % n) if n else "未发现明显问题"))
            self.hero_desc.setToolTip(
                "显示的是最近一次「体检」得分（与体检页同一口径）。\n"
                "进入「体检」页点「重新体检」可刷新。\n"
                "点下方指标卡可跳到对应功能页。")
            return

        # 未体检（打开时的自动体检还没跑完）：不出分，显示「体检中」
        self.hero_score.setText("—")
        self.hero_desc.setText("正在体检，完成后显示健康分…")
        self.hero_desc.setToolTip(
            "打开时自动体检中，完成后会显示最新健康分。\n"
            "点下方指标卡可跳到对应功能页。")

    def _on_metric_pick(self, key):
        """指标卡上的下拉：显卡选 GPU0/GPU1…，网络选本机某张网卡。"""
        pick = self.metrics.get(key, {}).get("pick")
        if pick is None:
            return
        val = pick.currentData() or ""
        if key == "gpu":
            self.gpu_metric_sel = val
            self.tick_perf()          # 立即按新选显卡重画
        else:
            self.net_sel = val
            self._apply_net_selection()

    def _tick_uptime(self):
        """运行时长本地推算：不再向系统重读，数值依旧在走（写在「详细信息」首行）。"""
        if self._up_base is None:
            return
        txt = fmt_uptime(self._up_base[0] + (time.time() - self._up_base[1]))
        # 右栏窄：统一去空格；超过 1 天时分钟无意义，把「xx分」整段去掉（tooltip 有全量）
        if txt:
            txt = re.sub(r"\s", "", txt)
            if "天" in txt:
                txt = re.sub(r"\d+分$", "", txt)
        if txt and txt != self._up_txt:
            self._up_txt = txt
            self._render_sys_line()
            row = self.si_rows.get("up")
            if row is not None:
                row.setText(txt)

    def _render_sys_line(self):
        """详细信息表首行：操作系统 · 运行时长 · 当前用户。"""
        if self._sys_line is None:
            return
        up = self._up_txt or ""
        parts = [self._os_txt,
                 ("已运行 %s" % up) if up else "",
                 ("用户 %s" % self._user) if self._user else "",
                 self._host]
        self._sys_line.setText(" · ".join([p for p in parts if p]) or "—")
        self._sys_line.setToolTip(self._sys_tip)
    
    def tick(self):
        """1s 心跳：CPU / 内存 / 网络 —— 数值全部走补间，避免每秒硬跳。"""
        if not page_active(self):
            return
        try:
            self._tick_uptime()      # 运行时长本地推算（放在 try 内防止意外抛出中断心跳）
            m = S.mem_status()
            cpu = S.cpu_percent()
            pct = (m.ullTotalPhys - m.ullAvailPhys) * 100.0 / m.ullTotalPhys
            self.mem_pct = pct
            row = self.si_rows.get("mem")
            if row is not None:
                row.setText("%.1f/%.1f GB" % ((m.ullTotalPhys - m.ullAvailPhys) / 1024.0 ** 3,
                                             m.ullTotalPhys / 1024.0 ** 3))
            # 「内存清理」卡片复用同一份 mem_status，不额外采样
            if getattr(self, "memc_lab", None) is not None:
                self.memc_lab.setText("内存占用 %.1f%%（%.1f / %.1f GB）" % (
                    pct, (m.ullTotalPhys - m.ullAvailPhys) / 1024.0 ** 3,
                    m.ullTotalPhys / 1024.0 ** 3))
                fit_wrap_height(self.memc_lab)
                self.memc_bar.setValue(int(round(pct)))
            self._v_cpu, self._v_mem = cpu, pct          # 雷达图用

            # 网络：上下行合计（Mbps）—— 渲染在 _paint_net（tick 与网卡选择共用）

            mt = self.metrics["cpu"]
            mt["tween"].to(cpu)
            mt["spark"].push(cpu)

            mt = self.metrics["mem"]
            _used = m.ullTotalPhys - m.ullAvailPhys
            mt["tween"].to(_used / 1024.0 ** 3)          # 大数字=已用 GB（方案的 11.2 / 32 GB）
            mt["unit"].setText("/ %s" % fmt_bytes(m.ullTotalPhys))
            _mods = getattr(self, "_mem_mods", None) or []
            if _mods:
                _typ = (_mods[0].get("type") or "").strip()
                mt["sub"].setText("%d 条%s" % (len(_mods), (" " + _typ) if _typ else "内存条"))
            _mtip = self._mem_tip(m)
            for _w in (mt["val"], mt["sub"]):
                if _w is not None:
                    _w.setToolTip(_mtip)
            mt["spark"].push(_used / 1024.0 ** 3)   # 与数字同口径（GB），别画百分比
            # 雷达卡已按方案移出概览页：不再有 _update_radar 调用（方法保留兼容旧引用）
            self._refresh_card_tips()      # 卡片级悬停提示：具体硬件参数
        except Exception:
            pass
        try:
            self._ref_sync()               # 参考 A 新 UI 跟着旧数据链刷新
        except Exception:
            pass
    def _paint_net(self):
        """v1.7 网络速率卡已按方案改为「网络延迟」卡，本方法只留空桩 ——
        旧链路（_apply_net_selection / _got_net）还会调到这里，不能再碰 metrics["net"]。"""
        return

    def _update_radar(self):
        """把五项占用率喂给「性能状态」雷达，并刷新三条结论式状态。
        """
        radar = getattr(self, "radar", None)
        if radar is None:
            return
        cpu = float(getattr(self, "_v_cpu", 0) or 0)
        mem = float(getattr(self, "_v_mem", 0) or 0)
        gpu = getattr(self, "_v_gpu", None)
        dsk = getattr(self, "_v_disk", None)
        cur = self._net_cur or {}
        try:
            link = float(cur.get("link_mbps") or 0)
        except (TypeError, ValueError):
            link = 0.0
        rx, tx = (self._net_rx or 0.0), (self._net_tx or 0.0)
        if link > 0:
            netpct = min(100.0, (rx + tx) * 100.0 / link)
        else:
            netpct = 30.0 if (rx + tx) > 0 else 0.0        # 无协商速率时按「有流量」兜底
        radar.set_values([cpu, mem, gpu or 0, dsk or 0, netpct])

        # 卡片里的三行状态文字已删，这里只负责雷达

    def _si_static(self):
        """右栏「系统信息」卡静态行（refresh 时机更新；内存/开机时长在 tick 里跟新）。"""
        rows = getattr(self, "si_rows", None)
        if not rows:
            return
        # 右栏窄，长名字会换三行，把整页高度顶出去；全名在 tooltip 里
        _t = self._os_txt or "—"
        _parts = [x.strip() for x in _t.split(" · ") if x.strip()]
        if _parts and _parts[0].startswith("Windows "):
            _parts[0] = "Win" + _parts[0][len("Windows "):].split(" ")[0]
        _parts = [x for x in _parts if not x.endswith("位")]   # 位数进 tooltip
        rows["sys"].setText(" ".join(_parts) or "—")
        rows["sys"].setToolTip(
            (self._sys_tip or self._os_txt or "")
            + (("\n屏幕缩放 %s" % self._scl_txt) if self._scl_txt else ""))
        if getattr(self, "_oem", ""):
            rows["sys"].setToolTip(self._oem)
        # 处理器型号：完整型号名，宽度不够由 fit_kv_text 先缩字号（不再用怪缩写）
        fit_kv_text(rows["cpu"], self._cpu_model or self._cpu_base or "—")

    def _mem_tip(self, m=None):
        """内存格子的悬停参数：物理内存 / 提交 / 虚拟内存 / 内存条明细。"""
        try:
            m = m or S.mem_status()
        except Exception:
            return ""
        tot, avail = m.ullTotalPhys, m.ullAvailPhys
        rows = [("物理内存", "%s / %s" % (fmt_bytes(tot - avail), fmt_bytes(tot))),
                ("可用", "%s （使用率 %d%%）" % (fmt_bytes(avail), m.dwMemoryLoad))]
        if m.ullTotalPageFile:
            rows.append(("提交", "%s / %s" % (
                fmt_bytes(m.ullTotalPageFile - m.ullAvailPageFile),
                fmt_bytes(m.ullTotalPageFile))))
        agg = {}                       # 同型号的条子合并成一行 ×N
        for x in (getattr(self, "_mem_mods", None) or []):
            key = (x.get("capacity"), x.get("speed"), x.get("type"), x.get("manufacturer"))
            agg[key] = agg.get(key, 0) + 1
        for (cap, spd, typ, man), cnt in agg.items():
            rows.append(("内存条", "%s %s %s（%s）%s"
                         % (fmt_bytes(cap) if cap else "", typ or "",
                            ("%d MHz" % spd) if spd else "",
                            S.vendor_cn(man) or "未知品牌",
                            (" × %d" % cnt) if cnt > 1 else "")))
        w = max(len(k) for k, _ in rows)
        return "\n".join("%s  %s" % (k.ljust(w), v) for k, v in rows)

    def tick_perf(self):
        """1s 心跳：温度 / GPU / 磁盘（服务端 PDH 实时采样）+ 刷新右侧设备卡片。"""
        if not page_active(self):
            return
        # 热节流低频检查（60 秒一次，异步，不阻塞心跳）
        _now = time.time()
        if _now - self._throttle_last > 60:
            self._throttle_last = _now
            self._check_throttle()

        def clear_box(box):
            while box.count():
                it = box.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()

        def make_disk_row(box, name):
            """磁盘行：名称 + 利用率条 + 「读 x / 写 y」，一行放完。"""
            row = QWidget()
            rl = QHBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(8)
            lb = QLabel(name); lb.setObjectName("Muted")
            pb = QProgressBar(); pb.setRange(0, 100)
            pb.setValue(0)
            pb.setTextVisible(False); pb.setObjectName("Disk")
            io = QLabel("读 —   写 —"); io.setObjectName("Mono")
            io.setMinimumWidth(168)
            io.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            rl.addWidget(lb, 0); rl.addWidget(pb, 1); rl.addWidget(io, 0)
            box.addWidget(row)
            return {"row": row, "bar": pb, "io": io}

        def got(d):
            gpu_agg, disk_agg, ct, gt = d["gpu"], d["disk"], d["cpu_temp"], d["gpu_temp"]
            # ---- 主指标：显卡（下拉可选 GPU0 / GPU1 …；默认独显）----
            gpus = d.get("gpus") or []
            named = [g for g in gpus if g.get("name")]
            self._gpus = named
            gsig = tuple(g.get("name") for g in named)
            if gsig != self._gpu_names_sig:
                self._gpu_names_sig = gsig
                # 下拉已按方案删除，但默认选中仍要定下来（tooltip 与卡片主值都靠它）
                if named and not any(g.get("name") == self.gpu_metric_sel for g in named):
                    _dgs0 = [g for g in named if is_dgpu(g["name"])]
                    self.gpu_metric_sel = (_dgs0 or named)[0].get("name")
                pick = self.metrics["gpu"].get("pick")
                if pick is not None:
                    pick.blockSignals(True)
                    pick.clear()
                    for i, g in enumerate(named):
                        pick.addItem("GPU%d" % i, g.get("name"))
                    ix = pick.findData(self.gpu_metric_sel)
                    if ix < 0:                     # 没选过 → 默认独显（其次第一块）
                        dgs = [i for i, g in enumerate(named) if is_dgpu(g["name"])]
                        ix = dgs[0] if dgs else 0
                        if named:
                            self.gpu_metric_sel = named[ix].get("name")
                    if named:
                        pick.setCurrentIndex(ix)
                    pick.blockSignals(False)
                self._render_detail_gpu()
                self._hub_ft_refresh()   # 显卡数到齐了，快捷入口脚注跟着刷新

            mt = self.metrics["gpu"]
            shown = next((g for g in named if g.get("name") == self.gpu_metric_sel), None)
            if shown is None and named:
                dgs = [g for g in named if is_dgpu(g["name"])]
                shown = max(dgs or named, key=lambda g: (g.get("util") or 0))
            # 右栏「显卡」行（方案 .kv）：默认独显名
            _si_gpu = self.si_rows.get("gpu")
            if _si_gpu is not None and named:
                _d = [g for g in named if is_dgpu(g["name"])]
                _full = (_d or named)[0]["name"]
                # 完整型号名（"RTX 3050 Laptop GPU"）：型号词一个都不删。
                # 右栏值列现在吃满整行剩余宽度；还放不下就由 fit_kv_text 逐级缩字号
                # （12→11→10px），最后才按整词省略 —— 绝不再缩写成 "RTX 3050L"。
                self._si_gpu_full = gpu_model_short(_full)
                fit_kv_text(_si_gpu, self._si_gpu_full)   # 内含 setToolTip(全名)
            if shown is None:
                # 一块都没枚举出来：退回聚合值（老行为）
                mt["tween"].to(gpu_agg)
                mt["unit"].setText("%")
                mt["sub"].setText("未检测到显卡")
            else:
                u = shown.get("util")
                tp = shown.get("temp")
                if tp is not None:              # 主值=温度（方案：45 °C 独显 · 已改名）
                    mt["unit"].setText("°C")
                    mt["tween"].to(tp)
                else:                            # 温度读不到 → 如实回落到占用率
                    mt["unit"].setText("%")
                    mt["tween"].to(u or 0)
                hot = tp if tp is not None else u
                if hot is not None:      # 单次没采到就别喂 0，否则折线出假毛刺
                    mt["spark"].push(hot)
                mt["sub"].setToolTip("%s%s" % (shown["name"],
                                               ("\n共 %d 块显卡" % len(named))
                                               if len(named) > 1 else ""))
                clk = shown.get("clk")
                mem_clk = shown.get("mem_clk")
                _clk_spark = mt.get("clk_spark")
                if _clk_spark is not None and clk is not None:
                    _clk_spark.push(clk)     # 核心频率走势（MHz）
                freq = ""
                if clk is not None:
                    freq = "%d MHz" % clk
                    if mem_clk is not None:
                        freq += " / %d MHz 显存" % mem_clk
                mt["sub"].setText(" · ".join(
                    [x for x in ("独显" if is_dgpu(shown["name"]) else "核显",
                                 ("%d%%" % u) if u is not None else "",
                                 freq) if x]))

            # ---- 主指标：处理器（meta 在下面尾部统一写：GHz · 核线程 · 温度）----
            self._cpu_temp = ct

            # ---- 磁盘活动聚合值挂到卡片标题右侧 ----
            self.diskio_val.setText("读写活跃 %s" % (fmt_pct(disk_agg)
                                                if disk_agg is not None else "—"))

            # per-disk activity bars（含读写速率）—— 同样复用控件
            disks = d.get("disks") or []
            dsig = tuple(dk.get("name") or "Disk%d" % i for i, dk in enumerate(disks))
            if dsig != self._disk_rows_sig:
                self._disk_rows_sig = dsig
                clear_box(self.diskact_box)
                self._disk_rows = []
                for i, dk in enumerate(disks):
                    full = dk.get("name") or ("磁盘%d" % i)
                    # 服务端给的名字形如「0 C: D:」——行首只留序号，盘符已在「存储」里
                    ref = make_disk_row(self.diskact_box,
                                        "磁盘%s" % (full.split(" ")[0] or i))
                    ref["row"].setToolTip("物理磁盘 %s" % full)
                    self._disk_rows.append(ref)
            for ref, dk in zip(self._disk_rows, disks):
                u = dk.get("util")
                ref["bar"].setValue(int(u) if u is not None else 0)
                _cls(ref["bar"], u, "Disk")
                ref["io"].setText("读 %s   写 %s" % (fmt_mbps(dk.get("read_mbps")),
                                                   fmt_mbps(dk.get("write_mbps"))))

            # 每块物理磁盘的「已用 / 总」：物理盘名形如 "0 C: D:"，按盘符首字母对回分区汇总
            _parts = getattr(self, "_all_disks", None) or []
            # SMART 结果按**物理磁盘号**建索引：盘名第一段就是 PhysicalDrive 号，
            # 与 disk_smart() 的 dev 字段一一对应（不能按盘符对，一个物理盘可能多分区）。
            _sm_by_dev = {}
            for _s in (getattr(self, "_smart", None) or []):
                try:
                    _sm_by_dev[int(_s.get("dev"))] = _s
                except (TypeError, ValueError):
                    pass
            _lines = []
            _fulls = []      # 完整版（已用/总 + 健康）→ 只进 tooltip
            for _dk in disks:
                _letters = [c for c in (_dk.get("name") or "").upper() if c.isalpha()]
                if not _letters:
                    continue
                _num = (_dk.get("name") or "0").split(" ")[0]
                _tot = _used = 0
                for x in _parts:
                    if ((x.get("drive") or "")[:1].upper()) in _letters:
                        _tot += int(x.get("total") or 0)
                        _used += int(x.get("used") or 0)
                if _tot:
                    _tag = "/".join(_letters) or _num      # C/D、E —— 用户认盘符不认磁盘号
                    # 卡内只放「盘符: 百分比」单行 —— 四块盘时 "394/448GB" 这种写完要折
                    # 成 3~4 行，把卡片挤爆（用户反馈过）。完整容量与健康度放进 tooltip：
                    # 信息不丢，只是默认不占版面。
                    _pct = int(round(_used * 100.0 / max(1, _tot)))
                    _line = "%s: %d%%" % (_tag, _pct)
                    # 健康度：只显示真读到的磨损百分比（health_pct）。
                    # 读不到磨损就完全不显示健康度（连档位也不给）—— 避免用
                    # WMI 的 Healthy 冒充"测得的数据"，那是系统自己判断的，
                    # 不是我们从盘上读出来的。
                    _sm = _sm_by_dev.get(int(_num) if _num.isdigit() else -1)
                    _full = "%s: %d/%dGB" % (_tag, _used // 1024 ** 3, _tot // 1024 ** 3)
                    if _sm:
                        _hp = _sm.get("health_pct")
                        if _hp is not None:
                            _full += " · 健康 %d%%" % int(_hp)
                    _lines.append(_line)
                    _fulls.append(_full)
            _sig = tuple(_lines)
            if _sig != getattr(self, "_disk_lines_sig", None):
                self._disk_lines_sig = _sig
                self._disk_line_items = list(_lines)   # 存原始条目：卡宽变化时重排
                self._disk_line_full = list(_fulls)    # 完整信息（含容量）→ tooltip
                # 排版（分几行 / 行距 / 最小高度）统一在 _fit_disk_lines 里做 ——
                # 一行塞不下时它按可用宽度装箱，两行之间是 1.5 倍行距（不再粘连）
                self._fit_disk_lines()

            self._v_gpu, self._v_disk = gpu_agg, disk_agg
            # 磁盘卡的折线只画占用率（refresh 里 push）；活动率只进 tooltip ——
            # 混着画会出现「数字不动、线在跳」的错位（磁盘活动率 ≠ 分区占用率）

            # CPU meta（宽度受限：GHz 等静态信息进 tooltip，行上只留核心/温度）
            base = getattr(self, "_cpu_base", "")
            sub_cpu = self.metrics["cpu"]["sub"]
            _cores = getattr(self, "_cpu_cores", "") or base
            _parts = [x for x in (_cores, ("%.0f°C" % ct) if ct is not None else "") if x]
            # ⚠️ meta 是**右对齐**的：超宽时 Qt 裁的是左边 —— 「12核/16线程 · 91°C」
            # 会显示成「核/16线程 · 91°C」（首二字被吃掉）。卡窄时就只留核心数：
            # 「12核 · 91°C」，完整写法进 tooltip。
            _full = " · ".join(_parts) or "—"
            _brief = _full
            if "线程" in _cores:
                _short_cores = _cores.split("核")[0] + "核"
                _brief = " · ".join([x for x in (_short_cores,
                                                 ("%.0f°C" % ct) if ct is not None else "") if x])
            sub_cpu.setText(_brief)
            sub_cpu.setToolTip(_full)
            sub_cpu.setToolTip("%s\n%s · 基准 %s\n温度取决于硬件与驱动支持（CPU 走 ACPI/WMI 热区）"
                               % (getattr(self, "_cpu_full", "") or "",
                                  base, ("%.2f GHz" % (self._cpu_mhz / 1000.0))
                                  if self._cpu_mhz else "—"))
            if ct is not None:
                col = (T.get_color("ERR", self.win.dark) if ct >= 85 else
                       T.get_color("WARN", self.win.dark) if ct >= 75 else "")
                sub_cpu.setStyleSheet(("color: %s;" % col) if col else "")
            else:
                sub_cpu.setStyleSheet("")
        # 1s 一次，失败不能弹框（否则每秒一个警告）
        Tasks.run(self, S.perf_stats, got,
                  on_fail=lambda *_: None)  # 刻意静默：1 秒轮询，不能弹框

    def _check_throttle(self):
        """低频检查 CPU 热节流事件，检测到降频才显示提醒（不弹窗）。"""
        def got(r):
            r = r or {}
            if r.get("count"):
                self.lb_throttle.setText(
                    "⚠ 检测到 CPU 热节流：最近 5 分钟 %d 次（最近 %s）。"
                    "CPU 因温度/功耗限制降频，建议检查散热与电源。"
                    % (r.get("count"), r.get("latest") or "未知"))
                self.lb_throttle.setVisible(True)
            else:
                self.lb_throttle.setVisible(False)
        Tasks.run(self, lambda: S.thermal_throttle_recent(5), got,
                  on_fail=lambda m: self.lb_throttle.hide())

    def refresh(self):
        # 安全状态：会话缓存读一次（defender_status 起 PowerShell 慢，不随每秒 tick）；
        # 失败也可见 —— 药丸变「读取不到」，不算静默失败点
        Tasks.run_cached(self, "sec", self._sec_work, self._got_sec,
                         on_fail=lambda *_: self._sec_unread())
        # 当前生效电源计划名（快捷入口脚注用；纯注册表只读，会话内一次）
        Tasks.run_cached(self, "pwact", S.power_active_snapshot, self._got_pwact)
        # 打开时自动体检：后台跑一次 6 类只读检查，跑完 hero 健康分自动切换为
        # 最新体检得分（health_scan 内部会更新 _LAST_HEALTH 缓存）。
        Tasks.run_cached(self, "autoscan",
                         lambda: S.health_scan(weights=health_weights_get(self.win.settings)),
                         lambda r: self._update_hero(),
                         on_fail=lambda m: None)  # 刻意静默：打开时自动体检，失败不打扰
        # 功能自检：会话内跑一次（慢，2~3s），更新顶部「功能健康度」入口
        Tasks.run_cached(self, "featprobe", S.feature_probe, self._got_featprobe,
                         on_fail=lambda m: None)  # 刻意静默：后台探测，失败不打扰
        def got(d):
            # ---- 处理器（详细信息「处理器」行 + 指标卡副标题）----
            self._cpu_base = "%d 核 / %d 线程" % (d["cores"], d["logical"])
            self._cpu_cores = "%d核/%d线程" % (d["cores"], d["logical"])
            self._cpu_mhz = d.get("base_mhz") or 0
            self._cpu_model = short_cpu_name(d["cpu"] or "")
            self._cpu_full = d["cpu"] or ""
            self._cpu_temp = None
            self._set_detail("cpu", "%s （%s）" % (self._cpu_full or self._cpu_model or "—",
                                                  self._cpu_base))
            cpu_mt = self.metrics["cpu"]
            cpu_mt["sub"].setText(self._cpu_model or self._cpu_base)
            cpu_mt["sub"].setToolTip(
                "%s\n%s · 基准 %s\n温度取决于硬件与驱动支持（CPU 走 ACPI/WMI 热区，N 卡走 nvidia-smi）"
                % (d["cpu"] or "", self._cpu_base, fmt_ghz(self._cpu_mhz)))
            self.metrics["gpu"]["sub"].setText("温度不可读")

            # ---- 系统行：操作系统 · 运行时长 · 当前用户（合一行，省高度）----
            _os = d["os"]
            _rel = _os.get("release") or ""
            _bits = "64 位" if "64" in (_os.get("arch") or "") else "32 位"
            _cap = _os["caption"] or "—"
            if _cap.lower().startswith("microsoft "):
                _cap = _cap[10:]
            self._os_txt = " · ".join([x for x in (_cap, _rel, _bits) if x])
            self._sys_tip = _os.get("caption") or ""
            self._user = d["user"] or ""
            self._host = d["host"] or ""
            try:
                self._up_base = (float(d["uptime"]), time.time())
            except (TypeError, ValueError):
                self._up_base = None
            self._up_txt = ""
            self._tick_uptime()
            self._si_static()

            # ---- 存储：细条 + 统一强调色（只在快满时转警示，避免一排彩虹条）----
            self._all_disks = d.get("disks") or []      # 全部分区（磁盘卡 tooltip 用）
            while self.disk_box.count():
                it = self.disk_box.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            for x in d["disks"]:
                row = QWidget()
                rl = QVBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
                h = QHBoxLayout(); h.setSpacing(8)
                a = QLabel(x["drive"]); a.setObjectName("KVVal")
                b = QLabel("余 %s / %s" % (fmt_bytes(x["free"]), fmt_bytes(x["total"])))
                b.setObjectName("KVSub")
                h.addWidget(a); h.addStretch(1); h.addWidget(b)
                pb = QProgressBar(); pb.setRange(0, 100); pb.setValue(int(x["percent"]))
                pb.setTextVisible(False)
                # 统一强调色；只有真的快满（>90%）才转警示红 —— 一排彩虹条最像 AI 生成
                if x["percent"] > 90:
                    pb.setObjectName("Err")
                rl.addLayout(h); rl.addWidget(pb)
                self.disk_box.addWidget(row)
            self.disk_box.addStretch(1)   # 盘少的机器：行贴顶，别让卡片中段空一大块
            # 「磁盘」指标卡：整盘汇总（所有分区合起来算占用，不是单个分区）
            _dtot = sum(int(x.get("total") or 0) for x in d["disks"])
            _dfree = sum(int(x.get("free") or 0) for x in d["disks"])
            _dc = self.metrics.get("diskc")
            if _dc is not None and _dtot:
                try:
                    _dpct = 100.0 * (_dtot - _dfree) / _dtot
                except ZeroDivisionError:
                    _dpct = 0.0
                _dpct = max(0.0, min(100.0, _dpct))
                _dc["tween"].to(_dpct)
                _dc["unit"].setText("%")
                _dc["sub"].setText("剩 %s" % fmt_bytes(_dfree))
                _dc["sub"].setToolTip("总容量 %s · 总剩余 %s · %d 个分区"
                                      % (fmt_bytes(_dtot), fmt_bytes(_dfree),
                                         len(d["disks"])))
                _dc["spark"].push(_dpct)
            elif _dc is not None:
                _dc["sub"].setText("未检测到磁盘")
            # hero 磁盘药丸（v1.6）：取第一个盘（一般是系统盘）的余量参与健康分
            if d["disks"]:
                _x0 = d["disks"][0]
                self._hero_disk = (_x0.get("free") or 0, _x0.get("total") or 0)
                self._hero_disk_name = (_x0.get("drive") or "系统盘").rstrip("\\/") or "系统盘"
            self._update_hero()
            self._hub_ft_refresh()

        def _info():
            b = S.sys_basic()
            return {"os": {"caption": b["caption"], "version": b["version"], "arch": b["arch"],
                           "release": b.get("release") or "",      # 24H2 / 25H2
                           "build_full": b.get("build_full") or ""},  # 26200.9168
                    "cpu": b["cpu"], "cores": b["cores"], "logical": b["logical"],
                    "base_mhz": b.get("base_mhz") or 0,            # CPU 标称基准频率
                    "disks": S.disks(), "uptime": S.uptime_seconds(),
                    "boot": S.boot_time(),
                    "host": S.socket.gethostname(), "user": os.environ.get("USERNAME", "")}
        # 读一遍就够：系统信息 / 磁盘清单第一次进来时读全，之后怎么切页都不再重读
        Tasks.run_cached(self, "info", _info, got)
        # 网卡信息（会话内一次，纯只读）：磁盘/网络卡的 tooltip 要显示网卡名与链路
        # 网卡信息（会话内一次，纯只读）：磁盘/网络卡的 tooltip 要显示网卡名与链路
        Tasks.run_cached(self, "netinfo", S.net_info, self._got_net_rates)
        # 物理磁盘健康（SMART）：磁盘卡 tooltip 用，60s 缓存，非管理员时温度/通电时间为 None
        Tasks.run_cached(self, "smart", S.disk_smart, self._got_smart)
        # 主板 / 显示器 / 内存条 / 物理磁盘 / 声卡都要起 WMI 查询，延后 2.5 秒再跑：
        # 首屏那批已经有 5~7 个子进程，再挤进来一批，弱机上就是"一打开整机卡住"
        QTimer.singleShot(2500, self._load_hw_info)

    # ---- 硬件标识：延后加载，避开启动那一波并发 ----
    def _load_hw_info(self):
        """主板 / 显示器 / 内存条 / 物理磁盘 / 声卡 / 显存 —— 都是"读一次就够"的静态信息。
        """
        def _hw():
            return {"board": S.baseboard(), "monitors": S.monitors(),
                    "modules": S.memory_modules(), "extra": S.hw_extra(),
                    "vram": S.gpu_vram()}
        Tasks.run_cached(self, "hw", _hw, self._fill_hw,
                         on_fail=lambda m: self.load_fail(
                             self.lb_hw_fail, "硬件信息", m))

    # ---------- 「详细信息」表：一行一个主题，值可多行 ----------
    def _refit_details(self):
        """硬件信息到齐后再整体校正一次「详细信息」各行高度。
        所以数据到了必须自己再量一次 —— 此时布局已稳定、宽度是真实值。

        """
        try:
            fit_labels(self)
        except Exception:
            pass

    def _set_detail(self, key, text):
        lb = self._detail.get(key)
        if lb is None:
            return
        text = text or "—"
        if lb.text() == text:       # 没变就不写，避免每秒重排
            return
        lb.setText(text)
        fit_label(lb)               # 按当前宽度重算高度：折行后网格若按 sizeHint
                                    # 分配会把行压扁（实测 14px 一行），文字被裁

    def _fill_hw(self, d):
        d = d or {}
        _bb = d.get("board") or {}
        self._oem = S.vendor_cn(_bb.get("manufacturer") or "") or ""
        self._detail["board"].setToolTip(
            "%s\n%s" % (_bb.get("manufacturer") or "", _bb.get("product") or ""))
        self._set_detail("board", _bb.get("label") or "—")

        # 显示器：真屏逐条列出；型号被伪造成 HDMI2.0 / DP 这类接口名的**虚拟屏**
        # 不再静默丢弃 —— 末尾如实汇总一行。否则用户被投屏软件"多出来一块屏"困扰，
        # 会以为是本工具读错了（实情是虚拟显示器驱动伪造了 EDID）。
        mons = d.get("monitors") or []
        self._mons = mons

        def _is_virtual(m):
            return (m.get("name") or "").strip().lower().startswith(
                ("hdmi", "dp", "dvi", "vga", "displayport", "generic"))

        real = [m for m in mons if not _is_virtual(m)]
        fake = [m for m in mons if _is_virtual(m)]
        _lines = [self._mon_line(m) for m in (real or mons[:1])]
        if fake:
            _lines.append("另有 %d 个虚拟显示设备：%s" % (
                len(fake),
                "、".join("%s%s" % (m.get("name") or "?",
                                    (" %s 英寸" % m["inch"]) if m.get("inch") else "")
                         for m in fake[:3])))
        self._set_detail("mon", "\n".join(_lines) or "—")

        self._mem_mods = d.get("modules") or []
        self._vram = d.get("vram") or {}
        self._ex = d.get("extra") or {}

        QTimer.singleShot(0, lambda: self._refit_details())
        self._set_detail("mem", self._mem_line())
        self._set_detail("disk", self._disk_line())
        self._set_detail("sound", self._sound_line())
        self._render_detail_gpu()
        self._render_detail_net()

    @staticmethod
    def _mon_line(m):
        """显示器一行：型号 [面板厂 PNP] （尺寸英寸），对齐效果图排版。"""
        nm = m.get("name") or m.get("pnp") or "—"
        pnp, ven = m.get("pnp") or "", m.get("vendor") or ""
        tag = ("[%s %s]" % (ven, pnp)).strip() if (ven or pnp) else ""
        inch = ("（%s 英寸）" % m["inch"]) if m.get("inch") else ""
        return " ".join([x for x in (nm, tag, inch) if x])

    def _mem_line(self):
        """内存一行：品牌 总容量 类型 频率 （单条 + 单条）。"""
        mods = self._mem_mods or []
        if not mods:
            return "—"
        total = sum((x.get("capacity") or 0) for x in mods)
        x0 = mods[0]
        sticks = [fmt_bytes(x.get("capacity") or 0) for x in mods]
        parts = [S.vendor_cn(x0.get("manufacturer") or "") or "",
                 fmt_bytes(total) if total else "",
                 x0.get("type") or "",
                 ("%sMHz" % x0["speed"]) if x0.get("speed") else "",
                 ("（%s）" % " + ".join(sticks)) if len(sticks) > 1 else ""]
        return " ".join([p for p in parts if p]) or "—"

    @staticmethod
    def _cap(n):
        """磁盘容量按「整 GB / TB」显示（512GB / 1024GB）—— 对齐系统信息工具的惯例。"""
        try:
            n = float(n or 0)
        except (TypeError, ValueError):
            return ""
        if n <= 0:
            return ""
        return ("%.0f TB" % (n / 1e12)) if n >= 1e12 else ("%.0f GB" % (n / 1e9))

    def _disk_line(self):
        """磁盘：物理盘型号 + 容量，一块一行（对齐效果图）。"""
        ds = (self._ex or {}).get("disks") or []
        if not ds:
            return "—"
        out = []
        for x in ds:
            sz = self._cap(x.get("size"))
            iface = (x.get("iface") or "").upper()
            pre = "USB " if iface == "USB" else ""
            out.append("%s%s%s" % (pre, (x.get("model") or "").strip(),
                                   ("（%s）" % sz) if sz else ""))
        return "\n".join(out) or "—"

    def _sound_line(self):
        """声卡：滤掉虚拟音频设备（Steam / 网易 / 虚拟声卡），一块一行。"""
        ss = (self._ex or {}).get("sounds") or []
        skip = ("virtual", "steam streaming", "wave extensible", "voice",
                "vb-audio", "broadcast", "智音技术", "虚拟")
        real = [x for x in ss if not any(k in (x.get("name") or "").lower()
                                         or k in (x.get("name") or "")
                                         for k in skip)]
        use = real or ss[:2]
        return "\n".join((x.get("name") or "").strip() for x in use) or "—"

    def _render_detail_gpu(self):
        """显卡：每块卡一行 —— 型号（显存 / 整机厂商）。"""
        gpus = self._gpus or []
        if not gpus:
            return
        out = []
        for g in gpus:
            nm = g.get("name") or ""
            mem = (self._vram or {}).get(nm) or 0
            # ⚠️ 读不到（核显/虚拟显示适配器）就保持 0，**不要**退回 WMI AdapterRAM：
            # 核显的 AdapterRAM 报的是「专用保留值」（Intel 核显实测 2GB），兜底会把
            # 核显误报成「2GB 独显」，与 gpu_vram 里「核显=共享内存、不报显存」矛盾。
            bits = []
            if mem:
                g = mem / 1073741824.0
                bits.append(("%.1f GB" % g) if abs(g - round(g)) > 0.05
                            else ("%.0f GB" % round(g)) if g >= 1
                            else ("%.0f MB" % (mem / 1048576.0)))
            if self._oem:
                bits.append(self._oem)
            out.append("%s%s" % (nm, ("（%s）" % " / ".join(bits)) if bits else ""))
        self._set_detail("gpu", "\n".join(out) or "—")

    def _render_detail_net(self):
        """网卡：真实网卡逐条列出（虚拟网卡 / 蓝牙 PAN / 加速器 TAP 不算）。"""
        d = self._net or {}
        items = d.get("items") or []
        if not items:
            return
        out = []
        for x in items:
            nm = (x.get("desc") or x.get("name") or "").strip()
            out.append("%s%s" % (nm, "" if x.get("up") else "（未连接）"))
        self._set_detail("net", "\n".join(out) or "—")

    def do_trim(self):
        if not confirm(self, "整理内存",
                       "将对所有占用 >8MB 的进程执行 SetProcessWorkingSetSize(-1,-1)，把工作集换出。\n\n"
                       "说明：内存数字会立刻下降，但换出的数据下次访问要从磁盘读回，可能反而变慢。"):
            return
        Tasks.run(self, S.trim_all,
                  lambda r: info(self, "已整理 %d / %d 个进程。\n\n"
                                       "（其余为系统进程或权限不足，已跳过）" % r))

    # ---- 网络指标卡：可切换本机在用的不同网卡 ----
    def _load_net(self):
        """后台取一次网卡信息（含每张网卡各自的实时速率）。"""
        if not page_active(self):
            return          # 停在别的页面 / 窗口最小化时不必每秒起线程
        Tasks.run(self, S.net_info, self._got_net,
                  on_fail=lambda *_: None)  # 刻意静默：1 秒轮询，不能弹框

    @staticmethod
    def _net_pick_label(x):
        icon = "📶" if (x.get("kind") == "WiFi") else "🔌"
        return "%s %s" % (icon, x.get("name") or "网络")

    def _got_net(self, d):
        d = d or {}
        self._net = d
        items = d.get("items") or []
        # 网卡名单变了才重建下拉（每秒重建会闪）
        sig = tuple(x.get("name") for x in items)
        if sig != self._net_names_sig:
            self._net_names_sig = sig
            pick = (self.metrics.get("net") or {}).get("pick")   # v1.7 网卡下拉已删，恒 None
            if pick is not None:
                pick.blockSignals(True)
                pick.clear()
                for x in items:
                    pick.addItem(self._net_pick_label(x), x.get("name"))
                ix = pick.findData(self.net_sel)
                if ix < 0:
                    ix = 0
                if items:
                    pick.setCurrentIndex(ix)
                    self.net_sel = pick.itemData(ix)
                pick.blockSignals(False)
        self._render_detail_net()
        self._apply_net_selection()

    def _apply_net_selection(self):
        """把选中的那张网卡的速率算出来（不再单独起线程）。"""
        d = self._net or {}
        items = d.get("items") or []
        cur = next((x for x in items if x.get("name") == self.net_sel), None)
        primary = d.get("primary") or {}
        if cur is None:
            cur = primary
        self._net_cur = cur
        rx, tx = cur.get("rx_mbps"), cur.get("tx_mbps")
        if not items:                      # 没有 items（老路径）：退回主网卡的聚合值
            rx, tx = d.get("rx_mbps"), d.get("tx_mbps")
        # 首轮 PDH 建立期间（warming）没有样本，此时保持 None，
        # 让指标卡显示「准备中」而不是误导性的 0.00 Mbps
        if rx is None and tx is None and d.get("warming"):
            self._net_rx = None
            self._net_tx = None
        else:
            self._net_rx = rx if rx is not None else 0.0
            self._net_tx = tx if tx is not None else 0.0
        self._paint_net()      # 只刷网络卡；不再调 tick()（曾致 CPU 采样窗口撕裂）
