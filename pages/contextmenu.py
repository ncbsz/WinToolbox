# -*- coding: utf-8 -*-
"""右键菜单管理页面。
"""

import os
import threading
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QGridLayout,
                               QLabel, QLineEdit, QFileDialog,
                               QComboBox, QCheckBox, QTableWidgetItem,
                               QFrame, QInputDialog, QTabWidget, QWidget,
                               QDialog, QDoubleSpinBox)
from ui_base import (Page, Tasks, warn, info, confirm,
                     attach_reveal, reveal_in_explorer,
                     health_weights_get, health_weights_save, _center_dialog)
from ui_kit import (btn, card, notice, pill, make_table, fmt_bytes, SortItem,
                    select_all_button)
import server as S
import theme as T

_TYPE_LABELS = {"shell": "右键菜单", "shellex": "扩展",
                "sendto": "发送到", "openwith": "打开方式"}


class ContextMenuPage(Page):
    title = "右键菜单"

    def __init__(self, win):
        super().__init__(win)
        self._items = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        r1 = QHBoxLayout()
        r1.setSpacing(8)
        r1.addWidget(QLabel("类别"))
        self.cb_cat = QComboBox()
        self.cb_cat.addItem("全部", "")
        self.cb_cat.addItem("右键菜单（动词）", "shell")
        self.cb_cat.addItem("扩展（Handlers）", "shellex")
        self.cb_cat.addItem("发送到", "sendto")
        self.cb_cat.addItem("打开方式", "openwith")
        self.cb_cat.currentIndexChanged.connect(lambda *_: self._fill())
        r1.addWidget(self.cb_cat)
        self.cb_sys = QCheckBox("显示系统自带项")
        self.cb_sys.toggled.connect(lambda *_: self.reload())
        r1.addWidget(self.cb_sys)
        r1.addStretch(1)
        self.pill = pill("未扫描", self.win)
        r1.addWidget(self.pill)
        r1.addWidget(btn("刷新", on_click=self.reload))
        root.addLayout(r1)
        # 备份 / 自定义添加放第二排：800 宽下挤在第一排会横向溢出
        r1b = QHBoxLayout()
        r1b.setSpacing(8)
        r1b.addStretch(1)
        r1b.addWidget(btn("全部备份", on_click=self.backup_all))
        r1b.addWidget(btn("备份记录", on_click=self.show_backups))
        r1b.addWidget(btn("自定义添加…", on_click=self.custom_add))
        root.addLayout(r1b)

        self.tb = make_table(["", "名称", "作用域", "类型", "状态", "详情"], multi=True)
        self.tb.itemChanged.connect(self._sync_sel)
        self.tb.setColumnWidth(0, 34)
        self.tb.setColumnWidth(1, 200)
        self.tb.setColumnWidth(2, 100)
        self.tb.setColumnWidth(3, 90)
        self.tb.setColumnWidth(4, 80)
        self.tb.setColumnWidth(5, 260)
        root.addWidget(self.tb, 1)

        h1 = QHBoxLayout()
        self.lb_sel = QLabel("未选择任何项")
        self.lb_sel.setObjectName("Muted")
        h1.addWidget(self.lb_sel)
        h1.addStretch(1)
        h1.addWidget(select_all_button(self.tb, on_changed=self._sync_sel))
        h1.addWidget(btn("禁用所选", "Danger", on_click=lambda: self._toggle(True)))
        h1.addWidget(btn("启用所选", on_click=lambda: self._toggle(False)))
        h1.addWidget(btn("删除所选", on_click=self._delete))
        root.addLayout(h1)
        root.addWidget(notice(
            "禁用走键改名或影子区搬移，均可还原；删除前先导出 .reg 备份。"
            "系统自带项操作前二次确认。", "info"))

    # ---------- 生命周期 ----------
    def refresh(self):
        show = self.cb_sys.isChecked()
        Tasks.run(self, lambda: S.context_menu_all(show_system=show), self._got,
                  on_fail=lambda m: self.load_fail(self.pill, "右键菜单", m))

    def _got(self, r):
        r = r or {}
        self._items = []
        for cat in ("shell", "shellex", "sendto", "openwith"):
            for it in (r.get(cat) or []):
                d = dict(it)
                d["_type"] = cat
                d["_idx"] = len(self._items)
                self._items.append(d)
        self._fill()

    # ---------- 渲染 ----------
    def _scope_of(self, d):
        if d.get("_type") == "openwith":
            return d.get("ext") or ""
        if d.get("_type") == "sendto":
            return d.get("scope") or ""
        return d.get("scope_label") or d.get("scope") or ""

    def _detail_of(self, d):
        t = d.get("_type")
        if t == "shell":
            return d.get("command") or ""
        if t == "shellex":
            return d.get("clsid") or ""
        return d.get("path") or ""

    def _fill(self):
        cat = self.cb_cat.currentData()
        rows = [d for d in self._items if not cat or d.get("_type") == cat]
        self.tb.setSortingEnabled(False)
        self.tb.setRowCount(0)
        for d in rows:
            i = self.tb.rowCount()
            self.tb.insertRow(i)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Unchecked)
            chk.setData(Qt.UserRole, d.get("_idx"))
            self.tb.setItem(i, 0, chk)
            vals = [d.get("display") or d.get("name") or "",
                    self._scope_of(d), _TYPE_LABELS.get(d.get("_type"), d.get("_type")),
                    ("已禁用" if d.get("disabled") else ("系统" if d.get("system") else "已启用")),
                    self._detail_of(d)]
            for c, v in enumerate(vals, start=1):
                it = SortItem("" if v is None else str(v))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip("" if v is None else str(v))
                self.tb.setItem(i, c, it)
            self.tb.setRowHeight(i, 28)
        self._sync_sel()
        self.pill.setText("%d 项" % len(rows))

    def _sync_sel(self, *_a):
        n = len(self._sel())
        self.lb_sel.setText("已选 %d 项" % n if n else "未选择任何项")

    def _sel(self):
        out = []
        for r in range(self.tb.rowCount()):
            it = self.tb.item(r, 0)
            if it is not None and it.checkState() == Qt.Checked:
                try:
                    out.append(self._items[int(it.data(Qt.UserRole))])
                except (ValueError, IndexError, TypeError):
                    pass
        return out

    # ---------- 动作 ----------
    def _toggle(self, disable):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        items = self._sel()
        if not items:
            return info(self, "请先勾选要操作的项。")
        kinds = {d.get("_type") for d in items}
        if kinds - {"shell", "shellex", "sendto"}:
            return info(self, "「打开方式」类只支持删除，不支持禁用/启用。")
        if any(d.get("system") for d in items if d.get("_type") in ("shell", "shellex")):
            if not confirm(self, "包含系统自带项",
                           "所选里包含系统自带项，改动它可能影响系统功能。确认继续？",
                           danger=True):
                return
        verb = "禁用" if disable else "启用"
        if not confirm(self, verb + "所选右键项",
                       "将%s %d 项。确认执行？（可在此页还原）" % (verb, len(items)),
                       danger=True):
            return
        self.win.busy("正在%s…" % verb)

        def work():
            notes, ok_all = [], True
            shell = [d for d in items if d.get("_type") == "shell"]
            shellex = [d for d in items if d.get("_type") == "shellex"]
            sendto = [d for d in items if d.get("_type") == "sendto"]
            if shell:
                for r in S.context_shell_toggle(shell, disable):
                    ok_all = ok_all and r.get("ok")
                    notes.append("%s：%s" % (r.get("name"), r.get("note")))
            if shellex:
                if disable:
                    for r in S.context_menu_disable(shellex):
                        ok_all = ok_all and r.get("ok")
                        notes.append("%s：%s" % (r.get("path"), r.get("note")))
                else:
                    names = ["%s|%s" % (d.get("scope"), d.get("name")) for d in shellex]
                    for r in S.context_menu_enable(names):
                        ok_all = ok_all and r.get("ok")
                        notes.append("%s：%s" % (r.get("key"), r.get("note")))
            if sendto:
                for r in S.context_sendto_toggle(sendto, disable):
                    ok_all = ok_all and r.get("ok")
                    notes.append("%s：%s" % (r.get("name"), r.get("note")))
            # 撤销中心（1.6 / R05）：**只有"禁用"需要记**（启用本身就是还原动作）。
            # 还原走既有 `context_menu_enable(names)`（影子区搬回 HKCR）。
            if disable and shellex and ok_all:
                try:
                    names = ["%s|%s" % (d.get("scope"), d.get("name"))
                             for d in shellex]
                    S.history_record(
                        "contextmenu", "右键菜单 · 禁用 %d 项" % len(names),
                        "右键菜单", "、".join(d.get("name") or "" for d in shellex[:3]),
                        [{"label": "右键菜单扩展 %d 项" % len(names),
                          "undo": {"type": "contextmenu", "names": names}}],
                        ok=len(names), failed=0)
                except Exception:
                    pass    # 刻意静默：记账失败不能拦住禁用
            return {"ok": ok_all, "msg": "\n".join(notes) or "无操作"}

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _delete(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        items = self._sel()
        if not items:
            return info(self, "请先勾选要删除的项。")
        kinds = {d.get("_type") for d in items}
        if kinds - {"shell", "openwith"}:
            return info(self, "仅支持删除「右键菜单（动词）」和「打开方式」条目；"
                              "扩展 / 发送到请用禁用（可还原）。")
        if any(d.get("system") for d in items if d.get("_type") == "shell"):
            if not confirm(self, "包含系统自带项",
                           "所选里包含系统自带 shell 动词，删除会影响系统功能。确认继续？",
                           danger=True):
                return
        shown = "、".join((d.get("display") or d.get("name") or "?")
                          for d in items[:8])
        more = "" if len(items) <= 8 else " 等"
        if not confirm(self, "删除所选右键项",
                       "将删除 %d 项%s：%s\n\n"
                       "删除前会先导出 .reg 备份，可从「备份记录」还原。确认执行？"
                       % (len(items), more, shown), danger=True):
            return
        self.win.busy("正在删除…")

        def work():
            notes, ok_all = [], True
            shell = [d for d in items if d.get("_type") == "shell"]
            openwith = [d for d in items if d.get("_type") == "openwith"]
            if shell:
                for r in S.context_shell_delete(shell):
                    ok_all = ok_all and r.get("ok")
                    notes.append("%s：%s" % (r.get("name"), r.get("note")))
            if openwith:
                for r in S.context_openwith_delete(openwith):
                    ok_all = ok_all and r.get("ok")
                    notes.append("%s：%s" % (r.get("name"), r.get("note")))
            return {"ok": ok_all, "msg": "\n".join(notes) or "无操作"}

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def backup_all(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        self.win.busy("正在导出右键菜单备份…")
        Tasks.run(self, S.context_menu_backup_all,
                  lambda r: (self.win.idle(), self._done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def show_backups(self):
        lst = S.reg_backups_list(40)
        if not lst:
            return info(self, "暂无备份记录")
        lines = "\n".join("%s  %s  %s" % (x["mtime"], x["kind"], x["name"])
                          for x in lst)
        info(self, "备份记录（%d 条）" % len(lst), lines)

    def _done(self, r):
        r = r or {}
        info(self, "完成" if r.get("ok") else "未完成", r.get("msg") or "")
        self.reload()

    def custom_add(self):
        """自定义右键项（仅 HKCU）：勾选安装 / 取消勾选移除。"""
        items = S.context_custom_list()
        dlg = QDialog(self)
        dlg.setWindowTitle("自定义右键项")
        dlg.resize(520, 330)
        lay = QVBoxLayout(dlg)
        lay.addWidget(notice(
            "只加到当前用户（HKCU），不需要管理员；取消勾选即移除。", "info"))
        cbs = []
        for it in items:
            cb = QCheckBox(it.get("name") or "")
            cb.setChecked(bool(it.get("installed")))
            lay.addWidget(cb)
            d = QLabel("  " + (it.get("desc") or ""))
            d.setObjectName("Muted")
            d.setWordWrap(True)
            lay.addWidget(d)
            cbs.append((it, cb))
        lay.addStretch(1)
        hb = QHBoxLayout(); hb.addStretch(1)
        b_ok = btn("应用", "Primary")
        b_cancel = btn("取消")
        hb.addWidget(b_ok)
        hb.addWidget(b_cancel)
        lay.addLayout(hb)
        b_ok.clicked.connect(dlg.accept)
        b_cancel.clicked.connect(dlg.reject)
        _center_dialog(dlg)
        if dlg.exec() != QDialog.Accepted:
            return

        todo = []
        for it, cb in cbs:
            want = bool(cb.isChecked())
            if want == bool(it.get("installed")):
                continue
            todo.append((it, want))
        if not todo:
            return info(self, "没有变化")
        if not confirm(self, "修改自定义右键项",
                       "\n".join(("添加：%s" if w else "移除：%s") % it.get("name")
                                 for it, w in todo),
                       danger=True):
            return
        self.win.busy("正在修改右键项…")

        def work():
            notes, ok_all = [], True
            for it, w in todo:
                r = (S.context_custom_install(it["key"]) if w
                     else S.context_custom_uninstall(it["key"]))
                ok_all = ok_all and bool(r.get("ok"))
                notes.append("%s：%s" % (it.get("name"), r.get("note")))
            return {"ok": ok_all, "msg": "\n".join(notes)}

        Tasks.run(self, work, lambda r: (self.win.idle(), self._done(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])
