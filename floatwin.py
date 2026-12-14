# -*- coding: utf-8 -*-
"""桌面悬浮状态窗：CPU / 内存 / 网络 / 温度（无边框、置顶、可拖动）。

设计约束（用户明确要求：不接受为此多占系统资源）：
- **不新起采样线程**：数据全部来自 server 侧已有的带缓存函数
  （cpu_percent / mem_status / perf_stats / net_info），与主界面同一条节奏；
- **隐藏即停**：窗口不可见时 QTimer 停掉，不留常驻空转；
- 网络速率 2 秒取一次（net_info 要枚举网卡，比 CPU/内存重），其余每秒；
- 开关与位置存 `win.settings`（float_on / float_pos）。
"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu,
                               QVBoxLayout, QWidget)

import server as S
import theme as T
from ui_base import Tasks, settings_save
from ui_kit import style_menu


class FloatMonitor(QWidget):
    """悬浮窗本体。主窗口持有唯一实例（win._float），不要重复 new。"""

    _ROWS = (("cpu", "CPU"), ("mem", "内存"), ("net", "网络"), ("temp", "温度"))

    def __init__(self, win):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool
                         | Qt.WindowStaysOnTopHint)
        self.win = win
        self._drag = None
        self._busy = False
        self._tick_i = 0
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("悬浮监控")
        self.setToolTip("双击打开主界面 · 右键更多\nCPU / 内存 / 网速（Mbps）/ 温度（CPU / GPU）")
        self.setFixedWidth(198)

        body = QFrame(self)
        body.setObjectName("FloatBody")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(4)

        self.vals = {}
        for key, text in self._ROWS:
            row = QHBoxLayout()
            row.setSpacing(10)
            lb_k = QLabel(text)
            lb_k.setObjectName("FloatKey")
            lb_v = QLabel("…")      # 首帧取数要 2~3 秒（PDH 冷启动），先占位
            lb_v.setObjectName("FloatVal")
            lb_v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(lb_k)
            row.addStretch(1)
            row.addWidget(lb_v)
            lay.addLayout(row)
            self.vals[key] = lb_v

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)

        self.apply_theme()
        self._restore_pos()

    # ---------------------------------------------------------------- 外观
    def apply_theme(self):
        """主题切换时由主窗口调用（QSS 重画，不重建控件）。"""
        dark = bool(getattr(self.win, "dark", False))
        bg = T.get_color("CARD", dark)
        bd = T.get_color("BLUE_SOFT", dark)
        tx = T.get_color("TEXT", dark)
        t3 = T.get_color("TEXT3", dark)
        self.setStyleSheet(
            "QFrame#FloatBody{background:%s;border:1px solid %s;border-radius:10px;}"
            "QLabel#FloatKey{color:%s;font-size:11px;background:transparent;border:none;}"
            "QLabel#FloatVal{color:%s;font-size:12px;font-weight:600;"
            "background:transparent;border:none;}" % (bg, bd, t3, tx))

    # ---------------------------------------------------------------- 位置
    def _restore_pos(self):
        pos = (self.win.settings or {}).get("float_pos")
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            try:
                self.move(int(pos[0]), int(pos[1]))
                return
            except Exception:
                pass
        scr = QApplication.primaryScreen().availableGeometry()
        self.adjustSize()
        self.move(scr.right() - self.width() - 24,
                  scr.bottom() - self.height() - 24)

    def _save_pos(self):
        try:
            self.win.settings["float_pos"] = [self.x(), self.y()]
            settings_save(self.win.settings)
        except Exception:
            pass

    # ---------------------------------------------------------------- 数据
    def refresh(self):
        if self._busy or not self.isVisible():
            return
        self._busy = True
        self._tick_i += 1
        want_net = (self._tick_i % 2 == 1)          # 网络 2 秒一次

        def work():
            out = {"cpu": None, "mem": None, "temp": None, "net": None}
            try:
                out["cpu"] = S.cpu_percent()
            except Exception:
                pass
            try:
                out["mem"] = int(S.mem_status().dwMemoryLoad)
            except Exception:
                pass
            try:
                p = S.perf_stats() or {}
                out["temp"] = (p.get("cpu_temp"), p.get("gpu_temp"))
            except Exception:
                pass
            if want_net:
                try:
                    items = (S.net_info() or {}).get("items") or []
                    cur = next((x for x in items if x.get("up")), None) \
                        or (items[0] if items else None)
                    out["net"] = cur
                except Exception:
                    pass
            return out

        Tasks.run(self, work, self._got,
                  on_fail=lambda _m: setattr(self, "_busy", False))

    def _got(self, d):
        self._busy = False
        d = d or {}
        c = d.get("cpu")
        self.vals["cpu"].setText("—" if c is None else "%.0f%%" % c)
        m = d.get("mem")
        self.vals["mem"].setText("—" if m is None else "%d%%" % m)

        net = d.get("net")
        if net is not None:
            rx = net.get("rx_mbps")
            tx = net.get("tx_mbps")
            if rx is None and tx is None:
                self.vals["net"].setText("—")
            else:
                self.vals["net"].setText("↓%.1f ↑%.1fM" % (rx or 0, tx or 0))

        tc, tg = d.get("temp") or (None, None)
        parts = []
        if tc is not None:
            parts.append("%.0f°" % tc)
        if tg is not None:
            parts.append("%.0f°" % tg)
        self.vals["temp"].setText(" / ".join(parts) if parts else "—")
        self.vals["temp"].setToolTip("CPU%s" % (" / GPU" if tg is not None else "")
                                    if tc is not None else "读不到温度（需管理员）")

    # ---------------------------------------------------------------- 显隐
    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start()
        self.refresh()

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def show_monitor(self, remember=True):
        self.show()
        self.raise_()
        if remember:
            self.win.settings["float_on"] = True
            try:
                settings_save(self.win.settings)
            except Exception:
                pass
            sync = getattr(self.win, "_sync_float_act", None)
            if callable(sync):
                sync()

    def hide_monitor(self, remember=True):
        self.hide()
        if remember:
            self.win.settings["float_on"] = False
            try:
                settings_save(self.win.settings)
            except Exception:
                pass
            sync = getattr(self.win, "_sync_float_act", None)
            if callable(sync):
                sync()

    # ---------------------------------------------------------------- 交互
    def _open_main(self):
        win = self.win
        win.showNormal()
        win.raise_()
        win.activateWindow()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag is not None and (e.buttons() & Qt.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self._save_pos()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._open_main()
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.addAction("打开主界面", self._open_main)
        m.addAction("立即刷新", self.refresh)
        m.addSeparator()
        m.addAction("隐藏（托盘菜单可再打开）", self.hide_monitor)
        try:
            style_menu(m, bool(getattr(self.win, "dark", False)))
        except Exception:
            pass
        m.exec(e.globalPos())
