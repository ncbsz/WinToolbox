# -*- coding: utf-8 -*-
"""CPU 调试页面。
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

class CpuTunePage(Page):
    title = "CPU 调试"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        self.topo = None
        self._core_cells = {}

        # ---- 1. 实时状态 ----
        f1, v1 = card("CPU 实时状态")
        self.lb_name = QLabel("读取中…"); self.lb_name.setObjectName("Muted")
        self.lb_name.setWordWrap(True)
        self.pill_temp = pill("温度 —", "blue")
        row0 = QHBoxLayout()
        row0.addWidget(self.lb_name, 1)
        row0.addWidget(self.pill_temp)
        v1.addLayout(row0)
        self.core_grid = QGridLayout()
        self.core_grid.setSpacing(6)
        v1.addLayout(self.core_grid)
        root.addWidget(f1)

        # ---- 2. 使用说明（本页怎么用，一看就懂） ----
        f_help, v_help = card("使用说明")
        v_help.addWidget(notice(HELP_CPU, "info"))
        root.addWidget(f_help)

        # ---- 3. 大小核调度 ----
        f3, v3 = card("大小核调度（Intel 混合架构）")
        self.lb_topo = QLabel("读取中…"); self.lb_topo.setObjectName("Muted")
        self.lb_topo.setWordWrap(True)
        v3.addWidget(self.lb_topo)
        r4 = QHBoxLayout()
        self.proc_q = QLineEdit()
        self.proc_q.setPlaceholderText("搜索进程名")
        self.proc_q.setMaximumWidth(240)
        self.proc_q.textChanged.connect(self._paint_procs)
        r4.addWidget(self.proc_q)
        self.proc_n = pill("—", "")
        r4.addWidget(self.proc_n)
        r4.addStretch(1)
        r4.addWidget(btn("检测最忙线程", on_click=self.detect_render_thread,
                       tip="两次采样找出最忙线程（通常是渲染线程）"))
        self.btn_procs = btn("刷新进程", on_click=lambda: self.load_procs(True))
        r4.addWidget(self.btn_procs)
        v3.addLayout(r4)

        # 进程列表：图标 + 名称 / PID / 内存 / CPU / GPU（与内存性能页同款交互）
        self.proc_table = make_table(["进程", "PID", "内存", "CPU", "GPU"], sortable=True)
        attach_reveal(self.proc_table,
                      lambda t, r: t.item(r, 0).data(Qt.UserRole) or "")
        self.proc_table.setMaximumHeight(232)
        self.proc_icons = {}
        v3.addWidget(self.proc_table)

        self.lb_aff = QLabel(""); self.lb_aff.setObjectName("Muted")
        self.lb_aff.setWordWrap(True)
        v3.addWidget(self.lb_aff)
        r_aff_bind = QHBoxLayout()
        self.btn_bind_render = btn("绑定该线程到 P 核", "Primary",
                                   on_click=self.bind_render_thread,
                                   tip="把检测到的最忙线程（渲染线程）绑到 P 核")
        self.btn_bind_render.setVisible(False)
        r_aff_bind.addWidget(self.btn_bind_render)
        r_aff_bind.addStretch(1)
        v3.addLayout(r_aff_bind)
        self._render_tid = None
        root.addWidget(f3)

        # ---- 4. 调度增强（自定义核心 / 强亲和 / 优先级 / 工作集） ----
        f35, v35 = card("调度增强（自定义核心 · 优先级 · 工作集）")
        v35.addWidget(notice(
            "针对上表**选中的进程**生效：点上方快捷按钮可快速勾选核心组合（P/E 核、"
            "仅物理核、CCD0），再点「应用到选中进程」绑核；「强亲和」会同时贯穿该"
            "进程的所有线程；还能单独调内存 / IO 优先级、释放工作集。", "info"))
        self.sel_grid = QGridLayout(); self.sel_grid.setSpacing(4)
        v35.addLayout(self.sel_grid)

        r6 = QHBoxLayout()
        r6.addWidget(btn("全选", on_click=lambda: self._sel_cores("all")))
        r6.addWidget(btn("仅 P 核", on_click=lambda: self._sel_cores("P")))
        r6.addWidget(btn("仅 E 核", on_click=lambda: self._sel_cores("E")))
        r6.addWidget(btn("仅物理核", on_click=lambda: self._sel_cores("PHYS"),
                       tip="每个物理核只勾一个逻辑核，避开超线程兄弟核"))
        r6.addWidget(btn("绑到 CCD0", on_click=lambda: self._sel_cores("CCD0"),
                       tip="只勾第一个 CCD（AMD Ryzen 跨 CCD 有延迟，同 CCD 更快）"))
        r6.addWidget(btn("清空", on_click=lambda: self._sel_cores("none")))
        r6.addSpacing(12)
        self.cb_strong = QCheckBox("强亲和（贯穿所有线程）")
        r6.addWidget(self.cb_strong)
        r6.addStretch(1)
        r6.addWidget(btn("应用到选中进程", "Primary", on_click=self.apply_core_sel))
        r6.addWidget(btn("恢复全部核心", on_click=self.restore_cores))
        v35.addLayout(r6)

        r7 = QHBoxLayout()
        r7.addWidget(QLabel("内存优先级："))
        self.combo_memprio = QComboBox()
        for _lv, _nm in sorted(S.MEM_PRIORITY_NAMES.items()):
            self.combo_memprio.addItem(_nm, _lv)
        self.combo_memprio.setCurrentIndex(3)
        r7.addWidget(self.combo_memprio)
        r7.addWidget(btn("应用", on_click=self.apply_mem_prio))
        r7.addSpacing(14)
        r7.addWidget(QLabel("IO 优先级："))
        self.combo_ioprio = QComboBox()
        for _lv, _nm in sorted(S.IO_PRIORITY_NAMES.items()):
            self.combo_ioprio.addItem(_nm, _lv)
        self.combo_ioprio.setCurrentIndex(2)
        r7.addWidget(self.combo_ioprio)
        r7.addWidget(btn("应用", on_click=self.apply_io_prio))
        r7.addStretch(1)
        v35.addLayout(r7)

        r8 = QHBoxLayout()
        r8.addWidget(btn("释放选中进程工作集", on_click=self.free_ws_sel))
        r8.addWidget(btn("释放全部进程工作集", on_click=self.free_ws_all))
        r8.addStretch(1)
        v35.addLayout(r8)

        self.lb_sched = QLabel(""); self.lb_sched.setObjectName("Muted")
        self.lb_sched.setWordWrap(True)
        v35.addWidget(self.lb_sched)
        root.addWidget(f35)

        # ---- 5. 前台/后台时间片比例（#8）----
        f_ts, v_ts = card("前台时间片（Win32PrioritySeparation）")
        v_ts.addWidget(notice(
            "控制前台（活动窗口，如游戏）与后台进程的 CPU 时间片比例。"
            "短时间片 + 前台 3:1 对游戏最友好；改后需<b>重启</b>生效。"
            "写前自动备份原值、写后回读复核。", "info"))
        r_ts = QHBoxLayout()
        r_ts.addWidget(QLabel("时间片策略"))
        self.cb_timeslice = QComboBox()
        for _v, _l in [(38, "短可变 + 前台 3:1（游戏推荐）"),
                       (37, "短可变 + 前台 2:1"),
                       (36, "短可变 + 前后台 1:1"),
                       (42, "短固定 + 前台 3:1"),
                       (41, "短固定 + 前台 2:1"),
                       (40, "短固定 + 前后台 1:1"),
                       (22, "长可变 + 前台 3:1"),
                       (21, "长可变 + 前台 2:1"),
                       (20, "长可变 + 前后台 1:1"),
                       (26, "长固定 + 前台 3:1"),
                       (25, "长固定 + 前台 2:1"),
                       (24, "长固定 + 前后台 1:1（后台服务）")]:
            self.cb_timeslice.addItem(_l, _v)
        r_ts.addWidget(self.cb_timeslice)
        r_ts.addWidget(btn("应用", "Primary", on_click=self.apply_timeslice,
                           tip="设置前台/后台进程的 CPU 时间片比例（需重启生效）"))
        r_ts.addWidget(btn("还原", on_click=self.restore_timeslice,
                           tip="还原时间片比例到修改前的值"))
        r_ts.addStretch(1)
        v_ts.addLayout(r_ts)
        self.lb_timeslice = QLabel("读取中…"); self.lb_timeslice.setObjectName("Muted")
        self.lb_timeslice.setWordWrap(True)
        v_ts.addWidget(self.lb_timeslice)
        root.addWidget(f_ts)

        root.addStretch(1)

        # ---- 定时器 ----
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    # ---------- 生命周期 ----------
    def refresh(self):
        # 加 _topo_loading 门闩：refresh 与 1 秒 tick 可能同时进来，
        # 没有它就会各起一次 CPU 拓扑查询（那要读注册表 + 计算，不该跑两遍）
        if self.topo is None and not getattr(self, "_topo_loading", False):
            self._topo_loading = True

            def _topo_fail(*_a):
                self._topo_loading = False
            Tasks.run(self, S.cpu_topology, self._got_topo, on_fail=_topo_fail)
        # 首屏立刻取一次每核占用（不等 1 秒心跳）：tick 自带防重入，重复调用安全。
        self.tick()
        self._load_timeslice()

    def _load_procs_later(self):
        self._procs_pending = False
        self.load_procs()

    def on_exit(self):
        pass

    # ---------- 前台时间片（#8） ----------
    def _load_timeslice(self):
        """读当前前台/后台时间片比例，回填下拉。"""
        def got(r):
            r = r or {}
            if r.get("ok"):
                raw = r.get("raw")
                if raw is not None:
                    ix = self.cb_timeslice.findData(int(raw))
                    if ix >= 0:
                        self.cb_timeslice.setCurrentIndex(ix)
                self.lb_timeslice.setText("当前：%s" % r.get("label", ""))
            else:
                self.lb_timeslice.setText("读取失败：%s" % r.get("msg", ""))

        Tasks.run(self, S.timeslice_get, got,
                  on_fail=lambda m: self.load_fail(self.lb_timeslice, "前台时间片", m))

    def apply_timeslice(self):
        val = self.cb_timeslice.currentData()
        self.win.busy("正在写入时间片策略…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                self.lb_timeslice.setText("%s（已写入，需重启生效）" % r.get("label", ""))
                info(self, "时间片策略已写入，重启后生效")
            else:
                self.lb_timeslice.setText("写入失败：%s" % r.get("msg", ""))
                warn(self, r.get("msg") or "写入失败")

        Tasks.run(self, lambda: S.timeslice_set(val), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_timeslice(self):
        self.win.busy("正在还原时间片策略…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "时间片策略已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._load_timeslice()

        Tasks.run(self, S.timeslice_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 拓扑 / 渲染 ----------
    def _core_cols(self):
        """核心单元的列数：按页面宽度能放几列（每列约 190px），最多 4 列。"""
        w = self.width()
        if w <= 0:
            return 4
        _sc = getattr(self.win, "scale", 1.0) or 1.0
        return max(1, min(4, int(w // (190 * _sc))))

    def _got_topo(self, t):
        self._topo_loading = False
        self.topo = t
        if not t:
            self.lb_name.setText("无法读取 CPU 拓扑")
            return
        mixed = bool(t.get("p_logicals")) and bool(t.get("e_logicals"))
        if mixed:
            self.lb_name.setText("%s  ·  %d 逻辑处理器（P 核 %d / E 核 %d）  ·  基频 %d MHz"
                                 % (t["name"], t["logical"], t["p_cores"], t["e_cores"],
                                    t["base_mhz"]))
        else:
            # 非大小核（AMD 全大核 / 老 Intel）：所有核 EfficiencyClass 相同，P/E 无区分，
            # 别显示「P 核 0 / E 核 N」误导用户以为有能效核。
            self.lb_name.setText("%s  ·  %d 逻辑处理器  ·  基频 %d MHz"
                                 % (t["name"], t["logical"], t["base_mhz"]))
        pset = set(t["p_logicals"]) if mixed else set()
        # 每逻辑处理器一个小单元：P 核绿框、E 核灰框（非大小核统一标 C = 普通核）
        while self.core_grid.count():
            it = self.core_grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._core_cells = {}
        self._core_frames = {}   # 存每个核心单元的 QFrame，供 resize 时重排
        # 列数按宽度降级：每个核心单元最小约 190px，12 核固定 4 列就要 760+，
        # 800×600 下把卡片顶出 109px。窄屏降到 3 列（12 核 = 4 行）。
        _cols = self._core_cols()
        for i in range(t["logical"]):
            f = QFrame(); f.setObjectName("CatCard")
            fl = QVBoxLayout(f); fl.setContentsMargins(8, 6, 8, 6); fl.setSpacing(2)
            tag = ("P" if i in pset else "E") if mixed else "C"
            lb = QLabel("%s%d" % (tag, i)); lb.setObjectName("Muted")
            bar = QProgressBar(); bar.setRange(0, 100); bar.setValue(0)
            bar.setTextVisible(False)
            bar.setObjectName("Gpu" if tag != "E" else "Disk")
            val = QLabel("—"); val.setObjectName("Mono")
            fl.addWidget(lb); fl.addWidget(bar); fl.addWidget(val)
            self.core_grid.addWidget(f, i // _cols, i % _cols)
            self._core_cells[i] = (bar, val)
            self._core_frames[i] = f
        self._build_core_sel(t)          # 同步「调度增强」里的核心勾选框

    def _relayout_cores(self):
        """按当前窗口宽度重排核心格子。

        ⚠️ 原来只在 _got_topo（首次读拓扑）时按当时的宽度算一次列数，之后
        窗口拉大/拉小都不会变 —— 12 核永远停在初始的 4 列（窄屏下被顶出视口）。
        这里把列数重算 + 重新 addWidget 到网格（同 grid 里 reposition 即可）。
        """
        _frames = getattr(self, "_core_frames", None)
        if not _frames:
            return
        _cols = self._core_cols()
        for i, f in _frames.items():
            self.core_grid.addWidget(f, i // _cols, i % _cols)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not getattr(self, "_core_frames", None):
            return
        # 拖窗口会连发几十次 resizeEvent，防抖：停手 150ms 后才重排一次。
        try:
            self._core_relayout_timer.start(150)
        except (AttributeError, RuntimeError):
            self._core_relayout_timer = QTimer(self)
            self._core_relayout_timer.setSingleShot(True)
            self._core_relayout_timer.timeout.connect(self._relayout_cores)
            self._core_relayout_timer.start(150)

    def tick(self):
        if not page_active(self):
            return
        # ⚠️ 防重入：1s 心跳和 refresh 都会触发 tick，而 cpu_per_core / cpu_temp
        # 各要起一个 PowerShell（单次 0.6~2s）。上一拍没回来就再排一次，会并发
        # 多个 PowerShell 互相抢 CPU —— 实测首屏 3 个 cpu_per_core 同时跑，
        # 单次从 0.6s 涨到 3.1s，整页 5.9s。用「上一次没回来就跳过」即可，
        # 8 秒硬超时兜底（万一回调丢了也不会把心跳永久卡死）。
        _now = time.time()
        if getattr(self, "_tick_busy", False) and _now - getattr(self, "_tick_at", 0) < 8:
            return
        self._tick_busy = True
        self._tick_at = _now
        if self.topo is None and not getattr(self, "_topo_loading", False):
            self._topo_loading = True
            Tasks.run(self, S.cpu_topology, self._got_topo,
                      on_fail=lambda *_: setattr(self, "_topo_loading", False))
        Tasks.run(self, S.cpu_per_core, self._got_core,
                  on_fail=lambda *_: None)  # 刻意静默：1 秒轮询，不能弹框
        # 失败时防重入锁由 8 秒硬超时兜底（见函数开头），不在这里复位 ——
        # 审计要求所有静默点必须是 `on_fail=lambda *_: None  # 刻意静默：<理由>`
        Tasks.run(self, S.cpu_temp, lambda v: self.pill_temp.setText(
            "温度 %s" % fmt_temp(v)), on_fail=lambda *_: None)  # 刻意静默：1 秒轮询，不能弹框

    def _got_core(self, d):
        self._tick_busy = False          # 主信号回来了，解锁下一拍
        # 进程表（枚举 300 进程约 2 秒）等核心数据落地后再加载，避免两个
        # PowerShell 并发互相拖慢（实测并发时 cpu_per_core 从 0.6s 涨到 2.9s）。
        if not getattr(self, "_procs_started", False):
            self._procs_started = True
            QTimer.singleShot(150, self.load_procs)
        if not d:
            return
        for c in d.get("cores", []):
            cell = self._core_cells.get(c["id"])
            if not cell:
                continue
            bar, val = cell
            u = c.get("util")
            m = c.get("mhz")
            bar.setValue(int(u or 0))
            val.setText("%d%% · %s" % (round(u or 0),
                                       ("%dMHz" % round(m)) if m else "—"))

    # ---------- 调度控制 ----------
    # ---------- 大小核 ----------
    def load_procs(self, force=False):
        '''进程列表：一次运行只读一遍；点「刷新进程」才重新枚举。'''
        if force:
            self.sess_invalidate("procs")
        Tasks.run_cached(self, "procs", lambda: S.list_processes(300),
                         self._got_procs,
                         on_fail=lambda *_: self.proc_n.setText("读取失败"))

    def _got_procs(self, procs):
        self._procs = procs or []
        self._paint_procs()

    def _paint_procs(self):
        """进程表：搜索过滤 + 程序图标（与软件管理页同款）。"""
        kw = self.proc_q.text().strip().lower()
        rows = [p for p in getattr(self, "_procs", [])
                if not kw or kw in (p["name"] or "").lower()]
        tbl = self.proc_table
        tbl.setSortingEnabled(False)
        # ⚠️ 逐行 insertRow + 逐格 setItem 会让 300 行进程表多卡 1~2 秒
        # （每次 insertRow 都重排、每格 setItem 都重绘）。一次分配行数 +
        # 填充期间关掉重绘，行高用 defaultSectionSize 统一设一次即可。
        tbl.setUpdatesEnabled(False)
        tbl.verticalHeader().setDefaultSectionSize(28)
        tbl.setRowCount(len(rows))
        try:
            for i, p in enumerate(rows):
                it0 = QTableWidgetItem(p["name"])
                it0.setFlags(it0.flags() & ~Qt.ItemIsEditable)
                it0.setIcon(self._proc_icon(p))
                it0.setToolTip("%s\n%s" % (p["name"], p.get("exe") or "(无路径信息)"))
                it0.setData(Qt.UserRole, p.get("exe") or "")   # 右键「定位文件夹」用
                tbl.setItem(i, 0, it0)
                it1 = SortItem(str(p["pid"]))
                it1.setFlags(it1.flags() & ~Qt.ItemIsEditable)
                it1.setData(Qt.UserRole + 1, p["pid"])       # 排序后仍能取回真实 PID
                tbl.setItem(i, 1, it1)
                it2 = SortItem(fmt_bytes(p["mem"]))
                it2.setFlags(it2.flags() & ~Qt.ItemIsEditable)
                it2.setData(Qt.UserRole + 1, p["mem"])
                tbl.setItem(i, 2, it2)
                # CPU / GPU：数值存 UserRole+1 按数值排序；取不到显示「—」
                for c, key in ((3, "cpu"), (4, "gpu")):
                    v = p.get(key)
                    it = SortItem(("%.1f%%" % v) if v is not None else "—")
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    if v is not None:
                        it.setData(Qt.UserRole + 1, float(v))
                    tbl.setItem(i, c, it)
        finally:
            tbl.setUpdatesEnabled(True)
        tbl.setSortingEnabled(True)
        tbl.setColumnWidth(0, 230)

        tbl.setColumnWidth(1, 72)
        tbl.setColumnWidth(2, 92)
        tbl.setColumnWidth(3, 64)
        tbl.setColumnWidth(4, 64)
        self.proc_n.setText("%d 个" % len(rows))
        self._proc_rows = rows

    def _proc_icon(self, p):
        """按 exe 路径取系统图标（按路径缓存，同一程序的多进程共用）。"""
        exe = (p.get("exe") or "").strip()
        key = exe.lower() or ("pid_" + str(p.get("pid")))
        hit = self.proc_icons.get(key)
        if hit is not None:
            return hit
        from PySide6.QtWidgets import QFileIconProvider
        icon = QFileIconProvider().icon(QFileIconProvider.File)
        if exe and os.path.exists(exe):
            try:
                icon = QFileIconProvider().icon(QFileInfo(exe))
            except Exception:
                pass
        self.proc_icons[key] = icon
        return icon

    def _selected_pid(self):
        """当前选中进程的 PID。表格可排序，所以 PID 存在单元格 UserRole 里。"""
        tbl = self.proc_table
        r = tbl.currentRow()
        if r < 0:
            return None
        it = tbl.item(r, 1)
        return it.data(Qt.UserRole + 1) if it else None

    def _protected_name(self, pid):
        """命中系统关键进程白名单则返回进程名，否则返回 None（纯护栏）。"""
        rec = next((x for x in getattr(self, "_proc_rows", [])
                    if x.get("pid") == pid), None)
        name = (rec or {}).get("name") or ""
        return name if (name and S.is_protected(name)) else None

    def detect_render_thread(self):
        """检测选中进程里最忙的线程（通常是渲染线程）。只读检测，不改系统。"""
        pid = self._selected_pid()
        if not pid:
            return info(self, "请先在列表里选择一个进程。")
        if self._protected_name(pid):
            return info(self, "系统关键进程，已跳过保护")
        self.win.busy("正在检测最忙线程（采样约 0.5 秒）…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                self._render_tid = r.get("tid")
                self.lb_aff.setText(
                    "最忙线程 TID=%d，采样期 CPU 占用 %.1f%%（共 %d 个线程）。"
                    "可点下方按钮把它单独绑到 P 核。" %
                    (r["tid"], r.get("busy_pct"), r.get("threads")))
                self.btn_bind_render.setVisible(True)
            else:
                self.lb_aff.setText("检测失败：%s" % r.get("err", "未知"))

        Tasks.run(self, lambda: S.detect_busy_thread(int(pid)), done,
                  on_fail=lambda m: (self.win.idle(),
                                     self.lb_aff.setText("检测失败：%s" % m))[1])

    def bind_render_thread(self):
        """把检测到的最忙线程单独绑定到 P 核（无 P 核则绑全部核心）。"""
        tid = getattr(self, "_render_tid", None)
        if not tid:
            return info(self, "请先检测最忙线程。")
        topo = self.topo or {}
        cores = (topo.get("p_logicals") or
                 list(range(int(topo.get("logical") or 1))))
        r = S.set_thread_affinity(int(tid), cores)
        if r.get("ok"):
            self.lb_aff.setText("已把线程 TID=%d 绑定到核心 %s"
                                % (tid, r.get("cores")))
        else:
            self.lb_aff.setText("绑定失败：%s" % r.get("err"))

    def _build_core_sel(self, topo):
        """按拓扑重建「调度增强」里的核心勾选框（P / E 核用 tooltip 区分）。"""
        while self.sel_grid.count():
            it = self.sel_grid.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self.core_chk = []
        n = int((topo or {}).get("logical") or 0)
        pset = set((topo or {}).get("p_logicals") or [])
        eset = set((topo or {}).get("e_logicals") or [])
        mixed = bool(pset) and bool(eset)
        for c in range(n):
            cb = QCheckBox(str(c))
            cb.setChecked(True)
            cb.setToolTip(("P 核（性能核）" if c in pset else "E 核（能效核）")
                          if mixed else "核心（非大小核架构）")
            self.core_chk.append((c, cb))
            self.sel_grid.addWidget(cb, c // 8, c % 8)

    def _sel_cores(self, mode):
        topo = self.topo or {}
        pset = set(topo.get("p_logicals") or [])
        eset = set(topo.get("e_logicals") or [])
        phys = ccd0 = set()
        if mode == "PHYS":
            # 每个物理核只勾第一个逻辑核（避开 SMT 超线程兄弟核）
            phys = {c["logicals"][0] for c in topo.get("cores", [])
                    if c.get("logicals")}
        elif mode == "CCD0":
            # 只勾第一个 CCD（L3 分组）。单 CCD 机器上无跨 CCD 延迟问题，
            # 提示后保持勾选不变（别静默清空勾选让用户困惑）。
            ccds = S.cpu_ccds()
            if len(ccds) < 2:
                info(self, "本机只有一个 CCD（无跨 CCD 延迟问题），无需绑定。")
                return
            ccd0 = set(ccds[0].get("logicals") or [])
        for c, cb in getattr(self, "core_chk", []):
            cb.setChecked(mode == "all" or (mode == "P" and c in pset)
                          or (mode == "E" and c in eset)
                          or (mode == "PHYS" and c in phys)
                          or (mode == "CCD0" and c in ccd0))

    def _checked_cores(self):
        return [c for c, cb in getattr(self, "core_chk", []) if cb.isChecked()]

    def apply_core_sel(self):
        if not self.win.admin_mode:
            return self._need_admin()
        pid = self._selected_pid()
        if not pid:
            return info(self, "请先在上面的进程表里选中一个进程。")
        pname = self._protected_name(pid)
        if pname:
            return info(self, "%s 是系统关键进程，已跳过保护" % pname)
        cores = self._checked_cores()
        if not cores:
            return info(self, "请至少勾选一个核心。")
        strong = self.cb_strong.isChecked()
        self.win.busy("正在设置亲和…")
        Tasks.run(self, lambda: S.set_process_affinity_cores(pid, cores, strong),
                  lambda r: (self.win.idle(), self._after_aff(r, pid)),
                  on_fail=lambda m: (self.win.idle(), warn(self, "设置失败：" + m))[1])

    def _after_aff(self, r, pid):
        r = r or {}
        if not r.get("ok"):
            return warn(self, r.get("err") or "设置失败")
        extra = ""
        if r.get("threads"):
            extra = "，同时绑定 %d 个线程%s" % (
                r["threads"], ("（%d 个失败）" % r["failed"]) if r.get("failed") else "")
        self.lb_sched.setText("已把 PID %s 绑定到核心 %s（掩码 0x%X）%s"
                              % (pid, r.get("cores"), r.get("mask", 0), extra))
        self._refresh_sched(pid)

    def restore_cores(self):
        if not self.win.admin_mode:
            return self._need_admin()
        pid = self._selected_pid()
        if not pid:
            return info(self, "请先在上面的进程表里选中一个进程。")
        pname = self._protected_name(pid)
        if pname:
            return info(self, "%s 是系统关键进程，已跳过保护" % pname)
        Tasks.run(self, lambda: S.restore_process_affinity(pid),
                  lambda r: (self.win.idle(), self._after_aff(r, pid)),
                  on_fail=lambda m: (self.win.idle(), warn(self, "恢复失败：" + m))[1])

    def apply_mem_prio(self):
        if not self.win.admin_mode:
            return self._need_admin()
        pid = self._selected_pid()
        if not pid:
            return info(self, "请先在上面的进程表里选中一个进程。")
        pname = self._protected_name(pid)
        if pname:
            return info(self, "%s 是系统关键进程，已跳过保护" % pname)
        lv = self.combo_memprio.currentData()
        Tasks.run(self, lambda: S.set_process_memory_priority(pid, lv),
                  lambda r: (self.win.idle(), self._after_prio("内存", r, pid)),
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def apply_io_prio(self):
        if not self.win.admin_mode:
            return self._need_admin()
        pid = self._selected_pid()
        if not pid:
            return info(self, "请先在上面的进程表里选中一个进程。")
        pname = self._protected_name(pid)
        if pname:
            return info(self, "%s 是系统关键进程，已跳过保护" % pname)
        lv = self.combo_ioprio.currentData()
        Tasks.run(self, lambda: S.set_process_io_priority(pid, lv),
                  lambda r: (self.win.idle(), self._after_prio("IO", r, pid)),
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _after_prio(self, kind, r, pid):
        r = r or {}
        if not r.get("ok"):
            return warn(self, r.get("err") or "设置失败")
        self.lb_sched.setText("已把 PID %s 的%s优先级设为 %s"
                              % (pid, kind, r.get("level")))
        self._refresh_sched(pid)

    def free_ws_sel(self):
        pid = self._selected_pid()
        if not pid:
            return info(self, "请先在上面的进程表里选中一个进程。")
        Tasks.run(self, lambda: S.release_working_set(pid),
                  lambda r: self.lb_sched.setText(
                      "已释放 PID %s 的工作集" % pid if (r or {}).get("ok")
                      else "释放失败：%s" % (r or {}).get("err")),
                  on_fail=lambda m: self.lb_sched.setText("释放失败：" + m))

    def free_ws_all(self):
        self.win.busy("正在释放全部进程工作集…")
        Tasks.run(self, S.release_working_set_all,
                  lambda r: (self.win.idle(), self.lb_sched.setText(
                      "已释放 %d 个进程的工作集（跳过 %d 个无权限进程）"
                      % ((r or {}).get("done", 0), (r or {}).get("skipped", 0))))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _refresh_sched(self, pid):
        Tasks.run(self, lambda: S.process_sched_state(pid),
                  lambda r: self._show_sched(pid, r),
                  on_fail=lambda m: self.load_fail(
                      self.lb_sched, "该进程的调度状态", m))

    def _show_sched(self, pid, r):
        r = r or {}
        if not r.get("ok"):
            return
        self.lb_sched.setText(
            "PID %s 当前：亲和 0x%X（%d 个核心）· 优先级 %s · 内存优先级 %s"
            % (pid, r.get("affinity", 0), bin(r.get("affinity", 0)).count("1"),
               r.get("priority_name"), r.get("memory_name")))
