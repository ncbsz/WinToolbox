# -*- coding: utf-8 -*-
"""桌面悬浮状态窗：CPU / 主频 / 内存 / GPU / 显存 / 磁盘 / 网络。

设计约束（用户明确要求：不接受为此多占系统资源）：
- **不新起采样线程**：数据全部来自 server 侧缓存函数
  （cpu_percent / cpu_freq_mhz / mem_status / perf_stats / gpu_nv_extra / net_info），
  与主界面同一条节奏；
- **隐藏即停**：窗口不可见时 QTimer 停掉，不留常驻空转；
- 分层节奏：主指标 1s；网络 / 磁盘 2s；显存/功耗走 server 侧 5s 缓存；
- 逐项独立 try：某一项读不到只影响自己（显示「—」），不影响其它行；
- 开关与位置存 `win.settings`（float_on / float_pos）。

口径参考 PerfOverlay（桌面性能检测）：读不到返回 None 而不是 0、单项失败不整体降级。
"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu,
                               QVBoxLayout, QWidget)

import server as S
import theme as T
from ui_base import Tasks, settings_save
from ui_kit import style_menu

_GB = 1073741824.0


class FloatMonitor(QWidget):
    """悬浮窗本体。主窗口持有唯一实例（win._float），不要重复 new。"""

    # (key, 行标签, tooltip)
    _ROWS = (("cpu", "CPU", "占用 / 温度"),
             ("mhz", "主频", "当前主频（标称频率 × 性能百分比）"),
             ("mem", "内存", "占用 / 已用·总量"),
             ("gpu", "GPU", "占用 / 温度"),
             ("vram", "显存", "已用 / 总量（NVIDIA）"),
             ("disk", "磁盘", "全盘读 / 写 MB/s"),
             ("net", "网络", "下行 / 上行 Mbps"))

    def __init__(self, win):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool
                         | Qt.WindowStaysOnTopHint)
        self.win = win
        self._drag = None
        self._busy = False
        self._tick_i = 0
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("悬浮监控")
        self.setToolTip("双击打开主界面 · 右键更多")
        self.setFixedWidth(226)

        body = QFrame(self)
        body.setObjectName("FloatBody")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(3)

        self.vals = {}
        self.subs = {}
        for key, text, tip in self._ROWS:
            row = QHBoxLayout()
            row.setSpacing(6)
            lb_k = QLabel(text)
            lb_k.setObjectName("FloatKey")
            lb_k.setToolTip(tip)
            lb_v = QLabel("…")          # 首帧要 2~3 秒（PDH 冷启动），先占位
            lb_v.setObjectName("FloatVal")
            lb_v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lb_v.setMinimumWidth(84)
            lb_s = QLabel("")
            lb_s.setObjectName("FloatSub")
            lb_s.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lb_s.setMinimumWidth(54)
            row.addWidget(lb_k)
            row.addStretch(1)
            row.addWidget(lb_v)
            row.addWidget(lb_s)
            lay.addLayout(row)
            self.vals[key] = lb_v
            self.subs[key] = lb_s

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
            "background:transparent;border:none;}"
            "QLabel#FloatSub{color:%s;font-size:10px;background:transparent;border:none;}"
            % (bg, bd, t3, tx, t3))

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
        slow = (self._tick_i % 2 == 1)          # 网络 / 磁盘 2 秒一次

        def work():
            out = {}
            try:
                out["cpu"] = S.cpu_percent()
            except Exception:
                pass
            try:
                out["mhz"] = S.cpu_freq_mhz()
            except Exception:
                pass
            try:
                m = S.mem_status()
                out["mem"] = int(m.dwMemoryLoad)
                out["mem_used_gb"] = (m.ullTotalPhys - m.ullAvailPhys) / _GB
                out["mem_total_gb"] = m.ullTotalPhys / _GB
            except Exception:
                pass
            try:
                p = S.perf_stats() or {}
                out["cpu_temp"] = p.get("cpu_temp")
                out["gpu"] = p.get("gpu")
                out["gpu_temp"] = p.get("gpu_temp")
                # 磁盘读写：disks 已在 perf_stats 缓存里，取它不额外开销 → 每拍都取
                disks = p.get("disks") or []
                if disks:
                    out["disk_r"] = sum((x.get("read_mbps") or 0.0) for x in disks)
                    out["disk_w"] = sum((x.get("write_mbps") or 0.0) for x in disks)
            except Exception:
                pass
            try:
                nv = S.gpu_nv_extra()
                if nv:
                    out["vram_used_mb"] = nv.get("mem_used_mb")
                    out["vram_total_mb"] = nv.get("mem_total_mb")
            except Exception:
                pass
            if slow:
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

        def g(key):
            return d.get(key)

        def pct(v):
            return "—" if v is None else "%.0f%%" % v

        # CPU 占用 + 温度
        self.vals["cpu"].setText(pct(g("cpu")))
        ct = g("cpu_temp")
        self.subs["cpu"].setText("—" if ct is None else "%.0f°" % ct)

        # 主频
        mhz = g("mhz")
        self.vals["mhz"].setText("—" if mhz is None else "%.2f GHz" % (mhz / 1000.0))

        # 内存占用 + 已用/总量
        self.vals["mem"].setText(pct(g("mem")))
        mu, mt = g("mem_used_gb"), g("mem_total_gb")
        self.subs["mem"].setText("—" if (mu is None or mt is None)
                                 else "%.0f/%.0fG" % (mu, mt))

        # GPU 占用 + 温度
        self.vals["gpu"].setText(pct(g("gpu")))
        gt = g("gpu_temp")
        self.subs["gpu"].setText("—" if gt is None else "%.0f°" % gt)

        # 显存（N 卡；非 N 卡显示 —）
        vu, vt = g("vram_used_mb"), g("vram_total_mb")
        self.vals["vram"].setText("—" if (vu is None or vt is None)
                                  else "%.1f/%.1fG" % (vu / 1024.0, vt / 1024.0))

        # 磁盘读写（全盘求和，MB/s）。某拍没取到就保留上一次的值，别闪成「—」
        def _mbs(v):
            if v is None:
                return "—"
            if v >= 1024.0:
                return "%.1fG" % (v / 1024.0)
            if v >= 100.0:
                return "%.0f" % v
            return "%.1f" % v

        dr, dw = g("disk_r"), g("disk_w")
        if not (dr is None and dw is None):
            self.vals["disk"].setText("R%s W%s" % (_mbs(dr), _mbs(dw)))

        # 网络（2 秒一拍；没取到也保留上一次）
        net = g("net")
        if net is not None:
            rx, tx = net.get("rx_mbps"), net.get("tx_mbps")
            if not (rx is None and tx is None):
                self.vals["net"].setText("↓%.1f ↑%.1f" % (rx or 0.0, tx or 0.0))
        elif self.vals["net"].text() == "…":
            self.vals["net"].setText("—")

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
