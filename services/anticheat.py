# -*- coding: utf-8 -*-
"""反作弊组件（游戏反作弊服务 / 内核驱动）的查看、停用与还原。

设计思路参考（只借鉴公开思路，未复制代码）：
  * littlewod/anticheat-switchboard（MIT）：只用 Windows SCM 标准接口
    （sc stop / sc config），不删文件、不碰驱动、不绕过自保护；改动前把原始
    启动类型、延迟自动启动、运行状态、显示名与镜像路径记入自有记录，还原时
    按记录恢复并回读确认；引导 / 系统启动组件（Start 0/1）只读展示；服务被
    卸载或镜像路径变化时拒绝套用旧记录。
  * lsxll666/AntiCheatToggle、Vudgekek/NoMoreVanguard 等：服务 / 驱动名单核对
    （ACE / 完美世界 / EAC / BattlEye / Vanguard / FACEIT 等）。
  * FeiLingshu/TX-AntiCheatEngine-LimitTool（BSD-3-Clause）提醒：对反作弊
    「限速 / 改优先级」会被腾讯 ACE 判为修改客户端并触发封禁 —— 所以本模块
    不做降权 / 限速 / 注入，只做标准的「停止 + 禁止启动」并可逆。

不做：不删服务、不删文件、不改驱动、不注入、不绕过自保护；也不改
Hyper-V / VBS / 安全启动 / 驱动签名策略。
"""
import ctypes
import ctypes.wintypes as wt
import fnmatch
import json
import os
import re
import shutil
import tempfile
import time

try:
    import winreg
except ImportError:
    winreg = None

from services._win import (DATA, BK_REGISTRY, _reg_backup, is_admin, ps, run)
from services.software import service_state
from services.sysctl import disabled_record_add, disabled_record_del


SNAP_FILE = os.path.join(DATA, "anticheat_snapshot.json")
QUAR_ROOT = os.path.join(DATA, "anticheat_quarantine")
RESUME_FILE = os.path.join(DATA, "anticheat_resume.json")
MANIFEST_NAME = "manifest.json"        # 每个隔离批次里的原始路径映射（供一键还原）

# 「彻底卸载」已知的厂商专属目录与系统目录下的驱动/程序文件名模式。
# 只删这些明确属于反作弊的位置；游戏本体、共享平台目录（如完美世界竞技平台）
# 不整目录删，只移走其镜像文件。
VENDOR_DIRS = {
    "腾讯 ACE": (r"Program Files\AntiCheatExpert",
                 r"Program Files (x86)\AntiCheatExpert",
                 r"ProgramData\AntiCheatExpert"),
    "Easy Anti-Cheat": (r"Program Files (x86)\EasyAntiCheat",
                        r"Program Files (x86)\EasyAntiCheat_EOS",
                        r"ProgramData\EasyAntiCheat",
                        r"ProgramData\EasyAntiCheat_EOS"),
    "BattlEye": (r"Program Files (x86)\Common Files\BattlEye",
                 r"ProgramData\BattlEye"),
    "Riot Vanguard": (r"Program Files\Riot Vanguard",),
    "FACEIT": (r"Program Files (x86)\FACEIT AC", r"Program Files\FACEIT AC",
               r"ProgramData\FACEIT"),
    "nProtect": (r"Program Files (x86)\nProtect", r"Program Files\nProtect"),
    "XignCode": (r"Program Files\Wellbia.com", r"ProgramData\Wellbia.com"),
    "PunkBuster": (r"Program Files (x86)\Common Files\PnkBstr",
                   r"ProgramData\PnkBstr"),
    "miHoYo": (),
    "完美世界": (),          # 与游戏平台共用目录，只删镜像文件
}
VENDOR_FILE_GLOBS = {
    "腾讯 ACE": ("ACE-*.sys", "ACE-*.exe"),
    "Easy Anti-Cheat": ("EasyAntiCheat*.sys", "EasyAntiCheat*.exe"),
    "BattlEye": ("BEDaisy.sys", "BEService*.exe"),
    "Riot Vanguard": ("vgk.sys", "vgc.exe", "vgtray.exe"),
    "FACEIT": ("faceit*.sys", "FACEIT*.exe"),
    "miHoYo": ("mhyprot*.sys",),
    "nProtect": ("npgg*.sys", "GameMon*.exe"),
    "XignCode": ("xhunter*.sys", "xldrv.sys"),
    "PunkBuster": ("PnkBstr*.sys", "PnkBstr*.exe"),
    "完美世界": ("MessageTransfer.sys",),
}

# 身份核验：厂商 → 预期签名者关键字（小写子串匹配，宽松覆盖各家证书 CN 写法）。
# 名字可以撞，签名者撞不了 —— 只有「文件存在 + 有效签名 + 签名者匹配」才允许
# 一键停用；其余标「身份未核验」仅查看（思路来自 anticheat-switchboard）。
VENDOR_SIGNERS = {
    "腾讯 ACE": ("tencent", "腾讯", "anticheatexpert", "aceville"),
    "完美世界": ("perfect world", "perfectworld", "wanmei", "wmgp",
                "完美世界", "征奇"),
    "Easy Anti-Cheat": ("epic games", "easy anti-cheat", "easyanticheat"),
    "BattlEye": ("battleye", "bastian heppe"),
    "Riot Vanguard": ("riot games",),
    "FACEIT": ("faceit", "turtle entertainment", "esl gaming"),
    "miHoYo": ("mihoyo", "cognosphere", "米哈游"),
    "nProtect": ("inca internet", "nprotect", "ahnlab"),
    "XignCode": ("wellbia",),
    "PunkBuster": ("even balance", "punkbuster"),
}

# 与组件配套的常驻用户态进程（停用后可选一并结束；按进程名精确匹配）
EXTRA_PROCS = {
    "腾讯 ACE": ("SGuard64.exe", "SGuardSvc64.exe"),
    "Riot Vanguard": ("vgtray.exe",),
    "完美世界": ("WmgpOptimizer.exe",),
}

# 内置名单：按精确服务名识别（大小写不敏感），扫不到的项不显示。
# kind 由注册表 Type / Start 动态判定；desc 是给用户看的一句话。
CATALOG = (
    # ---- 腾讯 ACE（AntiCheatExpert）----
    {"name": "AntiCheatExpert Service", "vendor": "腾讯 ACE",
     "desc": "ACE 用户态服务（SGuardSvc64.exe 的控制服务）"},
    {"name": "AntiCheatExpert Protection", "vendor": "腾讯 ACE",
     "desc": "ACE 用户态反作弊组件"},
    {"name": "ACE-BASE", "vendor": "腾讯 ACE", "desc": "ACE 内核驱动（基础）"},
    {"name": "ACE-GAME", "vendor": "腾讯 ACE", "desc": "ACE 内核驱动（游戏内）"},
    {"name": "ACE-BOOT", "vendor": "腾讯 ACE", "desc": "ACE 引导驱动（开机最先加载）"},
    {"name": "ACE-ADVT", "vendor": "腾讯 ACE", "desc": "ACE 相关组件"},
    # ---- 完美世界竞技平台（PAC）----
    {"name": "MessageTransfer", "vendor": "完美世界", "desc": "完美平台反作弊文件过滤驱动（会拦 VirtualBox 等虚拟机）"},
    {"name": "PWAService", "vendor": "完美世界", "desc": "完美世界竞技平台服务"},
    {"name": "PerfectWorldAntiCheat", "vendor": "完美世界", "desc": "完美世界反作弊组件"},
    {"name": "PAC", "vendor": "完美世界", "desc": "完美世界竞技平台反作弊组件"},
    # ---- Easy Anti-Cheat（Epic）----
    {"name": "EasyAntiCheat", "vendor": "Easy Anti-Cheat", "desc": "EAC 反作弊服务"},
    {"name": "EasyAntiCheat_EOS", "vendor": "Easy Anti-Cheat", "desc": "EAC 服务（Epic Online Services 版）"},
    # ---- BattlEye ----
    {"name": "BEService", "vendor": "BattlEye", "desc": "BattlEye 用户态服务"},
    {"name": "BEDaisy", "vendor": "BattlEye", "desc": "BattlEye 内核驱动"},
    # ---- Riot Vanguard ----
    {"name": "vgc", "vendor": "Riot Vanguard", "desc": "Vanguard 用户态服务"},
    {"name": "vgk", "vendor": "Riot Vanguard", "desc": "Vanguard 内核驱动（开机加载）"},
    # ---- FACEIT ----
    {"name": "FACEITService", "vendor": "FACEIT", "desc": "FACEIT 反作弊服务"},
    {"name": "FACEIT", "vendor": "FACEIT", "desc": "FACEIT 反作弊组件"},
    # ---- 米哈游 mhyprot ----
    {"name": "mhyprot2", "vendor": "miHoYo", "desc": "米哈游反作弊服务/驱动（原神等，退出游戏后常驻）"},
    # ---- nProtect GameGuard ----
    {"name": "npggsvc", "vendor": "nProtect", "desc": "GameGuard 反作弊服务"},
    # ---- XignCode3（Wellbia）----
    {"name": "xhunter1", "vendor": "XignCode", "desc": "XignCode3 内核驱动"},
    # ---- PunkBuster ----
    {"name": "PnkBstrA", "vendor": "PunkBuster", "desc": "PunkBuster 服务 A"},
    {"name": "PnkBstrB", "vendor": "PunkBuster", "desc": "PunkBuster 服务 B"},
)

_BY_LOW = {c["name"].lower(): c for c in CATALOG}
ANTICHEAT_CATALOG = CATALOG          # 公开别名（server 再导出给界面/测试用）

_START_TEXT = {0: "引导启动", 1: "系统启动", 2: "自动", 3: "手动", 4: "已禁用"}
_SC_START_ARG = {0: "boot", 1: "system", 2: "auto", 3: "demand", 4: "disabled"}
_STATE_TEXT = {1: "已停止", 2: "正在启动", 3: "正在停止", 4: "运行中",
               5: "正在继续", 6: "正在暂停", 7: "已暂停"}


def _read_service(name):
    """读注册表里的服务/驱动项：{start, type, display, img, delayed}；不存在 None。"""
    if winreg is None or not name:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\%s" % name) as k:
            def _v(field):
                try:
                    return winreg.QueryValueEx(k, field)[0]
                except OSError:
                    return None
            start = _v("Start")
            if start is None:
                return None
            typ = _v("Type")
            return {"name": name, "start": int(start), "type": int(typ or 0),
                    "display": str(_v("DisplayName") or ""),
                    "img": str(_v("ImagePath") or ""),
                    "delayed": bool(_v("DelayedAutoStart") or 0)}
    except (OSError, ValueError, TypeError):
        return None


def _kind_text(start, typ):
    if int(typ or 0) & 0x30:
        return "服务"
    if int(start) in (0, 1):
        return "引导驱动" if int(start) == 0 else "系统驱动"
    return "内核驱动"


def _snap_load():
    try:
        with open(SNAP_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _snap_save(d):
    try:
        os.makedirs(os.path.dirname(SNAP_FILE), exist_ok=True)
        tmp = SNAP_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, SNAP_FILE)
        return True
    except OSError:
        return False


def _norm_img(img):
    """镜像路径归一化（比较身份用）：去引号、统一小写与斜杠。"""
    s = str(img or "").strip().strip('"').replace("/", "\\").lower()
    return s


def _snap_clear():
    """清空记录（仅供测试/重置用）。"""
    try:
        os.remove(SNAP_FILE)
    except OSError:
        pass


# ---- 身份核验用的批量验签与轻量进程快照（原病毒排查模块移除后内联）----

_SCRIPT_EXT = (".bat", ".cmd", ".vbs", ".vbe", ".js", ".jse", ".ps1", ".hta")

_SIG_STATUS = {
    "valid": ("已签名", True),
    "notsigned": ("未签名", False),
    "hashmismatch": ("签名无效（内容被改动）", False),
    "nottrusted": ("不受信任", False),
    "unknownerror": ("校验失败", False),
    "notsupportedfileformat": ("无法校验", False),
    "error": ("校验失败", False),
}


def _signer_cn(subject):
    sx = str(subject or "").strip()
    m = re.search(r"(?:^|,\s*)CN=([^,]+)", sx)
    return (m.group(1).strip() if m else sx)[:80]


def _sig_batch(paths):
    """批量 Authenticode 校验（PowerShell Get-AuthenticodeSignature，支持目录签名）。

    返回 {normcase(path): (状态文字, 签名者, 有效)}。
    """
    out = {}
    todo = []
    for p in paths:
        p = str(p or "")
        if not p or not os.path.isfile(p):
            continue
        ext = os.path.splitext(p)[1].lower()
        if ext in _SCRIPT_EXT:
            out[os.path.normcase(p)] = ("脚本（无签名）", "", False)
            continue
        k = os.path.normcase(p)
        if k not in out:
            out[k] = None
            todo.append(p)
    if not todo:
        return out

    def _one_chunk(chunk):
        tmp = None
        res = {}
        try:
            os.makedirs(DATA, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix="ac_sig_", suffix=".txt", dir=DATA)
            with os.fdopen(fd, "w", encoding="utf-8-sig", newline="\n") as f:
                f.write("\n".join(chunk))
            script = (
                "$ErrorActionPreference='SilentlyContinue';"
                "Get-Content -LiteralPath '%s' -Encoding UTF8 | ForEach-Object {"
                " $p=$_;"
                " if($p -and (Test-Path -LiteralPath $p -PathType Leaf)){"
                "  try { $s=Get-AuthenticodeSignature -LiteralPath $p;"
                "   $sub=if($s.SignerCertificate){[string]$s.SignerCertificate.Subject}else{''};"
                "   '{0}|||{1}|||{2}' -f [string]$s.Status,$sub,$p"
                "  } catch { '{0}|||{1}|||{2}' -f 'Error','',$p } } }"
                % str(tmp).replace("'", "''"))
            _rc, txt = ps(script, timeout=120)
            for raw in (txt or "").splitlines():
                parts = raw.rstrip("\r").split("|||")
                if len(parts) < 3:
                    continue
                st_raw = parts[0].strip()
                sub = "|||".join(parts[1:-1]) if len(parts) > 3 else parts[1]
                pp = parts[-1].strip()
                k = os.path.normcase(pp)
                label, ok = _SIG_STATUS.get(st_raw.lower(),
                                            (st_raw or "校验失败", False))
                res[k] = (label, _signer_cn(sub) if ok else "", ok)
        except Exception:
            pass
        finally:
            try:
                if tmp and os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
        return res

    nchunk = 3 if len(todo) > 60 else 1
    try:
        if nchunk == 1:
            out.update(_one_chunk(todo))
        else:
            from concurrent.futures import ThreadPoolExecutor
            chunks = [todo[i::nchunk] for i in range(nchunk)]
            with ThreadPoolExecutor(max_workers=nchunk) as ex:
                for res in ex.map(_one_chunk, chunks):
                    out.update(res)
    except Exception:
        pass
    for k, v in list(out.items()):
        if v is None:
            out[k] = ("校验失败", "", False)
    return out


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD),
                ("th32ProcessID", wt.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wt.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


def _proc_map():
    """运行中的进程：小写 exe 名 → [PID, ...]（Toolhelp32）。"""
    out = {}
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
        k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32FirstW.restype = wt.BOOL
        k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32NextW.restype = wt.BOOL
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = wt.BOOL
        snap = k32.CreateToolhelp32Snapshot(0x2, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return out
        try:
            e = _PROCESSENTRY32W()
            e.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = k32.Process32FirstW(snap, ctypes.byref(e))
            while ok:
                nm = (e.szExeFile or "").lower()
                if nm:
                    out.setdefault(nm, []).append(int(e.th32ProcessID))
                ok = k32.Process32NextW(snap, ctypes.byref(e))
        finally:
            k32.CloseHandle(snap)
    except Exception:
        return {}
    return out


def _resolve_image(img):
    """把服务 ImagePath 解析成可校验的磁盘路径。

    处理：引号包裹、尾部参数（`...\\eac.exe -service`）、`\\??\\` / `\\\\?\\` 前缀、
    `\\SystemRoot\\`、相对 `System32\\`、环境变量。
    """
    s = str(img or "").strip()
    if not s:
        return ""
    if s.startswith('"'):
        end = s.find('"', 1)
        s = s[1:end] if end > 0 else s.strip('"')
    else:
        m = re.match(r"^(.*?\.(?:exe|sys|dll))(?=\s|$)", s, re.I)
        if m:
            s = m.group(1)
    s = s.strip().strip('"')
    low = s.lower()
    if low.startswith("\\??\\") or low.startswith("\\\\?\\"):
        s = s[4:]
    low = s.lower()
    win = os.environ.get("SystemRoot", r"C:\Windows")
    if low.startswith("\\systemroot\\"):
        s = os.path.join(win, s[len("\\systemroot\\"):])
    elif low.startswith("system32\\"):
        s = os.path.join(win, s)
    s = os.path.expandvars(s)
    try:
        return os.path.normpath(s) if s else ""
    except Exception:
        return s


def _file_identity(cat, img, sigmap=None):
    """身份核验：镜像路径 + 数字签名 + 签名者是否匹配预期厂商（只读）。"""
    vendor = str((cat or {}).get("vendor") or "")
    path = _resolve_image(img)
    out = {"image_path": path, "file_exists": False, "signed": False,
           "signer": "", "identity_ok": False,
           "identity_text": "未核验", "identity_note": ""}
    if not path:
        out["identity_text"] = "无镜像路径"
        out["identity_note"] = "服务没有 ImagePath"
        return out
    exists = os.path.isfile(path)
    out["file_exists"] = exists
    if not exists:
        out["identity_text"] = "镜像不存在"
        out["identity_note"] = "镜像文件不存在（可能已卸载或路径失效）"
        return out
    label, signer, ok = "", "", False
    if isinstance(sigmap, dict):
        v = sigmap.get(os.path.normcase(path))
        if v is not None:
            label, signer, ok = v
    if not label:
        # 单文件兜底：Get-AuthenticodeSignature 批量验签口径
        try:
            _m = _sig_batch([path]) or {}
            v = _m.get(os.path.normcase(path))
            if v:
                label, signer, ok = v
        except Exception:
            pass
    if not label:
        try:
            import server as _S
            st, pub = _S.file_signature(path)
            label, signer, ok = st, pub, (st == "已签名")
        except Exception:
            label, signer, ok = "校验失败", "", False
    # 签名者可能有多个来源：PowerShell Get-AuthenticodeSignature 给主签名（部分
    # WHQL 驱动显示为 Microsoft 硬件兼容性发布者）；WinVerifyTrust 给另一个
    # （内嵌厂商签名，如 ANTICHEATEXPERT.COM / PerfectWorld Ltd.）。两路都算。
    signers = []
    if ok and signer:
        signers.append(str(signer))
    try:
        import server as _S
        st2, pub2 = _S.file_signature(path)
        if st2 == "已签名" and pub2:
            if str(pub2) not in signers:
                signers.append(str(pub2))
            ok = True
    except Exception:
        pass
    out["signer"] = " / ".join(signers[:3])
    out["signed"] = bool(ok)
    if not ok:
        out["identity_text"] = label or "未签名"
        out["identity_note"] = "数字签名校验未通过（%s）" % (label or "未签名")
        return out
    keys = VENDOR_SIGNERS.get(vendor)
    low_signers = [x.lower() for x in (signers or [out["signer"]])]
    match = (any(any(k in sl for k in keys) for sl in low_signers)
             if keys else True)
    if not match:
        out["identity_text"] = "签名者不符"
        out["identity_note"] = ("签名者不是预期厂商（%s；实际：%s）"
                                % (" / ".join(keys or ()),
                                   out["signer"] or "未知"))
        return out
    out["identity_ok"] = True
    out["identity_text"] = "✓ 已核验"
    out["identity_note"] = "签名者：%s" % (out["signer"] or "有效签名")
    return out


def _procs_for(cat, img):
    """该组件关联的用户态进程名列表（镜像 exe 名 + 已知配套进程），去重保序。"""
    out = []
    path = _resolve_image(img)
    base = os.path.basename(path) if path else ""
    if base.lower().endswith(".exe") and base.lower() not in ("svchost.exe", "services.exe"):
        out.append(base)
    for nm in EXTRA_PROCS.get(str((cat or {}).get("vendor") or ""), ()):
        if nm not in out:
            out.append(nm)
    return out


def _proc_pids_for(names):
    """按 exe 名查当前运行的 PID（排除本进程）。"""
    try:
        m = _proc_map() or {}
    except Exception:
        return []
    me = os.getpid()
    out = []
    for nm in names or []:
        for p in m.get(str(nm).lower(), []) or []:
            try:
                p = int(p)
            except (TypeError, ValueError):
                continue
            if p != me and p not in out:
                out.append(p)
    return out


def _kill_pids(pids):
    try:
        from services.sysctl import kill_processes
        return kill_processes(pids)
    except Exception as e:
        return {"ok": [], "fail": [(p, str(e)) for p in pids], "protected": []}


def _discover_ace_dynamic():
    """枚举 `Services` 下 `ACE-` 前缀、且不在内置名单里的服务（只读）。

    ACE 新版会带哈希 / 版本后缀的服务名（如 `ACE-CORE1000` / `ACE-CORE2000`），
    内置精确名单扫不到。这里按「服务名前缀 + 镜像签名者」识别，签名者必须
    匹配腾讯 ACE（`VENDOR_SIGNERS`），否则在 `anticheat_scan` 里会被判「身份未
    核验」只读展示，不会误伤同名其它软件。
    """
    if winreg is None:
        return []
    out = []
    base = r"SYSTEM\CurrentControlSet\Services"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base, 0,
                            winreg.KEY_READ) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                low = sub.lower()
                if not low.startswith("ace-"):
                    continue
                if sub in _BY_LOW:          # 已在内置名单里，别重复
                    continue
                info = _read_service(sub)
                if info is None:
                    continue
                out.append((sub, info))
    except OSError:
        pass
    return out


def anticheat_scan():
    """扫描本机已安装名单内的反作弊组件（只读）。

    返回列表（名单顺序），每项：
      {name, vendor, desc, kind, display, img, image_path, file_exists, signed,
       signer, identity_ok, identity_text, identity_note, procs, start,
       start_text, state, state_text, running, recorded, orig_start_text,
       orig_running, readonly, can_disable, can_restore}
    身份核验（镜像文件存在 + 有效签名 + 签名者匹配厂商）未通过时只读，不允许停用。
    """
    snap = _snap_load()
    present = []
    paths = []
    for c in CATALOG:
        info = _read_service(c["name"])
        if info is None:
            continue
        present.append((c, info))
        p = _resolve_image(info.get("img"))
        if p and os.path.isfile(p):
            paths.append(p)
    # 动态发现：ACE- 前缀、名单外的服务（vendor 固定腾讯 ACE，靠签名核验兜底）
    for _dn, _di in _discover_ace_dynamic():
        _dc = {"name": _dn, "vendor": "腾讯 ACE",
               "desc": "ACE 动态组件（名单外，按服务名前缀 + 签名核验识别）"}
        present.append((_dc, _di))
        _dp = _resolve_image(_di.get("img"))
        if _dp and os.path.isfile(_dp):
            paths.append(_dp)
    sigmap = {}
    if paths:
        try:
            sigmap = _sig_batch(paths) or {}
        except Exception:
            sigmap = {}
    out = []
    for c, info in present:
        low = c["name"].lower()
        rec = snap.get(low)
        st = service_state(c["name"])
        start = int(info["start"])
        boot = start in (0, 1)
        ident = _file_identity(c, info.get("img"), sigmap)
        ident_ok = bool(ident.get("identity_ok"))
        out.append({
            "name": c["name"], "vendor": c["vendor"], "desc": c["desc"],
            "kind": _kind_text(start, info["type"]),
            "display": info["display"] or c["name"], "img": info["img"],
            "image_path": ident["image_path"], "file_exists": ident["file_exists"],
            "signed": ident["signed"], "signer": ident["signer"],
            "identity_ok": ident_ok, "identity_text": ident["identity_text"],
            "identity_note": ident["identity_note"],
            "procs": _procs_for(c, info.get("img")),
            "start": start, "start_text": _START_TEXT.get(start, str(start)),
            "state": st,
            "state_text": _STATE_TEXT.get(st, "未知") if st is not None else "未知",
            "running": st == 4,
            "recorded": bool(rec),
            "orig_start": (rec or {}).get("start"),
            "orig_start_text": _START_TEXT.get((rec or {}).get("start"),
                                               str((rec or {}).get("start"))) if rec else "",
            "orig_running": bool((rec or {}).get("running")) if rec else False,
            # 引导 / 系统启动组件没有本页记录时只读；身份核验未通过也一律只读
            "readonly": (boot and not rec) or (not ident_ok and not rec),
            "can_disable": ident_ok and (not boot or bool(rec)) and start != 4,
            "can_restore": bool(rec),
        })
    return out


def _cfg_start(name, start, delayed=False):
    """经 SCM 改启动类型并回读确认。返回 (ok, why)。"""
    val = int(start)
    arg = _SC_START_ARG.get(val, "demand")
    if val == 2 and delayed:
        arg = "delayed-auto"
    rc, o = run(["sc", "config", name, "start=", arg], timeout=30)
    info = _read_service(name)
    got = None if info is None else int(info["start"])
    if rc == 0 and got == val:
        return True, ""
    if rc != 0:
        why = " ".join(str(o or "").split())[:140] or ("sc 退出码 %d" % rc)
        return False, why
    return False, ("命令返回成功，但启动类型没变（当前 %s，目标 %s；"
                   "可能被安全软件 / 自保护拦截）"
                   % (_START_TEXT.get(got, str(got)), _START_TEXT.get(val, str(val))))


def _stop(name):
    """停止服务 / 驱动并回读。返回 (ok, why)。"""
    st0 = service_state(name)
    if st0 == 1:
        return True, ""
    rc, o = run(["sc", "stop", name], timeout=45)
    st = service_state(name)
    if st in (1, 3) or (st is None and rc == 0):
        return True, ""
    why = " ".join(str(o or "").split())[:140] or ("当前状态：%s" % _STATE_TEXT.get(st, "未知"))
    return False, why


def _start(name):
    """启动服务 / 驱动并回读。返回 (ok, why)。"""
    st0 = service_state(name)
    if st0 in (2, 4):
        return True, ""
    rc, o = run(["sc", "start", name], timeout=45)
    st = service_state(name)
    if st in (2, 4) or (st is None and rc == 0):
        return True, ""
    why = " ".join(str(o or "").split())[:140] or ("当前状态：%s" % _STATE_TEXT.get(st, "未知"))
    return False, why


def anticheat_disable(name, kill_procs=False):
    """停止并禁止所选反作弊组件开机自启。返回 {ok, msg}。

    流程：校验管理员 → 读当前状态 → 身份核验（镜像 + 签名者）→ 写原始状态记录
    （已有记录不覆盖）→ sc config start= disabled（回读确认）→ sc stop（回读）→
    可选结束关联用户态进程（kill_procs=True）→ 记入通用禁用记录。
    """
    c = _BY_LOW.get(str(name or "").lower())
    if c is None:
        return {"ok": False, "msg": "未知组件（不在反作弊名单内）"}
    name = c["name"]
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（修改服务 / 驱动启动类型）"}
    info = _read_service(name)
    if info is None:
        return {"ok": False, "msg": "服务不存在（未安装或已卸载）"}
    start = int(info["start"])
    low = name.lower()
    snap = _snap_load()
    rec = snap.get(low)
    if start in (0, 1) and not rec:
        return {"ok": False, "msg": "引导 / 系统启动组件仅查看，不提供一键停用（请用官方退出 / 卸载流程）"}
    if start == 4 and rec:
        return {"ok": True, "msg": "已经是禁用状态（原始状态已记录，可点「恢复所选」还原）"}
    ident = _file_identity(c, info.get("img"), None)
    if not ident.get("identity_ok"):
        return {"ok": False,
                "msg": "身份核验未通过（%s）：已拒绝停用，请先核对官方安装包或走官方卸载 / 修复流程"
                       % (ident.get("identity_text") or "未通过")}
    newly = rec is None
    if newly:
        # 写记录失败就拒绝继续：没有原始状态将来无法还原
        rec = {"name": name, "display": info["display"], "img": info["img"],
               "start": start, "delayed": bool(info["delayed"]),
               "running": service_state(name) == 4,
               "at": time.strftime("%Y-%m-%d %H:%M:%S")}
        snap[low] = rec
        if not _snap_save(snap):
            return {"ok": False, "msg": "原始状态记录写入失败（为安全起见不执行改动）"}
    ok, why = _cfg_start(name, 4)
    if not ok:
        if newly:
            snap.pop(low, None)
            _snap_save(snap)
        return {"ok": False, "msg": "禁用启动失败：%s" % why}
    ok_stop, why_stop = _stop(name)
    try:
        disabled_record_add("service", name=name)
    except Exception:
        pass                                # 刻意静默：附加记录失败不影响主结果
    msg = "已停止并禁用启动（原：%s）" % _START_TEXT.get(int(rec.get("start", 3)),
                                                      str(rec.get("start")))
    if not ok_stop:
        msg = "已禁用启动，但停止未成功（%s；重启后不再加载）" % why_stop
    if kill_procs:
        procs = _procs_for(c, info.get("img"))
        pids = _proc_pids_for(procs)
        if not procs:
            msg += "；该组件没有可结束的用户态进程"
        elif not pids:
            msg += "；未发现运行中的关联进程（%s）" % " / ".join(procs)
        else:
            kr = _kill_pids(pids) or {}
            k_ok = len(kr.get("ok") or [])
            k_fail = len(kr.get("fail") or [])
            k_prot = len(kr.get("protected") or [])
            msg += "；已结束关联进程 %d 个" % k_ok
            if k_fail or k_prot:
                msg += "（%d 个未结束%s）" % (
                    k_fail + k_prot,
                    "，%d 个受保护跳过" % k_prot if k_prot else "")
    return {"ok": True, "msg": msg}


def anticheat_restore(name):
    """按记录把组件还原到停用前的启动类型（原来在运行的会尝试重新启动）。"""
    c = _BY_LOW.get(str(name or "").lower())
    if c is None:
        return {"ok": False, "msg": "未知组件（不在反作弊名单内）"}
    name = c["name"]
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（修改服务 / 驱动启动类型）"}
    snap = _snap_load()
    low = name.lower()
    rec = snap.get(low)
    if not rec:
        return {"ok": False, "msg": "没有原始状态记录（不是在本页停用的，或记录已丢失）；"
                                    "可到「系统服务」页手动改回启动类型"}
    info = _read_service(name)
    if info is None:
        return {"ok": False, "msg": "服务已不存在（可能已被卸载 / 更新），不套用旧记录"}
    old_img = _norm_img(rec.get("img"))
    cur_img = _norm_img(info.get("img"))
    if old_img and cur_img and old_img != cur_img:
        return {"ok": False, "msg": "服务镜像路径已变化（组件被更新 / 替换），不套用旧记录；"
                                    "请用游戏平台官方修复"}
    want = int(rec.get("start", 3))
    ok, why = _cfg_start(name, want, delayed=bool(rec.get("delayed")))
    if not ok:
        return {"ok": False, "msg": "恢复启动类型失败：%s" % why}
    note = "已恢复为「%s」" % _START_TEXT.get(want, str(want))
    if rec.get("running") and want != 4 and service_state(name) != 4:
        ok_s, why_s = _start(name)
        if ok_s:
            note += "并重新启动"
        else:
            note += "（服务启动未成功：%s；可能需要重启或由游戏平台拉起）" % why_s
    snap.pop(low, None)
    if not _snap_save(snap):
        # 状态已恢复但记录没删掉：保留文件让用户可重试，只如实提示
        return {"ok": True, "msg": note + "（记录清理失败，可稍后再点一次恢复）"}
    try:
        disabled_record_del("service", name=name)
    except Exception:
        pass                                # 刻意静默：附加记录失败不影响主结果
    return {"ok": True, "msg": note}


# ------------------------------------------------------------------ 彻底卸载（按厂商族）
#
# 设计参考（只借鉴流程与边界，没有复用代码）：
#   · anujkoranga2402/ace-anticheatexpert-uninstaller（2026-10，无 license 声明）：
#       「Scan 只读预览 → 逐项确认 → 删除 → 汇总报告」三段式；删除前对每项名字
#       重新精确校验（无通配删除）；服务 sc stop 停不下来时走 sc delete 让 SCM
#       在重启后收尾（1072 = 已标记待删除）；驱动文件对应的服务还没注销就跳过，
#       提示重启后再跑；目录删不掉重试并标「需重启」。
#   · Frankfurt525414/Anti-Cheat-Removers（MIT）：按厂商逐个 停服务 → sc delete →
#       taskkill 关联进程 → 删驱动 / 目录 / 注册表键。
#   · yourpovv/VAN-Uninstaller（MIT）：先结束用户态进程 → 停服务 → sc delete →
#       再删安装目录 → 提示重启 Riot。
#   · 开源批量卸载器（Apache-2.0，GitHub 2.3 万★）：卸载前先备份（注册表导出 / 还原点）、
#       结束后扫描残留并复核。
#
# 本实现的边界（比上面脚本更保守）：不永久删除任何文件（移入隔离区可手工移回）；
# 只对身份核验通过（镜像存在 + 有效签名 + 签名者匹配厂商）的组件动手；
# 不动游戏本体与共享平台目录（如完美世界竞技平台只移走 MessageTransfer.sys）。


def _dir_stats(d):
    total, cnt = 0, 0
    try:
        for dp, _dn, fs in os.walk(d):
            for f in fs:
                try:
                    total += os.path.getsize(os.path.join(dp, f))
                    cnt += 1
                except OSError:
                    pass
    except OSError:
        pass
    return total, cnt


def _service_key_exists(name):
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\%s" % name):
            return True
    except OSError:
        return False


def _backup_service_key(name, stamp):
    try:
        return _reg_backup("HKLM", r"SYSTEM\CurrentControlSet\Services\%s" % name,
                           stamp) or ""
    except Exception:
        return ""


# 最近一次 sc delete 的退出码（1072=已标记待删除，重启后由 SCM 收尾；1060=本就不存在）
_SVC_DEL_RC = {}


def _delete_service_key(name):
    """通过 SCM 删服务：`sc delete <name>`（不裸删注册表 Services 键 —— 裸删会让
    SCM 缓存 / 正在运行的驱动状态不一致，见 ACE-Uninstaller 的做法）。
    返回 True = 已删 / 本就不存在；False = 失败或已标记待删除（看 _SVC_DEL_RC）。"""
    try:
        rc, _out = run(["sc", "delete", name], timeout=30)
    except Exception:
        rc = -1
    try:
        rc = int(rc)
    except (TypeError, ValueError):
        rc = -1
    _SVC_DEL_RC[name] = rc
    return rc in (0, 1060)


def anticheat_uninstall_plan(names, rows=None):
    """只读预估：所选组件按厂商族要删哪些服务键 / 文件 / 目录。"""
    names = [str(n) for n in (names or []) if str(n)]
    if not names:
        return {"vendors": [], "items": [], "n_service": 0, "n_file": 0,
                "n_dir": 0, "total_bytes": 0, "names": []}
    if rows is None:
        rows = anticheat_scan()
    by_name = {r.get("name"): r for r in (rows or [])}
    vendors = []
    for nm in names:
        r = by_name.get(nm)
        if r and r.get("vendor") not in vendors:
            vendors.append(r.get("vendor"))
    items, seen = [], set()

    def _add(kind, target, size=0, note=""):
        key = (kind, os.path.normcase(str(target)))
        if key in seen:
            return
        seen.add(key)
        items.append({"kind": kind, "target": str(target), "size": int(size),
                      "note": note})

    win = os.environ.get("SystemRoot", r"C:\Windows")
    bases = {
        "Program Files": os.environ.get("ProgramFiles", r"C:\Program Files"),
        "Program Files (x86)": os.environ.get("ProgramFiles(x86)",
                                              r"C:\Program Files (x86)"),
        "ProgramData": os.environ.get("ProgramData", r"C:\ProgramData"),
    }
    for v in vendors:
        for r in (rows or []):
            if r.get("vendor") != v:
                continue
            _add("service", r["name"], 0, r.get("display") or "")
            p = r.get("image_path") or ""
            if p and os.path.isfile(p):
                try:
                    _add("file", p, os.path.getsize(p))
                except OSError:
                    _add("file", p, 0)
        for rel in VENDOR_DIRS.get(v, ()):
            first, _, rest = rel.partition("\\")
            base = bases.get(first)
            if not base:
                continue
            d = os.path.join(base, rest)
            if os.path.isdir(d):
                sz, _n = _dir_stats(d)
                _add("dir", d, sz)
        for pat in VENDOR_FILE_GLOBS.get(v, ()):
            low = pat.lower()
            for sub in (os.path.join(win, "System32", "drivers"),
                        os.path.join(win, "System32")):
                if not os.path.isdir(sub):
                    continue
                try:
                    fns = os.listdir(sub)
                except OSError:
                    continue
                for fn in fns:
                    if not fnmatch.fnmatch(fn.lower(), low):
                        continue
                    fp = os.path.join(sub, fn)
                    if os.path.isfile(fp):
                        try:
                            _add("file", fp, os.path.getsize(fp))
                        except OSError:
                            _add("file", fp, 0)
    # 目录已计划整体移走时，跳过落在目录里的文件项（避免目录先移走导致文件项失败）
    dir_prefixes = [os.path.normcase(x["target"]).rstrip("\\") + "\\"
                    for x in items if x["kind"] == "dir"]
    if dir_prefixes:
        items = [x for x in items
                 if not (x["kind"] == "file"
                         and any(os.path.normcase(x["target"]).startswith(d)
                                 for d in dir_prefixes))]
    # 卸载前要结束的关联用户态进程（按所选组件汇总；确认框会列出来）
    procs = []
    for nm in names:
        for p in ((by_name.get(nm) or {}).get("procs") or ()):
            if p not in procs:
                procs.append(p)
    return {"vendors": vendors, "items": items,
            "n_service": sum(1 for x in items if x["kind"] == "service"),
            "n_file": sum(1 for x in items if x["kind"] == "file"),
            "n_dir": sum(1 for x in items if x["kind"] == "dir"),
            "total_bytes": sum(x["size"] for x in items
                               if x["kind"] in ("file", "dir")),
            "procs": procs,
            "names": names}


def _move_to_quarantine(path, qdir, sub):
    """把文件/目录移入隔离区（不永久删除），返回 (ok, dest, why)。"""
    base = os.path.basename(path.rstrip("\\/")) or "item"
    dest_dir = os.path.join(qdir, sub)
    dest = os.path.join(dest_dir, base)
    i = 1
    while os.path.exists(dest):
        dest = os.path.join(dest_dir, "%d_%s" % (i, base))
        i += 1
    try:
        os.makedirs(dest_dir, exist_ok=True)
        shutil.move(path, dest)
    except OSError as e:
        return False, "", str(e)
    if os.path.exists(path) or not os.path.exists(dest):
        return False, dest, "移动后核对失败（原位置仍存在或隔离文件缺失）"
    return True, dest, ""


def anticheat_uninstall(names, rows=None):
    """彻底卸载所选组件（按厂商族）：结束关联进程 → 停服务并 SCM 删除服务 →
    把驱动/程序文件与专属目录移入隔离区（不永久销毁，可手工移回）→ 收尾复核。

    顺序与边界参考本节开头的开源实现（进程 → 服务 → 文件 → 复核）。
    安全闸：需要管理员；身份核验未通过的组件拒绝卸载；服务 .reg 备份失败则不删；
    只动已知反作弊位置，不动游戏本体与共享平台目录。
    返回 {ok, msg, results, quarantine, pending, remaining}：
      pending   = 需重启后生效的项（服务已标记删除 / 文件被占用 / 对应服务待重启）
      remaining = 复核后仍在的项（不含 pending）
    """
    names = [str(n) for n in (names or []) if str(n)]
    if not names:
        return {"ok": False, "msg": "没有选中任何反作弊组件", "results": [],
                "pending": [], "remaining": []}
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（删除服务注册表键与驱动文件）",
                "results": [], "pending": [], "remaining": []}
    if rows is None:
        rows = anticheat_scan()
    by_name = {r.get("name"): r for r in (rows or [])}
    sel = [by_name[n] for n in names if n in by_name]
    if not sel:
        return {"ok": False, "msg": "所选组件不在扫描结果中（未安装或名单外）",
                "results": [], "pending": [], "remaining": []}
    bad = [r["name"] for r in sel if not r.get("identity_ok")]
    if bad:
        return {"ok": False,
                "msg": "身份核验未通过，拒绝卸载：%s（请核对官方安装包或走官方卸载流程）"
                       % "、".join(bad),
                "results": [], "pending": [], "remaining": []}
    plan = anticheat_uninstall_plan(names, rows=rows)
    if not plan["items"]:
        return {"ok": False, "msg": "没有找到可卸载的服务 / 文件", "results": [],
                "pending": [], "remaining": []}
    stamp = time.strftime("%Y%m%d_%H%M%S")
    qdir = os.path.join(QUAR_ROOT, stamp)
    manifest = []          # 记录每个移入隔离区的文件的原始路径（供一键还原）
    results, pending = [], []
    svc_ok = svc_pend = svc_fail = 0
    file_ok = file_pend = file_fail = 0
    moved_bytes = 0

    # 0) 先结束关联的用户态进程（否则它们占着目录 / 文件，后面必然移不走）
    procs = list(plan.get("procs") or [])
    if procs:
        pids = _proc_pids_for(procs)
        if pids:
            kr = _kill_pids(pids) or {}
            k_ok = len(kr.get("ok") or [])
            k_bad = len(kr.get("fail") or []) + len(kr.get("protected") or [])
            results.append({"ok": k_bad == 0, "kind": "proc",
                            "target": " / ".join(procs),
                            "note": "已结束关联进程 %d 个%s"
                                    % (k_ok, ("，%d 个未结束或受保护" % k_bad)
                                       if k_bad else "")})

    # 1) 服务：停（尽力）→ .reg 备份 → sc delete → 回读
    #    还没消失分两种：已标记待删除（1072）/ 停不下来（内核驱动占用）→ 需重启；
    #    其余才算失败。
    still_svc = set()          # 仍留在系统里的服务名（小写）→ 对应驱动文件标「待重启」
    for it in plan["items"]:
        if it["kind"] != "service":
            continue
        nm = it["target"]
        stop_ok, stop_why = _stop(nm)
        if not _service_key_exists(nm):
            results.append({"ok": True, "kind": "service", "target": nm,
                            "note": "服务键已不存在，跳过"})
            svc_ok += 1
            continue
        bk = _backup_service_key(nm, stamp)
        if not bk:
            results.append({"ok": False, "kind": "service", "target": nm,
                            "note": "注册表备份失败，未删除（安全起见跳过）"})
            svc_fail += 1
            still_svc.add(nm.lower())
            continue
        ok_del = bool(_delete_service_key(nm))
        rc = _SVC_DEL_RC.get(nm)
        gone = not _service_key_exists(nm)
        if gone:
            results.append({"ok": True, "kind": "service", "target": nm,
                            "note": "已删除服务（sc delete；备份 %s）" % os.path.basename(bk)})
            svc_ok += 1
            try:
                disabled_record_del("service", name=nm)
            except Exception:
                pass                        # 刻意静默：附加记录失败不影响主结果
            continue
        if rc == 1072 or ok_del or not stop_ok:
            pending.append(nm)
            still_svc.add(nm.lower())
            results.append({"ok": True, "kind": "service", "target": nm,
                            "pending": True,
                            "note": "已标记删除，需重启后生效（%s）"
                                    % ("系统提示 1072 等待删除" if rc == 1072
                                       else (stop_why or "服务仍被占用"))})
            svc_pend += 1
        else:
            results.append({"ok": False, "kind": "service", "target": nm,
                            "note": "删除服务失败（权限不足或被保护%s）"
                                    % (("：" + stop_why) if stop_why else "")})
            svc_fail += 1
            still_svc.add(nm.lower())

    # 2) 文件 / 目录：移入隔离区；对应服务还挂着的文件直接标「待重启」
    for it in plan["items"]:
        if it["kind"] not in ("file", "dir"):
            continue
        target = it["target"]
        base = os.path.splitext(os.path.basename(target.rstrip("\\/")))[0].lower()
        if it["kind"] == "file" and base in still_svc:
            pending.append(target)
            results.append({"ok": True, "kind": "file", "target": target,
                            "pending": True,
                            "note": "对应服务还挂着（待重启移除），重启后再清理此文件"})
            file_pend += 1
            continue
        ok, dest, why = _move_to_quarantine(
            target, qdir, "dirs" if it["kind"] == "dir" else "files")
        if ok:
            file_ok += 1
            moved_bytes += int(it.get("size") or 0)
            manifest.append({"kind": it["kind"], "orig": target,
                             "dest": os.path.relpath(dest, qdir)})
            results.append({"ok": True, "kind": it["kind"], "target": target,
                            "note": "已移入隔离区"})
        else:
            file_fail += 1
            note = "移入隔离区失败：%s" % (why or "被占用 / 权限不足")
            note += "（重启后再点一次「彻底卸载」清理残余）"
            results.append({"ok": False, "kind": it["kind"], "target": target,
                            "note": note})

    # 3) 收尾复核：逐项回读，仍在且不在 pending 里的列进 remaining
    remaining = []
    for it in plan["items"]:
        t = it["target"]
        try:
            alive = (_service_key_exists(t) if it["kind"] == "service"
                     else os.path.exists(t))
        except Exception:
            alive = False
        if alive and t not in pending:
            remaining.append(t)

    ok_all = (svc_fail + file_fail) == 0 and \
        (svc_ok + svc_pend + file_ok + file_pend) > 0
    msg = ("已卸载：删除服务键 %d 个、隔离文件/目录 %d 项（%.1f MB）"
           % (svc_ok, file_ok, moved_bytes / 1048576.0))
    if svc_pend or file_pend:
        msg += "；另有 %d 项需重启后生效" % (svc_pend + file_pend)
    if svc_fail or file_fail:
        msg += "，失败 %d 项" % (svc_fail + file_fail)
    if remaining:
        msg += "；复核仍有 %d 项残留（重启后再点一次彻底卸载）" % len(remaining)
    elif svc_pend or file_pend:
        msg += "；重启后再点一次「彻底卸载」清理残余"
    if file_ok:
        msg += "；隔离区：%s（未永久删除，可一键还原）" % qdir
    # 落盘原始路径映射（供「一键还原」把文件放回原处）
    if manifest:
        try:
            os.makedirs(qdir, exist_ok=True)
            with open(os.path.join(qdir, MANIFEST_NAME), "w",
                      encoding="utf-8") as f:
                json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "items": manifest}, f, ensure_ascii=False, indent=1)
        except OSError:
            pass                        # 刻意静默：映射写不进只影响还原，不影响卸载
    # 有待重启项 → 写续清状态，重启后自动清理（任务4）
    if svc_pend or file_pend:
        _resume_save({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                      "services": [x for x in pending if not os.path.isabs(str(x))],
                      "files": [x for x in pending if os.path.isabs(str(x))]})
    return {"ok": ok_all, "msg": msg, "results": results, "quarantine": qdir,
            "pending": pending, "remaining": remaining}


# ------------------------------------------------------------------ 隔离区管理（列出 / 永久删除）
# 隔离区只是「彻底卸载」移出来的旧驱动文件 + 对应服务键 .reg 备份的暂存处；
# 删掉它不影响以后重装反作弊：下次启动使用 ACE 等的游戏 / 平台时，由游戏客户端
# 重新下载并注册全套服务与驱动（本工具没改系统策略 / 权限 / 驱动签名策略）。
_STAMP_RE = re.compile(r"^\d{8}_\d{6}$")


def _fmt_stamp(stamp):
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.strptime(stamp, "%Y%m%d_%H%M%S"))
    except Exception:
        return stamp


def anticheat_quarantine_list():
    """列出卸载隔离区各批次（只读）。

    每项：{name, when, path, files:[{name,size}], count, bytes, reg_backups:[文件名]}
    """
    out = []
    try:
        names = os.listdir(QUAR_ROOT)
    except OSError:
        return out
    for nm in sorted(names, reverse=True):
        if not _STAMP_RE.match(nm):
            continue
        d = os.path.join(QUAR_ROOT, nm)
        if not os.path.isdir(d):
            continue
        files, total = [], 0
        try:
            for dp, _dn, fs in os.walk(d):
                for f in sorted(fs):
                    p = os.path.join(dp, f)
                    try:
                        sz = os.path.getsize(p)
                    except OSError:
                        sz = 0
                    files.append({"name": os.path.relpath(p, d), "size": sz})
                    total += sz
        except OSError:
            pass
        regs = []
        try:
            for f in os.listdir(BK_REGISTRY):
                if f.startswith(nm + "_") and f.lower().endswith(".reg"):
                    regs.append(f)
        except OSError:
            pass
        out.append({"name": nm, "when": _fmt_stamp(nm), "path": d,
                    "files": files, "count": len(files), "bytes": total,
                    "reg_backups": regs})
    return out


def anticheat_quarantine_delete(names):
    """永久删除所选隔离批次（连同同批次的服务键 .reg 备份），逐项回读确认。

    只允许删 QUAR_ROOT 下符合 <日期_时间> 命名的目录（防路径穿越 / 误删别的目录）。
    删除隔离区不影响重装反作弊（隔离区只是旧文件的暂存，不参与安装流程）。
    """
    names = [str(n) for n in (names or []) if str(n)]
    if not names:
        return {"ok": False, "msg": "没有选中要删除的隔离项", "results": [], "freed": 0}
    root = os.path.abspath(QUAR_ROOT)
    results = []
    ok_n = fail_n = 0
    freed = 0
    for nm in names:
        if not _STAMP_RE.match(nm):
            results.append({"ok": False, "name": nm,
                            "note": "名称不符合隔离批次格式，已拒绝"})
            fail_n += 1
            continue
        d = os.path.abspath(os.path.join(QUAR_ROOT, nm))
        if os.path.dirname(d) != root or not os.path.isdir(d):
            results.append({"ok": False, "name": nm,
                            "note": "目录不存在或不在隔离区内"})
            fail_n += 1
            continue
        try:
            sz = sum(os.path.getsize(os.path.join(dp, f))
                     for dp, _dn, fs in os.walk(d) for f in fs)
        except OSError:
            sz = 0
        try:
            shutil.rmtree(d)
        except OSError as e:
            results.append({"ok": False, "name": nm, "note": "删除失败：%s" % e})
            fail_n += 1
            continue
        if os.path.exists(d):
            results.append({"ok": False, "name": nm, "note": "删除后复核仍存在"})
            fail_n += 1
            continue
        reg_n = 0
        try:
            for f in os.listdir(BK_REGISTRY):
                if f.startswith(nm + "_") and f.lower().endswith(".reg"):
                    try:
                        os.remove(os.path.join(BK_REGISTRY, f))
                        reg_n += 1
                    except OSError:
                        pass
        except OSError:
            pass
        freed += sz
        ok_n += 1
        results.append({"ok": True, "name": nm,
                        "note": "已永久删除（释放 %.1f MB%s）"
                                % (sz / 1048576.0,
                                   ("，同时删掉 %d 个服务键备份" % reg_n)
                                   if reg_n else "")})
    ok_all = fail_n == 0 and ok_n > 0
    msg = ("已删除 %d 批隔离文件，释放 %.1f MB" % (ok_n, freed / 1048576.0)) \
        if ok_n else "删除失败"
    if fail_n:
        msg += "，失败 %d 项" % fail_n
    return {"ok": ok_all, "msg": msg, "results": results, "freed": freed}


# ------------------------------------------------------------------ 重启后自动续清（任务4）
def _resume_save(d):
    """写续清状态文件。失败静默（不阻断卸载主流程）。"""
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(RESUME_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def anticheat_resume_check():
    """读续清状态（只读）。无待续清 / 读失败都返回 None（不谎报）。"""
    if not os.path.isfile(RESUME_FILE):
        return None
    try:
        with open(RESUME_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def anticheat_resume_run():
    """重启后自动清理上次卸载未完成的服务 / 文件。无待续清返回 None。

    服务：还在就再 `sc delete` 一次（1072 待删除的通常重启后已被 SCM 收尾）；
    文件：还在就移入隔离区（服务没了，文件不再被占用）。全清完删状态文件。
    需要管理员；非管理员时返回 ok=False 并保留状态文件（下次管理员启动继续）。
    """
    pend = anticheat_resume_check()
    if not pend:
        return None
    if not is_admin():
        return {"ok": False, "done": 0, "skipped": 0, "results": [],
                "msg": "有上次未完成的卸载残余，需要管理员权限自动清理"}
    stamp = time.strftime("%Y%m%d_%H%M%S")
    qdir = os.path.join(QUAR_ROOT, stamp)
    manifest = []
    done = skipped = 0
    results = []
    for nm in (pend.get("services") or []):
        nm = str(nm)
        if _service_key_exists(nm):
            if _delete_service_key(nm) and not _service_key_exists(nm):
                done += 1
                results.append({"ok": True, "kind": "service", "target": nm,
                                "note": "重启后已删除服务"})
            else:
                skipped += 1
                results.append({"ok": False, "kind": "service", "target": nm,
                                "note": "服务仍待删除（%s）"
                                        % (_SVC_DEL_RC.get(nm) or "被占用")})
        else:
            done += 1
            results.append({"ok": True, "kind": "service", "target": nm,
                            "note": "服务键已不存在（重启后已清）"})
    for fp in (pend.get("files") or []):
        fp = str(fp)
        if os.path.isfile(fp):
            ok, dest, why = _move_to_quarantine(fp, qdir, "files")
            if ok:
                done += 1
                manifest.append({"kind": "file", "orig": fp,
                                 "dest": os.path.relpath(dest, qdir)})
                results.append({"ok": True, "kind": "file", "target": fp,
                                "note": "重启后已移入隔离区"})
            else:
                skipped += 1
                results.append({"ok": False, "kind": "file", "target": fp,
                                "note": "移入隔离区失败：%s" % (why or "被占用")})
        else:
            done += 1
            results.append({"ok": True, "kind": "file", "target": fp,
                            "note": "文件已不存在（重启后已清）"})
    if manifest:
        try:
            os.makedirs(qdir, exist_ok=True)
            with open(os.path.join(qdir, MANIFEST_NAME), "w",
                      encoding="utf-8") as f:
                json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "items": manifest}, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
    if skipped == 0:
        try:
            os.remove(RESUME_FILE)
        except OSError:
            pass
    else:
        _resume_save({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                      "services": [r["target"] for r in results
                                   if r["kind"] == "service" and not r["ok"]],
                      "files": [r["target"] for r in results
                                if r["kind"] == "file" and not r["ok"]]})
    return {"ok": skipped == 0, "done": done, "skipped": skipped,
            "results": results,
            "msg": "已自动清理 %d 项重启前未完成的卸载残余%s"
                   % (done, ("，%d 项仍待处理" % skipped) if skipped else "")}


# ------------------------------------------------------------------ 隔离区一键还原（任务2）
def _manifest_load(qdir):
    try:
        with open(os.path.join(qdir, MANIFEST_NAME), "r", encoding="utf-8") as f:
            d = json.load(f)
        items = d.get("items") if isinstance(d, dict) else None
        return items if isinstance(items, list) else []
    except (OSError, ValueError):
        return []


def anticheat_quarantine_restore(names):
    """把所选隔离批次的文件 / 目录放回原始位置（误删退路）。

    只认 QUAR_ROOT 下 <日期_时间> 命名的目录（与删除同款防路径穿越）。
    逐项：隔离区里还在 → 原位置为空则移回；原位置已有（可能重装回来了）→ 跳过。
    全部文件成功才删该批次目录；服务键 .reg 备份**保留**（不自动导入 ——
    服务由游戏 / 平台重装时重建，或可手动双击 .reg 恢复）。
    返回 {ok, msg, results, restored}。需要管理员（移回系统目录 / 驱动）。
    """
    names = [str(n) for n in (names or []) if str(n)]
    if not names:
        return {"ok": False, "msg": "没有选中要还原的隔离项", "results": [],
                "restored": 0}
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（把文件放回系统目录）",
                "results": [], "restored": 0}
    root = os.path.abspath(QUAR_ROOT)
    results = []
    restored = fail = 0
    for nm in names:
        if not _STAMP_RE.match(nm):
            results.append({"ok": False, "name": nm,
                            "note": "名称不符合隔离批次格式，已拒绝"})
            fail += 1
            continue
        qdir = os.path.abspath(os.path.join(QUAR_ROOT, nm))
        if os.path.dirname(qdir) != root or not os.path.isdir(qdir):
            results.append({"ok": False, "name": nm,
                            "note": "批次目录不存在或不在隔离区内"})
            fail += 1
            continue
        items = _manifest_load(qdir)
        if not items:
            results.append({"ok": False, "name": nm,
                            "note": "该批次没有原始路径映射（旧版隔离，无法自动还原）"})
            fail += 1
            continue
        ok_n = skip_n = err_n = 0
        for it in items:
            orig = str(it.get("orig") or "")
            dest = os.path.abspath(os.path.join(qdir, str(it.get("dest") or "")))
            if not orig:
                err_n += 1
                continue
            if not os.path.exists(dest):
                skip_n += 1               # 隔离文件已不在（被删 / 已移回）
                continue
            if os.path.exists(orig):
                skip_n += 1               # 原位置已有（重装回来了），别覆盖
                continue
            try:
                os.makedirs(os.path.dirname(orig), exist_ok=True)
                shutil.move(dest, orig)
                if os.path.exists(dest) or not os.path.exists(orig):
                    err_n += 1
                else:
                    ok_n += 1
            except OSError:
                err_n += 1
        restored += ok_n
        note = "已还原 %d 项" % ok_n
        if skip_n:
            note += "，跳过 %d 项（原位置已有或隔离文件缺失）" % skip_n
        if err_n:
            note += "，失败 %d 项" % err_n
        if err_n:
            results.append({"ok": False, "name": nm, "note": note})
            fail += 1
            continue
        # 文件已放回：删掉该批次目录；.reg 服务键备份保留（可手动恢复或游戏重装）
        try:
            shutil.rmtree(qdir)
        except OSError:
            pass
        results.append({"ok": True, "name": nm, "note": note + "；服务键备份保留"})
    ok_all = fail == 0 and restored > 0
    msg = "已还原 %d 项到原始位置" % restored if restored else "没有还原任何文件"
    if fail:
        msg += "，%d 批未完成" % fail
    return {"ok": ok_all, "msg": msg, "results": results, "restored": restored}
