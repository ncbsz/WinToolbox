# -*- coding: utf-8 -*-
"""磁盘工具页面。
"""

import os
import re
import time
import json
import queue
import threading
from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QFont, QIcon, QPixmap, QCursor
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
                        _rich_text_height, fit_label, TreemapView)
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

class DiskToolsPage(Page):
    """磁盘工具（空文件夹清理 / 重复文件查找 / 文件夹占用分析 / 文件粉碎）。
    """

    title = "磁盘工具"

    def __init__(self, win):
        super().__init__(win)
        self.empty_rows = []
        self.dup_rows = []
        self.usage_rows = []
        self.shred_rows = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        self.tabs = QTabWidget()
        # 允许压缩：QTabWidget 的内容最小宽会随标签页里的表格/长文本变大，
        # 反过来把整页顶宽（800×600 下 software/tools/regtool 三页因此溢 92/47/22px）。
        # 设为 Ignored 后它跟着页面宽度走，内部表格自己出横向滚动条。
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.tabs.setMinimumWidth(0)
        self.tabs.currentChanged.connect(self._on_tools_tab)
        root.addWidget(self.tabs, 1)
        self.tabs.addTab(self._build_empty(), "空文件夹清理")
        self.tabs.addTab(self._build_dup(), "重复文件查找")
        self.tabs.addTab(self._build_usage(), "文件夹占用分析")
        self.tabs.addTab(self._build_diskscan(), "磁盘占用扫描")
        self.tabs.addTab(self._build_shred(), "文件粉碎")
        self.tabs.addTab(self._build_smart(), "磁盘健康")
        self.tabs.addTab(self._build_treemap(), "空间树图")
        self.tabs.addTab(self._build_rename(), "批量重命名")

    # ---------------------------------------------------------------- 磁盘健康
    def _build_smart(self):
        """磁盘健康（SMART 详情）：完整属性表 + 关键指标趋势。全程只读。

        ATA/SATA 盘能读 30 条属性表；NVMe 盘读规范日志页的 7 个关键字段。
        两者都归一成同一张表（ID/属性/当前/最差/原始值/状态），UI 不用分叉。
        """
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("物理磁盘"))
        self.cb_smart = QComboBox()
        self.cb_smart.setMinimumWidth(280)
        self.cb_smart.currentIndexChanged.connect(lambda _i: self._fill_smart())
        bar.addWidget(self.cb_smart)
        bar.addWidget(btn("刷新", "Primary", on_click=lambda _c=False: self.smart_refresh(True)))
        bar.addStretch(1)
        self.pill_smart = pill("未读取", "")
        bar.addWidget(self.pill_smart)
        self.lb_smart = QLabel("")
        self.lb_smart.setObjectName("Muted")
        bar.addWidget(self.lb_smart)
        v.addLayout(bar)
        v.addWidget(notice(
            "温度 / 通电时长 / 寿命 / 读写错误需管理员权限；读不到时显示「—」，"
            "不代表盘有问题。重点看 05 / C5 / C6 是否从 0 变非 0。", "info"))
        # 盘详情卡（参照 CrystalDiskInfo 字段：型号/固件/序列号/盘符 + 接口/传输模式/
        # 标准/容量 + 健康度/温度/通电次数/通电时间 + 主机读写量/已用寿命）
        self._smart_cells = {}
        self._f_smart, _fv = card()
        _g = QGridLayout()
        _g.setHorizontalSpacing(8)
        _g.setVerticalSpacing(6)
        _fv.addLayout(_g)
        for _i, (_k, _lab) in enumerate((
                ("model", "型号"), ("fw", "固件"), ("serial", "序列号"), ("letters", "盘符"),
                ("bus", "接口"), ("mode", "传输模式"), ("std", "标准"), ("size", "容量"),
                ("health", "健康状态"), ("pct", "健康度"), ("temp", "温度"), ("cycles", "通电次数"),
                ("hours", "通电时间"), ("read", "主机读取量"), ("write", "主机写入量"),
                ("wear", "已用寿命"))):
            _r, _c = divmod(_i, 4)
            _kl = QLabel(_lab)
            _kl.setObjectName("KVKey")
            _vl = QLabel("—")
            _vl.setObjectName("KVVal")
            _vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if _k in ("model", "serial"):
                # 型号/序列号可能很长（如 E823_8FA6_… 64 字符）：允许折行，
                # 不再把整页最小宽顶宽导致文字被裁。
                _vl.setWordWrap(True)
                _vl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                _vl.setMinimumWidth(0)
            _g.addWidget(_kl, _r, _c * 2)
            _g.addWidget(_vl, _r, _c * 2 + 1)
            _g.setColumnStretch(_c * 2 + 1, 1)
            self._smart_cells[_k] = _vl
        v.addWidget(self._f_smart)
        self.tb_smart = make_table(["ID", "属性", "当前", "最差", "阈值", "原始值", "状态"])
        self.tb_smart.set_empty_text("切到本页会自动读取；也可点上面「刷新」")
        self.tb_smart.setColumnWidth(0, 58)
        self.tb_smart.setColumnWidth(1, 190)
        self.tb_smart.setColumnWidth(2, 64)
        self.tb_smart.setColumnWidth(3, 64)
        self.tb_smart.setColumnWidth(4, 64)
        self.tb_smart.setColumnWidth(5, 130)
        self.tb_smart.setColumnWidth(6, 96)
        v.addWidget(self.tb_smart, 1)
        self.lb_trend = QLabel("")
        self.lb_trend.setObjectName("Muted")
        self.lb_trend.setWordWrap(True)
        v.addWidget(self.lb_trend)
        return w

    _TAB_KW = (
        (5, ("磁盘健康", "smart", "硬盘健康", "固态", "通电", "健康度")),
        (0, ("空文件夹",)), (1, ("重复文件",)), (2, ("占用分析", "文件夹占用")),
        (3, ("磁盘占用", "磁盘扫描")), (4, ("粉碎",)), (6, ("树图", "空间树")),
        (7, ("重命名",)),
    )

    def focus_feature(self, title):
        """全局搜索点进本页时切到对应页签（搜「磁盘健康」→ 磁盘健康页签）。"""
        t = (title or "").lower()
        if not t:
            return
        for idx, kws in self._TAB_KW:
            if idx < self.tabs.count() and any(k in t for k in kws):
                self.tabs.setCurrentIndex(idx)
                return

    def _on_tools_tab(self, idx):
        """切到「磁盘健康」时若还没有数据 → 自动读一次（不必先手动点刷新）。"""
        try:
            if self.tabs.tabText(idx) != "磁盘健康":
                return
            if getattr(self, "_smart_rows", None) or getattr(self, "_smart_busy", False):
                return
            if not self.isVisible():
                return
            self.smart_refresh(False)          # 切页用缓存（180s 内秒开），点刷新才重读
        except Exception:
            pass                             # 刻意静默：自动触发失败不影响切页

    def smart_refresh(self, force=True):
        """读 SMART（默认 force=True 绕过缓存），并往历史里记一条。

        ⚠️ 写历史放在**这里**而不是 `_got_smart_all`：后者是纯渲染函数，
        测试/预览也会调它，放里面会把造出来的假数据写进用户的历史文件
        （趋势就永久被污染了）。只有真实刷新才该记。
        """
        if getattr(self, "_smart_busy", False):
            return
        self._smart_busy = True
        self.win.busy("正在读取 SMART…")

        def _done(r):
            self._smart_busy = False
            self.win.idle()
            # 空结果时保留原因（PowerShell 超时 / 无返回），别只给一张空表
            self._smart_err = "" if r else S.disk_smart_last_error()
            if force:                        # 切页走缓存时不重复记历史（避免灌水）
                try:
                    S.smart_history(append=r or [])
                except Exception:
                    pass                     # 刻意静默：记历史失败不该挡住详情
            self._got_smart_all(r)

        def _fail(m):
            self._smart_busy = False
            self._smart_err = m or "读取失败"
            self.win.idle()
            warn(self, m)

        Tasks.run(self, lambda: S.disk_smart(force=bool(force)), _done, on_fail=_fail)

    def _got_smart_all(self, rows):
        rows = rows or []
        self._smart_rows = rows
        cur = self.cb_smart.currentData()
        self.cb_smart.blockSignals(True)
        self.cb_smart.clear()
        for r in rows:
            self.cb_smart.addItem("磁盘 %s · %s" % (r.get("dev"),
                                                    (r.get("name") or "")[:38]),
                                  r.get("dev"))
        self.cb_smart.blockSignals(False)
        if cur is not None:
            i = self.cb_smart.findData(cur)
            if i >= 0:
                self.cb_smart.setCurrentIndex(i)
        self._fill_smart()

    def _fill_smart(self):
        rows = getattr(self, "_smart_rows", None) or []
        dev = self.cb_smart.currentData()
        row = next((r for r in rows if r.get("dev") == dev), None)
        t = self.tb_smart
        t.setSortingEnabled(False)
        t.setRowCount(0)
        cells = getattr(self, "_smart_cells", {})
        if row is None:
            try:
                restyle(self.pill_smart, "Pill")
                self.pill_smart.setText("未读取")
            except Exception:
                pass
            for _lb in cells.values():
                _lb.setText("—")
            err = getattr(self, "_smart_err", "")
            if err:
                self.lb_smart.setText("读取失败：%s" % err)
                t.set_empty_text("磁盘信息读取失败：%s\n点上面「刷新」重试" % err)
            else:
                self.lb_smart.setText("还没有数据 —— 点「刷新」")
                t.set_empty_text("切到本页会自动读取；也可点上面「刷新」")
            self.lb_trend.setText("")
            return
        attrs = row.get("attrs") or []
        for a in attrs:
            i = t.rowCount()
            t.insertRow(i)
            _v, _w, _raw = a.get("value"), a.get("worst"), a.get("raw")
            _th = a.get("thresh")
            vals = ["0x%02X" % (a.get("id") or 0), a.get("name") or "",
                    "—" if _v is None else str(_v),
                    "—" if _w is None else str(_w),
                    "—" if _th is None else str(_th),
                    "—" if _raw is None else str(_raw),
                    "⚠ 已跌破阈值" if a.get("fail") else "正常"]
            for c, vv in enumerate(vals):
                it = QTableWidgetItem(str(vv))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(i, c, it)
        # ---- CrystalDiskInfo 风格盘详情 ----
        def _s(v):
            return "—" if v is None or v == "" else str(v)

        bus = (row.get("bus") or "").strip()
        if "nvme" in bus.lower():
            _mode, _std = "PCIe / NVMe", "NVM Express"
        elif row.get("ata"):
            _mode, _std = "SATA / ATA", "ATA / SATA"
        elif "usb" in bus.lower():
            _mode, _std = "USB 桥接", "—"
        else:
            _mode, _std = (_s(bus), "—")
        verdict = row.get("verdict") or ""
        pct, wear, temp = row.get("health_pct"), row.get("wear"), row.get("temp")
        hours, cycles = row.get("hours"), row.get("power_cycles")
        dr, dw = row.get("data_read"), row.get("data_write")
        vals_map = {
            "model": _s(row.get("name")),
            "fw": _s(row.get("fw")),
            "serial": _s(row.get("serial")),
            "letters": _s(row.get("letters")),
            "bus": _s(bus),
            "mode": _mode,
            "std": _std,
            "size": fmt_bytes(row.get("size")) if row.get("size") else "—",
            "health": _s(verdict),
            "pct": ("%d%%" % pct) if pct is not None else "—",
            "temp": ("%.0f°C" % temp) if temp is not None else "—",
            "cycles": ("%d 次" % cycles) if cycles is not None else "—",
            "hours": ("%d 小时" % hours) if hours is not None else "—",
            "read": fmt_bytes(dr) if isinstance(dr, (int, float)) else "—",
            "write": fmt_bytes(dw) if isinstance(dw, (int, float)) else "—",
            "wear": ("%d%%" % wear) if wear is not None else "—",
        }
        for _k, _lb in cells.items():
            _txt = vals_map.get(_k, "—")
            _lb.setText(_txt)
            _lb.setToolTip(_txt if _txt != "—" else "")
        try:
            fit_labels(getattr(self, "_f_smart", None))
        except Exception:
            pass
        try:
            restyle(self.pill_smart, {"良好": "PillOk", "注意": "PillWarn",
                                      "不良": "PillErr"}.get(verdict, "Pill"))
            self.pill_smart.setText(verdict or "未知")
            self.pill_smart.setMinimumWidth(self.pill_smart.sizeHint().width())
        except Exception:
            pass
        head = " · ".join([x for x in (row.get("name"), row.get("bus"),
                                       row.get("health")) if x])
        # 顶栏只放短信息（型号/总线/健康已在上面的详情卡里）；原来把三样拼在
        # 一起顶到 430px，把右侧挤压后自己也被裁。
        self.lb_smart.setText(("%d 条属性" % len(attrs)) if attrs
                              else "无属性表（NVMe/驱动）")
        self.lb_smart.setToolTip(head + (" · %d 条属性" % len(attrs) if attrs else ""))
        parts = []
        for key, nm in (("media_err", "重映射(05)"), ("pending", "待映射(C5)"),
                        ("uncorr", "不可校正(C6)"), ("wear", "已用寿命%")):
            try:
                vals2, rising = S.smart_trend(dev, key)
            except Exception:
                continue
            if not vals2:
                continue
            if len(vals2) >= 2:
                parts.append("%s：%s → %s%s"
                             % (nm, vals2[0], vals2[-1],
                                "（↑ 在涨，注意）" if rising else ""))
            else:
                parts.append("%s：%s（首次记录）" % (nm, vals2[-1]))
        self.lb_trend.setText(("历史趋势：" + "；".join(parts)) if parts
                              else "历史趋势：还没有多次采样记录（每次点「刷新」记一条）")

    # ---------------------------------------------------------------- 批量重命名
    def _build_rename(self):
        """批量重命名：选文件/目录 → 配置规则 → 预览标红 → 执行/撤销。

        P1：支持**目录重命名**（只在不递归时可用）与**仅改扩展名**规则。
        """
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        bar.addWidget(btn("选择文件…", on_click=self._rename_pick_files))
        bar.addWidget(btn("选择目录…", on_click=self._rename_pick_dir))
        self.cb_rename_rec = QCheckBox("递归子目录")
        self.cb_rename_rec.stateChanged.connect(lambda *_: self._rename_sync_self_cb())
        bar.addWidget(self.cb_rename_rec)
        # P1 目录重命名：勾上「递归」时禁用（父目录改名会让已枚举的子项路径失效）
        self.cb_rename_self = QCheckBox("重命名目录本身")
        self.cb_rename_self.setToolTip(
            "勾选后「选择目录…」只改这个目录的名字，不处理里面的文件；"
            "开启「递归子目录」时不可用。")
        bar.addWidget(self.cb_rename_self)
        bar.addStretch(1)
        self.lb_rename_n = QLabel("未选择文件")
        self.lb_rename_n.setObjectName("Muted")
        bar.addWidget(self.lb_rename_n)
        v.addLayout(bar)
        self.lb_rename_dirhint = QLabel("")
        self.lb_rename_dirhint.setObjectName("Muted3")
        self.lb_rename_dirhint.setWordWrap(True)
        self.lb_rename_dirhint.setVisible(False)
        v.addWidget(self.lb_rename_dirhint)

        f, rv = card("重命名规则（按顺序叠加，留空即不启用）")
        r1 = QHBoxLayout()
        self.cb_ren_seq = QCheckBox("序号")
        r1.addWidget(self.cb_ren_seq)
        r1.addWidget(QLabel("起始"))
        self.sp_ren_start = QSpinBox(); self.sp_ren_start.setRange(0, 999999); self.sp_ren_start.setValue(1)
        r1.addWidget(self.sp_ren_start)
        r1.addWidget(QLabel("步长"))
        self.sp_ren_step = QSpinBox(); self.sp_ren_step.setRange(1, 9999); self.sp_ren_step.setValue(1)
        r1.addWidget(self.sp_ren_step)
        r1.addWidget(QLabel("补零"))
        self.sp_ren_width = QSpinBox(); self.sp_ren_width.setRange(1, 8); self.sp_ren_width.setValue(2)
        r1.addWidget(self.sp_ren_width)
        self.cb_ren_pos = QComboBox()
        self.cb_ren_pos.addItem("前缀", "prefix"); self.cb_ren_pos.addItem("后缀", "suffix")
        r1.addWidget(self.cb_ren_pos)
        r1.addStretch(1)
        rv.addLayout(r1)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("查找"))
        self.ed_ren_find = QLineEdit(); self.ed_ren_find.setPlaceholderText("要替换的文本（留空不启用）")
        r2.addWidget(self.ed_ren_find, 1)
        r2.addWidget(QLabel("替换为"))
        self.ed_ren_repl = QLineEdit()
        r2.addWidget(self.ed_ren_repl, 1)
        rv.addLayout(r2)
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("正则"))
        self.cb_ren_regex = QComboBox(); self.cb_ren_regex.setEditable(True)
        self.cb_ren_regex.addItem("（留空不启用）", "")
        for lab, pat in (("去掉括号内容", r"[\(（].*?[\)）]"),
                         ("序号转补零", r"\d+"),
                         ("空格转下划线", r"\s+")):
            self.cb_ren_regex.addItem(lab, pat)
        r3.addWidget(self.cb_ren_regex, 1)
        r3.addWidget(QLabel("替换为"))
        self.ed_ren_regex_repl = QLineEdit()
        r3.addWidget(self.ed_ren_regex_repl, 1)
        rv.addLayout(r3)
        r4 = QHBoxLayout()
        r4.addWidget(QLabel("前缀"))
        self.ed_ren_prefix = QLineEdit()
        r4.addWidget(self.ed_ren_prefix, 1)
        r4.addWidget(QLabel("后缀"))
        self.ed_ren_suffix = QLineEdit()
        r4.addWidget(self.ed_ren_suffix, 1)
        rv.addLayout(r4)
        r5 = QHBoxLayout()
        self.cb_ren_date = QCheckBox("日期")
        r5.addWidget(self.cb_ren_date)
        self.cb_ren_date_src = QComboBox()
        self.cb_ren_date_src.addItem("修改时间", "mtime")
        self.cb_ren_date_src.addItem("创建时间", "ctime")
        r5.addWidget(self.cb_ren_date_src)
        self.cb_ren_date_fmt = QComboBox()
        for lab, fmt in (("YYYYMMDD", "%Y%m%d"), ("YYYY-MM-DD", "%Y-%m-%d"),
                         ("YYYYMMDD_HHMM", "%Y%m%d_%H%M")):
            self.cb_ren_date_fmt.addItem(lab, fmt)
        r5.addWidget(self.cb_ren_date_fmt)
        r5.addWidget(QLabel("位置"))
        self.cb_ren_date_pos = QComboBox()
        self.cb_ren_date_pos.addItem("前缀", "prefix")
        self.cb_ren_date_pos.addItem("后缀", "suffix")
        r5.addWidget(self.cb_ren_date_pos)
        r5.addStretch(1)
        rv.addLayout(r5)
        # P1「仅改扩展名」：只换扩展名，主名（包括主名里的点）原样保留
        r6 = QHBoxLayout()
        self.cb_ren_ext = QCheckBox("仅改扩展名")
        r6.addWidget(self.cb_ren_ext)
        self.ed_ren_ext = QLineEdit()
        self.ed_ren_ext.setPlaceholderText("新扩展名，如 jpg（留空 = 去掉扩展名）")
        self.ed_ren_ext.setMaximumWidth(280)
        r6.addWidget(self.ed_ren_ext)
        r6.addWidget(QLabel("只替换扩展名，主名不动"))
        r6.addStretch(1)
        rv.addLayout(r6)
        v.addWidget(f)

        f2, v2 = card("预览（原文件名 → 新文件名）")
        self.tb_rename = make_table(["原文件名", "新文件名", "状态"], sortable=False)
        self.tb_rename.setColumnWidth(0, 250)
        self.tb_rename.setColumnWidth(1, 250)
        v2.addWidget(self.tb_rename, 1)
        h2 = QHBoxLayout()
        h2.addWidget(btn("生成预览", "Primary", on_click=self._rename_preview))
        h2.addStretch(1)
        self.btn_rename_go = btn("执行重命名", "Danger", on_click=self._rename_execute)
        self.btn_rename_go.setEnabled(False)
        h2.addWidget(self.btn_rename_go)
        self.btn_rename_undo = btn("撤销上次重命名", on_click=self._rename_undo)
        self.btn_rename_undo.setEnabled(bool(S.load_map()))
        h2.addWidget(self.btn_rename_undo)
        v2.addLayout(h2)
        v.addWidget(f2, 1)
        v.addWidget(notice(
            "支持改名与只改扩展名；执行前自动标红冲突并阻止，"
            "执行后可「撤销上次重命名」还原。", "info"))
        self._rename_files = []
        self._rename_planned = []
        self._rename_is_dir = False      # True = 本次改的是「目录本身」
        self._rename_sync_self_cb()      # 初始态：未递归 → 目录改名可用
        return w

    def _rename_sync_self_cb(self):
        """「递归」与「重命名目录本身」互斥：递归时置灰并写明原因。"""
        rec = bool(getattr(self, "cb_rename_rec", None)
                   and self.cb_rename_rec.isChecked())
        allow, reason = S.dir_rename_allowed(rec)
        cb = getattr(self, "cb_rename_self", None)
        if cb is None:
            return
        cb.setEnabled(allow)
        cb.setToolTip("勾选后「选择目录…」只改这个目录的名字，不处理里面的文件；"
                      "开启「递归子目录」时不可用。")
        if not allow:
            cb.setChecked(False)
            cb.setToolTip(reason)
        hint = getattr(self, "lb_rename_dirhint", None)
        if hint is not None:
            hint.setVisible(not allow)
            hint.setText(("目录改名已禁用：%s" % reason) if not allow else "")

    def _rename_pick_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择要重命名的文件")
        if paths:
            self._rename_is_dir = False
            self._rename_files = [p for p in paths if os.path.isfile(p)]
            self._refresh_rename_count()

    def _rename_pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if not d:
            return
        # P1 目录重命名：只改目录本身（不递归）；递归时该勾选框已被置灰
        if self.cb_rename_self.isChecked() and self.cb_rename_self.isEnabled():
            self._rename_is_dir = True
            self._rename_files = [d]
            self._refresh_rename_count()
            return
        self._rename_is_dir = False
        recursive = self.cb_rename_rec.isChecked()
        self.lb_rename_n.setText("正在扫描目录…")

        def work():
            # os.walk 在后台线程跑：选大目录 + 递归时遍历几十万文件会卡 UI 数秒
            if recursive:
                files = []
                for root, _dirs, fnames in os.walk(d):
                    files.extend(os.path.join(root, f) for f in fnames)
                return files
            try:
                return [os.path.join(d, f) for f in os.listdir(d)
                        if os.path.isfile(os.path.join(d, f))]
            except OSError:
                return []

        def done(files):
            self._rename_files = files
            self._refresh_rename_count()

        Tasks.run(self, work, done, on_fail=lambda m: done([]))

    def _refresh_rename_count(self):
        if getattr(self, "_rename_is_dir", False):
            self.lb_rename_n.setText("已选 1 个目录（只改目录名）"
                                     if self._rename_files else "未选择")
        else:
            self.lb_rename_n.setText("已选 %d 个文件" % len(self._rename_files))
        self.btn_rename_go.setEnabled(False)
        self._rename_planned = []

    def _rename_build_entries(self):
        if getattr(self, "_rename_is_dir", False):
            entries = []
            for p in self._rename_files:
                try:
                    st = os.stat(p)
                except OSError:
                    st = None
                entries.append(S.dir_entry(
                    p, st.st_mtime if st else 0, st.st_ctime if st else 0))
            return entries
        entries = []
        for p in self._rename_files:
            try:
                st = os.stat(p)
            except OSError:
                st = None
            base = os.path.basename(p)
            stem, ext = os.path.splitext(base)
            entries.append({"path": p, "name": base, "stem": stem, "ext": ext,
                            "is_dir": False,
                            "mtime": st.st_mtime if st else 0,
                            "ctime": st.st_ctime if st else 0})
        return entries

    def _rename_build_rules(self):
        rules = []
        if self.cb_ren_seq.isChecked():
            rules.append({"type": "seq", "start": self.sp_ren_start.value(),
                          "step": self.sp_ren_step.value(),
                          "width": self.sp_ren_width.value(),
                          "position": self.cb_ren_pos.currentData(), "sep": "_"})
        find = self.ed_ren_find.text()
        if find:
            rules.append({"type": "replace", "find": find,
                          "repl": self.ed_ren_repl.text()})
        pat = self.cb_ren_regex.currentData() or ""
        if not pat:
            txt = self.cb_ren_regex.currentText().strip()
            if txt and txt != "（留空不启用）":
                pat = txt
        if pat:
            rules.append({"type": "regex", "pattern": pat,
                          "repl": self.ed_ren_regex_repl.text()})
        if self.ed_ren_prefix.text() or self.ed_ren_suffix.text():
            rules.append({"type": "affix", "prefix": self.ed_ren_prefix.text(),
                          "suffix": self.ed_ren_suffix.text()})
        if self.cb_ren_date.isChecked():
            rules.append({"type": "date",
                          "source": self.cb_ren_date_src.currentData(),
                          "fmt": self.cb_ren_date_fmt.currentData(),
                          "position": self.cb_ren_date_pos.currentData(), "sep": "_"})
        # 「仅改扩展名」放在最后：前面几条规则先算主名，最后统一换掉扩展名
        if self.cb_ren_ext.isChecked():
            rules.append({"type": "ext", "ext": self.ed_ren_ext.text()})
        return rules

    def _rename_preview(self):
        if not self._rename_files:
            return info(self, "请先选择文件。")
        if getattr(self, "_rename_is_dir", False) and self.cb_rename_rec.isChecked():
            return info(self, "目录改名与「递归子目录」不能同时用。")
        if self.cb_ren_ext.isChecked() and getattr(self, "_rename_is_dir", False):
            return info(self, "「仅改扩展名」只适用于文件，目录改名请取消该勾选。")
        rules = self._rename_build_rules()
        if not rules:
            return info(self, "请至少配置一条规则。")
        planned = S.plan_conflicts(S.apply_rules(self._rename_build_entries(), rules))
        self._rename_planned = planned
        self._fill_rename_preview()

    def _fill_rename_preview(self):
        self.tb_rename.setRowCount(0)
        has_conflict = False
        for it in self._rename_planned:
            r = self.tb_rename.rowCount()
            self.tb_rename.insertRow(r)
            is_dir = bool(it.get("is_dir"))
            tail = "（目录）" if is_dir else ""
            if it.get("conflict"):
                status = "冲突：%s" % it.get("reason")
                has_conflict = True
            elif it.get("error"):
                status = "错误：%s" % it.get("error")
                has_conflict = True
            elif it.get("new_name") == it.get("old_name"):
                status = "无变化" + tail
            else:
                status = "OK" + tail
            for c, txt in ((0, it.get("old_name") or ""),
                           (1, it.get("new_name") or ""), (2, status)):
                item = SortItem(txt)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.tb_rename.setItem(r, c, item)
            if it.get("conflict") or it.get("error"):
                for c in range(3):
                    item = self.tb_rename.item(r, c)
                    if item is not None:
                        item.setForeground(QColor(T.get_color("ERR", self.win.dark)))
        self.btn_rename_go.setEnabled(not has_conflict and len(self._rename_planned) > 0)

    def _rename_execute(self):
        if not self._rename_planned:
            return info(self, "请先生成预览。")
        if any(it.get("conflict") or not it.get("ok") for it in self._rename_planned):
            return info(self, "存在冲突/非法项，请先解决再执行。")
        if not confirm(self, "执行重命名",
                       "将对 %d 个%s执行重命名。执行后会写映射表，可一键撤销。继续？"
                       % (len(self._rename_planned),
                          "目录" if any(it.get("is_dir") for it in self._rename_planned)
                          else "文件"), danger=True):
            return
        self.win.busy("正在重命名…")

        def work():
            return S.execute_rename(self._rename_planned)

        def done(r):
            self.win.idle()
            r = r or {}
            self.btn_rename_undo.setEnabled(bool(S.load_map()))
            if r.get("ok"):
                info(self, "重命名完成", "已重命名 %d 项。" % r.get("done", 0))
                self._rename_files = []
                self._rename_is_dir = False
                self._refresh_rename_count()
            else:
                fails = "\n".join(
                    "· %s → %s（%s）" % (f.get("old"), f.get("new"), f.get("reason"))
                    for f in (r.get("failed") or [])[:20])
                warn(self, "部分失败", "成功 %d 个，失败 %d 个：\n%s"
                     % (r.get("done", 0), len(r.get("failed") or []), fails))

        Tasks.run(self, work, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "重命名失败", m))[1])

    def _rename_undo(self):
        m = S.load_map()
        if not m or not m.get("entries"):
            return info(self, "没有可撤销的映射表。")
        entries = m["entries"]
        names = "\n".join("· %s → %s" % (e.get("new"), e.get("old"))
                          for e in entries[:20])
        if not confirm(self, "撤销重命名",
                       "将按映射逆序还原 %d 项（文件 / 目录）：\n%s%s\n\n"
                       "若目标已被外部移动/改名，会逐条列出失败、不强行改。继续？"
                       % (len(entries), names, "\n……" if len(entries) > 20 else ""),
                       danger=True):
            return
        self.win.busy("正在撤销…")

        def work():
            return S.undo_rename(entries)

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "撤销完成", "已还原 %d 项。" % r.get("undone", 0))
            else:
                fails = "\n".join(
                    "· %s → %s（%s）" % (f.get("old"), f.get("new"), f.get("reason"))
                    for f in (r.get("failed") or [])[:20])
                warn(self, "部分撤销失败", "已还原 %d 个，失败 %d 个：\n%s"
                     % (r.get("undone", 0), len(r.get("failed") or []), fails))
            self.btn_rename_undo.setEnabled(bool(S.load_map()))

        Tasks.run(self, work, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "撤销失败", m))[1])

    # ---------------------------------------------------------------- 空间树图
    def _build_treemap(self):
        """磁盘空间矩形树图：只读展示 + 悬停 tooltip + 单击下钻 + 右键定位。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("扫描范围"))
        self.cb_tree_scope = QComboBox()
        self.cb_tree_scope.addItem("常用位置（桌面/下载/文档…）", "default")
        self.cb_tree_scope.setToolTip("常用位置 = 桌面 / 下载 / 文档 + Program Files 等目录")
        self.cb_tree_scope.addItem("整个磁盘", "drive")
        bar.addWidget(self.cb_tree_scope)
        self.cb_tree_drive = QComboBox()
        self.cb_tree_drive.setMinimumWidth(200)
        bar.addWidget(self.cb_tree_drive)
        self.btn_tree = btn("扫描", "Primary")
        bar.addWidget(self.btn_tree)
        bar.addStretch(1)
        self.lb_tree_stat = QLabel("")
        self.lb_tree_stat.setObjectName("Muted3")
        bar.addWidget(self.lb_tree_stat)
        v.addLayout(bar)

        crumb = QHBoxLayout()
        self.btn_tree_up = btn("↑ 上级", on_click=self.tree_up)
        crumb.addWidget(self.btn_tree_up)
        self.lb_tree_crumb = QLabel("（未扫描）")
        self.lb_tree_crumb.setObjectName("Muted")
        self.lb_tree_crumb.setWordWrap(True)
        crumb.addWidget(self.lb_tree_crumb, 1)
        v.addLayout(crumb)

        self.tree_view = TreemapView(dark=self.win.dark)
        self.tree_view.node_clicked.connect(self.tree_drill)
        self.tree_view.node_menu.connect(self.tree_menu)
        v.addWidget(self.tree_view, 1)
        v.addWidget(notice("单击下钻，右键打开资源管理器或复制路径。", "info"))

        self._tree_sizes = {}
        self._tree_roots = []
        self._tree_cur = None
        self._tree_single = False
        self._tree_live = {"files": 0, "dirs": 0, "bytes": 0}
        self._tree_timer = QTimer(self)
        self._tree_timer.setInterval(400)
        self._tree_timer.timeout.connect(self._tree_drain)
        self.ctl_tree = ScanCtl(self.btn_tree, lambda *_: self.scan_tree())
        self.refresh_tree_drives()
        return w

    def refresh_tree_drives(self):
        self.cb_tree_drive.blockSignals(True)
        self.cb_tree_drive.clear()
        for d in S.list_drives():
            label = ("%s  「%s」" % (d["root"], d["label"])) if d.get("label") else d["root"]
            self.cb_tree_drive.addItem(label, d["root"])
        self.cb_tree_drive.blockSignals(False)

    def scan_tree(self, resume=False):
        scope = self.cb_tree_scope.currentData()
        roots = None
        if scope == "drive":
            root = self.cb_tree_drive.currentData()
            if not root:
                return info(self, "没有可扫描的磁盘。")
            roots = [root]
        self._tree_sizes = {}
        self._tree_roots = []
        self._tree_cur = None
        self._tree_single = False
        self._tree_live = {"files": 0, "dirs": 0, "bytes": 0}
        self.tree_view.set_data([])
        self.lb_tree_crumb.setText("正在扫描…")
        self.lb_tree_stat.setText("扫描中…")
        self._tree_timer.start()
        self.win.busy("正在扫描目录占用…")
        ctl = self.ctl_tree

        def done(r):
            self._tree_timer.stop()
            self.win.idle()
            r = r or {}
            self._tree_sizes = r.get("sizes") or {}
            self._tree_roots = r.get("roots") or []
            self._tree_cur = None
            stopped = bool(r.get("stopped"))
            ctl.finish(stopped=stopped)
            if stopped:
                self.lb_tree_stat.setText("已暂停（已扫到的结果保留）")
                self.lb_tree_crumb.setText("（已暂停）")
            elif not self._tree_roots:
                self.lb_tree_crumb.setText("（未扫到目录）")
                self.lb_tree_stat.setText("")
            else:
                # 整盘 / 单根扫描：直接展示根目录下的子目录，省一次点击
                if len(self._tree_roots) == 1:
                    k0 = S._norm_path(self._tree_roots[0])
                    if k0 and self._tree_children_of(k0):
                        self._tree_cur = k0
                        self._tree_single = True
                self.tree_view.set_data(self._tree_nodes())
                _stat = ("已扫描 %d 个目录 / %d 个文件 / 合计 %s"
                         % (len(self._tree_sizes), self._tree_live["files"],
                            fmt_bytes(r.get("total", 0))))
                if self._tree_cur:
                    self.lb_tree_crumb.setText(
                        "当前目录：%s · %s" % (self._tree_disp(self._tree_cur), _stat))
                else:
                    self.lb_tree_crumb.setText(_stat)
                self.lb_tree_stat.setText("")

        Tasks.run(self,
                  lambda: S.dir_tree_usage(roots=roots, should_stop=ctl.stop_flag,
                                           on_tick=self._tree_tick),
                  done,
                  on_fail=lambda m: (self._tree_timer.stop(), self.win.idle(),
                                     ctl.finish(), warn(self, "扫描失败", m))[3])

    def _tree_tick(self, nf, nd, tot):
        """扫描线程经 on_tick 回报总量（在工作线程里被调，只碰普通 dict）。"""
        self._tree_live["files"] = nf
        self._tree_live["dirs"] = nd
        self._tree_live["bytes"] = tot

    def _tree_drain(self):
        self.lb_tree_stat.setText(
            "扫描中… 已扫描 %d 个目录 / %d 个文件 / %s"
            % (self._tree_live["dirs"], self._tree_live["files"],
               fmt_bytes(self._tree_live["bytes"])))

    def _tree_children_of(self, path):
        """查 sizes 缓存取 path 的直接子目录（不重扫）。"""
        out = []
        for k, (b, f) in self._tree_sizes.items():
            if k == path or not b:
                continue
            # ⚠️ 必须 rstrip：盘根 key 是 "d:"（_norm_path 去尾斜杠），
            # 而 os.path.dirname("d:\\桌面") 返回 "d:\\" —— 直接 == 永远不等，
            # 导致整盘扫描后点 D:\ 提示「没有可继续下钻的子目录」。
            if os.path.dirname(k).rstrip("\\/") == path:
                out.append({"path": k, "bytes": b, "files": f,
                            "name": os.path.basename(k.rstrip("\\/")) or k})
        return out

    @staticmethod
    def _tree_disp(p):
        """路径显示：盘根 "d:" 显示成 "D:\\"，其它原样。"""
        if not p:
            return ""
        if len(p) == 2 and p[1] == ":":
            return p.upper() + "\\"
        return p

    def _tree_nodes(self):
        """当前层的直接子项（顶层 = 各扫描根；下钻 = 当前目录的直接子目录）。"""
        if self._tree_cur is None:
            nodes = []
            for r in self._tree_roots:
                k = S._norm_path(r)
                b, f = self._tree_sizes.get(k, (0, 0))
                nodes.append({"path": k, "bytes": b, "files": f,
                              "name": os.path.basename(r.rstrip("\\/")) or r})
        else:
            nodes = self._tree_children_of(self._tree_cur)
        nodes = [n for n in nodes if int(n.get("bytes") or 0) > 0]
        total = sum(int(n["bytes"]) for n in nodes)
        # 面积过小（<0.5%）的子项聚合成「其他」，避免碎片
        if len(nodes) > 2 and total > 0:
            thr = total * 0.005
            big = [n for n in nodes if int(n["bytes"]) >= thr]
            small = [n for n in nodes if int(n["bytes"]) < thr]
            if len(small) > 1:
                big.append({"path": self._tree_cur or "",
                            "bytes": sum(int(n["bytes"]) for n in small),
                            "files": sum(int(n["files"]) for n in small),
                            "name": "其他（%d 个目录）" % len(small)})
                nodes = big
        nodes.sort(key=lambda n: -int(n.get("bytes") or 0))
        return nodes

    def tree_drill(self, path):
        if not path or path == self._tree_cur:
            return  # 「其他」块 / 已是当前层
        if not self._tree_children_of(path):
            return info(self, "这个目录下没有可继续下钻的子目录。")
        self._tree_cur = path
        self._tree_single = False
        self.tree_view.set_data(self._tree_nodes())
        self.lb_tree_crumb.setText("当前目录：%s" % self._tree_disp(path))

    def tree_up(self):
        if self._tree_cur is None:
            return
        if getattr(self, "_tree_single", False) and self._tree_roots \
                and self._tree_cur == S._norm_path(self._tree_roots[0]):
            return                             # 单根扫描：已在最上层
        parent = os.path.dirname(self._tree_cur).rstrip("\\/")
        if parent and parent in self._tree_sizes and parent != self._tree_cur:
            self._tree_cur = parent
        elif len(self._tree_roots) == 1:
            self._tree_cur = S._norm_path(self._tree_roots[0])   # 单根：停在根上
        else:
            self._tree_cur = None
        self.tree_view.set_data(self._tree_nodes())
        self.lb_tree_crumb.setText(
            "当前目录：%s" % self._tree_disp(self._tree_cur) if self._tree_cur
            else "顶层（%s）" % " · ".join(
                os.path.basename(r.rstrip("\\/")) or r for r in self._tree_roots))

    def tree_menu(self, path):
        if not path:
            return
        menu = QMenu(self)
        menu.addAction("打开资源管理器", lambda: reveal_in_explorer(path))
        menu.addAction("复制路径", lambda: copy_text(path))
        menu.exec(QCursor.pos())

    def _build_empty(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        self.btn_empty = btn("开始扫描", "Primary")
        bar.addWidget(self.btn_empty)
        self.ctl_empty = ScanCtl(self.btn_empty, lambda *_: self.scan_empty())
        bar.addWidget(QLabel("仅列出空闲超过"))
        self.sp_empty_age = QSpinBox()
        self.sp_empty_age.setRange(0, 3650)
        self.sp_empty_age.setValue(30)
        self.sp_empty_age.setSuffix(" 天")
        self.sp_empty_age.setMaximumWidth(96)
        bar.addWidget(self.sp_empty_age)
        bar.addWidget(QLabel("最大深度"))
        self.sp_empty_depth = QSpinBox()
        self.sp_empty_depth.setRange(1, 8)
        self.sp_empty_depth.setValue(3)
        self.sp_empty_depth.setMaximumWidth(72)
        bar.addWidget(self.sp_empty_depth)
        bar.addStretch(1)
        self.pill_empty = pill("未扫描", "")
        bar.addWidget(self.pill_empty)
        v.addLayout(bar)
        v.addWidget(notice(
            "只列最上层空目录（删父目录会连带子目录）；默认只看空闲 30 天以上的。", "info"))
        f, box = card("空文件夹")
        self.tb_empty = make_table(["", "文件夹", "层级", "空闲时长"], sortable=True)
        attach_reveal(self.tb_empty, lambda t, r: t.item(r, 1).text())
        self.tb_empty.setColumnWidth(0, 34)
        self.tb_empty.itemChanged.connect(lambda *_: self._empty_sel())
        box.addWidget(self.tb_empty, 1)
        v.addWidget(f, 1)
        hb = QHBoxLayout()
        self.btn_empty_del = btn("删除所选（送回收站）", "Danger", on_click=self.del_empty)
        self.btn_empty_del.setEnabled(False)
        hb.addWidget(self.btn_empty_del)
        hb.addWidget(select_all_button(self.tb_empty, on_changed=self._empty_sel))
        hb.addStretch(1)
        self.lb_empty = QLabel("")
        self.lb_empty.setObjectName("Muted")
        hb.addWidget(self.lb_empty)
        v.addLayout(hb)
        return w

    def scan_empty(self):
        self.win.busy("正在扫描空文件夹…")
        self.tb_empty.setRowCount(0)
        self.empty_rows = []
        age, depth = self.sp_empty_age.value(), self.sp_empty_depth.value()

        def done(r):
            self.win.idle()
            self.empty_rows = r or []
            t = self.tb_empty
            t.blockSignals(True)
            t.setSortingEnabled(False)
            t.setRowCount(0)
            for x in self.empty_rows:
                i = t.rowCount()
                t.insertRow(i)
                cb = QTableWidgetItem()
                cb.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                cb.setCheckState(Qt.Unchecked)     # 空目录默认不勾
                cb.setData(Qt.UserRole, x["path"])
                t.setItem(i, 0, cb)
                p = SortItem(x["path"])
                p.setFlags(p.flags() & ~Qt.ItemIsEditable)
                p.setToolTip(x["path"])
                t.setItem(i, 1, p)
                d = SortItem(str(x["depth"]))
                d.setFlags(d.flags() & ~Qt.ItemIsEditable)
                d.setData(Qt.UserRole + 1, x["depth"])
                t.setItem(i, 2, d)
                a = SortItem("%d 小时" % x["age_hours"])
                a.setFlags(a.flags() & ~Qt.ItemIsEditable)
                a.setData(Qt.UserRole + 1, x["age_hours"])
                a.setForeground(QBrush(QColor(T.get_color("WARN", self.win.dark))))
                t.setItem(i, 3, a)
            t.setSortingEnabled(True)
            t.setColumnWidth(1, 520)
            t.blockSignals(False)
            self.pill_empty.setText("找到 %d 个" % len(self.empty_rows))
            self.btn_empty_del.setEnabled(bool(self.empty_rows))
            self._empty_sel()
            if not self.empty_rows:
                info(self, "没有符合条件的空文件夹。")

        Tasks.run(self, lambda: S.empty_dirs_scan(
            min_age_hours=age * 24, max_depth=depth,
            should_stop=self.ctl_empty.stop_flag), done, ctl=self.ctl_empty,
                  on_fail=lambda m: (self.win.idle(), warn(self, "扫描失败", m))[1])

    def _empty_sel(self):
        n = 0
        for r in range(self.tb_empty.rowCount()):
            it = self.tb_empty.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                n += 1
        self.lb_empty.setText("已选 %d 个" % n if n else "未选择")

    def del_empty(self):
        paths = [self.tb_empty.item(r, 0).data(Qt.UserRole)
                 for r in range(self.tb_empty.rowCount())
                 if self.tb_empty.item(r, 0)
                 and self.tb_empty.item(r, 0).checkState() == Qt.Checked]
        paths = [p for p in paths if p]
        if not paths:
            return info(self, "没有勾选任何目录。")
        if not confirm(self, "删除空文件夹",
                       "将删除 %d 个空文件夹（送回收站，可还原）。\n"
                       "只删空目录，非空的会自动跳过。" % len(paths), danger=True):
            return
        self.win.busy("正在删除…")

        def done(r):
            self.win.idle()
            ok = [x for x in (r or []) if x.get("ok")]
            bad = [x for x in (r or []) if not x.get("ok")]
            self.scan_empty()
            msg = "已删除 %d 个" % len(ok)
            if bad:
                msg += "，%d 个未成功：\n" % len(bad) + "\n".join(
                    "· %s（%s）" % (os.path.basename(x["path"]), x["note"]) for x in bad[:8])
            info(self, msg)

        Tasks.run(self, lambda: S.delete_paths(paths), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "删除失败", m))[1])

    def _build_dup(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        self.btn_dup = btn("开始扫描", "Primary")
        bar.addWidget(self.btn_dup)
        self.ctl_dup = ScanCtl(self.btn_dup, lambda *_: self.scan_dup())
        bar.addWidget(QLabel("最小文件"))
        self.cb_dup_size = QComboBox()
        self.cb_dup_size.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        for label, val in (("100 KB", 100 * 1024), ("1 MB", 1024 * 1024),
                           ("10 MB", 10 * 1024 * 1024), ("100 MB", 100 * 1024 * 1024)):
            self.cb_dup_size.addItem(label, val)
        self.cb_dup_size.setCurrentIndex(1)
        bar.addWidget(self.cb_dup_size)
        self.ck_dup_hash = QCheckBox("校验内容（SHA-256，慢但准）")
        self.ck_dup_hash.setChecked(True)
        self.ck_dup_hash.setToolTip("不勾则只按文件大小判重：更快，"
                                     "但可能把「同名不同内容」的文件误判成重复")
        bar.addWidget(self.ck_dup_hash)
        bar.addStretch(1)
        self.pill_dup = pill("未扫描", "")
        bar.addWidget(self.pill_dup)
        v.addLayout(bar)
        # 查找范围：常用位置（默认，保持原行为） / 指定文件夹 / 整个磁盘
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(QLabel("查找范围"))
        self.cb_dup_scope = QComboBox()
        self.cb_dup_scope.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.cb_dup_scope.addItem("常用位置（桌面 / 下载 / 文档…）", "default")
        self.cb_dup_scope.addItem("指定文件夹…", "folder")
        self.cb_dup_scope.addItem("整个磁盘", "drive")
        self.cb_dup_scope.currentIndexChanged.connect(self._dup_scope_changed)
        row2.addWidget(self.cb_dup_scope)
        # 文件夹模式：显示已选目录 + 「选择…」
        self._dup_dir = ""
        self.lb_dup_dir = QLabel("未选目录")
        self.lb_dup_dir.setObjectName("Muted")
        self.lb_dup_dir.setMaximumWidth(300)
        self.btn_dup_dir = btn("选择…", on_click=self._dup_pick_dir)
        row2.addWidget(self.lb_dup_dir)
        row2.addWidget(self.btn_dup_dir)
        # 磁盘模式：选盘
        self.cb_dup_drive = QComboBox()
        self.cb_dup_drive.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        row2.addWidget(self.cb_dup_drive)
        row2.addStretch(1)
        v.addLayout(row2)
        v.addWidget(notice(
            "按 SHA-256 校验判定重复；每组自动保留最早修改的一份，只勾其余的。", "info"))
        f, box = card("重复文件")
        self.tb_dup = make_table(["", "文件名", "完整路径", "大小", "修改时间"],
                                 sortable=True)
        attach_reveal(self.tb_dup, lambda t, r: t.item(r, 2).text())
        self.tb_dup.setColumnWidth(0, 34)
        self.tb_dup.itemChanged.connect(lambda *_: self._dup_sel())
        box.addWidget(self.tb_dup, 1)
        v.addWidget(f, 1)
        hb = QHBoxLayout()
        self.btn_dup_del = btn("删除勾选的副本", "Danger", on_click=self.del_dup)
        self.btn_dup_del.setEnabled(False)
        hb.addWidget(self.btn_dup_del)
        hb.addWidget(select_all_button(self.tb_dup, on_changed=self._dup_sel))
        hb.addStretch(1)
        self.lb_dup = QLabel("")
        self.lb_dup.setObjectName("Muted")
        hb.addWidget(self.lb_dup)
        v.addLayout(hb)
        self._dup_scope_changed()        # 初始化「选目录 / 选盘」的显隐
        return w

    def _dup_scope_changed(self, *_a):
        """按「查找范围」切换控件：文件夹模式给选目录，磁盘模式给选盘。"""
        mode = self.cb_dup_scope.currentData()
        is_folder = (mode == "folder")
        is_drive = (mode == "drive")
        self.lb_dup_dir.setVisible(is_folder)
        self.btn_dup_dir.setVisible(is_folder)
        self.cb_dup_drive.setVisible(is_drive)
        if is_drive and self.cb_dup_drive.count() == 0:
            self.refresh_dup_drives()

    def _dup_pick_dir(self):
        """选要查找重复文件的文件夹（记住上次选的）。"""
        d = QFileDialog.getExistingDirectory(
            self, "选择要查找重复文件的文件夹",
            self._dup_dir or os.path.expanduser("~"))
        if d:
            self._dup_dir = d
            self.lb_dup_dir.setText(d if len(d) <= 38 else "…" + d[-36:])
            self.lb_dup_dir.setToolTip(d)

    def refresh_dup_drives(self):
        """刷新重复查找用的磁盘下拉（默认选第一个固定盘）。"""
        keep = self.cb_dup_drive.currentData() if self.cb_dup_drive.count() else None
        self.cb_dup_drive.blockSignals(True)
        self.cb_dup_drive.clear()
        for d in S.list_drives():
            self.cb_dup_drive.addItem("%s  %s可用 %s / 共 %s" % (
                d["root"], ("「%s」 " % d["label"]) if d["label"] else "",
                fmt_bytes(d["free"]), fmt_bytes(d["total"])), d["root"])
        if keep:
            i = self.cb_dup_drive.findData(keep)
            if i >= 0:
                self.cb_dup_drive.setCurrentIndex(i)
        self.cb_dup_drive.blockSignals(False)

    def scan_dup(self):
        mode = self.cb_dup_scope.currentData()
        roots = None                     # None = 常用位置（走 server 默认根）
        if mode == "folder":
            if not self._dup_dir:
                return info(self, "请先点「选择…」挑一个要查找的文件夹。")
            roots = [self._dup_dir]
        elif mode == "drive":
            drive = self.cb_dup_drive.currentData()
            if not drive:
                return info(self, "请先选择要查找的磁盘。")
            roots = [drive]
        _stop = running(self, "正在整盘查找重复文件（可能要几分钟）" if mode == "drive"
                        else "正在查找重复文件")
        self.tb_dup.setRowCount(0)
        self.dup_rows = []
        min_size = self.cb_dup_size.currentData()
        deep = self.ck_dup_hash.isChecked()

        def done(groups):
            _stop()
            self.dup_rows = []
            t = self.tb_dup
            t.blockSignals(True)
            t.setSortingEnabled(False)
            t.setRowCount(0)
            wasted = 0
            for gi, g in enumerate(groups or []):
                # 组内按修改时间升序：第一份当"保留"（不勾），其余勾上
                items = sorted(g.get("files") or [],
                               key=lambda x: x.get("mtime") or 0)
                for k, it in enumerate(items):
                    row = {"gid": gi, "path": it["path"], "size": g["size"],
                           "mtime": it.get("mtime") or 0, "keep": (k == 0)}
                    self.dup_rows.append(row)
                    i = t.rowCount()
                    t.insertRow(i)
                    cb = QTableWidgetItem()
                    cb.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                    cb.setCheckState(Qt.Unchecked if k == 0 else Qt.Checked)
                    cb.setData(Qt.UserRole, row)
                    if k == 0:
                        cb.setToolTip("这一份是组内最早的，默认保留")
                    t.setItem(i, 0, cb)
                    nm = SortItem(os.path.basename(it["path"]))
                    nm.setFlags(nm.flags() & ~Qt.ItemIsEditable)
                    nm.setToolTip(it["path"])
                    t.setItem(i, 1, nm)
                    p = SortItem(it["path"])
                    p.setFlags(p.flags() & ~Qt.ItemIsEditable)
                    p.setToolTip(it["path"])
                    t.setItem(i, 2, p)
                    for col, val in ((3, g["size"]), (4, int(it.get("mtime") or 0))):
                        c = SortItem(fmt_bytes(val) if col == 3
                                     else time.strftime("%Y-%m-%d %H:%M",
                                                        time.localtime(val or 0)))
                        c.setFlags(c.flags() & ~Qt.ItemIsEditable)
                        c.setData(Qt.UserRole + 1, val)
                        c.setForeground(QBrush(QColor(
                            T.get_color("WARN" if k == 0 else "ERR", self.win.dark))))
                        t.setItem(i, col, c)
                if k:                      # 只统计副本
                    wasted += g["size"]
            t.setSortingEnabled(True)
            t.setColumnWidth(1, 190)
            t.setColumnWidth(2, 380)
            t.setColumnWidth(3, 92)
            t.setColumnWidth(4, 140)
            t.blockSignals(False)
            self._dup_wasted = wasted
            self.pill_dup.setText("%d 组 / %d 个文件" % (len(groups or []), len(self.dup_rows)))
            self.btn_dup_del.setEnabled(bool(self.dup_rows))
            self._dup_sel()
            if not self.dup_rows:
                info(self, "没有找到重复文件。")

        self._dup_wasted = 0
        Tasks.run(self, lambda: S.duplicate_files_scan(
            roots=roots, min_size=min_size, deep=deep,
            should_stop=self.ctl_dup.stop_flag),
                  done, ctl=self.ctl_dup,
                  on_fail=lambda m: (_stop(), warn(self, "扫描失败", m))[1])

    def _dup_sel(self):
        n = 0
        freed = 0
        for r in range(self.tb_dup.rowCount()):
            it = self.tb_dup.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                n += 1
                d = it.data(Qt.UserRole)
                if isinstance(d, dict):
                    freed += int(d.get("size") or 0)   # 按选中项精确求和，不猜
        self.lb_dup.setText("已选 %d 个副本 · 可释放 %s" % (n, fmt_bytes(freed))
                            if n else "未选择")

    def del_dup(self):
        picked = []
        for r in range(self.tb_dup.rowCount()):
            it = self.tb_dup.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                d = it.data(Qt.UserRole)
                if d:
                    picked.append(d)
        if not picked:
            return info(self, "没有勾选任何文件。")
        paths = [d["path"] for d in picked]
        if not confirm(self, "删除重复副本",
                       "将删除 %d 个重复文件的副本（送回收站，可还原）。\n"
                       "每组至少保留一份 —— 勾选的会被删，未勾的保留。" % len(paths),
                       danger=True):
            return
        self.win.busy("正在删除…")

        def done(r):
            self.win.idle()
            ok = [x for x in (r or []) if x.get("ok")]
            bad = [x for x in (r or []) if not x.get("ok")]
            self.scan_dup()
            msg = "已删除 %d 个副本" % len(ok)
            if bad:
                msg += "，%d 个未成功（见回收站/占用）" % len(bad)
            info(self, msg)

        Tasks.run(self, lambda: S.delete_paths(paths), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "删除失败", m))[1])

    def _build_usage(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        self.btn_usage = btn("开始扫描", "Primary")
        bar.addWidget(self.btn_usage)
        self.ctl_usage = ScanCtl(self.btn_usage, lambda *_: self.scan_usage())
        bar.addWidget(QLabel("只显示 ≥"))
        self.cb_usage_min = QComboBox()
        self.cb_usage_min.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        for label, val in (("10 MB", 10 * 1024 * 1024), ("100 MB", 100 * 1024 * 1024),
                           ("1 GB", 1024 ** 3)):
            self.cb_usage_min.addItem(label, val)
        self.cb_usage_min.setCurrentIndex(1)
        bar.addWidget(self.cb_usage_min)
        bar.addStretch(1)
        self.pill_usage = pill("未扫描", "")
        bar.addWidget(self.pill_usage)
        v.addLayout(bar)
        f, box = card("占用 Top 目录")
        self.tb_usage = make_table(["目录", "占用", "占比", "文件数"], sortable=True)
        attach_reveal(self.tb_usage, lambda t, r: t.item(r, 0).text())
        self.tb_usage.setColumnWidth(0, 300)   # 原来 34px 连「目录」表头都放不下
        box.addWidget(self.tb_usage, 1)
        v.addWidget(f, 1)
        return w

    def scan_usage(self):
        self.win.busy("正在统计目录占用…")
        self.tb_usage.setRowCount(0)
        mn = self.cb_usage_min.currentData()

        def done(r):
            self.win.idle()
            rows, total = r or ([], 0)
            t = self.tb_usage
            t.blockSignals(True)
            t.setSortingEnabled(False)
            t.setRowCount(0)
            for x in rows:
                i = t.rowCount()
                t.insertRow(i)
                p = SortItem(x["path"])
                p.setFlags(p.flags() & ~Qt.ItemIsEditable)
                p.setToolTip(x["path"])
                t.setItem(i, 0, p)
                sz = SortItem(fmt_bytes(x["bytes"]))
                sz.setFlags(sz.flags() & ~Qt.ItemIsEditable)
                sz.setData(Qt.UserRole + 1, x["bytes"])
                t.setItem(i, 1, sz)
                pc = SortItem("%.1f%%" % x["pct"])
                pc.setFlags(pc.flags() & ~Qt.ItemIsEditable)
                pc.setData(Qt.UserRole + 1, x["pct"])
                pc.setForeground(QBrush(QColor(T.get_color("BLUE", self.win.dark))))
                t.setItem(i, 2, pc)
                fc = SortItem(str(x["files"]))
                fc.setFlags(fc.flags() & ~Qt.ItemIsEditable)
                fc.setData(Qt.UserRole + 1, x["files"])
                t.setItem(i, 3, fc)
            t.setSortingEnabled(True)
            t.setColumnWidth(0, 560)
            t.setColumnWidth(1, 100)
            t.setColumnWidth(2, 80)
            t.setColumnWidth(3, 90)
            t.blockSignals(False)
            self.pill_usage.setText("扫描范围合计 %s · Top %d" % (fmt_bytes(total), len(rows)))

        Tasks.run(self, lambda: S.folder_usage(
            top=60, min_size=mn, should_stop=self.ctl_usage.stop_flag),
                  done, ctl=self.ctl_usage,
                  on_fail=lambda m: (self.win.idle(), warn(self, "统计失败", m))[1])

    def _build_diskscan(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("选择磁盘"))
        self.cb_drive = QComboBox()
        self.cb_drive.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.cb_drive.setMinimumWidth(280)
        self.cb_drive.currentIndexChanged.connect(self._dk_drive_changed)
        bar.addWidget(self.cb_drive)
        self.btn_dk = btn("开始扫描", "Primary")
        bar.addWidget(self.btn_dk)
        bar.addWidget(QLabel("只显示 ≥"))
        self.cb_dk_min = QComboBox()
        self.cb_dk_min.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        # 默认「全部」——**不丢任何文件夹**，按大小排序自己看哪几个大
        for label, val in (("全部", 0), ("100 MB", 100 * 1024 * 1024),
                           ("1 GB", 1024 ** 3), ("10 GB", 10 * 1024 ** 3)):
            self.cb_dk_min.addItem(label, val)
        self.cb_dk_min.setCurrentIndex(0)
        bar.addWidget(self.cb_dk_min)
        bar.addStretch(1)
        self.pill_dk = pill("未扫描", "")
        bar.addWidget(self.pill_dk)
        v.addLayout(bar)

        # ---- 搜索（扫完/扫描中都能搜；回车即搜）----
        srow = QHBoxLayout()
        srow.addWidget(QLabel("搜索"))
        self.ed_dk = QLineEdit()
        self.ed_dk.setPlaceholderText("文件夹名，或 ≥%d MB 的文件名"
                                      % (S._BIG_FILE_MIN // 1024 // 1024))
        self.ed_dk.setMaximumWidth(340)
        self.ed_dk.returnPressed.connect(self.dk_search)
        srow.addWidget(self.ed_dk)
        srow.addWidget(btn("搜索", on_click=self.dk_search))
        srow.addWidget(btn("清除搜索", on_click=self.dk_search_clear))
        srow.addWidget(btn("大文件 Top 100", on_click=self.dk_big_toggle,
                           tip="按大小列出扫描时记下的 ≥%d MB 文件（Top 100）"
                               % (S._BIG_FILE_MIN // 1024 // 1024)))
        srow.addSpacing(10)
        self.lb_dk_search = QLabel("")
        self.lb_dk_search.setObjectName("Muted")
        srow.addWidget(self.lb_dk_search, 1)
        v.addLayout(srow)

        # 扫描进度单独一行：塞进右上角的药丸会被挤断（「已发现 N 个文件夹 / N 个
        # 文件 / 已扫到 X」根本放不下），而且扫描时它是用户最想看的信息。
        self.lb_dk_stat = QLabel("")
        self.lb_dk_stat.setObjectName("Muted")
        self.lb_dk_stat.setWordWrap(True)
        self.lb_dk_stat.setVisible(False)
        v.addWidget(self.lb_dk_stat)

        v.addWidget(notice(
            "只读扫描，不删任何东西。搜索框可按文件夹名找，也能找 ≥%d MB 的大文件。"
            % (S._BIG_FILE_MIN // 1024 // 1024), "info"))
        f, box = card("文件夹占用（点目录展开子级）")
        # ⚠️ 树形结构下**不能**开表头全局排序：一排序父子行就错位了。
        # 排序改为「同级按占用降序」，在 _dk_render 里自己做。
        self.tb_dk = make_table(["目录", "占用", "占整盘", "文件数"],
                                sortable=False)
        # 展开/收起：点目录名或行首的箭头
        self.tb_dk.cellClicked.connect(self._dk_toggle)
        # 「在资源管理器里定位」要用真实路径 —— col0 的文字带了缩进和箭头，
        # 所以路径单独存在 UserRole 里
        attach_reveal(self.tb_dk,
                      lambda t, r: (t.item(r, 0).data(Qt.UserRole) or "")
                      if t.item(r, 0) else "")
        # 右键菜单：整份由 native_file_menu 给（standalone=True → 不再追加通用项）
        attach_row_menu(self.tb_dk, self._dk_menu, standalone=True)
        box.addWidget(self.tb_dk, 1)
        v.addWidget(f, 1)
        # 后台线程不能碰控件：扫描时只往这个列表里塞 (path, bytes, files, depth)，
        # 由定时器每 400ms 取一批并进树索引
        self._dk_inbox = []
        self._dk_n = 0
        # 父子索引：父目录 -> {子路径: (字节, 文件数)}
        # ⚠️ 值是**字典**不是列表：扫描期间同一个目录会先被 on_live 报一次
        #    （实时大小）、再被 on_dir 报一次（最终值），列的话会出现两行同名目录。
        self._dk_tree = {}
        self._dk_flat = {}           # 全量平表（搜索用）：路径 -> (字节, 文件数)
        self._dk_files = []          # 扫描顺手记下的大文件 [(路径, 字节)]
        self._dk_query = ""          # 当前搜索词（空 = 树视图）
        self._dk_view = "tree"       # "tree" | "big"（大文件 Top N 视图）
        self._dk_hits = []           # 搜索结果 [(路径, 字节, 文件数, 是否文件)]
        self._dk_colw = None         # 进搜索前的列宽快照（退出搜索时还原）
        self._dk_expanded = set()
        self._dk_root = ""
        self._dk_last_paint = 0.0
        self._dk_live = {"files": 0, "dirs": 0, "bytes": 0, "t0": time.time()}
        self._dk_timer = QTimer(self)
        self._dk_timer.setInterval(400)
        self._dk_timer.timeout.connect(self._dk_drain)
        self.ctl_dk = ScanCtl(self.btn_dk, self.scan_disk, resumable=True)
        self.refresh_drives()
        return w

    def _dk_menu(self, menu, table, row):
        """磁盘占用表的右键菜单：**纯 Windows 原生项**（见 native_file_menu）。"""
        it = table.item(row, 0)
        path = it.data(Qt.UserRole) if it else None
        if path:
            native_file_menu(menu, path, self)

    def _dk_cap_update(self):
        """「占整盘」的分母取**该盘总容量** —— 扫描期间一直有值，不会像
        「已扫到多少」那样刚开始是 0（那会让所有行的占比都显示 0.0%）。"""
        i = self.cb_drive.currentIndex()
        caps = getattr(self, "_dk_caps", [])
        self._dk_cap = caps[i] if 0 <= i < len(caps) else 0

    def refresh_drives(self):
        """列出所有磁盘（含移动盘，默认选第一个）。"""
        keep = self.cb_drive.currentData() if self.cb_drive.count() else None
        self.cb_drive.blockSignals(True)
        self.cb_drive.clear()
        self._dk_caps = []
        for d in S.list_drives():
            self.cb_drive.addItem("%s  %s可用 %s / 共 %s" % (
                d["root"], ("「%s」 " % d["label"]) if d["label"] else "",
                fmt_bytes(d["free"]), fmt_bytes(d["total"])), d["root"])
            self._dk_caps.append(d["total"])
        if keep:
            i = self.cb_drive.findData(keep)
            if i >= 0:
                self.cb_drive.setCurrentIndex(i)
        self.cb_drive.blockSignals(False)
        self._dk_cap_update()

    def _dk_drive_changed(self, _ix):
        """换盘：暂停中/已扫的结果都属于旧盘，直接丢掉重来。"""
        S.disk_scan_reset()
        self._dk_inbox = []
        self._dk_n = 0
        self._dk_tree = {}           # 旧盘的父子索引整棵丢掉
        self._dk_flat = {}
        self._dk_files = []
        self._dk_expanded = set()
        self._dk_root = self.cb_drive.currentData() or ""
        self._dk_clear_search(repaint=False)      # 换盘后旧搜索词没有意义了
        self._dk_cap_update()
        self.tb_dk.setRowCount(0)
        self.pill_dk.setText("未扫描")
        self._dk_stat("")
        if getattr(self, "ctl_dk", None):
            self.ctl_dk.finish(stopped=False)

    def dk_search(self, *_a):
        """按名字搜索：文件夹名，或扫描时顺手记下的**大文件**名。
        """
        q = (self.ed_dk.text() or "").strip()
        if not q:
            return self.dk_search_clear()
        key = q.lower()
        hits = []
        for path, (nb, fc) in self._dk_flat.items():
            if key in os.path.basename(path.rstrip("\\/")).lower():
                hits.append((path, nb, fc, False))
        for path, nb in self._dk_files:
            if key in os.path.basename(path).lower():
                hits.append((path, nb, 0, True))
        hits.sort(key=lambda x: -x[1])
        self._dk_query = key
        self._dk_view = "tree"          # 搜索覆盖显示（从大文件视图点搜索也回搜索结果）
        self._dk_hits = hits[:300]
        n_d = sum(1 for h in hits if not h[3])
        n_f = len(hits) - n_d
        more = "（只显示前 300 条，按占用降序）" if len(hits) > 300 else ""
        self._dk_search_label = ("搜索「%s」：文件夹 %d 个 · 大文件 %d 个%s"
                                 % (q, n_d, n_f, more))
        self.lb_dk_search.setText(self._dk_search_label)
        self._dk_render()
        self._dk_colw_apply(True)

    def _dk_colw_apply(self, searching):
        """搜索时把第一列加宽。
        """
        t = self.tb_dk
        if t.columnCount() < 4:
            return
        if searching:
            if self._dk_colw is None:
                self._dk_colw = [t.columnWidth(i) for i in range(t.columnCount())]
            t.setColumnWidth(0, max(420, int(t.viewport().width() * 0.58)))
        else:
            if self._dk_colw:
                for i, wd in enumerate(self._dk_colw):
                    t.setColumnWidth(i, wd)
            self._dk_colw = None

    def dk_search_clear(self, *_a):
        """清掉搜索，回到树视图。"""
        self._dk_clear_search()

    def dk_big_toggle(self):
        """切到 / 退出「大文件 Top 100」视图（复用树表，按大小降序）。"""
        if self._dk_view == "big":
            self._dk_view = "tree"
            self._dk_query = ""
            self._dk_hits = []
            self.lb_dk_search.setText("")
            self._dk_colw_apply(False)
            self._dk_render()
            return
        if not self._dk_files:
            return warn(self, "还没有大文件数据",
                        "先点「开始扫描」；扫描时会顺手记下 ≥%d MB 的文件。"
                        % (S._BIG_FILE_MIN // 1024 // 1024))
        self._dk_view = "big"
        self._dk_query = ""
        self._dk_hits = []
        self.ed_dk.clear()
        big = self._dk_files
        total = sum(nb for _p, nb in big)
        bsz, cnt = {}, {}
        for p, nb in big:
            ext = os.path.splitext(p)[1].lower() or "无扩展名"
            bsz[ext] = bsz.get(ext, 0) + nb
            cnt[ext] = cnt.get(ext, 0) + 1
        tops = "，".join("%s×%d %s" % (e, cnt[e], fmt_bytes(bsz[e]))
                        for e, _ in sorted(bsz.items(), key=lambda x: -x[1])[:4])
        self.lb_dk_search.setText(
            "大文件 Top 100（≥%d MB 共 %d 个 / 合计 %s）· 类型：%s"
            % (S._BIG_FILE_MIN // 1024 // 1024, len(big), fmt_bytes(total), tops))
        self._dk_render()
        self._dk_colw_apply(True)

    def _dk_clear_search(self, repaint=True):
        self._dk_query = ""
        self._dk_view = "tree"
        self._dk_hits = []
        self._dk_search_label = ""
        if hasattr(self, "ed_dk"):
            self.ed_dk.clear()
        if hasattr(self, "lb_dk_search"):
            self.lb_dk_search.setText("")
        self._dk_colw_apply(False)
        if repaint:
            self._dk_render()

    def _dk_row(self, path, nbytes, files, depth, flat=False):
        t = self.tb_dk
        i = t.rowCount()
        t.insertRow(i)
        kids = self._dk_tree.get(path) or {}
        if flat:
            # 搜索结果：一行就是一个绝对路径，不带箭头和缩进（点它也不展开）
            name = path
        else:
            exp = path in self._dk_expanded
            # 有子目录才给箭头；已展开用 ▾，未展开用 ▸
            mark = ("\u25be " if exp else "\u25b8 ") if kids else "\u00b7 "
            name = mark + "\u2003" * depth + (os.path.basename(path.rstrip("\\/"))
                                              or path)
        p = SortItem(name)
        p.setFlags(p.flags() & ~Qt.ItemIsEditable)
        p.setData(Qt.UserRole, path)          # 真实路径（供展开/定位用）
        tip = path
        if kids and not flat:
            tip += "\n（点击展开 %d 个子文件夹）" % len(kids)
        if S._is_protected_dir(path):
            tip += "\n系统目录：这里只统计占用，本工具不会去动它"
        p.setToolTip(tip)
        t.setItem(i, 0, p)
        sz = SortItem(fmt_bytes(nbytes))
        sz.setFlags(sz.flags() & ~Qt.ItemIsEditable)
        sz.setData(Qt.UserRole + 1, nbytes)
        t.setItem(i, 1, sz)
        pc = SortItem("%.1f%%" % (nbytes * 100.0 / self._dk_cap
                                  if self._dk_cap else 0.0))
        pc.setFlags(pc.flags() & ~Qt.ItemIsEditable)
        pc.setData(Qt.UserRole + 1, nbytes)
        pc.setForeground(QBrush(QColor(T.get_color("BLUE", self.win.dark))))
        t.setItem(i, 2, pc)
        fc = SortItem(str(files))
        fc.setFlags(fc.flags() & ~Qt.ItemIsEditable)
        fc.setData(Qt.UserRole + 1, files)
        t.setItem(i, 3, fc)

    def _dk_render(self):
        """按「当前展开到哪一层」重建可见行；有搜索词时改画搜索结果。
        """
        t = self.tb_dk
        t.blockSignals(True)
        t.setRowCount(0)
        if self._dk_query:
            for path, nb, fc, _is_file in self._dk_hits:
                self._dk_row(path, nb, fc, 0, flat=True)
            t.blockSignals(False)
            return
        if self._dk_view == "big":
            for path, nb in sorted(self._dk_files, key=lambda x: -x[1])[:100]:
                self._dk_row(path, nb, 0, 0, flat=True)
            t.blockSignals(False)
            return

        def walk(parent, depth):
            kids = self._dk_tree.get(parent) or {}
            for path, (nb, fc) in sorted(kids.items(), key=lambda x: -x[1][0]):
                self._dk_row(path, nb, fc, depth)
                if path in self._dk_expanded:
                    walk(path, depth + 1)

        walk(self._dk_root, 0)
        t.blockSignals(False)

    def _dk_toggle(self, row, col):
        """点一行展开 / 收起它的子文件夹（只看 col0/col1，避免误触其它列）。"""
        if col not in (0, 1):
            return
        if self._dk_query or self._dk_view == "big":
            return                  # 搜索/大文件结果是平表，没有层级可展开
        it = self.tb_dk.item(row, 0)
        path = it.data(Qt.UserRole) if it else None
        if not path or not (self._dk_tree.get(path)):
            return                      # 没有子目录：点了不做事（不是错）
        if path in self._dk_expanded:
            self._dk_expanded.discard(path)
        else:
            self._dk_expanded.add(path)
        self._dk_render()

    def _dk_drain(self, final=False):
        """把后台塞进 inbox 的目录并进**父子索引**，再按需重绘。

        ⚠️ 不再是「每来一条就插一行」：树形视图只画展开到的层级，
        扫描期间通常一个都没展开 → 每次重绘就画那几个主文件夹，很便宜。

        ⚠️ 用**赋值**（字典）而不是往列表里 append：扫描期间同一个目录会先被
        `on_live` 报一次（实时大小）、扫完再被 `on_dir` 报一次（最终值）。
        列表的话会出现两行同名目录（一个数字还在长、一个是准值）。
        """
        n = len(self._dk_inbox)
        if n:
            root_key = (self._dk_root or "").rstrip("\\/")
            for path, nbytes, files, _depth in self._dk_inbox:
                if path.rstrip("\\/") == root_key:
                    continue             # 根目录本身不是一行
                par = os.path.dirname(path.rstrip("\\/")) or self._dk_root
                self._dk_tree.setdefault(par, {})[path] = (nbytes, files)
                self._dk_flat[path] = (nbytes, files)
            del self._dk_inbox[:]
            self._dk_n = len(self._dk_flat)
        # 扫描中重绘要节流：主文件夹的顺序会随实时大小变化，画太勤会闪。
        # 0.6s 是折中 —— 数字看得出在长，又不至于每帧都在重排。
        now = time.time()
        if final or now - self._dk_last_paint > 0.6:
            self._dk_last_paint = now
            self._dk_render()
            if not final:
                lv = self._dk_live
                self._dk_stat(
                    "扫描中… 已发现 %d 个文件夹 / %d 个文件 / 已扫到 %s / %d 秒"
                    % (self._dk_n, lv.get("files", 0), fmt_bytes(lv.get("bytes", 0)),
                       int(time.time() - lv.get("t0", time.time()))))

    def _dk_stat(self, text, color=None):
        """扫描进度那行（空串 = 隐藏）。"""
        if not hasattr(self, "lb_dk_stat"):
            return
        self.lb_dk_stat.setText(text or "")
        self.lb_dk_stat.setVisible(bool(text))
        if color:
            self.lb_dk_stat.setStyleSheet("color: %s;" % color)

    def scan_disk(self, resume=False):
        drive = self.cb_drive.currentData()
        if not drive:
            return info(self, "没有可扫描的磁盘", "请确认磁盘已连接。")
        mn = self.cb_dk_min.currentData() or 0
        self._dk_live = {"files": 0, "dirs": 0, "bytes": 0, "t0": time.time()}
        self._dk_root = drive            # 树的根：这个盘的根目录
        if not resume:
            S.disk_scan_reset()          # 从头扫：丢掉上次的断点
            self._dk_inbox = []
            self._dk_n = 0
            self._dk_tree = {}
            self._dk_flat = {}
            self._dk_files = []
            self._dk_expanded = set()
            self._dk_clear_search(repaint=False)
            self.tb_dk.setRowCount(0)
        self.pill_dk.setText("扫描中…")
        self._dk_stat("扫描中… 正在读目录，数字会随扫描进度变大")
        self.win.busy("正在扫描 %s 的占用…" % drive)
        self._dk_timer.start()
        ctl = self.ctl_dk

        def done(r):
            self._dk_timer.stop()
            r = r or {}
            # 大文件列表（搜索用）只有扫完才拿得到 —— 它是随扫描顺手记的
            if r.get("big"):
                self._dk_files = list(r["big"])
            self._dk_drain(final=True)
            self.win.idle()
            stopped = bool(r.get("stopped"))
            ctl.finish(stopped=stopped)
            # 渲染交给树：同级按占用降序（_dk_render 里做），**不做全局排序**
            self._dk_drain(final=True)
            if self._dk_query:
                # 搜索中：把结果按最终数据重算一遍（扫描期间的数字是实时值）
                self.dk_search()
            if stopped:
                self.pill_dk.setText("已暂停")
                self._dk_stat("已暂停 · 已发现 %d 个文件夹 · 点「继续扫描」接着扫"
                              % self._dk_n,
                              T.get_color("WARN", self.win.dark))
            elif r.get("truncated"):
                # 目前 max_dirs 没传，走不到这里；留着是为了以后真加了上限时
                # 用户能一眼看出「没扫完」，而不是以为这就是全部。
                self.pill_dk.setText("⚠ 未扫完")
                self._dk_stat("⚠ 未扫完（到了目录数上限）· 已列出 %d 个文件夹"
                              % self._dk_n)
            else:
                # 「知道全部扫完才停止」：完成态必须说明白，别让用户猜
                self.pill_dk.setText("✓ 扫描完成")
                self._dk_stat(
                    "✓ 扫描完成 · 共 %d 个文件夹 / %d 个文件 / 合计 %s / %s 秒"
                    "（点目录展开子级）"
                    % (self._dk_n, r.get("files", 0),
                       fmt_bytes(r.get("total", 0)), r.get("secs", 0)),
                    T.get_color("OK", self.win.dark))
                if not self._dk_n:
                    warn(self, "这个盘上没扫到任何文件夹",
                         "确认盘符选对了。另外系统还原点/休眠文件不属于普通文件，"
                         "不计入这里。")

        Tasks.run(self, lambda: S.disk_usage_scan(
            drive, min_size=mn, resume=resume,
            on_dir=lambda p, b, f, d: self._dk_inbox.append((p, b, f, d)),
            # 实时大小：回报的是「当前目录 + 各级祖先」这条链，每 0.4s 一次。
            # 走**同一个** inbox —— 界面那边是按键覆盖，不会多出一行。
            on_live=lambda p, b, f, d: self._dk_inbox.append((p, b, f, d)),
            on_tick=self._dk_got_tick,
            should_stop=ctl.stop_flag),
            done,
            on_fail=lambda m: (self._dk_timer.stop(), ctl.finish(),
                               self.win.idle(), warn(self, "扫描失败", m))[3])

    def _dk_got_tick(self, nf, nd, tot):
        """扫描线程经 `on_tick` 回报总量（**在工作线程里被调**，只碰普通变量）。
        """
        self._dk_live["files"] = nf
        self._dk_live["dirs"] = nd
        self._dk_live["bytes"] = tot

    def _build_shred(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        v.addWidget(notice(
            "不可恢复：多轮随机数据覆写后删除；只处理单个文件，需管理员权限。", "warn"))
        bar = QHBoxLayout()
        bar.addWidget(btn("添加文件…", on_click=self.add_shred))
        bar.addWidget(btn("清空列表", on_click=self.clear_shred))
        bar.addWidget(QLabel("覆写轮数"))
        self.sp_shred = QSpinBox()
        self.sp_shred.setRange(1, 35)
        self.sp_shred.setValue(3)
        self.sp_shred.setMaximumWidth(72)
        bar.addWidget(self.sp_shred)
        bar.addStretch(1)
        self.btn_shred = btn("开始粉碎", "Danger", on_click=self.do_shred)
        self.btn_shred.setEnabled(False)
        bar.addWidget(self.btn_shred)
        v.addLayout(bar)
        f, box = card("待粉碎文件")
        self.tb_shred = make_table(["", "文件名", "完整路径", "大小", "修改时间"],
                                   sortable=True)
        attach_reveal(self.tb_shred, lambda t, r: t.item(r, 2).text())
        self.tb_shred.setColumnWidth(0, 34)
        box.addWidget(self.tb_shred, 1)
        v.addWidget(f, 1)
        return w

    def add_shred(self):
        files, _ = QFileDialog.getOpenFileNames(self, "选择要粉碎的文件")
        if not files:
            return
        t = self.tb_shred
        t.blockSignals(True)
        for p in files:
            if any(x["path"] == p for x in self.shred_rows):
                continue
            try:
                st = os.stat(p)
            except OSError:
                continue
            self.shred_rows.append({"path": p, "size": st.st_size, "mtime": st.st_mtime})
            i = t.rowCount()
            t.insertRow(i)
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            cb.setCheckState(Qt.Checked)
            cb.setData(Qt.UserRole, p)
            t.setItem(i, 0, cb)
            for col, val in ((1, os.path.basename(p)), (2, p),
                             (3, fmt_bytes(st.st_size)),
                             (4, time.strftime("%Y-%m-%d %H:%M",
                                               time.localtime(st.st_mtime)))):
                it = SortItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                t.setItem(i, col, it)
        t.blockSignals(False)
        self.btn_shred.setEnabled(bool(self.shred_rows))

    def clear_shred(self):
        self.shred_rows = []
        self.tb_shred.setRowCount(0)
        self.btn_shred.setEnabled(False)

    def do_shred(self):
        paths = [self.tb_shred.item(r, 0).data(Qt.UserRole)
                 for r in range(self.tb_shred.rowCount())
                 if self.tb_shred.item(r, 0)
                 and self.tb_shred.item(r, 0).checkState() == Qt.Checked]
        paths = [p for p in paths if p]
        if not paths:
            return info(self, "没有勾选任何文件。")
        if not confirm(self, "确认粉碎（不可恢复）",
                       "即将对 %d 个文件做多轮覆写并删除，<b>无法恢复</b>。\n\n%s\n\n确认继续？"
                       % (len(paths), "\n".join("· " + os.path.basename(p) for p in paths[:10])),
                       danger=True):
            return
        self.win.busy("正在粉碎…")
        passes = self.sp_shred.value()

        def done(r):
            self.win.idle()
            ok = [x for x in (r or []) if x.get("ok")]
            bad = [x for x in (r or []) if not x.get("ok")]
            left = {p for p in paths if os.path.exists(p)}
            self.shred_rows = [x for x in self.shred_rows if x["path"] in left]
            self.clear_shred()
            msg = "已粉碎 %d 个文件" % len(ok)
            if bad:
                msg += "\n%d 个失败：\n" % len(bad) + "\n".join(
                    "· %s（%s）" % (os.path.basename(x["path"]), x["note"]) for x in bad[:8])
            info(self, msg)

        Tasks.run(self, lambda: S.shred_files(paths, passes=passes), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "粉碎失败", m))[1])

    def refresh(self):
        """进页不自动扫描（扫磁盘很慢），由用户点「开始扫描」。"""
        for t in (self.tb_empty, self.tb_dup, self.tb_usage, self.tb_shred, self.tb_dk):
            t.setRowCount(0)
        self.empty_rows, self.dup_rows, self.usage_rows = [], [], []
        self.pill_empty.setText("未扫描")
        self.pill_dup.setText("未扫描")
        self.pill_usage.setText("未扫描")
        self.pill_dk.setText("未扫描")
        self.btn_empty_del.setEnabled(False)
        self.btn_dup_del.setEnabled(False)
        self._empty_sel()
        self._dup_sel()
        self.refresh_drives()      # 期间可能插了 U 盘 / 换了盘
        if getattr(self, "cb_dup_drive", None) is not None:
            self.refresh_dup_drives()      # 重复查找的选盘同理
        # 整盘扫描的会话状态与定时器一起收掉，别留着上一次的断点
        S.disk_scan_reset()
        self._dk_inbox = []
        self._dk_n = 0
        if getattr(self, "_dk_timer", None) is not None:
            self._dk_timer.stop()
        for c in ("ctl_dk", "ctl_empty", "ctl_dup", "ctl_usage"):
            ctl = getattr(self, c, None)
            if ctl is not None:
                ctl.finish()
