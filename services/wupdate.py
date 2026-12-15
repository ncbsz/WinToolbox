# -*- coding: utf-8 -*-
"""Windows 更新修复（基于 0x80070003 复盘 playbook）。

分阶段定位 → 权威日志（setuperr.log / 事件日志）→ 最低层错误码翻译 →
ESP 分区类型 GUID 检查 + 修复（Set-Partition，备份 + 回读 + 可回滚）。

只读诊断不写任何系统状态；唯一的写操作是 esp_fix()：把被改写的
ESP 分区 GPT 类型改回标准值（写前把原值存到 WinToolbox_Data/backup/wupdate/）。
常规「重置更新组件」复用 server.win_update_repair。
"""

import json
import os
import re
import time

from services._win import DATA_ROOT, is_admin, log_write, ps

ESP_GPT = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
ESP_GPT_BRACED = "{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}"

# 常见 GPT 分区类型 GUID（标准值；不在此表且非空 → 疑似被改写）
KNOWN_GPT = {
    ESP_GPT,
    "e3c9e316-0b5c-4db8-817d-f92df00215ae",   # MSR
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac",   # Recovery
    "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7",   # Basic data
    "5808c8aa-7e8f-42e0-85d2-e1e90434cfb3",   # LDM metadata
    "af9b60a0-1431-4f62-bc68-3311714a69ad",   # LDM data
    "0fc63daf-8483-4772-8e79-3d69d8477de4",   # Linux filesystem
    "21686148-6449-6e6f-744e-656564454649",   # BIOS boot
}

# 错误码 → (最低层语义, 典型方向)
WU_CODES = {
    "0x80070003": ("路径不存在", "目录缺失 / 卷或分区解析不到（系统分区或 ESP 类型被改常见）"),
    "0x80070002": ("文件不存在", "缺文件、安装包不完整或下载缓存被清"),
    "0x80070005": ("拒绝访问", "权限 / ACL / 文件被占用"),
    "0x80070070": ("空间不足", "清理磁盘空间后重试"),
    "0x80070057": ("参数错误", "格式 / 结构不符"),
    "0x80073d02": ("资源被占用", "有程序正在使用更新相关文件"),
    "0x800f0922": ("更新安装失败（组件 / 引导相关）", "常见于系统分区 / 引导 / 组件存储异常"),
    "0x80073712": ("组件存储损坏", "先跑 DISM /RestoreHealth"),
    "0x800f081f": ("找不到源文件", "DISM 需要指定源或联网"),
    "0x80070652": ("已有更新正在安装", "等待当前更新完成或重启"),
    "0x80240017": ("没有适用的更新包", "一般无害，可忽略"),
    "0x8024402c": ("连不上更新服务器（代理 / DNS）", "查网络、代理、DNS"),
}


def wu_explain(text):
    """从文本中找 0x…… 错误码 → [(code, 语义, 方向), ...]（去重、保序）。"""
    out, seen = [], set()
    for m in re.findall(r"0x[0-9A-Fa-f]{8}", text or ""):
        c = m.lower()
        if c in seen:
            continue
        seen.add(c)
        hit = WU_CODES.get(c)
        if hit:
            out.append((c, hit[0], hit[1]))
    return out


def _norm_gpt(g):
    return (g or "").strip().strip("{}").lower()


def _ps_json(script, timeout=120):
    """跑 PowerShell 脚本并把 stdout 里的 JSON 解析出来。返回 (obj|None, raw)。"""
    rc, txt = ps(script, timeout=timeout)
    s = (txt or "").strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j <= i:
        return None, s
    try:
        return json.loads(s[i:j + 1]), s
    except ValueError:
        return None, s


_DIAG_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{}
$svc=@()
foreach($n in @('wuauserv','bits','cryptsvc','UsoSvc','TrustedInstaller','DoSvc','AppReadiness')){
  $s=Get-Service -Name $n
  if($s){
    $c=Get-CimInstance Win32_Service -Filter ("Name='"+$n+"'")
    $svc+=@{n=$n;state=[string]$s.Status;start=[string]$c.StartMode}
  } else { $svc+=@{n=$n;state='missing';start=''} }
}
$o.svc=$svc
$ux='HKLM:\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings'
$o.ux=@{}
foreach($k in @('PauseFeatureUpdatesStartTime','PauseQualityUpdatesStartTime','PauseUpdatesExpiryTime','PauseFeatureUpdatesEndTime','PauseQualityUpdatesEndTime','FlightSettingsMaxPauseDays')){
  $p=Get-ItemProperty -Path $ux -Name $k
  if($p -and $p.$k -ne $null){ $o.ux[$k]=[string]$p.$k }
}
$o.pol=@{}
$pol='HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate'
foreach($k in @('NoAutoUpdate','UseWUServer','DisableWindowsUpdateAccess')){
  $p=Get-ItemProperty -Path $pol -Name $k
  if($p -and $p.$k -ne $null){ $o.pol[$k]=[string]$p.$k }
}
try { $o.free=[math]::Round((Get-PSDrive -Name ($env:SystemDrive.TrimEnd(':'))).Free/1GB,1) } catch {}
$parts=@()
try {
  foreach($p in Get-Partition){
    $gpt=''
    try { $gpt=[string]$p.GptType } catch {}
    $parts+=@{disk=[int]$p.DiskNumber;part=[int]$p.PartitionNumber;gpt=$gpt;size_mb=[math]::Round($p.Size/1MB);letter=[string]$p.DriveLetter;ptype=[string]$p.Type;sys=[bool]$p.IsSystem}
  }
} catch { $o.parts_err=[string]$_.Exception.Message }
$o.parts=$parts
$vols=@()
try { foreach($v in Get-Volume){ $vols+=@{letter=[string]$v.DriveLetter;label=[string]$v.FileSystemLabel;fs=[string]$v.FileSystem} } } catch {}
$o.vols=$vols
try { $o.tasks=@(Get-ScheduledTask -TaskPath '\Microsoft\Windows\UpdateOrchestrator\' -ErrorAction Stop).Count } catch { $o.tasks=-1 }
try { $o.re=(& reagentc /info 2>&1 | Out-String) } catch { $o.re='' }
$se=Join-Path $env:SystemRoot '$WINDOWS.~BT\Sources\Panther\setuperr.log'
try { if(Test-Path -LiteralPath $se){ $o.setuperr=(Get-Content -LiteralPath $se -Tail 40) -join "`n" } } catch {}
$ev=@()
try {
  $evs=Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-WindowsUpdateClient';Level=2;StartTime=(Get-Date).AddDays(-14)} -MaxEvents 5 -ErrorAction Stop
  foreach($e in $evs){ $ev+=@{t=$e.TimeCreated.ToString('MM-dd HH:mm');m=($e.Message -replace "\s+",' ')} }
} catch {}
$o.events=$ev
$o | ConvertTo-Json -Depth 6 -Compress
"""


def wu_diag():
    """只读诊断：分阶段定位 Windows 更新失败原因（不写任何系统状态）。

    返回 {ok, checks:[{name,status,detail}], verdict, advice, esp, bad, events}。
    esp = {disk, part, gpt, size_mb}（诊断发现类型 GUID 被改写时才有，供 esp_fix 用）。
    """
    obj, raw = _ps_json(_DIAG_PS, timeout=150)
    if obj is None:
        return {"ok": False, "checks": [],
                "verdict": "诊断脚本没有返回可解析的结果",
                "advice": "可以点「常规修复（重置更新组件）」后再试；或查看事件日志。",
                "esp": None, "bad": 0, "events": [], "raw": (raw or "")[:400]}

    checks = []
    bad = 0

    # ---- 1) 更新相关服务 ----
    svcs = {s.get("n"): s for s in (obj.get("svc") or []) if isinstance(s, dict)}
    probs = []
    for n in ("wuauserv", "bits", "cryptsvc", "UsoSvc", "DoSvc"):
        s = svcs.get(n) or {}
        if (s.get("state") or "") == "missing":
            probs.append("%s 服务缺失" % n)
        elif (s.get("start") or "").lower() == "disabled":
            probs.append("%s 被禁用" % n)
    detail = "，".join("%s=%s/%s" % (n, (svcs.get(n) or {}).get("start") or "?",
                                    (svcs.get(n) or {}).get("state") or "?")
                      for n in ("wuauserv", "bits", "cryptsvc", "UsoSvc", "DoSvc"))
    checks.append({"name": "更新相关服务", "status": "bad" if probs else "ok",
                   "detail": ("；".join(probs) + " · " + detail) if probs else detail})
    if probs:
        bad += 1

    # ---- 2) 策略 / 暂停 ----
    ux = obj.get("ux") or {}
    pol = obj.get("pol") or {}
    p_msgs = []
    for k in ("PauseFeatureUpdatesStartTime", "PauseQualityUpdatesStartTime",
              "PauseUpdatesExpiryTime", "PauseFeatureUpdatesEndTime",
              "PauseQualityUpdatesEndTime"):
        if ux.get(k):
            p_msgs.append("%s=%s" % (k, ux.get(k)))
    p_marks = []
    if ux.get("FlightSettingsMaxPauseDays"):
        # 只是「被人动过」的痕迹（第三方优化工具常见），不等于现在被暂停
        p_marks.append("最大暂停天数=%s（曾被改动过）" % ux.get("FlightSettingsMaxPauseDays"))
    for k in ("NoAutoUpdate", "UseWUServer", "DisableWindowsUpdateAccess"):
        v = pol.get(k)
        if v not in (None, "", "0", 0):
            p_marks.append("%s=%s" % (k, v))
    pstat = "warn" if (p_msgs or p_marks) else "ok"
    if str(pol.get("NoAutoUpdate")) == "1" or str(pol.get("DisableWindowsUpdateAccess")) == "1":
        pstat = "bad"
    checks.append({"name": "策略 / 暂停", "status": pstat,
                   "detail": "；".join(p_msgs + p_marks) or "未发现暂停或禁用策略"})
    if pstat == "bad":
        bad += 1

    # ---- 3) 系统盘空间 ----
    try:
        free = float(obj.get("free"))
    except (TypeError, ValueError):
        free = None
    if free is None:
        dstat, dtxt = "info", "读不到系统盘剩余空间"
    elif free < 10:
        dstat, dtxt = "bad", "系统盘仅剩 %.1f GB（功能更新需要 ≥15 GB）" % free
    elif free < 20:
        dstat, dtxt = "warn", "系统盘剩 %.1f GB，功能更新可能不够" % free
    else:
        dstat, dtxt = "ok", "系统盘剩 %.1f GB" % free
    checks.append({"name": "系统盘空间", "status": dstat, "detail": dtxt})
    if dstat == "bad":
        bad += 1

    # ---- 4) 系统分区（ESP）类型 GUID ----
    esp = None
    normal_esp = False
    parts = obj.get("parts") or []
    if obj.get("parts_err") or not parts:
        checks.append({"name": "系统分区（ESP）", "status": "info",
                       "detail": "分区信息不可用：%s"
                                 % ((obj.get("parts_err") or "Get-Partition 无结果") or "")[:100]})
    else:
        abn = []
        for p in parts:
            g = _norm_gpt(p.get("gpt"))
            if not g:
                continue
            if g == ESP_GPT:
                normal_esp = True
            elif g not in KNOWN_GPT:
                abn.append(p)
        if abn:
            cand = next((p for p in abn if 50 <= (p.get("size_mb") or 0) <= 2048), abn[0])
            esp = {"disk": cand.get("disk"), "part": cand.get("part"),
                   "gpt": _norm_gpt(cand.get("gpt")), "size_mb": cand.get("size_mb")}
            checks.append({"name": "系统分区（ESP）", "status": "bad",
                           "detail": "磁盘%s 分区%s（%s MB）类型 GUID=%s —— 非标准值，"
                                     "疑似被改写（标准 ESP=%s）"
                                     % (esp["disk"], esp["part"], esp["size_mb"],
                                        esp["gpt"], ESP_GPT)})
            bad += 1
        elif normal_esp:
            checks.append({"name": "系统分区（ESP）", "status": "ok",
                           "detail": "ESP 类型 GUID 正常（标准值）"})
        else:
            checks.append({"name": "系统分区（ESP）", "status": "warn",
                           "detail": "未发现标准 ESP 分区（可能是 Legacy 引导或读取受限）"})

    # ---- 5) Setup 权威日志 setuperr.log ----
    su = obj.get("setuperr") or ""
    sulow = su.lower()
    if "system partition" in sulow:
        checks.append({"name": "Setup 日志（setuperr）", "status": "bad",
                       "detail": "setuperr.log：Failed to retrieve system partition NT path"
                                 " —— Setup 取不到系统分区路径（指向 ESP 类型异常）"})
        bad += 1
    elif su.strip():
        _tail = " / ".join(x.strip() for x in su.strip().splitlines()[-2:])
        checks.append({"name": "Setup 日志（setuperr）", "status": "warn",
                       "detail": "有 setuperr.log 记录：%s" % _tail[:160]})
    else:
        checks.append({"name": "Setup 日志（setuperr）", "status": "ok",
                       "detail": "没有 setuperr.log（近期没有失败的安装 / 更新尝试）"})

    # ---- 6) 最近更新失败事件 ----
    evs = obj.get("events") or []
    if evs:
        tr = []
        for e in evs[:3]:
            codes = re.findall(r"0x[0-9A-Fa-f]{8}", e.get("m") or "")
            c0 = codes[0].lower() if codes else ""
            mean = WU_CODES.get(c0, (None, None))[0] if c0 else ""
            tr.append("%s %s%s" % (e.get("t"), c0 or "(无码)",
                                   (" → " + mean) if mean else ""))
        checks.append({"name": "最近更新失败事件", "status": "bad",
                       "detail": "；".join(tr)})
        bad += 1
    else:
        checks.append({"name": "最近更新失败事件", "status": "ok",
                       "detail": "近 14 天没有 WindowsUpdateClient 错误事件"})

    # ---- 7) 更新计划任务 ----
    tn = obj.get("tasks")
    if tn is None or tn == -1:
        checks.append({"name": "更新计划任务", "status": "info",
                       "detail": "读不到 UpdateOrchestrator 任务"})
    elif int(tn or 0) == 0:
        checks.append({"name": "更新计划任务", "status": "warn",
                       "detail": "\\Microsoft\\Windows\\UpdateOrchestrator\\ 下任务数为 0"
                                 "（可能被清理工具删了）"})
    else:
        checks.append({"name": "更新计划任务", "status": "ok",
                       "detail": "UpdateOrchestrator 任务 %d 个" % int(tn or 0)})

    # ---- 8) 恢复环境 WinRE ----
    re_txt = obj.get("re") or ""
    if "disabled" in re_txt.lower():
        checks.append({"name": "恢复环境（WinRE）", "status": "warn",
                       "detail": "reagentc：WinRE 已禁用"})
    elif re_txt.strip():
        checks.append({"name": "恢复环境（WinRE）", "status": "ok",
                       "detail": "WinRE 状态正常"})
    else:
        checks.append({"name": "恢复环境（WinRE）", "status": "info",
                       "detail": "读不到 reagentc /info"})

    # ---- 结论 ----
    verdict, advice = "未发现明确异常", "若仍更新失败，建议先看 setuperr.log / 事件日志。"
    if "system partition" in sulow and esp:
        verdict = "定位到主因：系统分区（ESP）的 GPT 类型 GUID 被改写"
        advice = ("点「修复 ESP 分区类型」把 磁盘%s 分区%s 改回标准 ESP（写前备份原值，可回滚）；"
                  "然后去 设置→Windows 更新 点「检查更新」，确认出现新的下载事件再下结论。"
                  % (esp["disk"], esp["part"]))
    elif esp:
        verdict = "系统分区（ESP）类型 GUID 被改写"
        advice = "如更新报 0x80070003 / 功能更新装不上，点「修复 ESP 分区类型」。"
    elif str(pol.get("NoAutoUpdate")) == "1" or str(pol.get("DisableWindowsUpdateAccess")) == "1":
        verdict = "自动更新被策略禁用（NoAutoUpdate / DisableWindowsUpdateAccess）"
        advice = "在 设置→Windows 更新 里恢复更新，或删除该策略后重试。"
    elif p_msgs:
        verdict = "更新被暂停：%s" % "；".join(p_msgs[:2])
        advice = "在 设置→Windows 更新 点「继续更新」解除暂停。"
    elif evs:
        verdict = "最近有 Windows 更新失败（见「最近更新失败事件」）"
        advice = "按错误码方向排查；常见可先试「常规修复（重置更新组件）」。"
    elif probs:
        verdict = "更新相关服务异常：%s" % "；".join(probs)
        advice = "点「常规修复（重置更新组件）」会恢复服务并重置缓存。"

    return {"ok": True, "checks": checks, "verdict": verdict, "advice": advice,
            "esp": esp, "bad": bad, "events": evs}


def esp_fix(disk, part, before=""):
    """把指定分区的 GPT 类型改回标准 ESP（写前备份原值 + 写后回读）。

    返回 {ok, note, before, after, rollback, backup}。
    """
    try:
        disk_i, part_i = int(disk), int(part)
    except (TypeError, ValueError):
        return {"ok": False, "note": "分区参数无效", "before": before,
                "after": "", "rollback": "", "backup": ""}
    if not is_admin():
        return {"ok": False, "note": "需要管理员权限", "before": before,
                "after": "", "rollback": "", "backup": ""}
    d = os.path.join(DATA_ROOT, "backup", "wupdate")
    backup = ""
    try:
        os.makedirs(d, exist_ok=True)
        backup = os.path.join(d, "esp_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
        with open(backup, "w", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "disk": disk_i, "part": part_i,
                                "before_gpt": before, "after_gpt": ESP_GPT},
                               ensure_ascii=False))
    except OSError as e:
        return {"ok": False, "note": "备份失败，未修改：%s" % e, "before": before,
                "after": "", "rollback": "", "backup": ""}

    _rc, out = ps("Set-Partition -DiskNumber %d -PartitionNumber %d -GptType '%s'"
                  % (disk_i, part_i, ESP_GPT_BRACED), timeout=60)
    _rc2, out2 = ps("(Get-Partition -DiskNumber %d -PartitionNumber %d).GptType"
                    % (disk_i, part_i), timeout=60)
    after = _norm_gpt(out2)
    ok = (after == ESP_GPT)
    note = ("已把 磁盘%d 分区%d 的 GPT 类型改回标准 ESP" % (disk_i, part_i)) if ok else \
           ("修改后回读不一致（当前=%s）：%s"
            % (after or (out2 or "").strip()[:60], (out or "").strip()[:160]))
    rollback = ""
    if before:
        rollback = ("Set-Partition -DiskNumber %d -PartitionNumber %d -GptType '{%s}'"
                    % (disk_i, part_i, before.strip("{}")))
    try:
        log_write("operation", "ESP GptType 修复 disk=%s part=%s before=%s after=%s ok=%s"
                  % (disk_i, part_i, before, after, ok))
    except Exception:
        pass
    return {"ok": ok, "note": note, "before": before, "after": after,
            "rollback": rollback, "backup": backup}
