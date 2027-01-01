# -*- coding: utf-8 -*-
"""运行环境检测：DirectX / VC++ 运行库 / .NET / 其它常见运行环境（只读）。

数据源全部免驱动：注册表 + 系统目录 DLL 存在性（不装在用户机器上的
WinRing0 之类内核驱动，也不调用 dxdiag 等慢子进程）：

- DirectX：HKLM\\SOFTWARE\\Microsoft\\DirectX + System32/SysWOW64 下的
  d3d12 / d3d11 / d3d9 / dxgi / d3dcompiler_47；DirectX 最终用户运行库
  （d3dx9_* / d3dx10_* / d3dx11_*）；输入/音频（XInput / DirectInput /
  DirectSound / XAudio2 / XACT）；
- VC++：硬件权威来源 HKLM\\SOFTWARE\\Microsoft\\VisualStudio\\14.0\\VC\\Runtimes\\
  {x64,x86,arm64}（2015–2022）；2005–2013 与 14.x 回退从卸载项
  「Microsoft Visual C++ … Redistributable」解析（年份 / 架构 / 版本）；
- .NET Framework：NDP\\v4\\Full 的 Release → 版本映射；NDP\\v3.5 的 Install；
- .NET Core / 5+：%ProgramFiles%\\dotnet\\shared\\Microsoft.NETCore.App /
  Microsoft.WindowsDesktop.App 下的版本目录；
- 其它：Edge WebView2（EdgeUpdate Clients 键 pv）、XNA 4.0、OpenAL、PhysX、
  Java（JavaSoft 注册表 + 卸载项）、Vulkan（vulkan-1.dll）、
  MSXML（msxml6.dll / msxml4.dll）、VB6 运行库（msvbvm60.dll）。

返回结构（口径与项目「失败 ≠ 没有」一致）：
    {"ok": bool, "summary": str, "rows": [...], "missing": [...]}
每行：
    {"group", "name", "state": "ok|partial|missing|info|na",
     "detail", "fix", "required": bool,
     "links": [[按钮文字, 官方下载链接], ...]}

- ok       已安装 / 已满足
- partial  只装了一部分（如只有 x64 没 x86）→ required 项计入 missing
- missing  应有而没有 → required 项计入 missing
- info     可选组件未装的提示（不计入 missing）
- na       本系统不支持（如 Win7 无 Direct3D 12，不计入 missing）
- links    仅「未装全 / 可选未装」时给官方下载入口（ok 时为空）；全部为微软 / 厂商
           官方域名，UI 只负责用默认浏览器打开，不静默下载或安装。
"""
import os
import re
import sys

from services._win import _subkeys, reg_read

# 状态中文标签（UI 直接复用；避免两边各写一份对不上）
STATE_LABEL = {
    "ok": "正常",
    "partial": "不完整",
    "missing": "缺失",
    "info": "提示",
    "na": "不支持",
}

_UNINSTALL_VIEWS = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
)

# ---------------- 注册表 / 文件小工具 ----------------
_WEBVIEW2_CLIENT = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def _sys_dirs():
    """(System32, SysWOW64)：64 位与 32 位程序各查一套 DLL。"""
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    return (os.path.join(root, "System32"), os.path.join(root, "SysWOW64"))


def _file_any(dirs, name):
    """任一目录里存在该文件（不存在/无权限都只算 False，不抛）。"""
    low = name.lower()
    for d in dirs:
        try:
            if os.path.isfile(os.path.join(d, low)) or os.path.isfile(os.path.join(d, name)):
                return True
        except OSError:
            pass
    return False


def _list_prefix(dirs, prefix):
    """两目录里以 prefix 开头的文件名（小写，去重）。"""
    out = set()
    p = prefix.lower()
    for d in dirs:
        try:
            for n in os.listdir(d):
                if n.lower().startswith(p):
                    out.add(n.lower())
        except OSError:
            pass
    return out


def _reg_str(path, value):
    ok, _t, data = reg_read(path, value)
    if not ok or data is None:
        return ""
    return str(data).strip()


# ---------------- 官方下载入口（只给链接，不代下载/安装） ----------------
# 均为微软 / 厂商官方域名。2026-12 核对：aka.ms/vs/17/release 的 vc_redist 是
# 官方稳定直链；其余为 Microsoft Download Center 详情页（单页含 x86/x64）。
_DL_DX = ("DirectX 最终用户运行库（微软官方）",
          "https://www.microsoft.com/download/details.aspx?id=35")
_DL_NET48 = ("下载 .NET Framework 4.8（微软官方）",
             "https://dotnet.microsoft.com/download/dotnet-framework/net48")
_DL_DOTNET = ("下载 .NET Desktop Runtime（微软官方）",
              "https://dotnet.microsoft.com/download/dotnet")
_DL_WEBVIEW2 = ("微软官方：WebView2 运行时下载",
                "https://developer.microsoft.com/microsoft-edge/webview2/")
_DL_XNA = ("微软官方：XNA Framework 4.0",
           "https://www.microsoft.com/download/details.aspx?id=20914")
_DL_OPENAL = ("OpenAL 官方下载", "https://www.openal.org/downloads/")
_DL_JAVA = ("Java 官方下载（Oracle）", "https://www.java.com/download/")
_DL_TEMURIN = ("Adoptium Temurin（开源 OpenJDK）", "https://adoptium.net/")
_DL_VULKAN = ("Vulkan Runtime（LunarG 官方）", "https://vulkan.lunarg.com/sdk/home")

# VC++ 各年份缺失架构 → 官方链接。
# 「*」= 单一下载页里同时含 x86/x64；按架构分列=下载中心各自独立的安装包页
_VC_LINKS = {
    "2015-2022": {
        "x64": ("下载 vc_redist.x64.exe（2015–2022）",
                "https://aka.ms/vs/17/release/vc_redist.x64.exe"),
        "x86": ("下载 vc_redist.x86.exe（2015–2022）",
                "https://aka.ms/vs/17/release/vc_redist.x86.exe"),
    },
    "2013": {"*": ("微软官方：VC++ 2013 可再发行组件包（含 x86/x64）",
                   "https://www.microsoft.com/download/details.aspx?id=40784")},
    "2012": {"*": ("微软官方：VC++ 2012 Update 4（含 x86/x64）",
                   "https://www.microsoft.com/download/details.aspx?id=30679")},
    "2010": {
        "x86": ("下载 vcredist_x86.exe（2010 SP1）",
                "https://www.microsoft.com/download/details.aspx?id=8328"),
        "x64": ("下载 vcredist_x64.exe（2010 SP1）",
                "https://www.microsoft.com/download/details.aspx?id=13523"),
    },
    "2008": {"*": ("微软官方：VC++ 2008 SP1 可再发行组件包",
                   "https://www.microsoft.com/download/details.aspx?id=11895")},
    "2005": {"*": ("微软官方：VC++ 2005 SP1 可再发行组件包",
                   "https://www.microsoft.com/download/details.aspx?id=26347")},
}


def vc_links(year, miss_archs):
    """某 VC++ 年份缺失的架构 → `[[标签, 官方链接], ...]`（纯函数，便于测试）。

    miss_archs 为空/仅 ['arm64']（链接表没有）→ []；「*」年份缺任一架构给
    同一个下载页（去重一次）；分架构年份按 x64→x86 顺序各给一条。
    """
    spec = _VC_LINKS.get(year) or {}
    if not spec:
        return []
    if "*" in spec:
        return [list(spec["*"])]
    out = []
    for a in ("x64", "x86"):
        if a in (miss_archs or []) and a in spec:
            out.append(list(spec[a]))
    return out


# ---------------- DirectX ----------------
# (显示名, DLL)；「Direct3D 12」只在 Win10+ 要求
_DX_CORE = (
    ("Direct3D 12", "d3d12.dll"),
    ("Direct3D 11", "d3d11.dll"),
    ("Direct3D 10", "d3d10.dll"),
    ("Direct3D 9", "d3d9.dll"),
    ("DXGI", "dxgi.dll"),
    ("着色器编译器", "d3dcompiler_47.dll"),
)
_DX_CORE_NEED = ("Direct3D 11", "Direct3D 9", "DXGI", "着色器编译器")

_DX_INPUT = (
    ("XInput 1.3", "xinput1_3.dll"),
    ("XInput 1.4", "xinput1_4.dll"),
    ("DirectInput", "dinput8.dll"),
    ("DirectSound", "dsound.dll"),
    ("XAudio2.7", "xaudio2_7.dll"),
    ("XAudio2.8", "xaudio2_8.dll"),
    ("XACT", "xactengine3_7.dll"),
)
# Win8 起随系统带 XInput 1.4 / XAudio2.8；老系统没有不算缺
_DX_INPUT_NEED = ("XInput 1.3", "DirectInput", "DirectSound", "XAudio2.7", "XACT")


def _win_major():
    try:
        return int(getattr(sys.getwindowsversion(), "major", 10))
    except Exception:
        return 10


def _dx_rows(dirs):
    rows = []
    major = _win_major()

    # 1) DirectX 核心运行时
    have = {label: _file_any(dirs, dll) for label, dll in _DX_CORE}
    parts = []
    for label, _dll in _DX_CORE:
        if label == "Direct3D 12" and major < 10:
            continue
        parts.append("%s %s" % (label, "有" if have[label] else "缺"))
    need = list(_DX_CORE_NEED)
    if major >= 10:
        need.insert(0, "Direct3D 12")
    lack = [n for n in need if not have[n]]
    if lack:
        rows.append({
            "group": "DirectX", "name": "DirectX 核心运行时",
            "state": "missing", "required": True,
            "detail": " · ".join(parts) + "（缺 %s）" % "、".join(lack),
            "fix": "系统文件缺失：先跑「系统文件修复」的 sfc /scannow，"
                   "仍未恢复再 DISM /RestoreHealth；旧系统请升级 Windows",
            "links": [],
        })
    else:
        dx12 = "" if major >= 10 else "（本系统不支持 Direct3D 12，需 Win10+）"
        rows.append({
            "group": "DirectX", "name": "DirectX 核心运行时",
            "state": "ok", "required": True,
            "detail": " · ".join(parts) + dx12,
            "fix": "",
            "links": [],
        })

    # 2) DirectX 9 扩展库（DirectX 最终用户运行库，老游戏常缺）
    d9 = _file_any(dirs, "d3dx9_43.dll")
    d10 = _file_any(dirs, "d3dx10_43.dll")
    d11 = _file_any(dirs, "d3dx11_43.dll")
    n_d3dx9 = len(_list_prefix(dirs, "d3dx9_"))
    n_d3dx10 = len(_list_prefix(dirs, "d3dx10_"))
    n_d3dx11 = len(_list_prefix(dirs, "d3dx11_"))
    got = [n for n, ok in (("d3dx9_43.dll", d9), ("d3dx10_43.dll", d10),
                           ("d3dx11_43.dll", d11)) if ok]
    miss = [n for n, ok in (("d3dx9_43.dll", d9), ("d3dx10_43.dll", d10),
                            ("d3dx11_43.dll", d11)) if not ok]
    detail = ("d3dx9_43 %s（d3dx9_* 共 %d 个）· d3dx10_43 %s（%d 个）· "
              "d3dx11_43 %s（%d 个）"
              % ("有" if d9 else "缺", n_d3dx9, "有" if d10 else "缺", n_d3dx10,
                 "有" if d11 else "缺", n_d3dx11))
    if not miss:
        state, fix = "ok", ""
    elif got:
        state, fix = "partial", ("安装 DirectX 最终用户运行库（微软官网 DirectX End-User "
                                 "Runtime，dxwebsetup）——老游戏提示 %s 缺失就是缺它"
                                 % "/".join(miss))
    else:
        state, fix = "missing", ("安装 DirectX 最终用户运行库（微软官网 DirectX End-User "
                                 "Runtime，dxwebsetup）——很多老游戏提示 d3dx9_43.dll / "
                                 "d3dx11_43.dll 缺失就是缺它")
    rows.append({
        "group": "DirectX", "name": "DirectX 9 扩展库（老游戏）",
        "state": state, "required": True, "detail": detail, "fix": fix,
        "links": [] if state == "ok" else [list(_DL_DX)],
    })

    # 3) DirectX 输入 / 音频组件
    have2 = {label: _file_any(dirs, dll) for label, dll in _DX_INPUT}
    parts2 = ["%s %s" % (label, "有" if have2[label] else "缺")
              for label, _dll in _DX_INPUT]
    lack2 = [n for n in _DX_INPUT_NEED if not have2[n]]
    if lack2:
        rows.append({
            "group": "DirectX", "name": "DirectX 输入 / 音频组件",
            "state": "missing", "required": True,
            "detail": " · ".join(parts2) + "（缺 %s）" % "、".join(lack2),
            "fix": "安装 DirectX 最终用户运行库（dxwebsetup）；仍是手柄/无声问题"
                   "可在「系统修复 → 服务与缓存修复」重启音频服务",
            "links": [list(_DL_DX)],
        })
    else:
        rows.append({
            "group": "DirectX", "name": "DirectX 输入 / 音频组件",
            "state": "ok", "required": True, "detail": " · ".join(parts2),
            "fix": "",
            "links": [],
        })
    return rows


# ---------------- VC++ 运行库 ----------------
_VC_RE = re.compile(r"Visual C\+\+\s*(v14|\d{4})", re.I)

# (年份 key, 显示名, 是否普遍需要, 备注)
_VC_YEARS = (
    ("2015-2022", "VC++ 2015–2022 运行库（14.x）", True, "现代软件 / 游戏最常用"),
    ("2013", "VC++ 2013 运行库（12.0）", True, "2013–2015 年的软件 / 游戏"),
    ("2012", "VC++ 2012 运行库（11.0）", True, "2012–2014 年的软件 / 游戏"),
    ("2010", "VC++ 2010 运行库（10.0）", True, "2010–2012 年的软件 / 游戏"),
    ("2008", "VC++ 2008 运行库（9.0）", False, "只有很老的软件用"),
    ("2005", "VC++ 2005 运行库（8.0）", False, "只有很老的软件用"),
)
_VC_MAIN_KEYS = ("x64", "x86")


def parse_vc_uninstall(entries):
    """从卸载项列表 `[(DisplayName, DisplayVersion)]` 解析 VC++ 安装情况。

    返回 `{年份key: {"x64": 版本, "x86": 版本, ...}}`；2015/2017/2019/2022
    与「v14」统一归到 `"2015-2022"`。纯函数（不碰注册表），便于测试。
    """
    out = {}
    for dn, ver in entries:
        name = dn or ""
        if "Redistributable" not in name:
            continue
        m = _VC_RE.search(name)
        if not m:
            continue
        tok = (m.group(1) or "").lower()
        if tok in ("v14", "2015", "2017", "2019", "2022"):
            year = "2015-2022"
        elif tok in ("2005", "2008", "2010", "2012", "2013"):
            year = tok
        else:
            continue
        low = name.lower()
        if "x64" in low:
            arch = "x64"
        elif "arm64" in low:
            arch = "arm64"
        else:
            arch = "x86"            # 「(x86)」「- x86」与 2005 的无标注版都是 x86
        d = out.setdefault(year, {})
        v = (ver or "").strip()
        # 同年份同架构可能装了多个版本（升级覆盖/并行）：保留最大的
        if arch not in d or _ver_key(v) > _ver_key(d[arch]):
            d[arch] = v
    return out


def _ver_key(v):
    """版本号字符串 → 可比较的整数元组（"14.52.37025.00" → (14,52,37025,0)）。"""
    nums = []
    for part in re.split(r"[^0-9]+", str(v or "")):
        if part:
            try:
                nums.append(int(part))
            except ValueError:
                pass
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums[:4])


def _vc14_registry():
    """VC++ 2015–2022 权威来源：VisualStudio\\14.0\\VC\\Runtimes\\{arch}。"""
    out = {}
    for arch in ("x64", "x86", "arm64"):
        for base in (r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes",
                     r"SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes"):
            p = "HKLM\\%s\\%s" % (base, arch)
            ok, _t, inst = reg_read(p, "Installed")
            if ok and inst == 1:
                ver = _reg_str(p, "Version").lstrip("vV")
                if ver:
                    out[arch] = ver
                break
    return out


def _vc_uninstall_entries():
    """卸载项里带 Visual C++ 的条目 → [(DisplayName, DisplayVersion)]。"""
    out = []
    seen = set()
    for view in _UNINSTALL_VIEWS:
        for sub in _subkeys("HKLM", view):
            key = view + "\\" + sub
            if key in seen:
                continue
            seen.add(key)
            dn = _reg_str("HKLM\\" + key, "DisplayName")
            if "visual c++" not in dn.lower():
                continue
            out.append((dn, _reg_str("HKLM\\" + key, "DisplayVersion")))
    return out


def _vc_rows(uninstall_entries=None):
    if uninstall_entries is None:
        uninstall_entries = _vc_uninstall_entries()
    vc = parse_vc_uninstall(uninstall_entries)
    reg14 = _vc14_registry()
    if reg14:
        d = vc.setdefault("2015-2022", {})
        d.update(reg14)
    rows = []
    for year, name, required, hint in _VC_YEARS:
        d = vc.get(year) or {}
        have = [(a, d[a]) for a in _VC_MAIN_KEYS if d.get(a)]
        miss = [a for a in _VC_MAIN_KEYS if not d.get(a)]
        ver_txt = " · ".join("%s %s" % (a, v) for a, v in have)
        if not have and required:
            state = "missing"
            detail = "未检测到安装（%s）" % hint
            fix = ("安装 VC++ %s 可再发行组件包：x64 与 x86 都装"
                   "（微软官网下载 vc_redist.x64.exe / vc_redist.x86.exe）"
                   % ("2015–2022" if year == "2015-2022" else year))
        elif not have:
            state = "info"
            detail = "未安装（%s）" % hint
            fix = ("只有老软件提示缺 msvcr80 / msvcr90 / msvcp90 等 DLL 时再装"
                   "（微软官网 VC++ 2005/2008 可再发行组件包）")
        elif miss:
            state = "partial"
            detail = "%s（缺 %s）" % (ver_txt, "、".join(miss))
            fix = ("补装 %s 版 VC++ %s 可再发行组件包（有些游戏/软件是 32 位，只装 x64 不够）"
                   % (" / ".join(miss),
                      "2015–2022" if year == "2015-2022" else year))
        else:
            state = "ok"
            detail = ver_txt
            fix = ""
        rows.append({"group": "VC++ 运行库", "name": name, "state": state,
                     "required": required, "detail": detail, "fix": fix,
                     "links": [] if state == "ok" else vc_links(year, miss)})
    return rows


# ---------------- .NET ----------------
_NET4_MAP = ((533320, "4.8.1"), (528040, "4.8"), (461808, "4.7.2"),
             (461308, "4.7.1"), (460798, "4.7"), (394802, "4.6.2"),
             (394254, "4.6.1"), (393295, "4.6"), (379893, "4.5.2"),
             (378675, "4.5.1"), (378389, "4.5"))


def net4_label(release):
    """Release DWORD → ".NET Framework 4.x" 版本标签；不认识返回 ""。"""
    try:
        r = int(release)
    except (TypeError, ValueError):
        return ""
    for num, label in _NET4_MAP:
        if r >= num:
            return label
    return ""


def _dotnet_versions():
    """%ProgramFiles%\\dotnet\\shared 下的版本目录（去重、按版本排序）。"""
    roots = []
    for base in (os.environ.get("ProgramFiles") or r"C:\Program Files",
                 os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"):
        roots.append(os.path.join(base, "dotnet", "shared"))
    out = {"Microsoft.NETCore.App": set(), "Microsoft.WindowsDesktop.App": set()}
    for root in roots:
        for fam in out:
            d = os.path.join(root, fam)
            try:
                for n in os.listdir(d):
                    if os.path.isdir(os.path.join(d, n)) and n[:1].isdigit():
                        out[fam].add(n)
            except OSError:
                pass
    return {k: sorted(v, key=_ver_key) for k, v in out.items()}


def _net_rows():
    rows = []
    # .NET Framework 4.x
    base4 = r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"
    ok, _t, rel = reg_read("HKLM\\" + base4, "Release")
    ver = _reg_str("HKLM\\" + base4, "Version")
    label = net4_label(rel if ok else None)
    if not label:
        rows.append({
            "group": ".NET", "name": ".NET Framework 4.x",
            "state": "missing", "required": True,
            "detail": "未检测到 .NET Framework 4.x（Release 缺失）",
            "fix": "安装 .NET Framework 4.8（Win7/8.1 需手动装；Win10/11 自带）",
            "links": [list(_DL_NET48)],
        })
    elif label in ("4.8", "4.8.1"):
        rows.append({
            "group": ".NET", "name": ".NET Framework 4.x",
            "state": "ok", "required": True,
            "detail": "%s（%s，Release %s）" % (label, ver, rel),
            "fix": "", "links": [],
        })
    elif rel >= 393295:  # 4.6+ 但低于 4.8
        rows.append({
            "group": ".NET", "name": ".NET Framework 4.x",
            "state": "partial", "required": True,
            "detail": "%s（%s，Release %s）" % (label, ver, rel),
            "fix": "升级到 .NET Framework 4.8（Win7 SP1 起可在线装；Win10 1803+ 自带 4.8）",
            "links": [list(_DL_NET48)],
        })
    else:
        rows.append({
            "group": ".NET", "name": ".NET Framework 4.x",
            "state": "partial", "required": True,
            "detail": "%s（%s，Release %s）" % (label, ver, rel),
            "fix": "版本过旧（低于 4.6）：装 .NET Framework 4.8（或 4.6.2+）",
            "links": [list(_DL_NET48)],
        })

    # .NET Framework 3.5（含 2.0/3.0，可选功能）
    ok35, _t35, inst35 = reg_read(
        r"HKLM\SOFTWARE\Microsoft\NET Framework Setup\NDP\v3.5", "Install")
    if ok35 and inst35 == 1:
        rows.append({
            "group": ".NET", "name": ".NET Framework 3.5（含 2.0/3.0）",
            "state": "ok", "required": False,
            "detail": "已启用（3.5 SP1）", "fix": "", "links": [],
        })
    else:
        rows.append({
            "group": ".NET", "name": ".NET Framework 3.5（含 2.0/3.0）",
            "state": "info", "required": False,
            "detail": "未启用（可选功能，老软件需要时才装）",
            "fix": "控制面板 → 程序 → 启用或关闭 Windows 功能 → 勾选 .NET Framework 3.5；"
                   "或运行 DISM /Online /Enable-Feature /FeatureName:NetFx3 /All",
            "links": [],       # 系统可选功能，无独立安装包链接
        })

    # .NET Core / .NET 5+ 运行时
    dv = _dotnet_versions()
    core, desk = dv.get("Microsoft.NETCore.App") or [], dv.get("Microsoft.WindowsDesktop.App") or []
    if core or desk:
        bits = []
        if core:
            bits.append(".NET Runtime 最高 %s（共 %d 版）" % (core[-1], len(core)))
        if desk:
            bits.append("Desktop Runtime 最高 %s（共 %d 版）" % (desk[-1], len(desk)))
        rows.append({
            "group": ".NET", "name": ".NET (Core) 5+ 运行时",
            "state": "ok", "required": False,
            "detail": " · ".join(bits), "fix": "", "links": [],
        })
    else:
        rows.append({
            "group": ".NET", "name": ".NET (Core) 5+ 运行时",
            "state": "info", "required": False,
            "detail": "未安装（只有 .NET 5/6/7/8/9 程序需要）",
            "fix": "需要时到微软官网下载 .NET Desktop Runtime（x64）安装",
            "links": [list(_DL_DOTNET)],
        })
    return rows


# ---------------- 其它常见运行环境 ----------------
def _other_rows(dirs):
    rows = []

    # Edge WebView2
    pv = ""
    for path, view in (
            ("HKLM\\SOFTWARE\\WOW6432Node\\Microsoft\\EdgeUpdate\\Clients\\" + _WEBVIEW2_CLIENT, ""),
            ("HKLM\\SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\" + _WEBVIEW2_CLIENT, ""),
            ("HKCU\\SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\" + _WEBVIEW2_CLIENT, "")):
        pv = _reg_str(path, "pv")
        if pv:
            break
    if pv:
        rows.append({
            "group": "其它", "name": "Edge WebView2 运行时",
            "state": "ok", "required": False, "detail": "版本 %s" % pv, "fix": "",
            "links": [],
        })
    else:
        rows.append({
            "group": "其它", "name": "Edge WebView2 运行时",
            "state": "info", "required": False,
            "detail": "未安装（很多新软件 / 登录窗口内嵌网页需要）",
            "fix": "安装 Microsoft Edge WebView2 Runtime（Evergreen，微软官网）",
            "links": [list(_DL_WEBVIEW2)],
        })

    # XNA Framework 4.0
    xna_ver = ""
    for base in (r"SOFTWARE\WOW6432Node\Microsoft\XNA\Framework\v4.0",
                 r"SOFTWARE\Microsoft\XNA\Framework\v4.0"):
        ok, _t, inst = reg_read("HKLM\\" + base, "Installed")
        if ok and inst == 1:
            xna_ver = _reg_str("HKLM\\" + base, "ProductVersion") or "4.0"
            break
    if xna_ver:
        rows.append({
            "group": "其它", "name": "XNA Framework 4.0",
            "state": "ok", "required": False,
            "detail": "已安装（%s）" % xna_ver, "fix": "", "links": [],
        })
    else:
        rows.append({
            "group": "其它", "name": "XNA Framework 4.0",
            "state": "info", "required": False,
            "detail": "未安装（只有 XNA 做的独立游戏需要）",
            "fix": "老游戏提示 XNA Framework 缺失时装 XNA Framework Redistributable 4.0",
            "links": [list(_DL_XNA)],
        })

    # OpenAL
    ok_oal, _t_oal, cnt = reg_read("HKLM\\SOFTWARE\\WOW6432Node\\OpenAL", "RefCount")
    oal_dll = _file_any(dirs, "OpenAL32.dll")
    if (ok_oal and cnt) or oal_dll:
        rows.append({
            "group": "其它", "name": "OpenAL 音频库",
            "state": "ok", "required": False,
            "detail": "已安装（OpenAL32.dll %s）" % ("有" if oal_dll else "未见于系统目录"),
            "fix": "", "links": [],
        })
    else:
        rows.append({
            "group": "其它", "name": "OpenAL 音频库",
            "state": "info", "required": False,
            "detail": "未安装（很多老游戏的 3D 音效用它）",
            "fix": "老游戏没声音 / 提示 OpenAL 缺失时安装 OpenAL 运行库（oalinst.exe）",
            "links": [list(_DL_OPENAL)],
        })

    # NVIDIA PhysX（老游戏常带）
    physx_dir = os.path.join(
        os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)",
        "NVIDIA Corporation", "PhysX", "Engine")
    found_px = False
    px_ver = ""
    try:
        subs = [n for n in os.listdir(physx_dir)
                if os.path.isdir(os.path.join(physx_dir, n))]
        if subs:
            found_px = True
            px_ver = "%d 个版本" % len(subs)
    except OSError:
        pass
    if found_px:
        rows.append({
            "group": "其它", "name": "NVIDIA PhysX 系统软件",
            "state": "ok", "required": False,
            "detail": "已安装（Engine %s）" % px_ver, "fix": "", "links": [],
        })
    else:
        rows.append({
            "group": "其它", "name": "NVIDIA PhysX 系统软件",
            "state": "info", "required": False,
            "detail": "未安装（只有用 PhysX 物理加速的老游戏需要）",
            "fix": "老游戏报 PhysX 缺失时装 NVIDIA PhysX 系统软件（游戏目录常自带 Installer）",
            "links": [],       # 没有稳定的官方独立下载页：按游戏自带安装包处理
        })

    rows.extend(_extra_runtime_rows(dirs))
    return rows


# ---------------- 2027-01-01 补充：Java / Vulkan / MSXML / VB6 ----------------
def _java_entries():
    """已安装的 Java 运行时/开发包显示名列表（优先卸载项，其次 JavaSoft 注册表）。"""
    found = []
    # ① 卸载项：显示名可读（Java 8 Update 301 / Eclipse Temurin JDK 17 / OpenJDK）
    for view in _UNINSTALL_VIEWS:
        for sub in _subkeys("HKLM", view, 500):
            key = view + "\\" + sub
            dn = _reg_str("HKLM\\" + key, "DisplayName")
            low = dn.lower()
            if not dn or "auto updater" in low:
                continue
            if any(k in low for k in ("java", "jdk", "jre", "temurin", "openjdk")):
                if dn not in found:
                    found.append(dn)
    if found:
        return found
    # ② 兜底：JavaSoft 注册表（只有注册表没有卸载项时；避免同版本重复列两遍）
    for base in (r"SOFTWARE\JavaSoft", r"SOFTWARE\WOW6432Node\JavaSoft"):
        for fam, tag in (("Java Runtime Environment", "JRE"),
                         ("Java Development Kit", "JDK"),
                         ("JRE", "JRE"), ("JDK", "JDK")):
            for ver in _subkeys("HKLM", base + "\\" + fam, 20):
                item = "%s %s" % (tag, ver)
                if item not in found:
                    found.append(item)
    return found


def _java_rows():
    found = _java_entries()
    if found:
        more = (" 等 %d 项" % len(found)) if len(found) > 3 else ""
        return [{
            "group": "其它", "name": "Java 运行时（JRE / JDK）",
            "state": "ok", "required": False,
            "detail": "已安装：%s%s" % ("、".join(found[:3]), more),
            "fix": "", "links": [],
        }]
    return [{
        "group": "其它", "name": "Java 运行时（JRE / JDK）",
        "state": "info", "required": False,
        "detail": "未安装（只有 Java 程序需要：Minecraft、部分网银/办公软件）",
        "fix": "需要时装 Java 8+（Oracle 官方）或 Adoptium Temurin（开源 OpenJDK）",
        "links": [list(_DL_JAVA), list(_DL_TEMURIN)],
    }]


def _vulkan_rows(dirs):
    vk = _file_any(dirs, "vulkan-1.dll")
    if vk:
        return [{
            "group": "其它", "name": "Vulkan 运行库",
            "state": "ok", "required": False,
            "detail": "已安装（vulkan-1.dll 有）", "fix": "", "links": [],
        }]
    return [{
        "group": "其它", "name": "Vulkan 运行库",
        "state": "info", "required": False,
        "detail": "未检测到 vulkan-1.dll（新游戏 / 模拟器可能用到）",
        "fix": "先更新显卡驱动（Vulkan 运行库随 NVIDIA / AMD / Intel 驱动一起装）；"
               "仍缺再从 LunarG 装 Vulkan Runtime",
        "links": [list(_DL_VULKAN)],
    }]


def _msxml_rows(dirs):
    m6 = _file_any(dirs, "msxml6.dll")
    m4 = _file_any(dirs, "msxml4.dll")
    if m6:
        return [{
            "group": "其它", "name": "MSXML 解析器（6.0 / 4.0）",
            "state": "ok", "required": True,
            "detail": "MSXML 6.0 有 · MSXML 4.0 %s"
                      % ("有" if m4 else "未装（只有老软件需要，可忽略）"),
            "fix": "", "links": [],
        }]
    return [{
        "group": "其它", "name": "MSXML 解析器（6.0 / 4.0）",
        "state": "missing", "required": True,
        "detail": "未检测到 msxml6.dll（MSXML 6.0 缺失，很多软件/游戏依赖）",
        "fix": "先跑「系统文件修复」的 sfc /scannow；仍缺安装 MSXML 6.0 SP2"
               "（微软下载中心），老软件另需 MSXML 4.0 SP3",
        "links": [],
    }]


def _vb6_rows(dirs):
    vb = _file_any(dirs, "msvbvm60.dll")
    if vb:
        return [{
            "group": "其它", "name": "Visual Basic 6.0 运行库",
            "state": "ok", "required": False,
            "detail": "已安装（msvbvm60.dll 有）", "fix": "", "links": [],
        }]
    return [{
        "group": "其它", "name": "Visual Basic 6.0 运行库",
        "state": "info", "required": False,
        "detail": "未安装（只有很老的 VB6 程序 / 老游戏需要）",
        "fix": "提示 MSVBVM60.DLL / MSVBVM50.DLL 缺失时装 VB6 运行库"
               "（游戏目录常自带 vbrun60 安装包）",
        "links": [],
    }]


def _extra_runtime_rows(dirs):
    rows = []
    rows.extend(_java_rows())
    rows.extend(_vulkan_rows(dirs))
    rows.extend(_msxml_rows(dirs))
    rows.extend(_vb6_rows(dirs))
    return rows


# ---------------- 总入口 ----------------
def runtime_env_check():
    """只读检测运行环境 → `{"ok", "summary", "rows", "missing"}`（见模块头说明）。"""
    dirs = _sys_dirs()
    rows = []
    rows.extend(_dx_rows(dirs))
    rows.extend(_vc_rows())
    rows.extend(_net_rows())
    rows.extend(_other_rows(dirs))
    missing = [r["name"] for r in rows
               if r.get("required") and r.get("state") in ("missing", "partial")]
    ok = not missing
    if ok:
        summary = ("运行环境齐全：DirectX / VC++ / .NET 及常用运行库都已就绪"
                   "（共检测 %d 项）。" % len(rows))
    else:
        summary = ("发现 %d 项未装全：%s。按「建议」列补齐即可；"
                   "其余 %d 项正常。" % (len(missing), "、".join(missing),
                                        len(rows) - len(missing)))
    return {"ok": ok, "summary": summary, "rows": rows, "missing": missing}
