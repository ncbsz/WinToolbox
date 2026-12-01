# -*- coding: utf-8 -*-
"""功能自检页面。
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
import ui_icons as _UI
from ui_kit import style_menu

class FeatureProbePage(Page):
    """功能自检：只读探测「每项功能在本机能不能真正起作用」。
    """

    title = "功能自检"

    # state -> 中文标签 / 主题色令牌（颜色取 theme.py 的调色板，不在这里写死色值）
    STATE_TEXT = {
        "ok": "可用", "need_admin": "需管理员", "unsupported": "系统不支持",
        "no_cmd": "缺命令行工具", "no_target": "无操作目标",
        "need_reboot": "需重启生效", "degraded": "降级可用", "unknown": "读取失败",
    }
    STATE_COLOR = {
        "ok": "OK", "need_admin": "WARN", "unsupported": "TEXT3",
        "no_cmd": "TEXT3", "no_target": "ACCENT_NET",
        # degraded 用蓝色：调色板里没有第二个橙色令牌，而 ACCENT_MEM 与
        # need_admin 的 WARN 橙在深浅两套主题下都拉得开（不硬编码十六进制）。
        "need_reboot": "BLUE", "degraded": "ACCENT_MEM", "unknown": "TEXT3",
    }
    # min_os -> 表格里的简称（空 = 无限制）
    MIN_OS_SHORT = {"win7": "Win7", "win8": "Win8", "win81": "Win8.1",
                    "win10": "Win10", "win10_1903": "Win10 1903+",
                    "win10_2004": "Win10 2004+", "win11": "Win11"}

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        self.rows = []          # 全部探测结果
        self._view = []         # 当前筛选后展示的行（keys 指向它）
        self.ver = S.win_version()

        root.addWidget(notice(
            "本页只做<b>只读探测</b>，不会修改任何系统。"
            "支持 Windows 7 / 8 / 8.1 / 10 / 11 —— 每项功能都保留入口，"
            "老系统走替代方案（见「替代方案」列）。\n"
            "本机：<b>%s</b>。「需管理员」= 右键 win系统工具箱 以管理员身份运行；"
            "「降级可用」= 能用的替代实现（部分信息会少一点）；"
            "「系统不支持」= 确实需要更高版本，请看替代方案；"
            "「无操作目标」= 功能正常，只是本机暂时没有可操作的对象。"
            % self.ver.get("label", ""), "info"))

        bar = QHBoxLayout(); bar.setSpacing(8)
        self.btn_probe = btn("重新检测", "Primary", on_click=self.reload)
        bar.addWidget(self.btn_probe)
        bar.addWidget(QLabel("显示："))
        self.cb_filter = QComboBox()
        self.cb_filter.addItems(["全部", "仅不可用", "仅受版本限制"])
        self.cb_filter.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.cb_filter.setMaximumWidth(140)
        self.cb_filter.currentIndexChanged.connect(lambda *_: self.paint())
        bar.addWidget(self.cb_filter)
        self.n_pill = pill("检测中…", "")
        bar.addWidget(self.n_pill)
        bar.addStretch(1)
        bar.addWidget(btn("复制报告", on_click=self.copy_report))
        root.addLayout(bar)

        self.t = make_table(["分组", "功能", "状态", "最低系统", "说明",
                             "解决办法", "替代方案"], sortable=True, multi=False,
                   # 本页自己按 7 列权重算宽度（_apply_widths），关掉通用压缩器免打架
                   fit_cols=False)
        root.addWidget(self.t, 1)
        QTimer.singleShot(80, self.reload)

    def showEvent(self, e):
        super().showEvent(e)
        # 切页回来时视口宽度可能已经变了（窄窗口进来 → 拖宽 → 切走再切回），
        # paint 只在 reload 后跑，列宽会停在上一档 —— deferred 重算一次自愈。
        QTimer.singleShot(0, self._apply_widths)

    # ---------- 数据 ----------
    def reload(self):
        if not page_active(self):
            return
        self.n_pill.setText("检测中…")
        self.win.busy("正在检测功能可用性…")
        Tasks.run(self, lambda: S.feature_probe(), self._got,
                  on_fail=lambda m: (self.win.idle(),
                                     self.load_fail(self.n_pill, "检测结果", m))[1])

    def _got(self, rows):
        self.win.idle()
        self.rows = rows or []
        self.paint()

    # ---------- 展示 ----------
    def _visible_rows(self):
        mode = self.cb_filter.currentIndex()   # 0 全部 / 1 仅不可用 / 2 仅受版本限制
        if mode == 1:
            return [r for r in self.rows
                    if r.get("state") not in ("ok", "need_reboot", "degraded")]
        if mode == 2:
            return [r for r in self.rows
                    if r.get("state") in ("unsupported", "degraded")]
        return list(self.rows)

    def paint(self):
        view = self._visible_rows()
        self._view = view
        data = [[r.get("group") or "", r.get("name") or "",
                 self.STATE_TEXT.get(r.get("state"), r.get("state") or "—"),
                 self.MIN_OS_SHORT.get(r.get("min_os") or "", "—"),
                 r.get("note") or "", r.get("fix") or "",
                 r.get("fallback") or ""] for r in view]
        # 状态列按 state 上色。fill_table 内部会在排序开启时立即重排，所以这里
        # 先关排序、填完 + 上色后再打开（否则行号与 _view 下标会对不上）。
        self.t.setSortingEnabled(False)
        try:
            fill_table(self.t, data, keys=list(range(len(view))))
            for row in range(self.t.rowCount()):
                it0 = self.t.item(row, 0)
                try:
                    ix = int(it0.data(Qt.UserRole)) if it0 is not None else -1
                except (TypeError, ValueError):
                    ix = -1
                if not (0 <= ix < len(view)):
                    continue
                st = view[ix].get("state") or "unknown"
                it = self.t.item(row, 2)
                if it is not None:
                    it.setForeground(QColor(
                        T.get_color(self.STATE_COLOR.get(st, "TEXT3"), self.win.dark)))
        finally:
            self.t.setSortingEnabled(True)
        self._apply_widths()
        # ⚠️ 首次绘制时竖向滚动条还没落位，量到的 viewport 偏宽 12px；等布局稳定
        #    后再分配一次，否则 760×540 下会多出一条 4px 的横向滚动条。
        QTimer.singleShot(0, self._apply_widths)
        self._update_pill()

    def _apply_widths(self):
        """按表格可用宽度分配列宽：窄窗口（760）也要同时看到 7 列，不出横向滚动。"""
        # 竖向滚动条已经落位时 viewport 已扣过它；没落位时按 sizeHint 预留。
        try:
            vb = self.t.verticalScrollBar()
            vpw = self.t.viewport().width()
        except RuntimeError:
            return          # 窗口已销毁，延迟回调直接丢弃
        if vb.isVisible():
            usable = max(320, vpw or 700)
        else:
            usable = max(320, (vpw or 700) - max(10, vb.sizeHint().width()))
        # ⚠️ 关掉「末列自动填满」：stretch 会把末列撑到恰好等于 viewport，
        #    一旦 header 比 viewport 多 1px 就会永久多一条横向滚动条。
        #    改成自己算末列宽（恰好填满 viewport），首次绘制也稳定 hmax=0。
        self.t.horizontalHeader().setStretchLastSection(False)
        widths = [max(70, int(usable * 0.105)),
                  max(92, int(usable * 0.155)),
                  max(72, int(usable * 0.115)),
                  max(64, int(usable * 0.10)),
                  max(112, int(usable * 0.20)),
                  max(106, int(usable * 0.18))]
        for c, w in enumerate(widths):
            self.t.setColumnWidth(c, w)
        # 末列 = 剩余宽度（至少 80px），列宽和 == viewport
        self.t.setColumnWidth(6, max(80, usable - sum(widths)))
        # ⚠️ 必须等 Qt 把新列宽真正布局完再算行高：同步调用 resizeRowsToContents
        #    读到的还是旧列宽，长文本会被算矮 → 显示成「...」。
        QTimer.singleShot(0, self._fit_rows)

    def _fit_rows(self):
        """按当前列宽精确计算行高（说明/解决办法/替代方案都会换行）。

        ⚠️ 不用 `resizeRowsToContents()`：它按 item 的 sizeHint 估算，中文宽度
        算不准 —— 两行的文本会被算成一行，显示成「...」。
        """
        try:
            if not self.rows or self.t.rowCount() == 0:
                return
        except RuntimeError:
            return          # 窗口已销毁，延迟回调直接丢弃
        fm = QFontMetrics(self.t.font())
        for row in range(self.t.rowCount()):
            need = 27
            for c in range(self.t.columnCount()):
                it = self.t.item(row, c)
                if it is None:
                    continue
                w = max(30, self.t.columnWidth(c) - 24)   # 扣掉单元格内边距（QSS 左右各约 12）
                br = fm.boundingRect(0, 0, w, 10000,
                                     int(Qt.TextWordWrap), it.text())
                need = max(need, br.height() + 20)   # 留足 QSS 单元格内边距
            self.t.setRowHeight(row, min(need, 160))

    def resizeEvent(self, e):
        # 窗口变窄时重新分配列宽，否则固定列宽会撑出横向滚动条。
        super().resizeEvent(e)
        if getattr(self, "t", None) is not None and self.rows:
            self._apply_widths()
            # 同上：resize 后滚动条状态可能变化，等布局稳定再校准一次
            QTimer.singleShot(0, self._apply_widths)

    def _update_pill(self):
        total = len(self.rows)
        states = [r.get("state") for r in self.rows]
        usable = sum(1 for s in states if s in ("ok", "need_reboot"))
        admin = states.count("need_admin")
        ver_limited = sum(1 for s in states if s in ("unsupported", "degraded"))
        if not total:
            self.n_pill.setText("没有探测结果")
            return
        parts = ["%d 项" % total, "可用 %d" % usable,
                 "需管理员 %d" % admin, "版本受限 %d" % ver_limited]
        # 其余状态只有真的出现时才追加，避免 pill 在正常机器上无谓变长
        for label, key in (("无目标", "no_target"), ("缺工具", "no_cmd"),
                           ("读取失败", "unknown")):
            n = states.count(key)
            if n:
                parts.append("%s %d" % (label, n))
        self.n_pill.setText(" · ".join(parts))

    # ---------- 复制报告 ----------
    def copy_report(self):
        rows = self.rows or []
        total = len(rows)
        states = [r.get("state") for r in rows]
        usable = sum(1 for s in states if s in ("ok", "need_reboot"))
        admin = states.count("need_admin")
        ver_limited = sum(1 for s in states if s in ("unsupported", "degraded"))
        lines = ["# win系统工具箱 功能自检", "",
                 "本机：%s" % self.ver.get("label", ""),
                 "共 %d 项 · 可用 %d · 需管理员 %d · 版本受限 %d"
                 % (total, usable, admin, ver_limited),
                 "",
                 "| 分组 | 功能 | 状态 | 最低系统 | 说明 | 解决办法 | 替代方案 |",
                 "|---|---|---|---|---|---|---|"]
        for r in rows:
            st = self.STATE_TEXT.get(r.get("state"), r.get("state") or "—")
            vals = [r.get("group") or "", r.get("name") or "", st,
                    self.MIN_OS_SHORT.get(r.get("min_os") or "", "—"),
                    r.get("note") or "", r.get("fix") or "",
                    r.get("fallback") or ""]
            # Markdown 表格里出现 | 会把列切错，直接转义
            vals = [str(v).replace("|", "\\|").replace("\n", " ") for v in vals]
            lines.append("| " + " | ".join(vals) + " |")
        copy_text("\n".join(lines))
        info(self, "已复制", "功能自检报告（Markdown）已复制到剪贴板，可直接粘贴。")
