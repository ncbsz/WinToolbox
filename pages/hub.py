# -*- coding: utf-8 -*-
"""清理与诊断（工具中心）页面。
"""

import os
import time
import queue
from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QCheckBox, QComboBox,
                               QSpinBox, QLineEdit, QTableWidget,
                               QTableWidgetItem, QFrame, QScrollArea,
                               QGridLayout, QMenu, QProgressBar, QSizePolicy)
from ui_base import native_file_menu, open_power_control, set_startup, show_file_properties
import theme as T
import server as S
from ui_base import (Page, Tasks, ScanCtl, warn, info, confirm, batch_run,
                     copy_text, reveal_in_explorer, file_icon, safety_confirm,
                     plain_name, attach_reveal, attach_row_menu)
from ui_kit import (btn, card, notice, pill, make_table, fill_table, picked_key,
                    diff_fill_table, fmt_bytes, fmt_pct, fmt_mbps, fmt_rate,
                    fmt_linkspeed, fmt_uptime, fmt_temp, fmt_ghz, SortItem,
                    _sort_num, select_all_button, is_dgpu, gpu_short)
from ui_widgets import NumberTween, BarTween, Sparkline, HueBar, page_active, restyle, _cls, _set, _rich_text_lines, _rich_text_height, fit_label
from pages.dialogs import BootDialog, BsodDialog, EventLogDialog
# TOOLS 搬到了 pages/hub_tools.py（纯数据、零 import）：启动期建搜索索引需要它，
# 但那时不该为了拿它把 pages.dialogs 整条链拉进来。这里 import 回来保持
# `ToolHubPage.TOOLS` 这个类属性可访问（审计有三条断言读它）。
from pages.hub_tools import TOOLS as _HUB_TOOLS
import ui_icons as _UI
from ui_kit import style_menu

def _hub_icon_pix(name, size=22, win=None, tint=None):
    """自绘图标 key → QPixmap，不是图标 key 就返回 None。

    tint 是主题令牌名（"OK" / "WARN" / "ERR" / "ACCENT_MEM" …）：给了就用域色，
    没给退到 TEXT2。为什么要域色：纯灰图标和标题白字撞在一起会「糊」成一片，
    彩色能把图标和文字拉开（原来 emoji 就是靠颜色区分辨识的）。
    """
    try:
        if name not in _UI._DRAW:
            return None
        dark = bool(getattr(win, "dark", True))
        pal = T.palette(dark) or {}
        col = (pal.get(tint) if tint else None) or pal.get("TEXT2") or pal.get("TEXT") or "#c9d1dc"
        return _UI.pixmap(name, col, size, 2.0)
    except Exception:
        return None


# 工具中心 7 格的图标域色（语义分组）：
#   清理类=绿(OK) / 系统类=蓝(MEM)·青(NET)·深蓝(DISK) / 诊断类=橙(WARN)·红(ERR) / 组件=绿(GPU)
_TOOL_TINT = {
    "cleanup": "OK",
    "regtool": "ACCENT_MEM",
    "systool": "ACCENT_DISK",
    "policies": "ACCENT_NET",
    "bsod": "ERR",
    "evtlog": "WARN",
    "unlock": "ACCENT_GPU",
    "deepclean": "OK",
    "contextmenu": "ACCENT_MEM",
    "driveruninstall": "ACCENT_GPU",
}


class ToolHubPage(Page):
    """「清理与诊断」大类：一行三个格子，点进去用对应的工具。
    """
    title = "清理与诊断"

    # (页 key, 图标, 名称, 一句话说明, 底部统计行) —— 顺序即格子顺序，一行三个
    # 数据本体在 pages/hub_tools.py（纯数据模块），这里只是把它挂成类属性，
    # 让 `ToolHubPage.TOOLS` 这个老入口继续可用。
    TOOLS = _HUB_TOOLS

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        # 两栏骨架（v1.6 对齐效果图）：左 = hub 格，右 = 最近操作 + 说明
        cols = QHBoxLayout(); cols.setSpacing(12)
        left = QVBoxLayout(); left.setSpacing(12)
        left.addWidget(notice(
            "点格子进入对应工具；返回点左侧「清理与诊断」。", "info"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._hub_grid = grid
        self._hub_cards = []
        self._hub_cols = 3
        for i, (key, icon, name, desc, foot) in enumerate(self.TOOLS):
            _c = self._hub_card(key, icon, name, desc, foot,
                                on_click=(self.bsod if key == "bsod" else
                                          self.boot_time if key == "bootperf" else
                                          self.evt_log if key == "evtlog" else None))
            self._hub_cards.append(_c)
            grid.addWidget(_c, i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        left.addLayout(grid)
        left.addStretch(1)

        # ---- 右栏（v1.6 对齐效果图）：最近操作 + 说明 ----
        right_w = QWidget()
        right_w.setProperty("sidecol", True)
        # 弹性宽度：800×600 一类小屏要能压到 208，大屏保持 316 的排比
        _sc = getattr(win, "scale", 1.0) or 1.0
        # 固定宽度：Preferred 策略下右栏会在 208~316 之间随内容伸缩，左栏只能
        # 反向跟着变 —— 秒级刷新时格子会持续微移（概览页踩过的同一个坑）。
        right_w.setFixedWidth(int(260 * _sc))
        rv = QVBoxLayout(right_w)
        rv.setContentsMargins(0, 0, 0, 0); rv.setSpacing(12)
        ops_card, opsv = card("最近操作")
        opsv.setContentsMargins(16, 8, 16, 8); opsv.setSpacing(3)
        self.ops_box = QVBoxLayout(); self.ops_box.setSpacing(3)
        opsv.addLayout(self.ops_box)
        opsv.addStretch(1)
        rv.addWidget(ops_card, 1)
        tip_card, tipv = card("说明")
        tipv.setContentsMargins(16, 8, 16, 8); tipv.setSpacing(3)
        _tl = QLabel("子工具从本页进入，进入后顶栏显示「← 返回清理与诊断」，"
                     "侧栏高亮停在本页。所有清理操作先备份后执行。")
        _tl.setObjectName("Muted3"); _tl.setWordWrap(True)
        tipv.addWidget(_tl)
        rv.addWidget(tip_card)
        cols.addLayout(left, 1)
        cols.addWidget(right_w, 0, Qt.AlignTop)
        root.addLayout(cols)
        self._paint_ops()

    def _paint_ops(self):
        """右栏「最近操作」：journal 本地 JSON（<1ms，同步读）。
        journal 只有优化页写入的条目，有几条显几条，不凑数。"""
        try:
            items = S.journal_load()
        except Exception:
            items = []
        box = self.ops_box
        while box.count():
            it = box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not items:
            lb = QLabel("暂无操作记录"); lb.setObjectName("Muted3")
            box.addWidget(lb)
            return
        for e in reversed(items[-6:]):
            t = (e.get("time") or "")[5:16]
            n = len(e.get("items") or [])
            lb = QLabel("%s · 系统优化 %d 项更改" % (t or "—", n))
            lb.setObjectName("Muted"); lb.setWordWrap(True)
            box.addWidget(lb)

    def refresh(self):
        # 清理/还原类操作可能改变了备份情况；重新拉一次操作记录（本地读，不耗时）
        self._paint_ops()

    def evt_log(self):
        """事件日志浏览器（只读，弹窗）。"""
        EventLogDialog(self).exec()

    def boot_time(self):
        """开机耗时分析（只读诊断性能日志，不改任何启动项）。"""
        self.win.busy("正在读取开机耗时记录…")
        Tasks.run(self, lambda: S.boot_analysis(),
                  lambda r: (self.win.idle(), BootDialog(self, r).exec())[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def bsod(self):
        """读蓝屏/异常关机记录 → 弹窗展示（只读事件日志与 Minidump 目录）。"""
        self.win.busy("正在读取蓝屏与异常关机记录…")
        Tasks.run(self, lambda: S.bsod_analyze(),
                  lambda r: (self.win.idle(), BsodDialog(self, r).exec())[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # 卡片列数随宽度降级：3 列 → 2 列 → 1 列。
        # 固定 3 列并排在小屏必然横向溢出（800×600 实测溢 338px）。
        _t = getattr(self, "_hub_rl_timer", None)
        if _t is None:
            _t = QTimer(self)
            _t.setSingleShot(True)
            _t.setInterval(120)          # 防抖：等布局稳定再算列数，否则启动时 1→2→3 连跳
            _t.timeout.connect(self._relayout_hub)
            self._hub_rl_timer = _t
        _t.start()

    def _relayout_hub(self):
        """按当前可用宽度重排卡片列数（3 / 2 / 1）。

        ⚠️ 不要去找 `page_scroll.viewport()`：Page 基类没有这个属性（滚动区是
        MainWindow.goto 在外面包的），拿不到就返回 0 → 这里直接 return，重排永远
        不生效（踩过）。页面本身在滚动区里是铺满的，用 self.width() 即可。
        """
        w = self.width()
        if w <= 0:
            return
        _sc = getattr(self.win, "scale", 1.0) or 1.0
        # 阈值按「单卡最小宽 ≈ 370px」推的：2 列需要 ≥760，3 列需要 ≥1130。
        # 800×600 的 viewport 约 730 → 走 1 列；1024×768 约 794 → 2 列；1280+ → 3 列。
        if w < int(760 * _sc):
            cols = 1
        elif w < int(1130 * _sc):
            cols = 2
        else:
            cols = 3
        if cols == getattr(self, "_hub_cols", 0):
            return
        self._hub_cols = cols
        for i, c in enumerate(getattr(self, "_hub_cards", [])):
            try:
                self._hub_grid.removeWidget(c)
                self._hub_grid.addWidget(c, i // cols, i % cols)
            except (RuntimeError, AttributeError):
                return
        for cc in range(3):
            self._hub_grid.setColumnStretch(cc, 1 if cc < cols else 0)

    def _hub_card(self, key, icon, name, desc, foot="", on_click=None):
        """一个 hub 格子。
        """
        f = QFrame()
        f.setObjectName("HubCard")
        f.setCursor(Qt.PointingHandCursor)
        f.setMinimumHeight(116)
        v = QVBoxLayout(f)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        # 图标支持两种写法：① 自绘 key（ui_icons 里有的名字）→ 画成 QPixmap，随主题着色
        # ② 其它字符串（emoji）→ 原样当文字显示，老代码不用改
        ic = QLabel()
        ic.setObjectName("HubIcon")
        _pm = _hub_icon_pix(icon, 22, self.win, _TOOL_TINT.get(key))
        if _pm is not None:
            ic.setPixmap(_pm)
        else:
            ic.setText(icon)
        top.addWidget(ic)
        t = QLabel(name)
        t.setObjectName("HubTitle")
        top.addWidget(t)
        top.addStretch(1)
        ar = QLabel("\u203a")
        ar.setObjectName("CatArrow")
        top.addWidget(ar)
        v.addLayout(top)
        d = QLabel(desc)
        d.setObjectName("HubDesc")
        d.setWordWrap(True)
        v.addWidget(d)
        v.addStretch(1)
        if foot:
            # 底部统计行（效果图的 .ft）：虚线顶边分隔，一行小字
            ft = QLabel(foot)
            ft.setObjectName("HubFt")
            # ⚠️ 必须允许折行：不折行时「44 类扫描目标 · 先备份后清理」会把卡片
            # 最小宽度顶到 286px，三列并排就是 900+，800×600 下横向溢出 338px。
            ft.setWordWrap(True)
            v.addWidget(ft)
        # 本项目的既有写法：直接挂 mousePressEvent（分类卡片也是这么做的）
        if on_click is not None:
            f.mousePressEvent = lambda _e: on_click()
            f.setToolTip("点击打开「%s」" % name)
        else:
            f.mousePressEvent = lambda _e, k=key: self.win.goto(k)
            f.setToolTip("点击进入「%s」" % name)
        return f
