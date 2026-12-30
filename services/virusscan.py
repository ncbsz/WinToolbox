# -*- coding: utf-8 -*-
"""Windows 普通病毒排查（只读取证）。

依据《从一条驱动报错揪出文件感染型病毒：Windows 病毒排查与处置思路复盘》的方法：
  1) 校准表象：读系统事件日志（SCM 7045 服务安装、7000/7023/7026 启动失败）
     做时间锚点 —— 报错文案不可信，系统原始记录才是一手证据；
  2) 枚举持久化点：服务（含内核驱动）、计划任务、Run/RunOnce 三处注册表、
     启动文件夹、WMI 事件订阅、Winlogon/AppInit/IFEO 等关键注册表项；
  3) 文件取证五要素：路径、属性（隐藏/系统）、数字签名、版本元数据、SHA-256；
  4) 多指标交叉：同哈希跨文件名/跨目录副本、同批落盘时间窗口、多渠道自启、
     「隐藏 + 用户可写目录 + 未签名」组合，按证据强度分档（高危 / 可疑 / 提示）。

全程只读：不删文件、不结束进程、不改注册表、不联网。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import time

try:
    import winreg
except ImportError:                      # 非 Windows 环境仅用于 import 兜底
    winreg = None

from services._win import ps
from services.disk import file_hash
from services.software import _ver_dll, resolve_indirect

_HKLM = winreg.HKEY_LOCAL_MACHINE if winreg else None
_HKCU = winreg.HKEY_CURRENT_USER if winreg else None

_EXE_EXT = (".exe", ".sys", ".com", ".scr", ".dll", ".bat", ".cmd",
            ".vbs", ".vbe", ".js", ".jse", ".ps1", ".hta", ".msi")
_SCRIPT_EXT = (".bat", ".cmd", ".vbs", ".vbe", ".js", ".jse", ".ps1", ".hta")
_HOST_EXT = ("powershell.exe", "pwsh.exe", "wscript.exe", "cscript.exe",
             "mshta.exe", "rundll32.exe", "regsvr32.exe", "cmd.exe", "msiexec.exe")
_CMD_EXE_RE = re.compile(
    r"^(.*?\.(?:exe|sys|com|scr|dll|bat|cmd|vbs|vbe|js|jse|ps1|hta|msi))(?=\s|$)",
    re.I)
_DRIVE_PATH_RE = re.compile(r"[A-Za-z]:\\[^\"'<>|?*\r\n]+")
_ENV_PATH_RE = re.compile(r"%[A-Za-z0-9_()]+%\\[^\"'<>|?*\r\n]+")


# ------------------------------------------------------------------ 基础工具

def _srv():
    """惰性取 server（复用 file_signature / file_publisher）。"""
    import server
    return server


def _hive(name):
    return _HKLM if name == "HKLM" else _HKCU


def _reg_values(hive, sub, cap=2000):
    """读某键下的值：[(name, type, data)]，读不到返回 []。"""
    root = _hive(hive)
    if root is None or not sub:
        return []
    out = []
    try:
        with winreg.OpenKey(root, sub) as k:
            n = min(winreg.QueryInfoKey(k)[1], cap)
            for i in range(n):
                try:
                    # ⚠️ winreg.EnumValue 返回 (name, data, type)，别按 (name, type, data) 接
                    nm, data, typ = winreg.EnumValue(k, i)
                except OSError:
                    continue
                out.append((str(nm or ""), int(typ), data))
    except OSError:
        return []
    return out


def _reg_val(hive, sub, name):
    root = _hive(hive)
    if root is None or not sub:
        return None
    try:
        with winreg.OpenKey(root, sub) as k:
            return winreg.QueryValueEx(k, name)[0]
    except (OSError, ValueError, TypeError):
        return None


def _reg_subkeys(hive, sub, cap=3000):
    root = _hive(hive)
    if root is None or not sub:
        return []
    out = []
    try:
        with winreg.OpenKey(root, sub) as k:
            n = min(winreg.QueryInfoKey(k)[0], cap)
            for i in range(n):
                try:
                    out.append(winreg.EnumKey(k, i))
                except OSError:
                    continue
    except OSError:
        return []
    return out


def _display(raw):
    """显示名：`@dll,-资源号` 尝试翻成真实文本，失败原样返回。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    if s.startswith("@"):
        try:
            return resolve_indirect(s)
        except Exception:
            return s
    return s


# ------------------------------------------------------------------ 路径解析

def _strip_prefix(p):
    s = str(p or "").strip().strip('"').strip()
    low = s.lower()
    if low.startswith("\\??\\"):
        s = s[4:]
    elif low.startswith("\\\\?\\"):
        s = s[4:]
    low = s.lower()                      # 剥掉前缀后必须重算，否则会掉进下面的反斜杠分支
    if low.startswith("\\systemroot\\"):
        s = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), s[12:])
    elif low.startswith("\\windows\\"):
        s = os.path.splitdrive(os.environ.get("SystemRoot", r"C:\Windows"))[0] + s
    elif low.startswith("system32\\") or low.startswith("syswow64\\"):
        s = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), s)
    elif low.startswith("\\"):
        # 只有反斜杠开头的绝对路径（\System32\...）按系统盘处理
        drv = os.path.splitdrive(os.environ.get("SystemRoot", r"C:\Windows"))[0]
        s = drv + s
    return os.path.expandvars(s)


def _norm_exe(cmd):
    """从命令行里提取可执行文件路径并归一化；取不到返回 ""。"""
    s = str(cmd or "").strip()
    if not s:
        return ""
    if s.startswith('"'):
        end = s.find('"', 1)
        p = s[1:end] if end > 0 else s.strip('"')
    else:
        m = _CMD_EXE_RE.match(s)
        if m:
            p = m.group(1)
        else:
            p = s.split()[0]
    p = _strip_prefix(p)
    if not p:
        return ""
    # 相对文件名（计划任务里常见的 "sc.exe xxx" / "BthUdTask.exe"）按 System32 解析
    if not os.path.isabs(p) and "\\" not in p and "/" not in p:
        cand = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                            "System32", p)
        if os.path.isfile(cand):
            p = cand
    try:
        p = os.path.normpath(p)
    except Exception:
        pass
    return p


def _arg_target(cmd, host_exe):
    r"""脚本宿主 / LOLBin（powershell、wscript、rundll32 等）命令行里的目标文件。

    普通程序返回 ""；宿主程序会尝试取参数里第一个位于用户可写目录的
    脚本/程序路径（恶意持久化常用 `powershell -File %APPDATA%\x.ps1`）。
    """
    base = os.path.basename(str(host_exe or "")).lower()
    if base not in _HOST_EXT:
        return ""
    s = str(cmd or "")
    cands = []
    for m in _DRIVE_PATH_RE.finditer(s):
        cands.append(m.group(0))
    for m in _ENV_PATH_RE.finditer(s):
        cands.append(m.group(0))
    for raw in cands:
        p = _strip_prefix(raw.strip().strip('"'))
        low = p.lower()
        if not low.endswith(_EXE_EXT):
            continue
        if _zone(p) != "system":
            return os.path.normpath(p)
    return ""


def _system_roots():
    env = os.environ
    roots = [env.get("SystemRoot", r"C:\Windows"),
             env.get("ProgramFiles", r"C:\Program Files"),
             env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
             env.get("ProgramW6432", r"C:\Program Files")]
    out = []
    for r in roots:
        if r:
            r = os.path.normcase(os.path.normpath(r)).rstrip("\\")
            if r not in out:
                out.append(r)
    return out


def _zone(path):
    """system = Windows / Program Files 下；other = 用户可写或非系统目录；unknown。"""
    if not path:
        return "unknown"
    if not os.path.isabs(str(path)):
        return "unknown"                 # 裸文件名（无法定位到磁盘）不当作路径判断
    p = os.path.normcase(os.path.normpath(str(path)))
    win = os.path.normcase(os.path.normpath(
        os.environ.get("SystemRoot", r"C:\Windows"))).rstrip("\\")
    wtmp = win + "\\temp"
    if p == wtmp or p.startswith(wtmp + "\\"):
        return "other"                       # Windows\Temp 用户可写
    for r in _system_roots():
        if p == r or p.startswith(r + "\\"):
            return "system"
    return "other"


def _attrs(attrs):
    """文件属性位 → 文字（只列关键属性）。"""
    out = []
    if attrs & 0x2:
        out.append("隐藏")
    if attrs & 0x4:
        out.append("系统")
    if attrs & 0x1:
        out.append("只读")
    return "+".join(out)


def _is_hidden_system(attrs):
    return bool(attrs & 0x2) or bool(attrs & 0x4)


def _file_meta(path):
    """读版本资源：CompanyName / ProductName / FileDescription / FileVersion /
    OriginalFilename / InternalName。"""
    out = {"company": "", "product": "", "desc": "", "version": "",
           "original": "", "internal": ""}
    try:
        if not os.path.isfile(path):
            return out
        ver = _ver_dll()
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return out
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path, 0, size, buf):
            return out
        ptr = ctypes.c_void_p()
        ln = wt.UINT(0)
        if not (ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation",
                                   ctypes.byref(ptr), ctypes.byref(ln))
                and ln.value >= 4):
            return out
        import struct
        lang, cp = struct.unpack("<HH", ctypes.string_at(ptr, 4))
        for key, field in (("company", "CompanyName"), ("product", "ProductName"),
                           ("desc", "FileDescription"), ("version", "FileVersion"),
                           ("original", "OriginalFilename"),
                           ("internal", "InternalName")):
            p2 = ctypes.c_void_p()
            l2 = wt.UINT(0)
            sub = "\\StringFileInfo\\%04x%04x\\%s" % (lang, cp, field)
            if (ver.VerQueryValueW(buf, sub, ctypes.byref(p2), ctypes.byref(l2))
                    and l2.value):
                txt = ctypes.wstring_at(p2, l2.value).split("\x00", 1)[0].strip()
                out[key] = txt
    except Exception:
        pass
    return out


def _sig(path):
    """返回 (状态文字, 签名者, 是否有效签名)。单文件兜底（正常走批量 `_sig_batch`）。"""
    ext = os.path.splitext(str(path or ""))[1].lower()
    if ext in _SCRIPT_EXT:
        return "脚本（无签名）", "", False
    try:
        st, signer = _srv().file_signature(path)
    except Exception:
        st, signer = "查不了", ""
    return str(st or ""), str(signer or ""), (st == "已签名")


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
    s = str(subject or "").strip()
    m = re.search(r"(?:^|,\s*)CN=([^,]+)", s)
    return (m.group(1).strip() if m else s)[:80]


def _sig_batch(paths):
    """批量 Authenticode 校验（PowerShell Get-AuthenticodeSignature，支持目录签名）。

    为什么不用 WinVerifyTrust 单文件：Windows 很多系统文件（如 cmd.exe）只有目录
    签名，WinVerifyTrust 按文件校验会返回「无签名」；Get-AuthenticodeSignature 同时
    查嵌入签名与系统目录，判定准确。返回 {normcase(path): (状态文字, 签名者, 有效)}。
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
    from services._win import DATA
    import tempfile

    def _one_chunk(chunk):
        tmp = None
        res = {}
        try:
            os.makedirs(DATA, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix="virus_sig_", suffix=".txt", dir=DATA)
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
                p = parts[-1].strip()
                k = os.path.normcase(p)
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

    # Get-AuthenticodeSignature 单文件约 15ms；分 3 路并行（与子进程限流_ CHILD_SEM
    # 一致），670 个文件 10s → 约 3.5s。失败的文件下面统一标「校验失败」。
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
    # PowerShell 没回读到的文件（超时/被拦）标「校验失败」，不默认成已签名
    for k, v in list(out.items()):
        if v is None:
            out[k] = ("校验失败", "", False)
    return out


# ---- 轻量进程快照（Toolhelp，不启动任何采样线程）----

class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD),
                ("th32ProcessID", wt.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wt.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


def _proc_map():
    """运行中的进程：小写 exe 名 → [PID, ...]。"""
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


# ------------------------------------------------------------------ 枚举持久化点

def _enum_services(items, counts):
    """服务 + 内核驱动（注册表全量；Start 0/1/2/3 视为自启）。"""
    base = r"SYSTEM\CurrentControlSet\Services"
    for nm in _reg_subkeys("HKLM", base, 3000):
        sub = base + "\\" + nm
        root = _hive("HKLM")
        try:
            with winreg.OpenKey(root, sub) as k:
                def _g(v):
                    try:
                        return winreg.QueryValueEx(k, v)[0]
                    except (OSError, ValueError, TypeError):
                        return None
                sv = _g("Start")
                if sv is None:
                    continue
                start = int(sv)
                typ = int(_g("Type") or 0)
                if start not in (0, 1, 2, 3):
                    continue               # 已禁用 / 引导驱动以外的停用项
                img = str(_g("ImagePath") or "").strip()
                disp = _display(_g("DisplayName") or "")
                delayed = bool(_g("DelayedAutoStart") or 0)
        except (OSError, ValueError, TypeError):
            continue
        is_svc = bool(typ & 0x30)
        channel = "服务" if is_svc else "驱动"
        sl = {0: "引导启动", 1: "系统启动", 2: "自动", 3: "手动"}.get(start, str(start))
        if delayed and start == 2:
            sl += "（延迟）"
        exe = _norm_exe(img)
        detail = "启动类型：%s" % sl
        items.append({"channel": channel, "kind": "service" if is_svc else "driver",
                      "name": nm, "label": disp or nm, "detail": detail,
                      "cmd": img, "exe": exe, "loc": "%s：%s" % (channel, nm),
                      "forced": 0, "tier": "persistence"})
        counts["service" if is_svc else "driver"] += 1


def _enum_tasks(items, counts, errors):
    """计划任务（启用状态；只取带命令行动作的任务）。"""
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "Get-ScheduledTask | ForEach-Object {"
        " $a=$_.Actions|Select-Object -First 1;"
        " $ex=if($a){[string]$a.Execute}else{''};"
        " $ar=if($a){[string]$a.Arguments}else{''};"
        " '{0}|||{1}|||{2}|||{3}|||{4}' -f $_.TaskPath,$_.TaskName,$_.State,$ex,$ar }")
    try:
        _rc, out = ps(script, timeout=90)
    except Exception as e:
        errors.append("计划任务枚举失败：%r" % e)
        return
    seen = set()
    for line in (out or "").splitlines():
        parts = line.strip().split("|||")
        if len(parts) < 4:
            continue
        path, name, state, exe_raw = parts[0], parts[1], parts[2], parts[3]
        args = parts[4] if len(parts) > 4 else ""
        if not name or state.lower() == "disabled":
            continue
        if not exe_raw.strip():
            continue                      # 无命令行动作（COM 处理器等）不列入
        cmd = (exe_raw.strip() + (" " + args.strip() if args.strip() else "")).strip()
        host = _norm_exe(exe_raw)
        eff = _arg_target(cmd, host) or host
        loc = "%s%s" % (path or "\\", name)
        if loc in seen:
            continue
        seen.add(loc)
        items.append({"channel": "计划任务", "kind": "task", "name": name,
                      "label": name, "detail": "计划任务 %s" % loc,
                      "cmd": cmd, "exe": eff, "loc": "计划任务：%s" % loc,
                      "forced": 0, "tier": "persistence"})
        counts["task"] += 1


_RUN_KEYS = (
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "Run 键（HKLM）"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce", "RunOnce 键（HKLM）"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run",
     "Run 键（HKLM 32位）"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\RunOnce",
     "RunOnce 键（HKLM 32位）"),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "Run 键（HKCU）"),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce",
     "RunOnce 键（HKCU）"),
)


def _enum_run(items, counts):
    for hive, sub, label in _RUN_KEYS:
        for vn, typ, vd in _reg_values(hive, sub, 500):
            if typ not in (1, 2):          # REG_SZ / REG_EXPAND_SZ
                continue
            cmd = str(vd or "").strip()
            if not cmd or not vn:
                continue
            host = _norm_exe(cmd)
            eff = _arg_target(cmd, host) or host
            items.append({"channel": label,
                          "kind": "run", "name": vn, "label": vn,
                          "detail": "%s\\%s" % (hive, label),
                          "cmd": cmd, "exe": eff,
                          "loc": "%s\\%s\\%s" % (hive, sub, vn),
                          "forced": 0, "tier": "persistence"})
            counts["run"] += 1


def _resolve_lnks(paths):
    """解析 .lnk 目标（WScript.Shell）；返回 {index: {target, args}}。"""
    if not paths:
        return {}
    lines = ["$sh = New-Object -ComObject WScript.Shell"]
    for i, p in enumerate(paths):
        esc = str(p).replace("'", "''")
        lines.append(
            "try { $s=$sh.CreateShortcut('%s'); Write-Output ('%d|||' + $s.TargetPath"
            " + '|||' + $s.Arguments) } catch { Write-Output ('%d|||') }" % (esc, i, i))
    try:
        _rc, out = ps("; ".join(lines), timeout=45)
    except Exception:
        return {}
    res = {}
    for line in (out or "").splitlines():
        parts = line.strip().split("|||")
        if len(parts) >= 2 and parts[0].strip().isdigit():
            res[int(parts[0])] = {
                "target": parts[1].strip() if len(parts) > 1 else "",
                "args": parts[2].strip() if len(parts) > 2 else ""}
    return res


def _enum_startup(items, counts, errors):
    dirs = [
        os.path.join(os.environ.get("APPDATA", ""),
                     r"Microsoft\Windows\Start Menu\Programs\Startup"),
        os.path.join(os.environ.get("PROGRAMDATA", ""),
                     r"Microsoft\Windows\Start Menu\Programs\Startup"),
    ]
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        try:
            names = [n for n in os.listdir(d)
                     if os.path.isfile(os.path.join(d, n))]
        except OSError as e:
            errors.append("启动文件夹读取失败：%s" % e)
            continue
        lnks = [os.path.join(d, n) for n in names if n.lower().endswith(".lnk")]
        lnk_map = _resolve_lnks(lnks)
        lnk_by_path = {p: lnk_map.get(i, {}) for i, p in enumerate(lnks)}
        for n in names:
            low = n.lower()
            full = os.path.join(d, n)
            if low.endswith(".lnk"):
                r = lnk_by_path.get(full) or {}
                tgt = str(r.get("target") or "").strip()
                args = str(r.get("args") or "").strip()
                cmd = (tgt + (" " + args if args else "")).strip()
                host = _norm_exe(tgt)
                eff = _arg_target(cmd, host) or host
                detail = "启动文件夹快捷方式（目标：%s）" % (tgt or "未解析")
                items.append({"channel": "启动文件夹", "kind": "startup",
                              "name": n, "label": n, "detail": detail,
                              "cmd": cmd, "exe": eff, "loc": "启动文件夹：%s" % full,
                              "forced": 0, "tier": "persistence"})
                counts["startup"] += 1
            elif low.endswith(_EXE_EXT):
                cmd = full
                items.append({"channel": "启动文件夹", "kind": "startup",
                              "name": n, "label": n, "detail": "启动文件夹内的文件",
                              "cmd": cmd, "exe": full,
                              "loc": "启动文件夹：%s" % full,
                              "forced": 0, "tier": "persistence"})
                counts["startup"] += 1


def _enum_wmi(items, counts, errors):
    """WMI 永久事件订阅（root\\subscription）。默认 SCM 过滤器不算。"""
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$o=@();"
        "foreach($x in Get-CimInstance -Namespace root/subscription -ClassName __EventFilter){"
        " $o += @{t='filter';n=[string]$x.Name;q=[string]$x.Query} };"
        "foreach($x in Get-CimInstance -Namespace root/subscription -ClassName CommandLineEventConsumer){"
        " $o += @{t='cmd';n=[string]$x.Name;c=[string]$x.CommandLineTemplate;e=[string]$x.ExecutablePath} };"
        "foreach($x in Get-CimInstance -Namespace root/subscription -ClassName ActiveScriptEventConsumer){"
        " $o += @{t='script';n=[string]$x.Name;c=[string]$x.ScriptText;e=[string]$x.ScriptFileName} };"
        "foreach($x in Get-CimInstance -Namespace root/subscription -ClassName __FilterToConsumerBinding){"
        " $o += @{t='bind';n=([string]$x.Filter + ' -> ' + [string]$x.Consumer)} };"
        "@{items=$o} | ConvertTo-Json -Depth 4 -Compress")
    try:
        _rc, out = ps(script, timeout=45)
    except Exception as e:
        errors.append("WMI 订阅枚举失败：%r" % e)
        return
    data = None
    s = (out or "").strip()
    if s:
        try:
            data = json.loads(s)
        except ValueError:
            i = s.find("{")
            if i >= 0:
                try:
                    data = json.loads(s[i:])
                except ValueError:
                    data = None
    if not isinstance(data, dict):
        errors.append("WMI 订阅读取失败（PowerShell 输出无法解析）")
        return
    rows = data.get("items") or []
    if isinstance(rows, dict):
        rows = [rows]
    for r in rows:
        if not isinstance(r, dict):
            continue
        t = str(r.get("t") or "")
        n = str(r.get("n") or "").strip()
        q = str(r.get("q") or r.get("c") or "").strip()
        e = str(r.get("e") or "").strip()
        if t == "filter":
            if "scmeventlog" in q.lower() or n.lower() == "scm event log filter":
                continue                   # Windows 自带的 SCM 日志过滤器
            items.append({"channel": "WMI 订阅", "kind": "wmi",
                          "name": "WMI 过滤器：%s" % (n or "(未命名)"),
                          "label": n or "(未命名)",
                          "detail": "事件过滤器查询：%s" % q[:160],
                          "cmd": q, "exe": "", "loc": "root\\subscription\\__EventFilter",
                          "forced": 4, "tier": "persistence"})
            counts["wmi"] += 1
        elif t in ("cmd", "script"):
            if n.lower() == "scm event log consumer":
                continue
            exe = _norm_exe(e) if e else ""
            cmd = q or e
            if not exe and q:
                exe = _arg_target(q, "powershell.exe") or _arg_target(q, "cmd.exe")
            items.append({"channel": "WMI 订阅", "kind": "wmi",
                          "name": "WMI 消费者：%s" % (n or "(未命名)"),
                          "label": n or "(未命名)",
                          "detail": ("WMI 脚本消费者：%s" % q[:160]) if t == "script"
                                    else ("WMI 命令消费者：%s" % q[:160]),
                          "cmd": cmd, "exe": exe,
                          "loc": "root\\subscription\\%s"
                                 % ("CommandLineEventConsumer" if t == "cmd"
                                    else "ActiveScriptEventConsumer"),
                          "forced": 4, "tier": "persistence"})
            counts["wmi"] += 1
        elif t == "bind":
            low = n.lower()
            if "scm event log" in low:
                continue
            items.append({"channel": "WMI 订阅", "kind": "wmi",
                          "name": "WMI 订阅绑定", "label": "订阅绑定",
                          "detail": "过滤器 → 消费者：%s" % n[:160],
                          "cmd": "", "exe": "",
                          "loc": "root\\subscription\\__FilterToConsumerBinding",
                          "forced": 2, "tier": "persistence"})
            counts["wmi"] += 1


def _enum_reg_anomalies(items, counts):
    """Winlogon / AppInit_DLLs / IFEO Debugger 等关键注册表自启位置。"""
    winnt = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    # ---- Winlogon Shell / Userinit ----
    for sub in (winnt + r"\Winlogon",
                r"SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Winlogon"):
        for vn, default_ok in (("Shell", ("explorer.exe",)),
                               ("Userinit", ("c:\\windows\\system32\\userinit.exe",))):
            v = _reg_val("HKLM", sub, vn)
            if v is None:
                continue
            s = str(v).strip()
            if not s:
                continue
            parts = [p.strip() for p in s.split(",") if p.strip()]
            bad = False
            for p in parts:
                norm = _strip_prefix(p)
                base = os.path.basename(norm).lower()
                if base in default_ok:
                    continue
                # Userinit 允许系统目录里的 userinit.exe 全路径
                if base == "userinit.exe" and _zone(norm) == "system":
                    continue
                bad = True
            if not bad:
                continue
            exe = _norm_exe(parts[0]) if parts else ""
            items.append({"channel": "注册表关键项", "kind": "reg",
                          "name": "Winlogon\\%s" % vn,
                          "label": "Winlogon %s 被修改" % vn,
                          "detail": "Winlogon %s = %s" % (vn, s[:180]),
                          "cmd": s, "exe": exe, "loc": "HKLM\\%s\\%s" % (sub, vn),
                          "forced": 2, "tier": "registry"})
            counts["reg"] += 1
    # ---- AppInit_DLLs（64 / 32 位）----
    for sub, label in (
            (winnt + r"\Windows", "AppInit_DLLs（64位）"),
            (r"SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Windows",
             "AppInit_DLLs（32位）")):
        v = _reg_val("HKLM", sub, "AppInit_DLLs")
        s = str(v or "").strip()
        if not s:
            continue
        first = s.split(",")[0].strip()
        exe = _strip_prefix(first)
        items.append({"channel": "注册表关键项", "kind": "reg", "name": label,
                      "label": label, "detail": "AppInit_DLLs = %s" % s[:180],
                      "cmd": s, "exe": exe, "loc": "HKLM\\%s\\AppInit_DLLs" % sub,
                      "forced": 2, "tier": "registry"})
        counts["reg"] += 1
    # ---- IFEO Debugger 劫持 ----
    for sub in (winnt + r"\Image File Execution Options",
                r"SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Image File Execution Options"):
        for exe_name in _reg_subkeys("HKLM", sub, 1500):
            dbg = _reg_val("HKLM", sub + "\\" + exe_name, "Debugger")
            s = str(dbg or "").strip()
            if not s:
                continue
            _tgt = _norm_exe(s)
            items.append({"channel": "IFEO 调试器", "kind": "reg",
                          "name": "IFEO：%s" % exe_name,
                          "label": "IFEO 劫持 %s" % exe_name,
                          "detail": "Debugger = %s（运行 %s 时被替换启动）"
                                    % (s[:150], exe_name),
                          "cmd": s, "exe": _tgt,
                          "loc": "HKLM\\%s\\%s\\Debugger" % (sub, exe_name),
                          "forced": 1, "tier": "registry"})
            counts["reg"] += 1


def collect_persistence():
    """阶段 1：枚举全部自启持久化点（只读）。"""
    items, errors = [], []
    counts = {"service": 0, "driver": 0, "task": 0, "run": 0,
              "startup": 0, "wmi": 0, "reg": 0}
    try:
        _enum_services(items, counts)
    except Exception as e:
        errors.append("服务枚举失败：%r" % e)
    try:
        _enum_tasks(items, counts, errors)
    except Exception as e:
        errors.append("计划任务枚举失败：%r" % e)
    try:
        _enum_run(items, counts)
    except Exception as e:
        errors.append("Run 键枚举失败：%r" % e)
    try:
        _enum_startup(items, counts, errors)
    except Exception as e:
        errors.append("启动文件夹枚举失败：%r" % e)
    try:
        _enum_wmi(items, counts, errors)
    except Exception as e:
        errors.append("WMI 订阅枚举失败：%r" % e)
    try:
        _enum_reg_anomalies(items, counts)
    except Exception as e:
        errors.append("关键注册表项检查失败：%r" % e)
    return {"items": items, "counts": counts, "errors": errors,
            "ts": time.strftime("%Y-%m-%d %H:%M:%S")}


# ------------------------------------------------------------------ 文件取证 + 交叉分析

def _inspect_basic(path, cache, sigmap=None):
    """快速取证：路径 / 存在性 / 属性 / 修改创建时间 / 签名 / 目录区。

    版本元数据与 SHA-256 放到 `_deepen`，只对进入可疑候选的文件算 —— 否则给
    几百个正常系统文件算哈希要 10 秒以上。
    """
    key = os.path.normcase(str(path or ""))
    if key in cache:
        return cache[key]
    rec = {"path": str(path or ""), "exists": False, "size": 0,
           "attrs": 0, "attrs_text": "", "ctime": 0.0, "mtime": 0.0,
           "sign": "", "signer": "", "signed": False, "meta": {},
           "sha256": "", "zone": _zone(path) if path else "unknown",
           "error": "", "deep": False}
    if path and os.path.isfile(path):
        rec["exists"] = True
        try:
            st = os.stat(path)
            rec["size"] = int(getattr(st, "st_size", 0) or 0)
            rec["attrs"] = int(getattr(st, "st_file_attributes", 0) or 0)
            rec["attrs_text"] = _attrs(rec["attrs"])
            rec["ctime"] = float(getattr(st, "st_ctime", 0) or 0)
            rec["mtime"] = float(getattr(st, "st_mtime", 0) or 0)
        except OSError as e:
            rec["error"] = str(e)
        try:
            if sigmap is not None:
                _sv = sigmap.get(os.path.normcase(path))
                if _sv is not None:
                    rec["sign"], rec["signer"], rec["signed"] = _sv
                else:
                    rec["sign"], rec["signer"], rec["signed"] = _sig(path)
            else:
                rec["sign"], rec["signer"], rec["signed"] = _sig(path)
        except Exception:
            rec["sign"], rec["signed"] = "查不了", False
    else:
        rec["sign"] = "无文件"
    cache[key] = rec
    return rec


def _deepen(rec):
    """候选文件深挖：版本元数据 + SHA-256（大文件 >256MB 跳过哈希）。"""
    if rec is None or rec.get("deep") or not rec.get("exists"):
        return rec
    rec["deep"] = True
    path = rec.get("path") or ""
    try:
        rec["meta"] = _file_meta(path)
    except Exception:
        rec["meta"] = {}
    if rec.get("size", 0) <= 256 * 1024 * 1024:
        try:
            rec["sha256"] = file_hash(path, "sha256") or ""
        except Exception:
            rec["sha256"] = ""
    return rec


def _fmt_time(ts):
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    except Exception:
        return ""


def analyze(collected):
    """阶段 2：文件取证 + 多指标交叉 → findings（按分数排序）。"""
    items = list((collected or {}).get("items") or [])
    scores_note = []
    # 1) 每个持久化项解析 exe 并做快速 stat/签名取证（按路径缓存）
    cache = {}
    uniq_exe = []
    seen_exe = set()
    for it in items:
        exe = it.get("exe") or ""
        k = os.path.normcase(exe)
        if exe and k not in seen_exe:
            seen_exe.add(k)
            uniq_exe.append(exe)
    sigmap = _sig_batch(uniq_exe)        # 一次 PowerShell 批量验签（含目录签名）
    for it in items:
        it["_file"] = _inspect_basic(it.get("exe") or "", cache, sigmap)
    proc_map = _proc_map()

    # 2) 归并：同一 exe 路径的多个持久化项合并；没有 exe 的强制可疑项单独成条
    groups = {}                          # key -> {"file": rec|None, "items": [..]}
    for idx, it in enumerate(items):
        exe = it.get("exe") or ""
        rec = it.get("_file") or {}
        forced = int(it.get("forced") or 0)
        is_candidate = False
        if forced:
            is_candidate = True
        elif rec.get("exists"):
            unsigned = not rec.get("signed")
            hidden = bool(rec.get("attrs", 0) & (0x2 | 0x4))
            if hidden or unsigned:
                is_candidate = True
            # 脚本 / 不可验签的也按“未签名”处理（_sig 已把脚本标为无签名）
        else:
            # 文件不存在：只关心用户可写目录里的残留自启项（系统目录里的残留多为
            # 卸载/升级留下的正常孤儿服务，不列出来减少噪音）
            if exe and rec.get("zone") == "other":
                is_candidate = True
        if not is_candidate:
            continue
        key = ("path:" + os.path.normcase(exe)) if exe else ("item:%d" % idx)
        g = groups.get(key)
        if g is None:
            g = {"file": rec if exe else {}, "items": [], "exe": exe,
                 "hash": "", "forced": 0}
            groups[key] = g
        g["items"].append(it)
        g["forced"] = max(g["forced"], forced)

    # 3) 同哈希跨路径关联：对候选文件深挖（元数据 + SHA-256），再统计副本
    for g in groups.values():
        if g.get("exe"):
            _deepen(g.get("file"))
    hash_paths = {}
    for g in groups.values():
        h = (g.get("file") or {}).get("sha256") or ""
        if h:
            hash_paths.setdefault(h, set()).add(os.path.normcase(g["exe"]))
    # 同批落盘：只看用户可写/非系统目录里的候选文件（系统目录文件的创建时间
    # 都是装系统那一刻，全挤在一个窗口里，不能当线索），按 10 分钟窗口聚类
    times = []
    for g in groups.values():
        f = g.get("file") or {}
        if (f.get("exists") and f.get("ctime")
                and f.get("zone") == "other"):
            times.append((f["ctime"], g["exe"], g))
    times.sort(key=lambda x: x[0])
    batch_flag = {}
    win_sec = 600
    for i, (t, _p, _g) in enumerate(times):
        near = [x for x in times
                if x[2] is not _g and abs(x[0] - t) <= win_sec
                and os.path.normcase(x[1]) != os.path.normcase(_p)]
        if near:
            batch_flag[id(_g)] = len({x[1].lower() for x in near}) + 1

    findings = []
    for g in groups.values():
        f = g.get("file") or {}
        its = g["items"]
        exe = g.get("exe") or ""
        reasons = []
        score = int(g.get("forced") or 0)
        chans = []
        for it in its:
            c = it.get("channel") or "未知"
            if c not in chans:
                chans.append(c)
        # ---- 文件属性 / 路径 / 签名 ----
        unsigned = bool(f.get("exists")) and not f.get("signed")
        hidden = bool((f.get("attrs") or 0) & (0x2 | 0x4))
        zone = f.get("zone") or "unknown"
        if not f.get("exists"):
            if f.get("sign") == "无文件":
                reasons.append("自启指向的文件不存在（残留 / 已被删除）")
                if g.get("forced") == 0:
                    score += 1
        else:
            if hidden:
                reasons.append("文件属性：%s" % (f.get("attrs_text") or "隐藏/系统"))
                score += 2 if (f.get("attrs") or 0) & 0x2 and (f.get("attrs") or 0) & 0x4 else 1
            if unsigned:
                if zone == "other":
                    reasons.append("未通过数字签名校验（位于用户可写目录）")
                    score += 2
                else:
                    reasons.append("未通过数字签名校验（%s）" % (f.get("sign") or "未签名"))
                    score += 2
            elif f.get("sign") not in ("已签名", "无文件") and f.get("sign"):
                reasons.append("签名状态：%s" % f.get("sign"))
                score += 2
            if unsigned and zone == "other":
                meta = f.get("meta") or {}
                if meta.get("company") or meta.get("product") or meta.get("desc"):
                    reasons.append("带版本元数据但未签名（%s）" % _meta_short(meta))
                    score += 1
            elif zone == "other" and f.get("signed"):
                # 已签名但位于用户可写目录：不算可疑；仅当强制异常才走到这里
                reasons.append("已签名（%s）" % (f.get("signer") or "有效"))
        # ---- 多渠道自启 ----
        if len(its) >= 2:
            reasons.append("同一文件被 %d 个持久化入口引用" % len(its))
            score += 1
        if len(chans) >= 3:
            reasons.append("多渠道自启：%s" % " / ".join(chans))
            score += 1
        # ---- 同哈希副本 ----
        h = f.get("sha256") or ""
        if h and len(hash_paths.get(h, ())) >= 2:
            n = len(hash_paths[h])
            names = sorted({os.path.basename(p) for p in hash_paths[h]})
            reasons.append("同哈希多副本（%d 处：%s）" % (n, " / ".join(names[:5])))
            score += 2
        # ---- 同批落盘 ----
        b = batch_flag.get(id(g))
        if b and b >= 2:
            reasons.append("同批落盘（10 分钟内另有 %d 个可疑文件创建）" % (b - 1))
            score += 1
        # ---- 进程活动 ----
        pids = []
        if exe:
            base = os.path.basename(exe).lower()
            pids = proc_map.get(base) or []
        if pids:
            reasons.append("同名进程正在运行（PID %s）"
                           % ", ".join(str(p) for p in pids[:4]))
            # 只作活动性证据，不加分：正常自启程序本来就在跑，加分会造成误报
        # ---- 注册表 / WMI 强制项补充说明 ----
        if f.get("exists") and g.get("forced") and f.get("signed"):
            reasons.insert(0, "注册表 / WMI 持久化位置异常（文件本身已签名，仍建议核查）")
        if not reasons:
            # 无文件可取证（WMI 订阅 / 注册表异常项）→ 用该项的持久化描述当证据
            first = its[0] if its else {}
            reasons.append(first.get("detail") or first.get("loc")
                           or "持久化位置异常")
        # 没分也没原因 → 不应出现
        if not reasons:
            continue
        if score >= 4:
            level, level_key = "高危", "high"
        elif score >= 2:
            level, level_key = "可疑", "warn"
        else:
            level, level_key = "提示", "info"

        # 名称 / 展示路径
        if exe:
            title = os.path.basename(exe)
            path_show = exe
        else:
            title = its[0].get("label") or its[0].get("name") or "未命名"
            path_show = its[0].get("loc") or ""
        meta = f.get("meta") or {}
        meta_txt = ""
        if meta.get("company") or meta.get("product") or meta.get("desc"):
            meta_txt = " / ".join([x for x in (meta.get("company"),
                                               meta.get("product"),
                                               meta.get("desc")) if x])
        refs = []
        for it in its:
            refs.append({"channel": it.get("channel") or "",
                         "kind": it.get("kind") or "",
                         "name": it.get("name") or "",
                         "label": it.get("label") or "",
                         "loc": it.get("loc") or "",
                         "detail": it.get("detail") or "",
                         "cmd": it.get("cmd") or ""})
        findings.append({
            "level": level, "level_key": level_key, "score": score,
            "name": title, "path": path_show,
            "channels": chans, "channel_text": " + ".join(chans),
            "sign": f.get("sign") or "无文件", "signed": bool(f.get("signed")),
            "signer": f.get("signer") or "", "meta": meta, "meta_text": meta_txt,
            "attrs": f.get("attrs_text") or "",
            "size": int(f.get("size") or 0),
            "ctime": _fmt_time(f.get("ctime") or 0),
            "mtime": _fmt_time(f.get("mtime") or 0),
            "sha256": h, "pids": pids, "evidence": reasons,
            "evidence_text": "；".join(reasons),
            "refs": refs, "exists": bool(f.get("exists")),
            "zone": zone,
        })
    findings.sort(key=lambda x: (-int(x.get("score") or 0),
                                 x.get("level_key") != "high",
                                 str(x.get("name") or "").lower()))
    stats = {"items_total": len(items),
             "checked_files": sum(1 for v in cache.values() if v.get("exists")),
             "high": sum(1 for x in findings if x["level_key"] == "high"),
             "warn": sum(1 for x in findings if x["level_key"] == "warn"),
             "info": sum(1 for x in findings if x["level_key"] == "info"),
             "findings": len(findings)}
    return {"findings": findings, "stats": stats, "counts": (collected or {}).get("counts") or {}}


def _meta_short(meta):
    parts = []
    if meta.get("company"):
        parts.append("公司=%s" % meta["company"])
    if meta.get("product"):
        parts.append("产品=%s" % meta["product"])
    if meta.get("desc"):
        parts.append("描述=%s" % meta["desc"])
    if meta.get("version"):
        parts.append("版本=%s" % meta["version"])
    return ", ".join(parts)[:160]


# ------------------------------------------------------------------ 事件日志线索

_SCM_SCRIPT = (
    "$ErrorActionPreference='SilentlyContinue';"
    "$from=(Get-Date).AddDays(-30);"
    "Write-Output '===7045===';"
    "Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Service Control Manager';"
    "Id=7045;StartTime=$from} -ErrorAction SilentlyContinue | ForEach-Object {"
    " $p=$_.Properties;"
    " '{0}|||{1}|||{2}|||{3}|||{4}' -f $_.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss'),"
    " [string]$p[0].Value,[string]$p[1].Value,[string]$p[2].Value,[string]$p[3].Value };"
    "Write-Output '===FAIL===';"
    "Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Service Control Manager';"
    "Id=7000,7023,7026,7031,7034;StartTime=$from} -ErrorAction SilentlyContinue | ForEach-Object {"
    " $p=$_.Properties;"
    " '{0}|||{1}|||{2}|||{3}|||{4}' -f $_.Id,$_.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss'),"
    " [string]$p[0].Value,[string]$p[1].Value,[string]$p[2].Value }")

_ERR_CODES = {
    "%%31": "错误码 31（ERROR_GEN_FAILURE：连到系统上的设备没有发挥作用）",
    "31": "错误码 31（ERROR_GEN_FAILURE：连到系统上的设备没有发挥作用）",
    "%%1058": "错误码 1058（服务被禁用）",
    "1058": "错误码 1058（服务被禁用）",
    "%%1062": "错误码 1062（服务尚未启动）",
    "1062": "错误码 1062（服务尚未启动）",
    "%%1275": "错误码 1275（驱动被阻止加载）",
    "1275": "错误码 1275（驱动被阻止加载）",
    "%%2": "错误码 2（找不到指定的文件）",
    "2": "错误码 2（找不到指定的文件）",
    "%%1060": "错误码 1060（指定的服务不存在）",
}


def scan_events():
    """阶段 3：系统日志里近 30 天的服务安装（7045）与启动失败（7000/7023/7026 等）。"""
    out = {"installed": [], "failures": [], "error": ""}
    try:
        rc, txt = ps(_SCM_SCRIPT, timeout=90)
    except Exception as e:
        out["error"] = "读取系统事件日志失败：%r" % e
        return out
    if rc != 0 and not txt:
        out["error"] = "读取系统事件日志失败（PowerShell rc=%s）" % rc
        return out
    mode = ""
    fails = {}
    for raw in (txt or "").splitlines():
        line = raw.strip()
        if line == "===7045===":
            mode = "inst"
            continue
        if line == "===FAIL===":
            mode = "fail"
            continue
        if not line or "|||" not in line:
            continue
        parts = line.split("|||")
        if mode == "inst" and len(parts) >= 4:
            ts, svc, img, st, acc = (parts + [""] * 5)[:5]
            out["installed"].append({
                "time": ts, "service": svc, "image": img,
                "type": st, "account": acc, "zone": _zone(_norm_exe(img))})
        elif mode == "fail" and len(parts) >= 4:
            evid, ts, svc, code = parts[0], parts[1], parts[2], parts[3]
            key = (evid, svc, code)
            d = fails.get(key)
            if d is None:
                fails[key] = {"id": evid, "service": svc, "code": code,
                              "count": 1, "first": ts, "last": ts}
            else:
                d["count"] += 1
                if ts < d["first"]:
                    d["first"] = ts
                if ts > d["last"]:
                    d["last"] = ts
    for d in fails.values():
        c = d["code"].strip()
        d["code_text"] = _ERR_CODES.get(c) or (c or "（无错误码）")
    out["failures"] = sorted(fails.values(), key=lambda x: (-x["count"], x["service"]))[:40]
    out["installed"] = sorted(out["installed"], key=lambda x: x["time"] or "",
                              reverse=True)[:80]
    if not out["installed"] and not out["failures"] and not out["error"]:
        out["error"] = ""
    return out


# ------------------------------------------------------------------ 报告

def format_report(collected, analysis, events, max_findings=60):
    """生成可复制的文本版排查报告。"""
    lines = []
    col = collected or {}
    an = analysis or {}
    ev = events or {}
    stats = an.get("stats") or {}
    ts = col.get("ts") or time.strftime("%Y-%m-%d %H:%M:%S")
    lines.append("WinToolbox 病毒排查报告（只读取证）")
    lines.append("生成时间：%s" % ts)
    cnt = col.get("counts") or {}
    lines.append("已检查持久化入口：%d 个（服务 %s / 驱动 %s / 计划任务 %s / Run 键 %s / 启动文件夹 %s / WMI %s / 关键注册表 %s）"
                 % (stats.get("items_total") or len(col.get("items") or []),
                    cnt.get("service", 0), cnt.get("driver", 0), cnt.get("task", 0),
                    cnt.get("run", 0), cnt.get("startup", 0), cnt.get("wmi", 0),
                    cnt.get("reg", 0)))
    lines.append("可疑项：%d（高危 %d / 可疑 %d / 提示 %d），已取证文件 %d 个"
                 % (stats.get("findings", 0), stats.get("high", 0),
                    stats.get("warn", 0), stats.get("info", 0),
                    stats.get("checked_files", 0)))
    lines.append("")
    lines.append("=" * 70)
    lines.append("一、可疑项（按证据强度排序）")
    lines.append("=" * 70)
    findings = an.get("findings") or []
    if not findings:
        lines.append("（未发现需要人工复核的可疑自启项）")
    for i, f in enumerate(findings[:max_findings], 1):
        lines.append("")
        lines.append("[%d] %s（%d 分）" % (i, f.get("level"), f.get("score", 0)))
        lines.append("    名称：%s" % f.get("name"))
        lines.append("    文件：%s" % f.get("path"))
        lines.append("    通道：%s" % f.get("channel_text"))
        lines.append("    签名：%s%s%s" % (f.get("sign"),
                                       ("（" + f["signer"] + "）") if f.get("signer") else "",
                                       "" if f.get("signed") else "  [未通过校验]"))
        if f.get("attrs"):
            lines.append("    属性：%s" % f.get("attrs"))
        if f.get("meta_text"):
            lines.append("    元数据：%s" % f.get("meta_text"))
        if f.get("size"):
            lines.append("    大小/时间：%s 字节，创建 %s，修改 %s"
                         % (f.get("size"), f.get("ctime") or "—", f.get("mtime") or "—"))
        if f.get("sha256"):
            lines.append("    SHA-256：%s" % f.get("sha256"))
        if f.get("pids"):
            lines.append("    运行中 PID：%s" % ", ".join(str(p) for p in f["pids"]))
        lines.append("    证据：%s" % f.get("evidence_text"))
        for ref in f.get("refs") or []:
            lines.append("      · [%s] %s %s"
                         % (ref.get("channel"), ref.get("name"), ref.get("detail") or ""))
    if len(findings) > max_findings:
        lines.append("\n… 另有 %d 项（完整列表见界面表格）" % (len(findings) - max_findings))

    lines.append("")
    lines.append("=" * 70)
    lines.append("二、系统日志线索（最近 30 天 · Service Control Manager）")
    lines.append("=" * 70)
    if ev.get("error"):
        lines.append("事件日志读取提示：%s" % ev.get("error"))
    inst = ev.get("installed") or []
    if inst:
        lines.append("\n服务安装（事件 7045）%d 条：" % len(inst))
        for x in inst[:40]:
            lines.append("  %s  %s  类型=%s  账户=%s\n      路径：%s%s"
                         % (x.get("time"), x.get("service"), x.get("type"),
                            x.get("account"), x.get("image"),
                            "  [非系统目录]" if x.get("zone") == "other" else ""))
    fails = ev.get("failures") or []
    if fails:
        lines.append("\n服务启动失败（7000/7023/7026/7031/7034）按服务聚合：")
        for x in fails[:30]:
            lines.append("  [%s] ×%d  %s  最近 %s  首次 %s  %s"
                         % (x.get("id"), x.get("count"), x.get("service"),
                            x.get("last"), x.get("first"), x.get("code_text")))
    if not inst and not fails and not ev.get("error"):
        lines.append("（未发现相关记录）")

    lines.append("")
    lines.append("=" * 70)
    lines.append("三、处置建议（参考复盘流程，本页只读取证、不代删）")
    lines.append("=" * 70)
    lines.append("1. 先断网（关 Wi-Fi / 拔网线 / 退出代理），防止隧道外联或继续下载组件。")
    lines.append("2. 结束可疑进程（任务管理器，或管理员终端 taskkill /F /IM <进程名>）。")
    lines.append("3. 只备份文档 / 图片 / 代码 / 压缩包到离线盘；不要带 exe / dll / 安装包 / 旧软件目录。")
    lines.append("4. 拆自启入口（服务、计划任务、Run 键、启动文件夹），只做止血，不等于查杀。")
    lines.append("5. 文件感染型病毒优先格式化重装；离线全盘查杀无法保证被改写文件全部修复。")
    lines.append("6. 复查上述路径 / 服务 / 任务 / Run 值 / 进程是否消失；恢复 Defender、UAC、")
    lines.append("   Secure Boot；检查 hosts 是否被改；再复测原先报错的软件。")
    if col.get("errors"):
        lines.append("")
        lines.append("注：扫描过程中有 %d 条枚举报错：%s"
                     % (len(col["errors"]), "；".join(col["errors"][:4])))
    return "\n".join(lines)
