# -*- coding: utf-8 -*-
"""系统修复扩展：R30 文件关联 / R31 PATH / R32 chkdsk 只读 / R38 WinRE。

写操作前备份快照 / 写明原值，写后回读；可撤销项记入撤销中心（sysfix 批次）。
"""

import ctypes
import json
import os
import subprocess
import time
import winreg

from services._win import DATA_ROOT, is_admin, log_write, ps

_CORE_ASSOC = {".exe": "exefile", ".lnk": "lnkfile"}
_COMMON_EXTS = [".txt", ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".pdf",
                ".mp3", ".mp4", ".zip", ".rar", ".7z", ".html", ".htm",
                ".docx", ".xlsx", ".pptx", ".json", ".bat", ".cmd", ".reg"]
_REG_TYP = {1: "REG_SZ", 2: "REG_EXPAND_SZ", 7: "REG_MULTI_SZ"}
_BK_DIR = os.path.join(DATA_ROOT, "backup", "sysfix")


def _log(text):
    try:
        log_write("operation", text)
    except Exception:
        pass


def _ps_json(script, timeout=60):
    rc, txt = ps(script, timeout=timeout)
    s = (txt or "").strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j <= i:
        return None, s
    try:
        return json.loads(s[i:j + 1]), s
    except ValueError:
        return None, s


def _record_undo(title, items, detail=""):
    if not items:
        return ""
    try:
        from services import history as _H
        b = _H.record("sysfix", title, source="系统修复", detail=detail,
                      items=items, ok=len(items),
                      note="撤销会恢复修复前的原值")
        return str((b or {}).get("id") or "")
    except Exception:
        return ""


def _write_backup(prefix, data):
    try:
        os.makedirs(_BK_DIR, exist_ok=True)
        p = os.path.join(_BK_DIR, "%s_%s.json" % (prefix, time.strftime("%Y%m%d_%H%M%S")))
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        return p
    except OSError:
        return ""


# ================= R30 文件关联修复 =================
def _reg_default(hive, sub):
    """读注册表键默认值 → (key_exists, value)。"""
    try:
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ) as k:
            try:
                v, _t = winreg.QueryValueEx(k, "")
                return True, str(v or "")
            except FileNotFoundError:
                return True, ""
    except OSError:
        return False, ""


def _del_key_tree(hive, sub):
    """递归删除注册表键；返回 (ok, err)。"""
    try:
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    child = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _del_key_tree(hive, sub + "\\" + child)
        winreg.DeleteKey(hive, sub)
        return True, ""
    except FileNotFoundError:
        return True, ""
    except OSError as e:
        return False, str(e)[:100]


def _userchoice_path(ext):
    return (r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\%s\UserChoice"
            % ext)


def _assoc_problems():
    problems = []
    for ext, want in _CORE_ASSOC.items():
        ex, cur = _reg_default(winreg.HKEY_CLASSES_ROOT, ext)
        if (not ex) or cur.strip().lower() != want:
            problems.append({"kind": "core", "ext": ext, "cur": cur, "want": want,
                             "name": "%s 默认关联（当前 %s，应为 %s）"
                                     % (ext, cur or "未设置", want)})
    for ext in _COMMON_EXTS:
        progid = ""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _userchoice_path(ext),
                                0, winreg.KEY_READ) as k:
                progid, _t = winreg.QueryValueEx(k, "ProgId")
        except OSError:
            continue
        progid = str(progid or "").strip()
        if not progid:
            continue
        ok = False
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid, 0, winreg.KEY_READ):
                ok = True
        except OSError:
            ok = False
        if not ok:
            problems.append({"kind": "userchoice", "ext": ext, "progid": progid,
                             "name": "%s 的打开方式 %s 已失效（ProgID 未注册）"
                                     % (ext, progid)})
    return problems


def scan_file_assoc():
    """R30（只读）：检查 .exe/.lnk 默认关联与常见扩展的失效 UserChoice。"""
    try:
        problems = _assoc_problems()
    except Exception as e:
        return {"ok": False, "problems": [], "note": "扫描失败：%s" % str(e)[:100]}
    note = ("发现 %d 个文件关联问题" % len(problems)) if problems else "未发现损坏的文件关联"
    return {"ok": True, "problems": problems, "note": note}


def fix_file_assoc():
    """R30：修复 .exe/.lnk 默认关联；清理失效 UserChoice（改前 JSON 备份 + 可撤销）。

    返回 {ok, note, steps, undo_id, backup, changed}。
    """
    if not is_admin():
        return {"ok": False, "note": "需要管理员权限", "steps": [], "undo_id": "",
                "backup": "", "changed": 0}
    problems = _assoc_problems()
    if not problems:
        return {"ok": True, "note": "未发现损坏的文件关联，无需修复", "steps": [],
                "undo_id": "", "backup": "", "changed": 0}
    backup_path = _write_backup("assoc", {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "problems": problems,
    })
    steps, undo_items, changed = [], [], 0
    for p in problems:
        kind, ext = p["kind"], p["ext"]
        if kind == "core":
            want = p["want"]
            ex, cur = _reg_default(winreg.HKEY_CLASSES_ROOT, ext)
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ext, 0,
                                    winreg.KEY_SET_VALUE) as k:
                    winreg.SetValueEx(k, "", 0, winreg.REG_SZ, want)
            except OSError as e:
                steps.append({"name": "修复 %s" % ext, "ok": False,
                              "note": "写入失败：%s" % str(e)[:80]})
                continue
            _ex2, after = _reg_default(winreg.HKEY_CLASSES_ROOT, ext)
            ok = after.strip().lower() == want.lower()
            steps.append({"name": "修复 %s" % ext, "ok": ok,
                          "note": ("默认关联设为 %s" % want) if ok
                                  else ("回读不一致：%s" % (after or "空"))})
            if ok:
                changed += 1
                undo_items.append({
                    "label": "%s 默认关联恢复为 %s" % (ext, cur or "空"),
                    "undo": {"type": "reg_snapshot", "key": "HKCR\\" + ext,
                             "value": "", "existed": bool(ex),
                             "reg_type": "REG_SZ", "data": cur}})
        elif kind == "userchoice":
            ok, err = _del_key_tree(winreg.HKEY_CURRENT_USER, _userchoice_path(ext))
            # 删不掉（Windows 对 UserChoice 有保护）时如实报
            steps.append({"name": "清理 %s 失效打开方式" % ext, "ok": ok,
                          "note": ("已移除失效的 UserChoice（回落默认/重新选择）" if ok
                                   else "删除失败（系统保护）：%s" % (err or "访问被拒绝"))})
            if ok:
                changed += 1
                undo_items.append({
                    "label": "%s 的 UserChoice.ProgId 恢复为 %s" % (ext, p["progid"]),
                    "undo": {"type": "reg_snapshot",
                             "key": "HKCU\\" + _userchoice_path(ext),
                             "value": "ProgId", "existed": True,
                             "reg_type": "REG_SZ", "data": p["progid"]}})
    ok_all = all(s["ok"] for s in steps)
    undo_id = _record_undo("文件关联修复", undo_items,
                           "修复 .exe/.lnk 默认关联 / 清理失效 UserChoice")
    note = ("已修复 %d 个关联问题%s" % (changed, "（注销或重启后完全生效）" if changed else ""))
    _log("文件关联修复 ok=%s changed=%d" % (ok_all, changed))
    return {"ok": ok_all, "note": note, "steps": steps, "undo_id": undo_id,
            "backup": backup_path, "changed": changed}


# ================= R31 PATH 环境变量体检修复 =================
_USER_ENV = r"Environment"
_MACH_ENV = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"


def _read_path_value(hive, sub):
    try:
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ) as k:
            v, t = winreg.QueryValueEx(k, "Path")
        return str(v or ""), int(t)
    except OSError:
        return None, None


def _analyze_path(raw):
    parts = (raw or "").split(";")
    entries, bad = [], []
    seen = {}
    for i, p in enumerate(parts):
        t = p.strip()
        issues = []
        if not t:
            issues.append("空项")
        else:
            key = t.rstrip("\\").lower()
            if key in seen:
                issues.append("重复（同第 %d 项）" % (seen[key] + 1))
            else:
                seen[key] = i
            exp = os.path.expandvars(t.strip('"'))
            if "%" not in exp and not os.path.exists(exp):
                issues.append("路径不存在")
        entries.append({"index": i, "text": p, "issues": issues})
        if issues:
            bad.append(i)
    return entries, bad


def scan_path_env():
    """R31（只读）：体检用户 / 系统 PATH 的空项、重复项、失效路径。"""
    out = {"ok": True, "user": None, "machine": None}
    issues_total = 0
    for key, hive, sub in (("user", winreg.HKEY_CURRENT_USER, _USER_ENV),
                           ("machine", winreg.HKEY_LOCAL_MACHINE, _MACH_ENV)):
        raw, typ = _read_path_value(hive, sub)
        if raw is None:
            out[key] = {"exists": False, "raw": "", "entries": [], "bad": [], "issues": 0}
            continue
        entries, bad = _analyze_path(raw)
        out[key] = {"exists": True, "raw": raw, "entries": entries, "bad": bad,
                    "issues": len(bad), "reg_type": _REG_TYP.get(typ, "REG_EXPAND_SZ")}
        issues_total += len(bad)
    out["note"] = ("发现 %d 项 PATH 问题（用户 PATH %d、系统 PATH %d）" % (
        issues_total, out["user"]["issues"], out["machine"]["issues"])
        if issues_total else "PATH 没有发现问题")
    return out


def _broadcast_env_change():
    """通知已运行的程序环境变量变化（失败忽略；新开进程本来就拿新值）。"""
    try:
        fn = ctypes.windll.user32.SendMessageTimeoutW
        fn.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t,
                       ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint,
                       ctypes.POINTER(ctypes.c_size_t)]
        fn.restype = ctypes.c_ssize_t
        res = ctypes.c_size_t(0)
        fn(0xFFFF, 0x001A, 0, "Environment", 0x0002, 2000, ctypes.byref(res))
    except Exception:
        pass


def fix_path_env():
    """R31：清理用户 / 系统 PATH 中的空项、重复项与失效路径。

    写前 JSON 备份 + 撤销中心记录原值；写后回读校验；
    返回 {ok, note, steps, undo_id, backup, changed}。
    """
    if not is_admin():
        return {"ok": False, "note": "需要管理员权限", "steps": [], "undo_id": "",
                "backup": "", "changed": 0}
    sc = scan_path_env()
    if not sc.get("ok"):
        return {"ok": False, "note": sc.get("note") or "扫描失败", "steps": [],
                "undo_id": "", "backup": "", "changed": 0}
    todo = []
    for scope, hive, sub in (("user", winreg.HKEY_CURRENT_USER, _USER_ENV),
                             ("machine", winreg.HKEY_LOCAL_MACHINE, _MACH_ENV)):
        d = sc.get(scope) or {}
        if d.get("exists") and d.get("bad"):
            bad = set(d["bad"])
            kept = [e["text"] for e in d["entries"] if e["index"] not in bad]
            todo.append((scope, hive, sub, d, ";".join(kept)))
    if not todo:
        return {"ok": True, "note": "PATH 没有需要清理的问题", "steps": [],
                "undo_id": "", "backup": "", "changed": 0}
    backup_path = _write_backup("path", {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "user_before": (sc.get("user") or {}).get("raw", ""),
        "machine_before": (sc.get("machine") or {}).get("raw", ""),
    })
    steps, undo_items, changed = [], [], 0
    for scope, hive, sub, d, newval in todo:
        label = "用户 PATH" if scope == "user" else "系统 PATH"
        before = d["raw"]
        typ_name = d.get("reg_type") or "REG_EXPAND_SZ"
        typ = winreg.REG_EXPAND_SZ if typ_name == "REG_EXPAND_SZ" else winreg.REG_SZ
        try:
            with winreg.OpenKey(hive, sub, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "Path", 0, typ, newval)
        except OSError as e:
            steps.append({"name": "清理 " + label, "ok": False,
                          "note": "写入失败：%s" % str(e)[:90]})
            continue
        after, _t = _read_path_value(hive, sub)
        ok = (after == newval)
        n_removed = len(d["bad"])
        steps.append({"name": "清理 " + label, "ok": ok,
                      "note": ("移除 %d 个无效/重复项（%d → %d 项）"
                               % (n_removed, len(d["entries"]),
                                  len(newval.split(";")) if newval else 0))
                              if ok else "回读不一致（写入后仍有多余项）"})
        if ok:
            changed += 1
            key = ("HKCU\\" + _USER_ENV) if scope == "user" else ("HKLM\\" + _MACH_ENV)
            undo_items.append({
                "label": "%s 恢复原值" % label,
                "undo": {"type": "reg_snapshot", "key": key, "value": "Path",
                         "existed": True, "reg_type": typ_name, "data": before}})
    if changed:
        _broadcast_env_change()
    undo_id = _record_undo("PATH 环境变量修复", undo_items,
                           "清理 PATH 中的空项 / 重复项 / 失效路径")
    ok_all = all(s["ok"] for s in steps) and bool(steps)
    note = ("已清理 %d 处 PATH（%s 生效）" % (changed, "新开程序" if changed else "无变更"))
    _log("PATH 修复 ok=%s changed=%d" % (ok_all, changed))
    return {"ok": ok_all, "note": note, "steps": steps, "undo_id": undo_id,
            "backup": backup_path, "changed": changed}


# ================= R32 磁盘错误只读检查（chkdsk /scan） =================
def chkdsk_scan():
    """R32（只读）：`chkdsk C: /scan` 扫描文件系统问题（不加 /f，不写盘）。"""
    if not is_admin():
        return {"ok": False, "clean": None, "note": "需要管理员权限（chkdsk /scan 需要管理员）",
                "tail": "", "rc": -1, "drive": ""}
    drive = (os.environ.get("SystemDrive") or "C:").rstrip("\\") + ":"
    t0 = time.time()
    try:
        r = subprocess.run(["chkdsk", drive, "/scan"], capture_output=True, text=True,
                           encoding="mbcs", errors="replace", timeout=1800,
                           creationflags=0x08000000)
        rc = r.returncode
        txt = ((r.stdout or "") + (r.stderr or "")).strip()
    except subprocess.TimeoutExpired:
        return {"ok": False, "clean": None, "note": "chkdsk /scan 超时（超过 30 分钟）",
                "tail": "", "rc": -1, "drive": drive}
    except Exception as e:
        return {"ok": False, "clean": None, "note": "chkdsk 执行失败：%s" % str(e)[:120],
                "tail": "", "rc": -1, "drive": drive}
    low = txt.lower()
    clean = None
    if any(k in txt for k in ("没有发现问题", "未发现问题", "无需进一步操作",
                              "did not find any problems", "no problems found")):
        clean = True
    elif any(k in txt for k in ("发现", "发现问题", "found problems", "errors found")):
        clean = False
    if clean is True:
        note = "文件系统干净：未发现问题"
    elif clean is False:
        note = "发现文件系统问题（只读扫描，未自动修复；可查看输出或运行 chkdsk /f）"
    else:
        note = ("扫描完成（返回码 %d），未能自动判定结果，请查看输出" % rc
                if rc == 0 else "chkdsk 返回码 %d（请查看输出）" % rc)
    tail = "\n".join(txt.splitlines()[-30:])
    _log("chkdsk /scan %s rc=%s clean=%s %.0fs" % (drive, rc, clean, time.time() - t0))
    return {"ok": rc in (0, 1), "clean": clean, "note": note, "tail": tail,
            "rc": rc, "drive": drive, "seconds": round(time.time() - t0, 1)}


# ================= R38 WinRE 恢复环境检测 / 修复 =================
_WINRE_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{}
$w=Join-Path $env:SystemRoot 'System32\Recovery\Winre.wim'
$o.wim_exists=[bool](Test-Path -LiteralPath $w)
if($o.wim_exists){ try { $o.wim_size=[int64](Get-Item -LiteralPath $w).Length } catch {} }
$info = (& reagentc /info 2>&1 | Out-String)
$o.info=$info
$low=$info.ToLower()
$o.enabled = [bool]($low -match 'enabled|已启用')
$o.disabled = [bool]($low -match 'disabled|已禁用')
$o | ConvertTo-Json -Depth 4 -Compress
"""

_WINRE_ENABLE_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$out = (& reagentc /enable 2>&1 | Out-String)
$rc = $LASTEXITCODE
$info = (& reagentc /info 2>&1 | Out-String)
$low = $info.ToLower()
$o=@{rc=[int]$rc; out=$out; info=$info; enabled=[bool]($low -match 'enabled|已启用')}
$o | ConvertTo-Json -Depth 4 -Compress
"""


def scan_winre():
    """R38（只读）：检查 Winre.wim 与 reagentc 状态。"""
    obj, raw = _ps_json(_WINRE_PS, timeout=60)
    if not isinstance(obj, dict):
        return {"ok": False, "enabled": None, "wim_exists": False, "info": "",
                "note": "读取 WinRE 状态失败：%s" % (raw or "")[:120]}
    enabled = bool(obj.get("enabled"))
    wim = bool(obj.get("wim_exists"))
    if enabled:
        note = "WinRE 已启用"
    elif not wim:
        note = "Winre.wim 不存在（WinRE 不可用，需 ISO 就地修复或从恢复分区回填）"
    else:
        note = "WinRE 未启用（Winre.wim 存在，可尝试 reagentc /enable）"
    return {"ok": True, "enabled": enabled, "wim_exists": wim,
            "wim_size": int(obj.get("wim_size") or 0), "info": obj.get("info") or "",
            "note": note}


def fix_winre():
    """R38：WinRE 未启用时执行 `reagentc /enable`，写后回读状态。"""
    if not is_admin():
        return {"ok": False, "note": "需要管理员权限", "steps": []}
    sc = scan_winre()
    if not sc.get("ok"):
        return {"ok": False, "note": sc.get("note") or "检测失败", "steps": []}
    if sc.get("enabled"):
        return {"ok": True, "note": "WinRE 已是启用状态，无需修复", "steps": []}
    if not sc.get("wim_exists"):
        return {"ok": False,
                "note": "Winre.wim 不存在（C:\\Windows\\System32\\Recovery\\Winre.wim）→ "
                        "无法执行 reagentc /enable；请用同版本 ISO 就地修复，"
                        "或从恢复分区回填 Winre.wim 后再试。",
                "steps": [{"name": "检测 Winre.wim", "ok": False, "note": "不存在"}]}
    obj, raw = _ps_json(_WINRE_ENABLE_PS, timeout=120)
    steps = []
    if isinstance(obj, dict):
        out_tail = " ".join((obj.get("out") or "").split())[:160]
        steps.append({"name": "执行 reagentc /enable", "ok": int(obj.get("rc") or 0) == 0,
                      "note": ("返回码 %s%s" % (obj.get("rc"), ("：" + out_tail) if out_tail else ""))})
    else:
        steps.append({"name": "执行 reagentc /enable", "ok": False,
                      "note": "没有返回可解析结果：%s" % (raw or "")[:100]})
    sc2 = scan_winre()
    ok = bool(sc2.get("enabled"))
    steps.append({"name": "回读 WinRE 状态", "ok": ok, "note": sc2.get("note") or ""})
    note = "WinRE 已启用（reagentc /enable 成功）" if ok else (
        "reagentc /enable 未成功；常见原因：Winre.wim 缺失/恢复分区异常，需 ISO 就地修复")
    _log("WinRE 修复 ok=%s" % ok)
    return {"ok": ok, "note": note, "steps": steps}
