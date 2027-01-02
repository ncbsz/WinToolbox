# -*- coding: utf-8 -*-
"""Windows 11 Fluent light / dark QSS for the Qt build (rounded, frameless).
"""

# ---------------- 圆角档位 ----------------
R_SHELL = 12        # 窗口外框 / 标题栏顶角
R_CARD = 10          # 卡片 / 表格 / 列表 / 标签页面板
R_CTL = 8           # 按钮 / 输入框 / 导航项 / 菜单项
R_NOTICE = 8        # 提示条
R_MENU = 6          # 菜单 / 工具提示
R_LOGO = 8          # 品牌方块
R_CHK = 4           # 勾选框指示器（按 16px 计）

# ---------------- 主题色预设（Win11 个性化常用色系） ----------------
DEFAULT_ACCENT = "#2B8CFF"            # Fluent 蓝（效果图主色），也是「恢复默认」的目标
ACCENT_PRESETS = [
    ("Fluent 蓝", "#2B8CFF"),
    ("青色", "#22D3EE"),
    ("Windows 蓝", "#0067C0"),
    ("天青", "#0099BC"),
    ("青绿", "#00B294"),
    ("翠绿", "#22C55E"),
    ("琥珀", "#F59E0B"),
    ("绯红", "#EF4444"),
    ("紫罗兰", "#8B5CF6"),
    ("石墨", "#64748B"),
]

LIGHT = {
    "BG": "#F5F7FA",            # 页面层底
    "CARD": "#FFFFFF",          # 卡片底
    "CARD2": "#EEF2F7",         # 次级面：导航选中 / 悬停
    "PANEL": "#FFFFFF",         # 输入框 / 表格 / 导航 / 顶栏
    "PANEL2": "#F5F7FA",        # 输入框悬停
    "LINE": "#E3E8EF",          # 发丝边框
    "LINE2": "#CFD6DF",
    "TRACK": "#EAEEF3",         # 进度条轨道
    "BORDER_BOTTOM": "#D8DEE7",
    "TEXT": "#131A22",          # 近黑正文
    "TEXT2": "#4A5561",
    "TEXT3": "#78838F",
    "OK": "#15803D",
    "OK_BG": "#DCFCE7",
    "WARN": "#B45309",
    "WARN_BG": "#FEF3C7",
    "ERR": "#B91C1C",
    "ERR_BG": "#FEE2E2",
    # 指标配色（与深色同色系，浅底上压暗一档保证对比度）
    "ACCENT_CPU": "#0E7490",
    "ACCENT_MEM": "#1D6FE0",
    "ACCENT_GPU": "#15803D",
    "ACCENT_DISK": "#2563EB",
    "ACCENT_NET": "#0E7490",
    "ACCENT_CPU_SOFT": "#CFFAFE",
    "ACCENT_MEM_SOFT": "#DBEAFE",
    "ACCENT_GPU_SOFT": "#DCFCE7",
    "ACCENT_DISK_SOFT": "#DBEAFE",
    "ACCENT_NET_SOFT": "#CFFAFE",
    "ACCENT_GPU_TEXT": "#15803D",
    "ACCENT_NET_TEXT": "#0E7490",
    "TEMP": "#0E7490",
}

DARK = {
    "BG": "#0B0F16",            # 页面层底（最暗）
    "PANEL": "#0E131B",         # 侧栏 / 顶栏 / 输入框
    "PANEL2": "#151B25",        # 输入框悬停
    "CARD": "#121826",          # 卡片底（比页底亮一档）
    "CARD2": "#1A2231",         # 次级面：导航选中 / 悬停 / 表头
    "LINE": "#1F2937",          # 发丝边框
    "LINE2": "#2B3648",
    "TRACK": "#1B2432",         # 进度条轨道
    "BORDER_BOTTOM": "#080B10",
    "TEXT": "#E8EEF7",
    "TEXT2": "#94A3B8",
    "TEXT3": "#64748B",
    "OK": "#22C55E",
    "OK_BG": "#0E2A1B",
    "WARN": "#F59E0B",
    "WARN_BG": "#2E2208",
    "ERR": "#F87171",
    "ERR_BG": "#331317",
    # 指标配色（效果图：CPU 青 / 内存 蓝 / GPU 绿 / 磁盘 蓝 / 网络 青）
    "ACCENT_CPU": "#22D3EE",
    "ACCENT_MEM": "#2B8CFF",
    "ACCENT_GPU": "#22C55E",
    "ACCENT_DISK": "#3B82F6",
    "ACCENT_NET": "#22D3EE",
    "ACCENT_CPU_SOFT": "#0C2E3A",
    "ACCENT_MEM_SOFT": "#10233F",
    "ACCENT_GPU_SOFT": "#0E2A1B",
    "ACCENT_DISK_SOFT": "#14274A",
    "ACCENT_NET_SOFT": "#0C2E3A",
    "ACCENT_GPU_TEXT": "#22C55E",
    "ACCENT_NET_TEXT": "#22D3EE",
    "TEMP": "#22D3EE",
}


# 颜色工具
def hex_to_rgb(h):
    """'#RRGGBB' -> (r, g, b)"""
    h = (h or "").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:
        return 255, 255, 255


def rgb_to_hex(r, g, b):
    return "#%02X%02X%02X" % (max(0, min(255, round(r))),
                              max(0, min(255, round(g))),
                              max(0, min(255, round(b))))


def mix(c1, c2, t):
    """线性混色：t=0 返回 c1，t=1 返回 c2。"""
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    return rgb_to_hex(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)


def lighten(c, t):
    return mix(c, "#FFFFFF", t)


def darken(c, t):
    return mix(c, "#000000", t)


def luminance(c):
    """相对亮度 0~1，用来决定压在这个颜色上的文字该用黑还是白。"""
    r, g, b = hex_to_rgb(c)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def contrast_text(c, dark_on_light=True):
    """在颜色 c 上放文字时，返回可读的文字色。"""
    return "#0A0A0A" if luminance(c) > 0.62 else "#FFFFFF"


def is_valid_hex(c):
    h = (c or "").lstrip("#")
    if len(h) == 3:
        h = "".join(x * 2 for x in h)
    if len(h) != 6:
        return False
    try:
        int(h, 16)
        return True
    except ValueError:
        return False


# 主题色：跟随系统 / 手动指定
_accent_state = {"value": None}      # None 表示「跟随系统」
_sys_cache = {}
_palette_cache = {}                  # (dark, accent) -> 色表，避免每秒重绘时反复构造


def system_accent():
    """读取 Windows 系统强调色（HKCU DWM\\AccentColor，ABGR DWORD）。
    """
    if "v" in _sys_cache:
        return _sys_cache["v"]
    val = DEFAULT_ACCENT
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\DWM") as k:
            raw, _t = winreg.QueryValueEx(k, "AccentColor")
        # 0xAABBGGRR
        val = rgb_to_hex(raw & 0xFF, (raw >> 8) & 0xFF, (raw >> 16) & 0xFF)
    except Exception:
        pass
    _sys_cache["v"] = val
    return val


def set_accent(value):
    """设置主题色。传 None / '' 表示跟随系统。"""
    v = (value or "").strip()
    if not is_valid_hex(v):
        v = None
    else:
        v = rgb_to_hex(*hex_to_rgb(v))
    if v != _accent_state["value"]:
        _accent_state["value"] = v
        _ICON_CACHE.clear()          # 勾选图标依赖主题色，必须重画
    return v


def get_accent():
    """当前生效的主题色（手动指定优先，否则跟随系统）。"""
    return _accent_state["value"] or system_accent()


def is_following_system():
    return _accent_state["value"] is None


def resolve_dark(mode, fallback=False):
    """把主题模式解析成具体深浅（从 app.py 归位到 theme）。

    mode 为 "dark"/"light" 时直接返回；"system"（或其它）时先看 Qt 检测的
    系统深浅，Qt 拿不到再回退 server 的 system_uses_dark()，最后用 fallback 兜底。
    """
    if mode == "dark":
        return True
    if mode == "light":
        return False
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        cs = QApplication.instance().styleHints().colorScheme()
        if cs == Qt.ColorScheme.Dark:
            return True
        if cs == Qt.ColorScheme.Light:
            return False
    except Exception:
        pass
    import server as S
    v = S.system_uses_dark()
    return bool(v) if v is not None else bool(fallback)


def accent_family(accent, dark=False):
    """从主题色派生整套强调色值。
    """
    a = accent if is_valid_hex(accent) else DEFAULT_ACCENT
    if dark:
        panel = DARK["PANEL"]
        bg = DARK["BG"]
        return {
            # 深色下强调色不能提太亮，否则发灰发白（效果图是饱和亮蓝）
            "BLUE": lighten(a, 0.22),
            "BLUE_HOVER": lighten(a, 0.36),
            "BLUE_ACTIVE": darken(a, 0.08),
            "BLUE_SOFT": mix(a, panel, 0.74),
            "BLUE_SOFT2": mix(a, bg, 0.86),
            "NOTICE_TEXT": lighten(a, 0.42),
            "ON_ACCENT": contrast_text(lighten(a, 0.22)),
        }
    return {
        "BLUE": a,
        "BLUE_HOVER": lighten(a, 0.12),
        "BLUE_ACTIVE": darken(a, 0.16),
        "BLUE_SOFT": lighten(a, 0.84),
        "BLUE_SOFT2": lighten(a, 0.92),
        "NOTICE_TEXT": darken(a, 0.30),
        "ON_ACCENT": contrast_text(a),
    }


def palette(dark=False, accent=None):
    """完整色表 = 基础主题色 + 由 accent 派生的强调色族。"""
    out = dict(DARK if dark else LIGHT)
    out.update(accent_family(accent if accent is not None else get_accent(), dark))
    return out


def get_color(name, dark=False):
    """取单个色值（供自绘控件 / 动态字符串用）。

    ⚠️ **找不到时返回主题正文色，不是 `#000000`**：
    曾经兜底写死黑色，于是「名字打错」在浅色主题下只是变成黑字（看着正常），
    到深色主题就成了**黑字压近黑底 = 完全隐形**（`FG`/`MUTED` 就是这么坑了一个月）。
    兜底成正文色后，即使再打错也只是「显示成普通文字」，不会看不见。
    真正的防线是审计里的「用到的颜色名必须都在调色板里」断言。
    """
    p = palette(dark)
    if name in p:
        return p[name]
    return p.get("TEXT", "#000000")


# 勾选框指示器图标（程序化生成 PNG，QSS 用 url() 引用）
# 为什么不用系统默认：全局 QSS 一旦接管 QCheckBox/QTableView，原生指示器就不再
# 画方框，只剩一个"✓"字形。这里自己画：空框 / 悬停框 / 选中（主题色底 + 对勾）。
_ICON_CACHE = {}


def _draw_indicator(path, size, border, fill=None, check=None):
    """画一枚勾选框指示器：border=边框色；fill=填充色(None 则空心)；check=勾色。"""
    from PySide6.QtCore import Qt, QRectF, QPointF
    from PySide6.QtGui import QImage, QPainter, QPen, QColor

    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    r = QRectF(size * 0.09, size * 0.09, size * 0.82, size * 0.82)
    radius = size * (R_CHK / 16.0)           # 更圆润的指示器
    if fill:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fill))
        p.drawRoundedRect(r, radius, radius)
    else:
        pen = QPen(QColor(border))
        pen.setWidthF(max(1.2, size * 0.095))
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, radius, radius)
    if check:
        pen = QPen(QColor(check))
        pen.setWidthF(max(1.6, size * 0.145))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.drawPolyline([QPointF(size * 0.28, size * 0.53),
                        QPointF(size * 0.44, size * 0.70),
                        QPointF(size * 0.74, size * 0.32)])
    p.end()
    img.save(path, "PNG")
    return path


def _qss_dpr():
    """QSS 位图资源用的设备像素比（高 DPI 下按物理像素生成，避免放大发虚）。"""
    try:
        from PySide6.QtGui import QGuiApplication
        s = QGuiApplication.primaryScreen()
        d = float(s.devicePixelRatio()) if s is not None else 1.0
        return d if d > 0.5 else 1.0
    except Exception:
        return 1.0


def indicator_icons(dark=False, scale=1.0, accent=None):
    """返回 {'off','off_hover','on'} 三个 PNG 的绝对路径（按主题色+缩放+DPR 缓存）。"""
    import os
    import tempfile
    dpr = _qss_dpr()
    size = max(14, int(round(16 * max(1.0, scale) * dpr)))   # 物理像素：16 逻辑 × dpr
    acc = accent if is_valid_hex(accent) else get_accent()
    key = (bool(dark), size, acc)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    P = palette(dark, acc)
    d = os.path.join(tempfile.gettempdir(), "wintoolbox_ui")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        d = tempfile.gettempdir()
    # 文件名带主题色指纹：换色后 url 变化，Qt 才会重新加载图片
    tag = "%s_%s_%d" % ("d" if dark else "l", acc.lstrip("#").lower(), size)
    off_border = "#6E6E6E" if dark else "#8A8A8A"
    on_fill = P["BLUE"]
    on_check = P["ON_ACCENT"]
    ic = {
        "off": _draw_indicator(os.path.join(d, "chk_%s_off.png" % tag),
                               size, off_border),
        "off_hover": _draw_indicator(os.path.join(d, "chk_%s_hover.png" % tag),
                                     size, P["BLUE"]),
        "on": _draw_indicator(os.path.join(d, "chk_%s_on.png" % tag),
                              size, on_fill, fill=on_fill, check=on_check),
    }
    _ICON_CACHE[key] = ic
    return ic


# QSS 主体
# ---- QSS 结果缓存（切换主题色 / 深浅色 / 缩放会被连点触发，每次都要重拼 967 行） ----
# ⚠️ 缓存键**必须**含 accent：`set_accent()` 会 `_ICON_CACHE.clear()` 重画勾选图标，
#    而勾选图标的 PNG 文件名里带主题色指纹（见 indicator_icons 的 `tag`）。
#    键里不含 accent 时，切主题色会把"旧图标路径"的 QSS 复用回来 → `image: url()`
#    指向已经被覆盖/删除的文件 → **勾选框变空白**（这个缓存唯一的坑）。改键时别删它。
_QSS_CACHE = {}          # {(dark, scale, font_base, accent): qss}
_QSS_CACHE_MAX = 8       # 朴素 FIFO 上限：8 个组合已经覆盖"深浅 × 两三种缩放 × 几个色"


def clear_qss_cache():
    """清空 QSS 缓存（换肤调试 / 单测用）。"""
    _QSS_CACHE.clear()


def _qss_put(key, qss):
    """存进 QSS 缓存并返回（朴素 FIFO：超上限先丢最早那个）。

    key 为 None（参数异常）时不缓存，直接返回 —— 宁可少省一次也不写坏缓存。
    """
    if key is not None:
        _QSS_CACHE[key] = qss
        while len(_QSS_CACHE) > _QSS_CACHE_MAX:
            _QSS_CACHE.pop(next(iter(_QSS_CACHE)))
    return qss


def build_qss(dark=False, scale=1.0, font_base=13, accent=None):
    """Return the full QSS string.

    命中缓存直接返回同一个字符串（实测 21ms → 命中后 <1ms）。缓存键见
    `_QSS_CACHE` 上方注释（尤其 accent 那一条）。
    """
    _ac = accent if accent is not None else get_accent()
    try:
        _key = (bool(dark), round(float(scale or 1.0), 3),
                int(font_base or 13), _ac or "__sys__")
    except (TypeError, ValueError):
        _key = None                  # 参数怪就不走缓存，直接老路径算一遍
    if _key is not None:
        _hit = _QSS_CACHE.get(_key)
        if _hit is not None:
            return _hit
    P = palette(dark, accent if accent is not None else get_accent())
    if not font_base or font_base <= 0:
        font_base = 13

    def s(v):
        try:
            return "%dpx" % round(float(v) * scale)
        except Exception:
            return str(v)

    def f(v):
        try:
            return "%dpx" % max(9, round(float(v) / 13.0 * font_base))
        except Exception:
            return str(v)

    # 背景 / 线条色：都是**实心主题色**（透明度功能已移除，不会再走 rgba）。
    # 两个名字都保留，是为了不动下面几百处 QSS 模板里的 {bg(...)} / {bgl(...)}
    # 调用点 —— 改动成本最低，也不会漏改。
    def bg(name):
        """背景类颜色。"""
        return P[name]

    def bgl(name):
        """线条 / 分隔类颜色（已与 bg 等价，保留名字以免大改 QSS 模板）。"""
        return P[name]

    # 勾选框指示器：生成 PNG 并拼出 QSS 片段（失败则留空，退回系统默认样式）
    _chk_qss = ""
    try:
        _ic = indicator_icons(dark, scale)
        _u = lambda p: p.replace("\\", "/")
        _chk_qss = (
            "QCheckBox::indicator {{ width: {w}; height: {w}; image: url({off}); }}\n"
            "QCheckBox::indicator:hover {{ image: url({hov}); }}\n"
            "QCheckBox::indicator:checked, QCheckBox::indicator:checked:hover "
            "{{ image: url({on}); }}\n"
            "QTableView::indicator, QTreeView::indicator, QListView::indicator "
            "{{ width: {w}; height: {w}; image: url({off}); }}\n"
            "QTableView::indicator:hover, QTreeView::indicator:hover, "
            "QListView::indicator:hover {{ image: url({hov}); }}\n"
            "QTableView::indicator:checked, QTreeView::indicator:checked, "
            "QListView::indicator:checked {{ image: url({on}); }}\n"
        ).format(w=s(16), off=_u(_ic["off"]), hov=_u(_ic["off_hover"]), on=_u(_ic["on"]))
    except Exception:
        _chk_qss = ""

    return _qss_put(_key, f"""
* {{
    font-family: "Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI",
                 "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
    font-size: {f(13)};
    color: {P["TEXT"]};
}}
QWidget#Root       {{ background: transparent; }}

/* ---------- 层底：Win11 是「浅灰底 + 白卡片」两层结构 ----------
   BG 刷在窗口 / 页面 / 滚动区底层，PANEL 刷在卡片与控件上。
   注意：QScrollArea 的 viewport、QStackedWidget、裸 QWidget 都必须显式指定背景，
   否则会露出 Qt 默认 palette 的浅灰。 */
QMainWindow, QDialog, QScrollArea, QStackedWidget, QSplitter {{
    background: {bg("BG")};
}}
QScrollArea > QWidget > QWidget {{ background: {bg("BG")}; }}
QScrollArea QWidget#qt_scrollarea_viewport {{ background: {bg("BG")}; }}
QScrollArea {{ border: none; }}
QStackedWidget > QWidget {{ background: {bg("BG")}; }}
QWidget#Page {{ background: transparent; }}
QScrollArea#PageScroll {{ background: transparent; border: none; }}
QWidget#PageViewport {{ background: transparent; }}
QWidget#ContentArea {{ background: transparent; }}   /* 由 AtmosphereArea.paintEvent 画 Mica 氛围层 */
/* 卡片内部的滚动区（概览「详细信息」）：透明底、无边框，滚动条只在需要时出现 */
QScrollArea#CardScroll {{ background: transparent; border: none; }}
QWidget#CardScrollInner {{ background: transparent; }}
/* 侧栏滚动区（nav 内容比窗口高时可滚动，见 app.py 的 _nav_scroll）：
   底色跟侧栏走（PANEL），滚动区自身与 viewport 都必须透明，否则高 DPI 小高度下
   会露出一块 Qt 默认的浅灰底。 */
QScrollArea#NavScroll {{ background: transparent; border: none; }}
QWidget#NavViewport {{ background: transparent; }}
QWidget#NavBody {{ background: transparent; }}

/* ---------- frameless shell ---------- */
QFrame#Shell {{
    background: {bg("BG")};
    border-radius: {s(R_SHELL)};
    border: {s(1)} solid {bgl("LINE")};
}}
QFrame#Shell[maximized="true"] {{ border-radius: 0px; border: {s(1)} solid {bgl("LINE")}; }}

QWidget#TitleBar {{
    /* 标题栏跟随主题：浅色=浅底深字 / 深色=深底浅字（与内容区同底，才不会有「深色边框」） */
    background: {bg("PANEL")};
    border-top-left-radius: {s(R_SHELL)}; border-top-right-radius: {s(R_SHELL)};
    border-bottom: {s(1)} solid {bgl("LINE")};
}}
QWidget#TitleBar[maximized="true"] {{
    border-top-left-radius: 0px; border-top-right-radius: 0px;
}}
QLabel#TitleText {{ font-size: {f(12.5)}; color: {P["TEXT"]}; background: transparent; }}

/* 尺寸由代码 setFixedSize 控制，QSS 只负责外观，避免 min-width 被拉伸 */
QPushButton#TitleBtn {{
    background: transparent; border: none; border-radius: {s(R_CTL)};
    font-size: {f(11)}; color: {P["TEXT2"]};
}}
QPushButton#TitleBtn:hover  {{ background: {bg("LINE")}; color: {P["TEXT"]}; }}
QPushButton#TitleBtn:pressed {{ background: {bgl("LINE2")}; color: {P["TEXT"]}; }}
QPushButton#TitleBtnClose {{
    background: transparent; border: none; border-radius: {s(R_CTL)};
    font-size: {f(11)}; color: {P["TEXT2"]};
}}
QPushButton#TitleBtnClose:hover {{ background: {P["ERR"]}; color: #FFFFFF; }}
QPushButton#TitleBtnClose:pressed {{ background: #A8261A; color: #FFFFFF; }}

/* ---------- layout ---------- */
QFrame#Nav         {{ background: {bg("BG")}; border-top-left-radius: {s(R_SHELL)}; border-bottom-left-radius: {s(R_SHELL)}; border-right: {s(1)} solid {bgl("LINE")}; }}
QFrame#Nav[maximized="true"] {{ border-top-left-radius: 0px; }}
QFrame#TopBar      {{ background: {bg("PANEL")}; border-bottom: {s(1)} solid {bgl("LINE")}; }}

QLabel#Brand       {{ font-size: {f(15)}; font-weight: 600; background: transparent; }}
QLabel#BrandSub    {{ font-size: {f(11)}; color: {P["TEXT3"]}; background: transparent; }}
QLabel#Logo        {{
    background: {P["BLUE"]}; color: {P["ON_ACCENT"]}; font-size: {f(15)}; font-weight: 700;
    border-radius: {s(R_LOGO)}; min-width: {s(30)}; max-width: {s(30)};
    min-height: {s(30)}; max-height: {s(30)}; qproperty-alignment: AlignCenter;
}}
QLabel#PageTitle   {{ font-size: {f(18)}; font-weight: 700; background: transparent; }}
QLabel#CardTitle   {{ font-size: {f(14)}; font-weight: 600; background: transparent; }}
QLabel#Muted       {{ color: {P["TEXT2"]}; background: transparent; }}
QLabel#Muted3      {{ color: {P["TEXT3"]}; font-size: {f(11.5)}; background: transparent; }}
QLabel#StatK       {{ color: {P["TEXT2"]}; font-size: {f(12)}; background: transparent; }}
QLabel#StatV       {{ font-size: {f(20)}; font-weight: 600; background: transparent; }}
QLabel#StatVSmall  {{ font-size: {f(14)}; font-weight: 600; background: transparent; }}
QLabel#Mono        {{ font-family: Consolas, "Cascadia Mono", monospace; font-size: {f(11.5)}; color: {P["TEXT2"]}; background: transparent; }}

/* ---------- 仪表盘：主指标（大数字是主角，标签退为配角） ----------
   参考 Win11 任务管理器「性能」页：等宽数字 + 小写单位 + 极小的全大写标签。 */
QLabel#MetricK {{
    font-size: {f(10.5)}; font-weight: 700; color: {P["TEXT3"]};
    background: transparent;
}}
QLabel#MetricV {{
    font-family: "Segoe UI Variable Display", "Segoe UI Variable Text",
                 "Microsoft YaHei UI", sans-serif;
    font-size: {f(23)}; font-weight: 700; color: {P["TEXT"]};
    background: transparent;
}}
QLabel#MetricU {{
    font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif;
    font-size: {f(12)}; color: {P["TEXT2"]}; background: transparent;
}}
QLabel#MetricSub {{ font-size: {f(11.5)}; color: {P["TEXT3"]}; background: transparent; }}
QLabel#MetricMeta {{
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: {f(11)}; color: {P["TEXT3"]}; background: transparent;
}}
QComboBox#GPUPick, QComboBox#NetPick {{
    font-size: {f(11)}; color: {P["TEXT2"]}; background: {bg("CARD")};
    border: {s(1)} solid {bgl("LINE")}; border-radius: {s(4)};
    padding: 0 {s(6)}; min-height: {s(18)};
}}
QComboBox#GPUPick::drop-down, QComboBox#NetPick::drop-down {{
    border: none; width: {s(16)};
}}
QComboBox#LangPick {{
    /* 界面语言选择：accent 主色底 + 反色字，让「语言切换」一眼可见 */
    font-size: {f(12)}; font-weight: 600;
    color: {P["ON_ACCENT"]}; background: {P["BLUE"]};
    border: {s(1)} solid {P["BLUE"]}; border-radius: {s(R_CTL)};
    padding: {s(1)} {s(8)}; min-height: {s(22)};
}}
QComboBox#LangPick::drop-down {{ border: none; width: {s(16)}; }}
QComboBox#LangPick QAbstractItemView {{
    background: {bg("PANEL")}; color: {P["TEXT"]};
    selection-background-color: {bg("BLUE_SOFT")}; selection-color: {P["TEXT"]};
}}
QLabel#DiskLines {{
    /* 多盘容量明细（每块物理盘的「已用 / 总」）。
       ⚠️ 用户反馈过「两行贴在一起、字挤在一起」。根因有三条，对应三处改动：
         1) 原本写的是 f(9.5) → round(9.5)=10px（Python 银行家舍入，.5 被抹平），
            实测字号根本没变、注释也白写；现改为 f(11) → 11px，落在可读区间。
            ⚠️ 这里不要用 11.5 / 12.5 这类 .5 值：f() 内部 round() 会把它舍成偶数，
            想让字号 +1px 就写整数目标值。
         2) Qt 的 QSS **不支持 line-height**，QLabel 自动折行时行距只有 ~1.0 倍字高，
            两行必然粘连 → 行距改由富文本控制（app.py 的 _fit_disk_lines_now 用
            <div style="line-height:150%">），这里只管字体与底色；
         3) 标签被卡片里的 QVBoxLayout 压到 11px（< 一行字高）时两行会重叠 ——
            高度由 _fit_disk_lines 按实际行数 setMinimumHeight 锁死。
       所以这里**不要**再靠 padding 假装行距（会连同首行一起顶下去）。 */
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: {f(11)}; color: {P["TEXT3"]}; background: transparent;
}}

/* 键值行：左侧灰标签，右侧实值，中间留白 —— 设置页「关于」的写法 */
QLabel#KVKey  {{ color: {P["TEXT2"]}; font-size: {f(12.5)}; background: transparent; }}
QLabel#KVVal  {{ font-size: {f(13)}; font-weight: 600; background: transparent; }}
QLabel#KVSub  {{ color: {P["TEXT3"]}; font-size: {f(11)}; background: transparent; }}

/* 发丝分隔线：比普通边框更淡，只做结构提示不做装饰 */
QFrame#VSep {{ background: {bgl("LINE")}; max-width: {s(1)}; border: none; }}
QFrame#HSep {{ background: {bgl("LINE")}; max-height: {s(1)}; border: none; }}

/* ---------- category cards (optimize level 0) ---------- */
QFrame#CatCard {{
    background: {bg("PANEL")}; border: {s(1)} solid {bgl("LINE")};
    border-radius: {s(R_CTL)}; padding: 0;
}}
QFrame#CatCard:hover {{ border-color: {P["BLUE"]}; background: {bg("BLUE_SOFT2")}; }}
QLabel#CatIcon {{ font-size: {f(15)}; background: transparent; }}
QLabel#CatName  {{ font-size: {f(13.5)}; font-weight: 600; background: transparent; }}
QLabel#CatSub   {{ font-size: {f(11.5)}; color: {P["TEXT3"]}; background: transparent; }}
QLabel#CatArrow {{ font-size: {f(16)}; color: {P["TEXT3"]}; background: transparent; }}

/* 侧栏分组标题：小号灰字，只做视觉分层，不可点击 */
QLabel#NavGroup {{
    color: {P["TEXT3"]}; font-size: {f(11)}; font-weight: 600;
    padding: {s(9)} {s(4)} {s(1)} {s(13)}; letter-spacing: {s(1)};
    min-height: {s(15)};
}}
/* R16：可折叠的组标题按钮（▾/▸ + 组名），样式与 NavGroup 一致、可悬停 */
QPushButton#NavGroupBtn {{
    text-align: left; border: none; background: transparent;
    color: {P["TEXT3"]}; font-size: {f(11)}; font-weight: 600;
    padding: {s(9)} {s(4)} {s(1)} {s(13)}; letter-spacing: {s(1)};
    min-height: {s(15)};
}}
QPushButton#NavGroupBtn:hover {{ color: {P["TEXT"]}; }}
/* 侧栏折叠按钮（≡）：放在侧栏顶部（任务管理器风格），透明底 + 悬停淡底 */
QPushButton#NavToggleBtn {{
    background: transparent; border: none; border-radius: {s(6)};
    padding: {s(4)};
}}
QPushButton#NavToggleBtn:hover {{ background: {bg("CARD2")}; }}
/* nav buttons：选中态 = 左侧高亮竖条 + 主题色淡底（Fluent / 效果图写法） */
QPushButton#NavItem {{
    text-align: left; padding: {s(9)} {s(12)} {s(9)} {s(13)};
    border: none; border-left: {s(3)} solid transparent;
    border-top-right-radius: {s(R_CTL)}; border-bottom-right-radius: {s(R_CTL)};
    border-top-left-radius: 0px; border-bottom-left-radius: 0px;
    background: transparent; color: {P["TEXT2"]}; font-size: {f(13.5)};
    icon-size: 0px;
}}
QPushButton#NavItem:hover   {{ background: {bg("CARD2")}; color: {P["TEXT"]}; }}
/* 窄侧栏（图标栏）模式：[compact="true"] 由 app.py 的 _set_nav_compact() 写入。
   64px 侧栏下左右 padding 共 28px（13+3 边框+12）只剩 36px，两字缩写 27px
   加 7px 圆点后被裁成一个字 —— 收起 padding、字号降一档并居中。 */
QPushButton#NavItem[compact="true"] {{
    padding: {s(9)} {s(2)} {s(9)} {s(6)};
    text-align: center; font-size: {f(12)};
}}
/* 图标栏（点 ≡ 折叠侧栏）：只留图标居中、无文字（类似任务管理器） */
QPushButton#NavItem[rail="true"] {{
    padding: {s(12)} {s(5)} {s(12)} {s(13)};
    text-align: center; font-size: {f(12)};
}}QPushButton#NavItem:checked {{
    background: {bg("BLUE_SOFT")}; color: {P["TEXT"]}; font-weight: 600;
    border-left: {s(3)} solid {P["BLUE"]};
}}
/* 域色变体（v1.6 阶段 B）：按 app.py 的 NAV_DOMAINS 写入的 domain 属性，
   选中态竖条与淡底换成该域的专属色 —— 颜色名全是调色板里真有的令牌。
   悬停态不区分域（保持通用灰色反馈），只有选中才亮域色。 */
QPushButton#NavItem[domain="OK"]:checked {{
    background: {bg("OK_BG")}; border-left: {s(3)} solid {P["OK"]};
}}
QPushButton#NavItem[domain="WARN"]:checked {{
    background: {bg("WARN_BG")}; border-left: {s(3)} solid {P["WARN"]};
}}
QPushButton#NavItem[domain="ACCENT_CPU"]:checked {{
    background: {bg("ACCENT_CPU_SOFT")}; border-left: {s(3)} solid {P["ACCENT_CPU"]};
}}
QPushButton#NavItem[domain="ACCENT_MEM"]:checked {{
    background: {bg("ACCENT_MEM_SOFT")}; border-left: {s(3)} solid {P["ACCENT_MEM"]};
}}
QPushButton#NavItem[domain="ACCENT_GPU"]:checked {{
    background: {bg("ACCENT_GPU_SOFT")}; border-left: {s(3)} solid {P["ACCENT_GPU_TEXT"]};
}}
QPushButton#NavItem[domain="ACCENT_DISK"]:checked {{
    background: {bg("ACCENT_DISK_SOFT")}; border-left: {s(3)} solid {P["ACCENT_DISK"]};
}}
QPushButton#NavItem[domain="ACCENT_NET"]:checked {{
    background: {bg("ACCENT_NET_SOFT")}; border-left: {s(3)} solid {P["ACCENT_NET"]};
}}

/* ---------- 参考 A：侧栏（2027-01-02 · Win11 设置式，‹ 设置 / 无图标 / 底部用户块） ---------- */
QPushButton#NavBack {{
    text-align: left; border: none; background: transparent;
    color: {P["TEXT"]}; font-size: {f(14)}; padding: {s(10)} {s(12)};
    border-radius: {s(5)};
}}
QPushButton#NavBack:hover {{ background: {bg("CARD2")}; }}
QWidget#NavUser {{ background: transparent; }}
QLabel#NavAvatar {{
    background: {P["BLUE"]}; color: {P["ON_ACCENT"]}; border-radius: 14px;
    font-size: {f(12)}; font-weight: 700;
}}
QLabel#NavUserName {{ font-size: {f(13)}; color: {P["TEXT"]}; background: transparent; }}
QLabel#NavUserVer {{ font-size: {f(11)}; color: {P["TEXT3"]}; background: transparent; }}
/* 选中态统一：中性底 + accent 左条（覆盖上面的域色变体，后写优先） */
QPushButton#NavItem:checked,
QPushButton#NavItem[domain="OK"]:checked,
QPushButton#NavItem[domain="WARN"]:checked,
QPushButton#NavItem[domain="ACCENT_CPU"]:checked,
QPushButton#NavItem[domain="ACCENT_MEM"]:checked,
QPushButton#NavItem[domain="ACCENT_GPU"]:checked,
QPushButton#NavItem[domain="ACCENT_DISK"]:checked,
QPushButton#NavItem[domain="ACCENT_NET"]:checked {{
    background: {bg("CARD2")}; color: {P["TEXT"]}; font-weight: 600;
    border-left: {s(3)} solid {P["BLUE"]};
}}
QLabel#RefCrumb {{ font-size: {f(12)}; color: {P["TEXT3"]}; background: transparent; }}
QLabel#RefH1 {{ font-size: {f(26)}; font-weight: 600; color: {P["TEXT"]}; background: transparent; }}

/* ---------- 参考 A：概览分组列表（v1.8 UI refresh，pages/overview.py 的 _ref_*） ---------- */
QWidget#RefBody {{ background: {bg("BG")}; }}
QLabel#RefGLab {{
    font-size: {f(12.5)}; font-weight: 600; color: {P["TEXT"]};
    background: transparent; padding: 0 0 0 {s(2)};
}}
QFrame#RefCard {{
    background: {bg("CARD")}; border: {s(1)} solid {bgl("LINE")}; border-radius: {s(6)};
}}
QFrame#RefRow {{
    background: transparent; border: none;
    border-bottom: {s(1)} solid {bgl("LINE")};
}}
QFrame#RefRow[last="true"] {{ border-bottom: none; }}
QFrame#RefRow[clickable="true"]:hover {{ background: {bg("CARD2")}; }}
QLabel#RefIcon {{ background: transparent; }}
QLabel#RefTT {{ font-size: {f(14)}; color: {P["TEXT"]}; background: transparent; }}
QLabel#RefTS {{ font-size: {f(12)}; color: {P["TEXT3"]}; background: transparent; }}
QLabel#RefVal {{ font-size: {f(13)}; color: {P["TEXT2"]}; background: transparent; }}
QLabel#RefChev {{ font-size: {f(15)}; color: {P["TEXT3"]}; background: transparent; }}
QLabel#RefPill {{
    font-size: {f(12)}; color: {P["OK"]}; background: {bg("OK_BG")};
    border-radius: {s(4)}; padding: {s(2)} {s(8)};
}}

/* 页级域色（v1.6 P1）：页面根 widget 由 app.py 写入 domain 属性后，
   该页所有一级卡片顶部出现 3px 域色顶线 —— 「一眼分清这页属于哪类」。 */
QWidget[domain="OK"] QFrame#Card, QWidget[domain="OK"] QFrame#HubCard {{
    border-top: {s(3)} solid {P["OK"]}; }}
QWidget[domain="WARN"] QFrame#Card, QWidget[domain="WARN"] QFrame#HubCard {{
    border-top: {s(3)} solid {P["WARN"]}; }}
QWidget[domain="ACCENT_CPU"] QFrame#Card, QWidget[domain="ACCENT_CPU"] QFrame#HubCard {{
    border-top: {s(3)} solid {P["ACCENT_CPU"]}; }}
QWidget[domain="ACCENT_MEM"] QFrame#Card, QWidget[domain="ACCENT_MEM"] QFrame#HubCard {{
    border-top: {s(3)} solid {P["ACCENT_MEM"]}; }}
QWidget[domain="ACCENT_GPU"] QFrame#Card, QWidget[domain="ACCENT_GPU"] QFrame#HubCard {{
    border-top: {s(3)} solid {P["ACCENT_GPU_TEXT"]}; }}
QWidget[domain="ACCENT_DISK"] QFrame#Card, QWidget[domain="ACCENT_DISK"] QFrame#HubCard {{
    border-top: {s(3)} solid {P["ACCENT_DISK"]}; }}
QWidget[domain="ACCENT_NET"] QFrame#Card, QWidget[domain="ACCENT_NET"] QFrame#HubCard {{
    border-top: {s(3)} solid {P["ACCENT_NET"]}; }}

/* EPP 快捷档位分段控件（v1.6 P3）：三段互斥，选中段用主题蓝点亮 */
QPushButton#SegBtn {{ padding: {s(4)} {s(16)}; border-radius: {s(R_CTL)}; }}
QPushButton#SegBtn:checked {{
    background: {bg("BLUE_SOFT")}; border-color: {P["BLUE"]}; font-weight: 600;
}}

/* generic buttons（Fluent 次要按钮：抬起的浅色面 + 细边框）
   深色下不能再用 PANEL —— 它比卡片还暗，按钮会"陷"进卡片里看不见；
   改用 CARD2 做抬起面，边框用 LINE2 保证可辨。 */
QPushButton {{
    background: {bg("CARD2") if dark else bg("PANEL")};
    border: {s(1)} solid {bgl("LINE2")};
    border-bottom-color: {bgl("BORDER_BOTTOM")};
    border-radius: {s(R_CTL)}; padding: {s(5)} {s(13)}; color: {P["TEXT"]};
}}
QPushButton:hover    {{ background: {bg("LINE2") if dark else bg("PANEL2")};
                        border-color: {P["BLUE"] if dark else bgl("LINE2")}; }}
QPushButton:pressed  {{ background: {bg("LINE")}; border-bottom-color: {bgl("LINE")}; }}
QPushButton:disabled {{ color: {P["TEXT3"]}; border-color: {bgl("LINE")};
                        background: {bg("BG") if dark else bg("BG")}; }}
QPushButton:focus {{ border-color: {P["BLUE"]}; }}
QPushButton#Primary {{
    background: {P["BLUE"]}; border: {s(1)} solid {P["BLUE"]};
    border-bottom-color: {darken(P["BLUE"], 0.18)};
    border-radius: {s(14)}; padding: {s(6)} {s(18)};
    color: {P["ON_ACCENT"]}; font-weight: 600;
}}
QPushButton#Primary:hover   {{ background: {P["BLUE_HOVER"]}; border-color: {P["BLUE_HOVER"]}; }}
QPushButton#Primary:pressed {{ background: {P["BLUE_ACTIVE"]}; border-color: {P["BLUE_ACTIVE"]}; }}
QPushButton#Primary:disabled{{ background: {bg("LINE")}; border-color: {bgl("LINE")}; color: {P["TEXT3"]}; }}
QPushButton#Danger {{
    background: {bg("ERR_BG")}; border: {s(1)} solid {P["ERR"]};
    border-bottom-color: {darken(P["ERR"], 0.18)};
    color: {P["ERR"]}; font-weight: 600;
}}
QPushButton#Danger:hover   {{ background: {bg("ERR_BG")}; border-color: {P["ERR"]}; color: {P["ERR"]}; }}
QPushButton#Danger:pressed {{ background: {P["ERR"]}; border-color: {P["ERR"]}; color: #FFFFFF; }}

/* 分段切换按钮（软件管理 / 分类筛选） */
QPushButton#SegBtn {{
    background: {bg("PANEL")}; border: {s(1)} solid {bgl("LINE2")};
    border-bottom-color: {bgl("BORDER_BOTTOM")};
    border-radius: {s(R_CTL)}; padding: {s(4)} {s(14)}; color: {P["TEXT2"]};
}}
QPushButton#SegBtn:hover {{ background: {bg("PANEL2")}; color: {P["TEXT"]}; }}
QPushButton#SegBtn:checked {{
    background: {P["BLUE"]}; border-color: {P["BLUE"]};
    border-bottom-color: {darken(P["BLUE"], 0.18)};
    color: {P["ON_ACCENT"]}; font-weight: 600;
}}

/* cards：顶部极轻的提亮渐变，让卡片在深色底上有「抬升」感（效果图的层次）。
   底边用 BORDER_BOTTOM 发丝线 —— 比四周的 LINE 深一档，卡片立体感来自这里。 */
QFrame#Card {{
    background: {bg("CARD")};
    border: {s(1)} solid {bgl("LINE")}; 
    border-radius: {s(R_CARD)};
}}
QFrame#HubCard {{
    background: {bg("CARD")};
    border: {s(1)} solid {bgl("LINE")}; 
    border-radius: {s(R_CARD)};
}}
QFrame#HubCard:hover {{
    background: {bg("CARD2")};
    border: {s(1)} solid {bgl("BLUE")};
}}
QLabel#HubTitle {{ font-size: {f(15)}; font-weight: 600; color: {bg("TEXT")};
                   background: transparent; }}
QLabel#HubDesc  {{ font-size: {f(12)}; color: {bg("TEXT3")};
                   background: transparent; }}
QLabel#HubIcon  {{ font-size: {f(22)}; background: transparent; }}
QFrame#StatCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {lighten(bg("CARD"), 0.05)}, stop:1 {bg("CARD")});
    border: {s(1)} solid {bgl("LINE")}; border-bottom-color: {bgl("BORDER_BOTTOM")};
    border-radius: {s(R_CARD)};
}}
/* v1.6 对齐效果图：指标卡域色顶线 + 标题圆点（效果图的 mc 卡记忆点） */
QFrame#StatCard[metric="cpu"] {{ border-top: {s(2)} solid {P["ACCENT_CPU"]}; }}
/* CPU 是仪表盘的主卡（占 2×2），数字要压住整块留白 —— 和 1×1 小卡用同一个 23px
   会显得「大卡里塞了个小数字」。单位跟着放大一档，比例才不失调。 */
QFrame#StatCard[metric="cpu"] QLabel#MetricV {{ font-size: {f(56)}; }}
QFrame#StatCard[metric="cpu"] QLabel#MetricU {{ font-size: {f(14)}; }}
QFrame#StatCard[metric="cpu"] QLabel#MetricK {{ font-size: {f(13)}; }}
/* CPU 大卡底部的 Top 3 进程：跟着折线走的辅助信息，压到最小存在感 */
QLabel#Top3Procs {{
    font-size: {f(11)}; color: {P["TEXT3"]}; background: transparent;
    padding-top: {s(2)};
}}
QFrame#StatCard[metric="mem"] {{ border-top: {s(2)} solid {P["ACCENT_MEM"]}; }}
QFrame#StatCard[metric="gpu"] {{ border-top: {s(2)} solid {P["ACCENT_GPU"]}; }}
QFrame#StatCard[metric="net"] {{ border-top: {s(2)} solid {P["ACCENT_NET"]}; }}
QLabel#MetricDot {{
    min-width: {s(7)}; max-width: {s(7)}; min-height: {s(7)}; max-height: {s(7)};
    border-radius: {s(4)}; background: {P["TEXT3"]};
}}
QLabel#MetricDot[metric="cpu"] {{ background: {P["ACCENT_CPU"]}; }}
QLabel#MetricDot[metric="mem"] {{ background: {P["ACCENT_MEM"]}; }}
QLabel#MetricDot[metric="gpu"] {{ background: {P["ACCENT_GPU"]}; }}
QLabel#MetricDot[metric="net"] {{ background: {P["ACCENT_NET"]}; }}
/* hero 健康分卡：大数字是主角（效果图第一眼记忆点） */
QFrame#HeroCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {lighten(bg("CARD"), 0.05)}, stop:1 {bg("CARD")});
    border: {s(1)} solid {bgl("LINE")}; border-top: {s(3)} solid {P["BLUE"]};
    border-bottom-color: {bgl("BORDER_BOTTOM")};
    border-radius: {s(R_CARD)};
}}
QLabel#HeroScore {{ font-size: {f(28)}; font-weight: 800; color: {P["BLUE"]}; background: transparent; }}
QLabel#HeroSub   {{ font-size: {f(11)}; color: {P["TEXT3"]}; background: transparent; }}
QLabel#HeroTitle {{ font-size: {f(10.5)}; color: {P["TEXT3"]}; background: transparent; }}
QLabel#HeroDesc  {{ font-size: {f(12)}; color: {P["TEXT2"]}; background: transparent; }}
/* 快捷入口 hub 格 */
QFrame#HubCell {{ background: {bg("PANEL2")}; border: {s(1)} solid {bgl("LINE")}; border-radius: {s(R_CTL)}; }}
QFrame#HubCell:hover {{ border-color: {bgl("LINE2")}; background: {lighten(bg("PANEL2"), 0.03)}; }}
QPushButton#HubCellBtn {{ background: transparent; border: none; text-align: left;
    padding: 0; font-weight: 700; font-size: {f(12.5)}; color: {P["TEXT"]}; }}
QPushButton#HubCellBtn:hover {{ color: {P["BLUE"]}; }}
QLabel#HubDesc {{ font-size: {f(11)}; color: {P["TEXT3"]}; background: transparent; }}
QLabel#HubNm   {{ font-size: {f(13.5)}; font-weight: 700; color: {P["TEXT"]}; background: transparent; }}
QLabel#HubFt {{ font-size: {f(11)}; color: {P["TEXT3"]};
    border-top: {s(1)} dashed {bgl("LINE")}; padding-top: {s(5)}; background: transparent; }}
/* 电源页「当前生效」状态条（左边框 OK 色是效果图的识别点） */
QFrame#ActiveBar {{
    background: {bg("CARD")}; border: {s(1)} solid {bgl("LINE")};
    border-left: {s(3)} solid {P["OK"]}; border-radius: {s(R_CARD)};
}}
QLabel#ActivePlan {{ font-size: {f(14)}; font-weight: 700; color: {P["TEXT"]}; background: transparent; }}

/* inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {bg("PANEL")}; border: {s(1)} solid {bgl("LINE2")};
    border-bottom-color: {bgl("BORDER_BOTTOM")};
    border-radius: {s(R_CTL)}; padding: {s(5)} {s(9)}; min-height: {s(18)};
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ background: {bg("PANEL2")}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: {s(1)} solid {P["BLUE"]}; background: {bg("PANEL")}; }}
QComboBox::drop-down {{ border: none; width: {s(20)}; }}

/* 指标卡标题行里的紧凑下拉（切换 GPU0/GPU1、切换本机网卡） */
QComboBox#MetricPick {{
    font-size: {f(11)}; color: {P["TEXT2"]};
    padding: {s(1)} {s(6)}; min-height: {s(16)}; border-radius: {s(R_CTL)};
}}
QComboBox#MetricPick::drop-down {{ width: {s(16)}; }}
/* QSpinBox 被 QSS 样式化后默认上下按钮会失效（上键点不动），
   必须显式定义 up/down-button 及箭头，热区才可靠 */
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border; subcontrol-position: top right;
    width: {s(20)}; border: none; background: transparent;
    border-top-right-radius: {s(R_CTL)};
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border; subcontrol-position: bottom right;
    width: {s(20)}; border: none; background: transparent;
    border-bottom-right-radius: {s(R_CTL)};
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QSpinBox::up-button:pressed, QSpinBox::down-button:pressed,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover,
QDoubleSpinBox::up-button:pressed, QDoubleSpinBox::down-button:pressed {{
    background: {bg("BLUE_SOFT")};
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    width: 0; height: 0;
    border-left: {s(4)} solid transparent;
    border-right: {s(4)} solid transparent;
    border-bottom: {s(5)} solid {P["TEXT"]};
}}
QSpinBox::up-arrow:hover, QSpinBox::up-arrow:pressed,
QDoubleSpinBox::up-arrow:hover, QDoubleSpinBox::up-arrow:pressed {{ border-bottom-color: {P["BLUE"]}; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    width: 0; height: 0;
    border-left: {s(4)} solid transparent;
    border-right: {s(4)} solid transparent;
    border-top: {s(5)} solid {P["TEXT"]};
}}
QSpinBox::down-arrow:hover, QSpinBox::down-arrow:pressed,
QDoubleSpinBox::down-arrow:hover, QDoubleSpinBox::down-arrow:pressed {{ border-top-color: {P["BLUE"]}; }}
QComboBox QAbstractItemView {{
    background: {bg("PANEL")}; border: {s(1)} solid {bgl("LINE2")};
    border-radius: {s(R_MENU)};
    selection-background-color: {bg("BLUE_SOFT")};
    selection-color: {P["BLUE"]}; outline: none;
}}
QCheckBox {{ spacing: {s(7)}; background: transparent; }}
{_chk_qss}
/* 兜底：图标加载失败时仍能看到方框 */
QCheckBox::indicator {{
    width: {s(16)}; height: {s(16)}; border: {s(1)} solid {bgl("LINE2")};
    border-radius: {s(R_CHK)}; background: {bg("PANEL")};
}}
QCheckBox::indicator:hover   {{ border-color: {P["BLUE"]}; }}

/* sliders */
QSlider::groove:horizontal {{
    background: {bg("LINE2")}; height: {s(4)}; border-radius: {s(2)};
}}
QSlider::sub-page:horizontal {{
    background: {P["BLUE"]}; height: {s(4)}; border-radius: {s(2)};
}}
QSlider::handle:horizontal {{
    background: {bg("PANEL")}; border: {s(2)} solid {P["BLUE"]};
    width: {s(14)}; height: {s(14)}; margin: {s(-6)} 0; border-radius: {s(9)};
}}
QSlider::handle:horizontal:hover {{ background: {bg("BLUE_SOFT")}; }}

/* tables */
QTableWidget, QTreeWidget {{
    background: {bg("PANEL")}; border: {s(1)} solid {bgl("LINE")}; border-radius: {s(R_CARD)};
    gridline-color: {bgl("LINE")}; outline: none;
    selection-background-color: {bg("BLUE_SOFT")}; selection-color: {P["TEXT"]};
}}
QTableWidget::item, QTreeWidget::item {{ padding: {s(4)} {s(5)}; border-bottom: {s(1)} solid {bgl("LINE")}; }}
QHeaderView::section {{
    background: {bg("PANEL")}; border: none; border-bottom: {s(1)} solid {bgl("LINE")};
    padding: {s(5)} {s(6)}; font-weight: 600; color: {P["TEXT2"]};
}}
QHeaderView::section:hover {{ color: {P["BLUE"]}; }}
QTableCornerButton::section {{ background: {bg("PANEL")}; border: none; }}

/* scrollbars */
QScrollBar:vertical {{ background: transparent; width: {s(10)}; margin: 0; }}
QScrollBar::handle:vertical {{ background: {bgl("LINE2")}; border-radius: {s(5)}; min-height: {s(30)}; }}
QScrollBar::handle:vertical:hover {{ background: {bgl("TEXT3")}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: {s(10)}; }}
QScrollBar::handle:horizontal {{ background: {bgl("LINE2")}; border-radius: {s(5)}; min-width: {s(30)}; }}

/* progress bars（完整胶囊：radius 恒等于 height/2，两端全圆） */
QProgressBar {{
    background: {bg("TRACK")}; border: none; border-radius: {s(4)};
    min-height: {s(8)}; max-height: {s(8)}; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {P["BLUE"]}; border-radius: {s(4)}; }}
QProgressBar#Warn::chunk {{ background: {P["WARN"]}; }}
QProgressBar#Err::chunk  {{ background: {P["ERR"]}; }}
QProgressBar#Cpu::chunk {{ background: {P["ACCENT_CPU"]}; }}
QProgressBar#Mem::chunk {{ background: {P["ACCENT_MEM"]}; }}
QProgressBar#Gpu::chunk {{ background: {P["ACCENT_GPU"]}; }}
QProgressBar#Disk::chunk {{ background: {P["ACCENT_DISK"]}; }}
QProgressBar#Net::chunk {{ background: {P["ACCENT_NET"]}; }}
QProgressBar#Temp::chunk {{ background: {P["TEMP"]}; }}
QProgressBar#TempErr::chunk {{ background: {P["ERR"]}; }}

/* pills（胶囊） */
QLabel#Pill      {{ background: {bg("LINE")}; color: {P["TEXT2"]}; border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}
QLabel#PillOk    {{ background: {bg("OK_BG")};   color: {P["OK"]};   border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}
QLabel#PillWarn  {{ background: {bg("WARN_BG")}; color: {P["WARN"]}; border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}
QLabel#PillErr   {{ background: {bg("ERR_BG")};  color: {P["ERR"]};  border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}
QLabel#PillBlue  {{ background: {bg("BLUE_SOFT")}; color: {P["BLUE"]}; border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}
QLabel#PillCpu   {{ background: {bg("ACCENT_CPU_SOFT")};  color: {P["ACCENT_CPU"]};  border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}
QLabel#PillMem   {{ background: {bg("ACCENT_MEM_SOFT")};  color: {P["ACCENT_MEM"]};  border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}
QLabel#PillGpu   {{ background: {bg("ACCENT_GPU_SOFT")};  color: {P["ACCENT_GPU_TEXT"]};  border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}
QLabel#PillDisk  {{ background: {bg("ACCENT_DISK_SOFT")}; color: {P["ACCENT_DISK"]}; border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}
QLabel#PillNet   {{ background: {bg("ACCENT_NET_SOFT")};  color: {P["ACCENT_NET_TEXT"]};  border-radius: {s(12)}; padding: {s(3)} {s(11)}; font-size: {f(11.5)}; }}

/* 主题色预览块（设置页小色块） */
QLabel#AccentChip {{
    border-radius: {s(R_MENU)}; border: {s(1)} solid {bgl("LINE2")};
    min-width: {s(46)}; max-width: {s(46)}; min-height: {s(24)}; max-height: {s(24)};
}}

/* notices：颜色全部取自调色板（v1.6 阶段 A：padding 12/15→9/13，字号 12.5→12，密度收紧） */
QLabel#Notice {{
    border-radius: {s(R_NOTICE)}; padding: {s(9)} {s(13)}; font-size: {f(12)};
    background: {bg("BLUE_SOFT2")}; border: {s(1)} solid {bgl("BLUE")}; color: {P["NOTICE_TEXT"]};
}}
QLabel#NoticeWarn {{ border-radius: {s(R_NOTICE)}; padding: {s(9)} {s(13)}; font-size: {f(12)};
    background: {bg("WARN_BG")}; border: {s(1)} solid {bgl("WARN")}; color: {P["WARN"]}; }}
QLabel#NoticeErr  {{ border-radius: {s(R_NOTICE)}; padding: {s(9)} {s(13)}; font-size: {f(12)};
    background: {bg("ERR_BG")}; border: {s(1)} solid {bgl("ERR")}; color: {P["ERR"]}; }}
QLabel#NoticeOk   {{ border-radius: {s(R_NOTICE)}; padding: {s(9)} {s(13)}; font-size: {f(12)};
    background: {bg("OK_BG")}; border: {s(1)} solid {bgl("OK")}; color: {P["OK"]}; }}

/* 显卡伪装：横贯整卡的「当前名 → 新名」大号预览块 */
QLabel#GpuPreview {{
    border-radius: {s(R_CARD)}; padding: {s(16)} {s(18)}; font-size: {f(14)};
    background: {bg("PANEL2")}; border: {s(1)} solid {bgl("LINE2")}; color: {P["TEXT"]};
}}

QStatusBar {{ background: {bg("PANEL")}; border-bottom-left-radius: {s(R_SHELL)}; border-bottom-right-radius: {s(R_SHELL)}; border-top: {s(1)} solid {bgl("LINE")}; color: {P["TEXT2"]}; }}
QStatusBar[maximized="true"] {{ border-bottom-left-radius: 0px; border-bottom-right-radius: 0px; }}
QStatusBar::item {{ border: none; }}
/* 顶栏搜索框（效果图的 .search） */
QLineEdit#SearchBox {{ background: {bg("PANEL2")}; border: {s(1)} solid {bgl("LINE")};
    border-radius: {s(R_CTL)}; padding: {s(4)} {s(12)}; color: {P["TEXT2"]}; }}
QLineEdit#SearchBox:focus {{ color: {P["TEXT"]}; border: {s(1)} solid {P["BLUE"]}; }}
/* 电源页页签：段落式（效果图的 .tabs） */
QTabWidget#PowTabs::pane {{ border: {s(1)} solid {bgl("LINE")}; border-radius: {s(R_CARD)}; background: {bg("PANEL")}; top: 0px; }}
QTabWidget#PowTabs QTabBar::tab {{
    background: transparent; padding: {s(5)} {s(18)}; margin: {s(3)};
    border: none; border-radius: {s(R_CTL)}; color: {P["TEXT2"]};
}}
QTabWidget#PowTabs QTabBar::tab:selected {{ background: {bg("PANEL2")}; color: {P["TEXT"]}; font-weight: 600; }}
QTabWidget#PowTabs QTabBar::tab:hover {{ color: {P["TEXT"]}; }}
/* 右栏信息卡：键值行加虚线分隔（效果图的 .kv） */
QWidget[sidecol="true"] QLabel#KVVal {{ border-bottom: {s(1)} dashed {bgl("LINE")}; padding-bottom: {s(3)}; }}
/* 通用页签：QTabWidget / QTabBar 自身背景必须透明（或主题色），否则浅色主题下
   页签栏会露出系统默认的深色底，未选中的深灰文字几乎看不见 */
QTabWidget {{ background: transparent; }}
QTabBar {{ background: transparent; }}
QTabWidget::pane {{ border: {s(1)} solid {bgl("LINE")}; border-radius: {s(R_CARD)}; background: {bg("PANEL")}; top: {s(-1)}; }}
QTabBar::tab {{
    background: transparent; padding: {s(7)} {s(10)}; border: {s(1)} solid transparent;
    border-top-left-radius: {s(R_CTL)}; border-top-right-radius: {s(R_CTL)}; color: {P["TEXT2"]};
}}
QTabBar::tab:selected {{ background: {bg("BLUE_SOFT")}; border: {s(1)} solid {P["BLUE"]}; border-bottom: {s(2)} solid {P["BLUE"]}; color: {P["BLUE"]}; font-weight: 700; }}
QListWidget {{ background: {bg("PANEL")}; border: {s(1)} solid {bgl("LINE")}; border-radius: {s(R_CARD)}; outline: none; }}
QListWidget::item {{ padding: {s(7)} {s(6)}; border-radius: {s(R_CTL)}; }}
QListWidget::item:selected {{ background: {bg("BLUE_SOFT")}; color: {P["TEXT"]}; }}
QToolTip {{ background: {bg("PANEL")}; color: {P["TEXT"]}; border: {s(1)} solid {bgl("LINE2")}; border-radius: {s(R_MENU)}; padding: {s(5)} {s(8)}; }}

QMenu {{ background: {bg("PANEL")}; color: {P["TEXT"]}; border: {s(1)} solid {bgl("LINE")}; border-radius: {s(R_MENU)}; padding: {s(5)}; }}
QMenu::item {{ padding: {s(6)} {s(22)} {s(6)} {s(14)}; border-radius: {s(R_CTL)}; }}
QMenu::item:selected {{ background: {bg("BLUE_SOFT")}; color: {P["BLUE"]}; }}
QMenu::separator {{ height: {s(1)}; background: {bgl("LINE")}; margin: {s(4)} {s(8)}; }}

QMessageBox {{ background: {bg("PANEL")}; border-radius: {s(R_CARD)}; }}
QMessageBox QLabel {{ color: {P["TEXT"]}; }}

/* dialogs (startup mode chooser etc.) must follow the active theme */
QDialog {{ background: {bg("BG")}; }}
QDialog QLabel {{ color: {P["TEXT"]}; background: transparent; }}
QDialog QLabel#DlgTitle {{ font-size: {f(15)}; font-weight: 600; }}
QDialog QLabel#DlgDesc  {{ color: {P["TEXT2"]}; font-size: {f(12.5)}; }}

/* 安全确认对话框（屏幕正中） */
QDialog#SafetyDialog {{ background: {bg("PANEL")}; border-radius: {s(R_CARD)}; }}
QLabel#SdIcon {{ font-size: {f(26)}; color: {P["WARN"]}; background: transparent; }}
QLabel#SdTitle {{ font-size: {f(15.5)}; font-weight: 600; }}
QLabel#SdDesc {{ color: {P["TEXT2"]}; font-size: {f(12.5)}; }}
QLabel#SDLabel {{ color: {P["TEXT2"]}; font-size: {f(12.5)}; font-weight: 600; }}
QLabel#SdWarn {{
    background: {bg("WARN_BG")}; color: {P["WARN"]};
    border: {s(1)} solid {bgl("WARN")}; border-radius: {s(R_NOTICE)};
    padding: {s(9)} {s(11)}; font-size: {f(12.5)};
}}
QListWidget#SdList {{
    background: {bg("BG")}; border: {s(1)} solid {bgl("LINE")};
    border-radius: {s(R_NOTICE)}; outline: none; font-size: {f(12.5)};
}}
QListWidget#SdList::item {{ padding: {s(6)} {s(8)}; color: {P["TEXT"]}; }}
""")
