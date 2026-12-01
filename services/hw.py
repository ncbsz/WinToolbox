# -*- coding: utf-8 -*-
"""hw 只读查询。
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
    MEMORYSTATUSEX,
    FILETIME,
    _k32,
)


# ---- 带缓存的重查询一律加锁（单飞）----
# 这些函数都跑在后台线程里，而 UI 侧有 1 秒心跳 + 两个常驻采样线程会并发调用它们。
# 没锁时会出现「缓存击穿」：两个线程同时看到缓存为空 → 同一条 PowerShell / nvidia-smi
# 被同时发出去两份（实测启动瞬间 sys_basic 跑 2 遍、nvidia-smi 同一秒跑 2 遍）。
_SYS_BASIC_LOCK = threading.Lock()


def mem_status():
    m = MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    _k32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m


_cpu_prev = {"idle": 0, "kernel": 0, "user": 0, "t": 0.0, "last": 0.0}


_CPU_MIN_WIN = 0.4      # 采样窗口下限（秒）：低于它视为「贴脸重复调用」，不消费基线


def cpu_percent():
    i, k, u = FILETIME(), FILETIME(), FILETIME()
    if not _k32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u)):
        return _cpu_prev["last"]

    def val(f):
        return (f.dwHighDateTime << 32) | f.dwLowDateTime
    ni, nk, nu = val(i), val(k), val(u)
    now = time.time()
    di, dk, du = ni - _cpu_prev["idle"], nk - _cpu_prev["kernel"], nu - _cpu_prev["user"]
    total = dk + du
    # 窗口太小（1 秒内有第二个调用方，如网卡刷新路径曾顺带调 tick）：
    # 返回上次值、不动基线 —— 否则窗口被撕成两半，一半趋近 0（假 0% 毛刺）、
    # 另一半翻倍，界面上就是「占用乱跳，跟补间动画对不上」。
    if now - _cpu_prev["t"] < _CPU_MIN_WIN or total <= 0:
        return _cpu_prev["last"]
    _cpu_prev.update(idle=ni, kernel=nk, user=nu, t=now)
    v = max(0.0, min(100.0, (total - di) * 100.0 / total))
    _cpu_prev["last"] = v
    return v


_SYS_BASIC = {"v": None}


_WIN_RELEASE_BY_BUILD = {
    10240: "1507", 10586: "1511", 14393: "1607", 15063: "1703",
    16299: "1709", 17134: "1803", 17763: "1809", 18362: "1903",
    18363: "1909", 19041: "2004", 19042: "20H2", 19043: "21H1",
    19044: "21H2", 19045: "22H2",
    22000: "21H2", 22621: "22H2", 22631: "23H2",
    26100: "24H2", 26200: "25H2",
}


def os_release():
    """Windows 功能更新代号 + 完整内部版本号，如 ("25H2", "26200.9168")。
    """
    rel, build, ubr = "", 0, 0
    if winreg is not None:
        try:
            k = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
                0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
            try:
                def q(n):
                    try:
                        return winreg.QueryValueEx(k, n)[0]
                    except OSError:
                        return None
                rel = str(q("DisplayVersion") or "").strip()
                build = int(q("CurrentBuildNumber") or q("CurrentBuild") or 0)
                ubr = int(q("UBR") or 0)
            finally:
                winreg.CloseKey(k)
        except Exception:
            pass
    if not rel and build:
        rel = _WIN_RELEASE_BY_BUILD.get(build, "")
    return rel, (("%d.%d" % (build, ubr)) if build else "")


def cpu_base_mhz():
    """CPU 标称基准频率(MHz)：CallNtPowerInformation 的 MaxMhz（任务管理器「基准速度」同源）。
    """
    try:
        class _PPI(ctypes.Structure):
            _fields_ = [("Number", wt.ULONG), ("MaxMhz", wt.ULONG),
                        ("CurrentMhz", wt.ULONG), ("MhzLimit", wt.ULONG),
                        ("MaxIdleState", wt.ULONG), ("CurrentIdleState", wt.ULONG)]
        arr = (_PPI * (os.cpu_count() or 1))()
        rc = ctypes.windll.powrprof.CallNtPowerInformation(11, None, 0, arr, ctypes.sizeof(arr))
        if rc == 0:
            # ⚠️ 取所有核心 MaxMhz 的**最大值**，不是 arr[0]：大小核 CPU（Intel 12 代+）
            # 逻辑处理器 0 常是能效核（E 核），arr[0].MaxMhz 会比标称基准（P 核）偏低。
            mx = max((int(x.MaxMhz) for x in arr), default=0)
            if mx:
                return mx
    except Exception:
        pass
    if winreg is not None:
        try:
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                               r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            v = int(winreg.QueryValueEx(k, "~MHz")[0])
            winreg.CloseKey(k)
            return v
        except OSError:
            pass
    return 0


# PROCESSOR_ARCHITECTURE 环境变量 → 中文显示名
_ARCH_CN = {
    "AMD64": "64 位",
    "X86": "32 位",
    "ARM64": "ARM 64 位",
}


# EditionID → 中文 SKU（Win10/11 常见版本；映射不到时用 ProductName 原文兜底）
_EDITION_CN = {
    "CoreCountrySpecific": "家庭中文版",
    "Professional": "专业版",
    "Core": "家庭版",
    "Enterprise": "企业版",
    "Education": "教育版",
    "ProfessionalWorkstation": "专业工作站版",
    "ProfessionalEducation": "专业教育版",
    "CoreSingleLanguage": "家庭单语言版",
    "ServerStandard": "服务器标准版",
    "ServerDatacenter": "服务器数据中心版",
}


def _cpu_physical_cores():
    """物理核数：GetLogicalProcessorInformationEx(RelationProcessorCore) 计数。

    注册表 ``CentralProcessor\\0\\NumberOfCores`` 在部分机器上为空，不可用；
    失败返回 0（调用方回退到逻辑核数）。
    """
    try:
        fn = _k32.GetLogicalProcessorInformationEx
        fn.restype = wt.BOOL
        fn.argtypes = [wt.DWORD, ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
        size = wt.DWORD(0)
        fn(0, None, ctypes.byref(size))   # 首次仅探测缓冲大小：返回 FALSE 属正常
        if not size.value:
            return 0
        buf = ctypes.create_string_buffer(size.value)
        if not fn(0, buf, ctypes.byref(size)):
            return 0
        raw = buf.raw
        end = size.value
        off = 0
        n = 0
        while off + 8 <= end:
            rel, esize = struct.unpack_from("<II", raw, off)
            if esize <= 0:
                break
            if rel == 0:                      # RelationProcessorCore
                n += 1
            off += (esize + 7) & ~7           # 8 字节对齐
        return n
    except Exception:
        return 0


def sys_basic():
    """注册表 + 环境变量 + ctypes 取系统基础信息（替代 PowerShell 双 CIM 往返）。

    原实现一次 PowerShell 起两个 Get-CimInstance（OS + CPU），弱机 1-3 秒；
    改成注册表 / 环境变量 / ctypes 后 <50ms，返回结构不变。
    """
    with _SYS_BASIC_LOCK:
        if _SYS_BASIC["v"] is not None:
            return _SYS_BASIC["v"]

        # ---- CPU 型号 ----
        cpu, cpu_ok = "Unknown CPU", False
        if winreg is not None:
            try:
                with winreg.OpenKey(
                        winreg.HKEY_LOCAL_MACHINE,
                        r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
                        0, winreg.KEY_READ) as k:
                    try:
                        v = winreg.QueryValueEx(k, "ProcessorNameString")[0]
                        if isinstance(v, bytes):
                            v = v.decode("utf-8", "ignore")
                        name = str(v).strip()
                        if name:
                            cpu, cpu_ok = name, True
                    except OSError:
                        pass
            except OSError:
                pass

        # ---- 逻辑核数 ----
        try:
            logical = int(os.environ.get("NUMBER_OF_PROCESSORS")
                          or os.cpu_count() or 1)
        except (TypeError, ValueError):
            logical = os.cpu_count() or 1

        # ---- 物理核数（RelationProcessorCore 计数）----
        cores = _cpu_physical_cores() or logical

        # ---- 架构 ----
        arch_raw = (os.environ.get("PROCESSOR_ARCHITECTURE") or "").strip()
        arch = _ARCH_CN.get(arch_raw.upper(), arch_raw)

        # ---- OS：build / EditionID / ProductName，一次 OpenKey 读全 ----
        build = 0
        edition_id = product_name = ""
        if winreg is not None:
            try:
                with winreg.OpenKey(
                        winreg.HKEY_LOCAL_MACHINE,
                        r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
                        0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                    def _qv(nm):
                        try:
                            v = winreg.QueryValueEx(k, nm)[0]
                            return v.decode("utf-8", "ignore") if isinstance(v, bytes) else v
                        except OSError:
                            return None
                    try:
                        build = int(_qv("CurrentBuildNumber") or _qv("CurrentBuild") or 0)
                    except (TypeError, ValueError):
                        build = 0
                    edition_id = str(_qv("EditionID") or "").strip()
                    product_name = str(_qv("ProductName") or "").strip()
            except OSError:
                pass

        version = str(build) if build else ""

        # ---- caption：Windows 11/10 + 中文 SKU ----
        caption = ""
        if build:
            base = "Windows 11" if build >= 22000 else "Windows 10"
            sku = _EDITION_CN.get(edition_id)
            caption = ("%s %s" % (base, sku)) if sku else (product_name or base)

        res = {"caption": caption, "version": version, "arch": arch,
               "cpu": cpu, "cores": cores, "logical": logical}
        # CPU 标称基准频率（任务管理器「基准速度」同源：CallNtPowerInformation 的 MaxMhz；
        # 注册表 ~MHz 在 Win11 上会跟随当前频率浮动，仅作兜底）
        res["base_mhz"] = cpu_base_mhz()
        # 功能更新代号（24H2 / 25H2…）+ 完整内部版本号（26200.9168）
        rel, full = os_release()
        res["release"], res["build_full"] = rel, full
        # 只有真读到 cpu 和 caption 才写永久缓存：注册表偶发读失败（权限 / 精简系统）
        # 时若把空结果缓存下来，这台机器整个会话都显示空白且不再自愈。
        if cpu_ok and caption:
            _SYS_BASIC["v"] = res
        return res


def _drive_letters():
    """当前存在盘符的字母列表（GetLogicalDrives 位掩码，不访问设备）。

    ⚠️ 不能对 A~Z 逐个 ``os.path.exists`` —— 遇到「断开的网络映射盘 / 空光驱」
    会卡到超时（本机实测 8.2 秒）。位掩码是纯本地查询，毫秒级返回。
    """
    try:
        _k32.GetLogicalDrives.restype = wt.DWORD
        mask = int(_k32.GetLogicalDrives())
        return [chr(65 + i) for i in range(26) if mask & (1 << i)]
    except Exception:
        return []


def _drive_type(root):
    """盘类型：2=可移动 3=固定 4=网络 5=光驱 6=RAM；0=未知 1=无根目录。"""
    try:
        _k32.GetDriveTypeW.argtypes = [wt.LPCWSTR]
        _k32.GetDriveTypeW.restype = wt.UINT
        return int(_k32.GetDriveTypeW(str(root)))
    except Exception:
        return 0


def disks():
    res = []
    for letter in _drive_letters():
        d = letter + ":\\"
        dt = _drive_type(d)
        # 跳过：未知/无根目录(0/1)、光驱(5，空光驱 disk_usage 会卡)、
        # 网络盘(4，断开的映射盘一访问就等超时数秒)。
        # 优化工具只关心本地磁盘，跳过这几类换来「磁盘信息秒出」。
        if dt in (0, 1, 4, 5):
            continue
        try:
            t, u, f = shutil.disk_usage(d)
            res.append({"drive": d, "total": t, "used": t - f, "free": f,
                        "percent": round((t - f) * 100.0 / t, 1)})
        except Exception:
            pass
    return res


_UPTIME_CACHE = {"t": 0.0, "v": None}


def uptime_seconds():
    """开机时长（秒）。
    """
    try:
        v = int(_k32.GetTickCount64() / 1000)
        if v > 0:
            return v
    except Exception:
        pass
    now = time.time()
    if _UPTIME_CACHE["v"] is not None and now - _UPTIME_CACHE["t"] < 60:
        return _UPTIME_CACHE["v"]
    rc, out = ps("[int]((Get-Date) - "
                 "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime).TotalSeconds",
                 timeout=25)
    m = re.findall(r"-?\d+", out or "")
    if rc == 0 and m:
        v = int(m[-1])
        if v > 0:
            _UPTIME_CACHE["t"], _UPTIME_CACHE["v"] = now, v
            return v
    return None


def boot_time():
    """开机时刻（本地时间，如 2026-09-24 12:03）；取不到返回 ""。"""
    u = uptime_seconds()
    if not u:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - u))
    except Exception:
        return ""


# 硬件标识：主板 / 显示器（EDID）/ 内存条 —— 都是一次查询 + 进程内缓存，
# 不进 1 秒心跳；UI 侧只在「系统信息」刷新时取一次。
_VENDOR_CN = [
    ("asustek", "华硕"), ("asus", "华硕"), ("micro-star", "微星"), ("msi", "微星"),
    ("gigabyte", "技嘉"), ("asrock", "华擎"), ("biostar", "映泰"), ("colorful", "七彩虹"),
    ("maxsun", "铭瑄"), ("onda", "昂达"), ("soyo", "梅捷"), ("ecs ", "精英"),
    ("foxconn", "富士康"), ("pegatron", "和硕"), ("compal", "仁宝"), ("quanta", "广达"),
    ("clevo", "蓝天"), ("tongfang", "同方"), ("hasee", "神舟"), ("lenovo", "联想"),
    ("hewlett", "惠普"), ("hp ", "惠普"), ("dell", "戴尔"), ("acer", "宏碁"),
    ("samsung", "三星"), ("intel", "英特尔"), ("microsoft", "微软"), ("apple", "苹果"),
    ("huawei", "华为"), ("supermicro", "超微"), ("razer", "雷蛇"), ("lg ", "LG"),
    ("crucial", "英睿达"), ("micron", "镁光"), ("kingston", "金士顿"),
    ("hynix", "海力士"), ("ramaxel", "记忆科技"), ("adata", "威刚"),
    ("corsair", "海盗船"), ("g.skill", "芝奇"), ("teamgroup", "十铨"),
    ("kimtigo", "金泰克"), ("gloway", "光威"), ("asgard", "阿斯加特"),
    ("netac", "朗科"), ("a-data", "威刚"), ("transcend", "创见"), ("pny", "必恩威"),
]


# 长键优先，避免 "hp" 抢了 "hpe"、"asus" 抢了 "asustek"
_VENDOR_KEYS = sorted(_VENDOR_CN, key=lambda kv: -len(kv[0]))


def vendor_cn(name):
    """常见厂商英文名 → 中文简称；没命中就原样返回，绝不猜。"""
    low = (name or "").strip().lower()
    if not low:
        return ""
    for key, cn in _VENDOR_KEYS:
        if low.startswith(key.strip()):
            return cn
    return (name or "").strip()


_BASEBOARD = {"v": None}


def baseboard():
    r"""主板厂商 + 型号。
    """
    if _BASEBOARD["v"] is not None:
        return _BASEBOARD["v"]
    man = prod = ""
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\BIOS", 0,
                                winreg.KEY_READ) as k:
                def _gv(nm):
                    try:
                        return str(winreg.QueryValueEx(k, nm)[0]).strip()
                    except OSError:
                        return ""
                man, prod = _gv("BaseBoardManufacturer"), _gv("BaseBoardProduct")
                if not prod:                      # 部分 OEM 只填 System* 组
                    man = man or _gv("SystemManufacturer")
                    prod = _gv("SystemProductName")
        except OSError:
            pass
    if not prod:
        rc, out = ps("(Get-CimInstance Win32_BaseBoard).Manufacturer + '|||' + "
                     "(Get-CimInstance Win32_BaseBoard).Product", timeout=30)
        f = ((out or "").strip().split("|||") + ["", ""])[:2]
        man = man or f[0].strip()
        prod = prod or f[1].strip()
    label = ("%s %s" % (vendor_cn(man), prod)).strip() if man else prod.strip()
    res = {"manufacturer": man.strip(), "product": prod.strip(), "label": label}
    if man or prod:                 # 读不到就下次重试，别把空结果永久缓存
        _BASEBOARD["v"] = res
    return res


# EDID 里的三位厂商码 → 面板/整机厂中文名
_EDID_VENDOR = {
    "AUO": "友达", "LGD": "LG Display", "LPL": "LG Display", "LTM": "LG Display",
    "BOE": "京东方", "SEC": "三星", "SDC": "三星", "SAM": "三星",
    "CSO": "华星光电", "CMN": "奇美", "CMO": "奇美", "CPT": "中华映管",
    "IVM": "冠捷", "AOC": "冠捷", "DEL": "戴尔", "ACI": "华硕", "AUS": "华硕",
    "HWP": "惠普", "LEN": "联想", "VSC": "优派", "MSI": "微星", "BNQ": "明基",
    "ACR": "宏碁", "PHL": "飞利浦", "SNY": "索尼", "NEC": "NEC", "PAN": "松下",
    "SHP": "夏普", "HEC": "现代", "HIT": "日立", "TOS": "东芝", "TCL": "TCL",
    "INL": "群创", "HKC": "惠科", "SKG": "天马",
}


_MONITORS = {"v": None}


def _name_inch(name):
    """从面板型号名提取尺寸码（AUO B156xxx / BOE NV156xxx / LG LP156xxx 等约定：
    紧跟前缀的 3 位数字 = 尺寸×10，如 156=15.6、173=17.3、133=13.3、240=24.0）。
    返回英寸（保留 1 位）或 None（提取不到 / 不是常见面板尺寸）。"""
    if not name:
        return None
    m = re.search(r"(\d{3})", name)
    if not m:
        return None
    code = int(m.group(1))
    if not (100 <= code <= 400):          # 10.0 ~ 40.0 寸，超出就是型号编号不是尺寸
        return None
    if code % 10 not in (0, 1, 3, 4, 5, 6, 8):   # 常见面板的小数位
        return None
    return round(code / 10.0, 1)


def _edid_parse(b):
    """解析 128 字节 EDID 头：型号名 / 厂商码 / 商品码 / 对角尺寸。"""
    if len(b) < 128 or bytes(b[0:8]) != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return None
    v = (b[8] << 8) | b[9]
    pnp = "".join(chr(((v >> sh) & 0x1F) + 64) for sh in (10, 5, 0))
    pnp = "".join(ch for ch in pnp if ch.isalpha())
    code = "%04X" % ((b[11] << 8) | b[10])          # 商品码（小端）
    w_cm, h_cm = b[21], b[22]
    try:
        inch = round(((w_cm ** 2 + h_cm ** 2) ** 0.5) / 2.54, 1) if (w_cm and h_cm) else None
    except Exception:
        inch = None
    name = ""
    for off in (54, 72, 90, 108):                   # 四个描述符块找 0xFC = 名称
        blk = bytes(b[off:off + 18])
        if len(blk) == 18 and blk[0:3] == b"\x00\x00\x00" and blk[3] == 0xFC:
            name = blk[5:18].decode("ascii", "ignore").replace("\x00", " ").strip()
            if name:
                break
    # EDID 的 cm 值（byte21/22）常被厂商取整（34.4→34、19.4→19），丢小数导致
    # 对角线偏小 0.2~0.4 寸（本机 B156HAN15.H 算出 15.3，实际是 15.6）。此时型号名
    # 里的尺寸码（B156→15.6）比 cm 值更准，两者接近就用型号名校正。
    if inch is not None and isinstance(w_cm, int) and isinstance(h_cm, int):
        ni = _name_inch(name)
        if ni is not None and 0.15 < abs(inch - ni) < 0.6:
            inch = ni
    return {"name": name, "pnp": (pnp + code) if pnp else code,
            "vendor": _EDID_VENDOR.get(pnp, pnp), "inch": inch}


_FAKE_MON_NAMES = ("hdmi", "display", "generic", "default", "vga", "dvi", "dp")


def _monitor_score(m):
    """给一块屏打分，用来把虚拟显示器的伪 EDID 排到后面。"""
    score = 0
    name = (m.get("name") or "").strip()
    low = name.lower()
    if name and not any(low.startswith(x) for x in _FAKE_MON_NAMES) and len(name) >= 4:
        score += 1                              # 型号名像真的（B156HAN15.H / DELL U2419H）
    if m.get("pnp", "")[:3] in _EDID_VENDOR:
        score += 1                              # 厂商码可识别
    inch = m.get("inch") or 0
    if 8 <= inch <= 34:
        score += 1                              # 笔记本内置屏 / 常见桌面显示器
    return score


def monitors():
    """显示器：解析注册表里每块屏的 EDID（毫秒级，且不依赖虚拟显示器配合）。
    """
    if _MONITORS["v"] is not None:
        return _MONITORS["v"]
    out, seen = [], set()
    root = r"SYSTEM\CurrentControlSet\Enum\DISPLAY"
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root, 0,
                                winreg.KEY_READ) as rk:
                subs = [winreg.EnumKey(rk, i) for i in range(winreg.QueryInfoKey(rk)[0])]
        except OSError:
            subs = []
        for sub in subs:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root + "\\" + sub, 0,
                                    winreg.KEY_READ) as sk:
                    insts = [winreg.EnumKey(sk, i)
                             for i in range(winreg.QueryInfoKey(sk)[0])]
            except OSError:
                continue
            for inst in insts:
                base = root + "\\" + sub + "\\" + inst
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                        base + "\\Device Parameters", 0,
                                        winreg.KEY_READ) as dp:
                        raw = winreg.QueryValueEx(dp, "EDID")[0]
                except OSError:
                    continue
                # ⚠️ Windows 会给「非活跃 / 历史残留」的显示实例分配一个**全零伪
                # ContainerID**（{00000000-0000-0000-ffff-…}）。笔记本内置屏每次
                # 重装显卡驱动都会多留一份，不去掉就会显示成"三块一模一样的屏"。
                ghost = False
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base, 0,
                                        winreg.KEY_READ) as bk:
                        cid = str(winreg.QueryValueEx(bk, "ContainerID")[0])
                    ghost = cid.lower().strip("{}").startswith(
                        "00000000-0000-0000-ffff-")
                except OSError:
                    pass
                info = _edid_parse(bytes(raw))
                if not info:
                    continue
                # 去重键用「型号键 + 实例」而不是型号名：
                # 两台同型号显示器（双屏很常见）型号名完全一样，按名字去重会丢掉一台。
                key = (sub, inst)
                if key in seen:
                    continue
                seen.add(key)
                info["_ghost"] = ghost
                info["_score"] = _monitor_score(info)
                out.append(info)

    # 剔除伪容器实例（同一块屏的历史残留）。但**全部**都是伪容器时（个别机型 /
    # 虚拟机）就不过滤 —— 宁可多显示一条，也不能一块屏都不剩。
    real = [m for m in out if not m.get("_ghost")]
    if real:
        out = real
    else:
        # 全是 ghost 残留时，按「型号特征」去重（同型号只留一块）—— 否则重装驱动
        # 留下的历史实例会显示成 N 块一模一样的屏（用户已反馈「显示器重复」）。
        seen = set()
        dedup = []
        for m in out:
            key = (m.get("pnp") or "", m.get("name") or "", m.get("inch"))
            if key in seen:
                continue
            seen.add(key)
            dedup.append(m)
        out = dedup
    for m in out:
        m.pop("_ghost", None)

    # 排序：先"像真屏"的（型号名正常 / 厂商可识别 / 尺寸在面板常见区间），
    # 再按尺寸从大到小 —— 虚拟显示器驱动常伪造 EDID（型号写成 HDMI2.0、尺寸离谱），
    # 这样真正的内置屏 / 外接屏会排在前面，虚拟屏退到提示里。
    out.sort(key=lambda x: (-x.pop("_score", 0), -(x["inch"] or 0)))
    if out:                     # 读不到 EDID 就别缓存空结果（外接屏可能稍后才枚举到）
        _MONITORS["v"] = out
    return out


def monitor_ghosts():
    """列出 `Enum\\DISPLAY` 下的**伪容器残留实例**（ContainerID 全零）。

    这些是同一块屏在重装显卡驱动 / 换接口后留下的历史记录 —— Windows 自己已经
    不再使用（`monitors()` 会把它们剔除），但会一直累积。

    ⚠️ **只读，不删**：`HKLM\\SYSTEM\\CurrentControlSet\\Enum` 是 SYSTEM 拥有的
    受保护树，Administrators 连 `DELETE` / `WRITE_DAC` 都拿不到（实测 err5），
    要删必须先改 ACL 拿所有权 —— 风险远大于收益（改坏了会导致显示枚举异常）。
    正确的清理途径是设备管理器「查看 → 显示隐藏的设备」后卸载灰色图标。

    返回 `[{"branch","instance","path","name","inch"}]`。
    """
    out = []
    if winreg is None:
        return out
    root = r"SYSTEM\CurrentControlSet\Enum\DISPLAY"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root, 0, winreg.KEY_READ) as rk:
            subs = [winreg.EnumKey(rk, i) for i in range(winreg.QueryInfoKey(rk)[0])]
    except OSError:
        return out
    for sub in subs:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root + "\\" + sub, 0,
                                winreg.KEY_READ) as sk:
                insts = [winreg.EnumKey(sk, i)
                         for i in range(winreg.QueryInfoKey(sk)[0])]
        except OSError:
            continue
        for inst in insts:
            path = root + "\\" + sub + "\\" + inst
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0,
                                    winreg.KEY_READ) as k:
                    cid = str(winreg.QueryValueEx(k, "ContainerID")[0])
            except OSError:
                continue
            if not cid.lower().strip("{}").startswith("00000000-0000-0000-ffff-"):
                continue
            info = {}
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                    path + "\\Device Parameters", 0,
                                    winreg.KEY_READ) as dp:
                    info = _edid_parse(bytes(winreg.QueryValueEx(dp, "EDID")[0])) or {}
            except OSError:
                pass
            out.append({"branch": sub, "instance": inst,
                        "path": "HKLM\\" + path,
                        "name": info.get("name") or "—",
                        "inch": info.get("inch") or 0})
    return out


_MEM_MODULES = {"v": None}


# SMBIOS 规范 Memory Device (Type 17) 的 Memory Type 编码（0x12=18 起）。
# ⚠️ 别用旧资料里的 20/21 当 DDR/DDR2 —— 那其实是 DDR2 FB-DIMM / Reserved（0x15-17）。
# 权威来源：SMBIOS DSP0134（patina_smbios / opendmi 两处实现一致）。
_MEM_TYPES = {18: "DDR", 19: "DDR2", 20: "DDR2 FB-DIMM", 24: "DDR3",
              25: "FBD2", 26: "DDR4", 27: "LPDDR", 28: "LPDDR2", 29: "LPDDR3",
              30: "LPDDR4", 31: "逻辑非易失", 32: "HBM", 33: "HBM2",
              34: "DDR5", 35: "LPDDR5", 36: "HBM3", 37: "MRDIMM", 38: "LPDDR6"}


def memory_modules():
    """内存条明细：厂商 / 容量字节 / 频率 / 颗粒类型（一次 WMI 查询并缓存）。"""
    if _MEM_MODULES["v"] is not None:
        return _MEM_MODULES["v"]
    # 用 -join 拼字段，避免在 PowerShell 里再套一层带引号的格式串（引号转义最容易翻车）
    rc, out = ps("Get-CimInstance Win32_PhysicalMemory | ForEach-Object { "
                 "@($_.Manufacturer,$_.Capacity,$_.Speed,$_.ConfiguredClockSpeed,"
                 "$_.PartNumber,$_.SMBIOSMemoryType) -join '|||' }", timeout=30)
    res = []
    for line in (out or "").splitlines():
        f = [x.strip().strip('"') for x in line.split("|||")]
        if len(f) < 6:
            continue

        def _num(x):
            try:
                return int(float(x or 0))
            except ValueError:
                return 0

        nominal, run = _num(f[2]), _num(f[3])
        # 主显示标称频率（Speed，AIDA64 内存页同口径）；当前运行频率
        # （ConfiguredClockSpeed）与标称不同才单列 speed_run，显示层折叠成
        # 「3200 MHz（当前 2933）」—— 两者相同只显示「3200 MHz」。
        res.append({"manufacturer": f[0], "capacity": _num(f[1]),
                    "speed": nominal or run, "part": f[4],
                    "speed_run": run if (run and nominal and run != nominal) else 0,
                    "type": _MEM_TYPES.get(_num(f[5]), "")})
    if res:                         # 查不到就当没查到，下次重试（否则内存页永久空白）
        _MEM_MODULES["v"] = res
    return res


_HW_EXTRA = {"v": None}


def hw_extra(force=False):
    """物理磁盘（型号 / 容量 / 接口）与声卡列表：一次 PowerShell 查完，进程内只查一次。"""
    if _HW_EXTRA["v"] is not None and not force:
        return _HW_EXTRA["v"]
    rc, out = ps(
        "Get-CimInstance Win32_DiskDrive | ForEach-Object { "
        "'DD|' + $_.Model + '|' + $_.Size + '|' + $_.InterfaceType }; "
        "Get-CimInstance Win32_SoundDevice | ForEach-Object { "
        "if ($_.Name) { 'SD|' + $_.Name } }; "
        "Get-CimInstance Win32_VideoController | ForEach-Object { "
        "if ($_.Name) { 'VC|' + $_.Name + '|' + $_.AdapterRAM } }", timeout=30)
    disks, sounds, vcs = [], [], []
    for line in (out or "").splitlines():
        line = line.strip()
        if line.startswith("DD|"):
            p = line.split("|")
            if len(p) >= 4:
                try:
                    size = int(float(p[2] or 0))
                except ValueError:
                    size = 0
                disks.append({"model": p[1].strip(), "size": size,
                              "iface": p[3].strip()})
        elif line.startswith("SD|"):
            nm = line.split("|", 1)[1].strip()
            if nm:
                sounds.append({"name": nm})
        elif line.startswith("VC|"):
            p = line.split("|")
            if len(p) >= 3:
                try:
                    ram = int(float(p[2] or 0))
                except ValueError:
                    ram = 0
                vcs.append({"name": p[1].strip(), "ram": ram})
    res = {"disks": disks, "sounds": sounds, "vcs": vcs}
    if disks or sounds or vcs:   # 成功才缓存（失败下次再试）
        _HW_EXTRA["v"] = res
    return res


_GPU_VRAM = {"v": None}


def gpu_vram():
    """每块显卡的显存字节数：读注册表 HardwareInformation.qwMemorySize。
    """
    if _GPU_VRAM["v"] is not None:
        return _GPU_VRAM["v"]
    out = {}
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _GPU_CLASS) as k:
                n = winreg.QueryInfoKey(k)[0]
                for i in range(n):
                    sub = winreg.EnumKey(k, i)
                    if not re.match(r"^\d{4}$", sub):
                        continue
                    try:
                        with winreg.OpenKey(k, sub) as sk:
                            def q(v, _sk=sk):
                                try:
                                    return winreg.QueryValueEx(_sk, v)[0]
                                except OSError:
                                    return None
                            name = q("DriverDesc") or ""
                            mem = q("HardwareInformation.qwMemorySize")
                            if isinstance(mem, bytes):
                                mem = int.from_bytes(mem[:8], "little")
                            try:
                                mem = int(mem or 0)
                            except (TypeError, ValueError):
                                mem = 0
                            if name:
                                out[name] = mem
                    except OSError:
                        continue
        except FileNotFoundError:
            pass
    # ⚠️ 核显（Intel Iris Xe / AMD 集成等）的 qwMemorySize 是 null —— 它没有独立
    # 显存，是共享系统内存。**不要**用 WMI AdapterRAM 兜底：Intel 核显驱动在
    # AdapterRAM 上报的是「专用保留值」（本机实测 2GB），不是真实独立显存，用它
    # 兜底会把核显误报成「2GB 独显」，与 AIDA64 的「共享系统内存」口径相悖。
    # 让 vram=0 原样返回，显示层（inspect._fmt_scalar 的 vram 分支）渲染成「共享内存」。
    # 独显的 qwMemorySize 驱动必写（64 位，无截断），无需兜底。
    if out:                     # 读不到就别永久缓存（驱动装完/重插显卡后应能自愈）
        _GPU_VRAM["v"] = out
    return out


# 显卡显示名伪装（对标 LaoYing 的 GpuDisplayAlias）
#
# 原理：设备管理器与多数程序读的是显卡**驱动实例**键里的 DriverDesc /
# HardwareInformation.* —— 改写它们即可让系统「显示成」另一款卡。
# 原值会先写入备份文件，支持一键还原。注意：只改名字，不改硬件能力；
# 部分反作弊 / 跑分工具会校验，改完可能报错 —— 界面里要明确提示。
_GPU_CLASS = (r"SYSTEM\CurrentControlSet\Control\Class"
              r"\{4d36e968-e325-11ce-bfc1-08002be10318}")


