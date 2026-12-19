# -*- coding: utf-8 -*-
"""测试 / 工具脚本的收尾退出：优先**强杀**进程（不走 CRT / DLL 卸载）。

背景（2026-12-19 崩溃日志 `tests/_crash_smoke.log` / `_crash_audit.log`）：
测试脚本末尾原来用 `os._exit(0)` —— 在 Windows 上即 `_exit` → `ExitProcess`：
会通知所有 DLL 做 `DLL_PROCESS_DETACH`、跑 CRT atexit。而测试期间大量后台
线程还在跑（QThread 扫描、subprocess 读管道线程、PowerShell 子进程、
PDH/ctypes 调用），主线程一行 `os._exit(0)` 的同时它们还在 C 代码里 →
偶发 0xC0000005（退出瞬间崩）或挂住不返回（超时 124）。

改用 `TerminateProcess(GetCurrentProcess(), code)`：立即结束进程、不通知 DLL
卸载、不等其它线程 —— 保留退出码，彻底躲开退出竞态。测试都是只读/打桩，不需要
给 DLL 跑清理。

用法：
    from tests._hard_exit import hard_exit
    hard_exit(0)
"""
import os
import sys


def hard_exit(code=0):
    """立刻结束本进程（不带 DLL 卸载），退出码 = code。不返回。"""
    try:
        sys.stdout.flush()
    except Exception:
        pass
    try:
        sys.stderr.flush()
    except Exception:
        pass
    code = int(code) & 0xFFFFFFFF
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k32.TerminateProcess.restype = wintypes.BOOL
            k32.TerminateProcess(k32.GetCurrentProcess(), code)
        except Exception:
            pass
    # TerminateProcess 没成功（非 Windows / 调用失败）→ 退回 os._exit
    os._exit(code)
