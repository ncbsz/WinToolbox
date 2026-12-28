# -*- coding: utf-8 -*-
"""启动与服务页面。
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
                     _center_dialog,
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


class NewItemDialog(QDialog):
    """新建 服务 / 开机启动项 / 计划任务 的通用表单（字段按 kind 切换）。

    只收集参数，不做任何写入 —— 写入由页面调 server 的对应函数并回读复核。
    """

    _TITLE = {"service": "新建服务", "startup": "新建开机启动项",
              "task": "新建计划任务"}

    def __init__(self, parent, kind):
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle(self._TITLE.get(kind, "新建"))
        self.setModal(True)
        self._w = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(9)

        def add_text(key, label, placeholder=""):
            row = QHBoxLayout()
            lb = QLabel(label)
            lb.setMinimumWidth(88)
            row.addWidget(lb)
            ed = QLineEdit()
            ed.setPlaceholderText(placeholder)
            ed.setMinimumWidth(320)
            row.addWidget(ed, 1)
            lay.addLayout(row)
            self._w[key] = ed

        def add_combo(key, label, items):
            row = QHBoxLayout()
            lb = QLabel(label)
            lb.setMinimumWidth(88)
            row.addWidget(lb)
            cb = QComboBox()
            for text, val in items:
                cb.addItem(text, val)
            row.addWidget(cb, 1)
            lay.addLayout(row)
            self._w[key] = cb

        if kind == "service":
            add_text("name", "服务名", "英文、无空格，例如 MyAgent")
            add_text("display", "显示名", "留空则与服务名相同")
            add_text("path", "程序路径", r"C:\Program Files\App\agent.exe")
            add_combo("start", "启动类型", [("手动", "manual"), ("自动", "auto"),
                                            ("禁用", "disabled")])
            add_text("desc", "描述", "可选")
        elif kind == "startup":
            add_text("name", "名称", "例如 MyTool")
            add_text("cmd", "命令", r"C:\Program Files\App\app.exe")
            add_combo("scope", "范围", [("当前用户", "user"),
                                        ("所有用户（需管理员）", "all")])
        else:
            add_text("name", "任务名", "例如 每日清理")
            add_text("program", "程序路径", r"C:\Program Files\App\app.exe")
            add_text("args", "参数", "可选")
            add_combo("trigger", "触发时机", [("登录时", "logon"),
                                              ("开机时", "startup"),
                                              ("每天 9:00", "daily")])

        lay.addWidget(notice("创建后会在列表里回读确认；名称 / 路径不合法会直接拒绝。",
                             "info"))
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(btn("取消", on_click=self.reject))
        row.addWidget(btn("创建", "Primary", on_click=self.accept))
        lay.addLayout(row)
        _center_dialog(self)

    def values(self):
        out = {}
        for k, w in self._w.items():
            out[k] = w.currentData() if isinstance(w, QComboBox) else w.text().strip()
        return out


class StartupPage(Page):
    title = "启动与服务"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        self.startup = []
        self.services = []
        self.tasks = []

        self.tabs = QTabWidget()
        # 允许压缩：QTabWidget 的内容最小宽会随标签页里的表格/长文本变大，
        # 反过来把整页顶宽（800×600 下 software/tools/regtool 三页因此溢 92/47/22px）。
        # 设为 Ignored 后它跟着页面宽度走，内部表格自己出横向滚动条。
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.tabs.setMinimumWidth(0)
        root.addWidget(self.tabs, 1)

        # ---------------- 开机启动项 ----------------
        w1 = QWidget(); l1 = QVBoxLayout(w1)
        l1.setContentsMargins(14, 12, 14, 12); l1.setSpacing(10)
        l1.addWidget(notice(
            "「禁用」只关闭自启、不删条目，随时可再启用。", "info"))
        b1 = QHBoxLayout()
        self.btn_su_on = btn("启用所选", on_click=lambda: self.startup_switch(True))
        self.btn_su_off = btn("禁用所选", on_click=lambda: self.startup_switch(False))
        self.btn_su_rm = btn("移除所选", "Danger", on_click=self.remove_startup)
        for _b in (self.btn_su_on, self.btn_su_off, self.btn_su_rm):
            _b.setEnabled(self.win.admin_mode)
            _b.setToolTip("禁用只关闭自启，条目保留在列表里；移除才是彻底删除注册表项")
            b1.addWidget(_b)
        b1.addWidget(btn("新建启动项", "Primary",
                         on_click=lambda _c=False: self._new_item("startup")))
        b1.addWidget(btn("刷新", on_click=self.reload))
        b1.addStretch(1)
        b1.addWidget(QLabel("显示："))
        self.su_filter = QComboBox()
        self.su_filter.addItems(["全部", "仅已启用", "仅已禁用"])
        self.su_filter.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.su_filter.setMaximumWidth(130)
        self.su_filter.setMinimumWidth(94)   # 760 宽下被压到 76 会把「全部」裁成省略
        self.su_filter.currentIndexChanged.connect(lambda *_: self.paint_startup())
        b1.addWidget(self.su_filter)
        self.s_n = pill("0 项", "")
        b1.addWidget(self.s_n)
        l1.addLayout(b1)
        self.t1 = make_table(["名称", "发布者", "状态", "位置", "命令", "等级"],
                             sortable=True, multi=True)
        attach_reveal(self.t1, self._reveal_startup)
        attach_row_menu(self.t1, self._startup_menu, standalone=True)
        l1.addWidget(self.t1, 1)
        self.tabs.addTab(w1, "开机启动项")

        # ---------------- 系统服务 ----------------
        w2 = QWidget(); l2 = QVBoxLayout(w2)
        l2.setContentsMargins(14, 12, 14, 12); l2.setSpacing(10)
        b2 = QHBoxLayout()
        self.sq = QLineEdit(); self.sq.setPlaceholderText("按名称过滤"); self.sq.setMaximumWidth(240)
        self.sq.textChanged.connect(self.paint_services)
        b2.addWidget(self.sq)
        self.sv_n = pill("0", "")
        b2.addWidget(self.sv_n)
        b2.addStretch(1)
        self.svc_btns = []
        for label, act in [("启动", "start"), ("停止", "stop"), ("禁用", "disable"),
                           ("改自动", "auto"), ("改手动", "manual")]:
            b = btn(label, on_click=lambda _=False, a=act: self.svc(a))
            b.setEnabled(self.win.admin_mode)
            self.svc_btns.append(b)
            b2.addWidget(b)
        self.btn_new_svc = btn("新建服务", "Primary",
                               on_click=lambda _c=False: self._new_item("service"))
        self.btn_new_svc.setEnabled(self.win.admin_mode)
        b2.addWidget(self.btn_new_svc)
        l2.addLayout(b2)
        self.t2 = make_table(["服务名", "显示名", "状态", "启动类型", "等级"],
                             sortable=True, multi=True)
        attach_reveal(self.t2, self._reveal_service)
        attach_row_menu(self.t2, self._service_menu, standalone=True)
        l2.addWidget(self.t2, 1)
        self.tabs.addTab(w2, "系统服务")

        # ---------------- 计划任务 ----------------
        w3 = QWidget(); l3 = QVBoxLayout(w3)
        l3.setContentsMargins(14, 12, 14, 12); l3.setSpacing(10)
        b3 = QHBoxLayout()
        self.tq = QLineEdit(); self.tq.setPlaceholderText("按任务名 / 路径过滤")
        self.tq.setMaximumWidth(240)
        self.tq.textChanged.connect(self.paint_tasks)
        b3.addWidget(self.tq)
        self.tk_n = pill("0", "")
        b3.addWidget(self.tk_n)
        b3.addStretch(1)
        self.task_btns = []
        for label, act in (("启用", "enable"), ("禁用", "disable")):
            b = btn(label, on_click=lambda _=False, a=act: self.task(a))
            b.setEnabled(self.win.admin_mode)
            self.task_btns.append(b)
            b3.addWidget(b)
        self.btn_new_task = btn("新建任务", "Primary",
                                on_click=lambda _c=False: self._new_item("task"))
        self.btn_new_task.setEnabled(self.win.admin_mode)
        b3.addWidget(self.btn_new_task)
        l3.addLayout(b3)
        self.t3 = make_table(["任务名", "路径", "状态"], sortable=True, multi=True)
        attach_reveal(self.t3, self._reveal_task)
        l3.addWidget(self.t3, 1)
        self.tabs.addTab(w3, "计划任务")

        # ---------------- 反作弊服务 ----------------
        # 思路参考开源项目 anticheat-switchboard（MIT）：只用 SCM 标准启停、
        # 先记原始状态再改、可一键还原；引导启动的驱动只读。
        w4 = QWidget(); l4 = QVBoxLayout(w4)
        l4.setContentsMargins(14, 12, 14, 12); l4.setSpacing(10)
        self.ac_rows = []
        self._ac_loaded = False
        l4.addWidget(notice(
            "停用反作弊后对应游戏/平台可能无法启动或进不了线上模式，也可能违反平台条款；"
            "本页只改服务启动类型，可一键恢复。", "warn"))
        self.ac_hint = QLabel(
            "识别范围：EAC / BattlEye / Vanguard / 腾讯 ACE / 完美世界 / FACEIT / mhyprot / "
            "GameGuard / XignCode / PunkBuster（按注册表精确服务名）。只用 Windows 标准服务"
            "控制（停止 + 禁用自启），不删文件、不改驱动、不绕过保护；引导启动的驱动只读"
            "（请走官方退出 / 卸载流程）。停用前自动记录原启动类型与运行状态，可用「恢复所选」"
            "按原样还原。")
        self.ac_hint.setObjectName("Muted")
        self.ac_hint.setWordWrap(True)
        l4.addWidget(self.ac_hint)
        self.t4 = make_table(["", "厂商", "服务名", "类型", "状态", "启动类型", "说明"],
                             sortable=True,
                             min_widths={0: 34, 1: 118, 2: 176, 3: 80, 4: 132, 5: 82})
        self.t4.set_empty_text("未检测到已安装的反作弊组件（EAC / BattlEye / Vanguard / ACE 等）")
        b4 = QHBoxLayout()
        self.btn_ac_off = btn("关闭所选（停止+禁用）", "Danger", on_click=self.ac_disable)
        self.btn_ac_on = btn("恢复所选", on_click=self.ac_restore)
        for _b in (self.btn_ac_off, self.btn_ac_on):
            _b.setEnabled(self.win.admin_mode)
            b4.addWidget(_b)
        self.btn_ac_all = select_all_button(self.t4)
        b4.addWidget(self.btn_ac_all)
        b4.addStretch(1)
        self.ac_n = pill("0 项", "")
        b4.addWidget(self.ac_n)
        l4.addLayout(b4)
        l4.addWidget(self.t4, 1)
        self.tabs.addTab(w4, "反作弊服务")

    def refresh(self):
        Tasks.run_cached(self, "su", S.list_startup, self._got_startup)
        Tasks.run_cached(self, "svc", S.list_services, self._got_services)
        Tasks.run_cached(self, "task", S.list_tasks, self._got_tasks)
        Tasks.run_cached(self, "ac", S.anticheat_scan, self._got_ac)

    # ==================== 新建项（服务 / 启动项 / 计划任务） ====================
    def _new_item(self, kind):
        """弹表单 → 调 server 对应函数（服务端回读复核）→ 刷新列表。"""
        dlg = NewItemDialog(self.win, kind)
        if dlg.exec() != QDialog.Accepted:
            return
        v = dlg.values()
        if kind == "service":
            call = lambda: S.service_create(v.get("name"), v.get("path"),
                                            v.get("display"), v.get("start"),
                                            v.get("desc"))
            label = "服务"
        elif kind == "startup":
            call = lambda: S.startup_create(v.get("name"), v.get("cmd"),
                                            v.get("scope"))
            label = "启动项"
        else:
            call = lambda: S.task_create(v.get("name"), v.get("program"),
                                         v.get("args"), v.get("trigger"))
            label = "计划任务"
        self.win.busy("正在创建%s…" % label)

        def done(r):
            self.win.idle()
            ok, msg = (r if isinstance(r, tuple) and len(r) == 2 else (False, str(r)))
            if ok:
                info(self, msg)
                self.reload()
            else:
                warn(self, msg or "创建失败")

        Tasks.run(self, call, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ==================== 通用：行 → 数据 ====================
    def _row_item(self, table, row):
        """按填入时存的 UserRole 取回原始数据（排序后行号不可信）。"""
        it = table.item(row, 0)
        idx = it.data(Qt.UserRole) if it is not None else None
        if isinstance(idx, int) and 0 <= idx < len(self.startup):
            return self.startup[idx]
        return None

    def _startup_path(self, x):
        """该项对应的可执行文件（定位 / 属性 / 图标都用它）。"""
        exe = (x.get("exe") or "").strip()
        if exe and os.path.exists(exe):
            return exe
        cmd = str(x.get("cmd") or "").strip().strip('"')
        return cmd if os.path.exists(cmd) else (exe or cmd)

    def _reveal_startup(self, t, r):
        x = self._row_item(t, r)
        return self._startup_path(x) if x else ""

    # ==================== 打开 / 定位 ====================
    def open_location(self, path):
        if not path or not os.path.exists(path):
            return info(self, "找不到该文件", "可能已被删除或卸载：\n%s" % path)
        if not reveal_in_explorer(path):
            warn(self, "无法在资源管理器中定位：\n%s" % path)

    def locate_service(self, name):
        """打开服务管理器并把服务名复制到剪贴板。
        """
        if not name:
            return info(self, "没找到与之对应的服务",
                        "这个启动项不是由服务拉起的，可以改用「打开文件所在位置」"
                        "或「定位到注册表项」。")
        copy_text(name)
        if not open_with_default("services.msc"):
            return warn(self, "打开服务管理器失败",
                        "服务名已复制到剪贴板：\n%s" % name)
        info(self, "已打开服务管理器",
             "服务名「%s」已复制到剪贴板。\n\n"
             "services.msc 不支持直接跳转，粘贴（Ctrl+V）到列表里按首字母即可定位。" % name)

    def open_service_detail(self, name):
        """打开自绘的服务详情弹窗。
        """
        if not name:
            return info(self, "没找到与之对应的服务",
                        "这个启动项不是由服务拉起的，可以改用「打开文件所在位置」"
                        "或「定位到注册表项」。")
        dlg = ServiceDialog(self.win, name, on_action=self.svc)
        dlg.exec()
        dlg.deleteLater()      # 不把隐藏的模态框留在控件树里（重抛光会扫到）

    def locate_registry(self, x):
        if x.get("folder"):
            return info(self, "启动文件夹项没有注册表位置", "它位于：\n%s" % x.get("path"))
        key = "%s\\%s" % (x["hive"], x["path"])
        copy_text("%s   →   %s" % (key, x["name"]))
        S.set_regedit_lastkey(x["hive"], x["path"])
        if not open_with_default("regedit.exe"):
            return warn(self, "打开注册表编辑器失败", "位置已复制到剪贴板：\n%s" % key)
        info(self, "已打开注册表编辑器",
             "位置「%s」已写入 regedit 的上次访问位置，并已复制到剪贴板。\n"
             "如果 regedit 已经开着没有跳过去，关掉再打开一次即可。" % key)

    def open_props(self, path):
        if not show_file_properties(path):
            warn(self, "无法打开属性对话框", path or "（没有可用的文件路径）")

    # ==================== 开机启动项 ====================
    def _got_startup(self, lst):
        self.startup = lst or []
        self.paint_startup()

    def paint_startup(self):
        mode = self.su_filter.currentIndex()          # 0 全部 / 1 仅已启用 / 2 仅已禁用
        rows, tips, keys, icons = [], [], [], []
        for i, x in enumerate(self.startup):
            if (mode == 1 and not x.get("enabled")) or (mode == 2 and x.get("enabled")):
                continue
            loc = ("启动文件夹" if x.get("folder") else ("%s\\%s" % (x["hive"], x["path"])))
            nm = x.get("name") or ""
            pub = x.get("publisher") or "—"
            st = "已启用" if x.get("enabled") else "已禁用"
            cmd = x.get("cmd") or ""
            # R08 补：启动项安全等级（只读知识库；未知不猜）
            lv, note = S.startup_level(nm, x.get("publisher"))
            rows.append([nm, pub, st, loc, cmd, lv])
            tips.append([nm, pub, st, loc, cmd, note])
            keys.append(i)
            icons.append(file_icon(self._startup_path(x)))
        fill_table(self.t1, rows, tooltips=tips, icons=icons, keys=keys)
        n_off = sum(1 for x in self.startup if not x.get("enabled"))
        self.s_n.setText("%d 项 · 禁用 %d" % (len(self.startup), n_off))
        # 文字变长后把最小宽同步到新 sizeHint（否则行内布局把它压到 50px，显示不全）
        try:
            self.s_n.setMinimumWidth(self.s_n.sizeHint().width())
        except Exception:
            pass
        # 列宽：前四列收窄，把剩下的宽度尽量留给「命令」（它最长且最常被看）
        for c, w in ((0, 218), (1, 148), (2, 66), (3, 186), (5, 66)):
            self.t1.setColumnWidth(c, w)

    def startup_switch(self, on):
        """启用 / 禁用**所选**启动项（写 StartupApproved 标志，不删条目）。
        """
        if not self.win.admin_mode:
            return self._need_admin()
        idxs = picked_keys(self.t1)
        if not idxs:
            return info(self, "请先选择启动项（可按住 Ctrl / Shift 多选）。")
        picked = [self.startup[i] for i in idxs if 0 <= i < len(self.startup)]
        act = "启用" if on else "禁用"
        # 分三类：RunOnce 不支持启停 / 已经是目标状态 / 真正要动的
        bad = [x for x in picked if not x.get("managed")]
        todo = [x for x in picked
                if x.get("managed") and bool(x.get("enabled")) != bool(on)]
        same = len(picked) - len(bad) - len(todo)
        if not todo:
            return info(self, "没有需要%s的项。" % act,
                        "· 已经是「%s」：%d 项\n· 位于 RunOnce（不支持启停）：%d 项"
                        % (act, same, len(bad)))
        tip = ("它们会恢复随系统启动。" if on else
               "它们仍会留在列表里（显示「已禁用」），随时可以再启用，不会删除任何东西。")
        names = "\n".join("· " + x["name"] for x in todo[:12])
        more = ("\n… 另有 %d 项" % (len(todo) - 12)) if len(todo) > 12 else ""
        extra = ""
        if same:
            extra += "\n（%d 项已经是「%s」，会跳过）" % (same, act)
        if bad:
            extra += "\n（%d 项在 RunOnce，不支持启停，会跳过）" % len(bad)
        if not confirm(self, "%s %d 个启动项" % (act, len(todo)),
                       "将%s以下 %d 项：\n\n%s%s\n\n%s%s"
                       % (act, len(todo), names, more, tip, extra)):
            return
        def _mk(x):
            def fn():
                r = S.set_startup_enabled(x["hive"], x["path"], x["name"],
                                          x.get("folder", False), on)
                if isinstance(r, dict):       # 这个接口返回 dict，不是 (ok, msg)
                    return bool(r.get("ok")), r.get("msg") or ""
                return bool(r), ""
            return fn

        # 撤销中心（1.6 / R05）：一次启停 = 一个批次。还原 = **反着来**
        # （禁用过的写回 on=True，启用过的写回 on=False），只动 StartupApproved
        # 标志，不删任何 Run 值 —— 与 set_startup_enabled 的语义完全对称。
        undo_items = [{"label": "%s「%s」" % (act, x["name"]),
                       "undo": {"type": "startup_flag",
                                "hive": x.get("hive") or "HKCU",
                                "sub": x.get("path") or "",
                                "name": x["name"],
                                "folder": bool(x.get("folder", False)),
                                "on": (not on)}}
                      for x in todo]

        def _fin(res):
            try:
                okn = sum(1 for _n, ok, _m in res if ok)
                S.history_record("startup", "启动项 · %s %d 项" % (act, len(todo)),
                                 "启动与服务",
                                 "、".join(x["name"] for x in todo[:3]),
                                 undo_items, ok=okn, failed=len(res) - okn)
            except Exception:
                pass        # 刻意静默：记账失败不能拦住启停（簿记不是功能本体）
            self._after_switch_many(res, act)

        batch_run(self, [(x["name"], _mk(x)) for x in todo], act,
                  on_done=_fin)

    def _after_switch_many(self, res, act):
        """批量启停后的汇总：先刷新列表，再一次性报成功/失败（模态框会挡事件循环）。"""
        self.reload()
        okn = sum(1 for _n, ok, _m in res if ok)
        fails = [(n, m) for n, ok, m in res if not ok]
        lines = ["成功 %d / %d 项" % (okn, len(res))]
        if fails:
            lines += ["", "失败 %d 项：" % len(fails)]
            lines += ["· %s —— %s" % (n, m) for n, m in fails[:8]]
            if len(fails) > 8:
                lines.append("… 另有 %d 项" % (len(fails) - 8))
        (warn(self, "部分%s失败" % act, "\n".join(lines)) if fails
         else info(self, "已%s %d 项" % (act, okn), "\n".join(lines)))

    def remove_startup(self):
        """彻底删除自启动条目（仅注册表项；启动文件夹的项请手动处理）。
        """
        if not self.win.admin_mode:
            return self._need_admin()
        idxs = picked_keys(self.t1)
        if not idxs:
            return info(self, "请先选择启动项（可按住 Ctrl / Shift 多选）。")
        picked = [self.startup[i] for i in idxs if 0 <= i < len(self.startup)]
        folder = [x for x in picked if x.get("folder")]
        todo = [x for x in picked if not x.get("folder")]
        if not todo:
            return info(self, "启动文件夹中的项请手动处理",
                        "它们位于：\n%s\n\n只想关掉自启的话，用「禁用所选」更安全。"
                        % "\n".join(x.get("path") or "" for x in folder[:5]))
        names = "\n".join("· " + x["name"] for x in todo[:12])
        more = ("\n… 另有 %d 项" % (len(todo) - 12)) if len(todo) > 12 else ""
        extra = ("\n（%d 项在启动文件夹里，不支持移除，会跳过）" % len(folder)) if folder else ""
        if not confirm(self, "移除 %d 个启动项" % len(todo),
                       "删除以下 %d 项的自启动注册表项？\n\n%s%s\n\n"
                       "删除后它们不再出现在列表里（**不可撤销**）。"
                       "若只是想关掉自启，请改用「禁用所选」（条目会保留）。%s"
                       % (len(todo), names, more, extra), danger=True):
            return

        def _mk(x):
            def fn():
                r = S.reg_delete(x["hive"] + "\\" + x["path"], x["name"])
                if isinstance(r, dict):
                    return bool(r.get("ok")), r.get("msg") or ""
                return bool(r), ""
            return fn

        batch_run(self, [(x["name"], _mk(x)) for x in todo], "移除",
                  on_done=self._after_remove_many)

    def _after_remove_many(self, res):
        self.reload()
        okn = sum(1 for _n, ok, _m in res if ok)
        fails = [(n, m) for n, ok, m in res if not ok]
        lines = ["已移除 %d / %d 项" % (okn, len(res))]
        if fails:
            lines += ["", "失败 %d 项：" % len(fails)]
            lines += ["· %s —— %s" % (n, m) for n, m in fails[:8]]
        (warn(self, "部分移除失败", "\n".join(lines)) if fails
         else info(self, "已移除 %d 项" % okn, "\n".join(lines)))

    def _startup_menu(self, menu, table, row):
        """启动项右键菜单（对齐任务管理器）：启用/禁用 · 打开位置 · 定位服务/注册表 · 搜索 · 属性。"""
        x = self._row_item(table, row)
        if x is None:
            return
        path = self._startup_path(x)
        has_path = bool(path and os.path.exists(path))

        act = menu.addAction("禁用" if x.get("enabled") else "启用")
        act.setEnabled(self.win.admin_mode and bool(x.get("managed")))
        act.triggered.connect(lambda: self.startup_switch(not x.get("enabled")))
        menu.addSeparator()

        # 能定位文件夹就定位文件夹；定位不了还有「服务 / 注册表」两条退路
        a_loc = menu.addAction("打开文件所在位置")
        a_loc.setEnabled(has_path)
        a_loc.triggered.connect(lambda: self.open_location(path))
        a_svc = menu.addAction("服务详情…")
        a_svc.setEnabled(bool(x.get("service")))
        a_svc.triggered.connect(lambda: self.open_service_detail(x.get("service")))
        a_msc = menu.addAction("在服务管理器中打开")
        a_msc.setEnabled(bool(x.get("service")))
        a_msc.triggered.connect(lambda: self.locate_service(x.get("service")))
        a_reg = menu.addAction("定位到注册表项")
        a_reg.setEnabled(not x.get("folder"))
        a_reg.triggered.connect(lambda: self.locate_registry(x))
        menu.addSeparator()

        a_web = menu.addAction("在线搜索")
        a_web.triggered.connect(lambda: S.open_url(
            "https://www.bing.com/search?q=" + quote(str(x.get("name") or ""))))
        a_cp = menu.addAction("复制命令")
        a_cp.setEnabled(bool(x.get("cmd")))
        a_cp.triggered.connect(lambda: copy_text(str(x.get("cmd") or "")))
        a_prop = menu.addAction("属性")
        a_prop.setEnabled(has_path)
        a_prop.triggered.connect(lambda: self.open_props(path))

    # ==================== 系统服务 ====================
    def _got_services(self, lst):
        self.services = lst
        self.paint_services()

    def paint_services(self):
        kw = self.sq.text().strip().lower()
        lst = [s for s in getattr(self, "services", [])
               if not kw or kw in (s["name"] + s["display"]).lower()]
        self.sv_n.setText(str(len(lst)))
        try:
            self.sv_n.setMinimumWidth(self.sv_n.sizeHint().width())
        except Exception:
            pass
        # 安全等级（R08，只读知识库）：可关 / 慎关 / 别碰 / 未知；悬停看后果
        rows, tips = [], []
        for s in lst:
            glv, gnote = S.service_level(s["name"])
            st = "运行中" if s["status"] == "Running" else "已停止"
            rows.append([s["name"], s["display"], st, s["start"], glv])
            tips.append([s["name"], s["display"], st, s["start"],
                         gnote or "不在知识库（不猜）"])
        fill_table(self.t2, rows, tooltips=tips,
                   icons=[file_icon(exe_from_cmd(s.get("exe"))) for s in lst],
                   keys=[s["name"] for s in lst])   # 排序后靠服务名找回
        self.t2.setColumnWidth(0, 260)
        self.t2.setColumnWidth(2, 90)
        self.t2.setColumnWidth(3, 90)
        self.t2.setColumnWidth(4, 70)
        self._svc_rows = lst

    def _svc_by_name(self, name):
        for s in getattr(self, "services", []):
            if s.get("name") == name:
                return s
        return None

    def _service_menu(self, menu, table, row):
        """服务右键菜单：启停 / 改启动类型 + 在服务中打开 / 定位文件 / 复制服务名。"""
        it = table.item(row, 0)
        name = it.data(Qt.UserRole) if it is not None else None
        s = self._svc_by_name(name)
        if s is None:
            return
        admin = self.win.admin_mode
        a_det = menu.addAction("服务详情…")
        a_det.triggered.connect(lambda: self.open_service_detail(name))
        menu.addSeparator()
        for label, act in (("启动", "start"), ("停止", "stop"),
                           ("改为自动启动", "auto"), ("改为手动启动", "manual"),
                           ("禁用服务", "disable")):
            a = menu.addAction(label)
            a.setEnabled(admin)
            a.triggered.connect(lambda _=False, x=act: self.svc(x, name=name))
        menu.addSeparator()
        a_open = menu.addAction("在服务中打开（services.msc）")
        a_open.triggered.connect(lambda: self.locate_service(name))
        exe = exe_from_cmd(s.get("exe") or "")
        a_loc = menu.addAction("打开文件所在位置")
        a_loc.setEnabled(bool(exe and os.path.exists(exe)))
        a_loc.triggered.connect(lambda: self.open_location(exe))
        a_cp = menu.addAction("复制服务名")
        a_cp.triggered.connect(lambda: copy_text(name or ""))

    def _reveal_service(self, t, r):
        it = t.item(r, 0)
        name = it.data(Qt.UserRole) if it is not None else None
        if not name:
            return ""
        s = self._svc_by_name(name)
        return (s.get("exe") or "") if s else ""

    def svc(self, action, name=None):
        """服务启/停/禁用。给了 `name` 就只处理它（右键菜单），否则处理**所有选中行**。"""
        if not self.win.admin_mode:
            return self._need_admin()
        names = [name] if name else picked_keys(self.t2)   # 排序后行号会变，靠 UserRole
        names = [n for n in (names or []) if n]
        if not names:
            return info(self, "请先选择服务（可按住 Ctrl / Shift 多选）。")
        act = {"start": "启动", "stop": "停止", "disable": "禁用",
               "enable": "启用", "manual": "改手动"}.get(action, "操作")
        # 核心服务禁用**立刻**让系统不可用（桌面起不来；本工具自己也依赖 WMI 与事件日志）
        # → 直接拦掉。批量禁用最怕误伤这一类，宁可少做也不能把机器搞砖。
        skipped = []
        if action == "disable":
            crit = getattr(S, "CRITICAL_SERVICES", frozenset())
            skipped = [n for n in names if n.lower() in crit]
            names = [n for n in names if n.lower() not in crit]
            if not names:
                return info(self, "这些都是核心服务，不能禁用",
                            "禁用后会立刻导致系统不可用（桌面起不来、"
                            "本工具依赖的 WMI / 事件日志也会停）：\n\n%s"
                            % "\n".join("· " + c for c in skipped))
        # 影响评估：把「谁会跟着停」逐条列出来。原来只有一句泛泛的
        # 「可能影响依赖它们的功能」—— 服务是链式依赖的，用户根本不知道
        # 停一个会连带停几个（如 WSearch 停掉，WMPNetworkSvc 也跟着失效）。
        _impact = ""
        if action in ("stop", "disable"):
            try:
                _rev = S.service_reverse_deps()
            except Exception:
                _rev = {}
            _sel = {n.lower() for n in names}
            _hits = []
            for n in names:
                for dn in (_rev.get(n.lower()) or []):
                    if dn.lower() not in _sel:
                        _hits.append("%s ← %s" % (dn, n))
            if _hits:
                _impact = ("\n\n⚠️ 这些服务依赖它们，会一并停止/失效（%d 个）：\n%s%s"
                           % (len(_hits),
                              "\n".join("· " + h for h in _hits[:10]),
                              ("\n… 另有 %d 个" % (len(_hits) - 10)) if len(_hits) > 10 else ""))
        if action == "disable" and not confirm(
                self, "禁用 %d 个服务" % len(names),
                "确定禁用以下服务？\n\n%s%s%s%s"
                % ("\n".join("· " + n for n in names[:12]),
                   ("\n… 另有 %d 个" % (len(names) - 12)) if len(names) > 12 else "",
                   ("\n\n（%d 个核心服务已自动跳过：%s）"
                    % (len(skipped), "、".join(skipped[:6]))) if skipped else "",
                   _impact),
                danger=True):
            return
        # 停止也确认一次：以前只有「禁用」有确认框，而「停止」对有依赖链的服务
        # 同样会造成连带停服（且重启前不会自己起来）。
        if action == "stop" and _impact and not confirm(
                self, "停止 %d 个服务" % len(names),
                "确定停止以下服务？\n\n%s%s"
                % ("\n".join("· " + n for n in names[:12]), _impact),
                danger=True):
            return
        batch_run(self, [(n, (lambda n=n: S.set_service(n, action))) for n in names],
                  act, on_done=lambda res: self._after_svc_many(res, act))

    def _after_svc_many(self, res, act):
        self.reload()
        okn = sum(1 for _n, ok, _m in res if ok)
        fails = [(n, m) for n, ok, m in res if not ok]
        lines = ["成功 %d / %d 项" % (okn, len(res))]
        if fails:
            lines += ["", "失败 %d 项：" % len(fails)]
            lines += ["· %s —— %s" % (n, m) for n, m in fails[:8]]
            if len(fails) > 8:
                lines.append("… 另有 %d 项" % (len(fails) - 8))
        (warn(self, "部分%s失败" % act, "\n".join(lines)) if fails
         else info(self, "已%s %d 项" % (act, okn), "\n".join(lines)))

    # ==================== 计划任务 ====================
    def _got_tasks(self, lst):
        self.tasks = lst or []
        self.paint_tasks()

    def paint_tasks(self):
        kw = self.tq.text().strip().lower()
        lst = [t for t in getattr(self, "tasks", [])
               if not kw or kw in (t["name"] + " " + t["path"]).lower()]
        self.tk_n.setText(str(len(lst)))
        try:
            self.tk_n.setMinimumWidth(self.tk_n.sizeHint().width())
        except Exception:
            pass

        def _full(t):
            return (t["path"].rstrip("\\") + "\\" + t["name"]) if t["path"] != "\\" \
                else ("\\" + t["name"])

        fill_table(self.t3, [[t["name"], t["path"], t["state"]] for t in lst],
                   icons=[file_icon(exe_from_cmd(t.get("exe"))) for t in lst],
                   keys=[_full(t) for t in lst])   # 排序后靠全路径找回
        self.t3.setColumnWidth(0, 300)
        self.t3.setColumnWidth(1, 330)
        self.t3.setColumnWidth(2, 90)
        self._task_rows = lst

    def _reveal_task(self, t, r):
        it = t.item(r, 0)
        full = it.data(Qt.UserRole) if it is not None else None
        if not full:
            return ""
        for x in getattr(self, "tasks", []):
            cur = ((x["path"].rstrip("\\") + "\\" + x["name"])
                   if x["path"] != "\\" else ("\\" + x["name"]))
            if cur == full:
                return x.get("exe") or ""
        return ""

    def task(self, action):
        """启用 / 禁用**所选**计划任务（支持 Ctrl / Shift 多选）。"""
        if not self.win.admin_mode:
            return self._need_admin()
        fulls = [f for f in picked_keys(self.t3) if f]   # 排序后行号会变，全路径在 UserRole
        if not fulls:
            return info(self, "请先选择计划任务（可按住 Ctrl / Shift 多选）。")
        act = "启用" if action == "enable" else "禁用"
        if action == "disable" and not confirm(
                self, "禁用 %d 个计划任务" % len(fulls),
                "确定禁用以下任务？依赖它们的功能（系统更新、驱动检查、备份等）"
                "将不再自动运行；随时可在本页重新启用。\n\n%s%s"
                % ("\n".join("· " + f.rsplit("\\", 1)[-1] for f in fulls[:12]),
                   ("\n… 另有 %d 个" % (len(fulls) - 12)) if len(fulls) > 12 else ""),
                danger=True):
            return
        batch_run(self, [(f.rsplit("\\", 1)[-1] or f,
                          (lambda f=f: S.set_task(f, action == "enable")))
                         for f in fulls],
                  act, on_done=lambda res: self._after_task_many(res, act))

    def _after_task_many(self, res, act):
        self.reload()
        okn = sum(1 for _n, ok, _m in res if ok)
        fails = [(n, m) for n, ok, m in res if not ok]
        lines = ["成功 %d / %d 项" % (okn, len(res))]
        if fails:
            lines += ["", "失败 %d 项：" % len(fails)]
            lines += ["· %s —— %s" % (n, m) for n, m in fails[:8]]
            if len(fails) > 8:
                lines.append("… 另有 %d 项" % (len(fails) - 8))
        (warn(self, "部分%s失败" % act, "\n".join(lines)) if fails
         else info(self, "已%s %d 项" % (act, okn), "\n".join(lines)))

    # ==================== 反作弊服务（只读扫描 + 可逆停用 / 恢复） ====================
    def _got_ac(self, rows):
        self.ac_rows = rows or []
        self._ac_loaded = True
        self.paint_ac()

    def _ac_by_name(self, name):
        for x in getattr(self, "ac_rows", []):
            if x.get("name") == name:
                return x
        return None

    def paint_ac(self):
        """填充反作弊列表：可停用 / 可恢复的行可勾选；仅查看行不可勾选。"""
        t = self.t4
        lst = list(getattr(self, "ac_rows", []) or [])
        t.setSortingEnabled(False)
        t.setUpdatesEnabled(False)
        try:
            t.setRowCount(0)
            for x in lst:
                i = t.rowCount()
                t.insertRow(i)
                cb = QTableWidgetItem()
                cb.setFlags((Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                            if (x.get("can_disable") or x.get("can_restore"))
                            else Qt.ItemIsEnabled)
                cb.setData(Qt.UserRole, x["name"])
                cb.setToolTip("勾选后点「关闭所选」停用，或「恢复所选」按记录还原")
                t.setItem(i, 0, cb)
                st = x.get("state_text") or "未知"
                if x.get("recorded"):
                    st += " · 已停用（可恢复）"
                desc = x.get("desc") or ""
                if x.get("readonly"):
                    desc = "引导 / 系统启动组件，仅查看（请用官方退出 / 卸载）。" + desc
                vals = [x["vendor"], x["name"], x["kind"], st,
                        x["start_text"], desc]
                for col, val in enumerate(vals, start=1):
                    it = QTableWidgetItem(str(val))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    it.setToolTip(str(val))
                    t.setItem(i, col, it)
                t.setRowHeight(i, 38)
        finally:
            t.setUpdatesEnabled(True)
            t.setSortingEnabled(True)
        for col, w in ((0, 34), (1, 118), (2, 176), (3, 80), (4, 132),
                       (5, 82), (6, 350)):
            t.setColumnWidth(col, w)
        self.ac_n.setText("%d 项" % len(lst))
        b = getattr(self, "btn_ac_all", None)
        if b is not None:
            b._refresh()

    def _ac_checked(self):
        out = []
        for r in range(self.t4.rowCount()):
            it = self.t4.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable) \
                    and it.checkState() == Qt.Checked:
                nm = it.data(Qt.UserRole)
                if nm:
                    out.append(nm)
        return out

    def ac_disable(self):
        """停止所选反作弊组件并禁止开机自启（先记原始状态，可还原）。"""
        if not self.win.admin_mode:
            return self._need_admin()
        names = self._ac_checked()
        if not names:
            return info(self, "请先勾选要停用的反作弊组件。",
                        "未安装的组件不会出现在列表里；引导 / 系统启动的驱动仅查看，不能停用。")
        targets = [n for n in names if (self._ac_by_name(n) or {}).get("can_disable")]
        if not targets:
            return info(self, "所选项目前不需要停用。",
                        "已禁用的项可直接点「恢复所选」还原；仅查看的引导组件请用官方退出 / 卸载流程。")
        tip = ("\n\n⚠️ 停用后：\n"
               "· 对应游戏 / 平台会拒绝启动或无法进入线上模式（属预期行为）；\n"
               "· 游戏更新 / 重装平台可能把它装回来，需要重新停用；\n"
               "· 请勿在对应游戏运行时操作；\n"
               "· 本页只改服务启动类型，不删文件 / 不删服务 / 不绕过保护；\n"
               "  原启动类型已自动记录，可随时用「恢复所选」还原。")
        if not confirm(
                self, "停用 %d 个反作弊组件" % len(targets),
                "将停止并禁止以下组件开机自启：\n\n%s%s%s"
                % ("\n".join("· " + n for n in targets[:14]),
                   ("\n… 另有 %d 个" % (len(targets) - 14)) if len(targets) > 14 else "",
                   tip),
                danger=True):
            return
        batch_run(self, [(n, (lambda n=n: S.anticheat_disable(n))) for n in targets],
                  "停用反作弊", on_done=lambda res: self._after_ac_many(res, "停用"))

    def ac_restore(self):
        """按停用前记录的原始启动类型还原所选反作弊组件。"""
        if not self.win.admin_mode:
            return self._need_admin()
        names = self._ac_checked()
        if not names:
            return info(self, "请先勾选要恢复的反作弊组件。")
        targets = [n for n in names if (self._ac_by_name(n) or {}).get("can_restore")]
        if not targets:
            return info(self, "所选项目前没有可恢复的记录。",
                        "只有在本页停用过的组件才保存了原始启动类型；"
                        "其他途径禁用的可到「系统服务」页手动改回。")
        if not confirm(
                self, "恢复 %d 个反作弊组件" % len(targets),
                "将按停用前的记录还原以下组件的启动类型（原来在运行的会尝试重新启动）：\n\n%s\n\n"
                "若组件已被游戏更新 / 重装（服务镜像路径变了），会自动跳过并提示，"
                "不会把旧记录套到新组件上。\n"
                "引导启动类的内核驱动可能需要重启后生效。"
                % "\n".join("· " + n for n in targets[:14])):
            return
        batch_run(self, [(n, (lambda n=n: S.anticheat_restore(n))) for n in targets],
                  "恢复反作弊", on_done=lambda res: self._after_ac_many(res, "恢复"))

    def _after_ac_many(self, res, act):
        self.reload()
        okn = sum(1 for _n, ok, _m in res if ok)
        fails = [(n, m) for n, ok, m in res if not ok]
        lines = ["成功 %d / %d 项" % (okn, len(res)), ""]
        for n, ok, m in res:
            lines.append("%s %s%s" % ("✓" if ok else "✗", n, ("：" + m) if m else ""))
        title = ("已%s %d 项" % (act, okn)) if not fails else ("部分%s未成功" % act)
        (warn(self, title, "\n".join(lines)) if fails
         else info(self, title, "\n".join(lines)))
