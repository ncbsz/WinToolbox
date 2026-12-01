# -*- coding: utf-8 -*-
"""显卡伪装 / NVIDIA 残留清理。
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
    BK_GPU,
    DATA,
    _HIVE_KEYS,
    _reg_backup,
    _reg_backup_values,
    _snap_value,
    _reg_key_exists,
    _reg_multi_read,
    _reg_multi_write,
    _reg_values,
    _subkeys,
    is_admin,
    ps,
    reg_delete,
    reg_read,
    reg_write,
    run,
)

from services._pure import (
    _norm_path,
    _nv_label,
    _nv_tmpl,
)
from services.uninstall import uninstall_software
from services.cleanup import reg_delete_tree
from services.hw import _GPU_CLASS



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


# 禁用后**立刻**会让系统不可用的核心服务（RPC / DCOM / 会话管理 / 电源 / 即插即用 /
# 事件日志 / WMI）。批量禁用时最怕误伤这一类 —— 一旦被禁，桌面会起不来，
# 而这个工具本身也依赖 WMI 和事件日志，等于把自己也关掉了。
CRITICAL_SERVICES = frozenset({
    "rpcss", "dcomlaunch", "rpceptmapper", "lsm", "power", "plugplay",
    "brokerinfrastructure", "systemeventsbroker", "eventlog", "winmgmt",
    "schedule", "themes", "samss", "nsi", "profsvc",
    # 内核网络栈：删掉 tcpip/afd/netbt/dhcp 会直接断网（socket 全废）。
    "tcpip", "afd", "netbt", "dhcp", "mup",
    # 磁盘 / 文件系统 / 卷管理：删掉 disk/ntfs/partmgr/volmgr 会起不来系统。
    "disk", "ntfs", "partmgr", "volmgr",
})


_GPU_VIDEO = r"SYSTEM\CurrentControlSet\Control\Video"


_GPU_ENUM = r"SYSTEM\CurrentControlSet\Enum"


# 可能带「名字」的值。前三处是老实现就写的；DacType 有就顺带。
_GPU_VALUE_KEYS = ("DriverDesc", "HardwareInformation.AdapterString",
                   "HardwareInformation.ChipType", "HardwareInformation.DacType")


# ⚠️ 这些**不是名字**（显存大小等），绝不能碰。老实现靠「必须是 str」来挡 REG_BINARY，
_GPU_NEVER_TOUCH = ("HardwareInformation.qwMemorySize",
                    "HardwareInformation.MemorySize",
                    "HardwareInformation.BiosString")


_GPU_BACKUP_FILE = os.path.join(BK_GPU, "gpu_alias_backup.json")


def gpu_alias_apply(index, new_name):
    """改显示名：**写全所有位置 + 每处回读复核**，备份写不成功就拒绝改。返回 {ok, msg}。"""
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    new_name = (new_name or "").strip()
    if not new_name:
        return {"ok": False, "msg": "请填写要显示的显卡名称"}
    if len(new_name) > 64:
        return {"ok": False, "msg": "名称过长（≤64 字符）"}
    idx = str(index).zfill(4)
    if not re.fullmatch(r"\d{4}", idx):
        return {"ok": False, "msg": "适配器序号不合法"}

    where = {}

    def remember(path, name, make):
        """记下原值 [文本, 类型, 是否原本不存在]。"""
        try:
            with _srv()._gpu_open(path, write=False) as sk:
                txt, t = _srv()._gpu_read_str(sk, name)
            where.setdefault(path, {})[name] = [txt, int(t), 0]
        except OSError:
            if not make:
                raise
            # 值不存在（FriendlyName 常见）→ 记「原本没有」，还原时删掉
            where.setdefault(path, {})[name] = [None, int(winreg.REG_SZ), 1]

    # 读不到原值的位置 → **不改**（否则还原不回去），但要如实告诉用户
    skipped = []
    try:
        cls_path = _GPU_CLASS + "\\" + idx
        with _srv()._gpu_open(cls_path, write=False) as sk:
            for v in _GPU_VALUE_KEYS:
                if v in _GPU_NEVER_TOUCH:
                    continue
                try:
                    remember(cls_path, v, False)
                except OSError as e:
                    skipped.append("%s（读不到原值：%s）" % (v, e))
        tg, _inst = _srv()._gpu_targets(idx)
        for label, path, name, make in tg:
            try:
                remember(path, name, make)
            except OSError as e:
                # ⚠️ 读不到原值就**不能**改这里（否则还原不回去）。
                #    但**必须说出来** —— 静默跳过会让用户以为「全都改了」。
                skipped.append("%s %s（读不到原值：%s）" % (label, name, e))
    except PermissionError:
        return {"ok": False, "msg": "读取原值被拒绝 —— 需要管理员权限"}
    except OSError as e:
        return {"ok": False, "msg": "读取原值失败：%s" % e}

    if not where:
        return {"ok": False, "msg": "该适配器没有可改写的名称值"}

    bk = _srv()._gpu_backup_load()
    bk_before = json.loads(json.dumps(bk))      # 留一份，用于「一个都没写成」时回退
    old_rec = bk.get(idx) or {}
    merged = dict(old_rec.get("where") or {})
    for path, names in where.items():
        merged.setdefault(path, {}).update(names)
    bk[idx] = {"alias": new_name, "where": merged}
    if not _srv()._gpu_backup_save(bk):
        return {"ok": False,
                "msg": "备份原值失败，为安全起见**没有改动**"
                       "（检查程序目录是否可写，或杀软是否拦截写文件）"}

    # ⚠️ 结果要**按位置分组**呈现。曾经的 `bad_list[:4]` 会把最关键的
    #    「设备实例」那两条直接截掉 —— 用户看到「全都写成功了」，设备管理器却没变。
    res = {}                      # 位置标签 -> (符号, 说明)
    for path, names in where.items():
        for name, _v in names.items():
            label = _srv()._gpu_label(path, name)
            try:
                with _srv()._gpu_open(path) as sk:
                    good = _srv()._gpu_write_name(sk, name, _v[1], new_name)
                res[label] = ("✓", "已写入并回读确认" if good
                              else "写入后回读**不一致**")
            except PermissionError:
                res[label] = ("✗", "拒绝访问（需要管理员权限）")
            except OSError as e:
                res[label] = ("✗", str(e))
    for item in skipped:          # item 形如 "设备实例 DeviceDesc（读不到原值：…）"
        head = item.split("（")[0].strip()
        res.setdefault(head, ("—", "读不到原值，**未改动**（否则无法还原）"))

    lines = ["%s %s —— %s" % (v[0], k, v[1]) for k, v in res.items()]
    ok_n = sum(1 for v in res.values() if v[0] == "\u2713")
    # ⚠️ 一个都没写成 → 什么都没变，就**不该**留下备份记录
    #    （否则界面会显示「已备份原名，可还原」，让人以为真改过了）
    if ok_n == 0:
        _srv()._gpu_backup_save(bk_before)
    # 设备实例那一项是设备管理器真正读的，单独点出来
    dev = [k for k in res if k.startswith("设备实例")]
    dev_ok = all(res[k][0] == "\u2713" for k in dev) if dev else False
    tail = ("\n\n点「立即生效」重启显卡驱动即可看到（**不用重启电脑**）。"
            if ok_n else
            "\n\n若报「拒绝访问」，请以管理员身份运行本程序。")
    head_txt = ("已改名为：%s" % new_name if ok_n else "**一处都没写成功**")
    if dev and not dev_ok:
        tail += ("\n⚠️「设备实例」那项没写成 —— 设备管理器读的就是它，"
                 "所以设备管理器 / 任务管理器里的名字不会变。")
    return {"ok": ok_n > 0,
            "msg": "%s\n\n%s\n\n写入成功 %d / %d 处%s"
                   % (head_txt, "\n".join(lines), ok_n, len(res), tail)}


def gpu_alias_restore(index):
    """把备份的原值写回**所有位置**；原来没有的值（如 FriendlyName）删掉才算还原。"""
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    idx = str(index).zfill(4)
    bk = _srv()._gpu_backup_load()
    rec = bk.get(idx)
    where = rec.get("where") if rec else None
    if not where:
        return {"ok": False, "msg": "没有该适配器的备份记录"}
    failed = []
    for path, names in where.items():
        for name, val in names.items():
            try:
                txt, t, created = (list(val) + [0])[:3]
            except (TypeError, ValueError):
                continue
            try:
                with _srv()._gpu_open(path) as sk:
                    if created:
                        winreg.DeleteValue(sk, name)
                    else:
                        winreg.SetValueEx(sk, name, 0, int(t),
                                          _srv()._gpu_encode(txt, int(t)))
            except FileNotFoundError:
                pass
            except OSError as e:
                failed.append("%s(%s)" % (_srv()._gpu_label(path, name), e))
    if failed:
        # 有值没写回去就**不能**丢掉备份记录 —— 否则用户再也还原不了了
        return {"ok": False,
                "msg": "部分值还原失败：%s。备份已保留，可重试。" % "、".join(failed[:3])}
    bk.pop(idx, None)
    _srv()._gpu_backup_save(bk)
    return {"ok": True, "msg": "已还原为原显示名（点「立即生效」刷新）"}


def nv_block_autoreinstall(block, vendor="nvidia"):
    """阻止 / 还原 Windows 自动重装驱动。

    `block=True` 写 `SearchOrderConfig=0`（可逆），写入前把原值快照存到
    DATA 目录；`block=False` 还原 —— **原值不存在时还原=删除该值**（不是写回 1）。
    """
    tpl = _nv_tmpl(vendor)
    ar = tpl.get("auto_reinstall") or {}
    path = ar.get("path") or r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\DriverSearching"
    value = ar.get("value") or "SearchOrderConfig"
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限", "manual_cmd": ""}
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表", "manual_cmd": ""}
    snap_path = _srv()._nv_ar_snapshot_path(vendor)
    if block:
        existed, typ, data = reg_read(path, value)
        snap = {"path": path, "value": value, "existed": existed,
                "typ": typ, "data": _snap_value(data)}
        try:
            os.makedirs(DATA, exist_ok=True)
            with open(snap_path, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, indent=2)
        except OSError as e:
            return {"ok": False, "msg": "原值快照写失败，未执行：%s" % e, "manual_cmd": ""}
        reg_write(path, value, "REG_DWORD", int(ar.get("off", 0)))
        _e, _t, cur = reg_read(path, value)
        ok = cur == int(ar.get("off", 0))
        return {"ok": ok,
                "msg": "已阻止 Windows 自动重装驱动（SearchOrderConfig=0，可还原）" if ok
                       else "写入未生效，请检查注册表权限",
                "manual_cmd": "" if ok else "reg add \"%s\" /v %s /t REG_DWORD /d 0 /f" % (path, value)}
    # ---- 还原 ----
    snap = {}
    try:
        with open(snap_path, "r", encoding="utf-8") as f:
            snap = json.load(f)
    except Exception:
        snap = {}
    if snap.get("existed"):
        reg_write(path, value, snap.get("typ") or "REG_DWORD", snap.get("data"))
        return {"ok": True, "msg": "已还原原值（%s）" % snap.get("data"), "manual_cmd": ""}
    # 原值不存在 → 还原=删除该值（不是写回 1）
    reg_delete(path, value)
    return {"ok": True, "msg": "原值不存在，已删除该值以解除阻止", "manual_cmd": ""}


def nv_reg_clean(vendor="nvidia", on_each=None):
    """清理厂商注册表：服务子键 + HKLM/HKCU 的 SOFTWARE 键。删前 .reg 备份。"""
    if not is_admin():
        return [{"hive": "", "sub": "", "ok": False, "note": "需要管理员权限", "manual_cmd": ""}]
    tpl = _nv_tmpl(vendor)
    reg = tpl.get("registry") or {}
    targets = []
    services_sub = reg.get("services_sub") or ""
    for name in _srv().nv_services_list(vendor):
        targets.append(("HKLM", services_sub + "\\" + name))
    for p in (reg.get("soft_hklm") or ()):
        if _srv()._key_exists("HKLM", p):
            targets.append(("HKLM", p))
    for p in (reg.get("soft_hkcu") or ()):
        if _srv()._key_exists("HKCU", p):
            targets.append(("HKCU", p))
    results = []
    for i, (hive, sub) in enumerate(targets, 1):
        stamp = time.strftime("%Y%m%d_%H%M%S")
        bk = _reg_backup(hive, sub, stamp)
        if not bk:
            r = {"hive": hive, "sub": sub, "ok": False, "note": "备份失败，未删除",
                 "manual_cmd": "reg delete \"%s\\%s\" /f" % (hive, sub)}
        else:
            reg_delete_tree(hive, sub)
            gone = not _srv()._key_exists(hive, sub)
            r = {"hive": hive, "sub": sub, "ok": gone,
                 "note": "已删除（.reg 备份 %s）" % os.path.basename(bk) if gone else "删除失败（可能被占用）",
                 "manual_cmd": "" if gone else "reg delete \"%s\\%s\" /f" % (hive, sub)}
        results.append(r)
        if on_each is not None:
            try:
                on_each(i, len(targets), "%s\\%s" % (hive, sub), r)
            except Exception:
                pass
    return results


def nv_reg_values_clean(vendor="nvidia", on_each=None):
    """清理模板 `registry.values` 声明的注册表值（**只删值不删键**）。

    每个值删除前 `_reg_backup_values` 备份、删后回读；值不存在记 ok=True；
    备份失败 / 删除失败给 manual_cmd。
    """
    if not is_admin():
        return [{"hive": "", "sub": "", "value": "", "ok": False,
                 "note": "需要管理员权限", "manual_cmd": ""}]
    tpl = _nv_tmpl(vendor)
    reg = tpl.get("registry") or {}
    values = [it for it in (reg.get("values") or ())
              if it and (it.get("hive") or "") and (it.get("sub") or "")
              and (it.get("value") or "")]
    results = []
    for i, it in enumerate(values, 1):
        hive = it.get("hive")
        sub = it.get("sub")
        value = it.get("value")
        path = "%s\\%s" % (hive, sub)
        manual = 'reg delete "%s" /v "%s" /f' % (path, value)
        exists, _typ, _data = reg_read(path, value)
        if not exists:
            r = {"hive": hive, "sub": sub, "value": value, "ok": True,
                 "note": "值不存在", "manual_cmd": ""}
            results.append(r)
            if on_each is not None:
                try:
                    on_each(i, len(values), "%s\\%s" % (hive, value), r)
                except Exception:
                    pass
            continue
        stamp = time.strftime("%Y%m%d_%H%M%S")
        bk = _reg_backup_values(hive, sub, stamp, [value])
        if not bk:
            r = {"hive": hive, "sub": sub, "value": value, "ok": False,
                 "note": "备份失败，未删除", "manual_cmd": manual}
            results.append(r)
            if on_each is not None:
                try:
                    on_each(i, len(values), "%s\\%s" % (hive, value), r)
                except Exception:
                    pass
            continue
        reg_delete(path, value)
        still, _t2, _d2 = reg_read(path, value)
        ok = not still
        r = {"hive": hive, "sub": sub, "value": value, "ok": ok,
             "note": "已删除（.reg 备份 %s）" % os.path.basename(bk) if ok
                     else "删除后值仍存在",
             "manual_cmd": "" if ok else manual}
        results.append(r)
        if on_each is not None:
            try:
                on_each(i, len(values), "%s\\%s" % (hive, value), r)
            except Exception:
                pass
    return results


def nv_filter_clean(vendor="nvidia", on_each=None):
    """清理显示类 UpperFilters / LowerFilters 里的厂商过滤器值（**只删值不删键**）。"""
    if not is_admin():
        return [{"name": "", "ok": False, "note": "需要管理员权限", "manual_cmd": ""}]
    tpl = _nv_tmpl(vendor)
    label = _nv_label(vendor)
    reg = tpl.get("registry") or {}
    fk = reg.get("filter_key") or ""
    prefixes = tuple(str(x).lower() for x in reg.get("filter_prefix") or ())
    names = ("UpperFilters", "LowerFilters")
    results = []
    for i, value_name in enumerate(names, 1):
        entries = _reg_multi_read("HKLM", fk, value_name)
        nv_entries = [e for e in entries if any(e.lower().startswith(p) for p in prefixes)]
        if not nv_entries:
            r = {"name": value_name, "ok": True, "note": "无 %s 过滤器值，无需清理" % label,
                 "manual_cmd": ""}
            results.append(r)
            if on_each is not None:
                try:
                    on_each(i, len(names), value_name, r)
                except Exception:
                    pass
            continue
        stamp = time.strftime("%Y%m%d_%H%M%S")
        bk = _reg_backup_values("HKLM", fk, stamp, [value_name])
        if not bk:
            r = {"name": value_name, "ok": False, "note": "备份失败，未删值", "manual_cmd": ""}
            results.append(r)
            if on_each is not None:
                try:
                    on_each(i, len(names), value_name, r)
                except Exception:
                    pass
            continue
        kept = [e for e in entries if not any(e.lower().startswith(p) for p in prefixes)]
        _reg_multi_write("HKLM", fk, value_name, kept)
        after = _reg_multi_read("HKLM", fk, value_name)
        still = [e for e in after if any(e.lower().startswith(p) for p in prefixes)]
        ok = not still
        r = {"name": value_name, "ok": ok,
             "note": "已删除 %d 个 %s 过滤器值（只删值不删键）" % (len(nv_entries), label) if ok
                     else "仍有 %s 过滤器值残留" % label,
             "manual_cmd": "" if ok else "手动编辑 %s 的 %s，删除 %s 过滤器值"
             % (fk, value_name, label)}
        results.append(r)
        if on_each is not None:
            try:
                on_each(i, len(names), value_name, r)
            except Exception:
                pass
    return results


def nv_dirs_clean(vendor="nvidia", on_each=None):
    """回收站式清理厂商残留目录（**只走模板白名单**，绝不接收任意路径）。"""
    if not is_admin():
        return [{"path": "", "ok": False, "note": "需要管理员权限", "manual_cmd": ""}]
    tpl = _nv_tmpl(vendor)
    raw_dirs = list(tpl.get("dirs") or ())
    whitelist = {_norm_path(p) for p in raw_dirs}
    results = []
    targets = []
    for p in raw_dirs:
        ep = os.path.expandvars(p)
        np = _norm_path(ep)
        if not np or np not in whitelist:   # 白名单外的路径一律拒绝
            continue
        targets.append(ep)
    for i, p in enumerate(targets, 1):
        if not os.path.isdir(p):
            r = {"path": p, "ok": True, "note": "目录不存在", "manual_cmd": ""}
        else:
            _srv()._recycle_many([p])
            gone = not os.path.isdir(p)
            r = {"path": p, "ok": gone,
                 "note": "已移入回收站" if gone else "回收失败（可能被占用）",
                 "manual_cmd": "" if gone else "手动删除：%s" % p}
        results.append(r)
        if on_each is not None:
            try:
                on_each(i, len(targets), p, r)
            except Exception:
                pass
    return results


def nv_companion_clean(vendor="nvidia", on_each=None, should_stop=None, only=None):
    """卸载厂商配套软件（quiet 优先，失败给 manual_cmd，残留下一步清理）。

    `only` 非 None 时只卸其中列出的 key；否则只卸非 optional 的（可选默认不卸）。
    """
    items = _srv().nv_companion_list(vendor)
    if only is not None:
        want = {str(k) for k in only}
        items = [it for it in items if (it.get("key") or "") in want]
    else:
        items = [it for it in items if not it.get("optional")]
    results = []
    for i, it in enumerate(items, 1):
        key = it.get("key") or ""
        cmd = (it.get("quiet") or it.get("uninstall") or "").strip()
        name = it.get("name") or ""
        loc = it.get("location") or ""
        if not key or not cmd:
            r = {"name": name, "ok": False, "note": "没有可用的卸载命令",
                 "manual_cmd": "", "left": True}
        else:
            r = uninstall_software(key, cmd, timeout=600,
                                   install_dirs=([loc] if loc else ()),
                                   quiet=True, name=name, should_stop=should_stop)
        results.append({"name": name, "ok": bool(r.get("ok")),
                        "note": r.get("msg") or ("已卸载" if r.get("ok") else "未完成"),
                        "manual_cmd": ("" if r.get("ok") else cmd), "left": r.get("left")})
        if on_each is not None:
            try:
                on_each(i, len(items), name, results[-1])
            except Exception:
                pass
    return results


