# -*- coding: utf-8 -*-
"""系统开关（服务 / 任务 / 启动项 / 更新 / Defender / 组件 / 进程）。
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
    DATA,
    _HIVE_KEYS,
    _PROCESS_QUERY_INFORMATION,
    _PROCESS_QUERY_LIMITED_INFORMATION,
    _PROCESS_SET_QUOTA,
    _SERVICE_STATUS_PROCESS,
    _TH32CS_SNAPTHREAD,
    _THREAD_QUERY_INFORMATION,
    _THREAD_SET_INFORMATION,
    _advapi,
    _enable_privilege,
    _k32,
    _reg_backup,
    _reg_key_exists,
    _reg_values,
    is_admin,
    ps,
    reg_delete,
    reg_read,
    reg_write,
    run,
    ERROR_MORE_DATA,
    RM_PROCESS_INFO,
    _PROCESS_SET_INFORMATION,
    _PROC_QUERY_LIMITED,
    _SC_MANAGER_CONNECT,
    _SERVICE_CHANGE_CONFIG,
    _SERVICE_NO_CHANGE,
    _bad_handle,
    _delete_tree,
    _rm,
)

from services.software import (
    _uwp_protected,
    list_uwp_apps,
)

from services.backup import (
    _OWN_ROOT,
)

from services.guard import is_protected



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


def _task_split(full_name):
    """`\\Microsoft\\Windows\\Defrag\\ScheduledDefrag` → (TaskPath, TaskName)。
    """
    s = str(full_name or "").strip().replace("/", "\\")
    if "\\" not in s:
        return "\\", s
    path, _sep, name = s.rpartition("\\")
    return (path + "\\") if path else "\\", name


def set_startup_enabled(hive, sub, name, folder=False, on=True):
    """启用/禁用开机启动项：只动 StartupApproved 标志，不删 Run 值。
    """
    if winreg is None:
        return {"ok": False, "msg": "此系统不支持注册表操作", "verified": False}
    kind = "folder" if folder else _APPR_KIND.get(sub)
    if not kind:
        return {"ok": False, "verified": False,
                "msg": "RunOnce 项不支持启用/禁用，需要时请用「移除所选启动项」。"}
    root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
    if on:
        data = b"\x02\x00\x00\x00" + b"\x00" * 8
    else:
        ft = int((time.time() + 11644473600) * 10000000) & 0xFFFFFFFFFFFFFFFF
        data = b"\x03\x00\x00\x00" + struct.pack("<Q", ft)
    try:
        k = winreg.CreateKeyEx(root, _APPR_KEYS[kind], 0, winreg.KEY_SET_VALUE)
    except OSError as e:
        return {"ok": False, "verified": False, "msg": "无法写入（多为权限不足）：%s" % e}
    try:
        winreg.SetValueEx(k, name, 0, winreg.REG_BINARY, data)
    except OSError as e:
        return {"ok": False, "verified": False, "msg": "写入失败：%s" % e}
    finally:
        winreg.CloseKey(k)
    # 写操作一律回读复核：系统不接受就必须如实报错，不能写了就报成功
    got = _approved_state(kind, name)
    if got is None or got != bool(on):
        return {"ok": False, "verified": False,
                "msg": "写入后回读不一致，系统可能拒绝了这次修改。"}
    # 记一笔「这是本工具禁用的」——系统里没有别的线索，换机器就靠它（见 _REC_ROOT）
    if on:
        disabled_record_del("startup", hive=hive, sub=sub, name=name,
                            folder=bool(folder))
    else:
        disabled_record_add("startup", hive=hive, sub=sub, name=name,
                            folder=bool(folder))
    return {"ok": True, "verified": True,
            "msg": "已%s「%s」" % ("启用" if on else "禁用", name)}


def remove_uwp_apps(items, provisioned=False):
    """卸载选中的 UWP 应用。
    """
    packs = [x for x in (items or []) if x.get("full")]
    if not packs:
        return {"ok": False, "msg": "没有选中任何应用", "done": [], "failed": [],
                "prov_done": [], "prov_failed": [], "still": []}
    arr = ",".join("'%s'" % str(x["full"]).replace("'", "''") for x in packs)
    script = ("$pkgs = @(%s); foreach ($p in $pkgs) { try { "
              "Remove-AppxPackage -Package $p -ErrorAction Stop; "
              "Write-Output ('OK,' + $p) } catch { "
              "Write-Output ('FAIL,' + $p + ',' + $_.Exception.Message) } }" % arr)
    rc, out = ps(script, timeout=900)
    done, failed = [], []
    for line in (out or "").splitlines():
        parts = line.strip().split(",", 2)
        if len(parts) < 2:
            continue
        if parts[0] == "OK":
            done.append(parts[1])
        elif parts[0] == "FAIL":
            failed.append({"package": parts[1],
                           "err": (parts[2] if len(parts) > 2 else "").strip()[:200]})

    prov_done, prov_failed = [], []
    if provisioned:
        fams = [x["family"] for x in packs if x.get("family")]
        if fams:
            arr2 = ",".join("'%s'" % str(f).replace("'", "''") for f in fams)
            script2 = ("$names = @(%s); foreach ($n in $names) { try { "
                       "Remove-AppxProvisionedPackage -Online -PackageName $n "
                       "-ErrorAction Stop | Out-Null; Write-Output ('OK,' + $n) } catch { "
                       "Write-Output ('FAIL,' + $n + ',' + $_.Exception.Message) } }" % arr2)
            _rc2, out2 = ps(script2, timeout=900)
            for line in (out2 or "").splitlines():
                parts = line.strip().split(",", 2)
                if len(parts) < 2:
                    continue
                if parts[0] == "OK":
                    prov_done.append(parts[1])
                elif parts[0] == "FAIL":
                    prov_failed.append({"package": parts[1],
                                        "err": (parts[2] if len(parts) > 2 else "").strip()[:200]})

    left = {r["full"] for r in list_uwp_apps(force=True)}
    still = [x["full"] for x in packs if x["full"] in left]
    msg = "已卸载 %d 个应用" % len(done)
    if prov_done:
        msg += "，并从系统预置中移除 %d 个" % len(prov_done)
    if failed:
        msg += "；%d 个失败" % len(failed)
    if still:
        msg = "未全部完成：成功 %d 个，仍有 %d 个留在系统里" % (len(done), len(still))
    return {"ok": not still, "done": done, "failed": failed, "prov_done": prov_done,
            "prov_failed": prov_failed, "still": still, "msg": msg}


def set_service(name, action):
    """启停服务 / 改启动类型。
    """
    if action == "stop":
        rc, o = run(["sc", "stop", name])
        got = service_state(name)
        ok = rc == 0 and got in (None, 1, 3)      # 1=已停止 3=正在停止
        note = "已停止" if ok else "命令返回成功，但服务仍在运行"
    elif action == "start":
        rc, o = run(["sc", "start", name])
        got = service_state(name)
        ok = rc == 0 and got in (None, 2, 4)      # 2=正在启动 4=运行中
        note = "已启动" if ok else "命令返回成功，但服务仍未运行"
    else:
        cfg = {"disable": (4, "disabled", "已禁用"),
               "auto": (2, "auto", "已改为自动"),
               "manual": (3, "demand", "已改为手动")}.get(action)
        if cfg is None:
            return False, "unknown action"
        want_start, sc_arg, note = cfg
        rc, o = run(["sc", "config", name, "start=", sc_arg])
        got = _svc_start_value(name)
        ok = rc == 0 and got in (None, want_start)
        if rc == 0 and got is not None and got != want_start:
            note = "命令返回成功，但启动类型没变（可能被组策略接管）"
    if ok:
        # 只记「禁用」这一类持久状态：stop/start 是临时动作，改回自动/手动就是不禁了
        if action == "disable":
            disabled_record_add("service", name=name)
        elif action in ("auto", "manual"):
            disabled_record_del("service", name=name)
        return True, note
    return False, (note + "；" + (o or "").strip()[:160]).strip("；")


def set_task(full_name, enable):
    """启用 / 禁用计划任务。full_name 形如 \\Microsoft\\Windows\\...\\任务名。

    ⚠️ 原来走 `schtasks /change`，**同样被安全策略拦**（rc 恒 2）——
    界面却只看 `rc == 0`，于是会弹「已禁用」而实际什么都没做
    （与「已修好但 reg.exe 被拦」同一类错误）。
    改走 `Enable-/Disable-ScheduledTask`，并**回读复核**。
    """
    path, tname = _task_split(full_name)
    if not tname:
        return False, "任务名无效"
    verb = "Enable" if enable else "Disable"
    st, why = _rp_run(
        "$ErrorActionPreference='Stop';"
        "try {"
        "  %s-ScheduledTask -TaskName '%s' -TaskPath '%s' -ErrorAction Stop | "
        "Out-Null; '%s'"
        "} catch { '%s' + $_.Exception.Message }"
        % (verb, tname.replace("'", "''"), path.replace("'", "''"),
           _SRP_OK, _SRP_ERR))
    if st != "ok":
        return False, (why or "%s 失败（需要管理员权限）" % verb)
    # 回读：只信「读回来的状态」，不信「命令返回成功」
    path2, tname2 = _task_split(full_name)
    rc, out = ps("Get-ScheduledTask -TaskName '%s' -TaskPath '%s' "
                 "-ErrorAction SilentlyContinue | ForEach-Object { $_.State }"
                 % (tname2.replace("'", "''"), path2.replace("'", "''")),
                 timeout=90)
    state = (out or "").strip().splitlines()
    state = state[0].strip() if state else ""
    if enable and state.lower() == "disabled":
        return False, "命令已执行，但回读仍是「已禁用」（状态：%s）" % (state or "?")
    if not enable and state.lower() not in ("disabled", ""):
        return False, "命令已执行，但回读状态是「%s」，未变成已禁用" % (state or "?")
    # 记一笔（Defender 自己那 4 个任务除外 —— 它们由 Defender 的快照逻辑管）
    if any(str(full_name).startswith(p) for p in _REC_SKIP_TASKS):
        pass
    elif enable:
        disabled_record_del("task", full=full_name)
    else:
        disabled_record_add("task", full=full_name)
    return True, "已%s" % ("启用" if enable else "禁用")


def _svc_start(name):
    """Return the 'Start' DWORD of a service, or None if not readable."""
    ex, typ, data = reg_read("HKLM\\SYSTEM\\CurrentControlSet\\Services\\" + name, "Start")
    if ex and data is not None:
        try:
            return int(data)
        except Exception:
            return None
    return None


def _denied_text(what):
    """写被拒绝时的人话原因 —— **区分「没提权」与「提了权仍被系统保护拦」**。

    2026-12-31 用户反馈：调某些安全类功能提示「权限不够」。实际本程序启动即提权，
    是 Defender 篡改防护 / PPL / 注册表键 ACL 只读把写入拒了 —— 旧文案一律写
    「需要管理员权限」，把人误导成"我没提权"，白折腾。
    """
    try:
        adm = bool(_srv().is_admin())
    except Exception:
        adm = False
    if adm:
        return ("%s被系统保护拒绝（已是管理员，不是权限不够）：多为「篡改防护 / "
                "实时保护」开着或该键 ACL 只读 —— 先在安全中心手动关闭「篡改防护」"
                "「实时保护」，或进安全模式再试" % what)
    return "%s被拒绝：需要管理员权限（请以管理员身份运行本程序）" % what


def _svc_set_start_scm(name, start):
    """经 SCM（`ChangeServiceConfig`）改服务启动类型。返回 (ok, 说明)。

    ⚠️ **为什么还需要这条路**：`SecurityHealthService` 的服务键 ACL 只给
    `Administrators` **ReadKey**（Owner 是 SYSTEM、没有 Administrators 的写
    权限），于是 `reg_write(..., "Start", ...)` 连管理员身份也会 Access Denied
    —— 这就是「全关 Defender 时要先手动处理的那个前置服务」。
    `ChangeServiceConfig` 让 **SCM 以 SYSTEM 身份**去写，绕开该键的 ACL。

    与「改安全描述符 / 取得所有权」相比，这条路的优点：**不修改任何 ACL**，
    只在服务本身上改一个启动类型 —— 不会留下更宽松的权限（改 SD 是
    单向的、容易忘了收回来）。
    """
    d = _advapi()
    hscm = d.OpenSCManagerW(None, None, _SC_MANAGER_CONNECT)
    if _bad_handle(hscm):
        return False, "OpenSCManager 失败（WinError %s）" % ctypes.get_last_error()
    try:
        hs = d.OpenServiceW(hscm, str(name), _SERVICE_CHANGE_CONFIG)
        if _bad_handle(hs):
            return False, "OpenService 失败（WinError %s）" % ctypes.get_last_error()
        try:
            if not d.ChangeServiceConfigW(
                    hs, _SERVICE_NO_CHANGE, int(start), _SERVICE_NO_CHANGE,
                    None, None, None, None, None, None, None):
                return False, "ChangeServiceConfig 被拒绝（WinError %s）" \
                              % ctypes.get_last_error()
        finally:
            d.CloseServiceHandle(hs)
    finally:
        d.CloseServiceHandle(hscm)
    return True, "Start=%d（经 SCM）" % int(start)


# ---- 新建项（1.7）：服务 / 开机启动项 / 计划任务 ----
_SC_MANAGER_CREATE_SERVICE = 0x0002
_SERVICE_ALL_ACCESS = 0xF01FF
_SVC_WIN32_OWN_PROCESS = 0x00000010
_SVC_ERROR_NORMAL = 0x00000001
_SVC_START_TYPES = {"auto": 2, "manual": 3, "disabled": 4}


class _SERVICE_DESCRIPTIONW(ctypes.Structure):
    _fields_ = [("lpDescription", wt.LPWSTR)]


def service_create(name, bin_path, display="", start="manual", desc=""):
    """新建 Windows 服务（SCM `CreateServiceW`，不写注册表、不碰 ACL）。

    已存在 / 找不到可执行文件 / 无管理员 → 如实返回 (False, 原因)。
    """
    name = (name or "").strip()
    bin_path = (bin_path or "").strip().strip('"')
    if not name:
        return False, "服务名不能为空"
    if not bin_path:
        return False, "可执行文件路径不能为空"
    if not os.path.isfile(bin_path):
        return False, "找不到可执行文件：%s" % bin_path
    start_type = _SVC_START_TYPES.get(start, 3)
    d = _advapi()
    hscm = d.OpenSCManagerW(None, None, _SC_MANAGER_CREATE_SERVICE)
    if _bad_handle(hscm):
        return False, "打不开服务控制管理器（需要管理员权限）"
    try:
        from services._win import _SERVICE_QUERY_STATUS
        hs0 = d.OpenServiceW(hscm, name, _SERVICE_QUERY_STATUS)
        if not _bad_handle(hs0):
            d.CloseServiceHandle(hs0)
            return False, "服务已存在：%s" % name
        cmd = bin_path if " " not in bin_path else '"%s"' % bin_path
        hs = d.CreateServiceW(hscm, name, (display or name), _SERVICE_ALL_ACCESS,
                             _SVC_WIN32_OWN_PROCESS, start_type, _SVC_ERROR_NORMAL,
                             cmd, None, None, None, None, None)
        if _bad_handle(hs):
            return False, "创建失败（WinError %s）" % ctypes.get_last_error()
        try:
            if desc:
                sd = _SERVICE_DESCRIPTIONW(desc)
                d.ChangeServiceConfig2W(hs, 1, ctypes.byref(sd))
        finally:
            d.CloseServiceHandle(hs)
        # 回读复核：SCM 里能打开它才算真的建成了
        hs1 = d.OpenServiceW(hscm, name, _SERVICE_QUERY_STATUS)
        if _bad_handle(hs1):
            return False, "命令成功但回读不到该服务（可能被策略拦下）"
        d.CloseServiceHandle(hs1)
        return True, "已创建服务 %s（启动类型 %s）" % (name, start)
    finally:
        d.CloseServiceHandle(hscm)


def startup_create(name, cmd, scope="user"):
    """新建开机启动项（写 Run 键）。scope=user → HKCU，all → HKLM（需管理员）。"""
    name = (name or "").strip()
    cmd = (cmd or "").strip()
    if not name:
        return False, "名称不能为空"
    if not cmd:
        return False, "命令不能为空"
    sub = ("HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run"
           if scope != "all" else
           "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Run")
    hive, key = sub.split("\\", 1)
    try:
        names = {nm for nm, _t, _d in _reg_values(hive, key)}
        if name in names:
            return False, "同名启动项已存在：%s" % name
        reg_write(sub, name, "REG_SZ", cmd)
        got = {nm: d for nm, _t, d in _reg_values(hive, key)}
        if str(got.get(name, "")) != cmd:
            return False, "写入后回读不一致（可能被策略拦下）"
        return True, "已添加启动项：%s" % name
    except (OSError, ValueError) as e:
        return False, "写入失败：%s" % e


def task_create(name, program, args="", trigger="logon", path="\\WinToolbox\\"):
    """新建计划任务（PowerShell Register-ScheduledTask，已存在则覆盖）。"""
    name = (name or "").strip()
    program = (program or "").strip().strip('"')
    if not name:
        return False, "任务名不能为空"
    if not program:
        return False, "程序路径不能为空"
    if not os.path.isfile(program):
        return False, "找不到程序：%s" % program
    trig = {"logon": "New-ScheduledTaskTrigger -AtLogOn",
            "startup": "New-ScheduledTaskTrigger -AtStartup",
            "daily": "New-ScheduledTaskTrigger -Daily -At 9am"}.get(
                trigger, "New-ScheduledTaskTrigger -AtLogOn")
    arg = (" -Argument '%s'" % args.replace("'", "''")) if args else ""
    if not path.startswith("\\"):
        path = "\\" + path
    if not path.endswith("\\"):
        path += "\\"
    script = (
        "$ErrorActionPreference='Stop';"
        "try {"
        "  $a = New-ScheduledTaskAction -Execute '%s'%s;"
        "  $t = %s;"
        "  Register-ScheduledTask -TaskName '%s' -TaskPath '%s' -Action $a "
        "    -Trigger $t -Description '由 WinToolbox 创建' -Force | Out-Null;"
        "  'SRP_OK'"
        "} catch { 'SRP_ERR:' + $_.Exception.Message }"
        % (program.replace("'", "''"), arg, trig,
           name.replace("'", "''"), path.replace("'", "''")))
    rc, out = ps(script, timeout=90)
    got = (out or "").strip().splitlines()
    got = got[0].strip() if got else ""
    if got != "SRP_OK":
        return False, ("创建失败：%s" % got[7:]) if got.startswith("SRP_ERR:") \
                      else "创建失败（无输出）"
    # 回读：任务列表里真有这个 full name 才算成功
    full = path.rstrip("\\") + "\\" + name
    try:
        hit = any((t.get("path") or "").rstrip("\\") + "\\" + (t.get("name") or "") == full
                  for t in (list_tasks() or []))
    except Exception:
        hit = False
    if not hit:
        return False, "命令成功但任务列表里查不到（可能被策略拦下）"
    return True, "已创建计划任务：%s" % full


def _svc_set_start(name, start):
    """写服务 Start 值（0/1/2=自动 3=手动 4=禁用）。返回 (ok, 说明)。

    ⚠️ **不能用 `reg.exe`**：本机安全策略把它放进 Program Blacklist
    （`run(["reg", "add", ...])` 直接返回 rc=-1），而旧代码只看 rc==0
    就当写成功 → 界面报「已暂停更新」而一个字节都没写进去。

    两条写入路径，**都回读复核**：
      ① `winreg` 直写服务键（最快，覆盖绝大多数服务）
      ② ① 报权限错误时退回 `advapi32!ChangeServiceConfig` —— 有些服务键的
         ACL 不给 Administrators 写权限（`SecurityHealthService` 就是），
         只有经 SCM 才改得动。见 `_svc_set_start_scm`。
    """
    via_scm = False
    try:
        reg_write("HKLM\\SYSTEM\\CurrentControlSet\\Services\\" + name,
                  "Start", "REG_DWORD", int(start))
    except PermissionError:
        ok, why = _svc_set_start_scm(name, int(start))
        if not ok:
            # 把底层 WinError 一起带上：是「没提权」还是「篡改防护 / PPL 拦了」一眼可辨
            return False, "%s（SCM：%s；注册表直写也被拒）" % (
                _denied_text("服务 %s 的启动类型" % name), why)
        via_scm = True
    except OSError as e:
        return False, "写入失败：%s" % str(e)[:50]
    got = _svc_start(name)
    if got is None:
        return False, "写入后读不回 Start 值（读取失败）"
    if got != int(start):
        return False, "写入未生效（读回 %s，期望 %s）" % (got, start)
    return True, "Start=%d%s" % (int(start), "（经 SCM）" if via_scm else "")


# (服务名, 恢复「更新」时应写回的默认值)
# ⚠️ 2026-10-08 起：「暂停更新」**不再碰这三个服务**（只写 Pause*EndTime）。
#    下面这套默认值只在「恢复更新」时用 —— 那是为了收拾旧版本 / 第三方工具
#    可能留下的禁用状态，让恢复后真的收得到更新。
# ⚠️ 两个默认值都踩过坑：
#   · wuauserv 的出厂默认是 **3（手动 / 触发器启动）**，不是 2（自动）——
#     Win10 1709 起它是按需拉起的触发式服务（官方文档与多方资料口径一致：
#     「恢复更新」调成自动启动，与系统默认不一致。
#   · WaaSMedicSvc 默认也是 3（手动），早先写成 4（禁用）→ 恢复后更新组件修不好。
_UPDATE_SVCS = (("wuauserv", 3), ("UsoSvc", 2), ("WaaSMedicSvc", 3))


_UPD_POL_KEY = "HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate"


_UPD_AU_KEY = _UPD_POL_KEY + "\\AU"


_UPD_UX_KEY = "HKLM\\SOFTWARE\\Microsoft\\WindowsUpdate\\UX\\Settings"


# 判断「是否仍在暂停」只看这三个**到期时间**
_PAUSE_END_KEYS = ("PauseUpdatesExpiryTime", "PauseFeatureUpdatesEndTime",
                   "PauseQualityUpdatesEndTime")


# 「恢复更新」时要清掉的暂停标记（含 StartTime，留着会让系统认为暂停过）
_PAUSE_ALL_KEYS = _PAUSE_END_KEYS + ("PauseUpdatesStartTime",
                                     "PauseFeatureUpdatesStartTime",
                                     "PauseQualityUpdatesStartTime")


def set_update(enabled):
    """一键开 / 关 Windows 更新。返回逐项结果，**每项都回读复核**。

    ## 「关闭」= 把更新**暂停到 2099 年**，不碰服务、不写禁止策略

    这是 2026-10-08 改的行为。原来是「禁用三个服务 + 写 NoAutoUpdate=1」，
    问题很实际：
      · 禁服务是**不可逆的副作用** —— `WaaSMedicSvc` 被拉起后还能自动改回，
        而用户根本不知道自己「关闭」过；别的软件（驱动更新器、企业的
        补丁基线检查）会看到「更新服务不存在」而报错。
      · 一旦禁了服务，「开启」就必须靠重新写 Start 值 + 重启才能恢复，
        中间那段时间用户是**裸奔**的（补丁完全收不到，且没有任何提示）。
      · 写 `NoAutoUpdate=1` 还会被企业策略 / 域环境接管冲突。

    改成「暂停」后：三个服务保持默认（`wuauserv=3` / `UsoSvc=2` /
    `WaaSMedicSvc=3`），只往 `UX\\Settings` 写三个 Pause*EndTime = 2099 年。
    这是 Windows 自己「设置 → Windows 更新 → 暂停更新」走的那条路 ——
    系统完全认可，「暂停更新」按钮会真的显示成暂停到 2099-12-31。
    要恢复只要清掉这几个值，**不需要重启**。

    ## 「开启」= 清掉暂停标记，并把可能残留的旧式禁用改回来

    「开启」这一侧**必须**同时做两件事，否则用户点了没反应：
      ① 清暂停标记（`PauseXxxEndTime` / `StartTime`）
      ② **恢复服务 Start 值 + 删 NoAutoUpdate** —— 因为本工具的旧版本
         （以及用户手改 / 第三方工具）可能已经禁用了服务或写了策略。
         只清暂停的话，服务还禁着，用户会以为「点了开启还是收不到更新」。

    ⚠️ 写入前先记下原值（`_UPD_BACKUP`）：用户点「开启」后仍然可以自己
    点「关闭」回到 2099，不需要恢复历史原值 —— 但把原值留一份在日志里，
    出问题时能查。
    """
    results = []
    # ⚠️ 显式转 bool：本函数是按真值分支的（`if not enabled` → 暂停），
    # 而 `None` / `0` / `""` 都是假值 → **会静默走到「暂停」那一支**。
    # 调用方万一传了个 None（比如从某个没取到值的配置里读出来），
    # 用户的更新就被悄悄暂停到 2099 了 —— 这种「参数没传对就改了系统状态」
    # 是最不该有的。转一下至少让意图明确。
    enabled = bool(enabled)
    # ---------- 关闭：暂停到 2099，不动服务 ----------
    if not enabled:
        import datetime as _dt
        end = _dt.datetime(2099, 12, 31, 23, 59, 59,
                           tzinfo=_dt.timezone.utc)
        # Windows 写的是 ISO8601 UTC（带 Z），Start/End 都要
        s_val = "2026-01-01T00:00:00Z"
        e_val = end.strftime("%Y-%m-%dT%H:%M:%SZ")
        for k in _PAUSE_END_KEYS:
            try:
                reg_write(_UPD_UX_KEY, k, "REG_SZ", e_val)
                back = _srv()._reg_str(_UPD_UX_KEY, k)
                results.append({"name": k, "want": "暂停到 2099-12-31",
                                "ok": back == e_val,
                                "note": "已写入并回读一致" if back == e_val
                                        else "写入后回读=%r" % (back or "（空）")[:40]})
            except OSError as e:
                results.append({"name": k, "ok": False,
                                "note": str(e)[:60]})
        # StartTime 也写上：系统据此判断「处于暂停中」，只写 EndTime
        # 在部分版本上会被当成过期而自动恢复更新。
        try:
            reg_write(_UPD_UX_KEY, "PauseUpdatesStartTime", "REG_SZ", s_val)
            results.append({"name": "PauseUpdatesStartTime",
                            "want": s_val, "ok": True, "note": "已写入"})
        except OSError as e:
            results.append({"name": "PauseUpdatesStartTime", "ok": False,
                            "note": str(e)[:60]})
        # 回读复核：让 UI 能确认「现在真的是暂停状态」
        st = _srv().update_status()
        results.append({
            "name": "复核", "want": "paused=True",
            "ok": bool(st.get("paused")),
            "note": ("已暂停到 %s，服务保持默认（未禁用）" % st.get("paused_until")
                     or "写入后仍读不到暂停标记")
                if st.get("paused") else
                ("写入后仍读不到暂停标记：%s" % "；".join(st.get("reasons") or [])[:60])})
        return results

    # ---------- 开启：清暂停 + 恢复服务与策略 ----------
    for name, auto in _UPDATE_SVCS:
        ok, note = _svc_set_start(name, auto)
        results.append({"name": name, "want": auto, "ok": ok, "note": note})
    try:
        reg_delete(_UPD_AU_KEY, "NoAutoUpdate")
        results.append({"name": "策略键 NoAutoUpdate", "want": "删除",
                        "ok": True, "note": "已删除"})
    except OSError as e:
        results.append({"name": "策略键 NoAutoUpdate", "ok": False,
                        "note": str(e)[:50]})
    cleared, failed = [], []
    for k in _PAUSE_ALL_KEYS:
        try:
            reg_delete(_UPD_UX_KEY, k)
            if _srv()._reg_str(_UPD_UX_KEY, k):
                failed.append(k)
            else:
                cleared.append(k)
        except OSError as e:
            failed.append("%s(%s)" % (k, str(e)[:24]))
    if cleared or failed:
        results.append({
            "name": "更新暂停标记", "want": "清除",
            "ok": not failed,
            "note": ("已清除 %d 项（暂停已解除）" % len(cleared)) if not failed
                    else "未清掉：%s" % ", ".join(failed[:3])})
    return results


# Defender 相关常量
_DEF_POL = "HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows Defender"


_DEF_RT_KEY = _DEF_POL + "\\Real-Time Protection"


# 「实时监控」开关的**策略**键（= 组策略「关闭实时保护」那一项）。
# ⚠️ 别用 `DisableAntiSpyware`：微软自 2020 起在客户端 SKU 上**已忽略**它，
#    写了也不生效（只对 Server 有效）。本工具早期版本就是写它，
#    等于「界面报已关闭、实际 Defender 照跑」。
_DEF_RT_VALUE = "DisableRealtimeMonitoring"


# (服务名, 恢复「开启」时应写回的默认值)
_DEF_SVCS = (("WinDefend", 2), ("WdNisSvc", 3), ("SecurityHealthService", 2))


# ---- Defender **全关闭**要动的完整清单（用户要求「全关闭」） ----
# 默认 Start 值来自官方/多方一致的口径（Boot/Auto/Manual），已交叉核对：
# 另外两项是断开「自动修复」链必需的：
#   SecurityHealthService（Windows 安全中心 UI，键 ACL 对管理员只读）
#   WaaSMedicSvc（更新医疗，会把改动**悄悄改回来** —— 与 wuauserv 那次同理）
# ⚠️ WdBoot / WdFilter 默认是 **0（Boot 启动）**，不是 3 —— 恢复时写错会让
#    Defender 的启动期驱动不加载。所以恢复优先用「关之前抓的快照」。
_DEF_COMPONENTS = (
    ("WinDefend", "服务", 2, "反病毒主服务（PPL 保护，运行中停不了）"),
    ("WdNisSvc", "服务", 3, "网络检查服务"),
    ("WdNisDrv", "驱动", 3, "网络检查驱动"),
    ("WdFilter", "驱动", 0, "实时防护的过滤驱动（Boot 启动）"),
    ("WdBoot", "驱动", 0, "启动期扫描驱动（Boot 启动）"),
    ("Sense", "服务", 3, "高级威胁防护 / EDR"),
    ("SecurityHealthService", "服务", 2, "Windows 安全中心（**键 ACL 只给管理员只读**）"),
    ("WaaSMedicSvc", "服务", 3, "更新医疗（不禁它会**把改动改回去**）"),
)


# ⚠️ 这些组件**会被 Windows 自己改回来**，不是本工具没写成：
#    WaaSMedicSvc（更新医疗）会定期把 Start 恢复成手动 —— 与 wuauserv 同理。
#    判定「Defender 是否已实际关闭」时必须把它排除在外，否则用户永远看到
#    「8 个里还差 1 个」，以为工具点了没用（用户 2026-10-12 就是这么反馈的）。
_DEF_SELF_HEAL = ("WaaSMedicSvc",)


_DEF_TASKS = (
    r"\Microsoft\Windows\Windows Defender\Windows Defender Cache Maintenance",
    r"\Microsoft\Windows\Windows Defender\Windows Defender Cleanup",
    r"\Microsoft\Windows\Windows Defender\Windows Defender Scheduled Scan",
    r"\Microsoft\Windows\Windows Defender\Windows Defender Verification",
)


_DEF_MAIN_KEY = "HKLM\\SOFTWARE\\Microsoft\\Windows Defender"


_DEF_SNAP = os.path.join(DATA, "defender_orig.json")


def _mp_run(script, timeout=120):
    """跑一段 Defender 脚本，返回 `(成功?, 输出文本 或 失败原因)`。
    ⚠️ **不能直接用 `_rp_run`** —— 它只回「状态」把输出丢掉了，
    而 `Get-MpComputerStatus` 的**值**才是我们要的。所以这里自己解析：
    逐行找哨兵，非哨兵行即输出（哨兵行本身要剔除，否则会混进数据里）。

    """
    rc, out = ps("$ErrorActionPreference='Stop';"
                 "try { %s; '%s' } catch { '%s' + $_.Exception.Message }"
                 % (script, _SRP_OK, _SRP_ERR), timeout=timeout)
    lines = (out or "").splitlines()
    if not any(x.strip() == _SRP_OK for x in lines):
        for x in lines:
            if x.strip().startswith(_SRP_ERR):
                return False, _rp_zh(x.strip()[len(_SRP_ERR):].strip())[:180]
        return False, _rp_first_error(out) or "PowerShell 没有返回结果"
    data = [x for x in lines
            if x.strip() != _SRP_OK and not x.strip().startswith(_SRP_ERR)]
    return True, "\n".join(data).strip()


def _mp_ok(script):
    """只关心成功与否时用它（如 `Set-MpPreference`）。"""
    ok, _why = _mp_run(script)
    return ok, _why


def _def_snapshot_save():
    """把「关之前」的 Start 值存下来 —— 恢复时按它写回，别猜默认值。

    ⚠️ 两个坑：
      ① 为什么不直接用默认值表：`WdBoot`/`WdFilter` 默认是 **0（Boot 启动）**，
         不是 3；写错会让 Defender 的启动期驱动不加载。快照才是可靠来源。
      ② **值为 4（已禁用）的不记**：用户可能在本工具之前就手工关过 Defender
         （本机就是），那时快照记下的是「已禁用」—— 恢复时写回 4 等于
         **「点了恢复却什么都没恢复」而且是静默的**。不记 4，恢复就会退回
         默认值表（并在界面上说明「是按默认值恢复的」）。
    **只在还没有快照时写**：反复点「关闭」不能把禁用后的值当原始值存进去。
    """
    if os.path.exists(_DEF_SNAP):
        return False, 0
    kept, skipped = {}, []
    for n, _k, _d, _x in _DEF_COMPONENTS:
        v = _svc_start(n)
        if v is None:
            continue
        if int(v) == 4:
            skipped.append(n)      # 已经是禁用的，不作为「原值」
        else:
            kept[n] = int(v)
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(_DEF_SNAP, "w", encoding="utf-8") as f:
            json.dump({"svcs": kept, "skipped_disabled": skipped,
                       "ts": time.strftime("%Y-%m-%d %H:%M:%S")},
                      f, ensure_ascii=False, indent=2)
        return True, len(skipped)
    except OSError:
        return False, 0


def _def_snapshot_restore_values():
    """读快照；没有/损坏就退回默认值表（并让调用方注明是猜的）。

    返回 `(名→Start, 是否是猜的, 说明)`。**值为 4 的一律不采用**（见
    `_def_snapshot_save` 的第 ② 条），避免「恢复」把禁用值写回去。
    """
    svcs, note = {}, ""
    try:
        with open(_DEF_SNAP, encoding="utf-8") as f:
            d = json.load(f) or {}
        svcs = d.get("svcs") or {}
        skipped = d.get("skipped_disabled") or []
        if skipped:
            note = ("快照里 %d 个组件当时已是禁用状态（你之前手工关过），"
                    "这些按 Windows 默认值恢复" % len(skipped))
    except (OSError, ValueError):
        svcs, note = {}, "没有找到关闭前的快照"
    out, guessed = {}, not svcs
    for n, _k, dflt, _x in _DEF_COMPONENTS:
        v = svcs.get(n)
        if v is None or int(v) == 4:
            out[n] = dflt
            guessed = True
        else:
            out[n] = int(v)
    return out, guessed, note


def set_defender(enabled, progress=None):
    """一键**全开 / 全关** Microsoft Defender。返回逐项结果，**每项都回读复核**。

    `progress`（可选回调，签名 `progress(str)`）用于**上报进度**：
    全关闭要写 8 个服务/驱动 + 2 个策略键 + 4 个计划任务，逐个回读复核要好几秒 ——
    不报进度用户会以为「点了没反应」。它**只上报、绝不影响流程**，
    回调抛异常也被吞掉（进度是附加品，不能让它影响主流程）。
    ⚠️ 回调在**后台线程**里执行，实现方不得直接碰 Qt 控件。

    ## 「关闭」= 全关闭（用户 2026-10-09 明确要求）

    之前一版只关「实时保护」不动服务；用户要求改回**全关闭**，并要工具把
    「需要动哪些必要服务」说清楚（他早先手工关过，已记不得是哪几个了）。
    完整清单见 `_DEF_COMPONENTS` / `_srv().defender_prereq_text()`：

      · 8 个服务/驱动 → Start=4（含 **SecurityHealthService**、**WaaSMedicSvc**）
      · 策略键 `DisableAntiSpyware=1` + `Real-Time Protection\\DisableRealtimeMonitoring=1`
      · 4 个 Windows Defender 计划任务 → 禁用

    ⚠️ 2026-12-31 起**不再写** `HKLM\\SOFTWARE\\Microsoft\\Windows Defender` 主键下的
    旧值：该键 ACL 只给管理员读权限（必报拒绝访问，看着像"权限不够"），且客户端
    SKU 早已忽略它们 —— 只写真正生效的 Policies 分支（2 个策略值）。

    两个「前置」必须一起处理，否则关不干净：
      ① **SecurityHealthService**：服务键 ACL 只给管理员 ReadKey，
         直接写注册表会被拒 → 本工具经 **SCM（ChangeServiceConfig）** 写。
      ② **WaaSMedicSvc**：不禁它，Windows 会把前面的改动**悄悄改回来**。

    ⚠️ **普通模式下 WinDefend 是 PPL 进程、自我保护会拦写入，且改完必须
       重启才生效**。这里如实返回「需重启」；若写入被拒，界面会提示进安全模式。

    ## 「开启」= 全部还原

    优先按**关闭前抓的快照**写回 Start（`data/defender_orig.json`）；
    没有快照时退回默认值表，并**在结果里注明是猜的** ——
    `WdBoot`/`WdFilter` 的 Boot 启动值写错会让启动期驱动不加载，不能含糊。
    同时删策略键、清 `ServiceStartStates`（本就没有算过，有才尝试删）、重新启用 4 个计划任务。
    """
    enabled = bool(enabled)
    results = []
    tamper = (_srv().defender_status() or {}).get("tamper")

    def _pg(fmt, *a):
        """上报一条进度（可选）。任何异常都不许打断主流程。"""
        if progress is None:
            return
        try:
            progress(fmt % a if a else fmt)
        except Exception:
            pass

    if not enabled:
        # ---------- 全关闭 ----------
        # ① 先存快照（只在首次），别把「已禁用的值」当原始值
        _pg("保存关闭前的原值快照…")
        saved, n_skip = _def_snapshot_save()
        if saved:
            results.append({
                "name": "原值快照", "want": "保存", "ok": True,
                "note": "已记录关闭前的 Start 值，恢复时按它写回"
                        + ("（其中 %d 个当时已是禁用状态，恢复时按默认值处理）"
                           % n_skip if n_skip else "")})

        # ② 8 个服务/驱动全设 4
        _nc = len(_DEF_COMPONENTS)
        for _i, (name, kind, _dflt, _desc) in enumerate(_DEF_COMPONENTS):
            _pg("禁用服务/驱动 %d/%d：%s（%s）…", _i + 1, _nc, name, kind)
            ok, note = _svc_set_start(name, 4)
            results.append({"name": "%s（%s）" % (name, kind), "want": 4,
                            "ok": ok, "note": note})

        # ③ 策略键 + 实时保护策略
        # ⚠️ 不再写 HKLM\SOFTWARE\Microsoft\Windows Defender（_DEF_MAIN_KEY）主键下的
        #    那两个旧值（Disable*）：该键 ACL 只给 Administrators ReadKey → 管理员写
        #    也必报「拒绝访问」，界面看着像"权限不够"；而且自 2020 起客户端 SKU
        #    已忽略它们 —— 写了不生效还徒增失败项。只写真正生效的 Policies 分支（2 个值）。
        for _i, (key, val, typ) in enumerate(
                ((_DEF_POL, "DisableAntiSpyware", "REG_DWORD"),
                 (_DEF_RT_KEY, _DEF_RT_VALUE, "REG_DWORD"))):
            label = "%s \\ %s" % (key.rsplit("\\", 1)[-1], val)
            _pg("写入策略键 %d/%d：%s…", _i + 1, 2, label)
            try:
                reg_write(key, val, typ, 1)
                back = _srv()._reg_dword(key, val)
                results.append({"name": label, "want": 1, "ok": back == 1,
                                "note": "已写入并回读一致" if back == 1
                                        else "写入后回读=%r" % (back,)})
            except OSError as e:
                results.append({"name": label, "ok": False,
                                "note": (_denied_text("策略键")[:90]
                                         if isinstance(e, PermissionError)
                                         else str(e)[:60])})

        # ④ 4 个计划任务
        for _i, t in enumerate(_DEF_TASKS):
            _pg("禁用计划任务 %d/%d：%s…", _i + 1, len(_DEF_TASKS),
                t.rsplit("\\", 1)[-1])
            ok, note = set_task(t, False)
            results.append({"name": "计划任务 %s" % t.rsplit("\\", 1)[-1],
                            "want": "禁用", "ok": ok, "note": note})

        # ⑤ 回读复核：8 个组件里还有几个没被禁掉
        _pg("复核（逐个回读）…")
        st = _srv().defender_status()
        left = st.get("remaining") or []
        results.append({
            "name": "复核", "want": "8 个组件全部禁用",
            "ok": not left,
            "note": ("已全部禁用（重启后生效）" if not left
                     else "仍未禁用：%s。普通模式下 WinDefend 有 PPL 自我保护，"
                          "请**进安全模式**再执行一次（本页有说明）"
                          % "、".join(left))})
    else:
        # ---------- 全部还原 ----------
        _pg("读取关闭前记录的原值…")
        vals, guessed, snap_note = _def_snapshot_restore_values()
        if guessed:
            note = ((snap_note + "；" if snap_note else "")
                    + "下面按 **Windows 默认值**恢复（WdBoot/WdFilter=0 Boot、"
                      "WinDefend=2、其余=3）；若你之前手工改过，请核对一遍")
        else:
            note = snap_note or ("已按关闭前记录的原值恢复（%d 项）" % len(vals))
        results.append({"name": "原值快照", "want": "读取",
                        "ok": not guessed, "note": note})
        _nc2 = len(_DEF_COMPONENTS)
        for _i, (name, kind, dflt, _desc) in enumerate(_DEF_COMPONENTS):
            _pg("恢复服务/驱动 %d/%d：%s（%s）…", _i + 1, _nc2, name, kind)
            want = vals.get(name)
            want = dflt if want is None else int(want)
            ok, note = _svc_set_start(name, want)
            results.append({"name": "%s（%s）" % (name, kind), "want": want,
                            "ok": ok, "note": note})

        for _i, (key, val) in enumerate(
                ((_DEF_POL, "DisableAntiSpyware"),
                 (_DEF_RT_KEY, _DEF_RT_VALUE))):
            label = "%s \\ %s" % (key.rsplit("\\", 1)[-1], val)
            _pg("清理策略键 %d/%d：%s…", _i + 1, 2, label)
            try:
                reg_delete(key, val)
                left = _srv()._reg_dword(key, val)
                results.append({"name": label, "want": "删除",
                                "ok": left is None,
                                "note": "已删除" if left is None
                                        else "删除后仍读到 %r" % (left,)})
            except OSError as e:
                results.append({"name": label, "ok": False,
                                "note": (_denied_text("策略键")[:90]
                                         if isinstance(e, PermissionError)
                                         else str(e)[:60])})
        # 更新侧留下的 ServiceStartStates 会让 Defender 干脆不启动。
        # ⚠️ 它在 HKLM\SOFTWARE\Microsoft\Windows Defender 下（Administrators ACL 只读）：
        #    本来就没有 → 直接算过（别每次恢复都报一条"失败"）；真有时再尝试删。
        if not reg_read(_DEF_MAIN_KEY, "ServiceStartStates")[0]:
            results.append({"name": "ServiceStartStates", "want": "无需清理",
                            "ok": True, "note": "系统里本就没有这个值"})
        else:
            try:
                reg_delete(_DEF_MAIN_KEY, "ServiceStartStates")
                left = _srv()._reg_dword(_DEF_MAIN_KEY, "ServiceStartStates")
                results.append({"name": "ServiceStartStates", "want": "删除",
                                "ok": left is None,
                                "note": "已删除（留着会让 Defender 不启动）"
                                        if left is None
                                        else "删除后仍读到 %r" % (left,)})
            except OSError as e:
                results.append({"name": "ServiceStartStates", "ok": False,
                                "note": "该值受系统保护删不掉（%s）；不删也能恢复 "
                                        "Defender，顽固时可在安全模式下用 regedit 删"
                                        % (str(e)[:36] or "拒绝访问")})

        for _i, t in enumerate(_DEF_TASKS):
            _pg("启用计划任务 %d/%d：%s…", _i + 1, len(_DEF_TASKS),
                t.rsplit("\\", 1)[-1])
            ok, note = set_task(t, True)
            results.append({"name": "计划任务 %s" % t.rsplit("\\", 1)[-1],
                            "want": "启用", "ok": ok, "note": note})

        _pg("复核（读回实时保护状态）…")
        st = _srv().defender_status()
        results.append({
            "name": "复核", "want": "实时保护恢复",
            "ok": bool(st.get("realtime")),
            "note": ("实时保护已恢复" if st.get("realtime")
                     else "读回实时保护仍是关闭；**需重启**后才会真正恢复"
                          + ("；篡改防护开着，可能被改回去" if tamper else ""))})

    # 篡改防护开着时，任何写入都可能被回滚 —— 统一提示（不谎报成功）
    if tamper and any(not r.get("ok") for r in results):
        results.append({
            "name": "篡改防护", "want": "需要先关闭", "ok": False,
            "note": "**篡改防护正在开启**，Windows 会把改动改回去。"
                    "请先在「Windows 安全中心 → 病毒和威胁防护 → 管理设置」"
                    "里关闭篡改防护，再执行一次"})
    return results


def _process_image_path(pid):
    """按 PID 查进程完整路径（只读；权限不足时返回空串）。"""
    h = _k32.OpenProcess(_PROC_QUERY_LIMITED, False, int(pid))
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        sz = wt.DWORD(1024)
        if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
            return buf.value or ""
    except Exception:
        pass
    finally:
        _k32.CloseHandle(h)
    return ""


def _rm_get_list(session):
    """RmGetList 两段式：先 NULL 探数量（ERROR_MORE_DATA），再按数量取回。
    返回 list[RM_PROCESS_INFO]；失败返回 None。"""
    needed = wt.UINT(0)
    count = wt.UINT(0)
    reboot = wt.DWORD(0)
    rc = _rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count),
                       None, ctypes.byref(reboot))
    if rc == ERROR_MORE_DATA:
        n = int(needed.value)
        if n <= 0:
            return []
        arr = (RM_PROCESS_INFO * n)()
        count.value = n
        rc2 = _rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count),
                            arr, ctypes.byref(reboot))
        if rc2 == 0:
            return [arr[i] for i in range(int(count.value))]
        return None
    if rc == 0:
        return []
    return None


def kill_processes(pids):
    """写操作（仅在用户二次确认后调用）：逐 PID TerminateProcess。

    系统关键进程（services.guard.PROTECTED_PROCS）命中即跳过，返回里计入
    protected 并说明，绝不尝试结束。返回
    {"ok": [pid...], "fail": [(pid, 中文原因)...], "protected": [name...]}，
    永不抛异常。
    """
    ok, fail, protected = [], [], []
    for pid in pids:
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            fail.append((pid, "PID 无效"))
            continue
        if pid <= 4:
            fail.append((pid, "系统核心进程（PID %d）不允许结束" % pid))
            continue
        # 白名单护栏：按 PID 反查映像名，命中系统关键进程就跳过
        try:
            img = _process_image_path(pid)
            pname = os.path.basename(img) if img else ""
        except Exception:
            pname = ""
        if is_protected(pname):
            protected.append(pname or ("PID %d" % pid))
            continue
        h = _k32.OpenProcess(0x0001 | 0x1000, False, pid)   # TERMINATE | QUERY_INFO
        if not h:
            fail.append((pid, "OpenProcess 失败（权限不足或进程已退出）"))
            continue
        try:
            if _k32.TerminateProcess(h, 1):
                ok.append(pid)
            else:
                fail.append((pid, "TerminateProcess 失败（权限不足）"))
        finally:
            _k32.CloseHandle(h)
    return {"ok": ok, "fail": fail, "protected": protected}


def trim_process(pid):
    """把指定进程的工作集换出到页面文件（-1/-1 = 交给系统按需重新换入）。

    注意：`SetProcessWorkingSetSize` 必须走已声明 argtypes 的 `_k32`，否则
    SIZE_T(-1) 会溢出（历史 bug：ArgumentError / OverflowError: int too long
    to convert）。且必须看返回值 —— 早期实现无论成败都 return True，
    界面显示"已整理"而系统其实什么都没发生。
    """
    PROCESS_QUERY_INFORMATION = 0x0400
    PROCESS_SET_QUOTA = 0x0100
    h = _k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA, False, int(pid))
    if not h:
        return False
    try:
        return bool(_k32.SetProcessWorkingSetSize(h, ctypes.c_size_t(-1),
                                                  ctypes.c_size_t(-1)))
    finally:
        _k32.CloseHandle(h)


def trim_all():
    ok = 0
    total = 0
    for p in _srv().list_processes(limit=10 ** 6):
        total += 1
        if p["mem"] < 8 * 1024 * 1024:
            continue
        if trim_process(p["pid"]):
            ok += 1
    return ok, total


# 必须在 `_OWN_ROOT` 子树下 —— 这样 `own_state_export()` 会自动把它带进配置档案。
#
# 为什么需要它：禁用**启动项 / 服务 / 计划任务**改的是 **Windows 自己的状态**
# 任何「这是谁干的」的线索。换台机器时那边只会看到「都是启用的」——
# 这是「配置档案覆盖不全」的另一处缺口（与右键菜单禁用同理）。
#
# ⚠️ 记录**不是**系统状态本身，只是「把这个动作再做一次」的凭据；
#    导入时按本机实况算差集，本机已经禁用的不重复提示。
_REC_ROOT = _OWN_ROOT + r"\DisabledByTool"


_REC_KINDS = ("startup", "service", "task")


_REC_MAX = 300


# Defender 的 4 个计划任务由它自己那套快照/还原逻辑管，且属**本机**状态 →
# 不进这里的通用记录，免得换台机器上莫名去禁 Windows Defender 的任务。
_REC_SKIP_TASKS = (r"\Microsoft\Windows\Windows Defender",)


def _rec_ident(kind, d):
    """一条记录的身份（同一种动作只留一条）。"""
    if kind == "startup":
        return "%s|%s|%s|%s" % (d.get("hive"), d.get("sub"), d.get("name"),
                                1 if d.get("folder") else 0)
    if kind == "service":
        return str(d.get("name") or "")
    return str(d.get("full") or "")


def _rec_label(kind, d):
    if kind == "startup":
        return "%s（%s）" % (d.get("name"), d.get("hive"))
    if kind == "task":
        return str(d.get("full") or "").rsplit("\\", 1)[-1]
    return str(d.get("name") or "")


def disabled_record_label(kind, d):
    """给界面用的条目名（公开别名，别让 app 去碰下划线函数）。"""
    return _rec_label(kind, d)


def disabled_records(kind=None):
    """读记录：`{kind: [dict, ...]}`，每个 dict 带 `kind` 字段。"""
    out = {}
    for k in _REC_KINDS:
        if kind is not None and k != kind:
            continue
        items = []
        for _nm, _typ, data in _reg_values("HKCU", "%s\\%s" % (_REC_ROOT, k),
                                           _REC_MAX):
            try:
                d = json.loads(data)
            except (TypeError, ValueError):
                continue          # 读不动的条目跳过，不猜
            if isinstance(d, dict):
                d["kind"] = k
                items.append(d)
        out[k] = items
    return out


def _rec_save(kind, items):
    """整类重写（条目只有几条，重写最省心，也避免残留旧下标）。

    ⚠️ `reg_write` / `reg_delete` 收的是**带 hive 的完整路径**（`HKCU\\...`），
    而 `_reg_values` 是 `(hive, sub)` 两段式 —— 两者别混（混了会静默写不进去）。
    """
    full = "HKCU\\%s\\%s" % (_REC_ROOT, kind)
    for i in range(min(len(items) + 8, _REC_MAX)):
        try:
            reg_delete(full, str(i))
        except (OSError, ValueError):
            pass
    for i, d in enumerate(items):
        payload = dict((k, v) for k, v in d.items() if k != "kind")
        reg_write(full, str(i), "REG_SZ",
                  json.dumps(payload, ensure_ascii=False))
    if not items:
        # 清空后把空壳键也删掉（`reg_delete` 只删值、不删键）
        try:
            winreg.DeleteKey(_HIVE_KEYS.get("HKCU"),
                             "%s\\%s" % (_REC_ROOT, kind))
        except (OSError, AttributeError):
            pass
    return len(items)


def disabled_record_add(kind, **fields):
    """记一条「本工具禁用了它」。**记录失败绝不影响主流程**（记录是附加品）。"""
    try:
        cur = disabled_records(kind).get(kind) or []
        ident = _rec_ident(kind, fields)
        cur = [x for x in cur if _rec_ident(kind, x) != ident]
        cur.append(fields)
        _rec_save(kind, cur)
        return True
    except (OSError, TypeError, ValueError):
        return False


def disabled_record_del(kind, **fields):
    """已启用 → 记录要删掉（留着会让别处以为它还被禁着）。"""
    try:
        cur = disabled_records(kind).get(kind) or []
        ident = _rec_ident(kind, fields)
        keep = [x for x in cur if _rec_ident(kind, x) != ident]
        if len(keep) != len(cur):
            _rec_save(kind, keep)
        return True
    except (OSError, TypeError, ValueError):
        return False


def _startup_already_off(d):
    """启动项现在是不是「已禁用」？拿不准返回 None（交给执行方自己复核）。"""
    kind = _APPR_KIND.get(d.get("sub"))
    if d.get("folder") or not kind:
        return None
    return _approved_state(kind, d.get("name")) is False


def _task_state_map():
    """{完整任务名: 状态中文}。读不到就返回空 dict（那就都得再试一次）。"""
    try:
        return dict(("%s%s" % ((t.get("path") or "\\"), t.get("name")),
                     t.get("state")) for t in (list_tasks() or []))
    except Exception:
        return {}


def disabled_records_pending(records=None):
    """按记录筛出**本机还没禁用**的那些（= 真正需要补做的）。"""
    recs = records if records is not None else disabled_records()
    pend = list(recs.get("startup") or [])
    pend = [d for d in pend if _startup_already_off(d) is not False]
    for d in (recs.get("service") or []):
        if _svc_start_value(d.get("name")) != 4:
            pend.append(d)
    tasks = recs.get("task") or []
    if tasks:
        smap = _task_state_map()
        for d in tasks:
            if smap.get(str(d.get("full"))) != "已禁用":
                pend.append(d)
    return pend


def disabled_records_apply(pending=None):
    """把「待补做」的项逐个再禁用一次。返回逐项结果，**成败如实报**。"""
    items = pending if pending is not None else disabled_records_pending()
    res = []
    for d in items:
        k = d.get("kind")
        if k == "startup":
            r = set_startup_enabled(d.get("hive"), d.get("sub"), d.get("name"),
                                    bool(d.get("folder")), on=False)
            res.append({"kind": k, "name": _rec_label(k, d),
                        "ok": bool(r.get("ok")), "note": r.get("msg", "")})
        elif k == "service":
            ok, note = set_service(d.get("name"), "disable")
            res.append({"kind": k, "name": _rec_label(k, d),
                        "ok": ok, "note": note})
        elif k == "task":
            ok, note = set_task(d.get("full"), False)
            res.append({"kind": k, "name": _rec_label(k, d),
                        "ok": ok, "note": note})
    return res


# 32 位组件在 HKCR\Wow6432Node\CLSID 下；两类都要看，否则 32 位程序全被漏掉
_CLSID_ROOTS = ("CLSID", r"WOW6432Node\CLSID")


def disable_component(clsid, enable=False):
    """禁用/启用一个 COM 组件：**移到 HKCU 影子区**（不是删），可一键还原。
    """
    shadow_root = r"Software\WinToolbox\DisabledComponents"
    shadow = "%s\\%s" % (shadow_root, clsid)
    if winreg is None or not clsid:
        return {"ok": False, "msg": "参数无效"}
    already = _srv()._key_exists("HKCU", shadow)
    src = None
    for root in _CLSID_ROOTS:
        p = "%s\\%s" % (root, clsid)
        if _srv()._key_exists("HKCR", p):
            src = p
            break
    if enable:                                       # 还原：把影子区的搬回去
        if not already:
            return {"ok": False, "msg": "该组件不在禁用区（可能从未禁用）"}
        if not src:
            return {"ok": False, "msg": "原注册位置已不存在，无法还原"}
        try:
            _copy_tree("HKCU", shadow, "HKCR", src)
            reg_delete("HKCU" + shadow, None)
            return {"ok": True, "msg": "已还原为原 CLSID"}
        except Exception as e:
            return {"ok": False, "msg": "还原失败：%s" % str(e)[:60]}
    if already:
        return {"ok": False, "msg": "该组件已在禁用区"}
    if not src:
        return {"ok": False, "msg": "原注册位置已不存在"}
    try:
        _copy_tree("HKCR", src, "HKCU", shadow)
    except Exception as e:
        return {"ok": False, "msg": "移动失败：%s" % str(e)[:60]}
    try:
        _delete_tree(_HIVE_KEYS["HKCR"], src)         # 真删原位置 → 才算禁用
    except Exception as e:
        reg_delete("HKCU" + shadow, None)             # 回滚影子区
        return {"ok": False, "msg": "移除原键失败：%s" % str(e)[:60]}
    return {"ok": True, "msg": "已禁用（原键已备份到 HKCU 影子区，可一键还原）"}


def _copy_tree(hive, src, dhive, dst):
    """把一个注册表子树深拷贝到另一个 hive（组件禁用/还原用）。"""
    if winreg is None:
        raise OSError("无winreg")
    root = _HIVE_KEYS[hive]
    droot = _HIVE_KEYS[dhive]
    with winreg.OpenKey(root, src, 0, winreg.KEY_READ) as k:
        names, sub = [], []
        n = winreg.QueryInfoKey(k)[1]
        for i in range(n):
            try:
                vn, data, typ = winreg.EnumValue(k, i)
                names.append((vn, typ, data))
            except OSError:
                continue
        m = winreg.QueryInfoKey(k)[0]
        for i in range(m):
            try:
                sub.append(winreg.EnumKey(k, i))
            except OSError:
                continue
    # 先取完名字与子键再写，避免持有同一 key 时重入
    with winreg.CreateKeyEx(droot, dst, 0, winreg.KEY_ALL_ACCESS) as dk:
        for vn, typ, data in names:
            try:
                winreg.SetValueEx(dk, vn, 0, typ, data)
            except OSError:
                continue
    for s in sub:
        _copy_tree(hive, src + "\\" + s, dhive, dst + "\\" + s)


# 系统还原点：列出 / 新建 / 删除
# ⚠️ 三条实测得来的硬约束（改之前先读完，别再走老路）：
#
# 1) **Windows 没有 `Remove-ComputerRestorePoint` 这个命令。**
#    一个（SystemRestore 模块只提供 Get / Checkpoint-Computer）。
#    早先 `remove_restore_point` 调的就是这个不存在的命令 → PowerShell 报
#    「找不到命令」→ 一个都没删 → 回读发现还在 → 界面报「删除未生效」，
#    看起来像功能坏了，实际是**命令名从一开始就是错的**。
#
# 2) **正确途径是对象上的 `.Delete()`**：`Get-ComputerRestorePoint` 返回
#    `System.Management.ManagementObject`（OutputType:
#    它带 4 个 `Delete` 重载，0 参那个就是入口。
#
# 3) **不能用退出码判成败**：`powershell -Command` 遇到 WMI/CIM 抛出的
#    ErrorRecord 时**退出码仍然是 0**（实测 `rc=0` 而输出里全是「拒绝访问」）。
#    `; 'OK'` 这种「失败也会打出来」的哨兵同样是假的 —— 实测
#    `Checkpoint-Computer` 失败时 stdout 里 `OK` 和报错**同时存在**。
#    配 `-ErrorAction Stop`，让成功标记和失败原因**互斥**（实测无 admin 时
#    只出 `SRP_ERR:拒绝访问`，一个 SRP_OK 都没有）。
_SRP_OK = "SRP_OK"


_SRP_NOTFOUND = "SRP_NOTFOUND"


_SRP_ERR = "SRP_ERR:"


def _rp_first_error(text):
    """从 PowerShell 的多行报错里挑出第一句有信息量的话。
    """
    skip = ("所在位置", "CategoryInfo", "FullyQualifiedErrorId", "At line:")
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("+", "~", "-")):
            continue
        if any(k in line for k in skip):
            continue
        if line.startswith(" char:") or line.startswith("位置"):
            continue
        return _rp_zh(line[:180])
    return ""


# PowerShell 的报错是英文（Access denied / 拒绝访问…），而界面全中文。
# 只翻这几个真正会命中的 —— 目的是让用户看懂「为什么没删掉」，
# 不是做完整的错误码翻译表。
_RP_ERR_ZH = (
    ("access is denied", "没有权限（需要以管理员身份运行本程序）"),
    ("access denied", "没有权限（需要以管理员身份运行本程序）"),
    ("拒绝访问", "没有权限（需要以管理员身份运行本程序）"),
    ("the service cannot be started", "系统还原服务（VSS）没启动 —— "
                                       "系统保护处于关闭状态"),
    ("cannot be started", "系统还原服务（VSS）没启动 —— 系统保护处于关闭状态"),
    ("system protection is off", "系统保护处于关闭状态"),
    ("system restore is disabled", "系统还原功能已被禁用"),
    ("not enough memory", "内存不足"),
    ("not enough space", "磁盘空间不足"),
    ("timed out", "操作超时（系统响应太慢，可以稍后再试）"),
    ("timeout", "操作超时（系统响应太慢，可以稍后再试）"),
)


def _rp_zh(msg):
    """把 PowerShell 的英文报错翻成一句中文（命中不了就原样返回）。"""
    low = (msg or "").lower()
    for key, zh in _RP_ERR_ZH:
        if key in low:
            return zh
    return msg


def _rp_run(script, timeout=180):
    """跑一段还原点 PowerShell，返回 `(状态, 原因)`。
    """
    rc, out = ps(script, timeout=timeout)
    text = (out or "").strip()
    err = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line == _SRP_OK:
            return "ok", ""
        if line.startswith(_SRP_ERR):
            err = _rp_zh(line[len(_SRP_ERR):].strip()[:180])
        elif line == _SRP_NOTFOUND:
            return "notfound", ""
    # 一个哨兵都没打出来 = 脚本自己没跑起来（语法错 / 宿主异常）
    return "err", err or _rp_first_error(text) or "PowerShell 没有返回任何结果"


def _open_process(pid, access=None):
    k32 = _k32
    acc = access if access is not None else (_PROCESS_SET_INFORMATION |
                                             _PROCESS_QUERY_LIMITED_INFORMATION)
    h = k32.OpenProcess(acc, False, int(pid))
    if _bad_handle(h):
        # 首次失败：目标可能是受保护进程。管理员进程默认**未启用**
        # SeDebugPrivilege，临时启用后再试一次能打开更多进程（PPL 仍打不开，
        # 但一般系统服务 / 普通进程的高权限句柄能拿到）。进程退出即失效。
        try:
            _enable_privilege("SeDebugPrivilege")
            h = k32.OpenProcess(acc, False, int(pid))
        except Exception:
            pass
    return k32, h


# ---- Windows 可选功能开关（D5）----
# 枚举用 PowerShell（信息全、含中文描述、JSON 解析最稳），切换用 DISM。
_FEATURE_RISK = {
    # 内置只读字典：这些功能禁用会影响老旧软件 / 增加攻击面，切换前需要更重确认。
    "SMB1Protocol": {"risk": True, "desc": "SMB 1.0（老旧协议，存在安全风险）"},
    "NetFx3": {"risk": False, "desc": ".NET Framework 3.5（含 2.0/3.0）"},
    "Microsoft-Hyper-V-All": {"risk": False, "desc": "Hyper-V 虚拟化平台"},
    "Microsoft-Windows-Subsystem-Linux": {"risk": False, "desc": "适用于 Linux 的 Windows 子系统 (WSL)"},
    "VirtualMachinePlatform": {"risk": False, "desc": "虚拟机平台"},
    "TelnetClient": {"risk": False, "desc": "Telnet 客户端（明文协议，谨慎开启）"},
}

# ---- 功能中文说明（D5 / P2）----
# 纯静态只读字典：键是 Windows 的英文 FeatureName（DISM/PowerShell 报的那个），
# 值是一句中文说明 —— 界面上「功能名」列下面/悬浮提示显示它。
# 字典里没有的功能一律显示「—」，**绝不按名字猜**（猜错比留空更误导用户）。
_FEATURE_DESC = {
    # .NET / 老运行库
    "NetFx3": ".NET Framework 3.5（含 2.0 / 3.0），很多老软件和安装包依赖它",
    "NetFx4-AdvSrvs": ".NET Framework 4.x 高级服务（WCF HTTP 激活等）",
    "NetFx4Extended-ASPNET45": ".NET Framework 4.x 的 ASP.NET 4.5 扩展支持",
    "NetFx3-WCF-HTTP-Activation45": ".NET Framework 3.5 的 WCF HTTP 激活组件",
    "WCF-Services45": ".NET Framework 4.5 的 WCF 服务（服务端托管用）",
    "WCF-TCP-PortSharing45": ".NET Framework 4.5 的 WCF TCP 端口共享",
    # 虚拟化
    "Microsoft-Hyper-V-All": "Hyper-V 全套虚拟化平台（可与 WSL2 / 沙盒共用）",
    "Microsoft-Hyper-V": "Hyper-V 虚拟机管理程序本体",
    "Microsoft-Hyper-V-Management-PowerShell": "Hyper-V 的 PowerShell 管理模块",
    "Microsoft-Hyper-V-Tools-All": "Hyper-V 管理工具（图形界面 / 命令行）",
    "VirtualMachinePlatform": "虚拟机平台：WSL2、Android 子系统、沙盒的底层依赖",
    "Containers": "Windows 容器运行时（跑 Docker / 容器镜像用）",
    "Containers-DisposableClientVM": "Windows 沙盒：一次性桌面环境，关窗即销毁",
    "Microsoft-Windows-Subsystem-Linux": "适用于 Linux 的 Windows 子系统 (WSL)，在 Windows 里跑 Linux",
    # 网络与共享
    "SMB1Protocol": "SMB 1.0/CIFS 文件共享（老旧协议，已被勒索病毒大量利用）",
    "SMB1Protocol-Client": "SMB 1.0 客户端（访问老 NAS / 老打印机才需要）",
    "SMB1Protocol-Server": "SMB 1.0 服务端（对外提供老式共享，风险更高）",
    "SMB1Protocol-Deprecation": "SMB 1.0 的自动卸载开关（关掉后系统可能不再自动移除它）",
    "TelnetClient": "Telnet 客户端（明文传输账号密码，仅排障时临时开启）",
    "TFTP-Client": "TFTP 客户端（无认证的简易文件传输，刷路由器时常用）",
    "Simple-TCPIP": "简单 TCP/IP 服务（极老的 UNIX 打印/字符服务）",
    "SNMP": "SNMP 简单网络管理协议（被网管软件采集状态时需要）",
    "WMISnmpProvider": "WMI 的 SNMP 提供程序（把网管数据接进 WMI）",
    "RAS-RIP-Listener": "RIP 路由监听（拨号/VPN 场景的老式路由协议）",
    "Windows-Defender-ApplicationGuard": "Defender Application Guard（在隔离容器里开不受信任的网页）",
    # 服务器 / Web
    "IIS-WebServerRole": "IIS Web 服务器（本机架网站 / 提供 HTTP 服务）",
    "IIS-WebServer": "IIS 核心 Web 服务",
    "IIS-ManagementConsole": "IIS 管理器图形界面",
    "IIS-ASP-NET45": "IIS 上运行 ASP.NET 4.5 网站的支持",
    "IIS-FTPServer": "IIS 的 FTP 服务端",
    "MSMQ-Server": "消息队列服务端（企业软件之间异步传消息）",
    "Windows-Server-Backup": "Windows Server 备份组件（服务器版才有）",
    # 多媒体与老旧组件
    "WindowsMediaPlayer": "旧版 Windows Media Player（新版系统默认只留 Media Player）",
    "MediaPlayback": "媒体播放基础组件（部分播放器 / 解码依赖它）",
    "WindowsMediaPlayer_32bit": "32 位旧版 Windows Media Player",
    "DirectPlay": "DirectPlay：DirectX 的老联网/多人游戏组件，只有老游戏要它",
    "WindowsMediaPlayer-OCR": "旧版 Media Player 的 OCR / 编码附属组件",
    "Printing-Foundation-Features": "打印基础框架（打印机/PDF 打印依赖）",
    "Printing-Foundation-InternetPrinting-Client": "Internet 打印客户端（走 IPP 连网络打印机）",
    "FaxServicesClientPackage": "Windows 传真和扫描（收发传真、扫描仪向导）",
    "Printing-XPSServices-Features": "XPS 文档与打印支持（部分老打印机驱动要它）",
    "WorkFolders-Client": "工作文件夹客户端（企业文件同步，家用一般不需要）",
    # 开发 / 调试 / 系统工具
    "MicrosoftWindowsPowerShellRoot": "Windows PowerShell 引擎（脚本、自动化都靠它）",
    "MicrosoftWindowsPowerShell": "Windows PowerShell 主模块",
    "MicrosoftWindowsPowerShellISE": "PowerShell ISE 图形脚本编辑器（旧版工具，已被 VS Code 取代）",
    "Microsoft-Windows-Subsystem-Linux-Optional": "WSL 的可选附属（与 WSL 一起安装）",
    "Windows-Identity-Foundation": "Windows Identity Foundation（.NET 的声明式身份框架）",
    "MicrosoftWindowsBackupAndRestore": "Windows 7 时代的备份与还原（已由文件历史取代）",
    "Client-DeviceLockdown": "设备锁定 / 展台模式（把电脑锁成单一应用）",
    "Client-EmbeddedShellLauncher": "嵌入式外壳启动器（POS / 工控机换外壳用）",
    "Client-EmbeddedHandwriting": "嵌入式手写组件（触摸设备手写输入）",
    "Windows-Defender-ApplicationGuard-NetworkIsolation": "Application Guard 的网络隔离策略",
    "HypervisorPlatform": "Windows 虚拟机监控程序平台（第三方虚拟机的加速层）",
    "MicrosoftWindowsSubsystemForLinux": "WSL 的另一处登记名（部分系统版本用它）",
    "Internet-Explorer-Optional-amd64": "旧版 Internet Explorer 11（部分内网系统仍要求）",
    "Microsoft-Windows-InternetExplorer-Optional": "Internet Explorer 11 可选组件（新版系统正在移除）",
    "ActiveDirectory-PowerShell": "AD 的 PowerShell 模块（域管理用，家用不需要）",
    "DirectoryServices-ADAM": "AD LDS 轻量目录服务（小型目录数据库）",
    "Microsoft-Windows-Search-Engine": "Windows 搜索索引引擎（文件内容搜索依赖它）",
    "SearchEngine-Client-Package": "Windows 搜索客户端组件",
}


def feature_desc(name):
    """查内置中文说明（只读）。找不到返回「—」，**不猜**。"""
    key = str(name or "")
    return _FEATURE_DESC.get(key) or "—"



def optional_features():
    """PowerShell `Get-WindowsOptionalFeature -Online | ConvertTo-Json`。

    返回 [{name, state, restart}]，state ∈ {Enabled, Disabled,
    DisabledWithPayloadRemoved}；restart=True 表示需要重启才生效。
    """
    script = (
        "Get-WindowsOptionalFeature -Online | "
        "Select-Object FeatureName,State,RestartNeeded | ConvertTo-Json"
    )
    rc, out = ps(script, timeout=120)
    if rc != 0 or not out.strip():
        return []
    try:
        data = json.loads(out.strip())
    except ValueError:
        # ConvertTo-Json 对单条会输出对象、多条输出数组，先尽量整段解析
        return []
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    feats = []
    for d in data:
        if not isinstance(d, dict):
            continue
        name = d.get("FeatureName")
        if not name:
            continue
        st = str(d.get("State") or "Disabled")
        if st.lower() == "enabled":
            state = "Enabled"
        elif st.lower() == "disabledwithpayloadremoved":
            state = "DisabledWithPayloadRemoved"
        else:
            state = "Disabled"
        feats.append({"name": name, "state": state,
                      "restart": bool(d.get("RestartNeeded"))})
    return feats


def set_optional_feature(name, enable):
    """DISM `/Online /{Enable,Disable}-Feature /FeatureName:<name> /All /NoRestart`。

    返回 {ok, msg, restart}。执行后由调用方回读复核状态。
    """
    verb = "Enable-Feature" if enable else "Disable-Feature"
    cmd = ["Dism", "/Online", "/%s" % verb, "/FeatureName:%s" % name,
           "/All", "/NoRestart"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="mbcs", errors="replace",
                           timeout=300, creationflags=0x08000000)
    except subprocess.TimeoutExpired:
        return {"ok": False, "msg": "DISM 执行超时（>300s）", "restart": False}
    except Exception as e:
        return {"ok": False, "msg": "%s: %s" % (type(e).__name__, e),
                "restart": False}
    txt = ((r.stdout or "") + (r.stderr or "")).strip()
    ok = r.returncode == 0
    tail = txt.splitlines()
    msg = ("执行成功" if ok
           else ("执行失败：%s" % (tail[-1][:160] if tail else "无输出")))
    restart = ("restart" in txt.lower()) or ("重新启动" in txt)
    return {"ok": ok, "msg": msg, "restart": restart,
            "manual_cmd": " ".join(cmd) if not ok else ""}


