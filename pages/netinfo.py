# -*- coding: utf-8 -*-
"""网络信息页（从 app.py 拆出后新增）。

排查网络时最想知道的事：**有几张卡、各自什么 IP、走哪条网关路由、DNS 是谁、
收发有没有出错**。本页把这些一次性摊开，全部只读，不改任何配置。

数据源：server.net_full_info()（一次系统查询 + 注册表读代理）。
"""

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QTableWidgetItem)

import theme as T
import server as S
from ui_base import Page, Tasks, warn, copy_text
from ui_kit import (btn, card, notice, pill, make_table, fill_table, fmt_bytes)

_MEDIA_CN = {
    # Get-NetAdapter.InterfaceType 在部分系统上返回数字（IF_TYPE 常量）
    "6": "以太网", "71": "无线", "23": "拨号", "24": "环回", "131": "隧道",
    "802.3": "以太网", "Ethernet": "以太网",
    "Native 802.11": "无线", "Wireless": "无线", "Wireless80211": "无线",
    "Loopback": "环回", "Tunnel": "隧道", "Ppp": "拨号",
}


def _link_txt(bps):
    """链路速率：bps → 1.0 Gbps / 100 Mbps / 2.5 Gbps。"""
    try:
        bps = int(bps)
    except (TypeError, ValueError):
        return "—"
    if bps <= 0:
        return "—"
    if bps >= 1_000_000_000:
        return "%.1f Gbps" % (bps / 1e9)
    if bps >= 1_000_000:
        return "%.0f Mbps" % (bps / 1e6)
    return "%d bps" % bps


class NetInfoPage(Page):
    """网络信息：适配器 / IP / 网关 / DNS / 路由 / 收发统计，一屏看全。"""

    title = "网络信息"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(10)
        self.data = {}

        root.addWidget(notice(
            "本页是<b>只读快照</b>：列出全部网卡及其 IP / 网关 / DNS、系统路由表和收发统计。\n"
            "排查用：上不了网先看<b>网关有没有</b>、DNS 是不是空的、路由表里默认路由指向哪张卡。"
            "（要改配置请到「网络修复」页或系统设置）", "info"))

        bar = QHBoxLayout(); bar.setSpacing(8)
        bar.addWidget(QLabel("网络信息"))
        bar.addStretch(1)
        self.n_pill = pill("—", "")
        bar.addWidget(self.n_pill)
        bar.addWidget(btn("复制为文本", on_click=self.copy_all))
        bar.addWidget(btn("刷新", "Primary", on_click=self.reload))
        root.addLayout(bar)

        # ---- 适配器与 IP ----
        c1, v1 = card("网络适配器与 IP")
        self.t_ad = make_table(["网卡", "状态", "类型", "链路速率", "MAC",
                                "IPv4", "IPv6", "网关", "DNS"], sortable=True)
        self.t_ad.set_empty_text("点「刷新」读取网卡信息")
        v1.addWidget(self.t_ad)
        root.addWidget(c1, 1)

        # ---- 路由表 ----
        c2, v2 = card("路由表")
        self.t_rt = make_table(["目标", "下一跳", "接口", "跃点"], sortable=True)
        self.t_rt.set_empty_text("暂无路由记录")
        v2.addWidget(self.t_rt)
        root.addWidget(c2, 1)

        # ---- 收发统计 + 代理 ----
        c3, v3 = card("收发统计 / 代理")
        self.t_st = make_table(["网卡", "已接收", "已发送", "接收错误", "发送错误"],
                               sortable=True)
        self.t_st.set_empty_text("暂无统计")
        v3.addWidget(self.t_st)
        self.lb_proxy = QLabel("代理：—")
        self.lb_proxy.setObjectName("Muted")
        v3.addWidget(self.lb_proxy)
        root.addWidget(c3, 1)

        self.timer = None
        self.reload()

    # ---- 数据 ----
    def refresh(self):
        """Page 基类约定：进入页面时调用。"""
        self.reload()

    def reload(self):
        self.n_pill.setText("读取中…")
        self.win.busy("正在读取网络信息…")
        Tasks.run(self, S.net_full_info,
                  lambda r: (self.win.idle(), self._got(r))[1],
                  on_fail=lambda m: (self.win.idle(),
                                     self.n_pill.setText("读取失败"),
                                     warn(self, m))[2])

    def copy_all(self):
        """把三张表拼成纯文本放剪贴板（排查时直接贴给别人看）。"""
        def dump(title, table, head):
            lines = [title, "\t".join(head)]
            for r in range(table.rowCount()):
                cells = []
                for c in range(table.columnCount()):
                    it = table.item(r, c)
                    cells.append((it.text() if it is not None else "").replace("\t", " "))
                lines.append("\t".join(cells))
            return "\n".join(lines)

        txt = "\n\n".join([
            dump("=== 网络适配器与 IP ===", self.t_ad,
                 ["网卡", "状态", "类型", "链路速率", "MAC", "IPv4", "IPv6", "网关", "DNS"]),
            dump("=== 路由表 ===", self.t_rt, ["目标", "下一跳", "接口", "跃点"]),
            dump("=== 收发统计 ===", self.t_st,
                 ["网卡", "已接收", "已发送", "接收错误", "发送错误"]),
            self.lb_proxy.text(),
        ])
        copy_text(txt)

    def _got(self, r):
        r = r or {}
        self.data = r
        adps = r.get("adapters") or []
        ips = r.get("ips") or []
        dns = r.get("dns") or []
        routes = r.get("routes") or []
        stats = r.get("stats") or []
        proxy = r.get("proxy") or {}

        if r.get("err"):
            self.n_pill.setText("读取失败")
            for t in (self.t_ad, self.t_rt, self.t_st):
                t.setRowCount(0)
            self.lb_proxy.setText("代理：读取失败 —— %s" % r["err"])
            return

        # IPv4 / IPv6 / DNS 按接口聚合
        v4, v6, dns4, dns6 = {}, {}, {}, {}
        for x in ips:
            _ix = x.get("ifindex")
            addr = "%s/%s" % (x.get("addr"), x.get("prefix"))
            (v4 if x.get("family") == "IPv4" else v6).setdefault(_ix, []).append(addr)
        for x in dns:
            _ix = x.get("ifindex")
            (dns4 if x.get("family") == "IPv4" else dns6).setdefault(
                _ix, []).extend(x.get("servers") or [])
        # 网关：默认路由（0.0.0.0/0、::/0）的下一跳
        gw4, gw6 = {}, {}
        for x in routes:
            d = x.get("dest") or ""
            if d.startswith("0.0.0.0/0"):
                gw4[x.get("ifindex")] = x.get("gw") or ""
            elif d.startswith("::/0"):
                gw6[x.get("ifindex")] = x.get("gw") or ""
        name_of = {a.get("ifindex"): a.get("name") or "—" for a in adps}

        rows = []
        for a in adps:
            ix = a.get("ifindex")
            rows.append([
                a.get("name") or "—",
                a.get("status") or "—",
                _MEDIA_CN.get(a.get("media") or "", a.get("media") or "—"),
                _link_txt(a.get("link_bps")),
                a.get("mac") or "—",
                "  ".join(v4.get(ix) or []) or "—",
                "  ".join(v6.get(ix) or []) or "—",
                gw4.get(ix) or gw6.get(ix) or "—",
                "  ".join(dns4.get(ix) or dns6.get(ix) or []) or "—",
            ])
        fill_table(self.t_ad, rows)
        self.t_ad.setColumnWidth(0, 150)
        self.t_ad.setColumnWidth(2, 70)
        self.t_ad.setColumnWidth(3, 82)
        self.t_ad.setColumnWidth(4, 130)
        for c in (5, 6, 7, 8):
            self.t_ad.setColumnWidth(c, 150)

        rt_rows = [[x.get("dest") or "—", x.get("gw") or "—",
                    name_of.get(x.get("ifindex")) or str(x.get("ifindex") or "—"),
                    str(x.get("metric") or 0)]
                   for x in sorted(routes, key=lambda y: (y.get("ifindex") or 0,
                                                          y.get("metric") or 0))]
        fill_table(self.t_rt, rt_rows)
        self.t_rt.setColumnWidth(0, 200)
        self.t_rt.setColumnWidth(1, 160)
        self.t_rt.setColumnWidth(2, 150)

        st_rows = [[x.get("name") or "—", fmt_bytes(x.get("rx") or 0),
                    fmt_bytes(x.get("tx") or 0), str(x.get("rx_err") or 0),
                    str(x.get("tx_err") or 0)] for x in stats]
        fill_table(self.t_st, st_rows)
        self.t_st.setColumnWidth(0, 180)

        on = "已启用" if proxy.get("on") else "未启用"
        srv = ("　服务器：%s" % proxy["server"]) if proxy.get("server") else ""
        self.lb_proxy.setText("系统代理：%s%s" % (on, srv))
        self.n_pill.setText("%d 网卡 / %d 路由" % (len(adps), len(routes)))
