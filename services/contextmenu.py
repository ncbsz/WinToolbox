# -*- coding: utf-8 -*-
"""右键菜单 / 发送到 / 打开方式 / 快捷方式修复。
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
    BK_CONTEXT,
    DATA,
    _HIVE_KEYS,
    _reg_backup,
    _reg_key_exists,
    _reg_values,
    _subkeys,
    is_admin,
    ps,
    reg_delete,
    reg_read,
    reg_write,
    run,
    _delete_tree,
    _reg_backup_both,
)



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


# 批次B（续）：右键菜单管理 / 快捷方式修复
CM_SCOPES = (("文件", r"*\shellex\ContextMenuHandlers"),
             ("文件夹", r"Directory\shellex\ContextMenuHandlers"),
             ("文件夹背景", r"Directory\Background\shellex\ContextMenuHandlers"),
             ("驱动器", r"Drive\shellex\ContextMenuHandlers"))


CM_STORE = r"Software\WinToolbox\DisabledContextMenu"


CM_RECORD = os.path.join(BK_CONTEXT, "context_menu.json")


_WINROOT = os.environ.get("SystemRoot", r"C:\Windows").lower()


def context_menu_disable(items):
    """禁用右键菜单项：先把整棵子树**搬到 HKCU 备份区**，再删原键（可还原）。"""
    recs = _srv()._cm_records()
    done = []
    for it in items or []:
        scope, name, path = it.get("scope"), it.get("name"), it.get("path") or ""
        sub = path.lstrip("\\")
        if not scope or not sub or not _srv()._key_exists("HKCR", sub):
            done.append({"path": path, "ok": False, "note": "键已不存在"})
            continue
        try:
            _srv()._copy_key(_HIVE_KEYS["HKCR"], sub, _HIVE_KEYS["HKCU"],
                      CM_STORE + "\\" + scope + "\\" + name)
            _delete_tree(_HIVE_KEYS["HKCR"], sub)
            if _srv()._key_exists("HKCR", sub):
                done.append({"path": path, "ok": False, "note": "删除后复核仍存在"})
                continue
        except OSError as e:
            done.append({"path": path, "ok": False, "note": "失败：%s" % str(e)[:50]})
            continue
        recs.append({"scope": scope, "name": name, "path": sub,
                     "display": it.get("display") or name,
                     "time": time.strftime("%Y-%m-%d %H:%M:%S")})
        done.append({"path": path, "ok": True, "note": "已禁用（可在本页还原）"})
    try:
        os.makedirs(BK_CONTEXT, exist_ok=True)
        with open(CM_RECORD, "w", encoding="utf-8") as f:
            json.dump(recs, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
    return done


def context_menu_enable(names):
    """还原被禁用的右键菜单项。"""
    out = []
    recs = _srv()._cm_records()
    for key in names or []:
        scope, _, nm = str(key).partition("|")
        scope = scope or key
        src = CM_STORE + "\\%s\\%s" % (scope, nm)
        dst_sub = None
        for r in recs:
            if r.get("scope") == scope and r.get("name") == nm:
                dst_sub = r.get("path")
                break
        if not dst_sub or not _srv()._key_exists("HKCU", src):
            out.append({"key": key, "ok": False, "note": "备份区里找不到该项"})
            continue
        try:
            _srv()._copy_key(_HIVE_KEYS["HKCU"], src, _HIVE_KEYS["HKCR"], dst_sub)
            _delete_tree(_HIVE_KEYS["HKCU"], src)
        except OSError as e:
            out.append({"key": key, "ok": False, "note": "失败：%s" % str(e)[:50]})
            continue
        out.append({"key": key, "ok": True, "note": "已还原"})
    recs = [r for r in recs if "%s|%s" % (r.get("scope"), r.get("name"))
            not in set(names or [])]
    try:
        with open(CM_RECORD, "w", encoding="utf-8") as f:
            json.dump(recs, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
    return out


# =====================================================================
# 右键菜单（shell 动词 / SendTo / 打开方式）—— 复用 .reg 备份与影子区
# =====================================================================
SHELL_SUFFIX = "_WinToolbox.disabled"


SHELL_SCOPES = (
    ("file", "文件", r"*\shell"),
    ("dir", "目录", r"Directory\shell"),
    ("dirbg", "目录背景", r"Directory\Background\shell"),
    ("drive", "驱动器", r"Drive\shell"),
    ("folder", "文件夹", r"Folder\shell"),
    ("desktopbg", "桌面背景", r"DesktopBackground\shell"),
)


SENDTO_DIRS = (
    ("用户", os.path.join(os.environ.get("APPDATA", ""),
                          r"Microsoft\Windows\SendTo")),
    ("公共", os.path.join(os.environ.get("ProgramData", ""),
                          r"Microsoft\Windows\SendTo")),
)


SENDTO_DISABLED = "_WinToolbox.disabled"


OPENWITH_SUB = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts"


def context_shell_toggle(items, disable):
    """shell 动词禁用/启用：键改名 `<verb>` ↔ `<verb>_WinToolbox.disabled`。"""
    if not is_admin():
        return [{"name": "", "ok": False, "note": "需要管理员权限"}]
    results = []
    for it in items or []:
        hive, base, verb = it.get("hive"), it.get("sub"), it.get("name")
        if not hive or not base or not verb:
            results.append({"name": verb or "", "ok": False, "note": "条目信息不完整"})
            continue
        src = base + "\\" + verb
        if disable:
            if verb.endswith(SHELL_SUFFIX):
                results.append({"name": verb, "ok": True, "note": "已是禁用状态"})
                continue
            dst = base + "\\" + verb + SHELL_SUFFIX
        else:
            if not verb.endswith(SHELL_SUFFIX):
                results.append({"name": verb, "ok": True, "note": "已是启用状态"})
                continue
            dst = base + "\\" + verb[: -len(SHELL_SUFFIX)]
        ok = _srv()._reg_rename(hive, src, dst)
        results.append({"name": verb, "ok": ok,
                        "note": ("已禁用" if disable else "已启用")
                        if ok else "操作失败（目标已存在或权限不足）"})
    return results


def context_shell_delete(items):
    """删除 shell 动词：先 `_reg_backup_both` → `_delete_tree`。返回逐项结果。"""
    if not is_admin():
        return [{"name": "", "ok": False, "note": "需要管理员权限", "reg": ""}]
    results = []
    for it in items or []:
        hive, base, verb = it.get("hive"), it.get("sub"), it.get("name")
        if not hive or not base or not verb:
            results.append({"name": verb or "", "ok": False, "note": "条目信息不完整", "reg": ""})
            continue
        full = base + "\\" + verb
        stamp = "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6])
        bk = _reg_backup_both(hive, full, stamp)
        if not bk.get("ok"):
            results.append({"name": verb, "ok": False,
                            "note": bk.get("msg") or "备份失败", "reg": bk.get("reg")})
            continue
        _delete_tree(_HIVE_KEYS.get(hive), full)
        gone = not _srv()._key_exists(hive, full)
        results.append({"name": verb, "ok": gone, "reg": bk.get("reg"),
                        "note": "已删除（有 .reg 备份）" if gone else "删除后复核仍存在"})
    return results


def context_sendto_toggle(items, disable):
    """SendTo .lnk 禁用/启用：搬进/搬出 `_WinToolbox.disabled` 子目录。"""
    if not is_admin():
        return [{"name": "", "ok": False, "note": "需要管理员权限"}]
    results = []
    for it in items or []:
        d, name = it.get("dir"), it.get("name")
        if not d or not name:
            results.append({"name": name or "", "ok": False, "note": "条目信息不完整"})
            continue
        disdir = os.path.join(d, SENDTO_DISABLED)
        src = (os.path.join(disdir, name) if not disable else os.path.join(d, name))
        dst = (os.path.join(d, name) if not disable else os.path.join(disdir, name))
        try:
            if disable:
                os.makedirs(disdir, exist_ok=True)
            if not os.path.isfile(src):
                results.append({"name": name, "ok": False, "note": "文件不存在"})
                continue
            if os.path.exists(dst):
                results.append({"name": name, "ok": False, "note": "目标已存在"})
                continue
            os.replace(src, dst)
            results.append({"name": name, "ok": True,
                            "note": "已禁用" if disable else "已启用"})
        except OSError as e:
            results.append({"name": name, "ok": False, "note": "失败：%s" % e})
    return results


def context_openwith_delete(items):
    """删除「打开方式」条目：先 .reg 备份（按 ext 子树），再删，回读复核。"""
    if not is_admin():
        return [{"name": "", "ok": False, "note": "需要管理员权限", "reg": ""}]
    results = []
    for it in items or []:
        hive, ext, kind, name = (it.get("hive"), it.get("ext"),
                                 it.get("kind"), it.get("name"))
        if not hive or not ext or not name:
            results.append({"name": name or "", "ok": False,
                            "note": "条目信息不完整", "reg": ""})
            continue
        ext_sub = OPENWITH_SUB + "\\" + ext
        stamp = "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6])
        bk = _reg_backup_both(hive, ext_sub, stamp)
        if not bk.get("ok"):
            results.append({"name": name, "ok": False, "reg": bk.get("reg"),
                            "note": bk.get("msg") or "备份失败"})
            continue
        try:
            if kind == "openwith":
                target = ext_sub + "\\OpenWithList\\" + name
                _delete_tree(_HIVE_KEYS.get(hive), target)
                gone = not _srv()._key_exists(hive, target)
            else:
                target = ext_sub + "\\OpenWithProgids"
                gone = reg_delete(hive + "\\" + target, name)
        except OSError as e:
            results.append({"name": name, "ok": False, "reg": bk.get("reg"),
                            "note": "失败：%s" % e})
            continue
        results.append({"name": name, "ok": bool(gone), "reg": bk.get("reg"),
                        "note": "已删除（有 .reg 备份）" if gone else "删除后复核仍存在"})
    return results


def context_menu_all(show_system=False):
    """聚合 shell + shellex + sendto + openwith。"""
    return {"shell": _srv().context_shell_list(show_system=show_system),
            "shellex": _srv().context_menu_list(show_system=show_system),
            "sendto": _srv().context_sendto_list(),
            "openwith": _srv().context_openwith_list()}


def context_menu_backup_all():
    """导出所有右键作用域根 .reg（shell / shellex / 打开方式）。"""
    if not is_admin():
        return {"ok": False, "regs": [], "msg": "需要管理员权限"}
    stamp = time.strftime("%Y%m%d_%H%M%S")
    regs, missing = [], []
    for hive in ("HKCU", "HKLM"):
        for _sk, _sl, raw in SHELL_SCOPES:
            sub = _srv()._shell_scope_sub(raw)
            if _srv()._key_exists(hive, sub):
                p = _reg_backup(hive, sub, stamp)
                if p:
                    regs.append(p)
                else:
                    missing.append(hive + "\\" + sub)
        if _srv()._key_exists(hive, OPENWITH_SUB):
            p = _reg_backup(hive, OPENWITH_SUB, stamp)
            if p:
                regs.append(p)
    for _label, sub in CM_SCOPES:
        if _srv()._key_exists("HKCR", sub):
            p = _reg_backup("HKCR", sub, stamp)
            if p:
                regs.append(p)
    msg = "已导出 %d 个 .reg 备份" % len(regs)
    if missing:
        msg += "；%d 处导出失败" % len(missing)
    return {"ok": bool(regs), "regs": regs, "msg": msg}


def shortcut_rebuild(items):
    """按「同名程序在别处」猜测新目标并重建快捷方式（用 WScript.Shell 写 .lnk）。"""
    fixed, failed = [], []
    inst = {str(x.get("name") or "").lower(): x for x in list_software()}
    for it in items or []:
        lnk, old = it.get("path"), (it.get("target") or "")
        if not lnk or not os.path.isfile(lnk):
            failed.append((lnk, "快捷方式本身不存在"))
            continue
        base = os.path.splitext(os.path.basename(old))[0].lower()
        new = ""
        cand = inst.get(base)
        if cand:
            loc = (cand.get("location") or "").strip()
            if loc and os.path.isdir(loc):
                for dirpath, _dn, fns in os.walk(loc):
                    for fn in fns:
                        if fn.lower() == os.path.basename(old).lower():
                            new = os.path.join(dirpath, fn)
                            break
                    if new:
                        break
        if not new:
            for root in (os.path.join(os.environ.get("ProgramFiles", ""), ""),
                         os.path.join(os.environ.get("ProgramFiles(x86)", ""), ""),
                         os.environ.get("LOCALAPPDATA", "")):
                if not root or not os.path.isdir(root):
                    continue
                for dirpath, _dn, fns in os.walk(root):
                    for fn in fns:
                        if fn.lower() == os.path.basename(old).lower():
                            new = os.path.join(dirpath, fn)
                            break
                    if new:
                        break
                if new:
                    break
        if not new:
            failed.append((lnk, "找不到可替换的新目标（%s）" % os.path.basename(old)))
            continue
        script = ("$sh = New-Object -ComObject WScript.Shell; $l = $sh.CreateShortcut('%s');"
                  "$l.TargetPath = '%s'; $l.Save()"
                  % (lnk.replace("'", "''"), new.replace("'", "''")))
        rc, _o = ps(script, timeout=60)
        if rc == 0 and os.path.isfile(lnk):
            fixed.append({"path": lnk, "old": old, "new": new})
        else:
            failed.append((lnk, "重建失败"))
    return {"ok": not failed, "fixed": fixed, "failed": failed,
            "msg": "已修复 %d 个%s" % (len(fixed),
                                     ("，%d 个失败" % len(failed)) if failed else "")}


# ---------------- 右键菜单自定义添加（R15，仅 HKCU） ----------------
# 在 HKCU\Software\Classes\Directory\shell 下建动词（只影响当前用户，不碰 HKLM）。
# 不改任何系统设置；写入前备份（存在才备份），写后回读；可一键移除。
_CUSTOM_SHELL = r"Software\Classes\Directory\shell"
_CUSTOM_VERBS = (
    ("wtb_terminal", "在此打开终端",
     r'cmd.exe /K cd /d "%1"', "用 cmd 打开当前目录命令行"),
    ("wtb_admin_terminal", "在此打开管理员终端",
     r'powershell.exe -NoExit -Command "Start-Process cmd -Verb RunAs -ArgumentList '
     r'\'/K\',\'cd /d \"%1\"\'"', "以管理员身份打开终端（会弹 UAC）"),
    ("wtb_copy_path", "复制路径",
     r'cmd.exe /c echo %1| clip', "把文件夹路径复制到剪贴板"),
)


def context_custom_list():
    """只读：3 个自定义动词各自是否已安装。"""
    out = []
    for key, name, _cmd, desc in _CUSTOM_VERBS:
        exists = bool(winreg is not None
                      and _reg_key_exists("HKCU", _CUSTOM_SHELL + "\\" + key))
        out.append({"key": key, "name": name, "desc": desc,
                    "installed": exists})
    return out


def context_custom_install(key):
    """安装（或重写）一个自定义动词到 HKCU。存在则先备份；写后回读校验。"""
    if winreg is None:
        return {"ok": False, "note": "当前环境无法访问注册表"}
    verb = next((v for v in _CUSTOM_VERBS if v[0] == key), None)
    if verb is None:
        return {"ok": False, "note": "未知的自定义项：%s" % key}
    _k, name, cmd, _desc = verb
    full = _CUSTOM_SHELL + "\\" + key
    if _reg_key_exists("HKCU", full):
        bk = _reg_backup_both("HKCU", full,
                              "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"),
                                         uuid.uuid4().hex[:6]))
        if not bk.get("ok"):
            return {"ok": False, "note": bk.get("msg") or "备份失败"}
    try:
        reg_write("HKCU\\" + full, "", "REG_SZ", name)
        reg_write("HKCU\\" + full + "\\command", "", "REG_SZ", cmd)
    except OSError as e:
        return {"ok": False, "note": "写入失败：%s" % e}
    _ex, _ty, data = reg_read("HKCU\\" + full + "\\command", "")
    ok = data == cmd
    return {"ok": ok, "note": "已添加（仅当前用户）" if ok else "写入后回读不一致"}


def context_custom_uninstall(key):
    """移除一个自定义动词（仅 HKCU）；删除后回读确认。"""
    if winreg is None:
        return {"ok": False, "note": "当前环境无法访问注册表"}
    full = _CUSTOM_SHELL + "\\" + key
    if not _reg_key_exists("HKCU", full):
        return {"ok": True, "note": "本来就没有"}
    bk = _reg_backup_both("HKCU", full,
                          "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"),
                                     uuid.uuid4().hex[:6]))
    if not bk.get("ok"):
        return {"ok": False, "note": bk.get("msg") or "备份失败"}
    _delete_tree(_HIVE_KEYS["HKCU"], full)
    ok = not _reg_key_exists("HKCU", full)
    return {"ok": ok, "note": "已移除（有 .reg 备份）" if ok else "删除后复核仍存在"}


