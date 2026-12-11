# -*- coding: utf-8 -*-
"""系统组件页面。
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
                               QFileIconProvider, QInputDialog,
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

class SysToolsPage(Page):
    """3 个页签：程序组件(COM) / 浏览器扩展 / 文件校验。

    统一「只读扫描 → 勾选 → 确认 → 执行」。组件禁用是写操作，走二次确认，
    且搬到影子区（可一键还原）而非删除。

    系统还原点已迁到「注册表清理 → 备份与还原」（那里才是备份/还原语义）。
    """
    title = "系统组件"

    def __init__(self, win):
        super().__init__(win)
        self.comp = []
        self.exts = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        t = T.get_color("TEXT", win.dark)
        dim = T.get_color("TEXT3", win.dark)
        root.addWidget(QLabel("程序组件、浏览器扩展与文件签名校验。"
                              "扫描全部只读；禁用组件会先备份到 HKCU 影子区，可一键还原。"))

        self.tabs = QTabWidget()
        # 允许压缩：QTabWidget 的内容最小宽会随标签页里的表格/长文本变大，
        # 反过来把整页顶宽（800×600 下 software/tools/regtool 三页因此溢 92/47/22px）。
        # 设为 Ignored 后它跟着页面宽度走，内部表格自己出横向滚动条。
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.tabs.setMinimumWidth(0)
        self.tabs.setDocumentMode(True)
        self.tabs.currentChanged.connect(lambda _i: self._on_tab())
        root.addWidget(self.tabs, 1)

        # ---------- 页签 1：程序组件 ----------
        w1 = QWidget(); v1 = QVBoxLayout(w1)
        v1.setContentsMargins(0, 10, 0, 0); v1.setSpacing(10)
        r1 = QHBoxLayout()
        self.cb_comp_sys = QCheckBox("显示系统自带组件（数千个，不建议禁用）")
        self.cb_comp_sys.toggled.connect(lambda *_: self._fill_comp())
        r1.addWidget(self.cb_comp_sys)
        r1.addStretch(1)
        self.pill_comp = pill("未扫描", self.win)
        r1.addWidget(self.pill_comp)
        self.btn_comp = btn("扫描组件")
        r1.addWidget(self.btn_comp)
        self.ctl_comp = ScanCtl(self.btn_comp, lambda *_: self.scan_comp())
        v1.addLayout(r1)
        self.tb_comp = make_table(["", "名称", "类型", "实现文件"], sortable=True)
        attach_reveal(self.tb_comp, lambda t, r: t.item(r, 3).text())
        self.tb_comp.setColumnWidth(0, 34)
        self.tb_comp.setColumnWidth(1, 230)
        self.tb_comp.setColumnWidth(2, 62)
        self.tb_comp.itemChanged.connect(self._on_comp_item_changed)
        v1.addWidget(self.tb_comp, 1)
        h1 = QHBoxLayout()
        self.lb_comp = QLabel("未选择任何项")
        self.lb_comp.setObjectName("Muted")
        h1.addWidget(self.lb_comp)
        h1.addStretch(1)
        h1.addWidget(btn("全选可禁用项", on_click=lambda: self._check_comp(True)))
        h1.addWidget(btn("全不选", on_click=lambda: self._check_comp(False)))
        h1.addWidget(btn("禁用所选", "Danger", on_click=self.disable_comp))
        h1.addWidget(btn("还原所选", on_click=self.enable_comp))
        v1.addLayout(h1)
        v1.addWidget(notice("系统自带组件默认不显示，第三方组件的「实现文件」指向已"
                            "不存在的 DLL/EXE 时最该清；禁用只是把注册项搬到影子区，"
                            "不会卸载程序本身。", "info"))
        self.tabs.addTab(w1, "程序组件")

        # ---------- 页签 2：浏览器扩展 ----------
        w2 = QWidget(); v2 = QVBoxLayout(w2)
        v2.setContentsMargins(0, 10, 0, 0); v2.setSpacing(10)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("只读列出各浏览器已安装的扩展与权限（不代你改浏览器设置）"))
        r2.addStretch(1)
        self.pill_ext = pill("未扫描", self.win)
        r2.addWidget(self.pill_ext)
        self.btn_ext = btn("扫描扩展")
        r2.addWidget(self.btn_ext)
        self.ctl_ext = ScanCtl(self.btn_ext, lambda *_: self.scan_ext())
        v2.addLayout(r2)
        self.tb_ext = make_table(["", "浏览器", "名称", "版本", "状态", "大小", "权限"],
                                 sortable=True)
        self.tb_ext.setColumnWidth(0, 34)
        self.tb_ext.setColumnWidth(1, 76)
        self.tb_ext.setColumnWidth(2, 190)
        self.tb_ext.setColumnWidth(3, 78)
        self.tb_ext.setColumnWidth(4, 66)
        self.tb_ext.setColumnWidth(5, 78)
        self.tb_ext.setColumnWidth(6, 220)
        v2.addWidget(self.tb_ext, 1)
        h2 = QHBoxLayout()
        self.lb_ext = QLabel("双击一行可打开它的安装目录")
        self.lb_ext.setObjectName("Muted")
        h2.addWidget(self.lb_ext)
        h2.addStretch(1)
        h2.addWidget(btn("打开所在目录", on_click=self.open_ext_dir))
        v2.addLayout(h2)
        v2.addWidget(notice("Chromium 系浏览器的扩展状态存在带哈希校验的配置里，"
                            "外部改动会被浏览器立刻还原；因此这里只提供清单与定位，"
                            "停用请在浏览器扩展页里操作。", "info"))
        self.tabs.addTab(w2, "浏览器扩展")

        # ---------- 页签 3：文件校验 ----------
        # （原页签 3「系统还原点」已迁到「注册表清理 → 备份与还原」——
        #   还原点是系统级快照，和注册表备份放一起语义更对；
        #   本页签从 4 个减为 3 个，后面所有索引都要跟着变。）
        w4 = QWidget(); v4 = QVBoxLayout(w4)
        v4.setContentsMargins(0, 10, 0, 0); v4.setSpacing(10)
        r4 = QHBoxLayout()
        r4.addWidget(btn("添加文件…", on_click=self.add_files))
        r4.addWidget(btn("添加当前选中的文件", on_click=self.add_cur_exe))
        r4.addWidget(btn("清空", on_click=self._clear_files))
        r4.addStretch(1)
        self.cb_algo = QComboBox()
        self.cb_algo.addItem("SHA-256", "sha256")
        self.cb_algo.addItem("SHA-1", "sha1")
        self.cb_algo.addItem("MD5", "md5")
        self.cb_algo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        r4.addWidget(self.cb_algo)
        self.pill_fv = pill("未校验", self.win)
        r4.addWidget(self.pill_fv)
        r4.addWidget(btn("开始校验", "Primary", on_click=self.do_verify))
        v4.addLayout(r4)
        self.tb_fv = make_table(["文件", "大小", "哈希", "签名状态", "签名者"],
                                sortable=True)
        self.tb_fv.setColumnWidth(0, 330)
        self.tb_fv.setColumnWidth(1, 84)
        self.tb_fv.setColumnWidth(2, 300)
        self.tb_fv.setColumnWidth(3, 96)
        v4.addWidget(self.tb_fv, 1)
        v4.addWidget(notice("哈希在本地计算，文件不会被上传。签名状态来自 Windows 的"
                            "Authenticode 校验：「签名无效」说明文件在签名后被改动过。",
                            "info"))
        self.tabs.addTab(w4, "文件校验")

        # ---------- 页签 4：驱动包（只读） ----------
        w5 = QWidget(); v5 = QVBoxLayout(w5)
        v5.setContentsMargins(0, 10, 0, 0); v5.setSpacing(10)
        r5 = QHBoxLayout(); r5.setSpacing(8)
        self.btn_drv_scan = btn("扫描驱动包", "Primary", on_click=self.scan_drv)
        r5.addWidget(self.btn_drv_scan)
        # 备份是**安全**操作（只往外导出，不动系统）：换显卡/重装前先存一份，
        # 万一新驱动不兼容可以直接 pnputil /add-driver 装回去。
        self.btn_drv_backup = btn("备份全部驱动", on_click=self.backup_drivers)
        self.btn_drv_backup.setToolTip(
            "把所有第三方驱动包导出到指定文件夹（pnputil /export-driver）\n"
            "只读取系统里的驱动，不修改任何设置")
        r5.addWidget(self.btn_drv_backup)
        # 恢复 = **写操作**（向系统安装驱动），非管理员直接禁用 —— 免得点了
        # 一路跑完 N 个 INF 全失败，用户还以为「备份文件坏了」。
        self.btn_drv_restore = btn("从备份恢复驱动", on_click=self.restore_drivers)
        self.btn_drv_restore.setToolTip(
            "从上次备份的文件夹里把 .inf 逐个装回系统"
            "（pnputil /add-driver <inf> /install）\n"
            "⚠️ 这会真的安装驱动；需要管理员权限，且会先弹确认框")
        self.btn_drv_restore.setEnabled(bool(getattr(self.win, "admin_mode", False)))
        r5.addWidget(self.btn_drv_restore)
        self.cb_drv_cls = QComboBox()
        self.cb_drv_cls.addItem("全部类名", "")
        self.cb_drv_cls.currentIndexChanged.connect(lambda *_: self._fill_drv())
        r5.addWidget(self.cb_drv_cls)
        r5.addStretch(1)
        self.drv_n = QLabel("")
        self.drv_n.setObjectName("Muted3")
        r5.addWidget(self.drv_n)
        v5.addLayout(r5)
        self.tb_drv = make_table(
            ["发布名称", "原始名称", "提供程序", "类名", "版本", "签名者"],
            sortable=True)
        v5.addWidget(self.tb_drv, 1)
        v5.addWidget(notice(
            "本页<b>只读</b>：`pnputil /delete-driver` 删到正在用的显卡 / 存储驱动会直接黑屏"
            "或进不去系统，而收益只是清掉几个用不上的 <code>oemXX.inf</code>。"
            "要卸载驱动请走<b>设备管理器</b>。", "warn"))
        self.tabs.addTab(w5, "驱动包")

        # ---------- 页签 5：Windows 功能（D5） ----------
        w6 = QWidget(); v6 = QVBoxLayout(w6)
        v6.setContentsMargins(0, 10, 0, 0); v6.setSpacing(10)
        r6 = QHBoxLayout(); r6.setSpacing(8)
        self.ed_wf = QLineEdit()
        self.ed_wf.setPlaceholderText("过滤功能名…")
        self.ed_wf.textChanged.connect(lambda *_: self._fill_wf())
        r6.addWidget(self.ed_wf, 1)
        r6.addWidget(btn("重新扫描", "Primary", on_click=self.scan_winfeat))
        r6.addWidget(btn("现在重启", "Danger", on_click=self._wf_reboot))
        self.pill_wf = pill("未扫描", self.win)
        r6.addWidget(self.pill_wf)
        v6.addLayout(r6)
        # 功能名 | 说明（P2 中文描述字典，查不到显示「—」）| 状态 | 需重启 | 操作
        self.tb_wf = make_table(["功能名", "说明", "状态", "需重启", "操作"], sortable=True)
        self.tb_wf.setColumnWidth(0, 260)
        self.tb_wf.setColumnWidth(1, 320)
        self.tb_wf.setColumnWidth(2, 130)
        self.tb_wf.setColumnWidth(3, 70)
        v6.addWidget(self.tb_wf, 1)
        v6.addWidget(notice(
            "枚举用 PowerShell（信息全、JSON 解析最稳），切换用 DISM。切换后<b>回读复核</b>，"
            "回读一致才算成功；需重启的功能标「重启后生效」。<b>启用/禁用需管理员</b>；"
            "SMB 1.0 等风险项禁用走红色按钮 + 输入功能名确认。", "warn"))
        self.tabs.addTab(w6, "Windows 功能")

        # ---------- 页签 6：系统修复（Windows 更新重置 / SFC / DISM） ----------
        w7 = QWidget(); v7 = QVBoxLayout(w7)
        v7.setContentsMargins(0, 10, 0, 0); v7.setSpacing(10)
        # QTextBrowser 不在全局 QSS 里，必须显式给背景/文字色，否则浅色主题下黑字压深底看不清
        _tb_qss = ("QTextBrowser { background: %s; color: %s; border: 1px solid %s; }"
                   % (T.get_color("PANEL", self.win.dark),
                      T.get_color("TEXT", self.win.dark),
                      T.get_color("LINE", self.win.dark)))

        f_wu, v_wu = card("修复 Windows 更新")
        v_wu.addWidget(notice(
            "重置 Windows Update 组件：停服务 → 把 SoftwareDistribution / catroot2 "
            "重命名为 .old（可手动回滚）→ 重置 WinHTTP 代理 → 重新注册更新 DLL → "
            "恢复并启动服务。适用于「检查更新报错 0x8007xxxx / 一直转圈 / 更新卡住」。"
            "<b>需管理员</b>，完成后建议<b>重启</b>再检查更新。", "warn"))
        h_wu = QHBoxLayout()
        self.btn_wu_repair = btn("一键修复 Windows 更新", "Primary",
                                 on_click=self._wu_repair)
        h_wu.addWidget(self.btn_wu_repair)
        h_wu.addStretch(1)
        v_wu.addLayout(h_wu)
        self.tb_wu = QTextBrowser()
        self.tb_wu.setMinimumHeight(96)
        self.tb_wu.setStyleSheet(_tb_qss)
        v_wu.addWidget(self.tb_wu)
        v7.addWidget(f_wu)

        f_sys, v_sys = card("修复 Windows 系统")
        v_sys.addWidget(notice(
            "DISM 修复组件存储（<code>DISM /Online /Cleanup-Image /RestoreHealth</code>，"
            "需联网），SFC 扫描修复系统文件（<code>sfc /scannow</code>）。都是<b>长任务</b>"
            "（几分钟到几十分钟），执行期间顶部显示「正在…」。<b>需管理员</b>；"
            "建议先跑 DISM 再跑 SFC。", "info"))
        h_sys = QHBoxLayout()
        self.btn_dism = btn("DISM 修复组件存储", "Primary", on_click=self._dism_restore)
        self.btn_sfc = btn("SFC 扫描系统文件", on_click=self._sfc_scan)
        h_sys.addWidget(self.btn_dism)
        h_sys.addWidget(self.btn_sfc)
        h_sys.addStretch(1)
        v_sys.addLayout(h_sys)
        self.tb_sys = QTextBrowser()
        self.tb_sys.setMinimumHeight(96)
        self.tb_sys.setStyleSheet(_tb_qss)
        v_sys.addWidget(self.tb_sys)
        v7.addWidget(f_sys)
        v7.addStretch(1)
        self.tabs.addTab(w7, "系统修复")
        self._wf = []

        self._drv = []
        self._loaded = set()
        self._fv_files = []
        self._on_tab()

    # ---------- 通用 ----------
    def _on_tab(self):
        """第一次切到某个页签时才加载（扫描都不快，别在构造时全跑）。"""
        # ⚠️ addTab 会立刻触发 currentChanged，比 __init__ 末尾那两行更早 ——
        #    所以用 getattr 兜住，别假设 _loaded 已经建好。
        loaded = getattr(self, "_loaded", None)
        if loaded is None:
            loaded = self._loaded = set()
        i = self.tabs.currentIndex()
        if i == 0 and 0 not in loaded:
            loaded.add(0)
            self.scan_comp()
        elif i == 1 and 1 not in loaded:
            loaded.add(1)
            self.scan_ext()
        elif i == 3 and 3 not in loaded:
            loaded.add(3)
            self.scan_drv()        # pnputil 1~2 秒，首次切到就扫，不用用户再点一次
        elif i == 4 and 4 not in loaded:
            loaded.add(4)
            self.scan_winfeat()    # PowerShell 枚举较慢，首次切到就扫
        # 页签 2 = 文件校验：文件由用户自己添加，没有「扫描」这回事，不用懒加载

    # ---------- Windows 功能（D5） ----------
    def scan_winfeat(self):
        self.win.busy("正在枚举 Windows 功能…")
        self.pill_wf.setText("扫描中…")

        def got(feats):
            self.win.idle()
            self._wf = feats or []
            self.pill_wf.setText("%d 项" % len(self._wf))
            self._fill_wf()

        Tasks.run(self, S.optional_features, got,
                  on_fail=lambda m: (self.win.idle(), self.pill_wf.setText("读取失败"),
                                     warn(self, "读取失败", m))[2])

    def _fill_wf(self):
        q = (self.ed_wf.text() or "").strip().lower()
        # 过滤同时看功能名与中文说明（用户多半不知道英文功能名，只记得「沙盒」）
        rows = [f for f in self._wf
                if (not q) or q in (f.get("name") or "").lower()
                or q in (S.feature_desc(f.get("name")) or "").lower()]
        risk_names = S._FEATURE_RISK or {}
        # 常用/风险功能置顶，其余按名字排序
        rows.sort(key=lambda f: (0 if f.get("name") in risk_names else 1,
                                 (f.get("name") or "").lower()))
        self.tb_wf.setSortingEnabled(False)
        self.tb_wf.setRowCount(0)
        for f in rows:
            r = self.tb_wf.rowCount()
            self.tb_wf.insertRow(r)
            name = f.get("name") or ""
            state = f.get("state") or "Disabled"
            enabled = state == "Enabled"
            desc = S.feature_desc(name)
            for c, txt in ((0, name),
                           (1, desc),
                           (2, {"Enabled": "已启用",
                                "Disabled": "已禁用",
                                "DisabledWithPayloadRemoved": "已卸载（载荷移除）"}.get(state, state)),
                           (3, "是" if f.get("restart") else "否")):
                it = SortItem(txt)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if c == 0:
                    # 悬浮提示给全文（说明列窄屏会被省略号截断）
                    it.setToolTip("%s\n%s" % (name, desc))
                elif c == 1:
                    it.setToolTip(desc)
                self.tb_wf.setItem(r, c, it)
            st_it = self.tb_wf.item(r, 2)
            if st_it is not None:
                st_it.setForeground(QColor(
                    T.get_color("OK" if enabled else "TEXT3", self.win.dark)))
            desc_it = self.tb_wf.item(r, 1)
            if desc_it is not None and desc in ("—", ""):
                desc_it.setForeground(QColor(T.get_color("TEXT3", self.win.dark)))
            risk = risk_names.get(name) or {}
            is_risk = bool(risk.get("risk"))
            action = "禁用" if enabled else "启用"
            kind = "Danger" if is_risk else None
            b = btn(action, kind,
                    on_click=lambda checked=False, f=f: self._winfeat_toggle(f))
            if is_risk:
                b.setToolTip("风险项：%s" % (risk.get("desc") or ""))
            self.tb_wf.setCellWidget(r, 4, b)
            self.tb_wf.setRowHeight(r, 34)

    def _winfeat_toggle(self, f):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        name = f.get("name")
        enable = f.get("state") != "Enabled"
        verb = "启用" if enable else "禁用"
        risk = (S._FEATURE_RISK or {}).get(name) or {}
        desc = risk.get("desc") or ""
        if not desc:
            # 风险字典里没有的项，退回内置中文说明（仍查不到就不写，不猜）
            _d = S.feature_desc(name)
            desc = "" if _d in ("—", "") else _d
        if risk.get("risk"):
            txt, ok = QInputDialog.getText(
                self, "%s（风险项确认）" % verb,
                "「%s」%s\n\n此操作存在风险，请输入功能名确认：" % (name, desc))
            if not ok or (txt or "").strip() != name:
                return info(self, "未确认", "输入的功能名不一致，已取消。")
        elif not confirm(self, "%s Windows 功能" % verb,
                         "将对「%s」执行 %s。%s\n\n执行后回读复核状态，继续？"
                         % (name, verb, ("（%s）" % desc) if desc else ""),
                         danger=True):
            return
        self.win.busy("正在%s功能…" % verb)

        def work():
            r = S.set_optional_feature(name, enable)
            if r.get("ok"):
                cur = next((x for x in (S.optional_features() or [])
                            if x.get("name") == name), None)
                if cur is not None:
                    r["verified"] = cur.get("state") == ("Enabled" if enable else "Disabled")
                    r["restart"] = bool(cur.get("restart"))
            return r

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                extra = "，回读复核一致" if r.get("verified") else "，回读复核未确认"
                if r.get("restart"):
                    extra += "；需重启后生效"
                info(self, "%s成功" % verb, "%s%s" % (r.get("msg", ""), extra))
                self.scan_winfeat()
            else:
                warn(self, "%s失败" % verb, r.get("msg") or "")

        Tasks.run(self, work, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "%s失败" % verb, m))[1])

    def _wf_reboot(self):
        if not confirm(self, "现在重启", "确定现在重启电脑吗？请先保存未保存的文档。",
                       danger=True):
            return
        Tasks.run(self, lambda: S.power_action("restart"),
                  lambda r: info(self, "已触发重启", (r or {}).get("msg") or ""),
                  on_fail=lambda m: warn(self, "重启失败", m))

    # ---------- 系统修复（Windows 更新 / SFC / DISM） ----------
    def _wu_repair(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "修复 Windows 更新",
                       "将重置 Windows Update 组件：\n"
                       "· 停止更新相关服务\n"
                       "· 把 SoftwareDistribution / catroot2 重命名为 .old（可手动回滚）\n"
                       "· 重置 WinHTTP 代理、重新注册更新 DLL、恢复并启动服务\n\n"
                       "完成后建议重启电脑。确认执行？", danger=True):
            return
        self.win.busy("正在修复 Windows 更新…")
        self.tb_wu.setPlainText("开始修复 Windows 更新…")

        def done(r):
            self.win.idle()
            r = r or {}
            lines = []
            for s in (r.get("steps") or []):
                lines.append("%s %s：%s" % ("✓" if s.get("ok") else "✗",
                                            s.get("name") or "", s.get("note") or ""))
            lines.append("")
            lines.append(r.get("note") or "")
            self.tb_wu.setPlainText("\n".join(lines))

        Tasks.run(self, S.win_update_repair, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _sfc_scan(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "SFC 系统文件检查",
                       "将运行 sfc /scannow 扫描并修复系统文件。\n\n"
                       "这是长任务（几分钟到十几分钟），期间顶部显示「正在扫描」。"
                       "建议先跑 DISM 再跑 SFC。确认执行？"):
            return
        self.win.busy("正在扫描系统文件（SFC，可能几分钟）…")
        self.tb_sys.setPlainText("SFC 扫描中，请耐心等待（可能几分钟）…")

        def done(r):
            self.win.idle()
            r = r or {}
            self.tb_sys.setPlainText((r.get("note") or "") + "\n\n" + (r.get("tail") or ""))

        Tasks.run(self, S.win_sfc_scan, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _dism_restore(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "DISM 组件存储修复",
                       "将运行 DISM /Online /Cleanup-Image /RestoreHealth 修复组件存储。\n\n"
                       "这是长任务（几分钟到几十分钟），需要联网，期间顶部显示「正在修复」。"
                       "确认执行？", danger=True):
            return
        self.win.busy("正在修复组件存储（DISM，可能几十分钟）…")
        self.tb_sys.setPlainText("DISM 修复中，请耐心等待（可能几十分钟）…")

        def done(r):
            self.win.idle()
            r = r or {}
            self.tb_sys.setPlainText((r.get("note") or "") + "\n\n" + (r.get("tail") or ""))

        Tasks.run(self, S.win_dism_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- 驱动包（只读） ----------
    def backup_drivers(self):
        """备份全部第三方驱动包：只往外导出，不改系统任何设置。
        """
        from PySide6.QtWidgets import QFileDialog
        dest = QFileDialog.getExistingDirectory(self, "选择驱动备份目录",
                                                os.path.expanduser("~"))
        if not dest:
            return
        self.win.busy("正在导出驱动包…")
        self.btn_drv_backup.setEnabled(False)

        def work():
            from services import drivers as D
            return D.export_all(dest)

        def done(res):
            self.win.idle()
            self.btn_drv_backup.setEnabled(True)
            ok, msg, _n = res if isinstance(res, tuple) and len(res) == 3 \
                else (False, "导出返回了意外的结果", 0)
            if ok:
                # 记住这次选的目录：「从备份恢复」直接指到它，不用再翻一遍文件夹
                try:
                    self.win.settings["driver_backup_dir"] = dest
                    settings_save(self.win.settings)
                except Exception:
                    pass
            (info if ok else warn)(self, msg)

        def fail(m):
            self.win.idle()
            self.btn_drv_backup.setEnabled(True)
            warn(self, "备份驱动失败：%s" % m)

        Tasks.run(self, work, done, on_fail=fail)  # 失败有明确提示，不算静默

    def restore_drivers(self):
        """从备份目录恢复驱动（**写操作**：会向系统安装驱动）。
        必须给出是哪几个 INF、错在哪（否则用户只知道"没成功"）。

        """
        if not getattr(self.win, "admin_mode", False):
            return info(self, "需要管理员权限",
                        "安装驱动需要管理员权限（pnputil /add-driver）。\n\n"
                        "请以管理员身份重新运行 win系统工具箱 后再试。")
        last = ""
        try:
            last = (self.win.settings or {}).get("driver_backup_dir") or ""
        except Exception:
            last = ""
        if not last or not os.path.isdir(last):
            last = os.path.join(os.path.expanduser("~"), "Desktop")
            if not os.path.isdir(last):
                last = os.path.expanduser("~")
        dest = QFileDialog.getExistingDirectory(
            self, "选择驱动备份文件夹（含 .inf）", last)
        if not dest:
            return
        infs = S.driver_find_infs(dest)
        if not infs:
            return warn(self, "这个文件夹里没有驱动",
                        "在 %s 下面没有找到任何 .inf 文件。\n\n"
                        "请选「备份全部驱动」时导出的那个文件夹"
                        "（里面通常是一堆 .inf / .sys / .cat）。" % dest)
        if not confirm(self, "从备份恢复驱动",
                       "即将从以下文件夹把 <b>%d 个驱动包</b>安装到系统：\n%s\n\n"
                       "执行的是 <code>pnputil /add-driver &lt;inf&gt; /install</code> —— "
                       "这会<b>真的向系统安装 / 更新驱动</b>，不只是读取。\n"
                       "装错版本可能导致设备异常甚至无法启动；"
                       "建议先建一个系统还原点再继续。\n\n"
                       "确定继续吗？" % (len(infs), dest), danger=True):
            return
        prog = {"i": 0, "n": len(infs), "cur": ""}

        def on_each(i, n, inf, res):
            # ⚠️ 这个回调在**工作线程**里跑：只写共享 dict，绝不碰控件。
            # 界面刷新交给下面的 QTimer（UI 线程），否则跨线程 setText 会崩。
            prog["i"] = i
            prog["n"] = n
            prog["cur"] = os.path.basename(inf)

        timer = QTimer(self)

        def tick():
            self.win.busy("正在安装驱动 %d/%d：%s"
                          % (prog["i"], prog["n"], prog["cur"] or "…"))

        timer.timeout.connect(tick)
        timer.start(250)
        self.win.busy("正在从备份恢复驱动（0/%d）…" % len(infs))
        self.btn_drv_restore.setEnabled(False)
        self.btn_drv_backup.setEnabled(False)

        def done(r):
            timer.stop()
            timer.deleteLater()
            self.win.idle()
            self.btn_drv_restore.setEnabled(True)
            self.btn_drv_backup.setEnabled(True)
            res = r if isinstance(r, dict) else {}
            failed = res.get("failed") or []
            ok_n = int(res.get("done") or 0)
            msg = res.get("msg") or "恢复结束"
            if failed:
                msg += "\n\n失败 %d 个：\n" % len(failed) + "\n".join(
                    "· %s\n  %s" % (x.get("inf") or "?", (x.get("err") or "")[:80])
                    for x in failed[:8])
                if len(failed) > 8:
                    msg += "\n… 另有 %d 个未列出" % (len(failed) - 8)
            if ok_n:
                msg += "\n\n装回的驱动会立即生效；个别设备可能需要重启一次。"
            (info if ok_n else warn)(self, msg)
            # 装完重扫一遍驱动包列表：新装进去的 oemXX.inf 应该出现在表里
            if ok_n:
                self._loaded.discard(3)
                self.scan_drv()

        def fail(m):
            timer.stop()
            timer.deleteLater()
            self.win.idle()
            self.btn_drv_restore.setEnabled(True)
            self.btn_drv_backup.setEnabled(True)
            warn(self, "恢复驱动失败：%s" % m)

        Tasks.run(self, lambda: S.driver_restore(dest, on_each=on_each),
                  done, on_fail=fail)

    def scan_drv(self):
        """枚举已安装驱动包（`pnputil /enum-drivers`，只读）。"""
        self.drv_n.setText("正在枚举…")
        self.win.busy("正在枚举驱动包…")

        def work():
            from services import drivers as D
            return D.enum_drivers()

        def done(items):
            self.win.idle()
            self._drv = items or []
            if not self._drv:
                # 说清为什么空 —— 别让人以为"本机没装驱动"
                self.drv_n.setText("读取失败（pnputil 无输出）")
                return
            from services import drivers as D
            self.cb_drv_cls.blockSignals(True)
            self.cb_drv_cls.clear()
            self.cb_drv_cls.addItem("全部类名", "")
            for c, n in D.driver_summary(self._drv):
                self.cb_drv_cls.addItem("%s（%d）" % (c, n), c)
            self.cb_drv_cls.blockSignals(False)
            self._fill_drv()

        Tasks.run(self, work, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "读取驱动包失败", m))[1])

    def _fill_drv(self):
        rows = getattr(self, "_drv", []) or []
        want = (self.cb_drv_cls.currentData() or "") if hasattr(self, "cb_drv_cls") else ""
        if want:
            rows = [x for x in rows if (x.get("class_name") or "未知") == want]
        fill_table(self.tb_drv, [[x.get("published") or "", x.get("original") or "",
                                   x.get("provider") or "", x.get("class_name") or "",
                                   x.get("version") or "", x.get("signer") or ""]
                                 for x in rows])
        self.tb_drv.setColumnWidth(0, 110)
        self.tb_drv.setColumnWidth(1, 250)
        self.tb_drv.setColumnWidth(2, 150)
        self.tb_drv.setColumnWidth(3, 110)
        self.tb_drv.setColumnWidth(4, 150)
        total = len(getattr(self, "_drv", []) or [])
        self.drv_n.setText("%d / %d 个" % (len(rows), total))

    # ---------- 程序组件 ----------
    def _reload_tab(self):
        """强制重扫**当前页签**。

        ⚠️ 不能用 `refresh()` 代替：它走的是「每个页签只加载一次」的懒加载逻辑
        （`_on_tab` 里查 `_loaded`），**操作完成后不会重读** —— 于是注册/注销
        组件后列表也不变，用户会以为「操作没生效」。这里先清标记再重扫。
        """
        loaded = getattr(self, "_loaded", None)
        if loaded is not None:
            loaded.discard(self.tabs.currentIndex())
        self._on_tab()

    def scan_comp(self):
        self.pill_comp.setText("扫描中…")
        include_sys = self.cb_comp_sys.isChecked()

        def job():
            return S.list_components(cap=2500, include_system=include_sys)
        Tasks.run(self, job, self._got_comp, ctl=self.ctl_comp,
                  on_fail=lambda m: self.pill_comp.setText("失败：%s" % m[:28]))

    def _got_comp(self, rows):
        self.comp = rows or []
        self._fill_comp()

    def _fill_comp(self):
        dark = self.win.dark
        self.tb_comp.setSortingEnabled(False)
        self.tb_comp.setRowCount(0)
        for c in self.comp:
            i = self.tb_comp.rowCount()
            self.tb_comp.insertRow(i)
            sysc = bool(c.get("sys"))
            chk = QTableWidgetItem()
            if sysc:
                # 系统组件不给勾 —— 误禁会搞坏 Office/浏览器/Shell
                chk.setFlags(Qt.ItemIsEnabled)
                chk.setToolTip("系统自带组件，不提供禁用（误禁会导致程序无法启动）")
            else:
                chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                chk.setCheckState(Qt.Unchecked)
            chk.setData(Qt.UserRole, c["clsid"])
            self.tb_comp.setItem(i, 0, chk)
            impl = c.get("impl") or ""
            exists = os.path.exists(os.path.expandvars(impl.split('"')[0])) if impl else False
            nm = SortItem(c.get("name") or "")
            nm.setFlags(nm.flags() & ~Qt.ItemIsEditable)
            nm.setForeground(QBrush(QColor(
                T.get_color("TEXT3" if sysc else "TEXT", dark))))
            tip = c["clsid"]
            if impl and not exists:
                tip += "\n实现文件已不存在：%s" % impl
            nm.setToolTip(tip)
            self.tb_comp.setItem(i, 1, nm)
            kt = SortItem({"inproc": "DLL", "local": "EXE"}.get(c.get("kind"), "?"))
            kt.setFlags(kt.flags() & ~Qt.ItemIsEditable)
            self.tb_comp.setItem(i, 2, kt)
            it = SortItem(impl or "（无实现路径）")
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            it.setForeground(QBrush(QColor(T.get_color("WARN" if impl and not exists
                                                      else "TEXT", dark))))
            it.setToolTip(impl)
            self.tb_comp.setItem(i, 3, it)
            self.tb_comp.setRowHeight(i, 28)
        self.tb_comp.setSortingEnabled(True)
        n_sys = len([x for x in self.comp if x.get("sys")])
        n_dead = len([x for x in self.comp
                      if x.get("impl") and not os.path.exists(
                          os.path.expandvars(x["impl"].split('"')[0]))])
        self.pill_comp.setText("%d 个%s · 实现文件已丢失 %d"
                               % (len(self.comp),
                                  "（含系统 %d）" % n_sys if n_sys else "", n_dead))
        self._sync_comp()

    def _on_comp_item_changed(self, it):
        if it.column() == 0:
            self._sync_comp()

    def _sel_comp(self):
        out = []
        for r in range(self.tb_comp.rowCount()):
            it = self.tb_comp.item(r, 0)
            if it is not None and it.checkState() == Qt.Checked:
                cid = it.data(Qt.UserRole)
                c = next((x for x in self.comp if x["clsid"] == cid), None)
                if c:
                    out.append(c)
        return out

    def _check_comp(self, on):
        state = Qt.Checked if on else Qt.Unchecked
        for r in range(self.tb_comp.rowCount()):
            it = self.tb_comp.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
                it.setCheckState(state)
        self._sync_comp()

    def _sync_comp(self):
        n = len(self._sel_comp())
        self.lb_comp.setText("已选 %d 个组件" % n if n else "未选择任何项")

    def disable_comp(self):
        sel = self._sel_comp()
        if not sel:
            return info(self, "请先勾选要禁用的组件。")
        if not self.win.admin_mode:
            return self._need_admin()
        if not confirm(self, "确认禁用组件",
                       "即将禁用 %d 个组件：\n\n%s\n\n"
                       "禁用方式是把注册项整棵搬到 HKCU 影子区（不是删除），"
                       "随时可在同一页点「还原所选」恢复。\n"
                       "禁用后如果发现某程序打不开，先还原它。"
                       % (len(sel), "\n".join("· " + x["name"][:40] for x in sel[:8])),
                       danger=True):
            return
        self.win.busy("正在禁用 %d 个组件…" % len(sel))
        Tasks.run(self, lambda: [S.disable_component(x["clsid"]) for x in sel],
                  lambda r: (self.win.idle(), self._done_comp(r, "禁用"))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, "禁用失败：" + m))[1])

    def enable_comp(self):
        sel = self._sel_comp()
        if not sel:
            return info(self, "请先勾选要还原的组件。")
        self.win.busy("正在还原 %d 个组件…" % len(sel))
        Tasks.run(self, lambda: [S.disable_component(x["clsid"], enable=True)
                                 for x in sel],
                  lambda r: (self.win.idle(), self._done_comp(r, "还原"))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, "还原失败：" + m))[1])

    def _done_comp(self, results, verb):
        ok = sum(1 for x in (results or []) if x.get("ok"))
        bad = [x for x in (results or []) if not x.get("ok")]
        self.sess_invalidate("comp")
        self.win.idle()
        lines = ["成功 %d / %d" % (ok, len(results or []))]
        for x in bad[:6]:
            lines.append("失败：%s" % (x.get("msg") or "")[:70])
        # 先刷新再弹窗：模态会阻塞事件循环。
        # 用 _reload_tab 而不是 refresh —— 后者不会重扫（见 _reload_tab 的说明）。
        self._reload_tab()
        info(self, "%s完成" % verb, "\n".join(lines))

    # ---------- 浏览器扩展 ----------
    def scan_ext(self):
        self.pill_ext.setText("扫描中…")
        Tasks.run(self, S.list_browser_extensions, self._got_ext,
                  ctl=self.ctl_ext,
                  on_fail=lambda m: self.pill_ext.setText("失败：%s" % m[:28]))

    def _got_ext(self, rows):
        self.exts = rows or []
        dark = self.win.dark
        self.tb_ext.setSortingEnabled(False)
        self.tb_ext.setRowCount(0)
        for e in self.exts:
            i = self.tb_ext.rowCount()
            self.tb_ext.insertRow(i)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Checked)      # 只作标记用，本页无批量写操作
            self.tb_ext.setItem(i, 0, chk)
            for col, val in ((1, e.get("browser") or ""), (2, e.get("name") or ""),
                             (3, e.get("version") or ""),
                             (5, fmt_bytes(e.get("size") or 0))):
                it = SortItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                self.tb_ext.setItem(i, col, it)
            en = e.get("enabled")
            st = "已启用" if en else ("已停用" if en is False else "未知")
            si = SortItem(st)
            si.setFlags(si.flags() & ~Qt.ItemIsEditable)
            si.setForeground(QBrush(QColor(
                T.get_color("OK" if en else ("TEXT3" if en is None else "WARN"),
                            dark))))
            self.tb_ext.setItem(i, 4, si)
            perms = "、".join(e.get("perm") or []) or "—"
            pi = SortItem(perms)
            pi.setFlags(pi.flags() & ~Qt.ItemIsEditable)
            pi.setToolTip((e.get("desc") or "") + "\n\n权限：" + perms)
            self.tb_ext.setItem(i, 6, pi)
            self.tb_ext.item(i, 2).setData(Qt.UserRole, e.get("path") or "")
            self.tb_ext.setRowHeight(i, 30)
        self.tb_ext.setSortingEnabled(True)
        by = {}
        for e in self.exts:
            by[e.get("browser") or "?"] = by.get(e.get("browser") or "?", 0) + 1
        self.pill_ext.setText("%d 个 · %s" % (
            len(self.exts), " ".join("%s %d" % kv for kv in sorted(by.items()))))

    def _cur_ext(self):
        r = self.tb_ext.currentRow()
        if r < 0 or r >= self.tb_ext.rowCount():
            return None
        it = self.tb_ext.item(r, 2)
        return (it.data(Qt.UserRole) if it else "") or ""

    def open_ext_dir(self):
        p = self._cur_ext()
        if not p or not os.path.isdir(p):
            return info(self, "请先在列表里选中一个扩展。")
        S.open_dir(p)

    # ---------- 文件校验 ----------
    def add_files(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "选择要校验的文件")
        if not fs:
            return
        for f in fs:
            if f not in self._fv_files:
                self._fv_files.append(f)
        self._fill_fv()

    def add_cur_exe(self):
        """把当前正在运行的程序加进来（常用于自查可疑进程）。"""
        self._fv_files = [sys.executable]
        self._fill_fv()

    def _clear_files(self):
        self._fv_files = []
        self._fill_fv()

    def _fill_fv(self):
        self.tb_fv.setSortingEnabled(False)
        self.tb_fv.setRowCount(0)
        dark = self.win.dark
        for p in self._fv_files:
            i = self.tb_fv.rowCount()
            self.tb_fv.insertRow(i)
            nm = os.path.basename(p)
            for col, val in ((0, nm), (1, ""), (2, ""), (3, "待校验"), (4, "")):
                it = SortItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(p if col == 0 else str(val))
                self.tb_fv.setItem(i, col, it)
            self.tb_fv.item(i, 0).setData(Qt.UserRole, p)
            self.tb_fv.setRowHeight(i, 30)
        self.tb_fv.setSortingEnabled(True)
        self.pill_fv.setText("%d 个待校验" % len(self._fv_files))

    def do_verify(self):
        if not self._fv_files:
            return info(self, "请先添加要校验的文件。")
        algo = self.cb_algo.currentData() or "sha256"
        files = list(self._fv_files)
        self.win.busy("正在计算哈希并校验签名…")
        Tasks.run(self, lambda: S.file_verify(files, algo),
                  lambda rows: (self.win.idle(), self._got_fv(rows))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, "校验失败：" + m))[1])

    def _got_fv(self, rows):
        dark = self.win.dark
        for i, r in enumerate(rows or []):
            if i >= self.tb_fv.rowCount():
                break
            self.tb_fv.item(i, 1).setText(fmt_bytes(r.get("size") or 0))
            self.tb_fv.item(i, 2).setText((r.get("hash") or "")[:32])
            st = r.get("sign") or ""
            self.tb_fv.item(i, 3).setText(st)
            self.tb_fv.item(i, 3).setForeground(QBrush(QColor(
                T.get_color({"已签名": "OK", "签名无效": "ERR",
                             "不受信任": "ERR", "未签名": "WARN"}.get(st, "TEXT3"),
                            dark))))
            self.tb_fv.item(i, 4).setText((r.get("signer") or "")[:40])
            self.tb_fv.item(i, 4).setToolTip(r.get("signer") or "")
        n = len(rows or [])
        bad = len([r for r in (rows or []) if r.get("sign") == "签名无效"])
        self.pill_fv.setText("已校验 %d 个%s" % (n, " · 签名异常 %d" % bad if bad else ""))

    def refresh(self):
        """进页时不自动重扫（枚举注册表/磁盘都慢），由各页签自己触发。"""
        self._on_tab()
