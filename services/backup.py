# -*- coding: utf-8 -*-
"""配置档案 / 注册表备份与还原（可逆状态）。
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
    BK_PROFILE,
    BK_REGISTRY,
    _HIVE_KEYS,
    _reg_values,
    _subkeys,
)



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


_SOFT_SNAP = {}


def snapshot_before(key_path, name, publisher="", location="", uninstall_cmd=""):
    """卸载前基线（首次快照的思路）：记录当前与程序相关的
      ① 名字匹配（`residual_scan`）—— 覆盖面广，但路径必须"名字像"才进候选；
      ② **安装目录的精确快照** —— 该程序自己的安装目录里，卸载后**还剩什么**。
    第二层是「该删而没删」的硬证据，比 ① 的名字猜测确定得多。

    """
    r = _srv().residual_scan(name, publisher, location, uninstall_cmd, key_path, cap=80)
    # 安装目录快照（精确层）。卸载后重扫对比 → 「该删没删」的确定残留。
    dirs = []
    try:
        dirs = _srv().install_dir_candidates(key_path, location, uninstall_cmd)
    except Exception:
        dirs = []
    fs = {}
    if dirs:
        try:
            fs, _d = _srv()._im_snapshot(dirs)
        except Exception:
            fs = {}
    _SOFT_SNAP[key_path or name] = {
        "files": [f["path"] for f in r.get("files") or []],
        "reg": r.get("reg") or [],
        "t": time.time(),
        "fs_dirs": dirs,
        "fs": fs,
    }
    return {"files": len(r.get("files") or []), "reg": len(r.get("reg") or []),
            "install_dirs": len(dirs), "install_files": len(fs)}


def snapshot_get(key_path, name=""):
    return _SOFT_SNAP.get(key_path or name)


# 备份还原中心：把我们导出的 .reg 读回来（自己解析，不依赖 reg.exe / regedit）
_REG_HIVE_BY_NAME = {
    "HKEY_LOCAL_MACHINE": "HKLM", "HKEY_CURRENT_USER": "HKCU",
    "HKEY_CLASSES_ROOT": "HKCR", "HKEY_USERS": "HKU",
}


_REG_TYPE_BY_NAME = {
    "REG_SZ": "REG_SZ", "REG_EXPAND_SZ": "REG_EXPAND_SZ",
    "REG_MULTI_SZ": "REG_MULTI_SZ", "REG_BINARY": "REG_BINARY",
    "REG_DWORD": "REG_DWORD", "REG_QWORD": "REG_QWORD",
}


def _unreg_escape(s):
    return s.replace("\\\\", "\x00ESC\x00").replace('\\"', '"').replace("\x00ESC\x00", "\\")


def parse_reg_file(path):
    """解析 .reg 文本（我们自己生成的那种格式）→ [{hive, path, name, type, data}]。"""
    if not os.path.isfile(path):
        return []
    try:
        raw = open(path, "r", encoding="utf-16").read()
    except (OSError, UnicodeError):
        try:
            raw = open(path, "r", encoding="utf-8", errors="replace").read()
        except OSError:
            return []
    out = []
    cur = None
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith(";") or line.startswith("Windows Registry"):
            continue
        m = re.match(r"^\[(-?)([A-Z_]+)\\(.+)\]$", line)
        if m:
            hive = _REG_HIVE_BY_NAME.get(m.group(2))
            if not hive:
                cur = None
                continue
            cur = {"hive": hive, "path": m.group(3), "vals": []}
            out.append(cur)
            continue
        if cur is None or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        name = "" if k == "@" else _unreg_escape(k.strip('"'))
        v = v.strip()
        if v.startswith('"') and v.endswith('"') and '"' not in v[1:-1]:
            cur["vals"].append((name, "REG_SZ", _unreg_escape(v[1:-1])))
        elif v.startswith("dword:"):
            try:
                cur["vals"].append((name, "REG_DWORD", int(v[6:], 16)))
            except ValueError:
                pass
        elif v.startswith("qword:"):
            try:
                cur["vals"].append((name, "REG_QWORD", int(v[6:], 16)))
            except ValueError:
                pass
        elif v.startswith("hex"):
            hx = v.split(":", 1)[1] if ":" in v else ""
            hx = re.sub(r"[^0-9A-Fa-f]", "", hx)
            if len(hx) % 2:
                hx += "0"
            b = bytes.fromhex(hx)
            if v.startswith("hex(2)"):
                s = b.decode("utf-16-le", "replace").rstrip("\x00")
                cur["vals"].append((name, "REG_EXPAND_SZ", s))
            elif v.startswith("hex(7)"):
                parts = [x.decode("utf-16-le", "replace")
                         for x in b.split(b"\x00\x00") if x]
                cur["vals"].append((name, "REG_MULTI_SZ", parts[:-1] if parts else []))
            elif v.startswith("hex(b)"):
                cur["vals"].append((name, "REG_QWORD",
                                    int.from_bytes(b[:8].ljust(8, b"\x00"), "little")))
            else:
                cur["vals"].append((name, "REG_BINARY", b))
    return out


def reg_backups_list(cap=60):
    """列出可还原的 .reg 备份（策略清理 + 卸载残留清理产生的）。"""
    out = []
    # BK_REGISTRY 是 1.5 起的新落点；BACKUP 根再扫一遍是为了**兼容 1.4 残留**
    # （旧版把 policy_*.reg 直接写在 backup\ 下）以及用户手工放进去的 .reg。
    # 两处都在 BACKUP 子树内，还原时的路径校验（防穿越）依然成立。
    for d in (BK_REGISTRY, BACKUP):
        if not os.path.isdir(d):
            continue
        for nm in os.listdir(d):
            if not nm.lower().endswith(".reg"):
                continue
            kind = "策略备份" if nm.startswith("policy_") else "注册表删除备份"
            fp = os.path.join(d, nm)
            try:
                st = os.stat(fp)
            except OSError:
                continue
            out.append({"path": fp, "name": nm, "kind": kind,
                        "size": st.st_size,
                        "mtime": time.strftime("%Y-%m-%d %H:%M:%S",
                                               time.localtime(st.st_mtime))})
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out[:cap]


def reg_backups_any():
    """有没有可还原的 .reg 备份（`registry\\` 新落点与 `backup\\` 根都算）。"""
    for d in (BK_REGISTRY, BACKUP):
        try:
            if os.path.isdir(d) and any(f.lower().endswith(".reg")
                                        for f in os.listdir(d)):
                return True
        except OSError:
            continue
    return False


def reg_backup_restore(path):
    """把一个 .reg 备份写回注册表，并**逐个值回读复核**。返回逐项结果。

    ⚠️ 两个曾经的坑：
      · 按「键」计数 —— `CreateKeyEx` 成功就算一个成功，可空值的键
        （`[-HKEY_...]` 删除标记这类）**一个值都没写**也照样算成功 → 谎报；
      · 类型不认识的值直接 `continue` 静默跳过 —— 用户以为还原了，其实没有。
    现在只按**真的回读一致的值**计数，跳过与失败都写进结果里。
    """
    p = os.path.abspath(path)
    bdir = os.path.abspath(BACKUP)
    if not p.lower().startswith(bdir.lower()):       # 防路径穿越：只认 backup 目录里的
        return {"ok": False, "msg": "拒绝：只允许还原 backup 目录内的备份", "keys": []}
    if not os.path.isfile(p):
        return {"ok": False, "msg": "备份文件不存在：%s" % os.path.basename(p), "keys": []}
    keys = parse_reg_file(p)
    if not keys:
        return {"ok": False, "msg": "备份文件解析失败或为空", "keys": []}
    n_key, n_val, fail, skipped = 0, 0, [], []
    for k in keys:
        root = _HIVE_KEYS.get(k["hive"])
        if root is None:
            fail.append("%s（根不支持）" % k["hive"])
            continue
        try:
            # 同时要读权限：写完要回读复核
            with winreg.CreateKeyEx(root, k["path"], 0,
                                    winreg.KEY_SET_VALUE | winreg.KEY_READ) as kk:
                wrote = 0
                for name, typ, data in k["vals"]:
                    tname = _REG_TYPE_BY_NAME.get(typ)
                    wt = getattr(winreg, tname, None) if tname else None
                    if wt is None:
                        skipped.append("%s（类型 %s 不认识）" % (name or "@", typ))
                        continue
                    winreg.SetValueEx(kk, name, 0, wt, data)
                    # 回读复核：不信「没抛异常就是写成功」
                    try:
                        got = winreg.QueryValueEx(kk, name)[0]
                    except OSError:
                        got = None
                    if got == data or str(got) == str(data):
                        wrote += 1
                    else:
                        fail.append("%s（回读不一致）" % (name or "@"))
                n_key += 1
                n_val += wrote
        except OSError as e:
            fail.append("%s\\%s（%s）" % (k["hive"], k["path"][:40], str(e)[:40]))
        except TypeError as e:               # 值类型不匹配（winreg 抛的是 TypeError）
            fail.append("%s\\%s（值类型不匹配：%s）"
                        % (k["hive"], k["path"][:40], str(e)[:40]))
    msg = "已还原 %d 个键 / %d 个值" % (n_key, n_val)
    if skipped:
        msg += "；%d 个值类型不认识已跳过（%s）" % (len(skipped), skipped[0][:50])
    if fail:
        msg += "；%d 个失败（%s）" % (len(fail), "；".join(fail[:3]))
    # ⚠️ 只有**真的写进去至少一个值**才算成功
    return {"ok": n_val > 0, "keys": n_key, "vals": n_val,
            "failed": fail, "skipped": skipped, "msg": msg}


# 配置迁移：软件自有的注册表状态（HKCU\Software\WinToolbox 整棵子树）
#
# 为什么要有这个：导出的 settings.json 只覆盖「外观 / 偏好」，而右键菜单禁用、
# 系统组件禁用这些**功能状态存在注册表里** —— 换电脑只导入 settings.json，
# 这些状态就丢了（用户反馈「导入了但没把所有设置恢复过来」）。
#
# 做法：整棵子树 dump 成可 JSON 的结构，导入时按原结构写回 + 逐值回读复核。
#   为什么不做成「逐个功能各自的导出」：以后新增一个把状态写进这里的开关，
#   不用再改这段代码。
_OWN_ROOT = r"Software\WinToolbox"


_OWN_MAX_DEPTH = 8          # 自有子树不该更深；防止异常结构把内存吃干


_OWN_MAX_KEYS = 3000        # 同上：上限明确写出来，超了就有问题


# 类型号 -> 类型名（`_reg_values` 返回的是数字）
_REG_NAME_BY_ID = {}
if winreg is not None:
    for _n in ("REG_SZ", "REG_EXPAND_SZ", "REG_MULTI_SZ", "REG_BINARY",
               "REG_DWORD", "REG_QWORD", "REG_DWORD_BIG_ENDIAN", "REG_NONE"):
        _t = getattr(winreg, _n, None)
        if _t is not None and _t not in _REG_NAME_BY_ID:
            _REG_NAME_BY_ID[_t] = _n


def _own_dump_key(path, depth, budget):
    """递归 dump 一个键成 {v: [[名,类型,数据]], k: {子键名: node}}。"""
    if depth > _OWN_MAX_DEPTH or budget[0] <= 0:
        return None
    budget[0] -= 1
    node = {"v": [], "k": {}}
    for nm, typ, data in _reg_values("HKCU", path, cap=500):
        tname = _REG_NAME_BY_ID.get(typ, "REG_SZ")
        if isinstance(data, bytes):
            # JSON 存不了 bytes → 用 hex: 前缀 + 十六进制
            node["v"].append([nm, tname, "hex:" + data.hex()])
        elif isinstance(data, (list, tuple)):
            node["v"].append([nm, tname, [str(x) for x in data]])
        else:
            node["v"].append([nm, tname, data])
    for sub in _subkeys("HKCU", path, cap=500):
        child = _own_dump_key(path + "\\" + sub, depth + 1, budget)
        if child is not None:
            node["k"][sub] = child
    if not node["v"] and not node["k"]:
        # ⚠️ 空键不导出。功能用过又被清掉时会留下空壳键（`reg_delete` 只删值、
        #    不删键），不剪掉的话：备份里全是空壳、导入端还会照建一遍空键，
        #    而且「跑完 own_state_export() 必须为空」这条断言会假失败。
        return None
    return node


def own_state_export():
    """导出软件自有的注册表状态（可 JSON）。没有就返回 {}。"""
    if winreg is None or not _srv()._key_exists("HKCU", _OWN_ROOT):
        return {}
    budget = [_OWN_MAX_KEYS]
    return _own_dump_key(_OWN_ROOT, 0, budget) or {}


PROFILE_FORMAT = 1              # 档案格式版本（旧文件没有这个标记）


PROFILE_INCLUDES = ("外观与偏好（主题 / 强调色 / 开机启动 / 关闭行为 / 更新检查等）",
                    "右键菜单禁用记录",
                    "系统组件禁用记录",
                    "系统优化**已生效项清单**（导入时可一键补齐没生效的那些）",
                    "在「启动与服务」页被禁用的启动项 / 服务 / 计划任务记录"
                    "（系统里没有「谁禁的」这种线索，靠它才能在新机器上照做）")


PROFILE_EXCLUDES = ("显卡改名备份（对应**本机**那块显卡，换机器没有意义）",
                    "Defender 原始状态快照（是**本机**的快照）",
                    "操作日志 / .reg 操作备份文件（体积大，且只对本机有意义）")


def profile_build(settings, ver=""):
    """把要迁移的东西打成一个**单文件档案**（可 JSON 化）。
    """
    return {
        "_app": "WinToolbox",
        "_format": PROFILE_FORMAT,
        "_version": str(ver or ""),
        "_exported": time.strftime("%Y-%m-%d %H:%M:%S"),
        "_includes": list(PROFILE_INCLUDES),
        "_excludes": list(PROFILE_EXCLUDES),
        "settings": dict(settings or {}),
        "own_reg": own_state_export(),
        # 只存 id：规则库随程序走，换机器上装同版本后按 id 就能对上。
        # ⚠️ 优化项**不是**「勾选状态」而是「导出时本机真正生效的项」，
        #    所以导入端要按本机实测结果算出「还差哪些」，再让用户确认补齐。
        "optimize_applied": _srv().optimize_profile_ids(),
    }


def profile_normalize(raw):
    """把读到的文件规范化成档案结构。**兼容旧格式**。
    """
    if not isinstance(raw, dict) or not raw:
        return None
    if raw.get("_app") == "WinToolbox" or "settings" in raw or "own_reg" in raw:
        st = raw.get("settings")
        if st is not None and not isinstance(st, dict):
            return None
        return {
            "settings": dict(st or {}),
            "own_reg": raw.get("own_reg") if isinstance(raw.get("own_reg"), dict) else {},
            "optimize_applied": [str(x) for x in (raw.get("optimize_applied") or [])
                                 if isinstance(x, (str, int))],
            "_legacy": False,
            "_version": str(raw.get("_version") or ""),
        }
    # 旧格式：平铺的 settings（至少得有一个我们认识的键，免得把随便一个 json 当配置）
    known = {"dark", "theme", "accent", "startup", "close_action", "check_update",
             "junk_age_mode", "uninstall_quiet", "minimize_to_tray", "window",
             "optimize_only_safe", "update_checked_on"}
    if not (set(raw.keys()) & known):
        return None
    return {"settings": dict(raw), "own_reg": {}, "optimize_applied": [],
            "_legacy": True, "_version": ""}


def profile_backup_current(settings, ver=""):
    """导入前给**当前**配置留一份恢复副本，返回文件路径（失败返回 ""）。
    """
    try:
        os.makedirs(BK_PROFILE, exist_ok=True)
        out = os.path.join(BK_PROFILE, "profile_before_import_%s.json"
                           % time.strftime("%Y%m%d_%H%M%S"))
        with open(out, "w", encoding="utf-8") as f:
            json.dump(profile_build(settings, ver), f, ensure_ascii=False, indent=1)
        return out if os.path.exists(out) else ""
    except (OSError, TypeError, ValueError):
        return ""


def own_state_import(tree):
    """把 own_state_export() 的结果写回。返回 {ok, keys, vals, failed, msg}。

    ⚠️ 逐值**回读复核** —— 与 reg_backup_restore 同一条规矩：不信「没抛异常就是写成功」。
    """
    if not isinstance(tree, dict) or not tree:
        return {"ok": False, "keys": 0, "vals": 0, "failed": [],
                "msg": "档案里没有本软件的状态"}
    if winreg is None:
        return {"ok": False, "keys": 0, "vals": 0, "failed": [],
                "msg": "当前环境无法写注册表"}
    root = _HIVE_KEYS.get("HKCU")
    n_key, n_val, fail = 0, 0, []
    stack = [(_OWN_ROOT, tree)]
    guard = 0
    while stack:
        guard += 1
        if guard > _OWN_MAX_KEYS:
            fail.append("键数超过上限 %d，已停止" % _OWN_MAX_KEYS)
            break
        path, node = stack.pop()
        if not isinstance(node, dict):
            continue
        try:
            # 同时要读权限：写完要回读复核
            with winreg.CreateKeyEx(root, path, 0,
                                    winreg.KEY_SET_VALUE | winreg.KEY_READ) as kk:
                wrote = 0
                for item in (node.get("v") or []):
                    if not (isinstance(item, (list, tuple)) and len(item) == 3):
                        continue
                    nm, tname, data = item
                    wt = getattr(winreg, tname, None) if isinstance(tname, str) else None
                    if wt is None:
                        fail.append("%s（类型 %s 不认识）" % (nm or "@", tname))
                        continue
                    val = data
                    if isinstance(data, str) and data.startswith("hex:"):
                        try:
                            val = bytes.fromhex(data[4:])
                        except ValueError:
                            fail.append("%s（十六进制数据坏了）" % (nm or "@"))
                            continue
                    try:
                        winreg.SetValueEx(kk, nm, 0, wt, val)
                        got = winreg.QueryValueEx(kk, nm)[0]
                    except (OSError, TypeError) as e:
                        fail.append("%s（%s）" % (nm or "@", str(e)[:40]))
                        continue
                    if got == val or str(got) == str(val):
                        wrote += 1
                    else:
                        fail.append("%s（回读不一致）" % (nm or "@"))
                n_key += 1
                n_val += wrote
        except OSError as e:
            fail.append("%s（%s）" % (path[:50], str(e)[:40]))
            continue
        for sub, child in (node.get("k") or {}).items():
            if isinstance(child, dict):
                stack.append((path + "\\" + sub, child))
    msg = "已写回 %d 个键 / %d 个值" % (n_key, n_val)
    if fail:
        msg += "；%d 个失败（%s）" % (len(fail), "；".join(fail[:3]))
    return {"ok": n_key > 0, "keys": n_key, "vals": n_val, "failed": fail, "msg": msg}


