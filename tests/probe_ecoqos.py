# -*- coding: utf-8 -*-
"""「关闭效率模式」功能验证（两层）。

① ecoqos.py 模块层：自起子进程 → 打开 EcoQoS → 读回 True → ecoqos_disable() → 读回 False
   （只动自己起的进程，不碰你正在用的浏览器/steam）
② 系统优化页 UI 层：调 page.eco_scan()，等异步结果回来，比对「表格行数」与
   「模块扫描 total」，并检查药丸/按钮的显隐是否与数据一致。

用法：<venv>/python.exe tests/probe_ecoqos.py
"""
import os
import subprocess
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import ecoqos                                                    # noqa: E402

BAD = []


def chk(cond, label):
    print(("  OK   " if cond else "  FAIL ") + label)
    if not cond:
        BAD.append(label)


# ---------------------------------------------------------------- ① 模块层
print("[1] ecoqos.py —— 对自起子进程 开/关 效率模式")
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"])
pid = child.pid
try:
    time.sleep(0.8)
    st0 = ecoqos.ecoqos_state(pid)
    chk(st0 is not None, "能读到子进程状态（%s）" % (st0,))
    chk(st0 is not None and not ecoqos.is_eco(*st0), "初始未开效率模式")

    # 用模块内部的 Win32 句柄手动"开"（ecoqos.py 只对外提供"关"）
    h = ecoqos._k32.OpenProcess(ecoqos._PROCESS_SET_INFORMATION |
                                ecoqos._PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    chk(bool(h), "OpenProcess 成功")
    try:
        s = ecoqos._PTS()
        s.Version = ecoqos._PT_CURRENT_VERSION
        s.ControlMask = ecoqos._PT_EXECUTION_SPEED
        s.StateMask = ecoqos._PT_EXECUTION_SPEED
        ok = ecoqos._k32.SetProcessInformation(h, ecoqos._PROCESS_POWER_THROTTLING,
                                               ecoqos.ctypes.byref(s),
                                               ecoqos.ctypes.sizeof(s))
    finally:
        ecoqos._k32.CloseHandle(h)
    st1 = ecoqos.ecoqos_state(pid)
    chk(bool(ok) and st1 is not None and ecoqos.is_eco(*st1),
        "已打开效率模式（%s → is_eco=%s）" % (st1, ecoqos.is_eco(*st1) if st1 else "?"))

    ok2, err2 = ecoqos.ecoqos_disable(pid)
    st2 = ecoqos.ecoqos_state(pid)
    chk(ok2 and st2 is not None and not ecoqos.is_eco(*st2),
        "ecoqos_disable() 已解除（%s，err=%r）" % (st2, err2))
finally:
    try:
        child.kill()
    except Exception:
        pass

# 全局开关只读检查（不写，避免动真实系统）
print()
print("[2] 全局电源节流（只读）")
g = ecoqos.throttling_off_state()
chk(g in (True, False, None), "throttling_off_state() 返回三态之一：%r" % (g,))

# ---------------------------------------------------------------- ② UI 层
print()
print("[3] 系统优化页 —— 走真实 eco_scan() 路径")
import app as A                                                   # noqa: E402
from PySide6.QtCore import Qt                                     # noqa: E402
from PySide6.QtWidgets import QApplication                        # noqa: E402

qapp = QApplication.instance() or QApplication([])
A.settings_save = lambda *a, **k: None            # 绝不写 settings.json
w = A.MainWindow(settings={"close_action": "ask", "check_update": False,
                           "accent": "#2B8CFF"},
                 admin_mode=True, dark=False,
                 sysinfo=A.probe_system_info(qapp))
w.setAttribute(Qt.WA_DontShowOnScreen, True)
w.show()


def pump_until(pred, sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        qapp.processEvents()
        if pred():
            return True
        time.sleep(0.05)
    return False


try:
    w.goto("optimize")
    pump_until(lambda: False, 2.0)                 # 等页面构建/刷新
    page = w.pages.get("optimize")
    chk(page is not None, "找到系统优化页")
    chk(hasattr(page, "eco_table") and hasattr(page, "eco_scan"), "页面有 eco_table / eco_scan")
    chk(page.eco_table.isHidden(), "未扫描时表格是收起的（不占位）")
    chk(page.btn_eco_kill.isHidden(), "未扫描时「解除」按钮隐藏")

    page.eco_scan()
    got = pump_until(lambda: not page.eco_table.isHidden()
                     or "没有进程" in page.eco_pill.text(), 40)
    chk(got, "扫描在 40s 内返回（药丸：%s）" % page.eco_pill.text())

    expect = ecoqos.ecoqos_scan()
    chk(page.eco_table.rowCount() == expect["total"],
        "表格行数 == 模块扫描数（%d / %d）" % (page.eco_table.rowCount(), expect["total"]))
    chk(page.btn_eco_kill.isVisibleTo(page) == bool(expect["total"]),
        "「解除」按钮显隐与结果一致（total=%d）" % expect["total"])
    chk("全局节流" in page.eco_glob.text(),
        "全局节流状态标签已填充（%s）" % page.eco_glob.text())
    chk(page.btn_eco_restore.isVisibleTo(page) == (g is True),
        "「恢复全局节流」只在已关闭时出现（当前 %r）" % (g,))

    # [4] 布局：模拟用户窗口（1130×630），验证整页滚动 + 大类列表不被裁
    print()
    print("[4] 布局 —— 1130×630 下整页滚动、大类列表完整")
    w.resize(1130, 630)
    pump_until(lambda: False, 1.0)
    sb = page.page_scroll.verticalScrollBar()
    chk(sb.maximum() > 0, "内容超出视口 → 整页滚动条可用（max=%d）" % sb.maximum())
    chk(page.cat_holder.height() > 400,
        "大类列表高度随内容撑开（%d px，未被裁成默认 192）" % page.cat_holder.height())
    chk(page.cat_holder.isVisibleTo(page), "大类列表可见")
    chk(not hasattr(page.cat_scroll, "verticalScrollBar"),
        "内层已不是 QScrollArea（不会和整页抢滚轮）")
finally:
    try:
        w.hide()
        w.deleteLater()
    except Exception:
        pass

print()
print("结果：%s" % ("全过" if not BAD else "失败 %d 项 -> %s" % (len(BAD), BAD)))
sys.stdout.flush()
os._exit(1 if BAD else 0)
