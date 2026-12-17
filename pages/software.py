# -*- coding: utf-8 -*-
"""软件管理页面。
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

from pages._common import UwpPanel, InstallMonitorPanel, LeftoverPanel

class SoftwarePage(Page):
    title = "软件管理"

    SORTS = [("名称", "name"), ("大小", "size"), ("安装日期", "date")]

    def __init__(self, win):
        super().__init__(win)
        self.all = []
        self.hotfix = None          # 已安装更新（切到「更新补丁」时按需读，不预加载）
        self._icons = {}
        # 三个页签：已安装软件 / 预装应用（UWP）/ 安装监视。
        # 不另开大类 —— 都是「这台机器上装了什么、装的时候动了什么」，放一起更顺。
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 18)
        outer.setSpacing(12)
        self.tabs = QTabWidget()
        # 允许压缩：QTabWidget 的内容最小宽会随标签页里的表格/长文本变大，
        # 反过来把整页顶宽（800×600 下 software/tools/regtool 三页因此溢 92/47/22px）。
        # 设为 Ignored 后它跟着页面宽度走，内部表格自己出横向滚动条。
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.tabs.setMinimumWidth(0)
        outer.addWidget(self.tabs, 1)
        _w1 = QWidget()
        root = QVBoxLayout(_w1)          # 原来的 root 改挂到第一个页签上
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(12)
        self.tabs.addTab(_w1, "已安装软件")

        bar = QHBoxLayout()
        self.q = QLineEdit(); self.q.setPlaceholderText("搜索程序名 / 发布者")
        self.q.setMaximumWidth(260)
        self.q.textChanged.connect(self.filter)
        self.n = pill("共 0 个", "")
        # 隐藏：分类按钮已经带数量了，这行小字重复且窄屏必被截断（"自装 175 · 系统…"）
        self.n.setVisible(False)
        bar.addWidget(self.q)
        bar.addWidget(self.n)
        # 分类切换：全部 / 自己安装 / 系统与商店（QButtonGroup 保证互斥）
        self._kind = "user"    # 「全部」按钮已按用户要求移除，默认停在「软件」
        self._seg = QButtonGroup(self)
        self._seg.setExclusive(True)
        seg = QHBoxLayout(); seg.setSpacing(6)
        self._seg_btns = {}
        # 「全部」已按用户要求移除（按钮太多显得拥挤）；需要看全部时用搜索框或
        # 切到「系统 / 商店」。「我安装的」改名为更短的「软件」。
        _SEG = (("软件", "user", "你自己安装的软件。判定：非系统组件、发布商不含 Microsoft、"
                                 "名称不含 Windows/驱动/运行库等关键字"),
                ("系统 / 商店", "system", "Windows 自带组件、驱动、运行库，以及微软商店应用。"
                                          "这类一般不建议卸载"),
                ("最近安装", "recent", "最近 30 天内安装的（按 ARP 的安装日期，已统一日期格式）"),
                ("更新补丁", "update", "Windows 更新补丁（KB）。补丁不能在这里卸载，"
                                       "只能查看 KB 详情"))
        for _i, (_label, _key, _tip) in enumerate(_SEG):
            b = QPushButton(_label)
            b.setObjectName("SegBtn")
            b.setCheckable(True)
            b.setChecked(_key == self._kind)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(_tip)
            b.clicked.connect(lambda _c=False, k=_key: self.set_kind(k))
            self._seg.addButton(b, _i)
            self._seg_btns[_key] = (b, _label)
            seg.addWidget(b)
        bar.addLayout(seg)
        # ⚠️ 「排序 / 名称 / 降序」三个控件已按用户要求从界面移除 ——
        # 表头每一列都能点着排序，这三个属于纯冗余（还占一行宽度）。
        # 对象仍然创建：filter() 里要读 sort_combo.currentData() 和 sort_desc，
        # 删掉会 AttributeError；只是**不加进布局**，所以看不见。
        self.sort_combo = QComboBox()
        for label, key in self.SORTS:
            self.sort_combo.addItem(label, key)
        self.sort_combo.setCurrentIndex(0)
        self.sort_combo.currentIndexChanged.connect(self.filter)
        self.sort_desc = True
        self.btn_order = btn("降序", on_click=self.toggle_order)
        bar.addStretch(1)
        self.btn_orphan = btn("扫描卸载残留")
        bar.addWidget(self.btn_orphan)
        self.ctl_orphan = ScanCtl(self.btn_orphan,
                                  lambda *_: self.orphan_scan())
        # ⚠️ 必须绑 `reload` 而不是 `refresh`：`refresh()` 走 `run_cached`，
        # 第二次点会**命中会话缓存直接回放旧数据** —— 按钮看着按了，列表纹丝不动。
        # `reload()` 先 `sess_invalidate()` 再读，才是真正的「重新读一遍系统」。
        bar.addWidget(btn("刷新", on_click=lambda: self.reload()))
        root.addLayout(bar)

        self.table = make_table(["程序名", "发布者", "版本", "大小", "安装日期", "架构"],
                                sortable=True)
        # 初始列宽按内容分布。默认是各列均分 160 —— 程序名和「架构」一样宽，
        # 窗口一窄先把程序名压成「雷...」（用户截图就是这样）。
        # 只设一次：之后 _ColFit 的基准取这一档，用户的拖拽由列宽记忆负责。
        for _i, _w in enumerate((300, 170, 110, 120, 110, 80)):
            self.table.setColumnWidth(_i, _w)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)  # 支持多选（批量）
        attach_reveal(self.table, self._reveal_path)      # 右键「定位文件夹」
        attach_row_menu(self.table, self._row_menu)       # 右键软件动作
        # 双击任意一行 → 详细信息（用户反馈「点击软件没有弹窗」，原来压根没做）
        self.table.itemDoubleClicked.connect(
            lambda it: self._show_detail(self._row_item(it.row())))
        root.addWidget(self.table, 1)

        act = QHBoxLayout()
        self.btn_uninstall = btn("卸载所选", "Danger", on_click=self.uninstall)
        self.btn_uninstall.setEnabled(self.win.admin_mode)
        act.addWidget(self.btn_uninstall)
        # 卸载方式（勾选「卸载字符串」）：默认调自带卸载程序、弹它
        # 自己的界面；勾上则走静默卸载（7-Zip 的 `Uninstall.exe /S` 那种），
        # 批量卸载时不用一个个点。没有静默命令的程序会自动退回交互式。
        self.cb_quiet = QCheckBox("静默卸载（不弹界面）")
        self.cb_quiet.setToolTip(
            "勾上后用程序自带的 QuietUninstallString 卸载，不弹任何界面。\n"
            "适合批量卸载；界面看不到进度，只能等日志里的结果。\n"
            "本机 348 个程序里约 19% 提供了静默命令，其余的会自动退回交互式。\n"
            "MSI 程序则切换 msiexec 的 /qn（全静默）与 /qb（显示进度条）。")
        self.cb_quiet.setChecked(bool(self.win.settings.get("uninstall_quiet")))
        self.cb_quiet.toggled.connect(self._on_quiet_toggle)
        act.addWidget(self.cb_quiet)
        act.addStretch(1)
        self.info_lb = QLabel(""); self.info_lb.setObjectName("Muted")
        self.info_lb.setWordWrap(True)
        act.addWidget(self.info_lb)
        # 卸载等待时的「中止等待」：默认隐藏，等待期间显示，点一下提前结束等待
        # （不再干等到超时）。回调由 _do_uninstall 里注入。
        self.btn_abort = btn("中止等待", "Warn", on_click=self._abort_uninstall)
        self.btn_abort.setVisible(False)
        act.addWidget(self.btn_abort)
        root.addLayout(act)

        # 第二个页签：预装应用（首次点开才去查 —— 那要起一次 PowerShell，约 2 秒）
        self.uwp = UwpPanel(win)
        self.tabs.addTab(self.uwp, "预装应用")
        # 第三个页签：安装监视
        self.imon = InstallMonitorPanel(win)
        self.tabs.addTab(self.imon, "安装监视")
        # 第四个页签：残留目录（全局巡检，只报告不删除）
        self.lo = LeftoverPanel(win)
        self.tabs.addTab(self.lo, "残留目录")
        self.tabs.currentChanged.connect(self._on_tab)

    def _on_tab(self, ix):
        """后两个页签：第一次点开才加载，别让它拖慢整个软件管理页。"""
        if ix == 1 and not self.uwp.loaded:
            self.uwp.first_show()
        elif ix == 2:
            self.imon.first_show()

    def refresh(self):
        Tasks.run_cached(self, "sw", S.list_software, self._got)
        # 预装应用只在自己被打开过之后才跟着刷新（没打开过就别白跑 PowerShell）
        if getattr(self, "uwp", None) is not None and self.uwp.loaded:
            self.uwp.refresh()

    def reload(self, clear_icons=True):
        """整页刷新：各页签的数据一起失效后重读。

        ⚠️ 必须同时清 **两层** 缓存，少清一层就会出现「刷新按钮点了没反应」：
          1. 页面的 `sess_invalidate()` —— Tasks.run_cached 的会话缓存
          2. `S.invalidate_software_cache()` —— server 里 `_SOFTWARE_CACHE`
             （`list_software(force=False)` 会直接回放它）

        clear_icons：默认 True（手动点「刷新」时清，程序更新后图标不会张冠李戴）。
        卸载完成后传 False —— 卸载→扫残留是连着的，重读 368 个程序 + 重新走系统外壳
        取一遍图标会让中间卡几秒，这里图标其实没变，跳过能明显更快。
        """
        self.sess_invalidate()
        try:
            S.invalidate_software_cache()
        except Exception:                                    # noqa: BLE001
            pass
        if clear_icons:
            try:
                self._icons.clear()
                self._icon_cache = {}
            except Exception:                                # noqa: BLE001
                pass
        if getattr(self, "uwp", None) is not None:
            self.uwp.sess_invalidate()
        self.refresh()

    def _got(self, lst):
        self.all = lst
        self.filter()

    def _icon(self, it):
        """从 DisplayIcon 提取程序图标（QFileIconProvider 走系统外壳，带缓存）。"""
        name = it["name"]
        if name in self._icons:
            return self._icons[name]
        from PySide6.QtWidgets import QFileIconProvider
        icon = QFileIconProvider().icon(QFileIconProvider.File)
        raw = (it.get("icon") or "").strip()
        if raw:
            path = raw.split('",')[0].strip('"').strip()
            if "," in path:
                path = path.rsplit(",", 1)[0].strip().strip('"')
            if path and os.path.exists(path):
                try:
                    if path.lower().endswith(".ico"):
                        icon = QIcon(path)
                    else:
                        icon = QFileIconProvider().icon(QFileInfo(path))
                except Exception:
                    pass
        self._icons[name] = icon
        return icon

    def _date_key(self, s):
        """按日期排序用的键。ARP 日期格式不统一（YYYYMMDD / M/D/YYYY），
        先用 S.norm_date 归一再比大小，归一失败退回「抽取数字」老逻辑。"""
        d = S.norm_date(s)
        if d:
            return int(d)
        d = "".join(ch for ch in (s or "") if ch.isdigit())
        return int(d) if d else 0

    def _reveal_path(self, table, row):
        """软件表右键「定位文件夹」：优先安装目录，其次图标 / 卸载程序所在位置。"""
        it = table.item(row, 0)
        idx = it.data(Qt.UserRole) if it is not None else None
        rows = getattr(self, "_rows", [])
        if idx is None or not (0 <= idx < len(rows)):
            return ""
        x = rows[idx]
        loc = str(x.get("location") or "").strip().strip('"')
        if loc and os.path.isdir(loc):
            return loc
        icon = str(x.get("icon") or "").split(",")[0].strip().strip('"')
        if icon and os.path.exists(icon):
            return icon
        for cmd in (x.get("uninstall"), x.get("quiet")):
            exe, _a = S.parse_uninstall_cmd(cmd or "")
            if exe and os.path.exists(exe):
                return exe
        return loc or icon

    def toggle_order(self):
        self.sort_desc = not self.sort_desc
        self.btn_order.setText("降序" if self.sort_desc else "升序")
        self.filter()

    def set_kind(self, k):
        """切换「全部 / 我安装的 / 系统与商店 / 最近安装 / 更新补丁」。"""
        self._kind = k
        if k == "update" and getattr(self, "hotfix", None) is None:
            # 已安装更新不在 ARP 名单里（Win10 累积更新早已搬走），必须单独查
            self.hotfix = []
            self.n.setText("正在读取已安装更新…")
            self.filter()                 # 立刻切到更新视图（此时为空），
                                          # 别让上一个分类的行留在表里冒充补丁
            Tasks.run(self, lambda: S.list_hotfix(), self._got_hotfix,
                      on_fail=lambda m: (setattr(self, "hotfix", []),
                                         self.n.setText("读取更新失败：%s" % m[:40]),
                                         self.filter()))
            return
        self.filter()

    def _got_hotfix(self, rows):
        """把 Get-HotFix 结果整形成与已装软件一致的形状，再走同一套填表/排序。"""
        self.hotfix = [{
            "name": x.get("name") or x.get("kb") or "",
            "kb": True, "hotfix": True, "kbno": x.get("kb") or "",
            "version": "", "publisher": x.get("by") or "Windows Update",
            "size": 0, "date": x.get("date") or "",
            "uninstall": "", "quiet": "", "location": "", "icon": "",
            "modify": "",
            # 补丁没有官网，但微软有一个公开的 KB 详情页可用
            "url": ("https://support.microsoft.com/help/%" + (x.get("kb") or ""))
                   if x.get("kb") else "",
            "bit": "",
            "kind": "update", "desc": x.get("desc") or "",
        } for x in (rows or [])]
        if getattr(self, "_kind", "all") == "update":
            self.n.setText("更新补丁 %d 条 · 点左侧其它分类可返回" % len(self.hotfix))
        self.filter()

    def _rows_for(self, kind, match):
        """按分类取行。「更新补丁」走独立的 Get-HotFix 结果，不混 ARP。"""
        if kind == "update":
            return [x for x in (getattr(self, "hotfix", None) or []) if match(x)]
        if kind == "recent":                              # 最近 30 天安装
            import datetime as _dt
            cutoff = (_dt.date.today() - _dt.timedelta(days=30)).strftime("%Y%m%d")
            # ⚠️ 不能直接比较原始 date 字符串：ARP 里混了 '5/26/2024' 这种美式格式，
            # 而 '5/26/2024' >= '20260927' 为 True（'5' > '2'）—— 两年前的软件
            # 会被当成「最近安装」。只归一化用于比较的副本，原值照旧显示。
            return [x for x in self.all
                    if S.norm_date(x.get("date")) >= cutoff and match(x)]
        if kind == "all":
            return [x for x in self.all if match(x)]
        return [x for x in self.all if x.get("kind") == kind and match(x)]

    def filter(self):
        kw = self.q.text().strip().lower()
        self._icon_queue = []      # 图标分批队列（见 _drip_icons）

        def match(x):
            return (not kw or kw in (x["name"] + " " + (x["publisher"] or "")).lower())

        kind = getattr(self, "_kind", "all")
        rows = self._rows_for(kind, match)
        key = self.sort_combo.currentData() or "name"
        if key == "size":
            rows.sort(key=lambda x: x["size"] or 0, reverse=self.sort_desc)
        elif key == "date":
            rows.sort(key=lambda x: self._date_key(x["date"]), reverse=self.sort_desc)
        else:
            rows.sort(key=lambda x: x["name"].lower(), reverse=self.sort_desc)
        n_user = len([x for x in self.all if x.get("kind") == "user"])
        if kind == "update":
            self.n.setText("已安装更新 %d 条 · 其余分类共自装 %d / 系统 %d"
                           % (len(rows), n_user, len(self.all) - n_user))
        else:
            self.n.setText("自装 %d · 系统 %d · 显示 %d"
                           % (n_user, len(self.all) - n_user, len(rows)))
        was_sorted = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for idx, x in enumerate(rows):
            i = self.table.rowCount()
            self.table.insertRow(i)
            # 卸载器已丢失的条目：名字后面挂标记 + 橙色 + 明确 tooltip。
            # 这类程序点「卸载」只会报「文件不存在」，提前标出来省一次踩坑。
            _missing = bool(x.get("uninstaller_missing"))
            it0 = SortItem(x["name"] + ("   ⚠ 卸载器已丢失" if _missing else ""))
            it0.setFlags(it0.flags() & ~Qt.ItemIsEditable)
            # ⚠️ 图标不能在这里同步取：368 个程序要逐个走系统外壳读 exe/ico 资源，
            # 实测 3.6 秒 —— 首屏全花在图标上，列表 4 秒才出来。
            # 先填文字，图标进队列由 _drip_icons 分批补（见下方）。
            if _missing:
                it0.setToolTip(
                    "%s\n\n⚠ 它的卸载程序文件已不存在，点「卸载」只会报错。\n"
                    "这个条目其实是残留 —— 可以用「残留清理 / 扫描卸载残留」直接清掉。"
                    % x["name"])
                it0.setForeground(QColor(T.get_color("WARN", self.win.dark)))
            else:
                it0.setToolTip(x["name"])
            it0.setData(Qt.UserRole, idx)      # 记住原始行号，排序后仍能对上数据
            self.table.setItem(i, 0, it0)
            self._icon_queue.append((it0, x))
            bit = x.get("bit") or ""
            for c, v in enumerate([x["publisher"], x["version"],
                                   fmt_bytes(x["size"] * 1024) if x["size"] else "",
                                   self._date_disp(x.get("date")),
                                   (bit + " 位") if bit else ""], start=1):
                _v = "" if v is None else str(v)
                it = SortItem(_v if _v.strip() else "—")
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                num = _sort_num(v)
                if num is not None:
                    it.setData(Qt.UserRole + 1, num)
                it.setToolTip("" if v is None else str(v))
                self.table.setItem(i, c, it)
            self.table.setRowHeight(i, 30)
        if was_sorted:
            self.table.setSortingEnabled(True)
        if not getattr(self, "_cols_set", False):
            # 只在首次设：原来每次 filter 都重设回 300，用户把"程序名"列拖宽后
            # 点一下刷新就被打回原样（和"框格越点越窄"是同一类毛病）。
            self.table.setColumnWidth(0, 300)
            self._cols_set = True
        self._rows = rows
        self._update_seg_counts()
        QTimer.singleShot(0, self._drip_icons)

    @staticmethod
    def _date_disp(raw):
        """安装日期显示成 YYYY/MM/DD。

        数据里是 8 位数字（20261027），直接给你看就是一串数字，认不出是哪天。
        只在**显示**时格式化，底层仍用 8 位数字做排序和「最近 30 天」判断。
        """
        if not raw:
            return "\u2014"
        try:
            d = S.norm_date(raw)
        except Exception:                                    # noqa: BLE001
            d = ""
        if len(d) == 8 and d.isdigit():
            return "%s/%s/%s" % (d[:4], d[4:6], d[6:8])
        return str(raw)

    def _update_seg_counts(self):
        """分类按钮上显示各自有多少条。

        原来只有「全部 / 我安装的 / 系统·商店 / 最近安装 / 更新补丁」五个光秃秃的
        按钮，点进去才知道有多少、也看不出判据 —— 用户反馈"分类太乱"。
        """
        if not hasattr(self, "_seg_btns"):
            return
        alls = getattr(self, "all", None) or []
        cnt = {"all": len(alls), "user": 0, "system": 0, "recent": 0}
        for x in alls:
            k = x.get("kind")
            if k in ("user", "system"):
                cnt[k] = cnt.get(k, 0) + 1
        try:
            import datetime as _dt
            _cut = (_dt.date.today() - _dt.timedelta(days=30)).strftime("%Y%m%d")
            cnt["recent"] = len([x for x in alls
                                 if S.norm_date(x.get("date")) >= _cut])
        except Exception:                                    # noqa: BLE001
            cnt["recent"] = 0
        cnt["update"] = len(getattr(self, "hotfix", None) or [])
        for key, (b, label) in self._seg_btns.items():
            try:
                b.setText("%s (%d)" % (label, cnt.get(key, 0)))
                b.setMinimumWidth(b.sizeHint().width())   # 数字变化后防被压扁
            except Exception:                                # noqa: BLE001
                pass

    def _drip_icons(self):
        """分批补程序图标（每拍 40 个）。
        """
        q = getattr(self, "_icon_queue", None) or []
        batch, self._icon_queue = q[:40], q[40:]
        for it0, x in batch:
            try:
                it0.setIcon(self._icon(x))
            except Exception:
                pass
        if self._icon_queue:
            QTimer.singleShot(0, self._drip_icons)

    def _current(self):
        r = self.table.currentRow()
        if r < 0 or r >= self.table.rowCount():
            return None
        it = self.table.item(r, 0)
        idx = it.data(Qt.UserRole) if it else None
        if idx is None:
            idx = r
        rows = getattr(self, "_rows", [])
        if idx < 0 or idx >= len(rows):
            return None
        return rows[idx]

    def _on_quiet_toggle(self, on):
        """「静默卸载」勾选：记住选择（下次打开还是这个状态）。"""
        self.win.settings["uninstall_quiet"] = bool(on)
        settings_save(self.win.settings)

    def uninstall(self):
        """按钮「卸载所选」：对当前行执行卸载。"""
        it = self._current()
        if not it:
            return info(self, "请先在列表中选择一个程序。")
        self._do_uninstall(it)

    # ---------- 右键菜单（动作与顺序） ----------
    def _row_item(self, row):
        """按表格行号取原始程序数据（排序后仍正确：读 UserRole 里记的原索引）。"""
        if row < 0 or row >= self.table.rowCount():
            return None
        it = self.table.item(row, 0)
        idx = it.data(Qt.UserRole) if it is not None else None
        rows = getattr(self, "_rows", [])
        if idx is None or not (0 <= idx < len(rows)):
            return None
        return rows[idx]

    def _selected_items(self):
        """当前选中的程序（去重，保持显示顺序）—— 供批量操作使用。"""
        out, seen = [], set()
        for r in sorted({i.row() for i in self.table.selectedIndexes()}):
            x = self._row_item(r)
            if x is None:
                continue
            sig = (x["name"], x.get("version"), x.get("publisher"))
            if sig in seen:
                continue
            seen.add(sig)
            out.append(x)
        return out

    def _show_detail(self, it):
        """弹出软件详情（字段一次列全 + 卸载/扫描残留/打开目录/复制）。"""
        if not it:
            return
        from pages.dialogs import SoftwareDetailDialog
        dlg = SoftwareDetailDialog(
            self, it, dark=bool(getattr(self.win, "dark", False)),
            on_uninstall=lambda x: self._do_uninstall(x),
            on_scan=lambda x: self._scan_residual(x))
        dlg.exec()
        dlg.deleteLater()

    def _row_menu(self, m, table, row):
        """内容区右键菜单：卸载 / 强删条目 / 修改 / 打开目录·注册表·官网 / 搜索…"""
        it = self._row_item(row)
        if it is None:
            return
        admin = bool(self.win.admin_mode)
        has_cmd = bool(it.get("quiet") or it.get("uninstall"))
        sel = self._selected_items()

        def add(text, fn, enabled=True):
            a = m.addAction(text)
            a.setEnabled(bool(enabled))
            # ⚠️ 三版试出来的结论：
            #   singleShot(0)  → 菜单 teardown 当口，回调容易丢（点了没反应）
            #   exec 后同步调 → 同上，第一次点经常不生效（要再点一次）
            #   triggered + 200ms → 菜单彻底关闭、事件循环稳定后再跑，最可靠。
            # 这行 print 是给「还是不生效」时定位用的：能看到底有没有触发。
            def _fire(_c=False, f=fn, t=text):
                print("[row_menu] 触发: %s" % t)
                QTimer.singleShot(200, f)
            a.triggered.connect(_fire)
            return a

        if it.get("hotfix"):
            # 补丁行不是普通程序：没有卸载命令、没有安装目录/注册表位置，
            # 给的是「查这个 KB」而不是一排点不动的灰项。
            add("在浏览器中查看该 KB 详情", lambda: self._do_open_url(it),
                bool(it.get("url")))
            add("复制 KB 编号", lambda: self._do_copy_kb(it), True)
            add("用 Google 搜索此补丁", lambda: self._do_google(it), True)
            return

        # 不按 admin 置灰：灰按钮让人以为功能坏了。允许点，进去再引导提权。
        add("查看详情…", lambda: self._show_detail(it), True)
        m.addSeparator()
        add("卸载", lambda: self._do_uninstall(it), has_cmd)
        add("修改 / 修复安装", lambda: self._do_modify(it),
            bool(it.get("modify")))
        m.addSeparator()
        add("强制删除此条目（仅注册表）", lambda: self._do_force_remove(it), True)
        add("强制删除所选的 %d 个条目" % len(sel),
            lambda: self._do_force_remove_many(sel), admin and len(sel) > 1)
        m.addSeparator()
        add("打开安装目录", lambda: self._do_open_dir(it))
        add("打开注册表位置", lambda: self._do_open_reg(it))
        add("访问程序官网", lambda: self._do_open_url(it), bool(it.get("url")))
        add("用 Google 搜索", lambda: self._do_google(it))
        add("在 Microsoft Store 中打开", lambda: self._do_store(it),
            it.get("kind") == "system")

    def _do_copy_kb(self, it):
        kb = it.get("kbno") or ""
        if not kb:
            return
        QApplication.clipboard().setText(kb)
        self.info_lb.setText("已复制补丁编号 %s" % kb)

    def _need_admin(self):
        """非管理员时的统一引导：不是干巴巴说"已禁用"，而是问要不要现在就提权重启。

        原来右键「卸载」在某些情况下是灰的、或者点了只弹一句"当前为普通模式"，
        用户会觉得"这功能根本不能用"。改成可点 + 一键提权。
        """
        if self.win.admin_mode:
            return False
        if confirm(self, "需要管理员权限",
                   "这个操作要读写系统注册表，必须以管理员身份运行。\n\n"
                   "现在以管理员身份重启 win系统工具箱 吗？\n"
                   "（重启后请再操作一次，当前窗口会保留为普通模式）",
                   danger=True):
            import app as _A
            _A.relaunch_as_admin()
        return True

    def _abort_uninstall(self):
        """点「中止等待」：设停止标志，让后台的卸载轮询提前结束（按取消处理）。"""
        _stop = getattr(self, "_uninstall_stop", None)
        if _stop is not None:
            try:
                _stop()
            except Exception:                                # noqa: BLE001
                pass
        self.info_lb.setText("正在中止等待…")
        try:
            self.btn_abort.setEnabled(False)
        except Exception:                                    # noqa: BLE001
            pass

    def _do_uninstall(self, it):
        """卸载：记录快照 → 调原厂卸载程序并等它结束 → 询问后扫描对比残留。"""
        if it.get("hotfix"):
            return info(self, "已安装的更新补丁不能在这里卸载。\n\n"
                              "要移除某个更新补丁，请到「设置 → Windows 更新 → 高级选项 →"
                              "查看更新历史记录」，或用 DISM / wusa 单独卸载。")
        if not self.win.admin_mode:
            return self._need_admin()
        # ⚠️ 默认必须**优先 UninstallString**。QuietUninstallString 是静默卸载
        # （典型：7-Zip 的 `Uninstall.exe /S`），**不弹任何界面** —— 用户点完卸载
        # 什么都没看到，只会以为"没能调用它自带的卸载程序"，还得干等它静默跑完。
        # 本机 348 个程序里 19% 带 quiet，命中面不小。
        # 只有**用户主动勾了「静默卸载」**、或确实没有交互式命令时才走静默
        # （勾选「卸载字符串」，批量卸载时省事）。
        _cu = (it.get("uninstall") or "").strip()
        _cq = (it.get("quiet") or "").strip()
        want_quiet = bool(getattr(self, "cb_quiet", None)
                          and self.cb_quiet.isChecked())
        if want_quiet and _cq:
            cmd, interactive = _cq, False
        else:
            cmd, interactive = (_cu or _cq), bool(_cu)
        # 勾了静默但该程序没有静默命令 → 如实说明会退回交互式，别让用户以为没生效
        quiet_fallback = want_quiet and not _cq
        if not cmd:
            return info(self, "该程序没有提供卸载命令，可能需要手动卸载。")
        if interactive:
            _how = ("将调用它自带的卸载程序（会弹出它的界面，按提示完成即可）。"
                    + ("\n\n（已勾选「静默卸载」，但该程序没有提供静默命令，"
                       "所以这次仍会弹出它的界面。）" if quiet_fallback else ""))
        else:
            _why = ("因为勾选了「静默卸载」。" if want_quiet
                    else "该程序只提供了静默卸载命令。")
            _how = ("将用**静默**方式卸载（不会弹界面），完成后自动结束，请耐心等待。"
                    "\n\n（%s）" % _why)
        if not confirm(self, "确认卸载",
                       "即将卸载：%s\n\n%s\n"
                       "本工具会先记录卸载前状态，等卸载结束后自动对比扫描残留。"
                       % (it["name"], _how),
                       danger=True):
            return

        _snap = {"dirs": 0, "files": 0}

        def after_snap(_r=None):
            # snapshot_before 除了名字匹配，还拍了**安装目录的精确快照** ——
            # 卸载后重扫对比，就能拿到「该删而没删」的硬证据（比名字猜准得多）。
            if isinstance(_r, dict):
                _snap["dirs"] = int(_r.get("install_dirs") or 0)
                _snap["files"] = int(_r.get("install_files") or 0)
            # ⚠️ 卸载是**外部程序在跑**，拿不到真实百分比（进度条在它自己的窗口里；
            # 静默卸载连窗口都没有）。但至少要让「还在动」可见 —— server 的
            # `on_wait(已等待秒数, 是否还活着)` 会定期回调，这里刷到状态栏，
            # 每 120ms 重绘一次，用户能看到秒数在跳，而不是以为卡死了。
            _state = {}
            _spin = ProgressSpin(self.win, _state,
                                 "正在等待卸载程序关闭…" if interactive
                                 else "正在静默卸载…")
            # 等待期间显示「中止等待」，让用户不必干等满超时
            try:
                self.btn_abort.setEnabled(True)
                self.btn_abort.setVisible(True)
            except Exception:                                # noqa: BLE001
                pass
            self.info_lb.setText(
                "正在等待卸载程序关闭…（请在它自己的窗口里完成操作）" if interactive
                else "正在静默卸载，请稍候…（不会弹界面）")

            def _on_wait(secs, alive):
                _tip = ""
                if not interactive and secs >= 150 and secs % 150 < 3:
                    # 静默卸载本来就看不到进度，超过 150 秒还没结束容易让人
                    # 以为卡死 —— 主动提示「仍在进行，最长 10 分钟」。
                    _tip = "（仍在卸载，超过 10 分钟会自动结束）"
                _state["msg"] = "%s…（已 %d 秒%s）%s" % (
                    "等待卸载程序关闭" if interactive else "正在静默卸载",
                    secs, "" if alive else "，可能已转到子进程", _tip)

            def done(r):
                _spin.stop()
                try:
                    self.btn_abort.setVisible(False)
                except Exception:                            # noqa: BLE001
                    pass
                r = r or {}
                mode = r.get("mode") or ("completed" if r.get("ok") else "timeout")
                secs = r.get("secs", 0)
                # 结果总结：状态栏写清楚「成功/失败/耗时」，不弹模态框打断
                # （用户要求卸载完直接扫残留，这里只做非阻塞的文字反馈）。
                _sum = {
                    "completed": "卸载完成（耗时 %d 秒），正在扫描残留…" % secs,
                    "error": "卸载程序不可用（条目多半已是残留），直接扫描残留…",
                    "cancelled": "已取消卸载（耗时 %d 秒）" % secs,
                    "timeout": "卸载等待超时（%d 秒），可能还在等待操作" % secs,
                }.get(mode, "卸载流程结束")
                self.info_lb.setText(_sum)
                self.win.notify_changed("startup", "overview")
                # ⚠️ reload 必须容错，且不能挡在扫描前面：
                # `Tasks._done` 对 on_done 抛出的 RuntimeError 是**静默吞掉**的
                # （设计上是为了窗口销毁后回调打到已删控件的情形）。所以这里一旦
                # reload 抛 RuntimeError，后面的确认框和残留扫描一行都不会执行 ——
                # 用户看到的就是「卸载完什么事都没发生」。
                try:
                    # 卸载后紧接着要扫残留，这里不清图标缓存：重读 368 个程序
                    # 再走一遍系统外壳取图标会让中间卡几秒（bug #4）。
                    self.reload(clear_icons=False)
                except RuntimeError:
                    pass
                _extra = ("\n已记录它安装目录里的 %d 个文件 —— 卸载没删掉的会被"
                          "精确列出（不再靠名字猜）。" % _snap["files"]
                          if _snap["files"] else "")
                if mode == "completed":
                    # 用户明确要求：**卸载进程结束后就直接开始残留扫描**，
                    # 中间不要再拦一道「要不要扫描」的确认框。
                    self._scan_residual(it)
                elif mode == "error":
                    # 卸载根本没起来（卸载程序文件不存在 / 命令解析失败 / 启动失败）。
                    # 代表这个条目本身就是残留，也**没有进程要等** ——
                    # 直接扫它留下的东西，别弹「未检测到卸载程序关闭」那种误导文案
                    # （曾经就是这里落到 else，用户看到的是"进程没结束就扫描"）。
                    self.info_lb.setText("卸载程序不可用（条目多半已是残留），直接扫描残留…")
                    self._scan_residual(it)
                elif mode == "cancelled":
                    # 卸载程序关了，但程序还在列表里 → 多半是用户取消了。
                    # 这时候不该自动扫（文件都还在，扫出来全是"正常文件"）。
                    if confirm(self, "似乎取消了卸载",
                               "卸载程序已关闭，但 %s 仍在「已安装」列表中 ——"
                               "看起来是取消了卸载。\n\n"
                               "%s\n\n仍要扫描残留吗？（扫描只列出结果，不会删除）"
                               % (it["name"],
                                  "（如果它其实装完了、只是需要重启，"
                                  "扫描不会有副作用）")):
                        self._scan_residual(it)
                else:
                    # 超时：卸载窗口可能还开着（UAC 框 / 最小化）
                    if confirm(self, "未检测到卸载程序关闭",
                               r.get("msg") or
                               "没有检测到卸载程序关闭，可能它还在等待操作。\n\n"
                               "要现在扫描残留吗？（如果它还在运行，"
                               "扫到的多半是尚未删除的正常文件）"):
                        self._scan_residual(it)

            # 把安装目录一起传下去：卸载程序常自我复制到 %TEMP% 再重启，
            # 只按 exe 名匹配会漏，带上安装目录才能准确判断"窗口关了没有"。
            _dirs = []
            try:
                _dirs = S.install_dir_candidates(it.get("key", ""),
                                                it.get("location") or "", cmd)
            except Exception:
                _dirs = []
            _stop = {"flag": False}
            Tasks.run(self, lambda: S.uninstall_software(
                it.get("key", ""), cmd, install_dirs=_dirs,
                quiet=(not interactive), on_wait=_on_wait,
                name=it.get("name") or "",
                should_stop=lambda: _stop["flag"]), done)
            # 中止入口：卸载等待期间用户关掉主窗口卸载提示后，这里提供一个
            # 「结束等待」的轻量方式 —— 状态栏旁的按钮（如果存在）。
            try:
                self._uninstall_stop = lambda: _stop.__setitem__("flag", True)
            except Exception:                                # noqa: BLE001
                pass

        self.info_lb.setText("正在记录卸载前状态…")
        Tasks.run(self,
                  lambda: S.snapshot_before(it.get("key", ""), it["name"],
                                            it.get("publisher") or "",
                                            it.get("location") or "", cmd),
                  after_snap, on_fail=lambda *_: after_snap())

    def _do_force_remove(self, it):
        """强制移除条目：只删 Uninstall 注册表项，不动程序文件。"""
        if not self.win.admin_mode:
            return self._need_admin()
        if not confirm(self, "强制删除条目",
                       "将从「已安装程序」列表中移除：\n%s\n\n"
                       "只删除它的 Uninstall 注册表条目（不动程序文件），"
                       "用于卸载程序已损坏、无法正常卸载的情况。\n"
                       "要清文件请改用「卸载」或「扫描卸载残留」。\n\n确认移除该条目？"
                       % it["name"], danger=True):
            return
        r = S.force_remove_entry(it.get("key", "")) or {}
        info(self, "已移除条目" if r.get("ok") else "移除失败", r.get("msg") or "")
        self.reload()
        self.win.notify_changed("startup", "overview")

    def _do_force_remove_many(self, items):
        if not self.win.admin_mode:
            return self._need_admin()
        if not items:
            return info(self, "没有选中任何程序。")
        names = "\n".join("· " + x["name"] for x in items[:12])
        more = "" if len(items) <= 12 else "\n…等共 %d 个" % len(items)
        if not confirm(self, "批量强制删除条目",
                       "将从「已安装程序」列表移除以下 %d 个条目：\n%s%s\n\n"
                       "只删注册表条目，不动程序文件。确认？" % (len(items), names, more),
                       danger=True):
            return
        ok = sum(1 for x in items
                 if (S.force_remove_entry(x.get("key", "")) or {}).get("ok"))
        info(self, "批量移除完成", "成功移除 %d / %d 个条目。" % (ok, len(items)))
        self.reload()
        self.win.notify_changed("startup", "overview")

    def _do_modify(self, it):
        if not self.win.admin_mode:
            return self._need_admin()
        ok, msg = S.run_detached(it.get("modify") or "")
        if ok:
            self.info_lb.setText(msg)
        else:
            warn(self, msg)

    def _do_open_dir(self, it):
        loc = (it.get("location") or "").strip().strip('"')
        if not loc:
            loc = str(it.get("icon") or "").split(",")[0].strip().strip('"')
        if not loc or not S.open_dir(loc):
            warn(self, "找不到该程序的安装目录。")

    def _do_open_reg(self, it):
        if not S.open_regedit(it.get("key", "")):
            warn(self, "无法打开注册表位置。")

    def _do_open_url(self, it):
        if not S.open_url(it.get("url")):
            warn(self, "该程序没有提供官网地址。")

    def _do_google(self, it):
        S.google_search("%s %s" % (it["name"], it.get("publisher") or ""))

    def _do_store(self, it):
        if not S.open_store(it["name"]):
            warn(self, "无法打开 Microsoft Store。")

    def _scan_residual(self, it):
        # 同上：扫描耗时随机器差异很大（要在磁盘里找同名文件），先用「已 N 秒」
        # 让人看见还在跑，而不是盯着一个不动的「正在扫描…」
        _state = {}
        _spin = ProgressSpin(self.win, _state, "正在扫描残留…")
        _t0 = time.time()
        _tick = QTimer(self)
        _tick.setInterval(500)
        _tick.timeout.connect(
            lambda: _state.__setitem__(
                "msg", "正在扫描残留…（已 %d 秒）" % int(time.time() - _t0)))
        _tick.start()
        self.info_lb.setText("正在扫描残余文件与注册表项…")
        base = S.snapshot_get(it.get("key", ""), it["name"])

        def got(r):
            _tick.stop()
            _spin.stop()
            n = len((r or {}).get("files") or []) + len((r or {}).get("reg") or [])
            self.info_lb.setText(("发现 %d 项残留，正在打开处理窗口…" % n) if n
                                 else "未发现残留，系统很干净。")
            try:
                # ⚠️ 必须在这里 import：这个文件顶部**从来没有导入过 ResidualDialog**，
                # 所以从第一版起「扫描卸载残留」就只会在状态栏写「等待处理」，
                # 窗口永远不出现（NameError 被 Tasks 静默吞掉）。
                from pages.dialogs import ResidualDialog
                dlg = ResidualDialog(self, it["name"], r, on_done=self.reload,
                                     on_rescan=lambda: self._scan_residual(it))
            except Exception as _e:                     # noqa: BLE001
                # 构造失败原来是"静默"的：状态栏挂着「等待处理」，窗口永远不出现。
                # 这里必须让它可见，否则用户只能看着那行字发愣。
                import traceback
                traceback.print_exc()
                self.info_lb.setText("残留处理窗口打开失败：%r" % (_e,))
                warn(self, "打开残留处理窗口失败",
                     "扫描已完成，但处理窗口没能创建：\n%r\n\n"
                     "请把这条信息反馈给开发者。" % (_e,))
                return
            # ⚠️ 弹窗前先把窗口摆到主窗口正中并置顶：
            # 真机上出现过「模态窗弹在屏幕外 / 被主窗口盖住」，用户以为没弹。
            try:
                dlg.adjustSize()
                _g = self.window().frameGeometry()
                dlg.move(_g.center().x() - dlg.width() // 2,
                         _g.center().y() - dlg.height() // 2)
                dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            except Exception:                            # noqa: BLE001
                pass
            try:
                dlg.exec()
            except Exception as _e:                      # noqa: BLE001
                import traceback
                traceback.print_exc()
                self.info_lb.setText("残留窗口异常退出：%r" % (_e,))
            else:
                # 关掉窗口后状态栏不能还挂着「等待处理」——用户会以为卡住了。
                self.info_lb.setText(("残留扫描完成：共 %d 项，已处理。" % n) if n
                                     else "未发现残留，系统很干净。")
            dlg.deleteLater()      # 不把隐藏的模态框留在控件树里（重抛光会扫到）

        Tasks.run(self,
                  lambda: S.residual_scan(it["name"], it.get("publisher") or "",
                                          it.get("location") or "",
                                          it.get("uninstall") or it.get("quiet") or "",
                                          it.get("key", ""), base),
                  got,
                  on_fail=lambda m: (self.win.idle(), warn(self, "扫描失败：" + m))[1])

    def orphan_scan(self):
        """全机卸载残留扫描：不需要选中程序，直接找"失去主人"的东西。
        """
        _stop = running(self, "正在扫描全机卸载残留（孤儿条目/失效快捷方式/孤儿服务）")

        def _orphan_got(r):
            _stop()
            try:
                from pages.dialogs import ResidualDialog      # 同上，全机扫描也缺
                dlg = ResidualDialog(self, "全机扫描", r, on_done=self.reload)
            except Exception as _e:                     # noqa: BLE001
                import traceback
                traceback.print_exc()
                warn(self, "打开残留窗口失败", "扫描已完成，但窗口创建失败：\n%r" % (_e,))
                return
            try:
                _g = self.window().frameGeometry()
                dlg.move(_g.center().x() - dlg.width() // 2,
                         _g.center().y() - dlg.height() // 2)
                dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            except Exception:                            # noqa: BLE001
                pass
            dlg.exec()
            dlg.deleteLater()      # 同上：用完即走

        Tasks.run(self, lambda: S.orphan_scan(
            should_stop=self.ctl_orphan.stop_flag),
                  _orphan_got,
                  ctl=self.ctl_orphan,
                  on_fail=lambda m: (_stop(), warn(self, "扫描失败：" + m))[1])
