# -*- coding: utf-8 -*-
"""桌面悬浮窗设置页：位置（四角 / 自由拖动）、置顶、透明度、字号、布局、显示项。

所有设置都实时作用于桌面小窗（`win._float`），并写入 `win.settings`
（float_on / float_top / float_corner / float_pos / float_opacity /
float_mode / float_rows / float_fs / float_gpus / float_cpus）；小窗没打开时只写 settings，下次打开生效。
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QCheckBox,
                               QComboBox, QSlider, QGridLayout, QButtonGroup,
                               QPushButton, QColorDialog)

from ui_base import Page, settings_save
from ui_kit import btn, card, notice, pill
from ui_widgets import restyle
from floatwin import FloatMonitor, _custom_color_ok
import server as S
import theme as T

_CORNERS = (("tl", "左上"), ("tr", "右上"), ("bl", "左下"), ("br", "右下"))
_MODES = FloatMonitor._MODES
# 文字颜色预设（hex 大写 → 名称）；「默认」= 透明背景自动白字 / 实底跟随主题
_TEXT_COLORS = (("#FFFFFF", "白"), ("#111111", "黑"), ("#4ADE80", "绿"),
                ("#FACC15", "黄"), ("#FB923C", "橙"), ("#F87171", "红"),
                ("#60A5FA", "蓝"), ("#C084FC", "紫"))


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
        r2.addSpacing(18)
        r2.addWidget(QLabel("文字大小："))
        self.cb_fs = QComboBox()
        for _px, _lab in FloatMonitor._FONT_SIZES:
            self.cb_fs.addItem(_lab, _px)
        self.cb_fs.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.cb_fs.setToolTip("悬浮窗文字字号（px），实时生效；也可右键小窗 → 文字大小")
        self.cb_fs.currentIndexChanged.connect(
            lambda _i: self._apply_fs(self.cb_fs.currentData()))
        r2.addWidget(self.cb_fs)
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

        r5 = QHBoxLayout()
        r5.setSpacing(8)
        r5.addWidget(QLabel("文字颜色："))
        self.color_btns = {}
        for _hexv, _nm in _TEXT_COLORS:
            b = QPushButton()
            b.setCheckable(True)
            b.setFixedSize(22, 22)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(_nm)
            b.setStyleSheet(
                "QPushButton{background:%s;border:1px solid #9CA3AF;border-radius:4px;}"
                "QPushButton:checked{border:2px solid #2563EB;}" % _hexv)
            b.clicked.connect(lambda _c=False, hx=_hexv: self._apply_color(hx))
            r5.addWidget(b)
            self.color_btns[_hexv] = b
        self.btn_color_default = QPushButton("默认")
        self.btn_color_default.setCheckable(True)
        self.btn_color_default.setCursor(Qt.PointingHandCursor)
        self.btn_color_default.setToolTip("跟随主题（透明背景时自动白字）")
        self.btn_color_default.clicked.connect(lambda _c=False: self._apply_color(""))
        r5.addWidget(self.btn_color_default)
        self.btn_color_custom = btn("自定义…", on_click=self._pick_color)
        self.btn_color_custom.setToolTip("打开调色板自选文字颜色")
        r5.addWidget(self.btn_color_custom)
        r5.addStretch(1)
        v1.addLayout(r5)
        self.lb_color_note = QLabel("")
        self.lb_color_note.setObjectName("Muted")
        self.lb_color_note.setWordWrap(True)
        self.lb_color_note.setVisible(False)
        v1.addWidget(self.lb_color_note)
        root.addWidget(f1)

        # ---- 监控设备（自动识别本机 GPU / CPU 插槽；多卡多路可多选）----
        fdev, vdev = card("监控设备（自动识别）")
        try:
            self.gpu_devs = (S.gpu_devices() or {}).get("devices") or []
        except Exception:
            self.gpu_devs = []
        try:
            self.gpu_others = (S.gpu_devices() or {}).get("others") or []
        except Exception:
            self.gpu_others = []
        try:
            self.cpu_socks = S.cpu_sockets() or []
        except Exception:
            self.cpu_socks = []
        if not self.cpu_socks:
            self.cpu_socks = [{"index": 0, "name": "CPU", "cores": 0, "logical": 0}]

        self.gpu_dev_cbs = {}
        rd_g = QHBoxLayout()
        rd_g.setSpacing(12)
        lb_gd = QLabel("显卡：")
        lb_gd.setMinimumWidth(52)
        lb_gd.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        rd_g.addWidget(lb_gd)
        col_g = QVBoxLayout()
        col_g.setSpacing(3)
        for gi, g in enumerate(self.gpu_devs):
            _idx = int(g.get("sidx", gi))
            _sh = g.get("short") or "显卡"
            cb = QCheckBox("%s %d：%s" % (_sh, _idx + 1,
                                          g.get("name") or ("GPU %d" % (_idx + 1))))
            if g.get("kind") == "intel":
                cb.setToolTip("Intel 核显（IGCL）：可读占用 / 共享内存 / 功耗 / 频率；"
                              "温度与风扇看驱动是否上报（不支持显示 —）")
            elif g.get("kind") == "amd":
                cb.setToolTip("AMD 显卡（PDH + ADL）：可读占用 / 显存 / 编解码；"
                              "温度/频率/风扇/电压经 ADL 读取（驱动不支持显示 —）")
            else:
                cb.setToolTip("自动识别到的可监测显卡（NVIDIA）；多张卡/核显可都勾选，"
                              "悬浮窗会按设备各占一组（显卡 1 / 核显 2 …）")
            cb.toggled.connect(lambda _c=False: self._apply_devices())
            col_g.addWidget(cb)
            self.gpu_dev_cbs[_idx] = cb
        if not self.gpu_devs:
            _lb_none = QLabel("未检测到可监测的显卡（NVIDIA / Intel 核显 / AMD 均支持）")
            _lb_none.setObjectName("Muted")
            col_g.addWidget(_lb_none)
        if self.gpu_others:
            _names = "、".join((g.get("name") or "?") for g in self.gpu_others[:4])
            _lb_oth = QLabel("仅识别（不支持详细指标）：" + _names)
            _lb_oth.setObjectName("Muted")
            _lb_oth.setWordWrap(True)
            col_g.addWidget(_lb_oth)
        rd_g.addLayout(col_g)
        rd_g.addStretch(1)
        vdev.addLayout(rd_g)

        rd_c = QHBoxLayout()
        rd_c.setSpacing(12)
        lb_cd = QLabel("处理器：")
        lb_cd.setMinimumWidth(52)
        lb_cd.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        rd_c.addWidget(lb_cd)
        col_c = QVBoxLayout()
        col_c.setSpacing(3)
        if len(self.cpu_socks) <= 1:
            _sk = self.cpu_socks[0]
            _txt = "1 颗：%s" % (_sk.get("name") or "CPU")
            if _sk.get("cores") or _sk.get("logical"):
                _txt += "（%s 核 %s 线程）" % (_sk.get("cores") or "?", _sk.get("logical") or "?")
            _lb_c = QLabel(_txt)
            col_c.addWidget(_lb_c)
            self.cpu_dev_cbs = {}
        else:
            self.cpu_dev_cbs = {}
            for si, sk in enumerate(self.cpu_socks):
                _idx = int(sk.get("index", si))
                _txt = "CPU %d：%s" % (_idx + 1, sk.get("name") or "CPU")
                if sk.get("cores") or sk.get("logical"):
                    _txt += "（%s 核 %s 线程）" % (sk.get("cores") or "?", sk.get("logical") or "?")
                cb = QCheckBox(_txt)
                cb.setToolTip("自动识别到的物理 CPU 插槽；双路可都勾选，悬浮窗会按「CPU 1 / CPU 2」分组显示")
                cb.toggled.connect(lambda _c=False: self._apply_devices())
                col_c.addWidget(cb)
                self.cpu_dev_cbs[_idx] = cb
        rd_c.addLayout(col_c)
        rd_c.addStretch(1)
        vdev.addLayout(rd_c)
        vdev.addWidget(notice(
            "自动识别本机显卡（含 Intel 核显）与 CPU 插槽；悬浮窗打开前就按这里的选择"
            "准备数据，多卡/双路各占一组。虚拟显示器不混入。", "info"))
        root.addWidget(fdev)

        # ---- 显示的信息参数（按单项 + 子分类分组：负载 / 温度 / 频率 / 显存 / 功耗…）----
        f2, v2 = card("显示的信息参数")
        rp = QHBoxLayout()
        rp.setSpacing(8)
        rp.addWidget(QLabel("快速选择："))
        self.preset_btns = {}
        _tips = {"basic": "精简 9 项：占用 / 温度 / 频率 / 显存 / 内存 / 磁盘 / 网络",
                 "common": "常用 19 项：精简 + 内核用户 / 电压 / 显存占比 / 功率 / 内存可用 / 磁盘活动 / 运行时长 / 系统盘",
                 "all": "全部 %d 项（逐项明细会很长，建议只留常用）"
                        % len(FloatMonitor._ALL_KEYS)}
        for _nm, _lab in FloatMonitor._PRESETS:
            b = btn(_lab, on_click=lambda *_a, n=_nm: self._apply_preset(n))
            b.setToolTip(_tips.get(_nm, ""))
            rp.addWidget(b)
            self.preset_btns[_nm] = b
        rp.addStretch(1)
        v2.addLayout(rp)
        self.row_cbs = {}
        try:
            _dark_now = bool(getattr(self.win, "dark", False))
        except Exception:
            _dark_now = False
        for gk, gl, params in FloatMonitor._GROUPS:
            _pmap = {p[0]: p for p in params}
            _blk = QVBoxLayout()
            _blk.setSpacing(2)
            lb_g = QLabel(gl)
            lb_g.setToolTip(" · ".join("%s（%s）" % (p[1], p[2]) for p in params))
            _tok = FloatMonitor._GROUP_COLOR.get(gk, "BLUE")
            try:
                lb_g.setStyleSheet("color:%s;font-weight:700;padding-top:4px;"
                                   % T.get_color(_tok, _dark_now))
            except Exception:
                lb_g.setStyleSheet("font-weight:700;padding-top:4px;")
            _blk.addWidget(lb_g)
            _subs = FloatMonitor._SUBGROUPS.get(gk)
            if not _subs:
                _subs = (("", tuple(p[0] for p in params)),)
            for sg_name, sg_keys in _subs:
                line = QHBoxLayout()
                line.setSpacing(10)
                lb_s = QLabel(sg_name)
                lb_s.setObjectName("Muted")
                lb_s.setFixedWidth(48)
                lb_s.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                line.addWidget(lb_s)
                gg = QGridLayout()
                gg.setHorizontalSpacing(10)
                gg.setVerticalSpacing(2)
                _n = 0
                for _pk in sg_keys:
                    p = _pmap.get(_pk)
                    if not p:
                        continue
                    pkey, pname, tip = p
                    cb = QCheckBox(pname)
                    cb.setToolTip(tip)
                    cb.toggled.connect(lambda chk, k=pkey: self._apply_row(k, bool(chk)))
                    gg.addWidget(cb, _n // 6, _n % 6)
                    _n += 1
                    self.row_cbs[pkey] = cb
                line.addLayout(gg)
                if all(_k in sg_keys for _k in FloatMonitor._CORE_KEYS):
                    # 核心 1…N 一键全选 / 清空 / 物理核心（16 个逐格点太累）
                    self.btn_cores_all = btn(
                        "全选", on_click=lambda *_a: self._apply_cores(True))
                    self.btn_cores_none = btn(
                        "清空", on_click=lambda *_a: self._apply_cores(False))
                    self.btn_cores_phys = btn(
                        "物理核心", on_click=lambda *_a: self._apply_cores_physical())
                    self.btn_cores_all.setToolTip(
                        "勾选全部核心 1…%d" % len(FloatMonitor._CORE_KEYS))
                    self.btn_cores_none.setToolTip(
                        "清空全部核心（没有别的显示项时保留「占用」）")
                    self.btn_cores_phys.setToolTip(
                        "超线程机器每对逻辑核取第一个，只勾物理核")
                    for _b in (self.btn_cores_all, self.btn_cores_none,
                               self.btn_cores_phys):
                        _b.setFixedHeight(24)
                    line.addSpacing(4)
                    line.addWidget(self.btn_cores_all)
                    line.addWidget(self.btn_cores_none)
                    line.addWidget(self.btn_cores_phys)
                line.addStretch(1)
                _blk.addLayout(line)
            v2.addLayout(_blk)
        v2.addWidget(notice(
            "逐项明细：每个参数一行（左标签 / 右数值，组标题按硬件分色）；"
            "紧凑为旧版每组一行。至少留一项。", "info"))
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

    def _apply_fs(self, px):
        """文字大小（px）实时作用到悬浮窗并保存。"""
        if px is None:
            return
        px = int(px)
        f = self._fl()
        if f is not None:
            f.set_font_size(px)
        else:
            self.win.settings["float_fs"] = px
            self._save()
        self._sync_ui()

    def _apply_devices(self):
        """监控设备多选：写 float_gpus / float_cpus 并实时重建悬浮窗（至少各留一项）。"""
        st = self.win.settings
        gpus = sorted(int(k) for k, cb in self.gpu_dev_cbs.items() if cb.isChecked())
        cpus = sorted(int(k) for k, cb in self.cpu_dev_cbs.items() if cb.isChecked())
        if self.gpu_dev_cbs and not gpus:
            self._sync_ui()
            return
        if self.cpu_dev_cbs and not cpus:
            self._sync_ui()
            return
        if self.gpu_dev_cbs:
            st["float_gpus"] = gpus
        if self.cpu_dev_cbs:
            st["float_cpus"] = cpus
        f = self._fl()
        if f is not None:
            if self.gpu_dev_cbs:
                f.set_gpus(gpus)
            if self.cpu_dev_cbs:
                f.set_cpus(cpus)
        else:
            self._save()
        self._sync_ui()

    def _apply_preset(self, name):
        """快速选择预设（basic 精简 / common 常用 / all 全部）。"""
        f = self._fl()
        if f is not None:
            f.set_preset(name)
        else:
            keys = FloatMonitor.preset_keys(name)
            self.win.settings["float_rows"] = [k for k in FloatMonitor._ALL_KEYS
                                               if k in set(keys)]
            self.win.settings["float_rows_v"] = FloatMonitor._ROWS_V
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
        self._sync_color_note(pct)

    def _apply_color(self, color):
        """文字颜色（#RRGGBB 大写；空串 = 默认跟随主题/透明自动白字）。"""
        color = str(color or "").strip().upper()
        if color and not (len(color) == 7 and color.startswith("#")):
            color = ""
        f = self._fl()
        if f is not None:
            f.set_text_color(color)
        else:
            self.win.settings["float_text_color"] = color
            self._save()
        self._sync_ui()

    def _pick_color(self):
        cur = str((self.win.settings or {}).get("float_text_color") or "") or "#FFFFFF"
        c = QColorDialog.getColor(QColor(cur), self, "选择悬浮窗文字颜色")
        if c.isValid():
            self._apply_color(c.name().upper())

    def _apply_row(self, key, on):
        st = self.win.settings
        cur = FloatMonitor.normalize_rows(st)
        if on:
            cur.add(key)
        else:
            if len(cur) <= 1:
                self._sync_ui()          # 至少留一项：把刚取消的勾弹回去
                return
            cur.discard(key)
        st["float_rows"] = [k for k in FloatMonitor._ALL_KEYS if k in cur]
        st["float_rows_v"] = FloatMonitor._ROWS_V
        f = self._fl()
        if f is not None:
            f._on = set(cur)
            f._rebuild()
            f.apply_theme()
        self._save()
        self._sync_ui()

    def _apply_cores(self, on):
        """CPU「核心」组一键全选 / 清空（清空后不留别的项时保留「占用」）。"""
        cores = set(FloatMonitor._CORE_KEYS)
        f = self._fl()
        if f is not None:
            f.set_cores_on(bool(on))
        else:
            st = self.win.settings
            cur = set(FloatMonitor.normalize_rows(st))
            if on:
                cur |= cores
            else:
                cur -= cores
                if not cur:
                    cur = {"cpu"}
            st["float_rows"] = [k for k in FloatMonitor._ALL_KEYS if k in cur]
            st["float_rows_v"] = FloatMonitor._ROWS_V
            self._save()
        self._sync_ui()

    def _apply_cores_physical(self):
        """CPU「核心」组只勾物理核心（超线程机器每对逻辑核取第一个）。"""
        sel = set("cpu_core_%d" % (i + 1)
                  for i in FloatMonitor.physical_core_indices())
        f = self._fl()
        if f is not None:
            f.set_cores_physical()
        else:
            st = self.win.settings
            cur = set(FloatMonitor.normalize_rows(st))
            cur = (cur - set(FloatMonitor._CORE_KEYS)) | sel
            if not cur:
                cur = {"cpu"}
            st["float_rows"] = [k for k in FloatMonitor._ALL_KEYS if k in cur]
            st["float_rows_v"] = FloatMonitor._ROWS_V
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
            fs = int(st.get("float_fs") or FloatMonitor._FONT_DEFAULT)
        except Exception:
            fs = FloatMonitor._FONT_DEFAULT
        fs = max(10, min(24, fs))
        try:
            bg = int(round(float(st.get("float_bg", 100))))
        except Exception:
            bg = 100
        bg = max(0, min(100, bg))
        cur_rows = FloatMonitor.normalize_rows(st)
        tc = str(st.get("float_text_color") or "").strip().upper()
        widgets = ([self.cb_on, self.cb_top, self.cb_mode, self.cb_fs, self.sl_op, self.sl_bg]
                   + list(self.corner_btns.values())
                   + list(self.color_btns.values()) + [self.btn_color_default]
                   + list(getattr(self, "gpu_dev_cbs", {}).values())
                   + list(getattr(self, "cpu_dev_cbs", {}).values())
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
            _fx = self.cb_fs.findData(fs)
            if _fx < 0:
                _fx = min(range(self.cb_fs.count()),
                          key=lambda i: abs(int(self.cb_fs.itemData(i)) - fs))
            if _fx >= 0:
                self.cb_fs.setCurrentIndex(_fx)
            self.sl_op.setValue(int(round(op * 100)))
            self.lb_op.setText("%d%%" % int(round(op * 100)))
            self.sl_bg.setValue(bg)
            self.lb_bg.setText("%d%%" % bg)
            for _hb, _cb in self.color_btns.items():
                _cb.setChecked(_hb == tc)
            self.btn_color_default.setChecked(not tc)
            if tc and tc not in self.color_btns:
                self.btn_color_custom.setText("自定义 %s…" % tc)
                self.btn_color_custom.setToolTip(
                    "当前自定义文字颜色 %s，点击重选" % tc)
            else:
                self.btn_color_custom.setText("自定义…")
                self.btn_color_custom.setToolTip("打开调色板自选文字颜色")
            for k, cb in self.row_cbs.items():
                cb.setChecked(k in cur_rows)
            _gsel = FloatMonitor._int_list(st.get("float_gpus"))
            if not _gsel:
                _gsel = list(getattr(self, "gpu_dev_cbs", {}).keys())
            else:
                _gsel = [i for i in _gsel if i in getattr(self, "gpu_dev_cbs", {})] \
                    or list(getattr(self, "gpu_dev_cbs", {}).keys())
            for k, cb in getattr(self, "gpu_dev_cbs", {}).items():
                cb.setChecked(k in _gsel)
            _csel = FloatMonitor._int_list(st.get("float_cpus"))
            if not _csel:
                _csel = list(getattr(self, "cpu_dev_cbs", {}).keys())
            else:
                _csel = [i for i in _csel if i in getattr(self, "cpu_dev_cbs", {})] \
                    or list(getattr(self, "cpu_dev_cbs", {}).keys())
            for k, cb in getattr(self, "cpu_dev_cbs", {}).items():
                cb.setChecked(k in _csel)
        finally:
            for w in widgets:
                w.blockSignals(False)
        self._sync_color_note(bg, tc)

    def _sync_color_note(self, bg=None, tc=None):
        """实底卡片 + 自定义字色对比不足（如白底白字）时，提示已自动改用默认配色。"""
        try:
            st = self.win.settings or {}
            if bg is None:
                bg = int(round(float(st.get("float_bg", 100))))
            if tc is None:
                tc = str(st.get("float_text_color") or "").strip().upper()
            bg = max(0, min(100, int(bg)))
            dark = bool(getattr(self.win, "dark", False))
            bad = (bg >= 50 and len(tc) == 7 and tc.startswith("#")
                   and not _custom_color_ok(tc, T.get_color("CARD", dark)))
            if bad:
                self.lb_color_note.setText(
                    "所选文字颜色 %s 在当前卡片底色上太接近（背景不透明度 %d%%），"
                    "悬浮窗已自动用默认配色保证可读。想要 %s 字色，请把背景不透明度"
                    "降到 50%% 以下，或换深色主题。" % (tc, bg, tc))
            self.lb_color_note.setVisible(bool(bad))
        except Exception:
            pass

    def first_show(self):
        self._sync_ui()

    def refresh(self):
        self._sync_ui()
