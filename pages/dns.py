# -*- coding: utf-8 -*-
"""DNS 检测页面。
"""

import os
import time
import queue
from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QCheckBox, QComboBox,
                               QSpinBox, QLineEdit, QTableWidget,
                               QTableWidgetItem, QFrame, QScrollArea,
                               QGridLayout, QMenu, QProgressBar, QSizePolicy)
from ui_base import native_file_menu, open_power_control, set_startup, show_file_properties
import theme as T
import server as S
from ui_base import (Page, Tasks, ScanCtl, warn, info, confirm, batch_run,
                     copy_text, reveal_in_explorer, file_icon, safety_confirm,
                     plain_name, attach_reveal, attach_row_menu)
from ui_kit import (btn, card, notice, pill, make_table, fill_table, picked_key,
                    diff_fill_table, fmt_bytes, fmt_pct, fmt_mbps, fmt_rate,
                    fmt_linkspeed, fmt_uptime, fmt_temp, fmt_ghz, SortItem,
                    _sort_num, select_all_button, is_dgpu, gpu_short)
from ui_widgets import NumberTween, BarTween, Sparkline, HueBar, page_active, restyle, _cls, _set, _rich_text_lines, _rich_text_height, fit_label
from pages.dialogs import BootDialog, BsodDialog, EventLogDialog
import ui_icons as _UI
from ui_kit import style_menu

from pages._common import PingWorker

def _shrink_when_empty(t, h=96):
    """空表收缩到 h（有数据时放开到默认 sizeHint），避免空表占一大片空白。

    make_table 给 QTableWidget 的 sizeHint 恒 192px（表头 + 预留行），
    仅 setMinimumHeight 压不住 —— 空态必须额外压 maxHeight，有数据再放开。
    """
    def _sync(*_a):
        try:
            empty = t.rowCount() == 0
            # 空态把 min 也压下来（make_table 默认 min=160，只压 max 会被 min 顶回来）
            t.setMinimumHeight(h if empty else 160)
            t.setMaximumHeight(h if empty else 16777215)
        except RuntimeError:
            pass
    t.model().rowsInserted.connect(_sync)
    t.model().rowsRemoved.connect(_sync)
    t.model().modelReset.connect(_sync)
    _sync()


class DNSPage(Page):
    title = "DNS 检测"

    MODES = [("国内", "domestic"), ("国外", "foreign"), ("混合", "mixed"),
             ("IPv6", "ipv6"), ("本机 DNS", "local")]

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # ---------- 1. Ping 测试 ----------
        f_ping, vp = card("Ping 测试")
        bar_p = QHBoxLayout()
        bar_p.setSpacing(8)
        bar_p.addWidget(QLabel("目标："))
        self.ping_host = QLineEdit("www.baidu.com")
        self.ping_host.setPlaceholderText("www.baidu.com 或 114.114.114.114")
        bar_p.addWidget(self.ping_host, 1)
        bar_p.addWidget(QLabel("包数："))
        self.ping_count = QSpinBox()
        self.ping_count.setRange(1, 100)
        self.ping_count.setValue(4)
        bar_p.addWidget(self.ping_count)
        vp.addLayout(bar_p)

        bar_p2 = QHBoxLayout()
        bar_p2.setSpacing(8)
        self.ping_cont = QCheckBox("持续 Ping")
        self.ping_cont.toggled.connect(self._on_cont)
        bar_p2.addWidget(self.ping_cont)
        self.ping_btn = btn("开始 Ping", "Primary", on_click=self.do_ping)
        bar_p2.addWidget(self.ping_btn)
        bar_p2.addStretch(1)
        self.ping_status = QLabel("尚未测试")
        self.ping_status.setObjectName("Muted")
        bar_p2.addWidget(self.ping_status)
        vp.addLayout(bar_p2)

        self.ping_table = make_table(["目标", "IP 地址", "发送/接收", "丢失率",
                                      "最短 / 最长 / 平均", "状态"],
                                     min_widths={4: 128})
        _shrink_when_empty(self.ping_table, 96)
        self.ping_table.setColumnWidth(4, 132)
        vp.addWidget(self.ping_table)
        # 延迟明细只在持续 Ping 时有意义，默认收起
        self.ping_detail = make_table(["序号", "时间", "延迟", "状态"])
        self.ping_detail.setMinimumHeight(120)
        self.ping_detail.setMaximumHeight(240)
        self.ping_detail.setVisible(False)
        vp.addWidget(self.ping_detail)
        root.addWidget(f_ping)

        # ---------- 2. DNS 测试 ----------
        f_dns, vd = card("DNS 测试")
        self.combo = QComboBox()
        for name, key in self.MODES:
            self.combo.addItem(name, key)
        self.combo.setCurrentIndex(2)
        self.domain = QLineEdit("www.baidu.com")
        self.domain.setPlaceholderText("要解析的域名，例如 www.baidu.com")
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("模式："))
        bar.addWidget(self.combo)
        bar.addWidget(QLabel("域名："))
        bar.addWidget(self.domain, 1)
        vd.addLayout(bar)

        bar2 = QHBoxLayout()
        bar2.setSpacing(8)
        self.test_btn = btn("开始测试", "Primary", on_click=self.test)
        bar2.addWidget(self.test_btn)
        bar2.addStretch(1)
        self.status = QLabel("尚未测试")
        self.status.setObjectName("Muted")
        bar2.addWidget(self.status)
        vd.addLayout(bar2)

        # 模式提示：随下拉框切换更新（本机 DNS 模式说明它的特殊之处）
        self.mode_hint = QLabel("")
        self.mode_hint.setObjectName("Muted3")
        self.mode_hint.setWordWrap(True)
        vd.addWidget(self.mode_hint)
        self.combo.currentIndexChanged.connect(self._on_mode)
        self._on_mode(self.combo.currentIndex())

        self.table = make_table(["DNS 服务器", "分类", "解析结果", "Ping 延迟", "状态"],
                                sortable=True)
        _shrink_when_empty(self.table, 120)
        # 固定列宽（结果到位前就摆好，避免边测边跳）
        self.table.setColumnWidth(0, 200)
        self.table.setColumnWidth(1, 56)
        self.table.setColumnWidth(2, 120)
        self.table.setColumnWidth(3, 80)
        vd.addWidget(self.table)
        root.addWidget(f_dns)

        # ---- 一键切换 DNS ----
        f_switch, vs = card("一键切换 DNS")
        h_ad = QHBoxLayout()
        h_ad.setSpacing(8)
        h_ad.addWidget(QLabel("网卡："))
        self.cb_dns_adapter = QComboBox()
        self.cb_dns_adapter.setMinimumWidth(180)
        h_ad.addWidget(self.cb_dns_adapter)
        h_ad.addWidget(btn("刷新网卡", on_click=self._dns_refresh_adapters,
                           tip="重新枚举已连接的物理网卡"))
        h_ad.addStretch(1)
        vs.addLayout(h_ad)
        h_pre = QHBoxLayout()
        h_pre.setSpacing(8)
        for _key, _name, _d1, _d2 in S._DNS_PRESETS:
            h_pre.addWidget(btn(_name, on_click=lambda _c=False, k=_key: self._dns_set(k),
                                tip="切换到 %s（%s / %s）" % (_name, _d1, _d2)))
        h_pre.addWidget(btn("还原", on_click=self._dns_restore,
                            tip="还原到切换前的 DNS"))
        h_pre.addStretch(1)
        vs.addLayout(h_pre)
        self.lb_dns_state = QLabel("")
        self.lb_dns_state.setObjectName("Muted")
        self.lb_dns_state.setWordWrap(True)
        vs.addWidget(self.lb_dns_state)
        root.addWidget(f_switch)
        self._dns_refresh_adapters()

        root.addStretch(0)

        self._worker = None
        self._ping_stats = {}
        # ---- DNS 流式显示：工作线程把结果塞进队列，UI 定时器取出来逐条上屏 ----
        self._dns_q = queue.Queue()
        self._dns_busy = False
        self._dns_count = 0
        self._dns_ok = 0
        self._dns_timer = QTimer(self)
        self._dns_timer.setInterval(60)
        self._dns_timer.timeout.connect(self._drain_dns)

    def _on_cont(self, v):
        self.ping_count.setEnabled(not v)
        self.ping_detail.setVisible(v)
        if not v:
            self.ping_detail.setRowCount(0)

    # ---------- 一键切换 DNS ----------
    def _dns_refresh_adapters(self):
        cur = self.cb_dns_adapter.currentText()
        self.cb_dns_adapter.clear()
        self.lb_dns_state.setText("正在读取网卡…")
        def got(adapters):
            adapters = adapters or []
            for a in adapters:
                self.cb_dns_adapter.addItem(a)
            if cur and self.cb_dns_adapter.findText(cur) >= 0:
                self.cb_dns_adapter.setCurrentText(cur)
            self._dns_show_state()
        # 异步：netsh 枚举是阻塞子进程，不能在 UI 线程同步跑（会卡界面）
        Tasks.run(self, S.dns_adapters, got,
                  on_fail=lambda m: self.lb_dns_state.setText("读取网卡失败：%s" % m))

    def _dns_show_state(self):
        adapter = self.cb_dns_adapter.currentText()
        if not adapter:
            self.lb_dns_state.setText("未找到已连接的物理网卡")
            return
        def got(r):
            r = r or {}
            self.lb_dns_state.setText("当前：%s" % (r.get("label") or "未知"))
        Tasks.run(self, lambda: S.dns_get(adapter), got,
                  on_fail=lambda m: self.lb_dns_state.setText("读取 DNS 失败：%s" % m))

    def _dns_set(self, key):
        adapter = self.cb_dns_adapter.currentText()
        if not adapter:
            warn(self, "请先选择一个网卡")
            return
        self.win.busy("正在切换 DNS…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已切换")
            else:
                warn(self, r.get("msg") or "切换失败")
            self._dns_show_state()
        Tasks.run(self, lambda: S.dns_set(adapter, key), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _dns_restore(self):
        adapter = self.cb_dns_adapter.currentText()
        if not adapter:
            warn(self, "请先选择一个网卡")
            return
        self.win.busy("正在还原 DNS…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "DNS 已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._dns_show_state()
        Tasks.run(self, lambda: S.dns_restore(adapter), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    # ---------- Ping ----------
    def do_ping(self):
        if self._worker is not None and self._worker.isRunning():
            # 停止
            self._worker.requestInterruption()
            self.ping_btn.setText("停止中…")
            self.ping_btn.setEnabled(False)
            return
        host = self.ping_host.text().strip() or "www.baidu.com"
        cont = self.ping_cont.isChecked()
        count = -1 if cont else self.ping_count.value()
        self._ping_stats = {"sent": 0, "recv": 0, "min": None, "max": None,
                            "sum": 0, "ip": None, "ok_once": False}
        self.ping_table.setRowCount(0)
        self.ping_detail.setRowCount(0)
        self.ping_btn.setText("停止")
        self.ping_btn.setObjectName("Danger")
        self.ping_btn.style().unpolish(self.ping_btn); self.ping_btn.style().polish(self.ping_btn)
        self.win.busy("正在 Ping…")
        self._worker = PingWorker(host, count)
        self._worker.tick.connect(self._ping_tick)
        self._worker.done.connect(self._ping_done)
        self._worker.start()

    def _ping_tick(self, r):
        s = self._ping_stats
        s["sent"] += 1
        if r.get("ip"):
            s["ip"] = r["ip"]
        if r.get("ok"):
            s["recv"] += 1
            s["ok_once"] = True
            if r.get("ms") is not None:
                s["sum"] += r["ms"]
                s["min"] = r["ms"] if s["min"] is None else min(s["min"], r["ms"])
                s["max"] = r["ms"] if s["max"] is None else max(s["max"], r["ms"])
        # 延迟明细：新结果插到第 0 行（最上面），向下依次是历史；最多留 200 条
        self.ping_detail.insertRow(0)
        row = [str(s["sent"]), time.strftime("%H:%M:%S"),
               ("%d ms" % r["ms"]) if (r.get("ok") and r.get("ms") is not None) else "—",
               "成功" if r.get("ok") else "超时"]
        for c, v in enumerate(row):
            it = QTableWidgetItem(v)
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            self.ping_detail.setItem(0, c, it)
        if self.ping_detail.rowCount() > 200:
            self.ping_detail.removeRow(self.ping_detail.rowCount() - 1)
        self._repaint_ping()

    def _repaint_ping(self):
        s = self._ping_stats
        sent, recv = s["sent"], s["recv"]
        loss = (100 * (sent - recv) // sent) if sent else 0
        avg = (s["sum"] // recv) if recv else None
        mm = "—"
        if s["min"] is not None:
            mm = "%d / %d / %d ms" % (s["min"], s["max"], avg if avg is not None else 0)
        state = "可达" if s["ok_once"] else "不可达"
        fill_table(self.ping_table, [[
            self.ping_host.text().strip() or "www.baidu.com",
            s["ip"] or "—",
            "%d / %d" % (sent, recv),
            "%d%%" % loss,
            mm,
            state]])
        self.ping_table.setColumnWidth(0, 150)
        self.ping_table.setColumnWidth(1, 120)
        self.ping_table.setColumnWidth(2, 80)
        self.ping_table.setColumnWidth(3, 70)
        self.ping_status.setText("已发送 %d，接收 %d，丢失 %d%%，平均 %s" %
                                 (sent, recv, loss, (("%d ms" % avg) if avg is not None else "—")))

    def _ping_done(self):
        self.win.idle()
        self.ping_btn.setText("开始 Ping")
        self.ping_btn.setObjectName("Primary")
        self.ping_btn.setEnabled(True)
        self.ping_btn.style().unpolish(self.ping_btn); self.ping_btn.style().polish(self.ping_btn)
        s = self._ping_stats
        if s.get("sent"):
            self.ping_status.setText(self.ping_status.text() + "　（已停止）")

    # ---------- DNS ----------
    @staticmethod
    def _dns_row(x):
        """一台 DNS 的表格行（流式追加与最终重排共用，保证格式一致）。"""
        if x["ok"]:                        # ping 通
            state = "可用"
        elif x.get("dns_ok"):              # 禁 ICMP 但能正常解析（如 114）
            state = "禁 ping · 可解析"
        else:
            state = "不可用"
        return [
            "%s (%s)" % (x["name"], x["ip"]),
            x.get("cat") or "—",
            x.get("answer") or "—",
            ("%d ms" % x["ms"]) if x["ok"] and x["ms"] is not None else "—",
            state,
        ]

    def _append_dns_row(self, x):
        """追加一行（主线程执行）。追加期间必须关排序，否则行会乱跳。"""
        self.table.setSortingEnabled(False)
        i = self.table.rowCount()
        self.table.insertRow(i)
        for c, v in enumerate(self._dns_row(x)):
            it = SortItem(str(v))
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            it.setToolTip(str(v))
            num = _sort_num(v)
            if num is not None:
                it.setData(Qt.UserRole + 1, num)
            self.table.setItem(i, c, it)
        self.table.setRowHeight(i, 30)

    def _drain_dns(self):
        """把工作线程推送的结果逐条上屏（定时器在主线程调用）。"""
        got = 0
        while True:
            try:
                x = self._dns_q.get_nowait()
            except queue.Empty:
                break
            self._append_dns_row(x)
            self._dns_count += 1
            if x.get("ok"):
                self._dns_ok += 1
            got += 1
        if got:
            self.status.setText("正在测试… 已测出 %d 个（可用 %d）"
                                % (self._dns_count, self._dns_ok))

    def _on_mode(self, idx):
        """下拉框切换时更新模式提示。"""
        mode = self.combo.itemData(idx)
        if mode == "local":
            self.mode_hint.setText(
                "本机 DNS 模式：用 ICMP ping 测各 DNS 服务器的往返延迟（与 DnsTools 同口径）。"
                "服务器集 = 本机网卡当前配置的 DNS（标「本机在用」）+ 公共 DNS，"
                "可直接看出换哪个对本机更快；「解析结果」为顺带做的一次 DNS 查询。")
        else:
            self.mode_hint.setText(
                "用 ICMP ping 测各 DNS 服务器的往返延迟（与 DnsTools 同口径）；"
                "同时做一次 DNS 查询显示解析结果；禁 ping 但能解析的会单独标注。")

    def test(self):
        if self._dns_busy:
            return
        mode = self.combo.currentData()
        domain = self.domain.text().strip() or "www.baidu.com"
        if mode == "local":
            # 本机模式即使没配 DNS 也有公共 DNS 可测，这里只是把「本机在用」个数报出来
            n = len(S.local_dns_servers())
            self.status.setText("正在 Ping 各 DNS 服务器…" +
                                ("（本机在用 %d 个）" % n if n else ""))
        else:
            self.status.setText("正在 Ping 各 DNS 服务器…")
        self.table.setRowCount(0)
        self._dns_count = self._dns_ok = 0
        self._dns_q = queue.Queue()
        self._dns_busy = True
        self.test_btn.setEnabled(False)
        self._dns_timer.start()
        self.win.busy("正在测试 DNS…")
        # 工作线程每测完一台就把结果 put 进队列，UI 由定时器取出来立刻上屏
        Tasks.run(self,
                  lambda: S.dns_test(mode, domain, on_each=self._dns_q.put),
                  self._done, on_fail=self._dns_fail)

    def _dns_stop(self):
        self._dns_timer.stop()
        self._dns_busy = False
        self.test_btn.setEnabled(True)
        self.win.idle()

    def _dns_fail(self, m):
        self._dns_stop()
        self.status.setText("失败：" + m)

    def _done(self, r):
        # 收尾：停表 → 把队列里最后几条也上屏 → 再按「可用优先、延迟升序」重排
        self._dns_timer.stop()
        self._drain_dns()
        self._dns_busy = False
        self.test_btn.setEnabled(True)
        self.win.idle()
        if not r:
            self.status.setText("共 0 个 DNS")
            return
        fill_table(self.table, [self._dns_row(x) for x in r])
        # 流式追加期间排序是关着的，收尾必须显式打开 —— 否则这个表头从此点不动
        # （fill_table 只看「当时开着没开」，它看到的是关）。再按「延迟」升序排，
        # 刚好就是「Ping 最快」的展示顺序，不可用的 "—" 自然落在最后。
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(3, Qt.AscendingOrder)
        ok = [x for x in r if x["ok"]]
        lead = "Ping 最快"
        if ok and ok[0].get("ms") is not None:
            self.status.setText("%s：%s（%d ms），共 %d / %d 个可用，解析到 %s" %
                                (lead, ok[0]["name"], ok[0]["ms"], len(ok), len(r),
                                 ok[0].get("answer") or "—"))
        else:
            self.status.setText("共 %d 个 DNS，%d 个可用" % (len(r), len(ok)))
