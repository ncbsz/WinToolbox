# -*- coding: utf-8 -*-
"""系统关键进程白名单护栏（纯逻辑，零副作用）。

所有会「结束进程 / 改进程优先级 / 绑核」的执行入口，在动手前都要先过一遍
:func:`is_protected`：命中即跳过，并如实提示「xxx 是系统关键进程，已跳过保护」。

这不是用户可开关的功能，而是**纯护栏** —— 防止工具误伤系统关键进程
（结束它们轻则桌面卡死、重则系统蓝屏 / 直接重启）。
"""

# 系统关键进程名集合（统一小写）。只存文件名，不带路径。
#
# 覆盖五类：
#   1. 会话 / 内核基础：csrss、winlogon、lsass、services、smss、wininit、svchost
#   2. 系统级占位进程（任务管理器里 PID 0 / 4 显示的名字）：
#      System、System Idle Process、Registry、Memory Compression
#   3. 桌面与任务宿主：taskhostw、dwm、explorer、conhost、sihost、taskhost
#   4. 安全软件核心：msmpeng（Windows Defender 反恶意软件服务进程）
#   5. 系统服务 / 驱动宿主（多为 PPL 受保护，OpenProcess 必然失败，
#      且绑核 / 改优先级 / 释放工作集对它们无意义甚至有风险）：
#      wudfhost（用户态驱动宿主）、fontdrvhost（字体驱动宿主）、
#      audiodg（音频隔离）、dllhost（COM 代理）、spoolsv（打印后台）、
#      runtimebroker（运行时代理）、xboxservice（Xbox 服务）
PROTECTED_PROCS = frozenset({
    "csrss.exe",
    "winlogon.exe",
    "lsass.exe",
    "services.exe",
    "smss.exe",
    "wininit.exe",
    "svchost.exe",
    "system",
    "system idle process",
    "registry",
    "memory compression",
    "taskhostw.exe",
    "taskhost.exe",
    "dwm.exe",
    "explorer.exe",
    "conhost.exe",
    "sihost.exe",
    "msmpeng.exe",
    "wudfhost.exe",
    "fontdrvhost.exe",
    "audiodg.exe",
    "dllhost.exe",
    "spoolsv.exe",
    "runtimebroker.exe",
    "xboxservice.exe",
})


def is_protected(name):
    """判断进程名是否命中系统关键进程白名单。

    Args:
        name: 进程名（可带完整路径；内部只取 basename，大小写不敏感）。

    Returns:
        bool: True 表示应跳过（受保护）；False 表示可以继续操作。
    """
    if not name:
        return False
    base = str(name).strip().lower()
    # 传入可能是完整路径（如 C:\\Windows\\System32\\csrss.exe），
    # 只比较文件名部分，与列表里的 `xxx.exe` 对齐。
    base = base.replace("\\", "/").rsplit("/", 1)[-1]
    return base in PROTECTED_PROCS
