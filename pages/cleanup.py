# -*- coding: utf-8 -*-
"""垃圾清理页面。
"""

import os
import re
import time
import json
import queue
import threading
from PySide6.QtCore import Qt, QTimer, QThread, Signal, QFileInfo
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QCheckBox, QComboBox,
                               QSpinBox, QLineEdit, QTableWidget, QButtonGroup, QAbstractItemView, QFileDialog,
                               QFileIconProvider,
                               QTableWidgetItem, QFrame, QScrollArea,
                               QGridLayout, QMenu, QProgressBar, QSizePolicy,
                               QTabWidget, QListWidget, QListWidgetItem,
                               QDialog, QMessageBox, QTextBrowser, QSplitter,
                               QRadioButton, QGroupBox, QDialogButtonBox)
from ui_base import native_file_menu, open_power_control, set_startup, show_file_properties
import theme as T
import server as S
from ui_base import (Page, Tasks, ScanCtl, warn, info, confirm, confirm_ex,
                     batch_run, safety_confirm, plain_name, fit_labels,
                     fit_kv_text, elide_keep_words, copy_text, attach_reveal,
                     attach_row_menu, reveal_in_explorer, file_icon,
                     open_with_default, exe_from_cmd, _row_menu, _table_tsv,
                     HELP_CPU, DETAIL_ROWS, notice_html)
from ui_kit import (btn, card, notice, pill, make_table, fill_table, picked_key,
                    picked_keys, fmt_bytes, fmt_pct, fmt_mbps, fmt_rate,
                    fmt_linkspeed, fmt_uptime, fmt_temp, fmt_ghz, SortItem,
                    _sort_num, select_all_button, is_dgpu, gpu_short,
                    short_cpu_name, short_hw_name, gpu_model_short,
                    ProgressSpin, running, fade_in)
from ui_widgets import (NumberTween, BarTween, Sparkline, HueBar, page_active,
                        restyle, _cls, _set, _rich_text_lines,
                        _rich_text_height, fit_label)
from ui_base import settings_save

# ---- 缓存清理（2027-01-02 用户要求）：从主表拆出来单独列 ----
# 显卡缓存（GPU 着色器 / 驱动缓存）与软件缓存（浏览器 / 应用 / 系统缓存）
_GPU_CACHE_IDS = ("nv_shader", "nv_nvcache", "d3dscache", "chrome_gpu",
                  "edge_gpu", "discord_gpu")
_SOFT_CACHE_GROUPS = ("浏览器缓存", "应用缓存", "系统缓存")


def _cache_kind(x):
    """'' = 主表（垃圾 / 残留 / 仅报告）；'gpu' = 显卡缓存；'soft' = 软件缓存。"""
    if (x.get("id") or "") in _GPU_CACHE_IDS:
        return "gpu"
    if (x.get("group") or "") in _SOFT_CACHE_GROUPS:
        return "soft"
    return ""

class CleanupPage(Page):
    title = "垃圾清理"

    def __init__(self, win):
        super().__init__(win)
        self.items = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        bar = QHBoxLayout()
        self.btn_scan = btn("开始扫描", "Primary")
        bar.addWidget(self.btn_scan)
        self.ctl_clean = ScanCtl(self.btn_scan, lambda *_: self.scan())
        self.btn_clean = btn("清理所选", "Danger", on_click=self.clean)
        self.btn_clean.setEnabled(self.win.admin_mode)
        bar.addWidget(self.btn_clean)
        bar.addStretch(1)
        # 文件年龄阈值：只清「够旧」的文件，程序正在用（刚生成）的临时文件不动。
        # 之前是无差别删目录下所有条目，程序刚创建、稍后才读的临时文件会被误删。
        bar.addWidget(QLabel("文件年龄："))
        self.combo_age = QComboBox()
        for _k in ("normal", "strict", "off"):
            self.combo_age.addItem(S.JUNK_AGE_LABELS[_k], _k)
        self.combo_age.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        # 选项文案长（"只清理 30 天前修改的文件"），AdjustToContents 会撑到 341px，
        # 800×600 下把页面顶出 48px。限宽即可 —— 完整含义在下面的 tooltip 里。
        # 210 → 190：审计在「数据已加载」的真实环境下测出最小宽仍比视口多 1px，
        # 再收紧 20px 留出余量（diag 探针测 651 是因为它打桩了数据加载，内容偏短）。
        self.combo_age.setMaximumWidth(int(190 * (getattr(win, "scale", 1.0) or 1.0)))
        _m = self.win.settings.get("junk_age_mode", S.JUNK_AGE_DEFAULT)
        _ix = self.combo_age.findData(_m)
        self.combo_age.setCurrentIndex(_ix if _ix >= 0 else 0)
        self.combo_age.setToolTip(
            "只清理「修改时间」早于该阈值的文件。<br>"
            "临时文件默认 24 小时、内存/崩溃转储 48 小时 —— "
            "这样程序正在写、稍后才读的临时文件不会被误删。<br>"
            "「不限制」会连刚生成的文件一起清，可能让某些程序出错。")
        self.combo_age.currentIndexChanged.connect(self.on_age_mode)
        bar.addWidget(self.combo_age)
        self.sum = pill("—", "")
        bar.addWidget(self.sum)
        root.addLayout(bar)
        root.addWidget(notice(
            "扫描只统计不删除；占用文件自动跳过。建议/可以=可放心清，"
            "谨慎=回收站/休眠默认不勾；「仅报告」不是垃圾，只展示不删。", "info"))

        # 扫描进度（带百分比）：扫描期间不列数据，扫完一次性列出
        self.prog_row = QWidget()
        pr = QHBoxLayout(self.prog_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(10)
        self.prog_lb = QLabel(""); self.prog_lb.setObjectName("Muted")
        self.prog = QProgressBar()
        self.prog.setRange(0, 100)
        self.prog.setValue(0)
        self.prog.setTextVisible(True)
        self.prog.setFormat("%p%")
        self.prog.setMinimumWidth(240)
        pr.addWidget(self.prog_lb, 0)
        pr.addWidget(self.prog, 1)
        self.prog_row.setVisible(False)
        root.addWidget(self.prog_row)

        f, v = card("可清理项目", right=self._hiber_btn())
        # 分类：常规清理 / 浏览器缓存 / 系统缓存
        self.table = make_table(["", "分类", "项目", "建议", "路径", "体积", "文件数", "说明"],
                                sortable=True)
        attach_reveal(self.table, lambda t, r: t.item(r, 4).text())   # 第 4 列就是路径
        self.table.setColumnWidth(0, 34)
        self.table.itemChanged.connect(lambda *_: self.update_sum())
        # 空状态：没数据时告诉用户下一步该点什么（不是空白表格）
        self.table.set_empty_text("还没有扫描结果 —— 点上方「开始扫描」按钮")
        v.addWidget(self.table, 1)
        root.addWidget(f, 1)

        # ---- 缓存清理（用户要求：缓存单独列，显卡缓存 / 软件缓存 分开，同页） ----
        f_ca, v_ca = card("缓存清理")
        v_ca.addWidget(notice(
            "缓存单独列在这里：显卡缓存与软件缓存分开；缓存可再生，删后会自动重建。", "info"))
        lbl_g = QLabel("显卡缓存（着色器 / GPU 缓存）")
        lbl_g.setObjectName("CardTitle")
        v_ca.addWidget(lbl_g)
        self.tb_gpu_cache = self._make_cache_table()
        v_ca.addWidget(self.tb_gpu_cache, 1)
        # 着色器缓存（#14）：额外的显卡着色器目录，直接删文件不删目录
        self.lb_shader = QLabel("着色器缓存：尚未扫描。")
        self.lb_shader.setObjectName("Muted"); self.lb_shader.setWordWrap(True)
        v_ca.addWidget(self.lb_shader)
        r_sh = QHBoxLayout()
        r_sh.addWidget(btn("扫描着色器缓存", on_click=self._shader_scan))
        r_sh.addWidget(btn("清理着色器缓存", "Danger", on_click=self._shader_clean))
        r_sh.addStretch(1)
        v_ca.addLayout(r_sh)
        lbl_s = QLabel("软件缓存（浏览器 / 应用 / 系统缓存）")
        lbl_s.setObjectName("CardTitle")
        v_ca.addWidget(lbl_s)
        self.tb_soft_cache = self._make_cache_table()
        v_ca.addWidget(self.tb_soft_cache, 1)
        h_ca = QHBoxLayout()
        self.cache_sum = pill("未扫描", "")
        h_ca.addWidget(self.cache_sum)
        h_ca.addStretch(1)
        self.btn_cache_all_gpu = select_all_button(
            self.tb_gpu_cache, on_changed=self.update_cache_sum)
        self.btn_cache_all_soft = select_all_button(
            self.tb_soft_cache, on_changed=self.update_cache_sum)
        h_ca.addWidget(self.btn_cache_all_gpu)
        h_ca.addWidget(self.btn_cache_all_soft)
        self.btn_cache_clean = btn("清理缓存所选", "Danger", on_click=self.clean_cache)
        self.btn_cache_clean.setEnabled(self.win.admin_mode)
        h_ca.addWidget(self.btn_cache_clean)
        v_ca.addLayout(h_ca)
        self._cache_items = {"gpu": [], "soft": []}
        root.addWidget(f_ca)

        # ---- 自定义清理项（用户自己的目录，纳进清理） ----
        f_cu, v_cu = card("自定义清理项")
        v_cu.addWidget(notice(
            "添加你自己的缓存 / 日志目录，纳入上面的扫描与清理。清理会递归删目录内文件、"
            "跳过被占用的。", "info"))
        r_cu = QHBoxLayout()
        self.ed_custom = QLineEdit()
        self.ed_custom.setPlaceholderText("要清理的目录路径，例如 D:\\某软件\\Cache")
        r_cu.addWidget(self.ed_custom, 1)
        self.cb_custom_caution = QCheckBox("谨慎项")
        self.cb_custom_caution.setToolTip(
            "谨慎项默认不勾选清理（和内置「谨慎（橙）」同口径）——"
            "涉及可能影响软件的目录时勾上更安全")
        r_cu.addWidget(self.cb_custom_caution)
        self.btn_custom_add = btn("添加", "Primary", on_click=self._custom_add)
        r_cu.addWidget(self.btn_custom_add)
        v_cu.addLayout(r_cu)
        self.custom_box = QVBoxLayout()
        self.custom_box.setSpacing(6)
        v_cu.addLayout(self.custom_box)
        root.addWidget(f_cu)
        self._custom_refresh()

        # 全选 / 全不选（挂在顶部工具条「清理所选」右侧）
        self.btn_all = select_all_button(self.table, on_changed=self.update_sum)
        bar.insertWidget(bar.indexOf(self.btn_clean) + 1, self.btn_all)

    # ---------- 自定义清理项 ----------
    def _custom_refresh(self):
        while self.custom_box.count():
            it = self.custom_box.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        items = S.custom_junk_load()
        if not items:
            lb = QLabel("还没有自定义项。上面输入目录路径点「添加」即可纳入清理。")
            lb.setObjectName("Muted3")
            lb.setWordWrap(True)
            self.custom_box.addWidget(lb)
            return
        for it in items:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(8)
            lv = "谨慎" if it.get("level") == "caution" else "可以"
            nm = QLabel("[%s] %s" % (lv, it.get("name") or ""))
            nm.setToolTip(it.get("path") or "")
            h.addWidget(nm, 1)
            pth = QLabel(it.get("path") or "")
            pth.setObjectName("Muted3")
            pth.setToolTip(it.get("path") or "")
            h.addWidget(pth, 2)
            h.addWidget(btn("删除", on_click=lambda _c=False, cid=it["id"]:
                            self._custom_del(cid)))
            self.custom_box.addWidget(row)

    def _custom_add(self):
        path = (self.ed_custom.text() or "").strip()
        if not path:
            return warn(self, "请输入目录路径")
        level = "caution" if self.cb_custom_caution.isChecked() else "ok"
        ok, msg = S.custom_junk_add("", path, level)
        if ok:
            self.ed_custom.clear()
            self.cb_custom_caution.setChecked(False)
            info(self, "已添加（%s），重新扫描后即可见体积"
                 % ("谨慎项，默认不勾选清理" if level == "caution" else "可以清理"))
            self._custom_refresh()
        else:
            warn(self, msg or "添加失败")

    def _custom_del(self, cid):
        S.custom_junk_del(cid)
        self._custom_refresh()

    def first_show(self):
        """首次进入**自动扫一遍最新的**：扫描期间显示「扫描中…」+ 进度条，
        ⚠️ 三种做法都试过，这是用户最终要的那个：
          ① 复用启动预扫快照 → 显示的是几小时前的数（用户：「不要上次的」）
          ② 进来空着等用户点 → 用户：「不是点扫描才是新的，是自动扫出结果才更新」
          ③ 自动扫（本实现）→ 进来就转「扫描中」，扫完直接是新的

        """
        if self.loaded:
            return
        self.loaded = True
        self.scan()
        self._shader_scan()

    def refresh(self):
        """重置为待扫描状态：不自动扫，由用户点「开始扫描」触发。"""
        self._scan_token = getattr(self, "_scan_token", 0) + 1   # 作废进行中的扫描
        self.items = []
        self.table.setRowCount(0)
        for _t in (getattr(self, "tb_gpu_cache", None), getattr(self, "tb_soft_cache", None)):
            if _t is not None:
                _t.setRowCount(0)
        self._cache_items = {"gpu": [], "soft": []}
        if hasattr(self, "cache_sum"):
            self.cache_sum.setText("未扫描")
        self.prog_row.setVisible(False)
        self.sum.setText("未扫描")
        self.sum.setObjectName("Pill")
        self.sum.style().unpolish(self.sum)
        self.sum.style().polish(self.sum)
        if hasattr(self, "btn_all"):
            self.btn_all._refresh()          # 无数据时全选按钮自动置灰

    def _age_scale(self):
        """当前「文件年龄」档位对应的缩放系数（1.0 = 推荐档）。"""
        if hasattr(self, "combo_age"):
            return S.junk_age_scale(self.combo_age.currentData())
        return S.junk_age_scale(self.win.settings.get("junk_age_mode"))

    def on_age_mode(self, _i):
        """切换档位：持久化，并按新阈值重扫 —— 阈值会改变每一项的体积。"""
        if not hasattr(self, "combo_age"):
            return
        mode = self.combo_age.currentData() or S.JUNK_AGE_DEFAULT
        self.win.settings["junk_age_mode"] = mode
        settings_save(self.win.settings)
        if self.items:
            self.scan()          # 已有结果 → 直接按新阈值重扫，避免数字对不上实际
        else:
            self.refresh()

    _SCAN_MAX_PAR = 4        # 同时最多跑几个后台扫描（垃圾项彼此独立，4 路足够）

    def scan(self):
        """并行扫描所有垃圾目录（**限并发**）：起 N 个后台任务，完成一个补一个。"""
        self._scan_token = getattr(self, "_scan_token", 0) + 1
        token = self._scan_token
        scale = self._age_scale()
        self.table.setRowCount(0)
        self.items = []
        targets = [t["id"] for t in S.junk_targets(scale)] + ["recyclebin"]
        total = len(targets)
        self.prog_row.setVisible(True)
        self.prog.setRange(0, total)
        self.prog.setValue(0)
        self.prog_lb.setText("正在扫描 0/%d…" % total)
        self.sum.setText("扫描中…")
        self.win.busy("正在扫描垃圾文件…")
        self._res = {}
        self._done_n = 0
        # 限并发：早先是把 20 个目标一次性全丢出去 = 同时 20 个 QThread 一起跑、
        # 一起收尾（线程抖动大、资源尖峰）。改成「起 N 个，完成一个补一个」。
        self._pend = list(targets)
        self._scan_total = total
        for _ in range(min(self._SCAN_MAX_PAR, total)):
            self._start_one(token)

    def _start_one(self, token):
        """从待扫队列取一个目标起任务（限并发：完成一个补一个）。"""
        if token != getattr(self, "_scan_token", 0):
            return
        if not getattr(self, "_pend", None):
            return
        tid = self._pend.pop(0)
        scale = self._age_scale()
        total = getattr(self, "_scan_total", 0)
        Tasks.run(self, lambda t=tid, sc=scale: S.junk_item_size(t, sc),
                  lambda r, tk=token: self._one_done(tk, r, total),
                  on_fail=lambda _m, tk=token: self._one_step(tk, total))

    def _one_done(self, token, r, total):
        if token != getattr(self, "_scan_token", 0):
            return
        if r:
            self._res[r["id"]] = r
        self._one_step(token, total)

    def _one_step(self, token, total):
        if token != getattr(self, "_scan_token", 0):
            return
        self._done_n += 1
        self.prog.setValue(self._done_n)
        self.prog_lb.setText("正在扫描 %d/%d…" % (self._done_n, total))
        if self._done_n >= total:
            self._finish(token)
        else:
            self._start_one(token)      # 补位，保持最多 _SCAN_MAX_PAR 个在跑

    def _finish(self, token):
        if token != getattr(self, "_scan_token", 0):
            return
        self._pend = []                  # 收尾：清掉未起的队列（重扫会重建）
        if hasattr(self, "ctl_clean"):
            self.ctl_clean.finish()      # 每项都是独立小任务，收尾时统一复位按钮
        order = [t["id"] for t in S.junk_targets(self._age_scale())] + ["recyclebin"]
        items = [self._res[i] for i in order if i in self._res]
        self.items = items
        # 缓存拆到下面「缓存清理」两张表；主表只留垃圾 / 残留 / 仅报告
        main_items = [x for x in items if not _cache_kind(x)]
        gpu_items = [x for x in items if _cache_kind(x) == "gpu"]
        soft_items = [x for x in items if _cache_kind(x) == "soft"]
        self._cache_items = {"gpu": gpu_items, "soft": soft_items}
        # 休眠已关闭 → 显示「恢复休眠」按钮（休眠开着时不需要）
        _hib = next((x for x in items if x.get("id") == "hiberfil"), None)
        if _hib is not None and getattr(self, "btn_hiber", None) is not None:
            self.btn_hiber.setVisible(_hib.get("enabled") is False)
        # 扫完一次性填表（填表期间关排序，避免行错位）
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for x in main_items:
            i = self.table.rowCount()
            self.table.insertRow(i)
            lv = x.get("level") or "ok"
            grp = x.get("group") or "常规清理"
            cb = QTableWidgetItem()
            if lv == "info":
                # 仅报告项：不可勾选、不参与清理；只展示体积与说明
                cb.setFlags(Qt.ItemIsEnabled)
            else:
                cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                # 默认只勾「建议清理 / 可以清理」，谨慎项留空由用户自己决定
                cb.setCheckState(Qt.Unchecked if lv == "caution" else Qt.Checked)
            cb.setData(Qt.UserRole, x["id"])     # 排序后仍能对上数据
            self.table.setItem(i, 0, cb)

            it_grp = SortItem(grp)
            it_grp.setFlags(it_grp.flags() & ~Qt.ItemIsEditable)
            it_grp.setData(Qt.UserRole + 1,
                           {"常规清理": 0, "系统残留": 1, "自定义": 2,
                            "仅报告": 9}.get(grp, 3))
            self.table.setItem(i, 1, it_grp)

            lv_txt, lv_color = {
                "recommend": ("建议清理", T.get_color("OK", self.win.dark)),
                "ok": ("可以清理", T.get_color("BLUE", self.win.dark)),
                "caution": ("谨慎清理", T.get_color("WARN", self.win.dark)),
                "info": ("仅报告", T.get_color("TEXT3", self.win.dark)),
            }.get(lv, ("可以清理", T.get_color("BLUE", self.win.dark)))
            it_lv = SortItem(lv_txt)
            it_lv.setFlags(it_lv.flags() & ~Qt.ItemIsEditable)
            it_lv.setForeground(QBrush(QColor(lv_color)))
            it_lv.setData(Qt.UserRole + 1,
                          {"recommend": 0, "ok": 1, "caution": 2, "info": 3}.get(lv, 1))
            it_lv.setToolTip(x.get("what") or "")
            self.table.setItem(i, 3, it_lv)

            what = x.get("what") or ""
            if x.get("id") == "hiberfil" and x.get("enabled") is False:
                what = ("休眠当前已关闭（hiberfil.sys 已删除）。要恢复请点右上角"
                        "「恢复休眠」（powercfg /h on）。")
            # 2027-01-01 用户反馈：说明列末尾的「（只清理 N 小时前的文件）」小注多余，去掉
            # （年龄阈值仍由上方「文件年龄」下拉控制）
            for col, val in ((2, x["name"]), (4, x["path"]), (5, fmt_bytes(x["size"])),
                             (6, x["files"]), (7, what)):
                it = SortItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                num = _sort_num(val)
                if num is not None:
                    it.setData(Qt.UserRole + 1, num)
                it.setToolTip(str(val))
                self.table.setItem(i, col, it)
            self.table.setRowHeight(i, 40)
        self.table.setSortingEnabled(True)
        self.table.setColumnWidth(1, 86)
        self.table.setColumnWidth(2, 190)
        self.table.setColumnWidth(3, 82)
        self.table.setColumnWidth(4, 240)
        self.table.setColumnWidth(5, 88)
        self.table.setColumnWidth(6, 64)
        self.table.setColumnWidth(7, 300)
        # 缓存两张表：显卡缓存 / 软件缓存
        self._fill_cache_table(self.tb_gpu_cache, gpu_items)
        self._fill_cache_table(self.tb_soft_cache, soft_items)
        self.update_cache_sum()
        self.prog_lb.setText("扫描完成（%d 项）" % len(items))
        # 侧栏角标 + 持久化（效果图的 .cnt）：待清理总量上脸，重启后仍在
        try:
            # 「仅报告」项（level=info）不是垃圾：不进可清理合计 / 角标 / 概览统计
            _cleanable = [x for x in items if x.get("level") != "info"]
            _tot = sum(int(x.get("size") or 0) for x in _cleanable)
            # `cat` 是历史字段：junk_targets() 里根本没有这个键（只有 group），
            # 所以 last_clean["cats"] 恒为 0 —— 已失效，仅作为存档字段保留，
            # 没有任何读取方（概览页读的是 _junk_live 的 group 口径）。
            _cats = len({x.get("cat") for x in items if x.get("cat")})
            self.win.settings["last_clean"] = {"total": _tot, "n": len(_cleanable),
                                               "cats": _cats,
                                               "ts": time.strftime("%m-%d %H:%M")}
            # 同时写「本次运行」的实时统计（`_junk_live`）。两项语义不同、都保留：
            # last_clean = 历史记录（重启后仍在），_junk_live = 本次统计（重启清零）。
            # 一个目标都没回来（全失败）→ 记「失败」而**不是**填 0：那是没读到，
            # 不是「没垃圾」（`_done_n` > 0 说明确实扫过、只是全部失败）。
            _all_failed = (not items) and bool(getattr(self, "_done_n", 0))
            if _all_failed:
                self.win._junk_live = {"failed": True, "ts": time.strftime("%H:%M")}
            else:
                self.win._junk_live = {
                    "total": _tot, "n": len(_cleanable),
                    "cats": len({x.get("group") for x in _cleanable if x.get("group")}),
                    "ts": time.strftime("%H:%M"),
                }
            settings_save(self.win.settings)
            # 失败时不动角标：清空角标等于告诉用户「没垃圾」，比留着旧值更误导
            if not _all_failed:
                if _tot > 0:
                    _t = fmt_bytes(_tot).replace(" GB", "G").replace(" MB", "M") \
                        .replace(" KB", "K")
                    self.win.set_nav_badge("cleanup", _t)
                else:
                    self.win.set_nav_badge("cleanup", "")
        except (AttributeError, RuntimeError):
            pass
        self.prog.setValue(self.prog.maximum())
        self.prog_row.setVisible(False)
        self.win.idle()
        self.update_sum()

    # ---------- 缓存清理（显卡缓存 / 软件缓存 两张独立表） ----------
    def _make_cache_table(self):
        t = make_table(["", "项目", "路径", "体积", "文件数", "说明"], sortable=True)
        attach_reveal(t, lambda tb, r: tb.item(r, 2).text())       # 第 2 列是路径
        t.setColumnWidth(0, 30)
        t.setColumnWidth(1, 190)
        t.setColumnWidth(2, 210)
        t.setColumnWidth(3, 82)
        t.setColumnWidth(4, 60)
        t.setColumnWidth(5, 260)
        t.setMinimumHeight(92)
        t.setMaximumHeight(164)
        t.set_empty_text("还没有扫描结果 —— 点上方「开始扫描」按钮")
        t.itemChanged.connect(lambda *_: self.update_cache_sum())
        return t

    def _fill_cache_table(self, tbl, items):
        tbl.setSortingEnabled(False)
        tbl.setRowCount(0)
        for x in items:
            i = tbl.rowCount()
            tbl.insertRow(i)
            lv = x.get("level") or "ok"
            cb = QTableWidgetItem()
            if lv == "info":
                cb.setFlags(Qt.ItemIsEnabled)
            else:
                cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                cb.setCheckState(Qt.Unchecked if lv == "caution" else Qt.Checked)
            cb.setData(Qt.UserRole, x["id"])
            tbl.setItem(i, 0, cb)
            for col, val in ((1, x.get("name") or ""), (2, x.get("path") or ""),
                             (3, fmt_bytes(x.get("size") or 0)),
                             (4, x.get("files") or 0), (5, x.get("what") or "")):
                it = SortItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                num = _sort_num(val)
                if num is not None:
                    it.setData(Qt.UserRole + 1, num)
                it.setToolTip(str(val))
                if col == 5:
                    it.setForeground(QBrush(QColor(T.get_color("TEXT3", self.win.dark))))
                tbl.setItem(i, col, it)
            tbl.setRowHeight(i, 34)
        tbl.setSortingEnabled(True)

    def update_cache_sum(self):
        total = 0
        for key, tbl in (("gpu", self.tb_gpu_cache), ("soft", self.tb_soft_cache)):
            by_id = {x["id"]: x for x in self._cache_items.get(key, [])}
            for r in range(tbl.rowCount()):
                it = tbl.item(r, 0)
                if it is not None and it.checkState() == Qt.Checked:
                    x = by_id.get(it.data(Qt.UserRole))
                    if x:
                        total += int(x.get("size") or 0)
        self.cache_sum.setText("缓存可清理 " + fmt_bytes(total))
        for b in (getattr(self, "btn_cache_all_gpu", None),
                  getattr(self, "btn_cache_all_soft", None)):
            if b is not None:
                b._refresh()

    def clean_cache(self):
        """只清理「缓存清理」两张表里勾选的项（不动主表）。"""
        if not self.win.admin_mode:
            return self._need_admin()
        ids, total = [], 0
        all_by_id = {}
        for key, tbl in (("gpu", self.tb_gpu_cache), ("soft", self.tb_soft_cache)):
            by_id = {x["id"]: x for x in self._cache_items.get(key, [])}
            all_by_id.update(by_id)
            for r in range(tbl.rowCount()):
                it = tbl.item(r, 0)
                if it is not None and it.checkState() == Qt.Checked:
                    tid = it.data(Qt.UserRole)
                    x = by_id.get(tid)
                    if x and int(x.get("size") or 0) > 0:
                        ids.append(tid)
                        total += int(x["size"])
        if not ids:
            return info(self, "没有勾选任何缓存项。")
        n_files = sum(int(all_by_id[i].get("files") or 0) for i in ids)
        if not confirm(
                self, "清理缓存",
                "将清理 %d 项缓存，约 %s（%d 个文件）。\n"
                "文件年龄：%s\n\n缓存删后会自动重建（首次加载可能稍慢）。确认清理？"
                % (len(ids), fmt_bytes(total), n_files,
                   S.JUNK_AGE_LABELS.get(self.combo_age.currentData(), "")),
                danger=True):
            return
        self.win.busy("正在清理缓存…")
        scale = self._age_scale()

        def _done(r):
            self.win.idle()
            freed = sum(x.get("freed", 0) for x in (r or []))
            self.scan()
            self.win.notify_changed("overview")
            info(self, "缓存清理完成，释放 %s" % fmt_bytes(freed))

        Tasks.run(self, lambda: S.clean_junk(ids, scale, False), _done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def update_sum(self):
        total = 0
        by_id = {x["id"]: x for x in self.items}
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it is not None and it.checkState() == Qt.Checked:
                x = by_id.get(it.data(Qt.UserRole))
                if x:
                    total += x["size"]
        self.sum.setText("可清理 " + fmt_bytes(total))
        # 扫描透明度：告诉用户本次检查了多少位置、多少个没读到内容
        # （空目录 / 无权限 / 被占用而跳过）—— 否则会觉得「怎么比别的软件扫得少」
        try:
            _cl = [x for x in self.items if x.get("level") != "info"]
            _n = len(_cl)
            _empty = [x for x in _cl if not x.get("size") and not x.get("files")]
            if _n:
                _names = chr(10).join("· " + (x.get("name") or "") for x in _empty[:14])
                self.sum.setToolTip(
                    "本次检查了 %d 个位置；其中 %d 个没有可清理内容"
                    "（目录为空，或读取权限不足 / 文件被占用而跳过）：" % (_n, len(_empty))
                    + chr(10) + (_names or "（无）"))
        except Exception:
            pass
        b = getattr(self, "btn_all", None)
        if b is not None:
            b._refresh()                 # 全选按钮文案与计数跟着勾选状态走

    def clean(self):
        if not self.win.admin_mode:
            return self._need_admin()
        ids, total = [], 0
        by_id = {x["id"]: x for x in self.items}
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                tid = it.data(Qt.UserRole)
                if tid and by_id.get(tid, {}).get("size", 0) > 0:
                    ids.append(tid)
                    total += by_id[tid]["size"]
        if not ids:
            return info(self, "没有选择任何项。")
        caution = [by_id[i]["name"] for i in ids
                   if (by_id[i].get("level") == "caution")]
        tip = ""
        if caution:
            tip = ("\n\n⚠️ 其中包含谨慎项：\n  · " + "\n  · ".join(caution) +
                   "\n（回收站清空后不可恢复；Prefetch 删除后短期内程序启动会变慢）")
            if "hiberfil" in ids:
                tip += ("\n（休眠文件不是直接删除：会执行 powercfg /h off 关闭休眠——"
                        "同时关闭快速启动、笔记本失去休眠但合盖睡眠不受影响；"
                        "清理后可点右上角「恢复休眠」重新开启）")
        # 「是否备份」摆到确认框里让用户当场选 —— 以前是静默决定处置方式，
        # 用户既看不到也选不了。回收站每个文件都要建记录，实测约 45 毫秒/个，
        # 所以把预计耗时也写出来，由用户自己权衡。
        _n_files = sum(int(x.get("files") or 0) for x in self.items
                       if x["id"] in ids)
        _est = max(1, int(_n_files * 0.045))
        _est_txt = ("约 %d 分钟" % round(_est / 60)) if _est >= 90 else ("约 %d 秒" % _est)
        _ok, _bak = confirm_ex(
            self, "确认清理",
            "将清理约 %s 的临时/缓存文件（%d 个文件）。\n\n"
            "「文件年龄」当前为：%s\n"
            "（比这个时间新的文件会原样保留，不参与清理）\n\n"
            "不勾选备份时：直接删除，速度最快。\n"
            "勾选备份时：先移入回收站（可还原），但预计慢 %s。%s"
            % (fmt_bytes(total), _n_files,
               S.JUNK_AGE_LABELS.get(self.combo_age.currentData(), ""),
               _est_txt, tip),
            backup_label="删除前移入回收站（可还原，但很慢）",
            backup_default=False,
            backup_note="提示：临时文件/缓存删了通常没有影响；"
                        "只有拿不准时才需要勾选。")
        if not _ok:
            return
        self.win.busy("正在清理…")
        scale = self._age_scale()

        # 看门狗：后台清理若挂起（某个目录 / 回收站 PowerShell 无响应时
        # subprocess.run 超时收尾可能挂住不返回），既不发 done 也不发 fail，
        # 界面就会「一直显示正在清理」。这里超时只恢复界面，不强杀后台线程
        # （无法可靠 kill，强杀更危险）。
        wd = QTimer(self)
        wd.setSingleShot(True)
        wd.timeout.connect(lambda: (self.win.idle(), warn(
            self, "清理超时",
            "清理长时间未返回（可能某个目录或回收站无响应）。界面已恢复，"
            "后台任务可能仍在跑或已卡住，如仍无结果请重启本软件。")))
        wd.start(600000)              # 10 分钟
        self._clean_wd = wd           # 存引用防被 GC 回收

        def _on_cleaned(r):
            wd.stop()
            self.win.idle()
            freed = sum(x.get("freed", 0) for x in r)
            kept = sum(x.get("skipped", 0) for x in r)
            rec = sum(x.get("recycled", 0) for x in r)
            self.scan()                      # 先启动扫描（异步），对话框期间后台已在跑
            self.win.notify_changed("overview")   # 磁盘余量变了 → 概览页存储重读
            msg = "清理完成，释放 %s" % fmt_bytes(freed)
            if rec:
                msg += "\n\n其中 %d 个文件已移入回收站，可从回收站还原。" % rec
            if kept:
                # 如实报出保留数量：这正是"时间阈值"在起作用，别让用户以为漏清了
                msg += "\n\n另有 %d 个较新的文件按年龄阈值保留了下来。" % kept
            if any(x.get("deferred") for x in r):
                msg += ("\n\n大目录/文件已先移出原位置（无需等待逐个删除），"
                        "剩余空间由后台继续释放。")
            info(self, msg)
        def _on_fail(m):
            wd.stop()
            self.win.idle()
            warn(self, m)
        Tasks.run(self, lambda: S.clean_junk(ids, scale, _bak), _on_cleaned,
                  on_fail=_on_fail)

    # ---------- 休眠文件（hiberfil.sys）恢复 ----------
    def _hiber_btn(self):
        """卡片标题右侧的「恢复休眠」：仅当休眠已关闭时显示（powercfg /h on）。"""
        self.btn_hiber = btn(
            "恢复休眠", on_click=self._hiber_restore,
            tip="休眠当前是关闭的；点这里执行 powercfg /h on 重新开启（休眠文件会重建）")
        self.btn_hiber.setVisible(False)
        return self.btn_hiber

    def _hiber_restore(self):
        if not self.win.admin_mode:
            return self._need_admin()
        if not confirm(self, "恢复休眠",
                       "将执行 powercfg /h on 重新开启系统休眠。\n\n"
                       "系统会按内存大小重新生成休眠文件 hiberfil.sys（通常占几 GB 磁盘空间），"
                       "并恢复休眠 / 快速启动功能。继续？"):
            return
        self.win.busy("正在恢复休眠…")

        def _done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "已恢复休眠（powercfg /h on）。休眠文件会按内存大小重新生成。")
            else:
                warn(self, "恢复休眠失败：%s" % (r.get("msg") or "未知原因"))
            self.scan()          # 重扫，刷新休眠项体积与「恢复休眠」按钮

        Tasks.run(self, lambda: S.hiber_set(True), _done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _shader_scan(self):
        """扫描着色器缓存目录体积（只读，逐目录 + 合计）。"""
        def done(r):
            r = r or {}
            items = r.get("items") or []
            parts = []
            for it in items:
                if it.get("exists"):
                    parts.append("%s：%s（%d 个文件）"
                                 % (it["label"], fmt_bytes(it["size"]), it["files"]))
                else:
                    parts.append("%s：本机未找到" % it["label"])
            self.lb_shader.setText(
                "合计 %s" % fmt_bytes(r.get("total_size") or 0)
                + ("\n" + "\n".join(parts) if parts else ""))

        Tasks.run(self, S.shader_cache_scan, done,
                  on_fail=lambda m: self.load_fail(self.lb_shader, "着色器缓存", m))

    def _shader_clean(self):
        """清空本机存在的着色器缓存目录内容（不删目录本身）。"""
        if not confirm(self, "清理着色器缓存",
                       "将清空本机存在的显卡着色器缓存目录内容。\n\n"
                       "着色器缓存是可再生缓存，删除安全；但首次进游戏 / 程序会"
                       "重新编译、可能短暂卡顿。\n只删目录里的文件与子目录，"
                       "不删目录本身。"):
            return
        self.win.busy("正在清理着色器缓存…")

        def done(r):
            self.win.idle()
            r = r or {}
            msg = "已清理 %s，删除 %d 个文件" % (
                fmt_bytes(r.get("freed") or 0), r.get("removed_files") or 0)
            errs = r.get("errors") or []
            if errs:
                msg += "\n\n失败 %d 项：\n· %s" % (len(errs), "\n· ".join(errs[:10]))
            info(self, msg)
            self._shader_scan()          # 清理后重扫，回读复核剩余体积

        Tasks.run(self, lambda: S.shader_cache_clean(), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])
