# -*- coding: utf-8 -*-
"""病毒排查「一键止血」：只拆自启入口，可逆、先备份。

安全边界（与只读取证分开一个模块，virusscan.py 仍保持完全只读）：
  · 只处理自启入口：Run/RunOnce 注册表值、计划任务禁用、启动文件夹文件移入
    隔离区、服务/驱动改为禁用启动、Winlogon / AppInit_DLLs / IFEO 关键项恢复；
  · 不删除可疑文件、不结束进程、不碰 WMI 订阅（提示按报告手工处置）；
  · 每项改动前先把原始状态写入 state/virus_contain_snapshot.json，写不进去就
    不执行改动；
  · 引导 / 系统启动驱动（Start 0/1）与系统关键服务（CRITICAL_SERVICES）拒绝
    自动停用，避免把系统搞砖；
  · 每步改完都回读核对，只报实际生效的结果；「恢复止血」按快照原样还原。
"""
import json
import os
import re
import shutil
import time

try:
    import winreg
except ImportError:                      # 非 Windows 环境仅用于 import 兜底
    winreg = None

from services._win import DATA, is_admin, ps, run
from services.software import service_state
from services.sysctl import _task_split, set_task

SNAP_FILE = os.path.join(DATA, "virus_contain_snapshot.json")
QUAR_ROOT = os.path.join(DATA, "virus_quarantine")

_START_TEXT = {0: "引导启动", 1: "系统启动", 2: "自动", 3: "手动", 4: "已禁用"}
_START_ARG = {0: "boot", 1: "system", 2: "auto", 3: "demand", 4: "disabled"}

PREFIX_TASK = "计划任务："
PREFIX_STARTUP = "启动文件夹："
PREFIX_SVC = "服务："
PREFIX_DRV = "驱动："


def _critical_services():
    try:
        from services.gpu import CRITICAL_SERVICES
        return CRITICAL_SERVICES
    except Exception:
        return frozenset()


# ------------------------------------------------------------------ 注册表小工具

def _reg_root(hive):
    if winreg is None:
        return None
    h = str(hive or "").upper()
    if h == "HKLM":
        return winreg.HKEY_LOCAL_MACHINE
    if h == "HKCU":
        return winreg.HKEY_CURRENT_USER
    return None


def _reg_read_ex(hive, sub, name):
    """读 (data, type)；不存在 / 读失败返回 None。"""
    root = _reg_root(hive)
    if root is None:
        return None
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
            data, typ = winreg.QueryValueEx(k, name)
            return data, typ
    except (OSError, ValueError, TypeError):
        return None


def _reg_delete_value(hive, sub, name):
    root = _reg_root(hive)
    if root is None:
        return False
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
        return True
    except OSError:
        return False


def _reg_write_value(hive, sub, name, typ, data):
    root = _reg_root(hive)
    if root is None:
        return False
    try:
        with winreg.CreateKeyEx(root, sub, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, int(typ), data)
        return True
    except (OSError, ValueError, TypeError):
        return False


# ------------------------------------------------------------------ 解析 ref → 操作

def _parse_loc_reg(loc):
    """'HKLM\\SUB\\VALUE' → (hive, sub, value)；解析失败 None。"""
    s = str(loc or "").strip()
    parts = s.split("\\")
    if len(parts) < 3:
        return None
    hive = parts[0].upper()
    if hive not in ("HKLM", "HKCU"):
        return None
    return hive, "\\".join(parts[1:-1]), parts[-1]


def _spec(ref):
    """把一个自启引用转成可执行规格。

    返回 {"type": run|task|startup|svc|reg|manual, "target": 展示文案,
          "action": 一句话动作, "reason": 不支持时的原因, ...}
    """
    kind = str(ref.get("kind") or "")
    ch = str(ref.get("channel") or "")
    loc = str(ref.get("loc") or "")
    name = str(ref.get("name") or "")
    if not kind:
        # 兼容没有 kind 的旧结果：按通道名推断
        if ch.startswith("计划任务"):
            kind = "task"
        elif ch.startswith("启动文件夹"):
            kind = "startup"
        elif ch.startswith("Run"):
            kind = "run"
        elif ch == "服务":
            kind = "service"
        elif ch == "驱动":
            kind = "driver"
        elif ch.startswith("WMI"):
            kind = "wmi"
        elif "注册表" in ch or "IFEO" in ch:
            kind = "reg"

    if kind == "run":
        if not loc.endswith("\\" + name):
            return {"type": "manual", "target": loc or name,
                    "reason": "无法解析 Run 值位置"}
        prefix = loc[: -(len(name) + 1)]
        if "\\" not in prefix:
            return {"type": "manual", "target": loc, "reason": "无法解析 Run 值位置"}
        hive, sub = prefix.split("\\", 1)
        return {"type": "run", "target": "%s\\%s\\%s" % (hive, sub, name),
                "action": "删除 Run 值（先备份原数据）",
                "hive": hive.upper(), "sub": sub, "name": name}

    if kind == "task":
        full = loc[len(PREFIX_TASK):] if loc.startswith(PREFIX_TASK) else loc
        full = full.strip()
        path, tname = _task_split(full)
        if not tname:
            return {"type": "manual", "target": full or name, "reason": "任务名无效"}
        return {"type": "task", "target": full, "action": "禁用计划任务",
                "full": full, "task_path": path, "task_name": tname}

    if kind == "startup":
        p = loc[len(PREFIX_STARTUP):] if loc.startswith(PREFIX_STARTUP) else loc
        p = p.strip()
        if not p or not os.path.exists(p):
            return {"type": "manual", "target": p or name,
                    "reason": "启动文件夹文件不存在或无法解析"}
        return {"type": "startup", "target": p,
                "action": "移入隔离区（不删除，可还原）", "path": p}

    if kind in ("service", "driver"):
        svc = name.strip()
        if not svc:
            return {"type": "manual", "target": loc or kind, "reason": "缺少服务名"}
        return {"type": "svc", "target": "%s：%s" % ("服务" if kind == "service"
                                                    else "驱动", svc),
                "action": "禁用启动（停用自动启动，可还原）", "svc": svc,
                "is_driver": kind == "driver"}

    if kind in ("reg", "registry"):
        pr = _parse_loc_reg(loc)
        if pr is None:
            return {"type": "manual", "target": loc or name,
                    "reason": "无法解析注册表位置"}
        hive, sub, vname = pr
        low = vname.lower()
        if low == "debugger":
            act = "删除 IFEO Debugger 劫持值（先备份）"
            mode = "delete"
        elif low == "appinit_dlls":
            act = "清空 AppInit_DLLs（先备份原值）"
            mode = "delete"
        elif low == "shell":
            act = "Winlogon Shell 恢复为 explorer.exe（先备份原值）"
            mode = "default_shell"
        elif low == "userinit":
            act = "Winlogon Userinit 恢复为系统默认（先备份原值）"
            mode = "default_userinit"
        else:
            return {"type": "manual", "target": loc,
                    "reason": "该注册表项暂不支持自动处置"}
        return {"type": "reg", "target": loc, "action": act, "mode": mode,
                "hive": hive, "sub": sub, "name": vname}

    if kind == "wmi":
        return {"type": "manual", "target": loc or name,
                "reason": "WMI 永久订阅需按报告手工移除"}
    return {"type": "manual", "target": loc or name,
            "reason": "暂不支持的自启通道"}


def _needs_admin(spec):
    t = spec.get("type")
    if t in ("task", "svc"):
        return True
    if t == "run":
        return spec.get("hive") == "HKLM"
    if t == "reg":
        return spec.get("hive") == "HKLM"
    if t == "startup":
        p = os.path.normcase(str(spec.get("path") or ""))
        pd = os.path.normcase(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
        return p.startswith(pd.rstrip("\\") + "\\")
    return False


def plan_findings(findings):
    """给界面/确认框用的止血计划（只读，不改系统）。

    返回列表：[{"finding": 名称, "path": 路径,
                "ops": [{"target", "action", "supported", "reason", "need_admin"}]}]
    """
    out = []
    for f in findings or []:
        ops = []
        seen = set()
        for ref in f.get("refs") or []:
            sp = _spec(ref)
            key = (sp.get("type"), sp.get("target"))
            if key in seen:
                continue
            seen.add(key)
            if sp.get("type") == "manual":
                ops.append({"target": sp.get("target") or "",
                            "action": "", "supported": False,
                            "reason": sp.get("reason") or "不支持",
                            "need_admin": False})
            else:
                ops.append({"target": sp.get("target") or "",
                            "action": sp.get("action") or "",
                            "supported": True, "reason": "",
                            "need_admin": _needs_admin(sp)})
        out.append({"finding": f.get("name") or "", "path": f.get("path") or "",
                    "ops": ops})
    return out


# ------------------------------------------------------------------ 快照

def _snap_load():
    try:
        with open(SNAP_FILE, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and isinstance(d.get("entries"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"entries": []}


def _snap_save(d):
    try:
        os.makedirs(os.path.dirname(SNAP_FILE), exist_ok=True)
        tmp = SNAP_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, SNAP_FILE)
        return True
    except OSError:
        return False


def _new_id(snap):
    stamp = time.strftime("%Y%m%d_%H%M%S")
    used = {str(e.get("id")) for e in snap.get("entries") or []}
    i = 1
    while "%s-%d" % (stamp, i) in used:
        i += 1
    return "%s-%d" % (stamp, i)


def contain_list():
    """快照摘要：供界面显示「已止血 N 项 / 可恢复」。"""
    snap = _snap_load()
    entries = []
    active = 0
    for e in snap.get("entries") or []:
        done = [o for o in e.get("ops") or [] if o.get("status") == "done"]
        unrestored = [o for o in done if not o.get("restored")]
        if not e.get("restored_at"):
            active += 1
        entries.append({
            "id": e.get("id") or "",
            "at": e.get("at") or "",
            "finding": e.get("finding") or "",
            "path": e.get("path") or "",
            "n_ops": len(e.get("ops") or []),
            "n_done": len(done),
            "n_unrestored": len(unrestored),
            "restored": bool(e.get("restored_at")),
            "restored_at": e.get("restored_at") or "",
        })
    return {"active": active, "entries": entries}


# ------------------------------------------------------------------ 单个操作：执行与还原

def _capture_backup(sp):
    """执行前抓原始状态，写入 op 记录；失败返回 (None, why)。"""
    t = sp["type"]
    if t == "run":
        cur = _reg_read_ex(sp["hive"], sp["sub"], sp["name"])
        if cur is None:
            return None, "Run 值已不存在（可能已被删除）"
        data, typ = cur
        return {"data": data, "typ": int(typ)}, ""
    if t == "task":
        full = sp["full"]
        return {"full": full, "task_path": sp["task_path"],
                "task_name": sp["task_name"], "was_enabled": True}, ""
    if t == "startup":
        p = sp["path"]
        try:
            sz = os.path.getsize(p)
        except OSError as e:
            return None, "读取启动项失败：%s" % e
        return {"path": p, "size": int(sz)}, ""
    if t == "svc":
        svc = sp["svc"]
        sub = "SYSTEM\\CurrentControlSet\\Services\\%s" % svc
        ex_s = _reg_read_ex("HKLM", sub, "Start")
        if ex_s is None:
            return None, "服务不存在（未安装或已卸载）"
        start = int(ex_s[0])
        dl = _reg_read_ex("HKLM", sub, "DelayedAutoStart")
        return {"svc": svc, "start": start,
                "delayed": bool(dl and dl[0]),
                "running": service_state(svc) == 4}, ""
    if t == "reg":
        cur = _reg_read_ex(sp["hive"], sp["sub"], sp["name"])
        if cur is None:
            return None, "注册表值不存在（可能已被清除）"
        data, typ = cur
        return {"data": data, "typ": int(typ)}, ""
    return None, "未知操作类型"


def _do_op(sp, bk):
    """执行单个止血动作，返回 (ok, note, extra)。改完回读核对。"""
    t = sp["type"]
    if t == "run":
        hive, sub, name = sp["hive"], sp["sub"], sp["name"]
        if not _reg_delete_value(hive, sub, name):
            return False, "删除 Run 值失败（权限不足或被保护）", {}
        left = _reg_read_ex(hive, sub, name)
        if left is not None:
            return False, "删除后回读仍存在", {}
        return True, "已删除 Run 值（原数据已备份）", {}

    if t == "task":
        full = sp["full"]
        # 先导出 XML 备份（尽力而为，失败不阻塞禁用）
        xml = ""
        try:
            stamp = time.strftime("%Y%m%d_%H%M%S")
            safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", full)[:80] or "task"
            qdir = os.path.join(QUAR_ROOT, stamp)
            os.makedirs(qdir, exist_ok=True)
            xml = os.path.join(qdir, "%s.xml" % safe)
            script = (
                "$ErrorActionPreference='Stop';"
                "try { Export-ScheduledTask -TaskName '%s' -TaskPath '%s' "
                "| Out-File -Encoding utf8 '%s'; 'WTB_OK' } "
                "catch { 'WTB_ERR ' + $_.Exception.Message }"
                % (sp["task_name"].replace("'", "''"),
                   sp["task_path"].replace("'", "''"),
                   xml.replace("'", "''")))
            _rc, out = ps(script, timeout=60)
            if "WTB_OK" not in (out or ""):
                xml = ""
        except Exception:
            xml = ""
        ok, msg = set_task(full, False)
        if not ok:
            return False, "禁用计划任务失败：%s" % (msg or "未知原因"), {}
        note = "已禁用计划任务"
        if xml and os.path.exists(xml):
            note += "（XML 备份 %s）" % os.path.basename(xml)
        return True, note, {"xml": xml if xml and os.path.exists(xml) else ""}

    if t == "startup":
        p = sp["path"]
        stamp = time.strftime("%Y%m%d_%H%M%S")
        qdir = os.path.join(QUAR_ROOT, stamp)
        base = os.path.basename(p) or "startup_item"
        dest = os.path.join(qdir, base)
        i = 1
        while os.path.exists(dest):
            dest = os.path.join(qdir, "%d_%s" % (i, base))
            i += 1
        try:
            os.makedirs(qdir, exist_ok=True)
            shutil.move(p, dest)
        except OSError as e:
            return False, "移入隔离区失败：%s" % e, {}
        if os.path.exists(p) or not os.path.exists(dest):
            return False, "移动后核对失败（原位置仍存在或隔离文件缺失）", {}
        return True, "已移入隔离区（未删除，可还原）", {"quarantine": dest}

    if t == "svc":
        svc = sp["svc"]
        if svc.lower() in _critical_services():
            return False, "系统关键服务，拒绝自动停用", {}
        start = int((bk or {}).get("start", 0))
        if start in (0, 1):
            return False, "引导 / 系统启动组件不自动停用（请走官方卸载流程）", {}
        if start == 4:
            return False, "已是禁用状态", {}
        arg = _START_ARG.get(4, "disabled")
        rc, out = run(["sc", "config", svc, "start=", arg], timeout=30)
        ex_s = _reg_read_ex("HKLM", "SYSTEM\\CurrentControlSet\\Services\\%s" % svc,
                            "Start")
        got = None if ex_s is None else int(ex_s[0])
        if got != 4:
            why = " ".join(str(out or "").split())[:120] or ("启动类型仍为 %s" % got)
            return False, "禁用启动失败：%s" % why, {}
        note = "已禁用启动"
        if (bk or {}).get("running"):
            rc2, _o2 = run(["sc", "stop", svc], timeout=45)
            st = service_state(svc)
            if st == 1 or rc2 == 0:
                note += "并已停止"
            else:
                note += "（停止未成功，重启后不再加载）"
        return True, note, {}

    if t == "reg":
        hive, sub, name, mode = sp["hive"], sp["sub"], sp["name"], sp["mode"]
        if mode in ("delete", "default_shell", "default_userinit"):
            if mode == "delete":
                if not _reg_delete_value(hive, sub, name):
                    return False, "删除注册表值失败（权限不足或被保护）", {}
                left = _reg_read_ex(hive, sub, name)
                if left is not None and str(left[0]).strip():
                    return False, "清理后回读该值仍非空", {}
                return True, "已清理（原值已备份）", {}
            if mode == "default_shell":
                want = "explorer.exe"
            else:
                want = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                    "System32", "userinit.exe") + ","
            ok = _reg_write_value(hive, sub, name, 1, want)
            if not ok:
                return False, "写入注册表失败（需要管理员权限或被保护）", {}
            cur = _reg_read_ex(hive, sub, name)
            if cur is None or str(cur[0]).strip().lower() != want.lower():
                return False, "写入后回读不一致", {}
            return True, "已恢复系统默认值（原值已备份）", {}
        return False, "不支持的注册表处理方式", {}
    return False, "未知操作类型", {}


def _restore_op(op):
    """按快照还原单个操作，返回 (ok, note)。"""
    t = op.get("op")
    bk = op.get("backup") or {}
    if t == "run":
        old = _reg_read_ex(op["hive"], op["sub"], op["name"])
        if old is not None:
            return True, "Run 值已存在，无需还原"
        ok = _reg_write_value(op["hive"], op["sub"], op["name"],
                              bk.get("typ", 1), bk.get("data", ""))
        if not ok:
            return False, "写回 Run 值失败（需要管理员权限）"
        cur = _reg_read_ex(op["hive"], op["sub"], op["name"])
        if cur is None:
            return False, "写回后回读不存在"
        return True, "已还原 Run 值"

    if t == "task":
        full = op.get("full") or bk.get("full") or ""
        ok, msg = set_task(full, True)
        if not ok:
            return False, "启用计划任务失败：%s" % (msg or "未知原因")
        return True, "已重新启用计划任务"

    if t == "startup":
        orig = op.get("path") or bk.get("path") or ""
        quar = op.get("quarantine") or ""
        if not quar or not os.path.exists(quar):
            return False, "隔离区文件不存在，无法还原"
        if os.path.exists(orig):
            return False, "原位置已存在同名文件，未覆盖"
        try:
            parent = os.path.dirname(orig)
            if parent:
                os.makedirs(parent, exist_ok=True)
            shutil.move(quar, orig)
        except OSError as e:
            return False, "移回原位置失败：%s" % e
        if not os.path.exists(orig):
            return False, "移回后核对失败"
        return True, "已移回启动文件夹"

    if t == "svc":
        svc = op.get("svc") or bk.get("svc") or ""
        want = int(bk.get("start", 3))
        arg = _START_ARG.get(want, "demand")
        if want == 2 and bk.get("delayed"):
            arg = "delayed-auto"
        run(["sc", "config", svc, "start=", arg], timeout=30)
        ex_s = _reg_read_ex("HKLM", "SYSTEM\\CurrentControlSet\\Services\\%s" % svc,
                            "Start")
        got = None if ex_s is None else int(ex_s[0])
        if got != want:
            return False, "恢复启动类型失败（当前 %s，目标 %s）" % (got, want)
        note = "已恢复启动类型「%s」" % _START_TEXT.get(want, str(want))
        if bk.get("running") and want != 4 and service_state(svc) != 4:
            rc, _o = run(["sc", "start", svc], timeout=45)
            if rc == 0 or service_state(svc) == 4:
                note += "并已启动"
        return True, note

    if t == "reg":
        hive, sub, name = op["hive"], op["sub"], op["name"]
        ok = _reg_write_value(hive, sub, name, bk.get("typ", 1), bk.get("data", ""))
        if not ok:
            return False, "写回注册表失败（需要管理员权限）"
        cur = _reg_read_ex(hive, sub, name)
        if cur is None:
            return False, "写回后回读不存在"
        return True, "已还原注册表原值"
    return False, "未知操作类型"


# ------------------------------------------------------------------ 一键止血 / 恢复

def contain_apply(findings):
    """对所选可疑项执行「拆自启」止血。

    返回 {"ok": bool, "msg": str, "results": [
            {"finding": str, "ok": bool, "done": [note], "failed": [note],
             "skipped": [note]}]}
    """
    findings = list(findings or [])
    if not findings:
        return {"ok": False, "msg": "没有选中任何可疑项", "results": []}
    snap = _snap_load()
    # 1) 先把全部待执行项的计划与原始状态收集好（备份读不到就不改）
    plans = []
    for f in findings:
        specs = []
        seen = set()
        for ref in f.get("refs") or []:
            sp = _spec(ref)
            key = (sp.get("type"), sp.get("target"))
            if key in seen:
                continue
            seen.add(key)
            specs.append(sp)
        plans.append((f, specs))
    # 2) 写快照（pending）——快照写不进去就不动系统
    entry = {"id": _new_id(snap),
             "at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "finding": "", "path": "", "ops": [], "restored_at": ""}
    snap["entries"].append(entry)
    if not _snap_save(snap):
        return {"ok": False, "msg": "原始状态快照写入失败（为安全起见不执行改动）",
                "results": []}

    results = []
    for f, specs in plans:
        res = {"finding": f.get("name") or "", "ok": True,
               "done": [], "failed": [], "skipped": []}
        for sp in specs:
            t = sp.get("type")
            if t == "manual":
                res["skipped"].append("%s：%s" % (sp.get("target") or "",
                                                 sp.get("reason") or "不支持"))
                continue
            if _needs_admin(sp) and not is_admin():
                res["failed"].append("%s：需要管理员权限（%s）"
                                     % (sp.get("target") or "", sp.get("action") or ""))
                continue
            bk, why = _capture_backup(sp)
            if bk is None:
                res["failed"].append("%s：%s" % (sp.get("target") or "", why))
                continue
            op = {"op": t, "target": sp.get("target") or "",
                  "action": sp.get("action") or "", "backup": bk,
                  "status": "pending", "note": "", "restored": False}
            for k in ("hive", "sub", "name", "mode", "full", "task_path",
                      "task_name", "path", "svc"):
                if k in sp:
                    op[k] = sp[k]
            entry["ops"].append(op)
            if not _snap_save(snap):
                res["failed"].append("%s：快照写入失败，已中止" % (sp.get("target") or ""))
                op["status"] = "aborted"
                res["ok"] = False
                break
            ok, note, extra = _do_op(sp, bk)
            if ok:
                op["status"] = "done"
                op["note"] = note
                op.update(extra or {})
                res["done"].append("%s：%s" % (sp.get("target") or "", note))
            else:
                op["status"] = "failed"
                op["note"] = note
                res["failed"].append("%s：%s" % (sp.get("target") or "", note))
        if not res["done"] and (res["failed"] or not res["skipped"]):
            res["ok"] = False
        entry["finding"] = (entry["finding"] or res["finding"]) or res["finding"] or "阳性项"
        if res["finding"] and res["finding"] not in str(entry["finding"]):
            entry["finding"] = str(entry["finding"]) + " / " + res["finding"]
        if f.get("path") and not entry["path"]:
            entry["path"] = f.get("path") or ""
        results.append(res)

    # 3) 丢弃没有真正动过任何东西的空记录
    entry["ops"] = [o for o in entry["ops"] if o.get("status") in ("done", "failed")]
    if not entry["ops"]:
        snap["entries"] = [e for e in snap["entries"] if e is not entry]
    _snap_save(snap)

    total_done = sum(len(r["done"]) for r in results)
    total_fail = sum(len(r["failed"]) for r in results)
    ok_all = total_done > 0 and total_fail == 0
    if total_done > 0:
        msg = "已拆 %d 个自启入口" % total_done
        if total_fail:
            msg += "，%d 项失败" % total_fail
        msg += "。原始状态已记录，可点「恢复止血」还原；未删除任何文件、未结束进程。"
    else:
        msg = "没有成功拆掉任何入口" + ("（%d 项失败）" % total_fail if total_fail else "")
    return {"ok": ok_all, "msg": msg, "results": results,
            "entry_id": entry.get("id") if entry["ops"] else ""}


def contain_restore(entry_id=None):
    """按快照还原（全部或指定一条）。返回 {"ok", "msg", "results": [...]}。"""
    snap = _snap_load()
    entries = snap.get("entries") or []
    todo = []
    for e in entries:
        if e.get("restored_at"):
            continue
        if entry_id and str(e.get("id")) != str(entry_id):
            continue
        todo.append(e)
    if not todo:
        return {"ok": False, "msg": "没有可恢复的止血记录", "results": []}
    results = []
    all_ok = True
    for e in todo:
        res = {"id": e.get("id"), "finding": e.get("finding") or "",
               "ok": True, "done": [], "failed": []}
        ops = [o for o in e.get("ops") or [] if o.get("status") == "done"
               and not o.get("restored")]
        for op in reversed(ops):
            ok, note = _restore_op(op)
            if ok:
                op["restored"] = True
                res["done"].append("%s：%s" % (op.get("target") or "", note))
            else:
                res["failed"].append("%s：%s" % (op.get("target") or "", note))
                res["ok"] = False
                all_ok = False
        left = [o for o in e.get("ops") or [] if o.get("status") == "done"
                and not o.get("restored")]
        if not left:
            e["restored_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        results.append(res)
    _snap_save(snap)
    done = sum(len(r["done"]) for r in results)
    fail = sum(len(r["failed"]) for r in results)
    if done:
        msg = "已还原 %d 项" % done + ("，%d 项失败" % fail if fail else "")
    else:
        msg = "还原失败（%d 项）" % fail if fail else "没有需要还原的项"
    return {"ok": bool(done) and all_ok, "msg": msg, "results": results}
