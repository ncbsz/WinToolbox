# -*- coding: utf-8 -*-
"""全功能可用性穷举：遍历所有页面所有按钮，逐个触发，报告哪些能点、哪些报错。

策略（与 regress_all.py 同一套打桩，绝不真改系统）：
- confirm/confirm_ex/safety_confirm 恒返回「取消」→ 写操作在确认前提前 return；
- 所有会改系统的 server 写函数 → 桩（记录调用 + 返回空结果）；
- 所有模态对话框 / 文件对话框 → 桩（立即返回，不阻塞）。

用法：
    "<venv>/python.exe" -u tests/smoke_all_buttons.py > smoke.log 2>&1
输出：每页每个按钮一行 [PASS]/[SKIP]/[FAIL]。
"""
import os
import re
import sys
import time

os.environ["WTB_NO_BROWSER"] = "1"

# 段错误定位：faulthandler 在 SIGSEGV 时把所有线程的 Python 栈写进 _crash_smoke.log
try:
    import faulthandler as _fh
    _fh.enable(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "_crash_smoke.log"), "a"), all_threads=True)
except Exception:
    pass
if not os.environ.get("QT_QPA_PLATFORM"):
    os.environ["QT_QPA_PLATFORM"] = "windows" if os.name == "nt" else "offscreen"
PLATFORM = os.environ["QT_QPA_PLATFORM"]

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
sys.path.insert(0, PROJ)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import app as A
from PySide6.QtWidgets import (QApplication, QPushButton, QToolButton,
                               QColorDialog, QDialog, QFileDialog, QInputDialog,
                               QMessageBox, QCheckBox, QRadioButton, QComboBox,
                               QSpinBox, QDoubleSpinBox, QLineEdit,
                               QAbstractSpinBox)
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
# 点「打开 GitHub 项目主页」这类按钮时别真弹浏览器（2026-12-31 用户反馈：
# 测试/交付完浏览器被自动打开）。WTB_NO_BROWSER 只管 server.open_url，
# 这个按钮走的是 QDesktopServices.openUrl，必须单独桩掉。
QDesktopServices.openUrl = staticmethod(lambda *a, **k: True)

# ---------------------------------------------------------------- 打桩
DIALOG = []
WRITE_CALLS = []


def _confirm(parent=None, title="", text="", danger=False):
    DIALOG.append(("confirm", str(title)))
    return False


def _info(parent=None, msg="", title="提示"):
    DIALOG.append(("info", str(title)))


def _warn(parent=None, msg="", title="操作失败"):
    DIALOG.append(("warn", "%s | %s" % (title, str(msg)[:80])))


A.confirm, A.info, A.warn = _confirm, _info, _warn
QMessageBox.information = staticmethod(lambda *a, **k: None)
QMessageBox.warning = staticmethod(lambda *a, **k: None)
QMessageBox.critical = staticmethod(lambda *a, **k: None)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
QMessageBox.exec = lambda self, *a, **k: 0
# 所有 QDialog（含各页面内联 new 的模态框）也不阻塞
QDialog.exec = lambda self, *a, **k: 0
A._center_dialog = lambda *a, **k: None
A.confirm_ex = lambda *a, **k: (False, False)
A.safety_confirm = lambda *a, **k: (DIALOG.append(("safety", "")), False)[1]
A.settings_save = lambda *a, **k: None
A.set_startup = lambda *a, **k: True
# 主题切换 / 全局通知会触发「整棵树重抛光 setStyleSheet」——29 页已加载时又慢又易崩，
# 穷举只关心「按钮 handler 本身能不能跑通」，这里把副作用桩掉。
A.MainWindow.notify_all_changed = lambda self: None
A.MainWindow.set_theme_mode = lambda self, *a, **k: None
A.MainWindow.set_accent = lambda self, *a, **k: None

# 文件/输入/颜色对话框全部桩（返回「取消」）
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))
QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: [])
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")
QInputDialog.getItem = staticmethod(lambda *a, **k: ("", False))
QInputDialog.getText = staticmethod(lambda *a, **k: ("", False))
QInputDialog.getMultiLineText = staticmethod(lambda *a, **k: ("", False))
QColorDialog.getColor = staticmethod(lambda *a, **k: None)

_SYNC_NAMES = ("confirm", "info", "warn", "confirm_ex", "safety_confirm",
               "_center_dialog", "settings_save", "set_startup", "QFileDialog",
               "QInputDialog", "QColorDialog")


def _sync_stubs_to_pages():
    import sys as _s
    for _mn, _m in list(_s.modules.items()):
        if not (_mn or "").startswith("pages."):
            continue
        for _n in _SYNC_NAMES:
            if hasattr(A, _n) and hasattr(_m, _n):
                setattr(_m, _n, getattr(A, _n))


def _import_all_pages():
    import importlib as _il
    for _k, _n, _spec in A.MainWindow.NAV:
        _mod = _spec.partition(":")[0]
        try:
            _il.import_module(_mod)
        except Exception as _e:
            print("[warn] 页面模块导入失败：%s（%r）" % (_mod, _e))


_import_all_pages()
_sync_stubs_to_pages()


class _FakeDialog:
    def __init__(self, *a, **k):
        DIALOG.append(("Dialog", ""))

    def exec(self):
        return 0


for _dn in ("ServiceDialog", "ResidualDialog", "SoftwareDetailDialog",
            "BsodDialog", "BootDialog", "EventLogDialog"):
    if hasattr(A, _dn):
        setattr(A, _dn, _FakeDialog)

S = A.S
# ---- 打开类动作全部哑掉（2026-12-31 用户反馈：测试跑完桌面弹出一堆
#      services.msc / regedit / 资源管理器 / 记事本 / 浏览器，打游戏被卡出去）----
# WTB_NO_BROWSER 只挡 server.open_url；页面里还有直接开系统的几条路：
#   os.startfile（报告/备份目录/open_defender_settings）、reveal_in_explorer（shell 定位）、
#   open_with_default（services.msc / regedit）、open_power_control（控制面板）、
#   show_file_properties（属性框）。测试只验「按钮 handler 能跑通」，这些一律不发。
os.startfile = lambda *a, **k: None
try:
    import webbrowser as _wb_ng
    _wb_ng.open = lambda *a, **k: True
except Exception:
    pass


def _no_gui_open(*a, **k):
    return True


import ui_base as _UB_NG
_GUI_MODS = [A, _UB_NG] + [m for k, m in list(sys.modules.items())
                           if k.startswith("pages.")]
for _n in ("reveal_in_explorer", "open_folder_of", "_explorer_select",
           "_shell_select", "open_with_default", "open_power_control",
           "show_file_properties"):
    for _m in _GUI_MODS:
        if hasattr(_m, _n):
            setattr(_m, _n, _no_gui_open)
for _n in ("open_url", "open_store", "google_search", "open_regedit",
           "open_dir"):
    if hasattr(S, _n):
        setattr(S, _n, _no_gui_open)
S.open_defender_settings = lambda *a, **k: (True, "stub")
S.run_detached = lambda *a, **k: (False, "stub")
STUBS = {
    "trim_process": True, "trim_all": (0, 0),
    "set_service": (True, ""), "set_task": (True, ""),
    "anticheat_disable": {"ok": True, "msg": "stub"},
    "anticheat_restore": {"ok": True, "msg": "stub"},
    "anticheat_uninstall_plan": {"vendors": [], "items": [], "n_service": 0,
                                 "n_file": 0, "n_dir": 0, "total_bytes": 0, "names": []},
    "anticheat_uninstall": {"ok": True, "msg": "stub", "results": []},
    "anticheat_quarantine_list": [],
    "anticheat_quarantine_delete": {"ok": True, "msg": "stub", "results": []},
    "anticheat_quarantine_restore": {"ok": True, "msg": "stub", "results": []},
    "anticheat_resume_check": None,
    "anticheat_resume_run": None,
    "reg_delete": (True, ""), "clean_junk": [],
    "residual_clean": {"ok": True, "msg": ["stub"]},
    "policies_fix": {"results": [], "backups": [], "backup_dir": ""},
    "set_update": [{"name": "wuauserv", "want": 4, "ok": True, "note": "stub"}],
    "set_defender": [{"name": "WinDefend", "want": 4, "ok": True, "note": "stub"}],
    "snapshot_and_apply": [], "restore_rules": [],
    "create_restore_point": {"ok": True, "msg": "stub"},
    "list_restore_points": [],
    "remove_restore_point": {"ok": True, "msg": "stub"},
    "prune_restore_points": {"ok": True, "msg": "stub", "removed": [],
                             "failed": [], "left": [], "left_n": 0},
    "wer_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "wer_set": {"ok": True, "msg": "stub"}, "wer_restore": {"ok": True, "msg": "stub"},
    "delopt_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "delopt_set": {"ok": True, "msg": "stub"}, "delopt_restore": {"ok": True, "msg": "stub"},
    "thumb_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "thumb_set": {"ok": True, "msg": "stub"}, "thumb_restore": {"ok": True, "msg": "stub"},
    "feeds_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "feeds_set": {"ok": True, "msg": "stub"}, "feeds_restore": {"ok": True, "msg": "stub"},
    "maint_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "maint_set": {"ok": True, "msg": "stub"}, "maint_restore": {"ok": True, "msg": "stub"},
    "fastboot_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "fastboot_set": {"ok": True, "msg": "stub"}, "fastboot_restore": {"ok": True, "msg": "stub"},
    "dump_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "dump_set": {"ok": True, "msg": "stub"}, "dump_restore": {"ok": True, "msg": "stub"},
    "autodelay_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "autodelay_set": {"ok": True, "msg": "stub"}, "autodelay_restore": {"ok": True, "msg": "stub"},
    "mpo_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "mpo_set": {"ok": True, "msg": "stub"}, "mpo_restore": {"ok": True, "msg": "stub"},
    "lockscreen_get": {"ok": True, "state": None, "label": "未设置（系统默认）"},
    "lockscreen_set": {"ok": True, "msg": "stub"}, "lockscreen_restore": {"ok": True, "msg": "stub"},
    "cpu_set_state": {"ok": True}, "cpu_set_plan": {"ok": True},
    "set_process_affinity": {"ok": True, "mask": 255},
    "set_process_affinity_cores": {"ok": True, "mask": 255, "cores": [0, 2, 4, 6],
                                   "threads": 0, "failed": 0},
    "net_repair": [],
    "gpu_alias_apply": {"ok": True, "msg": "stub"},
    "gpu_alias_restore": {"ok": True, "msg": "stub"},
    "power_plan_activate_template": {"ok": True, "msg": "stub", "guid": ""},
    "power_plan_import_pow": {"ok": True, "msg": "stub", "guid": ""},
    "power_plan_delete": {"ok": True, "msg": "stub"},
    "gpu_hags_set": {"ok": True, "state": True, "msg": "stub"},
    "gpu_hags_restore": {"ok": True, "msg": "stub"},
    "gpu_fse_set": {"ok": True, "state": True, "msg": "stub"},
    "gpu_fse_restore": {"ok": True, "msg": "stub"},
    "memory_clear": {"ok": True, "command": 4, "status": 0,
                     "before_mb": 1000, "after_mb": 1500, "freed_mb": 500, "msg": "stub"},
    "logoff_now": {"ok": True, "msg": "stub"},
    "restart_explorer": {"ok": True, "msg": "stub"},
    "timer_resolution_set": {"ok": True, "enabled": True, "msg": "stub"},
    "shader_cache_clean": {"freed": 0, "removed_files": 0, "errors": []},
    "core_parking_set": {"ok": True, "ac": 100, "dc": 5, "backup": "", "msg": "stub"},
    "timeslice_set": {"ok": True, "raw": 38, "label": "stub", "msg": "stub"},
    "timeslice_restore": {"ok": True, "msg": "stub"},
    "mitigation_set": {"ok": True, "enabled": True, "msg": "stub"},
    "mitigation_restore": {"ok": True, "msg": "stub"},
    "vbs_set": {"ok": True, "enabled": False, "msg": "stub"},
    "vbs_restore": {"ok": True, "msg": "stub"},
    "core_parking_restore": {"ok": True, "ac": 100, "dc": 5, "msg": "stub"},
    "set_thread_affinity": {"ok": True, "tid": 1, "cores": [0, 2, 4, 6]},
    "detect_busy_thread": {"ok": True, "tid": 1234, "busy_pct": 80.0, "threads": 8},
    "file_cache_set": {"ok": True, "status": 0, "msg": "stub"},
    "gpu_pref_set": {"ok": True, "pref": 2, "label": "stub", "msg": "stub"},
    "gpu_pref_remove": {"ok": True, "msg": "stub"},
    "disk_idle_set": {"ok": True, "ac": 0, "dc": 0, "msg": "stub"},
    "disk_idle_restore": {"ok": True, "ac": 1200, "dc": 600, "msg": "stub"},
    "mmcss_set": {"ok": True, "enabled": True, "msg": "stub"},
    "mmcss_restore": {"ok": True, "msg": "stub"},
    "game_mode_enter": {"ok": True, "active": True, "results": [], "msg": "stub"},
    "game_mode_exit": {"ok": True, "active": False, "results": [], "msg": "stub"},
    "qos_nagle_set": {"ok": True, "state": True, "msg": "stub"},
    "qos_nagle_restore": {"ok": True, "msg": "stub"},
    "qos_bandwidth_set": {"ok": True, "state": True, "msg": "stub"},
    "qos_bandwidth_restore": {"ok": True, "msg": "stub"},
    "tcp_autotuning_set": {"ok": True, "level": "normal", "msg": "stub"},
    "tcp_autotuning_restore": {"ok": True, "level": "normal", "msg": "stub"},
    "dns_set": {"ok": True, "dns": ["1.1.1.1"], "label": "stub", "msg": "stub"},
    "dns_restore": {"ok": True, "msg": "stub"},
    "gpu_clk_lock_set": {"ok": True, "cur": 1800, "msg": "stub"},
    "gpu_clk_lock_reset": {"ok": True, "msg": "stub"},
    "gpu_llm_set": {"ok": True, "state": True, "msg": "stub"},
    "gpu_llm_restore": {"ok": True, "msg": "stub"},
    "gpu_maxperf_set": {"ok": True, "state": True, "msg": "stub"},
    "gpu_maxperf_restore": {"ok": True, "msg": "stub"},
    "ntfs_lastaccess_set": {"ok": True, "state": True, "msg": "stub"},
    "ntfs_lastaccess_restore": {"ok": True, "msg": "stub"},
    "ntfs_8dot3_set": {"ok": True, "state": True, "msg": "stub"},
    "ntfs_8dot3_restore": {"ok": True, "msg": "stub"},
    "audio_wake_set": {"ok": True, "state": True, "msg": "stub"},
    "audio_wake_restore": {"ok": True, "state": None, "msg": "stub"},
    "cpu_idle_set": {"ok": True, "ac": 1, "dc": 1, "backup": "", "msg": "stub"},
    "cpu_idle_restore": {"ok": True, "ac": 0, "dc": 0, "msg": "stub"},
    "cpu_boost_set": {"ok": True, "ac": 2, "dc": 1, "backup": "", "msg": "stub"},
    "cpu_boost_restore": {"ok": True, "ac": 1, "dc": 1, "msg": "stub"},
    "cpu_idle_threshold_set": {"ok": True, "promote": 60, "demote": 40, "msg": "stub"},
    "cpu_idle_threshold_restore": {"ok": True, "promote": 40, "demote": 30, "msg": "stub"},
    "sleep_timeout_set": {"ok": True, "ac": 0, "dc": 0, "backup": "", "msg": "stub"},
    "sleep_timeout_restore": {"ok": True, "ac": 300, "dc": 600, "msg": "stub"},
    # Hosts 编辑器写操作（apply/添加分组/恢复默认）——都是真写 System32 的，必须桩
    "hosts_write": {"ok": True, "msg": "stub", "backup": ""},
    "hosts_restore_default": {"ok": True, "msg": "stub", "backup": ""},
    # 1.8 高难档（H1~H5）：联网 / 写状态文件 / 写系统 一律桩掉，不碰用户数据
    "automation_save": True,
    "automation_run_now": {"ok": True, "msg": "stub"},
    "automation_run_task": {"ok": True, "msg": "stub"},
    "rules_check_update": {"ok": False, "local_version": "", "local_count": 0,
                           "remote_version": "", "remote_count": 0, "has_new": False,
                           "via": "", "err": "stub", "tried": []},
    "rules_apply_update": {"ok": True, "msg": "stub"},
    "health_loop_fix": {"time": "2027-01-02 00:00:00", "snap_id": "", "snap_err": "",
                        "before": {"score": 80, "grade": "", "issues": 0},
                        "after": {"score": 80, "grade": "", "issues": 0},
                        "fixed": [], "failed": [], "skipped": []},
    "health_loop_rollback": {"ok": True, "msg": "stub"},
    "scene_apply": {"ok": True, "msg": "stub"},
    "scene_exit": {"ok": True, "msg": "stub"},
    "defender_repair_scan": {"ok": True, "issues": [], "state": {}, "running": {},
                            "core_stopped": [], "needs_reboot": False, "msg": "stub"},
    "defender_repair_apply": {"ok": True, "msg": "stub", "fixed": [], "remaining": [],
                              "needs_reboot": False, "system_used": False, "log": []},
}
for fn, ret in STUBS.items():
    if hasattr(S, fn):
        def mk(name=fn, r=ret):
            def stub(*a, **k):
                WRITE_CALLS.append(name)
                return r
            return stub
        setattr(S, fn, mk())

# ---------------------------------------------------------------- 主流程
qapp = QApplication([])
info = A.probe_system_info(qapp)
w = A.MainWindow(settings={}, admin_mode=True, dark=False, sysinfo=info)
w.resize(1220, 820)
if PLATFORM != "offscreen":
    w.setAttribute(Qt.WA_DontShowOnScreen, True)
w.show()


def pump(sec=0.0, n=20):
    qapp.processEvents()
    if sec:
        t0 = time.time()
        while time.time() - t0 < sec:
            qapp.processEvents()
            time.sleep(0.03)
    for _ in range(n):
        qapp.processEvents()


pump(1.5)

RESULTS = []      # (page, label, status, err)
CTRL_RESULTS = []  # (page, kind, label, status, err) —— 控件穷举（#16）
SKIP_WORDS = ()   # 保留：所有按钮都点，包括写操作（confirm 桩挡住）


def btn_label(b):
    t = (b.text() or "").strip().replace("\n", " ")
    tip = (b.toolTip() or "").strip().replace("\n", " ")
    on = b.objectName() or ""
    if t:
        return t + (" [%s]" % tip[:30] if tip else "")
    return on or tip or "(无文本)"


print("=" * 70)
print("全功能穷举冒烟：遍历每页每个按钮，逐个点击")
print("=" * 70)

for key, name, spec in A.MainWindow.NAV:
    try:
        w.goto(key)
    except Exception as e:
        print("[页面] %-16s goto 异常：%s: %s" % (key, type(e).__name__, e))
        continue
    pump(0.7)
    page = w.pages.get(key)
    if page is None:
        print("[页面] %-16s 未实例化" % key)
        continue
    btns = page.findChildren(QPushButton) + page.findChildren(QToolButton)
    # 去重（同一对象可能同时是两种类型）
    seen = set()
    btns = [b for b in btns if not (id(b) in seen or seen.add(id(b)))]
    print("\n── %s（%s）· %d 个按钮 ──" % (name, key, len(btns)))
    for b in btns:
        try:
            label = btn_label(b)
        except RuntimeError:
            continue                       # 被前面某个按钮的点击删除了
        if not b.isEnabled():
            RESULTS.append((key, label, "SKIP", "禁用"))
            print("  [SKIP] %s" % label)
            continue
        try:
            b.click()
            pump(0.05)
            RESULTS.append((key, label, "PASS", ""))
            print("  [PASS] %s" % label)
        except RuntimeError:
            RESULTS.append((key, label, "SKIP", "点击后对象已销毁"))
            print("  [SKIP] %s（点击后界面重建，对象已销毁）" % label)
        except Exception as e:
            RESULTS.append((key, label, "FAIL", "%s: %s" % (type(e).__name__, e)))
            print("  [FAIL] %s -> %s: %s" % (label, type(e).__name__, e))

    # ---- 控件穷举（2027-01-02 #16）：复选框 / 单选 / 下拉 / 数值 / 输入框 ----
    # 按钮穷举防「点了就炸」；这里补「有控件但选了/改了没反应 / 直接抛异常」的盲区。
    # 一路都有 confirm/写函数打桩 + 对话框桩兜底，不会真改系统。
    def _ctrl(kind, label, fn):
        try:
            fn()
            pump(0.03)
            CTRL_RESULTS.append((key, kind, label, "PASS", ""))
            print("  [PASS·%s] %s" % (kind, label))
        except RuntimeError as e:
            CTRL_RESULTS.append((key, kind, label, "SKIP", str(e)[:60]))
            print("  [SKIP·%s] %s（控件已销毁）" % (kind, label))
        except Exception as e:
            CTRL_RESULTS.append((key, kind, label, "FAIL",
                                 "%s: %s" % (type(e).__name__, e)))
            print("  [FAIL] （控件·%s）%s -> %s: %s"
                  % (kind, label, type(e).__name__, e))

    _seen_c = set()
    for _w in page.findChildren(QCheckBox) + page.findChildren(QRadioButton):
        if id(_w) in _seen_c:
            continue
        _seen_c.add(id(_w))
        try:
            if _w.isHidden() or not _w.isEnabled():
                continue
            _lab = " ".join((_w.text() or "").split())[:36] \
                or _w.objectName() or _w.__class__.__name__
        except RuntimeError:
            continue
        _ctrl("勾选", _lab, _w.click)

    _seen_cb = set()
    for _w in page.findChildren(QComboBox):
        if id(_w) in _seen_cb:
            continue
        _seen_cb.add(id(_w))
        try:
            if _w.isHidden() or not _w.isEnabled() or _w.count() < 2:
                continue
            _lab = "%s [%d项]" % (
                " ".join((_w.currentText() or "").split())[:26], _w.count())
        except RuntimeError:
            continue

        def _act_cb(w=_w):
            _cur = w.currentIndex()
            w.setCurrentIndex((_cur + 1) % w.count())
            pump(0.02)
            w.setCurrentIndex(_cur)
        _ctrl("下拉", _lab, _act_cb)

    _seen_sp = set()
    for _w in page.findChildren(QSpinBox) + page.findChildren(QDoubleSpinBox):
        if id(_w) in _seen_sp:
            continue
        _seen_sp.add(id(_w))
        try:
            if _w.isHidden() or not _w.isEnabled() or _w.isReadOnly():
                continue
            if _w.maximum() <= _w.minimum():
                continue
            _lab = "%s [%s..%s]" % (
                _w.objectName() or _w.__class__.__name__, _w.minimum(), _w.maximum())
        except RuntimeError:
            continue

        def _act_sp(w=_w):
            _v = w.value()
            _nv = _v + 1 if _v < w.maximum() else w.maximum() - 1
            w.setValue(_nv)
            pump(0.02)
            w.setValue(_v)
        _ctrl("数值", _lab, _act_sp)

    _seen_le = set()
    for _w in page.findChildren(QLineEdit):
        if id(_w) in _seen_le:
            continue
        _seen_le.add(id(_w))
        try:
            if _w.isHidden() or not _w.isEnabled() or _w.isReadOnly():
                continue
            if _w.echoMode() == QLineEdit.Password:
                continue
            if isinstance(_w.parent(), (QAbstractSpinBox, QComboBox)):
                continue      # 数值框 / 可编辑下拉的内部输入框不单独动
            _t0 = _w.text()
            _lab = (_w.placeholderText() or _t0 or _w.objectName() or "输入框")[:30]
        except RuntimeError:
            continue

        def _act_le(w=_w, t0=_t0):
            w.setText((t0 + "x") if len(t0) < 80 else t0[:-1])
            pump(0.02)
            w.setText(t0)
        _ctrl("输入", _lab, _act_le)

print("\n" + "=" * 70)
n_pass = sum(1 for r in RESULTS if r[2] == "PASS")
n_skip = sum(1 for r in RESULTS if r[2] == "SKIP")
n_fail = sum(1 for r in RESULTS if r[2] == "FAIL")
print("汇总：按钮 %d · 可点 %d · 禁用 %d · 报错 %d"
      % (len(RESULTS), n_pass, n_skip, n_fail))
_kinds = ("勾选", "下拉", "数值", "输入")
_c_by = {k: sum(1 for r in CTRL_RESULTS if r[1] == k) for k in _kinds}
_c_pass = sum(1 for r in CTRL_RESULTS if r[3] == "PASS")
_c_fail = sum(1 for r in CTRL_RESULTS if r[3] == "FAIL")
_c_skip = len(CTRL_RESULTS) - _c_pass - _c_fail
print("控件穷举：单选 %d · 下拉 %d · 数值 %d · 输入 %d ｜ 可操作 %d · 跳过 %d · 报错 %d"
      % (_c_by["勾选"], _c_by["下拉"], _c_by["数值"], _c_by["输入"],
         _c_pass, _c_skip, _c_fail))
if n_fail:
    print("\n失败明细：")
    for r in RESULTS:
        if r[2] == "FAIL":
            print("  [FAIL] %s / %s -> %s" % (r[0], r[1], r[3]))
if _c_fail:
    print("\n控件失败明细：")
    for r in CTRL_RESULTS:
        if r[3] == "FAIL":
            print("  [FAIL] %s / %s / %s -> %s" % (r[0], r[1], r[2], r[4]))
print("\n写操作打桩拦截：%d 次 | 对话框拦截：%d 次" % (len(WRITE_CALLS), len(DIALOG)))
w.hide()
# 退出前先暂停后台采样线程（温度 _temp_loop / 网络 _net_loop）：
# os._exit 强杀时它们若正在 PDH / 温度 C 调用中，会 access violation（实测栈）。
try:
    from ui_base import Tasks as _Tasks
    _Tasks.shutdown(500)     # 先断开任务信号并稍等线程收工（回调别再碰已隐藏的界面）
except Exception:
    pass
try:
    import server as _sv
    _sv.stop_samplers(3.0)   # 让温度/网络采样线程真正退出（daemon 被 os._exit 硬杀会 access violation）
except Exception:
    pass
sys.stdout.flush()
from tests._hard_exit import hard_exit as _hard_exit   # 强杀退出：躲开线程/DLL 卸载竞态
_hard_exit(0)
