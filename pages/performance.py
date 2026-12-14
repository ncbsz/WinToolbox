# -*- coding: utf-8 -*-
"""内存与性能页面。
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
                               QGridLayout, QMenu, QProgressBar, QSizePolicy,
                               QFileDialog, QListWidget, QListWidgetItem)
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
from ui_widgets import NumberTween, BarTween, Sparkline, HueBar, page_active, restyle, _cls, _set, _rich_text_lines, _rich_text_height, fit_label, TrendChart
from pages.dialogs import BootDialog, BsodDialog, EventLogDialog
import ui_icons as _UI
from ui_kit import style_menu

class PerfPage(Page):
    title = "内存与性能"

    # 同时监控的进程上限：3 条曲线还能分清，再多彩色也不够用（且每多一个就多一份采样）
    _LEAK_MAX = 3
    # 每个进程一条线，颜色取调色板里能区分的三种（深浅色主题各自取值）
    _LEAK_COLORS = ("ACCENT_MEM", "ACCENT_GPU", "WARN")

    # 内存清理（NtSetSystemInformation）：命令枚举 → 按钮文案
    _MEM_CLEAR_LABELS = {2: "清空工作集", 3: "刷写修改列表",
                         4: "清理待机列表", 5: "清理低优先级待机列表"}
    # 按钮上的文案（带使用提示）+ 悬浮说明。清空工作集会换出运行中进程的内存，
    # 打游戏时点了必卡；清理待机列表只动系统文件缓存，不碰游戏进程。
    # ⚠️ 文案不能太长：800×600 下 4 个按钮横排，太长会横向溢出（审计㊽守着）。
    _MEM_CLEAR_BTNS = {
        2: ("清空工作集!", "把运行中游戏/程序的内存换出到磁盘，"
            "恢复前会卡顿几秒，慎用"),
        3: ("刷写修改列表", "把脏页写回磁盘，可能有短暂 I/O 高峰"),
        4: ("清理待机列表✓", "只清理系统文件缓存，不碰运行中的程序，推荐"),
        5: ("清理低优先级待机列表✓", "最温和的一档，打游戏时清理也不会卡，推荐"),
    }

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        # 5 张指标卡横排：宽屏一行 5 张，窄屏自动折行（3+2）。
        # 固定横排时 800×600 下横向溢出 79px —— 每张卡最小 ~160px，5 张 + 间距就超视口。
        top = QGridLayout(); top.setSpacing(12)
        self._perf_cards = []
        defs = [("CPU", "cpu"), ("内存", "mem"), ("GPU", "gpu"),
                ("磁盘", "disk"), ("网络", "net")]
        self.bars = {}
        for label, key in defs:
            f, v = card()
            k = QLabel(label + "占用" if key != "net" else "网络速率"); k.setObjectName("StatK")
            val = QLabel("—"); val.setObjectName("StatV")
            bar = QProgressBar(); bar.setRange(0, 100); bar.setTextVisible(False)
            bar.setObjectName({"cpu": "Cpu", "mem": "Mem", "gpu": "Gpu",
                               "disk": "Disk", "net": "Net"}[key])
            sub = QLabel(""); sub.setObjectName("Mono"); sub.setWordWrap(True)
            v.addWidget(k); v.addWidget(val); v.addWidget(bar); v.addWidget(sub)
            self._perf_cards.append(f)
            top.addWidget(f, 0, len(self._perf_cards) - 1)
            self.bars[key] = (val, sub, bar)
        self._perf_top = top
        root.addLayout(top)

        f4, v4 = card("占用最高的进程")
        b = QHBoxLayout()
        b.addStretch(1)
        b.addWidget(btn("整理所选进程", on_click=self.trim_one))
        # 进程表已每秒自动刷新（见 _auto_procs），手动刷新按钮换成「一键整理」
        b.addWidget(btn("一键整理", "Primary", on_click=self.trim_all))
        v4.addLayout(b)
        self.table = make_table(["进程", "PID", "内存占用", "CPU", "GPU"], sortable=True,
                                multi=True)
        attach_reveal(self.table,
                      lambda t, r: t.item(r, 0).data(Qt.UserRole) or "")
        v4.addWidget(self.table, 1)
        root.addWidget(f4, 1)

        # ---- 内存清理（NtSetSystemInformation，RAMMap / Mem Reduct 同款）----
        f6, v6 = card("内存清理")
        v6.addWidget(notice(
            "清空工作集会换出运行中程序的内存，恢复前会卡一下；清理待机列表只动系统缓存，"
            "更温和。执行后显示净释放量。", "info"))
        self.mem_clear_btns = {}
        bmc = QHBoxLayout()
        bmc.setSpacing(10)
        for cmd, label in self._MEM_CLEAR_LABELS.items():
            text, tip = self._MEM_CLEAR_BTNS.get(cmd, (label, None))
            bb = btn(text, on_click=lambda _c=False, c=cmd: self._mem_clear(c),
                     tip=tip)
            self.mem_clear_btns[cmd] = bb
            bmc.addWidget(bb)
        bmc.addStretch(1)
        v6.addLayout(bmc)
        self.lb_mem_clear = QLabel("")
        self.lb_mem_clear.setObjectName("Muted")
        self.lb_mem_clear.setWordWrap(True)
        v6.addWidget(self.lb_mem_clear)
        if not self.win.admin_mode:
            for _b in self.mem_clear_btns.values():
                _b.setEnabled(False)
            self.lb_mem_clear.setText(
                "需要管理员权限：清理系统内存列表要求提升 "
                "SeProfileSingleProcessPrivilege，请以管理员身份重新运行。")
        root.addWidget(f6)

        # ---- 计时器精度（NtQueryTimerResolution / timeBeginPeriod）----
        f7, v7 = card("计时器精度")
        v7.addWidget(notice(
            "不需要管理员；本程序退出后自动释放。提升会增加唤醒次数、影响续航。", "warn"))
        row_t = QHBoxLayout()
        self.lb_timer = QLabel("读取中…"); self.lb_timer.setObjectName("Mono")
        self.lb_timer.setWordWrap(True)
        row_t.addWidget(self.lb_timer, 1)
        self.btn_timer_on = btn("提升到 1ms", "Primary", on_click=self._timer_on,
                               tip="把系统计时器分辨率从约 15.6ms 提升到 1ms，降低输入/渲染延迟")
        self.btn_timer_off = btn("恢复默认", on_click=self._timer_off,
                                tip="恢复默认约 15.6ms 计时器分辨率")
        row_t.addWidget(self.btn_timer_on)
        row_t.addWidget(self.btn_timer_off)
        v7.addLayout(row_t)
        self.lb_timer_state = QLabel(""); self.lb_timer_state.setObjectName("Muted")
        self.lb_timer_state.setWordWrap(True)
        v7.addWidget(self.lb_timer_state)
        root.addWidget(f7)
        self._timer_boosted = False
        self._timer_refresh()

        # ---- 文件缓存（NTFS 缓存池，SystemFileCacheInformationEx）----
        f8, v8 = card("文件缓存（NTFS 缓存池）")
        v8.addWidget(notice(
            "扩大可提升磁盘密集型应用的缓存命中。需<b>管理员</b>。", "info"))
        row_fc = QHBoxLayout()
        row_fc.addWidget(QLabel("最小"))
        self.sp_fc_min = QSpinBox()
        self.sp_fc_min.setRange(64, 32768)
        self.sp_fc_min.setValue(512)
        self.sp_fc_min.setSuffix(" MB")
        row_fc.addWidget(self.sp_fc_min)
        row_fc.addWidget(QLabel("最大"))
        self.sp_fc_max = QSpinBox()
        self.sp_fc_max.setRange(64, 32768)
        self.sp_fc_max.setValue(1024)
        self.sp_fc_max.setSuffix(" MB")
        row_fc.addWidget(self.sp_fc_max)
        row_fc.addWidget(btn("应用", "Primary", on_click=self._file_cache_apply,
                            tip="设置系统文件缓存工作集大小"))
        row_fc.addWidget(btn("恢复默认", on_click=self._file_cache_reset,
                            tip="清空文件缓存工作集"))
        row_fc.addStretch(1)
        v8.addLayout(row_fc)
        self.lb_fc = QLabel(""); self.lb_fc.setObjectName("Muted")
        self.lb_fc.setWordWrap(True)
        v8.addWidget(self.lb_fc)
        root.addWidget(f8)

        # ---- 泄漏监控卡片（A4）：按需采样，QTimer + Tasks.run 短线程，不常驻 ----
        f5, v5 = card("泄漏监控")
        b = QHBoxLayout()
        b.addWidget(QLabel("进程"))
        self.cb_leak = QComboBox()
        # 800×600 下这一行 8 个控件会把整页顶宽（审计 77 段守这条）：
        # 下拉可压缩，长进程名靠省略号，最小内容长度给小值即可
        self.cb_leak.setMinimumWidth(0)
        self.cb_leak.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cb_leak.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_leak.setMinimumContentsLength(12)
        b.addWidget(self.cb_leak, 1)
        b.addWidget(btn("+ 添加进程", on_click=self._leak_add_pid))
        b.addWidget(btn("移除所选", on_click=self._leak_remove_pid))
        b.addWidget(QLabel("时长"))
        self.cb_leak_dur = QComboBox()
        for lab, sec in (("5 分钟", 300), ("10 分钟", 600),
                         ("30 分钟", 1800), ("60 分钟", 3600)):
            self.cb_leak_dur.addItem(lab, sec)
        self.cb_leak_dur.setCurrentIndex(1)
        self.cb_leak_dur.setMinimumWidth(0)
        b.addWidget(self.cb_leak_dur)
        b.addWidget(QLabel("间隔"))
        self.cb_leak_iv = QComboBox()
        for lab, sec in (("1 秒", 1), ("2 秒", 2), ("5 秒", 5)):
            self.cb_leak_iv.addItem(lab, sec)
        self.cb_leak_iv.setCurrentIndex(1)
        self.cb_leak_iv.setMinimumWidth(0)
        b.addWidget(self.cb_leak_iv)
        v5.addLayout(b)
        # 待监控进程列表（最多 3 个；同时对比太多条曲线就看不清了）
        self.lw_leak = QListWidget()
        self.lw_leak.setMaximumHeight(62)
        self.lw_leak.setToolTip("最多同时监控 %d 个进程（多选对比）" % self._LEAK_MAX)
        v5.addWidget(self.lw_leak)
        b2 = QHBoxLayout()
        b2.addWidget(btn("开始监控", "Primary", on_click=self._leak_start))
        b2.addWidget(btn("停止", on_click=self._leak_stop))
        b2.addWidget(btn("导出 CSV", on_click=self._leak_export))
        b2.addStretch(1)
        v5.addLayout(b2)
        # 图例：每进程一个色块 + 名字 + 最新值（颜色与曲线一一对应）
        self.lb_leak_legend = QLabel("")
        self.lb_leak_legend.setObjectName("Muted3")
        self.lb_leak_legend.setWordWrap(True)
        self.lb_leak_legend.setTextFormat(Qt.RichText)
        v5.addWidget(self.lb_leak_legend)
        self.trend = TrendChart(dark=self.win.dark)
        v5.addWidget(self.trend)
        self.lb_leak = QLabel("选进程（可加最多 %d 个）后点「开始监控」。"
                              "按需采样，工具关闭即停止（不常驻后台）。" % self._LEAK_MAX)
        self.lb_leak.setObjectName("Muted")
        self.lb_leak.setWordWrap(True)
        v5.addWidget(self.lb_leak)
        root.addWidget(f5)

        # ---- FPS / 1%Low 监测（捆绑 Intel PresentMon，按需启动不常驻）----
        f_fps, v_fps = card("FPS / 1%Low 监测")
        v_fps.addWidget(notice(
            "捆绑 Intel PresentMon（需管理员）实时采集帧时间；填游戏进程名后开始，"
            "停止即关闭采集，不常驻。", "info"))
        b_fps = QHBoxLayout()
        b_fps.addWidget(QLabel("进程名"))
        self.ed_fps = QLineEdit()
        self.ed_fps.setPlaceholderText("例如 game.exe（不带路径）")
        self.ed_fps.setMaximumWidth(260)
        b_fps.addWidget(self.ed_fps)
        self.btn_fps = btn("开始监测", "Primary", on_click=self._fps_toggle)
        self.btn_fps.setEnabled(self.win.admin_mode)
        b_fps.addWidget(self.btn_fps)
        b_fps.addStretch(1)
        self.lb_fps_stat = QLabel("")
        self.lb_fps_stat.setObjectName("Muted")
        b_fps.addWidget(self.lb_fps_stat)
        v_fps.addLayout(b_fps)
        g_fps = QHBoxLayout()
        g_fps.setSpacing(24)
        self._fps_vals = {}
        for key, lab in (("fps", "FPS"), ("avg", "平均"),
                         ("p1", "1% Low"), ("p01", "0.1% Low")):
            col = QVBoxLayout()
            k = QLabel(lab)
            k.setObjectName("StatK")
            vv = QLabel("—")
            vv.setObjectName("StatV")
            col.addWidget(k)
            col.addWidget(vv)
            g_fps.addLayout(col)
            self._fps_vals[key] = vv
        g_fps.addStretch(1)
        v_fps.addLayout(g_fps)
        root.addWidget(f_fps)

        self._fps_timer = QTimer(self)
        self._fps_timer.setInterval(500)
        self._fps_timer.timeout.connect(self._fps_tick)

        self._leak_samples = []          # 主进程（第一个）的采样点，保留给外部兼容
        self._leak_pid = None
        self._leak_targets = []          # [(pid, name, color_key)]
        self._leak_series = {}           # pid → [sample, ...]
        self._leak_dur_s = 600
        self._leak_iv_s = 2
        self._leak_t0 = 0.0
        self._leak_busy = False
        self._leak_io = False
        self._leak_handles_missing = False
        self._leak_pending = []          # 待监控 pid 列表（最多 _LEAK_MAX）
        self._leak_timer = QTimer(self)
        self._leak_timer.timeout.connect(self._leak_tick)

        # 全部 1s 实时：CPU/内存纯 ctypes，其余走服务端 PDH（单次 <1ms）
        self.timer = QTimer(self); self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self._ptimer = QTimer(self); self._ptimer.setInterval(1000)
        self._ptimer.timeout.connect(self.tick_perf)
        self._ptimer.start()
        self._ntimer = QTimer(self); self._ntimer.setInterval(1000)
        self._ntimer.timeout.connect(self.tick_net)
        self._ntimer.start()
        # 进程表每秒自动刷新：procs_fast 是纯 ctypes 快照（<10ms），
        # 不再像 list_processes 那样每次起一个 PowerShell（~1.4s）
        self._procs_busy = False
        self._procs_timer = QTimer(self); self._procs_timer.setInterval(1000)
        self._procs_timer.timeout.connect(self._auto_procs)
        self._procs_timer.start()
        self.tick()
        self.tick_perf()
        self.tick_net()

    def tick(self):
        if not page_active(self):
            return
        try:
            m = S.mem_status()
            cpu = S.cpu_percent()
            pct = (m.ullTotalPhys - m.ullAvailPhys) * 100.0 / m.ullTotalPhys
            _set(self.bars["cpu"], "%.0f%%" % cpu, "1 秒实时采样", size="20px")
            self.bars["cpu"][2].setValue(int(cpu))
            _cls(self.bars["cpu"][2], cpu, "Cpu")
            _set(self.bars["mem"], "%.0f%%" % pct,
                 "%s / %s" % (fmt_bytes(m.ullTotalPhys - m.ullAvailPhys),
                              fmt_bytes(m.ullTotalPhys)),
                 size="20px")
            self.bars["mem"][2].setValue(int(pct))
            _cls(self.bars["mem"][2], pct, "Mem")
        except Exception:
            pass

    def tick_perf(self):
        if not page_active(self):
            return

        def got(d):
            gpu = d.get("gpu")
            _set(self.bars["gpu"], fmt_pct(gpu),
                 "温度 " + fmt_temp(d.get("gpu_temp")), size="20px")
            if gpu is not None:
                self.bars["gpu"][2].setValue(int(gpu))
                _cls(self.bars["gpu"][2], gpu, "Gpu")
            disk = d.get("disk")
            rd = sum((x.get("read_mbps") or 0) for x in (d.get("disks") or []))
            wr = sum((x.get("write_mbps") or 0) for x in (d.get("disks") or []))
            _set(self.bars["disk"], fmt_pct(disk),
                 "读 %s / 写 %s" % (fmt_mbps(rd), fmt_mbps(wr)), size="20px")
            if disk is not None:
                self.bars["disk"][2].setValue(int(disk))
                _cls(self.bars["disk"][2], disk, "Disk")
        Tasks.run(self, S.perf_stats, got,
                  on_fail=lambda *_: None)  # 刻意静默：1 秒轮询，不能弹框

    def tick_net(self):
        """网络速率卡片：1 秒实时（服务端常驻采样）。"""
        if not page_active(self):
            return

        def got(d):
            prim = (d or {}).get("primary") or {}
            link = prim.get("link_mbps") or (d or {}).get("speed_mbps")
            rx = (d or {}).get("rx_mbps")
            tx = (d or {}).get("tx_mbps")
            total = (rx or 0.0) + (tx or 0.0)
            _set(self.bars["net"], fmt_rate(total),
                 "↓ %s  ↑ %s · %s" % (fmt_rate(rx), fmt_rate(tx),
                                      fmt_linkspeed(link)),
                 size="20px")
            if link:
                pct = min(100, int(round(total * 100.0 / max(1.0, float(link)))))
                self.bars["net"][2].setValue(pct)
        Tasks.run(self, S.net_info, got,
                  on_fail=lambda *_: None)  # 刻意静默：1 秒轮询，不能弹框

    # ---------- FPS / 1%Low 监测 ----------
    def _fps_toggle(self):
        if S.fps_snapshot().get("running"):
            S.fps_stop()
            self._fps_timer.stop()
            self.btn_fps.setText("开始监测")
            self.lb_fps_stat.setText("已停止")
            return
        name = (self.ed_fps.text() or "").strip()
        ok, msg = S.fps_start(name)
        if ok:
            self.btn_fps.setText("停止")
            self._fps_timer.start()
            self.lb_fps_stat.setText(msg)
        else:
            warn(self, msg)

    def _fps_tick(self):
        s = S.fps_snapshot()
        if not s.get("running"):
            self._fps_timer.stop()
            self.btn_fps.setText("开始监测")
            self.lb_fps_stat.setText("采集已结束（游戏进程退出了？）")
            return

        def _fmt(v):
            return "%.1f" % v if v and v > 0 else "—"

        self._fps_vals["fps"].setText(_fmt(s.get("fps")))
        self._fps_vals["avg"].setText(_fmt(s.get("avg")))
        self._fps_vals["p1"].setText(_fmt(s.get("p1")))
        self._fps_vals["p01"].setText(_fmt(s.get("p01")))
        self.lb_fps_stat.setText("已采集 %d 帧" % s.get("frames", 0))

    def on_exit(self):
        """退出时停掉 PresentMon 子进程，别留孤儿进程。"""
        try:
            S.fps_stop()
        except Exception:
            pass

    def refresh(self):
        self.load_procs()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        _t = getattr(self, "_perf_rl_timer", None)
        if _t is None:
            _t = QTimer(self)
            _t.setSingleShot(True)
            _t.setInterval(120)          # 同上：防抖
            _t.timeout.connect(self._relayout_perf_top)
            self._perf_rl_timer = _t
        _t.start()

    def _relayout_perf_top(self):
        """5 张指标卡按宽度折行：宽屏 5 列、中屏 3 列（3+2）、窄屏 2 列。"""
        cards = getattr(self, "_perf_cards", None)
        grid = getattr(self, "_perf_top", None)
        if not cards or grid is None:
            return
        w = self.width()
        if w <= 0:
            return
        _sc = getattr(self.win, "scale", 1.0) or 1.0
        if w < int(700 * _sc):
            cols = 2
        elif w < int(980 * _sc):
            cols = 3
        else:
            cols = 5
        if cols == getattr(self, "_perf_cols", 0):
            return
        self._perf_cols = cols
        for i, c in enumerate(cards):
            try:
                grid.removeWidget(c)
                grid.addWidget(c, i // cols, i % cols)
            except (RuntimeError, AttributeError):
                return
        for cc in range(5):
            grid.setColumnStretch(cc, 1 if cc < cols else 0)

    def load_procs(self, force=False):
        '''进程列表首帧：走会话缓存（CIM 全量）；之后每秒由 _auto_procs 自动刷新。'''
        if force:
            self.sess_invalidate("procs")
        Tasks.run_cached(self, "procs", lambda: S.list_processes(60),
                         self._got_procs)

    def _auto_procs(self):
        """每秒自动刷新进程表（页面可见才刷，见 page_active）。

        _procs_busy 防止上一帧还没回来就再起线程（快照虽快，也得兜底）。"""
        if not page_active(self) or self._procs_busy:
            return
        self._procs_busy = True

        def done(lst):
            self._procs_busy = False
            self._got_procs(lst)

        def fail(*_a):
            self._procs_busy = False

        Tasks.run(self, lambda: S.procs_fast(60), done, on_fail=fail)

    def trim_all(self):
        """一键整理：对所有占用 >8MB 的进程释放工作集（同概览页「一键整理内存」）。"""
        if not confirm(self, "一键整理内存",
                       "将对所有占用 >8MB 的进程执行 SetProcessWorkingSetSize(-1,-1)，"
                       "把工作集换出到页面文件。\n\n"
                       "说明：内存占用数字会立刻下降，但被换出的数据下次访问要从磁盘读回，"
                       "可能反而变慢。系统本身会按需管理内存。"):
            return

        def done(r):
            self.load_procs(True)      # 先启动刷新，再弹提示（模态对话框会阻塞事件循环）
            info(self, "已整理 %d / %d 个进程。\n\n"
                       "（其余为系统进程或权限不足，已跳过）" % r)

        Tasks.run(self, S.trim_all, done, on_fail=lambda m: warn(self, m))

    def _got_procs(self, lst):
        """进程表：进程 / PID / 内存 / CPU / GPU。

        v1.6 增量刷新：改用 diff_fill_table 做增量更新 —— 仍在运行的进程行不删除
        重建（选中态 / 滚动 / 背景色不闪），只更新发生变化的单元格；消失行移除、
        新行按当前排序指示器归位。列宽只在首帧设置一次，不再每秒 setColumnWidth。
        """
        self.procs = lst
        rows = [[(p["name"], None),
                 (str(p["pid"]), p["pid"]),
                 (fmt_bytes(p["mem"]), p["mem"]),
                 ((("%.1f%%" % p["cpu"]) if p.get("cpu") is not None else "—"),
                  p.get("cpu")),
                 ((("%.1f%%" % p["gpu"]) if p.get("gpu") is not None else "—"),
                  p.get("gpu"))]
                for p in lst]

        def decorate(item0, i, key):
            if item0 is None:
                return
            p = lst[i] if i < len(lst) else {}
            ic = file_icon(p.get("exe"))
            if ic is not None:
                item0.setIcon(ic)
            item0.setData(Qt.UserRole, p.get("exe") or "")   # 右键「定位文件夹」

        diff_fill_table(self.table, rows, key_col=1, decorate=decorate,
                        widths=(300, 76, 100, 70))
        if getattr(self, "cb_leak", None) is not None and self.cb_leak.count() == 0:
            self._leak_refresh_procs()

    # ---------- 泄漏监控（A4） ----------
    def _leak_refresh_procs(self):
        """用当前进程快照（按内存降序）填充泄漏监控下拉。"""
        procs = getattr(self, "procs", None) or []
        keep = self.cb_leak.currentData()
        self.cb_leak.blockSignals(True)
        self.cb_leak.clear()
        for p in sorted(procs, key=lambda x: -int(x.get("mem") or 0))[:60]:
            self.cb_leak.addItem(
                "%s  (PID %s · %s)" % (p.get("name"), p.get("pid"),
                                       fmt_bytes(p.get("mem"))), p.get("pid"))
        idx = self.cb_leak.findData(keep) if keep is not None else -1
        self.cb_leak.setCurrentIndex(idx if idx >= 0 else 0)
        self.cb_leak.blockSignals(False)

    def _leak_pid_name(self, pid):
        """pid → 显示名（先查下拉，再查进程快照；都没有就用「进程」）。"""
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            return ""
        for i in range(self.cb_leak.count()):
            if self.cb_leak.itemData(i) == pid:
                return (self.cb_leak.itemText(i) or "").split("  (PID")[0]
        for p in (getattr(self, "procs", None) or []):
            if int(p.get("pid") or -1) == pid:
                return p.get("name") or ""
        return ""

    def _leak_render_pending(self):
        """刷新「待监控进程」列表 + 图例。"""
        self.lw_leak.clear()
        for pid in self._leak_pending:
            nm = self._leak_pid_name(pid) or "进程"
            item = QListWidgetItem("%s  (PID %d)" % (nm, pid))
            item.setData(Qt.UserRole, pid)
            self.lw_leak.addItem(item)
        self._leak_render_legend()

    def _leak_colors_of(self, pid):
        """待监控列表里第 i 个进程固定用第 i 种颜色（顺序不跳动，眼睛才跟得上）。"""
        try:
            idx = self._leak_pending.index(int(pid))
        except (ValueError, TypeError):
            idx = 0
        return self._LEAK_COLORS[idx % len(self._LEAK_COLORS)]

    def _leak_render_legend(self):
        """图例：每进程一个色块 + 名字 + 最新内存/句柄（颜色与曲线一一对应）。"""
        if not self._leak_targets:
            self.lb_leak_legend.setText("")
            return
        parts = []
        for pid, name, color_key in self._leak_targets:
            col = T.get_color(color_key, self.win.dark)
            series = self._leak_series.get(pid) or []
            tail = ""
            if series:
                last = series[-1] or {}
                tail = " · %s · 句柄 %s" % (
                    fmt_bytes(last.get("mem") or 0),
                    ("%d" % last["handles"]) if last.get("handles") is not None
                    else "读不到")
            parts.append('<span style="color:%s;">■</span> %s（PID %d）%s'
                         % (col, name or "进程", pid, tail))
        self.lb_leak_legend.setText(" ｜ ".join(parts))

    def _leak_add_pid(self):
        """把下拉里选中的进程加入待监控列表（最多 _LEAK_MAX 个）。"""
        if self._leak_busy:
            return info(self, "监控进行中，先「停止」再改进程列表。")
        pid = self.cb_leak.currentData()
        if pid in (None, ""):
            return info(self, "请先在下拉里选择进程（列表为空时先等进程表刷新）。")
        pid = int(pid)
        if pid in self._leak_pending:
            return info(self, "该进程已在待监控列表里。")
        if len(self._leak_pending) >= self._LEAK_MAX:
            return info(self, "最多同时监控 %d 个进程。" % self._LEAK_MAX)
        self._leak_pending.append(pid)
        self._leak_render_pending()

    def _leak_remove_pid(self):
        if self._leak_busy:
            return info(self, "监控进行中，先「停止」再改进程列表。")
        it = self.lw_leak.currentItem()
        if it is None:
            return info(self, "请先在列表里选中要移除的进程。")
        pid = it.data(Qt.UserRole)
        if pid in self._leak_pending:
            self._leak_pending.remove(pid)
        self._leak_render_pending()

    def _leak_start(self):
        if self._leak_busy:
            return info(self, "正在监控中，请先等结束或进程退出。")
        self._leak_refresh_procs()
        # 没手动加过 → 直接用下拉里当前选中的那个（单进程用法保持不变）
        pids = list(self._leak_pending)
        cur = self.cb_leak.currentData()
        if not pids and cur not in (None, ""):
            pids = [int(cur)]
        if not pids:
            return info(self, "请先选择要监控的进程。")
        pids = pids[:self._LEAK_MAX]
        self._leak_targets = [(pid, self._leak_pid_name(pid) or "进程",
                               self._leak_colors_of(pid)) for pid in pids]
        self._leak_pid = pids[0]
        self._leak_dur_s = int(self.cb_leak_dur.currentData() or 600)
        self._leak_iv_s = max(1, int(self.cb_leak_iv.currentData() or 2))
        self._leak_samples = []
        self._leak_series = {pid: [] for pid in pids}
        self._leak_handles_missing = False
        self._leak_t0 = time.monotonic()
        self._leak_busy = True
        self._leak_io = False
        self.trend.set_series([])
        self.trend.set_groups([])
        self.lb_leak.setStyleSheet("")
        self.lb_leak.setText("正在采样 %d 个进程…（每 %d 秒一次，最长 %d 秒）"
                             % (len(pids), self._leak_iv_s, self._leak_dur_s))
        self._leak_timer.setInterval(self._leak_iv_s * 1000)
        self._leak_timer.start()
        self._leak_tick()

    def _leak_stop(self):
        """手动停止：保留已采到的点并给结论（不丢弃数据）。"""
        if not self._leak_busy:
            return info(self, "当前没有在监控。")
        self._leak_finish(exited=False, manual=True)

    def _leak_tick(self):
        """QTimer 触发：页面可见才采样，每次一个短线程（Tasks.run）读一组 ctypes。"""
        if not page_active(self) or self._leak_io or not self._leak_busy:
            return
        if time.monotonic() - self._leak_t0 >= self._leak_dur_s:
            self._leak_finish(exited=False)
            return
        pids = [t[0] for t in self._leak_targets]
        self._leak_io = True

        def work():
            # 一次线程把所有目标各采一次：单进程也就一次 ctypes 调用（<10ms）
            return {pid: S.sample_process(pid) for pid in pids}

        def got(d):
            self._leak_io = False
            self._leak_got(d or {})

        def fail(*_a):
            self._leak_io = False

        Tasks.run(self, work, got, on_fail=fail)

    def _leak_got(self, data):
        if not self._leak_busy:
            return
        ts = time.time()
        all_dead = True
        for pid, _name, _color in self._leak_targets:
            d = dict(data.get(pid) or {})
            if not d:
                d = {"pid": pid, "mem": 0, "threads": 0,
                     "handles": None, "alive": False}
            d["ts"] = ts
            self._leak_series.setdefault(pid, []).append(d)
            if d.get("handles") is None:
                self._leak_handles_missing = True
            if d.get("alive") is not False:
                all_dead = False
        self._leak_samples = list(self._leak_series.get(self._leak_pid) or [])
        self._leak_push_trend()
        n = max((len(v) for v in self._leak_series.values()), default=0)
        self.lb_leak.setText("采样 %d 点 · 监控 %d 个进程（每 %d 秒一次）"
                             % (n, len(self._leak_targets), self._leak_iv_s))
        if all_dead:
            self._leak_finish(exited=True)
        elif time.monotonic() - self._leak_t0 >= self._leak_dur_s:
            self._leak_finish(exited=False)

    def _leak_push_trend(self):
        """把多进程序列喂给 TrendChart（单进程也走这条，颜色与图例一致）。"""
        groups = [{"name": name, "color": color,
                   "samples": self._leak_series.get(pid) or []}
                  for pid, name, color in self._leak_targets]
        self.trend.set_groups(groups)
        # 只有**所有**进程都读不到句柄时才在句柄块写「读不到」：
        # 单个系统进程读不到，不代表别的进程也读不到
        all_missing = all(all(s.get("handles") is None for s in (g["samples"] or []))
                          for g in groups) if groups else True
        self.trend.set_handles_missing(all_missing)
        self._leak_render_legend()

    def _leak_finish(self, exited=False, manual=False):
        self._leak_timer.stop()
        self._leak_busy = False
        lines = []
        any_leak = False
        for pid, name, _color in self._leak_targets:
            series = self._leak_series.get(pid) or []
            v = S.leak_verdict(series)
            if exited:
                v["text"] = "%s；进程已退出，采样提前结束" % v["text"]
            if v["verdict"] == "leak":
                any_leak = True
            lines.append("%s（PID %d）：%s" % (name or "进程", pid, v["text"]))
        if manual:
            lines.append("（已手动停止，数据保留可导出）")
        self.lb_leak.setText("\n".join(lines) if lines else "没有采样数据。")
        if any_leak:
            self.lb_leak.setStyleSheet("color: %s;" % T.get_color("ERR", self.win.dark))
        else:
            self.lb_leak.setStyleSheet("")

    def _leak_export(self):
        total = sum(len(v) for v in self._leak_series.values())
        if total < 2:
            return info(self, "还没有足够的采样点可导出。")
        import csv as _csv
        path, _ = QFileDialog.getSaveFileName(
            self, "导出泄漏监控 CSV", "leak_samples.csv", "CSV 文件 (*.csv)")
        if not path:
            return
        # 长表（一行 = 一个进程的一个采样点）：多进程对比时比宽表好筛好画
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = _csv.writer(f)
                w.writerow(["timestamp", "process", "pid", "mem_bytes",
                            "handles", "threads", "alive"])
                for pid, name, _color in self._leak_targets:
                    for s in (self._leak_series.get(pid) or []):
                        w.writerow([s.get("ts") or "", name, pid,
                                    s.get("mem") or 0,
                                    s.get("handles") if s.get("handles") is not None else "",
                                    s.get("threads") or 0,
                                    1 if s.get("alive") is not False else 0])
            info(self, "已导出", "已导出 %d 个采样点（%d 个进程）到：\n%s"
                 % (total, len(self._leak_targets), path))
        except OSError as e:
            warn(self, "导出失败", str(e))

    def _mem_clear(self, command):
        """执行一种内存清理策略，并把「前 → 后 → 净释放」回填到卡片。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        label = self._MEM_CLEAR_LABELS.get(command, "内存清理")
        if not confirm(self, "内存清理",
                       "将执行「%s」。\n\n"
                       "这是对系统内存管理器的直接操作：内存占用数字会下降，"
                       "但被换出 / 释放的缓存再次访问时可能从磁盘读回，"
                       "某些情况下反而更慢。系统本身会按需管理内存。确认执行？"
                       % label):
            return
        self.win.busy("正在清理内存…")

        def done(r):
            self.win.idle()
            r = r or {}

            def _mb(x):
                return "—" if x is None else fmt_bytes(int(x) * 1024 * 1024)

            if r.get("ok"):
                f = r.get("freed_mb")
                if f is None or f >= 0:
                    freed_txt = _mb(f)
                else:
                    freed_txt = "可用内存减少 %s" % _mb(-f)
                self.lb_mem_clear.setText(
                    "已执行「%s」：清理前可用 %s → 清理后 %s，净释放 %s。"
                    % (label, _mb(r.get("before_mb")),
                       _mb(r.get("after_mb")), freed_txt))
            else:
                self.lb_mem_clear.setText("执行失败：%s" % r.get("msg", ""))

        Tasks.run(self, lambda: S.memory_clear(command), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _timer_refresh(self):
        """回读当前系统计时器分辨率（查询是纯 ctypes 读，不弹框）。"""
        try:
            r = S.timer_resolution_get()
        except Exception as e:
            self.lb_timer.setText("读不到计时器分辨率：%s" % e)
            return
        if r.get("ok"):
            self.lb_timer.setText("当前系统计时器分辨率：%.2f ms（可调范围 %.2f ~ %.2f ms）"
                                  % (r.get("current_ms") or 0.0,
                                     r.get("fine_ms") or 0.0,
                                     r.get("coarse_ms") or 0.0))
        else:
            self.lb_timer.setText("读不到计时器分辨率：%s" % r.get("msg", ""))

    def _timer_on(self):
        r = S.timer_resolution_set(True)
        self._timer_boosted = bool(r.get("ok"))
        self._timer_refresh()
        self.lb_timer_state.setText(
            ("已请求提升" if r.get("ok") else "提升失败") + "：%s" % r.get("msg", ""))

    def _timer_off(self):
        r = S.timer_resolution_set(False)
        self._timer_boosted = False
        self._timer_refresh()
        self.lb_timer_state.setText("已恢复默认：%s" % r.get("msg", ""))

    def _file_cache_apply(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        mn, mx = self.sp_fc_min.value(), self.sp_fc_max.value()
        if mx < mn:
            return warn(self, "最大值不能小于最小值")
        self.win.busy("正在调整文件缓存…")

        def done(r):
            self.win.idle()
            r = r or {}
            self.lb_fc.setText(r.get("msg") or ("成功" if r.get("ok") else "失败"))

        Tasks.run(self, lambda: S.file_cache_set(mn, mx), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _file_cache_reset(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        self.win.busy("正在恢复文件缓存…")

        def done(r):
            self.win.idle()
            r = r or {}
            self.lb_fc.setText(r.get("msg") or ("已恢复" if r.get("ok") else "失败"))

        Tasks.run(self, lambda: S.file_cache_set(-1, -1), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def on_exit(self):
        """退出前恢复计时器（timeEndPeriod），服务端还有 atexit 兜底。"""
        if getattr(self, "_timer_boosted", False):
            try:
                S.timer_resolution_set(False)
            except Exception:
                pass
            self._timer_boosted = False

    def trim_one(self):
        # 支持多选：遍历所有选中行的 PID（Ctrl 点选 / Shift 连选）。表格可排序，
        # 行号与 self.procs 不再对应，PID 从单元格 UserRole 里取。
        pids = []
        for _r in range(self.table.rowCount()):
            _it0 = self.table.item(_r, 0)
            if _it0 is not None and _it0.isSelected():
                _it1 = self.table.item(_r, 1)
                _pid = _it1.data(Qt.UserRole + 1) if _it1 else None
                if _pid:
                    pids.append(int(_pid))
        if not pids:
            return info(self, "请先选择要整理的进程（可按住 Ctrl 多选）。")
        # 白名单护栏：系统关键进程（csrss / explorer 等）只跳过、不整理
        procs = {p["pid"]: p for p in (getattr(self, "procs", None) or [])}
        protected, targets = [], []
        for pid in pids:
            nm = (procs.get(pid) or {}).get("name") or ""
            if S.is_protected(nm):
                protected.append(nm)
            else:
                targets.append(pid)

        def work():
            ok = sum(1 for pid in targets if S.trim_process(pid))
            return ok, len(targets), protected

        def done(r):
            self.load_procs(True)      # 先刷新，再弹提示（模态阻塞事件循环）
            ok, total, prot = r
            msg = "已整理 %d / %d 个进程。\n\n" \
                  "（其余为系统进程或权限不足，已跳过）" % (ok, total)
            if prot:
                msg += "\n\n系统关键进程已跳过保护：%s" % "、".join(sorted(set(prot)))
            info(self, msg)

        Tasks.run(self, work, done, on_fail=lambda m: warn(self, m))
