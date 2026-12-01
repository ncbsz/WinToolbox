# -*- coding: utf-8 -*-
"""software 只读查询。
"""

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
"""
import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from urllib.parse import urlparse, parse_qs, unquote

try:
    import winreg
except ImportError:
    winreg = None

from services._win import (
    _CHILD_SEM,
    run,
    _PS_PREFIX,
    ps,
    _bad_handle,
    _SC_MANAGER_CONNECT,
    _SERVICE_QUERY_STATUS,
    _SERVICE_STATUS_PROCESS,
    _advapi,
    _INVALID_HANDLE,
)

from services._pure import (
    _SYS_NAME_HINTS,
    _app_kind,
    _cn_date_to_yyyymmdd,
)


# software / startup / services
UNINSTALL_ROOTS = [
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_64KEY if winreg else 0),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall", 0),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", 0),
]


_SOFTWARE_CACHE = {"data": None}


_KB_RE = re.compile(r"(KB\d{5,7}|\bUpdate for\b|Security Update|Hotfix|"
                    r"更新程序|更新包|安全更新)", re.I)


def _uninst_exe_missing(uninst, quiet):
    """卸载命令指向的 exe 是否**已不存在**（这类条目卸不掉，本质是残留）。

    只判「绝对路径 + 文件不存在」这一种确定情况：
    - msiexec（MSI）交给系统，不判
    - 相对命令 / PATH 里的命令，不判
    宁可漏判，绝不误标 —— 标错了用户会以为好好的程序卸不掉。
    """
    cmd = (uninst or quiet or "").strip()
    if not cmd or "msiexec" in cmd.lower():
        return False
    try:
        exe, _args = parse_uninstall_cmd(cmd)
    except Exception:                                       # noqa: BLE001
        return False
    if not exe or not os.path.isabs(exe):
        return False
    try:
        return not os.path.exists(exe)
    except OSError:
        return False


def list_software(force=False):
    """枚举已安装程序（带内存缓存：二次调用秒返回；force=True 强制重读）。
    """
    if not force and _SOFTWARE_CACHE["data"] is not None:
        return _SOFTWARE_CACHE["data"]
    out = []
    if winreg is None:
        return out
    for hive, sub, flag in UNINSTALL_ROOTS:
        root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | flag) as k:
                n = winreg.QueryInfoKey(k)[0]
                for i in range(n):
                    try:
                        name = winreg.EnumKey(k, i)
                        with winreg.OpenKey(k, name) as sk:
                            def q(v, default=""):
                                try:
                                    return winreg.QueryValueEx(sk, v)[0]
                                except OSError:
                                    return default
                            dn = q("DisplayName")
                            if not dn or dn.startswith("${{") or dn.startswith("${"):
                                continue      # NVIDIA 等未解析的 ARP 变量名，不是真名字
                            pub = q("Publisher") or ""
                            # 系统组件不再跳过：标记成 system，交给 UI 分类显示
                            out.append({
                                "key": hive + "\\" + sub + "\\" + name,
                                "name": dn,
                                "version": q("DisplayVersion"),
                                "publisher": pub,
                                "size": q("EstimatedSize", 0),
                                "date": q("InstallDate"),
                                "uninstall": q("UninstallString"),
                                "quiet": q("QuietUninstallString"),
                                "location": q("InstallLocation"),
                                "icon": q("DisplayIcon"),
                                "modify": q("ModifyPath") or q("ModifyString"),
                                "url": (q("URLInfoAbout") or q("URLUpdateInfo")
                                        or q("HelpLink") or ""),
                                # 32/64 位：Wow6432Node 视图 = 32 位；HKLM 主视图 = 64 位；
                                # HKCU 的 ARP 项来源不确定，留空不标
                                "bit": ("32" if "WOW6432Node" in sub
                                        else ("64" if hive == "HKLM" else "")),
                                "kb": bool(_KB_RE.search(dn)),
                                # 卸载器是否已丢失：这类条目根本卸不掉（点卸载只会
                                # 报「文件不存在」），本质就是残留。提前标出来，用户
                                # 不用点一次才发现。
                                "uninstaller_missing": _uninst_exe_missing(
                                    q("UninstallString"),
                                    q("QuietUninstallString")),
                                "kind": _app_kind(dn, pub, q("SystemComponent", 0),
                                                  q("ParentKeyName")),
                            })
                    except OSError:
                        continue
        except FileNotFoundError:
            continue
    seen = set()
    uniq = []
    for it in out:
        sig = (it["name"], it["version"], it["publisher"])
        if sig in seen:
            continue
        seen.add(sig)
        uniq.append(it)
    uniq.sort(key=lambda x: x["name"].lower())
    _SOFTWARE_CACHE["data"] = uniq          # 缓存：分类/排序/搜索不再重读注册表
    return uniq


# 已安装的 Windows 更新补丁
#
# ⚠️ 为什么不能靠 ARP 名单：Win10 累积更新早已搬离「应用和功能」，
#    本机 350 条 ARP 里带 KB 号的**一条都没有**，靠名字正则永远筛不出东西
#    （表现为「更新补丁」分类永远空白，但权限其实是好的）。
#
# 纯注册表拿不到：CBS\Packages 下RollupFix 包的 Source 值里也没有 KB 号。
_HOTFIX_CACHE = {"t": 0.0, "data": None}


_HOTFIX_TTL = 300          # 补丁列表很少变，缓存 5 分钟


_HF_DESC = {"Security Update": "安全更新", "Update": "更新",
            "Hotfix": "修补程序", "Service Pack": "服务包"}


def list_hotfix(force=False):
    """已安装的更新补丁：[{kb, name, desc, date, by}]，date 为 YYYYMMDD。
    """
    if not force and _HOTFIX_CACHE["data"] is not None and \
            time.time() - _HOTFIX_CACHE["t"] < _HOTFIX_TTL:
        return _HOTFIX_CACHE["data"]
    rows = []
    rc, out = ps("Get-HotFix | Select-Object HotFixID,Description,InstalledOn,InstalledBy "
                 "| Sort-Object InstalledOn -Descending | ConvertTo-Json -Compress",
                 timeout=90)
    if rc == 0 and out and out.strip():
        try:
            import json as _json
            data = _json.loads(out)
        except Exception:
            data = None
        if isinstance(data, dict):
            data = [data]                # 只有一条时 ConvertTo-Json 返回对象
        for d in (data or []):
            kb = str(d.get("HotFixID") or "").strip()
            if not kb:
                continue
            desc = str(d.get("Description") or "").strip()
            dt = d.get("InstalledOn")
            if isinstance(dt, dict):
                dt = dt.get("DateTime") or ""
            rows.append({"kb": kb, "desc": desc,
                         "name": "%s %s" % (kb, _HF_DESC.get(desc, desc)),
                         "date": _cn_date_to_yyyymmdd(str(dt or "")),
                         "by": str(d.get("InstalledBy") or "")})
    _HOTFIX_CACHE["t"] = time.time()
    _HOTFIX_CACHE["data"] = rows
    return rows


STARTUP_LOCATIONS = [
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"),
]


def parse_uninstall_cmd(cmd):
    """解析 UninstallString → (exe, args_str)：展开环境变量、剥离外层引号，
    无引号时按 `.exe/.com/.bat/.cmd` 边界切分（路径本身可能含空格）。"""
    s = os.path.expandvars((cmd or "").strip())
    if not s:
        return "", ""
    if s.startswith('"'):
        end = s.find('"', 1)
        if end > 0:
            return s[1:end], s[end + 1:].strip()
        return s[1:].strip(), ""
    m = re.search(r"\.(?:exe|com|bat|cmd)(?=\s|$)", s, re.I)
    if m:
        return s[:m.end()], s[m.end():].strip()
    return s, ""


def _exe_from_path(cmd):
    """从命令行 / 路径里提取可执行文件路径（供 UI 显示图标）。"""
    c = (cmd or "").strip()
    if not c:
        return ""
    if c.startswith('"'):
        end = c.find('"', 1)
        p = c[1:end] if end > 0 else c.strip('"')
    else:
        p = c.split(" ")[0]
    p = os.path.expandvars(p).strip().strip('"')
    return p if os.path.isfile(p) else ""


# 开机启动项：启用/禁用状态、发布者、以及「定位」需要的辅助信息
#
# Windows 任务管理器的「禁用」**不删除** Run 值，而是在
# 下写一条 12 字节记录：首字节最低位 = 1 表示已禁用，后 8 字节是时间戳。
# 读它 → 能把「以前禁用过的项」也一起列出来；写它 → 就是启用/禁用。
_APPR_KEYS = {
    "run": r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run",
    "run32": r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run32",
    "folder": r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder",
}


# 来源子键 → StartupApproved 里的对应位置（RunOnce 不受任务管理器管理）
_APPR_KIND = {
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run": "run",
    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run": "run32",
}


_PUB_CACHE = {}

# 按需加载的 DLL 句柄缓存：必须先初始化为 None。
# ⚠️ 曾漏掉这条 —— `_ver_dll()` / `resolve_indirect()` 里 `if _X is None` 会在
# 首次调用时 NameError，又被 try/except 吞掉 → file_publisher 恒返回 ""、
# service_detail 的 MUI 间接字符串恒不展开（2026-11 实测定位）。
_VER_DLL = None
_SHLWAPI = None


def _approved_state(kind, name):
    """True=已启用 / False=已禁用 / None=没有记录（按启用算）。"""
    if winreg is None or not kind or not name:
        return None
    sub = _APPR_KEYS.get(kind)
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ) as k:
                data, _t = winreg.QueryValueEx(k, name)
        except OSError:
            continue
        if isinstance(data, (bytes, bytearray)) and data:
            return not (int(data[0]) & 1)
    return None


def _ver_dll():
    """version.dll（文件版本资源）：按需初始化一次，签名一次写全。"""
    global _VER_DLL
    if _VER_DLL is None:
        d = ctypes.WinDLL("version", use_last_error=True)
        d.GetFileVersionInfoSizeW.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.DWORD)]
        d.GetFileVersionInfoSizeW.restype = wt.DWORD
        d.GetFileVersionInfoW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p]
        d.GetFileVersionInfoW.restype = wt.BOOL
        d.VerQueryValueW.argtypes = [ctypes.c_void_p, wt.LPCWSTR,
                                     ctypes.POINTER(ctypes.c_void_p),
                                     ctypes.POINTER(ctypes.c_uint)]
        d.VerQueryValueW.restype = wt.BOOL
        _VER_DLL = d
    return _VER_DLL


def file_publisher(path):
    """读文件版本资源里的「公司名」（任务管理器里的「发布者」列），取不到返回 ""。"""
    key = os.path.normcase(path or "")
    if key in _PUB_CACHE:
        return _PUB_CACHE[key]
    val = ""
    if key and os.path.isfile(path):
        try:
            ver = _ver_dll()
            size = ver.GetFileVersionInfoSizeW(path, None)
            if size:
                buf = ctypes.create_string_buffer(size)
                if ver.GetFileVersionInfoW(path, 0, size, buf):
                    ptr = ctypes.c_void_p()
                    ln = ctypes.c_uint()
                    if (ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation",
                                           ctypes.byref(ptr), ctypes.byref(ln))
                            and ln.value >= 4):
                        lang, cp = struct.unpack("<HH", ctypes.string_at(ptr, 4))
                        for field in ("CompanyName", "ProductName"):
                            sub = "\\StringFileInfo\\%04x%04x\\%s" % (lang, cp, field)
                            p2 = ctypes.c_void_p()
                            l2 = ctypes.c_uint()
                            if (ver.VerQueryValueW(buf, sub, ctypes.byref(p2),
                                                   ctypes.byref(l2)) and l2.value):
                                txt = ctypes.wstring_at(p2, l2.value)
                                # VerQueryValue 返回的长度含结尾 NUL，split 掉避免带上 \x00
                                txt = (txt.split("\x00", 1)[0] or "").strip()
                                if txt:
                                    val = txt
                                    break
        except Exception:
            val = ""
    _PUB_CACHE[key] = val
    return val


_SVC_REG_CACHE = {"t": 0.0, "rows": []}


_SVC_REG_LOCK = threading.Lock()


def services_registry():
    """只读注册表枚举 Win32 服务（比 CIM 快一个数量级），供「定位服务」用。
    """
    with _SVC_REG_LOCK:
        if _SVC_REG_CACHE["rows"] and time.time() - _SVC_REG_CACHE["t"] < 60:
            return _SVC_REG_CACHE["rows"]
    rows = []
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SYSTEM\CurrentControlSet\Services") as root:
                n = winreg.QueryInfoKey(root)[0]
                for i in range(n):
                    try:
                        nm = winreg.EnumKey(root, i)
                    except OSError:
                        continue
                    try:
                        with winreg.OpenKey(root, nm) as k:
                            def _g(v, _k=k):
                                try:
                                    return winreg.QueryValueEx(_k, v)[0]
                                except OSError:
                                    return None
                            typ = _g("Type")
                            if typ is None or not (int(typ) & 0x30):
                                continue        # 只要 Win32 服务（0x10/0x20），跳过内核驱动
                            dep = _g("DependOnService") or []
                            if isinstance(dep, str):
                                dep = [dep]
                            rows.append({"name": nm,
                                         "display": str(_g("DisplayName") or ""),
                                         "desc": str(_g("Description") or ""),
                                         "img": str(_g("ImagePath") or ""),
                                         "account": str(_g("ObjectName") or ""),
                                         "start": int(_g("Start") if _g("Start") is not None else 3),
                                         "type": int(typ),
                                         "depend": [str(d) for d in dep]})
                    except (OSError, ValueError, TypeError):
                        continue
        except OSError:
            rows = []
    with _SVC_REG_LOCK:
        _SVC_REG_CACHE["t"] = time.time()
        _SVC_REG_CACHE["rows"] = rows
    return rows


def service_reverse_deps():
    """反向依赖表：{服务名小写: [依赖它的服务名…]}。
    """
    rev = {}
    try:
        rows = services_registry()
    except Exception:
        return rev
    for r in rows or []:
        _n = str(r.get("name") or "")
        if not _n:
            continue
        for d in (r.get("depend") or []):
            if not d:
                continue
            rev.setdefault(str(d).lower(), []).append(_n)
    return rev


_SVC_START_NAMES = {0: "启动引导", 1: "系统加载", 2: "自动", 3: "手动", 4: "已禁用"}


def resolve_indirect(s):
    """把 `@文件,-资源号` 形式的**间接字符串**翻成真实文本（翻不了就原样返回）。
    """
    if not s or not s.startswith("@"):
        return s
    global _SHLWAPI
    try:
        if _SHLWAPI is None:
            d = ctypes.WinDLL("shlwapi", use_last_error=True)
            d.SHLoadIndirectString.argtypes = [wt.LPCWSTR, wt.LPWSTR, wt.UINT,
                                               ctypes.c_void_p]
            d.SHLoadIndirectString.restype = ctypes.c_long
            _SHLWAPI = d
        buf = ctypes.create_unicode_buffer(1024)
        if _SHLWAPI.SHLoadIndirectString(s, buf, 1024, None) == 0 and buf.value.strip():
            return buf.value.strip()
    except Exception:
        pass
    return s


def service_detail(name):
    """服务的只读详情：注册表信息 + 依赖关系 + 当前运行状态。
    """
    nm = (name or "").strip()
    if not nm:
        return {}
    row = next((s for s in services_registry()
                if s["name"].lower() == nm.lower()), None)
    if row is None:
        return {}
    out = dict(row)
    out["status"] = service_status(row["name"])
    out["state_text"] = service_state_text(row["name"]) or "无法读取"
    out["start_text"] = _SVC_START_NAMES.get(int(row.get("start") or 3), "未知")
    out["type_text"] = "共享进程（svchost）" if (int(row.get("type") or 0) & 0x20) \
        else "独立进程"
    low = nm.lower()
    # ⚠️ 三态：读不到服务清单时给 None，不能给 []。[] 表示「确认没有服务依赖它」，
    # 用它顶替读失败会让用户以为停掉这个服务是安全的。
    try:
        all_svc = services_registry() or []
    except Exception:
        all_svc = None
    if all_svc:
        out["dependents"] = [s["name"] for s in all_svc
                             if low in [d.lower() for d in (s.get("depend") or [])]]
    else:
        out["dependents"] = None
    # DisplayName / Description 多为间接字符串（@文件,-资源号），翻成人话再给界面
    out["display_text"] = resolve_indirect(out.get("display") or "")
    out["desc_text"] = resolve_indirect(out.get("desc") or "")
    return out


def find_service_for(name, exe=""):
    """给一个启动项找它对应的服务名，找不到返回 ""。
    """
    nm = (name or "").strip().lower()
    base = nm[:-4] if nm.endswith(".exe") else nm
    exe_l = os.path.normcase(exe or "").strip().strip('"')
    shared_host = os.path.basename(exe_l) in ("svchost.exe", "rundll32.exe", "dllhost.exe")
    exact, by_exe = [], []
    for s in services_registry():
        if nm and nm in (s["name"].lower(), s["display"].lower()):
            exact.append(s)
            continue
        if base and base == s["name"].lower():
            exact.append(s)
            continue
        if exe_l and s.get("img") and not shared_host:
            raw = os.path.normcase(str(s["img"]).strip().strip('"'))
            if raw.startswith(exe_l):
                by_exe.append(s)
    if exact:
        return exact[0]["name"]
    if len(by_exe) == 1:
        return by_exe[0]["name"]
    return ""


_SVC_STATE_TEXT = {1: "已停止", 2: "正在启动", 3: "正在停止", 4: "运行中",
                   5: "正在继续", 6: "正在暂停", 7: "已暂停"}


def service_state(name):
    """服务当前状态码（1 停止 / 2 启动中 / 3 停止中 / 4 运行 / 7 暂停），失败 None。"""
    if not name:
        return None
    d = _advapi()
    hscm = d.OpenSCManagerW(None, None, _SC_MANAGER_CONNECT)
    if _bad_handle(hscm):
        return None
    try:
        hs = d.OpenServiceW(hscm, str(name), _SERVICE_QUERY_STATUS)
        if _bad_handle(hs):
            return None
        try:
            buf = _SERVICE_STATUS_PROCESS()
            need = wt.DWORD()
            if not d.QueryServiceStatusEx(hs, 0, ctypes.byref(buf),
                                          ctypes.sizeof(buf), ctypes.byref(need)):
                return None
            return int(buf.dwCurrentState)
        finally:
            d.CloseServiceHandle(hs)
    finally:
        d.CloseServiceHandle(hscm)


def service_state_text(name):
    """服务状态的文字形式（查不到返回空串）。"""
    st = service_state(name)
    return _SVC_STATE_TEXT.get(st, "未知") if st is not None else ""


# UWP / 商店应用（先列清单、手动勾选，再逐个卸载）
#
# 为什么不做一键全删：那会连「商店 / winget
# 宿主 / 开始菜单宿主 / 运行时框架」一起卸载，删完开始菜单与搜索就废了。
# 这里改成：列清单 → 手动勾选 → 列出来确认 → 逐个卸载 → 回读复核。
# 下面这些包绝对动不得（删了会直接坏掉商店 / 开始菜单 / 搜索 / 运行时）
UWP_PROTECTED = (
    "Microsoft.WindowsStore",
    "Microsoft.DesktopAppInstaller",          # winget 本体
    "Microsoft.Windows.ShellExperienceHost",
    "Microsoft.Windows.StartMenuExperienceHost",
    "Microsoft.Windows.CloudExperienceHost",
    "Microsoft.Windows.Search",
    "Microsoft.Windows.Cortana",
    "MicrosoftWindows.Client",                # Win11 外壳（CBS / WebExperience）
    "Microsoft.AAD.BrokerPlugin",
    "Microsoft.AccountsControl",
    "Microsoft.UI.Xaml",
    "Microsoft.VCLibs",
    "Microsoft.NET.Native",
    "Microsoft.WindowsAppRuntime",
    "Microsoft.Services.Store.Engagement",
    "Microsoft.StorePurchaseApp",
    "Microsoft.Windows.SecureAssessmentBrowser",
    "Microsoft.Windows.ParentalControls",
    "Microsoft.Windows.SecHealthUI",
    "Microsoft.Win32WebViewHost",
)


_UWP_CACHE = {"t": 0.0, "rows": []}


_UWP_LOCK = threading.Lock()


_UWP_TTL = 120


def _uwp_protected(name):
    low = (name or "").strip().lower()
    return any(low == p.lower() or low.startswith(p.lower() + ".")
               for p in UWP_PROTECTED)


def list_uwp_apps(force=False):
    """列出当前用户的 UWP / 商店应用。
    """
    with _UWP_LOCK:
        if not force and _UWP_CACHE["rows"] and time.time() - _UWP_CACHE["t"] < _UWP_TTL:
            return _UWP_CACHE["rows"]
    friendly = {}
    try:
        _rc, out = ps("Get-StartApps | ForEach-Object { '{0}|||{1}' -f $_.Name,$_.AppID }",
                      timeout=90)
        for line in (out or "").splitlines():
            parts = line.strip().split("|||")
            if len(parts) >= 2 and "!" in parts[1]:
                fam = parts[1].split("!", 1)[0].strip()
                if fam and fam not in friendly:
                    friendly[fam] = parts[0].strip()
    except Exception:
        pass
    script = ("Get-AppxPackage | ForEach-Object { "
              "'{0}|||{1}|||{2}|||{3}|||{4}|||{5}|||{6}|||{7}' -f "
              "$_.Name,$_.PackageFullName,$_.PackageFamilyName,$_.Version,$_.Publisher,"
              "$_.InstallLocation,[int]($_.IsFramework -eq $true),"
              "[int]($_.NonRemovable -eq $true) }")
    rc, out = ps(script, timeout=180)
    rows = []
    for line in (out or "").splitlines():
        p = [x.strip() for x in line.strip().split("|||")]
        if len(p) < 8 or not p[0]:
            continue
        pub = p[4]
        rows.append({
            "name": p[0], "full": p[1], "family": p[2], "version": p[3],
            "publisher": (pub.split(",")[0].replace("CN=", "").strip() or pub),
            "publisher_raw": pub, "location": p[5],
            "framework": p[6] == "1", "non_removable": p[7] == "1",
            "title": friendly.get(p[2]) or p[0],
            "protected": _uwp_protected(p[0]) or p[7] == "1",
        })
    rows.sort(key=lambda x: (x["protected"], x["framework"], x["name"].lower()))
    with _UWP_LOCK:
        _UWP_CACHE["t"] = time.time()
        _UWP_CACHE["rows"] = rows
    return rows


def service_status(name):
    """查一个服务当前是不是在运行（True/False/None）。
    """
    st = service_state(name)
    return None if st is None else (st == 4)


def list_startup():
    """列出全部开机启动项（含已被禁用的）。
    """
    items = []
    if winreg is None:
        return items
    for hive, sub in STARTUP_LOCATIONS:
        root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
        kind = _APPR_KIND.get(sub)
        runonce = sub.lower().endswith("runonce")
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
                n = winreg.QueryInfoKey(k)[1]
                for i in range(n):
                    try:
                        nm, val, _ = winreg.EnumValue(k, i)
                    except OSError:
                        continue
                    exe = _exe_from_path(val)
                    state = None if runonce else _approved_state(kind, nm)
                    items.append({"hive": hive, "path": sub, "name": nm,
                                  "cmd": val, "exe": exe,
                                  "kind": "runonce" if runonce else kind,
                                  "enabled": True if state is None else state,
                                  "managed": not runonce, "folder": False,
                                  "publisher": file_publisher(exe),
                                  "service": find_service_for(nm, exe)})
        except FileNotFoundError:
            continue
    folders = [
        (os.path.join(os.environ.get("APPDATA", ""),
                      r"Microsoft\Windows\Start Menu\Programs\Startup"), "HKCU"),
        (os.path.join(os.environ.get("PROGRAMDATA", ""),
                      r"Microsoft\Windows\Start Menu\Programs\Startup"), "HKLM"),
    ]
    for fd, fhive in folders:
        if not os.path.isdir(fd):
            continue
        for f in os.listdir(fd):
            full = os.path.join(fd, f)
            state = _approved_state("folder", f)
            items.append({"hive": fhive, "path": fd, "name": f,
                          "cmd": full, "exe": full if os.path.isfile(full) else "",
                          "kind": "folder", "managed": True, "folder": True,
                          "enabled": True if state is None else state,
                          "publisher": file_publisher(full),
                          "service": find_service_for(os.path.splitext(f)[0], full)})
    return items


def list_services():
    """Single CIM query — much faster than one Get-CimInstance per service."""
    rc, out = ps("Get-CimInstance Win32_Service | ForEach-Object { "
                 "'{0}|||{1}|||{2}|||{3}|||{4}' -f $_.Name,$_.DisplayName,$_.State,"
                 "$_.StartMode,$_.PathName }",
                 timeout=120)
    res = []
    for line in out.splitlines():
        p = line.strip().split("|||")
        if len(p) >= 4 and p[0]:
            res.append({"name": p[0], "display": p[1], "status": p[2],
                        "start": {"Auto": "自动", "Manual": "手动",
                                  "Disabled": "禁用"}.get(p[3], p[3]),
                        "exe": (p[4].strip() if len(p) > 4 else "")})
    res.sort(key=lambda x: (x["start"] != "禁用", x["name"].lower()))
    return res


def _svc_start_value(name):
    """读服务的启动类型（注册表 Start：2=自动 3=手动 4=禁用），读不到 None。"""
    if winreg is None or not name:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\%s" % name, 0,
                            winreg.KEY_READ) as k:
            return int(winreg.QueryValueEx(k, "Start")[0])
    except (OSError, ValueError, TypeError):
        return None


def list_tasks():
    """计划任务（任务计划程序）：名称 / 路径 / 状态 / 执行程序（供显示图标）。"""
    rc, out = ps("Get-ScheduledTask | ForEach-Object { "
                 "$a=$_.Actions|Select-Object -First 1;"
                 "'{0}|||{1}|||{2}|||{3}' -f $_.TaskName,$_.TaskPath,$_.State,"
                 "$(if($a){[string]$a.Execute}else{''}) }",
                 timeout=120)
    state_cn = {"Ready": "就绪", "Running": "运行中", "Disabled": "已禁用",
                "Queued": "排队中", "Unknown": "未知"}
    res = []
    for line in (out or "").splitlines():
        p = line.strip().split("|||")
        if len(p) >= 3 and p[0]:
            res.append({"name": p[0], "path": p[1] or "\\",
                        "state": state_cn.get(p[2], p[2] or "未知"),
                        "exe": (p[3].strip() if len(p) > 3 else "")})
    # 已禁用的排后面，其余按名称排
    res.sort(key=lambda x: (x["state"] == "已禁用", x["name"].lower()))
    return res


