# -*- coding: utf-8 -*-
"""系统优化页面。
"""

import os
import re
import time
import json
import queue
import threading
from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QFont, QIcon, QPixmap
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
                     fit_kv_text, elide_keep_words, copy_text, attach_reveal,
                     attach_row_menu, reveal_in_explorer, file_icon,
                     open_with_default, exe_from_cmd, _row_menu, _table_tsv)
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
from ui_base import (APP_NAME, APP_VER, AUTHOR, GITHUB_URL, IS_ADMIN,
                     SETTINGS_FILE, _center_dialog, settings_load, settings_save)
from ui_kit import QEvent, mono_digits

class OptimizePage(Page):
    title = "系统优化"

    def __init__(self, win):
        super().__init__(win)
        self.rules = []
        self.sel = {}
        self.current_cat = None       # None=大类列表, 否则=分类key
        # 页面区块先就地创建（卡片构造里要读后端状态、绑信号），最后在 __init__
        # 末尾由 _ub_assemble() 按「说明 → ① 大类 → ② 一键预设 → ③ 其它单项开关」
        # 的顺序统一装进 root。以前是「创建即 addWidget」，一进页先撞上 9 张开关卡，
        # 既没有一句说明、也看不见「按大类挑规则」这个主体（2026-12-11 用户反馈）。
        self._blk = {}
        self._sw_open = False         # 单项开关收纳区：默认收起
        self._root_only = []          # 只在大类视图显示的区块（进大类后隐藏）

        # 整页滚动：1366×768 / 150% 缩放时，顶部那几张卡会把下面的规则列表
        # 压得只剩一条缝（实测窗口 630 高时列表直接看不见）。
        # 这里把**整个页面**放进一个滚动区，内部的 cat/item 列表不再单独滚动
        # （高度随内容），全页只有一个滚轮，滚动条归属也不会互相打架。
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.page_scroll = QScrollArea()
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setFrameShape(QFrame.NoFrame)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.page_body = QWidget()
        root = QVBoxLayout(self.page_body)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        self.page_scroll.setWidget(self.page_body)
        outer.addWidget(self.page_scroll)

        # 面包屑：**整行做成一个 widget**，根视图直接隐藏。
        # ⚠️ 之前是「QHBoxLayout + 空 QLabel」直接塞进 root：控件看不见但布局行还在，
        #    删掉顶部说明卡后，这一行空 QLabel 就变成一整块留白（2026-12-13 用户截图）。
        #    凡是「条件显示的一行」，都要用容器 widget 整体 setVisible，别靠隐藏子控件。
        self.crumb_w = QWidget()
        self.crumb = QHBoxLayout(self.crumb_w)
        self.crumb.setContentsMargins(0, 0, 0, 0)
        self.crumb.setSpacing(8)
        self.lb_crumb = QLabel("")
        self.lb_crumb.setObjectName("Muted")
        self.crumb.addWidget(self.lb_crumb)
        self.crumb.addStretch(1)
        self.btn_back = btn("‹ 返回大类", on_click=self.go_root)
        self.crumb.addWidget(self.btn_back)
        self.crumb_w.setVisible(False)          # 根视图无面包屑
        root.addWidget(self.crumb_w)

        # ---- 游戏模式（一键预设，编排多个性能开关） ----
        f_gm, v_gm = card("🎮 游戏模式")
        v_gm.addWidget(notice(
            "一键套用下面勾选的 8 项高性能设置；退出时自动还原到进入前的值。", "info"))
        hb_gm = QHBoxLayout()
        self.gm_pill = pill("未开启", "")
        hb_gm.addWidget(self.gm_pill)
        self.btn_gm_enter = btn("开启游戏模式", "Primary",
                                on_click=self._game_mode_enter,
                                tip="应用一组高性能设置（Boost 激进 + 时间片 3:1 + 核心不停泊 + 禁 CPU 空闲 + HAGS + MMCSS + 防睡眠 + 计时器 1ms），退出时自动还原")
        self.btn_gm_exit = btn("退出游戏模式", "Danger", on_click=self._game_mode_exit,
                              tip="还原到进入游戏模式前的各项设置")
        self.btn_gm_exit.setVisible(False)
        hb_gm.addWidget(self.btn_gm_enter)
        hb_gm.addWidget(self.btn_gm_exit)
        hb_gm.addStretch(1)
        v_gm.addLayout(hb_gm)
        # 可勾选项（默认全选）：进入游戏模式只应用勾选的项
        self.gm_checks = {}
        _gm_short = {
            "处理器加速模式（激进）": "Boost 激进",
            "前台时间片（游戏推荐）": "时间片 3:1",
            "核心停泊（完全不停泊）": "核心不停泊",
            "禁用 CPU 空闲（C-State）": "禁 CPU 空闲",
            "硬件加速 GPU 调度": "硬件加速 GPU",
            "MMCSS 低延迟音频": "MMCSS 低延迟",
            "保持唤醒（防睡眠）": "防睡眠",
            "计时器精度（1ms）": "计时器 1ms",
        }
        grid_gm = QGridLayout(); grid_gm.setSpacing(4)
        for _i, (_nm, _e, _x) in enumerate(S._game_mode_steps()):
            _cb = QCheckBox(_gm_short.get(_nm, _nm))
            _cb.setChecked(True)
            _cb.setToolTip(_nm)
            self.gm_checks[_nm] = _cb
            grid_gm.addWidget(_cb, _i // 2, _i % 2)
        v_gm.addLayout(grid_gm)
        self.gm_note = QLabel("")
        self.gm_note.setObjectName("Muted")
        self.gm_note.setWordWrap(True)
        v_gm.addWidget(self.gm_note)
        self._blk["gm"] = f_gm

        # ---- 场景模式（H3）：规则组合 + 电源计划，一键套用 / 一键还原 ----
        f_sc, v_sc = card("场景模式")
        v_sc.addWidget(notice(
            "一键套用「规则组合 + 电源计划」，套用前自动建快照，退出即还原。", "info"))
        hb_sc = QHBoxLayout()
        self.sc_pill = pill("未启用", "")
        hb_sc.addWidget(self.sc_pill)
        hb_sc.addStretch(1)
        self.btn_sc_exit = btn("退出当前场景", "Danger", on_click=self._scene_exit,
                               tip="回滚到套用场景前的系统快照（规则 / 电源计划一并还原）")
        self.btn_sc_exit.setEnabled(False)
        hb_sc.addWidget(self.btn_sc_exit)
        v_sc.addLayout(hb_sc)
        sc_grid = QGridLayout()
        sc_grid.setSpacing(6)
        self._sc_btns = {}
        for _i, _sc in enumerate(S.scene_list()):
            _b = btn("%s（%d 条）" % (_sc["name"], _sc["rule_count"]),
                     on_click=(lambda _sid=_sc["id"]: self._scene_apply(_sid)),
                     tip=_sc["desc"])
            sc_grid.addWidget(_b, _i // 2, _i % 2)
            self._sc_btns[_sc["id"]] = _b
        v_sc.addLayout(sc_grid)
        self.sc_note = QLabel("")
        self.sc_note.setObjectName("Muted")
        self.sc_note.setWordWrap(True)
        v_sc.addWidget(self.sc_note)
        self._blk["scene"] = f_sc

        # ---- 一键开关（更新 / Defender，普通模式灰显） ----
        self._upd_enabled = None
        self._upd_blocked = False
        self._upd_reasons = []
        self._upd_status = {}          # update_status() 的完整返回
        self._def_enabled = None
        self.toggle_row = QHBoxLayout()
        self.toggle_row.setSpacing(12)
        f_upd, v_upd = card("🔄 Windows 更新")
        self.upd_pill = pill("检测中…", "blue")
        v_upd.addWidget(self.upd_pill)
        self.btn_upd = btn("暂停更新", "Danger", on_click=self.toggle_update,
                          tip="把 Windows 更新挂起到 2099 年（不禁用服务，可随时恢复）")
        self.btn_upd.setEnabled(self.win.admin_mode)
        v_upd.addWidget(self.btn_upd)
        # 检测到「暂停 / WSUS 接管 / 策略关闭 / 服务被禁」时在这里如实说明原因
        self.upd_hint = QLabel("")
        self.upd_hint.setObjectName("Muted")
        self.upd_hint.setWordWrap(True)
        self.upd_hint.setVisible(False)
        v_upd.addWidget(self.upd_hint)
        v_upd.addWidget(notice(
            "把更新<b>暂停到 2099 年</b>，不影响更新服务；随时可恢复。", "info"))
        # 两张卡被等高拉伸时，多余空间落到**底部**，别把中间的 notice 撑高
        # （撑高后文字被居中，就和右边那张卡的行距对不齐了）
        v_upd.addStretch(1)
        self.toggle_row.addWidget(f_upd, 1)
        f_def, v_def = card("🛡 Windows Defender")
        self.def_pill = pill("检测中…", "blue")
        v_def.addWidget(self.def_pill)
        self.btn_def = btn("全关闭 Defender", "Danger", on_click=self.toggle_defender,
                          tip="关闭 Defender 的 8 个服务/驱动 + 策略 + 4 个计划任务（可还原）")
        self.btn_def.setEnabled(self.win.admin_mode)
        v_def.addWidget(self.btn_def)
        # 完整修复（1.8 续）：被第三方工具改过 / 普通「恢复」修不回来时用。
        self.btn_def_fix = btn(
            "修复 Defender（完整恢复）", on_click=self.repair_defender,
            tip="清掉 ServiceStartStates / Disable* 等阻断值，把 WinDefend、SecurityHealthService、"
                "wscsvc（安全中心）等恢复默认启动类型；管理员改不动的键临时用 SYSTEM 权限（用完即删）")
        self.btn_def_fix.setEnabled(self.win.admin_mode)
        v_def.addWidget(self.btn_def_fix)
        # 篡改防护开着时在这里如实说明（它会把我们的写入改回去）
        self.def_hint = QLabel("")
        self.def_hint.setObjectName("Muted")
        self.def_hint.setWordWrap(True)
        self.def_hint.setVisible(False)
        v_def.addWidget(self.def_hint)
        # 组件明细：把「Windows 会自行改回」与「真的没禁成」**分开写清楚**。
        # 用户反馈「关了 Defender 却像没生效」—— 根因就是这里只报「7/8 已禁」，
        # 那 1 个恰恰是系统自己会改回的 WaaSMedicSvc。
        self.def_prog = QLabel("")
        self.def_prog.setObjectName("Muted")
        self.def_prog.setWordWrap(True)
        self.def_prog.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.def_prog.setVisible(False)
        v_def.addWidget(self.def_prog)
        # ⚠️ 这段是用户点名要的提示（他参考了别的工具那张图）：
        #    必须**先手动关掉「实时保护」和「篡改防护」**，全关闭才做得成；
        #    两个方向都要重启。链接直接跳到「病毒和威胁防护 → 设置」那一页。
        self.def_note = notice_html(
            "注意：<br>"
            "禁用前请点击 <a href=\"#\" style=\"color:%s;\">此处</a> "
            "打开「病毒和威胁防护」设置，手动关闭「<b>实时保护</b>」和"
            "「<b>篡改防护</b>」两项，全关闭才能成功！<br>"
            "无论全关闭还是恢复，都必须<b>重新启动计算机</b>后才能完全生效。"
            % T.get_color("BLUE", self.win.dark),
            "warn", on_link=lambda _u: self.open_def_settings())
        v_def.addWidget(self.def_note)
        # 完整清单（8 个服务各自的作用 + 两个前置的细节）放弹窗里 ——
        # 常驻的话卡片会长得压过左边那张卡，页面失衡。
        self.btn_def_list = btn("查看完整服务清单", on_click=self.show_def_list)
        v_def.addWidget(self.btn_def_list)
        v_def.addStretch(1)          # 同上：多余空间落底部，不撑高文字块
        self.toggle_row.addWidget(f_def, 1)
        self._blk["toggles"] = self.toggle_row

        # ---- 关闭效率模式（任务管理器里的绿色叶子）----
        # EcoQoS 由内核调度器 + 电源管理器实现，**没有专门的"效率模式服务"可停** ——
        # 所以分两层做，顺序不能反：
        #   ① 先解除进程级限速（立即见效，叶子当场消失）
        #   ② 再写 HKLM 关掉全局电源节流（重启后生效，之后系统不再当限速目标）
        f_eco, v_eco = card("关闭效率模式")
        v_eco.addWidget(notice(
            "「解除并彻底关闭」先解进程级（立即生效），再关全局节流（重启生效）。", "info"))
        # 一行放完：药丸 + 全局状态 + 动作按钮 —— 竖向省两行，规则列表才露得出来
        hb_eco = QHBoxLayout()
        hb_eco.setSpacing(10)
        self.eco_pill = pill("未扫描", "")
        hb_eco.addWidget(self.eco_pill)
        self.eco_glob = QLabel("全局节流：未扫描")
        self.eco_glob.setObjectName("Muted3")
        hb_eco.addWidget(self.eco_glob)
        hb_eco.addStretch(1)
        self.btn_eco_scan = btn("扫描", on_click=self.eco_scan,
                               tip="扫描被效率模式（EcoQoS）限速的进程")
        self.btn_eco_kill = btn("解除并彻底关闭", "Danger", on_click=self.eco_kill,
                              tip="解除进程级限速 + 关闭全局电源节流（重启生效，可撤回）")
        self.btn_eco_kill.setEnabled(self.win.admin_mode)
        self.btn_eco_kill.setVisible(False)
        # 撤回入口：只有全局节流**真的被关掉**时才出现（否则是误导）
        self.btn_eco_restore = btn("恢复全局节流", on_click=self.eco_restore,
                                  tip="恢复被关闭的全局电源节流")
        self.btn_eco_restore.setEnabled(self.win.admin_mode)
        self.btn_eco_restore.setVisible(False)
        hb_eco.addWidget(self.btn_eco_scan)
        hb_eco.addWidget(self.btn_eco_kill)
        hb_eco.addWidget(self.btn_eco_restore)
        v_eco.addLayout(hb_eco)
        self.eco_table = make_table(["进程", "PID", "状态"])
        self.eco_table.setMinimumHeight(110)
        self.eco_table.setMaximumHeight(170)
        self.eco_table.setVisible(False)      # 扫到才展开 —— 没数据时别占一块空表
        v_eco.addWidget(self.eco_table)
        self.eco_rows = []
        self._blk["eco"] = f_eco

        # ---- CPU 软件缓解（#10）----
        f_mit, v_mit = card("CPU 软件缓解（Spectre/Meltdown）")
        v_mit.addWidget(notice(
            "关闭可小幅提升性能，但失去 Spectre/Meltdown 软件防护。需重启，写前备份。", "info"))
        hb_mit = QHBoxLayout()
        self.mit_pill = pill("读取中…", "")
        hb_mit.addWidget(self.mit_pill)
        hb_mit.addStretch(1)
        self.btn_mit_off = btn("关闭缓解（性能）", "Danger", on_click=lambda: self._mit_set(False),
                              tip="关闭 Spectre/Meltdown CPU 软件缓解，小幅提升性能，但降低对侧信道攻击的防护")
        self.btn_mit_on = btn("开启缓解（安全）", on_click=lambda: self._mit_set(True),
                             tip="开启 CPU 软件缓解，更安全但略损性能")
        self.btn_mit_restore = btn("还原", on_click=self._mit_restore,
                                  tip="还原 CPU 缓解到修改前的值")
        hb_mit.addWidget(self.btn_mit_off)
        hb_mit.addWidget(self.btn_mit_on)
        hb_mit.addWidget(self.btn_mit_restore)
        v_mit.addLayout(hb_mit)
        self._blk["mit"] = f_mit

        # ---- VBS 基于虚拟化的安全性（#10）----
        f_vbs, v_vbs = card("VBS 基于虚拟化的安全性")
        v_vbs.addWidget(notice(
            "VBS 有约 5-10% 性能损耗，关闭可释放，但会禁用 WSL / 内存完整性。需重启，写前备份。",
            "info"))
        hb_vbs = QHBoxLayout()
        self.vbs_pill = pill("读取中…", "")
        hb_vbs.addWidget(self.vbs_pill)
        hb_vbs.addStretch(1)
        self.btn_vbs_off = btn("关闭 VBS（性能）", "Danger", on_click=lambda: self._vbs_set(True),
                              tip="关闭基于虚拟化的安全性，释放约 5-10% 性能，但会禁用 WSL/内存完整性等")
        self.btn_vbs_on = btn("开启 VBS（安全）", on_click=lambda: self._vbs_set(False),
                             tip="开启基于虚拟化的安全性（涉及 bcdedit + 注册表）")
        self.btn_vbs_restore = btn("还原", on_click=self._vbs_restore,
                                  tip="还原 VBS 到修改前的值")
        hb_vbs.addWidget(self.btn_vbs_off)
        hb_vbs.addWidget(self.btn_vbs_on)
        hb_vbs.addWidget(self.btn_vbs_restore)
        v_vbs.addLayout(hb_vbs)
        self._blk["vbs"] = f_vbs

        # ---- 低延迟音频（MMCSS，#13）----
        f_mm, v_mm = card("低延迟音频（MMCSS）")
        v_mm.addWidget(notice(
            "设低延迟可减少游戏 / 音频延迟；改后重启音频应用或注销。写前备份。", "info"))
        hb_mm = QHBoxLayout()
        self.mmcss_pill = pill("读取中…", "")
        hb_mm.addWidget(self.mmcss_pill)
        hb_mm.addStretch(1)
        self.btn_mmcss_on = btn("开启低延迟", "Primary", on_click=lambda: self._mmcss_set(True),
                               tip="把 MMCSS 多媒体调度设为低延迟，降低游戏/专业音频的音频延迟")
        self.btn_mmcss_off = btn("恢复默认", on_click=lambda: self._mmcss_set(False),
                                tip="恢复 MMCSS 默认调度")
        self.btn_mmcss_restore = btn("还原", on_click=self._mmcss_restore,
                                     tip="还原 MMCSS 到修改前的值")
        hb_mm.addWidget(self.btn_mmcss_on)
        hb_mm.addWidget(self.btn_mmcss_off)
        hb_mm.addWidget(self.btn_mmcss_restore)
        v_mm.addLayout(hb_mm)
        self._blk["mm"] = f_mm

        # ---- 禁用 NTFS 最后访问更新 ----
        f_nta, v_nta = card("禁用 NTFS 最后访问更新")
        v_nta.addWidget(notice(
            "禁用「最后访问时间」可减少磁盘写入；写前备份、可还原。", "info"))
        hb_nta = QHBoxLayout()
        self.ntfs_lastaccess_pill = pill("读取中…", "")
        hb_nta.addWidget(self.ntfs_lastaccess_pill)
        hb_nta.addStretch(1)
        hb_nta.addWidget(btn("禁用最后访问", "Primary", on_click=lambda: self._ntfs_lastaccess_set(True),
                            tip="禁用 NTFS 最后访问时间记录，减少磁盘写入"))
        hb_nta.addWidget(btn("还原", on_click=self._ntfs_lastaccess_restore,
                            tip="还原 NTFS 最后访问到修改前的值"))
        v_nta.addLayout(hb_nta)
        self._blk["nta"] = f_nta

        # ---- 禁用 8.3 短文件名 ----
        f_83, v_83 = card("禁用 8.3 短文件名")
        v_83.addWidget(notice(
            "禁用 8.3 短名可减少 NTFS 目录开销；写前备份、可还原。", "info"))
        hb_83 = QHBoxLayout()
        self.ntfs_8dot3_pill = pill("读取中…", "")
        hb_83.addWidget(self.ntfs_8dot3_pill)
        hb_83.addStretch(1)
        hb_83.addWidget(btn("禁用 8.3", "Primary", on_click=lambda: self._ntfs_8dot3_set(True),
                           tip="禁用 DOS 8.3 短文件名，减少 NTFS 目录开销"))
        hb_83.addWidget(btn("还原", on_click=self._ntfs_8dot3_restore,
                           tip="还原 8.3 短文件名到修改前的值"))
        v_83.addLayout(hb_83)
        self._blk["83"] = f_83

        # ---- 音频设备保持唤醒 ----
        f_aw, v_aw = card("音频设备保持唤醒")
        v_aw.addWidget(notice(
            "保持音频设备唤醒可减少电池模式下的爆音，代价是略增功耗。写前备份、可还原。", "info"))
        hb_aw = QHBoxLayout()
        self.audio_wake_pill = pill("读取中…", "")
        hb_aw.addWidget(self.audio_wake_pill)
        hb_aw.addStretch(1)
        hb_aw.addWidget(btn("保持唤醒", "Primary", on_click=lambda: self._audio_wake_set(True),
                           tip="保持音频设备唤醒（禁用声卡省电），减少爆音/延迟"))
        hb_aw.addWidget(btn("还原", on_click=self._audio_wake_restore,
                           tip="还原音频设备电源设置到修改前的值"))
        v_aw.addLayout(hb_aw)
        self._blk["aw"] = f_aw

        # ---- 新增单项开关（2026-12-31）：通用单值 DWORD，复用 _gpu_switch_* 备份/回读/撤销 ----
        self._xtra = {}
        for _name, _title, _btn_label, _note in (
            ("wer", "关闭 Windows 错误报告", "关闭",
             "关闭 WER：崩溃不再弹「正在查找解决方案」、也不再收集错误报告。写前备份、可还原。"),
            ("delopt", "关闭传递优化", "关闭",
             "关闭 Windows 更新 P2P 上传下载，节省带宽；更新只走官方服务器。写前备份、可还原。"),
            ("thumb", "禁用缩略图缓存", "禁用",
             "不再生成 thumbs.db 缩略图缓存，省空间；旧缓存清理后不再重建。写前备份、可还原。"),
            ("feeds", "关闭任务栏资讯", "关闭",
             "关闭任务栏「资讯和兴趣」资讯流（Win10/11）。写前备份、可还原。"),
            ("maint", "关闭自动维护", "关闭",
             "禁止 Windows 在空闲时自动维护（磁盘整理、诊断等）。写前备份、可还原。"),
            ("fastboot", "关闭快速启动", "关闭",
             "关闭快速启动：关机即完全关机（可修复关机/休眠异常），会删 hiberfil.sys。写前备份、可还原。"),
            ("dump", "关闭蓝屏转储", "关闭",
             "关闭蓝屏转储：蓝屏不再写 dump 文件，可省 C 盘空间（转储可能数 GB）。写前备份、可还原。"),
            ("autodelay", "关闭启动延迟", "关闭",
             "关闭开机启动延迟（默认 10 秒），加快进入桌面。写前备份、可还原。"),
            ("mpo", "关闭 MPO（多平面覆盖）", "关闭",
             "关闭 MPO 可修复部分游戏 / 显卡的黑屏、花屏、闪烁。写前备份、可还原。"),
            ("lockscreen", "禁用锁屏", "禁用",
             "禁用锁屏：待机 / 唤醒后直接进桌面，不再要求解锁。写前备份、可还原。"),
        ):
            f_x, v_x = card(_title)
            v_x.addWidget(notice(_note, "info"))
            hb_x = QHBoxLayout()
            _pill_x = pill("读取中…", "")
            hb_x.addWidget(_pill_x)
            hb_x.addStretch(1)
            _b_off = btn(_btn_label, "Primary",
                         on_click=lambda _c=False, n=_name: self._xtra_set(n, True))
            _b_restore = btn("还原", on_click=lambda _c=False, n=_name: self._xtra_set(n, False))
            hb_x.addWidget(_b_off)
            hb_x.addWidget(_b_restore)
            v_x.addLayout(hb_x)
            self._xtra[_name] = {"pill": _pill_x, "off": _b_off, "restore": _b_restore}
            self._blk["x_" + _name] = f_x

        # 二级工具条（包一层 widget 才能整体显隐）
        self.bar2 = QWidget()
        bl2 = QHBoxLayout(self.bar2)
        bl2.setContentsMargins(0, 0, 0, 0)
        bl2.setSpacing(8)
        self.btn_apply = btn("应用所选", "Primary", on_click=self.apply_sel)
        self.btn_restore = btn("还原所选", on_click=self.restore_sel)
        self.btn_undo = btn("撤销上次优化", on_click=self.undo)
        self.btn_verify = btn("验证生效", on_click=self.verify_applied,
                            tip="重新读回勾选项的注册表值，列出「没生效」的项（不用一条条手测）")
        self.btn_apply.setEnabled(self.win.admin_mode)
        self.btn_restore.setEnabled(self.win.admin_mode)
        self.btn_undo.setEnabled(self.win.admin_mode)
        bl2.addWidget(self.btn_apply)
        bl2.addWidget(self.btn_restore)
        bl2.addWidget(self.btn_undo)
        bl2.addWidget(self.btn_verify)
        bl2.addStretch(1)
        bl2.addWidget(btn("全选本类", on_click=self.select_all_cat))
        bl2.addWidget(btn("全不选", on_click=self.clear_sel))
        self.bar2.setVisible(False)
        self._blk["bar2"] = self.bar2

        # 手动选择提示行（已移除「只显示安全项」过滤开关：
        # 由用户自行勾选想要修改的项，策略项在列表里用【策略】标出）
        self.safe_row = QWidget()
        sl = QHBoxLayout(self.safe_row)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(8)
        self.lb_safe_hint = QLabel("")
        self.lb_safe_hint.setObjectName("Muted3")
        sl.addWidget(self.lb_safe_hint)
        sl.addStretch(1)
        self._blk["safe"] = self.safe_row

        # 大类区：**用普通 QWidget 而不是 QScrollArea**
        # QScrollArea 放进纵向布局时高度不会随内容长高（sizeHint 是固定的 ~192px），
        # 一旦自己关掉滚动条，内容就被直接裁掉。滚动统一交给外层 page_scroll。
        self.cat_holder = QWidget()
        self.cat_grid = QGridLayout(self.cat_holder)
        self.cat_grid.setContentsMargins(0, 0, 0, 0)
        self.cat_grid.setSpacing(12)
        self.cat_scroll = self.cat_holder        # 名字保留，调用方零改动
        self._blk["cats"] = self.cat_holder

        # 小类区（同上）
        self.holder = QWidget()
        self.hl = QVBoxLayout(self.holder)
        self.hl.setContentsMargins(0, 0, 0, 0)
        self.hl.setSpacing(12)
        self.item_scroll = self.holder           # 名字保留，调用方零改动
        self.item_scroll.setVisible(False)
        self._blk["items"] = self.holder

        # 统一装配（顺序见 _ub_assemble 的 docstring）
        self._ub_assemble(root)
        root.addStretch(1)          # 内容不满一屏时顶部对齐，不纵向摊开

    # ---------- 页面装配（分区标题 + 单项开关收纳） ----------
    def _ub_assemble(self, root):
        """按「① 大类 → ② 一键预设 → ③ 其它单项开关（默认收起）」装配。

        2026-12-13 用户反馈：页面上的介绍性大标题 + 原理长文太多，显得乱。
        因此删掉整张「这个页面能做什么」说明卡、分区副标题、只读检测长句，
        只保留三行分区标题，让大类卡片直接成为第一屏主体；
        原理与风险说明仍留在各功能卡自己的提示里（用户展开到那张卡才看到）。
        """
        # ① 大类（主体入口，进页第一屏）
        self._sec_cats = self._ub_section("① 按大类挑优化项")
        root.addWidget(self._sec_cats)
        root.addWidget(self._blk["cats"])

        # ② 一键预设
        self._sec_gm = self._ub_section("② 一键预设")
        root.addWidget(self._sec_gm)
        root.addWidget(self._blk["gm"])
        root.addWidget(self._blk["scene"])

        # ③ 其它单项开关（收纳，默认收起）
        self._sw_bar = QWidget()
        hb = QHBoxLayout(self._sw_bar)
        hb.setContentsMargins(0, 8, 0, 0)
        hb.setSpacing(8)
        _t = QLabel("③ 其它单项开关")
        _t.setObjectName("CardTitle")
        hb.addWidget(_t, 1)
        self.btn_sw = btn("展开 ▾", on_click=self._sw_toggle,
                          tip="展开 / 收起下面的单项开关卡片（只是收纳，不影响功能）")
        hb.addWidget(self.btn_sw, 0, Qt.AlignVCenter)
        root.addWidget(self._sw_bar)

        self.sw_body = QWidget()
        vb = QVBoxLayout(self.sw_body)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(12)
        vb.addLayout(self._blk["toggles"])      # 更新 / Defender 两张横排
        for _k in ("eco", "mit", "vbs", "mm", "nta", "83", "aw"):
            vb.addWidget(self._blk[_k])
        for _n in ("wer", "delopt", "thumb", "feeds", "maint", "fastboot",
                   "dump", "autodelay", "mpo", "lockscreen"):
            vb.addWidget(self._blk["x_" + _n])
        self.sw_body.setVisible(self._sw_open)
        root.addWidget(self.sw_body)

        # ⑤ 工具条 + 明细（两个视图都可见）
        root.addWidget(self._blk["bar2"])
        root.addWidget(self._blk["safe"])
        root.addWidget(self._blk["items"])

        # 只在大类视图显示的部分：进入大类后收起，把屏幕让给规则明细。
        # ⚠️ sw_body（收纳区里的 9 张单项开关卡：Windows 更新 / Defender / 效率模式…）
        #    必须一起收 —— 漏掉它时，只要用户展开过一次，进小类后这些「关闭类」卡片
        #    仍排在规则明细前面，看起来就像「小类里全是关闭功能」（2026-12-13 反馈）。
        self._root_only = [self._sec_cats, self._blk["cats"], self._sec_gm,
                           self._blk["gm"], self._blk["scene"], self._sw_bar, self.sw_body]

    def _sw_toggle(self):
        self._sw_open = not self._sw_open
        self.sw_body.setVisible(self._sw_open)
        self.btn_sw.setText("收起 ▴" if self._sw_open else "展开 ▾")

    def _ub_section(self, title, sub=""):
        """分区标题（默认只一行标题；sub 为空时不增加任何说明文字）。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("CardTitle")
        t.setWordWrap(True)
        v.addWidget(t)
        if sub:
            s = QLabel(sub)
            s.setObjectName("Muted3")
            s.setWordWrap(True)
            v.addWidget(s)
        return w

    def refresh(self):
        def got(rules):
            self.rules = rules
            # 绝不自动勾选、绝不写任何系统设置：勾选完全由用户手动进行。
            self._update_safe_hint()
            self.build_root()
        # 每次进页都重算状态：规则状态读的是注册表，用户可能在本软件之外
        # 改过（组策略 / 设置 App / powercfg），缓存旧状态就会显示「我明明
        # 禁用了它还说可以禁用」。131 条全量重读实测 <0.5s，值得。
        self.sess_invalidate("rules")
        Tasks.run_cached(self, "rules", S.load_rules_with_state, got)
        self._load_toggles()
        self._game_mode_load()
        self._scene_load()
        self._mit_load()
        self._vbs_load()
        self._mmcss_load()
        self._ntfs_lastaccess_load()
        self._ntfs_8dot3_load()
        self._audio_wake_load()
        for _n in ("wer", "delopt", "thumb", "feeds", "maint", "fastboot",
                   "dump", "autodelay", "mpo", "lockscreen"):
            self._xtra_load(_n)

    # ---------- 游戏模式（一键预设） ----------
    def _game_mode_load(self):
        def got(r):
            r = r or {}
            if r.get("active"):
                self.gm_pill.setText("游戏模式中")
                self.gm_pill.setObjectName("PillOk")
                self.btn_gm_enter.setVisible(False)
                self.btn_gm_exit.setVisible(True)
                self.gm_note.setText("已开启（%s）" % (r.get("since") or "未知时间"))
            else:
                self.gm_pill.setText("未开启")
                self.gm_pill.setObjectName("")
                self.btn_gm_enter.setVisible(True)
                self.btn_gm_exit.setVisible(False)
                self.gm_note.setText("")
            self.gm_pill.style().unpolish(self.gm_pill)
            self.gm_pill.style().polish(self.gm_pill)
        Tasks.run(self, S.game_mode_status, got,
                  on_fail=lambda m: self.gm_pill.setText("读取失败"))

    def _game_mode_enter(self):
        self.win.busy("正在开启游戏模式…")
        selected = [n for n, cb in self.gm_checks.items() if cb.isChecked()]
        if not selected:
            self.win.idle()
            warn(self, "请至少勾选一项")
            return
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已进入游戏模式")
            else:
                warn(self, (r.get("msg") or "部分失败") + self._gm_result_text(r))
            self._game_mode_load()
        Tasks.run(self, lambda: S.game_mode_enter(selected), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _game_mode_exit(self):
        self.win.busy("正在退出游戏模式…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已退出游戏模式")
            else:
                warn(self, (r.get("msg") or "部分失败") + self._gm_result_text(r))
            self._game_mode_load()
        Tasks.run(self, S.game_mode_exit, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 场景模式（H3：规则组合 + 电源计划） ----------
    def _scene_load(self):
        st = S.scene_active() or {}
        if st:
            self.sc_pill.setText("生效中：%s" % (st.get("name") or st.get("id")))
            self.sc_pill.setObjectName("PillOk")
            self.sc_note.setText("已生效（%s）：%s 条规则；%s" % (
                st.get("since") or "", st.get("rules_ok") or 0,
                st.get("power") or "未切电源计划"))
            self.btn_sc_exit.setEnabled(True)
        else:
            self.sc_pill.setText("未启用")
            self.sc_pill.setObjectName("")
            self.sc_note.setText("未启用：点上面的按钮套用（套用前自动建快照，可一键还原）。")
            self.btn_sc_exit.setEnabled(False)
        for b in self._sc_btns.values():
            b.setEnabled(not st)
        for p in (self.sc_pill,):
            try:
                p.style().unpolish(p); p.style().polish(p)
            except Exception:
                pass

    def _scene_apply(self, sid):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        sc = next((x for x in S.scene_list() if x["id"] == sid), None)
        if not sc:
            return
        extra = "，并切换电源计划" if sc.get("power") else ""
        if not confirm(self, "套用场景：%s" % sc["name"],
                       "将套用：%s\n共 %d 条规则%s。\n"
                       "套用前会自动创建系统快照，可点「退出当前场景」还原。\n\n确认执行？"
                       % (sc.get("desc") or "", sc.get("rule_count") or 0, extra),
                       danger=True):
            return
        self.win.busy("正在套用场景…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "场景已套用", r.get("msg") or "")
            else:
                warn(self, r.get("msg") or "场景套用部分失败")
            self._scene_load()
            self.refresh()

        Tasks.run(self, lambda: S.scene_apply(sid), done,
                  on_fail=lambda m: (self.win.idle(), self._scene_load(), warn(self, m))[1])

    def _scene_exit(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        st = S.scene_active() or {}
        if not st:
            return info(self, "当前没有生效中的场景。")
        if not confirm(self, "退出场景",
                       "将回滚到套用「%s」前的系统快照：\n规则 / 电源计划一并还原。\n\n确认退出？"
                       % (st.get("name") or ""), danger=True):
            return
        self.win.busy("正在退出场景…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "已退出场景", r.get("msg") or "")
            else:
                warn(self, r.get("msg") or "退出场景未全部成功")
            self._scene_load()
            self.refresh()

        Tasks.run(self, S.scene_exit, done,
                  on_fail=lambda m: (self.win.idle(), self._scene_load(), warn(self, m))[1])

    def _gm_result_text(self, r):
        fails = [x for x in (r.get("results") or []) if not x.get("ok")]
        if not fails:
            return ""
        return "\n失败项：" + "\n".join(
            "  · %s：%s" % (x.get("name"), x.get("msg") or "未知错误")
            for x in fails)

    # ---------- CPU 软件缓解 + VBS（#10） ----------
    def _mit_load(self):
        def got(r):
            r = r or {}
            p = self.mit_pill
            if r.get("ok"):
                p.setText(r.get("label") or "未知")
                p.setObjectName("PillWarn" if r.get("enabled") is False else "PillOk")
            else:
                p.setText("读取失败")
                p.setObjectName("PillWarn")
            p.style().unpolish(p); p.style().polish(p)
        Tasks.run(self, S.mitigation_get, got,
                  on_fail=lambda m: self.mit_pill.setText("读取失败"))

    def _mit_set(self, enable):
        self.win.busy("正在写入 CPU 缓解设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已写入")
            else:
                warn(self, r.get("msg") or "写入失败")
            self._mit_load()
        Tasks.run(self, lambda: S.mitigation_set(enable), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _mit_restore(self):
        self.win.busy("正在还原 CPU 缓解设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "CPU 缓解已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._mit_load()
        Tasks.run(self, S.mitigation_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _vbs_load(self):
        def got(r):
            r = r or {}
            p = self.vbs_pill
            # 能力检测：bcdedit 不可用（读不到系统引导配置）→ 置灰按钮 + 明确提示
            avail = r.get("available") is not False
            reason = r.get("avail_reason") or ""
            for b in (self.btn_vbs_off, self.btn_vbs_on, self.btn_vbs_restore):
                b.setEnabled(avail)
                if not avail:
                    b.setToolTip(reason or "此功能在当前系统不可用")
            if not avail:
                p.setText("不可用")
                p.setObjectName("Pill")
                p.setToolTip(reason or "此功能在当前系统不可用")
                p.style().unpolish(p); p.style().polish(p)
                return
            if r.get("ok"):
                if r.get("enabled") is True:
                    p.setText("VBS 运行中")
                    p.setObjectName("PillWarn")
                elif r.get("enabled") is False:
                    p.setText("VBS 已关闭")
                    p.setObjectName("PillOk")
                else:
                    p.setText("状态未知")
                    p.setObjectName("PillWarn")
            else:
                p.setText("读取失败")
                p.setObjectName("PillWarn")
            p.style().unpolish(p); p.style().polish(p)
        Tasks.run(self, S.vbs_get, got,
                  on_fail=lambda m: self.vbs_pill.setText("读取失败"))

    def _vbs_set(self, off):
        self.win.busy("正在写入 VBS 设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已写入")
            else:
                warn(self, r.get("msg") or "写入失败")
            self._vbs_load()
        Tasks.run(self, lambda: S.vbs_set(off), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _vbs_restore(self):
        self.win.busy("正在还原 VBS 设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "VBS 已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._vbs_load()
        Tasks.run(self, S.vbs_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 低延迟音频（MMCSS，#13） ----------
    def _mmcss_load(self):
        def got(r):
            r = r or {}
            p = self.mmcss_pill
            if r.get("ok"):
                p.setText(r.get("label") or "未知")
                p.setObjectName("PillWarn" if r.get("enabled") else "PillOk")
            else:
                p.setText("读取失败")
                p.setObjectName("PillWarn")
            p.style().unpolish(p); p.style().polish(p)
        Tasks.run(self, S.mmcss_status, got,
                  on_fail=lambda m: self.mmcss_pill.setText("读取失败"))

    def _mmcss_set(self, enable):
        self.win.busy("正在写入 MMCSS 设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已写入")
            else:
                warn(self, r.get("msg") or "写入失败")
            self._mmcss_load()
        Tasks.run(self, lambda: S.mmcss_set(enable), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _mmcss_restore(self):
        self.win.busy("正在还原 MMCSS 设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "MMCSS 已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._mmcss_load()
        Tasks.run(self, S.mmcss_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- NTFS 最后访问 / 8.3 / 音频唤醒（三态注册表开关）----------
    def _tri_pill_render(self, p, r):
        """把三态 get 结果渲染到 pill：True=已优化(PillOk，前缀 ✓)，False=默认(PillWarn)，
        None=未设置(PillBlue)。"""
        r = r or {}
        if r.get("ok"):
            _label = r.get("label") or "未知"
            if r.get("state") is True:
                p.setText("✓ " + _label)     # 已使用：加 ✓ 一眼可见
                p.setObjectName("PillOk")
            elif r.get("state") is False:
                p.setText(_label)
                p.setObjectName("PillWarn")
            else:
                p.setText(_label)
                p.setObjectName("PillBlue")
        else:
            p.setText("读取失败")
            p.setObjectName("PillWarn")
        p.style().unpolish(p); p.style().polish(p)

    def _ntfs_lastaccess_load(self):
        Tasks.run(self, S.ntfs_lastaccess_get,
                  lambda r: self._tri_pill_render(self.ntfs_lastaccess_pill, r),
                  on_fail=lambda m: self.ntfs_lastaccess_pill.setText("读取失败"))

    def _ntfs_lastaccess_set(self, on):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        self.win.busy("正在写入 NTFS 最后访问设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "已写入" if r.get("ok") else "未完成", r.get("msg") or "")
            self._ntfs_lastaccess_load()
        Tasks.run(self, lambda: S.ntfs_lastaccess_set(on), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _ntfs_lastaccess_restore(self):
        self.win.busy("正在还原 NTFS 最后访问设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "已还原" if r.get("ok") else "未完成", r.get("msg") or "")
            self._ntfs_lastaccess_load()
        Tasks.run(self, S.ntfs_lastaccess_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _ntfs_8dot3_load(self):
        Tasks.run(self, S.ntfs_8dot3_get,
                  lambda r: self._tri_pill_render(self.ntfs_8dot3_pill, r),
                  on_fail=lambda m: self.ntfs_8dot3_pill.setText("读取失败"))

    def _ntfs_8dot3_set(self, on):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        self.win.busy("正在写入 8.3 短文件名设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "已写入" if r.get("ok") else "未完成", r.get("msg") or "")
            self._ntfs_8dot3_load()
        Tasks.run(self, lambda: S.ntfs_8dot3_set(on), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _ntfs_8dot3_restore(self):
        self.win.busy("正在还原 8.3 短文件名设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "已还原" if r.get("ok") else "未完成", r.get("msg") or "")
            self._ntfs_8dot3_load()
        Tasks.run(self, S.ntfs_8dot3_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _audio_wake_load(self):
        Tasks.run(self, S.audio_wake_get,
                  lambda r: self._tri_pill_render(self.audio_wake_pill, r),
                  on_fail=lambda m: self.audio_wake_pill.setText("读取失败"))

    def _audio_wake_set(self, on):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        self.win.busy("正在写入音频唤醒设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "已写入" if r.get("ok") else "未完成", r.get("msg") or "")
            self._audio_wake_load()
        Tasks.run(self, lambda: S.audio_wake_set(on), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _audio_wake_restore(self):
        self.win.busy("正在还原音频唤醒设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "已还原" if r.get("ok") else "未完成", r.get("msg") or "")
            self._audio_wake_load()
        Tasks.run(self, S.audio_wake_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 新增单项开关（wer/delopt/thumb/feeds/maint/fastboot）----------
    def _xtra_load(self, name):
        getter = getattr(S, "%s_get" % name, None)
        if getter is None:
            return
        it = self._xtra.get(name)
        if it is None:
            return
        Tasks.run(self, getter,
                  lambda r: self._tri_pill_render(it["pill"], r),
                  on_fail=lambda m: it["pill"].setText("读取失败"))

    def _xtra_set(self, name, on):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        fn = (getattr(S, "%s_set" % name, None) if on
              else getattr(S, "%s_restore" % name, None))
        if fn is None:
            return
        it = self._xtra.get(name)
        verb = ("关闭/禁用" if on else "还原")
        self.win.busy("正在%s「%s」…" % (verb, name))
        def done(r):
            self.win.idle()
            r = r or {}
            info(self, "完成" if r.get("ok") else "未完成", r.get("msg") or "")
            self._xtra_load(name)
        def fail(m):
            self.win.idle()
            warn(self, m)
            self._xtra_load(name)
        Tasks.run(self, lambda: fn(on) if on else fn(), done, on_fail=fail)

    # ---------- 一键开关：更新 / Defender ----------
    def _load_toggles(self):
        Tasks.run_cached(self, "toggles",
                         lambda: (S.update_status(), S.defender_status()),
                         self._toggles_done)

    def _toggles_done(self, r):
        up, df = r
        self._upd_enabled = None if up.get("enabled") is None else bool(up.get("enabled"))
        self._upd_blocked = bool(up.get("blocked"))
        self._upd_reasons = list(up.get("reasons") or [])
        # ⚠️ 整个 status 原样留着：pill 与按钮都要读 paused_long / paused_until
        # 来区分「暂停到 2099」（本工具的关闭态，可恢复）和「被禁用/策略关闭」。
        self._upd_status = dict(up or {})
        self._def_enabled = None if df.get("enabled") is None else bool(df.get("enabled"))
        # 整个 status 留着：篡改防护状态要在提示里用（它会把我们的写入改回去）
        self._def_status = dict(df or {})
        if hasattr(self, "def_hint"):
            tp = df.get("tamper")
            if tp:
                self.def_hint.setText(
                    "⚠ 「篡改防护」正在开启 —— 系统的设置改动可能被自动改回。"
                    "要调整实时保护，需先在「Windows 安全中心 → 病毒和威胁防护 "
                    "→ 管理设置」里关闭篡改防护。")
                self.def_hint.setStyleSheet(
                    "color: %s;" % T.get_color("WARN", self.win.dark))
                self.def_hint.setVisible(True)
            else:
                self.def_hint.setVisible(False)
        self._paint_toggles()

    def _upd_suppressed(self):
        """更新当前是否处于「用不了」的状态（决定按钮该是暂停还是恢复）。

        ⚠️ **不能只看 `_upd_enabled`** —— 它是「服务与策略是否放行」。
        「暂停到 2099」时服务没被禁、策略也没写，`_upd_enabled` 仍是 True，
        于是 `target = not _upd_enabled` 会算出「再暂停一次」：**按钮写着
        「恢复更新」，点下去却又暂停一遍**（用户实测反馈的就是这个）。
        暂停也算「用不了」，必须一起算进来。
        """
        upd = getattr(self, "_upd_status", {}) or {}
        return (not self._upd_enabled) or bool(upd.get("paused"))

    def _def_suppressed(self):
        """Defender 实时保护当前是否关着（决定按钮该是关还是开）。

        与 `_upd_suppressed()` 同一套写法：**按钮文字与点击动作读同一个判据**，
        避免出现「按钮写着开启、点下去却关闭」这类背离。
        `_def_enabled` 现在直接就是「实时保护是否开启」（server 返回的
        realtime 字段），所以判据很短 —— 但要留着这层，日后 server 侧
        语义变了只改这里一处。
        """
        return not self._def_enabled

    def _paint_toggles(self):
        def repaint(pill_w, text, on):
            pill_w.setText(text)
            pill_w.setObjectName("PillOk" if on else "PillWarn")
            pill_w.style().unpolish(pill_w)
            pill_w.style().polish(pill_w)
        if self._upd_enabled is None:
            self.upd_pill.setText("检测中…")
            self.btn_upd.setText("切换中…")
        else:
            on = bool(self._upd_enabled)
            rs = getattr(self, "_upd_reasons", [])
            # 状态分四种，不能一律写成「已开启 / 已关闭」：
            #   ① 服务+策略放行且没暂停        → 正常绿灯
            #   ② 暂停到 2099（本工具的「关闭」）→ 这是**主动**暂停，不是被禁
            #   ③ 被禁服务 / 策略关闭 / WSUS   → 警示色
            # 旧实现只有「开 / 关」两态，于是「已经开启」与「根本收不到更新」
            # 会同时成立，用户完全没法理解为什么没打补丁（本机就被暂停到 11-07）。
            upd = getattr(self, "_upd_status", {}) or {}
            paused_long = bool(upd.get("paused_long"))
            tag = ""
            if on and not paused_long and rs:
                if any("暂停" in x for x in rs):
                    tag = "（已暂停）"
                elif any("WSUS" in x for x in rs):
                    tag = "（WSUS 接管）"
                else:
                    tag = "（受限）"
            if not on:
                state = "已禁用"
            elif paused_long:
                # ⚠️ 别写成「已开启（已暂停到…）」—— 自相矛盾，
                # 用户会以为更新在正常工作。暂停就是暂停，直说。
                state = "已暂停到 %s" % (upd.get("paused_until") or "远期")
            else:
                state = "已开启"
            repaint(self.upd_pill, "当前：%s%s" % (state, tag),
                    on and not rs)          # 有附加原因时用警示色，别一律绿灯
            # 按钮文字与点击后的动作**必须读同一个判据**（`_upd_suppressed`），
            # 否则又会出现「按钮说恢复、实际暂停」这种自相矛盾。
            self.btn_upd.setText("恢复更新" if self._upd_suppressed()
                                 else "暂停更新")
        if hasattr(self, "upd_hint"):
            rs = getattr(self, "_upd_reasons", [])
            if rs and self._upd_enabled is not None:
                self.upd_hint.setText("⚠ " + "；".join(rs))
                self.upd_hint.setStyleSheet(
                    "color: %s;" % T.get_color("WARN", self.win.dark))
                self.upd_hint.setVisible(True)
            else:
                self.upd_hint.setVisible(False)
        if self._def_enabled is None:
            self.def_pill.setText("检测中…")
            self.btn_def.setText("切换中…")
            if hasattr(self, "def_prog"):
                self.def_prog.setVisible(False)
        else:
            ds = getattr(self, "_def_status", {}) or {}
            n_dis, n_tot = ds.get("n_disabled"), ds.get("n_total")
            heals = list(ds.get("self_heal") or [])
            sticky = list(ds.get("sticky_remaining") or [])
            eff = ds.get("effectively_off")
            prog = ""
            if n_dis is not None and n_tot:
                prog = "（服务 %d/%d 已禁）" % (n_dis, n_tot)
            if self._def_enabled:
                repaint(self.def_pill, "当前：实时保护已开启" + prog, True)
            elif eff:
                repaint(self.def_pill, "当前：已实际关闭" + prog, False)
            elif eff is False:
                rt_av = []
                if ds.get("realtime") is False:
                    rt_av.append("实时保护已关")
                if ds.get("antivirus") is False:
                    rt_av.append("防病毒已关")
                repaint(self.def_pill,
                        "当前：已关闭（%s）%s" % ("·".join(rt_av) or "未关全", prog),
                        False)
            else:
                repaint(self.def_pill, "当前：已关闭" + prog, False)
            # 组件明细：分开说「系统会改回」与「真没禁成」
            n_dis, n_tot = ds.get("n_disabled"), ds.get("n_total")
            heals = list(ds.get("self_heal") or [])
            sticky = list(ds.get("sticky_remaining") or [])
            if hasattr(self, "def_prog"):
                parts = []
                if n_dis is not None and n_tot:
                    parts.append("8 个服务/驱动已禁 %d 个" % n_dis)
                if heals:
                    parts.append("%s 会被 Windows 自行改回（<b>属正常</b>，"
                                 "不影响实际关闭）" % "、".join(heals))
                if sticky:
                    parts.append("⚠ 仍未禁用：%s —— 需进<b>安全模式</b>再执行一次"
                                 % "、".join(sticky))
                if parts:
                    self.def_prog.setText("；".join(parts) + "。")
                    self.def_prog.setStyleSheet(
                        "color: %s;" % T.get_color("WARN" if sticky else "TEXT2",
                                                   self.win.dark))
                    self.def_prog.setVisible(True)
                else:
                    self.def_prog.setVisible(False)
            self.btn_def.setText("恢复 Defender" if self._def_suppressed()
                                 else "全关闭 Defender")

    def _toggle_done(self, results, verb, kind):
        """切换完成：**逐条如实报告**，有失败就说失败，不弹「已xxx」了事。"""
        res = results or []
        bad = [x for x in res if not x.get("ok")]
        self.sess_invalidate("toggles", "rules")
        self._load_toggles()
        if not bad:
            return info(self, "已%s%s（需重启生效）。" % (verb, kind))
        lines = ["成功 %d / %d 项：" % (len(res) - len(bad), len(res))]
        for x in bad[:6]:
            lines.append("· %s：%s" % (x.get("name") or "?", (x.get("note") or "")[:60]))
        if verb == "恢复":
            lines.append("\n若被系统保护拒绝，可点「修复 Defender（完整恢复）」处理"
                         "（会临时用 SYSTEM 权限清阻断值 + 复位服务，用完即删）。")
        warn(self, "部分项目未成功", "\n".join(lines))

    def repair_defender(self):
        """Defender 完整修复（1.8 续）：配置复位到 Windows 默认 + 尝试启动服务。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "修复 Defender",
                       "将把 Defender / Windows 安全中心 恢复到 Windows 默认状态：\n"
                       "· 删除第三方工具残留的阻断值（ServiceStartStates / Disable* / 策略禁用值）\n"
                       "· 服务启动类型复位（WinDefend / SecurityHealthService / 安全中心 wscsvc …）\n"
                       "· 重新启用 4 个 Defender 计划任务并尝试启动服务\n"
                       "个别系统保护键管理员改不动时，会临时用 SYSTEM 权限处理（一次性任务，用完即删）。\n"
                       "修复后可能需要重启才生效；若电脑由公司/组织统一管理，请不要使用。\n\n确认修复？",
                       danger=True):
            return
        state = {}
        spin = ProgressSpin(self.win, state, "正在修复 Defender…")
        Tasks.run(self,
                  lambda: S.defender_repair_apply(
                      progress=lambda m: state.__setitem__("msg", m)),
                  lambda r: (spin.stop(), self._defender_repair_done(r))[1],
                  on_fail=lambda m: (spin.stop(), warn(self, "修复失败", m))[1])

    def _defender_repair_done(self, r):
        r = r or {}
        self.sess_invalidate("toggles", "rules")
        self._load_toggles()
        lines = [r.get("msg") or "完成"]
        fixed = r.get("fixed") or []
        for x in fixed[:8]:
            lines.append("· " + str(x))
        if len(fixed) > 8:
            lines.append("… 另有 %d 项" % (len(fixed) - 8))
        rem = r.get("remaining") or []
        if rem:
            lines.append("仍待处理 %d 项：" % len(rem))
            for x in rem[:6]:
                lines.append("· %s：%s" % (x.get("title") or "", (x.get("detail") or "")[:70]))
        if r.get("needs_reboot"):
            lines.append("提示：Defender 的 boot 驱动要开机加载，重启一次后生效。")
        text = "\n".join(lines)
        if r.get("ok"):
            info(self, "Defender 修复完成", text)
        else:
            warn(self, "Defender 修复未全部成功", text)

    def toggle_update(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if self._upd_enabled is None:
            return
        # ⚠️ 判据必须与按钮文字一致：`_upd_suppressed()` 把「暂停」也算进去，
        # 否则暂停到 2099 时这里会算出「再暂停一次」—— 按钮写着「恢复更新」
        # 却什么都没恢复（用户实测反馈的 bug）。
        target = self._upd_suppressed()
        rs = getattr(self, "_upd_reasons", [])
        if target:
            verb = "恢复"
            extra = "\n\n「恢复」会清掉暂停标记，立即生效（不用重启）。"
            risk = ""
        else:
            verb = "暂停"
            extra = "\n\n会把 Windows 更新暂停到 2099-12-31。"
            risk = "\n暂停期间收不到安全补丁。随时可点「恢复更新」解除。"
        if not confirm(self, "暂停 / 恢复 Windows 更新",
                       "即将%s Windows 更新。%s%s" % (verb, extra, risk),
                       danger=not target):
            return
        self.win.busy("正在%s更新…" % verb)
        Tasks.run(self, lambda: S.set_update(target),
                  lambda r: (self.win.idle(),
                             self._toggle_done(r, verb, "更新"))[1],
                  on_fail=lambda m: (self.win.idle(),
                                     warn(self, "操作失败", m))[1])

    def open_def_settings(self):
        """打开「病毒和威胁防护 → 设置」（实时保护 / 篡改防护 在那里手动关）。"""
        ok, msg = S.open_defender_settings()
        if not ok:
            warn(self, "打不开设置页", msg)

    def show_def_list(self):
        """弹窗：Defender 状态（左 ✔/✘ 列表）+ 禁用/恢复（右两个大按钮）。

        卡片本身排版不变，只是把「查看完整服务清单」这个弹窗，换成
        参考「Windows 轻松设置」的状态 + 操作视图。
        """
        ds = getattr(self, "_def_status", {}) or {}
        if not ds:
            try:                                  # 页面刚进就点、状态还没读到 → 同步补读
                ds = S.defender_status() or {}
            except Exception:
                ds = {}
        start = ds.get("start")
        wd_run = ds.get("wd_running")
        rt = ds.get("realtime")
        tp = ds.get("tamper")

        def _yes(cond):
            return "?" if cond is None else ("✔" if cond else "✘")
        rows = [
            ("系统存在 WD 服务", _yes(start is not None)),
            ("WD 服务已被禁止运行", _yes(start == 4)),
            ("WD 服务未运行", _yes(wd_run is False)),
            ("实时保护：未启用", _yes(rt is False)),
            ("篡改防护：未启用", _yes(tp is False)),
        ]

        dlg = QDialog(self)
        dlg.setWindowTitle("Windows Defender")
        dlg.resize(540, 560)
        lay = QVBoxLayout(dlg)
        h = QHBoxLayout()
        h.setSpacing(18)
        v_list = QVBoxLayout()
        v_list.setSpacing(5)
        for txt, mk in rows:
            lb = QLabel("%s %s" % (mk, txt))
            lb.setObjectName("Mono")          # 等宽：✔/✘ 与文字对齐
            v_list.addWidget(lb)
        v_list.addStretch(1)
        h.addLayout(v_list, 1)
        v_btn = QVBoxLayout()
        v_btn.setSpacing(8)
        suppressed = self._def_suppressed()
        action = {"go": False}

        def _close_and_act():
            action["go"] = True
            dlg.accept()
        b_off = btn("✘ 禁用 WD", "Danger", on_click=_close_and_act)
        b_on = btn("✔ 恢复 WD", "Primary", on_click=_close_and_act)
        for _b in (b_off, b_on):
            _b.setMinimumHeight(38)
        b_off.setEnabled(self.win.admin_mode and not suppressed)
        b_on.setEnabled(self.win.admin_mode and suppressed)
        v_btn.addWidget(b_off)
        v_btn.addWidget(b_on)
        v_btn.addStretch(1)
        h.addLayout(v_btn)
        lay.addLayout(h)
        lay.addWidget(notice_html(
            "注意：禁用前请点击 <a href=\"#\" style=\"color:%s;\">此处</a> "
            "打开「病毒和威胁防护」设置，手动关闭「<b>实时保护</b>」和"
            "「<b>篡改防护</b>」两项，全关闭才能成功！<br>"
            "无论全关闭还是恢复，都必须<b>重新启动计算机</b>后才能完全生效。"
            % T.get_color("BLUE", self.win.dark),
            "warn", on_link=lambda _u: self.open_def_settings()))
        # 完整清单（8 服务/驱动 + 4 计划任务 + 前置说明），可滚动、不占主区。
        # ⚠️ 必须显式给 QTextBrowser 指定背景/文字色：它不在 QSS 里，浅色主题下
        #   会继承深色 viewport，文字与背景对比度不足（用户反馈「根本看不到」）。
        tb = QTextBrowser(dlg)
        tb.setPlainText(S.defender_prereq_text())
        tb.setMinimumHeight(140)
        tb.setStyleSheet(
            "QTextBrowser { background: %s; color: %s; border: 1px solid %s; }"
            % (T.get_color("PANEL", self.win.dark),
               T.get_color("TEXT", self.win.dark),
               T.get_color("LINE", self.win.dark)))
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)     # Close 是 RejectRole，点击自动发 rejected
        lay.addWidget(bb)
        _center_dialog(dlg)
        dlg.exec()
        dlg.deleteLater()
        if action["go"]:
            self.toggle_defender()          # 无参：按当前状态自动「全关闭 / 恢复」

    def toggle_defender(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if self._def_enabled is None:
            return
        # 与按钮文字读同一判据（避免「按钮说开启、点下去却关闭」）
        target = self._def_suppressed()
        if target:
            verb = "恢复"
            extra = ("\n\n会把 8 个服务/驱动恢复成原值（优先用关闭前记录的快照）、"
                     "删掉禁用策略、重新启用 4 个计划任务。\n"
                     "**需要重启**才真正恢复。")
            risk = ""
        else:
            verb = "全关闭"
            extra = ("\n\n会**全关闭** Defender：\n"
                     "· 8 个服务/驱动设为禁用（WinDefend / WdNisSvc / WdNisDrv /"
                     " WdFilter / WdBoot / Sense / SecurityHealthService /"
                     " WaaSMedicSvc）\n"
                     "· 写禁用策略键 + 反间谍键\n"
                     "· 禁用 4 个 Windows Defender 计划任务\n\n"
                     "其中两个是关键前置：**SecurityHealthService**（服务键对"
                     "管理员只读，本工具改走 SCM）与 **WaaSMedicSvc**"
                     "（不禁它会被自动改回来）。")
            risk = ("\n\n⚠️ 请先点本页的「此处」链接打开「病毒和威胁防护 → 设置」，"
                    "**手动关闭「实时保护」和「篡改防护」**，否则关不干净。"
                    "\n关闭后本机将**完全没有杀毒防护**，请确认你清楚风险。"
                    "\n随时可点「恢复 Defender」还原。"
                    "\n⚠️ 普通模式下 WinDefend 有 PPL 自我保护，**要重启才生效**；"
                    "若写入被拒或重启后复活，需进**安全模式**再执行一次。")
        if not confirm(self, "全关闭 / 恢复 Defender",
                       "即将%s Defender。%s%s" % (verb, extra, risk),
                       danger=not target):
            return
        # 全关闭要写 8 个服务/驱动 + 4 个策略键 + 4 个计划任务，逐个回读复核要好几秒。
        # 只写一句「正在关闭…」用户会以为卡住了 —— 让 server 逐条上报进度。
        state = {}
        spin = ProgressSpin(self.win, state, "正在%s Defender…" % verb)
        Tasks.run(self, lambda: S.set_defender(
            target, progress=lambda m: state.__setitem__("msg", m)),
                  lambda r: (spin.stop(),
                             self._toggle_done(r, verb, "Defender"))[1],
                  on_fail=lambda m: (spin.stop(),
                                     warn(self, "操作失败", m))[1])

    # ---------- 关闭效率模式（EcoQoS / 绿色叶子） ----------
    def eco_scan(self):
        self.win.busy("正在扫描效率模式…")
        Tasks.run(self, ecoqos.ecoqos_scan, self._eco_got,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _eco_got(self, r):
        self.win.idle()
        r = r or {}
        rows = r.get("rows") or []
        unread = r.get("unreadable") or 0
        self.eco_rows = rows
        self.eco_table.setVisible(bool(rows))
        fill_table(self.eco_table, [[x["exe"], str(x["pid"]),
                                     "限速中（0x%X）" % x["state"]] for x in rows])
        self.eco_table.setColumnWidth(1, 70)
        self.eco_table.setColumnWidth(2, 120)
        p = self.eco_pill
        if rows:
            p.setText("%d 个进程被限速" % len(rows))
            p.setObjectName("PillWarn")
        else:
            # 「读不到状态」要如实说 —— 权限不足 / 进程已退出不等于"没开效率模式"
            p.setText("没有进程处于效率模式" if not unread
                      else "没找到（另有 %d 个读不到状态）" % unread)
            p.setObjectName("PillOk")
        p.style().unpolish(p)
        p.style().polish(p)
        self.btn_eco_kill.setVisible(bool(rows))
        self.btn_eco_scan.setText("重新扫描")
        self._refresh_eco_glob()

    def _refresh_eco_glob(self):
        """刷新「全局电源节流」标签 + 撤回按钮的显隐（三态，读不到要说清）。"""
        off = ecoqos.throttling_off_state()
        # 文案要短：这一行和药丸挤在一起，说长了会把按钮顶出去
        self.eco_glob.setText(
            "全局节流：读取失败" if off is None else
            "全局节流：已关闭（重启生效）" if off else
            "全局节流：未关闭")
        self.btn_eco_restore.setVisible(bool(off))

    def eco_restore(self):
        """把全局节流改回 Windows 默认（可逆：写 0，不删键）。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "恢复全局节流",
                       "将把 PowerThrottlingOff 改回 0（恢复 Windows 默认的电源节流），"
                       "重启后生效。\n\n已经解除的进程不会因此立刻被重新限速。",
                       danger=True):
            return
        self.win.busy("正在恢复…")
        Tasks.run(self, lambda: ecoqos.throttling_off_set(False), self._eco_restored,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _eco_restored(self, r):
        ok, msg = r
        self.win.idle()
        self._refresh_eco_glob()
        (info if ok else warn)(self, msg)

    def eco_kill(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not self.eco_rows:
            return info(self, "请先扫描。")
        if not confirm(self, "解除效率模式",
                       "将按顺序做两步：\n\n"
                       "① 解除 %d 个进程的效率模式 —— 立即生效\n"
                       "② 关闭全局电源节流（写 HKLM\\SYSTEM\\CurrentControlSet\\"
                       "Control\\Power\\PowerThrottling）—— 重启后生效，"
                       "之后系统不再给进程自动加叶子\n\n"
                       "第 ② 步会改动系统设置，可随时点「恢复全局节流」撤回。"
                       % len(self.eco_rows), danger=True):
            return
        rows = list(self.eco_rows)
        self.win.busy("正在解除…")

        def work():
            # 顺序是硬要求：系统级放在进程级之后（用户指定），
            # 这样即使注册表那步失败，进程也已经当场解除了。
            got = ecoqos.ecoqos_disable_many(rows)
            reg_ok, reg_msg = ecoqos.throttling_off_set(True)
            return {"proc": got, "reg_ok": reg_ok, "reg_msg": reg_msg}

        Tasks.run(self, work, self._eco_kill_done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "解除失败", m))[1])

    def _eco_kill_done(self, r):
        # 铁律：改完必须回读复核 —— 再扫一遍，看真正还剩几个被限
        rest = ecoqos.ecoqos_scan()
        self._eco_got(rest)
        self.win.idle()
        got = r["proc"]
        lines = ["① 进程级：已解除 %d / %d 个（立即生效）"
                 % (got["ok"], got["total"])]
        if got.get("protected"):
            lines.append("   %d 个系统关键进程已跳过保护：%s" % (
                len(got["protected"]), "、".join(got["protected"][:6])))
        if got["fail"]:
            lines.append("   失败 %d 个：%s" % (
                len(got["fail"]),
                "、".join("%s（%s）" % (x["exe"], x["err"][:28])
                         for x in got["fail"][:4])))
        lines.append("② 系统级：%s" % r["reg_msg"])
        lines.append("")
        lines.append("回读复核：当前仍有 %d 个进程处于效率模式%s"
                     % (rest["total"],
                        "（有些会被系统立刻重新加上，再点一次即可）"
                        if rest["total"] else " ✅ 已全部解除"))
        text = "\n".join(lines)
        if r["reg_ok"]:
            info(self, text)
        else:
            warn(self, "进程已解除，但注册表那一步没成功", text)

    def on_exit(self):
        self.save_state()

    def save_state(self):
        # 不再持久化勾选：每次启动全部不勾选，杜绝"上次勾选静默恢复后被应用"
        self.win.settings.pop("optimize_sel", None)

    # ---------- 大类列表 ----------
    def _reset_scroll(self):
        """回到页面/大类视图时把整页滚动条拉回顶部（否则上次停在下面的滚动位置
        会让「① 按大类挑优化项」整块跑到视口上方，用户看到的只有 ②/③）。"""
        try:
            sb = self.page_scroll.verticalScrollBar()
            sb.setValue(0)
            self.page_scroll.horizontalScrollBar().setValue(0)
        except Exception:
            pass

    def showEvent(self, e):
        super().showEvent(e)
        self._reset_scroll()
        QTimer.singleShot(0, self._reset_scroll)
        QTimer.singleShot(120, self._reset_scroll)

    def build_root(self):
        self._reset_scroll()
        self.current_cat = None
        self.lb_crumb.setText("")
        self.crumb_w.setVisible(False)
        self.bar2.setVisible(False)
        self.item_scroll.setVisible(False)
        self.cat_scroll.setVisible(True)
        # 回到大类视图：把说明 / 分区标题 / 各类卡片重新露出来；
        # 收纳区恢复用户上次的展开状态（默认收起）。
        for _w in getattr(self, "_root_only", []):
            _w.setVisible(True)
        self.sw_body.setVisible(getattr(self, "_sw_open", False))

        while self.cat_grid.count():
            it = self.cat_grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        cats = []
        for r in self.rules:
            if r["category"] not in cats:
                cats.append(r["category"])
        _eff_root = self._effective_checked()
        # 一行三个横排 —— 与「清理与诊断」hub 页同一套卡片写法：
        # 顶行放 图标 + 名称 + ›（一眼扫完），下面放「N 项 · 已生效 M」，
        # 有勾选时再加一枚 pill。竖排卡片比长条更适合三列并排。
        for i, cat in enumerate(cats):
            lst = [r for r in self.rules if r["category"] == cat]
            done = len([r for r in lst if r.get("state") is True])
            picked = len([r for r in lst if _eff_root.get(r["id"])])
            f = QFrame()
            f.setObjectName("CatCard")
            f.setCursor(Qt.PointingHandCursor)
            f.setMinimumHeight(88)
            v = QVBoxLayout(f)
            v.setContentsMargins(16, 12, 12, 12)
            v.setSpacing(6)
            top = QHBoxLayout()
            top.setSpacing(8)
            icon = QLabel()
            icon.setObjectName("CatIcon")
            # 分类图标：ui_icons 里有同名 key（system/personal/privacy…）就画彩色位图，
            # 否则退回原来的 emoji。优化页统一用 ACCENT_MEM，同类项视觉上更齐。
            _ipm = None
            try:
                if cat in _UI._DRAW:
                    _ipm = _UI.pixmap(cat, T.get_color("ACCENT_MEM", self.win.dark), 20, 2.0)
            except Exception:
                _ipm = None
            if _ipm is not None:
                icon.setPixmap(_ipm)
            else:
                icon.setText(CAT_ICON.get(cat, "•"))
            icon.setAlignment(Qt.AlignCenter)
            top.addWidget(icon)
            name = QLabel(CAT_NAME.get(cat, cat))
            name.setObjectName("CatName")
            name.setWordWrap(True)
            top.addWidget(name)
            top.addStretch(1)
            arrow = QLabel("›")
            arrow.setObjectName("CatArrow")
            arrow.setAlignment(Qt.AlignCenter)
            top.addWidget(arrow)
            v.addLayout(top)
            stat = QLabel("%d 项 · 已配置 %d" % (len(lst), done))
            stat.setObjectName("CatSub")
            v.addWidget(stat)
            if picked:
                pr = QHBoxLayout()
                pr.setContentsMargins(0, 0, 0, 0)
                pr.addWidget(pill("已勾选 %d" % picked, "blue"))
                pr.addStretch(1)
                v.addLayout(pr)
            v.addStretch(1)
            def open_cat(_, c=cat):
                self.open_category(c)
            f.mousePressEvent = open_cat
            f.setToolTip("点击进入「%s」" % CAT_NAME.get(cat, cat))
            self.cat_grid.addWidget(f, i // 3, i % 3)
        # 三列等宽；行不参与拉伸（多出的空间留给末尾，否则卡片会被纵向摊开）
        for _c in range(3):
            self.cat_grid.setColumnStretch(_c, 1)
        _rows = (len(cats) + 2) // 3
        for _r in range(_rows):
            self.cat_grid.setRowStretch(_r, 0)
        self.cat_grid.setRowStretch(_rows, 1)
        # QSS 改字号后不会刷新字体度量缓存，布局需两轮才稳定 → 双次校正
        QTimer.singleShot(0, lambda: fit_labels(self.cat_holder))
        QTimer.singleShot(120, lambda: fit_labels(self.cat_holder))
        QTimer.singleShot(0, self._reset_scroll)
        QTimer.singleShot(150, self._reset_scroll)

    def open_category(self, cat):
        self.current_cat = cat
        self._reset_scroll()
        self.lb_crumb.setText("%s%s  /  %s" % (CAT_ICON.get(cat, ""), CAT_NAME.get(cat, cat),
                                               "具体设置"))
        self.crumb_w.setVisible(True)
        self.bar2.setVisible(True)
        self.cat_scroll.setVisible(False)
        self.item_scroll.setVisible(True)
        # 进入大类后收起说明 / 分区标题 / 其它卡片，把屏幕让给规则明细
        for _w in getattr(self, "_root_only", []):
            _w.setVisible(False)
        self.build_items()

    def go_root(self):
        self.save_state()
        self.build_root()

    # ---------- 小类明细 ----------
    def build_items(self):
        while self.hl.count():
            it = self.hl.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        cat = self.current_cat
        lst = [r for r in self.rules if r["category"] == cat]

        if not lst:
            self.hl.addWidget(notice("该分类下暂无优化项。"))
            self.hl.addStretch(1)
            return

        sel_lst = [r for r in lst if not r.get("readonly")]
        _eff = self._effective_checked()
        cnt = QLabel("已勾选 %d / %d" % (len([r for r in sel_lst if _eff.get(r["id"])]), len(sel_lst)))
        cnt.setObjectName("Pill")
        f, v = card(CAT_NAME.get(cat, cat), cnt)
        for r in lst:
            row = QWidget()
            rl = QHBoxLayout(row); rl.setContentsMargins(0, 4, 0, 4); rl.setSpacing(10)
            cb = QCheckBox()
            cb.setChecked(bool(_eff.get(r["id"])))
            cb.toggled.connect(lambda chk, rid=r["id"]: self.toggle(rid, chk))
            # readonly 提示规则：**不出现复选框**（禁选 + tooltip 写清为什么不能点）
            if r.get("readonly"):
                cb.setEnabled(False)
                cb.setToolTip(r.get("hint") or "这条只做说明，不写任何系统设置")
                cb.setVisible(False)
            rl.addWidget(cb)
            col = QVBoxLayout(); col.setSpacing(2)
            t = QLabel(r["name"])
            t.setWordWrap(True)
            _warn_c = T.get_color("WARN", self.win.dark)
            _ok_c = T.get_color("OK", self.win.dark)
            _err_c = T.get_color("ERR", self.win.dark)
            if r.get("risk") == "policy":
                t.setText('<span style="color:%s;font-weight:600">%s</span>　'
                          '<span style="color:%s">【策略】</span>' % (_warn_c, r["name"], _warn_c))
            if r.get("danger"):
                t.setText(t.text() + '　<span style="color:%s;font-weight:600">【谨慎】</span>'
                          % _err_c)
            if r.get("readonly"):
                t.setText(t.text() + '　<span style="color:%s">【提示】</span>' % _ok_c)
            if r.get("protected"):
                # Windows 11 对少数注册表值有系统级保护（如任务栏 TaskbarDa /
                # SearchboxTaskbarMode）：写了也会被拒（WinError 5），不是权限不够；
                # 先标出来，免得用户点完一脸问号。
                t.setText(t.text() + '　<span style="color:%s">【受保护】</span>' % _warn_c)
                cb.setToolTip("Windows 11 对该注册表值有系统保护：写入可能被拒绝（WinError 5），"
                              "即使管理员也一样；这不是权限不够")
            if r.get("state") is True:
                # state=True 只代表「注册表值已等于目标值」，不等于已生效
                # （很多项需重启/注销，别写成「已生效」让用户以为立刻起作用）
                t.setText(t.text() + '　<span style="color:%s">已配置</span>' % _ok_c)
            if r.get("reboot"):
                t.setText(t.text() + '　<span style="color:%s">需重启</span>' % _warn_c)
            d = QLabel(r["desc"]); d.setObjectName("Muted3"); d.setWordWrap(True)
            col.addWidget(t); col.addWidget(d)
            rl.addLayout(col, 1)
            v.addWidget(row)
        self.hl.addWidget(f)
        # 游戏分类：追加「全屏优化（仅选定 exe）」动态卡片
        if cat == "gaming":
            self.hl.addWidget(self._fullscreen_card())
        self.hl.addStretch(1)

    # ---------- 游戏分类：全屏优化（仅选定 exe） ----------
    _FSX_KEY = "HKCU\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\AppCompatFlags\\Layers"
    _FSX_SUB = "SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\AppCompatFlags\\Layers"
    _FSX_FLAG = "~ DISABLEDXMAXIMIZEDWINDOWEDMODE"

    def _fsx_entries(self):
        """读 Layers 下带 DISABLEDXMAXIMIZEDWINDOWEDMODE 的值（= 我们关过全屏优化的 exe）。"""
        try:
            vals = S._reg_values("HKCU", self._FSX_SUB) or []
        except Exception:
            return []
        out = []
        for name, _typ, data in vals:
            if isinstance(data, str) and "DISABLEDXMAXIMIZEDWINDOWEDMODE" in data:
                out.append((name, data))
        return out

    def _fullscreen_card(self):
        r"""「全屏优化（仅选定 exe）」卡片：值级写入 AppCompatFlags\Layers。

        只动用户选中的那一个 exe（值名 = exe 绝对路径），**不做全局关闭**；
        每次写入前用 `_reg_backup_values` 导一份该 exe 的值级 .reg（删值不删键，
        本来就是为这个场景设计的），写入后回读复核，再进撤销中心。
        """
        f, v = card("全屏优化（仅选定 exe）")
        v.addWidget(notice(
            "只对你指定的 exe 关闭全屏优化；可逐个移除、可撤销。", "info"))
        self._fsx_list_box = QVBoxLayout()
        self._fsx_list_box.setSpacing(4)
        v.addLayout(self._fsx_list_box)
        row = QHBoxLayout()
        row.addWidget(btn("添加 exe…", "Primary", on_click=self._fsx_add))
        row.addStretch(1)
        v.addLayout(row)
        self._fsx_refresh()
        return f

    def _fsx_refresh(self):
        """重画已处理的 exe 列表（空则给一行说明）。"""
        box = getattr(self, "_fsx_list_box", None)
        if box is None:
            return
        while box.count():
            it = box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        entries = self._fsx_entries()
        if not entries:
            lb = QLabel("还没有为任何 exe 关闭全屏优化。")
            lb.setObjectName("Muted3")
            box.addWidget(lb)
            return
        for path, _flag in entries:
            r = QWidget()
            rl = QHBoxLayout(r)
            rl.setContentsMargins(0, 2, 0, 2)
            rl.setSpacing(8)
            nm = QLabel(os.path.basename(path))
            nm.setToolTip(path)
            rl.addWidget(nm, 1)
            rl.addWidget(btn("移除", on_click=lambda _c=False, p=path: self._fsx_remove(p)))
            box.addWidget(r)

    def _fsx_add(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        path, _f = QFileDialog.getOpenFileName(self, "选择要关闭全屏优化的程序",
                                               "", "程序 (*.exe)")
        if not path:
            return
        path = os.path.abspath(path)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        # 写前值级备份（只备这一个 exe；备份失败就不写）
        try:
            bk = S._reg_backup_values("HKCU", self._FSX_SUB, stamp, [path])
        except Exception:
            bk = ""
        if not bk:
            return warn(self, "写前备份失败，未做任何修改",
                        "无法为该 exe 导出 .reg 备份，取消写入。")
        try:
            S.reg_write(self._FSX_KEY, path, "REG_SZ", self._FSX_FLAG)
        except Exception as e:
            return warn(self, "写入失败", str(e))
        # 回读复核：写了但系统没接受 = 没生效
        ex, _t, got = S.reg_read(self._FSX_KEY, path)
        if not ex or "DISABLEDXMAXIMIZEDWINDOWEDMODE" not in str(got):
            return warn(self, "写入未生效", "回读的值里没有该标记，已回滚。")
        try:
            S.history_record(
                "optimize", "全屏优化 · %s" % os.path.basename(path), "系统优化",
                "为单个 exe 关闭全屏优化",
                [{"label": "关闭「%s」的全屏优化" % os.path.basename(path),
                  "undo": {"type": "reg_file", "path": bk}}], ok=1, failed=0)
        except Exception:
            pass        # 刻意静默：记账失败不能拦住功能
        self._fsx_refresh()
        info(self, "已关闭全屏优化", "%s\n\n撤销中心里可还原。" % os.path.basename(path))

    def _fsx_remove(self, path):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        try:
            S.reg_delete(self._FSX_KEY, path)
        except Exception as e:
            return warn(self, "移除失败", str(e))
        ex, _t, _d = S.reg_read(self._FSX_KEY, path)
        if ex:
            return warn(self, "移除未生效", "回读仍能读到该值，请重试。")
        self._fsx_refresh()
        info(self, "已恢复全屏优化", os.path.basename(path))

    def _update_safe_hint(self):
        """底部一行提示（大类视图）：怎么生效 + 策略项会写组策略。"""
        lb = getattr(self, "lb_safe_hint", None)
        if lb is None:
            return
        if self.current_cat:
            lb.setText("")
            return
        pol = len([r for r in self.rules if r.get("risk") == "policy"])
        if pol:
            lb.setText("勾选后点「应用所选」才生效；【策略】项写组策略，"
                       "Windows 提示“由你的组织管理”属正常（共 %d 项）" % pol)
        else:
            lb.setText("勾选后点「应用所选」才生效")

    def clear_sel(self):
        # 2027-01-01：必须**显式**全置 False（含已配置项）。只清 self.sel 的话，
        # _effective_checked() 会把 state=True 的已配置项又自动打勾 ——
        # 用户点「全不选」后仍剩几十项勾着，与按钮语义矛盾（回归测试抓出）。
        self.sel = {r["id"]: False for r in self.rules if not r.get("readonly")}
        if self.current_cat:
            self.build_items()
        else:
            self.build_root()

    def select_all_cat(self):
        """全选当前分类的优化项。

        注意：只是把勾选框填上，**不会写入任何系统设置** —— 仍需用户再点
        「应用所选」并确认才会生效（安全铁律：软件绝不自动改设置）。
        """
        if not self.current_cat:
            return
        for r in self.rules:
            if r["category"] == self.current_cat and not r.get("readonly"):
                self.sel[r["id"]] = True
        self.build_items()
        self.save_state()

    def toggle(self, rid, chk):
        self.sel[rid] = chk
        self.save_state()

    def _effective_checked(self):
        """有效勾选集合：显式勾过按显式，没勾过的「已配置（state=True）」默认打勾。

        2026-12-31 用户要求：显示「已配置」的项直接把勾打上，让人一眼看出
        这东西已经开了。readonly 提示项不参与（没有 optimize，勾了 apply 会报 0 项）。
        """
        eff = {}
        for r in self.rules:
            if r.get("readonly"):
                continue
            if r["id"] in self.sel:
                eff[r["id"]] = bool(self.sel[r["id"]])
            else:
                eff[r["id"]] = (r.get("state") is True)
        return eff

    def _ids(self):
        # readonly 提示规则**不参与应用**：它们没有 optimize，勾了 apply 会报「成功 0 项」。
        return [k for k, v in self._effective_checked().items() if v]

    def verify_applied(self):
        """验证：重新读回勾选项的实时注册表值，列出「没生效」的项。

        解决「新增了很多设置选项，不可能一个个手测」—— 点一下就知道：
        勾了 N 项，当前真正生效 M 项，没生效 K 项（含原因：需重启 / 值被改回）。
        """
        self.win.busy("正在验证生效状态…")

        def work():
            # 验证必须读**当前真实状态**，不能走 run_cached 的会话缓存
            return S.load_rules_with_state()

        def done(rules):
            self.win.idle()
            rules = rules or []
            self.rules = rules          # 顺便刷新页面各分类的「已配置 N」
            self.build_root()
            _eff_v = self._effective_checked()
            picked = [r for r in rules if _eff_v.get(r["id"])]
            if not picked:
                return info(self, "还没勾选任何项", "先在优化页勾选要验证的设置项。")
            not_effective = [r for r in picked if r.get("state") is not True]
            if not not_effective:
                return info(self, "全部生效",
                            "勾选的 %d 项当前都已生效（注册表值与优化目标一致）。" % len(picked))
            lines = ["勾选 %d 项 · 已生效 %d 项 · 未生效 %d 项：\n"
                     % (len(picked), len(picked) - len(not_effective), len(not_effective))]
            for r in not_effective[:15]:
                hint = "（需重启后生效）" if r.get("reboot") else "（值未写入或被改回）"
                lines.append("· %s %s" % (r.get("name"), hint))
            if len(not_effective) > 15:
                lines.append("· 其余 %d 项同样未生效" % (len(not_effective) - 15))
            lines.append("\n标「需重启」的项重启后生效；其余项重新勾选后点「应用所选」即可。")
            dlg = QMessageBox(self)
            dlg.setIcon(QMessageBox.Warning)
            dlg.setWindowTitle("验证生效")
            dlg.setText("有 %d 项还没生效" % len(not_effective))
            dlg.setInformativeText("\n".join(lines))
            dlg.setStandardButtons(QMessageBox.Ok)
            _center_dialog(dlg)
            dlg.exec()
            dlg.deleteLater()

        Tasks.run(self, work, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def apply_sel(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        ids = self._ids()
        if not ids:
            return info(self, "还没有勾选任何项。")
        picked = [r for r in self.rules if r["id"] in ids]
        already = [r for r in picked if r.get("state") is True]
        picked = [r for r in picked if r.get("state") is not True]
        if not picked:
            return info(self, "所选项目已全部生效",
                        "勾选的 %d 项都已经处于目标状态，无需重复应用。\n\n"
                        "想把某项改回默认，取消勾选后点「还原所选」。"
                        % len(already or ids))
        ids = [r["id"] for r in picked]
        pol = [r for r in picked if r.get("risk") == "policy"]
        dgr = [r for r in picked if r.get("danger")]
        prot = [r for r in picked if r.get("protected")]
        items = ["%s%s%s%s  —  %s" % (r["name"],
                                 "　【策略】" if r.get("risk") == "policy" else "",
                                 "　【谨慎】" if r.get("danger") else "",
                                 "　【受保护】" if r.get("protected") else "",
                                 r.get("desc", ""))
                 for r in picked]
        hint = ("建议先关闭其他正在运行的程序。应用前会自动创建系统还原点（24 小时内"
                "只建一个，重复应用沿用当天那个，不重复刷点），同时记录改动前的原值，"
                "可用「撤销上次优化」回退。")
        if prot:
            hint = ("⚠️ 含 %d 项【受保护】项：Windows 11 对这些注册表值有系统级保护，"
                    "写入可能被拒绝（WinError 5，不是权限问题）。\n\n" % len(prot)) + hint
        if dgr:
            hint = ("⚠️ 你勾选的项目里含 %d 项【谨慎】项（暂停更新 / 降低安全防护 / 进程劫持式拦截等），"
                    "可能影响系统防护或后续更新，请确认你真的需要。\n\n" % len(dgr)) + hint
        _already_note = ("\n\n另有 %d 项已处于目标状态，本次不重复应用。"
                         % len(already)) if already else ""
        if not safety_confirm(
                self, self.win.dark, "确认修改系统设置",
                "即将对以下 %d 项写入注册表/系统服务。修改后可能需要重启才能生效。"
                % len(picked),
                items, risky=len(pol) + len(dgr),
                warn_text=hint + _already_note):
            return
        self.win.busy("正在准备还原点并应用优化…")

        def work():
            # 应用前自动创建系统还原点（对标成熟工具的做法）；
            # 失败**不阻断**——系统保护可能没开，仍按记录原值 + 撤销中心兜底。
            # 24 小时内已建过 → create_restore_point 直接沿用，不再新建（防刷点）。
            try:
                rp = S.create_restore_point("win系统工具箱 系统优化前自动还原点")
            except Exception as e:
                rp = {"ok": False, "msg": (str(e).strip()[:120] or "创建还原点失败")}
            res = S.snapshot_and_apply(self.rules, ids)
            return {"rp": rp, "res": res}

        Tasks.run(self, work,
                  lambda r: self._applied((r or {}).get("res") or [],
                                          rp=(r or {}).get("rp")),
                  on_fail=self._fail)

    def _fail(self, m):
        self.win.idle()
        warn(self, m)

    def _applied(self, res, rp=None):
        self.win.idle()
        bad = [x for x in res if not x["ok"]]
        rp_note = ""
        if rp is not None:
            if rp.get("ok") and rp.get("reused"):
                rp_note = ("\n\n✅ 沿用 %s 创建的还原点（#%s）：24 小时内只建一个，"
                           "本次没有重复创建。" % (rp.get("time") or "今天",
                                              rp.get("seq") or "?"))
            elif rp.get("ok"):
                rp_note = "\n\n✅ 已创建系统还原点（可整机回滚）。"
            else:
                rp_note = ("\n\n⚠️ 系统还原点未创建（%s）。本次优化已执行，"
                           "可用「撤销上次优化」逐条回退。"
                           % (rp.get("msg") or "系统保护未开启"))
        if not bad:
            # 把「需重启才生效」的项**具体列出来** —— 用户不用自己回卡片上挨个找，
            # 否则「勾了一堆、应用完看没变化」就是最常见的「效果不好」来源。
            _ids = {x.get("id") for x in res}
            _rb = [r for r in self.rules if r["id"] in _ids and r.get("reboot")]
            _rb_note = ""
            if _rb:
                _rb_note = "\n\n需重启后生效的 %d 项：\n· %s" % (
                    len(_rb), "\n· ".join(r["name"] for r in _rb[:12]))
            info(self, "已写入 %d 项（注册表 / 服务已改）。%s" % (len(res), _rb_note + rp_note))
            self.reload()
            self.win.notify_changed("startup", "cputune")
            return
        # 逐条列出失败项，避免用户只看到"失败 N 项"却不知问题出在哪
        lines = []
        for x in bad[:8]:
            lines.append("· %s：%s" % (x.get("name", x.get("id")),
                                      x.get("msg") or "未能写入系统"))
        if len(bad) > 8:
            lines.append("· 其余 %d 项同样失败" % (len(bad) - 8))
        dlg = QMessageBox(self)
        dlg.setIcon(QMessageBox.Warning)
        dlg.setWindowTitle("部分设置未能生效")
        dlg.setText("成功 %d 项，失败 %d 项。" % (len(res) - len(bad), len(bad)))
        dlg.setInformativeText("失败明细：\n" + "\n".join(lines) + rp_note)
        dlg.setStandardButtons(QMessageBox.Ok)
        _center_dialog(dlg)
        dlg.exec()
        dlg.deleteLater()      # 不留在控件树里（重抛光整棵树会扫到隐藏对话框）
        self.reload()
        self.win.notify_changed("startup", "cputune")

    def restore_sel(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        ids = self._ids()
        if not ids:
            return info(self, "还没有勾选任何项。")
        picked = [r for r in self.rules if r["id"] in ids]
        picked = [r for r in picked if r.get("state") is True]
        if not picked:
            return info(self, "没有可还原的项目",
                        "选中的项当前都不是「已配置」状态，无需还原为默认值。")
        ids = [r["id"] for r in picked]
        items = ["%s  —  恢复为 Windows 默认值" % r["name"] for r in picked]
        if not safety_confirm(
                self, self.win.dark, "确认还原为默认值",
                "即将把以下 %d 项恢复为 Windows 默认设置（删除相关注册表值/恢复服务）。"
                % len(picked),
                items,
                warn_text="还原会移除这些优化项写入的值，系统行为将回到未优化状态。"):
            return
        self.win.busy("正在还原…")
        Tasks.run(self, lambda: S.restore_rules(self.rules, ids), self._applied, on_fail=self._fail)

    def undo(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "撤销上次优化", "按操作记录把注册表值恢复到优化之前的状态。"):
            return

        def do():
            j = S.journal_load()
            if not j:
                raise RuntimeError("没有可撤销的记录")
            entry = j.pop(0)
            S.journal_save(j)
            n = 0
            for it in entry["items"]:
                try:
                    if it["existed"]:
                        S.reg_write(it["key"], it["value"], it["type"], it["data"])
                    else:
                        S.reg_delete(it["key"], it["value"])
                    n += 1
                except Exception:
                    pass
            return entry["time"], n
        self.win.busy("正在撤销…")
        Tasks.run(self, do, lambda r: (self.win.idle(),
                                       self.reload(),
                                       info(self, "已撤销 %s 的记录（恢复 %d 个值）" % r))[1],
                  on_fail=self._fail)
