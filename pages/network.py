# -*- coding: utf-8 -*-
"""网络修复页面。
"""

import os
import time
import queue
import threading
from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QCheckBox, QComboBox,
                               QSpinBox, QLineEdit, QTableWidget,
                               QTableWidgetItem, QFrame, QScrollArea,
                               QGridLayout, QMenu, QProgressBar, QSizePolicy,
                               QInputDialog, QDialog)
from ui_base import native_file_menu, open_power_control, set_startup, show_file_properties
import theme as T
import server as S
from ui_base import (Page, Tasks, ScanCtl, warn, info, confirm, batch_run,
                     copy_text, reveal_in_explorer, file_icon, safety_confirm,
                     plain_name, attach_reveal, attach_row_menu, _center_dialog)
from ui_kit import (btn, card, notice, pill, make_table, fill_table, picked_key,
                    diff_fill_table, fmt_bytes, fmt_pct, fmt_mbps, fmt_rate,
                    fmt_linkspeed, fmt_uptime, fmt_temp, fmt_ghz, SortItem,
                    _sort_num, select_all_button, is_dgpu, gpu_short)
from ui_widgets import NumberTween, BarTween, Sparkline, HueBar, page_active, restyle, _cls, _set, _rich_text_lines, _rich_text_height, fit_label
from pages.dialogs import BootDialog, BsodDialog, EventLogDialog
import ui_icons as _UI
from ui_kit import style_menu

class NetworkPage(Page):
    title = "网络修复"

    REPAIRS = [("flushdns", "刷新 DNS 解析缓存", "最快最安全，先试这个"),
               ("registerdns", "重新注册 DNS 记录", "DNS 解析异常"),
               ("release", "释放 IP 地址", "配合重新获取使用"),
               ("renew", "重新获取 IP 地址", "DHCP 拿不到地址"),
               ("arpr", "清除 ARP 缓存", "局域网/ARP 冲突"),
               ("route", "重置路由表", "路由表被写乱"),
               ("winsock", "重置 Winsock 目录", "LSP 被劫持、浏览器打不开网页"),
               ("tcpip", "重置 TCP/IP 协议栈", "疑难断网，需重启"),
               ("ipv4", "重置 IPv4 协议栈", "TCP/IP 重置的补充"),
               ("firewall", "重置防火墙规则", "规则冲突，慎用")]

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        f1, v1 = card("全面诊断")
        h = QHBoxLayout(); h.addStretch(1)
        self.score = pill("—", "")
        h.addWidget(self.score)
        h.addWidget(btn("开始诊断", "Primary", on_click=self.diagnose))
        v1.addLayout(h)
        self.d_table = make_table(["检查项", "结果", "详情"])
        v1.addWidget(self.d_table)
        root.addWidget(f1)

        # ---- 链路质量：丢包 / 延迟 / 抖动分段测量 ----
        # 和上面「全面诊断」的区别：那个回答「能不能上网」，这个回答
        # 「卡是哪一段卡」—— 网关 vs 公网分开测，才能分清是路由器还是运营商。
        f3, v3 = card("链路质量（丢包 / 抖动）")
        h3 = QHBoxLayout(); h3.addStretch(1)
        _qt = QLabel("连续发 12 个探测包，分别测「本机 → 路由器」和「本机 → 公网」")
        _qt.setWordWrap(True)
        h3.addWidget(_qt)
        h3.addWidget(btn("开始测量", "Primary", on_click=self.quality))
        v3.addLayout(h3)
        self.q_table = make_table(["目标", "丢包", "延迟", "抖动", "评级"])
        v3.addWidget(self.q_table)
        self.q_res = notice("", "info")
        self.q_res.setVisible(False)
        v3.addWidget(self.q_res)
        root.addWidget(f3)

        # ---- 质量历史：后台每 10 分钟自动采样一次，抓「偶发卡顿」----
        # 单次测量只能证明「此刻通不通」；间歇性掉包/抖动必须靠连续记录才看得见。
        f4, v4 = card("质量历史（后台自动采样）")
        h4 = QHBoxLayout()
        self.q_sum = QLabel("")
        self.q_sum.setObjectName("Muted")
        self.q_sum.setWordWrap(True)
        h4.addWidget(self.q_sum, 1)
        h4.addWidget(btn("立即记录一次", on_click=self.sample_quality))
        v4.addLayout(h4)
        self.q_hist = make_table(["时间", "丢包", "延迟", "抖动", "评级"])
        self.q_hist.set_empty_text("还没有采样记录 —— 后台每 10 分钟自动采一次，"
                                  "也可以点上面「立即记录一次」")
        v4.addWidget(self.q_hist)
        root.addWidget(f4)
        self.render_quality_hist()   # 首次就把历史画出来（读本地 JSON，很轻）

        # ---- 网络质量长测（R20）：连续按秒探测，统计丢包 / P95 / 抖动 ----
        f_lt, v_lt = card("网络质量长测")
        hb_lt = QHBoxLayout(); hb_lt.setSpacing(8)
        hb_lt.addWidget(QLabel("目标"))
        self.lt_target = QComboBox()
        for _k, _nm, _ip in S.QUALITY_TARGETS:
            if _ip:
                self.lt_target.addItem("%s（%s）" % (_nm, _ip), _ip)
        # 目标名带括号 IP 很长，默认按最宽项撑到 560px → 窄窗口横向溢出；
        # 限成最小内容长度后下拉仍显示完整列表。
        self.lt_target.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.lt_target.setMinimumContentsLength(10)
        hb_lt.addWidget(self.lt_target)
        hb_lt.addWidget(QLabel("时长"))
        self.lt_dur = QComboBox()
        for _lb, _secs in (("5 分钟", 300), ("10 分钟", 600), ("30 分钟", 1800)):
            self.lt_dur.addItem(_lb, _secs)
        self.lt_dur.setCurrentIndex(2)
        hb_lt.addWidget(self.lt_dur)
        hb_lt.addStretch(1)
        self.btn_lt = btn("开始长测", "Primary", on_click=self.lt_toggle)
        hb_lt.addWidget(self.btn_lt)
        hb_lt.addWidget(btn("导出 CSV", on_click=self.lt_export))
        v_lt.addLayout(hb_lt)
        self.lt_stat = QLabel("未开始")
        self.lt_stat.setObjectName("Muted")
        self.lt_stat.setWordWrap(True)
        v_lt.addWidget(self.lt_stat)
        self.lt_spark = Sparkline(self, dark=self.win.dark, accent="ACCENT_NET",
                                  height=36, points=90, zero_base=True)
        self.lt_spark.setMinimumHeight(36)
        v_lt.addWidget(self.lt_spark)
        self.lt_res = notice("", "info")
        self.lt_res.setVisible(False)
        v_lt.addWidget(self.lt_res)
        root.addWidget(f_lt)
        self._lt_stop = None
        self._lt_samples = []
        self._lt_q = queue.Queue()
        self._lt_timer = QTimer(self)
        self._lt_timer.setInterval(200)
        self._lt_timer.timeout.connect(self._lt_drain)
        f2, v2 = card("修复")
        v2.addWidget(notice("会改写系统网络配置，执行后需重启；建议先建还原点。", "warn"))
        self.boxes = {}
        # 复选框文本长（"名称 —— 描述" 一条 454px），2 列并排就要 900+，
        # 800×600 下横向溢出 158px。窄屏降成 1 列（最长那条 454 < 724 视口）。
        grid = QGridLayout(); grid.setSpacing(8)
        self._repair_grid = grid
        self._repair_cbs = []
        self._repair_cols = 2
        for i, (key, name, desc) in enumerate(self.REPAIRS):
            cb = QCheckBox("%s —— %s" % (name, desc))
            cb.setChecked(i < 5)
            self.boxes[key] = cb
            self._repair_cbs.append(cb)
            grid.addWidget(cb, i // 2, i % 2)
        v2.addLayout(grid)
        hb = QHBoxLayout(); hb.addStretch(1)
        self.repair_btn = btn("执行所选修复", "Danger", on_click=self.repair)
        self.repair_btn.setEnabled(self.win.admin_mode)
        hb.addWidget(self.repair_btn)
        v2.addLayout(hb)
        root.addWidget(f2)

        # ---- 网络 QoS 优化（Nagle + QoS 保留带宽） ----
        f_qos, v_qos = card("网络 QoS 优化")
        v_qos.addWidget(notice(
            "禁用 Nagle 可降低小包延迟；释放 QoS 可多用 20% 带宽。写前备份、可还原。",
            "info"))
        h_nagle = QHBoxLayout()
        self.nagle_pill = pill("读取中…", "")
        h_nagle.addWidget(self.nagle_pill)
        h_nagle.addWidget(btn("禁用 Nagle", on_click=lambda: self._qos_nagle_set(True),
                              tip="禁用 Nagle 算法，强制每个小包立即发送，降低游戏延迟（需重启网卡或重启生效）"))
        h_nagle.addWidget(btn("恢复默认", on_click=lambda: self._qos_nagle_set(False),
                              tip="恢复 Nagle 算法（默认，吞吐优先）"))
        h_nagle.addWidget(btn("还原", on_click=self._qos_nagle_restore,
                              tip="还原 Nagle 到修改前的值"))
        h_nagle.addStretch(1)
        v_qos.addLayout(h_nagle)
        h_bw = QHBoxLayout()
        self.bw_pill = pill("读取中…", "")
        h_bw.addWidget(self.bw_pill)
        h_bw.addWidget(btn("释放带宽", on_click=lambda: self._qos_bw_set(True),
                           tip="把 Windows 默认留给 QoS 的 20% 带宽释放出来，全部给应用使用"))
        h_bw.addWidget(btn("恢复默认", on_click=lambda: self._qos_bw_set(False),
                           tip="恢复默认的 20% QoS 保留带宽"))
        h_bw.addWidget(btn("还原", on_click=self._qos_bw_restore,
                           tip="还原 QoS 带宽到修改前的值"))
        h_bw.addStretch(1)
        v_qos.addLayout(h_bw)
        h_tcp = QHBoxLayout()
        self.tcp_pill = pill("读取中…", "")
        h_tcp.addWidget(self.tcp_pill)
        h_tcp.addWidget(btn("禁用（低延迟）", on_click=lambda: self._tcp_set("disabled"),
                            tip="禁用 TCP 自动调优，可能降低下载速度但减少延迟抖动"))
        h_tcp.addWidget(btn("受限", on_click=lambda: self._tcp_set("restricted"),
                            tip="受限自动调优（折中方案）"))
        h_tcp.addWidget(btn("恢复默认", on_click=lambda: self._tcp_set("normal"),
                            tip="恢复默认自动调优（吞吐优先）"))
        h_tcp.addWidget(btn("还原", on_click=self._tcp_restore,
                            tip="还原 TCP 自动调优到修改前的值"))
        h_tcp.addStretch(1)
        v_qos.addLayout(h_tcp)
        root.addWidget(f_qos)
        self._qos_load()

        # ---- Hosts 编辑器（R09）----
        f_hosts, v_hosts = card("Hosts 编辑器")
        v_hosts.addWidget(notice(
            "按注释块分组开关 hosts 条目；写入前自动备份、写后回读比对。", "info"))
        h_hosts = QHBoxLayout(); h_hosts.setSpacing(8)
        self.hosts_pill = pill("读取中…", "")
        h_hosts.addWidget(self.hosts_pill)
        h_hosts.addStretch(1)
        h_hosts.addWidget(btn("刷新", on_click=self._hosts_load))
        h_hosts.addWidget(btn("查看条目…", on_click=self.hosts_view_selected,
                              tip="列出选中分组（或第一组）的全部 hosts 条目：状态 / IP / 域名 / 备注"))
        h_hosts.addWidget(btn("添加分组…", on_click=self.hosts_add_group))
        h_hosts.addWidget(btn("恢复默认", on_click=self.hosts_restore_default))
        h_hosts.addWidget(btn("应用更改", "Primary", on_click=self.hosts_apply))
        v_hosts.addLayout(h_hosts)
        self.hosts_table = make_table(["", "分组", "条目", "示例"])
        self.hosts_table.setMinimumHeight(120)
        self.hosts_table.setToolTip("双击某一行 → 查看该组全部条目（状态 / IP / 域名）")
        self.hosts_table.cellDoubleClicked.connect(self._hosts_view_row)
        v_hosts.addWidget(self.hosts_table)
        self._hosts_groups = []
        root.addWidget(f_hosts)
        self._hosts_load()

        root.addStretch(1)

    # ---------- 网络 QoS 优化 ----------
    def _qos_load(self):
        def got_nagle(r):
            r = r or {}
            self.nagle_pill.setText(r.get("label") or "未知")
            self.nagle_pill.setObjectName("PillOk" if r.get("state") is True else "")
            self.nagle_pill.style().unpolish(self.nagle_pill)
            self.nagle_pill.style().polish(self.nagle_pill)
        def got_bw(r):
            r = r or {}
            self.bw_pill.setText(r.get("label") or "未知")
            self.bw_pill.setObjectName("PillOk" if r.get("state") is True else "")
            self.bw_pill.style().unpolish(self.bw_pill)
            self.bw_pill.style().polish(self.bw_pill)
        def got_tcp(r):
            r = r or {}
            self.tcp_pill.setText(r.get("label") or "未知")
            self.tcp_pill.setObjectName("PillOk" if r.get("level") == "disabled" else "")
            self.tcp_pill.style().unpolish(self.tcp_pill)
            self.tcp_pill.style().polish(self.tcp_pill)
        Tasks.run(self, S.qos_nagle_get, got_nagle,
                  on_fail=lambda m: self.nagle_pill.setText("读取失败"))
        Tasks.run(self, S.qos_bandwidth_get, got_bw,
                  on_fail=lambda m: self.bw_pill.setText("读取失败"))
        Tasks.run(self, S.tcp_autotuning_get, got_tcp,
                  on_fail=lambda m: self.tcp_pill.setText("读取失败"))

    def _tcp_set(self, level):
        self.win.busy("正在修改 TCP 自动调优…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已设置")
            else:
                warn(self, r.get("msg") or "设置失败")
            self._qos_load()
        Tasks.run(self, lambda: S.tcp_autotuning_set(level), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _tcp_restore(self):
        self.win.busy("正在还原 TCP 自动调优…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, r.get("msg") or "已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._qos_load()
        Tasks.run(self, S.tcp_autotuning_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _qos_nagle_set(self, on):
        self.win.busy("正在修改 Nagle 设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "已%s Nagle 算法" % ("禁用" if on else "恢复默认"))
            else:
                warn(self, r.get("msg") or "修改失败")
            self._qos_load()
        Tasks.run(self, lambda: S.qos_nagle_set(on), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _qos_nagle_restore(self):
        self.win.busy("正在还原 Nagle 设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "Nagle 已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._qos_load()
        Tasks.run(self, S.qos_nagle_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _qos_bw_set(self, release):
        self.win.busy("正在修改 QoS 带宽设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "已%s QoS 保留带宽" % ("释放" if release else "恢复默认"))
            else:
                warn(self, r.get("msg") or "修改失败")
            self._qos_load()
        Tasks.run(self, lambda: S.qos_bandwidth_set(release), done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _qos_bw_restore(self):
        self.win.busy("正在还原 QoS 带宽设置…")
        def done(r):
            self.win.idle()
            r = r or {}
            if r.get("ok"):
                info(self, "QoS 带宽已还原")
            else:
                warn(self, r.get("msg") or "还原失败")
            self._qos_load()
        Tasks.run(self, S.qos_bandwidth_restore, done,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        _t = getattr(self, "_rep_rl_timer", None)
        if _t is None:
            _t = QTimer(self)
            _t.setSingleShot(True)
            _t.setInterval(120)          # 同上：防抖
            _t.timeout.connect(self._relayout_repairs)
            self._rep_rl_timer = _t
        _t.start()

    def _relayout_repairs(self):
        """修复项复选框：宽屏 2 列，窄屏 1 列（避免长文本把页面撑宽）。"""
        cbs = getattr(self, "_repair_cbs", None)
        grid = getattr(self, "_repair_grid", None)
        if not cbs or grid is None:
            return
        w = self.width()
        # 页面被 scroll 区域按最小宽撑大时 self.width() 会虚高（1031）→ 看视口宽
        try:
            _pv = self.parentWidget()
            if _pv is not None and _pv.width() > 0:
                w = min(w, _pv.width())
        except Exception:
            pass
        if w <= 0:
            return
        _sc = getattr(self.win, "scale", 1.0) or 1.0
        cols = 1 if w < int(1000 * _sc) else 2
        if cols == getattr(self, "_repair_cols_now", 0):
            return
        self._repair_cols_now = cols
        for i, cb in enumerate(cbs):
            try:
                grid.removeWidget(cb)
                grid.addWidget(cb, i // cols, i % cols)
            except (RuntimeError, AttributeError):
                return
        for cc in range(2):
            grid.setColumnStretch(cc, 1 if cc < cols else 0)

    def quality(self):
        """链路质量测量：网关 vs 公网分段对比（后台跑，约 10 秒）。"""
        self.win.busy("正在测量链路质量（约 10 秒）…")
        Tasks.run(self, lambda: S.net_quality(count=12, timeout_ms=800),
                  lambda r: (self.win.idle(), self._got_quality(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _got_quality(self, r):
        r = r or {}
        rows = r.get("rows") or []
        self.q_table.setSortingEnabled(False)
        self.q_table.setRowCount(0)
        for x in rows:
            i = self.q_table.rowCount()
            self.q_table.insertRow(i)
            vals = [str(x.get("name") or "—"),
                    "—" if x.get("loss") is None else "%.1f%%" % x["loss"],
                    "—" if x.get("avg") is None else "%.1f ms" % x["avg"],
                    "—" if x.get("jitter") is None else "%.1f ms" % x["jitter"],
                    str(x.get("grade") or "—")]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.q_table.setItem(i, c, it)
        # 网关是「本地这一段」，平均 0.x ms 很常见 —— 照实显示，不四舍五入成 0
        self.q_res.setText("<b>%s</b><br>%s" % (r.get("verdict") or "",
                                                r.get("advice") or ""))
        self.q_res.setVisible(True)

    def sample_quality(self):
        """立即采一次样入库（后台每 10 分钟也会自动采）。"""
        self.win.busy("正在采样网络质量…")
        Tasks.run(self, lambda: S.net_quality_sample(),
                  lambda _r: (self.win.idle(), self.render_quality_hist())[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def render_quality_hist(self):
        """画质量历史：最近 12 条 + 24 小时聚合结论。"""
        def _f(v, u, nd=1):
            return "—" if v is None else ("%.*f%s" % (nd, v, u))
        try:
            sm = S.net_quality_summary()
        except Exception as e:                       # 历史文件损坏也不该炸页面
            self.q_sum.setText("读不到质量历史：%s" % (str(e)[:80] or "未知错误"))
            return
        self.q_sum.setText("共 %d 条 · 平均丢包 %s · 延迟 %s · 抖动 %s —— %s"
                           % (sm["n"], _f(sm["avg_loss"], "%"),
                              _f(sm["avg_ms"], " ms"), _f(sm["avg_jitter"], " ms"),
                              sm["verdict"]))
        t = self.q_hist
        t.setSortingEnabled(False)
        t.setRowCount(0)
        for r in reversed(sm["tail"]):               # 新的在上
            i = t.rowCount()
            t.insertRow(i)
            for c, v in enumerate([r.get("ts") or "", _f(r.get("loss"), "%"),
                                   _f(r.get("avg"), " ms"),
                                   _f(r.get("jitter"), " ms"),
                                   r.get("grade") or "—"]):
                it = QTableWidgetItem(str(v))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(i, c, it)

    def diagnose(self):
        self.win.busy("正在诊断网络（约 10~25 秒）…")
        Tasks.run(self, S.net_diagnose, lambda r: (self.win.idle(), self._got_diag(r))[1],
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _got_diag(self, r):
        fill_table(self.d_table, [[s["name"], "正常" if s["ok"] else "异常", s["detail"]]
                                  for s in r["steps"]])
        self.d_table.setColumnWidth(0, 260)
        self.d_table.setColumnWidth(1, 70)
        p = self.score
        p.setText("正常 %d/%d" % (r["score"], r["total"]))
        p.setObjectName("PillOk" if r["score"] == r["total"] else
                        "PillWarn" if r["score"] >= r["total"] - 2 else "PillErr")
        p.style().unpolish(p); p.style().polish(p)

    def repair(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        steps = [k for k, cb in self.boxes.items() if cb.isChecked()]
        if not steps:
            return info(self, "没有选择任何修复项。")
        if not confirm(self, "确认修复",
                       "将执行 %d 项网络修复。\n\n部分操作会重置网络配置，需要重启电脑后生效。"
                       % len(steps), danger=True):
            return
        self.win.busy("正在修复…")
        Tasks.run(self, lambda: S.net_repair(steps), self._repaired,
                  on_fail=lambda m: (self.win.idle(), warn(self, m))[1])

    def _repaired(self, r):
        self.win.idle()
        fill_table(self.d_table, [[x["name"], "已完成" if x["ok"] else "失败", ""] for x in r])
        self.d_table.setColumnWidth(0, 300)
        info(self, "完成 %d / %d 项。\n\n若做了 Winsock / 协议栈 / 路由表重置，请重启电脑。"
             % (len([x for x in r if x["ok"]]), len(r)))

    # ---------- Hosts 编辑器（R09） ----------
    def _hosts_load(self):
        """读 hosts → 填表（只读）。"""
        st = S.hosts_status()
        t = self.hosts_table
        if not st.get("ok"):
            self.hosts_pill.setText("读取失败")
            t.setRowCount(0)
            t.set_empty_text("读取失败：%s" % st.get("path", ""))
            return
        groups = st.get("groups") or []
        self._hosts_groups = groups
        t.setRowCount(len(groups))
        total_n = 0
        for i, g in enumerate(groups):
            ents = g.get("entries") or []
            n_on = sum(1 for e in ents if e.get("enabled"))
            total_n += len(ents)
            cb = QCheckBox()
            cb.setChecked(any(e.get("enabled") for e in ents))
            cb.setToolTip("勾选 = 该组条目启用；取消 = 整组禁用（行首加 #）")
            t.setCellWidget(i, 0, cb)
            t.setItem(i, 1, QTableWidgetItem(g.get("name", "")))
            it_n = QTableWidgetItem(str(len(ents)))
            it_n.setToolTip("启用 %d · 已禁用 %d（双击查看全部条目）" % (n_on, len(ents) - n_on))
            t.setItem(i, 2, it_n)
            sample = ", ".join(e.get("domain", "") for e in ents[:2])
            if len(ents) > 2:
                sample += " …（共 %d 条）" % len(ents)
            it_s = QTableWidgetItem(sample)
            it_s.setToolTip("启用 %d · 已禁用 %d；双击查看全部 %d 条" % (n_on, len(ents) - n_on, len(ents)))
            t.setItem(i, 3, it_s)
        t.setColumnWidth(0, 40)
        t.setColumnWidth(2, 58)
        t.setColumnWidth(1, 150)
        t.set_empty_text("还没有自定义条目：点「添加分组…」开始" if not groups else "")
        self.hosts_pill.setText(("共 %d 组 · %d 条" % (len(groups), total_n))
                                if groups else "未设置自定义条目")

    def _hosts_view_row(self, row, _col=0):
        """双击分组行 → 弹出该组全部条目明细。"""
        groups = getattr(self, "_hosts_groups", None) or []
        if 0 <= row < len(groups):
            self._hosts_show_group(groups[row])

    def hosts_view_selected(self):
        """「查看条目…」：查看当前选中行（没选则第一组）的全部条目。"""
        groups = getattr(self, "_hosts_groups", None) or []
        if not groups:
            return info(self, "还没有可查看的 hosts 分组。")
        row = self.hosts_table.currentRow()
        if not (0 <= row < len(groups)):
            row = 0
        self._hosts_show_group(groups[row])

    def _hosts_show_group(self, g):
        """只读明细窗：状态 / IP / 域名 / 备注，把这个分组的每条 hosts 都列出来。"""
        ents = g.get("entries") or []
        dlg = QDialog(self)
        dlg.setObjectName("SafetyDialog")
        dlg.setWindowTitle("Hosts 分组：%s" % (g.get("name") or ""))
        dlg.setModal(True)
        dlg.setMinimumWidth(660)
        dlg.setWindowFlags(Qt.Dialog | Qt.WindowCloseButtonHint)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(20, 16, 20, 14)
        v.setSpacing(8)
        n_on = sum(1 for e in ents if e.get("enabled"))
        head = QLabel("共 %d 条：启用 %d · 已禁用（注释）%d" % (len(ents), n_on, len(ents) - n_on))
        head.setObjectName("Muted")
        v.addWidget(head)
        tb = make_table(["状态", "IP", "域名", "备注"])
        tb.setRowCount(len(ents))
        for i, e in enumerate(ents):
            vals = ("启用" if e.get("enabled") else "已禁用", e.get("ip") or "",
                    e.get("domain") or "", e.get("comment") or "")
            for c, val in enumerate(vals):
                it = QTableWidgetItem(str(val))
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if c == 0 and not e.get("enabled"):
                    it.setForeground(QBrush(QColor(T.get_color("TEXT3", self.win.dark))))
                tb.setItem(i, c, it)
        tb.setColumnWidth(0, 62)
        tb.setColumnWidth(1, 120)
        tb.setColumnWidth(2, 300)
        tb.setMinimumHeight(280)
        v.addWidget(tb)
        hb = QHBoxLayout()
        hb.addStretch(1)
        b = btn("关闭")
        b.clicked.connect(dlg.accept)
        hb.addWidget(b)
        v.addLayout(hb)
        _center_dialog(dlg)
        dlg.exec()

    def hosts_apply(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        st = S.hosts_status()
        if not st.get("ok"):
            return warn(self, "读不到 hosts 文件")
        groups = st.get("groups") or []
        if not groups:
            return warn(self, "还没有可应用的分组，点「添加分组…」开始")
        enabled = {}
        for i, g in enumerate(groups):
            w = self.hosts_table.cellWidget(i, 0)
            if w is not None:
                enabled[g["name"]] = bool(w.isChecked())
        old = S.hosts_read() or ""
        new = S.hosts_apply_toggle(old, enabled)
        if new == old:
            return info(self, "hosts 没有变化")
        if not confirm(self, "写入 hosts",
                       "将把 %d 个分组的启用状态写入 hosts。\n写入前自动备份到 WinToolbox_Data\\backup\\hosts\\。"
                       % len(groups), danger=True):
            return
        r = S.hosts_write(new)
        if r.get("ok"):
            info(self, r.get("msg") or "已写入")
        else:
            warn(self, r.get("msg") or "写入失败")
        self._hosts_load()

    def hosts_add_group(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        name, ok = QInputDialog.getText(self, "添加分组", "分组名（如：屏蔽遥测 / 广告）：", text="")
        if not ok or not name.strip():
            return
        lines, ok = QInputDialog.getMultiLineText(
            self, "添加分组",
            "每行一条：IP 域名 [注释]\n例：0.0.0.0 example.com\n只填域名则默认 0.0.0.0：", "")
        if not ok or not lines.strip():
            return
        cur = S.hosts_read()
        if cur is None:
            return warn(self, "读不到 hosts 文件")
        new, err = S.hosts_add_group(cur, name, lines)
        if err:
            return warn(self, err)
        if not confirm(self, "写入 hosts",
                       "将添加（或覆盖）分组「%s」。\n写入前自动备份。" % name.strip(),
                       danger=True):
            return
        r = S.hosts_write(new)
        if r.get("ok"):
            info(self, r.get("msg") or "已写入")
        else:
            warn(self, r.get("msg") or "写入失败")
        self._hosts_load()

    def hosts_restore_default(self):
        if not self.win.admin_mode:
            return self.win._warn_readonly()
        if not confirm(self, "恢复默认 hosts",
                       "将把 hosts 恢复为 Windows 默认内容（只保留注释头，删除全部自定义条目）。\n写入前自动备份。",
                       danger=True):
            return
        r = S.hosts_restore_default()
        if r.get("ok"):
            info(self, r.get("msg") or "已恢复默认")
        else:
            warn(self, r.get("msg") or "恢复失败")
        self._hosts_load()

    # ---------- 网络质量长测（R20） ----------
    def lt_toggle(self):
        if self._lt_stop is not None:
            self._lt_stop.set()
            self.lt_stat.setText("正在停止…")
            return
        host = self.lt_target.currentData()
        if not host:
            return warn(self, "没有可测的目标")
        secs = self.lt_dur.currentData() or 1800
        self._lt_samples = []
        self._lt_q = queue.Queue()
        self._lt_stop = threading.Event()
        self._lt_secs = secs
        self.lt_spark.clear()
        self.lt_res.setVisible(False)
        self.lt_stat.setText("长测中… 0 / %d 秒" % secs)
        self.btn_lt.setText("停止长测")
        threading.Thread(target=self._lt_worker,
                         args=(host, secs, self._lt_stop, self._lt_q),
                         daemon=True).start()
        self._lt_timer.start()

    def _lt_worker(self, host, secs, stop_ev, q):
        """后台线程：每秒 ping 一次；绝不碰控件（结果进 queue 给主线程）。"""
        n = 0
        while not stop_ev.is_set() and n < secs:
            ms = S.ping_ms(host, timeout_ms=1000, tries=1)
            q.put((n, ms))
            n += 1
            stop_ev.wait(1.0)
        q.put((n, "__done__"))

    def _lt_drain(self):
        done = False
        while True:
            try:
                n, ms = self._lt_q.get_nowait()
            except queue.Empty:
                break
            if ms == "__done__":
                done = True
                continue
            self._lt_samples.append(ms)
            self.lt_spark.push(ms if isinstance(ms, (int, float)) else 0)

        def _m(v):
            return ("%.1f" % v) if isinstance(v, (int, float)) else "—"

        if done:
            self._lt_timer.stop()
            self._lt_stop = None
            self.btn_lt.setText("开始长测")
            st = S.net_longtest_stats(self._lt_samples)
            self.lt_stat.setText(
                "已测 %d 次 · 丢包 %s · 平均 %s ms · P95 %s ms · 最大 %s ms · 抖动 %s ms · 评级 %s"
                % (st["sent"],
                   ("%.1f%%" % st["loss"]) if st["loss"] is not None else "—",
                   _m(st["avg"]), _m(st["p95"]), _m(st["max"]), _m(st["jitter"]),
                   st["grade"]))
            self.lt_res.setText("%s\n%s" % (st["verdict"], st["advice"]))
            self.lt_res.setVisible(True)
            return
        if self._lt_samples:
            st = S.net_longtest_stats(self._lt_samples)
            self.lt_stat.setText(
                "长测中… 已测 %d 次 · 丢包 %s · 平均 %s ms · 抖动 %s ms"
                % (st["sent"],
                   ("%.1f%%" % st["loss"]) if st["loss"] is not None else "—",
                   _m(st["avg"]), _m(st["jitter"])))

    def lt_export(self):
        if not self._lt_samples:
            return warn(self, "还没有长测数据", "先跑一次长测再导出。")
        from PySide6.QtWidgets import QFileDialog
        import csv
        default = "网络长测_%s.csv" % time.strftime("%Y%m%d_%H%M%S")
        path, _ = QFileDialog.getSaveFileName(self, "导出长测 CSV", default,
                                              "CSV 文件 (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["序号", "延迟ms（空=丢包）"])
                for i, ms in enumerate(self._lt_samples):
                    w.writerow([i + 1, "" if ms is None
                                else round(float(ms), 1)])
            info(self, "已导出到：\n%s" % path)
        except OSError as e:
            warn(self, "导出失败", str(e))
