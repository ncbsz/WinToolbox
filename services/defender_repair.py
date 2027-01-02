# -*- coding: utf-8 -*-
"""Defender 完整修复（1.8 续）：把 Defender / Windows 安全中心 恢复到 Windows 默认状态。

适用：被第三方「一键关闭 / Defender Control / 精简脚本」改过之后，优化页的普通
「恢复 Defender」修不回来的情况 ——
  · `SecurityHealthService` / 安全中心 `wscsvc` 被禁用（服务键 ACL 对管理员只读）
  · `HKLM\\SOFTWARE\\Microsoft\\Windows Defender` 下残留阻断值
    （`ServiceStartStates` / `DisableAntiSpyware` / `DisableAntiVirus` /
     `Real-Time Protection\\DisableRealtimeMonitoring`）
  · 策略键残留 `DisableAntiVirus` / SmartScreen 关闭值 / 通知禁用
  · 旧工具留下的空壳 `Sense` 服务键

两步修复：
① 当前进程（管理员）能改的：策略键、普通服务 Start、计划任务；
② 被 ACL 锁住、管理员改不动的：创建一次性 SYSTEM 计划任务
   `WinToolbox.exe --defender-repair-sys <结果.json>`（跑完立即删除任务），
   由 SYSTEM 删除阻断值 + 复位服务 Start —— SYSTEM 对 Defender 键有 FullControl。
③ 回读复核并尝试启动服务；boot 驱动要开机加载 → 如实提示需重启。

只改系统默认相关的键/服务，不碰 ACL、不为用户安装任何东西。
"""
import json
import os
import subprocess
import sys
import time
import traceback

from services._win import DATA, is_admin, log_write, reg_delete, reg_read, reg_write, svc_running
from services.sysctl import _svc_set_start, _svc_start

SVC_KEY = "HKLM\\SYSTEM\\CurrentControlSet\\Services"
DEF_KEY = "SOFTWARE\\Microsoft\\Windows Defender"
RT_KEY = DEF_KEY + "\\Real-Time Protection"
POL_KEY = "SOFTWARE\\Policies\\Microsoft\\Windows Defender"
POL_RT = POL_KEY + "\\Real-Time Protection"
POL_SC = POL_KEY + "\\SmartScreen"
POL_NOTIFY = "SOFTWARE\\Policies\\Microsoft\\Windows Defender Security Center\\Notifications"

# (服务名, 默认 Start, 是否要求 DelayedAutostart=1 或 None)
SERVICE_DEFAULTS = (
    ("WinDefend", 2, None),
    ("WdNisSvc", 3, None),
    ("WdNisDrv", 3, None),
    ("WdFilter", 0, None),
    ("WdBoot", 0, None),
    ("SecurityHealthService", 2, None),
    ("WaaSMedicSvc", 3, None),
    ("wscsvc", 2, 1),
)
_CORE = ("WinDefend", "SecurityHealthService", "wscsvc")
_START_CN = {0: "Boot 启动", 1: "System 启动", 2: "自动", 3: "手动", 4: "禁用"}

# (注册表键（相对 HKLM）, 值名)：这些值存在即视为「被改过」，删除 = 恢复默认
BLOCK_VALUES = (
    (DEF_KEY, "ServiceStartStates"),
    (DEF_KEY, "DisableAntiSpyware"),
    (DEF_KEY, "DisableAntiVirus"),
    (RT_KEY, "DisableRealtimeMonitoring"),
    (RT_KEY, "DisableBehaviorMonitoring"),
    (RT_KEY, "DisableOnAccessProtection"),
    (RT_KEY, "DisableScanOnRealtimeEnable"),
    (RT_KEY, "DisableIOAVProtection"),
    (RT_KEY, "DisableScriptScanning"),
    (POL_KEY, "DisableAntiSpyware"),
    (POL_KEY, "DisableAntiVirus"),
    (POL_KEY, "DisableRealtimeMonitoring"),
    (POL_RT, "DisableRealtimeMonitoring"),
    (POL_RT, "DisableBehaviorMonitoring"),
    (POL_RT, "DisableIOAVProtection"),
    (POL_RT, "DisableScriptScanning"),
    (POL_SC, "ConfigureAppInstallControlEnabled"),
    (POL_SC, "ConfigureAppInstallControl"),
    (POL_SC, "EnableSmartScreen"),
    (POL_NOTIFY, "DisableNotifications"),
)

_KICK_SVCS = ("WaaSMedicSvc", "wscsvc", "SecurityHealthService", "WinDefend", "WdNisSvc")
_RUN_SVCS = ("WinDefend", "WdNisSvc", "SecurityHealthService", "wscsvc", "WaaSMedicSvc")


def _run(cmd, timeout=30):
    """静默跑一个子进程，返回 (rc, 输出文本)。"""
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=0x08000000)
        raw = (r.stdout or b"") + (r.stderr or b"")
        for enc in ("utf-8", "gbk", "mbcs", "latin-1"):
            try:
                return r.returncode, raw.decode(enc)
            except Exception:
                continue
        return r.returncode, repr(raw)
    except Exception as e:                 # noqa: BLE001
        return -1, "%s: %s" % (type(e).__name__, str(e)[:80])


def _reg_get(key, name):
    """存在返回 (True, 值)，不存在/读不到返回 (False, None)。key 相对 HKLM。"""
    try:
        ex, _t, data = reg_read("HKLM\\" + key, name)
        return (True, data) if ex else (False, None)
    except Exception:                      # noqa: BLE001
        return False, None


def _as_int(v):
    try:
        return int(v)
    except Exception:
        return None


def _appx_state():
    """Windows 安全中心 App（Microsoft.SecHealthUI）在不在。三态：ok True/False/None。"""
    rc, txt = _run([
        "powershell", "-NoProfile", "-Command",
        "$p=Get-AppxPackage -AllUsers Microsoft.SecHealthUI -ErrorAction SilentlyContinue;"
        "if($p){ $x=$p | Sort-Object Version -Descending | Select-Object -First 1;"
        "'OK|' + $x.Version + '|' + $x.Status } else { 'MISSING|' }"
    ], timeout=30)
    lines = [ln.strip() for ln in (txt or "").splitlines() if ln.strip()]
    last = lines[-1] if lines else ""
    if last.startswith("OK|"):
        parts = last.split("|")
        return {"ok": True, "version": parts[1] if len(parts) > 1 else "",
                "status": parts[2] if len(parts) > 2 else ""}
    if last.startswith("MISSING|"):
        return {"ok": False, "version": "", "status": "missing"}
    return {"ok": None, "err": (txt or "").strip()[:80]}


def _read_state(include_appx=True):
    starts = {}
    for name, _want, _dly in SERVICE_DEFAULTS:
        starts[name] = _svc_start(name)
    delayed = {}
    ex, v = _reg_get(SVC_KEY + "\\wscsvc", "DelayedAutostart")
    delayed["wscsvc"] = _as_int(v) if ex else None
    values = {}
    for key, name in BLOCK_VALUES:
        ex, v = _reg_get(key, name)
        if ex:
            values["HKLM\\%s\\%s" % (key, name)] = v
    running = {n: svc_running(n) for n in _RUN_SVCS}
    appx = _appx_state() if include_appx else None
    return {"starts": starts, "delayed": delayed, "values": values,
            "running": running, "appx": appx}


def plan_repair(starts, delayed, values, appx=None):
    """纯函数：按现状算出「需要修复什么」。values 的键 = HKLM\\<key>\\<name>。"""
    issues = []
    for name, want, dly in SERVICE_DEFAULTS:
        cur = starts.get(name)
        if cur is None:
            if name in _CORE:
                issues.append({"kind": "service", "name": name, "now": None,
                               "want": want,
                               "title": "服务 %s 缺失/读不到启动类型" % name,
                               "detail": "读不到该服务的 Start 值（服务键被删或读取失败）"})
            continue
        cur_i = _as_int(cur)
        if cur_i is not None and cur_i != int(want):
            issues.append({"kind": "service", "name": name, "now": cur_i,
                           "want": int(want),
                           "title": "服务 %s 启动类型不是默认" % name,
                           "detail": "当前 %s，应为 %s" % (
                               _START_CN.get(cur_i, cur_i), _START_CN.get(int(want), want))})
        if dly is not None and delayed.get(name) is not None \
                and _as_int(delayed.get(name)) != int(dly):
            issues.append({"kind": "svc_delay", "name": name,
                           "now": _as_int(delayed.get(name)), "want": int(dly),
                           "title": "服务 %s 的延迟启动标志不是默认" % name,
                           "detail": "DelayedAutostart 当前 %r，应为 %d" % (
                               delayed.get(name), dly)})
    for key, name in BLOCK_VALUES:
        k = "HKLM\\%s\\%s" % (key, name)
        if k in values and values[k] is not None:
            issues.append({"kind": "value", "key": key, "name": name,
                           "now": values[k],
                           "title": "阻断值 %s\\%s" % (key.rsplit("\\", 1)[-1], name),
                           "detail": "当前值 %r（删除以恢复默认）" % (values[k],)})
    if appx is not None and appx.get("ok") is False:
        issues.append({"kind": "appx", "name": "Microsoft.SecHealthUI",
                       "title": "Windows 安全中心 App 缺失",
                       "detail": "未找到 Microsoft.SecHealthUI（需从 Microsoft Store "
                                 "重新安装「Windows 安全中心」）"})
    return issues


def defender_repair_scan(include_appx=True):
    """只读检查：配置是否偏离 Windows 默认、服务是否在跑。"""
    st = _read_state(include_appx=include_appx)
    issues = plan_repair(st["starts"], st["delayed"], st["values"], st["appx"])
    run = st["running"]
    stopped = [n for n in _CORE if run.get(n) is False]
    if issues:
        msg = "发现 %d 项需要修复" % len(issues)
        needs_reboot = False
    elif stopped:
        msg = "配置已是 Windows 默认；服务尚未启动（重启后生效）"
        needs_reboot = True
    else:
        msg = "Defender / Windows 安全中心 已是 Windows 默认状态，服务运行中"
        needs_reboot = False
    return {"ok": not issues, "issues": issues, "state": st, "running": run,
            "core_stopped": stopped, "needs_reboot": needs_reboot, "msg": msg}


# ---------------------------------------------------------------- 写操作
def _delete_block_values(log):
    fixed, locked = [], []
    for key, name in BLOCK_VALUES:
        ex, _v = _reg_get(key, name)
        if not ex:
            continue
        label = "%s\\%s" % (key.rsplit("\\", 1)[-1], name)
        try:
            reg_delete("HKLM\\" + key, name)
        except OSError as e:
            locked.append((key, name, str(e)[:60]))
            log.append("删除阻断值失败 %s：%s" % (label, str(e)[:60]))
            continue
        ex2, _ = _reg_get(key, name)
        if ex2:
            locked.append((key, name, "删除后仍存在"))
            log.append("删除阻断值后仍存在 %s" % label)
        else:
            fixed.append("已删除阻断值 %s" % label)
            log.append("已删除阻断值 %s" % label)
    return fixed, locked


def _fix_services(log):
    fixed, locked = [], []
    for name, want, dly in SERVICE_DEFAULTS:
        cur = _svc_start(name)
        if cur is not None and _as_int(cur) != int(want):
            ok, note = _svc_set_start(name, int(want))
            if ok and _svc_start(name) == int(want):
                fixed.append("服务 %s 启动类型 → %s" % (name, _START_CN.get(int(want), want)))
                log.append("服务 %s：%s" % (name, note))
            else:
                locked.append((name, note))
                log.append("服务 %s 管理员改不动（改用 SYSTEM）：%s" % (name, str(note)[:70]))
        if dly is not None:
            ex, v = _reg_get(SVC_KEY + "\\" + name, "DelayedAutostart")
            if (not ex) or _as_int(v) != int(dly):
                try:
                    reg_write(SVC_KEY + "\\" + name, "DelayedAutostart", "REG_DWORD", int(dly))
                except OSError as e:
                    locked.append((name, "DelayedAutostart: %s" % str(e)[:50]))
                    log.append("服务 %s DelayedAutostart 写入失败：%s" % (name, str(e)[:50]))
    return fixed, locked


def run_system_fix(out_path=None):
    """以 SYSTEM 身份执行（CLI `--defender-repair-sys` 调用）：全部按默认复位并尝试启动。

    返回结果 dict；给了 out_path 就写成 JSON（供管理员侧读取）。
    """
    out = {"ok": False, "log": [], "fixed": [], "started": [],
           "after_starts": {}, "after_running": {}}

    def lp(s):
        out["log"].append(s)

    try:
        for key, name in BLOCK_VALUES:
            ex, _v = _reg_get(key, name)
            if not ex:
                continue
            label = "%s\\%s" % (key.rsplit("\\", 1)[-1], name)
            try:
                reg_delete("HKLM\\" + key, name)
                ex2, _ = _reg_get(key, name)
                if ex2:
                    lp("SYSTEM 删除后仍存在：%s" % label)
                else:
                    out["fixed"].append("已删除阻断值 %s" % label)
                    lp("SYSTEM 已删除阻断值 %s" % label)
            except OSError as e:
                lp("SYSTEM 删除失败 %s：%s" % (label, str(e)[:60]))
        for name, want, dly in SERVICE_DEFAULTS:
            cur = _svc_start(name)
            if cur is not None and _as_int(cur) != int(want):
                try:
                    reg_write(SVC_KEY + "\\" + name, "Start", "REG_DWORD", int(want))
                    if _as_int(_svc_start(name)) == int(want):
                        out["fixed"].append("服务 %s 启动类型 → %s" % (
                            name, _START_CN.get(int(want), want)))
                        lp("SYSTEM 服务 %s Start=%d" % (name, int(want)))
                    else:
                        lp("SYSTEM 服务 %s 写入未生效" % name)
                except OSError as e:
                    lp("SYSTEM 服务 %s 写入失败：%s" % (name, str(e)[:60]))
            if dly is not None:
                try:
                    reg_write(SVC_KEY + "\\" + name, "DelayedAutostart",
                              "REG_DWORD", int(dly))
                    lp("SYSTEM 服务 %s DelayedAutostart=%d" % (name, int(dly)))
                except OSError as e:
                    lp("SYSTEM DelayedAutostart 写入失败：%s" % str(e)[:60])
        # 旧工具留下的 Sense 空壳键（只剩 Start，没有组件/路径）→ 删掉
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SYSTEM\CurrentControlSet\Services\Sense", 0,
                                winreg.KEY_READ) as k:
                names = []
                i = 0
                while True:
                    try:
                        names.append(winreg.EnumValue(k, i)[0])
                        i += 1
                    except OSError:
                        break
            if names == ["Start"]:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                    r"SYSTEM\CurrentControlSet\Services", 0,
                                    winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteKey(k, "Sense")
                lp("SYSTEM 已删除 Sense 空壳键")
        except OSError as e:
            lp("Sense 空壳键处理：%r" % (e,))
        for nm in _KICK_SVCS:
            rc, txt = _run(["sc", "start", nm], timeout=30)
            msg = (txt or "").strip().replace("\r", " ").replace("\n", " ")[:140]
            out["started"].append({"name": nm, "ok": rc == 0, "msg": msg})
            lp("SYSTEM 启动 %s → %s" % (nm, "成功" if rc == 0 else msg))
            time.sleep(0.25)
        time.sleep(1.0)
        out["after_starts"] = {n: _svc_start(n) for n, _w, _d in SERVICE_DEFAULTS}
        out["after_running"] = {n: svc_running(n) for n in _RUN_SVCS}
        out["ok"] = True
    except Exception:                      # noqa: BLE001
        out["error"] = traceback.format_exc()
    if out_path:
        try:
            d = os.path.dirname(os.path.abspath(out_path))
            if d:
                os.makedirs(d, exist_ok=True)
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
    return out


def _self_cli_prefix():
    """拼出「再跑一次自己（CLI 模式）」的命令前缀。"""
    if getattr(sys, "frozen", False):
        return '"%s"' % sys.executable
    app_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "app.py")
    return '"%s" "%s"' % (sys.executable, app_py)


def run_system_fix_via_task(timeout=90):
    """建一次性 SYSTEM 计划任务跑 `--defender-repair-sys`；跑完删除任务。"""
    out_path = os.path.join(DATA, "defender_repair_sys.json")
    log = []
    try:
        os.makedirs(DATA, exist_ok=True)
        if os.path.exists(out_path):
            os.remove(out_path)
    except OSError:
        pass
    tr = '%s --defender-repair-sys "%s"' % (_self_cli_prefix(), out_path)
    tn = "WinToolbox_DefenderRepair"
    rc, txt = _run(["schtasks", "/Create", "/TN", tn, "/TR", tr,
                    "/SC", "ONCE", "/ST", "23:59", "/RU", "SYSTEM",
                    "/RL", "HIGHEST", "/F"], timeout=30)
    log.append("创建临时 SYSTEM 任务：rc=%s %s" % (rc, (txt or "").strip()[:120]))
    if rc != 0:
        return {"ok": False, "result": {}, "log": log,
                "msg": "创建临时 SYSTEM 任务失败：%s" % (txt or "").strip()[:120]}
    data = None
    try:
        rc2, txt2 = _run(["schtasks", "/Run", "/TN", tn], timeout=60)
        log.append("运行临时任务：rc=%s %s" % (rc2, (txt2 or "").strip()[:100]))
        t0 = time.time()
        while time.time() - t0 < timeout:
            if os.path.isfile(out_path):
                time.sleep(0.5)
                try:
                    with open(out_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    break
                except (OSError, ValueError):
                    pass
            time.sleep(0.5)
    finally:
        rc3, _ = _run(["schtasks", "/Delete", "/TN", tn, "/F"], timeout=30)
        log.append("删除临时任务：rc=%s" % rc3)
    return {"ok": bool(data and data.get("ok")), "result": data or {}, "log": log,
            "msg": "" if data else "等待 SYSTEM 修复超时（可重试或重启后再试）"}


def _start_services(log):
    out = []
    for nm in _KICK_SVCS:
        rc, txt = _run(["sc", "start", nm], timeout=30)
        one = (txt or "").strip().replace("\r", " ").replace("\n", " ")[:120]
        out.append({"name": nm, "ok": rc == 0, "msg": one})
        log.append("启动服务 %s：%s" % (nm, "成功" if rc == 0 else one))
        time.sleep(0.2)
    return out


def defender_repair_apply(progress=None):
    """一键完整修复（管理员调用）。返回 {ok, msg, fixed, remaining, needs_reboot, system_used, log}。"""

    def pg(m):
        if progress is not None:
            try:
                progress(m)
            except Exception:
                pass

    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限", "fixed": [],
                "remaining": [], "needs_reboot": False, "system_used": False, "log": []}
    log = []

    def _out(ok, msg, fixed=None, remaining=None, needs_reboot=False, system_used=False):
        return {"ok": ok, "msg": msg, "fixed": fixed or [], "remaining": remaining or [],
                "needs_reboot": needs_reboot, "system_used": system_used, "log": log[-24:]}

    pg("正在检查 Defender 状态…")
    before = defender_repair_scan(include_appx=True)
    issues = before.get("issues") or []
    if not issues:
        stopped = before.get("core_stopped") or []
        if stopped:
            pg("配置正确，尝试启动服务…")
            _start_services(log)
            after0 = defender_repair_scan(include_appx=False)
            stopped = after0.get("core_stopped") or []
        if stopped:
            msg = "Defender 配置已是 Windows 默认；服务尚未启动，需重启后生效（当前未启动：%s）。" \
                  % "、".join(stopped)
            return _out(True, msg, needs_reboot=True)
        return _out(True, "Defender / Windows 安全中心 已是 Windows 默认状态，无需修复。")

    pg("发现 %d 项需要修复，开始处理…" % len(issues))
    f1, _l1 = _delete_block_values(log)
    f2, l2 = _fix_services(log)
    need_sys = bool(l2) or any("删除阻断值失败" in x or "仍存在" in x for x in log)
    system_used = False
    if need_sys:
        pg("部分键被系统保护，改用临时 SYSTEM 权限处理…")
        r = run_system_fix_via_task()
        system_used = True
        log.extend(r.get("log") or [])
        sys_log = (r.get("result") or {}).get("log") or []
        log.extend("[SYSTEM] " + str(x) for x in sys_log[-10:])
        if not r.get("ok"):
            log.append("SYSTEM 步骤未完成：%s" % (r.get("msg") or ""))
    pg("尝试启动服务…")
    _start_services(log)
    pg("复核修复结果…")
    after = defender_repair_scan(include_appx=True)
    rem = after.get("issues") or []
    rem_titles = {x.get("title") for x in rem}
    fixed_titles = [x.get("title") for x in issues if x.get("title") not in rem_titles]
    stopped = after.get("core_stopped") or []
    needs_reboot = (not rem) and bool(stopped)
    ok = not rem
    msg = ("已修复 %d 项" % len(fixed_titles)) if fixed_titles else "没有改动任何项"
    if rem:
        msg += "，仍有 %d 项未解决" % len(rem)
    if needs_reboot:
        msg += "；服务尚未启动，需重启后生效"
    elif ok:
        msg += "，已恢复到 Windows 默认"
    log_write("operation", "Defender 完整修复：%s%s" % (
        msg, "（用了临时 SYSTEM 权限）" if system_used else ""))
    return _out(ok, msg, fixed_titles, rem, needs_reboot, system_used)


def defender_repair_system_fix(out_path=None):
    """门面别名：SYSTEM 模式入口。"""
    return run_system_fix(out_path)
