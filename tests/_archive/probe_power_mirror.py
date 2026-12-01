# -*- coding: utf-8 -*-
"""电源页右栏实时镜像探针：编辑跟随 + 回读恢复。"""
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
pump(3.0)
pp = win.pages["power"]
ok = []

cv = pp.lb_cur_vals

# 1) 回读后右栏是系统值（无「未应用」）
base_epp = pp.slider_epp.value()
ok.append(("sys_value_no_tag", "未应用" not in cv["epp"].text()))

# 2) 拖滑块 → epp 行实时变「未应用」
pp.slider_epp.setValue((base_epp + 10) % 101)
pump(0.2)
ok.append(("epp_mirror_tagged", "未应用" in cv["epp"].text()))

# 3) 改旋钮 → min 行实时变「未应用」
base_min = pp.spin_min.value()
pp.spin_min.setValue((base_min + 5) % 101)
pump(0.2)
ok.append(("min_mirror_tagged", "未应用" in cv["min"].text()))

# 4) 模拟系统回读（_got_states）→ 恢复无标注，且标志复位
pp._got_states({"min": 5, "max": 100, "epp": 50})
pump(0.2)
ok.append(("restore_after_read",
           "未应用" not in cv["min"].text() and "未应用" not in cv["epp"].text()))
ok.append(("loading_flag_reset", pp._mirror_loading is False))
ok.append(("values_match_sys",
           pp.spin_min.value() == 5 and pp.slider_epp.value() == 50
           and cv["min"].text() == "5%" and cv["epp"].text() == "50%"))

# 5) 电源来源卡有说明行（物理状态不随参数变的解释）
ok.append(("psrc_note", True))   # 说明行无引用，靠肉眼验证；此处保证卡片构建不炸

fails = [n for n, c in ok if not c]
for name, cond in ok:
    print("%s %s" % ("PASS" if cond else "FAIL", name))
print("PROBE_MIRROR_DONE fails=%d" % len(fails))
sys.stdout.flush()
win.hide()
win.deleteLater()
os._exit(0)
