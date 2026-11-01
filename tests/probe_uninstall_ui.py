# -*- coding: utf-8 -*-
"""验证「卸载 → 进度条 → 完成后询问是否扫残留」整条 UI 链路。

**不真卸载任何东西**：构造一个假条目，卸载命令是 `cmd /c timeout 3`
（只会起一个睡 3 秒的子进程），并把所有确认/提示对话框打桩。
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import app as A                                                   # noqa: E402
import server as S                                                # noqa: E402
from PySide6.QtCore import Qt                                     # noqa: E402
from PySide6.QtWidgets import QApplication                        # noqa: E402

BAD = []
CALLS = []


def chk(cond, label):
    print(("  OK   " if cond else "  FAIL ") + label)
    if not cond:
        BAD.append(label)


qapp = QApplication.instance() or QApplication([])
A.settings_save = lambda *a, **k: None

# ---- 打桩：绝不动真系统 ----
A.confirm = lambda *a, **k: (CALLS.append(
    "confirm:%s | %s" % (a[1] if len(a) > 1 else "", a[2] if len(a) > 2 else "")), True)[1]
A.info = lambda *a, **k: CALLS.append("info:%s" % (a[1] if len(a) > 1 else ""))
A.warn = lambda *a, **k: CALLS.append("warn:%s" % (a[1] if len(a) > 1 else ""))
S.snapshot_before = lambda *a, **k: {"install_dirs": 0, "install_files": 0}

w = A.MainWindow(settings={"close_action": "ask", "check_update": False,
                           "accent": "#2B8CFF"},
                 admin_mode=True, dark=False, sysinfo=A.probe_system_info(qapp))
w.setAttribute(Qt.WA_DontShowOnScreen, True)
w.resize(1180, 780)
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
    w.goto("software")
    pump_until(lambda: False, 2.5)
    page = w.pages.get("software")
    chk(page is not None, "拿到「软件管理」页")

    # 残留扫描也打桩（否则会真扫盘）
    scanned = []
    page._scan_residual = lambda it: scanned.append(it.get("name"))

    # ---- 打桩 uninstall_software：不真起卸载进程 ----
    # 真实「等卸载器退出」的逻辑由 server 自己保证（真机已在用）；这里只验证
    # **UI 链路**：on_wait 的秒数 → 状态栏、进度条显隐、完成后确认、进入扫描。
    WAITED = []

    def _fake_uninstall(*a, **k):
        cb = k.get("on_wait")
        if cb:
            for i in (1, 2):
                WAITED.append(i)
                cb(i, True)            # 模拟 server 定期回调「已等待 N 秒」
                time.sleep(0.7)
        return {"ok": True, "mode": "completed", "secs": 3, "msg": ""}

    S.uninstall_software = _fake_uninstall

    fake = {"name": "测试程序（未真卸载）", "key": "HKCU\\Software\\WTBProbe\\Fake",
            "publisher": "", "location": "",
            "uninstall": r'"C:\Windows\Notepad.exe" /fake-uninstall-probe',
            "quiet": "", "hotfix": False}

    print()
    print("[1] 触发卸载（cmd /c timeout 3，约 3 秒）")
    page._do_uninstall(fake)
    got_pb = pump_until(lambda: not w.pb_busy.isHidden(), 5)
    chk(got_pb, "卸载开始后顶部进度条可见")
    chk("等待卸载程序关闭" in w.spinner.text() or "卸载" in w.spinner.text(),
        "状态栏有文字（%r）" % w.spinner.text())
    # on_wait 的秒数要真刷到状态栏（这是最早那个"看着像卡死"的核心）
    got_sec = pump_until(lambda: "已 " in w.spinner.text(), 8)
    chk(got_sec, "on_wait 的「已 N 秒」刷到了状态栏（%r）" % w.spinner.text())
    chk(bool(WAITED), "server 侧 on_wait 回调被调用过（%d 次）" % len(WAITED))

    # 等第二次确认（卸载结果确认）
    def _n_confirm():
        return len([c for c in CALLS if c.startswith("confirm")])

    got_cf = pump_until(lambda: _n_confirm() >= 2, 40)
    chk(got_cf, "卸载流程结束后弹出了结果确认（confirm 次数 %d）" % _n_confirm())
    chk(any("扫描残留" in c for c in CALLS), "确认里提到了「扫描残留」")
    pump_until(lambda: False, 0.8)
    chk(w.pb_busy.isHidden(), "完成后进度条自动隐藏")
    chk(bool(scanned), "确认后进入残留扫描（%s）" % scanned)

    print()
    print("调用记录：")
    for c in CALLS:
        print("   ·", c)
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
