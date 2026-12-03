# -*- coding: utf-8 -*-
"""电源管理页面。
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

class PowerPage(Page):
    """电源管理：电源计划的启用 / 删除 / 修改，以及处理器性能参数。
    """
    title = "电源管理"

    def __init__(self, win):
        super().__init__(win)
        self._plans = []
        self._pow_items = []          # 候选（本机 .pow + 已安装计划）
        self._pow_map = {}
        # 整页滚动（与「系统优化」页同款）：内容最小需求实测 929px，1080×660 的窗口
        # 只能给 ~570px —— 不滚动的话「参数调优」页底部的导入 .pow 卡永远看不到。
        _outer = QVBoxLayout(self)
        _outer.setContentsMargins(0, 0, 0, 0); _outer.setSpacing(0)
        self.page_scroll = QScrollArea()
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setFrameShape(QFrame.NoFrame)
        # 800×600 极窄屏：页签内的参数表/按钮行有最小宽，允许横向滚动兜底
        # （内容能看全，比被永久裁切好）；宽屏不会出现滚动条
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        _body = QWidget()
        page_lay = QVBoxLayout(_body)
        page_lay.setContentsMargins(16, 12, 16, 12)
        page_lay.setSpacing(8)
        self.page_scroll.setWidget(_body)
        _outer.addWidget(self.page_scroll)
        # 两栏骨架（v1.6 P3）：左主内容（沿用 root 变量名，改动最小）+ 右 316px 信息栏
        root = QVBoxLayout(); root.setSpacing(8)

        # ---- 0. 折叠说明条 + 当前生效状态条（v1.6 阶段 D）----
        # 原先 2 行大 notice 常驻；现在只留一行摘要，全文收进「详情」展开区。
        tip_row = QHBoxLayout(); tip_row.setContentsMargins(0, 0, 0, 0)
        tip_row.setSpacing(8)
        _tip_short = QLabel("电源计划决定 CPU 在性能与省电之间怎么取舍，改动会立即写入系统。")
        _tip_short.setObjectName("Muted")
        _tip_short.setWordWrap(True)
        tip_row.addWidget(_tip_short, 1)
        self.btn_tip = btn("详情 ▾", on_click=self._toggle_tip)
        self.btn_tip.setToolTip("展开完整说明（右键菜单用法 / 删除限制）")
        tip_row.addWidget(self.btn_tip)
        root.addLayout(tip_row)
        self.tip_full = notice(
            "计划列表上右键 —— 第一项「删除电源计划」、第二项「修改电源计划」（走控制面板）。"
            "当前生效的计划不能删除：想删它，先用右键「设为当前计划」切到别的计划。",
            "info")
        self.tip_full.setVisible(False)
        root.addWidget(self.tip_full)
        # 当前生效计划上脸（v1.6 对齐效果图：状态条 Frame，左边框 OK 色是识别点；
        # 文字在 _paint_plans 更新，EPP/区间摘要由 _got_states 回填）
        abar = QFrame(); abar.setObjectName("ActiveBar")
        _al = QHBoxLayout(abar); _al.setContentsMargins(14, 7, 14, 7); _al.setSpacing(10)
        _alk = QLabel("当前生效"); _alk.setObjectName("Muted3")
        self.lb_active = QLabel("读取中…"); self.lb_active.setObjectName("ActivePlan")
        self.lb_active_epp = QLabel(""); self.lb_active_epp.setObjectName("Muted3")
        _al.addWidget(_alk); _al.addWidget(self.lb_active); _al.addStretch(1)
        _al.addWidget(self.lb_active_epp)
        root.addWidget(abar)

        # ---- 页签骨架：计划管理 / 参数调优 ----
        self.tabs = QTabWidget()
        # 允许压缩：QTabWidget 的内容最小宽会随标签页里的表格/长文本变大，
        # 反过来把整页顶宽（800×600 下 software/tools/regtool 三页因此溢 92/47/22px）。
        # 设为 Ignored 后它跟着页面宽度走，内部表格自己出横向滚动条。
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.tabs.setMinimumWidth(0)
        self.tabs.setObjectName("PowTabs")   # 段落式页签 QSS（对齐效果图的 .tabs）
        _pane1 = QWidget(); _p1 = QVBoxLayout(_pane1)
        _p1.setContentsMargins(4, 8, 4, 4); _p1.setSpacing(8)
        _pane2 = QWidget(); _p2 = QVBoxLayout(_pane2)
        _p2.setContentsMargins(4, 8, 4, 4); _p2.setSpacing(8)
        self._p1, self._p2 = _p1, _p2

        # ---- 1. 内置模板一键启用（说明进 tooltip，三卡等高）----
        row_t = QHBoxLayout(); row_t.setSpacing(8)
        for kind, tip in (("high", "Windows 内置模板，适合游戏与多数生产力场景。"),
                          ("ultimate", "从 Windows 官方模板复制后启用（默认隐藏）。"),
                          ("saver", "压低功耗与发热，笔记本在外时用。")):
            label = (S.POWER_TEMPLATES.get(kind) or ("", ""))[0] or kind
            f, v = card(label, right=btn("启用", "Primary",
                                        on_click=lambda _=False, k=kind: self.use_template(k)))
            f.setToolTip(tip)      # 说明进 tooltip：卡内不再嵌 notice，三卡等高
            row_t.addWidget(f, 1)
        self._p1.addLayout(row_t)

        # ---- 2. 计划列表（右键：删除 / 修改）----
        # ⚠️ 删除原先**只在右键菜单**里 —— 界面上找不到，就被当成"只能添加不能删除"。
        # 这里给一个显式入口（复用 delete_plan 的全部检查与二次确认）。
        _hdr2 = QWidget(); _h2 = QHBoxLayout(_hdr2)
        _h2.setContentsMargins(0, 0, 0, 0); _h2.setSpacing(6)
        _h2.addWidget(btn("刷新", on_click=self.reload))
        _h2.addWidget(btn("删除所选", "Danger", on_click=self.delete_selected_plan))
        f2, v2 = card("电源计划列表", right=_hdr2)
        self.plan_table = make_table(["计划名称", "状态", "计划 GUID"], sortable=True)
        # 窄屏（800×600）可压缩：表格默认按列宽撑出最小宽，会把整页顶出横向溢出。
        # Ignored 让布局忽略 sizeHint，宽屏仍按 stretch 分到同等空间（观感不变）。
        self.plan_table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.plan_table.setMinimumWidth(0)
        self.plan_table.horizontalHeader().setMinimumSectionSize(int(46 * (getattr(win, "scale", 1.0) or 1.0)))
        # ⚠️ 当前生效的 GUID 可能是"系统隐藏计划"（如 Windows 高性能 8c5e7fda 被
        # 厂商隐藏 / 或厂商用 overlay 管理）—— 它不在 -list 里，表格里就没有任何
        # 一行标"当前生效"，用户会误以为"软件偷偷把计划切走了"。必须明说。
        self.lb_hidden_act = QLabel("")
        self.lb_hidden_act.setObjectName("NoticeWarn")
        self.lb_hidden_act.setWordWrap(True)
        self.lb_hidden_act.setVisible(False)
        v2.addWidget(self.lb_hidden_act)
        # v1.6 阶段 D：去掉固定高度 —— 表格弹性吃满页签剩余高度（满版填充）
        self.plan_table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.plan_table.setMinimumHeight(150)
        attach_row_menu(self.plan_table, self._plan_menu, standalone=True)
        # 点某一行 → 右栏「选中计划当前值」切到该计划（下拉同步，左右一致）
        self.plan_table.itemSelectionChanged.connect(self._on_plan_row_pick)
        v2.addWidget(self.plan_table)
        # 「计划被外部改动」提示：默认隐藏，只有真发生了才显示
        self.lb_drift = QLabel("")
        self.lb_drift.setObjectName("NoticeWarn")
        self.lb_drift.setWordWrap(True)
        self.lb_drift.setVisible(False)
        v2.addWidget(self.lb_drift)
        # 本软件自己切过计划（用来区分「用户点的」和「外部程序改的」）
        self._switched_by_us = False
        # （原「当前生效的计划不能删除」notice 已并入页顶「详情」展开区，不再重复一段）
        prow = QHBoxLayout()
        b_reset = btn("恢复默认电源计划", on_click=self.reset_defaults)
        b_reset.setToolTip("切回「平衡」计划，并把处理器参数恢复为 Windows 默认值"
                           "（只动这一个计划，不会删掉你自建的其他计划）")
        prow.addWidget(b_reset)
        prow.addStretch(1)
        v2.addLayout(prow)
        self.lb_plan_foot = QLabel(""); self.lb_plan_foot.setObjectName("Muted3")
        v2.addWidget(self.lb_plan_foot)      # rowfoot（效果图的 .rowfoot）
        self._p1.addWidget(f2, 1)

        # ---- 3. 处理器性能参数 ----
        f3, v3 = card("处理器性能参数")
        f3.setToolTip("参数作用于下面下拉里选中的计划（或计划列表点选的行）。\n"
                      "最小/最大状态是 CPU 频率的百分比区间：想一直跑满就都设 100，\n"
                      "想压温度可以设「最大 80」。EPP：0=最高性能，100=最省电。")
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("电源计划："))
        self.plan_combo = QComboBox()
        self.plan_combo.currentIndexChanged.connect(self.on_plan_selected)
        r1.addWidget(self.plan_combo, 1)
        r1.addWidget(btn("设为当前计划", "Primary", on_click=self.apply_plan))
        v3.addLayout(r1)
        self.lb_plan_state = QLabel("")
        self.lb_plan_state.setObjectName("Muted")
        self.lb_plan_state.setWordWrap(True)
        v3.addWidget(self.lb_plan_state)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel("处理器最小状态 %："))
        self.spin_min = QSpinBox(); self.spin_min.setRange(0, 100)
        r2.addWidget(self.spin_min)
        r2.addWidget(QLabel("最大状态 %："))
        self.spin_max = QSpinBox(); self.spin_max.setRange(0, 100)
        r2.addWidget(self.spin_max)
        r2.addWidget(btn("应用到该计划", "Primary", on_click=self.apply_states))
        r2.addStretch(1)
        v3.addLayout(r2)
        # 编辑实时镜像：右栏「选中计划当前值」跟着旋钮走，未应用就标注出来
        self.spin_min.valueChanged.connect(lambda _v: self._mirror_one("min"))
        self.spin_max.valueChanged.connect(lambda _v: self._mirror_one("max"))

        r3 = QHBoxLayout()
        r3.addWidget(QLabel("能效偏好 EPP（0=最高性能，100=最省电）："))
        self.slider_epp = QSlider(Qt.Horizontal)
        self.slider_epp.setRange(0, 100)
        self.lb_epp = QLabel("—"); self.lb_epp.setObjectName("Mono")
        self.slider_epp.valueChanged.connect(lambda v: self.lb_epp.setText(str(v)))
        self.slider_epp.valueChanged.connect(lambda _v: self._mirror_one("epp"))
        r3.addWidget(self.slider_epp, 1)
        r3.addWidget(self.lb_epp)
        r3.addWidget(btn("应用到该计划", "Primary", on_click=self.apply_epp))
        v3.addLayout(r3)

        # EPP 快捷档位：分段控件（v1.6 P3）—— 三段互斥，点一下直接应用；
        # 当前值命中档位时由 _got_states 点亮对应段
        p_row = QHBoxLayout(); p_row.setSpacing(8)
        p_row.addWidget(QLabel("快捷档位："))
        self.seg_epp = QButtonGroup(self); self.seg_epp.setExclusive(True)
        self.seg_btns = {}
        for _lab, _val, _tip in (("省电", 80, "偏向省电：发热与风扇噪音更低"),
                                 ("均衡", 50, "Windows 平衡计划的默认值"),
                                 ("性能", 0, "偏向性能：插电使用或打游戏时用")):
            _b = QPushButton(_lab); _b.setObjectName("SegBtn"); _b.setCheckable(True)
            _b.setCursor(Qt.PointingHandCursor)
            _b.setToolTip("EPP = %d，%s" % (_val, _tip))
            _b.clicked.connect(lambda _c=False, v=_val: self.apply_epp_preset(v))
            self.seg_epp.addButton(_b)
            self.seg_btns[_val] = _b
            p_row.addWidget(_b)
        p_row.addStretch(1)
        v3.addLayout(p_row)
        self._p2.addWidget(f3)

        # ---- 核心停泊 + AC/DC 分离（#6）----
        f_cp, v_cp = card("核心停泊与 AC/DC")
        v_cp.addWidget(notice(
            "核心停泊最小核心数 CPMINCORES：<b>100 = 完全不停泊</b>（核心常开，"
            "响应更好），<b>0 = 允许系统按负载停泊核心</b>（最省电）。\n"
            "AC / DC 两路分别对应<b>插电</b>与<b>电池</b>场景。写前自动备份原值到 "
            "<code>WinToolbox_Data\\state\\</code>，写后回读复核。", "info"))
        r_cp = QHBoxLayout()
        r_cp.addWidget(QLabel("AC（插电）"))
        self.spin_park_ac = QSpinBox()
        self.spin_park_ac.setRange(0, 100)
        self.spin_park_ac.setValue(100)
        r_cp.addWidget(self.spin_park_ac)
        r_cp.addWidget(QLabel("DC（电池）"))
        self.spin_park_dc = QSpinBox()
        self.spin_park_dc.setRange(0, 100)
        self.spin_park_dc.setValue(100)
        r_cp.addWidget(self.spin_park_dc)
        r_cp.addWidget(btn("应用", "Primary", on_click=self.apply_core_parking,
                           tip="设置核心停泊最小核心数（100=完全不停泊）"))
        r_cp.addWidget(btn("还原", on_click=self.restore_core_parking,
                           tip="还原核心停泊到修改前的值"))
        r_cp.addStretch(1)
        v_cp.addLayout(r_cp)
        self.lb_park = QLabel("读取中…"); self.lb_park.setObjectName("Muted")
        self.lb_park.setWordWrap(True)
        v_cp.addWidget(self.lb_park)
        self._p2.addWidget(f_cp)
        self._park_loaded = False

        # ---- 硬盘电源（SUB_DISK DISKIDLE）----
        f_disk, v_disk = card("硬盘电源（空闲关闭时间）")
        v_disk.addWidget(notice(
            "设置机械硬盘空闲多久后自动停转：<b>从不</b> = 不自动停转（秒开无起转延迟，"
            "台式机推荐）；SSD 无盘片停转，此项基本无感。改后立即生效，写前自动备份。", "info"))
        r_disk = QHBoxLayout()
        r_disk.addWidget(QLabel("AC（插电）"))
        self.cb_disk_ac = QComboBox()
        for _sec, _l in [(0, "从不"), (300, "5 分钟"), (600, "10 分钟"),
                         (1200, "20 分钟"), (3600, "1 小时")]:
            self.cb_disk_ac.addItem(_l, _sec)
        self.cb_disk_ac.setCurrentIndex(0)
        r_disk.addWidget(self.cb_disk_ac)
        r_disk.addWidget(QLabel("DC（电池）"))
        self.cb_disk_dc = QComboBox()
        for _sec, _l in [(0, "从不"), (300, "5 分钟"), (600, "10 分钟"),
                         (1200, "20 分钟"), (3600, "1 小时")]:
            self.cb_disk_dc.addItem(_l, _sec)
        self.cb_disk_dc.setCurrentIndex(0)
        r_disk.addWidget(self.cb_disk_dc)
        r_disk.addWidget(btn("应用", "Primary", on_click=self.apply_disk_idle,
                            tip="设置硬盘空闲多久后自动停转（0=从不）"))
        r_disk.addWidget(btn("还原", on_click=self.restore_disk_idle,
                            tip="还原硬盘空闲时间到修改前的值"))
        r_disk.addStretch(1)
        v_disk.addLayout(r_disk)
        self.lb_disk = QLabel("读取中…"); self.lb_disk.setObjectName("Muted")
        self.lb_disk.setWordWrap(True)
        v_disk.addWidget(self.lb_disk)
        self._p2.addWidget(f_disk)

        # ---- 处理器空闲（禁用 C-State）----
        f_cstate, v_cstate = card("处理器空闲（禁用 C-State）")
        v_cstate.addWidget(notice(
            "C-State 是 CPU 的空闲省电状态：核心空闲时降频/断电以省电，但唤醒有延迟。"
            "<b>禁用 C-State</b> 让核心常开待命，降低游戏/音频突发卡顿，代价是更耗电、"
            "温度更高（台式机推荐，笔记本慎用）。写前自动备份、写后回读复核、可还原。", "info"))
        r_cs = QHBoxLayout()
        r_cs.addWidget(btn("禁用 C-State", "Primary", on_click=self.apply_cpu_idle,
                           tip="禁用 CPU 空闲省电状态，降低突发卡顿（更耗电、温度更高）"))
        r_cs.addWidget(btn("还原默认", on_click=self.restore_cpu_idle,
                           tip="还原 CPU 空闲到修改前的值"))
        r_cs.addStretch(1)
        v_cstate.addLayout(r_cs)
        self.lb_cstate = QLabel("读取中…"); self.lb_cstate.setObjectName("Muted")
        self.lb_cstate.setWordWrap(True)
        v_cstate.addWidget(self.lb_cstate)
        self._p2.addWidget(f_cstate)
        self._cstate_loaded = False

        # ---- 处理器性能提升模式（Boost）----
        f_boost, v_boost = card("处理器性能提升模式（Boost）")
        v_boost.addWidget(notice(
            "控制 CPU 睿频/加速的激进程度：<b>禁用</b>=锁基础频率（最省电最凉快）、"
            "<b>启用</b>=按需睿频（默认）、<b>激进</b>=尽量维持高频（游戏/渲染，更热更耗电）、"
            "<b>高效启用/高效激进</b>=偏能效的折中。写前备份、回读复核、可还原。", "info"))
        r_bo = QHBoxLayout()
        r_bo.addWidget(QLabel("AC（插电）"))
        self.cb_boost_ac = QComboBox()
        for _v, _l in [(2, "激进"), (1, "启用"), (0, "禁用"), (3, "高效启用"), (4, "高效激进")]:
            self.cb_boost_ac.addItem(_l, _v)
        self.cb_boost_ac.setCurrentIndex(0)
        r_bo.addWidget(self.cb_boost_ac)
        r_bo.addWidget(QLabel("DC（电池）"))
        self.cb_boost_dc = QComboBox()
        for _v, _l in [(1, "启用"), (0, "禁用"), (2, "激进"), (3, "高效启用"), (4, "高效激进")]:
            self.cb_boost_dc.addItem(_l, _v)
        self.cb_boost_dc.setCurrentIndex(0)
        r_bo.addWidget(self.cb_boost_dc)
        r_bo.addWidget(btn("应用", "Primary", on_click=self.apply_cpu_boost,
                           tip="设置处理器加速模式（禁用/启用/激进/高效）"))
        r_bo.addWidget(btn("还原", on_click=self.restore_cpu_boost,
                           tip="还原加速模式到修改前的值"))
        r_bo.addStretch(1)
        v_boost.addLayout(r_bo)
        self.lb_boost = QLabel("读取中…"); self.lb_boost.setObjectName("Muted")
        self.lb_boost.setWordWrap(True)
        v_boost.addWidget(self.lb_boost)
        self._p2.addWidget(f_boost)
        self._boost_loaded = False

        # ---- 处理器空闲阈值（IDLEPROMOTE / IDLEDEMOTE）----
        f_thr, v_thr = card("处理器空闲阈值")
        v_thr.addWidget(notice(
            "空闲提升/降级阈值（0-100%）决定 CPU 进入深空闲（C-State）的难易："
            "<b>调高阈值</b>=更难进入深空闲=更快响应、更耗电（比禁用 C-State 温和的中间档）。"
            "写前备份、回读复核、可还原。", "info"))
        r_thr = QHBoxLayout()
        r_thr.addWidget(QLabel("提升阈值"))
        self.sp_thr_promote = QSpinBox()
        self.sp_thr_promote.setRange(0, 100)
        self.sp_thr_promote.setValue(60)
        r_thr.addWidget(self.sp_thr_promote)
        r_thr.addWidget(QLabel("降级阈值"))
        self.sp_thr_demote = QSpinBox()
        self.sp_thr_demote.setRange(0, 100)
        self.sp_thr_demote.setValue(40)
        r_thr.addWidget(self.sp_thr_demote)
        r_thr.addWidget(btn("应用", "Primary", on_click=self.apply_cpu_idle_threshold,
                            tip="设置 CPU 进入深空闲的难易（调高=更难进深空闲=更快响应）"))
        r_thr.addWidget(btn("还原", on_click=self.restore_cpu_idle_threshold,
                            tip="还原空闲阈值到修改前的值"))
        r_thr.addStretch(1)
        v_thr.addLayout(r_thr)
        self.lb_thr = QLabel("读取中…"); self.lb_thr.setObjectName("Muted")
        self.lb_thr.setWordWrap(True)
        v_thr.addWidget(self.lb_thr)
        self._p2.addWidget(f_thr)
        self._thr_loaded = False

        # ---- 保持唤醒（防睡眠）----
        f_wake, v_wake = card("保持唤醒（防睡眠）")
        v_wake.addWidget(notice(
            "把系统睡眠超时设为<b>从不</b>（AC/DC 都 0），下载大文件 / 渲染 / 挂机时不被睡眠打断。"
            "写前自动备份原睡眠超时、可一键还原。", "info"))
        r_wk = QHBoxLayout()
        r_wk.addWidget(btn("保持唤醒（从不睡眠）", "Primary", on_click=self.apply_sleep_timeout,
                           tip="把系统睡眠超时设为从不，下载/渲染/挂机不被睡眠打断"))
        r_wk.addWidget(btn("还原", on_click=self.restore_sleep_timeout,
                           tip="还原睡眠超时到修改前的值"))
        r_wk.addStretch(1)
        v_wake.addLayout(r_wk)
        self.lb_wake = QLabel("读取中…"); self.lb_wake.setObjectName("Muted")
        self.lb_wake.setWordWrap(True)
        v_wake.addWidget(self.lb_wake)
        self._p2.addWidget(f_wake)
        self._wake_loaded = False

        # ---- 4. 导入 .pow 电源计划 ----
        self.btn_pow_scan = btn("重新扫描", on_click=lambda: self.scan_pow())
        f4, v4 = card("导入 .pow 电源计划", right=self.btn_pow_scan)
        _l4 = QLabel("自动扫描本机文件；导入由 Windows 完成，之后会回读计划列表验证是否真的成功。")
        _l4.setObjectName("Muted3"); _l4.setWordWrap(True)
        v4.addWidget(_l4)
        self.pow_table = make_table(["本机文件 / 计划", "来源"], sortable=False, wrap=False)
        _sq = getattr(win, "scale", 1.0) or 1.0
        for _t in (self.pow_table,):
            _t.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
            _t.setMinimumWidth(0)
            _t.horizontalHeader().setMinimumSectionSize(int(46 * _sq))
        self.pow_table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.pow_table.setMinimumHeight(120)
        v4.addWidget(self.pow_table)
        self.lb_pow = QLabel("尚未扫描。")
        self.lb_pow.setObjectName("Muted")
        self.lb_pow.setWordWrap(True)
        v4.addWidget(self.lb_pow)
        r4 = QHBoxLayout()
        r4.addWidget(btn("选择其他文件", on_click=self.pick_pow))
        r4.addStretch(1)
        r4.addWidget(btn("导入并启用", "Primary", on_click=self.import_pow))
        v4.addLayout(r4)
        self.lb_pow_foot = QLabel(""); self.lb_pow_foot.setObjectName("Muted3")
        v4.addWidget(self.lb_pow_foot)       # rowfoot（效果图的 .rowfoot）
        self._p1.addWidget(f4, 1)

        # ---- 5.5 定时关机（D2）：倒计时 / 指定时刻 / 进程退出后 + 关机/重启/睡眠 ----
        f6, v6 = card("定时关机")
        r6 = QHBoxLayout(); r6.setSpacing(6)
        r6.addWidget(QLabel("模式"))
        self.cb_sched_mode = QComboBox()
        self.cb_sched_mode.addItem("倒计时", "countdown")
        self.cb_sched_mode.addItem("指定时刻", "clock")
        # P1：绑定一个运行中的进程，它退出后再执行所选动作（只读轮询，不注入）
        self.cb_sched_mode.addItem("进程退出后", "proc")
        r6.addWidget(self.cb_sched_mode)
        # 倒计时：小时 + 分钟（单位写清楚，别让用户猜数字是啥）
        self._sched_countdown_row = QWidget()
        rc = QHBoxLayout(self._sched_countdown_row)
        rc.setContentsMargins(0, 0, 0, 0); rc.setSpacing(4)
        self.sp_sched_h = QSpinBox()
        self.sp_sched_h.setRange(0, 23)
        self.sp_sched_h.setValue(1)
        self.sp_sched_h.setMaximumWidth(56)
        rc.addWidget(self.sp_sched_h)
        rc.addWidget(QLabel("小时"))
        self.sp_sched_m = QSpinBox()
        self.sp_sched_m.setRange(0, 59)
        self.sp_sched_m.setValue(0)
        self.sp_sched_m.setMaximumWidth(56)
        rc.addWidget(self.sp_sched_m)
        rc.addWidget(QLabel("分钟"))
        r6.addWidget(self._sched_countdown_row)
        # 指定时刻：HH:MM（具体几点执行）
        self._sched_clock_row = QWidget()
        rck = QHBoxLayout(self._sched_clock_row)
        rck.setContentsMargins(0, 0, 0, 0); rck.setSpacing(4)
        self.ed_sched_clock = QLineEdit("23:30")
        self.ed_sched_clock.setMaximumWidth(64)
        self.ed_sched_clock.setPlaceholderText("如 23:30")
        rck.addWidget(self.ed_sched_clock)
        rck.addWidget(QLabel("（时:分）"))
        r6.addWidget(self._sched_clock_row)
        r6.addWidget(QLabel("动作"))
        self.cb_sched_action = QComboBox()
        self.cb_sched_action.addItem("关机", "shutdown")
        self.cb_sched_action.addItem("重启", "restart")
        self.cb_sched_action.addItem("睡眠", "sleep")
        r6.addWidget(self.cb_sched_action)
        r6.addWidget(btn("开始", "Primary", on_click=self._schedule_start))
        r6.addStretch(1)
        v6.addLayout(r6)
        # 「进程退出后」专用行：进程下拉 + 刷新（仅该模式可见）
        self._sched_proc_row = QWidget()
        r6p = QHBoxLayout(self._sched_proc_row)
        r6p.setContentsMargins(0, 0, 0, 0); r6p.setSpacing(6)
        r6p.addWidget(QLabel("等待进程"))
        self.cb_sched_proc = QComboBox()
        self.cb_sched_proc.setMinimumWidth(220)
        self.cb_sched_proc.setToolTip("按内存占用降序列出前 50 个进程（只读快照）。")
        r6p.addWidget(self.cb_sched_proc, 1)
        self.btn_sched_proc_refresh = btn("刷新列表", on_click=self._sched_refresh_procs)
        r6p.addWidget(self.btn_sched_proc_refresh)
        self._sched_proc_row.setVisible(False)
        v6.addWidget(self._sched_proc_row)
        self.lb_sched = QLabel("未安排。")
        self.lb_sched.setObjectName("Muted")
        self.lb_sched.setWordWrap(True)
        v6.addWidget(self.lb_sched)
        self.lb_sched_count = QLabel("")
        self.lb_sched_count.setObjectName("StatV")
        v6.addWidget(self.lb_sched_count)
        r6b = QHBoxLayout()
        self.btn_sched_cancel = btn("取消", "Danger", on_click=self._schedule_cancel)
        self.btn_sched_cancel.setEnabled(False)
        r6b.addWidget(self.btn_sched_cancel)
        r6b.addStretch(1)
        v6.addLayout(r6b)
        v6.addWidget(notice(
            "关机/重启到点才发命令（/t 0），取消 = 停止定时 + shutdown /a 兜底；"
            "<b>睡眠无系统级取消</b>，取消 = 本程序在触发前拦截（不真正调用），"
            "若已进入睡眠则无法远程唤醒。"
            "<br>「进程退出后」= 只读轮询该 PID（每 2.5 秒查一次进程快照，不注入不挂钩）；"
            "进程退出即执行所选动作。若 PID 被系统回收复用（同名进程重开也会换号），"
            "会如实提示「目标进程已退出」并停止，不自动执行。", "warn"))
        self._p1.addWidget(f6)
        self._sched_timer = QTimer(self)
        self._sched_timer.setInterval(1000)
        self._sched_timer.timeout.connect(self._schedule_tick)
        self._sched_target = None
        self._sched_action = "shutdown"
        self._sched_warned = False
        # P1 进程退出后关机
        self._sched_active = False
        self._sched_kind = "time"        # "time" = 倒计时/指定时刻；"proc" = 等进程退出
        self._sched_pid = None
        self._sched_pname = ""
        self._sched_t0 = 0.0
        self._sched_proc_busy = False
        self._sched_proc_names = {}      # pid → 映像名（下拉项只存 pid，名字另存一张表）
        self.cb_sched_mode.currentIndexChanged.connect(
            lambda *_: self._sched_mode_changed())
        self._sched_mode_changed()        # 初始按默认「倒计时」收起时刻行，只显小时+分钟
        # 进程列表实时刷新：页面可见 + 处于该模式 + 没在等待 + 下拉没展开时才刷
        self._sched_proc_timer = QTimer(self)
        self._sched_proc_timer.setInterval(5000)
        self._sched_proc_timer.timeout.connect(self._sched_proc_autorefresh)
        self._sched_proc_timer.start()

        # ---- 5. 各计划参数对比 ----
        self.btn_cmp = btn("读取各计划参数", on_click=lambda: self.load_plan_states())
        f5, v5 = card("各计划参数对比", right=self.btn_cmp)
        _l5 = QLabel("把每个计划保存的处理器参数并排列出来。读取要逐个计划问一次系统"
                     "（每个约 0.2 秒），点按钮才开始，不影响别的功能。")
        _l5.setObjectName("Muted3"); _l5.setWordWrap(True)
        v5.addWidget(_l5)
        self.cmp_table = make_table(
            ["电源计划", "最小状态 %", "最大状态 %", "EPP", "状态"], sortable=True)
        # 5 列表格：窄屏必须可压缩，否则整页横向溢出（800×600 实测 +217px）
        self.cmp_table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.cmp_table.setMinimumWidth(0)
        self.cmp_table.horizontalHeader().setMinimumSectionSize(int(46 * (getattr(win, "scale", 1.0) or 1.0)))
        self.cmp_table.setMinimumHeight(130)
        v5.addWidget(self.cmp_table)
        self.lb_cmp = QLabel("尚未读取。")
        self.lb_cmp.setObjectName("Muted")
        self.lb_cmp.setWordWrap(True)
        v5.addWidget(self.lb_cmp)
        self._p2.addWidget(f5, 1)
        self.tabs.addTab(_pane1, "计划管理")
        self.tabs.addTab(_pane2, "参数调优")
        root.addWidget(self.tabs, 1)      # ⚠️ 必须入布局，否则页签+两张表格全成游离控件（左栏空白）

        # ---- 右栏（v1.6 P3）：电源来源 / 选中计划当前值 ----
        right_w = QWidget()
        right_w.setProperty("sidecol", True)   # 右栏 kv 虚线分隔（对齐效果图）
        rv_r = QVBoxLayout(right_w)
        rv_r.setContentsMargins(0, 0, 0, 0); rv_r.setSpacing(12)
        # 弹性宽度：小屏压到 208，大屏保持 316
        _sc = getattr(self.win, "scale", 1.0) or 1.0
        # 固定宽度：Preferred 策略下右栏会在 208~316 之间随内容伸缩，左栏只能
        # 反向跟着变 —— 秒级刷新时格子会持续微移（概览页踩过的同一个坑）。
        right_w.setFixedWidth(int(240 * _sc))

        src_card, srcv = card("电源来源")
        srcv.setContentsMargins(16, 8, 16, 8); srcv.setSpacing(5)
        self.lb_psrc = QLabel("—"); self.lb_psrc.setObjectName("KVVal")
        self.lb_psrc.setWordWrap(True)
        srcv.addWidget(self.lb_psrc)
        self.lb_scr = QLabel("—"); self.lb_scr.setObjectName("KVKey")
        self.lb_scr.setWordWrap(True)
        srcv.addWidget(self.lb_scr)
        src_card.setToolTip("接电/电池是硬件状态，不随计划参数变。\n"
                            "熄屏超时跟随当前生效的计划，切换计划后会自动重读。")
        rv_r.addWidget(src_card)

        # 电池健康（1.6 / R07）：复用 services.inspect.battery_info 的解析结果。
        # 只读展示设计容量 / 满充容量 / 损耗% / 循环次数；无电池（台式机）如实显示
        # 「本机无电池」，读失败如实报错，绝不编数据。损耗历史（services.inspect
        # .battery_history，读成功才采样）用 Sparkline 画折线看趋势。
        batt_card, battv = card("电池健康")
        battv.setContentsMargins(16, 8, 16, 8); battv.setSpacing(4)
        self.lb_batt = QLabel("尚未读取"); self.lb_batt.setObjectName("KVVal")
        self.lb_batt.setWordWrap(True)
        battv.addWidget(self.lb_batt)
        # 损耗% 变化通常很小（几年才几 %），折线若按 0~100 铺满就会永远贴底
        # 看起来像一条没起伏的线 —— 用 zero_base=False 让纵轴按历史区间自适应。
        self.batt_spark = Sparkline(batt_card, dark=win.dark, accent="ACCENT_DISK",
                                    height=34, points=60, zero_base=False)
        self.batt_spark.setMinimumHeight(30)
        self.batt_spark.hide()          # 无历史时先隐藏，避免画一条疑似趋势的假线
        battv.addWidget(self.batt_spark)
        self.lb_batt_trend = QLabel(""); self.lb_batt_trend.setObjectName("Muted")
        self.lb_batt_trend.setWordWrap(True)
        battv.addWidget(self.lb_batt_trend)
        batt_card.setToolTip("设计容量 / 满充容量 / 损耗 % / 循环次数，来自 "
                             "powercfg /batteryreport（只读，不改系统）。\n"
                             "台式机（无电池）会显示「本机无电池」；读不到就如实说明。\n"
                             "损耗趋势记录每次读取的损耗 %（首次采样后开始累计）。")
        rv_r.addWidget(batt_card)

        cur_card, curv = card("选中计划当前值")
        curv.setContentsMargins(16, 8, 16, 8); curv.setSpacing(3)
        cur_card.setToolTip("显示下面下拉里（或计划列表点选的）那个计划的参数。\n"
                            "拖滑块/改数字时这里实时显示「未应用」的值，点应用后恢复系统真实值。")
        self.lb_cur_vals = {}
        for _k, _lab in (("plan", "计划"), ("min", "最小状态"),
                         ("max", "最大状态"), ("epp", "EPP")):
            _kl = QLabel(_lab); _kl.setObjectName("KVKey")
            _vl = QLabel("—"); _vl.setObjectName("KVVal"); _vl.setWordWrap(True)
            curv.addWidget(_kl); curv.addWidget(_vl)
            self.lb_cur_vals[_k] = _vl
        curv.addStretch(1)
        rv_r.addWidget(cur_card, 1)

        # ⚠️ 两栏用 QGridLayout 而不是 QHBoxLayout：窄窗口（760）下并排的最小宽是
        # 「左栏 649 + 间距 12 + 右栏 208 = 869」> 视口 684，整页会冒出横向滚动条
        # （用户得左右拖才能看到右栏）。网格布局可以在窄屏把右栏挪到下一行堆叠。
        cols = QGridLayout()
        cols.setSpacing(12)
        self._power_grid = cols
        self._power_right = right_w
        self._power_stacked = None          # None=未判定，_relayout_power 维护
        cols.addLayout(root, 0, 0, 1, 1)
        cols.addWidget(right_w, 0, 1, 1, 1, Qt.AlignTop)
        cols.setColumnStretch(0, 1)
        page_lay.addLayout(cols)

    def _relayout_power(self):
        """窄屏把右栏从「并排」改成「堆叠」，避免整页横向滚动条。
        和侧栏后 760 的窗口只有 ~684 可用 —— 并排放不下，必须堆叠。

        """
        if not hasattr(self, "_power_grid"):
            return
        narrow = self.width() < 820
        if narrow == self._power_stacked:
            return
        self._power_stacked = narrow
        g = self._power_grid
        r = self._power_right
        g.addWidget(r, 1 if narrow else 0, 0 if narrow else 1, 1, 1, Qt.AlignTop)
        g.setColumnStretch(1, 0 if narrow else 1)
        r.setMaximumWidth(16777215 if narrow else int(316 * (getattr(self.win, "scale", 1.0) or 1.0)))
        r.setMinimumWidth(0 if narrow else int(208 * (getattr(self.win, "scale", 1.0) or 1.0)))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout_power()

    # ---------- 生命周期 ----------
    def _toggle_tip(self):
        """折叠说明条：一行摘要 ↔ 全文展开（v1.6 阶段 D）。"""
        vis = not self.tip_full.isVisible()
        self.tip_full.setVisible(vis)
        self.btn_tip.setText("收起 ▴" if vis else "详情 ▾")

    # ---------- 定时关机（D2） ----------
    _SCHED_LABEL = {"shutdown": "关机", "restart": "重启", "sleep": "睡眠"}

    def _sched_mode_changed(self):
        """按模式切换显示：倒计时→小时+分钟；指定时刻→时:分；进程退出后→进程行。"""
        mode = self.cb_sched_mode.currentData()
        proc = mode == "proc"
        row = getattr(self, "_sched_proc_row", None)
        if row is not None:
            row.setVisible(proc)
        cr = getattr(self, "_sched_countdown_row", None)
        if cr is not None:
            cr.setVisible(mode == "countdown")
        kk = getattr(self, "_sched_clock_row", None)
        if kk is not None:
            kk.setVisible(mode == "clock")
        if proc and self.cb_sched_proc.count() == 0:
            self._sched_refresh_procs()

    def _sched_refresh_procs(self):
        """读进程快照（按内存降序前 50）填充「等待进程」下拉。只读，不注入。"""
        if self._sched_proc_busy:
            return
        self._sched_proc_busy = True
        keep = self.cb_sched_proc.currentData()

        def got(lst):
            self._sched_proc_busy = False
            self._sched_fill_procs(lst or [], keep)

        def fail(*_a):
            self._sched_proc_busy = False

        # procs_fast 已按内存降序排好，limit=50 即「占用最高的 50 个」
        Tasks.run(self, lambda: S.procs_fast(50), got, on_fail=fail)

    def _sched_fill_procs(self, lst, keep=None):
        """填下拉：项文本给用户看，itemData 只存 pid（名字另存字典，避免类型漂移）。"""
        names = {}
        cur = keep if isinstance(keep, int) else None
        self.cb_sched_proc.blockSignals(True)
        self.cb_sched_proc.clear()
        for p in lst[:50]:
            pid = p.get("pid")
            if pid is None:
                continue
            try:
                pid = int(pid)
            except (TypeError, ValueError):
                continue
            names[pid] = p.get("name") or "PID %d" % pid
            self.cb_sched_proc.addItem(
                "%s  (PID %d · %s)" % (names[pid], pid, fmt_bytes(p.get("mem") or 0)),
                pid)
        self._sched_proc_names = names
        idx = self.cb_sched_proc.findData(cur) if cur is not None else -1
        self.cb_sched_proc.setCurrentIndex(idx if idx >= 0 else 0)
        self.cb_sched_proc.blockSignals(False)

    def _sched_proc_autorefresh(self):
        """每 5 秒按需刷新进程下拉（进程可能先于选择就退出）。

        条件是「页面可见 + 处于该模式 + 没有正在等待 + 下拉没展开」——
        下拉展开着刷新会把用户正在点的项抽走。
        """
        if not page_active(self):
            return
        if self.cb_sched_mode.currentData() != "proc" or self._sched_active:
            return
        try:
            if self.cb_sched_proc.view().isVisible():
                return
        except (AttributeError, RuntimeError):
            return
        self._sched_refresh_procs()

    def _schedule_start(self):
        if self._sched_active:
            return info(self, "已有一个定时任务，请先取消。")
        mode = self.cb_sched_mode.currentData()
        action = self.cb_sched_action.currentData()
        if mode == "proc":
            return self._schedule_start_proc(action)
        now = time.time()
        if mode == "countdown":
            hours = self.sp_sched_h.value()
            mins = self.sp_sched_m.value()
            minutes = hours * 60 + mins
            if minutes <= 0:
                return info(self, "倒计时需至少 1 分钟。")
            target = time.monotonic() + minutes * 60
            when = time.strftime("%H:%M", time.localtime(now + minutes * 60))
        else:
            m = re.match(r"^(\d{1,2}):(\d{2})$", self.ed_sched_clock.text().strip())
            if not m:
                return info(self, "请按 HH:MM 输入指定时刻（如 23:30）。")
            hh, mm = int(m.group(1)), int(m.group(2))
            if not (0 <= hh <= 23 and 0 <= mm <= 59):
                return info(self, "时刻非法（时 0~23、分 0~59）。")
            lt = time.localtime()
            target_epoch = time.mktime(
                (lt.tm_year, lt.tm_mon, lt.tm_mday, hh, mm, 0, 0, 0, -1))
            if target_epoch <= now:
                target_epoch += 86400
            target = time.monotonic() + (target_epoch - now)
            when = "%02d:%02d" % (hh, mm)
        if target - time.monotonic() <= 0:
            return info(self, "目标时刻已过，请重新设置。")
        self._sched_kind = "time"
        self._sched_active = True
        self._sched_target = target
        self._sched_action = action
        self._sched_warned = False
        self.btn_sched_cancel.setEnabled(True)
        self.lb_sched.setText("已安排于 %s %s" % (
            when, self._SCHED_LABEL.get(action, action)))
        self._sched_timer.setInterval(1000)
        self._sched_timer.start()
        self._schedule_tick()

    def _schedule_start_proc(self, action):
        """P1：绑定一个运行中的进程，它退出后执行所选动作。"""
        pid = self.cb_sched_proc.currentData()
        if pid is None:
            return info(self, "请先选择要等待的进程。点「刷新列表」可重新读取进程列表。")
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            return info(self, "进程列表读取异常，请点「刷新列表」后重试。")
        name = self._sched_proc_names.get(pid) or "PID %d" % pid
        # 选中即已退出 / 号被复用 → 如实说，不安排
        cur = S.proc_alive_name(pid)
        if not (cur or {}).get("alive"):
            self._sched_refresh_procs()
            return info(self, "目标进程已退出",
                        "%s（PID %d）已经不在运行，未安排。进程列表已刷新，请重新选择。"
                        % (name, pid))
        cur_name = (cur or {}).get("name") or ""
        if cur_name and cur_name.lower() != name.lower():
            self._sched_refresh_procs()
            return info(self, "目标进程已退出",
                        "%s（PID %d）已退出，该 PID 现被 %s 占用（Windows 会回收 PID）。"
                        "未安排，请刷新后重新选择。" % (name, pid, cur_name))
        self._sched_kind = "proc"
        self._sched_active = True
        self._sched_target = None
        self._sched_action = action
        self._sched_pid = pid
        self._sched_pname = name
        self._sched_warned = False
        self._sched_t0 = time.monotonic()
        self.btn_sched_cancel.setEnabled(True)
        self.lb_sched.setText("正在等待 %s（PID %d）退出…退出后执行「%s」"
                              % (name, pid, self._SCHED_LABEL.get(action, action)))
        self.lb_sched_count.setText("已等待 00:00:00")
        # 进程退出靠 2.5 秒一次的只读快照轮询，不必每秒查
        self._sched_timer.setInterval(2500)
        self._sched_timer.start()
        self._schedule_tick()

    def _schedule_tick(self):
        """用「目标时刻戳 + 每秒核对」而非每 tick 减 1：模态框阻塞后不累积误差。"""
        if not self._sched_active:
            return
        if self._sched_kind == "proc":
            self._sched_proc_tick()
            return
        if self._sched_target is None:
            return
        remaining = self._sched_target - time.monotonic()
        if remaining <= 0:
            self._schedule_fire()
            return
        self.lb_sched_count.setText(self._fmt_remaining(remaining))
        if remaining <= 60 and not self._sched_warned:
            self._sched_warned = True
            self._schedule_warn()

    def _sched_proc_tick(self):
        """检测绑定的 pid：没了 → 执行动作；PID 被复用 → 如实提示并停止。"""
        if self._sched_proc_busy or self._sched_pid is None:
            return
        pid, name = self._sched_pid, self._sched_pname
        self._sched_proc_busy = True

        def got(d):
            self._sched_proc_busy = False
            if not self._sched_active or self._sched_kind != "proc":
                return                      # 期间被取消，结果丢弃
            d = d or {}
            if not d.get("alive"):
                self._sched_proc_gone("%s（PID %d）已退出" % (name, pid),
                                     fire=True)
                return
            cur_name = d.get("name") or ""
            if cur_name and name and cur_name.lower() != name.lower():
                # PID 回收复用：原进程已退出，但同号已被别的进程占用 → 不自动执行
                self._sched_proc_gone(
                    "目标进程已退出：PID %d 现被 %s 占用（Windows 会回收 PID）。"
                    "为免误关机，未执行「%s」"
                    % (pid, cur_name, self._SCHED_LABEL.get(self._sched_action, "动作")),
                    fire=False)
                return
            self.lb_sched_count.setText(
                "已等待 %s" % self._fmt_remaining(time.monotonic() - self._sched_t0))

        def fail(*_a):
            self._sched_proc_busy = False
            if self._sched_active and self._sched_kind == "proc":
                self.lb_sched_count.setText("进程状态读取失败，继续等待…")

        Tasks.run(self, lambda: S.proc_alive_name(pid), got, on_fail=fail)

    def _sched_proc_gone(self, msg, fire):
        """等待结束的收尾：fire=True 执行动作，False 只提示（不做任何系统动作）。"""
        self._sched_timer.stop()
        self._sched_active = False
        self._sched_pid = None
        self._sched_pname = ""
        self.btn_sched_cancel.setEnabled(False)
        self.lb_sched_count.setText("")
        if fire:
            self.lb_sched.setText(msg + "，正在执行 %s…"
                                  % self._SCHED_LABEL.get(self._sched_action, "动作"))
            self._schedule_fire()
        else:
            self.lb_sched.setText(msg)
            warn(self, "目标进程已退出", msg)

    def _schedule_warn(self):
        act = self._SCHED_LABEL.get(self._sched_action, "执行动作")
        info(self, "即将%s" % act, "约 60 秒后将执行「%s」，点「取消」可中止。" % act)

    def _schedule_fire(self):
        self._sched_timer.stop()
        self._sched_active = False
        self._sched_target = None
        self._sched_pid = None
        self.btn_sched_cancel.setEnabled(False)
        self.lb_sched_count.setText("")
        self.lb_sched.setText("正在执行 %s…" % self._SCHED_LABEL.get(self._sched_action, "动作"))
        Tasks.run(self, lambda: S.power_action(self._sched_action),
                  lambda r: info(self, "已触发" if (r or {}).get("ok") else "执行失败",
                                 (r or {}).get("msg") or ""),
                  on_fail=lambda m: warn(self, "执行失败", m))

    def _schedule_cancel(self):
        was_proc = self._sched_kind == "proc"
        self._sched_timer.stop()
        self._sched_active = False
        self._sched_target = None
        self._sched_pid = None
        self._sched_pname = ""
        self.btn_sched_cancel.setEnabled(False)
        self.lb_sched_count.setText("")
        self.lb_sched.setText("已取消（未执行%s）。"
                              % self._SCHED_LABEL.get(self._sched_action, "动作"))
        # 关机/重启额外 shutdown /a 兜底（清理系统里可能残留的其它延迟关机）；睡眠纯程序内拦截
        # 「等进程退出」模式没发过任何系统命令，不需要兜底
        if not was_proc and self._sched_action in ("shutdown", "restart"):
            Tasks.run(self, lambda: S.power_cancel(), lambda r: None,
                      on_fail=self._schedule_cancel_noop)

    @staticmethod
    def _schedule_cancel_noop(*_a):
        """取消兜底失败无需提示（幂等操作，失败也不影响主流程）。"""
        return None

    @staticmethod
    def _fmt_remaining(sec):
        sec = max(0, int(sec))
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        return "%02d:%02d:%02d" % (h, m, s)

    def refresh(self):
        self._cmp_rows = None          # 计划可能变了，参数对比要重读
        Tasks.run_cached(self, "plans", S.cpu_plans, self._got_plans,
                         on_fail=lambda m: self.load_fail(
                             self.lb_plan_state, "电源计划列表", m))
        # 电源来源 / 熄屏超时（v1.6 P3）：会话缓存，失败可见反馈
        Tasks.run_cached(self, "psrc", self._psrc_work, self._got_psrc,
                         on_fail=lambda *_: self._psrc_unread())
        # 电池健康（1.6 / R07）：powercfg /batteryreport 要 1~3s，会话缓存
        Tasks.run_cached(self, "batt", S.inspect_battery, self._got_batt,
                         on_fail=lambda m: self._batt_unread(str(m)))
        if not self._pow_items:          # 只在首次进入时扫一次，之后用「重新扫描」
            self.scan_pow()
        if not getattr(self, "_park_loaded", False):
            self._park_loaded = True
            self._load_core_parking()
        if not getattr(self, "_disk_loaded", False):
            self._disk_loaded = True
            self._load_disk_idle()
        if not getattr(self, "_cstate_loaded", False):
            self._cstate_loaded = True
            self._load_cpu_idle()
        if not getattr(self, "_boost_loaded", False):
            self._boost_loaded = True
            self._load_cpu_boost()
        if not getattr(self, "_thr_loaded", False):
            self._thr_loaded = True
            self._load_cpu_idle_threshold()
        if not getattr(self, "_wake_loaded", False):
            self._wake_loaded = True
            self._load_sleep_timeout()

    def _batt_unread(self, msg=""):
        self.lb_batt.setText("读取失败%s"
                             % (("：" + str(msg)[:80]) if msg else ""))
        self._batt_trend_reset()

    def _batt_trend_reset(self):
        """无电池 / 读失败时清掉趋势折线与说明，不残留上一轮的内容。"""
        self.batt_spark.clear()
        self.batt_spark.hide()
        self.lb_batt_trend.setText("")

    def _fill_batt_trend(self):
        """损耗历史 → Sparkline 折线 + 一句话趋势。

        ⚠️ 第一次采样只会有一条记录，折线画不出趋势 —— 如实显示「暂无历史
        （下次读取后记录）」，别拿一条假直线冒充。损耗% 变化很小，纵轴按历史
        区间自适应（Sparkline 的 zero_base=False）。
        """
        try:
            hist = S.battery_history() or []
        except Exception:
            hist = []
        vals = []
        for h in hist:
            w = (h or {}).get("wear_pct")
            if isinstance(w, (int, float)):
                vals.append(float(w))
        self.batt_spark.clear()
        if len(vals) < 2:
            self.batt_spark.hide()
            self.lb_batt_trend.setText("损耗趋势：暂无历史（下次读取后记录）")
            return
        for v in vals:
            self.batt_spark.push(v)
        self.batt_spark.show()
        _first, _last = vals[0], vals[-1]
        _arrow = "（↑ 在涨，注意）" if _last > _first else ""
        self.lb_batt_trend.setText("损耗趋势：%.1f%% → %.1f%%（%d 次采样）%s"
                                   % (_first, _last, len(vals), _arrow))

    def _got_batt(self, b):
        """把 inspect.battery_info 的结果渲染进右栏「电池健康」卡。"""
        if not isinstance(b, dict):
            self._batt_unread("返回格式异常")
            return
        if b.get("has_battery") is False:
            self.lb_batt.setText("本机无电池（台式机 / 外接供电）")
            self._batt_trend_reset()
            return
        if b.get("has_battery") is None or not b.get("batteries"):
            self._batt_unread(b.get("error") or "未读到电池信息")
            return
        bat = b["batteries"][0]

        def _wh(mwh):
            return ("%.1f Wh" % (mwh / 1000.0)) if mwh else "—"

        wear = bat.get("wear_pct")
        lines = ["设计容量：%s" % _wh(bat.get("design_capacity")),
                 "满充容量：%s" % _wh(bat.get("full_charge_capacity")),
                 "损耗：%s" % ("%d%%" % round(wear) if wear is not None else "—"),
                 "循环次数：%s" % (bat.get("cycle_count")
                                  if bat.get("cycle_count") is not None else "—")]
        self.lb_batt.setText("\n".join(lines))
        self._fill_batt_trend()

    def _psrc_work(self):
        b = t = None
        try:
            b = S.battery_status()
        except Exception:
            pass
        try:
            t = S.screen_timeouts()
        except Exception:
            pass
        return b, t

    def _psrc_unread(self):
        """电源来源读取失败：可见反馈（不算静默失败点）。"""
        self.lb_psrc.setText("读取不到")
        self.lb_scr.setText("")

    def _got_psrc(self, r):
        b, t = r
        if b:
            if not b.get("has_battery"):
                txt = "台式机 / 无电池 · 外接供电"
            elif b.get("ac"):
                txt = "已接通电源"
                if b.get("pct") is not None:
                    txt += " · 电池 %d%%" % b["pct"]
            else:
                txt = "电池供电"
                if b.get("pct") is not None:
                    txt += " · 剩余 %d%%" % b["pct"]
            self.lb_psrc.setText(txt)
        else:
            self.lb_psrc.setText("读取不到")
        if t:
            def _mm(s):
                try:
                    s = int(s)
                except Exception:
                    return "?"
                return "从不" if s == 0 else ("%d 分钟" % max(1, s // 60))
            self.lb_scr.setText("熄屏超时：接电 %s / 电池 %s"
                                % (_mm(t.get("ac")), _mm(t.get("dc"))))
        else:
            self.lb_scr.setText("")

    def _got_plans(self, plans):
        self._plans = plans or []
        cur = self.plan_combo.currentData()
        self.plan_combo.blockSignals(True)
        self.plan_combo.clear()
        for p in self._plans:
            label = p["name"] or p["guid"]
            if p.get("active"):
                label += "（当前生效）"
            self.plan_combo.addItem(label, p["guid"])
        if cur:
            ix = self.plan_combo.findData(cur)
            self.plan_combo.setCurrentIndex(ix if ix >= 0 else 0)
        self.plan_combo.blockSignals(False)
        self._paint_plans()
        self.on_plan_selected()
        self._check_plan_drift()

    def _check_plan_drift(self):
        """比对「启动时的计划」与「现在的」—— 变了且不是本软件切的，如实说。

        ⚠️ 只提示、**不自动改回去**：切不切是用户的决定，替用户动系统状态
        是更糟的做法。用户想切回，用上面的「设为当前计划」。
        """
        cur = next((x for x in self._plans if x.get("active")), None)
        if not cur:
            self.lb_drift.setVisible(False)
            return
        now = (cur.get("guid") or "").lower()
        if self._switched_by_us:
            # 自己点的切换：把基准挪到当前，不提示
            self._switched_by_us = False
            self.win.plan_at_start = {"guid": now,
                                      "name": cur.get("name") or "", "error": ""}
            self.lb_drift.setVisible(False)
            return
        snap = getattr(self.win, "plan_at_start", None) or {}
        base = (snap.get("guid") or "").lower()
        if not base or base == now:            # 快照还没到 / 没变
            self.lb_drift.setVisible(False)
            return
        bn = snap.get("name") or base
        cn = cur.get("name") or now
        self.lb_drift.setText(
            "⚠️ 本软件启动时生效的是「%s」，现在是「%s」——<b>中间没有在本软件里"
            "点过切换</b>，说明是别的程序（厂商控制中心 / 系统自己等）改的。<br>"
            "要切回原计划：在上面选中它，点「设为当前计划」。"
            % (bn, cn))
        self.lb_drift.setVisible(True)

    def _on_plan_row_pick(self):
        """点计划列表某一行 → 右栏「选中计划当前值」切到该计划。
        """
        if getattr(self, "_paint_plans_busy", False):
            return
        g = picked_key(self.plan_table)
        if not g:
            return
        ix = self.plan_combo.findData(g)
        if ix < 0:
            return
        if ix == self.plan_combo.currentIndex():
            self.sess_invalidate("pstates:" + g)
            self.on_plan_selected()
        else:
            self.plan_combo.setCurrentIndex(ix)     # 触发 on_plan_selected

    def _paint_plans(self):
        self._paint_plans_busy = True       # 重建表格会发 selectionChanged，别被当成用户点击
        try:
            self._paint_plans_rows()
        finally:
            self._paint_plans_busy = False

    def _paint_plans_rows(self):
        rows, keys = [], []
        for p in self._plans:
            rows.append([p.get("name") or "(未命名)",
                         "当前生效" if p.get("active") else "未使用",
                         p.get("guid") or ""])
            keys.append(p.get("guid") or "")
        fill_table(self.plan_table, rows, keys=keys)
        self.plan_table.setColumnWidth(0, 260)
        self.plan_table.setColumnWidth(1, 90)
        # 隐藏计划正在生效 → 明确告诉用户（别让他以为软件动了他的计划）
        try:
            _act = (S._active_scheme() or "").lower()
        except Exception:
            _act = ""
        _vis = {(p.get("guid") or "").lower() for p in self._plans}
        if _act and _act not in _vis:
            _nm = {"8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "高性能",
                   "381b4222-f694-41f0-9685-ff5bb260df2e": "平衡",
                   "a1841308-3541-4fab-bc81-f71556f20b4a": "节能"}.get(_act, _act)
            self.lb_hidden_act.setText(
                "⚠️ 当前生效的是<b>系统隐藏计划</b>「%s」（%s）—— 它不在上面的列表里，"
                "厂商控制中心常用这种方式管理电源。要切回厂商计划：在列表里选中它，"
                "点「设为当前计划」。" % (_nm, _act))
            self.lb_hidden_act.setVisible(True)
        else:
            self.lb_hidden_act.setVisible(False)
        # 状态条：当前生效计划上脸（v1.6 阶段 D）。
        # 生效计划在可见列表里取列表名；是隐藏计划时用内置名对照表。
        _an = ""
        for p in self._plans:
            if p.get("active"):
                _an = p.get("name") or ""
                break
        if not _an and _act and _act not in _vis:
            _an = ("%s（系统隐藏计划）" %
                   {"8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "高性能",
                    "381b4222-f694-41f0-9685-ff5bb260df2e": "平衡",
                    "a1841308-3541-4fab-bc81-f71556f20b4a": "节能"}.get(_act, _act))
        self.lb_active.setText(_an or "—")
        try:
            self.lb_plan_foot.setText(
                "%d 个计划 · 数据来自 powercfg -list · 右键计划可删除 / 修改"
                % len(self._plans))
        except (AttributeError, RuntimeError):
            pass

    def _plan_by_guid(self, guid):
        for p in self._plans:
            if (p.get("guid") or "").lower() == (guid or "").lower():
                return p
        return None

    # ---------- 快捷档位 / 参数对比 / 恢复默认 ----------
    def apply_epp_preset(self, val):
        """EPP 快捷档位：先动滑块，再走和「应用」完全相同的写入路径。"""
        self.slider_epp.setValue(int(val))
        self.apply_epp()

    def load_plan_states(self, force=False):
        """读取各计划的处理器参数（耗时操作，按需触发）。"""
        if getattr(self, "_cmp_rows", None) and not force:
            return
        self.btn_cmp.setEnabled(False)
        self.lb_cmp.setText("正在逐个读取各计划的处理器参数…")
        self.win.busy("正在读取各计划参数…")
        Tasks.run(self, S.power_plans_states, self._got_plan_states,
                  on_fail=lambda m: (self.win.idle(), self.btn_cmp.setEnabled(True),
                                     self.lb_cmp.setText("读取失败：%s" % m))[-1])

    def _got_plan_states(self, rows):
        self.win.idle()
        self.btn_cmp.setEnabled(True)
        self._cmp_rows = rows or []

        def fmt(v):
            return "—" if v is None else str(v)

        data, keys, n_ok = [], [], 0
        for r in self._cmp_rows:
            if r.get("min") is not None or r.get("max") is not None:
                n_ok += 1
            data.append([r.get("name") or "(未命名)", fmt(r.get("min")), fmt(r.get("max")),
                         fmt(r.get("epp")), "当前生效" if r.get("active") else ""])
            keys.append(r.get("guid") or "")
        fill_table(self.cmp_table, data, keys=keys)
        for c, w in ((0, 240), (1, 96), (2, 96), (3, 70), (4, 88)):
            self.cmp_table.setColumnWidth(c, w)
        self.lb_cmp.setText("共 %d 个计划，其中 %d 个读到了处理器参数；"
                            "「—」表示该系统/计划未提供该项。"
                            % (len(self._cmp_rows), n_ok))

    def _load_core_parking(self):
        """读当前计划的核心停泊 CPMINCORES（AC / DC），回填到两个输入框。"""
        def got(r):
            r = r or {}
            if r.get("ok"):
                ac, dc = r.get("ac"), r.get("dc")
                if ac is not None:
                    self.spin_park_ac.setValue(int(ac))
                if dc is not None:
                    self.spin_park_dc.setValue(int(dc))
                self.lb_park.setText("当前：AC %s%% / DC %s%%（100 = 完全不停泊）"
                                     % ("—" if ac is None else str(ac),
                                        "—" if dc is None else str(dc)))
            else:
                self.lb_park.setText("读取失败：%s" % r.get("msg", ""))

        Tasks.run(self, S.core_parking_get, got,
                  on_fail=lambda m: self.load_fail(self.lb_park, "核心停泊", m))

    def apply_core_parking(self):
        """写核心停泊（AC/DC 两路）→ 写前备份 + 写后回读复核（服务端做）。"""
        ac = self.spin_park_ac.value()
        dc = self.spin_park_dc.value()
        self.win.busy("正在写入核心停泊参数…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                self.lb_park.setText("已写入：AC %s%% / DC %s%%（回读复核通过，原值已备份）"
                                     % (r.get("ac"), r.get("dc")))
                info(self, "核心停泊参数已应用")
            else:
                self.lb_park.setText("写入失败：%s" % r.get("msg", ""))
                warn(self, r.get("msg") or "写入失败")

        Tasks.run(self, lambda: S.core_parking_set(ac, dc), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_core_parking(self):
        """还原核心停泊到上次写入前的值（服务端读备份 + 回读复核）。"""
        self.win.busy("正在还原核心停泊参数…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                self.lb_park.setText("已还原：AC %s%% / DC %s%%（回读复核通过）"
                                     % (r.get("ac"), r.get("dc")))
                info(self, "核心停泊参数已还原")
            else:
                self.lb_park.setText("还原失败：%s" % r.get("msg", ""))
                warn(self, r.get("msg") or "还原失败")

        Tasks.run(self, S.core_parking_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 硬盘电源（DISKIDLE） ----------
    def _load_disk_idle(self):
        def got(r):
            r = r or {}
            if r.get("ok"):
                def _pick(v):
                    ix = -1
                    for i in range(self.cb_disk_ac.count()):
                        if self.cb_disk_ac.itemData(i) == v:
                            ix = i
                            break
                    return ix
                ac, dc = r.get("ac"), r.get("dc")
                ia = _pick(ac)
                if ia >= 0:
                    self.cb_disk_ac.setCurrentIndex(ia)
                idc = _pick(dc)
                if idc >= 0:
                    self.cb_disk_dc.setCurrentIndex(idc)
                self.lb_disk.setText("当前：AC %s / DC %s（秒，0=从不）"
                                     % ("—" if ac is None else ac,
                                        "—" if dc is None else dc))
            else:
                self.lb_disk.setText("读取失败：%s" % r.get("msg", ""))

        Tasks.run(self, S.disk_idle_get, got,
                  on_fail=lambda m: self.load_fail(self.lb_disk, "硬盘电源", m))

    def apply_disk_idle(self):
        ac = self.cb_disk_ac.currentData()
        dc = self.cb_disk_dc.currentData()
        self.win.busy("正在写入硬盘电源设置…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                self.lb_disk.setText("已写入：AC %s 秒 / DC %s 秒（回读复核通过）"
                                     % (r.get("ac"), r.get("dc")))
                info(self, "硬盘电源设置已应用")
            else:
                self.lb_disk.setText("写入失败：%s" % r.get("msg", ""))
                warn(self, r.get("msg") or "写入失败")

        Tasks.run(self, lambda: S.disk_idle_set(ac, dc), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_disk_idle(self):
        self.win.busy("正在还原硬盘电源设置…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "硬盘电源设置已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._load_disk_idle()

        Tasks.run(self, S.disk_idle_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 处理器空闲（禁用 C-State）----------
    def _load_cpu_idle(self):
        """读当前计划的处理器空闲 IDLEDISABLE（AC/DC），回填状态。"""
        def got(r):
            r = r or {}
            if r.get("ok"):
                ac, dc = r.get("ac"), r.get("dc")
                self.lb_cstate.setText(
                    "当前：AC %s / DC %s（1=已禁空闲，0=允许空闲）"
                    % ("—" if ac is None else ac, "—" if dc is None else dc))
            else:
                self.lb_cstate.setText("读取失败：%s" % r.get("msg", ""))

        Tasks.run(self, S.cpu_idle_get, got,
                  on_fail=lambda m: self.load_fail(self.lb_cstate, "处理器空闲", m))

    def apply_cpu_idle(self):
        """禁用 C-State（性能优先）。写前备份 + 写后回读复核（服务端做）。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "禁用 C-State",
                       "将<b>禁用处理器空闲（C-State）</b>，让核心常开待命以降低突发卡顿。\n\n"
                       "代价：CPU 更耗电、温度更高（笔记本不建议）。\n"
                       "原值会自动备份、可一键还原。确认执行？", danger=True):
            return
        self.win.busy("正在禁用 C-State…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                self.lb_cstate.setText("已禁用 C-State（回读复核通过）")
                info(self, "已禁用 C-State（处理器空闲）")
            else:
                self.lb_cstate.setText("写入失败：%s" % r.get("msg", ""))
                warn(self, r.get("msg") or "写入失败")

        Tasks.run(self, lambda: S.cpu_idle_set(True), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_cpu_idle(self):
        """还原处理器空闲到上次写入前的值。"""
        self.win.busy("正在还原处理器空闲设置…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "处理器空闲已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._load_cpu_idle()

        Tasks.run(self, S.cpu_idle_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 处理器性能提升模式（Boost）----------
    def _load_cpu_boost(self):
        """读当前计划的 PERFBOOSTMODE（AC/DC），回填两个下拉 + 状态。"""
        def got(r):
            r = r or {}
            if r.get("ok"):
                ac, dc = r.get("ac"), r.get("dc")
                if ac is not None:
                    ia = self.cb_boost_ac.findData(ac)
                    if ia >= 0:
                        self.cb_boost_ac.setCurrentIndex(ia)
                if dc is not None:
                    idc = self.cb_boost_dc.findData(dc)
                    if idc >= 0:
                        self.cb_boost_dc.setCurrentIndex(idc)
                self.lb_boost.setText("当前：AC %s / DC %s"
                                      % (r.get("ac_label") or "—",
                                         r.get("dc_label") or "—"))
            else:
                self.lb_boost.setText("读取失败：%s" % r.get("msg", ""))

        Tasks.run(self, S.cpu_boost_get, got,
                  on_fail=lambda m: self.load_fail(self.lb_boost, "Boost", m))

    def apply_cpu_boost(self):
        """写处理器性能提升模式（AC/DC 两路）。写前备份 + 回读复核（服务端做）。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        ac = self.cb_boost_ac.currentData()
        dc = self.cb_boost_dc.currentData()
        self.win.busy("正在写入 Boost 模式…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                self.lb_boost.setText("已写入：AC %s / DC %s（回读复核通过）"
                                      % (r.get("ac"), r.get("dc")))
                info(self, "处理器性能提升模式已应用")
            else:
                self.lb_boost.setText("写入失败：%s" % r.get("msg", ""))
                warn(self, r.get("msg") or "写入失败")

        Tasks.run(self, lambda: S.cpu_boost_set(ac, dc), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_cpu_boost(self):
        """还原处理器性能提升模式到写入前的值。"""
        self.win.busy("正在还原 Boost 模式…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "处理器性能提升模式已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._load_cpu_boost()

        Tasks.run(self, S.cpu_boost_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 处理器空闲阈值（IDLEPROMOTE / IDLEDEMOTE）----------
    def _load_cpu_idle_threshold(self):
        """读当前计划的空闲提升/降级阈值，回填两个输入框。"""
        def got(r):
            r = r or {}
            if r.get("ok"):
                promote, demote = r.get("promote"), r.get("demote")
                if promote is not None:
                    self.sp_thr_promote.setValue(promote)
                if demote is not None:
                    self.sp_thr_demote.setValue(demote)
                self.lb_thr.setText("当前：提升 %s%% / 降级 %s%%"
                                    % ("—" if promote is None else promote,
                                       "—" if demote is None else demote))
            else:
                self.lb_thr.setText("读取失败：%s" % r.get("msg", ""))

        Tasks.run(self, S.cpu_idle_threshold_get, got,
                  on_fail=lambda m: self.load_fail(self.lb_thr, "空闲阈值", m))

    def apply_cpu_idle_threshold(self):
        """写处理器空闲提升/降级阈值。写前备份 + 回读复核（服务端做）。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        promote = self.sp_thr_promote.value()
        demote = self.sp_thr_demote.value()
        self.win.busy("正在写入空闲阈值…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                self.lb_thr.setText("已写入：提升 %s%% / 降级 %s%%（回读复核通过）"
                                    % (r.get("promote"), r.get("demote")))
                info(self, "处理器空闲阈值已应用")
            else:
                self.lb_thr.setText("写入失败：%s" % r.get("msg", ""))
                warn(self, r.get("msg") or "写入失败")

        Tasks.run(self, lambda: S.cpu_idle_threshold_set(promote, demote), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_cpu_idle_threshold(self):
        """还原处理器空闲阈值到写入前的值。"""
        self.win.busy("正在还原空闲阈值…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "处理器空闲阈值已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._load_cpu_idle_threshold()

        Tasks.run(self, S.cpu_idle_threshold_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 保持唤醒（防睡眠）----------
    def _load_sleep_timeout(self):
        """读当前计划的睡眠超时（AC/DC，秒），回填状态。"""
        def got(r):
            r = r or {}
            if r.get("ok"):
                ac, dc = r.get("ac"), r.get("dc")
                self.lb_wake.setText(
                    "当前睡眠超时：AC %s / DC %s（0 = 从不睡眠）"
                    % ("—" if ac is None else "%d 分钟" % (ac // 60),
                       "—" if dc is None else "%d 分钟" % (dc // 60)))
            else:
                self.lb_wake.setText("读取失败：%s" % r.get("msg", ""))

        Tasks.run(self, S.sleep_timeout_get, got,
                  on_fail=lambda m: self.load_fail(self.lb_wake, "睡眠超时", m))

    def apply_sleep_timeout(self):
        """把睡眠超时设为从不（0 分钟）。写前备份 + 回读复核（服务端做）。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "保持唤醒（从不睡眠）",
                       "将把系统睡眠超时设为<b>从不</b>（AC/DC 都 0）。\n\n"
                       "原睡眠超时会自动备份、可一键还原。确认执行？", danger=False):
            return
        self.win.busy("正在设置保持唤醒…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                self.lb_wake.setText("已设为从不睡眠（回读复核通过）")
                info(self, "已保持唤醒（从不睡眠）")
            else:
                self.lb_wake.setText("设置失败：%s" % r.get("msg", ""))
                warn(self, r.get("msg") or "设置失败")

        Tasks.run(self, lambda: S.sleep_timeout_set(0, 0), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def restore_sleep_timeout(self):
        """还原睡眠超时到写入前的值。"""
        self.win.busy("正在还原睡眠超时…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "睡眠超时已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._load_sleep_timeout()

        Tasks.run(self, S.sleep_timeout_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def reset_defaults(self):
        """恢复默认电源计划：切回平衡 + 处理器参数回默认。"""
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        label = (S.POWER_TEMPLATES.get("balanced") or ("平衡",))[0]
        if not confirm(self, "恢复默认电源计划",
                       "将把当前计划切回「%s」，并把它保存的处理器参数恢复为 Windows 默认值：\n"
                       "　最小状态 5%%　/　最大状态 100%%　/　能效偏好 EPP 50\n\n"
                       "只会改动这一个计划 —— 你自己创建的其他计划不会被删除。\n"
                       "（不会执行 powercfg -restoredefaultschemes，那会把自建计划一起清掉。）"
                       % label, danger=False):
            return
        self.win.busy("正在恢复默认电源计划…")
        Tasks.run(self, S.reset_power_defaults,
                  lambda r: (self.win.idle(), self._plan_done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, "恢复失败", m))[1])

    # ---------- 计划列表右键 ----------
    def _plan_menu(self, menu, table, row):
        it = table.item(row, 0)
        guid = it.data(Qt.UserRole) if it is not None else None
        p = self._plan_by_guid(guid)
        if p is None:
            return
        active = bool(p.get("active"))
        # 第 1 项固定「删除」、第 2 项固定「修改」
        a_del = menu.addAction("删除电源计划")
        a_del.setEnabled(self.win.admin_mode and not active)
        a_del.triggered.connect(lambda: self.delete_plan(p))
        a_mod = menu.addAction("修改电源计划")
        a_mod.triggered.connect(lambda: self.modify_plan(p))
        menu.addSeparator()
        a_set = menu.addAction("设为当前计划")
        a_set.setEnabled(self.win.admin_mode and not active)
        a_set.triggered.connect(lambda: self.activate_plan(p))
        a_cp = menu.addAction("复制计划 GUID")
        a_cp.triggered.connect(lambda: copy_text(p.get("guid") or ""))
        a_cpn = menu.addAction("复制计划名称")
        a_cpn.triggered.connect(lambda: copy_text(p.get("name") or ""))

    def delete_selected_plan(self):
        """删除列表里选中的计划（右键菜单之外的显式入口，复用同一套检查）。"""
        g = picked_key(self.plan_table)
        p = self._plan_by_guid(g) if g else None
        if p is None:
            return info(self, "先选中一个计划",
                        "在上面的列表里点一行，再点「删除所选」。")
        self.delete_plan(p)

    def delete_plan(self, p):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if p.get("active"):
            return info(self, "不能删除当前生效的计划", "请先切换到别的计划，再删除它。")
        if not confirm(self, "删除电源计划",
                       "确定删除「%s」？\n\n该计划连同它保存的参数一起被移除，"
                       "操作不可撤销（Windows 自带的那几个还能重新启用回来）。"
                       % (p.get("name") or p.get("guid")), danger=True):
            return
        self.win.busy("正在删除电源计划…")
        Tasks.run(self, lambda: S.power_plan_delete(p.get("guid")),
                  lambda r: (self.win.idle(), self._plan_done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, "删除失败", m))[1])

    def activate_plan(self, p):
        # 注意：切换电源计划**不需要管理员**（powercfg /setactive 对当前用户生效），
        # 所以这里不加 admin 闸 —— 加了反而把普通用户能做的事挡掉。
        # 撤销中心（1.6 / R05）：先记下"切换之前生效的是哪个计划"，成功后才记批次，
        # 还原 = 把那个计划再切回去（`powercfg /setactive`，不写任何新东西）。
        prev = next((x for x in self._plans if x.get("active")), None)
        r = S.cpu_set_plan(p.get("guid"))
        if r.get("ok"):
            try:
                if prev and prev.get("guid") and prev.get("guid") != p.get("guid"):
                    S.history_record(
                        "power", "电源计划 · %s" % (str(p.get("name") or "")[:20]),
                        "电源管理",
                        "从「%s」切到「%s」" % (prev.get("name") or "", p.get("name") or ""),
                        [{"label": "切回「%s」" % (prev.get("name") or ""),
                          "undo": {"type": "power_plan", "guid": prev.get("guid")}}],
                        ok=1, failed=0)
            except Exception:
                pass    # 刻意静默：记账失败不能拦住切计划
            self._switched_by_us = True
            self.reload()                 # 切换计划是写操作：丢缓存重读
            info(self, "已切换电源计划", "当前生效：%s" % (p.get("name") or ""))
        else:
            warn(self, "切换失败", r.get("err") or "")

    def modify_plan(self, p):
        """打开控制面板的电源计划修改界面。
        """
        if p.get("active"):
            ok = open_power_control(True)
            tip = "已打开「更改计划设置」，改完点保存即可。"
        else:
            ok = open_power_control(False)
            tip = ("「%s」不是当前生效的计划，而控制面板只能直接修改当前计划，"
                   "所以打开了「电源选项」主页 —— 在该计划上点「更改计划设置」即可。"
                   % (p.get("name") or ""))
        if not ok:
            return warn(self, "打开控制面板失败", "也可以手动运行：control powercfg.cpl")
        info(self, "已打开电源计划设置", tip)

    # ---------- 处理器参数 ----------
    def on_plan_selected(self):
        """切换下拉时读取该计划存储的处理器参数（含未生效的计划）。"""
        guid = self.plan_combo.currentData()
        active = next((p for p in self._plans if p.get("active")), None)
        if active and guid == active.get("guid"):
            self.lb_plan_state.setText("该计划当前生效，修改参数立即生效。")
        else:
            self.lb_plan_state.setText("该计划未生效：显示的是它保存的参数，"
                                       "点「应用到该计划」写入后，切换到它时生效。")
        if not guid:
            return
        Tasks.run_cached(self, "pstates:" + guid,
                         lambda: S.cpu_proc_states(guid), self._got_states,
                         on_fail=lambda m: self.load_fail(
                             self.lb_plan_state, "该电源计划的参数", m))

    def apply_plan(self):
        guid = self.plan_combo.currentData()
        if not guid:
            return
        # 同上：切换计划不需要管理员（写「计划里的参数」才需要）
        r = S.cpu_set_plan(guid)
        if r.get("ok"):
            self._switched_by_us = True      # 是我们改的，别误报成「被外部改」
            self.reload()
            info(self, "电源计划已切换。")
        else:
            warn(self, "切换失败：%s" % r.get("err"))

    def _mirror_one(self, key):
        """编辑实时镜像（未点「应用」）：右栏对应行跟着滑块/旋钮走，
        标注「未应用」跟系统真实值区分开 —— 点应用、系统回读后恢复无标注。"""
        if getattr(self, "_mirror_loading", False):
            return
        _cv = getattr(self, "lb_cur_vals", None)
        if not _cv:
            return
        if key == "epp":
            _cv["epp"].setText("%d%%（未应用）" % self.slider_epp.value())
        else:
            _cv[key].setText("%d%%（未应用）" % getattr(self, "spin_" + key).value())

    def _got_states(self, st):
        self._mirror_loading = True       # 回读 setValue 会触发 valueChanged，别盖掉系统值
        if not st:
            self._mirror_loading = False
            return
        if st.get("min") is not None:
            self.spin_min.setValue(int(st["min"]))
        if st.get("max") is not None:
            self.spin_max.setValue(int(st["max"]))
        if st.get("epp") is not None:
            self.slider_epp.setValue(int(st["epp"]))
            self.lb_epp.setText(str(int(st["epp"])))
        else:
            self.lb_epp.setText("未设置（用默认）")
        # 右栏「选中计划当前值」镜像（v1.6 P3）
        _cv = getattr(self, "lb_cur_vals", None)
        if _cv:
            _cv["plan"].setText(self.plan_combo.currentText() or "—")
            for _k in ("min", "max", "epp"):
                _v = st.get(_k)
                _cv[_k].setText(("%d%%" % int(_v)) if _v is not None
                                else ("未设置" if _k == "epp" else "—"))
        self._mirror_loading = False
        # 分段控件点亮命中档位
        for _v, _b in getattr(self, "seg_btns", {}).items():
            _b.setChecked(st.get("epp") is not None and int(st["epp"]) == _v)
        # 顶部状态条右侧：EPP / 区间摘要（v1.6 对齐效果图）
        _ae = getattr(self, "lb_active_epp", None)
        if _ae is not None:
            _e = st.get("epp")
            _mi, _ma = st.get("min"), st.get("max")
            _parts = []
            if _e is not None:
                _parts.append("EPP %d" % int(_e))
            if _mi is not None and _ma is not None:
                _parts.append("%d–%d%%" % (int(_mi), int(_ma)))
            _ae.setText(" · ".join(_parts))

    def _states_done(self, guid, errs):
        """写处理器参数后的统一收尾：**先清缓存回读，再弹提示**。
        """
        self.sess_invalidate("pstates:" + (guid or ""))
        self.on_plan_selected()          # 立刻重读，界面显示系统里的真实值
        if errs:
            warn(self, "应用失败", "；".join(errs))
        else:
            info(self, "已写入该计划", "已写入并回读确认。")

    def apply_states(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        mn, mx = self.spin_min.value(), self.spin_max.value()
        guid = self.plan_combo.currentData()
        if mn > mx:
            return warn(self, "最小状态不能大于最大状态。")
        Tasks.run(self,
                  lambda: (S.cpu_set_state("min", mn, guid), S.cpu_set_state("max", mx, guid)),
                  lambda r: self._states_done(
                      guid, [x.get("err", "") or "写入失败" for x in r if not x.get("ok")]),
                  on_fail=lambda m: (self.sess_invalidate("pstates:" + (guid or "")),
                                     warn(self, "失败：" + str(m)))[1])

    def apply_epp(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        v = self.slider_epp.value()
        guid = self.plan_combo.currentData()
        Tasks.run(self, lambda: S.cpu_set_state("epp", v, guid),
                  lambda r: self._states_done(guid, [] if r.get("ok") else [r.get("err") or ""]),
                  on_fail=lambda m: (self.sess_invalidate("pstates:" + (guid or "")),
                                     warn(self, "失败：" + str(m)))[1])

    # ---------- 内置模板 ----------
    def use_template(self, kind):
        label = (S.POWER_TEMPLATES.get(kind) or ("", ""))[0]
        if not label:
            return
        tip = ("该系统模板在多数机器上处于隐藏状态，会先用 Windows 官方模板"
               "复制一份再启用。" if kind == "ultimate"
               else "会把它设为当前生效的电源计划。"
                    "\n\n⚠️ 如果你现在用的是厂商控制中心管理的计划，"
                    "启用后会被切走 —— 想回去就在下方列表选中它，点「设为当前计划」。")
        if not confirm(self, "切换电源计划", "即将启用「%s」。\n\n%s" % (label, tip)):
            return
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        self.win.busy("正在启用%s…" % label)
        Tasks.run(self, lambda: S.power_plan_activate_template(kind),
                  lambda r: (self.win.idle(), self._plan_done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _plan_done(self, r):
        r = r or {}
        if r.get("ok"):
            self._switched_by_us = True      # 可能切了计划（模板 / 恢复默认）
            info(self, "操作完成", r.get("msg") or "已完成。")
        else:
            warn(self, "操作未完成", r.get("msg") or "操作未完成。")
        self.reload()

    # ---------- .pow 导入 ----------
    def scan_pow(self, extra=None):
        """扫描本机 .pow 文件 + 已安装计划，填充候选列表。"""
        self.btn_pow_scan.setEnabled(False)
        self.lb_pow.setText("正在查找本机 .pow 文件…")
        Tasks.run(self, lambda: S.power_plan_candidates(extra), self._got_pow,
                  on_fail=lambda m: (self.btn_pow_scan.setEnabled(True),
                                     self.lb_pow.setText("扫描失败：%s" % m))[1])

    def _got_pow(self, d):
        d = d or {}
        self._pow_items = d.get("items") or []
        self.btn_pow_scan.setEnabled(True)
        self._paint_pow()
        n_pow, n_plan = int(d.get("pow_count") or 0), int(d.get("plan_count") or 0)
        if not n_pow and not n_plan:
            self.lb_pow.setText("未在本机找到 .pow 文件，也未能枚举到已安装的电源计划。")
        else:
            self.lb_pow.setText("已发现 %d 个本机电源计划文件，另有 %d 个已安装计划。"
                                % (n_pow, n_plan))

    def _paint_pow(self):
        """候选表：本机文件 / 来源；键存 UserRole（排序后取数必须用它）。"""
        self._pow_map = {}
        rows, keys = [], []
        for x in self._pow_items:
            k = x.get("path") or x.get("guid") or ""
            self._pow_map[k] = x
            rows.append([x.get("name") or k, x.get("source") or ""])
            keys.append(k)
        fill_table(self.pow_table, rows, keys=keys)
        self.pow_table.setColumnWidth(0, 320)
        try:
            self.lb_pow_foot.setText(
                "%d 个候选 · 导入后自动回读验证是否真的成功" % len(rows))
        except (AttributeError, RuntimeError):
            pass

    def pick_pow(self):
        """手动选一个 .pow：加入列表并选中，随后可点「导入并启用」。"""
        p, _ = QFileDialog.getOpenFileName(
            self, "选择电源计划文件", "", "电源计划 (*.pow);;所有文件 (*.*)")
        if not p:
            return
        low = p.lower()
        if not any((x.get("path") or "").lower() == low for x in self._pow_items):
            self._pow_items = [{"kind": "pow",
                                "name": os.path.splitext(os.path.basename(p))[0],
                                "source": "手动选择", "guid": "", "path": p,
                                "active": False}] + list(self._pow_items)
            self._paint_pow()
        for r in range(self.pow_table.rowCount()):
            it = self.pow_table.item(r, 0)
            if it is not None and (it.data(Qt.UserRole) or "").lower() == low:
                self.pow_table.selectRow(r)
                break

    def import_pow(self):
        """对选中项执行「导入并启用」：.pow 走导入 + 回读验证；已安装计划直接启用。"""
        key = picked_key(self.pow_table)
        if not key:
            return info(self, "请先在列表中选择一个电源计划或 .pow 文件。")
        it = self._pow_map.get(key) or {}
        if it.get("kind") == "plan":
            # 启用「已安装的计划」同样不需要管理员（只有导入 .pow 才需要）
            r = S.cpu_set_plan(it.get("guid") or key)
            if r.get("ok"):
                info(self, "已启用", "已启用「%s」。" % (it.get("name") or key))
            else:
                warn(self, "启用失败", r.get("err") or "")
            return self.reload()
        if not os.path.isfile(key):
            return warn(self, "文件不存在", key)
        if not confirm(self, "导入电源计划",
                       "将导入并立即启用：\n\n%s\n\n"
                       "导入由 Windows 完成，之后会回读计划列表验证是否真的导入成功。"
                       % os.path.basename(key)):
            return
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        self.win.busy("正在由 Windows 导入并回读验证…")
        Tasks.run(self, lambda: S.power_plan_import_pow(key, activate=True),
                  lambda r: (self.win.idle(), self._import_done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, "导入失败", m))[1])

    def _import_done(self, r):
        r = r or {}
        if r.get("ok"):
            self._switched_by_us = True      # 导入时 activate=True 会切计划
            info(self, "导入完成", r.get("msg") or "已导入并启用。")
        else:
            warn(self, "导入未完成", r.get("msg") or "")
        self.sess_invalidate("plans")     # 新导入的计划要立刻出现在下拉里
        self.scan_pow()
