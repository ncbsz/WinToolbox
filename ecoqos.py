# -*- coding: utf-8 -*-
"""效率模式（EcoQoS / Power Throttling）—— 读取与解除。

任务管理器里进程名前面那个**绿色叶子**就是它：Windows 11 用 EcoQoS 给进程降频省电，
代价是 CPU 优先级被压、响应变慢。这里提供「看谁被限了 + 一键解除」。

接口：
    # —— 进程级（立即生效）——
    ecoqos_scan()                 -> {"rows": [...], "total": n, "unreadable": n}
    ecoqos_state(pid)             -> (control, state) | None   # None = 读不到（三态）
    ecoqos_disable(pid)           -> (ok, err)
    ecoqos_disable_many(rows)     -> {"ok": n, "fail": [{"pid","exe","err"}], "total": n}

    # —— 系统级（写注册表，**重启后**生效）——
    throttling_off_state()        -> True / False / None
    throttling_off_set(on=True)   -> (ok, msg)

原理（Win32）：
    PROCESS_POWER_THROTTLING_STATE { Version=1, ControlMask=EXECUTION_SPEED, StateMask }
      · StateMask 有 EXECUTION_SPEED → 该进程**处于**效率模式
      · 置 StateMask=0               → **解除**（ControlMask 保持声明"我要管这一项"）
    Get/SetProcessInformation(h, ProcessPowerThrottling=4, &state, sizeof)
    权限：读用 PROCESS_QUERY_LIMITED_INFORMATION；写还要 PROCESS_SET_INFORMATION。

⚠️ 进程级只改「这一个开关」、不碰电源计划；系统级只写 PowerThrottlingOff 一个 DWORD。
   两者都**不涉及任何服务** —— Windows 没有"效率模式服务"，它由内核调度器 + 电源
   管理器实现，动服务只会制造别的问题。
"""
import ctypes
import ctypes.wintypes as wt
import winreg

from services.guard import is_protected

__all__ = ["ecoqos_scan", "ecoqos_disable", "ecoqos_disable_many", "ecoqos_state",
           "throttling_off_state", "throttling_off_set"]

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_SET_INFORMATION = 0x0200
_PROCESS_POWER_THROTTLING = 4            # _PROCESS_INFORMATION_CLASS
_TH32CS_SNAPPROCESS = 0x00000002
_MAX_PATH = 260

_PT_CURRENT_VERSION = 1
_PT_EXECUTION_SPEED = 0x1                # PROCESS_POWER_THROTTLING_EXECUTION_SPEED
_PT_IGNORE_TIMER_RESOLUTION = 0x4        # 有些进程会连这一项一起开（state 显示 0x5）


class _PTS(ctypes.Structure):
    _fields_ = [("Version", wt.DWORD),
                ("ControlMask", wt.DWORD),
                ("StateMask", wt.DWORD)]


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD),
                ("cntUsage", wt.DWORD),
                ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wt.DWORD),
                ("szExeFile", wt.WCHAR * _MAX_PATH)]


# ⚠️ ctypes 裸调 Win32 必须声明 argtypes/restype：不声明时 64 位句柄会被截成 32 位
_k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.OpenProcess.restype = wt.HANDLE
_k32.CloseHandle.argtypes = [wt.HANDLE]
_k32.CloseHandle.restype = wt.BOOL
_k32.GetProcessInformation.argtypes = [wt.HANDLE, ctypes.c_int,
                                       ctypes.c_void_p, wt.DWORD]
_k32.GetProcessInformation.restype = wt.BOOL
_k32.SetProcessInformation.argtypes = [wt.HANDLE, ctypes.c_int,
                                       ctypes.c_void_p, wt.DWORD]
_k32.SetProcessInformation.restype = wt.BOOL
_k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
_k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
_k32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
_k32.Process32FirstW.restype = wt.BOOL
_k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
_k32.Process32NextW.restype = wt.BOOL


def _enum_procs():
    """[(pid, exe)] —— Toolhelp 快照拿名字，不需要打开进程。"""
    snap = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    invalid = ctypes.c_void_p(-1).value
    if not snap or snap == invalid:
        return []
    out = []
    try:
        e = _PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out.append((int(e.th32ProcessID), e.szExeFile or ""))
            ok = _k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        _k32.CloseHandle(snap)
    return out


def ecoqos_state(pid):
    """读某进程的 (ControlMask, StateMask)；读不到返回 None（**不要**当成"没开"）。"""
    try:
        h = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return None
        try:
            st = _PTS()
            st.Version = _PT_CURRENT_VERSION
            if not _k32.GetProcessInformation(h, _PROCESS_POWER_THROTTLING,
                                              ctypes.byref(st), ctypes.sizeof(st)):
                return None
            return int(st.ControlMask), int(st.StateMask)
        finally:
            _k32.CloseHandle(h)
    except Exception:
        return None


def is_eco(control, state):
    """这份状态算不算"处于效率模式"。"""
    return bool(control & _PT_EXECUTION_SPEED) and bool(state & _PT_EXECUTION_SPEED)


def ecoqos_scan():
    """扫描处于效率模式的进程。

    返回 `[{"pid","exe","control","state"}]`，按 exe 名排序。
    同时把「读不到状态」的数量放在结果字典的 `_unreadable` 里 —— 那是**权限/进程已退出**，
    不是"没开效率模式"，界面上要能区分（铁律：失败≠没有）。
    """
    rows, unreadable = [], 0
    for pid, exe in _enum_procs():
        st = ecoqos_state(pid)
        if st is None:
            unreadable += 1
            continue
        ctrl, stat = st
        if not is_eco(ctrl, stat):
            continue
        rows.append({"pid": pid, "exe": exe or "(未知)",
                     "control": ctrl, "state": stat,
                     "timer_res": bool(ctrl & _PT_IGNORE_TIMER_RESOLUTION)})
    rows.sort(key=lambda r: (r["exe"].lower(), r["pid"]))
    return {"rows": rows, "total": len(rows), "unreadable": unreadable}


def ecoqos_disable(pid):
    """解除指定进程的效率模式。返回 (ok, err)。"""
    try:
        h = _k32.OpenProcess(_PROCESS_SET_INFORMATION |
                             _PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return False, "打不开进程（需要管理员权限，或进程已退出）err=%d" % \
                ctypes.get_last_error()
        try:
            st = _PTS()
            st.Version = _PT_CURRENT_VERSION
            st.ControlMask = _PT_EXECUTION_SPEED     # 声明"这一项归我管"
            st.StateMask = 0                          # 0 = 关掉执行速度限制
            ok = _k32.SetProcessInformation(h, _PROCESS_POWER_THROTTLING,
                                            ctypes.byref(st), ctypes.sizeof(st))
            if not ok:
                return False, "SetProcessInformation 失败 err=%d" % \
                    ctypes.get_last_error()
            return True, ""
        finally:
            _k32.CloseHandle(h)
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def ecoqos_disable_many(rows):
    """批量解除。`rows` 是 ecoqos_scan() 的 rows（或任何含 pid/exe 的 dict 列表）。

    逐项上报结果。系统关键进程（services.guard.PROTECTED_PROCS）**直接跳过**
    计入 protected，不尝试写 —— 必须能说清是哪几个、为什么。
    """
    ok_n, fail, protected = 0, [], []
    for r in rows or []:
        pid = r.get("pid")
        exe = r.get("exe") or ""
        if not pid:
            continue
        if is_protected(exe):
            protected.append(exe)
            continue
        ok, err = ecoqos_disable(pid)
        if ok:
            ok_n += 1
        else:
            fail.append({"pid": pid, "exe": exe, "err": err})
    return {"ok": ok_n, "fail": fail, "total": len(rows or []),
            "protected": protected}


# --------------------------------------------------------------------------
# 系统级：全局关掉电源节流（写注册表，**重启后**才由内核重新读取生效）
#
# 进程级的解除是「立即见效但只对当前这一次」—— 进程重启、或系统重新评估后，
# 叶子还会回来。要"以后再也不会被限"，得关掉全局开关：
#     HKLM\SYSTEM\CurrentControlSet\Control\Power\PowerThrottling
#         PowerThrottlingOff = 1   (REG_DWORD)
# 这是 Windows 自己提供的总开关，不涉及任何服务（也没有"效率模式服务"可停 ——
# 它由内核调度器 + 电源管理器实现，动服务只会造成别的问题）。
# --------------------------------------------------------------------------
_PT_KEY = r"SYSTEM\CurrentControlSet\Control\Power\PowerThrottling"
_PT_VALUE = "PowerThrottlingOff"


def throttling_off_state():
    """读全局开关：True=已关闭节流 / False=未关闭 / None=读不到（三态）。"""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _PT_KEY, 0, winreg.KEY_READ) as k:
            v, _t = winreg.QueryValueEx(k, _PT_VALUE)
            return int(v) == 1
    except FileNotFoundError:
        return False          # 键或值不存在 = 没关（这是"确定的没关"，不是读不到）
    except OSError:
        return None


def throttling_off_set(on=True):
    """写全局开关。返回 (ok, msg)。

    `on=True` → 关闭电源节流（写 1）；`on=False` → 恢复默认（写 0，不删键，
    这样"撤销"也能被回读复核）。
    """
    try:
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, _PT_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, _PT_VALUE, 0, winreg.REG_DWORD, 1 if on else 0)
    except PermissionError:
        return False, "需要管理员权限才能改 HKLM"
    except OSError as e:
        return False, "写注册表失败：%s" % e
    # 铁律：写完必须回读复核，别只信 SetValueEx 没抛异常
    back = throttling_off_state()
    if back is None:
        return False, "已写入但回读失败（读不到当前值）"
    if bool(back) != bool(on):
        return False, "已写入但回读不一致（期望 %s，实际 %s）" % (on, back)
    return True, ("已关闭全局电源节流，**重启后生效**" if on else "已恢复全局电源节流默认")
