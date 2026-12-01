# -*- coding: utf-8 -*-
"""纯函数（无副作用）。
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
    _GUID,
    _guid_from_str,
)


def hex_md5(b):
    import hashlib
    return hashlib.md5(b).hexdigest()


def _val_match(data, want, mode="eq"):
    """规则值比较：mode="contains" 用于复合字符串，其余走 int 宽容比较。"""
    if mode == "contains":
        return str(want) in str(data or "")
    try:
        return int(data) == int(want)
    except (TypeError, ValueError):
        return str(data).strip() == str(want).strip()


def _merge_kv_string(cur, piece):
    """把 "GpuPreference=2;" 这类段合并进 "A=1;B=2;" 复合串。
    """
    piece = str(piece).strip().rstrip(";")
    key = piece.split("=", 1)[0].strip()
    parts = [p.strip() for p in str(cur or "").split(";") if p.strip()]
    out, replaced = [], False
    for p in parts:
        if p.split("=", 1)[0].strip().lower() == key.lower():
            out.append(piece)
            replaced = True
        else:
            out.append(p)
    if not replaced:
        out.append(piece)
    return "".join(s + ";" for s in out if s)


# 名称关键词：命中即视为系统组件（运行库 / SDK / 更新补丁 等）
_SYS_NAME_HINTS = ("visual c++", "redistributable", ".net ", "windows sdk",
                   "windows software development kit", "运行库", "runtime",
                   "update for", "hotfix", "driver")


def _app_kind(name, publisher, sys_comp, parent=""):
    """区分「系统自带 / 商店」与「自己安装」的软件。
    """
    pub = (publisher or "").strip().lower()
    low = (name or "").strip().lower()
    if sys_comp in (1, "1") or parent:
        return "system"
    if "microsoft" in pub or pub in ("windows", "microsoft windows"):
        return "system"
    for kw in _SYS_NAME_HINTS:
        if kw in low:
            return "system"
    return "user"


def _cn_date_to_yyyymmdd(s):
    """「2026年10月2日 0:00:00」/「2026-10-02」/「2026/10/02」→ 20261002。"""
    s = (s or "").strip()
    m = re.search(r"(\d{4})\s*[年/-]\s*(\d{1,2})\s*[月/-]\s*(\d{1,2})", s)
    if m:
        try:
            return "%04d%02d%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except (ValueError, TypeError):
            return ""
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)      # 美式 M/D/YYYY
    if m:
        try:
            return "%04d%02d%02d" % (int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except (ValueError, TypeError):
            return ""
    return ""


_NUM8_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")


def norm_date(s):
    """把 ARP 里格式不统一的日期归一成 `YYYYMMDD`；认不出就返回空串。

    为什么需要它：**ARP 的 InstallDate 由各安装器自己写，格式并不统一**。
    实测本机 368 个程序里有 3 个是美式 M/D/YYYY（'5/26/2024'、'3/15/2026'）。
    直接拿原串做比较会判错：`'5/26/2024' >= '20260927'` 为 True
    （因为 `'5' > '2'`），两年前装的软件于是混进了「最近安装」。

    支持 `YYYYMMDD` / `YYYY-MM-DD` / `YYYY/MM/DD` / `2026年10月2日` / `M/D/YYYY`，
    并**校验是真实存在的日期**（2/30 这类直接判失败）。
    注意：只归一化用于**比较**的副本，条目里的原始 `date` 值保持不动
    （界面要照原样显示注册表里写的日期）。
    """
    t = str(s or "").strip()
    if not t:
        return ""
    m = _NUM8_RE.match(t)
    if m:
        ymd = "%04d%02d%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    else:
        ymd = _cn_date_to_yyyymmdd(t)
    if len(ymd) != 8 or not ymd.isdigit():
        return ""
    try:
        import datetime as _dt
        _dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
    except (ValueError, TypeError):
        return ""
    return ymd


_UNINST_VER_RE = re.compile(r"\d+(?:[.\-_]\d+)*")


_UNINST_JUNK_RE = re.compile(r"[\s\-_()（）\[\]【】<>《》,，.。、:：;；/\\|'\"!！?？*+~`]+")


def _uninst_norm_name(s):
    """归一化程序名 / 窗口标题，用于宽松匹配卸载器窗口。

    为什么不直接比原串：**程序名和卸载窗口标题常常不是同一个写法**。
    希沃白板 5 的卸载窗口标题就是「希沃白板」（没有版本号 "5"），
    单向 `程序名 in 窗口标题` 永远匹配不上（实测 `_uninst_window_alive("希沃白板 5")`
    → False），于是「卸载界面还开着」被误判成「卸载程序已关闭」，用户刚看到
    卸载界面就收到「似乎取消了卸载」。

    归一化做三步：小写 → 去版本号（连续数字与点，含 "5" / "5.0" / "1.2.3"）
    → 去空格 / 连字符 / 下划线 / 括号 / 标点。
    于是「希沃白板 5」「希沃白板（5）」「希沃白板 V5」都变成「希沃白板」，
    与窗口标题「希沃白板」相等。
    """
    t = str(s or "").strip().lower()
    if not t:
        return ""
    t = _UNINST_VER_RE.sub("", t)          # 版本号：5 / 5.0 / 1.2.3 / 2026
    t = _UNINST_JUNK_RE.sub("", t)         # 空格 - _ 括号 标点
    return t


# ---- 残留扫描（常见检查位置）----
# 旧实现只扫 5 个根目录的**第一层**，漏掉最常见的第二层：
#   %LOCALAPPDATA%\Programs\<名>（VSCode / Electron 类全在这）、
#   C:\Program Files\<厂商>\<名>、%APPDATA%\<厂商>\<名>；
_STOP_WORDS = {"inc", "ltd", "llc", "corp", "co", "gmbh", "limited", "company",
               "software", "technologies", "technology", "studio", "team", "the",
               "app", "desktop", "client", "setup", "update", "official", "tool",
               # 品类通用词：命中它们会把无关程序也扫进来（如 downloader 命中
               # Xbox Accessories、video 命中 MPC-BE），一律不作为匹配 token
               "video", "downloader", "download", "player", "manager", "editor",
               "viewer", "converter", "browser", "music", "photo", "code", "drive",
               "notes", "note", "reader", "writer", "mail", "chat", "suite", "office",
               "tools", "utility", "utilities", "system", "service", "driver",
               "runtime", "library", "home", "pro", "plus", "lite", "free", "portable",
               "media", "audio", "image", "graphics", "design", "master", "cleaner",
               "assistant", "center", "panel", "control", "windows", "microsoft",
               "premium", "edition", "ultimate", "professional", "standard", "basic"}


def _res_tokens(name, publisher, extra=()):
    """匹配 token：规范化全名（**先剥掉版本号/位数**，否则 "7-Zip 24.09 (x64)"
    会变成 "7zip2409x64" 而匹配不上 "7-Zip"）+ 去停用词后的独立词（≥5 字符）。"""
    full, words = set(), set()
    for src in [name or "", publisher or ""] + list(extra or ()):
        s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", src or "").strip().lower()
        if not s:
            continue
        full.add(s.replace(" ", ""))
        # 只剥"多位数/点位版本号"与位数标记；单个数字保留（"7-Zip" 的 7 是名字一部分）
        s2 = re.sub(r"\b(?:v?\d{2,}(?:[.\d]+)?|x64|x86|amd64|i386|bit|beta|alpha|rc|final|edition)\b",
                    " ", s, flags=re.I)
        s2 = re.sub(r"\s+", " ", s2).strip()
        if s2:
            full.add(s2.replace(" ", ""))
            parts = s2.split()
            # 前两词拼接与首词：补齐 "7-Zip → 7zip"、"WinRAR 7 → winrar" 这类
            if len(parts) >= 2:
                full.add(parts[0] + parts[1])
            if len(parts[0]) >= 5 and parts[0] not in _STOP_WORDS:
                full.add(parts[0])
            for w in parts:
                if len(w) >= 5 and w not in _STOP_WORDS:
                    words.add(w)
    return full, (words - full)


def _res_score(entry, full, words, fuzzy=True):
    """命中强度：2 = 全名精确/子串匹配（可靠）；1 = 仅独立词匹配（可能与同名
    品类混淆，低置信 → UI 默认不勾选）；0 = 未命中。

    只做精确子串 / 独立词匹配，**不做编辑距离容错**（Levenshtein 会把名字
    相似但不同的软件误配，宁可漏报不误删）。
    `fuzzy` 参数保留仅为兼容旧调用签名，已不再参与匹配。
    """
    el = re.sub(r"[^\w\u4e00-\u9fff]+", " ", (entry or "")).strip().lower()
    if not el:
        return 0
    eln = el.replace(" ", "")
    if eln in full:
        return 2
    if set(el.split()) & words:
        return 1
    return 0


def _res_hit(entry, full, words, fuzzy=True):
    """是否命中（含低置信）。"""
    return _res_score(entry, full, words, fuzzy) > 0


def _norm_name(s):
    """名字归一：小写、去掉版本号/位数/括号这类噪声，只留可比的词。
    """
    s = str(s or "").lower()
    s = re.sub(r"[\(（].*?[\)）]", " ", s)          # 括号内容
    s = re.sub(r"\b(?:x64|x86|64-bit|32-bit|64位|32位)\b", " ", s)
    s = re.sub(r"\bv?\d+(?:[.\-_]\d+)+[a-z]?\b", " ", s)   # 120.0.6099.71 / v1.2.3
    s = re.sub(r"\bv\d+\b", " ", s)
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)  # 标点 → 空格（保留中文）
    return " ".join(s.split())


# 安装监视
#
# 用法：装软件前先开启监视 —— 先记录当前状态、再运行
# 安装包、最后列出这次安装**动了什么**并可一键清掉。这是「事前记录」，
# 比事后靠名字猜残留准得多。
#
# 刻意**不存两份全量快照**：实测 HKLM\SOFTWARE 全递归要 29.9 秒 / 61 万个键。
#   · 文件系统 —— 存基线（normcase 路径 → mtime，10 万条约 4 秒），停止时重扫
#     对比，能**准确区分**新增 / 修改 / 删除；
#   · 注册表 —— 只存「浅层基线」（HKLM/HKCU 下 SOFTWARE 的直接子键名，几千个
#     字符串），停止时用 QueryInfoKey 的 LastWriteTime **剪枝**（某键写入时间早于
#     起点就整棵跳过）。实测 29.9 秒 → 0.0~0.4 秒。
#
# 安全边界：新增的可以清（送回收站）；**修改过的只报告不处理** —— 它覆盖了原有
# 内容，删掉只会弄坏原来的程序。
#
# 已知边界：安装程序若刻意把新文件 mtime 改旧（少数安装器保留原时间戳），
# 这类抓不到。对「刚装完想反悔」这个主用途影响不大。
_FT_EPOCH = 11644473600          # 1601-01-01 → 1970-01-01 的秒数


def _ft_from_unix(u):
    """unix 秒 → 注册表用的 100ns FILETIME。"""
    return int((float(u) + _FT_EPOCH) * 10000000)


def _unix_from_ft(ft):
    """FILETIME → unix 秒（无效返回 0.0）。"""
    try:
        return (float(ft) / 10000000.0) - _FT_EPOCH if ft else 0.0
    except (TypeError, ValueError):
        return 0.0


def _norm_path(p):
    """规范化路径用于比对（小写、去尾部分隔符、展开环境变量）。"""
    try:
        s = os.path.expandvars((p or "").strip().strip('"'))
        if not s:
            return ""
        return os.path.normcase(os.path.abspath(s)).rstrip("\\/")
    except Exception:
        return ""


def _parse_iso_utc(s):
    """'2026-11-07T04:57:21Z' → aware datetime(UTC)；解析失败返回 None。"""
    s = (s or "").strip()
    if not s:
        return None
    try:
        import datetime as _dt
        d = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=_dt.timezone.utc)
        return d
    except (ValueError, TypeError):
        return None


def _ver_tuple(v):
    """'v1.10.2' -> (1, 10, 2)：纯数字逐段比较，非数字段按 0。"""
    out = []
    for part in str(v or "").strip().lstrip("vV").split("."):
        m = re.match(r"\d+", part)
        out.append(int(m.group()) if m else 0)
    return tuple(out) if out else (0,)


def _is_guid(s):
    return bool(s and re.match(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$", s))


def cores_to_mask(cores):
    """逻辑核号列表 → 亲和掩码（最多 64 位）。"""
    mask = 0
    for c in cores or []:
        try:
            c = int(c)
        except Exception:
            continue
        if 0 <= c < 64:
            mask |= (1 << c)
    return mask


def _fmt_b(n):
    """字节数转好读文本（体检报告用，避免依赖 UI 的 fmt_bytes）。"""
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.0f %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024
    return "0 B"


def _parse_size_text(txt):
    """从文本里解析 `12.3 GB` 这类容量 → 字节数。"""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(TB|GB|MB|KB)", txt or "", re.I)
    if not m:
        return 0
    try:
        v = float(m.group(1))
    except ValueError:
        return 0
    unit = m.group(2).upper()
    return int(v * {"KB": 1024, "MB": 1024 ** 2,
                    "GB": 1024 ** 3, "TB": 1024 ** 4}[unit])


# 显示适配器（显卡）类 GUID。`pnputil /enum-drivers` 的「类 GUID」字段值。
# AMD/Intel 的 provider 关键词会命中大量 System / Extension 类 chipset 驱动，
# 深度卸载只允许删显示类，这里作为 class_guids 白名单引用。
DISPLAY_CLASS_GUID = "{4d36e968-e325-11ce-bfc1-08002be10318}"


VENDOR_TEMPLATES = {
    "nvidia": {
        "label": "NVIDIA",
        "pnp_prefix": "VEN_10DE",
        "driver": {"provider_kw": ("nvidia",), "original_prefix": ("nv",)},
        "services": {"prefix": ("nv",)},
        "registry": {
            "services_sub": r"SYSTEM\CurrentControlSet\Services",
            "soft_hklm": [r"SOFTWARE\NVIDIA Corporation"],
            "soft_hkcu": [r"Software\NVIDIA Corporation"],
            "filter_key": r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}",
            "filter_prefix": ("nv",),
        },
        "dirs": [r"C:\Program Files\NVIDIA Corporation", r"C:\Program Files (x86)\NVIDIA Corporation",
                 r"C:\ProgramData\NVIDIA", r"C:\ProgramData\NVIDIA Corporation", r"C:\NVIDIA",
                 r"%LocalAppData%\NVIDIA", r"%AppData%\NVIDIA"],
        "tasks": {"keywords": ("nvidia", "nv")},
        # ⚠️ 不能按 publisher_kw=("NVIDIA",) 匹配：NVIDIA 发布的还有整个 CUDA 开发工具
        # （nvcc/CUBLAS/CUSOLVER/Compute Sanitizer 等，实测本机 65 个），卸载显卡时连带删
        # 会毁掉深度学习环境。改为按名字精确匹配显卡配套（App/控制面板/GFE/PhysX/HD Audio）。
        "companion": {"name_kw": ("nvidia app", "nvidia control panel", "geforce experience",
                                  "nvidia physx", "physx system software", "nvidia hd audio",
                                  "nvidia graphics driver", "nvidia display driver"),
                      "publisher_kw": (),
                      # 开发工具（CUDA 全家桶）：**双条件**匹配（publisher 是 NVIDIA 且名字命中
                      # 下面关键词），默认 optional 不勾选，用户勾选才卸载。与 publisher_kw 的
                      # 全量匹配不同，双条件不会把非开发工具算进来。
                      "devtools_pub_kw": ("nvidia",),
                      "devtools_name_kw": ("cuda", "cublas", "cusolver", "cusparse",
                                           "curand", "cufft", "cudart", "cupti", "npp",
                                           "nvfatbin", "libnvptxcompiler", "compute sanitizer",
                                           "ctadvisor", "cuobjdump", "disassembler",
                                           "crt development", "cuxxfilt", "nvcc",
                                           "nvdisasm", "aiuser container")},
        "auto_reinstall": {"path": r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\DriverSearching",
                           "value": "SearchOrderConfig", "off": 0},
        "blocklist_services": (),
    },
    "amd": {
        "label": "AMD",
        "pnp_prefix": "VEN_1002",   # 仅声明，本次不消费
        "warning": "AMD 内核显示服务 amdkmdag / amdwddmg（旧 Catalyst 为 atikmdag）删除 = 清除活动显示栈，与 NVIDIA 删 nvlddmkm 一致；务必断网 + 先建还原点。",
        "driver": {"provider_kw": ("amd", "ati", "advanced micro devices"),
                   "original_prefix": ("ati", "amd", "u0", "c0"),
                   "class_guids": (DISPLAY_CLASS_GUID,)},
        "services": {"prefix": (), "names": (
            # 只列**显示栈**服务键名（宁漏勿错）：amdsata/amdxata/amdsbs/amdk8/
            # amdppm/amdgpio2/amdi2c/amdwps 是存储/芯片组/电源服务，绝不可删。
            "amdkmdag", "amdkmdap", "amdwddmg", "atikmdag", "atikmpag",
            "atieclxx", "atiesrxx", "amdfendr", "amdfendrmgr",
            "amd external events utility", "radeonsoftware", "radeonsoftware service",
        )},
        "registry": {
            "services_sub": r"SYSTEM\CurrentControlSet\Services",
            "soft_hklm": [r"SOFTWARE\AMD", r"SOFTWARE\ATI Technologies",
                          r"SOFTWARE\WOW6432Node\AMD", r"SOFTWARE\WOW6432Node\ATI Technologies"],
            "soft_hkcu": [r"Software\AMD", r"Software\ATI Technologies"],
            "filter_key": r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}",
            "filter_prefix": ("amd", "ati"),
        },
        "dirs": [r"C:\AMD", r"C:\Program Files\AMD", r"C:\Program Files (x86)\AMD",
                 r"C:\ProgramData\AMD", r"%LocalAppData%\AMD", r"%AppData%\AMD",
                 r"%LocalAppData%\RadeonInstaller", r"%AppData%\..\LocalLow\AMD"],
        "tasks": {"keywords": ("amd", "radeon", "startcn", "startdvr", "startcnbm", "modifylinkupdate"),
                  "names": ("startcn", "startdvr", "startcnbm", "modifylinkupdate",
                            "amd compute", "amdinstalllauncher", "amdinstalluep",
                            "amd uwp launcher", "amd link driver", "amdrelauncher",
                            "amdryzenmastersdktask", "amd updater", "amd thankingurl",
                            "amdautoupdate", "amdlinkupdate")},
        "companion": {"name_kw": ("amd software", "radeon", "amd link", "amd ryzen master", "amd wvr"),
                      "publisher_kw": (),
                      "exclude_kw": ("amd chipset",), "optional_kw": ("ryzen master",)},
        "auto_reinstall": {"path": r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\DriverSearching",
                           "value": "SearchOrderConfig", "off": 0},
        "blocklist_services": (),
    },
    "intel": {
        "label": "Intel",
        "pnp_prefix": "VEN_8086",   # 仅声明，本次不消费
        "warning": "Intel 内核显示服务名就是 igfx（活动显示驱动），误删后果比独立显卡更重（核显承担系统显示输出）。请确保已接独立显卡或备好外接恢复手段再执行。",
        "driver": {"provider_kw": ("intel",),
                   "original_prefix": ("iigd", "igdlh", "igfx", "intc", "igc", "igdkmd"),
                   "class_guids": (DISPLAY_CLASS_GUID,)},
        "services": {"prefix": ("igfx",),
                     "names": ("cplspcon", "ctachilddriver", "gscauxdriver", "gscx64", "intelgfxfwupdatetool")},
        "registry": {
            "services_sub": r"SYSTEM\CurrentControlSet\Services",
            "soft_hklm": [r"SOFTWARE\Intel", r"SOFTWARE\WOW6432Node\Intel"],
            "soft_hkcu": [r"Software\Intel"],
            "filter_key": r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}",
            "filter_prefix": ("igfx",),
            "values": [
                {"hive": "HKCU", "sub": r"Software\Microsoft\Windows\CurrentVersion\Run",
                 "value": "Intel® Graphics Software"},
                {"hive": "HKLM", "sub": r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
                 "value": "Intel® Graphics Software"},
            ],
        },
        "dirs": [r"C:\Intel", r"C:\Program Files\Intel", r"C:\Program Files (x86)\Intel",
                 r"C:\ProgramData\Intel", r"%LocalAppData%\Intel", r"%AppData%\Intel",
                 r"C:\Program Files\Common Files\Intel\OpenCL", r"C:\Intel\Graphics"],
        "tasks": {"keywords": ("intel", "igfx", "arc", "igcc"),
                  "names": ("intelsurqc", "intel ptt ek recertification", "intel software asset manager")},
        # ⚠️ 不能按 publisher_kw=("intel",) 匹配：Intel 发布的不止显卡（无线/蓝牙/芯片组/oneAPI），
        # 实测本机 "英特尔(R) 无线 Bluetooth(R)" 会被误判成显卡配套 → 卸载显卡时连带删蓝牙驱动。
        # 改为按名字精确匹配显卡软件（含 (R)/® 变体），宁漏勿错。
        "companion": {"name_kw": ("intel graphics", "intel(r) graphics", "intel® graphics",
                                  "intel arc", "intel driver", "intel computing improvement"),
                      "publisher_kw": (), "exclude_kw": (),
                      "optional_kw": ("driver & support assistant", "dsa")},
        "auto_reinstall": {"path": r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\DriverSearching",
                           "value": "SearchOrderConfig", "off": 0},
        "blocklist_services": (),
    },
}


def _nv_tmpl(vendor="nvidia"):
    """取厂商模板（纯函数）。未知厂商给空模板，调用方据此判「不支持」。"""
    return VENDOR_TEMPLATES.get(vendor) or {}


def _nv_label(vendor):
    """取厂商显示名（模板 label，缺省回退 vendor id）。"""
    return _nv_tmpl(vendor).get("label") or vendor


def leak_verdict(samples, mem_pct=0.30, mem_abs=100 * 1024 * 1024,
                 handle_pct=0.20, handle_abs=200):
    """内存 / 句柄增长判定（A4 泄漏监控，纯函数）。

    samples=[{mem, handles, threads, ts, alive?}, ...]（时间升序，至少 2 帧）。
    内存「+mem_pct 或 +mem_abs」、句柄「+handle_pct 或 +handle_abs」任一触发即告警。
    返回 {mem_growth_pct, mem_growth_bytes, handle_growth_pct, handle_growth,
          mem_alert, handle_alert, verdict:'leak'|'normal'|'exited', text}。
    """
    samples = [x for x in (samples or []) if isinstance(x, dict)]
    mems = [int(x.get("mem") or 0) for x in samples if x.get("mem") is not None]
    hs = [int(x["handles"]) for x in samples if x.get("handles") is not None]
    exited = bool(samples) and samples[-1].get("alive") is False

    def _growth(vals):
        if not vals:
            return 0.0, 0
        if len(vals) < 2:
            return 0.0, 0
        grow = vals[-1] - vals[0]
        pct = grow * 100.0 / vals[0] if vals[0] else (100.0 if vals[-1] > 0 else 0.0)
        return pct, grow

    mem_growth_pct, mem_growth_bytes = _growth(mems)
    handle_growth_pct, handle_growth = _growth(hs)

    mem_alert = (mem_growth_bytes >= mem_abs) or (mem_growth_pct >= mem_pct * 100)
    handle_alert = (handle_growth >= handle_abs) or (handle_growth_pct >= handle_pct * 100)

    if exited:
        verdict, text = "exited", "进程已退出，采样提前结束"
    elif mem_alert or handle_alert:
        verdict = "leak"
        parts = []
        if mem_alert and len(mems) >= 2:
            parts.append("内存 %s → %s，%+.0f%%" % (
                _fmt_b(mems[0]), _fmt_b(mems[-1]), mem_growth_pct))
        if handle_alert and len(hs) >= 2:
            parts.append("句柄 %d → %d，%+.0f%%" % (
                hs[0], hs[-1], handle_growth_pct))
        text = "疑似泄漏：" + "；".join(parts) + "（GC 型进程内存有锯齿，仅供参考）"
    else:
        verdict = "normal"
        text = "增长正常：内存 %+.0f%%、句柄 %+.0f%%" % (
            mem_growth_pct, handle_growth_pct)

    return {"mem_growth_pct": mem_growth_pct,
            "mem_growth_bytes": mem_growth_bytes,
            "handle_growth_pct": handle_growth_pct,
            "handle_growth": handle_growth,
            "mem_alert": mem_alert,
            "handle_alert": handle_alert,
            "verdict": verdict,
            "text": text}


