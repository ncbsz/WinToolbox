# -*- coding: utf-8 -*-
"""桌面悬浮窗设置页：位置（四角 / 自由拖动）、置顶、透明度、显示项、布局。

所有设置都实时作用于桌面小窗（`win._float`），并写入 `win.settings`
（float_on / float_top / float_corner / float_pos / float_opacity /
float_mode / float_rows）；小窗没打开时只写 settings，下次打开生效。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QCheckBox,
                               QComboBox, QSlider, QGridLayout, QButtonGroup,
                               QPushButton)

from ui_base import Page, settings_save
from ui_kit import card, notice, pill
from ui_widgets import restyle
from floatwin import FloatMonitor

_CORNERS = (("tl", "左上"), ("tr", "右上"), ("bl", "左下"), ("br", "右下"))
_MODES = (("v", "纵向（每行一项）"), ("h", "横向（两列网格）"))


class FloatPage(Page):
    title = "桌面悬浮窗"

    def __init__(self, win):
        super().__init__(win)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # ---- 悬浮窗开关 ----
        f0, v0 = card("悬浮窗")
        bar = QHBoxLayout()
        self.cb_on = QCheckBox("在桌面显示悬浮窗")
        self.cb_on.toggled.connect(self._apply_on)
        bar.addWidget(self.cb_on)
        bar.addStretch(1)
        self.pill_state = pill("已隐藏", "")
        bar.addWidget(self.pill_state)
        v0.addLayout(bar)
        v0.addWidget(notice(
            "桌面小窗实时显示 CPU / 内存 / 网络 / 温度等；可直接拖动，"
            "双击打开主界面，Ctrl+滚轮调透明度，右键更多。", "info"))
        root.addWidget(f0)

        # ---- 位置与外观 ----
        f1, v1 = card("位置与外观")
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("贴到屏幕："))
        self.corner_group = QButtonGroup(self)
        self.corner_group.setExclusive(True)
        self.corner_btns = {}
        for key, lab in _CORNERS:
            b = QPushButton(lab)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=key: self._apply_corner(k))
            self.corner_group.addButton(b)
            self.corner_btns[key] = b
            r1.addWidget(b)
        b_free = QPushButton("自由拖动")
        b_free.setCheckable(True)
        b_free.setCursor(Qt.PointingHandCursor)
        b_free.setToolTip("记住你拖到的位置（直接拖桌面小窗即可）")
        b_free.clicked.connect(lambda _c=False: self._apply_corner(""))
        self.corner_group.addButton(b_free)
        self.corner_btns[""] = b_free
        r1.addWidget(b_free)
        r1.addStretch(1)
        v1.addLayout(r1)

        r2 = QHBoxLayout()
        self.cb_top = QCheckBox("窗口置顶（总在最前）")
        self.cb_top.toggled.connect(self._apply_top)
        r2.addWidget(self.cb_top)
        r2.addSpacing(18)
        r2.addWidget(QLabel("布局："))
        self.cb_mode = QComboBox()
        for k, lab in _MODES:
            self.cb_mode.addItem(lab, k)
        self.cb_mode.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.cb_mode.currentIndexChanged.connect(
            lambda _i: self._apply_mode(self.cb_mode.currentData()))
        r2.addWidget(self.cb_mode)
        r2.addStretch(1)
        v1.addLayout(r2)

        r3 = QHBoxLayout()
        r3.addWidget(QLabel("整体透明度："))
        self.sl_op = QSlider(Qt.Horizontal)
        self.sl_op.setRange(40, 100)
        self.sl_op.setFixedWidth(240)
        self.sl_op.setToolTip("整窗不透明度 40% ~ 100%（桌面小窗上 Ctrl+滚轮也能调）")
        self.sl_op.valueChanged.connect(self._apply_opacity)
        r3.addWidget(self.sl_op)
        self.lb_op = QLabel("96%")
        self.lb_op.setMinimumWidth(44)
        r3.addWidget(self.lb_op)
        r3.addStretch(1)
        v1.addLayout(r3)

        r4 = QHBoxLayout()
        r4.addWidget(QLabel("背景不透明度："))
        self.sl_bg = QSlider(Qt.Horizontal)
        self.sl_bg.setRange(0, 100)
        self.sl_bg.setFixedWidth(240)
        self.sl_bg.setToolTip("卡片背景的不透明度；0% = 纯透明，只剩带黑投影的白字\n"
                              "（像桌面透明挂件，直接浮在壁纸上）")
        self.sl_bg.valueChanged.connect(self._apply_bg)
        r4.addWidget(self.sl_bg)
        self.lb_bg = QLabel("100%")
        self.lb_bg.setMinimumWidth(44)
        r4.addWidget(self.lb_bg)
        _hint_bg = QLabel("0% = 纯透明挂件（只剩文字）")
        _hint_bg.setObjectName("Muted")
        r4.addWidget(_hint_bg)
        r4.addStretch(1)
        v1.addLayout(r4)
        root.addWidget(f1)

        # ---- 显示的信息参数 ----
        f2, v2 = card("显示的信息参数")
        g = QGridLayout()
        g.setHorizontalSpacing(18)
        g.setVerticalSpacing(8)
        self.row_cbs = {}
        for i, (key, text, tip) in enumerate(FloatMonitor._ROWS):
            cb = QCheckBox(text)
            cb.setToolTip(tip)
            cb.toggled.connect(lambda chk, k=key: self._apply_row(k, bool(chk)))
            g.addWidget(cb, i // 2, i % 2)
            self.row_cbs[key] = cb
        v2.addLayout(g)
        v2.addWidget(notice("至少保留一项。勾选后立即生效，无需重启。", "info"))
        root.addWidget(f2)
        root.addStretch(1)
        self._sync_ui()

    # ---------- 与悬浮窗实例协作 ----------
    def _fl(self):
        return getattr(self.win, "_float", None)

    def _save(self):
        try:
            settings_save(self.win.settings)
        except Exception:
            pass

    def _apply_on(self, v):
        try:
            self.win._toggle_float(bool(v))
        except Exception:
            self.win.settings["float_on"] = bool(v)
            self._save()
        self._sync_ui()

    def _apply_corner(self, key):
        f = self._fl()
        if f is not None:
            f.set_corner(key)
        else:
            self.win.settings["float_corner"] = key or ""
            self._save()
        self._sync_ui()

    def _apply_top(self, v):
        f = self._fl()
        if f is not None:
            f.set_top(bool(v))
        else:
            self.win.settings["float_top"] = bool(v)
            self._save()
        self._sync_ui()

    def _apply_mode(self, mode):
        if not mode:
            return
        f = self._fl()
        if f is not None:
            f.set_mode(mode)
        else:
            self.win.settings["float_mode"] = mode
            self._save()
        self._sync_ui()

    def _apply_opacity(self, v):
        pct = int(v)
        self.lb_op.setText("%d%%" % pct)
        f = self._fl()
        if f is not None:
            f.set_opacity(pct / 100.0)
        else:
            self.win.settings["float_opacity"] = round(pct / 100.0, 2)
            self._save()

    def _apply_bg(self, v):
        pct = int(v)
        self.lb_bg.setText("%d%%" % pct)
        f = self._fl()
        if f is not None:
            f.set_bg(pct)
        else:
            self.win.settings["float_bg"] = pct
            self._save()

    def _apply_row(self, key, on):
        st = self.win.settings
        rows = st.get("float_rows")
        cur = set(rows) & set(FloatMonitor._ALL_KEYS) if rows \
            else set(FloatMonitor._ALL_KEYS)
        if not cur:
            cur = set(FloatMonitor._ALL_KEYS)
        if on:
            cur.add(key)
        else:
            if len(cur) <= 1:
                self._sync_ui()          # 至少留一项：把刚取消的勾弹回去
                return
            cur.discard(key)
        st["float_rows"] = [k for k in FloatMonitor._ALL_KEYS if k in cur]
        f = self._fl()
        if f is not None:
            f._on = set(cur)
            f._rebuild()
            f.apply_theme()
        self._save()
        self._sync_ui()

    def _sync_ui(self):
        st = self.win.settings or {}
        on = bool(st.get("float_on"))
        top = bool(st.get("float_top", True))
        corner = st.get("float_corner") or ""
        if corner not in ("tl", "tr", "bl", "br"):
            corner = ""
        try:
            op = float(st.get("float_opacity") or 0.96)
        except Exception:
            op = 0.96
        op = max(0.4, min(1.0, op))
        mode = st.get("float_mode") or "v"
        try:
            bg = int(round(float(st.get("float_bg", 100))))
        except Exception:
            bg = 100
        bg = max(0, min(100, bg))
        rows = st.get("float_rows")
        cur_rows = set(rows) & set(FloatMonitor._ALL_KEYS) if rows \
            else set(FloatMonitor._ALL_KEYS)
        if not cur_rows:
            cur_rows = {"cpu"}
        widgets = ([self.cb_on, self.cb_top, self.cb_mode, self.sl_op, self.sl_bg]
                   + list(self.corner_btns.values())
                   + list(self.row_cbs.values()))
        for w in widgets:
            w.blockSignals(True)
        try:
            self.cb_on.setChecked(on)
            self.pill_state.setText("显示中" if on else "已隐藏")
            restyle(self.pill_state, "PillOk" if on else "Pill")
            self.cb_top.setChecked(top)
            b = self.corner_btns.get(corner)
            if b is not None:
                b.setChecked(True)
            _ix = self.cb_mode.findData(mode)
            if _ix >= 0:
                self.cb_mode.setCurrentIndex(_ix)
            self.sl_op.setValue(int(round(op * 100)))
            self.lb_op.setText("%d%%" % int(round(op * 100)))
            self.sl_bg.setValue(bg)
            self.lb_bg.setText("%d%%" % bg)
            for k, cb in self.row_cbs.items():
                cb.setChecked(k in cur_rows)
        finally:
            for w in widgets:
                w.blockSignals(False)

    def first_show(self):
        self._sync_ui()

    def refresh(self):
        self._sync_ui()
