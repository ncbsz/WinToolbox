# -*- coding: utf-8 -*-
"""单色线性图标（QPainter 自绘，零外部资源）。

为什么不直接用 emoji / SVG：
  · emoji 在深浅主题下颜色不可控，不同系统字体渲染差异大（Win10/11 差一截）
  · SVG 要额外打包 QtSvg 模块 + 资源文件，且 QIcon 着色还得再过一层
  · QPainter 直接画在 QPixmap 上：颜色由调用方给（TEXT / TEXT2 / accent），
    线宽按 DPR 自适应，深浅主题同一个图标只是换个颜色

风格约定（改图标时守住这几条，21 个才不会花）：
  1. 画布 24×24 逻辑单位，实际内容留 3 单位边距（有效区 18×18）
  2. 线宽 1.6，圆头圆角（RoundCap + RoundJoin）
  3. 只用线条，不用填充（除了 ≤3 单位的点缀，如圆点）
  4. 不追求写实，追求「一眼认出」—— 细节越少越好

用法：
    from ui_icons import icon
    btn.setIcon(icon("network", T.palette(dark)["TEXT2"], 18))
"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QIcon, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF)

_GRID = 24.0          # 逻辑画布
_PAD = 3.0            # 边距
_LW = 1.6             # 线宽（逻辑单位）


def _pen(color, w=_LW):
    p = QPen(QColor(color))
    p.setWidthF(w)
    p.setCapStyle(Qt.RoundCap)
    p.setJoinStyle(Qt.RoundJoin)
    return p


def _gear(p, s):
    """齿轮：外圆 + 8 个齿 + 内孔。"""
    c = s / 2.0
    r = s * 0.22
    p.drawEllipse(QRectF(c - r, c - r, r * 2, r * 2))
    for i in range(8):
        p.save()
        p.translate(c, c)
        p.rotate(i * 45)
        p.drawLine(QPointF(0, -s * 0.30), QPointF(0, -s * 0.44))
        p.restore()


def _brush(p, s):
    """画笔（个性化）：笔杆 + 笔头。比调色板更好认 —— 调色板画小了像太阳。"""
    c = s / 2.0
    p.drawLine(QPointF(c + 0.28 * s, c - 0.28 * s), QPointF(c - 0.01 * s, c + 0.01 * s))
    path = QPainterPath()
    path.moveTo(c - 0.01 * s, c + 0.01 * s)
    path.lineTo(c - 0.27 * s, c + 0.23 * s)
    path.lineTo(c - 0.09 * s, c + 0.27 * s)
    path.closeSubpath()
    p.drawPath(path)


def _shield(p, s):
    """盾牌：上宽下尖。"""
    c = s / 2.0
    w, h = s * 0.30, s * 0.42
    path = QPainterPath()
    path.moveTo(c - w, c - h * 0.7)
    path.lineTo(c + w, c - h * 0.7)
    path.lineTo(c + w, c + h * 0.1)
    path.quadTo(c + w * 0.8, c + h * 0.6, c, c + h)
    path.quadTo(c - w * 0.8, c + h * 0.6, c - w, c + h * 0.1)
    path.closeSubpath()
    p.drawPath(path)


def _lock(p, s):
    """锁：锁体 + 半圆锁梁。"""
    c = s / 2.0
    w, h = s * 0.26, s * 0.20
    body = QRectF(c - w, c - h * 0.2, w * 2, h * 1.9)
    p.drawRoundedRect(body, 2.0, 2.0)
    p.drawArc(QRectF(c - w * 0.62, c - h * 2.1, w * 1.24, h * 2.2), 0, 180 * 16)


def _globe(p, s):
    """地球：圆 + 一条赤道 + 一条经线。"""
    c = s / 2.0
    r = s * 0.34
    p.drawEllipse(QRectF(c - r, c - r, r * 2, r * 2))
    p.drawLine(QPointF(c - r, c), QPointF(c + r, c))
    p.drawEllipse(QRectF(c - r * 0.42, c - r, r * 0.84, r * 2))


def _refresh(p, s):
    """循环箭头：两段弧 + 两个箭头尖。"""
    c = s / 2.0
    r = s * 0.30
    p.drawArc(QRectF(c - r, c - r, r * 2, r * 2), 40 * 16, 130 * 16)
    p.drawArc(QRectF(c - r, c - r, r * 2, r * 2), 220 * 16, 130 * 16)
    p.drawLine(QPointF(c + r * 0.55, c - r * 0.95),
               QPointF(c + r * 0.95, c - r * 0.55))
    p.drawLine(QPointF(c + r * 0.95, c - r * 0.55),
               QPointF(c + r * 0.40, c - r * 0.40))


def _gamepad(p, s):
    """手柄：横向圆角矩形 + 十字 + 两个点。"""
    c = s / 2.0
    w, h = s * 0.34, s * 0.18
    p.drawRoundedRect(QRectF(c - w, c - h, w * 2, h * 2), h, h)
    p.drawLine(QPointF(c - w * 0.52, c), QPointF(c - w * 0.20, c))
    p.drawLine(QPointF(c - w * 0.36, c - 0.14 * s), QPointF(c - w * 0.36, c + 0.14 * s))
    p.drawPoint(QPointF(c + w * 0.46, c - 0.10 * s))
    p.drawPoint(QPointF(c + w * 0.26, c + 0.10 * s))


def _box(p, s):
    """包裹：立方体三条棱 + 顶盖。"""
    c = s / 2.0
    w, h = s * 0.30, s * 0.28
    p.drawRect(QRectF(c - w, c - h * 0.55, w * 2, h * 1.55))
    p.drawLine(QPointF(c - w, c + h * 0.25), QPointF(c + w, c + h * 0.25))
    p.drawLine(QPointF(c, c + h * 0.25), QPointF(c, c + h))


def _folder(p, s):
    """文件夹：梯形盖 + 矩形体。"""
    c = s / 2.0
    w, h = s * 0.32, s * 0.24
    path = QPainterPath()
    path.moveTo(c - w, c - h)
    path.lineTo(c - w * 0.25, c - h)
    path.lineTo(c - w * 0.05, c - h * 0.55)
    path.lineTo(c + w, c - h * 0.55)
    path.lineTo(c + w, c + h)
    path.lineTo(c - w, c + h)
    path.closeSubpath()
    p.drawPath(path)


def _keyboard(p, s):
    """键盘：矩形 + 两排点 + 空格。"""
    c = s / 2.0
    w, h = s * 0.34, s * 0.20
    p.drawRoundedRect(QRectF(c - w, c - h, w * 2, h * 2), 2.0, 2.0)
    for i in (-1, 0, 1):
        p.drawPoint(QPointF(c + i * w * 0.45, c - h * 0.3))
        p.drawPoint(QPointF(c + i * w * 0.45, c + h * 0.25))
    p.drawLine(QPointF(c - w * 0.3, c + h * 0.6), QPointF(c + w * 0.3, c + h * 0.6))


def _bolt(p, s):
    """闪电：折线。"""
    c = s / 2.0
    path = QPainterPath()
    path.moveTo(c + 0.10 * s, c - 0.34 * s)
    path.lineTo(c - 0.14 * s, c + 0.02 * s)
    path.lineTo(c + 0.06 * s, c + 0.02 * s)
    path.lineTo(c - 0.08 * s, c + 0.34 * s)
    path.lineTo(c + 0.16 * s, c - 0.04 * s)
    path.lineTo(c - 0.04 * s, c - 0.04 * s)
    path.closeSubpath()
    p.drawPath(path)


def _browser(p, s):
    """浏览器：圆 + 横线 + 竖线（经纬网）。"""
    c = s / 2.0
    r = s * 0.32
    p.drawEllipse(QRectF(c - r, c - r, r * 2, r * 2))
    p.drawLine(QPointF(c - r, c - r * 0.35), QPointF(c + r, c - r * 0.35))
    p.drawLine(QPointF(c, c - r), QPointF(c, c + r))


def _key(p, s):
    """钥匙：圆环 + 杆 + 两齿。"""
    c = s / 2.0
    r = s * 0.13
    p.drawEllipse(QRectF(c - r - 0.10 * s, c - r - 0.06 * s, r * 2, r * 2))
    p.drawLine(QPointF(c, c + 0.02 * s), QPointF(c + 0.24 * s, c + 0.30 * s))
    p.drawLine(QPointF(c + 0.14 * s, c + 0.22 * s), QPointF(c + 0.22 * s, c + 0.14 * s))


def _zoom(p, s):
    """放大镜：圆 + 斜柄。"""
    c = s / 2.0
    r = s * 0.26
    p.drawEllipse(QRectF(c - r - 0.06 * s, c - r - 0.06 * s, r * 2, r * 2))
    p.drawLine(QPointF(c + r * 0.62, c + r * 0.62), QPointF(c + 0.32 * s, c + 0.32 * s))


def _trash(p, s):
    """垃圾桶（清理）：提手 + 桶身 + 两条竖线。比扫帚好认 —— 扫帚画小了像斜线三角。"""
    c = s / 2.0
    w, h = s * 0.22, s * 0.26
    p.drawLine(QPointF(c - w * 0.55, c - h * 0.78), QPointF(c + w * 0.55, c - h * 0.78))
    p.drawLine(QPointF(c - w * 0.30, c - h * 0.78), QPointF(c - w * 0.30, c - h * 1.02))
    p.drawLine(QPointF(c + w * 0.30, c - h * 0.78), QPointF(c + w * 0.30, c - h * 1.02))
    p.drawLine(QPointF(c - w * 0.30, c - h * 1.02), QPointF(c + w * 0.30, c - h * 1.02))
    path = QPainterPath()
    path.moveTo(c - w, c - h * 0.52)
    path.lineTo(c + w, c - h * 0.52)
    path.lineTo(c + w * 0.74, c + h)
    path.lineTo(c - w * 0.74, c + h)
    path.closeSubpath()
    p.drawPath(path)
    for dx in (-0.36, 0.36):
        p.drawLine(QPointF(c + dx * w, c - h * 0.22), QPointF(c + dx * w * 0.82, c + h * 0.66))


def _registry(p, s):
    """注册表树形：一根竖干 + 三根横枝 + 枝头节点。比扳手好认。"""
    c = s / 2.0
    x0 = c - 0.26 * s
    p.drawLine(QPointF(x0, c - 0.28 * s), QPointF(x0, c + 0.28 * s))
    for dy in (-0.24, 0.0, 0.24):
        y = c + dy * s
        p.drawLine(QPointF(x0, y), QPointF(c + 0.12 * s, y))
        p.drawEllipse(QRectF(c + 0.12 * s, y - 1.7, 3.4, 3.4))


def _blocks(p, s):
    """堆积方块（系统组件）：下两块 + 上夹一块。比拼图好认。"""
    c = s / 2.0
    w = s * 0.17
    p.drawRoundedRect(QRectF(c - w * 2.15, c + 0.05 * s, w * 1.95, w * 1.95), 1.4, 1.4)
    p.drawRoundedRect(QRectF(c + 0.20, c + 0.05 * s, w * 1.95, w * 1.95), 1.4, 1.4)
    p.drawRoundedRect(QRectF(c - w * 0.98, c - 0.32 * s, w * 1.95, w * 1.95), 1.4, 1.4)


def _burst(p, s):
    """爆炸：八角星（尖角向外）。"""
    c = s / 2.0
    poly = QPolygonF()
    for i in range(16):
        ang = (i * 22.5) * 3.14159265 / 180.0
        rr = s * (0.34 if i % 2 == 0 else 0.16)
        import math
        poly.append(QPointF(c + rr * math.cos(ang), c + rr * math.sin(ang)))
    p.drawPolygon(poly)


def _clipboard(p, s):
    """剪贴板：板 + 上夹 + 两条线。"""
    c = s / 2.0
    w, h = s * 0.24, s * 0.30
    p.drawRoundedRect(QRectF(c - w, c - h, w * 2, h * 2), 2.0, 2.0)
    p.drawRoundedRect(QRectF(c - w * 0.40, c - h - 0.05 * s, w * 0.80, h * 0.30),
                      1.5, 1.5)
    for dy in (-0.06, 0.10):
        p.drawLine(QPointF(c - w * 0.55, c + dy * s), QPointF(c + w * 0.55, c + dy * s))


def _chip(p, s):
    """芯片：方块 + 四边引脚。"""
    c = s / 2.0
    w = s * 0.24
    p.drawRoundedRect(QRectF(c - w, c - w, w * 2, w * 2), 2.0, 2.0)
    for d in (-0.12 * s, 0.04 * s):
        p.drawLine(QPointF(c + d, c - w), QPointF(c + d, c - w - 0.10 * s))
        p.drawLine(QPointF(c + d, c + w), QPointF(c + d, c + w + 0.10 * s))
        p.drawLine(QPointF(c - w, c + d), QPointF(c - w - 0.10 * s, c + d))
        p.drawLine(QPointF(c + w, c + d), QPointF(c + w + 0.10 * s, c + d))


def _power(p, s):
    """电源：圆环开口 + 竖杠。"""
    c = s / 2.0
    r = s * 0.28
    p.drawArc(QRectF(c - r, c - r, r * 2, r * 2), 120 * 16, 300 * 16)
    p.drawLine(QPointF(c, c - r * 1.35), QPointF(c, c - r * 0.10))


def _monitor(p, s):
    """显示器：矩形 + 支架。"""
    c = s / 2.0
    w, h = s * 0.30, s * 0.22
    p.drawRoundedRect(QRectF(c - w, c - h * 1.3, w * 2, h * 1.9), 2.0, 2.0)
    p.drawLine(QPointF(c, c + h * 0.6), QPointF(c, c + h * 1.1))
    p.drawLine(QPointF(c - w * 0.45, c + h * 1.1), QPointF(c + w * 0.45, c + h * 1.1))


def _arrow_up(p, s):
    """上升箭头 + 底座（启动项）：比火箭好认。"""
    c = s / 2.0
    p.drawLine(QPointF(c, c + 0.24 * s), QPointF(c, c - 0.24 * s))
    p.drawLine(QPointF(c, c - 0.30 * s), QPointF(c - 0.17 * s, c - 0.10 * s))
    p.drawLine(QPointF(c, c - 0.30 * s), QPointF(c + 0.17 * s, c - 0.10 * s))
    p.drawLine(QPointF(c - 0.23 * s, c + 0.31 * s), QPointF(c + 0.23 * s, c + 0.31 * s))


def _memory(p, s):
    """内存条：长条 + 若干触点。"""
    c = s / 2.0
    w, h = s * 0.32, s * 0.14
    p.drawRoundedRect(QRectF(c - w, c - h, w * 2, h * 2), 1.5, 1.5)
    for i in range(4):
        x = c - w * 0.66 + i * w * 0.44
        p.drawLine(QPointF(x, c + h), QPointF(x, c + h + 0.08 * s))


def _plug(p, s):
    """插头（端口）：矩形 + 两根针。"""
    c = s / 2.0
    w, h = s * 0.26, s * 0.16
    p.drawRoundedRect(QRectF(c - w, c - h * 0.4, w * 2, h * 1.6), 2.0, 2.0)
    p.drawLine(QPointF(c - w * 0.40, c - h * 0.4), QPointF(c - w * 0.40, c - h * 1.2))
    p.drawLine(QPointF(c + w * 0.40, c - h * 0.4), QPointF(c + w * 0.40, c - h * 1.2))


def _tree(p, s):
    """树形（注册表）：一横带三竖。"""
    c = s / 2.0
    p.drawLine(QPointF(c - 0.24 * s, c - 0.28 * s), QPointF(c - 0.24 * s, c + 0.28 * s))
    for dy in (-0.22, 0.0, 0.22):
        p.drawLine(QPointF(c - 0.24 * s, c + dy * s), QPointF(c + 0.20 * s, c + dy * s))


def _sliders(p, s):
    """滑块（设置）：三条横线 + 三个错位圆点。比齿轮更适合「设置」——齿轮已被当齿轮用。"""
    c = s / 2.0
    for dy, dx in ((-0.22, -0.10), (0.0, 0.12), (0.22, -0.05)):
        y = c + dy * s
        p.drawLine(QPointF(c - 0.28 * s, y), QPointF(c + 0.28 * s, y))
        p.drawEllipse(QRectF(c + dx * s - 1.8, y - 1.8, 3.6, 3.6))


def _menu(p, s):
    """三横线（汉堡菜单）：侧栏折叠/展开按钮。"""
    c = s / 2.0
    for dy in (-0.24, 0.0, 0.24):
        p.drawLine(QPointF(c - 0.30 * s, c + dy * s),
                   QPointF(c + 0.30 * s, c + dy * s))


def _radar(p, s):
    """雷达圈（诊断）：两圈 + 一根扫描线。"""
    c = s / 2.0
    r = s * 0.32
    p.drawEllipse(QRectF(c - r, c - r, r * 2, r * 2))
    p.drawEllipse(QRectF(c - r * 0.52, c - r * 0.52, r * 1.04, r * 1.04))
    p.drawLine(QPointF(c, c), QPointF(c + r * 0.92, c - r * 0.34))


_DRAW = {
    "goal": _gear, "gear": _gear, "system": _gear,
    "personal": _brush, "privacy": _shield, "policies": _shield,
    "security": _lock, "lock": _lock, "unlock": _lock,
    "network": _globe, "edge": _browser, "cortana": _zoom, "search": _zoom,
    "update": _refresh, "gaming": _gamepad, "apps": _box, "software": _box,
    "explorer": _folder, "cleanup": _trash, "input": _keyboard,
    "performance": _bolt, "power": _power, "gpu": _monitor,
    "appperm": _key, "regtool": _registry, "systool": _blocks,
    "bsod": _burst, "evtlog": _clipboard, "clipboard": _clipboard, "probe": _zoom,
    "startup": _arrow_up, "memory": _memory, "tools": _chip,
    "ports": _plug, "hub": _radar, "overview": _monitor,
    "settings": _sliders, "sliders": _sliders, "menu": _menu,
}


def paint_into(painter, key, color, size):
    """在给定 painter 上画指定图标（供预览脚本 / 自绘控件复用）。"""
    painter.setPen(_pen(color))
    painter.setBrush(Qt.NoBrush)
    fn = _DRAW.get(key) or _gear
    painter.save()
    painter.translate(0, 0)
    fn(painter, size)
    painter.restore()


def screen_dpr():
    """当前屏幕设备像素比（多屏以主屏为准）；拿不到时 2.0。

    ⚠️ 高 DPI 下图标必须按**真实设备像素**生成：写死 2.0 时在 150% 屏
       （dpr=1.5）会被 Qt 从 32px 重采样到 24px → 发虚 / 锯齿。"""
    try:
        from PySide6.QtGui import QGuiApplication
        s = QGuiApplication.primaryScreen()
        d = float(s.devicePixelRatio()) if s is not None else 0.0
        return d if d > 0.5 else 2.0
    except Exception:
        return 2.0


def icon(key, color, size=18, dpr=None):
    """生成 QIcon：size 是逻辑像素，内部按**真实 DPR**放大保证高 DPI 清晰。"""
    real = screen_dpr()
    dpr = float(real if real > 0.5 else (dpr or 2.0))
    px = max(1, int(round(size * dpr)))
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    # ⚠️ 设了 devicePixelRatio 之后，QPainter 的坐标系已经是**逻辑像素**
    #    （size×size），这里必须按逻辑尺寸缩放；按物理像素 px 再乘一次会
    #    变成 2 倍缩放 → 只画出左上 1/4（踩过）。
    p.scale(size / _GRID, size / _GRID)
    paint_into(p, key, color, _GRID)
    p.end()
    return QIcon(pm)


def pixmap(key, color, size=18, dpr=None):
    """直接给 QPixmap（QLabel.setPixmap 用）。"""
    return icon(key, color, size, dpr).pixmap(int(size), int(size))


__all__ = ["icon", "pixmap", "paint_into", "screen_dpr", "_DRAW"]
