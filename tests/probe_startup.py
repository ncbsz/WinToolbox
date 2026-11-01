# -*- coding: utf-8 -*-
"""精确测启动各阶段耗时（真实渲染，不固定 pump 时长）。

上一轮的"首屏 1.81s"里含 1.0s 固定 pump，是测量伪影 —— 这里按事件循环
跑空（processEvents 返回 False）来判定"绘制已排空"，而不是死等。
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "windows")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import app as A                                                    # noqa: E402
from PySide6.QtCore import Qt                                      # noqa: E402
from PySide6.QtWidgets import QApplication                         # noqa: E402

qapp = QApplication.instance() or QApplication([])

# ---- 给关键阶段打桩计时 ----
SPANS = {}
for name in ("_apply_qss", "_refit_fonts", "_apply_theme_mode"):
    orig = getattr(A.MainWindow, name, None)
    if orig is None:
        continue
    def _mk(orig, name):
        def wrapper(self, *a, **k):
            t = time.perf_counter()
            try:
                return orig(self, *a, **k)
            finally:
                SPANS[name] = SPANS.get(name, 0.0) + (time.perf_counter() - t)
        return wrapper
    setattr(A.MainWindow, name, _mk(orig, name))

A.settings_save = lambda *a, **k: None

t0 = time.perf_counter()
info = A.probe_system_info(qapp)
t1 = time.perf_counter()

w = A.MainWindow(settings={"close_action": "ask", "check_update": False,
                           "accent": "#2B8CFF"},
                 admin_mode=True, dark=False, sysinfo=info)
t2 = time.perf_counter()

w.setAttribute(Qt.WA_DontShowOnScreen, True)
w.show()
t3 = time.perf_counter()

# 跑到"事件队列排空"为止（不是固定时长）
drained = 0
t4 = time.perf_counter()
while time.perf_counter() - t4 < 3.0:
    if not qapp.processEvents():
        drained += 1
        if drained >= 5:        # 连续 5 次都空 → 认为首帧已画完
            break
    else:
        drained = 0
    time.sleep(0.01)
t5 = time.perf_counter()

print("probe_system_info : %6.3fs" % (t1 - t0))
print("MainWindow 构造    : %6.3fs" % (t2 - t1))
print("show() 同步部分    : %6.3fs" % (t3 - t2))
print("首帧绘制(排空)     : %6.3fs" % (t5 - t3))
print("-" * 40)
print("合计到首帧完成     : %6.3fs" % (t5 - t0))
print()
print("各阶段累计（含构造期+showEvent）：")
for k, v in sorted(SPANS.items(), key=lambda x: -x[1]):
    print("  %-18s %6.3fs" % (k, v))

sys.stdout.flush()
w.hide()
w.deleteLater()
os._exit(0)
