# -*- coding: utf-8 -*-
"""策略诊断页面。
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

class PoliciesPage(Page):
    title = "策略诊断"

    def __init__(self, win):
        super().__init__(win)
        self.found = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        root.addWidget(notice(
            "<b>为什么会出现“由你的组织管理”？</b><br>"
            "优化工具为了禁用 Defender、关闭更新、关掉 SmartScreen，会把设置写进组策略分支 "
            "SOFTWARE\\Policies\\…。Windows 读到这里有值，就认为“有组织在统一管控本机”，"
            "于是安全中心 / Windows 更新 / Edge 显示“由你的组织管理”。本页就是清掉这些残留。", "info"))

        bar = QHBoxLayout()
        self.btn_pol = btn("扫描策略残留", "Primary")
        bar.addWidget(self.btn_pol)
        self.ctl_pol = ScanCtl(self.btn_pol, lambda *_: self.scan())
        self.btn_fix = btn("清除所选", "Danger", on_click=self.fix)
        self.btn_fix.setEnabled(self.win.admin_mode)
        bar.addWidget(self.btn_fix)
        bar.addStretch(1)
        self.sum = pill("—", "")
        bar.addWidget(self.sum)
        root.addLayout(bar)

        self.prog_row = QWidget()
        pr = QHBoxLayout(self.prog_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(10)
        self.prog_lb = QLabel("正在扫描注册表策略项…")
        self.prog_lb.setObjectName("Muted")
        self.prog = QProgressBar()
        self.prog.setRange(0, 0)          # 不确定进度：策略项很少，扫描通常 <1s
        self.prog.setTextVisible(False)
        self.prog.setMinimumWidth(240)
        pr.addWidget(self.prog_lb, 0)
        pr.addWidget(self.prog, 1)
        self.prog_row.setVisible(False)
        root.addWidget(self.prog_row)

        f, v = card("检测结果")
        self.table = make_table(["", "注册表路径", "影响", "值数量"], sortable=True)
        self.table.setColumnWidth(0, 34)
        self.table.itemChanged.connect(lambda *_: self._sync_all_btn())
        v.addWidget(self.table, 1)
        root.addWidget(f, 1)

        # 全选 / 全不选（挂在顶部工具条「清除所选」右侧）
        self.btn_all = select_all_button(self.table, on_changed=self._sync_all_btn)
        bar.insertWidget(bar.indexOf(self.btn_fix) + 1, self.btn_all)

    def _sync_all_btn(self):
        b = getattr(self, "btn_all", None)
        if b is not None:
            b._refresh()                 # 全选按钮文案与计数跟着勾选状态走

    def refresh(self):
        """不再自动扫描：进入页面只重置为待扫描状态，由用户点按钮触发。"""
        self.found = []
        self.table.setRowCount(0)
        self.sum.setText("未扫描")
        self.sum.setObjectName("Pill")
        self.sum.style().unpolish(self.sum); self.sum.style().polish(self.sum)
        self._sync_all_btn()

    def scan(self):
        self.win.busy("正在扫描策略残留…")
        self.prog_row.setVisible(True)
        Tasks.run(self, S.policies_scan,
                  lambda r: (self.win.idle(), self.prog_row.setVisible(False),
                             self._got(r))[-1],
                  ctl=self.ctl_pol,
                  on_fail=lambda m: (self.win.idle(), self.prog_row.setVisible(False),
                                     warn(self, m))[-1])

    def _got(self, found):
        self.found = found
        # 填表期间关排序（否则行会错位/留空行），同时屏蔽 itemChanged ——
        # 不屏蔽的话每插一行都会触发一次 _sync_all_btn，几百行就是 O(n²)。
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for x in found:
            i = self.table.rowCount()
            self.table.insertRow(i)
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            cb.setCheckState(Qt.Checked)
            cb.setData(Qt.UserRole, x["path"])   # 排序后仍能对上路径
            self.table.setItem(i, 0, cb)
            for c, val in enumerate([x["path"], x["why"], x["count"]], start=1):
                it = SortItem(str(val))          # SortItem：数值列按数值排
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                if c == 3:
                    # 「值数量」不这么做的话 10 会排在 2 前面（字符串排序）
                    it.setData(Qt.UserRole + 1, float(x["count"] or 0))
                self.table.setItem(i, c, it)
            self.table.setRowHeight(i, 34)
        self.table.blockSignals(False)
        self.table.setSortingEnabled(True)
        self._sync_all_btn()
        self.table.setColumnWidth(1, 420)
        self.table.setColumnWidth(2, 300)
        if not found:
            self.sum.setText("未发现残留")
            self.sum.setObjectName("PillOk")
        else:
            self.sum.setText("%d 处残留" % len(found))
            self.sum.setObjectName("PillErr")
        self.sum.style().unpolish(self.sum); self.sum.style().polish(self.sum)

    def fix(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not self.found:
            return info(self, "请先点“扫描策略残留”。")
        paths = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                p = it.data(Qt.UserRole)
                if p:
                    paths.append(p)
        if not paths:
            return info(self, "没有选择任何项。")
        if not confirm(self, "清除策略残留",
                       "将删除 %d 处组策略分支，并解除更新暂停。\n\n"
                       "清理前会先把每一项导出成 .reg 备份，存放在：\n%s\n"
                       "出问题双击对应备份即可还原。\n\n"
                       "清除后需要重启，“由你的组织管理”才会消失。"
                       % (len(paths), S.BACKUP), danger=True):
            return
        self.win.busy("正在清除…")
        Tasks.run(self, lambda: S.policies_fix(paths),
                  lambda r: (self.win.idle(), self._fixed(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _fixed(self, r):
        r = r or {}
        results = r.get("results") or []
        backups = r.get("backups") or []
        ok = len([x for x in results if x.get("ok")])
        self.scan()
        if backups:
            info(self, "已清除 %d / %d 处。\n\n已备份 %d 个 .reg 文件到：\n%s\n\n请重启电脑。"
                 % (ok, len(results), len(backups), r.get("backup_dir") or S.BACKUP))
        else:
            info(self, "已清除 %d / %d 处（未生成备份文件）。\n\n请重启电脑。" % (ok, len(results)))
