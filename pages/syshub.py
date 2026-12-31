# -*- coding: utf-8 -*-
"""系统调试（大类入口）：把「调系统 + 留后路 + 回退 + 修复」收成一摞。

2026-12-31 用户反馈：「调系统优化时，创建快照却在另一个菜单里」——
把原来散在侧栏的 5 个系统调试页收进本页（子页仍在 NAV 里，只是不进侧栏）：

  · 系统优化（optimize）      — 146 项注册表 / 服务开关
  · 系统快照（snapshot）      — 服务 / 启动项 / 计划任务禁用状态 + 电源计划 时间点
  · 撤销中心（undocenter）    — 按批次回退历史写操作
  · 系统修复（sysrepair）     — 更新 / 系统文件 / 打印·网络·字体·关联 修复
  · 一键体检（healthcheck）   — 健康度评分与问题清单

子页通过 HUB_OF（app.py）挂回本页：侧栏高亮停在「系统调试」，
进入后顶栏出现「← 返回系统调试」，面包屑为「系统调试 › 页名」。
"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QVBoxLayout, QWidget)

import theme as T
import ui_icons as _UI
from ui_base import Page
from ui_kit import notice

# (页 key, 图标 key, 名称, 一句话说明, 底部小字)
TILES = (
    ("optimize", "gear", "系统优化",
     "146 项注册表 / 服务开关，按大类勾选后应用",
     "应用前自动还原点（24 小时内只建一个）· 可按项还原默认"),
    ("snapshot", "goal", "系统快照",
     "把服务 / 启动项 / 计划任务的禁用状态 + 电源计划存成时间点",
     "回滚前二次确认 · 逐项回读复核"),
    ("undocenter", "update", "撤销中心",
     "按批次查看并回退历史写操作（优化 / 清理 / 改名 / 卸载…）",
     "一次应用 = 一个批次 · 不可还原的如实标出"),
    ("sysrepair", "system", "系统修复",
     "更新修复 / DISM→SFC / 打印·音频·网络·字体·文件关联修复",
     "逐项回读复核 · 需要重启的会注明"),
    ("healthcheck", "probe", "一键体检",
     "系统健康度评分与问题清单（磁盘 / 启动 / 垃圾 / 网络 / 安全）",
     "只读检查 · 修复前二次确认"),
)

_TINT = {
    "optimize": "OK",
    "snapshot": "OK",
    "undocenter": "WARN",
    "sysrepair": "WARN",
    "healthcheck": "OK",
}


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


class SysHubPage(Page):
    """「系统调试」大类：一行三格（响应式 3 / 2 / 1 列）。"""
    title = "系统调试"
    TILES = TILES          # 类属性入口（审计 / 测试读它，与 hub 的 TOOLS 同款）

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addWidget(notice(
            "系统调优、留后路、回退、修复都在这一页：点格子进入。"
            "改系统前先到「系统快照」存一个时间点；优化项写错了用「撤销中心」按批次退回。",
            "info"))

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._hub_grid = grid
        self._hub_cards = []
        self._hub_cols = 3
        for i, (key, icon, name, desc, foot) in enumerate(TILES):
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
        pm = _icon_pix(icon, 22, self.win, _TINT.get(key))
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
        # 与 hub 页同样的既有写法：直接挂 mousePressEvent
        f.mousePressEvent = lambda _e, k=key: self.win.goto(k)
        f.setToolTip("点击进入「%s」" % name)
        return f

    def resizeEvent(self, e):
        super().resizeEvent(e)
        t = getattr(self, "_rl_timer", None)
        if t is None:
            t = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(120)          # 防抖：启动时宽度连跳，等布局稳定再算列数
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
