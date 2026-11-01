# -*- coding: utf-8 -*-
"""Profile 启动/首屏，找出 1.81s 花在哪（只读，不改任何东西）。"""
import cProfile
import io
import os
import pstats
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from PySide6.QtCore import Qt                                     # noqa: E402
from PySide6.QtWidgets import QApplication                        # noqa: E402

import app as A                                                   # noqa: E402

qapp = QApplication.instance() or QApplication([])
A.settings_save = lambda *a, **k: None

pr = cProfile.Profile()
t0 = time.perf_counter()
pr.enable()
w = A.MainWindow(settings={"close_action": "ask", "check_update": False,
                           "accent": "#2B8CFF"},
                 admin_mode=True, dark=False, sysinfo=A.probe_system_info(qapp))
t1 = time.perf_counter()
w.setAttribute(Qt.WA_DontShowOnScreen, True)
w.show()
for _ in range(50):
    qapp.processEvents()
    time.sleep(0.02)
t2 = time.perf_counter()
pr.disable()

print("构造 %.2fs | show+首屏 %.2fs" % (t1 - t0, t2 - t1))
print()
s = io.StringIO()
pstats.Stats(pr, stream=s).sort_stats("cumulative").print_stats(28)
print(s.getvalue())
sys.stdout.flush()
try:
    w.hide()
    w.deleteLater()
except Exception:
    pass
os._exit(0)
