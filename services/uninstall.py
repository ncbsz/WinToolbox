# -*- coding: utf-8 -*-
"""软件卸载 / 残留扫描 / 残留清理 / 孤儿项清理。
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
    BACKUP,
    BK_REGISTRY,
    DATA_ROOT,
    CFG_DIR,
    DATA,
    _HIVE_KEYS,
    _INVALID_HANDLE,
    _k32,
    _reg_backup,
    _reg_key_exists,
    _reg_values,
    _subkeys,
    ps,
    reg_delete,
    reg_read,
    reg_write,
    run,
    _delete_tree,
)

from services._pure import (
    _app_kind,
    _norm_name,
    _norm_path,
    _res_hit,
    _res_score,
    _res_tokens,
    _uninst_norm_name,
    _ver_tuple,
)

from services.software import (
    _uninst_exe_missing,
    list_software,
    parse_uninstall_cmd,
)

from services.disk import (
    _NEVER_DELETE,
    _PROTECT_PREFIXES,
    _in_use_dirs,
    _is_protected_dir,
    _never_delete_paths,
    dir_size,
    known_folder,
)
from services.cleanup import reg_delete_tree



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


_NV_LOCK = threading.Lock()


_CPU_TEMP_LOCK = threading.Lock()


# 软件卸载执行
#
# 旧实现把整条 UninstallString 丢给 `cmd /c start ""`：无引号且含空格的路径
# 会被空格截断（C:\Program Files\Foo\unins000.exe 直接打不开）；而且命令一发出
# 就立刻返回 —— 卸载还没跑完就弹残留扫描，自然什么都扫不到。
# 现在：解析命令行 → CreateProcess 直接启动（exe 统一加引号）→ 等卸载真正结束
# （顶层进程退出 + 该程序的 Uninstall 注册表键消失，双判据）。
_MSI_GUID_RE = re.compile(r"\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
                          r"[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}")


_UNINST_MIN_LEN = 3          # 双向包含时较短一方的下限（防止 "QQ"/"5" 乱命中）


def uninstall_software(key_path, cmd, timeout=600, install_dirs=(), on_wait=None,
                       quiet=False, name="", should_stop=None):
    """执行卸载并**等它真正结束**（后台线程调用，可能运行几十分钟）。
    """
    cmd = (cmd or "").strip()
    if not cmd:
        return {"ok": False, "msg": "该程序没有卸载命令", "mode": "error"}
    guid = _srv()._msi_guid(cmd)
    exe = ""
    is_msi = bool(guid and re.search(r"msiexec", cmd, re.I))
    if is_msi:
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                           "System32", "msiexec.exe")
        line = '"%s" /x %s %s /norestart' % (exe, guid,
                                             "/qn" if quiet else "/qb")
    else:
        exe, args = parse_uninstall_cmd(cmd)
        if not exe:
            return {"ok": False, "msg": "无法解析卸载命令", "mode": "error"}
        if exe.lower().endswith((".bat", ".cmd")):
            line = '"%s" %s' % (os.environ.get("ComSpec", "cmd.exe"),
                                subprocess.list2cmdline([exe] + (args.split() if args else [])))
        else:
            probe = exe if os.path.isabs(exe) else (shutil.which(exe) or exe)
            if os.path.isabs(probe) and not os.path.exists(probe):
                # ⚠️ 竞态：有的安装器（希沃这类 stub 型）会先写一个占位、
                # 再替换/移动真正的卸载器，中途 os.path.exists 会短暂为 False。
                # 实测希沃 EasiNote5：检查时"不存在"，同一秒再看就有了
                # （文件时间戳正是点卸载那一刻）。
                # 但**只有目录还在时**才值得重试 —— 目录整个不存在就是真缺失
                # （如 C:\绝不存在\x.exe），立刻判定，别白等 0.8 秒。
                _pdir = os.path.dirname(probe)
                if _pdir and os.path.isdir(_pdir):
                    for _try in range(4):
                        time.sleep(0.2)
                        if os.path.exists(probe):
                            break
                    else:
                        return {"ok": False, "exe": exe, "left": True,
                                "mode": "error",
                                "msg": "卸载程序文件不存在：%s\n该注册表项可能是卸载残留，"
                                       "可直接用「扫描卸载残留」清理。" % exe}
                else:
                    return {"ok": False, "exe": exe, "left": True, "mode": "error",
                            "msg": "卸载程序文件不存在：%s\n该注册表项可能是卸载残留，"
                                   "可直接用「扫描卸载残留」清理。" % exe}
            line = '"%s" %s' % (probe, args)
    try:
        proc = subprocess.Popen(line, shell=False)
    except Exception as e:
        return {"ok": False, "exe": exe, "mode": "error",
                "msg": "启动卸载程序失败：%s" % str(e)[:160]}
    t0 = time.time()
    deadline = t0 + max(60, int(timeout))
    # 卸载器自我复制到 %TEMP% 重启时，副本名字可能变（Au_.exe 之类），
    # 用「卸载程序同目录里的可执行文件」补一份候选名，提高识别率。
    extra = set()
    if not is_msi:
        try:
            ud = os.path.dirname(exe)
            if ud and os.path.isdir(ud):
                for nm in os.listdir(ud)[:80]:
                    if nm.lower().endswith((".exe", ".bat", ".cmd")):
                        extra.add(nm.lower())
        except OSError:
            pass
    dirs = list(install_dirs or ())
    left = True
    mode = "timeout"
    seen_gone_at = None
    # ⚠️ Popen 成功本身就等于「卸载程序已经启动」，不要靠轮询里的 alive 去捕捉：
    # 卸载器常见的动作是「起一个进程 → 自我复制到 %TEMP% 再重启 → 原进程立刻退出」，
    # 1.2 秒的采样间隔可能整段错过，导致 started 永远是 False →
    # `started and not alive` 永远不成立 → 一路跑到 1800 秒超时。
    # 那样用户看到的是「卸载完什么反应都没有、残留扫描永远不弹」。
    started = True
    while time.time() < deadline:
        # 用户点了「中止等待」→ 结束轮询，按取消处理（不再等满超时）。
        if should_stop is not None:
            try:
                if should_stop():
                    mode = "cancelled"
                    msg = "用户中止了卸载等待"
                    break
            except Exception:                                # noqa: BLE001
                pass
        alive = _srv()._uninst_procs_alive(exe, dirs, extra, proc=proc,
                                    match_name=not is_msi)
        # 窗口还在 = 用户还在操作卸载器（launcher 形态下父进程会先退，
        # 光看进程会误判成「已关闭」→ 刚弹界面就提示「似乎取消了卸载」）。
        if not alive and _srv()._uninst_window_alive(name, dirs):
            alive = True
        if alive:
            started = True
        gone = not _srv()._arp_key_exists(key_path)
        # 启动后头 2 秒不做「已关闭」判定：卸载器还在起进程 / 正在自我复制切换，
        # 此刻 alive 为 False 是假象，据此判 cancelled 会让用户看到「似乎取消了卸载」。
        _settled = (time.time() - t0) > 2.0
        # 主判据：卸载程序进程已全部关闭 → 用户已经关掉自带卸载程序
        if started and _settled and not alive:
            # ⚠️ 连续 3 秒都确认「进程和窗口都不在」才判结束。
            # 单次采样会撞上两种假象：① 卸载器的关窗动画期间窗口刚隐藏、
            # ② 它正在重启到新进程（launcher → 真正的卸载器）。这两种都会让
            # 用户看到「刚弹出界面就提示似乎取消了卸载」（希沃实测）。
            _really_gone = True
            for _ in range(3):
                time.sleep(1.0)
                if (_srv()._uninst_procs_alive(exe, dirs, extra, proc=proc,
                                        match_name=not is_msi)
                        or _srv()._uninst_window_alive(name, dirs)):
                    _really_gone = False
                    break
            if not _really_gone:
                continue                     # 又起来了 → 继续等，别急着判定
            # 关掉后再给 8 秒确认注册表（NSIS 会先删键、再慢慢清文件）
            for _ in range(8):
                if not _srv()._arp_key_exists(key_path):
                    break
                time.sleep(1.0)
            left = _srv()._arp_key_exists(key_path)
            mode = "completed" if not left else "cancelled"
            break
        # 次级：注册表键消失但进程还在（正在清理文件）→ 最多再等 120 秒
        if gone:
            if seen_gone_at is None:
                seen_gone_at = time.time()
            elif time.time() - seen_gone_at > 120:
                left = False
                mode = "completed"
                break
        if on_wait is not None:
            try:
                on_wait(int(time.time() - t0), alive)
            except Exception:
                pass
        time.sleep(1.2)
    else:
        # 一直没关掉：可能弹了 UAC / 界面被最小化 / 装了个常驻更新器
        left = _srv()._arp_key_exists(key_path)
        mode = "completed" if not left else "timeout"
    if mode == "completed":
        msg = ""
    elif mode == "cancelled":
        msg = ("卸载程序已关闭，但程序仍在「已安装」列表中 —— "
               "看起来是取消了卸载（没有真正卸载）。")
    else:
        msg = ("卸载程序还没关闭（已等待 %d 秒）。可能是弹了 UAC 授权框、"
               "卸载窗口被最小化，或该卸载程序会常驻后台。" % int(time.time() - t0))
    # 留一行可查的流水：用户反馈「卸载完什么都没发生」时，这一行能直接看出走的是
    # 哪个分支（completed / cancelled / timeout）、等了多久、ARP 键还在不在。
    try:
        with open(os.path.join(DATA_ROOT, "uninstall.log"), "a",
                  encoding="utf-8") as _fh:
            _fh.write("%s  mode=%-9s left=%-5s secs=%-5d cmd=%s" % (
                time.strftime("%Y-%m-%d %H:%M:%S"), mode, left,
                int(time.time() - t0), line[:120]) + chr(10))
    except OSError:
        pass
    return {"ok": not left, "exe": exe, "left": left, "mode": mode,
            "secs": int(time.time() - t0), "msg": msg}


_SKIP_ENTRIES = {"microsoft", "windows", "windowsapps", "common files", "internet explorer",
                 "windows nt", "windows defender", "windows mail", "windows media player",
                 "windows portable devices", "windows security", "temp", "temporary",
                 "packages", "crashdumps", "d3dscache", "connecteddevicesplatform",
                 "nvidia", "nvidia corporation", "intel", "amd", "realtek", "google",
                 "mozilla", "apple", "adobe", "public", "default", "all users",
                 "system volume information", "$recycle.bin", "classes", "policies",
                 "clients", "wow6432node", "microsoft corporation"}


# 注册表残留的可删范围：按 tag 精确校验，绝不按「路径层数」一刀切 ——
# 旧实现只放行 SOFTWARE\<一层>，导致「产品键」(两层)、「卸载项」(4 层)、
# 「启动项」(带值名)、「服务」全被拒绝：扫得到、删不掉，用户点删除只会看到
# 「拒绝（超出安全范围）」。现在逐类给出各自的精确模式。
_REG_DEL_RULES = (
    # (tag, 路径正则, 是否删值)
    ("厂商键", r"^SOFTWARE(?:\\WOW6432Node)?\\[^\\]+$", False),
    ("产品键", r"^SOFTWARE(?:\\WOW6432Node)?\\[^\\]+\\[^\\]+$", False),
    # 软件配置键：和「厂商键」同形态（Software 下一级），单列出来是为了
    # 万一以后收窄规则时，新扫出来的这一类不会被漏掉。
    ("软件配置键", r"^SOFTWARE(?:\\WOW6432Node)?\\[^\\]+$", False),
    ("卸载项", r"^SOFTWARE\\(?:WOW6432Node\\)?Microsoft\\Windows\\"
              r"CurrentVersion\\Uninstall\\[^\\]+$", False),
    ("启动项", r"^SOFTWARE\\(?:WOW6432Node\\)?Microsoft\\Windows\\"
              r"CurrentVersion\\Run(?:Once)?$", True),
    ("服务", r"^SYSTEM\\CurrentControlSet\\Services\\[^\\]+$", False),
    ("日志源", r"^SYSTEM\\CurrentControlSet\\Services\\EventLog\\Application\\[^\\]+$",
     False),
)


# 卸载登记的四处位置（与「程序和功能」看到的是同一批）
_UNINST_ROOTS = (
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
)


# 永不判成残留的目录名（前缀匹配）。依据：系统组件、共享运行时、常见厂商目录 ——
# 这些目录「没有对应卸载登记」是**正常的**，报了全是误报。
_LEFTOVER_KEEP = (
    "microsoft", "windows", "windowsapps", "modifiablewindowsapps", "common files",
    "internet explorer", "windows defender", "windows mail", "windows media",
    "python", "nodejs", "npm", "git", "java", "jre", "jdk", "dotnet", "nvidia",
    "amd", "intel", "realtek", "qualcomm", "windows kits", "package cache",
    "temp", "tmp", "cache", "crashdumps", "packages", "desktop", "documents",
    "downloads", "microsoft edge", "microsoft office", "onedrive",
    # 实测在这台机器上被误报的系统目录（都是微软自己的，没有卸载登记）
    "softwaredistribution",   # Windows Update 下载/安装缓存
    "ssh", "openssh",          # OpenSSH 服务端配置
    "oem",                     # 厂商预装标记
    "packercrashcanary", "telleport", "diagtrack",  # 系统崩溃/遥测
    "virtualstore",            # UAC 虚拟化目录
    "squirreltemp", "ldtmp", "dbg",  # Electron/Squirrel 升级临时、调试临时
)


def leftover_scan(cap_dirs=600, min_conf="mid", include_empty=False):
    """卸载残留扫描（**只报告，不删除**）：找出「目录还在、但没有任何已安装程序对应」的孤儿。
    """
    names = _srv()._installed_index()
    if not names:
        return {"items": [], "roots": [], "skipped": [],
                "error": "读不到「已安装程序」列表，无法判断哪些目录是孤儿"}

    # 两类位置分开：`install` = 程序安装目录（人走了目录还在 = 真残留，风险低）；
    # `data` = 应用数据目录（**可能是你的配置/存档**，只在高置信时提示）。
    roots = []
    for label, env in (("Program Files", "ProgramFiles"),
                       ("Program Files (x86)", "ProgramFiles(x86)")):
        p = os.environ.get(env)
        if p and os.path.isdir(p):
            roots.append((label, p, "install"))
    _up = os.environ.get("USERPROFILE")
    if _up:
        p = os.path.join(_up, r"AppData\Local\Programs")
        if os.path.isdir(p):
            roots.append((r"AppData\Local\Programs", p, "install"))
    for label, env in (("ProgramData", "ProgramData"),
                       ("AppData\\Local", "LOCALAPPDATA"),
                       ("AppData\\Roaming", "APPDATA")):
        p = os.environ.get(env)
        if p and os.path.isdir(p):
            roots.append((label, p, "data"))
    if _up:
        p = os.path.join(_up, r"AppData\LocalLow")
        if os.path.isdir(p):
            roots.append((r"AppData\LocalLow", p, "data"))

    items, skipped = [], []
    seen = set()
    for label, root, kind in roots:
        try:
            entries = [e for e in os.scandir(root) if e.is_dir(follow_symlinks=False)]
        except OSError as e:
            skipped.append("%s（%s）" % (label, str(e)[:40]))
            continue
        for e in entries:
            if len(items) >= cap_dirs:
                break
            nm_l = e.name.lower()
            if any(nm_l.startswith(k) for k in _LEFTOVER_KEEP):
                continue
            if _srv()._has_owner(e.name, names):
                continue
            key = os.path.abspath(e.path).lower()
            if key in seen:
                continue
            seen.add(key)
            conf, nfiles, size = _srv()._leftover_confidence(e.path)
            # 同样的两个「还在用」判据（与 `_orphan_dir_evidence` 保持一致）：
            # 有进程在跑 / 目录里有主程序 exe → 不是残留。
            _in_use = _srv()._dir_in_use(e.path)
            _has_exe = bool(_srv()._dir_has_program_exe(e.path))
            if _in_use or _has_exe:
                continue
            items.append({"path": e.path, "root": label, "name": e.name,
                          "kind": kind, "bytes": size, "files": nfiles,
                          "confidence": conf})
    order = {"high": 0, "mid": 1, "low": 2}
    items.sort(key=lambda x: (order.get(x["confidence"], 3), -x["bytes"]))
    if min_conf in order:
        items = [x for x in items if order.get(x["confidence"], 3) <= order[min_conf]]
    # 默认隐藏纯空壳（0 字节）：删了不省空间，报出来只淹没真正占地方的。
    # ⚠️ 但 `install`（程序安装目录）例外 —— Program Files 下的孤儿目录即使
    #    是空的也值得报：那是「软件装过、卸了没清干净」的直接证据。
    if not include_empty:
        items = [x for x in items
                 if x["kind"] == "install" or x["bytes"] > 0 or x["files"] > 0]
    total = sum(x["bytes"] for x in items)
    return {"items": items, "roots": [r[0] for r in roots], "skipped": skipped,
            "total_bytes": total,
            "high": sum(1 for x in items if x["confidence"] == "high"),
            "mid": sum(1 for x in items if x["confidence"] == "mid"),
            "low": sum(1 for x in items if x["confidence"] == "low"),
            "install": sum(1 for x in items if x["kind"] == "install"),
            "data": sum(1 for x in items if x["kind"] == "data"),
            "error": ""}


def residual_scan(name, publisher="", location="", uninstall_cmd="",
                  key_path="", base=None, cap=80):
    """卸载后的残留扫描：只定位、不删除。返回 {"files", "reg", "tokens"}。
    """
    dir_dirs = _srv().install_dir_candidates(key_path, location, uninstall_cmd)
    extra = [os.path.basename(d.rstrip("\\/")) for d in dir_dirs if d]
    full, words = _res_tokens(name, publisher, extra)

    files, seen = [], set()

    def add(path, tag, weak=False):
        key = os.path.abspath(path).lower()
        if key in seen:
            return
        seen.add(key)
        try:
            sz = dir_size(path, cap=8000)[0] if os.path.isdir(path) else os.path.getsize(path)
        except OSError:
            sz = 0
        _is_dir = os.path.isdir(path)
        # ⚠️ 目录本身很大（>500 MB）→ 降级为「低置信」，界面上默认不勾选。
        # 两个原因：
        #   ① 移进回收站要实打实搬几百 MB~GB，几十秒没有进度反馈，看着像卡死；
        #   ② 这么大的目录一旦是软件本体（而不是残留），一键删掉代价太大。
        # 用户仍可手动勾上，但要自己确认过。
        if _is_dir and sz > 500 * 1024 * 1024:
            weak = True
            tag = tag + "（大目录 %.1f GB，需确认）" % (sz / 1024.0 / 1024 / 1024)
        files.append({"path": path, "kind": "dir" if _is_dir else "file",
                      "bytes": sz, "tag": tag, "weak": weak})

    # 0) 卸载前快照 —— 两层，语义上最确定的残留放最前
    if base:
        # ① 名字匹配到的候选里，仍存在的
        for p in base.get("files") or []:
            if os.path.exists(p):
                add(p, "卸载前已有")
        # ② 安装目录精确 diff：卸载**确实删掉了一部分**、但还剩这些 → 硬证据
        _old_fs = base.get("fs") or {}
        _fs_dirs = base.get("fs_dirs") or []
        if _old_fs and _fs_dirs:
            try:
                _new_fs, _nd = _srv()._im_snapshot(_fs_dirs)
            except Exception:
                _new_fs = {}
            _gone_n = sum(1 for k in _old_fs if k not in _new_fs)
            _kept = [(k, v[1]) for k, v in _new_fs.items() if k in _old_fs]
            # 只在「删了一部分、又剩一部分」时才逐条列 ——
            #   · 一个都没删（_gone_n==0）→ 卸载没生效，目录级提示就够（见下）；
            #   · 全删干净（_kept 空）→ 没有残留，别报噪音。
            if _gone_n and _kept:
                def _sz(_p):
                    try:
                        return os.path.getsize(_p)
                    except OSError:
                        return 0
                _kept.sort(key=lambda kv: -_sz(kv[1]))
                for _k, _p in _kept[:40]:
                    add(_p, "该删没删")
    
    # 1) 安装目录 / 卸载程序目录仍在 → 最典型的残留
    # ⚠️ 但必须先确认「这个程序真的已经不在了」。
    # 踩过：希沃白板 5 还好好装在系统里（ARP 键存在、能正常用），
    # 「扫描残留」却把整个 C:\Program Files (x86)\Seewo 列为待删（1.4 GB）——
    # 用户一点「删除所选」就把正在用的软件删了。
    _still_installed = bool(key_path) and _srv()._arp_key_exists(key_path)
    for d in dir_dirs:
        if _still_installed:
            # 降级为「低置信」：界面上默认**不勾选**，置信列显示「低·需确认」
            add(d, "安装目录（该程序仍显示为已安装）", weak=True)
        else:
            add(d, "安装目录")

    # 2) 常见位置扫描
    roots = []
    for kk in ("ProgramFiles", "ProgramFiles(x86)", "ProgramData",
               "LOCALAPPDATA", "APPDATA"):
        p = os.environ.get(kk)
        if p and os.path.isdir(p):
            roots.append((p, "程序目录" if kk.startswith("ProgramFiles") else "用户数据"))
    local = os.environ.get("LOCALAPPDATA") or ""
    if local and os.path.isdir(os.path.join(local, "Programs")):
        roots.append((os.path.join(local, "Programs"), "用户程序目录"))
    for drive in ("C", "D", "E", "F"):
        r = drive + ":\\"
        if os.path.isdir(r):
            roots.append((r, "磁盘根目录"))

    # 快捷方式 / 使用痕迹 / 崩溃报告
    up = os.environ.get("USERPROFILE") or ""
    dat = os.environ.get("ProgramData") or ""
    shallow = [
        (os.path.join(up, "Desktop"), "桌面快捷方式", 1),
        (os.path.join(os.environ.get("PUBLIC") or r"C:\Users\Public", "Desktop"),
         "桌面快捷方式", 1),
        (os.path.join(up, r"AppData\Roaming\Microsoft\Windows\Start Menu\Programs"),
         "开始菜单", 1),
        # 启动文件夹（开机自启的快捷方式，卸载后常残留）
        (os.path.join(up, r"AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup"),
         "启动文件夹", 1),
        (os.path.join(dat, r"Microsoft\Windows\Start Menu\Programs\Startup"),
         "启动文件夹", 1),
        (os.path.join(up, r"AppData\Roaming\Microsoft\Windows\Recent"), "使用痕迹", 1),
        (os.path.join(up, r"AppData\LocalLow"), "用户数据", 2),
        (os.path.join(dat, r"Microsoft\Windows\WER"), "崩溃报告", 2),
        (os.path.join(local, r"Microsoft\Windows\WER"), "崩溃报告", 2),
    ]

    for bdir, tag in roots:
        depth = 1 if tag == "磁盘根目录" else 2
        for path, _lv in _srv()._walk2(bdir, depth):
            if len(files) >= cap:
                break
            sc = _res_score(os.path.basename(path), full, words)
            if sc:
                add(path, tag, weak=(sc == 1))
        if len(files) >= cap:
            break
    for bdir, tag, depth in shallow:
        if len(files) >= cap or not bdir or not os.path.isdir(bdir):
            continue
        for path, _lv in _srv()._walk2(bdir, depth):
            nm = os.path.splitext(os.path.basename(path))[0]   # 快捷方式去 .lnk
            sc = _res_score(nm, full, words)
            if sc:
                add(path, tag, weak=(sc == 1))

    # 工具类程序把配置与登录态放这里，卸载后常整目录留下。
    if up and os.path.isdir(up):
        try:
            for nm in os.listdir(up):
                if len(files) >= cap:
                    break
                if not nm.startswith(".") or len(nm) < 3:
                    continue
                sc = _res_score(nm, full, words)
                if sc:
                    add(os.path.join(up, nm), "用户配置", weak=(sc == 1))
        except OSError:
            pass

    # 3) 注册表 + MSI 目录索引 + 登录凭据 + 计划任务
    regs = []
    if winreg is not None and (full or words):
        regs += _srv()._scan_reg_products(full, words, cap)
        regs += _srv()._scan_reg_arp(full, words, cap)
        for p in _srv()._scan_msi_folders(full, words, cap):     # 目录 → 并入文件项
            add(p, "MSI 目录")
        regs += _srv()._scan_reg_startup(full, words, cap)
        regs += _srv()._scan_reg_services(full, words, cap)
        regs += _srv()._scan_reg_eventlog(full, words, cap)
        # 软件配置键（HKCU\Software / HKLM\SOFTWARE 一级子键）——
        # 原来的扫描不进 Software 子树，导致「文件删干净、配置键全留着」。
        regs += _srv()._scan_reg_software(full, words, cap, publisher)
        regs += _srv()._scan_credentials(full, words, cap)       # 登录数据
        regs += _srv()._scan_tasks(full, words, cap)
        if base:
            for rg in base.get("reg") or []:
                if _srv()._item_exists(rg):
                    item = {k: rg.get(k) for k in
                            ("hive", "path", "value", "kind", "ctype")
                            if rg.get(k) is not None}
                    item["tag"] = "卸载前已有"
                    regs.append(item)
    uniq, seen_reg = [], set()
    for rg in [r for r in regs if r.get("tag") == "卸载前已有"] + regs:
        k = (rg.get("hive"), rg.get("path"))
        if k in seen_reg:
            continue
        seen_reg.add(k)
        uniq.append(rg)
    return {"files": files, "reg": uniq[:cap], "tokens": sorted(full | words)}


def residual_clean(files, regs, backup=True):
    """删除所选残留。文件**优先移入回收站**（可还原），注册表整键删除前先
    """
    msgs = []
    ok = True
    allowed_roots = [os.path.abspath(os.environ.get(k, "")).lower() for k in
                     ("ProgramFiles", "ProgramFiles(x86)", "ProgramData",
                      "LOCALAPPDATA", "APPDATA")]
    # 新增扫描位置对应的可删范围：LocalLow、用户/公共桌面、开始菜单快捷方式
    up = os.environ.get("USERPROFILE") or ""
    for extra in (os.path.join(up, "AppData", "LocalLow"),
                  os.path.join(up, "Desktop"),
                  os.path.join(os.environ.get("PUBLIC") or r"C:\Users\Public", "Desktop")):
        if extra and os.path.isdir(extra):
            allowed_roots.append(os.path.abspath(extra).lower())
    allowed_roots = [r for r in allowed_roots if r]
    # 磁盘根：扫描覆盖了 C/D/E/F 根下的直接子项（如 D:\SomeApp），删除范围
    # 必须与之对齐 —— 否则又是「扫得到、删不掉」。只放行**直接子项**，
    # 盘根本身永远不可删。
    # 注意统一小写：pl 已 lowercase，盘符若留大写会永远匹配不上
    drive_roots = [(d + ":\\").lower() for d in ("C", "D", "E", "F", "G")
                   if os.path.isdir(d + ":\\")]
    # 危险动作的最后一跳不依赖上游过滤：先过 _is_protected_dir（任意层级的
    # 系统 / 容器目录硬闸），再看是否落在允许的根目录内，最后**优先送回收站**
    # （可还原）—— 删除一律先留退路。
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backups = []
    # 删除前先探一次占用：被占用的直接跳过并说清原因，
    # 比让 os.remove 抛 WinError 32 报一句「拒绝访问」有用得多。
    _inuse = _srv()._files_in_use([(it.get("path") or "").strip() for it in (files or [])])
    for it in files or []:
        p = (it.get("path") or "").strip()
        if _is_protected_dir(p):
            msgs.append("拒绝（系统/容器目录，不允许删除）：%s" % p)
            ok = False
            continue
        pl = os.path.abspath(p).lower()
        okp = any(pl.startswith(r + os.sep) for r in allowed_roots)
        if not okp:
            par = os.path.dirname(pl)
            okp = (pl.rstrip("\\") != par.rstrip("\\") and
                   any(par.rstrip("\\") == r.rstrip("\\") for r in drive_roots))
        if not okp:
            msgs.append("拒绝（不在允许的目录内）：%s" % p)
            ok = False
            continue
        if not os.path.exists(p):
            msgs.append("跳过（已不存在）：%s" % p)
            continue
        if p in _inuse:
            ok = False
            msgs.append("跳过（正被程序占用，关掉相关程序后再试）：%s" % p)
            continue
        if not backup:
            # 用户明确关掉了「删除前备份」→ 永久删（不进回收站）。默认永远是可还原的。
            _hd_ok, _hd_err = _srv()._hard_delete(p)
            if _hd_ok:
                msgs.append("已永久删除：%s" % p)
            else:
                ok = False
                msgs.append("删除失败（%s）：%s" % (_hd_err, p))
            continue
        try:
            _big = (os.path.isdir(p)
                    and dir_size(p, cap=2000)[0] > 200 * 1024 * 1024)
        except Exception:                                    # noqa: BLE001
            _big = False
        if _big:
            msgs.append("正在移入回收站（目录较大，可能要几十秒，请勿关闭窗口）：%s" % p)
        recycled, note = _srv()._recycle_one(p)
        if recycled == "recycled":
            msgs.append("已移入回收站（可还原）：%s" % p)
            continue
        if recycled == "gone":               # 已不在原处，别再删一次
            msgs.append("已删除（%s）：%s" % (note, p))
            continue
        try:
            if os.path.isdir(p):
                shutil.rmtree(p)
            else:
                os.remove(p)
            msgs.append("已删除%s：%s"
                        % ("（%s）" % note if note else "", p))
        except Exception as e:
            ok = False
            msgs.append("失败：%s（%s）" % (p, str(e)[:80]))
    for it in regs or []:
        kind = it.get("kind") or "reg"
        if kind == "cred":
            target = (it.get("path") or "").strip()
            if it.get("hive") != "CRED" or not target:
                msgs.append("拒绝（凭据项无效）：%s" % target)
                ok = False
                continue
            try:
                rc = ctypes.windll.advapi32.CredDeleteW(
                    ctypes.c_wchar_p(target), int(it.get("ctype") or 1), 0)
                if rc:
                    msgs.append("已删除登录凭据：%s" % target)
                else:
                    ok = False
                    msgs.append("删除凭据失败（可能被系统保护）：%s" % target)
            except Exception as e:
                ok = False
                msgs.append("失败：%s（%s）" % (target, str(e)[:60]))
            continue
        if kind == "task":
            name = (it.get("path") or "").strip()
            if it.get("hive") != "TASK" or not name or \
                    name.lower().startswith("microsoft\\"):
                msgs.append("拒绝（系统任务不可删）：%s" % name)
                ok = False
                continue
            # ⚠️ 原来走 `schtasks /delete`—— 同样被安全策略拦（rc 恒 2），
            # 会报「删除任务失败」但其实一次都没试。改走
            # `Unregister-ScheduledTask`，**删完再回读确认它真的没了**。
            _tp, _tn = _task_split(name)
            st, why = _rp_run(
                "$ErrorActionPreference='Stop';"
                "try {"
                "  Unregister-ScheduledTask -TaskName '%s' -TaskPath '%s' "
                "    -Confirm:$false -ErrorAction Stop; '%s'"
                "} catch { '%s' + $_.Exception.Message }"
                % (_tn.replace("'", "''"), _tp.replace("'", "''"),
                   _SRP_OK, _SRP_ERR))
            if st == "ok" and not _srv()._task_exists(name):
                msgs.append("已删除计划任务：%s" % name)
            else:
                ok = False
                msgs.append("删除任务失败：%s（%s）"
                            % (name, why or "回读发现任务仍在"))
            continue
        hive = it.get("hive")
        path = (it.get("path") or "").strip()
        value = (it.get("value") or "").strip()
        allowed, is_value = _srv()._reg_del_ok(it)
        if not allowed:
            msgs.append("拒绝（超出安全范围）：%s\\%s" % (hive, path))
            ok = False
            continue
        root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
        try:
            if is_value:
                # 启动项：键是系统的，只能删自己那个值
                with winreg.OpenKey(root, path, 0,
                                    winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as k:
                    winreg.DeleteValue(k, value)
                msgs.append("已删除启动项：HK%s\\%s → %s"
                            % ("LM" if hive == "HKLM" else "CU", path, value))
            else:
                if backup:
                    bk = _reg_backup(hive, path, stamp)
                    if not bk:
                        # 备份失败就不删 —— 删除动作一律先留退路
                        ok = False
                        msgs.append("跳过（备份失败，未删除）：%s\\%s" % (hive, path))
                        continue
                    backups.append(bk)
                _delete_tree(root, path)
                msgs.append("已删除注册表：HK%s\\%s"
                            % ("LM" if hive == "HKLM" else "CU", path))
        except Exception as e:
            ok = False
            msgs.append("失败：%s\\%s（%s）" % (hive, path, str(e)[:80]))
    if backups:
        msgs.append("注册表已备份 %d 个 .reg 文件 → %s（双击可还原）"
                    % (len(backups), BK_REGISTRY))
    return {"ok": ok, "msg": msgs, "backups": backups,
            "backup_dir": BK_REGISTRY if backups else ""}


_PROC_DIR_CACHE = {"ts": 0.0, "v": set()}


# 安装类根目录：卸载后留下的「空目录」几乎都在这几个下面
_LEFTOVER_ROOTS = ("ProgramFiles", "ProgramFiles(x86)", "ProgramData", "LOCALAPPDATA")


# 空残留扫描额外要跳过的目录名 —— 这些是 **Windows / 安装框架自己建的**，
# 空着也不代表有程序被卸载了，报出来只会伤可信度（本机实测这类占了十几条）：
#   templates            C:\ProgramData\Templates（系统模板）
#   virtualstore         文件系统虚拟化重定向目录（系统）
#   placeholdertilelogofolder  开始菜单磁贴占位图缓存（系统，本机十几条）
#   package cache        ⚠️ **MSI 的安装包缓存，删了会导致程序无法修复/卸载**
#   installer            C:\Windows\Installer 同类（本工具本来就刻意不收）
#   temporary internet files  都是 OS 自己建的
_LEFTOVER_EXTRA_SKIP = {
    "templates", "virtualstore", "placeholdertilelogofolder", "package cache",
    "installer", "dbg", "deployment", "elevateddiagnostics", "history",
    "application data", "temporary internet files", "publisher", "clrgen",
    "assembly", "whesvc", "pnputil", "logs", "log", "record", "crashlogs",
}


# ---- 残留忽略列表（B7）：用户点「忽略所选」标记为「没问题」，扫描不再列出 ----
_IGNORE_FILE = os.path.join(DATA, "ignore.json")


def ignore_load():
    """已忽略的残留项（[{kind, key}]）。损坏 / 缺失返回 []。"""
    try:
        with open(_IGNORE_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, list):
            return [x for x in d if isinstance(x, dict) and x.get("kind") and x.get("key")]
    except (OSError, ValueError):
        pass
    return []


def _ignore_save(items):
    try:
        with open(_IGNORE_FILE, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        return True
    except OSError:
        return False


def ignore_add(kind, key):
    k = str(key or "").strip()
    if not k:
        return False
    items = ignore_load()
    if any(i.get("kind") == kind and i.get("key") == k for i in items):
        return True
    items.append({"kind": str(kind or ""), "key": k})
    return _ignore_save(items)


def ignore_remove(kind, key):
    items = [i for i in ignore_load()
             if not (i.get("kind") == kind and i.get("key") == key)]
    return _ignore_save(items)


def ignore_add_item(d):
    """按扫描项 dict 加入忽略（与 orphan_scan 的 _ignore_key 同口径）。"""
    p = str(d.get("path") or d.get("key") or "")
    if not p and d.get("hive"):
        p = "%s\\%s" % (d.get("hive"), d.get("path") or "")
    return ignore_add(d.get("kind") or "", p)


def _ignore_key(d):
    """扫描项 → 忽略键（kind:path）。"""
    p = str(d.get("path") or d.get("key") or "")
    if not p and d.get("hive"):
        p = "%s\\%s" % (d.get("hive"), d.get("path") or "")
    return "%s:%s" % (d.get("kind") or "", p)


def orphan_scan(cap=120, should_stop=None):
    """全机卸载残留扫描（不需要选中程序）。
    """
    claimed, toks, inst = _srv().orphan_index()
    files, regs = [], []
    # 每一步之间给一次「暂停」的机会（每步内部都很快，没必要再往里钻）
    if should_stop is not None and should_stop():
        return {"files": files, "reg": regs, "tokens": [], "stopped": True}
    regs += _srv()._orphan_entries(inst, cap)
    regs += _srv()._orphan_startup(cap)
    regs += _srv()._orphan_services(cap)
    files += _srv()._broken_shortcuts(cap)
    if should_stop is not None and should_stop():
        return {"files": files, "reg": regs, "tokens": [], "stopped": True}
    files += _srv()._orphan_dirs(claimed, toks, cap, inst=inst)
    # 空目录残留：没有失效 ARP 记录可依（程序被完全卸载时记录也没了），
    # 只能靠「安装根下的空壳目录」判定。放在证据链之后、统一标 weak。
    files += _srv()._leftover_empty_dirs(claimed, cap=min(cap, 60), toks=toks)
    for f in files:                   # 统一数据契约：每项都显式带 weak
        f.setdefault("weak", False)

    # 统一补「所属软件」：残留窗要把每条标清是哪个程序留下的东西。
    # 全机扫描一次会混着几十个程序的残留，不标明根本分不清是哪个（用户明确要求）。
    # 优先级：显式字段 → 孤儿卸载项的 ARP 显示名 → 路径尾段兜底。
    def _guess_app(d):
        for k in ("app", "name", "program", "owner", "product"):
            if d.get(k):
                return str(d[k])
        if d.get("tag") == "孤儿卸载项" and d.get("value"):
            return str(d["value"])
        p = str(d.get("path") or "")
        parts = [x for x in re.split(r"[\\/]", p) if x]
        if len(parts) >= 2:
            return parts[-1] if parts[-1].lower().endswith((".exe", ".dll")) else parts[-1]
        return parts[-1] if parts else ""

    for _d in files + regs:
        _d.setdefault("app", _guess_app(_d))

    # 忽略列表过滤（B7）：用户标记过「没问题」的项不再列出
    _ig = {"%s:%s" % (i.get("kind"), i.get("key")) for i in ignore_load()}
    if _ig:
        files = [x for x in files if _ignore_key(x) not in _ig]
        regs = [x for x in regs if _ignore_key(x) not in _ig]
    return {"files": files[:cap], "reg": regs[:cap], "tokens": []}


_PROC_PREV = {}          # pid -> (kernel_100ns, user_100ns, monotonic)


# nvidia-smi 明细 1 秒缓存：概览页每秒刷新时复用，避免重复起进程
_NV_CACHE = {"t": 0.0, "v": None}


# TTL 略大于后台采样间隔（1s），避免刷新任务正好撞上缓存过期的瞬间而自己又读一次
_NV_TTL = 4.0


# 只取 3D 引擎实例（任务管理器的 GPU 占用口径），避免几百个实例拖慢采样
_GPU_ENGINE_TYPES = ("engtype_3D",)


_gpu_conn = {"t": 0.0, "q": None, "luids": [], "lt": 0.0, "last": None}


_GPU_CONN_TTL = 120.0


_gpu_conn_lock = threading.Lock()


# 按进程聚合的 GPU 占用（每次 GPU Engine 采样时同步更新，供进程列表使用）
_GPU_BY_PID = {}


_FAST_SCRIPT = (
    "$t=$null;"
    "try{$z=Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature"
    " -ErrorAction SilentlyContinue|Sort-Object CurrentTemperature -Descending"
    "|Select-Object -First 1;"
    "if($z){$t=[math]::Round($z.CurrentTemperature/10.0-273.15,1)}}catch{};"
    "if($null -eq $t){try{$z2=Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation"
    " -ErrorAction SilentlyContinue|Sort-Object Temperature -Descending|Select-Object -First 1;"
    "if($z2){$t=[math]::Round([double]$z2.Temperature-273.15,1)}}catch{}};"
    "if($null -eq $t){$t='NA'};"
    "'CPUTEMP='+$t;"
)


# 原实现每次读温度都要起一个 PowerShell（0.5~1.4s），后台每秒采样也吃 CPU；
# PDH 是 Windows 自带计数器 API，一次读取亚毫秒级，才能真正做到 1s 级刷新。
_tz_conn = {"q": None, "t": 0.0, "hi": False}


_TZ_TTL = 300.0


_tz_lock = threading.Lock()


_HI_TZ = r"\Thermal Zone Information(*)\High Precision Temperature"


_RAW_TZ = r"\Thermal Zone Information(*)\Temperature"


_CPU_TEMP_CACHE = {"t": 0.0, "v": None}


# PDH 直读 ~1ms，可跟 1s 刷新同频（旧实现受限于 PowerShell 往返，只能 1.8s）
_CPU_TEMP_TTL = 1.0


_CPU_TEMP_HIST = []          # 中位数滤波窗口


_CPU_TEMP_EMA = {"v": None}


# 温度后台采样：CPU 温度要走一次 PowerShell（约 0.5s），若放在刷新任务里会让
# 每秒的刷新耗时超过 1 秒而排队。这里用常驻后台线程每秒预热缓存，
# UI 读取时直接命中 → 温度照样 1 秒刷新，但刷新任务本身几乎零耗时。
_sampler = {"thread": None, "last_read": 0.0}


