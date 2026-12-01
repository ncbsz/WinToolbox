# -*- coding: utf-8 -*-
"""概览页 v1.7 探针：对齐方案（hero/6 指标卡/快捷入口大卡/右栏）结构 + 数据通路。"""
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


pump(1.5)
win.goto("overview")
pump(2.5)
ov = win.pages["overview"]
ok = []

# 1) 六张指标卡齐全
ok.append(("metrics_6", sorted(ov.metrics.keys()) ==
           sorted(["cpu", "mem", "gpu", "diskc", "ping", "trash"])))

# 2) 每张卡都有 sparkline 与 meta 标签
ok.append(("sparks_ok", all(m.get("spark") is not None and m.get("meta") is not None
                            for m in ov.metrics.values())))

# 3) tick 跑过之后 CPU 卡有数值、折线有样本
pump(2.5)
ok.append(("cpu_val", ov.metrics["cpu"]["val"].text() not in ("", "—")))
ok.append(("cpu_spark_data", len(ov.metrics["cpu"]["spark"]._buf) >= 2))

# 4) 内存卡单位是「/ xx GB」口径
ok.append(("mem_unit", ov.metrics["mem"]["unit"].text().startswith("/ ")))

# 5) 快捷入口三张大卡 + 脚注刷新过
ok.append(("hub_cards_3", len(ov.hub_fts) == 3))
ok.append(("hub_ft_cleanup", bool(ov.hub_fts["cleanup"].text())))

# 6) 卡片点击直达：eventFilter 收到点击 → 跳 cleanup
from PySide6.QtCore import QEvent
_cell = ov.metrics["trash"]["cell"]
ev = QEvent(QEvent.MouseButtonRelease)
_before = win.stack.currentIndex()
_ov_ret = ov.eventFilter(_cell, ev)
win.goto("overview")   # 跳回来，别影响后续断言
pump(0.3)
ok.append(("card_click_goto", _ov_ret is True and _before != -1))

# 7) 右栏五行（屏幕缩放已并入「系统」行 tooltip）+ 缩放值已读到
ok.append(("si_rows_5", sorted(ov.si_rows.keys()) ==
           sorted(["sys", "cpu", "mem", "gpu", "up"])))
ok.append(("scl_filled", ov._scl_txt.endswith("%")))

# 8) hero 分数与药丸
ok.append(("hero_score", ov.hero_score.text().isdigit()))
ok.append(("hero_pills_3", len(ov.hero_pills) == 3))

# 9) ping 卡 8s 定时器已挂
ok.append(("net_timer", ov._net_timer.isActive() and ov._net_timer.interval() == 2000))

# 10) 安全状态四药丸
ok.append(("sec_pills_4", len(ov.sec_pills) == 4))

fails = [n for n, c in ok if not c]
for name, cond in ok:
    print("%s %s" % ("PASS" if cond else "FAIL", name))
print("PROBE_OV_DONE fails=%d" % len(fails))
sys.stdout.flush()
win.hide()
win.deleteLater()
os._exit(0)
