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
        bar.addStretch(1)
        self.pill_issue = pill("未扫描", "")
        bar.addWidget(self.pill_issue)
        v.addLayout(bar)
        # 扫描被截断 / 枚举被上限卡住时的如实提示（默认隐藏）
        self.lb_issue_trunc = QLabel("")
        self.lb_issue_trunc.setObjectName("Muted")
        self.lb_issue_trunc.setWordWrap(True)
        self.lb_issue_trunc.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lb_issue_trunc.setVisible(False)
        v.addWidget(self.lb_issue_trunc)
        v.addWidget(notice(
            "一键扫描全部 18 类无效注册表项（COM / 文件关联 / 启动项 / 服务 / 防火墙 / 历史等）；"
            "低置信项默认不勾，清理前自动备份 .reg。", "info"))
        f, box = card("无效注册表项")
        self.tb_issue = make_table(["", "分类", "类型", "位置", "值", "说明"],
                                   sortable=True)
        attach_reveal(self.tb_issue, lambda t, r: t.item(r, 3).text())
        self.tb_issue.setColumnWidth(0, 34)
        self.tb_issue.itemChanged.connect(self._on_issue_check)
        self.tb_issue.set_empty_text("点上方「开始扫描」检测无效注册表项")
        box.addWidget(self.tb_issue, 1)
        v.addWidget(f, 1)
        hb = QHBoxLayout()
        self.btn_issue_clean = btn("一键清理", "Danger", on_click=self.clean_issues)
        self.btn_issue_clean.setEnabled(False)
        hb.addWidget(self.btn_issue_clean)
        # 选择预设（2027-01-01 用户要求）：推荐清理（非低置信、未受保护）/ 全部
        self.btn_issue_rec = btn(
            "推荐清理", on_click=lambda _c=False: self._issue_preset("rec"),
            tip="勾选推荐清理的项：非低置信、未受系统保护（扫描后默认勾的那批）")
        hb.addWidget(self.btn_issue_rec)
        self.btn_issue_all = btn(
            "全部", on_click=lambda _c=False: self._issue_preset("all"),
            tip="勾选扫描出的全部项（含低置信项；受系统保护项清理时自动跳过）")
        hb.addWidget(self.btn_issue_all)
        self.btn_issue_rec.setEnabled(False)
        self.btn_issue_all.setEnabled(False)
        hb.addStretch(1)
        self.lb_issue = QLabel("")
        self.lb_issue.setObjectName("Muted")
        hb.addWidget(self.lb_issue)
        v.addLayout(hb)
        self._issue_per = 0
        self._issue_stats = {}
        self._issue_auto_wide = False
        return w

    def scan_issues(self):
        # 一键扫描：扫全部 18 类（含低置信类别，weak 项默认不勾）。
        # 用户反馈「扫不干净、少了很多东西」—— 之前只扫 12 个默认类，
        # 「无效安装信息 / 无效服务驱动 / 无效防火墙规则 / MUI 缓存 / 历史记录 / COM 接口」
        # 这 6 类根本没扫到。
        picks = list(S.REG_CAT_NAMES)
        self._issue_stats = {}
        lb_t = getattr(self, "lb_issue_trunc", None)
        if lb_t is not None:
            lb_t.setVisible(False)
        self.win.busy("正在扫描无效注册表项…")
        self.tb_issue.setRowCount(0)
        self.issues = []
        self.pill_issue.setText("扫描中…")

        stats = {}                     # 出参：回填「读没读全」的实情

        def done(r):
            self.win.idle()
            self.issues = list(r or [])
            for x in self.issues:
                # 低置信项 / 受系统保护项（管理员也删不掉）默认不勾
                x["_checked"] = not bool(x.get("weak")) and not bool(x.get("protected"))
            self._issue_stats = dict(stats)
            self._render_issues()
            self._show_issue_trunc(stats)
            if not self.issues:
                info(self, "没有发现无效注册表项", "系统很干净，无需清理。")

        Tasks.run(self, lambda: S.registry_issues_scan(
            kinds=picks, per_cat=0, should_stop=self.ctl_issue.stop_flag,
            stats=stats),
            done, ctl=self.ctl_issue, on_fail=lambda m: (self.win.idle(), warn(self, "扫描失败", m))[1])

    def _show_issue_trunc(self, stats):
        """扫描被截断 / 枚举被上限卡住时如实提示（否则用户以为扫全了）。"""
        lb = getattr(self, "lb_issue_trunc", None)
        if lb is None:
            return
        s = stats or {}
        msgs = []
        if s.get("truncated"):
            msgs.append("⚠ 共扫到 %s 条，超过显示上限 %s，只显示了前 %s 条。"
                        % (s.get("total"), s.get("cap"), s.get("shown")))
        en = s.get("enum_trunc") or []
        if en:
            where = "、".join(str(x.get("where")) for x in en[:3])
            _n_en = len(en)
            _more = "至少 " if _n_en >= S._SCAN_TRUNC_MAX else ""
            msgs.append("⚠ %s%d 处枚举被读取上限卡住（如 %s…），"
                        "可能还有没读到的项。" % (_more, _n_en, where))
        if msgs:
            lb.setText("<br>".join(msgs))
            lb.setVisible(True)
        else:
            lb.setVisible(False)

    def _render_issues(self):
        t = self.tb_issue
        t.blockSignals(True)
        t.setSortingEnabled(False)
        t.setRowCount(0)
        for idx, x in enumerate(self.issues):
            weak = bool(x.get("weak"))
            protected = bool(x.get("protected"))
            i = t.rowCount()
            t.insertRow(i)
            # ⚠️ UserRole 只存**下标整数**：SortItem 排序后行号会变，
            # 存 dict 取回来还是拷贝（改不动原数据），状态会静默丢失。
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Checked if x.get("_checked") else Qt.Unchecked)
            chk.setData(Qt.UserRole, idx)
            chk.setToolTip("低置信项：默认不勾，确认它确实没用了再勾" if weak else
                           ("受系统保护（管理员也无权删除），清理时会自动跳过"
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
        t.setSortingEnabled(True)
        for col, wd in ((0, 34), (1, 160), (2, 130), (3, 320), (4, 140), (5, 360)):
            t.setColumnWidth(col, wd)
        t.blockSignals(False)
        self.pill_issue.setText("共 %d 项" % len(self.issues))
        self.btn_issue_clean.setEnabled(bool(self.issues))
        if hasattr(self, "btn_issue_all"):
            self.btn_issue_all.setEnabled(bool(self.issues))
        if hasattr(self, "btn_issue_rec"):
            self.btn_issue_rec.setEnabled(bool(self.issues))
        self._issue_sel()

    def _issue_preset(self, mode):
        """选择预设：rec=推荐清理（非低置信、未受保护）；all=全部可勾项。"""
        t = self.tb_issue
        was = t.blockSignals(True)
        for r in range(t.rowCount()):
            it = t.item(r, 0)
            if it is None or not (it.flags() & Qt.ItemIsUserCheckable):
                continue
            idx = it.data(Qt.UserRole)
            x = self.issues[idx] if isinstance(idx, int) and 0 <= idx < len(self.issues) else {}
            if mode == "rec":
                on = not x.get("weak") and not x.get("protected")
            else:
                on = True
            it.setCheckState(Qt.Checked if on else Qt.Unchecked)
            if isinstance(idx, int) and 0 <= idx < len(self.issues):
                self.issues[idx]["_checked"] = bool(on)
        t.blockSignals(was)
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
        n = w = p = 0
        for r in range(self.tb_issue.rowCount()):
            it = self.tb_issue.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                n += 1
                idx = it.data(Qt.UserRole)
                if isinstance(idx, int) and 0 <= idx < len(self.issues):
                    if self.issues[idx].get("weak"):
                        w += 1
                    if self.issues[idx].get("protected"):
                        p += 1
        if not n:
            self.lb_issue.setText("未勾选任何项")
            return
        # 2027-01-01：点「全部」时把受保护项（清理会被跳过）也先标出来
        segs = []
        if w:
            segs.append("含低置信 %d 项" % w)
        if p:
            segs.append("受保护 %d 项清理时跳过" % p)
        segs.append("每项先备份")
        self.lb_issue.setText("已勾选 %d 项（%s）" % (n, "；".join(segs)))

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
        low = [x for x in sel if x.get("weak")]
        extra = ""
        if low:
            extra = ("\n\n⚠️ 其中 %d 项为低置信项，删掉可能影响仍在使用的程序，"
                     "请确认清楚。" % len(low))
        if not confirm(self, "清理无效注册表项",
                       "将清理 %d 项无效注册表项。\n\n"
                       "每项都会先导出 .reg 备份（备份失败则不删），删完回读复核。%s"
                       % (len(sel), extra), danger=True):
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
            msg = ("已清理 %d 项" % len(ok)) if ok else "没有清理任何项"
            skipped = [x for x in bad if x.get("reason") in ("protected", "gone")]
            if skipped:
                msg += "，%d 项系统保护/已不存在已自动跳过" % len(skipped)
            fail = [x for x in bad if x.get("reason") not in ("protected", "gone")]
            if fail:
                why = {}
                for x in fail:
                    k = {"no_admin": "需要管理员权限",
                         "backup": "备份失败，安全起见未删",
                         "delete": "删除失败"}.get(x.get("reason") or "", "未处理")
                    why[k] = why.get(k, 0) + 1
                msg += "\n\n" + "；".join("%s %d 项" % (k, n)
                                            for k, n in why.items())
                for x in fail[:2]:
                    msg += "\n· %s（%s）" % ((x.get("why") or "")[:44],
                                            x.get("note") or "")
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
        # 手动点「新建还原点」= 用户明确要新建，不受 24 小时合并窗口限制
        Tasks.run(self, lambda: S.create_restore_point(force=True), self._rp_done,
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
        for lb in ("lb_issue",):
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
