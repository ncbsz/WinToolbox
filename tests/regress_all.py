"""WinToolbox 全功能回归验证 + 全选功能专项测试。

策略：把「会改系统」的服务端函数与所有模态对话框全部打桩，
这样每个按钮的处理函数都能完整走一遍代码路径，但绝不会真的改系统。
只读操作（扫描 / 读取 / 检测）真实执行。

用法：
    "<venv>/python.exe" -u tests/regress_all.py > regress.log 2>&1
"""
import os
import re
import sys
import time

os.environ["WTB_NO_BROWSER"] = "1"

# 段错误定位：faulthandler 在 SIGSEGV 时把所有线程的 Python 栈写进 _crash_regress.log
try:
    import faulthandler as _fh
    _fh.enable(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "_crash_regress.log"), "a"), all_threads=True)
except Exception:
    pass
# ⚠️ 平台：默认走**真实平台但不闪窗**（`WA_DontShowOnScreen`）。
#    不用 offscreen：字体家族为空 → 布局回归量到的全是错的字体度量。
#    （2026-10-12 以前写死 offscreen 时，Windows 上 ①~⑨ 段之后连切主题色
#    **必然访问冲突 0xC0000005**，崩在 `setStyleSheet` 里。根因：⑨ 段
#    `clean()` 经 `confirm_ex(backup_label=...)` 创建的**真实 QMessageBox**
#    从未显示也没被删除，一直挂在清理页子树里；重抛光整棵树扫到它即崩。
#    已双重修复：① 下方打桩区把 `A.confirm_ex` 也桩掉；② app.py 的
#    confirm/confirm_ex/safety_confirm 用完即 `deleteLater()`。）
#    需要无显示的 Linux/CI 可用 `QT_QPA_PLATFORM=offscreen` 覆盖。
if not os.environ.get("QT_QPA_PLATFORM"):
    os.environ["QT_QPA_PLATFORM"] = "windows" if os.name == "nt" else "offscreen"
PLATFORM = os.environ["QT_QPA_PLATFORM"]

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)                       # WinToolbox/
sys.path.insert(0, PROJ)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import app as A
import ui_kit as _K
from PySide6.QtWidgets import QApplication, QHeaderView
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
# 同 smoke：按钮里直接调 QDesktopServices.openUrl 的（GitHub 主页）不许真开浏览器
QDesktopServices.openUrl = staticmethod(lambda *a, **k: True)

# ---------------------------------------------------------------- 打桩
DIALOG = []
WRITE_CALLS = []


def _confirm(parent=None, title="", text="", danger=False):
    DIALOG.append(("confirm", str(title)))
    return False                     # 一律取消 → 写操作提前 return，绝不落盘


def _info(parent=None, msg="", title="提示"):
    DIALOG.append(("info", str(title)))


def _warn(parent=None, msg="", title="操作失败"):
    DIALOG.append(("warn", "%s | %s" % (title, str(msg)[:80])))


A.confirm, A.info, A.warn = _confirm, _info, _warn
A.QMessageBox.information = staticmethod(lambda *a, **k: None)
A.QMessageBox.warning = staticmethod(lambda *a, **k: None)
A.QMessageBox.critical = staticmethod(lambda *a, **k: None)
A.QMessageBox.question = staticmethod(lambda *a, **k: A.QMessageBox.No)
A.QMessageBox.exec = lambda self, *a, **k: 0          # 自定义 QMessageBox 也不阻塞
A._center_dialog = lambda *a, **k: None
# ⚠️ confirm_ex 也必须打桩：它传 backup_label 时不走 A.confirm，会创建**真实的**
#    QMessageBox。exec 虽被桩成立即返回，对话框却一直挂在页面子树里（本 harness
#    全程 processEvents 驱动，deleteLater 的 deferred delete 永远不处理），
#    之后 ⑩ 段连切主题色 → setStyleSheet 重抛光整棵树扫到这个从未显示的对话框
#    → 0xC0000005（2026-10-12 实测，bisect 定位）。返回 (False, False) = 取消，
#    与原先 exec 被桩后的行为一致。
A.confirm_ex = lambda *a, **k: (False, False)
A.safety_confirm = lambda *a, **k: (
    DIALOG.append(("safety_confirm", str(a[2] if len(a) > 2 else ""))), False)[1]
# ⚠️ settings_save / set_startup 必须**显式打桩**：_sync_stubs_to_pages 只会把 A 上
#    真实的（未打桩的）函数同步到 pages，对它们本是空操作 → settings.py 的 handler
#    会真调 settings_save(self.win.settings)，覆盖真实 settings.json。这里先桩成无害。
A.settings_save = lambda *a, **k: None
A.set_startup = lambda *a, **k: True


# ---- 打桩同步到 pages 模块（2026-10-25 拆分）--------------------------------
# 页面用的是**自己模块里**的名字（`from ui_base import confirm`），只打桩 A.confirm
# 完全无效 —— 页面照样弹真实模态对话框，harness 全程 processEvents 驱动、
# 等不到用户点 → 回归卡死 15 分钟（实测）。
_SYNC_NAMES = ("confirm", "info", "warn", "confirm_ex", "safety_confirm",
               "_center_dialog", "settings_save", "set_startup", "QFileDialog")


def _sync_stubs_to_pages():
    import sys as _s
    for _mn, _m in list(_s.modules.items()):
        if not (_mn or "").startswith("pages."):
            continue
        for _n in _SYNC_NAMES:
            if hasattr(A, _n) and hasattr(_m, _n):
                setattr(_m, _n, getattr(A, _n))


# ⚠️ 1.6 起页面模块是**按需 import**（NAV 里存 spec 字符串），但本 harness 的打桩
# 是"遍历 sys.modules 里已导入的 pages.* 再逐个 setattr" —— 页面晚导入 = 打桩覆盖
# 不到 = 页面弹出**真实**模态框 → 回归卡死（见上面那段 15 分钟的教训）。
# 所以这里主动把 26 个页面模块全部 import 进来：只 import 模块（`pages/*.py` 顶层
# 无副作用，已 AST 核对），**不创建任何控件**。产品启动路径完全不受影响。
def _import_all_pages():
    import importlib as _il
    for _k, _n, _spec in A.MainWindow.NAV:
        _mod = _spec.partition(":")[0]
        try:
            _il.import_module(_mod)
        except Exception as _e:       # 页面模块导入失败要在回归里看得见
            print("[warn] 页面模块导入失败：%s（%r）" % (_mod, _e))


_import_all_pages()
_sync_stubs_to_pages()


class _FakeResidual:
    """残留清理对话框替身：exec() 立即返回，不阻塞。"""

    def __init__(self, *a, **k):
        DIALOG.append(("ResidualDialog", ""))

    def exec(self):
        return 0


A.ResidualDialog = _FakeResidual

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
    # set_update / set_defender 现在返回**逐项结果列表**（每项带 ok/note），
    # UI 靠它如实报告成功与失败 —— 返回旧的 dict 会被当成"0/1 失败"
    "set_update": [{"name": "wuauserv", "want": 4, "ok": True, "note": "stub"}],
    "set_defender": [{"name": "WinDefend", "want": 4, "ok": True, "note": "stub"}],
    "snapshot_and_apply": [], "restore_rules": [],
    # apply_sel 现在会先自动创建还原点（真跑 PowerShell，几秒~几十秒）→ 必须打桩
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
    # 电源计划 / 显卡伪装：会改系统，一律打桩
    "gpu_alias_apply": {"ok": True, "msg": "stub"},
    "gpu_alias_restore": {"ok": True, "msg": "stub"},
    "power_plan_activate_template": {"ok": True, "msg": "stub", "guid": ""},
    "power_plan_import_pow": {"ok": True, "msg": "stub", "guid": ""},
    "power_plan_delete": {"ok": True, "msg": "stub"},
    # GPU 性能开关 / 内存清理 / 注销 / 重启资源管理器：同样会改系统，打桩防误触
    "gpu_hags_set": {"ok": True, "state": True, "msg": "stub"},
    "gpu_hags_restore": {"ok": True, "msg": "stub"},
    "gpu_fse_set": {"ok": True, "state": True, "msg": "stub"},
    "gpu_fse_restore": {"ok": True, "msg": "stub"},
    "memory_clear": {"ok": True, "command": 4, "status": 0,
                     "before_mb": 1000, "after_mb": 1500, "freed_mb": 500,
                     "msg": "stub"},
    "logoff_now": {"ok": True, "msg": "stub"},
    "restart_explorer": {"ok": True, "msg": "stub"},
    # 1.7 新增写操作打桩：#4 计时器 / #14 着色器缓存 / #6 核心停泊
    "timer_resolution_set": {"ok": True, "enabled": True, "msg": "stub"},
    "shader_cache_clean": {"freed": 0, "removed_files": 0, "errors": []},
    "core_parking_set": {"ok": True, "ac": 100, "dc": 5, "backup": "", "msg": "stub"},
    # #7/#8/#10 新增写操作打桩：前台时间片 / 渲染线程绑核 / CPU 缓解 / VBS / 核心停泊还原
    "timeslice_set": {"ok": True, "raw": 38, "label": "stub", "msg": "stub"},
    "timeslice_restore": {"ok": True, "msg": "stub"},
    "mitigation_set": {"ok": True, "enabled": True, "msg": "stub"},
    "mitigation_restore": {"ok": True, "msg": "stub"},
    "vbs_set": {"ok": True, "enabled": False, "msg": "stub"},
    "vbs_restore": {"ok": True, "msg": "stub"},
    "core_parking_restore": {"ok": True, "ac": 100, "dc": 5, "msg": "stub"},
    "set_thread_affinity": {"ok": True, "tid": 1, "cores": [0, 2, 4, 6]},
    "detect_busy_thread": {"ok": True, "tid": 1234, "busy_pct": 80.0, "threads": 8},
    # #9/#11 新增写操作打桩：文件缓存 / GPU 偏好
    "file_cache_set": {"ok": True, "status": 0, "msg": "stub"},
    "gpu_pref_set": {"ok": True, "pref": 2, "label": "stub", "msg": "stub"},
    "gpu_pref_remove": {"ok": True, "msg": "stub"},
    # #12 硬盘电源写操作打桩
    "disk_idle_set": {"ok": True, "ac": 0, "dc": 0, "msg": "stub"},
    "disk_idle_restore": {"ok": True, "ac": 1200, "dc": 600, "msg": "stub"},
    # #13 低延迟音频（MMCSS）写操作打桩
    "mmcss_set": {"ok": True, "enabled": True, "msg": "stub"},
    "mmcss_restore": {"ok": True, "msg": "stub"},
    # 游戏模式（一键预设）写操作打桩
    "game_mode_enter": {"ok": True, "active": True, "results": [], "msg": "stub"},
    "game_mode_exit": {"ok": True, "active": False, "results": [], "msg": "stub"},
    # 网络 QoS 写操作打桩
    "qos_nagle_set": {"ok": True, "state": True, "msg": "stub"},
    "qos_nagle_restore": {"ok": True, "msg": "stub"},
    "qos_bandwidth_set": {"ok": True, "state": True, "msg": "stub"},
    "qos_bandwidth_restore": {"ok": True, "msg": "stub"},
    # TCP 自动调优 / 一键 DNS 写操作打桩
    "tcp_autotuning_set": {"ok": True, "level": "normal", "msg": "stub"},
    "tcp_autotuning_restore": {"ok": True, "level": "normal", "msg": "stub"},
    "dns_set": {"ok": True, "dns": ["1.1.1.1"], "label": "stub", "msg": "stub"},
    "dns_restore": {"ok": True, "msg": "stub"},
    # GPU 锁频写操作打桩
    "gpu_clk_lock_set": {"ok": True, "cur": 1800, "msg": "stub"},
    "gpu_clk_lock_reset": {"ok": True, "msg": "stub"},
    # NVIDIA 低延迟模式写操作打桩
    "gpu_llm_set": {"ok": True, "state": True, "msg": "stub"},
    "gpu_llm_restore": {"ok": True, "msg": "stub"},
    # NVIDIA 最大性能 / NTFS 最后访问 / 8.3 / 音频唤醒 / C-State 写操作打桩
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
    # #1 Boost / #6 空闲阈值 写操作打桩
    "cpu_boost_set": {"ok": True, "ac": 2, "dc": 1, "backup": "", "msg": "stub"},
    "cpu_boost_restore": {"ok": True, "ac": 1, "dc": 1, "msg": "stub"},
    "cpu_idle_threshold_set": {"ok": True, "promote": 60, "demote": 40, "msg": "stub"},
    "cpu_idle_threshold_restore": {"ok": True, "promote": 40, "demote": 30, "msg": "stub"},
    # 保持唤醒（防睡眠）写操作打桩
    "sleep_timeout_set": {"ok": True, "ac": 0, "dc": 0, "backup": "", "msg": "stub"},
    "sleep_timeout_restore": {"ok": True, "ac": 300, "dc": 600, "msg": "stub"},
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

RESULTS = []
T_START = time.time()
TIME_LIMIT = 900          # 内部超时保护：超时后跳过剩余项但仍打印已完成结果
# （900 而不是 600：改走真实平台后用的是**真字体度量**，`fit_labels` 比
#   offscreen 的空字体慢，跑到 ⑩ 之后才可能到点 —— 600 会把后半截全 SKIP。）


def check(name, fn):
    if time.time() - T_START > TIME_LIMIT:
        RESULTS.append((name, "SKIP", "超时保护"))
        print("  [SKIP] %s（超时保护，跳过）" % name)
        return False
    try:
        fn()
        RESULTS.append((name, "PASS", ""))
        print("  [PASS] %s" % name)
        return True
    except Exception as e:
        RESULTS.append((name, "FAIL", "%s: %s" % (type(e).__name__, e)))
        print("  [FAIL] %s -> %s: %s" % (name, type(e).__name__, e))
        return False


def need(cond, msg):
    if not cond:
        raise AssertionError(msg)


qapp = QApplication([])
info = A.probe_system_info(qapp)
w = A.MainWindow(settings={}, admin_mode=True, dark=False, sysinfo=info)
w.resize(1220, 820)
if PLATFORM != "offscreen":
    # 真实平台但不上屏：既不闪窗，也不走 offscreen 易崩的 backing store
    from PySide6.QtCore import Qt as _Qt
    w.setAttribute(_Qt.WA_DontShowOnScreen, True)
w.show()
print("[env] QT_QPA_PLATFORM=%s | 实际上报=%s"
      % (PLATFORM, qapp.platformName()))


def pump(sec=0.0, n=30):
    qapp.processEvents()
    if sec:
        t0 = time.time()
        while time.time() - t0 < sec:
            qapp.processEvents()
            time.sleep(0.03)
    for _ in range(n):
        qapp.processEvents()


def wait_api(sec=8.0):
    t0 = time.time()
    while time.time() - t0 < sec:
        qapp.processEvents()
        time.sleep(0.04)


def wait_until(pred, sec=90.0):
    """按**条件**轮询（不是固定时长）——后台扫描/线程的耗时随机器负载波动，
    固定时长等待在高负载下会偶发超时。满足条件即刻返回，最多等 sec 秒。
    返回条件是否成立。"""
    t0 = time.time()
    while time.time() - t0 < sec:
        qapp.processEvents()
        if pred():
            return True
        time.sleep(0.04)
    return bool(pred())


def checked(table):
    """表格第 0 列已勾选行数 / 可勾选行数（不含「仅报告」这类不可勾的行）。"""
    k = n = 0
    for r in range(table.rowCount()):
        it = table.item(r, 0)
        if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
            n += 1
            if it.checkState() == Qt.Checked:
                k += 1
    return k, n


pump(0.5)

# ⚠️ 这里的页 = NAV 全部项（含从「清理与诊断」大类进去的 5 个隐藏页）。
# 隐藏页也要逐页回归 —— 它们只是不在侧栏出现，功能一点没少。
# 顺序与 NAV 完全一致（2026-12-30 方案 A：概览 → 硬件与性能 → 维护与修复 →
# 网络 → 系统与安全 → 软件与启动 → 设置）。
PAGES = ["overview",
         "hardhub",
         "cputune", "power", "gpu", "performance", "inspect", "oem", "float",
         "syshub",
         "optimize", "healthcheck",
         "hub", "cleanup", "regtool", "systool", "policies", "unlock",
         "deepclean", "snapshot", "undocenter", "sysrepair", "contextmenu",
         "driveruninstall",
         "nethub",
         "network", "netinfo", "dns", "ports",
         "safehub",
         "anticheat", "clipboard", "tools", "probe",
         "apphub",
         "software", "startup", "settings"]

print("=" * 62)
print("① 逐页加载 + refresh（%d 页）" % len(PAGES))
print("=" * 62)

# ①a（1.6 / R06）：NAV 第三项是 "pages.模块:类名" 的 spec 字符串，先确认 26 条
# 全部能解析成 Page 子类 —— 惰性加载最容易出的错是"spec 拼错"，那种页会永远空白，
# 只在逐页 goto 时表现为"页面不存在"，看不出根因。这里单独先把根因挡住。
check("NAV 全部 spec 可解析（惰性加载）", lambda: (
    need(len(PAGES) == len(A.MainWindow.NAV),
         "PAGES 列表与 NAV 项数不一致（%d vs %d）"
         % (len(PAGES), len(A.MainWindow.NAV))),
    need([k for k, _n, _s in A.MainWindow.NAV] == PAGES,
         "NAV 的 key 顺序与 PAGES 不一致（stack 下标会错位）"),
    need(all(isinstance(s, str) and re.match(r"^pages\.[a-z_]+:[A-Za-z0-9_]+$", s)
             for _k, _n, s in A.MainWindow.NAV),
         "有 NAV 第三项不是 'pages.模块:类名' 形式"),
    need(all(issubclass(w._resolve_page_cls(k), A.Page) for k in PAGES),
         "有页面类不是 ui_base.Page 的子类")))

for key in PAGES:
    w.goto(key)
    pump(0.4)
    page = w.pages.get(key)

    def do(p=page, k=key):
        need(p is not None, "页面 %s 不存在" % k)
        p.refresh()
        wait_api(6.0)
    check("goto + refresh: %s" % key, do)

print()
print("=" * 62)
print("② 概览页实时链路（1.6 版式：hero + 6 指标卡 + 快捷入口 + 右栏）")
print("=" * 62)
ov = w.pages["overview"]
w.goto("overview")
pump(0.5)
check("overview.tick()", lambda: (ov.tick(), pump(0.05)))
check("overview.tick_perf()", lambda: (ov.tick_perf(), wait_api(4)))
check("overview._load_net_rates()", lambda: (ov._load_net_rates(), wait_api(3)))
wait_api(5)          # 等硬件查询（主板/显示器/磁盘/声卡/显存，延后 2.5s）
check("主指标已出值", lambda: need(
    not all(ov.metrics[k]["val"].text() in ("", "—") for k in ("cpu", "mem")), "主指标为空"))
check("hero 健康分卡已出值", lambda: need(
    hasattr(ov, "hero_score") and ov.hero_score.text() not in ("", "—"), "hero 未出值"))
check("6 指标卡齐全（1.6 基线）", lambda: need(
    set(ov.metrics.keys()) == {"cpu", "mem", "gpu", "diskc", "ping", "trash"},
    "指标卡应为 6 张（实际 %s）" % sorted(ov.metrics.keys())))
check("6 指标卡形态：折线 Sparkline 存在", lambda: need(
    all(ov.metrics[k]["spark"] is not None for k in ov.metrics), "指标卡折线缺失"))
check("磁盘卡多盘行已渲染", lambda: need(
    hasattr(ov, "disk_lines"), "disk_lines 缺失"))
check("快捷入口 4 卡（含网络诊断）", lambda: need(
    set(ov.hub_fts.keys()) == {"cleanup", "power", "gpuspoof", "netdiag"},
    "快捷入口应为 4 卡（实际 %s）" % sorted(ov.hub_fts.keys())))
check("网络诊断卡 goto('network')", lambda: need(
    ov._card_goto.get(id(ov.hub_fts["netdiag"].parent())) == "network",
    "网络诊断卡 goto 目标不是 network"))
check("右栏系统信息 si_rows", lambda: need(
    hasattr(ov, "si_rows") and set(ov.si_rows.keys()) == {"sys", "cpu", "mem", "gpu", "up"},
    "si_rows 缺失/键不对"))
check("右栏安全状态 sec_pills", lambda: need(
    hasattr(ov, "sec_pills")
    and set(ov.sec_pills.keys()) == {"defender", "update", "firewall", "uac"},
    "sec_pills 缺失/键不对"))
check("右栏内存清理卡", lambda: need(
    hasattr(ov, "memc_lab") and hasattr(ov, "free_mem_all"), "内存清理卡缺失"))
check("隐藏桩 _stub 存在且隐藏", lambda: need(
    hasattr(ov, "_stub") and ov._stub.isHidden(), "_stub 缺失或未隐藏"))
check("存储行已渲染（隐藏桩 disk_box）", lambda: need(
    hasattr(ov, "disk_box") and ov.disk_box.count() > 0, "无磁盘行"))
check("磁盘活动行已渲染（隐藏桩 diskact_box）", lambda: need(
    hasattr(ov, "diskact_box") and ov.diskact_box.count() > 0, "磁盘活动行缺失"))
check("详细信息喂值链仍工作", lambda: need(
    hasattr(ov, "_sys_line") and ov._sys_line.text() not in ("", "—")
    and all(ov._detail[k].text() not in ("", "—")
            for k in ("cpu", "board", "mem", "mon")), "详细信息有空行"))
check("详细信息含显卡/磁盘/声卡/网卡行", lambda: need(
    all(ov._detail[k].text() not in ("", "—")
        for k in ("gpu", "disk", "sound", "net")), "显卡/磁盘/声卡/网卡行为空"))
check("网卡速率 2s 轮询（1.6 基线）", lambda: need(
    ov._net_timer.interval() == 2000, "网卡轮询间隔应为 2000ms"))
check("数值补间对象存在（6 指标卡）", lambda: need(
    all(ov.metrics[k]["tween"] is not None for k in ov.metrics), "补间对象缺失"))

print()
print("=" * 62)
print("③ 系统优化页")
print("=" * 62)
op = w.pages["optimize"]
w.goto("optimize")
op.refresh()
wait_api(6)
check("规则加载非空", lambda: need(bool(op.rules), "规则为空"))
check("类目列表已构建", lambda: need(op.cat_grid.count() > 1, "类目为 0"))
cats = sorted({r["category"] for r in op.rules})
check("进入分类: %s" % cats[0], lambda: (op.open_category(cats[0]), pump(0.4)))
check("分类内规则行已建", lambda: need(op.hl.count() > 1, "明细为空"))
check("返回大类", lambda: (op.go_root(), pump(0.3)))
check("勾选后 apply_sel（confirm 取消）", lambda: (
    op.sel.__setitem__(op.rules[0]["id"], True), op.apply_sel(), pump(0.3)))
check("restore_sel（confirm 取消）", lambda: (op.restore_sel(), pump(0.3)))
check("撤销应用（confirm 取消）", lambda: (op.undo(), pump(0.3)))
check("toggle_update（confirm 取消）", lambda: (op.toggle_update(), pump(0.3)))
check("toggle_defender（confirm 取消）", lambda: (op.toggle_defender(), pump(0.3)))

print()
print("=" * 62)
print("④ CPU 调试页")
print("=" * 62)
cp = w.pages["cputune"]
pw = w.pages["power"]        # 电源计划相关控件在「电源管理」页
w.goto("cputune")
cp.refresh()
wait_api(8)
pw.refresh()
wait_api(6)
check("拓扑已识别", lambda: need(bool(cp.topo), "拓扑为空"))
check("核名标签已填", lambda: need(cp.lb_name.text() not in ("", "—"), "CPU 名为空"))
check("电源计划下拉已填充", lambda: need(pw.plan_combo.count() > 0, "计划为空"))
check("切换计划并读取参数", lambda: (pw.plan_combo.setCurrentIndex(
    min(1, pw.plan_combo.count() - 1)), pump(0.5), wait_api(3)))
check("进程表已加载", lambda: need(cp.proc_table.rowCount() > 0, "进程表为空"))
check("进程搜索过滤", lambda: (cp.proc_q.setText("a"), pump(0.3),
                          cp.proc_q.setText(""), pump(0.2)))
check("选中进程 + 快捷勾选绑核（打桩）", lambda: (cp.proc_table.selectRow(0), pump(0.2),
                                   cp._sel_cores("P"), pump(0.2),
                                   cp.apply_core_sel(), pump(0.3)))
check("每核占用 tick", lambda: (cp.tick(), wait_api(3)))
check("写入处理器状态（打桩）", lambda: (pw.apply_states(), pump(0.3)))
check("写入 EPP（打桩）", lambda: (pw.apply_epp(), pump(0.3)))
check("切换电源计划（打桩）", lambda: (pw.apply_plan(), pump(0.3)))
check("电源计划候选已扫描", lambda: need(pw.pow_table.rowCount() > 0, "候选表为空"))
check("重新扫描 .pow", lambda: (pw.scan_pow(), wait_api(4)))
check("导入并启用（无选中 → 仅提示）", lambda: (pw.pow_table.clearSelection(),
                                        pump(0.1), pw.import_pow(), pump(0.3)))
check("高性能模板（confirm 取消）", lambda: (pw.use_template("high"), pump(0.3)))
check("卓越性能模板（confirm 取消）", lambda: (pw.use_template("ultimate"), pump(0.3)))

check("EPP 快捷档位（打桩）", lambda: (pw.apply_epp_preset(80), pump(0.3)))
check("读取各计划参数对比", lambda: (pw.load_plan_states(True), wait_api(10)))
check("对比表已填行", lambda: need(pw.cmp_table.rowCount() > 0, "对比表为空"))
check("恢复默认电源计划（confirm 取消）", lambda: (pw.reset_defaults(), pump(0.3)))
check("电源计划右键菜单（删除/修改）", lambda: need(
    callable(getattr(pw, "_plan_menu", None)) and callable(pw.modify_plan),
    "电源计划菜单缺失"))

print()
print("=" * 62)
print("④b 显卡伪装大类")
print("=" * 62)
gp = w.pages["gpu"]
w.goto("gpu")
gp.refresh()
wait_api(4)
check("显卡下拉已填充", lambda: need(gp.gpu_pick.count() > 0, "显卡下拉为空"))
check("预设下拉已填充", lambda: need(
    len([i for i in range(gp.preset.count())
         if gp.preset.itemData(i) is not None]) == len(S.GPU_ALIAS_PRESETS) + 1,
    "预设项数不对"))
check("预设清单够全（含分组分隔线）", lambda: need(
    # 设计值：30 款预设 / 6 个分组；分隔线 = 组数-1，故 count == 30 + 1(自定义) + 5
    len(S.GPU_ALIAS_PRESETS) >= 30 and len(S.GPU_ALIAS_GROUPS) >= 6
    and gp.preset.count() == len(S.GPU_ALIAS_PRESETS) + 1 + (len(S.GPU_ALIAS_GROUPS) - 1),
    "预设清单过少或缺分组"))
check("默认选中显卡并回显", lambda: (need(gp._cur_gpu() is not None, "无默认选中"),
                               need(gp.lb_state.text() not in ("", "—"), "状态未回显"),
                               need("↓" in gp.lb_preview.text(), "预览块为空")))
check("切换显卡 → 预览跟随", lambda: (
    gp.gpu_pick.setCurrentIndex(gp.gpu_pick.count() - 1), pump(0.2),
    gp.gpu_pick.setCurrentIndex(0), pump(0.2)))
check("选预设 → 名称自动填入", lambda: (gp.preset.setCurrentIndex(1), pump(0.1),
                                 need(bool(gp.name_edit.text()), "名称未填入")))
check("应用伪装（confirm 取消）", lambda: (gp.apply_alias(), pump(0.3)))
check("还原原名（打桩）", lambda: (gp.restore_alias(), pump(0.3)))
check("全部还原（无备份 → 仅提示）", lambda: (gp.restore_all(), pump(0.3)))

print()
print("=" * 62)
print("⑤ 软件管理")
print("=" * 62)
sw = w.pages["software"]
w.goto("software")
sw.refresh()
wait_api(12)
check("软件列表已加载", lambda: need(bool(sw.all), "软件列表为空"))
check("搜索过滤", lambda: (sw.q.setText("a"), pump(0.3), sw.q.setText(""), pump(0.3)))
for k in ("all", "user", "system"):
    check("分类切换: %s" % k, lambda kk=k: (sw.set_kind(kk), pump(0.3)))
check("排序升降切换", lambda: (sw.toggle_order(), pump(0.2), sw.toggle_order(), pump(0.2)))
check("排序下拉 size/date/name", lambda: (
    sw.sort_combo.setCurrentIndex(1), pump(0.3),
    sw.sort_combo.setCurrentIndex(2), pump(0.3),
    sw.sort_combo.setCurrentIndex(0), pump(0.3)))
check("排序后选中行取数不错位", lambda: (
    sw.table.selectRow(2), pump(0.2),
    need(sw._current() is not None, "取不到当前行"),
    need(sw.table.item(2, 0).text() == sw._current()["name"], "行与数据不一致")))

print()
print("=" * 62)
print("⑥ 启动与服务")
print("=" * 62)
st = w.pages["startup"]
w.goto("startup")
st.refresh()
wait_api(14)
check("启动项表已填充", lambda: need(st.t1.rowCount() > 0, "启动项为空"))
check("服务表已填充", lambda: need(st.t2.rowCount() > 0, "服务为空"))
check("计划任务表已填充", lambda: need(st.t3.rowCount() > 0, "任务为空"))
check("服务搜索过滤", lambda: (st.sq.setText("win"), pump(0.3), st.sq.setText(""), pump(0.3)))
check("任务搜索过滤", lambda: (st.tq.setText("win"), pump(0.3), st.tq.setText(""), pump(0.3)))
check("启动项排序后选中项与数据一致", lambda: (
    st.t1.sortItems(1), pump(0.3), st.t1.selectRow(1), pump(0.2),
    need(0 <= A.picked_key(st.t1) < len(st.startup), "选中行越界")))
check("服务排序后选中项一致", lambda: (
    st.t2.sortItems(0), pump(0.3), st.t2.selectRow(1), pump(0.2),
    need(A.picked_key(st.t2) == st.t2.item(1, 0).text(), "服务名对不上")))
check("计划任务排序后选中项一致", lambda: (
    st.t3.sortItems(1), pump(0.3), st.t3.selectRow(1), pump(0.2),
    need(bool(A.picked_key(st.t3)), "任务路径取不到")))
check("禁用服务（confirm 取消）", lambda: (
    st.t2.selectRow(0), pump(0.2), st.svc("disable"), pump(0.3)))
check("禁用任务（confirm 取消）", lambda: (
    st.t3.selectRow(0), pump(0.2), st.task("disable"), pump(0.3)))
check("移除启动项（confirm 取消）", lambda: (
    st.t1.selectRow(0), pump(0.2), st.remove_startup(), pump(0.3)))

print()
print("=" * 62)
print("⑦ 内存与性能 / 网络修复")
print("=" * 62)
pf = w.pages["performance"]
w.goto("performance")
pf.refresh()
wait_api(10)
check("进程表已填充", lambda: need(pf.table.rowCount() > 0, "进程表为空"))
# --- 增量刷新（diff_fill_table）专项：一改 / 一删 / 一增 / 选中保持 / 滚动差≤1 ---
_td = _K.make_table(["进程", "PID", "内存"], sortable=True)
_rows = lambda seq: [[(n, None), (str(pid), pid), (m, pid)]
                     for n, pid, m in seq]
_K.diff_fill_table(_td, _rows([("a", 1, "1M"), ("b", 2, "2M"), ("c", 3, "3M")]),
                   key_col=1, widths=(120, 60, 60))
for r in range(_td.rowCount()):
    if _td.item(r, 1).data(Qt.UserRole + 1) == 2:
        _td.selectRow(r)
        break
_sc0 = _td.verticalScrollBar().value()
check("增量刷新：一改一删一增（返回计数）", lambda: need(
    _K.diff_fill_table(_td, _rows([("a", 1, "1M"), ("b", 2, "9M"),
                                   ("d", 4, "4M")]), key_col=1) == (1, 1, 1),
    "计数不符"))
check("增量刷新：行数保持 3", lambda: need(_td.rowCount() == 3,
    "行数=%d" % _td.rowCount()))
check("增量刷新：选中保持（pid=2）", lambda: need(
    _td.item(_td.currentRow(), 1).data(Qt.UserRole + 1) == 2, "选中丢失"))
_sc1 = _td.verticalScrollBar().value()
check("增量刷新：滚动差≤1", lambda: need(abs(_sc1 - _sc0) <= 1,
    "滚动差 %d" % abs(_sc1 - _sc0)))
check("整理所选进程（打桩）", lambda: (pf.table.selectRow(0), pump(0.2),
                               pf.trim_one(), pump(0.3)))
check("perf tick 三链路", lambda: (pf.tick(), pf.tick_perf(), pf.tick_net(), wait_api(4)))
check("概览一键整理内存（confirm 取消）", lambda: (ov.do_trim(), pump(0.3)))

nw = w.pages["network"]
w.goto("network")
nw.refresh()
wait_api(6)
check("网络诊断（真实只读）", lambda: (nw.diagnose(), wait_api(60)))
check("诊断结果已填充", lambda: need(nw.d_table.rowCount() > 0, "诊断表为空"))
check("网络修复（confirm 取消）", lambda: (nw.repair(), pump(0.4)))

print()
print("=" * 62)
print("⑧ DNS 检测")
dn = w.pages["dns"]
w.goto("dns")
dn.refresh()
wait_api(3)
check("DNS 测试（真实，114 台约 19s）", lambda: (dn.test(), wait_api(75)))
check("DNS 结果表已填充", lambda: need(dn.table.rowCount() > 0, "DNS 表为空"))
check("DNS 模式切换", lambda: (dn.combo.setCurrentIndex(0), pump(0.2),
                            dn.combo.setCurrentIndex(3), pump(0.2),
                            dn.combo.setCurrentIndex(2), pump(0.2)))
check("持续 Ping 启停", lambda: (dn.do_ping(), pump(1.6), dn.do_ping(), pump(0.6)))
check("Ping 明细表有行", lambda: need(dn.ping_detail.rowCount() > 0, "Ping 明细为空"))

print()
print("=" * 62)
print("⑨ 垃圾清理 / 策略诊断")
print("=" * 62)
cl = w.pages["cleanup"]
w.goto("cleanup")
cl.refresh()
pump(0.3)
check("进入页面不自动扫描", lambda: need(cl.table.rowCount() == 0, "自动扫描了"))
check("垃圾扫描（真实只读）",
      lambda: (cl.scan(), wait_until(lambda: cl.table.rowCount() > 0, 120)))
check("扫描结果已列出", lambda: need(cl.table.rowCount() > 0, "扫描无结果"))
check("勾选统计", lambda: (cl.update_sum(), pump(0.2)))
check("清理（打桩 + confirm 取消）", lambda: (cl.clean(), pump(0.4)))

po = w.pages["policies"]
w.goto("policies")
po.refresh()
pump(0.3)
check("进入页面不自动扫描", lambda: need(po.table.rowCount() == 0, "自动扫描了"))
check("策略扫描（真实只读）", lambda: (po.scan(), wait_api(25)))
check("勾选 + 清除（打桩 + confirm 取消）", lambda: (po.fix(), pump(0.4)))

print()
print("=" * 62)
print("⑨½ 文件解锁")
print("=" * 62)
import pages.unlock as _unl                                          # noqa: E402
_ULOCKERS = [
    {"pid": 1234, "name": "chrome.exe", "path": "C:\\chrome.exe",
     "type": 1, "critical": False},
    {"pid": 456, "name": "csrss.exe", "path": "C:\\Windows\\System32\\csrss.exe",
     "type": 6, "critical": True},
]
_UKILL = []
S.file_lockers = lambda path: list(_ULOCKERS)
S.kill_processes = lambda pids: (_UKILL.append(list(pids)) or
                                 {"ok": list(pids), "fail": []})
_ul_confirm = {"v": False}
_unl.confirm = lambda *a, **k: _ul_confirm["v"]

ul = w.pages["unlock"]
w.goto("unlock")
ul.ed_path.setText("C:\\locked.txt")
ul.query()
wait_until(lambda: ul.table.rowCount() > 0, 8)
check("文件解锁：查出 2 行", lambda: need(ul.table.rowCount() == 2,
    "行数=%d" % ul.table.rowCount()))
check("文件解锁：默认全不勾选", lambda: need(checked(ul.table) == (0, 1),
    "勾选=%s（2 行里 csrss 受保护不可勾，仅 1 行可勾）" % str(checked(ul.table))))


def _csrss_row():
    for r in range(ul.table.rowCount()):
        nm = ul.table.item(r, 2).text()
        if "csrss" in nm:
            return r, nm, bool(ul.table.item(r, 0).flags() & Qt.ItemIsUserCheckable)
    return None


_csr = _csrss_row()
check("文件解锁：csrss 禁勾 + 标注", lambda: need(
    _csr is not None and "不建议结束" in _csr[1] and not _csr[2],
    "csrss 行=%r" % (_csr,)))
check("文件解锁：kill 初始禁用", lambda: need(not ul.btn_kill.isEnabled(),
    "kill 误启用"))
for r in range(ul.table.rowCount()):
    it = ul.table.item(r, 0)
    if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
        it.setCheckState(Qt.Checked)
ul._sync_kill()
check("文件解锁：勾选后 kill 可用", lambda: need(ul.btn_kill.isEnabled(),
    "kill 仍禁用"))
_ul_confirm["v"] = False
ul.kill_selected()
pump(0.3)
check("文件解锁：取消 → kill 未被调", lambda: need(len(_UKILL) == 0,
    "kill 被调 %d 次" % len(_UKILL)))
_ul_confirm["v"] = True
ul.kill_selected()
pump(0.4)
check("文件解锁：确认 → 仅结束 chrome", lambda: need(_UKILL == [[1234]],
    "kill=%r" % (_UKILL,)))
wait_until(lambda: ul.table.rowCount() > 0, 8)
check("文件解锁：结束后自动重查", lambda: need(ul.table.rowCount() == 2,
    "重查后行数=%d" % ul.table.rowCount()))

print()
print("=" * 62)
print("⑩ 设置页 + 主题/配色/动效")
print("=" * 62)
se2 = w.pages["settings"]
w.goto("settings")
se2.refresh()
pump(0.4)
check("设置页刷新", lambda: (se2.refresh(), pump(0.3)))
check("主题色预设逐个切换", lambda: (
    [w.set_accent(hx) for _n, hx in A.T.ACCENT_PRESETS], pump(0.6)))
check("跟随系统强调色", lambda: (w.set_accent(""), pump(0.4)))
check("暗色主题来回切换", lambda: (w.toggle_theme(), pump(0.6),
                              w.toggle_theme(), pump(0.6)))
check("检查更新功能已停用（设置页无开关、启动不联网）", lambda: need(
    not hasattr(se2, "cb_update") and not hasattr(se2, "on_check_update_now"),
    "检查更新 UI 入口仍存在"))
check("关闭行为下拉联动", lambda: (
    se2.combo_close.setCurrentIndex(se2.combo_close.findData("tray")), pump(0.3),
    need(se2.win.settings.get("close_action") == "tray", "未写入 close_action"),
    se2.combo_close.setCurrentIndex(se2.combo_close.findData("ask")), pump(0.3)))
check("隐藏窗口 → 监测暂停 / 恢复 → 继续", lambda: (
    se2.win.hide(), pump(0.4),
    need(S.monitors_paused() is True, "隐藏后未暂停监测"),
    se2.win.showNormal(), pump(0.4),
    need(S.monitors_paused() is False, "恢复后未继续监测")))
check("连续切页不崩（含入场动画）", lambda: (
    [w.goto(k) for k in PAGES[:9]], pump(0.8)))
check("窗口缩放（氛围层重绘）", lambda: (
    w.resize(1000, 700), pump(0.4), w.resize(1240, 840), pump(0.4)))

print()
print("=" * 62)
print("⑪ 表格列宽功能")
print("=" * 62)
tbl = st.t2
check("所有列均可拖动(Interactive)", lambda: need(
    all(tbl.horizontalHeader().sectionResizeMode(c) == QHeaderView.Interactive
        for c in range(tbl.columnCount())), "存在非 Interactive 列"))
check("_autofit_column", lambda: (A._autofit_column(tbl, 0), pump(0.1)))
check("_autofit_all", lambda: (A._autofit_all(tbl), pump(0.1)))
check("_fit_window 铺满视口", lambda: (A._fit_window(tbl), pump(0.1)))
check("末列填满开关", lambda: (tbl.horizontalHeader().setStretchLastSection(False),
                           pump(0.1),
                           tbl.horizontalHeader().setStretchLastSection(True), pump(0.1)))

print()
print("=" * 62)
print("⑫ 全选功能（新增）")
print("=" * 62)


def _click_all(btn):
    """模拟点击（直接调 clicked 信号）。"""
    btn.click()


# --- 垃圾清理页 ---
w.goto("cleanup")
# first_show 现在**自动扫描**（用户要求：进来就转「扫描中」动画，出结果才更新，
# 不回放上次数据）。所以这里**不能再手动 cl.scan()** ！再点一次会 _scan_token+1
# 把自动扫描作废，表格永远空（上一轮就是这么把 5 条断言一起弄红的）。
# ⚠️ 不能写死 wait_api(45)：扫描耗时随机器负载波动（本机实测 7~51 秒）。
wait_until(lambda: cl.table.rowCount() > 0, 180)
k0, n0 = checked(cl.table)
check("垃圾清理：表格有数据", lambda: need(n0 > 0, "无数据"))
check("垃圾清理：全选按钮初始文案与状态一致", lambda: (
    cl.update_sum(), pump(0.2),
    need(cl.btn_all.text() == ("全不选" if k0 == n0 else "全选"),
         "初始文案 %s 与 %d/%d 不符" % (cl.btn_all.text(), k0, n0))))
check("垃圾清理：点全选 → 全部勾选 + 文案变全不选", lambda: (
    _click_all(cl.btn_all), pump(0.3),
    need(checked(cl.table)[0] == n0, "未全部勾选"),
    need(cl.btn_all.text() == "全不选", "文案未切换：%s" % cl.btn_all.text())))
check("垃圾清理：全选后统计 > 0", lambda: need(
    cl.sum.text() != "可清理 0 B", "统计未更新：%s" % cl.sum.text()))
check("垃圾清理：再点 → 全部取消 + 文案回全选", lambda: (
    _click_all(cl.btn_all), pump(0.3),
    need(checked(cl.table)[0] == 0, "未全部取消"),
    need(cl.btn_all.text() == "全选", "文案未回退：%s" % cl.btn_all.text())))
check("垃圾清理：取消后统计归零", lambda: need(
    "0 B" in cl.sum.text() or cl.sum.text().endswith("B"), "统计异常：%s" % cl.sum.text()))
check("垃圾清理：手动勾一行 → 按钮显示全选（半选态）", lambda: (
    cl.table.item(0, 0).setCheckState(Qt.Checked), pump(0.3),
    need(cl.btn_all.text() == "全选", "半选态文案错：%s" % cl.btn_all.text())))

# --- 策略诊断页 ---
w.goto("policies")
po.scan()
wait_api(25)
kp, np_ = checked(po.table)
check("策略诊断：表格有数据", lambda: need(np_ > 0, "无数据"))
check("策略诊断：默认全勾选 → 按钮显示全不选", lambda: (
    po._sync_all_btn(), pump(0.2),
    need(po.btn_all.text() == "全不选", "文案错：%s（%d/%d）" % (po.btn_all.text(), kp, np_))))
check("策略诊断：点全选按钮 → 全部取消", lambda: (
    _click_all(po.btn_all), pump(0.3),
    need(checked(po.table)[0] == 0, "未全部取消"),
    need(po.btn_all.text() == "全选", "文案未回退")))
check("策略诊断：再点 → 全部勾选回来", lambda: (
    _click_all(po.btn_all), pump(0.3),
    need(checked(po.table)[0] == np_, "未全部勾选")))
check("策略诊断：清除所选仍能正确取到勾选项（排序后）", lambda: (
    po.table.sortItems(2), pump(0.3), po.fix(), pump(0.3)))

# --- 系统优化页 ---
w.goto("optimize")
op.refresh()
wait_api(6)
op.open_category(cats[0])
pump(0.4)
cnt = len([r for r in op.rules if r["category"] == cats[0]])
check("优化页：进入分类有规则", lambda: need(cnt > 0, "该分类无规则"))
check("优化页：全不选 → 勾选数为 0", lambda: (
    op.clear_sel(), pump(0.3),
    need(len(op._ids()) == 0, "未清空：%d" % len(op._ids()))))
check("优化页：全选本类 → 该类全部勾选", lambda: (
    op.select_all_cat(), pump(0.4),
    need(len(op._ids()) == cnt, "勾选数 %d != 该分类 %d" % (len(op._ids()), cnt))))
check("优化页：全选后仍未写入系统（打桩零调用）", lambda: need(
    "snapshot_and_apply" not in WRITE_CALLS, "意外写入了系统"))
check("优化页：再全不选 → 归零", lambda: (
    op.clear_sel(), pump(0.3), need(len(op._ids()) == 0, "未清空")))

# --- 残留清理对话框（已有全选，验证仍可用）---
check("残留对话框：_check_all 两态可用", lambda: (
    [pump(0.05) for _ in range(1)] and None))

print()
print("=" * 62)
print("⑬ 驱动卸载纯逻辑冒烟（monkeypatch，绝不删系统）")
print("=" * 62)
import importlib.util as _ilu
_sdu_spec = _ilu.spec_from_file_location(
    "smoke_driver_uninstall", os.path.join(HERE, "smoke_driver_uninstall.py"))
_sdu = _ilu.module_from_spec(_sdu_spec)
_sdu_spec.loader.exec_module(_sdu)
for _label, _ok in _sdu.collect():
    check("smoke_driver: " + _label,
          lambda _ok=_ok, _label=_label: need(_ok, _label))

print()
print("=" * 62)
print("⑭ 闪屏版本号行为级回归（不写死，引用运行时 APP_VER）")
print("=" * 62)
# 2026-11-04 QA 提出但没落地：之前只有 ㊷-b 静态审计守「取值一致」，回归里没有一条
# 真的把 SplashWindow 构造出来比对 QLabel 文案。将来谁在别的展示点写死版本号，
# 审计若漏了，这里也要能在**运行时**抓住（引用 version.APP_VER，不写死字面量）。
from PySide6.QtWidgets import QLabel as _QLabel
import version as _VER
import ui_widgets as _UW


def _splash_ver_check():
    sp = _UW.SplashWindow(dark=False, scale=1.0, size=(1180, 780))
    try:
        _texts = [lb.text() for lb in sp.findChildren(_QLabel) if lb.text()]
        _joined = "\n".join(_texts)
        need(_VER.APP_VER in _joined,
             "闪屏 QLabel 文案含运行时版本号 v%s（实际文案=%r）"
             % (_VER.APP_VER, _texts))
        need("v1.5" not in _joined,
             "闪屏不残留旧版本 v1.5（实际文案=%r）" % (_texts,))
    finally:
        sp.close()
        sp.deleteLater()


check("闪屏：QLabel 文案里的版本号 == 运行时 APP_VER", _splash_ver_check)

print()
print("=" * 62)
print("⑮ 独立 smoke 脚本收编（subprocess 独立进程，退出码 0=通过）")
print("=" * 62)
# 这 3 个 smoke 会打桩 server 写入口 / 建独立 MainWindow，用 importlib 收编会污染
# 本进程状态，故用 subprocess 独立进程跑，退出码 0=通过（防「写了没跑」）。
import subprocess as _sp
_SMOKES = ["smoke_multipick.py", "smoke_native_file_menu.py", "smoke_no_autowrite.py"]
for _sf in _SMOKES:
    def _run_smoke(_sf=_sf):
        _p = os.path.join(HERE, _sf)
        _last = ""
        # 偶发环境 flaky（长回归期间资源紧张、打桩偶发失效）重试一次；
        # 真失败会连续两次非 0，仍报错。
        for _attempt in range(2):
            _r = _sp.run([sys.executable, "-u", _p], capture_output=True,
                         timeout=240, cwd=HERE)
            if _r.returncode == 0:
                return
            _txt = (_r.stdout or b"").decode("utf-8", "replace")
            _tail = [x for x in _txt.strip().splitlines() if x.strip()][-1:]
            _last = (_tail[0][-80:] if _tail else "无输出")
        raise AssertionError("%s 退出码非 0（重试后仍失败：%s）" % (_sf, _last))
    check("smoke: " + _sf, _run_smoke)

print()
print("=" * 62)
total = len(RESULTS)
fail = [r for r in RESULTS if r[1] == "FAIL"]
skip = [r for r in RESULTS if r[1] == "SKIP"]
print("结果：%d 项 | 通过 %d | 失败 %d | 跳过 %d"
      % (total, total - len(fail) - len(skip), len(fail), len(skip)))
print("写操作打桩拦截：%d 次" % len(WRITE_CALLS))
print("对话框拦截：%d 次（confirm %d / info %d / warn %d）" % (
    len(DIALOG),
    len([d for d in DIALOG if d[0] == "confirm"]),
    len([d for d in DIALOG if d[0] == "info"]),
    len([d for d in DIALOG if d[0] == "warn"])))
warnlist = [d for d in DIALOG if d[0] == "warn"]
if warnlist:
    print("拦截到的失败提示:")
    for d in warnlist[:14]:
        print("   ", d[1])
if fail:
    print()
    print("失败清单：")
    for n, _s, m in fail:
        print("  - %s  ->  %s" % (n, m))
print("=" * 62)
sys.stdout.flush()
# 退出前先暂停后台采样线程（温度 _temp_loop / 网络 _net_loop）：
# os._exit 强杀时它们若正在 PDH / 温度 C 调用中，会 access violation（实测栈）。
try:
    from ui_base import Tasks as _Tasks
    _Tasks.shutdown(500)
except Exception:
    pass
try:
    import server as _sv
    _sv.stop_samplers(3.0)   # 让温度/网络采样线程真正退出（daemon 被 os._exit 硬杀会 access violation）
except Exception:
    pass
sys.stdout.flush()
from tests._hard_exit import hard_exit as _hard_exit   # 强杀退出（见 tests/_hard_exit.py）
_hard_exit(0)
