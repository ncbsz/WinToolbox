# -*- coding: utf-8 -*-
"""阶段 A 冒烟：build_qss 双主题可生成 + 主窗口实例化逐页 goto 渲染。

⚠️ 测试不写用户配置：不 close() → hide()+deleteLater()+os._exit(0)；
   开头桩掉 settings_save；confirm/confirm_ex 全打桩（真实 QMessageBox 挂树
   → setStyleSheet 0xC0000005）。沙箱无管理员 → 带 --wtb-elevated 哨兵直起本体。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.argv.append("--wtb-elevated")

import theme as T

ok = []
ok.append(("qss_dark", bool(T.build_qss(dark=True))))
ok.append(("qss_light", bool(T.build_qss(dark=False))))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer

app = QApplication(sys.argv)

import app as A

A.settings_save = lambda *a, **k: None          # 不写用户配置
A.confirm = lambda *a, **k: False               # 模态全打桩
A.confirm_ex = lambda *a, **k: False

win = A.MainWindow(dark=True, admin_mode=True)
win.show()
win.setAttribute(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.WA_DontShowOnScreen, True)


def pump(secs):
    end = __import__("time").time() + secs
    while __import__("time").time() < end:
        app.processEvents()
        __import__("time").sleep(0.01)


pump(1.2)
pages = []
for key, _name, cls in A.MainWindow.NAV:
    try:
        win.goto(key)
        pump(0.25)
        pages.append(key)
    except Exception as e:
        print("PAGE_FAIL %s: %r" % (key, e))

print("PAGES_OK %d/%d" % (len(pages), len(A.MainWindow.NAV)))
ok.append(("pages_render", len(pages) == len(A.MainWindow.NAV)))

# 双主题再换一遍（_apply_qss 防抖路径）
win.set_theme_mode("light")
pump(0.8)
win.set_theme_mode("dark")
pump(0.8)
ok.append(("theme_switch", True))

for name, cond in ok:
    print("%s %s" % ("PASS" if cond else "FAIL", name))
print("SMOKE_DONE")
sys.stdout.flush()
win.hide()
win.deleteLater()
os._exit(0)
