# -*- coding: utf-8 -*-
"""设置页面。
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
import i18n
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

class SettingsPage(Page):
    title = "设置"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # ---- 备份（配置备份与迁移 + 操作备份 .reg 整合成一栏）----
        f_bak, v_bak = card("备份")
        f_bak.setToolTip(
            "配置备份：关闭时自动保存 settings.json；「导出配置…」生成 .json 档案\n"
            "（外观与偏好、右键菜单/系统组件禁用记录、系统优化已生效项、启动与服务页\n"
            "被禁用的项），导入按实测算出还差哪些再问你。\n"
            "操作备份：每次删注册表项前先导出 .reg 存档，误删了勾选写回；\n"
            "只允许还原 backup 目录内文件（防路径穿越）。")
        # —— 配置备份与迁移 ——
        _sub1 = QLabel("配置备份与迁移"); _sub1.setObjectName("Muted")
        v_bak.addWidget(_sub1)
        self.lb_path = QLabel("配置文件：—")
        self.lb_path.setObjectName("Mono"); self.lb_path.setWordWrap(True)
        v_bak.addWidget(self.lb_path)
        h = QHBoxLayout()
        h.addWidget(btn("立即备份", "Primary", on_click=self.save_now))
        h.addWidget(btn("恢复上次设置", on_click=self.restore_now))
        h.addWidget(btn("导出配置…", on_click=self.export_cfg))
        h.addWidget(btn("导入配置…", on_click=self.import_cfg))
        h.addStretch(1)
        v_bak.addLayout(h)
        # —— 操作备份（.reg）——
        _sub2 = QLabel("操作备份（.reg）"); _sub2.setObjectName("Muted")
        v_bak.addWidget(_sub2)
        hb_bk = QHBoxLayout()
        hb_bk.addWidget(btn("刷新列表", "Primary", on_click=self.load_backups))
        hb_bk.addWidget(btn("打开 backup 目录", on_click=self.open_backup_dir))
        hb_bk.addWidget(btn("显示器残留实例", on_click=self.show_monitor_ghosts))
        hb_bk.addStretch(1)
        self.pill_bk = pill("—", self.win)
        hb_bk.addWidget(self.pill_bk)
        v_bak.addLayout(hb_bk)
        self.tb_bk = make_table(["", "文件", "来源", "大小", "时间"], sortable=True)
        self.tb_bk.setColumnWidth(0, 34)
        self.tb_bk.setColumnWidth(1, 380)
        self.tb_bk.setColumnWidth(2, 116)
        self.tb_bk.setColumnWidth(3, 86)
        self.tb_bk.setColumnWidth(4, 148)
        # 固定一个高度区间：设置页底部还有「外观 / 偏好 / 关于」等卡片，
        # 表格如果按内容无限长会把它们顶出视口（页面在滚动区里，会多出一屏滚动）。
        self.tb_bk.setMinimumHeight(150)
        self.tb_bk.setMaximumHeight(240)
        self.tb_bk.itemChanged.connect(lambda *_: self._bk_sel())
        v_bak.addWidget(self.tb_bk)
        hbk2 = QHBoxLayout()
        self.btn_bk_restore = btn("还原勾选的备份", "Danger", on_click=self.restore_bk)
        self.btn_bk_restore.setEnabled(False)
        hbk2.addWidget(self.btn_bk_restore)
        hbk2.addWidget(select_all_button(self.tb_bk, on_changed=self._bk_sel))
        hbk2.addStretch(1)
        self.lb_bk = QLabel("")
        self.lb_bk.setObjectName("Muted")
        hbk2.addWidget(self.lb_bk)
        v_bak.addLayout(hbk2)
        root.addWidget(f_bak)

        # ---- 缓存清理（工具箱自身缓存：整目录删除，不动配置/备份/撤销记录） ----
        f_ca, v_ca = card("缓存清理")
        f_ca.setToolTip(
            "只清理工具箱自己的缓存：运行日志 / 诊断包 / 导出报告 / 历史采样。\n"
            "直接删文件夹；不动 config 配置、backup 备份、state 撤销记录与系统快照。")
        v_ca.addWidget(notice(
            "清除工具箱自己的缓存文件夹（日志、诊断包、导出报告、历史采样）；<br>"
            "不动配置、备份、撤销记录与系统快照，清完自动刷新。", "info"))
        self.tb_cache = make_table(["缓存项", "大小", "文件数", "路径"])
        self.tb_cache.setMinimumHeight(150)
        self.tb_cache.setMaximumHeight(210)
        v_ca.addWidget(self.tb_cache)
        h_ca = QHBoxLayout()
        self.btn_cache_clean = btn("清除缓存（删文件夹）", "Danger", on_click=self.clean_cache)
        self.btn_cache_refresh = btn("刷新", on_click=self.paint_cache)
        self.lb_cache = QLabel("")
        self.lb_cache.setObjectName("Muted")
        h_ca.addWidget(self.btn_cache_clean)
        h_ca.addWidget(self.btn_cache_refresh)
        h_ca.addStretch(1)
        h_ca.addWidget(self.lb_cache)
        v_ca.addLayout(h_ca)
        root.addWidget(f_ca)

        # ---- 外观：主题色（Win11 风格：常用色块 + 调色盘） ----
        f_ac, av = card("外观")
        f_ac.setToolTip(
            "界面强调色作用于按钮、选中行、开关、进度条、导航高亮。\n"
            "点色块快速选取，或拖色相条任选颜色；性能曲线颜色独立，不受此处影响。")

        # 第一行：全部默认色块（自定义色直接拖下面的色相条，无需额外入口）
        srow = QHBoxLayout(); srow.setSpacing(7)
        self._swatches = []
        self._sw_group = QButtonGroup(self)
        self._sw_group.setExclusive(True)
        for _name, _hexv in T.ACCENT_PRESETS:
            b = QPushButton()
            b.setCheckable(True)
            b.setFixedSize(30, 30)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip("%s  %s" % (_name, _hexv))
            b.clicked.connect(lambda _c=False, h=_hexv: self.win.set_accent(h))
            self._sw_group.addButton(b)
            self._swatches.append((_hexv, b))
            srow.addWidget(b)
        srow.addStretch(1)
        av.addLayout(srow)

        # 第二行：色相条（彩虹渐变），单击 / 拖动选任意色
        self.hue_bar = HueBar()
        self.hue_bar.preview.connect(self._preview_accent)
        self.hue_bar.picked.connect(lambda h: self.win.set_accent(h))
        av.addWidget(self.hue_bar)

        crow = QHBoxLayout(); crow.setSpacing(10)
        self.chip_accent = QLabel(); self.chip_accent.setObjectName("AccentChip")
        self.lb_accent = QLabel(""); self.lb_accent.setObjectName("Muted")
        self.lb_accent.setWordWrap(True)
        crow.addWidget(self.chip_accent)
        crow.addWidget(self.lb_accent, 1)
        self.btn_follow = btn("跟随系统", on_click=lambda: self.win.set_accent(""))
        crow.addWidget(self.btn_follow)
        av.addLayout(crow)

        # 深浅色：跟随系统 / 浅色 / 深色
        trow = QHBoxLayout(); trow.setSpacing(8)
        trow.addWidget(QLabel("界面深浅色："))
        self.combo_theme = QComboBox()
        for _lab, _key in (("跟随系统", "system"), ("浅色", "light"), ("深色", "dark")):
            self.combo_theme.addItem(_lab, _key)
        self.combo_theme.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.combo_theme.setMaximumWidth(140)
        self.combo_theme.setToolTip("选「跟随系统」后，Windows 切换深/浅色时本程序会自动跟随"
                                    "（不需要重启，也没有常驻轮询）")
        _ix = self.combo_theme.findData(self.win.theme_mode)
        self.combo_theme.setCurrentIndex(_ix if _ix >= 0 else 0)
        self.combo_theme.currentIndexChanged.connect(
            lambda _i: self.win.set_theme_mode(self.combo_theme.currentData()))
        trow.addWidget(self.combo_theme)
        trow.addStretch(1)
        av.addLayout(trow)

        # 界面语言：简体中文 / English（切换后立即生效，无需重启）
        lrow = QHBoxLayout(); lrow.setSpacing(8)
        _llb = QLabel("界面语言：")
        _llb.setObjectName("LangLb")
        lrow.addWidget(_llb)
        self.combo_lang = QComboBox()
        self.combo_lang.setObjectName("LangPick")
        for _lab, _code in (("简体中文", "zh"), ("English", "en")):
            self.combo_lang.addItem(_lab, _code)
        self.combo_lang.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.combo_lang.setMaximumWidth(160)
        self.combo_lang.setToolTip("切换界面语言（简体中文 / English）；选择后立即生效，无需重启。")
        _lix = self.combo_lang.findData("en" if i18n.is_en() else "zh")
        self.combo_lang.setCurrentIndex(_lix if _lix >= 0 else 0)
        self.combo_lang.currentIndexChanged.connect(
            lambda _i: self.on_lang(self.combo_lang.currentData()))
        lrow.addWidget(self.combo_lang)
        lrow.addStretch(1)
        av.addLayout(lrow)

        root.addWidget(f_ac)

        # ---- 偏好（并入「外观」卡：就两行，不值得单独一张卡；检查更新功能已删） ----
        g = QGridLayout(); g.setSpacing(12)
        self.cb_startup = QCheckBox("开机自动启动 win系统工具箱")
        self.cb_startup.setChecked(bool(self.win.settings.get("startup", False)))
        self.cb_startup.toggled.connect(self.on_startup)
        g.addWidget(self.cb_startup, 0, 0)

        # 桌面悬浮窗开关（原来只在托盘右键菜单里，用户找不到 → 设置页也给一个）
        self.cb_float = QCheckBox("桌面悬浮窗（CPU / 内存 / 网络 / 温度）")
        self.cb_float.setChecked(bool(self.win.settings.get("float_on", False)))
        self.cb_float.setToolTip(
            "在桌面显示置顶小窗；右键小窗可切换横向/纵向、选择显示项、调透明度。\n"
            "也可从右下角托盘图标右键菜单「显示悬浮窗」开关。")
        self.cb_float.toggled.connect(self.on_float)
        g.addWidget(self.cb_float, 1, 0, 1, 3)

        # 关闭窗口时的行为：每次询问 / 收进托盘（后台监测暂停）/ 直接退出
        g.addWidget(QLabel("关闭窗口时："), 0, 1)
        self.combo_close = QComboBox()
        for _cl, _cv in (("每次询问", "ask"),
                         ("最小化到托盘（监测暂停）", "tray"),
                         ("直接退出程序", "exit")):
            self.combo_close.addItem(_cl, _cv)
        self.combo_close.setToolTip(
            "最小化到托盘：窗口收进托盘、性能监测暂停，双击托盘图标即可恢复。\n"
            "直接退出：完全关闭本程序。")
        _cix = self.combo_close.findData(self.win._close_action())
        self.combo_close.setCurrentIndex(_cix if _cix >= 0 else 0)
        self.combo_close.currentIndexChanged.connect(self.on_close_action)
        g.addWidget(self.combo_close, 0, 2)
        av.addLayout(g)
        root.addWidget(f_ac)

        # ---- 启动与性能（1.6）：预热开关 + 查看启动耗时 ----
        # 为什么在这里：预热是"启动行为"，启动耗时是它的效果指标，两者放一起用户
        # 才能形成"关掉预热 → 切页慢一点 → 启动快一点"的因果链。
        f5, v5 = card("启动与性能")
        f5.setToolTip(
            "启动预热：启动完成后在后台**逐个加载页面模块**（只加载代码，不创建界面），"
            "这样第一次点到某一页不用等。关掉可以省一点开机后的磁盘/CPU 占用。")
        self.cb_prewarm = QCheckBox("启动后在后台预热其它页面（更快切页）")
        self.cb_prewarm.setChecked(bool(self.win.settings.get("prewarm", True)))
        self.cb_prewarm.setToolTip(
            "打开：启动 1.2 秒后，每 80ms 在后台加载一个页面模块（纯读磁盘，不占 CPU、"
            "不创建任何控件、不起任何轮询）。\n"
            "关掉：不预热，一样能用，只是第一次进某一页会多花 100~200ms。")
        self.cb_prewarm.toggled.connect(self.on_prewarm)
        v5.addWidget(self.cb_prewarm)
        hb_perf = QHBoxLayout()
        hb_perf.addWidget(btn("查看启动耗时", on_click=self.show_startup_log))
        hb_perf.addStretch(1)
        v5.addLayout(hb_perf)
        self.lb_perf = QLabel("")
        self.lb_perf.setObjectName("Muted3")
        self.lb_perf.setWordWrap(True)
        v5.addWidget(self.lb_perf)
        root.addWidget(f5)

        # ---- 规则库在线更新（H1）+ 定时自动化（H4）：两张 1.8 新卡 ----
        from pages.autocards import make_rule_update_card, make_automation_card
        self._rule_card, self._rule_api = make_rule_update_card(self)
        root.addWidget(self._rule_card)
        self._auto_card, self._auto_api = make_automation_card(self)
        root.addWidget(self._auto_card)

        # ---- 系统修复：重启进「高级启动」（Windows 修复菜单） ----
        # 从「CPU 调试」页迁过来的：它是系统级修复入口，不是 CPU 功能，
        # 放「设置」页和「关于」挨着更合理。
        f4, v4 = card("Windows 修复菜单（「高级启动」）")
        f4.setToolTip(
            "重启后直接进入 Windows 恢复环境（就是电脑多次启动失败后\n"
            "自动跳出来的那个修复界面）：启动修复、启动设置（安全模式）、\n"
            "系统还原、命令提示符、UEFI 固件设置。\n"
            "重启有 30 秒倒计时，期间可点「取消重启」反悔。")
        rb = QHBoxLayout()
        rb.addWidget(btn("重启进入「高级启动」", "Primary",
                         on_click=self.go_recovery))
        # 保留取消按钮：倒数 30 秒里这是唯一能在应用内反悔的入口
        self.btn_reboot_cancel = btn("取消重启", on_click=self.do_cancel_reboot)
        self.btn_reboot_cancel.setEnabled(False)
        rb.addWidget(self.btn_reboot_cancel)
        rb.addStretch(1)
        v4.addLayout(rb)
        self.lb_reboot = QLabel("")
        self.lb_reboot.setObjectName("Muted")
        self.lb_reboot.setVisible(False)
        v4.addWidget(self.lb_reboot)
        root.addWidget(f4)

        f3, v3 = card("关于")
        # 系统报告：把只读探测结果导出成能发出去的文件（HTML 可打印成 PDF）
        hb_rep = QHBoxLayout()
        hb_rep.addWidget(btn("导出系统报告（HTML）",
                             on_click=lambda: self.export_report("html")))
        hb_rep.addWidget(btn("导出 Markdown",
                             on_click=lambda: self.export_report("md")))
        hb_rep.addWidget(btn("打开报告目录", on_click=self.open_reports_dir))
        hb_rep.addStretch(1)
        v3.addLayout(hb_rep)
        # 第二行：日志 / 诊断包（6 个按钮挤一行会把「关于」卡片最小宽顶到 719px，
        # 760 宽下整页横向溢出被裁）
        hb_rep2 = QHBoxLayout()
        hb_rep2.addWidget(btn("导出日志", on_click=self.export_logs))
        hb_rep2.addWidget(btn("查看日志", on_click=self.show_logs))
        hb_rep2.addWidget(btn("导出诊断包", on_click=self.export_diag))
        hb_rep2.addStretch(1)
        v3.addLayout(hb_rep2)
        # 命令行能力转为悬浮提示（页面上不再占一行）
        f3.setToolTip("命令行：WinToolbox.exe --report [路径] 导 HTML 报告 ·\n"
                      "--report-md 出 Markdown · --help 看全部参数（不开窗口、不弹 UAC）")
        rows = [("软件名称", APP_NAME), ("版本", "v%s" % APP_VER),
                ("作者", "by：%s" % AUTHOR),
                ("权限", "管理员 ✓" if IS_ADMIN else "普通（功能受限）"),
                ("数据目录", S.DATA_ROOT),
                ("目录分类", "config · backup · state · log")]
        g = QGridLayout(); g.setSpacing(8)
        for i, (k, val) in enumerate(rows):
            a = QLabel(k); a.setObjectName("Muted")
            b = QLabel(str(val)); b.setWordWrap(True)
            if k == "目录分类":
                b.setToolTip("config 配置 · backup 备份（registry 注册表 / profile 档案 /\n"
                             "context_menu 右键菜单 / gpu 显卡）· state 状态 · log 日志")
            g.addWidget(a, i, 0); g.addWidget(b, i, 1)
        # GitHub：文本链接 + 一键按钮
        a = QLabel("GitHub"); a.setObjectName("Muted")
        self.link_gh = QLabel('<a href="%s" style="color:%s; text-decoration:none;">%s</a>'
                              % (GITHUB_URL, T.get_color("BLUE", self.win.dark), GITHUB_URL))
        link = self.link_gh
        link.setOpenExternalLinks(True)
        link.setTextInteractionFlags(Qt.TextBrowserInteraction)
        link.setCursor(Qt.PointingHandCursor)
        link.setWordWrap(True)
        link.setToolTip("点击在浏览器中打开项目主页")
        g.addWidget(a, len(rows), 0); g.addWidget(link, len(rows), 1)
        hb = QHBoxLayout()
        hb.addWidget(btn("打开 GitHub 项目主页", "Primary",
                         on_click=lambda: self.open_github()))
        hb.addWidget(btn("打开数据目录", on_click=self.open_data_dir))
        hb.addStretch(1)
        v3.addLayout(g)
        v3.addLayout(hb)
        root.addWidget(f3)
        root.addStretch(1)


    # ---------- 重启进「高级启动」（本卡片唯一入口） ----------
    def go_recovery(self):
        self._reboot_ui()

    def _reboot_ui(self):
        """安排「重启进「高级启动」」。

        ⚠️ 刻意留 %d 秒（不是 `/t 0`）：这是会打断手头事情的操作，必须给保存
        文件的时间，而且倒计时里随时能点「取消重启」反悔。
        """
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        body = ("电脑将在 %d 秒后重启，并进入「高级启动」。\n\n"
                "进去后依次选：疑难解答 → 高级选项，里面有\n"
                "  · 启动修复、系统还原；\n"
                "  · 启动设置 —— 可选是否进安全模式；\n"
                "  · 命令提示符、UEFI 固件设置。\n\n"
                "请先保存所有工作。" % S.REBOOT_DELAY_SECS)
        if not confirm(self, "重启进入「高级启动」", body, danger=True):
            return
        Tasks.run(self, S.reboot_to, self._reboot_done,
                  on_fail=lambda m: warn(self, "提交重启失败", m))

    def _reboot_done(self, r):
        r = r or {}
        if not r.get("ok"):
            return warn(self, "重启没能安排成功",
                        "%s\n\n手动执行同样效果的命令：\n  shutdown /r %s /t %d"
                        % (r.get("err") or "原因未知", S.REBOOT_FLAG,
                           S.REBOOT_DELAY_SECS))
        self._reboot_left = int(r.get("delay") or S.REBOOT_DELAY_SECS)
        self._reboot_name = r.get("name") or ""
        self.btn_reboot_cancel.setEnabled(True)
        self.lb_reboot.setVisible(True)
        self._paint_reboot()
        if getattr(self, "timer_reboot", None) is None:
            self.timer_reboot = QTimer(self)
            self.timer_reboot.setInterval(1000)
            self.timer_reboot.timeout.connect(self._reboot_tick)
        self.timer_reboot.start()

    def _paint_reboot(self):
        self.lb_reboot.setText(
            "⏱ 已安排重启进入%s —— %d 秒后执行；点「取消重启」可立即中止。"
            % (getattr(self, "_reboot_name", ""), self._reboot_left))

    def _reboot_tick(self):
        self._reboot_left -= 1
        if self._reboot_left <= 0:
            self.timer_reboot.stop()
            self.lb_reboot.setText("正在重启…")
            self.btn_reboot_cancel.setEnabled(False)
            return
        self._paint_reboot()

    def do_cancel_reboot(self):
        Tasks.run(self, S.cancel_reboot, self._cancel_done,
                  on_fail=lambda m: warn(self, "取消失败", m))

    def _cancel_done(self, r):
        r = r or {}
        if getattr(self, "timer_reboot", None) is not None:
            self.timer_reboot.stop()
        self.btn_reboot_cancel.setEnabled(False)
        if r.get("ok"):
            self.lb_reboot.setText("已取消重启。")
        else:
            # 取消失败最常见的原因就是**本来就没有待执行的重启**（比如已被取消过）
            self.lb_reboot.setText("没有取消成功：%s" % (r.get("err") or "原因未知"))
    def open_github(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(GITHUB_URL))

    def _sync_from_settings(self):
        """把 settings 里的值同步到本页所有控件。

        ⚠️ 导入 / 恢复设置后**必须**调 —— 只改 `win.settings` 字典、不碰界面的话，
        用户看到的是「提示导入成功，但界面上什么都没变」。
        """
        st = self.win.settings
        self.cb_startup.setChecked(bool(st.get("startup", False)))
        # 1.6：预热开关也要回同步（导入设置后不同步 = 用户会以为导入没生效）
        cbw = getattr(self, "cb_prewarm", None)
        if cbw is not None:
            cbw.blockSignals(True)                    # 别触发 on_prewarm 回写
            cbw.setChecked(bool(st.get("prewarm", True)))
            cbw.blockSignals(False)
            self._paint_perf_hint()
        # 检查更新功能已停用（控件已删），这里不再同步 check_update 键
        ix = self.combo_close.findData(self.win._close_action())
        if ix >= 0:
            self.combo_close.blockSignals(True)      # 别触发 on_close_action 回写
            self.combo_close.setCurrentIndex(ix)
            self.combo_close.blockSignals(False)
        self.win._sync_theme_controls()               # 主题下拉
        cl = getattr(self, "combo_lang", None)
        if cl is not None:
            _want = "en" if str(st.get("lang", "zh")).lower() == "en" else "zh"
            _lix = cl.findData(_want)
            if _lix >= 0 and _lix != cl.currentIndex():
                cl.blockSignals(True)
                cl.setCurrentIndex(_lix)
                cl.blockSignals(False)
        self.refresh()                                # 色块选中态 / 备份列表
        # 其它页里由 settings 驱动的控件：不同步的话，用户导入后切过去还是旧值，
        # 会以为「导入没生效」（那正是本次要修的现象）。
        sw = self.win.pages.get("software")
        cbq = getattr(sw, "cb_quiet", None)
        if cbq is not None:
            cbq.blockSignals(True)                    # 别触发回写
            cbq.setChecked(bool(st.get("uninstall_quiet")))
            cbq.blockSignals(False)
        cl = self.win.pages.get("cleanup")
        ca = getattr(cl, "combo_age", None)
        if ca is not None:
            ix2 = ca.findData(st.get("junk_age_mode"))
            if ix2 >= 0:
                ca.blockSignals(True)
                ca.setCurrentIndex(ix2)
                ca.blockSignals(False)
                cl.on_age_mode(ix2)                   # 按新阈值刷新（含保存）

    def refresh(self):
        self.lb_path.setText("配置文件：%s" % SETTINGS_FILE)
        self._paint_swatches()
        self._paint_perf_hint()
        # 备份列表进页就重读：只是列目录 + stat（毫秒级），不重读的话用户切到
        # 设置页看到的是空表，会以为「读不到上一版备份」。
        if hasattr(self, "tb_bk"):
            self.load_backups()
        if hasattr(self, "tb_cache"):
            self.paint_cache()
        for _api in (getattr(self, "_rule_api", None), getattr(self, "_auto_api", None)):
            if _api:
                try:
                    _api["refresh"]()
                except Exception:
                    pass

    def paint_cache(self, *_a):
        """刷新缓存清单（只列存在的缓存项；整目录/整文件可删）。"""
        r = S.cache_scan() or {}
        items = [it for it in (r.get("items") or []) if it.get("exists")]
        rows = [[it.get("name") or "", fmt_bytes(it.get("size") or 0),
                 str(it.get("files") or 0), it.get("path") or ""] for it in items]
        fill_table(self.tb_cache, rows)
        self.tb_cache.setColumnWidth(0, 130)
        self.tb_cache.setColumnWidth(1, 86)
        self.tb_cache.setColumnWidth(2, 64)
        self.tb_cache.setColumnWidth(3, 380)
        self._cache_items = items
        total = r.get("total") or 0
        self.lb_cache.setText(("共 %d 项 · %s" % (len(items), fmt_bytes(total)))
                              if items else "没有可清理的缓存")
        self.btn_cache_clean.setEnabled(bool(items))

    def clean_cache(self):
        """清除工具箱自身缓存：先列出将删的目录/文件 → 二次确认 → 整目录删除 → 刷新。"""
        r = S.cache_scan() or {}
        items = [it for it in (r.get("items") or []) if it.get("exists")]
        if not items:
            return info(self, "没有可清理的缓存。")
        lines = ["将直接删除以下缓存（文件夹整目录删除，删除后不可恢复）：", ""]
        for it in items:
            lines.append("· %s — %s（%d 个文件）"
                         % (it.get("name"), fmt_bytes(it.get("size") or 0),
                            it.get("files") or 0))
            lines.append("  %s" % (it.get("path") or ""))
        lines.append("")
        lines.append("合计：%d 项 · %s" % (len(items), fmt_bytes(r.get("total") or 0)))
        lines.append("不影响：配置（config）、备份（backup）、撤销记录与系统快照（state 其它文件）。")
        if not confirm(self, "清除缓存", "\n".join(lines), danger=True):
            return
        self.win.busy("正在清除缓存…")

        def done(res):
            self.win.idle()
            res = res or {}
            self.paint_cache()
            extra = ("\n部分未能删除：\n" + "\n".join(res.get("failed") or [])) \
                if res.get("failed") else ""
            if res.get("ok"):
                info(self, "缓存已清除", "已删除 %d 项，释放 %s。%s"
                     % (len(res.get("removed") or []), fmt_bytes(res.get("freed") or 0), extra))
            else:
                warn(self, "缓存未完全清除", "已删 %d 项，释放 %s。%s"
                     % (len(res.get("removed") or []), fmt_bytes(res.get("freed") or 0), extra))

        Tasks.run(self, S.cache_clean, done,
                  on_fail=lambda m: (self.win.idle(), self.paint_cache(),
                                     warn(self, "清除缓存失败", m))[2])

    def load_backups(self):
        def done(r):
            rows = r or []
            t = self.tb_bk
            t.blockSignals(True)
            t.setSortingEnabled(False)
            t.setRowCount(0)
            for x in rows:
                i = t.rowCount()
                t.insertRow(i)
                cb = QTableWidgetItem()
                cb.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                cb.setCheckState(Qt.Unchecked)          # 还原是覆盖式，默认不勾
                cb.setData(Qt.UserRole, x["path"])
                t.setItem(i, 0, cb)
                for col, val in ((1, x["name"]), (2, x["kind"]),
                                 (3, fmt_bytes(x["size"])), (4, x["mtime"])):
                    it = SortItem(str(val))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    it.setToolTip(str(val))
                    t.setItem(i, col, it)
            t.setSortingEnabled(True)
            t.blockSignals(False)
            if rows:
                self.pill_bk.setText("%d 个备份" % len(rows))
                self.pill_bk.setObjectName("Pill")
            elif not os.path.isdir(S.BACKUP):
                # 目录都没建过 → 说明还没做过任何会产出备份的操作，说清楚免得
                # 被当成「读取失败」
                self.pill_bk.setText("当前无备份（备份目录尚未创建）")
                self.pill_bk.setObjectName("PillWarn")
            else:
                # 空列表不能只显示「0 个备份」—— 用户看不出是「没有备份」还是
                # 「读取失败」。加上目录路径，让两种情况可以自行区分。
                self.pill_bk.setText("当前无备份（目录：%s）" % S.BACKUP)
                self.pill_bk.setObjectName("PillWarn")
            self.pill_bk.style().unpolish(self.pill_bk)
            self.pill_bk.style().polish(self.pill_bk)
            self._bk_sel()

        Tasks.run(self, S.reg_backups_list, done, on_fail=self._bk_fail)

    def _bk_fail(self, m):
        """读取失败要**明说**，不能安静地留一张空表。"""
        self.pill_bk.setText("读取失败：%s" % str(m)[:40])
        self.pill_bk.setObjectName("PillWarn")
        self.pill_bk.style().unpolish(self.pill_bk)
        self.pill_bk.style().polish(self.pill_bk)

    def _bk_sel(self):
        if not hasattr(self, "lb_bk"):
            return
        n = sum(1 for r in range(self.tb_bk.rowCount())
                if self.tb_bk.item(r, 0) and self.tb_bk.item(r, 0).checkState() == Qt.Checked)
        self.lb_bk.setText("已选 %d 个" % n if n else "未选择（还原会覆盖当前设置）")
        self.btn_bk_restore.setEnabled(n > 0)

    def restore_bk(self):
        paths = [p for p in (self.tb_bk.item(r, 0).data(Qt.UserRole)
                             for r in range(self.tb_bk.rowCount())
                             if self.tb_bk.item(r, 0)
                             and self.tb_bk.item(r, 0).checkState() == Qt.Checked) if p]
        if not paths:
            return info(self, "没有勾选备份。")
        if not confirm(self, "还原注册表备份",
                       "将把 %d 个备份<b>覆盖写回</b>注册表：\n%s\n\n"
                       "如果这些键后来被改过，会退回备份时的状态。确认继续？"
                       % (len(paths), "\n".join("· " + os.path.basename(p) for p in paths[:10])),
                       danger=True):
            return
        self.win.busy("正在还原…")

        def done(r):
            self.win.idle()
            self.load_backups()      # 铁律：成功回调必须 reload，否则看不到变化
            info(self, (r or {}).get("msg") or "完成")

        Tasks.run(self, lambda: [S.reg_backup_restore(p) for p in paths], done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "还原失败", m))[1])

    def export_report(self, kind="html"):
        """导出系统报告（**只读**探测，不写注册表、不停服务、不删文件）。"""
        try:
            from services import report as R
        except Exception as e:
            return warn(self, "无法加载报告模块", "%s: %s" % (type(e).__name__, e))
        ext = ".md" if kind == "md" else ".html"
        default = os.path.join(S.DATA_ROOT, "reports",
                               "系统报告_%s%s" % (time.strftime("%Y%m%d_%H%M%S"), ext))
        fn, _sel = QFileDialog.getSaveFileName(
            self, "导出系统报告", default,
            "Markdown (*.md)" if kind == "md" else "HTML (*.html)")
        if not fn:
            return
        self.win.busy("正在收集系统信息…")

        def work():
            d = R.report_data()
            text = R.report_md(d) if kind == "md" else R.report_html(d)
            with open(fn, "w", encoding="utf-8") as f:
                f.write(text)
            return fn

        def done(p):
            self.win.idle()
            # 导出完直接给「打开」选项 —— 省掉用户去资源管理器里找那一步
            if confirm(self, "已导出",
                       "%s\n\nHTML 可直接双击打开，也能用浏览器「打印 → 存为 PDF」。\n"
                       "现在打开？" % p):
                try:
                    os.startfile(p)
                except OSError as e:
                    warn(self, "打不开这个文件", str(e))

        Tasks.run(self, work, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "导出失败", m))[1])

    def open_reports_dir(self):
        """打开报告目录（没有就先建）。"""
        d = os.path.join(S.DATA_ROOT, "reports")
        try:
            os.makedirs(d, exist_ok=True)
            os.startfile(d)
        except OSError as e:
            warn(self, "打开失败：%s" % e)

    def export_logs(self):
        """导出日志：把日志目录下的文件按类型汇总成一个文本，供排障时发出去。"""
        default = "日志汇总_%s.txt" % time.strftime("%Y%m%d_%H%M%S")
        fn, _sel = QFileDialog.getSaveFileName(self, "导出日志", default,
                                               "文本 (*.txt)")
        if not fn:
            return
        self.win.busy("正在汇总日志…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "日志已导出", "已保存到：\n%s" % r.get("path"))
            else:
                warn(self, r.get("msg") or "导出失败")

        Tasks.run(self, lambda: S.export_logs(fn), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def show_logs(self):
        """弹窗查看日志（可按分类 / 关键词筛选；只读，不改任何设置）。"""
        self.win.busy("正在读取日志…")

        def done(logs):
            self.win.idle()
            logs = logs or []
            if not logs:
                return info(self, "查看日志",
                            "还没有日志内容（日志目录为空）。\n\n"
                            "用一次软件、执行一些操作后就会有记录。")
            dlg = QDialog(self)
            dlg.setWindowTitle("查看日志")
            dlg.resize(820, 600)
            lay = QVBoxLayout(dlg)
            flt = QHBoxLayout(); flt.setSpacing(8)
            flt.addWidget(QLabel("分类"))
            cb_cat = QComboBox()
            for _lb, _k in (("全部", ""), ("操作日志", "operation"),
                            ("运行日志", "runtime"), ("启动日志", "startup"),
                            ("崩溃日志", "crash")):
                cb_cat.addItem(_lb, _k)
            flt.addWidget(cb_cat)
            flt.addWidget(QLabel("关键词"))
            ed = QLineEdit()
            ed.setPlaceholderText("按行筛选，如 错误 / 还原 / Defender")
            ed.setClearButtonEnabled(True)
            flt.addWidget(ed, 1)
            lb_cnt = QLabel("")
            lb_cnt.setObjectName("Muted")
            flt.addWidget(lb_cnt)
            lay.addLayout(flt)
            tb = QTextBrowser(dlg)
            tb.setOpenExternalLinks(False)
            tb.setLineWrapMode(QTextBrowser.NoWrap)
            _cat_of = {"operation.log": "operation", "runtime.log": "runtime",
                       "startup.log": "startup", "crash.log": "crash"}

            def _refilter(*_a):
                cat = cb_cat.currentData() or ""
                q = (ed.text() or "").strip().lower()
                parts, n_show = [], 0
                for l in logs:
                    nm = l.get("name") or ""
                    if cat and _cat_of.get(nm.lower(), "") != cat:
                        continue
                    text = l.get("text") or ""
                    if q:
                        lines = [ln for ln in text.splitlines() if q in ln.lower()]
                        if not lines:
                            continue
                        text = "\n".join(lines)
                    parts.append("=" * 62)
                    parts.append("[%s]  %d 字节" % (nm, l.get("size") or 0))
                    parts.append("=" * 62)
                    parts.append(text)
                    parts.append("")
                    n_show += 1
                tb.setPlainText("\n".join(parts) if parts
                                else "没有匹配的日志行（换个分类或关键词）。")
                lb_cnt.setText("显示 %d / %d 个文件" % (n_show, len(logs)))

            cb_cat.currentIndexChanged.connect(_refilter)
            ed.textChanged.connect(_refilter)
            _refilter()
            tb.setStyleSheet(
                "QTextBrowser { background: %s; color: %s; border: 1px solid %s; }"
                % (T.get_color("PANEL", self.win.dark),
                   T.get_color("TEXT", self.win.dark),
                   T.get_color("LINE", self.win.dark)))
            lay.addWidget(tb)
            bb = QDialogButtonBox(QDialogButtonBox.Close)
            bb.rejected.connect(dlg.reject)   # Close 按钮是 RejectRole，点击自动发 rejected
            lay.addWidget(bb)
            _center_dialog(dlg)
            dlg.exec()
            dlg.deleteLater()

        Tasks.run(self, S.read_logs, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "读取日志失败", m))[1])

    def export_diag(self):
        """打包诊断信息（日志 + 配置摘要 + 系统信息）为 zip，不含任何用户文件。"""
        self.win.busy("正在打包诊断信息…")

        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "已导出诊断包", r.get("msg") or r.get("path") or "")
            else:
                warn(self, "导出诊断包失败", r.get("msg") or "未知错误")

        Tasks.run(self, S.export_diag_pack, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "导出诊断包失败", m))[1])

    def show_monitor_ghosts(self):
        """列出 Enum\\DISPLAY 下的伪容器残留实例（只读），并给出正确的清理途径。

        ⚠️ **故意不提供删除**：`Enum` 树由 SYSTEM 拥有，Administrators 连
        `DELETE` / `WRITE_DAC` 都拿不到（实测 err5），要删必须先改 ACL 拿所有权
        —— 改坏了会让显示枚举异常，风险远大于收益。设备管理器才是正确途径。
        """
        ghosts = S.monitor_ghosts()
        if not ghosts:
            return info(self, "没有发现历史残留的显示设备实例 —— 系统里很干净。")
        lines = ["· %s（%s 英寸）  %s\\%s"
                 % (g["name"], g["inch"] or "?", g["branch"], g["instance"])
                 for g in ghosts[:8]]
        more = "" if len(ghosts) <= 8 else "\n… 另有 %d 条" % (len(ghosts) - 8)
        info(self,
             "发现 %d 个历史残留的显示设备实例（ContainerID 全零 = Windows 已不再使用；"
             "本工具的显示器信息里也已经剔除，所以你看不到它们）：\n\n%s%s\n\n"
             "本工具**不替你删**：Enum 树归 SYSTEM 所有，管理员连删除权限都拿不到，"
             "必须先改 ACL 拿所有权 —— 改坏了会导致显示枚举异常，不值得。\n\n"
             "正确做法（一次性清干净）：\n"
             "① Win+X →「设备管理器」→ 菜单「查看」→ 勾选「显示隐藏的设备」\n"
             "② 展开「监视器」，灰色/半透明的图标就是残留 → 右键「卸载设备」\n"
             "③ 卸载完重启一次即可"
             % (len(ghosts), "\n".join(lines), more))

    def open_backup_dir(self):
        try:
            os.startfile(S.BACKUP)                   # noqa: 打开资源管理器
        except OSError as e:
            warn(self, "打开失败：%s" % e)

    def open_data_dir(self):
        """打开统一数据目录（1.5 起：配置 / 备份 / 状态 / 日志全在里面）。"""
        try:
            os.startfile(S.DATA_ROOT)                # noqa: 打开资源管理器
        except OSError as e:
            warn(self, "打开失败：%s" % e)

    def pick_accent(self):
        """调色盘任选主题色（系统取色器）。当前界面无入口，保留备用。"""
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(T.get_accent()), self, "选择主题色")
        if c.isValid():
            self.win.set_accent(c.name())

    def _preview_accent(self, hexv):
        """拖动色相条时的轻量预览：只改色块与文字，不重建全局样式。"""
        chip = getattr(self, "chip_accent", None)
        if chip is not None:
            chip.setStyleSheet("QLabel#AccentChip { background: %s; }" % hexv)
        lb = getattr(self, "lb_accent", None)
        if lb is not None:
            lb.setText("预览：%s（松开即应用）" % hexv.upper())

    def _paint_swatches(self):
        """重画色块：当前色打勾 + 外圈高亮，并更新「当前」提示。"""
        cur = T.get_accent().lower()
        following = T.is_following_system()
        muted = T.get_color("TEXT3", self.win.dark)
        ring = T.get_color("TEXT", self.win.dark)
        # 互斥组不允许「全部取消选中」，画之前先临时关掉互斥
        grp = getattr(self, "_sw_group", None)
        if grp is not None:
            grp.setExclusive(False)
        for hexv, b in getattr(self, "_swatches", []):
            sel = (not following) and hexv.lower() == cur
            b.setChecked(sel)
            b.setText("✓" if sel else "")
            b.setStyleSheet(
                "QPushButton { border: 2px solid transparent; border-radius: 15px;"
                " background: %s; color: %s; font-weight: 700; }"
                "QPushButton:hover { border-color: %s; }"
                "QPushButton:checked { border-color: %s; }"
                % (hexv, T.contrast_text(hexv), muted, ring))
        if grp is not None:
            grp.setExclusive(True)
        chip = getattr(self, "chip_accent", None)
        if chip is not None:
            chip.setStyleSheet("QLabel#AccentChip { background: %s; }" % cur)
        hb = getattr(self, "hue_bar", None)
        if hb is not None:
            c0 = QColor(cur)
            if c0.hue() >= 0:              # 灰色无有效色相 → 指示器保持原位
                hb.set_hue(c0.hue())
        lb = getattr(self, "lb_accent", None)
        if lb is not None:
            lb.setText("当前：跟随系统 · %s（你 Windows 的强调色）" % cur.upper()
                       if following else "当前：自定义 · %s" % cur.upper())
        lk = getattr(self, "link_gh", None)
        if lk is not None:
            lk.setText('<a href="%s" style="color:%s; text-decoration:none;">%s</a>'
                       % (GITHUB_URL, T.get_color("BLUE", self.win.dark), GITHUB_URL))

    def save_now(self):
        if settings_save(self.win.settings):
            info(self, "已保存到：\n%s" % SETTINGS_FILE)
        else:
            warn(self, "保存失败（目录不可写？）")

    def restore_now(self):
        data = settings_load()
        if not data:
            return info(self, "还没有保存过的设置。")
        self.win.settings = data
        opt = self.win.pages.get("optimize")
        if opt:
            # 不恢复「优化项勾选」：本软件的设计是打开时不预勾任何项，
            # 恢复配置时静默勾上会绕过那条安全约定。其它设置照常恢复。
            opt.sel = {}
            opt._update_safe_hint()
            opt.build_root()
        # 主题 / 强调色要重新应用（它们靠 QSS 重画，光改字典看不见）
        self.win.set_theme_mode(self.win.settings.get("theme") or self.win.theme_mode)
        self.win.set_accent(self.win.settings.get("accent"))
        self.win.notify_all_changed()          # 已加载的页全部重读
        self._sync_from_settings()             # 本页控件跟上
        settings_save(self.win.settings)
        info(self, "已恢复上次保存的设置。")

    def export_cfg(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出配置档案", "win系统工具箱配置.json",
                                              "JSON (*.json)")
        if not path:
            return
        try:
            prof = S.profile_build(self.win.settings, APP_VER)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(prof, f, ensure_ascii=False, indent=1)
            n = _profile_reg_count(prof.get("own_reg") or {})
            n_opt = len(prof.get("optimize_applied") or [])
            extra = [("本软件注册表状态：%d 个键。" % n) if n
                     else "（本机没有本软件的注册表状态，档案里这部分为空。）",
                     ("系统优化：记下本机**已生效**的 %d 项，导入时可一键补齐。"
                      % n_opt) if n_opt
                     else "系统优化：本机当前没有已生效的优化项。"]
            info(self, "已导出配置档案",
                 "文件：%s\n\n包含：\n· %s\n\n%s"
                 % (path, "\n· ".join(prof.get("_includes") or []),
                    "\n".join(extra)))
        except Exception as e:
            warn(self, "导出失败", str(e))

    def import_cfg(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入配置档案", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception as e:
            return warn(self, "导入失败", "读不了这个文件：%s" % e)
        # ① 先**整份校验**，不合格就一个字节都不动
        prof = S.profile_normalize(raw)
        if prof is None:
            return warn(self, "导入失败",
                        "这不是 win系统工具箱 的配置档案。\n\n"
                        "（档案里带 _app 标记；旧版导出的 settings.json 也认得。）")
        data = prof["settings"]
        reg = prof.get("own_reg") or {}
        n_reg = _profile_reg_count(reg)
        tip = ["将导入 %d 项设置。" % len(data)]
        if n_reg:
            tip.append("并写回本软件的注册表状态（%d 个键）：右键菜单禁用 / 系统组件禁用。"
                       % n_reg)
        if prof.get("_legacy"):
            tip.append("（这是**旧版**导出的文件 —— 只含设置，不含注册表状态。）")
        n_opt = len(prof.get("optimize_applied") or [])
        if n_opt:
            tip.append("档案里还记着 %d 项「导出时已生效的系统优化」—— 本机没生效的"
                       "会**单独再问你一次**要不要补齐（不会顺手改掉）。" % n_opt)
        tip.append("\n导入前会把**当前**配置另存一份到 backup 目录，出问题能退回来。")
        if not confirm(self, "导入配置档案", "\n".join(tip)):
            return
        try:
            # ② 先留恢复副本（TweakHub 的做法：先能回来，再改东西）
            bk = S.profile_backup_current(self.win.settings, APP_VER)
            # ③ 应用设置：先把值写进字典（少了这句，除了 theme/accent 之外的键都不会生效）
            self.win.settings.update(data)
            opt = self.win.pages.get("optimize")
            if opt:
                # 同「恢复设置」：不把配置里的优化项勾选带进来（那会绕过
                # 「打开软件不预勾任何项」的安全约定），其它设置照常生效
                opt.sel = {}
                opt._update_safe_hint()
                opt.build_root()
            # ⚠️ 光改 settings 字典，界面上什么都不会变 —— 用户反馈的
            #    「导入后没有任何改动效果」就是这么来的。要真的应用一次：
            #    只应用**这份文件确实带了的键**，免得把本机原有的主题/色重置掉。
            if "theme" in data:
                self.win.set_theme_mode(data.get("theme"))
            if "accent" in data:
                self.win.set_accent(data.get("accent"))
            self.win.notify_all_changed()          # 已加载的页全部重读
            self._sync_from_settings()             # 本页控件跟上
            settings_save(self.win.settings)       # 应用过程会回写字典，最后统一存
            # ④ 写回注册表状态（档案里没有就跳过 —— 那不是失败）
            reg_msg = ""
            if n_reg:
                r = S.own_state_import(reg)
                reg_msg = "\n\n注册表状态：%s" % r.get("msg")
                self.win.notify_all_changed()      # 菜单 / 组件状态可能变了
            # ⑤ 系统优化项：档案里记的是「导出时**真正生效**的项」，
            #    不是勾选状态 —— 所以按本机实测算出「还差哪些」，再问一次是否补齐。
            #    （用户反馈「用备份文件一键调系统，覆盖不了已优化项」就是这个缺口。）
            opt_msg = ""
            if n_opt:
                opt_ids = [str(x) for x in (prof.get("optimize_applied") or [])]
                miss = S.optimize_missing(opt_ids) if opt_ids else []
                if not miss:
                    opt_msg = ("\n\n系统优化：档案里的 %d 项在本机都已生效，无需补齐。"
                               % len(opt_ids))
                else:
                    lines = ["%s%s" % (r.get("name", r["id"]),
                                       "　【策略】" if r.get("risk") == "policy" else "")
                             for r in miss[:14]]
                    more = ("\n…还有 %d 项" % (len(miss) - 14)) if len(miss) > 14 else ""
                    if confirm(self, "顺带补齐系统优化？",
                               "档案里记着 %d 项已生效的优化，其中 **%d 项在本机还没生效**：\n\n%s%s"
                               "\n\n现在一并应用吗？（会先自动记录原值，可用「撤销上次优化」回退）"
                               % (len(opt_ids), len(miss), "\n".join(lines), more)):
                        self.win.busy("正在补齐系统优化…")
                        rr = S.snapshot_and_apply(S.load_rules(),
                                                  [r["id"] for r in miss])
                        self.win.idle()
                        bad = [x for x in (rr or []) if not x.get("ok")]
                        opt_msg = "\n\n系统优化：补应用 %d 项%s" % (
                            len(miss) - len(bad),
                            ("，**%d 项失败**（详见「撤销上次优化」处的记录）"
                             % len(bad)) if bad else "，全部成功")
                        self.win.notify_all_changed()
                    else:
                        opt_msg = ("\n\n系统优化：**没有补齐**（你在提示里选了「取消」）"
                                   "—— 现有设置未改动。")
            # ⑥ 启动项 / 服务 / 计划任务：档案里只有「被本工具禁用过」的**凭据** ——
            #    换台机器那边只会看到「都是启用的」。这里按本机实况算差集，只列还没禁的。
            rec_msg = ""
            if n_reg:
                pend = S.disabled_records_pending()
                if pend:
                    kind_cn = {"startup": "开机启动项", "service": "服务",
                               "task": "计划任务"}
                    lines = ["[%s] %s" % (kind_cn.get(d.get("kind"), d.get("kind")),
                                          S.disabled_record_label(d.get("kind"), d))
                             for d in pend[:14]]
                    more = ("\n…还有 %d 项" % (len(pend) - 14)) if len(pend) > 14 else ""
                    if confirm(self, "顺带恢复「被禁用」的项？",
                               "档案里记着 %d 项曾在本工具里被**禁用**，其中 %d 项"
                               "在本机还是启用状态：\n\n%s%s\n\n"
                               "现在按记录把它们也禁掉吗？（只动这几项，可随时在"
                               "「启动与服务」页重新启用）"
                               % (sum(len(v) for v in
                                      (S.disabled_records().values())),
                                  len(pend), "\n".join(lines), more)):
                        self.win.busy("正在按记录禁用…")
                        rr = S.disabled_records_apply(pend)
                        self.win.idle()
                        bad = [x for x in rr if not x.get("ok")]
                        rec_msg = "\n\n启动项/服务/任务：补禁用 %d 项%s" % (
                            len(rr) - len(bad),
                            ("，**%d 项失败**（可能本机没有这一项）" % len(bad))
                            if bad else "，全部成功")
                    else:
                        rec_msg = ("\n\n启动项/服务/任务：**没有**按记录禁用"
                                   "（你在提示里选了「取消」）。")
                elif any(S.disabled_records().values()):
                    rec_msg = ("\n\n启动项/服务/任务：档案里记的项，本机都已是禁用状态。")
            info(self, "导入完成",
                 "设置已应用。" + ("\n\n当前配置已另存到：\n%s" % bk if bk
                                   else "\n\n（当前配置没能写成恢复副本）")
                 + reg_msg + opt_msg + rec_msg
                 # 旧版文件不带注册表状态 —— 完成提示里也说一句，
                 # 免得用户以为「怎么右键菜单还是没恢复」
                 + ("\n\n（这是**旧版**导出的文件 —— 只含设置，没带注册表状态。）"
                    if prof.get("_legacy") else ""))
        except Exception as e:
            warn(self, "导入失败", str(e))

    def on_startup(self, v):
        ok = set_startup(bool(v))
        self.win.settings["startup"] = bool(v)
        if not ok:
            self.cb_startup.setChecked(False)
            warn(self, "设置开机启动失败（需要管理员权限写入注册表）")

    def on_float(self, v):
        """「桌面悬浮窗」开关：调主窗口显隐悬浮窗（托盘勾选由 _sync_float_act 同步）。"""
        try:
            self.win._toggle_float(bool(v))
        except Exception as e:
            warn(self, "桌面悬浮窗", str(e)[:120])
            self.cb_float.blockSignals(True)
            self.cb_float.setChecked(bool((self.win.settings or {}).get("float_on")))
            self.cb_float.blockSignals(False)

    def on_prewarm(self, v):
        """「启动预热」开关：写 settings + 立即生效（不用重启程序）。"""
        self.win.settings["prewarm"] = bool(v)
        try:
            self.win.apply_prewarm_setting()
        except AttributeError:
            pass        # 刻意静默：老窗口对象没有该方法时不影响保存设置
        self._paint_perf_hint()

    def on_lang(self, code):
        """切换界面语言：写 settings 并立即重翻现有界面（无需重启）。"""
        code = "en" if code == "en" else "zh"
        self.win.settings["lang"] = code
        i18n.switch_language(code)
        try:
            self.win.retranslate_ui()
        except Exception:
            pass
        settings_save(self.win.settings)
        self._sync_from_settings()

    def _paint_perf_hint(self):
        """一行小字：预热当前状态 + 最近一次启动耗时（没有记录就如实说没有）。"""
        if not hasattr(self, "lb_perf"):
            return
        try:
            import startup_probe as SP
            last = SP.last_run()
        except Exception:
            last = {}
        on = "开" if self.win.settings.get("prewarm", True) else "关"
        if not last:
            self.lb_perf.setText(
                "预热：%s · 还没有启动耗时记录（下次启动后就会有）。" % on)
            return
        self.lb_perf.setText(
            "预热：%s · 最近一次启动 %s，从双击到可用共 %s ms。"
            "点「查看启动耗时」看各阶段明细。"
            % (on, last.get("ts") or "—",
               last.get("total") if last.get("total") is not None else "—"))

    def show_startup_log(self):
        """弹窗显示最近一次启动的各阶段耗时（读 log/startup.log，只读）。"""
        try:
            import startup_probe as SP
            last = SP.last_run()
        except Exception as e:
            return warn(self, "读不到启动日志：%s" % e)
        if not last:
            return info(self, "启动耗时", "还没有启动耗时记录。\n\n"
                              "本程序每次启动都会往 log\\startup.log 记一行，"
                              "重启一次就能看到。")
        # 中文阶段名：这些名字和 startup_probe.STAGES 一一对应
        cn = {"qt_imported": "导入图形库（PySide6）",
              "app_imported": "导入程序自身模块",
              "qapp_created": "创建应用对象",
              "qss_applied": "套用界面样式",
              "window_built": "构建主窗口",
              "first_paint": "首次绘制上屏",
              "overview_ready": "概览页可用"}
        lines = ["启动时间：%s" % (last.get("ts") or "—"), ""]
        boot = last.get("boot")
        lines.append("  进程创建 → 代码起点%s   %s ms"
                     % ("（含打包解包）" if (boot or 0) > 400 else "",
                        boot if boot is not None else "—"))
        for name, ms in last.get("stages", []):
            lines.append("  %-22s +%s ms" % (cn.get(name, name), ms))
        lines.append("")
        lines.append("  从双击到可用（total）      %s ms"
                     % (last.get("total") if last.get("total") is not None else "—"))
        pf = last.get("page_first") or []
        if pf:
            lines.append("")
            lines.append("各页首次构建（毫秒，越大越慢）：")
            lines.append("  " + "　".join("%s %d" % (k, v) for k, v in pf))
        lines.append("")
        lines.append("每一项都是「相对上一阶段」的耗时。日志：log\\startup.log")
        lines.append("（上面这些数字是真实测量值，不是估算。）")
        info(self, "启动耗时", "\n".join(lines))

    def on_close_action(self, _ix):
        """关闭窗口时的行为：每次询问 / 最小化到托盘 / 直接退出。"""
        act = self.combo_close.currentData() or "ask"
        self.win.settings["close_action"] = act
        self.win.settings["minimize_to_tray"] = (act == "tray")
