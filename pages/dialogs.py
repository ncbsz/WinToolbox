# -*- coding: utf-8 -*-
"""各类诊断/操作弹窗（从 app.py 拆出）。
"""
import os
import json
import html
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QWidget, QDialog, QVBoxLayout,
                               QHBoxLayout, QLabel, QPushButton, QCheckBox,
                               QTableWidget, QTableWidgetItem, QComboBox,
                               QMessageBox, QFrame, QLineEdit, QTextBrowser,
                               QDialogButtonBox, QListWidget, QListWidgetItem,
                               QFormLayout, QProgressBar)

from ui_base import native_file_menu, open_power_control, set_startup, show_file_properties
import theme as T
import server as S
from ui_base import (warn, info, confirm, _center_dialog, copy_text,
                     attach_reveal, attach_row_menu, reveal_in_explorer,
                     open_with_default, exe_from_cmd, file_icon, _row_menu)
from ui_widgets import NumberTween, BarTween, Sparkline, HueBar, page_active, restyle, _cls, _set, _rich_text_lines, _rich_text_height, fit_label
from ui_kit import (btn, card, notice, make_table, fill_table, picked_key,
                    fmt_bytes)

# ---- 拆分修复：补齐漏搬的依赖（tools/fix_missing.py）----
import platform
from PySide6.QtWidgets import QFileDialog, QGridLayout, QProgressBar
from ui_base import Tasks
from ui_widgets import QColor

class ServiceDialog(QDialog):
    """服务详情（只读）+ 常用操作。
    """

    ACTIONS = (("启动", "start"), ("停止", "stop"), ("改为自动", "auto"),
               ("改为手动", "manual"), ("禁用", "disable"))

    def __init__(self, parent, name, on_action=None):
        super().__init__(parent)
        self.win = parent
        self.name = name
        self.on_action = on_action
        self.detail = {}
        self.setWindowTitle("服务详情 — %s" % name)
        self.setObjectName("SafetyDialog")
        self.setModal(True)
        self.setMinimumWidth(560)
        self.setWindowFlags(Qt.Dialog | Qt.WindowCloseButtonHint)

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(12)

        head = QHBoxLayout(); head.setSpacing(10)
        icon = QLabel("⚙")
        icon.setObjectName("SdIcon")
        icon.setAlignment(Qt.AlignTop)
        head.addWidget(icon)
        box = QVBoxLayout(); box.setSpacing(3)
        self.lb_title = QLabel(name)
        self.lb_title.setObjectName("SdTitle")
        self.lb_title.setWordWrap(True)
        box.addWidget(self.lb_title)
        self.lb_sub = QLabel("读取中…")
        self.lb_sub.setObjectName("SdDesc")
        self.lb_sub.setWordWrap(True)
        box.addWidget(self.lb_sub)
        head.addLayout(box, 1)
        v.addLayout(head)

        self.grid = QGridLayout(); self.grid.setSpacing(6)
        self.grid.setColumnStretch(1, 1)
        v.addLayout(self.grid)

        dl = QLabel("描述")
        dl.setObjectName("SDLabel")
        v.addWidget(dl)
        self.lb_desc = QLabel("—")
        self.lb_desc.setObjectName("Muted")
        self.lb_desc.setWordWrap(True)
        self.lb_desc.setMinimumHeight(50)
        self.lb_desc.setAlignment(Qt.AlignTop)
        self.lb_desc.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.lb_desc)

        self.lb_warn = QLabel("")
        self.lb_warn.setObjectName("SdWarn")
        self.lb_warn.setWordWrap(True)
        v.addWidget(self.lb_warn)
        v.addStretch(1)

        admin = bool(getattr(parent, "admin_mode", False))
        ab = QHBoxLayout(); ab.setSpacing(6)
        for label, act in self.ACTIONS:
            b = btn(label, "Danger" if act == "disable" else "",
                    on_click=lambda _c=False, a=act: self._do(a))
            b.setEnabled(admin)
            if not admin:
                b.setToolTip("当前不是管理员模式，无法修改服务")
            ab.addWidget(b)
        ab.addStretch(1)
        v.addLayout(ab)

        bb = QDialogButtonBox()
        b_loc = bb.addButton("打开文件所在位置", QDialogButtonBox.ActionRole)
        b_cp = bb.addButton("复制服务名", QDialogButtonBox.ActionRole)
        b_msc = bb.addButton("在服务管理器中打开", QDialogButtonBox.ActionRole)
        b_close = bb.addButton("关闭", QDialogButtonBox.RejectRole)
        b_close.setObjectName("Primary")
        b_loc.clicked.connect(self._open_location)
        b_cp.clicked.connect(lambda: copy_text(self.name))
        b_msc.clicked.connect(self._open_msc)
        b_close.clicked.connect(self.reject)
        v.addWidget(bb)

        _center_dialog(self)
        self.reload()

    # ---------- 数据 ----------
    def reload(self):
        """重新读一遍详情（改完启停状态后也调这里）。"""
        d = S.service_detail(self.name) or {}
        self.detail = d
        if not d:
            self.lb_sub.setText("读不到这个服务的信息（可能已被删除或改名）。")
            return
        st = d.get("state_text") or "未知"
        self.lb_title.setText(d.get("display_text") or self.name)
        self.lb_sub.setText("服务名 %s ｜ 当前 %s ｜ 启动类型 %s"
                            % (self.name, st, d.get("start_text") or "?"))
        rows = (("服务名", self.name),
                ("显示名", d.get("display_text") or "—"),
                ("当前状态", st),
                ("启动类型", d.get("start_text") or "—"),
                ("运行方式", d.get("type_text") or "—"),
                ("登录身份", d.get("account") or "—"),
                ("可执行文件", d.get("img") or "—"),
                ("依赖的服务", "、".join(d.get("depend") or []) or "无"),
                # dependents 为 None = 读不到服务清单（三态），不能显示成「无」
                ("被这些服务依赖",
                 "读不到依赖关系" if d.get("dependents") is None
                 else ("、".join(d.get("dependents") or []) or "无")))
        while self.grid.count():
            it = self.grid.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        for i, (k, val) in enumerate(rows):
            kl = QLabel(k); kl.setObjectName("KVKey")
            kl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            vl = QLabel(str(val)); vl.setObjectName("KVVal")
            vl.setWordWrap(True)
            vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.grid.addWidget(kl, i, 0)
            self.grid.addWidget(vl, i, 1)
        self.lb_desc.setText(d.get("desc_text") or "（该系统未提供描述）")
        deps = d.get("dependents")
        if deps is None:
            # 读不到依赖关系时也要提醒：别让用户以为「没有服务依赖它」就放心停用
            warn_txt = "读不到依赖关系，停用前请先到 services.msc 确认是否有服务依赖它。"
        else:
            n_dep = len(deps)
            warn_txt = ("停止或禁用前留意：有 %d 个服务依赖它，停掉可能连带影响这些功能。" % n_dep
                        if n_dep else "")
        self.lb_warn.setText(warn_txt)
        # SdWarn 自带底色与边框，空着不隐藏会留下一个空框
        self.lb_warn.setVisible(bool(warn_txt))

    # ---------- 操作 ----------
    def _do(self, action):
        if self.on_action is None:
            return
        self.on_action(action, self.name)
        # 用 parent 为 self 的定时器：对话框先被关掉时定时器会随之销毁，
        # 不会在 1.2 秒后回调到一个已删除的对象上。
        QTimer.singleShot(1200, self, self.reload)

    def _open_location(self):
        exe = exe_from_cmd(self.detail.get("img") or "")
        if not exe or not os.path.exists(exe):
            return info(self, "找不到该文件",
                        self.detail.get("img") or "（这个服务没有可定位的程序路径）")
        if not reveal_in_explorer(exe):
            warn(self, "无法在资源管理器中定位：\n%s" % exe)

    def _open_msc(self):
        copy_text(self.name)
        if not open_with_default("services.msc"):
            return warn(self, "打开服务管理器失败", "服务名已复制到剪贴板：%s" % self.name)
        info(self, "已打开服务管理器",
             "服务名「%s」已复制到剪贴板。services.msc 不支持跳到指定服务，"
             "粘贴（Ctrl+V）到列表里按首字母即可定位。" % self.name)


class ResidualDialog(QDialog):
    """残留处理窗：单张分类清单 + 工具栏 + 逐条删除进度日志。
    """

    KIND_LABEL = {"dir": "目录", "file": "文件", "reg": "注册表",
                  "cred": "凭据", "task": "任务"}

    def __init__(self, parent, name, result, on_done=None, on_rescan=None):
        super().__init__(parent)
        self.setWindowTitle("残留处理 — %s" % name)
        self.resize(1040, 700)
        self.on_done = on_done
        p = self.parent()
        self._dark = bool(getattr(p, "dark", None)
                          or getattr(getattr(p, "win", None), "dark", False))
        self._rows = []          # [{kind,label,size,weak,tag,evidence,payload}]
        self._queue = []
        self._ok_n = self._fail_n = 0
        self._backups = []
        self._busy = False
        self._name = name
        self._on_rescan = on_rescan
        self._freed = 0            # 已释放字节数（删除成功后累加）
        result = result or {}
        files = result.get("files") or []
        regs = result.get("reg") or []
        total = sum(int(f.get("bytes") or 0) for f in files)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        self._head_text0 = ("找到 %d 个文件/目录（约 %s）、%d 个注册表 / 凭据 / 计划任务项。\n"
                      "删除前自动留退路：文件移入回收站（可还原），注册表导出 .reg "
                      "备份到 WinToolbox_Data\\backup\\registry。"
                      % (len(files), fmt_bytes(total), len(regs)))
        head = QLabel(self._head_text0)
        head.setObjectName("Muted")
        head.setWordWrap(True)
        self.head = head
        root.addWidget(head)

        # --- 工具栏：关键词搜索 + 类型筛选（清单顶部的过滤条） ---
        bar = QHBoxLayout()
        self.ed_q = QLineEdit()
        self.ed_q.setPlaceholderText("搜索路径 / 注册表位置 / 关键词…")
        self.ed_q.setClearButtonEnabled(True)
        self.ed_q.textChanged.connect(self._refilter)
        bar.addWidget(self.ed_q, 1)
        self.cmb_kind = QComboBox()
        self.cmb_kind.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.cmb_kind.addItems(["全部类型", "文件/目录", "注册表", "凭据/任务"])
        self.cmb_kind.currentIndexChanged.connect(self._refilter)
        bar.addWidget(self.cmb_kind)
        bar.addWidget(btn("忽略所选", on_click=self._ignore_selected,
                          tip="标记为「没问题」：以后全机扫描不再列出这些项 "
                              "（存在 WinToolbox_Data\\state\\ignore.json，可手动找回）"))
        bar.addWidget(btn("排除列表…", on_click=self._open_ignore_list,
                          tip="查看 / 移除已忽略的项（移除后下次扫描会重新检查）"))
        root.addLayout(bar)

        # --- 清单：单张表，勾选状态跟行走 ---
        self.tbl = make_table(["", "软件", "类型", "位置", "大小", "置信"], sortable=True)
        # 空列表时必须有明确文案：原来就是一张空白表格 + 工具栏，用户会理解成
        # 「没东西可清，你自己去文件夹里找吧」。这里把结论直接说清楚。
        # （扫描失败是另一条路径，走 on_fail 弹 warn，不会落到这个空态。）
        self.tbl.set_empty_text("没有发现残留 —— 这个程序卸载得比较干净，"
                                "不需要你去文件夹里手动清理。")
        for f in files:
            kind = f.get("kind") if f.get("kind") in ("dir", "file") else "file"
            # 带上来源标签（安装目录 / 空残留目录 / 桌面快捷方式…），
            # 否则一列路径看不出它是靠什么判定出来的；搜索也顺带能按来源筛。
            _lab = f.get("path") or ""
            if f.get("tag"):
                _lab = "[%s] %s" % (f["tag"], _lab)
            self._rows.append({"kind": kind, "app": f.get("app") or "", "label": _lab,
                               "size": int(f.get("bytes") or 0),
                               "weak": bool(f.get("weak")),
                               "checked": not bool(f.get("weak")),
                               "tag": f.get("tag") or "",
                               "evidence": f.get("evidence") or "",
                               "payload": {"path": f.get("path"),
                                           "bytes": int(f.get("bytes") or 0)}})
        for rg in regs:
            kind = rg.get("kind") if rg.get("kind") in ("cred", "task") else "reg"
            if kind in ("cred", "task"):
                label = rg.get("path") or ""       # 凭据/任务没有注册表路径
                if rg.get("value"):
                    label += "（%s）" % rg["value"]
            else:
                label = "%s\\%s" % (rg.get("hive"), rg.get("path"))
                if rg.get("value"):
                    label += "  →  %s" % rg["value"]
            if rg.get("tag"):
                label = "[%s] %s" % (rg["tag"], label)
            self._rows.append({"kind": kind, "app": rg.get("app") or "", "label": label, "size": 0,
                               "weak": False, "checked": True,
                               "tag": rg.get("tag") or "",
                               "evidence": "", "payload": dict(rg)})
        for i, row in enumerate(self._rows):
            row["rid"] = i          # PySide 存 dict 进 UserRole 会被拷贝（取回不是
                                    # 同一对象），所以用整数 id 回索引 self._rows
        self._fill_table()
        attach_reveal(self.tbl, self._reveal)
        attach_row_menu(self.tbl, self._res_menu)   # 右键：进目录 / 复制 / 单项删
        root.addWidget(self.tbl, 1)

        # --- 进度页（逐条处理日志，默认隐藏，删除时切换） ---
        self.prog = QProgressBar()
        self.prog.setTextVisible(False)
        self.prog.setFixedHeight(8)
        self.lb_prog = QLabel("")
        self.lb_prog.setObjectName("Muted")
        self.log = QListWidget()
        self.prog.setVisible(False)
        self.lb_prog.setVisible(False)
        self.log.setVisible(False)
        root.addWidget(self.prog)
        root.addWidget(self.lb_prog)
        root.addWidget(self.log, 1)

        # --- 底栏：选择操作 + 删除 ---
        hb = QHBoxLayout()
        self.lb_sel = QLabel("已选 0 项")
        hb.addWidget(self.lb_sel)
        hb.addWidget(btn("全选", on_click=lambda: self._check_all(True)))
        hb.addWidget(btn("全不选", on_click=lambda: self._check_all(False)))
        hb.addWidget(btn("反选", on_click=self._invert))
        hb.addWidget(btn("只选高置信", on_click=self._only_strong))
        hb.addStretch(1)
        self.btn_backup = btn("打开备份文件夹", on_click=self._open_backup)
        self.btn_backup.setEnabled(
            S.reg_backups_any())
        hb.addWidget(self.btn_backup)
        self.cb_backup = QCheckBox("删除前备份（可还原）")
        self.cb_backup.setChecked(True)
        self.cb_backup.setToolTip(
            "勾选：文件移入回收站、注册表先导出 .reg（都可还原）。\n"
            "取消：永久删除，删掉就找不回来（仍会拒绝系统目录）。")
        hb.addWidget(self.cb_backup)
        self.btn_del = btn("删除所选", "Danger", on_click=self._clean)
        self.btn_del.setEnabled(bool(files or regs))
        hb.addWidget(self.btn_del)
        self.btn_rescan = btn("再扫一次", on_click=self._do_rescan)
        self.btn_rescan.setVisible(False)
        hb.addWidget(self.btn_rescan)
        self.btn_close = btn("关闭", on_click=self.reject)
        hb.addWidget(self.btn_close)
        root.addLayout(hb)
        self.tbl.itemChanged.connect(self._on_item_changed)
        self._sync_sel()

    def _on_item_changed(self, it):
        """勾选状态写回行数据 —— 这样搜索/筛选重建表格后不会丢勾选。"""
        if self.tbl.column(it) != 0 or not hasattr(self, "lb_sel"):
            return
        pos = self.tbl.item(self.tbl.row(it), 3)   # 位置列（加「软件」列后从 2 移到 3）
        rid = pos.data(Qt.UserRole + 1) if pos else None
        if isinstance(rid, int) and 0 <= rid < len(self._rows):
            self._rows[rid]["checked"] = (it.checkState() == Qt.Checked)
        self._sync_sel()

    # ---------- 清单填充 / 过滤 / 选择 ----------

    def _open_ignore_list(self):
        """打开排除列表管理（#5）：看 / 移除「忽略所选」记下的项。"""
        IgnoreListDialog(self).exec()

    def _ignore_selected(self):
        """把勾选的行加入忽略列表（下次全机扫描不再列出）。"""
        picked = [r for r in self._rows if r.get("checked")]
        if not picked:
            return info(self, "先勾选要忽略的项。")
        n = 0
        for r in picked:
            item = dict(r.get("payload") or {})
            item["kind"] = r.get("kind") or ""
            try:
                if S.ignore_add_item(item):
                    n += 1
            except Exception:
                pass
        if not n:
            return warn(self, "忽略失败（配置目录不可写？）")
        info(self, "已忽略 %d 项，之后扫描不会再列出。" % n)
        # 从当前视图移除已忽略项（不重扫；下次扫描自然不再出现）
        keep = [r for r in self._rows if not r.get("checked")]
        self._rows = keep
        for i, row in enumerate(self._rows):
            row["rid"] = i
        self._fill_table()

    def _fill_table(self):
        """按当前搜索词与类型筛选重建表格（过滤后看不见的行不会被删除）。"""
        t = self.tbl
        t.blockSignals(True)
        t.setSortingEnabled(False)
        t.setRowCount(0)
        kw = (self.ed_q.text() if hasattr(self, "ed_q") else "").strip().lower()
        flt = self.cmb_kind.currentIndex() if hasattr(self, "cmb_kind") else 0
        for row in self._rows:
            if kw and kw not in row["label"].lower():
                continue
            if flt == 1 and row["kind"] not in ("dir", "file"):
                continue
            if flt == 2 and row["kind"] != "reg":
                continue
            if flt == 3 and row["kind"] not in ("cred", "task"):
                continue
            i = t.rowCount()
            t.insertRow(i)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Checked if row.get("checked", not row["weak"])
                              else Qt.Unchecked)
            # weak 的原因不同，提示语必须区分 —— 否则「空残留目录」会被写成
            # 「仅名称片段相同，可能是别的程序的文件」，与事实不符（它根本没有
            # 名称匹配，是靠"整个目录不含文件"判定的）。
            if row["weak"]:
                if row.get("tag") == "空残留目录":
                    chk.setToolTip("整个目录不含任何文件：删掉不会丢数据，但它也可能"
                                   "只是某个程序还没用到的空目录 —— 确认后再勾选")
                else:
                    chk.setToolTip("仅名称片段相同，可能是别的程序的文件 —— "
                                   "确认后再勾选")
            else:
                chk.setToolTip("")
            t.setItem(i, 0, chk)
            kind_it = QTableWidgetItem(self.KIND_LABEL.get(row["kind"], "?"))
            kind_it.setFlags(kind_it.flags() & ~Qt.ItemIsEditable)
            app_it = QTableWidgetItem(row.get("app") or "—")
            app_it.setFlags(app_it.flags() & ~Qt.ItemIsEditable)
            app_it.setToolTip(row.get("app") or "未能判断这个残留属于哪个程序")
            t.setItem(i, 1, app_it)
            t.setItem(i, 2, kind_it)
            pos = QTableWidgetItem(row["label"])
            pos.setFlags(pos.flags() & ~Qt.ItemIsEditable)
            tip = row["evidence"] or row["label"]
            pos.setToolTip(tip)
            pos.setData(Qt.UserRole, dict(row["payload"]))   # 删除只认原始结构
            pos.setData(Qt.UserRole + 1, row.get("rid"))     # 勾选状态写回的索引
            t.setItem(i, 3, pos)
            sz = QTableWidgetItem(fmt_bytes(row["size"]) if row["size"] else "—")
            sz.setFlags(sz.flags() & ~Qt.ItemIsEditable)
            sz.setData(Qt.UserRole, int(row["size"]))        # 供「已选约 X MB」统计
            t.setItem(i, 4, sz)
            conf = QTableWidgetItem("低·需确认" if row["weak"] else "确定")
            conf.setFlags(conf.flags() & ~Qt.ItemIsEditable)
            conf.setForeground(QColor(T.get_color(
                "WARN" if row["weak"] else "OK", self._dark)))
            conf.setData(Qt.UserRole, row["weak"])
            conf.setToolTip("仅名称片段相同，可能是别的程序的文件" if row["weak"]
                            else (row["evidence"] or "位置与失效记录完全对得上"))
            t.setItem(i, 5, conf)
        # ⚠️ 只设一次（用户拖过列宽之后不能每次筛选都重置回去）
        if not getattr(self, "_cols_set", False):
            t.setColumnWidth(0, 34)
            t.setColumnWidth(1, 150)   # 软件名
            t.setColumnWidth(2, 86)    # 类型
            # 位置列必须**显式给宽**：不设就走默认 ~100px，路径全被截成
            # 「C:\Program ...」，用户根本看不出是哪个文件 —— 反馈的「弹窗里
            # 看不到有什么东西」就是这个。34+86+92+96 = 308，840 宽的窗口里
            # 位置列能给到 ~480。表格本身可拖动改宽，用户想更宽可以自己拉。
            t.setColumnWidth(3, 470)
            t.setColumnWidth(4, 92)
            t.setColumnWidth(5, 96)
            self._cols_set = True
        t.setSortingEnabled(True)
        t.blockSignals(False)
        self._sync_sel()

    def _refilter(self, *_):
        self._fill_table()

    def _reveal(self, t, r):
        """右键定位：文件认路径；注册表项记录了失效 exe（孤儿服务/启动项）就过去。"""
        it = t.item(r, 3)      # 位置列（加「软件」列后从 2 移到 3）
        d = it.data(Qt.UserRole) if it else None
        if isinstance(d, dict):
            if d.get("hive"):
                v = str(d.get("value") or "")
                return v if os.path.isabs(v) else ""
            return str(d.get("path") or "")          # 文件 / 目录
        return ""

    def _res_menu(self, m, table, row):
        """残留列表的右键菜单。

        用户反馈「残留目录完要让我能进去」—— 原来只有双击定位（而且注册表项
        双击是没反应的，容易让人以为坏了）。这里把常用动作都摆到右键上：
        进目录、复制路径、勾选切换、只删这一项。
        """
        it = table.item(row, 3)
        if it is None:
            return
        d = it.data(Qt.UserRole)
        if not isinstance(d, dict):
            return
        _is_reg = bool(d.get("hive"))
        _path = str(d.get("path") or "")
        _val = str(d.get("value") or "")
        _open_target = _val if (_is_reg and os.path.isabs(_val)) else _path

        def add(text, fn, enabled=True):
            a = m.addAction(text)
            a.setEnabled(bool(enabled))
            # 和软件页一致：triggered + 200ms（菜单彻底关闭后再执行）
            a.triggered.connect(lambda _c=False, f=fn: QTimer.singleShot(200, f))
            return a

        add("在资源管理器中打开所在位置",
            lambda: (reveal_in_explorer(_open_target)
                     if _open_target else info(self, "这一项没有可打开的文件路径。")),
            bool(_open_target))
        add("复制路径到剪贴板",
            lambda: QApplication.clipboard().setText(
                _open_target or ("%s\\%s" % (d.get("hive"), d.get("path")))),
            True)
        m.addSeparator()
        _chk = table.item(row, 0)
        _on = bool(_chk and _chk.checkState() == Qt.Checked)
        add("取消勾选此项" if _on else "勾选此项", lambda: self._toggle_row(row), True)
        add("只删除这一项", lambda: self._clean_one(row), True)

    def _toggle_row(self, row):
        it = self.tbl.item(row, 0)
        if it is None:
            return
        it.setCheckState(Qt.Unchecked if it.checkState() == Qt.Checked else Qt.Checked)

    def _clean_one(self, row):
        """只删当前这一行（右键菜单用）。走和批量相同的安全路径。"""
        it = self.tbl.item(row, 3)
        d = it.data(Qt.UserRole) if it else None
        if not isinstance(d, dict):
            return
        _bk = bool(self.cb_backup.isChecked()) if hasattr(self, "cb_backup") else True
        kind = "reg" if d.get("hive") else "file"
        _what = ("%s\\%s" % (d.get("hive"), d.get("path"))
                 if kind == "reg" else str(d.get("path")))
        if not confirm(self, "删除这一项",
                       "即将删除：\n%s\n\n%s"
                       % (_what, "文件会移入回收站（可还原）。" if _bk
                          else "【已关闭备份】永久删除，不可还原。"),
                       danger=True):
            return
        r = S.residual_clean([d] if kind == "file" else [],
                             [d] if kind == "reg" else [], backup=_bk)
        for msg in (r.get("msg") or [])[:4]:
            self._log(msg, bool(r.get("ok")))
        if r.get("ok"):
            self._rows = [x for x in self._rows
                          if not (x.get("payload") or {}).get("path") == d.get("path")
                          or (x.get("payload") or {}).get("hive") != d.get("hive")]
            self._fill_table()
        self.on_done and self.on_done()

    def _check_all(self, on):
        st = Qt.Checked if on else Qt.Unchecked
        for r in range(self.tbl.rowCount()):
            it = self.tbl.item(r, 0)
            if it and (it.flags() & Qt.ItemIsUserCheckable):
                it.setCheckState(st)

    def _invert(self):
        for r in range(self.tbl.rowCount()):
            it = self.tbl.item(r, 0)
            if it and (it.flags() & Qt.ItemIsUserCheckable):
                it.setCheckState(Qt.Unchecked if it.checkState() == Qt.Checked
                                 else Qt.Checked)

    def _only_strong(self):
        """「只选确定的」：低置信项一键让位，避免顺手删错。"""
        for r in range(self.tbl.rowCount()):
            it, cf = self.tbl.item(r, 0), self.tbl.item(r, 5)   # 置信列（加「软件」列后从 4 移到 5）
            if it and cf and (it.flags() & Qt.ItemIsUserCheckable):
                it.setCheckState(Qt.Unchecked if cf.data(Qt.UserRole)
                                 else Qt.Checked)

    def _sync_sel(self):
        if not hasattr(self, "lb_sel"):      # __init__ 里表格先建、底栏后建
            return
        n, sz = 0, 0
        for r in range(self.tbl.rowCount()):
            it = self.tbl.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                n += 1
                sz_it = self.tbl.item(r, 4)      # 大小列（加「软件」列后从 3 移到 4）
                sz += int(sz_it.data(Qt.UserRole) or 0) if sz_it else 0
        self.lb_sel.setText("已选 %d 项 · 约 %s" % (n, fmt_bytes(sz))
                            if n else "未选择任何项")

    def _collect(self):
        """取勾选项：一律读单元格 UserRole 里的**原始结构**，不解析显示文本。
        """
        files, regs = [], []
        for r in range(self.tbl.rowCount()):
            if self.tbl.item(r, 0).checkState() != Qt.Checked:
                continue
            it = self.tbl.item(r, 3)      # 位置列（加「软件」列后从 2 移到 3）
            d = it.data(Qt.UserRole) if it else None
            if not isinstance(d, dict):
                continue
            if d.get("hive") or d.get("kind") in ("cred", "task"):
                regs.append(dict(d))
            else:
                files.append({"path": d.get("path"),
                              "bytes": d.get("bytes") or 0})
        return files, regs

    # ---------- 删除：逐条处理 + 实时日志 ----------

    def _clean(self):
        if self._busy:
            return
        files, regs = self._collect()
        if not files and not regs:
            return info(self, "没有勾选任何项。")
        _bk = bool(self.cb_backup.isChecked()) if hasattr(self, "cb_backup") else True
        if _bk:
            _detail = ("· 文件会移入回收站（可还原）；回收站不可用时才永久删除\n"
                       "· 注册表项删除前会自动导出 .reg 备份到 "
                       "WinToolbox_Data\\backup\\registry\n")
        else:
            _detail = ("· 【已关闭备份】文件永久删除，不进回收站，删掉找不回来\n"
                       "· 【已关闭备份】注册表项直接删除，不导出 .reg\n")
        if not confirm(self, "确认删除（%s）" % ("可还原" if _bk else "不可还原"),
                       "即将处理 %d 个文件/目录 和 %d 个注册表项。\n\n"
                       "%s"
                       "· 系统目录（C:\\Users、C:\\ProgramData 等）会被直接拒绝\n\n"
                       "确认后逐条处理，随时可以中止。"
                       % (len(files), len(regs), _detail), danger=True):
            return
        self._queue = ([("file", p, int(p.get("bytes") or 0)) for p in files]
                       + [("reg", g, 0) for g in regs])
        self._bk = _bk            # ⚠️ _step 里要用；原来只在这个函数里当局部变量，
                                  # _step 里写 `backup=_bk` 直接 NameError ——
                                  # 进度条写着「正在处理 1/4」然后就卡死（异常被 QTimer 吞）。
        self._ok_n = self._fail_n = 0
        self._failed = []         # 失败项路径，结论页列出来让用户知道是哪几项
        self._backups = []
        self._busy = True
        # 切到进度页（处理时逐条显示日志）
        self.ed_q.setVisible(False)
        self.cmb_kind.setVisible(False)
        self.tbl.setVisible(False)
        self.prog.setVisible(True)
        self.lb_prog.setVisible(True)
        self.log.setVisible(True)
        self.prog.setRange(0, len(self._queue))
        self.prog.setValue(0)
        self.log.clear()
        self.btn_del.setEnabled(False)
        self.btn_backup.setEnabled(False)
        self.btn_close.setText("中止")
        self.lb_sel.setText("正在处理 0 / %d …" % len(self._queue))
        QTimer.singleShot(80, self._step)

    def _step(self):
        """逐条处理：每条单独调一次服务端，拿到真实结果写一行日志。"""
        if not self._busy or not self.isVisible():
            return                       # 已中止 / 窗口已关
        if not self._queue:
            return self._finish()
        kind, item = self._queue.pop(0)[:2]
        done = self.prog.value() + 1
        self.prog.setValue(done)
        if kind == "file":
            desc = str(item.get("path") or "")
        else:
            desc = "%s\\%s" % (item.get("hive"), item.get("path"))
        self.lb_prog.setText("正在处理 %d / %d：%s"
                             % (done, self.prog.maximum(), desc[:76]))
        QApplication.processEvents()     # 让进度先画出来
        # ⚠️ 放到后台线程删：14.6 GB 的目录移进回收站（SHFileOperation 是同步的）
        # 会阻塞主线程几十秒，界面直接假死（截图里「正在处理 1/4」后进度条不动就是它）。
        # 用 Task(QThread) 删，主线程继续响应「中止」按钮。
        _bk = bool(getattr(self, "_bk", True))
        Tasks.run(self,
                  lambda k=kind, it=item: S.residual_clean(
                      [it] if k == "file" else [],
                      [it] if k == "reg" else [], backup=_bk),
                  lambda r, k=kind, it=item: self._step_done(k, it, r),
                  on_fail=lambda m, k=kind, it=item: self._step_done(
                      k, it, {"ok": False, "msg": [m]}))

    def _step_done(self, kind, item, r):
        """单条删除完成（在工作线程完成后回到主线程回调）。"""
        if not self._busy:
            return                        # 已中止 / 窗口已关
        ok = bool(r.get("ok"))
        if ok and kind == "file":
            self._freed += int(item.get("bytes") or 0)
        self._ok_n += 1 if ok else 0
        self._fail_n += 0 if ok else 1
        if not ok:
            if item.get("hive"):
                self._failed.append("%s\\%s" % (item.get("hive"), item.get("path", "")))
            else:
                self._failed.append(item.get("path") or "")
        self._backups += list(r.get("backups") or [])
        msgs = list(r.get("msg") or [])[:3] or ["（无返回信息）"]
        for m in msgs:
            self._log(m, ok)
        done = self.prog.value()
        self.lb_sel.setText("正在处理 %d / %d …（成功 %d · 失败 %d）"
                            % (done, self.prog.maximum(), self._ok_n, self._fail_n))
        QTimer.singleShot(0, self._step)

    def _log(self, text, ok=True):
        it = QListWidgetItem(text)
        it.setForeground(QColor(T.get_color("OK" if ok else "ERR", self._dark)))
        self.log.addItem(it)
        self.log.scrollToBottom()

    def _finish(self):
        self._busy = False
        self.prog.setValue(self.prog.maximum())
        if self._backups:
            self._log("注册表已备份 %d 个 .reg → %s（双击 .reg 即可还原）"
                      % (len(self._backups), S.BK_REGISTRY), True)
        self._log("完成：%d 项成功，%d 项失败 / 被拒。"
                  % (self._ok_n, self._fail_n), self._fail_n == 0)
        self.lb_prog.setText("已全部处理完毕")
        self.lb_sel.setText("处理完成：成功 %d · 失败 %d" % (self._ok_n, self._fail_n))
        self.btn_close.setText("关闭")
        self.btn_backup.setEnabled(
            S.reg_backups_any())
        self._show_summary()
        if self.on_done:
            self.on_done()               # 让底下的列表先刷新

    def _show_summary(self):
        """删除结束后的结论页。

        原来只在**默认隐藏的日志区**里写一句「完成：N 项成功」，用户看到的是
        列表消失、什么都没说 —— 于是「不知道到底干不干净」。
        这里把结论摆到最显眼的位置：成功/失败各多少、释放了多少空间，
        并给出「再扫一次」让用户自己验证。
        """
        for _w in (self.prog, self.lb_prog, self.log):
            _w.setVisible(False)
        _ok, _fail = int(self._ok_n), int(self._fail_n)
        _total = _ok + _fail
        if _fail == 0:
            _txt = ("清理完成：共处理 %d 项，<b>全部成功</b>，释放约 %s。"
                    % (_total, fmt_bytes(self._freed)))
            _hint = ("这个程序已经没有留下可清理的东西了。"
                     "如果想再确认一遍，点「再扫一次」。")
        else:
            _txt = ("清理完成：共处理 %d 项，<b>成功 %d 项 / 失败 %d 项</b>，"
                    "释放约 %s。" % (_total, _ok, _fail, fmt_bytes(self._freed)))
            _fails = getattr(self, "_failed", []) or []
            if _fails:
                _list = "<br>".join("· %s" % p for p in _fails[:5])
                _more = ("<br>… 还有 %d 项" % (len(_fails) - 5)
                         if len(_fails) > 5 else "")
                _hint = ("失败的项通常是<b>文件正被程序占用</b>或权限不足 —— "
                         "关掉相关程序后点「再扫一次」重试。失败的是：<br>%s%s"
                         % (_list, _more))
            else:
                _hint = ("失败的项通常是<b>文件正被程序占用</b>或权限不足 —— "
                         "关掉相关程序后点「再扫一次」重试即可。")
        try:
            self.head.setText("<b>%s</b><br>%s" % (_txt, _hint))
        except Exception:                                    # noqa: BLE001
            pass
        self.lb_sel.setText("成功 %d · 失败 %d · 释放 %s"
                            % (_ok, _fail, fmt_bytes(self._freed)))
        if self._on_rescan is not None:
            self.btn_rescan.setVisible(True)
        self.btn_del.setVisible(False)

    def _do_rescan(self):
        """就地在同一个窗口再扫一次（不换窗口，避免"关掉再点一次"的来回）。"""
        if self._on_rescan is None:
            return
        self.accept()
        QTimer.singleShot(0, self._on_rescan)

    def _open_backup(self):
        """打开操作备份文件夹。
        """
        if not S.reg_backups_any():
            return info(self, "还没有备份 —— 删除注册表项之后才会生成。")
        d = S.BK_REGISTRY
        try:
            if not any(f.lower().endswith(".reg") for f in os.listdir(d)):
                d = S.BACKUP
        except OSError:
            d = S.BACKUP
        try:
            os.startfile(d)              # noqa: 打开资源管理器定位备份
        except OSError as e:
            warn(self, "打开备份文件夹失败：%s" % e)


def _esc(t):
    """HTML 转义：程序名里常有 < > & 之类，直接塞进富文本会破坏渲染。"""
    try:
        return (str(t).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))
    except Exception:                                        # noqa: BLE001
        return ""


def _fmt_date(raw):
    """安装日期 → YYYY/MM/DD（数据是 8 位数字）。"""
    if not raw:
        return "\u2014"
    try:
        d = S.norm_date(raw)
    except Exception:                                        # noqa: BLE001
        d = ""
    if len(d) == 8 and d.isdigit():
        return "%s/%s/%s" % (d[:4], d[4:6], d[6:8])
    return str(raw)


def _open_path(p):
    """在资源管理器中打开（文件就选中它，目录就进去）。"""
    try:
        p = str(p or "")
        if not p:
            return
        if os.path.isdir(p):
            os.startfile(p)
        elif os.path.exists(p):
            reveal_in_explorer(p)
        else:
            info(None, "这个路径现在不存在：\n%s" % p)
    except Exception as e:                                   # noqa: BLE001
        warn(None, "打开失败：%s" % e)


def _app_pixmap(it, size=72):
    """从 ARP 的 DisplayIcon 取程序图标（解析引号 / ,索引 写法）。

    DisplayIcon 形如 `"C:/App/a.exe",0` 或 `C:/App/a.ico` 或
    `C:/App/a.exe,-12` —— 直接丢给 QFileInfo 会找不到文件，必须先去引号和逗号索引。
    """
    try:
        from PySide6.QtWidgets import QFileIconProvider
        from PySide6.QtCore import QFileInfo
        raw = (it.get("icon") or "").strip()
        if not raw:
            return None
        path = raw.split('",')[0].strip().strip('"').strip()
        if "," in path:
            path = path.rsplit(",", 1)[0].strip().strip('"')
        if not path or not os.path.exists(path):
            return None
        ic = QFileIconProvider().icon(QFileInfo(path))
        if ic is None or ic.isNull():
            return None
        pm = ic.pixmap(size, size)
        return pm if (pm is not None and not pm.isNull()) else None
    except Exception:                                        # noqa: BLE001
        return None


class IgnoreListDialog(QDialog):
    """排除列表管理（#5）：查看 / 移除「忽略所选」记下的残留项。

    落盘就是 WinToolbox_Data\\state\\ignore.json（S.ignore_load / S.ignore_remove）；
    残留扫描会按 kind:key 过滤这些项，所以移除后下次扫描会重新检查。
    """

    KIND_LABEL = {"dir": "目录", "file": "文件", "reg": "注册表",
                  "cred": "凭据", "task": "任务"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("排除列表")
        self.resize(760, 480)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)
        tip = QLabel("扫描残留时会忽略下列项（来自「忽略所选」）；移除后下次扫描会重新检查。")
        tip.setObjectName("Muted")
        tip.setWordWrap(True)
        root.addWidget(tip)
        self.tbl = make_table(["类型", "内容"], multi=True)
        self.tbl.set_empty_text("排除列表是空的 —— 扫描时会列出全部残留项。")
        root.addWidget(self.tbl, 1)
        self.lb_n = QLabel("")
        self.lb_n.setObjectName("Muted")
        root.addWidget(self.lb_n)
        hb = QHBoxLayout()
        self.btn_rm = btn("移除所选", on_click=self._remove_selected)
        hb.addWidget(self.btn_rm)
        self.btn_clear = btn("清空全部", "Danger", on_click=self._clear_all)
        hb.addWidget(self.btn_clear)
        hb.addStretch(1)
        hb.addWidget(btn("关闭", on_click=self.accept))
        root.addLayout(hb)
        self._reload()

    def _reload(self):
        items = list(S.ignore_load() or [])
        rows = [[self.KIND_LABEL.get(str(it.get("kind") or ""), str(it.get("kind") or "")),
                 str(it.get("key") or "")] for it in items]
        fill_table(self.tbl, rows)
        self.lb_n.setText("共 %d 项" % len(items))
        self.btn_rm.setEnabled(bool(items))
        self.btn_clear.setEnabled(bool(items))

    def _remove_selected(self):
        items = list(S.ignore_load() or [])
        rows = sorted({i.row() for i in self.tbl.selectedIndexes()})
        if not rows:
            return info(self, "先选中要移除的项。")
        ok = 0
        for r in rows:
            if 0 <= r < len(items):
                if S.ignore_remove(items[r].get("kind") or "", items[r].get("key") or ""):
                    ok += 1
        if not ok:
            return warn(self, "移除失败（配置目录不可写？）")
        info(self, "已移除 %d 项，下次扫描会重新检查。" % ok)
        self._reload()

    def _clear_all(self):
        items = list(S.ignore_load() or [])
        if not items:
            return
        if not confirm(self, "清空排除列表",
                       "将移除全部 %d 项，下次扫描会重新检查它们。" % len(items), danger=True):
            return
        ok = 0
        for it in items:
            if S.ignore_remove(it.get("kind") or "", it.get("key") or ""):
                ok += 1
        info(self, "已清空排除列表（%d 项）。" % ok)
        self._reload()


class SoftwareDetailDialog(QDialog):
    """单个软件的详细信息（双击列表行 / 右键「查看详情」）。

    用户反馈「点击软件没有弹窗」—— 原来软件页压根没做详情，只有右键里零散几个
    动作。这里把 ARP 里能拿到的字段一次列全，并给几个直接可用的动作。
    """

    def __init__(self, parent, item, dark=False, on_uninstall=None,
                 on_scan=None):
        super().__init__(parent)
        it = item or {}
        self.setWindowTitle("软件详情 — %s" % (it.get("name") or "?"))
        self.resize(720, 520)
        self._it = it
        self._dark = dark

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        # ---- 标题区：大图标 + 名称 + 发布者 ----
        head_row = QHBoxLayout()
        head_row.setSpacing(14)
        _pm = _app_pixmap(it, 72)
        lb_ico = QLabel()
        lb_ico.setFixedSize(72, 72)
        lb_ico.setAlignment(Qt.AlignCenter)
        if _pm is not None:
            lb_ico.setPixmap(_pm)
        else:
            # 取不到图标时给个占位方块，别让左半边空着显得像没加载完
            lb_ico.setText("\U0001F4E6")          # 📦
            lb_ico.setStyleSheet("font-size:34px;")
        head_row.addWidget(lb_ico, 0, Qt.AlignTop)

        head_col = QVBoxLayout()
        head_col.setSpacing(3)
        head = QLabel("<b style='font-size:15px'>%s</b>" % _esc(it.get("name") or "?"))
        head.setWordWrap(True)
        head.setTextInteractionFlags(Qt.TextSelectableByMouse)
        head_col.addWidget(head)
        _sub = it.get("publisher") or ""
        if it.get("version"):
            _sub = ("%s  ·  v%s" % (_sub, it.get("version"))).strip(" ·")
        if _sub:
            lb_sub = QLabel(_sub)
            lb_sub.setObjectName("Muted")
            lb_sub.setWordWrap(True)
            head_col.addWidget(lb_sub)
        head_col.addStretch(1)
        head_row.addLayout(head_col, 1)
        root.addLayout(head_row)

        def _fmt_size(kb):
            try:
                n = int(kb or 0)
            except Exception:                                # noqa: BLE001
                n = 0
            return fmt_bytes(n * 1024) if n else "\u2014"

        _miss = bool(it.get("uninstaller_missing"))
        rows = [
            ("发布者", it.get("publisher") or "\u2014"),
            ("版本", it.get("version") or "\u2014"),
            ("大小", _fmt_size(it.get("size"))),
            ("安装日期", _fmt_date(it.get("date"))),
            ("架构", ((it.get("bit") or "") + " 位") if it.get("bit") else "\u2014"),
            ("注册表视图", ("64 位（HKLM\\SOFTWARE）" if it.get("bit") == "64"
                            else ("32 位（WOW6432Node）" if it.get("bit") == "32"
                                  else "\u2014"))),
            ("条目性质", ("Windows 更新补丁（KB），不能在此卸载"
                          if it.get("kb") else "普通安装程序")),
            ("类型", ("系统组件 / 商店应用" if it.get("kind") == "system"
                      else "自己安装的软件")),
            ("安装位置", it.get("location") or "\u2014"),
            ("卸载命令", it.get("uninstall") or it.get("quiet") or "\u2014"),
            ("静默卸载", it.get("quiet") or "\u2014"),
            ("修改/修复", it.get("modify") or "\u2014"),
            ("注册表键", it.get("key") or "\u2014"),
            ("官网", it.get("url") or "\u2014"),
        ]
        if _miss:
            rows.insert(5, ("状态", "⚠ 卸载程序文件已丢失（这个条目其实是残留）"))

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignTop)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(7)
        for k, v in rows:
            lb_k = QLabel(k)
            lb_k.setObjectName("Muted")
            lb_v = QLabel(str(v))
            lb_v.setWordWrap(True)
            lb_v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if k == "状态":
                lb_v.setStyleSheet("color:%s; font-weight:600;"
                                   % T.get_color("WARN", dark))
            form.addRow(lb_k, lb_v)
        root.addLayout(form)
        root.addStretch(1)

        # ---- 底部动作 ----
        bb = QHBoxLayout()
        if on_uninstall is not None:
            bb.addWidget(btn("卸载", "Danger",
                             on_click=lambda: (self.accept(), on_uninstall(it))))
        if on_scan is not None:
            bb.addWidget(btn("扫描它的残留",
                             on_click=lambda: (self.accept(), on_scan(it))))
        _loc = it.get("location") or ""
        if _loc:
            bb.addWidget(btn("打开安装目录",
                             on_click=lambda: _open_path(_loc)))
        bb.addStretch(1)
        bb.addWidget(btn("复制全部信息", on_click=self._copy_all))
        bb.addWidget(btn("关闭", on_click=self.reject))
        root.addLayout(bb)

    def _copy_all(self):
        d = self._it
        lines = ["程序名: %s" % (d.get("name") or ""),
                 "发布者: %s" % (d.get("publisher") or ""),
                 "版本: %s" % (d.get("version") or ""),
                 "大小(KB): %s" % (d.get("size") or ""),
                 "安装日期: %s" % (d.get("date") or ""),
                 "架构: %s" % (d.get("bit") or ""),
                 "安装位置: %s" % (d.get("location") or ""),
                 "卸载命令: %s" % (d.get("uninstall") or d.get("quiet") or ""),
                 "静默卸载: %s" % (d.get("quiet") or ""),
                 "修改/修复: %s" % (d.get("modify") or ""),
                 "注册表键: %s" % (d.get("key") or ""),
                 "官网: %s" % (d.get("url") or "")]
        QApplication.clipboard().setText(chr(10).join(lines))
        try:
            self.window().statusBar().showMessage("已复制软件信息到剪贴板", 2500)
        except Exception:                                    # noqa: BLE001
            pass


class BsodDialog(QDialog):
    """蓝屏记录分析（模态）：事件日志 1001 + 异常关机 41 + Minidump 文件。
    """

    def __init__(self, parent, data):
        super().__init__(parent)
        self.setWindowTitle("蓝屏记录分析")
        self.setModal(True)
        _sc = getattr(parent, "scale", 1.0) or 1.0
        d = data or {}
        ev = d.get("events") or []
        # 留着原始结果：导出报告要用（verdict / advice / 转储目录）
        self._data = d
        # 有记录才开大窗；0 条时小窗 + 说明 —— 与开机耗时弹窗同一口径，
        # 别用一个空表格撑满（用户会以为"该有东西却没有"）。
        self.resize(int(800 * _sc), int(540 * _sc) if ev else int(300 * _sc))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        lay.addWidget(notice("<b>%s</b>" % (d.get("verdict") or ""),
                             "warn" if ev else "info"))

        if ev:
            t = make_table(["时间", "停止码", "名称", "可能原因"])
            t.setSortingEnabled(False)
            t.setRowCount(0)
            for e in ev:
                i = t.rowCount()
                t.insertRow(i)
                for c, v in enumerate([e.get("ts") or "", e.get("code_s") or "",
                                       e.get("name") or "（未收录）",
                                       e.get("hint") or ""]):
                    it = QTableWidgetItem(str(v))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    t.setItem(i, c, it)
            lay.addWidget(t, 1)
        else:
            _ph = QLabel(
                "系统日志里没有蓝屏（BugCheck 1001）和异常关机（41）记录。\n\n"
                "这是好事：说明系统没崩过。如果确实蓝屏过却看不到记录，"
                "可能是系统日志被清理过，或「写入调试信息」被关掉了。")
            _ph.setWordWrap(True)
            _ph.setObjectName("Muted")
            lay.addWidget(_ph, 1)

        adv = d.get("advice") or []
        if adv:
            lb = QLabel("<br>".join("· %s" % a for a in adv))
            lb.setWordWrap(True)
            lb.setTextFormat(Qt.RichText)
            lay.addWidget(lb)

        foot = QHBoxLayout()
        _n = d.get("dump_count")
        foot.addWidget(QLabel("转储文件：%s（%s）" % (
            "读不到" if _n is None else "%d 个" % _n,
            d.get("dump_dir") or "")))
        foot.addStretch(1)
        _dd = d.get("dump_dir") or ""
        if _dd and os.path.isdir(_dd):
            foot.addWidget(btn("打开转储目录", "Primary",
                               on_click=lambda: S.open_dir(_dd)))
        foot.addWidget(btn("导出报告", on_click=self.export_report))
        foot.addWidget(btn("关闭", "Primary", on_click=self.accept))
        lay.addLayout(foot)

    @staticmethod
    def _top_events(events, n=5):
        """取「最常见」的停止码：按出现次数排前 n 个，每个码只留最近一次记录。
        """
        cnt = {}
        for e in (events or []):
            k = e.get("code_s") or ""
            cnt[k] = cnt.get(k, 0) + 1
        order = [k for k, _c in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))]
        keep = set(order[:max(1, int(n))])
        seen = set()
        out = []
        for e in (events or []):
            k = e.get("code_s") or ""
            if k in keep and k not in seen:
                seen.add(k)
                out.append(e)
        return out

    def export_report(self):
        """导出蓝屏记录分析成单文件 HTML（只读，不改系统任何设置）。
        """
        ev = list(self._data.get("events") or [])
        if not ev:
            return info(self, "没有可导出的蓝屏记录",
                        "这次分析没有读到蓝屏事件（事件日志里没有 1001 记录），没必要导出。\n\n"
                        "如果确认发生过蓝屏却读不到，请以管理员身份重新运行后再分析。")
        picked = ev
        if len(ev) > 5:
            box = QMessageBox(self)
            box.setWindowTitle("导出蓝屏报告")
            box.setIcon(QMessageBox.Question)
            box.setText("要导出哪些记录？")
            box.setInformativeText(
                "共 %d 条蓝屏记录。\n"
                "「只看最常见的前 5 条」= 按停止码出现次数取前 5 个，"
                "每个码保留最近一次。" % len(ev))
            b_all = box.addButton("导出全部 %d 条" % len(ev),
                                  QMessageBox.AcceptRole)
            b_top = box.addButton("只看最常见的前 5 条", QMessageBox.ActionRole)
            b_no = box.addButton("取消", QMessageBox.RejectRole)
            _center_dialog(box)
            box.exec()
            hit = box.clickedButton()
            box.deleteLater()
            if hit is None or hit is b_no:
                return
            if hit is b_top:
                picked = self._top_events(ev, 5)
            elif hit is not b_all:
                return
        # 默认目录：数据目录（用户数据都在那儿，好找），没有就退到桌面
        try:
            _dir = S.DATA_ROOT if os.path.isdir(getattr(S, "DATA_ROOT", "")) else ""
            if not _dir:
                _dir = os.path.join(os.path.expanduser("~"), "Desktop")
                if not os.path.isdir(_dir):
                    _dir = os.path.expanduser("~")
            _name = "蓝屏记录分析-%s.html" % time.strftime("%Y%m%d-%H%M")
            path, _f = QFileDialog.getSaveFileName(
                self, "导出蓝屏报告", os.path.join(_dir, _name),
                "HTML 报告 (*.html)")
        except Exception:
            return
        if not path:
            return
        try:
            _text = self._report_html(picked)
            with open(path, "w", encoding="utf-8") as f:
                f.write(_text)
        except OSError as e:
            return warn(self, "导出失败", "写入文件失败：\n%s" % e)
        if confirm(self, "报告已导出",
                   "已保存到：\n%s\n\n可以直接用浏览器打开，或按 Ctrl+P 打印成 PDF。\n\n"
                   "现在打开所在文件夹吗？" % path):
            S.open_dir(os.path.dirname(path))

    def _report_html(self, events):
        """蓝屏报告 HTML：浅色、单文件、内联样式，打印 / 存 PDF 都友好。
        """
        d = self._data or {}

        def esc(v):
            return html.escape(str(v if v not in (None, "") else "—"))

        rows = "".join(
            '<tr><td class="ts">%s</td><td class="code">%s</td>'
            "<td>%s</td><td>%s</td></tr>"
            % (esc(e.get("ts")), esc(e.get("code_s")),
               esc(e.get("name")), esc(e.get("hint")))
            for e in (events or []))
        if not rows:
            rows = '<tr><td colspan="4">本次没有读到蓝屏记录</td></tr>'
        adv = [a for a in (d.get("advice") or []) if a]
        adv_html = ("".join("<li>%s</li>" % esc(a) for a in adv)
                    if adv else "<li>本次没有额外建议</li>")
        _n = d.get("dump_count")
        # 读不到 ≠ 0：Minidump 目录默认要管理员权限，这里如实写「读不到」
        _dump_n = "读不到（需管理员）" if _n is None else "%d 个" % int(_n)
        _css = """
body{font-family:"Segoe UI","Microsoft YaHei",sans-serif;background:#F5F7FA;color:#111;
     margin:0;padding:28px;line-height:1.6}
.wrap{max-width:900px;margin:0 auto;background:#fff;border:1px solid #E3E8EF;
      border-radius:12px;padding:28px 30px}
h1{font-size:22px;margin:0 0 4px}
.mut{color:#6B7280;font-size:12px}
.card{border:1px solid #E3E8EF;border-radius:10px;padding:14px 16px;margin-top:18px}
.card h2{font-size:14px;margin:0 0 10px;color:#374151}
table{width:100%;border-collapse:collapse;font-size:13px}
thead th{text-align:left;color:#6B7280;font-weight:500;padding:6px 8px 6px 0;
         border-bottom:1px solid #E3E8EF}
td{padding:6px 8px 6px 0;border-bottom:1px dashed #EEF2F7;vertical-align:top}
tr:last-child td{border-bottom:none}
td.ts{white-space:nowrap;color:#374151;width:150px}
td.code{font-family:Consolas,monospace;white-space:nowrap;color:#B91C1C;width:110px}
td.mono{font-family:Consolas,monospace;word-break:break-all}
.vd{font-size:15px;font-weight:600;color:#1D4ED8}
li{margin:3px 0}
footer{color:#9CA3AF;font-size:11px;margin-top:22px;text-align:center}
"""
        return """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>蓝屏记录分析报告</title><style>%s</style></head><body><div class="wrap">
<h1>蓝屏记录分析报告</h1>
<div class="mut">生成时间 %s · 计算机 %s</div>
<div class="card"><h2>结论</h2><div class="vd">%s</div></div>
<div class="card"><h2>蓝屏记录（本报告含 %d 条）</h2>
<table><thead><tr><th>时间</th><th>停止码</th><th>名称</th><th>可能原因</th></tr>
</thead><tbody>%s</tbody></table></div>
<div class="card"><h2>建议</h2><ul>%s</ul></div>
<div class="card"><h2>转储文件</h2><table>
<tr><th style="width:120px">转储目录</th><td class="mono">%s</td></tr>
<tr><th>转储文件数</th><td>%s</td></tr></table></div>
<footer>本报告由 win系统工具箱 生成，全部为只读检测结果（系统事件日志 1001 / 41
与 Minidump 目录）；未修改系统任何设置。</footer>
</div></body></html>""" % (
            _css, time.strftime("%Y-%m-%d %H:%M"), esc(platform.node()),
            esc(d.get("verdict")), len(events or []), rows, adv_html,
            esc(d.get("dump_dir") or ""), esc(_dump_n))


class BootDialog(QDialog):
    """开机耗时分析（模态）：启动总耗时趋势 + 拖慢启动的程序。

    数据源是诊断性能日志的 100/101。⚠️ 精简系统/虚拟机可能整条日志都不存在
    （实测某 VMware 环境 `LOG_MISSING`）—— 那时说清"读不到"，绝不编数字。
    """

    def __init__(self, parent, data):
        super().__init__(parent)
        self.setWindowTitle("开机耗时分析")
        self.setModal(True)
        _sc = getattr(parent, "scale", 1.0) or 1.0
        d = data or {}
        boots = d.get("boots") or []
        slow = d.get("slow") or []
        # 有数据才开大窗；没数据时小窗 + 一段说明 —— 用巨大空表格撑满弹窗
        # 既不美观也误导（用户会以为"表格是空的但应该有东西"）。
        self.resize(int(820 * _sc),
                    int(560 * _sc) if (boots or slow) else int(300 * _sc))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(notice("<b>%s</b>" % (d.get("verdict") or ""),
                             "info" if boots else "warn"))

        if boots:
            lay.addWidget(QLabel("每次启动耗时（最近在前）"))
            t1 = make_table(["时间", "总耗时", "主体耗时", "登录后耗时"])
            t1.setSortingEnabled(False)
            t1.setRowCount(0)
            for x in boots:

                def _s(v):
                    return "—" if v is None else "%.1f 秒" % (v / 1000.0)
                i = t1.rowCount()
                t1.insertRow(i)
                for c, v in enumerate([x.get("ts") or "", _s(x.get("boot_ms")),
                                       _s(x.get("main_ms")), _s(x.get("post_ms"))]):
                    it = QTableWidgetItem(str(v))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    t1.setItem(i, c, it)
            lay.addWidget(t1, 1)
        else:
            _ph = QLabel(
                "这条日志里没有记录。\n\n"
                "它由系统的「启动性能诊断」写入：精简版系统、部分优化工具、"
                "虚拟机环境里可能整条日志都不存在。\n"
                "读不到不代表开机快，也不代表有问题 —— 只是这台机器没有这份数据。")
            _ph.setWordWrap(True)
            _ph.setObjectName("Muted")
            lay.addWidget(_ph, 1)

        if slow:
            lay.addWidget(QLabel("拖慢启动的程序（同一程序取最慢一次）"))
            t2 = make_table(["程序", "耗时", "路径"])
            t2.setSortingEnabled(False)
            t2.setRowCount(0)
            for x in slow:
                i = t2.rowCount()
                t2.insertRow(i)
                for c, v in enumerate([x.get("name") or "",
                                       "%.1f 秒" % ((x.get("ms") or 0) / 1000.0),
                                       x.get("path") or ""]):
                    it = QTableWidgetItem(str(v))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    it.setToolTip(str(v))
                    t2.setItem(i, c, it)
            lay.addWidget(t2, 1)

        adv = d.get("advice") or []
        if adv:
            lb = QLabel("<br>".join("· %s" % a for a in adv))
            lb.setWordWrap(True)
            lb.setTextFormat(Qt.RichText)
            lay.addWidget(lb)

        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(btn("关闭", "Primary", on_click=self.accept))
        lay.addLayout(foot)


class EventLogDialog(QDialog):
    """事件日志浏览器（只读）：选日志 + 级别 + 关键词，看原始记录。
    """

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("事件日志")
        self.setModal(True)
        _sc = getattr(parent, "scale", 1.0) or 1.0
        self.resize(int(960 * _sc), int(620 * _sc))
        self._scale = _sc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        self.cb_log = QComboBox()
        for key, nm in S.EVENT_LOGS:
            self.cb_log.addItem(nm, key)
        bar.addWidget(self.cb_log)
        self.cb_lvl = QComboBox()
        for v, nm in S.EVENT_LEVELS:
            self.cb_lvl.addItem(nm, v)
        bar.addWidget(self.cb_lvl)
        self.cb_n = QComboBox()
        for v in (100, 200, 500, 1000):
            self.cb_n.addItem("%d 条" % v, v)
        self.cb_n.setCurrentIndex(1)
        bar.addWidget(self.cb_n)
        self.le_kw = QLineEdit()
        self.le_kw.setPlaceholderText("关键词（在消息/来源/事件 ID 里找）")
        self.le_kw.returnPressed.connect(self.query)
        bar.addWidget(self.le_kw, 1)
        bar.addWidget(btn("查询", "Primary", on_click=self.query))
        lay.addLayout(bar)

        self.lb = QLabel("选一条日志后点「查询」。日志全部只读，不会修改任何东西。")
        self.lb.setObjectName("Muted")
        self.lb.setWordWrap(True)
        lay.addWidget(self.lb)

        self.t = make_table(["时间", "级别", "来源", "ID", "消息"])
        self.t.setColumnWidth(0, 120)
        self.t.setColumnWidth(1, 90)
        self.t.setColumnWidth(2, 190)
        self.t.setColumnWidth(3, 70)
        lay.addWidget(self.t, 1)
        # 双击复制整行消息（排查问题时要贴给别人看）
        self.t.cellDoubleClicked.connect(self._copy_row)

        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(btn("关闭", "Primary", on_click=self.accept))
        lay.addLayout(foot)
        self.query()

    def query(self):
        lod = self.cb_log.currentData() or "System"
        lvl = self.cb_lvl.currentData() or 0
        lim = self.cb_n.currentData() or 200
        kw = self.le_kw.text().strip()
        self.lb.setText("正在读取…")

        def done(r):
            r = r or {}
            rows = r.get("rows") or []
            self.t.setSortingEnabled(False)
            self.t.setRowCount(0)
            for x in rows:
                i = self.t.rowCount()
                self.t.insertRow(i)
                for c, v in enumerate([x.get("ts") or "", x.get("level") or "",
                                       x.get("source") or "", x.get("id") or "",
                                       x.get("msg") or ""]):
                    it = QTableWidgetItem(str(v))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    it.setToolTip(str(v))
                    self.t.setItem(i, c, it)
            _nm = self.cb_log.currentText()
            if r.get("error"):
                self.lb.setText("%s —— %s" % (_nm, r["error"]))
            else:
                self.lb.setText("%s：%d 条（最多 %s 条，双击某行可复制消息）"
                                % (_nm, len(rows), lim))

        def fail(m):
            self.lb.setText("读取失败：%s" % (m or "未知错误"))

        Tasks.run(self, lambda: S.event_query(lod, lvl, lim, kw), done, on_fail=fail)

    def _copy_row(self, row, _col):
        """双击把「时间 级别 来源 ID 消息」拼成一行复制到剪贴板。"""
        it = self.t.item(row, 0)
        if it is None:
            return
        parts = []
        for c in range(self.t.columnCount()):
            _i = self.t.item(row, c)
            if _i is not None and _i.text():
                parts.append(_i.text())
        try:
            QApplication.clipboard().setText(" | ".join(parts))
        except Exception:
            return
        self.lb.setText("已复制这一行到剪贴板。")


