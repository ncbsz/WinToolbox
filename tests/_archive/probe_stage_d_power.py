# -*- coding: utf-8 -*-
"""阶段 D 探针：电源页页签化 + 折叠说明 + 状态条。"""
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
pump(1.5)
ok = []
pw = win.pages.get("power")

# 1) 页签存在且两页可切
ok.append(("tabs_two", pw.tabs.count() == 2
           and pw.tabs.tabText(0) == "计划管理"
           and pw.tabs.tabText(1) == "参数调优"))
pw.tabs.setCurrentIndex(1)
pump(0.3)
ok.append(("tab2_widgets", hasattr(pw, "plan_combo") and hasattr(pw, "cmp_table")))
pw.tabs.setCurrentIndex(0)
pump(0.3)

# 2) 折叠说明：默认收起，点击展开
ok.append(("tip_collapsed", not pw.tip_full.isVisible()))
pw._toggle_tip()
pump(0.2)
ok.append(("tip_expanded", pw.tip_full.isVisible()))
pw._toggle_tip()

# 3) 状态条标签存在（文字在 plans 到达后更新；至少非空）
ok.append(("active_label", bool(pw.lb_active.text())))

# 4) 原有控件/方法全保留（审计的 hasattr 断言口径）
ok.append(("legacy_intact",
           all(hasattr(pw, x) for x in
               ("plan_table", "pow_table", "plan_combo", "_plan_menu",
                "delete_plan", "modify_plan", "delete_selected_plan",
                "lb_hidden_act", "lb_drift"))))

for name, cond in ok:
    print("%s %s" % ("PASS" if cond else "FAIL", name))
print("PROBE_D_DONE")
sys.stdout.flush()
win.hide()
win.deleteLater()
os._exit(0)
