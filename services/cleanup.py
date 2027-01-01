# -*- coding: utf-8 -*-
"""垃圾清理 / 删除文件 / 碎纸 / 注册表问题清理。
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
    CFG_DIR,
    DATA,
    LOG_DIR,
    _HIVE_KEYS,
    _reg_backup,
    _reg_key_exists,
    _reg_values,
    _subkeys,
    is_admin,
    ps,
    reg_can_write,
    reg_delete,
    reg_read,
    run,
)

from services._pure import (
    _fmt_b,
    _norm_name,
    _norm_path,
    _parse_size_text,
)

from services.disk import (
    _age_cutoff,
    _in_use_dirs,
    _is_protected_dir,
    dir_size,
    known_folder,
    recycle_bin_size,
)



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


# 回收站（单独一项，说明与等级同样标注）
JUNK_RECYCLE = {
    "id": "recyclebin", "name": "回收站", "path": "SHELL:RecycleBin",
    "kind": "recycle", "level": "caution", "group": "常规清理",
    "what": "回收站里是你自己删除过的文件。清空后无法找回，请先确认没有想恢复的内容。",
    "age": 0,        # 回收站无法按时间过滤（系统只提供整体清空），见 clean_junk
}


# ---- 休眠文件 hiberfil.sys（powercfg /h off|on）--------------------------
# 它不是普通文件：没有删除权限也删不掉（系统占用），释放空间必须走
# `powercfg /h off`（系统会关闭休眠并自己删掉 hiberfil.sys）。垃圾清理把它
# 列成「谨慎项」，勾选清理时执行该命令；之后可用 hiber_set(True) 恢复。
_HIBER_KEY = r"SYSTEM\CurrentControlSet\Control\Power"


def _hiber_path():
    win = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.join(os.path.splitdrive(win)[0] + os.sep, "hiberfil.sys")


def hiber_state():
    """休眠开关 + hiberfil.sys 现状：{enabled, size, path}。只读。"""
    enabled = None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _HIBER_KEY) as k:
            v, _t = winreg.QueryValueEx(k, "HibernateEnabled")
        enabled = bool(int(v))
    except Exception:
        pass                       # 读不到注册表就以「文件是否存在」判断
    path = _hiber_path()
    size = 0
    try:
        size = os.path.getsize(path)
    except OSError:
        pass
    if enabled is None:
        enabled = size > 0
    return {"enabled": bool(enabled), "size": int(size), "path": path}


def hiber_set(want_on):
    """开 / 关系统休眠（powercfg /h on|off）。返回 {ok, msg, state}。

    关闭会同时删除 hiberfil.sys（约内存 40% 的空间）并关闭「快速启动」；
    笔记本会失去休眠（合盖睡眠不受影响）。需要管理员权限；执行后回读确认。
    """
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（powercfg /h）", "state": hiber_state()}
    before = hiber_state()
    rc, out = run(["powercfg", "/h", "on" if want_on else "off"], timeout=90)
    st = hiber_state()
    if rc != 0:
        return {"ok": False,
                "msg": (out or "").strip()[:160] or "powercfg 退出码 %d" % rc,
                "state": st}
    if bool(st.get("enabled")) != bool(want_on):
        # 命令返回 0 但状态没变（可能被系统策略 / 厂商设置接管）—— 如实报错，别谎报成功
        return {"ok": False,
                "msg": "命令已执行，但休眠状态未改变（可能被系统策略或厂商设置锁定）",
                "state": st}
    return {"ok": True, "msg": "", "state": st}


# ---- Windows 事件日志（winevt\Logs\*.evtx）：清空必须走系统接口 -------------
# 事件日志文件被 EventLog 服务持续占用，直接删 .evtx 会失败（这也是之前没把它
# 列入垃圾清理的原因）。但 Windows 提供了 EvtClearLog（wevtapi.dll），由系统
# 自己把日志截回最小体积。本机实测 Logs 目录 416 个 .evtx 共 364 MB，其中
# 131 个 >256 KB 的文件占了 345 MB —— 只清这些「明显有内容」的通道就够了，
# 剩下的基本是 64 KB 的空日志，清了也省不出空间反而多几百次系统调用。
# 扫描与清理共用同一个阈值与同一份文件清单：预览体积 = 实际可释放体积。
EVTLOG_MIN_BYTES = 256 * 1024


def evtlog_dir():
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                        "System32", "winevt", "Logs")


def _evtlog_files(base=None):
    """返回 [(通道名, 文件路径, 字节数)]，只含超过 EVTLOG_MIN_BYTES 的 .evtx。"""
    base = base or evtlog_dir()
    out = []
    try:
        names = os.listdir(base)
    except OSError:
        return out
    for fn in names:
        if not fn.lower().endswith(".evtx"):
            continue
        p = os.path.join(base, fn)
        try:
            sz = os.path.getsize(p)
        except OSError:
            continue
        if sz <= EVTLOG_MIN_BYTES:
            continue
        # 文件名即通道名，通道路径里的 / 在文件名中写作 %4
        out.append((fn[:-5].replace("%4", "/"), p, sz))
    return out


def evtlog_size(base=None):
    """可清空的事件日志体积与通道数（只读）。"""
    fs = _evtlog_files(base)
    return sum(s for _c, _p, s in fs), len(fs)


def _evtlog_clear_channel(channel):
    """调用 wevtapi!EvtClearLog 清空单个通道。返回 (ok, winerr)。"""
    try:
        from ctypes import wintypes
        api = ctypes.WinDLL("wevtapi.dll", use_last_error=True)
        fn = api.EvtClearLog
        fn.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                       ctypes.c_uint]
        fn.restype = wintypes.BOOL
        if fn(None, str(channel), None, 0):
            return True, 0
        return False, ctypes.get_last_error()
    except Exception:
        return False, -1


def evtlog_clear(base=None):
    """清空体积偏大的事件日志通道。返回 {ok, freed, cleared, failed, msg}。"""
    fs = _evtlog_files(base)
    if not fs:
        return {"ok": True, "freed": 0, "cleared": 0, "failed": 0,
                "msg": "没有需要清空的事件日志"}
    if not is_admin():
        return {"ok": False, "freed": 0, "cleared": 0, "failed": 0,
                "msg": "需要管理员权限才能清空事件日志"}
    before = sum(s for _c, _p, s in fs)
    cleared = 0
    failed = 0
    denied = 0
    failed_ch = []
    for ch, _p, _s in fs:
        ok, err = _evtlog_clear_channel(ch)
        if ok:
            cleared += 1
        else:
            failed += 1
            failed_ch.append(ch)
            if err == 5:                    # ERROR_ACCESS_DENIED
                denied += 1
    after = 0
    for _c, p, _s in fs:
        try:
            after += os.path.getsize(p)
        except OSError:
            pass
    freed = max(0, before - after)
    # 清不掉的通道名如实列出来（最多列 3 个，多了用「等 N 个」收尾）
    _names = "、".join(failed_ch[:3]) + (" 等 %d 个" % failed if failed > 3 else "")
    if cleared == 0:
        return {"ok": False, "freed": 0, "cleared": 0, "failed": failed,
                "msg": "清空失败（%d 个通道均无法清空%s） %s"
                       % (failed, "，需要管理员权限" if denied else "", _names)}
    msg = "已清空 %d 个事件日志通道，释放 %.1f MB" % (cleared, freed / 1048576.0)
    if freed == 0:
        msg += "（日志文件体积由系统稍后回收）"
    if failed:
        msg += "；%d 个通道无法清空（非活动/系统保留）：%s" % (failed, _names)
    return {"ok": True, "freed": freed, "cleared": cleared, "failed": failed,
            "msg": msg}


def clean_junk(ids, age_scale=1.0, recycle=False):
    """清理选中的项。按 `age_scale` 对应的阈值只删「够旧」的文件。
    ⚠️ 原实现遍历目录下**所有**条目直接删（目录走 shutil.rmtree），完全不看文件
    多新 —— 程序刚创建、过几秒才读的临时文件会被当垃圾清掉；被占用的只是"删失败"
    计数，**没被占用但正要用的就直接没了**（现象是某程序莫名报错，极难联想到
    是清理工具干的）。现在改为逐文件判断 mtime，新文件一律不动。

    """
    results = []
    # 回收站不在 _srv().junk_targets() 里（它单独是 JUNK_RECYCLE），不并进来那条
    # recycle 分支就永远走不到 —— 用户勾了回收站也拿不到任何结果行。
    scale = age_scale
    for t in list(_srv().junk_targets(scale)) + [dict(JUNK_RECYCLE, min_age_hours=0)]:
        if t["id"] not in ids:
            continue
        freed = 0
        errors = 0
        skipped = 0          # 因"太新"而跳过的文件数 —— 要如实报给用户
        recycled_n = 0
        deferred = False     # 是否用了「rename 进 staging + 后台删」快路径
        if t["kind"] == "recycle":
            rc, _ = ps("Clear-RecycleBin -Force -ErrorAction SilentlyContinue")
            results.append({"id": t["id"], "name": t["name"], "freed": 0,
                            "ok": rc == 0, "skipped": 0,
                            "note": "已清空回收站（系统不返回释放量，未计入合计；"
                                    "回收站不支持按时间过滤，会清掉其中全部内容）"})
            continue
        # 仅报告项：只统计体积、给说明，不删（回收站/浏览器/休眠之外还有 eSupport、
        # WPS 云盘、.workbuddy 这类「占地方但不是垃圾」的东西）
        if t["kind"] == "info":
            continue
        # 休眠文件：不是普通文件，走 powercfg /h off（系统关闭休眠并删掉 hiberfil.sys）
        if t["kind"] == "hiber":
            _b = hiber_state()
            _sz0 = int(_b.get("size") or 0)
            _r = hiber_set(False)
            _st = _r.get("state") or {}
            _freed = max(0, _sz0 - int(_st.get("size") or 0)) if _r.get("ok") else 0
            _note = ("已关闭休眠并删除休眠文件（同时关闭快速启动）；"
                     "需要恢复可点清理页右上角「恢复休眠」"
                     if _r.get("ok") else (_r.get("msg") or "关闭休眠失败"))
            results.append({"id": t["id"], "name": t["name"], "freed": _freed,
                            "ok": bool(_r.get("ok")),
                            "errors": 0 if _r.get("ok") else 1,
                            "skipped": 0, "recycled": 0, "note": _note})
            continue
        # 事件日志：.evtx 被事件日志服务占用，删不掉 → 走 EvtClearLog 由系统清空
        if t["kind"] == "evtlog":
            _r = evtlog_clear()
            results.append({"id": t["id"], "name": t["name"],
                            "freed": int(_r.get("freed") or 0),
                            "ok": bool(_r.get("ok")),
                            "errors": 0 if _r.get("ok") else 1,
                            "skipped": 0, "recycled": 0,
                            "note": _r.get("msg") or ""})
            continue
        cutoff = _age_cutoff(t.get("min_age_hours") or 0)
        # 单文件目标（如 MEMORY.DMP）：按年龄判断后直接删，不走目录遍历
        if t["kind"] == "file":
            _p = t["path"]
            _sz, _ok, _note = 0, True, ""
            if not os.path.isfile(_p):
                _note = "文件不存在"
            elif not _srv()._file_old_enough(_p, cutoff):
                _note = "文件较新（%g 小时内），未删除" % (t.get("min_age_hours") or 0)
            else:
                try:
                    _sz = os.path.getsize(_p)
                    if recycle:
                        ok_n, bad_n = _srv()._recycle_many([_p])
                        _ok = (bad_n == 0)
                        _sz = _sz if ok_n else 0
                        _note = "已移入回收站（可还原）" if ok_n else "移入回收站失败"
                    else:
                        os.remove(_p)
                except OSError as e:
                    _ok, _sz = False, 0
                    _note = "删除失败：%s" % (e.strerror or e)
            results.append({"id": t["id"], "name": t["name"], "freed": _sz,
                            "ok": _ok, "errors": 0 if _ok else 1, "skipped": 0,
                            "recycled": 0, "note": _note})
            continue
        bases = ([p for p in _srv()._glob_dirs(t["path"])]
                 if t["kind"] == "glob" else [t["path"]])
        if recycle:
            # 先把「够旧」的文件攒起来，再一次性交给回收站（批量快 76 倍）
            pend, pend_dirs = [], []
            for base in bases:
                if not os.path.isdir(base):
                    continue
                try:
                    _entries = os.listdir(base)
                except OSError:
                    errors += 1        # 目录读不了（权限/占用）→ 记错误跳过，不中断整项
                    continue
                for entry in _entries:
                    if entry.startswith(_srv()._TRASH_PREFIX):
                        continue
                    full = os.path.join(base, entry)
                    if t["kind"] == "files" and not entry.lower().startswith(
                            ("thumbcache_", "iconcache_")):
                        continue
                    if os.path.isdir(full):
                        s, _e = _srv()._prune_dir(full, cutoff, collect=pend)
                        freed += s
                        pend_dirs.append(full)
                    elif _srv()._file_old_enough(full, cutoff):
                        try:
                            freed += os.path.getsize(full)
                        except OSError:
                            pass
                        pend.append(full)
                    else:
                        skipped += 1
            if pend:
                ok_n, bad_n = _srv()._recycle_many(pend)
                recycled_n = ok_n
                errors += bad_n
                # 文件搬走了，回头把空出来的目录删掉（同样走 staging 快路径）
                for d in pend_dirs:
                    if os.path.isdir(d):
                        stg = _srv()._make_staging(os.path.dirname(d))
                        _srv()._prune_dir(d, cutoff, staging=stg)
                        if stg:
                            _srv()._schedule_trash_delete(stg)
                            deferred = True
        else:
            for base in bases:
                if not os.path.isdir(base):
                    continue
                try:
                    _entries = os.listdir(base)
                except OSError:
                    errors += 1        # 目录读不了 → 记错误跳过，不中断整项
                    continue
                staging = None
                for entry in _entries:
                    if entry.startswith(_srv()._TRASH_PREFIX):
                        # 上次异常退出/仍待删的 staging：重新排队后台删（跳过不计数）
                        _srv()._schedule_trash_delete(os.path.join(base, entry))
                        continue
                    full = os.path.join(base, entry)
                    if t["kind"] == "files" and not entry.lower().startswith(
                            ("thumbcache_", "iconcache_")):
                        continue
                    try:
                        if os.path.isdir(full):
                            if staging is None:
                                staging = _srv()._make_staging(base)
                            s, err = _srv()._prune_dir(full, cutoff, staging=staging)
                            freed += s
                            errors += err
                        else:
                            if not _srv()._file_old_enough(full, cutoff):
                                skipped += 1
                                continue
                            sz = os.path.getsize(full)
                            if staging is None:
                                staging = _srv()._make_staging(base)
                            if _srv()._fast_remove_file(full, staging):
                                freed += sz
                                if staging:
                                    deferred = True
                            else:
                                errors += 1
                    except Exception:
                        errors += 1
                if staging is not None:
                    # rename 已经完成：staging 留给后台线程慢慢 unlink，界面立刻返回
                    _srv()._schedule_trash_delete(staging)
                    deferred = True
        note = "" if bases else "目录不存在"
        _tips = []
        if skipped:
            if t.get("min_age_hours"):
                _tips.append("保留了 %d 个较新的文件（%g 小时内的不动）"
                             % (skipped, t["min_age_hours"]))
            else:
                _tips.append("保留了 %d 个较新的文件" % skipped)
        if recycled_n:
            _tips.append("其中 %d 个已移入回收站（可还原）" % recycled_n)
        if _tips:
            note = "；".join(_tips)
        results.append({"id": t["id"], "name": t["name"], "freed": freed,
                        "ok": errors == 0, "errors": errors,
                        "skipped": skipped, "recycled": recycled_n,
                        "deferred": deferred, "note": note})
    if "recyclebin" in ids and not any(r["id"] == "recyclebin" for r in results):
        ps("Clear-RecycleBin -Force -ErrorAction SilentlyContinue")
    # 目录内容变了 → 垃圾体积缓存作废（下次扫描重新量）
    try:
        import server as _srvmod
        _srvmod.junk_size_cache_clear()
    except Exception:
        pass
    return results


def shred_files(paths, passes=3):
    """文件粉碎：多轮覆写后删除，**不可恢复**。
    """
    out = []
    for p in (paths or []):
        p = str(p)
        rec = {"path": p, "ok": False, "note": ""}
        if not os.path.isfile(p):
            rec["note"] = "不是文件（目录不粉碎）"
            out.append(rec)
            continue
        try:
            size = os.path.getsize(p)
            with open(p, "r+b") as f:
                for k in range(max(1, int(passes))):
                    f.seek(0)
                    left = size
                    while left > 0:
                        n = min(1 << 20, left)
                        f.write(os.urandom(n) if k == 0 else (b"\x00" if k % 2 else b"\xff") * n)
                        left -= n
                    f.flush()
                f.truncate(0)
            os.remove(p)
            rec["ok"] = True
            rec["note"] = "已覆写 %d 轮并删除" % max(1, int(passes))
        except (OSError, PermissionError) as e:
            rec["note"] = "失败：%s" % str(e)[:60]
        out.append(rec)
    return out


def delete_paths(paths, use_recycle=True):
    """批量删除（空文件夹 / 重复文件清理共用）：优先送回收站，可还原。
    """
    out = []
    for p in (paths or []):
        p = str(p)
        if _is_protected_dir(p):
            out.append({"path": p, "ok": False, "note": "拒绝（系统/容器目录）"})
            continue
        if not os.path.exists(p):
            out.append({"path": p, "ok": False, "note": "已不存在"})
            continue
        if os.path.isdir(p):
            try:
                if any(os.scandir(p)):
                    out.append({"path": p, "ok": False, "note": "目录非空，已跳过"})
                    continue
            except OSError as e:
                out.append({"path": p, "ok": False, "note": str(e)[:50]})
                continue
        if use_recycle and not os.path.isdir(p):
            st, note = _srv()._recycle_one(p)
            if st == "recycled":
                out.append({"path": p, "ok": True, "note": "已移入回收站（可还原）"})
                continue
            if st == "gone":
                out.append({"path": p, "ok": True, "note": note})
                continue
        try:
            if os.path.isdir(p):
                os.rmdir(p)                   # 只删空目录，绝不 rmtree
            else:
                os.remove(p)
            out.append({"path": p, "ok": True, "note": "已删除"})
        except (OSError, PermissionError) as e:
            out.append({"path": p, "ok": False, "note": "失败：%s" % str(e)[:50]})
    return out


def reg_delete_tree(hive, sub):
    """递归删除整棵子树，返回删掉的键数。
    ⚠️ 危险操作：只给「清掉本软件自己造的测试键」这类用途。

    """
    root = _HIVE_KEYS.get(hive) if winreg else None
    if root is None or not sub:
        return 0
    n = 0
    for s in _subkeys(hive, sub, cap=5000):
        n += reg_delete_tree(hive, sub + "\\" + s)
    try:
        winreg.DeleteKey(root, sub)
        n += 1
    except OSError:
        pass
    return n


def registry_issue_clean(items, stamp=None):
    """清理选中的无效注册表项：**先备份 → 再删 → 回读复核**，逐条如实报告。

    `reason` 标明未处理的原因（界面按它汇总成一句人话，不再把内部错误堆给用户）：
      ""          已清理
      "gone"      扫描后已不存在（无需处理）
      "protected" 受系统保护（TrustedInstaller 保护，管理员也无权删除）→ 动手前就跳过
      "no_admin"  当前不是管理员，需要提权
      "backup"    备份失败（安全起见未删除）
      "delete"    删除失败
      "other"     其它（不支持的 hive / 空路径 / 异常）
    """
    stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
    out = []
    _adm = is_admin()
    for it in items or []:
        hive, path = it.get("hive"), (it.get("path") or "")
        value = it.get("value")
        rec = {"kind": it.get("kind"), "why": it.get("why"),
               "hive": hive, "path": path, "value": value, "ok": False,
               "note": "", "reason": ""}
        if hive not in ("HKLM", "HKCU", "HKCR") or not path:
            rec["note"] = "拒绝（不受支持的 hive 或空路径）"
            rec["reason"] = "other"
            out.append(rec)
            continue
        sub = path.lstrip("\\")           # 扫描器给的 HKCR path 带前导 "\"
        # 动手前先探测写权限：受系统保护 / 缺管理员权限的项直接跳过并说明原因，
        # 不再走「备份成功 → 删除失败」让用户以为功能坏了。
        can = reg_can_write(hive, sub, value or "")
        if can == "missing":
            rec["note"] = "已不存在（无需处理）"
            rec["reason"] = "gone"
            out.append(rec)
            continue
        if can == "denied":
            if _adm:
                rec["note"] = "受系统保护（无写入权限），已跳过"
                rec["reason"] = "protected"
            else:
                rec["note"] = "需要管理员权限，已跳过"
                rec["reason"] = "no_admin"
            out.append(rec)
            continue
        bk = _reg_backup(hive, sub, stamp)          # 备份失败就不删
        if not bk:
            rec["note"] = "备份失败（安全起见未删除）"
            rec["reason"] = "backup"
            out.append(rec)
            continue
        rec["backup"] = bk
        try:
            ok = reg_delete(hive + "\\" + sub, value)
        except Exception as e:
            rec["note"] = "删除异常：%s" % str(e)[:60]
            rec["reason"] = "delete"
            out.append(rec)
            continue
        if not ok:
            rec["note"] = "删除失败"
            rec["reason"] = "delete"
            out.append(rec)
            continue
        # 回读复核：值/键真的没了吗
        ex, _t, _d = reg_read(hive + "\\" + sub, value if value else "")
        if value and ex:
            rec["note"] = "复核失败：值仍存在"
            rec["reason"] = "delete"
            out.append(rec)
            continue
        rec["ok"] = True
        rec["note"] = "已删除（备份 %s）" % os.path.basename(bk)
        out.append(rec)
    return out


# ---- 着色器缓存清理（#14）-----------------------------------------------
# 显卡着色器缓存是可再生缓存：删掉后首次进游戏 / 程序会重新编译（可能短暂卡顿），
# 但**直接删除安全**，无需回收站或备份。目标目录「存在才算」，不存在就在 UI 说明
# 「本机未找到」。只删目录里的文件 / 子目录内容，**不删目录本身**。
SHADER_CACHE_DIRS = (
    ("NVIDIA DXCache", r"%LOCALAPPDATA%\NVIDIA\DXCache"),
    ("NVIDIA GLCache", r"%LOCALAPPDATA%\NVIDIA\GLCache"),
    ("AMD DxCache", r"%LOCALAPPDATA%\AMD\DxCache"),
    ("DirectX 着色器缓存", r"%LOCALAPPDATA%\D3DSCache"),
    ("AMD DxcCache", r"%LOCALAPPDATA%\AMD\DxcCache"),
)


def shader_cache_scan():
    """统计各着色器缓存目录大小（存在才算，用 os.scandir 递归）。

    Returns:
        dict: ``{"items": [{label, path, exists, size, files}],
                 "total_size": int, "total_files": int}``
    """
    items = []
    total_size = total_files = 0
    for label, tmpl in SHADER_CACHE_DIRS:
        p = os.path.expandvars(tmpl)
        exists = os.path.isdir(p)
        size = files = 0
        if exists:
            size, files = dir_size(p)
        items.append({"label": label, "path": p, "exists": exists,
                      "size": size, "files": files})
        total_size += size
        total_files += files
    return {"items": items, "total_size": total_size, "total_files": total_files}


def shader_cache_clean(paths=None):
    """清空着色器缓存目录内容（只删里面的文件 / 子目录，不删目录本身）。

    Args:
        paths: 要清理的目录列表；None 表示用默认 SHADER_CACHE_DIRS 全部目标。

    Returns:
        dict: ``{"freed": int, "removed_files": int, "errors": [str, ...]}``。
        失败项逐条报，不中断其余目录。
    """
    if paths is None:
        paths = [os.path.expandvars(t) for _l, t in SHADER_CACHE_DIRS]
    freed = 0
    removed_files = 0
    errors = []
    for p in paths or []:
        if not p or not os.path.isdir(p):
            continue
        try:
            with os.scandir(p) as it:
                entries = list(it)
        except OSError as e:
            errors.append("%s：%s" % (p, e.strerror or e))
            continue
        for e in entries:
            full = e.path
            try:
                if e.is_dir(follow_symlinks=False):
                    sz, n = dir_size(full)       # 删之前先拿到字节数
                    shutil.rmtree(full)          # 先删，成功后再计入已释放（防虚报）
                    freed += sz
                    removed_files += n
                else:
                    st = e.stat(follow_symlinks=False)
                    os.remove(full)              # 先删，成功后再计入已释放
                    freed += st.st_size
                    removed_files += 1
            except OSError as ex:
                errors.append("%s：%s" % (full, ex.strerror or ex))
    return {"freed": freed, "removed_files": removed_files, "errors": errors}


