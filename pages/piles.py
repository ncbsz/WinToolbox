# -*- coding: utf-8 -*-
"""四个「一摞」大类页（2026-12-31 侧栏收拢方案）：
  硬件与性能 hardhub / 网络 nethub / 系统与安全 safehub / 软件与启动 apphub。

与「系统调试」pages/syshub.py 完全同款：一行三格卡片（3 / 2 / 1 列响应式），
点卡进子页；子页留在 NAV 但进 HIDDEN_NAV（侧栏只露大类一项），
HUB_OF（app.py）把子页挂回大类（顶栏「← 返回 X」/ 面包屑「X › 页名」/ 侧栏高亮）。
卡片 objectName 沿用 hub 页的 HubCard/HubTitle/HubDesc/HubFt/HubIcon/CatArrow，
直接吃现有 QSS，不新增样式。
"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QVBoxLayout)

import theme as T
import ui_icons as _UI
from ui_base import Page
from ui_kit import notice


def _icon_pix(name, size, win, tint):
    """图标 key → 按主题着色的 QPixmap；不是自绘 key 就返回 None（退回文字）。"""
    try:
        if name not in _UI._DRAW:
            return None
        dark = bool(getattr(win, "dark", True))
        pal = T.palette(dark) or {}
        col = pal.get(tint) or pal.get("TEXT2") or "#c9d1dc"
        return _UI.pixmap(name, col, size, 2.0)
    except Exception:
        return None


class _PilePage(Page):
    """一摞卡片页基类：子类给 title / TILES / _TINT 即可。"""
    title = "一摞"
    TILES = ()
    _TINT = {}

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addWidget(notice(self.NOTICE, "info"))

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._hub_grid = grid
        self._hub_cards = []
        self._hub_cols = 3
        for i, (key, icon, name, desc, foot) in enumerate(self.TILES):
            c = self._tile(key, icon, name, desc, foot)
            self._hub_cards.append(c)
            grid.addWidget(c, i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        root.addLayout(grid)
        root.addStretch(1)

    def _tile(self, key, icon, name, desc, foot):
        f = QFrame()
        f.setObjectName("HubCard")
        f.setCursor(Qt.PointingHandCursor)
        f.setMinimumHeight(116)
        v = QVBoxLayout(f)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        ic = QLabel()
        ic.setObjectName("HubIcon")
        pm = _icon_pix(icon, 22, self.win, self._TINT.get(key))
        if pm is not None:
            ic.setPixmap(pm)
        else:
            ic.setText(icon)
        top.addWidget(ic)
        t = QLabel(name)
        t.setObjectName("HubTitle")
        top.addWidget(t)
        top.addStretch(1)
        ar = QLabel("\u203a")
        ar.setObjectName("CatArrow")
        top.addWidget(ar)
        v.addLayout(top)
        d = QLabel(desc)
        d.setObjectName("HubDesc")
        d.setWordWrap(True)
        v.addWidget(d)
        v.addStretch(1)
        ft = QLabel(foot)
        ft.setObjectName("HubFt")
        ft.setWordWrap(True)
        v.addWidget(ft)
        f.mousePressEvent = lambda _e, k=key: self.win.goto(k)
        f.setToolTip("点击进入「%s」" % name)
        return f

    def resizeEvent(self, e):
        super().resizeEvent(e)
        t = getattr(self, "_rl_timer", None)
        if t is None:
            t = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(120)
            t.timeout.connect(self._relayout)
            self._rl_timer = t
        t.start()

    def _relayout(self):
        w = self.width()
        if w <= 0:
            return
        _sc = getattr(self.win, "scale", 1.0) or 1.0
        if w < int(760 * _sc):
            cols = 1
        elif w < int(1130 * _sc):
            cols = 2
        else:
            cols = 3
        if cols == getattr(self, "_hub_cols", 0):
            return
        self._hub_cols = cols
        for i, c in enumerate(getattr(self, "_hub_cards", [])):
            try:
                self._hub_grid.removeWidget(c)
                self._hub_grid.addWidget(c, i // cols, i % cols)
            except (RuntimeError, AttributeError):
                return
        for cc in range(3):
            self._hub_grid.setColumnStretch(cc, 1 if cc < cols else 0)


class HardHubPage(_PilePage):
    title = "硬件与性能"
    NOTICE = "CPU / 电源 / 显卡 / 内存 / 验机 / OEM / 悬浮窗 都在这摞；点格子进入，返回点顶栏「← 返回硬件与性能」。"
    TILES = (
        ("cputune", "gear", "CPU 调试",
         "大小核调度、进程亲和与优先级",
         "写前记录原值 · 可还原"),
        ("power", "power", "电源管理",
         "电源计划切换、处理器状态、.pow 导入",
         "切换计划即时生效 · 改参数需管理员"),
        ("gpu", "gpu", "显卡伪装",
         "修改显卡显示名称并重启显卡",
         "写前备份原名 · 免重启生效"),
        ("performance", "memory", "内存与性能",
         "进程列表实时刷新与内存整理",
         "只读监测 · 整理才写系统"),
        ("inspect", "goal", "一键验机",
         "硬件核对 + 电池健康 + 三档结论报告",
         "只读 · 可导出 HTML / Markdown"),
        ("oem", "system", "OEM 信息",
         "修改系统属性里的制造商 / 型号 / Logo",
         "JSON + .reg 双备份可还原"),
        ("float", "sliders", "桌面悬浮窗",
         "悬浮窗位置、置顶、透明度与显示项",
         "设置页 · 托盘菜单可开关悬浮窗"),
    )
    _TINT = {"cputune": "ACCENT_CPU", "power": "WARN", "gpu": "ACCENT_GPU",
             "performance": "ACCENT_MEM", "inspect": "OK", "oem": "ACCENT_GPU",
             "float": "OK"}


class NetHubPage(_PilePage):
    title = "网络"
    NOTICE = "网络修复 / 网络信息 / DNS 检测 / 端口与连接 都在这摞；改网络配置前建议先在「系统调试 → 系统快照」留时间点。"
    TILES = (
        ("network", "network", "网络修复",
         "网卡 / DNS / 路由 / 代理 诊断与修复",
         "改前备份原值 · 逐项回读复核"),
        ("netinfo", "overview", "网络信息",
         "网卡 IP / 网关 / DNS、路由表与收发统计",
         "只读快照 · 可整页复制"),
        ("dns", "search", "DNS 检测",
         "对比 DNS 服务器延迟与可用性",
         "DoH 探测 · 只读"),
        ("ports", "ports", "端口与连接",
         "查看监听端口与占用进程",
         "可结束进程 · 关键系统进程拒绝"),
    )
    _TINT = {"network": "ACCENT_NET", "netinfo": "ACCENT_NET",
             "dns": "ACCENT_NET", "ports": "ACCENT_NET"}


class SafeHubPage(_PilePage):
    title = "系统与安全"
    NOTICE = "反作弊 / 剪贴板历史 / 磁盘工具 / 功能自检 都在这摞；这里多数是只读或可还原的擦边工具，动手前看清说明。"
    TILES = (
        ("anticheat", "policies", "反作弊",
         "关闭 / 恢复 / 彻底卸载 EAC、BattlEye、Vanguard、ACE 等",
         "身份核验 · 卸载进隔离区可再删"),
        ("clipboard", "clipboard", "剪贴板历史",
         "记录工具运行期间复制的文本，可搜索、固定、回填",
         "只存本机 · 可单条删 / 清空"),
        ("tools", "tools", "磁盘工具",
         "空文件夹 / 重复文件 / 磁盘占用 / 文件粉碎",
         "先预览再清理 · 粉碎不可恢复"),
        ("probe", "probe", "功能自检",
         "探测每项功能在本机是否可用",
         "只读 · 不写系统"),
    )
    _TINT = {"anticheat": "ERR", "clipboard": "OK", "tools": "ACCENT_DISK",
             "probe": "OK"}


class AppHubPage(_PilePage):
    title = "软件与启动"
    NOTICE = "软件管理 / 启动与服务 都在这摞；卸载软件、改启动项前都会先出清单再让你勾。"
    TILES = (
        ("software", "software", "软件管理",
         "卸载软件、预装应用、安装监视与残留清理",
         "卸载前确认 · 残留可清"),
        ("startup", "startup", "启动与服务",
         "管理开机自启、Windows 服务与计划任务",
         "启动项等级标注 · 停用记快照可还原"),
    )
    _TINT = {"software": "ACCENT_MEM", "startup": "ACCENT_MEM"}
