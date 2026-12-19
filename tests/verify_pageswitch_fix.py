# -*- coding: utf-8 -*-
"""验证：页面切换性能修复后的行为（不崩 / 无残留 pos / 延后懒建生效 / 切页开销）。"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("WTB_NO_BROWSER", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication.instance() or QApplication(sys.argv)

import app as A  # noqa: E402

A.settings_save = lambda *a, **k: None

BAD = []


def chk(cond, label):
    print(("  ok  " if cond else "  FAIL") + " " + label)
    if not cond:
        BAD.append(label)


def pump(sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        qapp.processEvents()
        time.sleep(0.001)


w = A.MainWindow(admin_mode=True, dark=False, sysinfo=None)
pump(0.1)  # 让启动的 goto("overview") 建完

KEYS = [k for k, _, _ in w.NAV]

print("[1] 首切延后懒建：goto 同步返回后页面未建，pump 后已建")
t0 = time.perf_counter()
w.goto("power")
dt_goto = (time.perf_counter() - t0) * 1000
built_sync = "power" in w.pages
pump(0.3)
built_after = "power" in w.pages
chk(not built_sync, "goto('power') 同步返回时页面尚未实例化（已延后）")
chk(built_after, "pump 后页面已实例化")
chk(w.stack.currentIndex() == KEYS.index("power"), "stack 已切到 power")
print("      goto 同步部分耗时: %.2f ms" % dt_goto)

print()
print("[2] 快速连切全页（含首建 + 已建），不崩 / 标题正确 / 无残留 pos")
for key in KEYS:
    w.goto(key)
    qapp.processEvents()
# 跑完所有动画（120ms 微滑）
pump(0.5)
residual = [(k, sa.pos().x(), sa.pos().y())
            for k, sa in w.scrolls.items()
            if sa.pos().x() != 0 or sa.pos().y() != 0]
chk(not residual, "全部 scroll pos 归位 (0,0)：%s" % (residual or "无残留"))
chk(all(k in w.pages for k in KEYS), "全部页面均能实例化")
chk(w.stack.currentIndex() == KEYS.index(KEYS[-1]), "最后停在最后一页")

print()
print("[3] 已建页切页开销（同步部分，应 < 5ms）")
t0 = time.perf_counter()
for _ in range(20):
    w.goto("overview")
    w.goto("power")
dt = (time.perf_counter() - t0) * 1000 / 40
print("      已建页 goto 同步部分: %.2f ms/次" % dt)
chk(dt < 5.0, "已建页切页同步开销 < 5ms")

print()
print("[4] 打断动画后再次切回，无残留偏移（旧实现曾卡在 56px）")
w.goto("overview"); pump(0.1)
w.goto("ports"); qapp.processEvents()      # ports 滑入被打断
w.goto("overview"); qapp.processEvents()   # 打断 ports 动画
w.goto("ports"); qapp.processEvents()      # 再次切回 ports
pump(0.4)
ports_pos = w.scrolls["ports"].pos()
chk(ports_pos.x() == 0 and ports_pos.y() == 0,
    "ports 再切回后 pos 归位 (0,0)：实际 (%d,%d)" % (ports_pos.x(), ports_pos.y()))

print()
print("[5] audit 关键串仍在 _fade_page 里")
import inspect
src = inspect.getsource(A.MainWindow._fade_page)
chk("_fade_pos" in src and "old.stop()" in src and "except RuntimeError" in src,
    "audit 断言串（_fade_pos / old.stop() / except RuntimeError）齐备")

w.hide()
w.deleteLater()
print()
print("结果：%s" % ("全通过" if not BAD else "有失败"))
for b in BAD:
    print("  -", b)
sys.stdout.flush()
from tests._hard_exit import hard_exit as _hard_exit
_hard_exit(0 if not BAD else 1)
