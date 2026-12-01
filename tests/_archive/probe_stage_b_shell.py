# -*- coding: utf-8 -*-
"""阶段 B 探针：域色属性 + 面包屑 + 底部状态条 是否真的生效。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.argv.append("--wtb-elevated")

from PySide6.QtWidgets import QApplication

app = QApplication(sys.argv)

import app as A

A.settings_save = lambda *a, **k: None
A.confirm = lambda *a, **k: False
A.confirm_ex = lambda *a, **k: False

win = A.MainWindow(dark=True, admin_mode=True)
win.show()
win.setAttribute(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.WA_DontShowOnScreen, True)


def pump(secs):
    end = __import__("time").time() + secs
    while __import__("time").time() < end:
        app.processEvents()
        __import__("time").sleep(0.01)


pump(1.0)
win.goto("power")
pump(0.5)
ok = []

# 1) 侧栏按钮带 domain 属性（电源页 = WARN）
_i = [j for j, (k, _, _) in enumerate(A.MainWindow.NAV) if k == "power"][0]
_b = win.group.button(_i)
ok.append(("nav_domain_warn", _b is not None
           and _b.property("domain") == "WARN"))

# 2) 面包屑 = 「硬件 › 电源管理」
ok.append(("crumb_power", win.crumb_lb.text() == "硬件 › 电源管理"))

# 3) 隐藏页面包屑（注册表清理 = 工具组）
win.goto("regtool")
pump(0.3)
ok.append(("crumb_regtool", win.crumb_lb.text() == "工具 › 注册表清理"))

# 4) 底部状态条存在且有常驻提示
ok.append(("foot_bar", win.foot_lb is not None and bool(win.foot_lb.text())))

# 5) 刷新后显示时间
win.on_refresh()
pump(0.3)
ok.append(("foot_refresh", "上次刷新" in win.foot_lb.text()))

for name, cond in ok:
    print("%s %s" % ("PASS" if cond else "FAIL", name))
print("PROBE_B_DONE")
sys.stdout.flush()
win.hide()
win.deleteLater()
os._exit(0)
