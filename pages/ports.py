# -*- coding: utf-8 -*-
"""端口与连接页（从 app.py 拆出）。

本页是只读快照：列出所有 TCP / UDP 监听端口与活动连接，标注占用进程（PID + 名称）。
典型用途：装完开发工具后 8080 / 3306 / 5432 起不来 —— 在这里搜端口号就能看到是谁占着。
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLineEdit, QCheckBox,
                               QTableWidgetItem, QApplication)

import server as S
from ui_base import (Page, Tasks, warn, info, confirm, attach_row_menu,
                     reveal_in_explorer)
from ui_kit import btn, notice, pill, make_table
from ui_widgets import page_active


class PortsPage(Page):
    """端口与连接：本机监听端口 + 活动连接，一眼看出谁占了哪个端口。"""

    title = "端口与连接"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        self.rows = []

        root.addWidget(notice(
            "本页是<b>只读快照</b>：列出所有 TCP / UDP 监听端口与活动连接，"
            "并标注占用它的进程（PID + 进程名）。\n"
            "典型用途：装完开发工具后 8080 / 3306 / 5432 起不来 —— "
            "在这里搜端口号就能看到是谁占着。<b>系统关键进程（System / svchost 等）拒绝结束</b>，"
            "其余进程结束前会二次确认。", "info"))

        bar = QHBoxLayout(); bar.setSpacing(8)
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("搜索端口 / 进程名 / 地址（如 8080、chrome、127.0.0.1）")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(lambda *_: self.paint())
        bar.addWidget(self.ed_search, 1)
        self.cb_listen = QCheckBox("只看监听")
        self.cb_listen.setChecked(True)
        self.cb_listen.setToolTip("只看处于 Listen 状态的端口（排障最常用）；取消勾选可看全部活动连接")
        self.cb_listen.stateChanged.connect(lambda *_: self.reload())
        bar.addWidget(self.cb_listen)
        bar.addWidget(btn("刷新", on_click=self.reload))
        self.n_pill = pill("—", "")
        bar.addWidget(self.n_pill)
        root.addLayout(bar)

        self.t = make_table(["协议", "本地地址", "端口", "远端", "状态", "PID", "进程"],
                            sortable=True, multi=False)
        attach_row_menu(self.t, self._row_menu, standalone=True)
        root.addWidget(self.t, 1)
        QTimer.singleShot(80, self.reload)

    def reload(self):
        if not page_active(self):
            return
        self.n_pill.setText("读取中…")
        self.win.busy("正在读取端口与连接…")
        _only = self.cb_listen.isChecked()
        Tasks.run(self, lambda: S.net_ports(only_listen=_only), self._got,
                  on_fail=lambda m: (self.win.idle(), self.load_fail(m))[1])

    def _got(self, rows):
        self.win.idle()
        self.rows = rows or []
        self.n_pill.setText("%d 条" % len(self.rows))
        self.paint()

    def paint(self):
        q = (self.ed_search.text() or "").strip().lower()
        rows = self.rows
        if q:
            rows = [r for r in rows
                    if q in str(r["port"]) or q in (r["proc"] or "").lower()
                    or q in (r["local"] or "") or q in (r["remote"] or "")
                    or q in str(r["pid"])]
        self.t.setSortingEnabled(False)
        self.t.setRowCount(0)
        for r in rows:
            i = self.t.rowCount()
            self.t.insertRow(i)
            _remote = ("%s:%d" % (r["remote"], r["rport"])) if r["remote"] else "—"
            for c, v in enumerate((r["proto"], r["local"] or "—", str(r["port"]),
                                   _remote, r["state"], str(r["pid"]),
                                   r["proc"] or "—")):
                it = QTableWidgetItem(v)
                if c in (2, 5):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c == 6 and r.get("path"):
                    it.setToolTip(r["path"])     # 重名进程靠路径区分（如多个 python.exe）
                it.setData(Qt.UserRole, i)      # 回指 self._viewed 下标
                self.t.setItem(i, c, it)
        self._viewed = rows
        self.t.setSortingEnabled(True)

    def _row_of(self, table, row):
        it = table.item(row, 0)
        if it is None:
            return None
        try:
            ix = int(it.data(Qt.UserRole))
        except (TypeError, ValueError):
            return None
        vs = getattr(self, "_viewed", None) or []
        return vs[ix] if 0 <= ix < len(vs) else None

    def _row_menu(self, menu, table, row):
        r = self._row_of(table, row)
        if r is None:
            return
        a_copy = menu.addAction("复制这一行")
        a_copy.triggered.connect(lambda: QApplication.clipboard().setText(
            "%s %s:%d → %s 状态=%s PID=%d 进程=%s" % (
                r["proto"], r["local"], r["port"],
                ("%s:%d" % (r["remote"], r["rport"])) if r["remote"] else "—",
                r["state"], r["pid"], r["proc"] or "?")))
        menu.addSeparator()
        if r.get("path"):
            a_path = menu.addAction("复制进程路径")
            a_path.triggered.connect(
                lambda: QApplication.clipboard().setText(r["path"]))
            a_open = menu.addAction("打开进程所在文件夹")
            a_open.triggered.connect(
                lambda: reveal_in_explorer(r["path"]))
            menu.addSeparator()
        a_kill = menu.addAction("结束占用进程 (PID %d)" % r["pid"])
        a_kill.setEnabled(bool(r["pid"]) and self.win.admin_mode)
        a_kill.setToolTip("普通进程会被结束；System / svchost 等系统关键进程一律拒绝")
        a_kill.triggered.connect(lambda: self.kill_pid(r))

    def kill_pid(self, r):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "结束进程",
                       "确定结束「%s」（PID %d）吗？\n\n"
                       "它当前占用的端口 %d 会被释放；如果这是某个正在用的程序，"
                       "该程序会直接退出（未保存的数据会丢失）。"
                       % (r["proc"] or "未知进程", r["pid"], r["port"])):
            return
        self.win.busy("正在结束进程…")
        Tasks.run(self, lambda: S.net_port_kill(r["pid"]), self._kill_done,
                  on_fail=lambda m: (self.win.idle(), warn(self, "结束失败", m))[1])

    def _kill_done(self, res):
        self.win.idle()
        ok, msg = res if isinstance(res, tuple) else (False, str(res))
        if ok:
            info(self, "已结束", msg)
        else:
            warn(self, "未结束", msg)
        self.reload()
