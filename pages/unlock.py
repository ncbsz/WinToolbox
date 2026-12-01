# -*- coding: utf-8 -*-
"""文件解锁器：用 Restart Manager 查出占用文件的进程，可选结束（二次确认）。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel,
                               QLineEdit, QTableWidgetItem, QFileDialog)

import server as S
import theme as T
from ui_base import (Page, Tasks, warn, info, confirm)
from ui_kit import (btn, card, notice, pill, make_table)


class UnlockPage(Page):
    title = "文件解锁"

    # 系统关键进程（按文件名小写）。与 server._RM_CRITICAL 同口径；RM 返回
    # ApplicationType==RmCritical(6) 的也会按关键处理（见 _is_critical）。
    CRITICAL = frozenset({
        "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe",
        "lsass.exe", "lsaiso.exe", "lsm.exe", "svchost.exe", "dwm.exe",
    })

    def __init__(self, win):
        super().__init__(win)
        self.found = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        root.addWidget(notice(
            "本页用 Windows <b>Restart Manager</b> 查出是谁占用了某个文件 / 目录，"
            "以便你有依据地处理。<b>查询是纯只读操作</b>，绝不结束任何进程；"
            "只有你在结果里勾选、并再次确认后，才会结束对应进程。", "info"))

        # ---- 卡片 1：指定文件 ----
        f1, v1 = card("指定文件")
        bar = QHBoxLayout(); bar.setSpacing(8)
        self.ed_path = QLineEdit()
        self.ed_path.setPlaceholderText("输入或选择文件 / 目录路径")
        self.ed_path.setClearButtonEnabled(True)
        bar.addWidget(self.ed_path, 1)
        bar.addWidget(btn("浏览文件…", on_click=self.browse_file))
        bar.addWidget(btn("浏览文件夹…", on_click=self.browse_dir))
        bar.addWidget(btn("查询占用", "Primary", on_click=self.query))
        v1.addLayout(bar)
        self.lb_status = QLabel("输入路径后点「查询占用」")
        self.lb_status.setObjectName("Muted")
        self.lb_status.setWordWrap(True)
        v1.addWidget(self.lb_status)
        root.addWidget(f1)

        # ---- 卡片 2：占用该文件的进程 ----
        f2, v2 = card("占用该文件的进程")
        b2 = QHBoxLayout(); b2.setSpacing(8)
        self.btn_kill = btn("结束所选进程", "Danger", on_click=self.kill_selected)
        self.btn_kill.setEnabled(False)
        b2.addWidget(self.btn_kill)
        b2.addStretch(1)
        self.n_pill = pill("—", "")
        b2.addWidget(self.n_pill)
        v2.addLayout(b2)
        self.table = make_table(["", "PID", "进程名", "进程路径"], sortable=False)
        self.table.setColumnWidth(0, 34)
        self.table.itemChanged.connect(self._on_check)
        v2.addWidget(self.table, 1)
        root.addWidget(f2, 1)

    # ---------- 浏览 ----------
    def browse_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择要查询的文件", "",
                                              "所有文件 (*)")
        if path:
            self.ed_path.setText(path)

    def browse_dir(self):
        path = QFileDialog.getExistingDirectory(self, "选择要查询的文件夹", "")
        if path:
            self.ed_path.setText(path)

    # ---------- 查询 ----------
    def refresh(self):
        self.found = []
        self.table.setRowCount(0)
        self.btn_kill.setEnabled(False)
        self.n_pill.setText("未查询")
        self.n_pill.setObjectName("Pill")
        self.n_pill.style().unpolish(self.n_pill)
        self.n_pill.style().polish(self.n_pill)
        self.lb_status.setText("输入路径后点「查询占用」")
        self.lb_status.setStyleSheet("")

    def query(self):
        path = (self.ed_path.text() or "").strip().strip('"')
        if not path:
            return info(self, "请先输入或选择要查询的文件 / 目录路径。")
        self.win.busy("正在查询占用进程…")
        self.lb_status.setText("正在查询…")
        self.lb_status.setStyleSheet("")
        # 用 S.file_lockers（页面 import 的是 server 模块名，打桩一处生效）
        Tasks.run(self, lambda: S.file_lockers(path), self._got_lockers,
                  on_fail=lambda m: (self.win.idle(), self._query_fail(m))[1])

    def _query_fail(self, m):
        self.found = []
        self.table.setRowCount(0)
        self.btn_kill.setEnabled(False)
        self.lb_status.setText("查询失败：%s" % m)
        self.lb_status.setStyleSheet("color: %s;" % T.get_color("WARN", self.win.dark))

    def _got_lockers(self, found):
        self.win.idle()
        self.found = found or []
        self._paint_table()
        if not self.found:
            self.lb_status.setText("未发现占用该文件的进程")
            self.n_pill.setText("0 个进程")
            self.n_pill.setObjectName("PillOk")
        else:
            n_crit = sum(1 for r in self.found if self._is_critical(r))
            self.lb_status.setText("发现 %d 个占用进程（%d 个系统关键进程已禁勾）"
                                   % (len(self.found), n_crit))
            self.n_pill.setText("%d 个进程" % len(self.found))
            self.n_pill.setObjectName("Pill")
        self.n_pill.style().unpolish(self.n_pill)
        self.n_pill.style().polish(self.n_pill)

    # ---------- 表格 ----------
    def _is_critical(self, r):
        if r is None:
            return False
        if r.get("critical"):
            return True
        return (r.get("name") or "").lower() in self.CRITICAL

    def _paint_table(self):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for x in self.found:
            i = self.table.rowCount()
            self.table.insertRow(i)
            crit = self._is_critical(x)
            cb = QTableWidgetItem()
            if crit:
                # 系统关键进程：移除可勾选，只读展示
                cb.setFlags(Qt.ItemIsEnabled)
            else:
                cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                cb.setCheckState(Qt.Unchecked)      # 默认全部不勾选
            cb.setData(Qt.UserRole, x.get("pid"))
            self.table.setItem(i, 0, cb)
            name = x.get("name") or "未知进程"
            if crit:
                name += "（系统关键进程，不建议结束）"
            for c, val in enumerate((str(x.get("pid")), name,
                                     x.get("path") or "—"), start=1):
                it = QTableWidgetItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setToolTip(str(val))
                self.table.setItem(i, c, it)
            self.table.setRowHeight(i, 32)
        self.table.blockSignals(False)
        self._sync_kill()

    def _on_check(self, *_a):
        self._sync_kill()

    def _sync_kill(self):
        n = 0
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable) \
                    and it.checkState() == Qt.Checked:
                n += 1
        self.btn_kill.setEnabled(n > 0 and self.win.admin_mode)

    # ---------- 结束所选进程 ----------
    def kill_selected(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        sel = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it is not None and (it.flags() & Qt.ItemIsUserCheckable) \
                    and it.checkState() == Qt.Checked:
                pid = it.data(Qt.UserRole)
                nm_it = self.table.item(r, 2)
                nm = nm_it.text() if nm_it is not None else ""
                if pid:
                    sel.append((pid, nm))
        if not sel:
            return info(self, "没有勾选任何进程。")

        names = ["%s（PID %s）" % (nm, pid) for pid, nm in sel]
        text = ("【危险操作】即将结束以下 %d 个进程：\n\n%s\n\n"
                "这些程序会立即退出，未保存的数据将丢失。"
                "系统关键进程已禁止勾选，不会被误杀。"
                % (len(sel), "\n".join(names)))
        if not confirm(self, "结束所选进程", text, danger=True):
            return

        pids = [pid for pid, _nm in sel]
        self.win.busy("正在结束所选进程…")
        Tasks.run(self, lambda: S.kill_processes(pids), self._killed,
                  on_fail=lambda m: (self.win.idle(), warn(self, "结束失败", m))[1])

    def _killed(self, res):
        self.win.idle()
        res = res or {"ok": [], "fail": []}
        ok = res.get("ok") or []
        fail = res.get("fail") or []
        protected = res.get("protected") or []
        lines = ["已结束 %d 个进程" % len(ok)]
        if protected:
            lines.append("%d 个系统关键进程已跳过保护：%s"
                         % (len(protected), "、".join(protected)))
        if fail:
            lines.append("%d 个失败：%s" % (
                len(fail),
                "\n".join("PID %s：%s" % (pid, why) for pid, why in fail)))
            warn(self, "部分进程未能结束", "\n".join(lines))
        else:
            info(self, "\n".join(lines))
        self.query()          # 自动重新查询，刷新占用列表
