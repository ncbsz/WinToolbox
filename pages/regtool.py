# -*- coding: utf-8 -*-
"""注册表清理页面。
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

from pages._common import MultiPick

class RegistryToolsPage(Page):
    """注册表工具（注册表清理 / 右键菜单管理 / 备份与还原 / 快捷方式修复）。

    铁律与残留清理一致：**扫描只读**；任何删除都先导出 .reg 备份，备份失败直接拒绝；
    删除后回读复核。低置信项（weak）默认不勾。

    「备份与还原」页放**系统还原点**（系统级快照）；本工具产生的 .reg 操作备份
    挪到了设置页（那是配置存档，和系统快照不是一回事）。
    """

    title = "注册表清理"

    KIND_CN = {
        "invalid_filetype": "无效文件关联",
        "invalid_filetype_openwith": "候选打开方式（未注册）",
        "invalid_appid": "无效 AppID 引用",
        "invalid_typelib": "无效 TypeLib 引用",
        "invalid_proxystub": "无效代理存根",
        "invalid_com_server": "COM 组件文件丢失",
        "invalid_shellex": "无效菜单扩展",
        "invalid_apppath": "无效应用路径",
        "invalid_sound": "无效声音事件",
        "invalid_font": "无效字体登记",
        "invalid_shareddll": "无效共享 DLL",
        "invalid_installer": "无效安装信息",
        "invalid_service": "无效服务",
        "invalid_startup": "无效启动项",
        "invalid_autostart": "无效自启动位置",
        "invalid_com_cat": "无效组件类别",
        "invalid_protocol": "无效协议处理器",
        "invalid_interface": "无效 COM 接口",
        "invalid_history": "无效历史记录",
        "invalid_firewall": "无效防火墙规则",
        "invalid_muicache": "无效显示名缓存",
    }

    def __init__(self, win):
        super().__init__(win)
        self.issues = []
        self.cm_rows = []
        self.cm_off = []
        self.lnk_rows = []
        self.rps = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        self.tabs = QTabWidget()
        # 允许压缩：QTabWidget 的内容最小宽会随标签页里的表格/长文本变大，
        # 反过来把整页顶宽（800×600 下 software/tools/regtool 三页因此溢 92/47/22px）。
        # 设为 Ignored 后它跟着页面宽度走，内部表格自己出横向滚动条。
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.tabs.setMinimumWidth(0)
        root.addWidget(self.tabs, 1)
        self.tabs.addTab(self._build_issues(), "无效项清理")
        self.tabs.addTab(self._build_cm(), "右键菜单管理")
        self.tabs.addTab(self._build_restore(), "备份与还原")
        self.tabs.addTab(self._build_lnk(), "快捷方式修复")
        self._bk_tabs_loaded = set()
        # 切到「备份与还原」就重读一次 —— 还原点列表只跑一条 PowerShell（~1s），
        # 不重读的话用户切页签看到的可能是上次留下的空表。
        self.tabs.currentChanged.connect(self._on_tab)
        self._on_tab(0)

    def _on_tab(self, ix):
        """首次切到某个页签时才加载（扫描都不快，别在构造时全跑）。

        ⚠️ `addTab` 会**立刻**触发 `currentChanged`，早于 `__init__` 末尾 ——
        所以 `_bk_tabs_loaded` 要提前建好，且不能假设属性已存在。
        """
        loaded = getattr(self, "_bk_tabs_loaded", None)
        if loaded is None:
            loaded = self._bk_tabs_loaded = set()
        if ix == 2 and 2 not in loaded:
            loaded.add(2)
            self.scan_rp()

    def _reload_tab(self):
        """强制重扫**当前页签**。
        """
        loaded = getattr(self, "_bk_tabs_loaded", None)
        if loaded is not None:
            loaded.discard(self.tabs.currentIndex())
        self._on_tab(self.tabs.currentIndex())

    def _build_issues(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        self.btn_issue_scan = btn("开始扫描", "Primary")
        bar.addWidget(self.btn_issue_scan)
        self.ctl_issue = ScanCtl(self.btn_issue_scan,
                                 lambda *_: self.scan_issues())
        bar.addWidget(QLabel("每类最多列出"))
        self.cb_issue_per = QComboBox()
        self.cb_issue_per.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        for label, val in (("200 条", 200), ("400 条", 400), ("1000 条", 1000),
                           ("不限", 0)):
            self.cb_issue_per.addItem(label, val)
        self.cb_issue_per.setCurrentIndex(1)
        self.cb_issue_per.setToolTip(
            "按类限量，避免某一类刷屏把别的类挤掉。选「不限」则不截断；"
            "只勾一个小类时也会**自动放开**上限（选了某一类就该看到它的全部）。"
            "真的触顶时，结果区会明确写出来。")
        bar.addWidget(self.cb_issue_per)
        bar.addStretch(1)
        self.pill_issue = pill("未扫描", "")
        bar.addWidget(self.pill_issue)
        v.addLayout(bar)
        # 「读没读全」的如实提示：截断了 / 枚举被上限卡住，都在这里写明。
        # （旧版把上限藏在上面那个下拉的 tooltip 里，结果区毫无提示 ——
        #   用户指着 400 条问「怎么不是全部」。）
        self.lb_issue_trunc = QLabel("")
        self.lb_issue_trunc.setObjectName("Muted")
        self.lb_issue_trunc.setWordWrap(True)
        self.lb_issue_trunc.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lb_issue_trunc.setVisible(False)
        v.addWidget(self.lb_issue_trunc)

        # 扫描范围：先勾要查的小类，再扫 —— 全量一把梭既慢又会让某一类刷屏
        f0, b0 = card("扫描范围")
        g = QGridLayout()
        g.setHorizontalSpacing(18)
        g.setVerticalSpacing(6)
        self.issue_cats = {}
        for k, (cid, name, desc, dflt, risk) in enumerate(S.REG_CATEGORIES):
            low = (risk == "weak")
            cb = QCheckBox(name + ("（低置信）" if low else ""))
            # ⚠️ 初始**全勾**（不是只勾 dflt 那 12 类）：扫不扫、勾不勾是两件事。
            # 曾经默认只扫 12 类，结果 931 项（防火墙 863 / COM 接口 68 / MUI 54…）
            # 压根不出现在列表里，用户以为「扫描不全」（实际是没扫）。
            # 「低置信」只影响**单项是否默认打勾**（`weak` → 不勾），不影响扫不扫。
            # 想快/保守就点「只勾推荐的」回到 12 类。
            cb.setChecked(True)
            cb.setToolTip(desc + ("\n\n低置信：默认勾选扫描，但结果里的条目默认不勾\n"
                                 "（确认用途后再逐项勾选）" if low else ""))
            # 手动勾选也要更新计数，否则「已勾选 N / 18」会停在预设那一刻的数字
            cb.toggled.connect(lambda _v: self._issue_cats_sync())
            g.addWidget(cb, k // 2, k % 2)
            self.issue_cats[cid] = cb
        b0.addLayout(g)
        rc = QHBoxLayout()
        for label, mode in (("只勾推荐的", "recommend"), ("全选", "all"),
                            ("全不选", "none"), ("反选", "invert")):
            rc.addWidget(btn(label, on_click=lambda _=0, m=mode:
                             self.issue_cat_preset(m)))
        rc.addStretch(1)
        self.lb_issue_cat = QLabel("")
        self.lb_issue_cat.setObjectName("Muted")
        rc.addWidget(self.lb_issue_cat)
        b0.addLayout(rc)
        v.addWidget(f0)

        # 结果区：可按分类过滤，清理只作用于**当前列表里勾选**的项
        bar2 = QHBoxLayout()
        bar2.addWidget(QLabel("只显示分类"))
        # ⚠️ 用 MultiPick（多选下拉）而不是 QComboBox —— 后者天生单选，
        # 18 个分类时想同时看「COM + 文件类型」就得把其余 16 个取消选择，
        # 交互成本高得离谱。留空 = 全部。
        self.mp_issue_cat = MultiPick(self.win.dark,
                                      on_change=self._render_issues)
        bar2.addWidget(self.mp_issue_cat.btn)
        bar2.addStretch(1)
        self.lb_issue_show = QLabel("")
        self.lb_issue_show.setObjectName("Muted")
        bar2.addWidget(self.lb_issue_show)
        v.addLayout(bar2)
        v.addWidget(notice(
            "先勾小类再扫描，扫完可以「按分类」同时看多个分类；"
            "「清理勾选项」只处理当前列表里勾上的项。"
            "删除前自动导出 .reg 备份，备份失败就不删。", "info"))
        f, box = card("无效注册表项")
        # 折叠低置信项：实测 1171 项里 1093 项是低置信（默认不打勾、不参与批量
        # 清理），全展开会把真正该处理的那 78 项淹掉。默认折叠，想看全就取消勾选。
        _fh = QHBoxLayout()
        self.cb_fold = QCheckBox("折叠低置信项")
        self.cb_fold.setChecked(True)
        self.cb_fold.setToolTip("低置信项数量大、删除有风险，默认不勾也不参与批量清理；\n"
                                "取消勾选可逐条查看（会很长）")
        self.cb_fold.toggled.connect(lambda _v: self._render_issues())
        _fh.addWidget(self.cb_fold)
        self.lb_fold = QLabel("")
        self.lb_fold.setObjectName("Muted")
        _fh.addWidget(self.lb_fold, 1)
        box.addLayout(_fh)
        self.tb_issue = make_table(["", "分类", "类型", "位置", "值", "说明"],
                                   sortable=True)
        attach_reveal(self.tb_issue, lambda t, r: t.item(r, 3).text())
        self.tb_issue.setColumnWidth(0, 34)
        self.tb_issue.itemChanged.connect(self._on_issue_check)
        self.tb_issue.set_empty_text("还没有扫描结果 —— 选好分类后点上方「扫描无效项」")
        box.addWidget(self.tb_issue, 1)
        v.addWidget(f, 1)
        hb = QHBoxLayout()
        self.btn_issue_clean = btn("清理勾选项", "Danger", on_click=self.clean_issues)
        self.btn_issue_clean.setEnabled(False)
        hb.addWidget(self.btn_issue_clean)
        self.btn_issue_all = select_all_button(self.tb_issue,
                                              on_changed=self._issue_sel)
        hb.addWidget(self.btn_issue_all)
        # 导出报告：**只读**操作，只把检测结果摊成一份 HTML，不删任何东西
        self.btn_issue_export = btn("导出报告", on_click=self.export_issue_report)
        self.btn_issue_export.setToolTip(
            "把当前扫描结果导出成单文件 HTML（可直接打印成 PDF）\n"
            "只列出检测结果，不做任何删除")
        hb.addWidget(self.btn_issue_export)
        hb.addStretch(1)
        self.lb_issue = QLabel("")
        self.lb_issue.setObjectName("Muted")
        hb.addWidget(self.lb_issue)
        v.addLayout(hb)
        self._issue_per = 400
        self._issue_stats = {}         # 上一次扫描的「读没读全」实情（server 回填）
        self._issue_auto_wide = False  # 上次扫描是否因「只勾 1 类」自动放开了上限
        self._issue_cats_sync()
        return w

    def issue_cat_preset(self, mode):
        """扫描范围的快捷勾选：只勾推荐 / 全选 / 全不选 / 反选。
        """
        cur = {cid: bool(cb.isChecked()) for cid, cb in self.issue_cats.items()}
        if mode == "invert":
            want = {cid: not v for cid, v in cur.items()}
            # 反选后一个都没勾 → 扫不了，直接把「推荐」那组填回去更有用
            if not any(want.values()):
                want = {cid: bool(dflt) for cid, _n, _d, dflt, _r
                        in S.REG_CATEGORIES}
        elif mode == "all":
            want = {cid: True for cid in self.issue_cats}
        elif mode == "none":
            want = {cid: False for cid in self.issue_cats}
        else:                                          # recommend（默认）
            want = {cid: bool(dflt) for cid, _n, _d, dflt, _r
                    in S.REG_CATEGORIES}
        for cid in self.issue_cats:
            cb = self.issue_cats[cid]
            if cb:
                cb.setChecked(want[cid])
        self._issue_cats_sync()

    def _issue_cats_sync(self):
        # ⚠️ 现在由每个勾选框的 `toggled` 直接触发，而勾选框是在
        # `lb_issue_cat` **创建之前**就setChecked 的 —— 顺序上安全，
        # 但加个 getattr 兜底更稳（构造中途真被调到也不会 AttributeError）。
        n = sum(1 for cb in self.issue_cats.values() if cb.isChecked())
        lb = getattr(self, "lb_issue_cat", None)
        if lb is None:
            return
        lb.setText("已勾选 %d / %d 类" % (n, len(self.issue_cats)))
        if n == 0:
            lb.setText("⚠ 一个都没勾 —— 点「开始扫描」会提示先选几类")
        elif n == len(self.issue_cats):
            lb.setText("已勾选 全部 %d 类（会比较慢，且低置信类也在内）" % n)

    def scan_issues(self):
        picks = [cid for cid, cb in self.issue_cats.items() if cb.isChecked()]
        if not picks:
            return info(self, "没有勾选任何扫描范围",
                        "至少勾一个小类再点「开始扫描」。")
        per = self.cb_issue_per.currentData()
        per = 400 if per is None else int(per)
        # 只勾一个小类 → 自动放开上限。选了某一类就该看到它的**全部**，
        # 而不是被 400 条截掉（用户 2026-10-12 的原话就是这个）。
        # 自动放宽会在结果区写明，不是偷偷改。
        auto_wide = len(picks) == 1 and per > 0
        if auto_wide:
            per = 0
        self._issue_per = per
        self._issue_stats = {}
        self._issue_auto_wide = auto_wide
        lb_t = getattr(self, "lb_issue_trunc", None)
        if lb_t is not None:
            lb_t.setVisible(False)
        self.win.busy("正在扫描 %d 类无效注册表项…" % len(picks))
        self.tb_issue.setRowCount(0)
        self.issues = []
        self.pill_issue.setText("扫描中…")
        self._issue_cats_sync()

        stats = {}                     # 出参：回填「读没读全」的实情

        def done(r):
            self.win.idle()
            self.issues = list(r or [])
            for x in self.issues:
                # 低置信项 / 受系统保护项（管理员也删不掉）都默认不勾
                x["_checked"] = not bool(x.get("weak")) and not bool(x.get("protected"))
            self._issue_stats = dict(stats)
            self._fill_issue_cat()
            self._render_issues()
            self._show_issue_trunc(stats)
            if not self.issues:
                info(self, "这几类里没有发现无效项。",
                     "可以换几类再扫，或勾上低置信的分类（它们数量多、风险也高）。")

        Tasks.run(self, lambda: S.registry_issues_scan(
            kinds=picks, per_cat=per, should_stop=self.ctl_issue.stop_flag,
            stats=stats),
            done, ctl=self.ctl_issue, on_fail=lambda m: (self.win.idle(), warn(self, "扫描失败", m))[1])

    def _show_issue_trunc(self, stats):
        """把「没读全 / 没勾选」如实写在结果区 —— 绝不能让用户以为这就是全部。
        """
        lb = getattr(self, "lb_issue_trunc", None)
        if lb is None:
            return
        s = stats or {}
        msgs_warn = []                   # 原有三类警告（capped / truncated / enum_trunc）
        msgs_info = []                   # 新增：未勾选分类 / 自动放宽上限（中性提示）
        if getattr(self, "_issue_auto_wide", False):
            msgs_info.append("本次只勾了 1 类 → 已<b>自动放开</b>「每类最多列出」上限，"
                             "列出该类的全部条目。")
        caps = s.get("capped_cats") or {}
        if caps:
            names = "、".join("%s(%d)" % (S.REG_CAT_NAMES.get(c, c), n)
                              for c, n in list(caps.items())[:6])
            # 上限值可能为 0（不限）—— 那种情况下 server 不会报 capped，
            # 但这里也兜一手，免得印出「正好卡在上限 0」这种怪话。
            lim_txt = s.get("per_cat") if s.get("per_cat") else "不限"
            msgs_warn.append("⚠ 以下分类<b>正好卡在上限 %s</b>，实际数量只多不少：%s —— "
                             "把「每类最多列出」设为「不限」再扫一次可看全。"
                             % (lim_txt, names))
        if s.get("truncated"):
            msgs_warn.append("⚠ 共扫到 %s 条，超过全局上限 %s，只显示了前 %s 条 —— "
                             "建议少勾几类再扫。" % (s.get("total"), s.get("cap"),
                                                 s.get("shown")))
        en = s.get("enum_trunc") or []
        if en:
            where = "、".join(str(x.get("where")) for x in en[:3])
            # `_SCAN_TRUNC_MAX` 是**记录条数上限**，不是「真实截断处数」。
            # 记满时就只写得出 200 条，文案必须写「至少 200 处」，
            # 否则用户会把这当作精确值。
            _n_en = len(en)
            _more = "至少 " if _n_en >= S._SCAN_TRUNC_MAX else ""
            msgs_warn.append("⚠ %s%d 处枚举被读取上限卡住（如 %s…），"
                             "这些位置里可能还有没读到的项。"
                             % (_more, _n_en, where))
        sk = s.get("skipped_cats") or []
        if sk:
            msgs_info.append("另有 %d 个分类本次<b>没勾选</b>（%s%s），"
                             "它们里的项不在上面这 %d 项中 —— 想看请勾上再扫。"
                             % (len(sk),
                                "、".join(S.REG_CAT_NAMES.get(c, c) for c in sk[:3]),
                                "…" if len(sk) > 3 else "",
                                s.get("shown") or 0))
        _prot_n = sum(1 for x in (self.issues or []) if x.get("protected"))
        if _prot_n:
            msgs_info.append("有 %d 项<b>受系统保护</b>（Windows 组件，管理员也无权删除）"
                             "→ 已默认不勾，清理时会自动跳过，不会报错。" % _prot_n)
        if msgs_warn or msgs_info:
            c_warn = T.get_color("WARN", self.win.dark)
            c_info = T.get_color("TEXT2", self.win.dark)
            parts = []
            if msgs_warn:
                parts.append('<span style="color:%s;">%s</span>'
                             % (c_warn, "<br>".join(msgs_warn)))
            if msgs_info:
                parts.append('<span style="color:%s;">%s</span>'
                             % (c_info, "<br>".join(msgs_info)))
            lb.setText("<br>".join(parts))
            # 颜色写在 rich text 的 span 里（整段一个色会串色）；
            # 这里清掉行内样式，让 QLabel#Muted 的默认色兜底。
            lb.setStyleSheet("")
            lb.setVisible(True)
        else:
            lb.setVisible(False)

    def _fill_issue_cat(self):
        """按本次结果重建「分类」多选下拉（带各类条数）。

        ⚠️ `registry_issue_stats` 返回的是
        `(分类 id, 中文名, 条数, 其中可勾选条数)` —— 第 4 项是**可勾选数**
        （低置信项默认不勾），不是描述文案，别拿它当副文本。
        """
        self.mp_issue_cat.set_items(
            [(None, "全部", "不过滤（= 不勾任何具体分类）")]
            + [(cid, "%s（%d）" % (name, cnt),
                "%s\n共 %d 项，其中 %d 项默认已勾选（低置信 / 受系统保护项默认不勾）"
                % (S.REG_CAT_DESC.get(cid, ""), cnt, strong))
               for cid, name, cnt, strong in S.registry_issue_stats(self.issues)])

    def _render_issues(self):
        # MultiPick 语义：**空集合 = 全部**（与「不勾任何一项」等价）
        want = self.mp_issue_cat.picked()
        # 折叠低置信项（默认开）：1093/1171 是低置信，全展开把该处理的 78 项淹掉
        _cf = getattr(self, "cb_fold", None)
        fold = bool(_cf is not None and _cf.isChecked())
        t = self.tb_issue
        t.blockSignals(True)
        t.setSortingEnabled(False)
        t.setRowCount(0)
        shown = 0
        _fold_n = 0
        _fold_cats = {}
        for idx, x in enumerate(self.issues):
            if want and (x.get("cat") or "") not in want:
                continue
            weak = bool(x.get("weak"))
            protected = bool(x.get("protected"))
            if fold and weak:
                _fold_n += 1
                _cn = x.get("cat") or ""
                _fold_cats[_cn] = _fold_cats.get(_cn, 0) + 1
                continue
            i = t.rowCount()
            t.insertRow(i)
            # ⚠️ UserRole 只存**下标整数**：SortItem 排序后行号会变，
            # 存 dict 取回来还是拷贝（改不动原数据），状态会静默丢失。
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Checked if x.get("_checked") else Qt.Unchecked)
            chk.setData(Qt.UserRole, idx)
            chk.setToolTip("低置信项：默认不勾，确认它确实没用了再勾" if weak else
                           ("受系统保护（管理员也无权删除），默认不勾；清理时也会自动跳过"
                            if protected else ""))
            t.setItem(i, 0, chk)
            loc = "%s%s" % (x["hive"], x["path"])
            for col, val in ((1, S.REG_CAT_NAMES.get(x.get("cat"), x.get("cat") or "")),
                             (2, self.KIND_CN.get(x["kind"], x["kind"])),
                             (3, loc), (4, x.get("value") or "(默认)"),
                             (5, x.get("why") or "")):
                it = SortItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                if col == 1 and weak:
                    it.setForeground(QBrush(QColor(T.get_color("WARN", self.win.dark))))
                t.setItem(i, col, it)
            shown += 1
        t.setSortingEnabled(True)
        for col, wd in ((0, 34), (1, 160), (2, 130), (3, 320), (4, 140), (5, 360)):
            t.setColumnWidth(col, wd)
        t.blockSignals(False)
        # 折叠提示：必须说清「少了多少、都在哪几类」，否则用户会以为扫漏了
        # （这正是「感觉扫描不完」的另一种成因）。
        _lb = getattr(self, "lb_fold", None)
        if _lb is not None:
            if _fold_n:
                _top = "、".join("%s %d" % (S.REG_CAT_NAMES.get(c, c), n)
                                 for c, n in sorted(_fold_cats.items(),
                                                    key=lambda kv: -kv[1])[:3])
                _lb.setText("已折叠 %d 条低置信项（%s%s）—— 默认不勾、不参与批量清理"
                            % (_fold_n, _top, "…" if len(_fold_cats) > 3 else ""))
                _lb.setVisible(True)
            else:
                _lb.setVisible(False)
        # ⚠️ 别用 `cnt >= self._issue_per` 判「触顶」—— 选「不限」时 _issue_per=0，
        #    那样每个分类都会被误判成触顶。触顶实情由 server 的 stats 给出。
        caps = (getattr(self, "_issue_stats", {}) or {}).get("capped_cats") or {}
        over = [S.REG_CAT_NAMES.get(c, c) for c in caps]
        self.pill_issue.setText(
            "共 %d 项" % len(self.issues) +
            (" · %s 已达单类上限" % "、".join(over[:2]) if over else ""))
        self.lb_issue_show.setText("当前显示 %d 项%s"
                                   % (shown, "（已按分类过滤）" if want else ""))
        self.btn_issue_clean.setEnabled(bool(shown))
        if hasattr(self, "btn_issue_all"):
            self.btn_issue_all._refresh()
        self._issue_sel()

    def _on_issue_check(self, item):
        """勾选状态回写到 self.issues —— 筛选/排序重建表格后不会丢。"""
        if item.column() != 0:
            return
        idx = item.data(Qt.UserRole)
        if isinstance(idx, int) and 0 <= idx < len(self.issues):
            self.issues[idx]["_checked"] = (item.checkState() == Qt.Checked)
        self._issue_sel()

    def _issue_sel(self):
        if not hasattr(self, "lb_issue"):
            return
        n = 0
        for r in range(self.tb_issue.rowCount()):
            it = self.tb_issue.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                n += 1
        self.lb_issue.setText("当前列表已选 %d 项（每项都会先备份）" % n if n
                              else "当前列表未选择")

    def clean_issues(self):
        sel = []
        for r in range(self.tb_issue.rowCount()):
            it = self.tb_issue.item(r, 0)
            if not it or it.checkState() != Qt.Checked:
                continue
            idx = it.data(Qt.UserRole)
            if isinstance(idx, int) and 0 <= idx < len(self.issues):
                sel.append(self.issues[idx])
        if not sel:
            return info(self, "没有勾选任何项。")
        by = {}
        for x in sel:
            nm = S.REG_CAT_NAMES.get(x.get("cat"), "其它")
            by[nm] = by.get(nm, 0) + 1
        detail = "\n".join("· %s：%d 项" % (k, n)
                           for k, n in sorted(by.items(), key=lambda p: -p[1]))
        low = [x for x in sel if x.get("weak")]
        prot = [x for x in sel if x.get("protected")]
        extra = ""
        if low:
            extra += ("\n\n⚠️ 其中 %d 项属于<b>低置信</b>项（本来默认没勾）—— "
                      "删掉可能影响仍在使用的程序，请确认清楚。" % len(low))
        if prot:
            extra += ("\n\n· 其中 %d 项<b>受系统保护</b>（管理员也无权删除），"
                      "清理时会自动跳过。" % len(prot))
        if not confirm(self, "清理无效注册表项",
                       "将处理 %d 项，按分类：\n%s\n\n"
                       "每一项都会先导出 .reg 备份到 backup 目录，"
                       "<b>备份失败则不删除</b>，删完还会回读复核。%s"
                       % (len(sel), detail, extra), danger=True):
            return
        self.win.busy("正在清理（逐项备份并复核）…")

        def done(r):
            self.win.idle()
            res = r or []
            ok = [x for x in res if x.get("ok")]
            bad = [x for x in res if not x.get("ok")]
            # 撤销中心（1.6 / R05）：每条成功项都有一份独立的 .reg 备份
            # → 一条一个 `reg_file` undo 项。删成功的才记（备份失败的那条在
            # registry_issue_clean 里根本没删，没什么可还原的）。
            try:
                S.history_record(
                    "registry", "注册表清理 · %d 项" % len(ok), "注册表清理",
                    "、".join(sorted({x.get("cat") or "" for x in ok} - {""}))[:120],
                    [{"label": "%s%s" % ((x.get("path") or ""),
                                         ("\\" + x["value"]) if x.get("value") else ""),
                      "undo": {"type": "reg_file", "path": x["backup"]}}
                     for x in ok if x.get("backup")],
                    ok=len(ok), failed=len(bad))
            except Exception:
                pass        # 刻意静默：记账失败不能把"清理完成"的提示搞没
            self.scan_issues()
            # 结果按原因汇总（不把内部报错逐条堆给用户）：受系统保护 / 缺管理员 /
            # 已不存在都属正常跳过；只有备份失败、删除失败才列明细。
            msg = ("已清理 %d 项" % len(ok)) if ok else "没有清理任何项"
            if bad:
                groups = {}
                for x in bad:
                    groups.setdefault(x.get("reason") or "other", []).append(x)
                labels = (
                    ("protected", "受系统保护（管理员也无权删除），已自动跳过"),
                    ("no_admin", "需要管理员权限，请以管理员身份重新运行"),
                    ("gone", "已不存在，无需处理"),
                    ("backup", "备份失败，安全起见未删除"),
                    ("delete", "删除失败"),
                    ("other", "其它原因未处理"),
                )
                lines = []
                for k, lab in labels:
                    xs = groups.get(k) or []
                    if not xs:
                        continue
                    lines.append("· %s：%d 项" % (lab, len(xs)))
                    if k in ("backup", "delete", "other"):
                        for x in xs[:2]:
                            lines.append("    %s（%s）" % (
                                (x.get("why") or "")[:44], x.get("note") or ""))
                msg += "\n\n未处理 %d 项：\n%s" % (len(bad), "\n".join(lines))
            info(self, "清理结果", msg + "\n\n备份可在「备份还原中心」一键还原。")

        Tasks.run(self, lambda: S.registry_issue_clean(sel), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "清理失败", m))[1])

    def _issue_groups(self, items):
        """把条目按分类分组（保持首次出现的顺序，组内保持扫描顺序）。
        """
        order = []
        groups = {}
        for x in (items or []):
            cid = x.get("cat") or ""
            if cid not in groups:
                groups[cid] = []
                order.append(cid)
            groups[cid].append(x)
        return [(cid, S.REG_CAT_NAMES.get(cid, cid or "其它"), groups[cid])
                for cid in order]

    def export_issue_report(self):
        """把扫描结果导出成单文件 HTML（**只读**：不做任何删除 / 修改）。
        """
        items = list(getattr(self, "issues", None) or [])
        if not items:
            return info(self, "还没有可导出的结果",
                        "先点「开始扫描」，扫出条目后再导出报告。\n\n"
                        "导出是只读操作：只把结果摊成一份 HTML，不会删除任何东西。")
        checked = [x for x in items if x.get("_checked")]
        picked = items
        box = QMessageBox(self)
        box.setWindowTitle("导出注册表清理报告")
        box.setIcon(QMessageBox.Question)
        box.setText("要导出哪些项？")
        box.setInformativeText(
            "本次共扫描到 %d 项，当前勾选 %d 项。\n"
            "导出只是把检测结果写成 HTML，不会删除任何注册表项。"
            % (len(items), len(checked)))
        b_all = box.addButton("导出全部 %d 项" % len(items),
                              QMessageBox.AcceptRole)
        b_sel = box.addButton("仅导出已勾选 %d 项" % len(checked),
                              QMessageBox.ActionRole)
        b_no = box.addButton("取消", QMessageBox.RejectRole)
        if not checked:
            # 一项都没勾时这个按钮点了也没内容，直接禁掉（不隐藏：位置上还是有它，
            # 用户能看出「是因为没勾选」而不是「这个功能没做」）
            b_sel.setEnabled(False)
        _center_dialog(box)
        box.exec()
        hit = box.clickedButton()
        box.deleteLater()
        if hit is None or hit is b_no:
            return
        if hit is b_sel:
            if not checked:
                return info(self, "没有勾选任何项",
                            "先在列表里勾几项，或用「全选」按钮，再导出。")
            picked = checked
        elif hit is not b_all:
            return
        try:
            _dir = S.DATA_ROOT if os.path.isdir(getattr(S, "DATA_ROOT", "")) else ""
            if not _dir:
                _dir = os.path.join(os.path.expanduser("~"), "Desktop")
                if not os.path.isdir(_dir):
                    _dir = os.path.expanduser("~")
            _name = "注册表清理报告-%s.html" % time.strftime("%Y%m%d-%H%M")
            path, _f = QFileDialog.getSaveFileName(
                self, "导出注册表清理报告", os.path.join(_dir, _name),
                "HTML 报告 (*.html)")
        except Exception:
            return
        if not path:
            return
        try:
            _text = self._issue_report_html(picked, len(items))
            with open(path, "w", encoding="utf-8") as f:
                f.write(_text)
        except OSError as e:
            return warn(self, "导出失败", "写入文件失败：\n%s" % e)
        if confirm(self, "报告已导出",
                   "已保存到：\n%s\n\n共 %d 项。可以直接用浏览器打开，"
                   "或按 Ctrl+P 打印成 PDF。\n\n现在打开所在文件夹吗？"
                   % (path, len(picked))):
            S.open_dir(os.path.dirname(path))

    def _issue_report_html(self, items, total=None):
        """注册表清理报告 HTML（单文件、内联样式、打印友好）。
        """
        def esc(v):
            return html.escape(str(v if v not in (None, "") else "—"))

        groups = self._issue_groups(items)
        # 汇总行 + 分组表格
        summary = "".join(
            "<tr><th>%s</th><td>%d 项</td></tr>"
            % (esc(name), len(rows)) for _cid, name, rows in groups)
        body = []
        for cid, name, rows in groups:
            desc = S.REG_CAT_DESC.get(cid) or ""
            body.append(
                '<tr class="grp"><td colspan="6">%s（%d 项）%s</td></tr>'
                % (esc(name), len(rows),
                   ' <span class="gd">%s</span>' % esc(desc) if desc else ""))
            for x in rows:
                loc = "%s%s" % (x.get("hive") or "", x.get("path") or "")
                body.append(
                    "<tr><td>%s</td><td>%s</td><td class=\"mono\">%s</td>"
                    "<td class=\"mono\">%s</td><td>%s</td><td class=\"%s\">%s</td></tr>"
                    % (esc(name),
                       esc(self.KIND_CN.get(x.get("kind"), x.get("kind"))),
                       esc(loc), esc(x.get("value") or "(默认)"),
                       esc(x.get("why")),
                       "low" if x.get("weak") else "high",
                       "低置信" if x.get("weak") else "高置信"))
        rows_html = "".join(body) or '<tr><td colspan="6">没有条目</td></tr>'
        _sub = ""
        if total is not None and int(total) != len(items):
            _sub = ('<div class="mut">本报告只含其中 %d 项（全部扫描结果为 %d 项）。</div>'
                    % (len(items), int(total)))
        _css = """
body{font-family:"Segoe UI","Microsoft YaHei",sans-serif;background:#F5F7FA;color:#111;
     margin:0;padding:28px;line-height:1.55}
.wrap{max-width:1000px;margin:0 auto;background:#fff;border:1px solid #E3E8EF;
      border-radius:12px;padding:28px 30px}
h1{font-size:22px;margin:0 0 4px}
.mut{color:#6B7280;font-size:12px}
.card{border:1px solid #E3E8EF;border-radius:10px;padding:14px 16px;margin-top:18px}
.card h2{font-size:14px;margin:0 0 10px;color:#374151}
table{width:100%;border-collapse:collapse;font-size:12.5px}
thead th{text-align:left;color:#6B7280;font-weight:500;padding:6px 8px 6px 0;
         border-bottom:1px solid #E3E8EF;white-space:nowrap}
td{padding:6px 8px 6px 0;border-bottom:1px dashed #EEF2F7;vertical-align:top}
th{text-align:left;color:#6B7280;font-weight:500;padding:5px 0;width:190px;
   vertical-align:top}
td.mono{font-family:Consolas,monospace;word-break:break-all}
tr.grp td{background:#F5F7FA;font-weight:600;color:#111;padding:7px 10px}
.gd{font-weight:400;color:#6B7280;font-size:11.5px}
td.low{color:#B45309;white-space:nowrap}
td.high{color:#15803D;white-space:nowrap}
.note{background:#FFF8E6;border:1px solid #F5D98B;border-radius:8px;
      padding:10px 14px;margin-top:16px;font-size:13px}
footer{color:#9CA3AF;font-size:11px;margin-top:22px;text-align:center}
"""
        return """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>注册表清理报告</title><style>%s</style></head><body><div class="wrap">
<h1>注册表清理报告</h1>
<div class="mut">生成时间 %s · 计算机 %s · 共 %d 项</div>
%s
<div class="card"><h2>按分类汇总</h2><table>%s</table></div>
<div class="card"><h2>检测结果明细</h2><table>
<thead><tr><th>分类</th><th>项目</th><th>路径</th><th>值名</th>
<th>原因</th><th>置信</th></tr></thead><tbody>%s</tbody></table></div>
<div class="note"><b>注意</b>：本报告仅列出检测结果，
<b>删除操作请在软件内逐项确认</b>（每项删除前都会先导出 .reg 备份，备份失败则不删除）。</div>
<footer>本报告由 win系统工具箱 生成，全部为只读扫描结果；未修改系统任何设置。</footer>
</div></body></html>""" % (
            _css, time.strftime("%Y-%m-%d %H:%M"), esc(platform.node()),
            len(items), _sub, summary, rows_html)

    def _build_cm(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        self.btn_cm = btn("开始扫描", "Primary")
        bar.addWidget(self.btn_cm)
        self.ctl_cm = ScanCtl(self.btn_cm, lambda *_: self.scan_cm())
        self.ck_cm_sys = QCheckBox("显示系统自带项")
        bar.addWidget(self.ck_cm_sys)
        bar.addStretch(1)
        self.pill_cm = pill("未扫描", "")
        bar.addWidget(self.pill_cm)
        v.addLayout(bar)
        v.addWidget(notice(
            "禁用不是删除：项会搬到备份区，随时可在下面「已禁用」区还原。", "info"))
        f, box = card("已启用的右键菜单项")
        self.tb_cm = make_table(["", "范围", "名称", "显示名", "处理器 CLSID"], sortable=True)
        self.tb_cm.setColumnWidth(0, 34)
        self.tb_cm.itemChanged.connect(lambda *_: self._cm_sel())
        box.addWidget(self.tb_cm, 1)
        v.addWidget(f, 1)
        hb = QHBoxLayout()
        self.btn_cm_off = btn("禁用勾选项", "Danger", on_click=self.disable_cm)
        self.btn_cm_off.setEnabled(False)
        hb.addWidget(self.btn_cm_off)
        hb.addWidget(select_all_button(self.tb_cm, on_changed=self._cm_sel))
        hb.addStretch(1)
        self.lb_cm = QLabel("")
        self.lb_cm.setObjectName("Muted")
        hb.addWidget(self.lb_cm)
        v.addLayout(hb)
        f2, box2 = card("已禁用（可还原）")
        self.tb_cm_off = make_table(["", "范围", "名称", "显示名"], sortable=False)
        self.tb_cm_off.setColumnWidth(0, 34)
        self.tb_cm_off.itemChanged.connect(lambda *_: self._cm_off_sel())
        box2.addWidget(self.tb_cm_off)
        hb2 = QHBoxLayout()
        self.btn_cm_on = btn("还原勾选项", "Primary", on_click=self.enable_cm)
        self.btn_cm_on.setEnabled(False)
        hb2.addWidget(self.btn_cm_on)
        hb2.addWidget(btn("刷新已禁用列表", on_click=self.load_cm_off))
        self.lb_cm_off = QLabel("")
        self.lb_cm_off.setObjectName("Muted")
        hb2.addWidget(self.lb_cm_off)
        hb2.addStretch(1)
        v.addWidget(f2, 1)
        v.addLayout(hb2)
        return w

    def scan_cm(self):
        self.win.busy("正在枚举右键菜单项…")
        show_sys = self.ck_cm_sys.isChecked()

        def done(r):
            self.win.idle()
            self.cm_rows = r or []
            self._fill_cm()
            self.load_cm_off()
            self.pill_cm.setText("已启用 %d 项" % len(self.cm_rows))
            if not self.cm_rows:
                info(self, "没有找到第三方右键菜单项。")

        Tasks.run(self, lambda: S.context_menu_list(show_system=show_sys), done,
                  ctl=self.ctl_cm,
                  on_fail=lambda m: (self.win.idle(), warn(self, "扫描失败", m))[1])

    def _fill_cm(self):
        t = self.tb_cm
        t.blockSignals(True)
        t.setSortingEnabled(False)
        t.setRowCount(0)
        for x in self.cm_rows:
            i = t.rowCount()
            t.insertRow(i)
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            cb.setCheckState(Qt.Unchecked)
            cb.setData(Qt.UserRole, x)
            t.setItem(i, 0, cb)
            for col, val in ((1, x["scope"]), (2, x["name"]),
                             (3, x.get("display") or x["name"]),
                             (4, x.get("clsid") or "")):
                it = SortItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                if col == 4 and x.get("system"):
                    it.setForeground(QBrush(QColor(T.get_color("TEXT3", self.win.dark))))
                t.setItem(i, col, it)
        t.setSortingEnabled(True)
        t.setColumnWidth(1, 92)
        t.setColumnWidth(2, 220)
        t.setColumnWidth(3, 240)
        t.setColumnWidth(4, 300)
        t.blockSignals(False)
        self._cm_sel()

    def _cm_sel(self):
        if not hasattr(self, "lb_cm"):
            return
        n = sum(1 for r in range(self.tb_cm.rowCount())
                if self.tb_cm.item(r, 0) and self.tb_cm.item(r, 0).checkState() == Qt.Checked)
        self.lb_cm.setText("已选 %d 项" % n if n else "未选择")
        self.btn_cm_off.setEnabled(n > 0)

    def _cm_off_sel(self):
        n = sum(1 for r in range(self.tb_cm_off.rowCount())
                if self.tb_cm_off.item(r, 0) and self.tb_cm_off.item(r, 0).checkState() == Qt.Checked)
        if hasattr(self, "btn_cm_on"):
            self.btn_cm_on.setEnabled(n > 0)

    def load_cm_off(self):
        def done(r):
            self.cm_off = r or []
            t = self.tb_cm_off
            t.blockSignals(True)
            t.setRowCount(0)
            for x in self.cm_off:
                i = t.rowCount()
                t.insertRow(i)
                cb = QTableWidgetItem()
                cb.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                cb.setCheckState(Qt.Unchecked)
                cb.setData(Qt.UserRole, "%s|%s" % (x["scope"], x["name"]))
                t.setItem(i, 0, cb)
                for col, val in ((1, x["scope"]), (2, x["name"]), (3, x["display"])):
                    it = SortItem(str(val))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    t.setItem(i, col, it)
            t.blockSignals(False)
            self._cm_off_sel()

        Tasks.run(self, S.context_menu_disabled_list, done,
                  on_fail=lambda m: self.load_fail(
                      self.lb_cm_off, "已禁用项列表", m))

    def disable_cm(self):
        sel = [self.tb_cm.item(r, 0).data(Qt.UserRole)
               for r in range(self.tb_cm.rowCount())
               if self.tb_cm.item(r, 0) and self.tb_cm.item(r, 0).checkState() == Qt.Checked]
        sel = [x for x in sel if x]
        if not sel:
            return info(self, "没有勾选任何项。")
        if not confirm(self, "禁用右键菜单项",
                       "将禁用 %d 个右键菜单项：\n%s\n\n"
                       "只是搬到备份区（可一键还原），不会删除任何程序。"
                       % (len(sel), "\n".join("· " + x["name"] for x in sel[:12])), danger=True):
            return
        self.win.busy("正在禁用…")

        def done(r):
            self.win.idle()
            res = r or []
            ok = [x for x in res if x.get("ok")]
            self.scan_cm()
            info(self, "已禁用 %d 项%s" % (len(ok),
                                          "，%d 项失败" % (len(res) - len(ok)) if len(res) > len(ok) else ""))

        Tasks.run(self, lambda: S.context_menu_disable(sel), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "禁用失败", m))[1])

    def enable_cm(self):
        keys = [self.tb_cm_off.item(r, 0).data(Qt.UserRole)
                for r in range(self.tb_cm_off.rowCount())
                if self.tb_cm_off.item(r, 0) and self.tb_cm_off.item(r, 0).checkState() == Qt.Checked]
        keys = [k for k in keys if k]
        if not keys:
            return info(self, "没有勾选要还原的项。")
        self.win.busy("正在还原…")

        def done(r):
            self.win.idle()
            res = r or []
            ok = [x for x in res if x.get("ok")]
            self.scan_cm()
            info(self, "已还原 %d 项%s" % (len(ok),
                                          "，%d 项失败" % (len(res) - len(ok)) if len(res) > len(ok) else ""))

        Tasks.run(self, lambda: S.context_menu_enable(keys), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "还原失败", m))[1])

    def _build_restore(self):
        """系统还原点列表。
        """
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        self.btn_rp_refresh = btn("刷新列表", "Primary", on_click=self.scan_rp)
        bar.addWidget(self.btn_rp_refresh)
        bar.addWidget(btn("新建还原点", on_click=self.make_rp))
        bar.addStretch(1)
        self.pill_rp = pill("未扫描", self.win)
        bar.addWidget(self.pill_rp)
        v.addLayout(bar)
        v.addWidget(notice(
            "需管理员，且系统保护必须已开启（Win10/11 默认关闭）。"
            "删除不可撤销；最早的那个不允许删。", "info"))
        f, box = card("系统还原点")
        self.tb_rp = make_table(["", "描述", "类型", "创建时间"], sortable=True)
        self.tb_rp.setColumnWidth(0, 34)
        self.tb_rp.setColumnWidth(1, 420)
        self.tb_rp.setColumnWidth(2, 72)
        box.addWidget(self.tb_rp, 1)
        v.addWidget(f, 1)
        hb = QHBoxLayout()
        self.lb_rp = QLabel("还原点默认不勾选 —— 删除不可撤销，且不能删最早的那个")
        self.lb_rp.setObjectName("Muted")
        hb.addWidget(self.lb_rp)
        hb.addStretch(1)
        self.btn_rp_del = btn("删除所选", "Danger", on_click=self.del_rp)
        self.btn_rp_del.setEnabled(False)
        hb.addWidget(self.btn_rp_del)
        hb.addWidget(select_all_button(self.tb_rp, on_changed=self._rp_sel))
        v.addLayout(hb)
        return w

    def scan_rp(self):
        self.pill_rp.setText("读取中…")
        Tasks.run(self, S.list_restore_points, self._got_rp,
                  on_fail=lambda m: self.pill_rp.setText("失败：%s" % m[:28]))

    def _got_rp(self, rows):
        self.rps = rows or []
        self.tb_rp.setSortingEnabled(False)
        self.tb_rp.setRowCount(0)
        for p in self.rps:
            i = self.tb_rp.rowCount()
            self.tb_rp.insertRow(i)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Unchecked)      # 删除不可撤销 → 默认全不勾
            chk.setData(Qt.UserRole, p["seq"])
            self.tb_rp.setItem(i, 0, chk)
            for col, val in ((1, p.get("desc") or ""), (2, p.get("type") or ""),
                             (3, p.get("raw_date") or "")):
                it = SortItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                self.tb_rp.setItem(i, col, it)
            self.tb_rp.setRowHeight(i, 28)
        self.tb_rp.setSortingEnabled(True)
        if self.rps:
            self.pill_rp.setText("%d 个还原点" % len(self.rps))
            self.pill_rp.setObjectName("Pill")
        elif not self.win.admin_mode:
            # 非管理员下 Get-ComputerRestorePoint 返回 Access denied，服务端拿不到
            # 结果就返回空 —— 直接显示「0 个还原点」是误导（其实是有、但读不到）。
            self.pill_rp.setText("需要管理员权限才能读取")
            self.pill_rp.setObjectName("PillWarn")
        else:
            self.pill_rp.setText("未发现还原点（系统保护可能未开启）")
            self.pill_rp.setObjectName("PillWarn")
        self.pill_rp.style().unpolish(self.pill_rp)
        self.pill_rp.style().polish(self.pill_rp)
        self._rp_sel()

    def _rp_sel(self):
        if not hasattr(self, "btn_rp_del"):
            return
        n = sum(1 for r in range(self.tb_rp.rowCount())
                if self.tb_rp.item(r, 0) and self.tb_rp.item(r, 0).checkState() == Qt.Checked)
        self.lb_rp.setText("已选 %d 个（删除不可撤销）" % n if n
                           else "还原点默认不勾选 —— 删除不可撤销，且不能删最早的那个")
        self.btn_rp_del.setEnabled(n > 0)

    def make_rp(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "新建还原点",
                       "即将创建一个系统还原点。\n\n"
                       "· 需要管理员权限\n· 需要系统保护已开启（默认关闭）\n"
                       "· 创建前会提示「正在创建还原点，请稍候」", danger=False):
            return
        self.win.busy("正在创建还原点…")
        Tasks.run(self, S.create_restore_point, self._rp_done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "创建失败：" + m))[1])

    def del_rp(self):
        seqs = [it.data(Qt.UserRole) for it in
                (self.tb_rp.item(r, 0) for r in range(self.tb_rp.rowCount()))
                if it is not None and it.checkState() == Qt.Checked]
        if not seqs:
            return info(self, "请先勾选要删除的还原点。")
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "确认删除还原点",
                       "即将删除 %d 个还原点：\n\n%s\n\n"
                       "删除后无法恢复到那个时间点，系统还原功能本身仍保留。"
                       % (len(seqs), "\n".join("· 序列号 " + str(s) for s in seqs[:8])),
                       danger=True):
            return
        self.win.busy("正在删除 %d 个还原点…" % len(seqs))
        Tasks.run(self, lambda: [S.remove_restore_point(s) for s in seqs],
                  lambda r: (self.win.idle(), self._rp_done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, "删除失败：" + m))[1])

    def _rp_done(self, r):
        self.win.idle()
        r = r if isinstance(r, dict) else {"ok": bool(r), "msg": str(r)}
        # 强制重读：新建/删除后必须看到最新的列表，否则用户会以为「操作没生效」
        self.scan_rp()
        info(self, "还原点操作完成", r.get("msg") or "")

    def _build_lnk(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        self.btn_lnk = btn("开始扫描", "Primary")
        bar.addWidget(self.btn_lnk)
        self.ctl_lnk = ScanCtl(self.btn_lnk, lambda *_: self.scan_lnk())
        bar.addStretch(1)
        self.pill_lnk = pill("未扫描", "")
        bar.addWidget(self.pill_lnk)
        v.addLayout(bar)
        v.addWidget(notice(
            "在已装程序目录里找同名 exe，找到就重建指向它的快捷方式；找不到会如实报告。",
            "info"))
        f, box = card("快捷方式")
        self.tb_lnk = make_table(["", "快捷方式", "目标", "状态"], sortable=True)
        attach_reveal(self.tb_lnk, lambda t, r: t.item(r, 1).text())
        self.tb_lnk.setColumnWidth(0, 34)
        self.tb_lnk.itemChanged.connect(lambda *_: self._lnk_sel())
        box.addWidget(self.tb_lnk, 1)
        v.addWidget(f, 1)
        hb = QHBoxLayout()
        self.btn_lnk_fix = btn("修复勾选（找新目标并重建）", "Primary", on_click=self.fix_lnk)
        self.btn_lnk_fix.setEnabled(False)
        hb.addWidget(self.btn_lnk_fix)
        self.btn_lnk_del = btn("删除勾选的快捷方式", "Danger", on_click=self.del_lnk)
        self.btn_lnk_del.setEnabled(False)
        hb.addWidget(self.btn_lnk_del)
        hb.addStretch(1)
        self.lb_lnk = QLabel("")
        self.lb_lnk.setObjectName("Muted")
        hb.addWidget(self.lb_lnk)
        v.addLayout(hb)
        return w

    def scan_lnk(self):
        self.win.busy("正在扫描快捷方式…")
        self.tb_lnk.setRowCount(0)
        self.lnk_rows = []

        def done(r):
            self.win.idle()
            self.lnk_rows = r or []
            t = self.tb_lnk
            t.blockSignals(True)
            t.setSortingEnabled(False)
            t.setRowCount(0)
            for x in self.lnk_rows:
                i = t.rowCount()
                t.insertRow(i)
                bad = not x.get("ok")
                cb = QTableWidgetItem()
                cb.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                cb.setCheckState(Qt.Unchecked if x.get("ok") else Qt.Checked)
                cb.setData(Qt.UserRole, x)
                t.setItem(i, 0, cb)
                for col, val in ((1, x["path"]), (2, x["target"]),
                                 (3, "失效" if bad else "正常")):
                    it = SortItem(str(val))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    it.setToolTip(str(val))
                    if col == 3:
                        it.setForeground(QBrush(QColor(T.get_color(
                            "ERR" if bad else "OK", self.win.dark))))
                    t.setItem(i, col, it)
            t.setSortingEnabled(True)
            t.setColumnWidth(1, 420)
            t.setColumnWidth(2, 420)
            t.setColumnWidth(3, 70)
            t.blockSignals(False)
            n_bad = len([x for x in self.lnk_rows if not x.get("ok")])
            self.pill_lnk.setText("%d 个 / 失效 %d" % (len(self.lnk_rows), n_bad))
            self._lnk_sel()
            if not n_bad:
                info(self, "没有失效的快捷方式。")

        Tasks.run(self, S.shortcut_scan, done, ctl=self.ctl_lnk,
                  on_fail=lambda m: (self.win.idle(), warn(self, "扫描失败", m))[1])

    def _lnk_sel(self):
        if not hasattr(self, "lb_lnk"):
            return
        sel = [self.tb_lnk.item(r, 0).data(Qt.UserRole)
               for r in range(self.tb_lnk.rowCount())
               if self.tb_lnk.item(r, 0) and self.tb_lnk.item(r, 0).checkState() == Qt.Checked]
        sel = [x for x in sel if x]
        n_bad = len([x for x in sel if not x.get("ok")])
        self.lb_lnk.setText("已选 %d 个（其中失效 %d）" % (len(sel), n_bad) if sel else "未选择")
        self.btn_lnk_fix.setEnabled(n_bad > 0)
        self.btn_lnk_del.setEnabled(bool(sel))

    def fix_lnk(self):
        sel = [self.tb_lnk.item(r, 0).data(Qt.UserRole)
               for r in range(self.tb_lnk.rowCount())
               if self.tb_lnk.item(r, 0)
               and self.tb_lnk.item(r, 0).checkState() == Qt.Checked]
        sel = [x for x in sel if x and not x.get("ok")]
        if not sel:
            return info(self, "没有勾选失效的快捷方式。")
        self.win.busy("正在查找新目标并重建…")

        def done(r):
            self.win.idle()
            self.scan_lnk()
            info(self, (r or {}).get("msg") or "完成")

        Tasks.run(self, lambda: S.shortcut_rebuild(sel), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "修复失败", m))[1])

    def del_lnk(self):
        paths = [self.tb_lnk.item(r, 0).data(Qt.UserRole) for r in range(self.tb_lnk.rowCount())
                 if self.tb_lnk.item(r, 0) and self.tb_lnk.item(r, 0).checkState() == Qt.Checked]
        paths = [x["path"] for x in paths if x]
        if not paths:
            return info(self, "没有勾选任何项。")
        if not confirm(self, "删除快捷方式",
                       "将删除 %d 个快捷方式（送回收站，可还原）。\n不会删除它指向的程序。"
                       % len(paths), danger=True):
            return
        self.win.busy("正在删除…")

        def done(r):
            self.win.idle()
            res = r or []
            self.scan_lnk()
            info(self, "已删除 %d 个" % len([x for x in res if x.get("ok")]))

        Tasks.run(self, lambda: S.delete_paths(paths), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "删除失败", m))[1])

    def refresh(self):
        """进页不自动扫（枚举注册表 / 快捷方式都偏慢），由用户点按钮。"""
        for t in (self.tb_issue, self.tb_cm, self.tb_cm_off, self.tb_rp, self.tb_lnk):
            t.setRowCount(0)
        self.issues, self.cm_rows, self.lnk_rows, self.rps = [], [], [], []
        if hasattr(self, "mp_issue_cat"):        # 分类筛选跟着旧结果清空
            self.mp_issue_cat.clear()
        for lb in ("lb_issue", "lb_issue_show"):
            obj = getattr(self, lb, None)
            if obj is not None:
                obj.setText("")
        for pill_obj, txt in ((getattr(self, "pill_issue", None), "未扫描"),
                              (getattr(self, "pill_cm", None), "未扫描"),
                              (getattr(self, "pill_rp", None), "未扫描"),
                              (getattr(self, "pill_lnk", None), "未扫描")):
            if pill_obj:
                pill_obj.setText(txt)
        if hasattr(self, "btn_issue_clean"):
            self.btn_issue_clean.setEnabled(False)
        if hasattr(self, "btn_cm_off"):
            self.btn_cm_off.setEnabled(False)
        if hasattr(self, "btn_lnk_fix"):
            self.btn_lnk_fix.setEnabled(False)
            self.btn_lnk_del.setEnabled(False)
        if hasattr(self, "btn_rp_del"):
            self.btn_rp_del.setEnabled(False)
        for f in (self._issue_sel, self._cm_sel, self._rp_sel, self._lnk_sel):
            try:
                f()
            except RuntimeError:
                pass
        # 还原点列表**必须在这里重载**：上面把 tb_rp 清空了，而这一类页签
        # （无效项 / 右键菜单 / 快捷方式）都要用户点按钮才开始扫，只有还原点
        # 读取是自动的 —— 不重读的话用户切进来看到空列表，以为「读取不到」。
        # 代价是每次进页跑一条 PowerShell（约 1s），换来「进来就有内容」。
        if hasattr(self, "_bk_tabs_loaded"):
            self._bk_tabs_loaded.discard(2)
        self._on_tab(self.tabs.currentIndex())
