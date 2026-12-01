# -*- coding: utf-8 -*-
"""确认「垃圾清理」扫描本身正常（只读，不删任何东西）。

回归里那段是 `w.goto("cleanup")` 之后**立刻** `cl.scan()` + `wait_api(45)` 固定等待，
而 goto 会触发一次延迟 refresh（`refresh()` 会 `_scan_token += 1` 把进行中的扫描作废），
高负载下 45 秒也可能不够 —— 这里改成「留一拍 + 按条件等待」验证产品逻辑。
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import app as A                                                   # noqa: E402
from PySide6.QtCore import Qt                                     # noqa: E402
from PySide6.QtWidgets import QApplication                        # noqa: E402

qapp = QApplication.instance() or QApplication([])
A.settings_save = lambda *a, **k: None
w = A.MainWindow(settings={"close_action": "ask", "check_update": False,
                           "accent": "#2B8CFF"},
                 admin_mode=True, dark=False, sysinfo=A.probe_system_info(qapp))
w.setAttribute(Qt.WA_DontShowOnScreen, True)
w.resize(1180, 780)
w.show()


def pump(sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        qapp.processEvents()
        time.sleep(0.03)


def wait_until(pred, sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        qapp.processEvents()
        if pred():
            return round(time.time() - t0, 1)
        time.sleep(0.05)
    return None


try:
    w.goto("cleanup")
    pump(1.5)                      # 让 goto 触发的延迟 refresh 先落地（否则会作废扫描）
    cl = w.pages.get("cleanup")
    print("页面:", cl is not None)
    t0 = time.time()
    cl.scan()
    secs = wait_until(lambda: cl.table.rowCount() > 0, 150)
    print("扫描到数据用时: %s 秒（None=150 秒内没出来）" % secs)
    print("表格行数:", cl.table.rowCount())
    print("可清理:", cl.lb_total.text() if hasattr(cl, "lb_total") else "?")
    rows = [cl.table.item(r, 0).text() for r in range(min(4, cl.table.rowCount()))]
    print("前几项:", rows)
    # 全选按钮
    print("全选按钮:", cl.btn_all.text())
finally:
    try:
        w.hide()
        w.deleteLater()
    except Exception:
        pass
sys.stdout.flush()
os._exit(0)
