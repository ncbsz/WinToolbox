# -*- coding: utf-8 -*-
"""Windows 常量 / 子进程 / 注册表原语 / ctypes 结构体。
"""

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
"""
import atexit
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

if getattr(sys, "frozen", False):
    # must live next to the .exe so it survives restarts.
    ROOT = sys._MEIPASS
    APP_DIR = os.path.dirname(sys.executable)
else:
    # ⚠️ 本文件在 services/ 子目录里，往上多退一层才回到程序根目录
    # （原 server.py 直接在根目录，只退一层即可；搬迁后 __file__ 变了）。
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    APP_DIR = ROOT

RULES_FILE = os.path.join(ROOT, "rules.json")

# 运行时数据（配置 / 备份 / 状态 / 日志）：**全部**收进程序目录下的
# `WinToolbox_Data\`，内部再按用途分类。早先这些东西散在程序根目录
# 用户既分不清哪个是配置、哪个是备份，也没法整体备份或搬走。
# 旧布局由 `migrate_legacy_layout()` 在启动时自动搬进来（见 app.main()）。
DATA_ROOT = os.path.join(APP_DIR, "WinToolbox_Data")
CFG_DIR = os.path.join(DATA_ROOT, "config")            # 用户配置
BACKUP = os.path.join(DATA_ROOT, "backup")             # 备份总目录
DATA = os.path.join(DATA_ROOT, "state")                # 运行状态快照
LOG_DIR = os.path.join(DATA_ROOT, "log")               # 日志
# backup\ 下的分类
BK_REGISTRY = os.path.join(BACKUP, "registry")         # 删注册表项前导出的 .reg
BK_PROFILE = os.path.join(BACKUP, "profile")           # 配置档案 / 导入前快照
BK_CONTEXT = os.path.join(BACKUP, "context_menu")      # 右键菜单原始记录
BK_GPU = os.path.join(BACKUP, "gpu")                   # 显卡改名前的原名备份
BK_OEM = os.path.join(BACKUP, "oem")                   # OEM 信息改前备份（.reg + JSON 快照）
BK_DRIVERS = os.path.join(BACKUP, "drivers")           # 删除旧驱动前导出的驱动包
OEM_LOGO_DIR = os.path.join(DATA_ROOT, "oem")          # OEM Logo 稳定存放目录

JOURNAL = os.path.join(DATA, "journal.json")
# 磁盘健康度/温度历史：每盘一串采样点，用来回答"这块盘是不是在变差"。
# 只存变化点（同一数值连续采样会去重），最多 720 条/盘（约一周的日常使用）。
DISK_HIST = os.path.join(DATA, "disk_health.json")

# 分类在**首次导入时就全部建好** —— 用户打开 WinToolbox_Data\ 能直接看到
# 「哪里放什么」，而不是用到一个冒一个。
for _d in (CFG_DIR, BACKUP, DATA, LOG_DIR,
           BK_REGISTRY, BK_PROFILE, BK_CONTEXT, BK_GPU,
           BK_OEM, BK_DRIVERS, OEM_LOGO_DIR):
    try:
        os.makedirs(_d, exist_ok=True)
    except OSError:
        pass                                   # 只读介质等：别让 import 直接炸


HIVE = {"HKLM": 0x80000002, "HKCU": 0x80000001, "HKCR": 0x80000000, "HKU": 0x80000003,
        "HKCC": 0x80000005}


# helpers
def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# 子进程并发闸门：老机器上 PowerShell 起一次要 0.3~1.5s CPU，启动瞬间实测有 10 个
# 并发（系统信息 + 性能采样 + 网卡枚举 + PDH 建连），双核机直接被顶满。这里限制同时
# 最多 3 个，其余排队 —— 总工作量不变，但 CPU 峰值被削平。
_CHILD_SEM = threading.Semaphore(3)


# 日志分离写入：操作 / 运行时 / 诊断三类分开写文件，配合 export_logs 导出。
# 分类文件：operation.log（操作，撤销中心每次写操作顺带记）、runtime.log（运行时错误/状态）、
# startup.log（启动诊断，startup_probe.py 已用）。写失败静默 —— 日志不是功能本体。
_LOG_LOCK = threading.Lock()
_LOG_FILES = {"operation": "operation.log", "runtime": "runtime.log",
              "diagnostic": "startup.log"}


def log_write(category, msg):
    """按类别写日志（operation / runtime / diagnostic）。失败静默，不阻断业务。"""
    fname = _LOG_FILES.get(category)
    if not fname:
        return
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        line = "[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), str(msg)[:1000])
        with _LOG_LOCK:
            with open(os.path.join(LOG_DIR, fname), "a", encoding="utf-8") as f:
                f.write(line)
    except OSError:
        pass


def run(cmd, timeout=25, shell=False):
    """Run a command, return (rc, stdout+stderr text).

    受 `_CHILD_SEM` 限流；排队超过 30 秒就直接跑（宁可超限也不要卡死调用方）。
    """
    _got = _CHILD_SEM.acquire(timeout=30)
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, shell=shell,
                           creationflags=0x08000000)   # CREATE_NO_WINDOW
        out = (p.stdout or b"") + (p.stderr or b"")
        for enc in ("utf-8", "gbk", "latin-1"):
            try:
                return p.returncode, out.decode(enc)
            except Exception:
                continue
        return p.returncode, out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return -1, "TIMEOUT"
    except Exception as e:
        return -1, str(e)
    finally:
        # ⚠️ 只有真的 acquire 到了才能 release：早先无条件 release，
        # 排队超时的那些线程会把信号量计数越加越大 —— 限流在最需要的时候
        # （并发长任务）反而失效。
        if _got:
            _CHILD_SEM.release()


_PS_PREFIX = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
              "$OutputEncoding=[System.Text.Encoding]::UTF8;")


def ps(script, timeout=45):
    """Run PowerShell with UTF-8 stdout so Chinese text survives."""
    return run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-Command", _PS_PREFIX + script], timeout=timeout)


def split_hive(path):
    parts = path.split("\\", 1)
    return parts[0].upper(), (parts[1] if len(parts) > 1 else "")


# 注册表根**句柄**映射：读、写、删共用一张表 —— 早先 reg_read 少了 HKU，
# 传 HKU 路径会被当成 HKCU 去读，读到的是另一份配置（静默读错）。
# ⚠️ 注意别和下面 `_HIVE_NAMES`（存的是给 regedit 用的名字**字符串**）搞混：
# 两张表名字太像会互相覆盖（改名前就踩过：reg_read 拿到字符串，整条规则库全崩）。
def _hive_keys():
    if winreg is None:
        return {}
    return {"HKCR": winreg.HKEY_CLASSES_ROOT,
            "HKLM": winreg.HKEY_LOCAL_MACHINE,
            "HKCU": winreg.HKEY_CURRENT_USER,
            "HKU": winreg.HKEY_USERS,
            "HKCC": winreg.HKEY_CURRENT_CONFIG}


_HIVE_KEYS = _hive_keys()


def reg_read(path, value):
    """Return (exists, type, data)."""
    if winreg is None:
        return False, None, None
    hive, sub = split_hive(path)
    try:
        with winreg.OpenKey(_HIVE_KEYS.get(hive) or winreg.HKEY_CURRENT_USER,
                            sub, 0, winreg.KEY_READ) as k:
            data, typ = winreg.QueryValueEx(k, value)
            return True, typ, data
    except FileNotFoundError:
        return False, None, None
    except OSError:
        return False, None, None


def reg_write(path, value, typ, data):
    hive, sub = split_hive(path)
    root = _HIVE_KEYS.get(hive)
    if root is None:
        raise ValueError("不支持的注册表根：%s" % hive)
    with winreg.CreateKeyEx(root, sub, 0, winreg.KEY_SET_VALUE) as k:
        t = {"REG_DWORD": winreg.REG_DWORD, "REG_SZ": winreg.REG_SZ,
             "REG_EXPAND_SZ": winreg.REG_EXPAND_SZ}.get(typ, winreg.REG_SZ)
        d = int(data) if t == winreg.REG_DWORD else str(data)
        winreg.SetValueEx(k, value, 0, t, d)


def _delete_tree(root, sub):
    """递归删除注册表键（含所有子键）。
    必须先把子键清干净，否则撤销会静默失败 —— 表现就是"改回去了但没生效"。

    注意：DeleteKeyEx 传入 KEY_WOW64_64KEY 会返回 WinError 87（参数错误），
    因此这里统一用 DeleteKey（无视图参数），对 HKCU/HKLM 的 Classes 均有效。

    """
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
            children = []
            i = 0
            while True:
                try:
                    children.append(winreg.EnumKey(k, i))
                    i += 1
                except OSError:
                    break
    except FileNotFoundError:
        return
    except OSError:
        children = []
    for c in children:
        _delete_tree(root, sub + "\\" + c)
    try:
        winreg.DeleteKey(root, sub)
    except FileNotFoundError:
        pass
    except OSError:
        # 个别键受 ACL 保护，退回 reg.exe
        hive = ("HKCU" if root == winreg.HKEY_CURRENT_USER else
                "HKLM" if root == winreg.HKEY_LOCAL_MACHINE else
                "HKCR" if root == winreg.HKEY_CLASSES_ROOT else "HKU")
        run(["reg", "delete", hive + "\\" + sub, "/f"])


def reg_delete(path, value):
    hive, sub = split_hive(path)
    sub = sub.lstrip("\\")            # 容忍 "\CLSID\..." 这类带前导反斜杠的写法
    root = _HIVE_KEYS.get(hive)
    if root is None:
        raise ValueError("不支持的注册表根：%s" % hive)
    try:
        if value is None or value == "":
            # 键是否真的存在（避免对不存在的键做无意义操作）
            try:
                with winreg.OpenKey(root, sub, 0, winreg.KEY_READ):
                    pass
            except FileNotFoundError:
                return True          # 已经没有这个键了，视作删除成功
            _delete_tree(root, sub)
            # 复核
            try:
                with winreg.OpenKey(root, sub, 0, winreg.KEY_READ):
                    return False     # 仍然存在 -> 删除失败
            except FileNotFoundError:
                return True
        with winreg.OpenKey(root, sub, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, value)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


_DELETE_ACCESS = 0x00010000          # winnt.h: DELETE


def reg_can_write(hive, sub, value=""):
    """只读探测「这一项当前进程删得掉吗」→ "ok" / "denied" / "missing"。

    用来在**动手之前**把「受系统保护（TrustedInstaller 保护，管理员也只读）」的项
    挑出来跳过并如实说明 —— 否则会先备份成功、再删除失败，用户看到一堆
    「删除失败」以为功能坏了（实测：Windows 自带的 CLSID 键 Administrators 只有
    ReadKey，只有 TrustedInstaller 有 FullControl）。
    """
    root = _HIVE_KEYS.get(hive)
    sub = (sub or "").strip().lstrip("\\/")
    if winreg is None or root is None or not sub:
        return "denied"
    acc = winreg.KEY_SET_VALUE if value else _DELETE_ACCESS
    try:
        with winreg.OpenKey(root, sub, 0, acc):
            return "ok"
    except FileNotFoundError:
        return "missing"
    except PermissionError:
        return "denied"
    except OSError as e:
        if getattr(e, "winerror", 0) == 5:
            return "denied"
        return "missing" if getattr(e, "winerror", 0) == 2 else "ok"


# system info / metrics
class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


def _bad_handle(h):
    return not h or h in (-1, _INVALID_HANDLE)


# 软件条目右键动作
#
# 这些动作会**真的操作系统**（打开资源管理器 / 浏览器 / 注册表、删注册表键），
# 因此统一写成可打桩的普通函数；设环境变量 WTB_NO_BROWSER=1 可让它们在测试中
# 只返回成功、不弹任何窗口。
_HIVE_NAMES = {
    "HKLM": "HKEY_LOCAL_MACHINE",
    "HKCU": "HKEY_CURRENT_USER",
    "HKCR": "HKEY_CLASSES_ROOT",
    "HKU": "HKEY_USERS",
}


def _reg_delete_tree(hive_root, sub):
    """递归删除注册表键（含所有子键与值）—— 等价于 Win32 `RegDeleteTree`。"""
    try:
        import ctypes
        adv = ctypes.windll.advapi32
        return adv.RegDeleteTreeW(ctypes.c_void_p(int(hive_root)),
                                  ctypes.c_wchar_p(sub)) == 0
    except Exception:
        return False


class _CREDENTIAL(ctypes.Structure):
    """Windows 凭据管理器条目（CredEnumerateW 返回结构）。"""
    _fields_ = [
        ("Flags", wt.DWORD),
        ("Type", wt.DWORD),
        ("TargetName", wt.LPWSTR),
        ("Comment", wt.LPWSTR),
        ("LastWritten", wt.FILETIME),
        ("CredentialBlobSize", wt.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
        ("Persist", wt.DWORD),
        ("AttributeCount", wt.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wt.LPWSTR),
        ("UserName", wt.LPWSTR),
    ]


def _reg_key_exists(hive_s, sub, value=""):
    """注册表项是否还存在（64/32 视图都试）。
    """
    if winreg is None or not sub:
        return False
    root = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}.get(hive_s)
    if root is None:
        return False
    for flag in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | flag) as k:
                if not value:
                    return True
                try:
                    winreg.QueryValueEx(k, value)
                    return True
                except OSError:
                    continue
        except OSError:
            continue
    return False


# --- 「送进回收站」（可还原） ------------------------------
class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p),
                ("wFunc", ctypes.c_uint),
                ("pFrom", ctypes.c_wchar_p),
                ("pTo", ctypes.c_wchar_p),
                ("fFlags", ctypes.c_ushort),
                ("fAnyOperationsAborted", ctypes.c_bool),
                ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", ctypes.c_wchar_p)]


class _SHQUERYRBINFO(ctypes.Structure):
    # ⚠️ 字段顺序是 cbSize → i64Size → i64NumItems（别写反，写反不报错、
    # 只是永远查不到数：cbSize 不对时直接返回 E_INVALIDARG）
    _fields_ = [("cbSize", ctypes.c_ulong),
                ("i64Size", ctypes.c_longlong),
                ("i64NumItems", ctypes.c_longlong)]


_FO_DELETE = 0x0003


_FOF_SILENT = 0x0004


_FOF_NOCONFIRMATION = 0x0010


_FOF_ALLOWUNDO = 0x0040          # ← 有了它才是「移入回收站」而不是永久删除


_FOF_NOERRORUI = 0x0400


_REG_TYPE_SZ = "REG_SZ"


_BACKUP_HEADER = "Windows Registry Editor Version 5.00\r\n"


def _utf16z(s):
    return str(s).encode("utf-16-le") + b"\x00\x00"


def _multi_sz_bytes(v):
    parts = [str(x) for x in (v if isinstance(v, (list, tuple)) else [v])]
    return ("".join(p + "\0" for p in parts) + "\0").encode("utf-16-le")


def _hex_bytes(b):
    return ",".join("%02x" % x for x in bytes(b))


def _reg_key_to_text(key, sub, root_name):
    """用 winreg 递归把一个键序列化成 .reg 正文（不等价于 reg.exe，但够还原用）。"""
    out = []

    def esc(s):
        return str(s).replace("\\", "\\\\").replace('"', '\\"')

    def walk(k, cur):
        try:
            n_sub, n_val, _t = winreg.QueryInfoKey(k)
        except OSError:
            return
        vals = []
        for i in range(n_val):
            try:
                nm, data, typ = winreg.EnumValue(k, i)
            except OSError:
                continue
            vals.append((nm, data, typ))
        subs = []
        for i in range(n_sub):
            try:
                subs.append(winreg.EnumKey(k, i))
            except OSError:
                continue
        out.append("")
        out.append("[%s\\%s]" % (root_name, cur) if cur else "[%s]" % root_name)
        for nm, data, typ in vals:
            kname = "@" if nm == "" else '"%s"' % esc(nm)
            if typ == winreg.REG_DWORD:
                out.append("%s=dword:%08x" % (kname, int(data)))
            elif typ == winreg.REG_QWORD:
                out.append("%s=hex(b):%s"
                           % (kname, _hex_bytes(int(data).to_bytes(8, "little"))))
            elif typ == winreg.REG_BINARY:
                out.append("%s=hex:%s" % (kname, _hex_bytes(data)))
            elif typ == winreg.REG_EXPAND_SZ:
                out.append("%s=hex(2):%s" % (kname, _hex_bytes(_utf16z(data))))
            elif typ in (winreg.REG_MULTI_SZ, 7):
                out.append("%s=hex(7):%s" % (kname, _hex_bytes(_multi_sz_bytes(data))))
            else:
                out.append('%s="%s"' % (kname, esc(data)))
        for nm in subs:
            try:
                with winreg.OpenKey(k, nm, 0, winreg.KEY_READ) as sk:
                    walk(sk, (cur + "\\" + nm) if cur else nm)
            except OSError:
                continue

    walk(key, sub)
    return "\r\n".join(out) + "\r\n"


def _reg_backup(hive, sub, stamp):
    """删除注册表键之前导出 .reg 备份，双击即可还原。
    """
    name = _HIVE_NAMES.get(hive)
    root = _HIVE_KEYS.get(hive)
    # ⚠️ 必须先剥掉前导反斜杠：扫描器给出的 HKCR 项 path 形如
    # "\CLSID\{...}\LocalServer32"，而 winreg.OpenKey 不认前导 "\"
    # （直接 FileNotFoundError）→ 表现为整批「备份失败，未删除」。
    sub = (sub or "").strip().lstrip("\\/")
    if winreg is None or not name or not sub or root is None:
        return ""
    d = BK_REGISTRY
    try:
        os.makedirs(d, exist_ok=True)
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
            body = _reg_key_to_text(k, sub, name)
    except OSError:
        return ""
    safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", sub)[:80] or "key"
    out = os.path.join(d, "%s_%s_%s.reg" % (stamp, hive, safe))
    try:
        # .reg 5.00 必须是 UTF-16LE + BOM
        with open(out, "w", encoding="utf-16", newline="") as fh:
            fh.write(_BACKUP_HEADER)
            fh.write(body)
    except OSError:
        return ""
    return out if os.path.exists(out) else ""


def _snap_value(data):
    """把注册表值数据转成可 JSON 序列化的形态（二进制转十六进制文本）。"""
    if isinstance(data, bytes):
        return ",".join("%02x" % b for b in data)
    if isinstance(data, int):
        return int(data)
    return str(data)


def _reg_values_snapshot(hive, sub, names=None):
    """读一个键的所有值 → `{name: [text, type, created]}`。

    · `text` 是 JSON 安全的文本/数字；`type` 是注册表类型号；
    · `created=1` 表示该值**原本不存在**（还原时删除该值），`0` 表示原本存在。
    传 `names` 时只对给定名字做「存在 / 不存在」判定（OEM 6 字段需要把
    「没写过的字段」也记下来，还原时才删得掉）；不传则只记录实际存在的值。
    """
    if winreg is None:
        return {}
    root = _HIVE_KEYS.get(hive)
    if root is None or not sub:
        return {}
    existing = {}
    for name, typ, data in _reg_values(hive, sub, cap=2000):
        existing[name] = [_snap_value(data), int(typ), 0]
    if not names:
        return existing
    out = {}
    for nm in names:
        if nm in existing:
            out[nm] = existing[nm]
        else:
            out[nm] = [None, int(winreg.REG_SZ), 1]
    return out


def _reg_backup_both(hive, sub, stamp, json_path=""):
    """组合 `_reg_backup()`（整棵子树 .reg）+ `_reg_values_snapshot()`（JSON 值级快照）。

    返回 `{ok, reg, json, msg}`；.reg 或 JSON 任一写失败都返回 ok=False
    （调用方必须据此拒绝执行后续写操作 —— 没有备份绝不改系统）。
    """
    if winreg is None:
        return {"ok": False, "reg": "", "json": "", "msg": "当前环境无法访问注册表"}
    sub = (sub or "").strip().lstrip("\\/")
    reg = _reg_backup(hive, sub, stamp)
    if not reg:
        return {"ok": False, "reg": "", "json": "",
                "msg": ".reg 备份失败，为安全起见未执行（检查备份目录是否可写）"}
    snap = _reg_values_snapshot(hive, sub)
    json_path = json_path or os.path.join(
        BK_OEM, "%s_%s_snapshot.json" % (stamp, hive.lower()))
    try:
        os.makedirs(os.path.dirname(json_path) or BK_OEM, exist_ok=True)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump({"hive": hive, "sub": sub, "values": snap,
                       "ts": time.strftime("%Y-%m-%d %H:%M:%S")},
                      f, ensure_ascii=False, indent=2)
    except OSError as e:
        return {"ok": False, "reg": reg, "json": json_path,
                "msg": "JSON 值级快照写失败（%s），为安全起见未执行" % e}
    if not os.path.exists(json_path):
        return {"ok": False, "reg": reg, "json": json_path,
                "msg": "JSON 值级快照未生成，为安全起见未执行"}
    return {"ok": True, "reg": reg, "json": json_path, "msg": ""}


_VER_DLL = None


_SHLWAPI = None


# 服务当前状态（advapi32 直读，不起任何外部进程）
_SC_MANAGER_CONNECT = 0x0001


_SERVICE_QUERY_STATUS = 0x0004


_SERVICE_CHANGE_CONFIG = 0x0002


_SERVICE_NO_CHANGE = 0xFFFFFFFF


class _SERVICE_STATUS_PROCESS(ctypes.Structure):
    _fields_ = [("dwServiceType", wt.DWORD), ("dwCurrentState", wt.DWORD),
                ("dwControlsAccepted", wt.DWORD), ("dwWin32ExitCode", wt.DWORD),
                ("dwServiceSpecificExitCode", wt.DWORD), ("dwCheckPoint", wt.DWORD),
                ("dwWaitHint", wt.DWORD), ("dwProcessId", wt.DWORD),
                ("dwServiceFlags", wt.DWORD)]


_ADVAPI32 = None


def _advapi():
    """advapi32 句柄：按需初始化一次，签名一次写全。

    凡是传 HANDLE 的调用都必须先把 argtypes/restype 声明清楚 ——
    不声明时 ctypes 会按 C int 截断 64 位句柄（本项目的血泪教训）。
    """
    global _ADVAPI32
    if _ADVAPI32 is None:
        d = ctypes.WinDLL("advapi32", use_last_error=True)
        d.OpenSCManagerW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, wt.DWORD]
        d.OpenSCManagerW.restype = ctypes.c_void_p
        d.OpenServiceW.argtypes = [ctypes.c_void_p, wt.LPCWSTR, wt.DWORD]
        d.OpenServiceW.restype = ctypes.c_void_p
        d.QueryServiceStatusEx.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                           ctypes.c_void_p, wt.DWORD,
                                           ctypes.POINTER(wt.DWORD)]
        d.QueryServiceStatusEx.restype = wt.BOOL
        d.CloseServiceHandle.argtypes = [ctypes.c_void_p]
        d.CloseServiceHandle.restype = wt.BOOL
        # 改服务启动类型（经 SCM，绕开受保护的服务键 ACL，见 _svc_set_start_scm）
        d.ChangeServiceConfigW.argtypes = [
            ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.DWORD,
            wt.LPCWSTR, wt.LPCWSTR, ctypes.POINTER(wt.DWORD),
            wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR]
        d.ChangeServiceConfigW.restype = wt.BOOL
        # 新建服务（1.7）：CreateServiceW 13 个参数，漏声明会让 64 位句柄按 int 截断
        d.CreateServiceW.argtypes = [
            ctypes.c_void_p, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
            wt.DWORD, wt.DWORD, wt.DWORD,
            wt.LPCWSTR, wt.LPCWSTR, ctypes.POINTER(wt.DWORD),
            wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR]
        d.CreateServiceW.restype = ctypes.c_void_p
        # 改服务描述（dwInfoLevel=1 时 lpInfo 指向 SERVICE_DESCRIPTIONW）
        d.ChangeServiceConfig2W.argtypes = [ctypes.c_void_p, wt.DWORD,
                                            ctypes.c_void_p]
        d.ChangeServiceConfig2W.restype = wt.BOOL
        _ADVAPI32 = d
    return _ADVAPI32


def svc_running(name):
    """查服务是否运行中（SERVICE_RUNNING=4）。返回 bool，查不到返回 None。"""
    d = _advapi()
    hscm = d.OpenSCManagerW(None, None, _SC_MANAGER_CONNECT)
    if _bad_handle(hscm):
        return None
    try:
        hs = d.OpenServiceW(hscm, str(name), _SERVICE_QUERY_STATUS)
        if _bad_handle(hs):
            return None
        try:
            status = _SERVICE_STATUS_PROCESS()
            need = wt.DWORD(0)
            if not d.QueryServiceStatusEx(hs, 0, ctypes.byref(status),
                                          ctypes.sizeof(status), ctypes.byref(need)):
                return None
            return int(status.dwCurrentState) == 4   # SERVICE_RUNNING
        finally:
            d.CloseServiceHandle(hs)
    finally:
        d.CloseServiceHandle(hscm)


# ---- 进程快照（纯 ctypes，毫秒级）——内存与性能页每秒自动刷新专用 ----
# list_processes 每次要起一个 PowerShell 跑 CIM（约 1.4s），绝不能 1 秒一次；
# 这里用 Toolhelp32 快照 + OpenProcess 查询，全 ctypes、不起任何子进程。
_TH32CS_SNAPPROCESS = 0x00000002


_PROC_QUERY_LIMITED = 0x00001000


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_ulong),
                ("cntUsage", ctypes.c_ulong),
                ("th32ProcessID", ctypes.c_ulong),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", ctypes.c_ulong),
                ("cntThreads", ctypes.c_ulong),
                ("th32ParentProcessID", ctypes.c_ulong),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", ctypes.c_ulong),
                ("szExeFile", ctypes.c_wchar * 260)]


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


# ---- GetProcessHandleCount（A4 泄漏监控：只读查句柄数，不注入）----
# ⚠️ 句柄是 64 位，必须显式声明 argtypes/restype，否则 HANDLE 被按 32 位截断
# （项目血泪教训：SetProcessWorkingSetSize 就栽在这上面）。
# 现代 Windows 该函数在 kernel32（psapi 转发），老系统在 psapi.dll。
try:
    _psapi = ctypes.WinDLL("psapi", use_last_error=True)
except Exception:
    _psapi = None

try:
    _k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    _k32.OpenProcess.restype = ctypes.c_void_p
    _k32.CloseHandle.argtypes = [ctypes.c_void_p]
    _k32.CloseHandle.restype = wt.BOOL
except Exception:
    pass


def get_process_handle_count(pid):
    """GetProcessHandleCount（纯只读）。返回 int；失败返回 None。"""
    try:
        fn = getattr(_k32, "GetProcessHandleCount", None)
        if fn is None and _psapi is not None:
            fn = getattr(_psapi, "GetProcessHandleCount", None)
        if fn is None:
            return None
        if not getattr(fn, "argtypes", None):
            fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
            fn.restype = wt.BOOL
        h = _k32.OpenProcess(_PROC_QUERY_LIMITED, False, int(pid))
        if not h:
            return None
        try:
            n = wt.DWORD()
            if fn(h, ctypes.byref(n)):
                return int(n.value)
            return None
        finally:
            _k32.CloseHandle(h)
    except Exception:
        return None


# ---- Restart Manager 封装（文件解锁器：只读查占用 + 二次确认后结束进程）----
# 结构体字段顺序严格对照 MSDN「RM_PROCESS_INFO structure」：
#   RM_UNIQUE_PROCESS Process; WCHAR strAppName[256]; WCHAR strServiceShortName[64];
#   RM_APP_TYPE ApplicationType; ULONG AppStatus; DWORD TSSessionId; BOOL bRestartable;
# ⚠️ MSDN 的 RM_PROCESS_INFO **没有** strExecutablePath 字段 —— 完整路径需另用
#    QueryFullProcessImageNameW 按 PID 查（见 _process_image_path）。
CCH_RM_SESSION_KEY = 32


CCH_RM_MAX_APP_NAME = 255


CCH_RM_MAX_SVC_NAME = 63


ERROR_MORE_DATA = 234


_RM_APP_RM_CRITICAL = 1000       # RM_APP_TYPE：RmUnknownApp=0 … RmConsole=5、RmCritical=1000


class RM_UNIQUE_PROCESS(ctypes.Structure):
    _fields_ = [("dwProcessId", wt.DWORD),
                ("ProcessStartTime", FILETIME)]


class RM_PROCESS_INFO(ctypes.Structure):
    _fields_ = [("Process", RM_UNIQUE_PROCESS),
                ("strAppName", ctypes.c_wchar * (CCH_RM_MAX_APP_NAME + 1)),
                ("strServiceShortName", ctypes.c_wchar * (CCH_RM_MAX_SVC_NAME + 1)),
                ("ApplicationType", wt.DWORD),
                ("AppStatus", wt.ULONG),
                ("TSSessionId", wt.DWORD),
                ("bRestartable", wt.BOOL)]


_rm = ctypes.WinDLL("rstrtmgr")


# 系统关键进程（按文件名小写）。与 pages/unlock.py::UnlockPage.CRITICAL 同口径。
_RM_CRITICAL = frozenset({
    "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe",
    "lsass.exe", "lsaiso.exe", "lsm.exe", "svchost.exe", "dwm.exe",
})


# cleanup
# （驱动没填），所以「磨损」必须读 NVMe 规范里的 Percentage Used 才准。
# 参考实现思路同 smartmontools / nvme-cli 的 Windows 路径：
#   PropertyId = StorageDeviceProtocolSpecificProperty(50)
_IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400


_INVALID_HANDLE = ctypes.c_void_p(-1).value


class _STORAGE_PROTOCOL_SPECIFIC_DATA(ctypes.Structure):
    _fields_ = [("ProtocolType", wt.DWORD),
                ("DataType", wt.DWORD),
                ("ProtocolDataRequestValue", wt.DWORD),
                ("ProtocolDataRequestSubValue", wt.DWORD),
                ("ProtocolDataOffset", wt.DWORD),
                ("ProtocolDataLength", wt.DWORD),
                ("FixedProtocolReturnData", wt.DWORD),
                ("ProtocolDataRequestSubValue2", wt.DWORD),
                ("ProtocolDataRequestSubValue3", wt.DWORD),
                ("ProtocolDataRequestSubValue4", wt.DWORD)]


class _STORAGE_PROPERTY_QUERY_HDR(ctypes.Structure):
    _fields_ = [("PropertyId", wt.DWORD), ("QueryType", wt.DWORD)]


try:
    _k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p,
                                 wt.DWORD, wt.DWORD, ctypes.c_void_p]
    _k32.CreateFileW.restype = ctypes.c_void_p
    _k32.DeviceIoControl.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.c_void_p,
                                     wt.DWORD, ctypes.c_void_p, wt.DWORD,
                                     ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
    _k32.DeviceIoControl.restype = wt.BOOL
except Exception:
    pass


# **恒为 0 或直接不存在**（驱动没填这个计数器），于是界面只能显示「健康度 —」。
# LBA mid 0x4F + LBA high 0xC2），这是 ATA 盘唯一的标准入口。
#
# 两条通路（按顺序回退）：
#   1) IOCTL_ATA_PASS_THROUGH_DIRECT —— 直连 SATA/AHCI，最直接；
#      —— USB-SATA 桥接芯片把盘包成 SCSI 设备，只能走 SCSI 转发 ATA 命令。
#
#   CTL_CODE(DeviceType, Function, Method, Access)
#                                 = 0x0004D030
#                                 = 0x0004D014
# 两者都是 METHOD_BUFFERED：入参和出参共用同一块缓冲区（结构体在原地被回填）。
_IOCTL_ATA_PASS_THROUGH_DIRECT = 0x0004D030


_IOCTL_SCSI_PASS_THROUGH_DIRECT = 0x0004D014


# ATA SMART 命令（ATA/ATAPI-8 规范，IDENTIFY DEVICE 之外的第二个通用命令）
_ATA_CMD_SMART = 0xB0          # SMART 命令


_ATA_SMART_READ_DATA = 0xD0    # SMART READ DATA 子命令（features 寄存器）


_ATA_SMART_LBA_MID = 0x4F      # 该命令的固定签名


_ATA_SMART_LBA_HIGH = 0xC2     # 该命令的固定签名


_ATA_FLAGS_DATA_IN = 0x02      # ATA_FLAGS_DATA_IN：数据方向为「设备 → 主机」


# 部分控制器驱动（Intel RST 等）要求 ATA 请求显式声明"设备已 DRDY"，
_ATA_FLAGS_DRDY_REQUIRED = 0x01


_SCSI_IOCTL_DATA_IN = 0x01     # SCSI_IOCTL_DATA_IN


# SMART READ DATA 是**毫秒级**命令（smartmontools 同样用 5s 量级的超时）。
# 两层 ioctl（ATA 直发 + SCSI 转发）共用这一个值：若各用 10s，一块盘无响应时
# 最坏要 10+10+10 = 30s 才轮到下一块盘，3 块盘 90s 直接越过 disk_smart 的 60s
# 缓存窗口 —— 而盘掉线/卡死恰恰是最该尽快刷新的时刻，所以宁可早失败早回退。
_ATA_SMART_TIMEOUT = 5


class _ATA_PASS_THROUGH_DIRECT(ctypes.Structure):
    """winioctl.h 的 ATA_PASS_THROUGH_DIRECT（x64 上 sizeof = 48）。
    """
    _fields_ = [("Length", wt.USHORT),              # 结构体自身大小，必填
                ("AtaFlags", wt.USHORT),            # 数据方向 / DRDY 要求等
                ("PathId", ctypes.c_ubyte),
                ("TargetId", ctypes.c_ubyte),
                ("Lun", ctypes.c_ubyte),
                ("ReservedAsUchar", ctypes.c_ubyte),
                ("DataTransferLength", wt.ULONG),   # 期望传输的字节数
                ("TimeOutValue", wt.ULONG),         # 秒
                ("ReservedAsUlong", wt.ULONG),
                ("DataBuffer", ctypes.c_void_p),    # 指向 512 字节数据缓冲区
                ("PreviousTaskFile", ctypes.c_ubyte * 8),  # 上一个任务的寄存器快照
                ("CurrentTaskFile", ctypes.c_ubyte * 8)]   # 索引即寄存器，见下方填充


class _SCSI_PASS_THROUGH_DIRECT(ctypes.Structure):
    """ntddscsi.h 的 SCSI_PASS_THROUGH_DIRECT（x64 上 sizeof = 56）。"""
    _fields_ = [("Length", wt.USHORT),
                ("ScsiStatus", ctypes.c_ubyte),           # 0x00 = GOOD，其余都是失败
                ("PathId", ctypes.c_ubyte),
                ("TargetId", ctypes.c_ubyte),
                ("Lun", ctypes.c_ubyte),
                ("CdbLength", ctypes.c_ubyte),            # CDB 有效字节数（本处 16）
                ("SenseInfoLength", ctypes.c_ubyte),      # 0 = 不要 sense data
                ("DataIn", ctypes.c_ubyte),               # SCSI_IOCTL_DATA_IN
                ("DataTransferLength", wt.ULONG),
                ("TimeOutValue", wt.ULONG),
                ("DataBuffer", ctypes.c_void_p),
                ("SenseInfoOffset", wt.ULONG),
                ("Cdb", ctypes.c_ubyte * 16)]             # 命令描述块


# ATA SMART 属性号 → 中文名（只收常见项；查不到的显示「属性 0xXX」）。
# 编号取自 ATA/ATAPI-8 规范与 smartmontools 的 drivedb 命名，两者一致。
_ATA_ATTR_NAMES = {
    0x01: "读取错误率", 0x02: "吞吐性能", 0x03: "旋转启动时间", 0x04: "启动/停止次数",
    0x05: "重映射扇区数", 0x06: "读取通道余量", 0x07: "寻道错误率", 0x08: "寻道时间性能",
    0x09: "通电小时", 0x0A: "旋转重试次数", 0x0B: "校准重试次数", 0x0C: "通电次数",
    0x0D: "软读错误率", 0x16: "氦气液位", 0x17: "磁头放大比",
    0xBE: "气流温度", 0xBF: "机械冲击", 0xC0: "异常断电次数", 0xC1: "负载循环次数",
    0xC2: "温度", 0xC3: "硬件 ECC 恢复", 0xC4: "重映射事件次数",
    0xC5: "待映射扇区数", 0xC6: "不可校正扇区数", 0xC7: "UDMA CRC 错误",
    0xC8: "写入错误率", 0xCA: "超时错误", 0xCC: "软读错误率", 0xCD: "最大读通道错误",
    0xD0: "断电重试", 0xD1: "振动", 0xD2: "磁头复位", 0xDC: "盘位移",
    0xDE: "已取消操作", 0xDF: "加载/卸载重试", 0xE0: "摩擦", 0xE1: "加载/卸载次数",
    0xE2: "加载摩擦", 0xE3: "旋转偏置", 0xE4: "盘寿命", 0xE5: "重新分配事件",
    0xE6: "GMR 磁头振幅", 0xE7: "剩余寿命", 0xE8: "剩余备用块", 0xE9: "磨损指标",
    0xEA: "热敏电阻", 0xF0: "磁头飞行小时", 0xF1: "总 LBA 写入", 0xF2: "总 LBA 读取",
    0xF4: "平均擦写次数", 0xF9: "NAND 写入量", 0xFA: "剩余寿命(厂商)", 0xFB: "已用备用块",
}


# 「这次扫描有没有因为**枚举上限**而没读全」的旁记（只记，不改变任何行为）。
# 旧的每类上限只挡住「结果条数」，可枚举候选本身也被 400/600/2000 这类上限卡着 ——
# 那种截断最隐蔽：用户看不到任何提示，却真的漏了项。这里统一记下来，
# 由 `registry_issues_scan(stats=...)` 汇报给界面。
_SCAN_TRUNC = []


_SCAN_TRUNC_MAX = 200


def _note_enum_trunc(where, cap, total):
    """记一次「枚举被上限截断」。`_subkeys` / `_reg_values` 在 n > cap 时调用。"""
    if len(_SCAN_TRUNC) < _SCAN_TRUNC_MAX:
        _SCAN_TRUNC.append({"where": where, "cap": cap, "total": total})


def _reg_values(hive, sub, cap=2000, only_default=False):
    """读一个键的全部 (值名, 类型, 数据)。打不开返回 []。
    ⚠️ `winreg.EnumValue` 的返回是 **(名, 数据, 类型)** —— 顺序和
    `QueryValueEx` 相反。这里显式转成 (名, 类型, 数据)，直接透传会让
    所有调用点把「类型号」当成「数据」，判出一堆假无效项（踩过）。

    ⚠️ 键里**同时**要取默认值和其它值（例如右键菜单要默认值当显示名、
    还要 `SubCommands`）的调用点**不能**开这个开关，必须保留全量枚举。

    """
    root = _HIVE_KEYS.get(hive) if winreg else None
    if root is None or not sub:
        return []
    out = []
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
            if only_default:
                # 只读默认值：不枚举、不计截断、不受 cap 影响。
                try:
                    data, typ = winreg.QueryValueEx(k, "")
                except OSError:
                    return []
                return [("", typ, data)]
            n = winreg.QueryInfoKey(k)[1]
            if n > cap:
                _note_enum_trunc("%s\\%s" % (hive, sub), cap, n)
            for i in range(min(n, cap)):
                try:
                    name, data, typ = winreg.EnumValue(k, i)
                except OSError:
                    continue
                out.append((name, typ, data))
    except OSError:
        return []
    return out


def _subkeys(hive, sub, cap=5000):
    root = _HIVE_KEYS.get(hive) if winreg else None
    if root is None or not sub:
        return []
    out = []
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
            n = winreg.QueryInfoKey(k)[0]
            if n > cap:
                _note_enum_trunc("%s\\%s" % (hive, sub), cap, n)
            for i in range(min(n, cap)):
                try:
                    out.append(winreg.EnumKey(k, i))
                except OSError:
                    continue
    except OSError:
        return []
    return out


# 文件校验：本地哈希 + Authenticode 数字签名
#
# ⚠️ WinVerifyTrust 有两个**不报错、只静默判成「未签名」**的坑：
#   ① 第 2 个参数是 GUID 指针，不是 c_void_p —— 传整数会被当 GUID 读，
#      轻则返回 TRUST_E_NOSIGNATURE，重则读越界抛访问违例；
#   ② 失败后必须再调一次 dwStateAction=WTD_STATEACTION_CLOSE 释放状态数据。
_WINT_TYPES = None        # (GUID, WINTRUST_FILE_INFO, WINTRUST_DATA) 惰性构造


# KNOWNFOLDERID —— 走 Shell API 取「真实」用户目录：
# 很多机器把桌面/下载重定向到别的盘（D:\桌面 之类），
# 直接拼 %USERPROFILE%\Desktop 会扫不到，所以这里必须问系统。
# 已知文件夹 GUID（KNOWNFOLDERID）。**键名大小写不敏感**（见 known_folder）——
# 早先只有 Desktop/Downloads/Documents 三个且大小写敏感，调用方传 "desktop"
# 就静默拿到空串，于是退回 `%USERPROFILE%\Desktop`；在「桌面/下载/文档被重定向到
# 其它盘」的机器上（本机就是：D:\桌面、D:\下载、D:\文档）会指向错误路径、静默扫 0 个。
_KNOWN_FOLDERS = {
    "desktop":   "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "pictures":  "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "videos":    "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
    "music":     "4BD8D571-6D19-48D3-BE97-422220080E43",
}


_KNOWN_FOLDER_CACHE = {}


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _guid_from_str(s):
    parts = s.strip("{}").split("-")
    g = _GUID()
    g.Data1 = int(parts[0], 16)
    g.Data2 = int(parts[1], 16)
    g.Data3 = int(parts[2], 16)
    for i, b in enumerate(bytes.fromhex(parts[3] + parts[4])):
        g.Data4[i] = b
    return g


def known_folder(name):
    """取真实用户目录（含被重定向到其它盘的桌面 / 下载 / 文档）。失败返回 ""。
    """
    key = str(name or "").strip().lower()
    if not key or os.name != "nt":
        return ""
    if key in _KNOWN_FOLDER_CACHE:
        return _KNOWN_FOLDER_CACHE[key]
    gid = _KNOWN_FOLDERS.get(key)
    if not gid:
        return ""
    try:
        g = _guid_from_str(gid)
        out = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(g), 0, None, ctypes.byref(out))
        if hr != 0 or not out.value:
            return ""
        path = out.value
        ctypes.windll.ole32.CoTaskMemFree(out)
        _KNOWN_FOLDER_CACHE[key] = path
        return path
    except Exception:
        return ""


#
# 与既有 `set_process_affinity`（只能整组绑 P / E / 全部）的区别：
#   · 可选**任意核心集合**，并支持「强亲和」—— 同时贯穿该进程的**所有线程**
#   · 设置**内存优先级 / IO 优先级**
#   · **释放工作集**（单进程 / 全系统）
#   · 读回当前调度状态（亲和掩码 + 优先级类 + 内存优先级）
# 全部是可打桩纯函数：测试里替换掉即不会真改系统。
_PROCESS_SET_INFORMATION = 0x0200


_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


_PROCESS_SET_QUOTA = 0x0100          # SetProcessWorkingSetSize / EmptyWorkingSet 需要


_PROCESS_QUERY_INFORMATION = 0x0400  # 同上（EmptyWorkingSet 的文档要求）


_THREAD_SET_INFORMATION = 0x0020


_THREAD_QUERY_INFORMATION = 0x0040


_TH32CS_SNAPTHREAD = 0x00000004


# 实时性能计数器（PDH）——「读系统资源管理器」那条路
#
# 之前读磁盘/网络实时速率走 PowerShell 起进程，一次往返 1.5s 以上，
# 既慢又不可能做 1s 级刷新；而 WMI 的 PerfFormattedData 缓存约 1s，
# 请求比它快就会拿到重复样本。
#
# 这里改用 Windows 自带的 PDH（Performance Data Helper）API —— 也就是
# 任务管理器 / 资源监视器底层用的同一套计数器：
#   \Network Interface(*)\Bytes Received/sec、Bytes Sent/sec
# 特点：
#   * 纯 ctypes 调用，单次采样 <1ms，无进程启动开销 -> 可以做到真正的 1s 实时；
#   * 速率由系统自己维护（两次 collect 之间自动平均），不用我们自己算差值；
#   * 不需要管理员权限（性能计数器默认对 Users 组可读）。
#
# 关键坑（已踩）：PDH_FMT_COUNTERVALUE 里 CStatus 后面有 4 字节填充，
# doubleValue 的偏移是 8 而不是 4；写成 c_double 直接接在 DWORD 后面会
# 读到填充区，结果恒为 0。
class PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [("CStatus", wt.DWORD),
                ("_pad", wt.DWORD),
                ("doubleValue", ctypes.c_double)]


_PDH_FMT_DOUBLE = 0x00000200


_PDH_FMT_NOCAP100 = 0x00008000


_PDH_MORE_DATA = 0x800007D2


_pdh = None


try:
    _pdh = ctypes.WinDLL("pdh", use_last_error=True)
    _pdh.PdhOpenQueryW.restype = wt.LONG
    _pdh.PdhOpenQueryW.argtypes = [wt.LPCWSTR, ctypes.c_void_p,
                                   ctypes.POINTER(ctypes.c_void_p)]
    _pdh.PdhAddEnglishCounterW.restype = wt.LONG
    _pdh.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, wt.LPCWSTR,
                                           ctypes.c_void_p,
                                           ctypes.POINTER(ctypes.c_void_p)]
    _pdh.PdhCollectQueryData.restype = wt.LONG
    _pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
    _pdh.PdhGetFormattedCounterValue.restype = wt.LONG
    _pdh.PdhGetFormattedCounterValue.argtypes = [
        ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD),
        ctypes.POINTER(PDH_FMT_COUNTERVALUE)]
    _pdh.PdhCloseQuery.restype = wt.LONG
    _pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
except Exception:
    _pdh = None


def _reg_backup_values(hive, sub, stamp, names):
    """只把 `sub` 键下**指定值名**导出成 .reg。

    用于 UpperFilters / LowerFilters 这类「删值不删键」的备份 —— 整个 Class 键
    下面有几百个子键，全量 `_reg_backup` 会又慢又大（几 MB 的 .reg）。
    """
    root = _HIVE_KEYS.get(hive)
    name = _HIVE_NAMES.get(hive)
    sub = (sub or "").strip().lstrip("\\/")
    if winreg is None or root is None or not name or not sub:
        return ""
    lines = []
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
            for nm in names:
                try:
                    data, typ = winreg.QueryValueEx(k, nm)
                except OSError:
                    continue
                kname = '"%s"' % str(nm).replace("\\", "\\\\").replace('"', '\\"')
                if typ == winreg.REG_DWORD:
                    lines.append("%s=dword:%08x" % (kname, int(data)))
                elif typ in (winreg.REG_MULTI_SZ, 7):
                    lines.append("%s=hex(7):%s" % (kname, _hex_bytes(_multi_sz_bytes(data))))
                elif typ == winreg.REG_BINARY:
                    lines.append("%s=hex:%s" % (kname, _hex_bytes(data)))
                elif typ == winreg.REG_EXPAND_SZ:
                    lines.append("%s=hex(2):%s" % (kname, _hex_bytes(_utf16z(data))))
                else:
                    lines.append('%s="%s"' % (kname, str(data).replace("\\", "\\\\")
                                              .replace('"', '\\"')))
    except OSError:
        return ""
    if not lines:
        return ""
    safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", sub)[:60] or "key"
    out = os.path.join(BK_REGISTRY, "%s_%s_vals_%s.reg" % (stamp, hive, safe))
    try:
        with open(out, "w", encoding="utf-16", newline="") as fh:
            fh.write(_BACKUP_HEADER)
            fh.write("\r\n[%s\\%s]\r\n" % (name, sub))
            fh.write("\r\n".join(lines) + "\r\n")
    except OSError:
        return ""
    return out if os.path.exists(out) else ""


def _reg_multi_read(hive, sub, value):
    """读一个 REG_MULTI_SZ / REG_SZ 值，返回字符串列表（读不到 []）。"""
    root = _HIVE_KEYS.get(hive)
    if winreg is None or root is None or not sub:
        return []
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
            data, _typ = winreg.QueryValueEx(k, value)
        if isinstance(data, str):
            return [data] if data else []
        if isinstance(data, (list, tuple)):
            return [str(x) for x in data]
        return []
    except OSError:
        return []


def _reg_multi_write(hive, sub, value, entries):
    """把一组字符串写回 REG_MULTI_SZ；`entries` 为空则删除该值（不删键）。"""
    root = _HIVE_KEYS.get(hive)
    if winreg is None or root is None or not sub:
        return False
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_SET_VALUE) as k:
            if entries:
                winreg.SetValueEx(k, value, 0, winreg.REG_MULTI_SZ,
                                  [str(x) for x in entries])
            else:
                try:
                    winreg.DeleteValue(k, value)
                except OSError:
                    pass
        return True
    except OSError:
        return False


# ---- 待机内存清理（NtSetSystemInformation，RAMMap / Mem Reduct 同款）----
# `SystemMemoryListInformation = 0x50`，入参是一个 4 字节的
# SYSTEM_MEMORY_LIST_COMMAND 枚举值。这是**未文档化但长期稳定**的系统调用，
# 只要求进程先持有 SeProfileSingleProcessPrivilege（管理员下可临时启用）。
# 命令值：2 清空工作集 / 3 刷写修改列表 / 4 清理待机列表 / 5 清理低优先级待机列表。
_SYSTEM_MEMORY_LIST_INFORMATION = 0x50

MEMORY_LIST_COMMANDS = {
    2: "MemoryEmptyWorkingSets",
    3: "MemoryFlushModifiedList",
    4: "MemoryPurgeStandbyList",
    5: "MemoryPurgeLowPriorityStandbyList",
}

# NTSTATUS：权限不足（SeProfileSingleProcessPrivilege 未授予）。
_STATUS_PRIVILEGE_NOT_HELD = 0xC0000061

_SE_PROFILE_SINGLE_PROCESS_PRIVILEGE = "SeProfileSingleProcessPrivilege"

_TOKEN_ADJUST_PRIVILEGES = 0x0020

_TOKEN_QUERY = 0x0008

_SE_PRIVILEGE_ENABLED = 0x00000002

_ntdll = None


class _LUID(ctypes.Structure):
    """Windows LUID（本地唯一标识符），OpenProcessToken 提权用。"""
    _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]


class _LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", _LUID), ("Attributes", wt.DWORD)]


class _TOKEN_PRIVILEGES(ctypes.Structure):
    # 结构体本身是变长数组，但这里只启用单个特权，固定给 1 个元素即可。
    _fields_ = [("PrivilegeCount", wt.DWORD),
                ("Privileges", _LUID_AND_ATTRIBUTES * 1)]


def _get_ntdll():
    """ntdll 句柄：按需初始化一次，签名一次写全（HANDLE / NTSTATUS 不截断）。"""
    global _ntdll
    if _ntdll is None:
        d = ctypes.WinDLL("ntdll", use_last_error=True)
        d.NtSetSystemInformation.argtypes = [ctypes.c_int, ctypes.c_void_p,
                                             ctypes.c_int]
        d.NtSetSystemInformation.restype = ctypes.c_long
        _ntdll = d
    return _ntdll


def _enable_privilege(name):
    """临时启用当前进程的指定特权（AdjustTokenPrivileges）。成功返回 True。

    用于 NtSetSystemInformation 清理内存列表所需的
    SeProfileSingleProcessPrivilege —— 管理员进程默认**未启用**该特权，必须先
    临时打开；进程退出即失效，不残留任何状态。
    """
    try:
        adv = _advapi()
        # 显式声明签名：HANDLE 是 64 位，不声明会被按 C int 截断（项目血泪教训）。
        adv.OpenProcessToken.argtypes = [ctypes.c_void_p, wt.DWORD,
                                         ctypes.POINTER(ctypes.c_void_p)]
        adv.OpenProcessToken.restype = wt.BOOL
        adv.LookupPrivilegeValueW.argtypes = [wt.LPCWSTR, wt.LPCWSTR,
                                              ctypes.POINTER(_LUID)]
        adv.LookupPrivilegeValueW.restype = wt.BOOL
        adv.AdjustTokenPrivileges.argtypes = [
            ctypes.c_void_p, wt.BOOL, ctypes.c_void_p, wt.DWORD,
            ctypes.c_void_p, ctypes.c_void_p]
        adv.AdjustTokenPrivileges.restype = wt.BOOL

        htok = ctypes.c_void_p()
        cur = ctypes.c_void_p(-1)      # GetCurrentProcess() 的伪句柄
        if not adv.OpenProcessToken(cur, _TOKEN_ADJUST_PRIVILEGES | _TOKEN_QUERY,
                                    ctypes.byref(htok)):
            return False
        try:
            luid = _LUID()
            if not adv.LookupPrivilegeValueW(None, str(name), ctypes.byref(luid)):
                return False
            tp = _TOKEN_PRIVILEGES()
            tp.PrivilegeCount = 1
            tp.Privileges[0].Luid = luid
            tp.Privileges[0].Attributes = _SE_PRIVILEGE_ENABLED
            if not adv.AdjustTokenPrivileges(htok, False, ctypes.byref(tp), 0,
                                             None, None):
                return False
            # ERROR_NOT_ALL_ASSIGNED（1300）：进程根本没持有该特权
            if ctypes.get_last_error() == 1300:
                return False
            return True
        finally:
            _k32.CloseHandle(htok)
    except Exception:
        return False


def clear_memory_list(command):
    """清空/刷写系统内存列表（NtSetSystemInformation，同 RAMMap / Mem Reduct）。

    Args:
        command: SYSTEM_MEMORY_LIST_COMMAND 枚举值（2/3/4/5，见
            MEMORY_LIST_COMMANDS）。

    Returns:
        无符号 32 位 NTSTATUS。高位为 0（<0x80000000）视为成功；
        0xC0000061 表示 SeProfileSingleProcessPrivilege 未授予（权限不足）；
        -1 表示 ctypes 调用本身抛异常（连调用都没发出去）。
    """
    try:
        cmd = int(command)
    except (TypeError, ValueError):
        return -1
    if cmd not in MEMORY_LIST_COMMANDS:
        return -1
    _enable_privilege(_SE_PROFILE_SINGLE_PROCESS_PRIVILEGE)
    try:
        ntdll = _get_ntdll()
        buf = ctypes.c_int(cmd)      # SYSTEM_MEMORY_LIST_COMMAND 占 4 字节
        status = ntdll.NtSetSystemInformation(
            _SYSTEM_MEMORY_LIST_INFORMATION,
            ctypes.byref(buf),
            ctypes.sizeof(buf))
        return int(status) & 0xFFFFFFFF
    except Exception:
        return -1


# ---- 系统文件缓存工作集（SystemFileCacheInformationEx）----
# 调整系统文件缓存（NTFS 缓存池）的 min/max 工作集。扩大可提升磁盘密集型应用的
# 缓存命中（Pavise 的「NTFS 缓存池扩大」同款思路，Sysinternals CacheSet 同机制）。
# 需要 SeIncreaseQuotaPrivilege（管理员默认有）。
_SYSTEM_FILE_CACHE_INFORMATION_EX = 0x51
_SE_INCREASE_QUOTA_PRIVILEGE = "SeIncreaseQuotaPrivilege"


class _SYSTEM_FILECACHE_INFORMATION(ctypes.Structure):
    # x64 布局：ctypes 自然对齐后 PageFaultCount(4)@0x10 之后会补 4 字节 padding，
    # 使 MinimumWorkingSet(8) 落在 0x18，与 Geoff Chappell 记录的 0x40 字节布局一致。
    _fields_ = [
        ("CurrentSize", ctypes.c_size_t),
        ("PeakSize", ctypes.c_size_t),
        ("PageFaultCount", wt.DWORD),
        ("MinimumWorkingSet", ctypes.c_size_t),
        ("MaximumWorkingSet", ctypes.c_size_t),
        ("CurrentSizeIncludingTransitionInPages", ctypes.c_size_t),
        ("PeakSizeIncludingTransitionInPages", ctypes.c_size_t),
        ("TransitionRePurposeCount", ctypes.c_size_t),
        ("Flags", wt.DWORD),
    ]


def set_file_cache(min_bytes, max_bytes):
    """调整系统文件缓存工作集大小（SystemFileCacheInformationEx=0x51）。

    返回无符号 NTSTATUS（高位为 0 成功，0xC0000061 权限不足，-1 调用异常）。
    """
    try:
        min_bytes = int(min_bytes)
        max_bytes = int(max_bytes)
    except (TypeError, ValueError):
        return -1
    _enable_privilege(_SE_INCREASE_QUOTA_PRIVILEGE)
    try:
        ntdll = _get_ntdll()
        sfi = _SYSTEM_FILECACHE_INFORMATION()
        sfi.MinimumWorkingSet = min_bytes
        sfi.MaximumWorkingSet = max_bytes
        status = ntdll.NtSetSystemInformation(
            _SYSTEM_FILE_CACHE_INFORMATION_EX,
            ctypes.byref(sfi),
            ctypes.sizeof(sfi))
        return int(status) & 0xFFFFFFFF
    except Exception:
        return -1
# Windows 默认计时器分辨率约 15.6ms（64Hz）；多媒体应用（游戏 / 低延迟音频）会
# 通过 timeBeginPeriod(1) 把本进程的分辨率提到 1ms。这里用两条路一起做：
#   · `winmm.timeBeginPeriod(1)` —— 进程级请求 1ms（Win10 2004 起按进程统计，
#     进程退出自动释放）；
#   · `NtSetTimerResolution(5000, True, &actual)` —— 进一步请求 0.5ms（尽力而为）。
# 显式 argtypes/restype：HANDLE / ULONG 若被按 C int 截断会得到错误结果（项目血泪教训）。

_timer_winmm = None
_timer_boosted = False


def _get_winmm():
    """winmm 句柄：按需初始化一次。winmm 不能 `import`，用 LoadLibrary 方式取。"""
    global _timer_winmm
    if _timer_winmm is None:
        d = ctypes.WinDLL("winmm", use_last_error=True)
        d.timeBeginPeriod.argtypes = [wt.UINT]
        d.timeBeginPeriod.restype = wt.UINT
        d.timeEndPeriod.argtypes = [wt.UINT]
        d.timeEndPeriod.restype = wt.UINT
        _timer_winmm = d
    return _timer_winmm


def _timer_cleanup():
    """进程退出兜底：若曾请求过 1ms，退出前释放（幂等，重复关不报错）。"""
    if not _timer_boosted:
        return
    try:
        _get_winmm().timeEndPeriod(1)
    except Exception:
        pass


atexit.register(_timer_cleanup)


def query_timer_resolution():
    """查询系统计时器当前分辨率（`ntdll.NtQueryTimerResolution`）。

    Returns:
        dict: ``{"ok", "current_ms", "coarse_ms", "fine_ms", "msg"}``。
        current_ms 为当前分辨率（毫秒），默认系统约 15.6ms；失败时 ok=False。
        coarse_ms 为最粗分辨率、fine_ms 为最细分辨率（coarse >= fine）。
    """
    res = {"ok": False, "current_ms": None, "coarse_ms": None, "fine_ms": None,
           "msg": ""}
    try:
        ntdll = _get_ntdll()
        ntdll.NtQueryTimerResolution.argtypes = [
            ctypes.POINTER(wt.ULONG), ctypes.POINTER(wt.ULONG),
            ctypes.POINTER(wt.ULONG)]
        ntdll.NtQueryTimerResolution.restype = ctypes.c_long
        _min = wt.ULONG(0)
        _max = wt.ULONG(0)
        _cur = wt.ULONG(0)
        status = ntdll.NtQueryTimerResolution(ctypes.byref(_min),
                                              ctypes.byref(_max),
                                              ctypes.byref(_cur))
        if status != 0:
            res["msg"] = "NtQueryTimerResolution 返回 0x%08X" % (status & 0xFFFFFFFF)
            return res
        # 单位 100ns → ms。注意 NtQueryTimerResolution 语义：第 1 参是最粗分辨率、
        # 第 2 参是最细分辨率（所以 coarse >= fine），命名按真实含义而非 min/max。
        res.update(ok=True,
                   current_ms=(_cur.value or 0) / 10000.0,
                   coarse_ms=(_min.value or 0) / 10000.0,
                   fine_ms=(_max.value or 0) / 10000.0)
    except Exception as e:
        res["msg"] = "%s: %s" % (type(e).__name__, e)
    return res


def set_timer_resolution(enable):
    """提升 / 恢复系统计时器分辨率。

    Args:
        enable: True 提升（timeBeginPeriod(1) + NtSetTimerResolution(5000, True)，
            尽力做到 1ms 甚至 0.5ms）；False 恢复（timeEndPeriod(1) +
            NtSetTimerResolution(5000, False)）。

    Returns:
        dict: ``{"ok", "enabled", "msg"}``。恢复为**幂等**：本进程未持有请求时
        timeEndPeriod 返回非 0 也属正常，不报错。

    ⚠️ 这是**进程级**请求（Win10 2004 起按进程统计），提升会增加系统唤醒次数、
    影响续航；本程序退出时由 :func:`_timer_cleanup` 兜底释放。
    """
    global _timer_boosted
    res = {"ok": True, "enabled": bool(enable), "msg": ""}
    notes = []
    try:
        wm = _get_winmm()
        if enable:
            if _timer_boosted:
                notes.append("已在 1ms 请求中，跳过重复 timeBeginPeriod")
            else:
                rc = wm.timeBeginPeriod(1)
                if rc != 0:
                    res["ok"] = False
                    notes.append("timeBeginPeriod(1) 返回 %d" % rc)
                else:
                    _timer_boosted = True
                    notes.append("已请求 1ms 分辨率")
        else:
            rc = wm.timeEndPeriod(1)
            _timer_boosted = False
            if rc != 0:
                notes.append("timeEndPeriod(1) 返回 %d（本进程可能未持有请求，属幂等）" % rc)
            else:
                notes.append("已释放 1ms 请求")
    except Exception as e:
        res["ok"] = False
        notes.append("winmm 调用失败：%s" % e)
    # 可选：进一步请求 0.5ms（NtSetTimerResolution(5000, ...)，尽力而为）
    try:
        ntdll = _get_ntdll()
        ntdll.NtSetTimerResolution.argtypes = [wt.ULONG, wt.BOOL,
                                               ctypes.POINTER(wt.ULONG)]
        ntdll.NtSetTimerResolution.restype = ctypes.c_long
        actual = wt.ULONG(0)
        status = ntdll.NtSetTimerResolution(5000, bool(enable), ctypes.byref(actual))
        if status == 0:
            notes.append("NtSetTimerResolution(5000, %s) 实际 %d（100ns）"
                         % ("True" if enable else "False", actual.value))
        else:
            notes.append("NtSetTimerResolution 返回 0x%08X" % (status & 0xFFFFFFFF))
    except Exception as e:
        notes.append("NtSetTimerResolution 调用失败：%s" % e)
    res["msg"] = "；".join(n for n in notes if n)
    return res


# HTTP layer

