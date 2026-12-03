# -*- coding: utf-8 -*-
"""显卡伪装页面。
"""

import os
import time
import queue
from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QCheckBox, QComboBox,
                               QSpinBox, QDoubleSpinBox, QLineEdit, QTableWidget,
                               QTableWidgetItem, QFrame, QScrollArea,
                               QGridLayout, QMenu, QProgressBar, QSizePolicy,
                               QFileDialog, QInputDialog)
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

class GpuPage(Page):
    title = "显卡伪装"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        self._gpus = []
        self._backup_file = ""

        # ---- 1. 改写显示名 ----
        # 「刷新设备」要真的重读硬件：用 `reload`（丢缓存），不是 `refresh`
        # （run_cached 第二次会直接回放旧列表，按了跟没按一样）。
        f1, v1 = card("改写显示名", right=btn("刷新设备", on_click=self.reload))
        v1.addWidget(notice(
            "改的是注册表里的<b>显示名</b>：设备管理器读的那一项"
            "（<code>Enum\\设备实例\\DeviceDesc</code>）以及驱动实例里的 "
            "<code>DriverDesc</code> 等，都会一起改，<b>设备管理器 / 任务管理器</b>才会显示新名字。\n"
            "<b>只改名字，不改变任何实际性能</b>；部分反作弊 / 跑分软件会做校验，改完可能报错。"
            "原值会自动备份、可一键还原。\n"
            "改完点「<b>重启显卡</b>」即可立刻生效（只重新加载这一块显卡的驱动，"
            "<b>不用重启电脑</b>，也不改动任何设置）。"
            "GPU-Z 之类<b>直接问显卡驱动</b>的软件不一定跟着变。", "warn"))

        # 大号预览块：横贯整卡，「现在叫什么 → 会变成什么」一眼看清
        self.lb_preview = QLabel("—")
        self.lb_preview.setObjectName("GpuPreview")
        self.lb_preview.setAlignment(Qt.AlignCenter)
        self.lb_preview.setWordWrap(True)
        self.lb_preview.setMinimumHeight(104)
        v1.addWidget(self.lb_preview)

        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(12)
        g.setColumnStretch(1, 1)

        g.addWidget(QLabel("目标显卡"), 0, 0)
        self.gpu_pick = QComboBox()
        self.gpu_pick.setMinimumHeight(40)
        self.gpu_pick.currentIndexChanged.connect(self._on_pick)
        g.addWidget(self.gpu_pick, 0, 1)
        self.lb_count = QLabel("")
        self.lb_count.setObjectName("Muted3")
        g.addWidget(self.lb_count, 0, 2)

        g.addWidget(QLabel("当前状态"), 1, 0)
        self.lb_state = QLabel("—")
        self.lb_state.setObjectName("Muted")
        self.lb_state.setWordWrap(True)
        g.addWidget(self.lb_state, 1, 1, 1, 2)

        g.addWidget(QLabel("预设"), 2, 0)
        self.preset = QComboBox()
        self.preset.setMinimumHeight(40)
        self.preset.addItem("（自定义 / 手填）", "")
        for _gi, (_grp, _names) in enumerate(S.GPU_ALIAS_GROUPS):
            if _gi:                       # 分组之间插一条分隔线（不可选中）
                self.preset.insertSeparator(self.preset.count())
            for _nm in _names:
                self.preset.addItem(_nm, _nm)
        self.preset.currentIndexChanged.connect(self._on_preset)
        g.addWidget(self.preset, 2, 1, 1, 2)

        g.addWidget(QLabel("新显示名"), 3, 0)
        self.name_edit = QLineEdit()
        self.name_edit.setMinimumHeight(44)
        self.name_edit.setPlaceholderText("选预设或直接输入要显示的名称")
        self.name_edit.textChanged.connect(lambda _t: self._refresh_preview())
        # ⚠️ 预览里用了 `<b>…</b>` 做加粗，用户可能把预览文本原样粘回来 →
        #    尖括号会被写进注册表。粘贴时自动清洗一次。
        self.name_edit.textChanged.connect(self._clean_pasted)
        g.addWidget(self.name_edit, 3, 1, 1, 2)
        v1.addLayout(g)

        r1 = QHBoxLayout()
        r1.setSpacing(10)
        b_apply = btn("应用伪装", "Primary", on_click=self.apply_alias)
        b_apply.setMinimumHeight(40)
        b_apply.setMinimumWidth(104)   # 下限只防挤压；宽屏仍按文字撑开
        b_rev = btn("还原原名", on_click=self.restore_alias)
        b_rev.setMinimumHeight(40)
        b_rev.setMinimumWidth(104)
        r1.addWidget(b_apply)
        r1.addWidget(b_rev)
        # 「重启显卡」：只重启这一个显示设备（不用重启电脑）
        b_gpu = btn("重启显卡", on_click=self.restart_gpu)
        b_gpu.setMinimumHeight(40)
        b_gpu.setMinimumWidth(96)
        b_gpu.setToolTip("只重启所选的这一个显示设备（会重新加载它的驱动，"
                         "屏幕闪一下；不需要重启电脑）")
        r1.addWidget(b_gpu)
        b_live = btn("系统现在报的名字", on_click=self.show_live_names)
        b_live.setMinimumHeight(40)
        b_live.setToolTip("让系统自己报一遍显卡名，用来核对称装到底生效没")
        r1.addWidget(b_live)
        r1.addStretch(1)
        v1.addLayout(r1)
        root.addWidget(f1, 3)

        # ---- 2. 备份与还原 ----
        f2, v2 = card("备份与还原", right=btn("打开备份所在目录", on_click=self.open_backup_dir))
        v2.addWidget(notice(
            "改写前会把该适配器的原显示名写入备份文件，还原成功后对应记录会被移除。", "info"))
        self.lb_backup = QLabel("")
        self.lb_backup.setObjectName("Muted")
        self.lb_backup.setWordWrap(True)
        v2.addWidget(self.lb_backup)
        self.lb_bkpath = QLabel("")
        self.lb_bkpath.setObjectName("Mono")
        self.lb_bkpath.setWordWrap(True)
        v2.addWidget(self.lb_bkpath)
        r2 = QHBoxLayout()
        b_all = btn("全部还原为原名", "Danger", on_click=self.restore_all)
        b_all.setMinimumHeight(38)
        b_all.setMinimumWidth(190)
        r2.addWidget(b_all)
        r2.addStretch(1)
        v2.addLayout(r2)
        root.addWidget(f2, 1)

        # ---- 3. 性能开关（HAGS / 全屏优化）----
        # 两个注册表开关：读三态（开/关/未设置）+ 一键切换 + 回读复核 +
        # 原值自动备份（WinToolbox_Data\state\gpu_switch.json）可一键还原。
        self._switch_cfg = {
            "hags": {
                "name": "硬件加速 GPU 调度（HAGS）",
                "get": S.gpu_hags_get,
                "on": "已开启",
                "off": "已关闭",
                "none": "未设置（系统默认）",
                "effect": "切换后需<b>重启</b>生效。",
                "actions": ("reboot",),
            },
            "fse": {
                "name": "全屏优化（禁用 = 强制独占全屏）",
                "get": S.gpu_fse_get,
                "on": "已禁用全屏优化",
                "off": "默认（全屏优化开）",
                "none": "未设置（系统默认）",
                "effect": "切换后需<b>注销</b>或<b>重启资源管理器</b>生效。",
                "actions": ("logoff", "explorer"),
            },
            "llm": {
                "name": "NVIDIA 低延迟模式（最低延迟）",
                "get": S.gpu_llm_get,
                "on": "已开启最低延迟",
                "off": "默认（驱动帧队列）",
                "none": "未设置（默认）",
                "effect": "仅对 DirectX 9/11 游戏有效（DX12/Vulkan 无效），"
                        "切换后需<b>重启游戏</b>生效。",
                "actions": (),
            },
            "maxperf": {
                "name": "NVIDIA 最大性能偏好（禁用降频）",
                "get": S.gpu_maxperf_get,
                "on": "已开启最大性能（禁用降频）",
                "off": "默认（允许降频节能）",
                "none": "未设置（驱动默认）",
                "effect": "禁用 PowerMizer 动态降频，让显卡保持最高性能态（更耗电）。"
                        "切换后需<b>重启</b>生效。",
                "actions": ("reboot",),
            },
        }
        self._gpu_switches = {}
        f3, v3 = card("性能开关")
        v3.addWidget(notice(
            "这是<b>注册表改动</b>：切换前会改系统状态，本项目会自动备份原值"
            "（写进 <code>WinToolbox_Data\\state\\gpu_switch.json</code>），可一键还原。"
            "未设置 = 系统默认，与「关」不同，切换时请留意。", "warn"))
        for key, cfg in self._switch_cfg.items():
            row = QHBoxLayout()
            row.setSpacing(10)
            lb = QLabel(cfg["name"])
            lb.setWordWrap(True)
            row.addWidget(lb, 1)
            p = pill("读取中…", "")
            b_toggle = btn("切换", on_click=lambda _c=False, k=key: self._toggle_switch(k),
                           tip="切换「%s」开关" % cfg["name"])
            b_restore = btn("还原", on_click=lambda _c=False, k=key: self._restore_switch(k),
                            tip="还原「%s」到修改前的值" % cfg["name"])
            row.addWidget(p)
            row.addWidget(b_toggle)
            row.addWidget(b_restore)
            for act in cfg["actions"]:
                if act == "reboot":
                    row.addWidget(btn("现在重启", "Danger",
                                      on_click=self.reboot_now))
                elif act == "logoff":
                    row.addWidget(btn("注销", on_click=self.logoff_now))
                elif act == "explorer":
                    row.addWidget(btn("重启资源管理器",
                                      on_click=self.restart_explorer_now))
            v3.addLayout(row)
            eff = QLabel(cfg["effect"])
            eff.setObjectName("Muted")
            eff.setWordWrap(True)
            v3.addWidget(eff)
            self._gpu_switches[key] = {"pill": p, "toggle": b_toggle,
                                       "restore": b_restore}
        root.addWidget(f3)

        # ---- GPU 锁频（nvidia-smi -lgc / -rgc）----
        f_clk, v_clk = card("GPU 锁频")
        v_clk.addWidget(notice(
            "锁定核心频率到指定值（`nvidia-smi -lgc`），可减少游戏时频率波动。"
            "<b>需管理员</b>，<b>临时生效</b>（重启后自动恢复默认）。"
            "某些笔记本显卡（Max-Q）可能不支持。", "info"))
        h_clk = QHBoxLayout()
        self.lb_clk = QLabel("读取中…"); self.lb_clk.setObjectName("Mono")
        h_clk.addWidget(self.lb_clk, 1)
        self.sp_clk = QSpinBox()
        self.sp_clk.setRange(300, 3000)
        self.sp_clk.setValue(1800)
        self.sp_clk.setSuffix(" MHz")
        h_clk.addWidget(self.sp_clk)
        self.btn_clk_lock = btn("锁定频率", "Primary", on_click=self._clk_lock,
                                tip="锁定核心频率到指定值（临时，重启失效）")
        self.btn_clk_reset = btn("恢复默认", on_click=self._clk_reset,
                                 tip="解除锁定，恢复默认频率")
        h_clk.addWidget(self.btn_clk_lock)
        h_clk.addWidget(self.btn_clk_reset)
        h_clk.addStretch(1)
        v_clk.addLayout(h_clk)
        root.addWidget(f_clk)
        if not self.win.admin_mode:
            self.btn_clk_lock.setEnabled(False)
            self.btn_clk_reset.setEnabled(False)
        self._clk_load()

        # ---- GPU 功耗墙（nvidia-smi -pl）----
        f_pw, v_pw = card("GPU 功耗墙")
        v_pw.addWidget(notice(
            "设置功耗上限（`nvidia-smi -pl`），压低功耗可降温度/风扇噪音。"
            "<b>需管理员</b>，<b>临时生效</b>（重启后自动恢复默认）。"
            "部分显卡（笔记本 Max-Q / 低端卡）可能不支持。", "info"))
        h_pw = QHBoxLayout()
        self.lb_pw = QLabel("读取中…"); self.lb_pw.setObjectName("Mono")
        h_pw.addWidget(self.lb_pw, 1)
        self.sp_pw = QSpinBox()
        self.sp_pw.setRange(30, 1000)
        self.sp_pw.setValue(250)
        self.sp_pw.setSuffix(" W")
        h_pw.addWidget(self.sp_pw)
        self.btn_pw_set = btn("设置功耗墙", "Primary", on_click=self._pw_set,
                              tip="设置功耗上限到指定瓦（临时，重启失效）")
        self.btn_pw_reset = btn("恢复默认", on_click=self._pw_reset,
                                tip="恢复默认功耗上限")
        h_pw.addWidget(self.btn_pw_set)
        h_pw.addWidget(self.btn_pw_reset)
        h_pw.addStretch(1)
        v_pw.addLayout(h_pw)
        root.addWidget(f_pw)
        if not self.win.admin_mode:
            self.btn_pw_set.setEnabled(False)
            self.btn_pw_reset.setEnabled(False)
        self._pw_load()

        # ---- 4. GPU 偏好（按程序指定显卡，UserGpuPreferences）----
        f4, v4 = card("GPU 偏好（按程序指定显卡）")
        v4.addWidget(notice(
            "给指定程序绑定显卡：<b>高性能</b>（独立显卡）/ <b>节能</b>（集成显卡）/"
            "<b>自动</b>。适合双显卡笔记本强制游戏用独显。写前自动备份、可撤销。", "info"))
        self._gpu_pref_box = QVBoxLayout()
        self._gpu_pref_box.setSpacing(2)
        v4.addLayout(self._gpu_pref_box)
        row_gp = QHBoxLayout()
        row_gp.addWidget(btn("添加程序…", "Primary", on_click=self._gpu_pref_add))
        row_gp.addStretch(1)
        v4.addLayout(row_gp)
        self._gpu_pref_refresh()
        root.addWidget(f4)

        # ---- 5. Resizable BAR / VRR / MPO / BypassIO 检测（只读）----
        f5, v5 = card("游戏性能检测（ReBAR / VRR / MPO / BypassIO）")
        v5.addWidget(notice(
            "ReBAR（AMD 叫 SAM）是 BIOS 层的 PCIe 功能；VRR（可变刷新率 / FreeSync / "
            "G-SYNC）是显示器 + 驱动层功能；MPO 是多平面覆盖（异常时会导致黑屏/花屏）；"
            "BypassIO 是 DirectStorage 直通 IO（Win11 游戏加载加速）。本工具只做"
            "<b>只读检测</b>，开启需去 BIOS / 显示器 OSD / 显卡控制面板。", "info"))
        self.lb_rebar = QLabel("读取中…"); self.lb_rebar.setObjectName("Muted")
        self.lb_rebar.setWordWrap(True)
        v5.addWidget(self.lb_rebar)
        self.lb_vrr = QLabel(""); self.lb_vrr.setObjectName("Muted")
        self.lb_vrr.setWordWrap(True)
        v5.addWidget(self.lb_vrr)
        self.lb_mpo = QLabel(""); self.lb_mpo.setObjectName("Muted")
        self.lb_mpo.setWordWrap(True)
        v5.addWidget(self.lb_mpo)
        self.lb_bypassio = QLabel(""); self.lb_bypassio.setObjectName("Muted")
        self.lb_bypassio.setWordWrap(True)
        v5.addWidget(self.lb_bypassio)
        root.addWidget(f5)

    # ---------- GPU 锁频 ----------
    def _clk_load(self):
        def got(r):
            r = r or {}
            ok = r.get("ok") and r.get("max") is not None
            # 能力检测：非 NVIDIA 卡 / 无 nvidia-smi → 置灰按钮（类似 VBS 的 bcdedit）
            enabled = ok and self.win.admin_mode
            for b in (self.btn_clk_lock, self.btn_clk_reset):
                b.setEnabled(enabled)
                if not ok:
                    b.setToolTip(r.get("label") or "未找到 NVIDIA 显卡 / nvidia-smi")
            if ok:
                self.lb_clk.setText(r.get("label") or "读取到频率")
                self.sp_clk.setRange(300, max(300, int(r["max"]) + 100))
            else:
                self.lb_clk.setText(r.get("label") or "读取失败")
        Tasks.run(self, S.gpu_clk_lock_get, got,
                  on_fail=lambda m: self.lb_clk.setText("读取失败"))

    def _clk_lock(self):
        mhz = self.sp_clk.value()
        self.win.busy("正在锁定频率…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已锁定")
            else:
                warn(self, r.get("msg") or "锁定失败")
            self._clk_load()
        Tasks.run(self, lambda: S.gpu_clk_lock_set(mhz), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _clk_reset(self):
        self.win.busy("正在恢复默认频率…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已恢复")
            else:
                warn(self, r.get("msg") or "恢复失败")
            self._clk_load()
        Tasks.run(self, S.gpu_clk_lock_reset, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- GPU 功耗墙 ----------
    def _pw_load(self):
        def got(r):
            r = r or {}
            ok = r.get("ok") and r.get("cur") is not None
            enabled = ok and self.win.admin_mode
            for b in (self.btn_pw_set, self.btn_pw_reset):
                b.setEnabled(enabled)
                if not ok:
                    b.setToolTip(r.get("label") or "未找到 NVIDIA 显卡 / nvidia-smi")
            if ok:
                self.lb_pw.setText(r.get("label") or "读取到功耗")
                mn, mx = r.get("min"), r.get("max")
                if mn is not None and mx is not None and mx > mn:
                    self.sp_pw.setRange(int(mn), int(mx) + 1)
            else:
                self.lb_pw.setText(r.get("label") or "读取失败")
        Tasks.run(self, S.gpu_power_limit_get, got,
                  on_fail=lambda m: self.lb_pw.setText("读取失败"))

    def _pw_set(self):
        w = self.sp_pw.value()
        self.win.busy("正在设置功耗墙…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已设置")
            else:
                warn(self, r.get("msg") or "设置失败")
            self._pw_load()
        Tasks.run(self, lambda: S.gpu_power_limit_set(w), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _pw_reset(self):
        self.win.busy("正在恢复默认功耗…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已恢复")
            else:
                warn(self, r.get("msg") or "恢复失败")
            self._pw_load()
        Tasks.run(self, S.gpu_power_limit_reset, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 生命周期 ----------
    def refresh(self):
        Tasks.run_cached(self, "gpus", S.gpu_adapters, self._got_gpus,
                         on_fail=lambda m: self.load_fail(
                             self.lb_state, "显卡列表", m))
        Tasks.run_cached(self, "gpu_switches", self._load_switch_states,
                         self._got_switch_states,
                         on_fail=lambda m: self._switch_load_fail(m))
        Tasks.run_cached(self, "rebar", S.rebar_status, self._got_rebar,
                         on_fail=lambda m: self.lb_rebar.setText("检测失败：%s" % m))
        Tasks.run_cached(self, "vrr", S.vrr_status, self._got_vrr,
                         on_fail=lambda m: self.lb_vrr.setText("检测失败：%s" % m))
        Tasks.run_cached(self, "mpo", S.mpo_status, self._got_mpo,
                         on_fail=lambda m: self.lb_mpo.setText("检测失败：%s" % m))
        Tasks.run_cached(self, "bypassio", S.bypassio_status, self._got_bypassio,
                         on_fail=lambda m: self.lb_bypassio.setText("检测失败：%s" % m))

    def _got_rebar(self, r):
        r = r or {}
        self.lb_rebar.setText("Resizable BAR：" + (r.get("label") or "无法检测"))

    def _got_vrr(self, r):
        r = r or {}
        self.lb_vrr.setText(r.get("label") or "无法检测")

    def _got_mpo(self, r):
        r = r or {}
        self.lb_mpo.setText("MPO：" + (r.get("label") or "无法检测"))

    def _got_bypassio(self, r):
        r = r or {}
        self.lb_bypassio.setText("BypassIO：" + (r.get("label") or "无法检测"))

    # ---------- GPU 偏好（按程序指定显卡） ----------
    def _gpu_pref_refresh(self):
        """重画已设 GPU 偏好的程序列表。"""
        box = self._gpu_pref_box
        while box.count():
            it = box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        try:
            entries = S.gpu_pref_list()
        except Exception:
            entries = []
        if not entries:
            lb = QLabel("还没有为任何程序设置 GPU 偏好。")
            lb.setObjectName("Muted3")
            box.addWidget(lb)
            return
        for e in entries:
            r = QWidget()
            rl = QHBoxLayout(r)
            rl.setContentsMargins(0, 2, 0, 2)
            nm = QLabel("%s  →  %s" % (e.get("exe"), e.get("label")))
            nm.setWordWrap(True)
            rl.addWidget(nm, 1)
            rl.addWidget(btn("移除", on_click=lambda _c=False, p=e.get("exe"):
                             self._gpu_pref_remove(p)))
            box.addWidget(r)

    def _gpu_pref_add(self):
        path, _f = QFileDialog.getOpenFileName(self, "选择要指定显卡的程序",
                                               "", "程序 (*.exe)")
        if not path:
            return
        path = os.path.abspath(path)
        pref, ok = QInputDialog.getItem(
            self, "选择显卡偏好", "该程序用哪块显卡？",
            ["高性能（独立显卡）", "节能（集成显卡）", "自动（让 Windows 决定）"],
            0, False)
        if not ok:
            return
        pref_val = {"高性能（独立显卡）": 2, "节能（集成显卡）": 1,
                    "自动（让 Windows 决定）": 0}.get(pref, 2)
        self.win.busy("正在写入 GPU 偏好…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已设置")
            else:
                warn(self, r.get("msg") or "写入失败")
            self._gpu_pref_refresh()

        Tasks.run(self, lambda: S.gpu_pref_set(path, pref_val), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _gpu_pref_remove(self, exe_path):
        self.win.busy("正在移除 GPU 偏好…")

        def done(r):
            self.win.idle()
            r = r or {}
            if not r.get("ok"):
                warn(self, r.get("msg") or "移除失败")
            self._gpu_pref_refresh()

        Tasks.run(self, lambda: S.gpu_pref_remove(exe_path), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 渲染 ----------
    def _got_gpus(self, lst):
        self._gpus = lst or []
        self._backup_file = getattr(S, "_GPU_BACKUP_FILE", "")
        cur = self._cur_gpu()
        keep = cur["index"] if cur else None
        self.gpu_pick.blockSignals(True)
        self.gpu_pick.clear()
        for a in self._gpus:
            self.gpu_pick.addItem("[%s] %s%s" % (a["index"], a["name"],
                                                 "（已伪装）" if a.get("alias") else ""),
                                  a["index"])
        self.gpu_pick.blockSignals(False)
        if keep is not None:                      # 刷新后保持原选中
            ix = self.gpu_pick.findData(keep)
            if ix >= 0:
                self.gpu_pick.setCurrentIndex(ix)
        elif self._gpus:                          # 首次进入默认选独显（虚拟显示适配器排最后）
            ix = next((i for i, a in enumerate(self._gpus)
                       if is_dgpu(a["name"])), 0)
            self.gpu_pick.setCurrentIndex(ix)
        n_alias = len([a for a in self._gpus if a.get("alias")])
        n_bk = len([a for a in self._gpus if a.get("backup")])
        self.lb_count.setText("共 %d 个显示设备%s"
                              % (len(self._gpus),
                                 "，其中 %d 个已伪装" % n_alias if n_alias else ""))
        self.lb_backup.setText("已备份 %d 个适配器的原名。" % n_bk)
        self.lb_bkpath.setText(self._backup_file or "—")
        self._on_pick()

    def _cur_gpu(self):
        """当前选中的显卡（下拉项的 data 里存适配器序号）。"""
        if not self._gpus:
            return None
        idx = self.gpu_pick.currentData()
        if idx is None:
            return None
        return next((a for a in self._gpus if str(a["index"]) == str(idx)), None)

    def _on_pick(self, *_a):
        a = self._cur_gpu()
        if a is None:
            self.lb_state.setText("未枚举到显卡驱动实例。")
        else:
            self.lb_state.setText("%s%s%s"
                                  % (("厂商 %s · " % a["vendor"]) if a["vendor"] else "",
                                     "已改写过显示名" if a.get("alias") else "未被改写",
                                     " · 已备份原名，可还原" if a.get("backup") else ""))
        self._refresh_preview()

    def _clean_pasted(self, text):
        """把粘进来的 HTML 标记/实体清掉，但**不打���用户正在输入**。"""
        if "<" not in text and "&" not in text:
            return                      # 绝大多数输入直接返回，不打扰
        clean = plain_name(text)
        if clean == text:
            return
        self.name_edit.blockSignals(True)
        self.name_edit.setText(clean)
        self.name_edit.blockSignals(False)
        self._refresh_preview()

    def _on_preset(self, index):
        """下拉选预设 → 填进名称框。落在分组分隔线上时保持原值不动。"""
        d = self.preset.itemData(index)
        if d:
            self.name_edit.setText(plain_name(d))

    def _refresh_preview(self):
        """大号预览：「当前显示名 → 新显示名」。"""
        a = self._cur_gpu()
        if a is None:
            self.lb_preview.setText("未枚举到显卡驱动实例")
            return
        new = plain_name(self.name_edit.text())
        if not new:
            self.lb_preview.setText("%s\n↓  在上方填写或选择新显示名" % a["name"])
        else:
            self.lb_preview.setText("%s\n↓\n<b>%s</b>" % (a["name"], new))

    # ---------- 动作 ----------
    def apply_alias(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        a = self._cur_gpu()
        if a is None:
            return info(self, "请先选择要伪装的显卡。")
        name = plain_name(self.name_edit.text())
        if not name:
            return info(self, "请选择预设或直接填写要显示的名称。")
        if len(name) > 80:
            return info(self, "名字太长了（%d 字），设备管理器会显示不下。" % len(name))
        if not confirm(self, "确认显卡伪装",
                       "将把 [%s] %s 的显示名改为：\n\n%s\n\n"
                       "只改注册表里的显示名，不改变硬件能力；"
                       "部分反作弊/跑分软件可能因此报错。确认执行？"
                       % (a["index"], a["name"], name), danger=True):
            return
        self.win.busy("正在写入显卡显示名…")

        def _fin(r):
            # 撤销中心（1.6 / R05）：改名成功才记批次（失败没什么可撤的）。
            # 还原走既有 `gpu_alias_restore(index)`，它会按备份写回**所有位置**。
            try:
                if isinstance(r, dict) and r.get("ok"):
                    S.history_record(
                        "gpu", "显卡伪装 · %s" % plain_name(name)[:24],
                        "显卡伪装", a.get("name") or "",
                        [{"label": "显卡显示名 → %s" % name,
                          "undo": {"type": "gpu_alias", "index": a["index"]}}],
                        ok=1, failed=0)
            except Exception:
                pass        # 刻意静默：记账失败不能拦住改名
            self._done(r)

        Tasks.run(self, lambda: S.gpu_alias_apply(a["index"], name),
                  lambda r: (self.win.idle(), _fin(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restart_gpu(self):
        """「重启显卡」：只重启所选的这一个显示设备（重新加载它的驱动）。

        底层是 `pnputil /restart-device <实例ID>`（Win10 2004+），**不用重启电脑**。
        """
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        a = self._cur_gpu()
        if a is None:
            return info(self, "请先选择要伪装的显卡。")
        if not confirm(self, "重启显卡",
                       "将重启 [%s] %s 这一个显示设备。\n\n"
                       "它会重新加载这块显卡的驱动：屏幕会黑一下 / 闪一两秒，"
                       "属正常现象，不会改动任何设置；"
                       "正在全屏游戏或录屏的话请先退出。\n\n继续？"
                       % (a["index"], a["name"]), danger=True):
            return
        self.win.busy("正在重启显卡驱动…")
        Tasks.run(self, lambda: S.gpu_restart_device(a["index"]),
                  lambda r: (self.win.idle(), self._done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def show_live_names(self):
        """核验用：让系统自己报一遍显卡名（设备管理器 / 任务管理器同源）。"""
        self.win.busy("正在读取系统当前报告的显卡名…")

        def done(lst):
            self.win.idle()
            if not lst:
                return warn(self, "读取失败", "没有读到任何显卡（可能权限不足）。")
            lines = "\n".join("· %s\n    %s" % (x["name"], x["pnp"]) for x in lst)
            want = plain_name(self.name_edit.text())
            if want and not any(want == x["name"] for x in lst):
                lines += ("\n\n目标名称「%s」**没有**出现在系统报告里 → 还没生效。"
                          "先点「重启显卡」再核验。" % want)
            info(self, "系统当前报告的显卡名", lines)

        Tasks.run(self, S.gpu_current_wmi_names, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_alias(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        a = self._cur_gpu()
        if a is None:
            return info(self, "请先选择显卡。")
        self.win.busy("正在还原显卡显示名…")
        Tasks.run(self, lambda: S.gpu_alias_restore(a["index"]),
                  lambda r: (self.win.idle(), self._done(r)),
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_all(self):
        """把列表里所有已备份的适配器一次性还原。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        todo = [a for a in self._gpus if a.get("backup")]
        if not todo:
            return info(self, "没有需要还原的适配器。")
        if not confirm(self, "全部还原",
                       "将把以下 %d 个适配器的显示名还原为原值：\n\n%s"
                       % (len(todo), "\n".join("· [%s] %s" % (a["index"], a["name"])
                                               for a in todo)), danger=True):
            return
        self.win.busy("正在还原 %d 个适配器…" % len(todo))

        def work():
            ok = 0
            for a in todo:
                if (S.gpu_alias_restore(a["index"]) or {}).get("ok"):
                    ok += 1
            return {"ok": ok == len(todo),
                    "msg": "已还原 %d / %d 个适配器。" % (ok, len(todo))}

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done(r)),
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def open_backup_dir(self):
        p = self._backup_file or getattr(S, "_GPU_BACKUP_FILE", "")
        if not S.open_dir(p):
            warn(self, "找不到备份文件所在目录。")

    def _done(self, r):
        r = r or {}
        info(self, "完成" if r.get("ok") else "未完成", r.get("msg") or "")
        self.reload()

    # ---------- 性能开关（HAGS / 全屏优化）----------
    def _load_switch_states(self):
        """后台线程里读两个开关的三态状态（纯只读）。"""
        return {k: cfg["get"]() for k, cfg in self._switch_cfg.items()}

    def _got_switch_states(self, states):
        """把读到的三态渲染到每个开关的 pill 上。"""
        for key, st in (states or {}).items():
            self._render_switch_state(key, st)

    def _switch_load_fail(self, msg):
        """读失败 ≠ 没有：把每个 pill 标成「读取失败」，不让用户误判成未设置。"""
        for key, w in self._gpu_switches.items():
            w["pill"].setText("读取失败")
            restyle(w["pill"], "PillErr")

    def _render_switch_state(self, key, st):
        w = self._gpu_switches.get(key)
        if w is None:
            return
        cfg = self._switch_cfg[key]
        st = st or {}
        if st.get("state") is True:
            w["pill"].setText(cfg["on"])
            restyle(w["pill"], "PillOk")
        elif st.get("state") is False:
            w["pill"].setText(cfg["off"])
            restyle(w["pill"], "PillWarn")
        else:
            w["pill"].setText(cfg["none"])
            restyle(w["pill"], "PillBlue")

    def _toggle_switch(self, key):
        """一键切换：未设置/关 → 开，开 → 关。写前备份原值，写后回读复核。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        cfg = self._switch_cfg[key]
        cur = cfg["get"]() or {}
        target = not (cur.get("state") is True)
        target_label = cfg["on"] if target else cfg["off"]
        if not confirm(self, "切换 %s" % cfg["name"],
                       "将把「%s」切换为：<b>%s</b>。\n\n%s\n\n"
                       "这是注册表改动：原值会自动备份、可一键还原。确认执行？"
                       % (cfg["name"], target_label, cfg["effect"]), danger=True):
            return
        setter = {"hags": S.gpu_hags_set, "fse": S.gpu_fse_set,
                  "llm": S.gpu_llm_set, "maxperf": S.gpu_maxperf_set}.get(key)
        self.win.busy("正在写入开关…")

        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "已切换" if r.get("ok") else "未完成", r.get("msg") or "")
            self.reload()

        Tasks.run(self, lambda: setter(target), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _restore_switch(self, key):
        """把该开关还原为切换前备份的原值。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        cfg = self._switch_cfg[key]
        if not confirm(self, "还原 %s" % cfg["name"],
                       "将把「%s」还原为切换前的原值。确认执行？" % cfg["name"],
                       danger=True):
            return
        restorer = {"hags": S.gpu_hags_restore, "fse": S.gpu_fse_restore,
                    "llm": S.gpu_llm_restore, "maxperf": S.gpu_maxperf_restore}.get(key)
        self.win.busy("正在还原开关…")

        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "已还原" if r.get("ok") else "未完成", r.get("msg") or "")
            self.reload()

        Tasks.run(self, restorer, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def reboot_now(self):
        """立即重启（HAGS 改动生效用）。复用电源页同款 `shutdown /r /t 0`。"""
        if not confirm(self, "现在重启",
                       "将立即重启电脑，以便 HAGS 改动生效。\n\n"
                       "请先保存所有工作。确认重启？", danger=True):
            return
        self.win.busy("正在触发重启…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "已触发重启", r.get("msg") or "系统即将重启")
            else:
                warn(self, "重启失败", r.get("msg") or "")

        Tasks.run(self, lambda: S.power_action("restart"), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def logoff_now(self):
        """注销当前用户（全屏优化改动生效用）。"""
        if not confirm(self, "注销",
                       "将注销当前用户，以便「全屏优化」改动生效。\n\n"
                       "请先保存所有工作。确认注销？", danger=True):
            return
        self.win.busy("正在触发注销…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "已触发注销", r.get("msg") or "系统即将注销")
            else:
                warn(self, "注销失败", r.get("msg") or "")

        Tasks.run(self, S.logoff_now, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restart_explorer_now(self):
        """重启资源管理器（全屏优化改动免注销生效用）。"""
        if not confirm(self, "重启资源管理器",
                       "将结束并重启 explorer.exe（任务栏和桌面会闪一下），"
                       "以便「全屏优化」改动免注销生效。\n\n"
                       "正在打开的资源管理器窗口会关闭。确认执行？", danger=True):
            return
        self.win.busy("正在重启资源管理器…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "已重启资源管理器", r.get("msg") or "")
            else:
                warn(self, "操作失败", r.get("msg") or "")

        Tasks.run(self, S.restart_explorer, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])
