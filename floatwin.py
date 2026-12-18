# -*- coding: utf-8 -*-
"""桌面悬浮状态窗：CPU / 主频 / 内存 / GPU / 显存 / 磁盘 / 网络 / 功率 / 电压 / 风扇 / 运行时长 / 系统盘。

设计约束（用户明确要求：不接受为此多占系统资源）：
- **不新起采样线程**：数据全部来自 server 侧缓存函数
  （cpu_percent / cpu_freq_mhz / mem_status / perf_stats / gpu_nv_extra /
  cpu_voltage / net_info / disks / uptime_seconds），
  与主界面同一条节奏；
- **隐藏即停**：窗口不可见时 QTimer 停掉，不留常驻空转；
- 分层节奏：主指标 1s；网络 2s；显存/功耗走 server 侧 5s 缓存；电压 30s 缓存；
- 逐项独立 try：某一项读不到只影响自己（显示「—」），不影响其它行；
- 开关与位置存 `win.settings`（float_on / float_pos / float_mode /
  float_rows / float_opacity / float_bg（背景不透明度，0=纯透明挂件）/
  float_top / float_corner）。

口径参考 PerfOverlay（桌面性能检测）：读不到返回 None 而不是 0、单项失败不整体降级。
"""
import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QMenu, QVBoxLayout, QWidget)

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
             ("net", "网络", "下行 / 上行 Mbps"),
             ("power", "功率", "显卡功耗 / 上限（NVIDIA power.draw；读不到显示 —）"),
             ("volt", "电压", "CPU 电压（WMI CurrentVoltage；不支持显示 —）"),
             ("fan", "风扇", "显卡风扇转速 %（NVIDIA fan.speed；笔记本常不可读）"),
             ("uptime", "运行时长", "系统已运行时间"),
             ("diskfree", "系统盘", "系统盘可用 / 总量"))
    _ALL_KEYS = tuple(k for k, _t, _p in _ROWS)

    def __init__(self, win):
        st = win.settings or {}
        self._top = bool(st.get("float_top", True))     # 是否置顶（默认置顶）
        _c = st.get("float_corner") or ""
        self._corner = _c if _c in ("tl", "tr", "bl", "br") else ""
        _flags = Qt.FramelessWindowHint | Qt.Tool
        if self._top:
            _flags |= Qt.WindowStaysOnTopHint
        super().__init__(None, _flags)
        self.win = win
        self._drag = None
        self._busy = False
        self._tick_i = 0
        self._mode = st.get("float_mode") or "v"        # v=纵向 h=横向
        rows = st.get("float_rows")
        self._on = set(rows) & set(self._ALL_KEYS) if rows else set(self._ALL_KEYS)
        if not self._on:                                 # 全关会只剩空框，强制留一项
            self._on = {"cpu"}
        self._shown = {}
        self._last = {}
        self._labels = {k: t for k, t, _p in self._ROWS}

        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("悬浮监控")
        self.setToolTip("双击打开主界面 · Ctrl+滚轮调透明度 · 右键更多")

        self._body = QFrame(self)
        self._body.setObjectName("FloatBody")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._body)
        self._body_lay = QVBoxLayout(self._body)
        self._body_lay.setContentsMargins(12, 8, 12, 8)
        self._body_lay.setSpacing(3)

        self.vals = {}
        self.subs = {}
        self._rebuild()

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)

        self.apply_theme()
        try:
            op = float((win.settings or {}).get("float_opacity") or 0.96)
        except Exception:
            op = 0.96
        self.setWindowOpacity(max(0.4, min(1.0, op)))
        self._restore_pos()

    # ---------------------------------------------------------------- 布局
    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
                continue
            sub = it.layout()
            if sub is not None:
                self._clear_layout(sub)

    def _rebuild(self):
        """按当前模式（纵向/横向）与可见项重建内容区。"""
        self._clear_layout(self._body_lay)
        self.vals, self.subs = {}, {}
        visible = [r for r in self._ROWS if r[0] in self._on]

        if self._mode == "h":
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(6)
            for i, (key, text, tip) in enumerate(visible):
                cell = QWidget()
                cv = QVBoxLayout(cell)
                cv.setContentsMargins(0, 0, 0, 0)
                cv.setSpacing(1)
                lb_v = QLabel("…")
                lb_v.setObjectName("FloatVal")
                lb_v.setToolTip(tip)
                lb_s = QLabel(text)
                lb_s.setObjectName("FloatSub")
                lb_s.setToolTip(tip)
                cv.addWidget(lb_v)
                cv.addWidget(lb_s)
                # 奇数项时最后一项跨两列，右下角不留半格空白
                if i == len(visible) - 1 and len(visible) % 2 == 1:
                    grid.addWidget(cell, i // 2, 0, 1, 2)
                else:
                    grid.addWidget(cell, i // 2, i % 2)
                self.vals[key] = lb_v
                self.subs[key] = lb_s
            self._body_lay.addLayout(grid)
            self.setFixedWidth(272)
        else:
            for key, text, tip in visible:
                row_w = QWidget()
                row = QHBoxLayout(row_w)
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(6)
                lb_k = QLabel(text)
                lb_k.setObjectName("FloatKey")
                lb_k.setToolTip(tip)
                lb_v = QLabel("…")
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
                self._body_lay.addWidget(row_w)
                self.vals[key] = lb_v
                self.subs[key] = lb_s
            self.setFixedWidth(226)
        # 重建后立刻把上一拍数据铺上，别变回「…」
        if self._last:
            self._render(self._last, raw=True)
        # 尺寸变了（切换布局 / 增减显示项）→ 贴角模式要重新贴回角落
        if getattr(self, "_corner", ""):
            self._snap_to_corner(self._corner)

    def set_mode(self, mode):
        if mode not in ("v", "h") or mode == self._mode:
            return
        self._mode = mode
        self.win.settings["float_mode"] = mode
        self._save_settings()
        self._rebuild()
        self.apply_theme()

    def set_row_on(self, key, on):
        if on:
            self._on.add(key)
        else:
            if len(self._on) <= 1:
                return                                    # 至少留一项
            self._on.discard(key)
        self.win.settings["float_rows"] = [k for k in self._ALL_KEYS if k in self._on]
        self._save_settings()
        self._rebuild()
        self.apply_theme()

    def set_opacity(self, v):
        v = max(0.4, min(1.0, float(v)))
        self.setWindowOpacity(v)
        self.win.settings["float_opacity"] = round(v, 2)
        self._save_settings()

    # ---------------------------------------------------------------- 外观
    def _bg_alpha(self):
        """背景不透明度（0~1）。0 = 纯透明（只剩描边白字，像桌面透明挂件）。"""
        try:
            pct = float((self.win.settings or {}).get("float_bg", 100))
        except Exception:
            pct = 100.0
        return max(0.0, min(100.0, pct)) / 100.0

    def set_bg(self, pct):
        """背景不透明度（0~100）。0 = 完全透明（只留文字：白字 + 黑投影）。"""
        try:
            pct = max(0.0, min(100.0, float(pct)))
        except Exception:
            pct = 100.0
        self.win.settings["float_bg"] = int(round(pct))
        self._save_settings()
        self.apply_theme()

    @staticmethod
    def _rgba(hexv, alpha):
        h = str(hexv or "").lstrip("#")
        if len(h) == 8:
            h = h[2:]
        if len(h) != 6:
            return "rgba(0,0,0,%d)" % int(round(alpha * 255))
        try:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            r, g, b = 0, 0, 0
        return "rgba(%d,%d,%d,%d)" % (r, g, b, int(round(alpha * 255)))

    def _apply_shadow(self, on):
        """透明背景时给文字加黑投影（描边感），保证在白/花壁纸上也读得清。"""
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        for lb in self._body.findChildren(QLabel):
            if on:
                if lb.graphicsEffect() is not None:
                    continue
                eff = QGraphicsDropShadowEffect(lb)
                eff.setBlurRadius(5)
                eff.setOffset(1, 1)
                eff.setColor(QColor(0, 0, 0, 200))
                lb.setGraphicsEffect(eff)
            else:
                if lb.graphicsEffect() is not None:
                    lb.setGraphicsEffect(None)

    def apply_theme(self):
        """主题切换 / 背景透明度变化时调用（QSS 重画，不重建控件）。"""
        dark = bool(getattr(self.win, "dark", False))
        a = self._bg_alpha()
        if a <= 0.001:
            body = "background:transparent;border:none;"
        else:
            body = ("background:%s;border:1px solid %s;border-radius:10px;"
                    % (self._rgba(T.get_color("CARD", dark), a),
                       self._rgba(T.get_color("BLUE_SOFT", dark), min(1.0, a + 0.15))))
        # 背景半透明/全透明时文字改成白字 + 黑投影（主题深色字在花壁纸上读不清）
        if a < 0.5:
            tx, t3 = "#FFFFFF", "rgba(255,255,255,224)"
        else:
            tx, t3 = T.get_color("TEXT", dark), T.get_color("TEXT3", dark)
        self.setStyleSheet(
            "QFrame#FloatBody{%s}"
            "QLabel#FloatKey{color:%s;font-size:11px;background:transparent;border:none;}"
            "QLabel#FloatVal{color:%s;font-size:12px;font-weight:600;"
            "background:transparent;border:none;}"
            "QLabel#FloatSub{color:%s;font-size:10px;background:transparent;border:none;}"
            % (body, t3, tx, t3))
        self._apply_shadow(a < 0.5)

    # ---------------------------------------------------------------- 位置
    def _flags(self):
        f = Qt.FramelessWindowHint | Qt.Tool
        if getattr(self, "_top", True):
            f |= Qt.WindowStaysOnTopHint
        return f

    def _avail_geo(self):
        try:
            scr = self.screen() or QApplication.primaryScreen()
            return scr.availableGeometry()
        except Exception:
            return None

    def _snap_to_corner(self, corner=None):
        """贴到屏幕可用区四角（tl / tr / bl / br），留 24px 边距。"""
        corner = corner or self._corner
        if corner not in ("tl", "tr", "bl", "br"):
            return
        geo = self._avail_geo()
        if geo is None:
            return
        self.adjustSize()
        m = 24
        x = (geo.left() + m) if corner in ("tl", "bl") \
            else (geo.right() - self.width() - m + 1)
        y = (geo.top() + m) if corner in ("tl", "tr") \
            else (geo.bottom() - self.height() - m + 1)
        self.move(max(geo.left(), x), max(geo.top(), y))

    def set_corner(self, corner):
        """贴到四角（tl/tr/bl/br）；空串 = 自由拖动（保留当前位置）。"""
        corner = corner if corner in ("tl", "tr", "bl", "br") else ""
        self._corner = corner
        self.win.settings["float_corner"] = corner
        if corner:
            self._snap_to_corner(corner)
            self.win.settings["float_pos"] = [self.x(), self.y()]
        self._save_settings()

    def set_top(self, on):
        """置顶开关（总在最前）。"""
        on = bool(on)
        if on == self._top:
            return
        self._top = on
        self.win.settings["float_top"] = on
        self._save_settings()
        was = self.isVisible()
        self.setWindowFlags(self._flags())
        if was:
            self.show()
            self.raise_()

    def _restore_pos(self):
        if self._corner:
            self._snap_to_corner(self._corner)
            return
        pos = (self.win.settings or {}).get("float_pos")
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            try:
                self.move(int(pos[0]), int(pos[1]))
                return
            except Exception:
                pass
        geo = self._avail_geo()
        if geo is None:
            return
        self.adjustSize()
        self.move(geo.right() - self.width() - 24,
                  geo.bottom() - self.height() - 24)

    def _save_pos(self):
        try:
            # 手动拖过 → 位置模式回到「自由拖动」
            self._corner = ""
            self.win.settings["float_corner"] = ""
            self.win.settings["float_pos"] = [self.x(), self.y()]
            self._save_settings()
        except Exception:
            pass

    def _save_settings(self):
        try:
            settings_save(self.win.settings)
        except Exception:
            pass

    # ---------------------------------------------------------------- 数据
    def refresh(self):
        """分两路并行取数：快数据（CPU/主频/内存）先上屏，慢数据
        （perf_stats 首次 PDH 冷启动可达 2~3s / 网络 1.2s / 显存）后台补齐。
        旧实现串行取 6 个源，首次打开要等 4~5 秒小窗才有数字。"""
        if not self.isVisible():
            return
        self._tick_i += 1
        slow = (self._tick_i % 2 == 1)          # 网络 2 秒一次

        def work_fast():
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
            return out

        def work_slow():
            out = {}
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
            except Exception:
                nv = None
            if nv is not None:
                out["vram_used_mb"] = nv.get("mem_used_mb")
                out["vram_total_mb"] = nv.get("mem_total_mb")
                out["power_w"] = nv.get("power_w")
                out["power_limit_w"] = nv.get("power_limit_w")
                out["fan_pct"] = nv.get("fan_pct")
            else:
                # 无 N 卡 / 驱动不报：显式写 None，界面显示「—」而不是永远「…」
                out["vram_used_mb"] = None
                out["vram_total_mb"] = None
                out["power_w"] = None
                out["fan_pct"] = None
            try:
                out["cpu_volt"] = S.cpu_voltage()
            except Exception:
                out["cpu_volt"] = None
            try:
                out["uptime"] = S.uptime_seconds()
            except Exception:
                pass
            try:
                sysd = (os.environ.get("SystemDrive", "C:") + "\\").upper()
                sd = next((x for x in (S.disks() or [])
                           if str(x.get("drive", "")).upper() == sysd), None)
                if sd:
                    out["disk_free"] = sd.get("free")
                    out["disk_total"] = sd.get("total")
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

        if not getattr(self, "_busy_fast", False):
            self._busy_fast = True
            Tasks.run(self, work_fast, self._part_got_fast,
                      on_fail=lambda _m: setattr(self, "_busy_fast", False))
        if not getattr(self, "_busy_slow", False):
            self._busy_slow = True
            Tasks.run(self, work_slow, self._part_got_slow,
                      on_fail=lambda _m: setattr(self, "_busy_slow", False))

    def _merge(self, d):
        if d:
            self._last.update(d)
        self._render(self._last)

    def _part_got_fast(self, d):
        self._busy_fast = False
        try:
            self._merge(d or {})
        except RuntimeError:
            pass

    def _part_got_slow(self, d):
        self._busy_slow = False
        try:
            self._merge(d or {})
        except RuntimeError:
            pass

    def _got(self, d):
        """兼容旧调用：整包数据回来（一次性合并并渲染）。"""
        self._last = d or {}
        self._render(self._last)
        self._busy_fast = self._busy_slow = False

    @staticmethod
    def _mbs(v):
        if v is None:
            return "—"
        if v >= 1024.0:
            return "%.1fG" % (v / 1024.0)
        if v >= 100.0:
            return "%.0f" % v
        return "%.1f" % v

    def _fmt(self, key, d):
        """返回 (主值, 副值)；这一拍没有该项数据时返回 (None, None)。"""
        g = d.get
        if key == "cpu":
            c = g("cpu")
            if c is None:
                return None, None
            ct = g("cpu_temp")
            return "%.0f%%" % c, ("—" if ct is None else "%.0f°" % ct)
        if key == "mhz":
            m = g("mhz")
            return (None, None) if m is None else ("%.2f GHz" % (m / 1000.0), "")
        if key == "mem":
            m = g("mem")
            if m is None:
                return None, None
            mu, mt = g("mem_used_gb"), g("mem_total_gb")
            return ("%.0f%%" % m,
                    "—" if (mu is None or mt is None) else "%.0f/%.0fG" % (mu, mt))
        if key == "gpu":
            u = g("gpu")
            if u is None:
                return None, None
            gt = g("gpu_temp")
            return "%.0f%%" % u, ("—" if gt is None else "%.0f°" % gt)
        if key == "vram":
            if "vram_used_mb" not in d:
                return None, None
            vu, vt = g("vram_used_mb"), g("vram_total_mb")
            if vu is None or vt is None:
                return "—", ""
            return "%.1f/%.1fG" % (vu / 1024.0, vt / 1024.0), ""
        if key == "disk":
            dr, dw = g("disk_r"), g("disk_w")
            if dr is None and dw is None:
                return None, None
            return "R%s W%s" % (self._mbs(dr), self._mbs(dw)), ""
        if key == "net":
            net = g("net")
            if net is None:
                return None, None
            rx, tx = net.get("rx_mbps"), net.get("tx_mbps")
            if rx is None and tx is None:
                return None, None
            return "↓%.1f ↑%.1f" % (rx or 0.0, tx or 0.0), ""
        if key == "power":
            if "power_w" not in d:
                return None, None
            w = g("power_w")
            if w is None:
                return "—", ""
            lim = g("power_limit_w")
            if lim:
                sub = "限%.0fW" % lim
            else:
                fan = g("fan_pct")
                sub = ("%.0f%%" % fan) if fan is not None else ""
            return "%.1f W" % w, sub
        if key == "volt":
            if "cpu_volt" not in d:
                return None, None
            v = g("cpu_volt")
            return ("—", "") if v is None else ("%.2f V" % v, "")
        if key == "fan":
            if "fan_pct" not in d:
                return None, None
            f = g("fan_pct")
            return ("—", "") if f is None else ("%.0f%%" % f, "")
        if key == "uptime":
            sec = g("uptime")
            if sec is None:
                return None, None
            sec = int(sec or 0)
            d, h = sec // 86400, (sec % 86400) // 3600
            m = (sec % 3600) // 60
            return ("%d天%d时" % (d, h)) if d else ("%d时%d分" % (h, m)), ""
        if key == "diskfree":
            fr, tt = g("disk_free"), g("disk_total")
            if fr is None or tt is None:
                return None, None
            return "%.0fG 可用" % (fr / _GB), "/%.0fG" % (tt / _GB)
        return None, None

    def _render(self, d, raw=False):
        """把数据铺到当前布局。某拍没取到该项 → 保留上一次显示的值（不闪「—」）。"""
        for key in list(self.vals):
            main, sub = self._fmt(key, d)
            if main is not None:
                self._shown[key] = (main, sub)
            elif raw and key in self._shown:
                main = None
            main2, sub2 = self._shown.get(key, ("…", ""))
            self.vals[key].setText(main2)
            if self._mode == "h":
                # 横向：标签 + 副值 合并成一行小字
                txt = self._labels.get(key, "")
                if sub2:
                    txt = "%s %s" % (txt, sub2)
                self.subs[key].setText(txt)
            else:
                self.subs[key].setText(sub2)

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
            self._save_settings()
            sync = getattr(self.win, "_sync_float_act", None)
            if callable(sync):
                sync()

    def hide_monitor(self, remember=True):
        self.hide()
        if remember:
            self.win.settings["float_on"] = False
            self._save_settings()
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

    def wheelEvent(self, e):
        # Ctrl + 滚轮 = 调透明度（不打字、不误触）
        if e.modifiers() & Qt.ControlModifier:
            step = 0.05 if e.angleDelta().y() > 0 else -0.05
            self.set_opacity(self.windowOpacity() + step)
            e.accept()
            return
        super().wheelEvent(e)

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.addAction("打开主界面", self._open_main)
        m.addAction("立即刷新", self.refresh)
        m.addSeparator()

        sub_lay = m.addMenu("布局")
        for mode, label in (("v", "纵向（每行一项）"), ("h", "横向（两列网格）")):
            a = sub_lay.addAction(label)
            a.setCheckable(True)
            a.setChecked(self._mode == mode)
            a.triggered.connect(lambda _c=False, mm=mode: self.set_mode(mm))

        sub_row = m.addMenu("显示项")
        for key, text, _tip in self._ROWS:
            a = sub_row.addAction(text)
            a.setCheckable(True)
            a.setChecked(key in self._on)
            a.triggered.connect(lambda chk, kk=key: self.set_row_on(kk, bool(chk)))

        sub_op = m.addMenu("整体透明度")
        for pct in (100, 90, 80, 70, 55):
            sub_op.addAction("%d%%" % pct,
                             lambda _c=False, p=pct: self.set_opacity(p / 100.0))

        sub_bg = m.addMenu("背景（透明挂件）")
        for pct in (100, 85, 60, 30, 0):
            _lab = "纯透明（只剩文字）" if pct == 0 else "%d%%" % pct
            a_bg = sub_bg.addAction(_lab)
            a_bg.setCheckable(True)
            a_bg.setChecked(abs(self._bg_alpha() * 100 - pct) < 1)
            a_bg.triggered.connect(lambda _c=False, p=pct: self.set_bg(p))

        sub_pos = m.addMenu("位置")
        for ck, cl in (("tl", "左上角"), ("tr", "右上角"),
                       ("bl", "左下角"), ("br", "右下角")):
            a = sub_pos.addAction(cl)
            a.setCheckable(True)
            a.setChecked(self._corner == ck)
            a.triggered.connect(lambda _c=False, cc=ck: self.set_corner(cc))
        a_free = sub_pos.addAction("自由拖动（记住当前位置）")
        a_free.setCheckable(True)
        a_free.setChecked(not self._corner)
        a_free.triggered.connect(lambda _c=False: self.set_corner(""))

        a_top = m.addAction("窗口置顶（总在最前）")
        a_top.setCheckable(True)
        a_top.setChecked(bool(self._top))
        a_top.triggered.connect(lambda chk: self.set_top(bool(chk)))

        m.addSeparator()
        m.addAction("隐藏（托盘菜单可再打开）", self.hide_monitor)
        try:
            style_menu(m, bool(getattr(self.win, "dark", False)))
        except Exception:
            pass
        m.exec(e.globalPos())
