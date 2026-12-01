# -*- coding: utf-8 -*-
"""多分辨率适配探针（QA）：8 个分辨率 × 21 页。

只检测三件事，不碰任何数据写入：
  a) `MainWindow.goto(key)` 是否抛异常（崩溃）
  b) 页面滚动区 viewport 宽度 vs 内容的**水平**溢出
  c) 页面关键控件是否可见（用 isHidden() 判定）

运行环境：QT_QPA_PLATFORM=offscreen（沙箱无真显示器），窗口用
WA_DontShowOnScreen 遮掉，避免弹窗。为了只测布局、不起真实 PowerShell/网络
线程、不弹模态框，这里把 Tasks.run / confirm / warn / info / settings_save
全部打桩成 no-op —— 因此「数据到达后的长文本溢出」不在本探针覆盖范围内。

用法：
  "C:\\Users\\29566\\.workbuddy\\binaries\\python\\envs\\wintoolbox\\Scripts\\python.exe" tests\\probe_resolutions.py
"""
import io
import json
import os
import sys
import time
import traceback

# 必须在导入任何 Qt 之前设 offscreen
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("WTB_NO_BROWSER", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from PySide6.QtCore import Qt, QPoint                                      # noqa: E402
from PySide6.QtWidgets import (                                            # noqa: E402
    QApplication, QWidget, QLabel, QPushButton, QFrame, QScrollArea,
    QAbstractScrollArea, QTableWidget, QListWidget, QTreeWidget, QComboBox,
    QLineEdit, QCheckBox, QSpinBox, QSlider,
)

try:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
except Exception:
    pass

qapp = QApplication.instance() or QApplication([])

import app as A                                                            # noqa: E402
import ui_base                                                             # noqa: E402

# ---------------------------------------------------------------- 打桩
def _noop(*_a, **_k):
    return None


def _false(*_a, **_k):
    return False


# app.py 内部以裸名调用这些（from ui_base import ...）
A.settings_save = _noop
A.confirm = _false
A.confirm_ex = _false
A.warn = _noop
A.info = _noop
A.safety_confirm = _false

# ui_base 源处也打桩（以防有 `ui_base.xxx()` 直调）
ui_base.settings_save = _noop
ui_base.confirm = _false
ui_base.confirm_ex = _false
ui_base.warn = _noop
ui_base.info = _noop
ui_base.safety_confirm = _false

# 各页面模块是 `from ui_base import confirm/warn/info/...`，绑的是旧引用，逐个打桩
import pages.small as _psm                                                    # noqa: E402
import pages.medium as _pmed                                                  # noqa: E402
import pages.large as _plg                                                    # noqa: E402
import pages.netinfo as _pni                                                  # noqa: E402
import pages.unlock as _pun                                                   # noqa: E402
import pages.dialogs as _pdl                                                  # noqa: E402

for _m in (_psm, _pmed, _plg, _pni, _pun, _pdl):
    for _n in ("confirm", "confirm_ex", "warn", "info", "safety_confirm",
               "settings_save"):
        if hasattr(_m, _n):
            setattr(_m, _n, _false if "confirm" in _n else _noop)

# 停掉真实后台任务（只测布局，不起 PowerShell/网络线程），并关掉托盘/更新检查
ui_base.Tasks.run = lambda *_a, **_k: None
A.Tasks.run = ui_base.Tasks.run
A.MainWindow._init_tray = _noop
A.MainWindow._startup_update_check = _noop
# 关键：关掉 showEvent 里的屏幕夹取。offscreen 屏默认只有 800x800，
# 不关的话 ≥1024 宽度的窗口会在首帧被 `_clamp_to_screen` 夹回 760x736，
# 导致 1024/1280/.../2560 全部测成同一个 760 宽（探针第一轮就是这么被坑的）。
A.MainWindow._clamp_to_screen = _noop
# 关掉所有淡入/淡出动画：纯视觉，与本探针（布局/溢出/可见性）无关，
# 且能避免 deleteLater 时 QPropertyAnimation 还挂在 QGraphicsOpacityEffect 上
# 造成 teardown 段段崩溃（segfault）。
A.MainWindow._fade_page = _noop
import ui_kit as _uk                                                       # noqa: E402
_uk.fade_in = _noop
A.fade_in = _noop
_plg.fade_in = _noop      # pages.large（概览页 first_show 用）
_pmed.fade_in = _noop     # pages.medium


# ---------------------------------------------------------------- 工具
def pump(secs):
    end = time.time() + secs
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.01)


_SCROLLABLE = (QAbstractScrollArea,)


def scroll_overflow(sa):
    """滚动区水平溢出：返回 (px, 信号说明)。sa 可能为 None。"""
    if sa is None:
        return 0, ""
    try:
        hb = sa.horizontalScrollBar()
        hmax = hb.maximum()
        vw = sa.viewport().width()
        wgt = sa.widget()
        msh = wgt.minimumSizeHint().width() if wgt is not None else 0
        parts = []
        if hmax > 0:
            parts.append("hbar_max=%d" % int(hmax))
        if vw > 0 and msh > vw:
            parts.append("minSizeHint=%d>vw=%d" % (int(msh), int(vw)))
        ov = max(int(hmax), int(msh - vw) if vw > 0 else 0)
        return max(0, ov), "; ".join(parts)
    except (RuntimeError, AttributeError):
        return 0, ""


def walk_overflow(page, sa):
    """遍历非滚动型可见子控件，测映射到 viewport 后的右边缘最大溢出（兜底信号）。

    表格/列表/内层滚动区内部允许自身横向滚动（预期行为），不钻进去。
    """
    if page is None or sa is None:
        return 0, []
    viewport = sa.viewport()
    vw = viewport.width()
    if vw <= 0:
        return 0, []
    max_over = 0
    offenders = []

    def visit(w):
        nonlocal max_over
        if not isinstance(w, QWidget):
            return
        if w.isHidden():
            return
        if w is not viewport:
            try:
                r = w.mapTo(viewport, QPoint(w.width(), 0)).x()
            except (RuntimeError, AttributeError):
                r = 0
            over = int(r - vw)
            if over > 2:
                if over > max_over:
                    max_over = over
                offenders.append((type(w).__name__, w.objectName() or "", over))
        if isinstance(w, _SCROLLABLE):
            return  # 不钻进滚动区内部
        for c in w.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            visit(c)

    visit(page)
    return max_over, offenders[:8]


def content_count(page):
    """可见内容控件数量（用于「页面是否空白/不可用」判定）。"""
    if page is None:
        return 0
    n = 0
    for c in page.findChildren(QWidget):
        if c.isHidden():
            continue
        if isinstance(c, (QLabel, QPushButton, QFrame, QTableWidget, QListWidget,
                          QTreeWidget, QComboBox, QLineEdit, QCheckBox,
                          QSpinBox, QSlider, QScrollArea)):
            n += 1
    return n


# ---------------------------------------------------------------- 主流程
RESOLUTIONS = [(800, 600), (1024, 768), (1280, 720), (1366, 768),
               (1440, 900), (1600, 900), (1920, 1080), (2560, 1440)]

NAV = A.MainWindow.NAV


def test_page(w, key, name):
    """切到一页并返回 (status, overflow_px, detail)。"""
    sa = w.scrolls.get(key)
    w.goto(key)
    pump(0.12)  # 覆盖 first_show / fit_labels / 60ms 响应式重排定时器

    page = w.pages.get(key)
    if page is None:
        return "FAIL", -1, "页面未创建（goto 后 pages[%s] 为 None）" % key

    # a) 已在 goto 外层捕获异常；这里补一个空值页判定
    if page.isHidden():
        return "FAIL", -1, "页面 widget 被隐藏（isHidden=True）"

    # b) 水平溢出：外层滚动区 + 内层 page_scroll（若存在）+ 兜底遍历
    ov_outer, sig_outer = scroll_overflow(sa)
    ov_inner, sig_inner = scroll_overflow(
        getattr(page, "page_scroll", None))
    ov_walk, offenders = walk_overflow(page, sa)
    ov = max(ov_outer, ov_inner, ov_walk)
    sigs = []
    if sig_outer:
        sigs.append("outer:%s" % sig_outer)
    if sig_inner:
        sigs.append("inner:%s" % sig_inner)
    if ov_walk > 2:
        sigs.append("walk:%dpx@%s" % (
            ov_walk, ",".join("%s#%s" % (t, n or "-") for t, n, _ in offenders[:4])))
    detail = "; ".join(sigs)

    # c) 关键控件可见
    nvis = content_count(page)
    if nvis < 3:
        return "FAIL", ov, "内容控件过少（%d），页面疑似空白/不可用" % nvis

    if ov > 2:
        return "WARN", ov, detail or "水平溢出 %dpx" % ov
    return "PASS", ov, ""


results = []
crash_at_window = []
print("=" * 72)
_scr = qapp.primaryScreen()
print("多分辨率适配探针  offscreen  screen=%s  avail=%s  dpr=%s"
      % (_scr.geometry(), _scr.availableGeometry(), _scr.devicePixelRatio()))
print("=" * 72)

si = A.probe_system_info(qapp)
t0 = time.time()

for (wid, hei) in RESOLUTIONS:
    w = None
    tag = "%dx%d" % (wid, hei)
    try:
        w = A.MainWindow(settings={}, admin_mode=False, dark=True, sysinfo=si)
        w.setAttribute(Qt.WA_DontShowOnScreen, True)
        w.show()
        w.resize(wid, hei)          # 必须在 show 之后 resize
        pump(0.3)                   # 让初始 goto(overview) 与两轮 refit 跑完
        print("[%s] actual window=%dx%d nav=%s"
              % (tag, w.width(), w.height(),
                 "compact" if getattr(w, "_nav_compact", None) else "wide"))
        for key, name, _cls in NAV:
            rec = {"res": tag, "key": key, "name": name}
            try:
                status, ov, detail = test_page(w, key, name)
                rec.update(status=status, overflow=int(ov), detail=detail)
            except Exception as e:
                rec.update(status="FAIL", overflow=-1,
                           detail="goto 异常 %s: %s" % (type(e).__name__, e))
                traceback.print_exc()
            results.append(rec)
            mark = {"PASS": "PASS", "WARN": "WARN", "FAIL": "FAIL"}[rec["status"]]
            print("[%s] %-10s %-16s %s  ov=%s  %s"
                  % (tag, rec["key"], rec["name"], mark,
                     rec["overflow"], rec["detail"]))
    except Exception as e:
        crash_at_window.append((tag, "%s: %s" % (type(e).__name__, e)))
        traceback.print_exc()
        print("[%s] 窗口构造失败：%s" % (tag, e))
        results.append({"res": tag, "key": "*window*", "name": "窗口构造",
                        "status": "FAIL", "overflow": -1, "detail": str(e)})
    finally:
        if w is not None:
            try:
                w.hide()
                w.deleteLater()
            except Exception:
                pass
        pump(0.05)

# ---------------------------------------------------------------- 汇总
from collections import Counter, defaultdict                                          # noqa: E402

cnt = Counter(r["status"] for r in results)
fails = [r for r in results if r["status"] == "FAIL"]
warns = [r for r in results if r["status"] == "WARN"]
by_res = defaultdict(lambda: Counter())
for r in results:
    by_res[r["res"]][r["status"]] += 1

print()
print("=" * 72)
print("汇总：PASS=%d  WARN=%d  FAIL=%d  总条目=%d  耗时=%.1fs"
      % (cnt.get("PASS", 0), cnt.get("WARN", 0), cnt.get("FAIL", 0),
         len(results), time.time() - t0))
print("各分辨率（PASS/WARN/FAIL）：")
for (wid, hei) in RESOLUTIONS:
    tag = "%dx%d" % (wid, hei)
    c = by_res[tag]
    print("  %-10s PASS=%-3d WARN=%-3d FAIL=%-3d"
          % (tag, c.get("PASS", 0), c.get("WARN", 0), c.get("FAIL", 0)))
print("-" * 72)
print("FAIL 明细：")
for r in fails:
    print("  [%s] %s (%s) -> %s" % (r["res"], r["key"], r["name"], r["detail"]))
print("WARN 明细：")
for r in warns:
    print("  [%s] %s (%s) -> ov=%dpx  %s" % (r["res"], r["key"], r["name"],
                                             r["overflow"], r["detail"]))
print("窗口级崩溃：%s" % (crash_at_window or "无"))
print("=" * 72)
sys.stdout.flush()

# 落盘 JSON，方便 team-lead 复核
out_json = os.path.join(HERE, "probe_resolutions_result.json")
try:
    with io.open(out_json, "w", encoding="utf-8") as f:
        json.dump({"resolutions": [dict(w=w_, h=h_) for (w_, h_) in RESOLUTIONS],
                   "counts": dict(cnt), "fails": fails, "warns": warns,
                   "crash_at_window": crash_at_window,
                   "results": results},
                  f, ensure_ascii=False, indent=2)
    print("结果已写入 %s" % out_json)
except Exception as e:
    print("写 JSON 失败：%r" % e)

sys.stdout.flush()
os._exit(0)
