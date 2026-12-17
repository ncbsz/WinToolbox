# -*- coding: utf-8 -*-
"""高级只读诊断：R34 WMI 仓库 / R35 引导 BCD / R36 权限 ACL / R39 更新编排任务。

全部**只读**：只调用查询类命令，不改注册表/服务/任务/分区。
每个函数返回 {"level": "ok"|"warn", "title": 一句结论, "lines": [细节...], "note": ""}。
"""

import json

from services._win import ps


def _ps_obj(script, timeout=45):
    """执行只读 PowerShell → (dict|None, rc, raw_out)。解析失败给 None。"""
    rc, out = ps(script, timeout=timeout)
    try:
        txt = (out or "").strip()
        d = json.loads(txt) if txt else None
        if isinstance(d, dict):
            return d, rc, out
    except Exception:
        pass
    return None, rc, out


# --------------------------------------------------------------------- R34 WMI
_WMI_PS = r'''
$o=@{svc=''; state=''; start=''; verify_rc=-1; verify=''};
try {
  $s=Get-Service winmgmt -ErrorAction Stop;
  $o.svc=$s.Name; $o.state=[string]$s.Status;
  $w=Get-CimInstance Win32_Service -Filter "Name='winmgmt'" -ErrorAction SilentlyContinue;
  if($w){ $o.start=[string]$w.StartMode }
} catch { $o.state='NotFound' };
$v = & winmgmt /verifyrepository 2>&1 | Out-String;
$o.verify_rc = $LASTEXITCODE;
$o.verify = ($v -replace '\s+',' ').Trim();
$o | ConvertTo-Json -Compress
'''


def diag_wmi_state():
    """R34 只读：WMI 服务状态 + 仓库一致性校验（winmgmt /verifyrepository）。"""
    obj, rc, out = _ps_obj(_WMI_PS, timeout=60)
    if obj is None:
        return {"level": "warn", "title": "WMI 检测失败",
                "lines": ["PowerShell 无返回（rc=%s）：%s" % (rc, (out or "")[:120])],
                "note": ""}
    state = (obj.get("state") or "").strip()
    start = (obj.get("start") or "").strip()
    vrc = obj.get("verify_rc")
    vtxt = (obj.get("verify") or "").strip()
    lines = ["服务 winmgmt：%s（启动类型 %s）" % (state or "未知", start or "未知")]
    level, title = "ok", "WMI 仓库正常"
    try:
        vrc_i = int(vrc) if vrc is not None else None
    except (TypeError, ValueError):
        vrc_i = None
    _low = (vtxt or "").lower()
    if vtxt and ("access is denied" in _low or "0x80041003" in _low or "拒绝访问" in vtxt):
        level, title = "warn", "WMI 仓库校验需管理员权限"
        lines.append("未完成校验：当前权限不足（Access denied）；以管理员身份运行后再试。")
    elif vrc_i is None:
        level, title = "warn", "WMI 仓库校验未执行"
        lines.append("仓库一致性校验：没有拿到退出码")
    elif vrc_i == 0:
        lines.append("仓库一致性校验：通过（winmgmt /verifyrepository rc=0）")
        if state.lower() != "running":
            level, title = "warn", "WMI 服务未运行"
    else:
        level, title = "warn", "WMI 仓库校验未通过"
        lines.append("仓库一致性校验：未通过（rc=%s）%s"
                     % (vrc, (" " + vtxt) if vtxt else ""))
    if start.lower() in ("disabled", "已禁用"):
        level, title = "warn", "WMI 服务被禁用"
        lines.append("提示：winmgmt 启动类型为 Disabled，很多系统组件 / 驱动查询会报错")
    if vtxt:
        lines.append("原始输出：%s" % vtxt[:180])
    lines.append("处置建议：本工具只读不自动改。仓库校验失败可先建还原点，再尝试"
                 "（高风险）winmgmt /resetrepository，或用同版本 ISO 就地修复。")
    return {"level": level, "title": title, "lines": lines, "note": ""}


# --------------------------------------------------------------------- R35 BCD
_BCD_PS = r'''
$o=[ordered]@{fw='未知'; bcd_rc=-1; bcd_ok=$false; desc=''; bcd=''; efi_part=0};
try {
  $pt=(Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control' -Name PEFirmwareType -ErrorAction Stop).PEFirmwareType;
  if($pt -eq 2){ $o.fw='UEFI' } elseif($pt -eq 1){ $o.fw='Legacy BIOS' } else { $o.fw='未知' }
} catch {};
$b='';
try {
  # 不加 /fo（部分 Win11 版本的 bcdedit 会报 Invalid command line switch: /fo）
  $b = (& bcdedit /enum 2>&1 | Out-String);
  $o.bcd_rc = $LASTEXITCODE;
  $o.bcd = ($b -replace '\s+',' ').Trim();
  if($o.bcd_rc -eq 0){
    $o.bcd_ok=$true;
    $m=[regex]::Match($b,'(?im)^(description|描述)\s+(.+)$');
    if($m.Success){ $o.desc=$m.Groups[2].Value.Trim() }
  }
} catch { $o.bcd=[string]$_.Exception.Message };
try {
  $o.efi_part = @(Get-Partition -ErrorAction SilentlyContinue | Where-Object {
      ([string]$_.GptType).ToLower() -eq '{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}' }).Count
} catch {};
$o | ConvertTo-Json -Compress
'''


def diag_bcd_state():
    """R35 只读：固件类型 / bcdedit 可读性 / 是否存在 EFI 系统分区。不写 BCD。"""
    obj, rc, out = _ps_obj(_BCD_PS, timeout=45)
    if obj is None:
        return {"level": "warn", "title": "BCD 检测失败",
                "lines": ["PowerShell 无返回（rc=%s）：%s" % (rc, (out or "")[:120])],
                "note": ""}
    fw = (obj.get("fw") or "未知")
    bcd_ok = bool(obj.get("bcd_ok"))
    try:
        efi = int(obj.get("efi_part") or 0)
    except (TypeError, ValueError):
        efi = 0
    lines = ["固件类型：%s" % fw, "ESP（EFI 系统分区 c12a7328…）数量：%d" % efi]
    if bcd_ok:
        desc = (obj.get("desc") or "").strip()
        lines.append("BCD 读取：成功（bcdedit /enum 可读%s）"
                     % (("，当前项：" + desc) if desc else ""))
        if efi > 0:
            return {"level": "ok", "title": "引导配置正常（BCD 可读 + ESP 存在）",
                    "lines": lines, "note": ""}
        if fw == "UEFI":
            lines.append("UEFI 固件但未找到标准 ESP 分区：可能是 ESP 分区类型 GUID 被改写，"
                         "或磁盘为 MBR/RAID 布局。")
            lines.append("处置建议：可先在「Windows 更新修复」页做 ESP 身份校验；"
                         "引导修复（bootrec / bcdboot）需进 WinRE，本工具不自动改。")
            return {"level": "warn", "title": "未找到 EFI 系统分区（UEFI 启动）",
                    "lines": lines, "note": ""}
        lines.append("传统 BIOS/MBR 启动，没有 ESP 分区属正常现象。")
        return {"level": "ok", "title": "引导配置正常（Legacy / BCD 可读）",
                "lines": lines, "note": ""}
    raw_b = (obj.get("bcd") or "").strip()
    lines.append("BCD 读取失败：%s" % (raw_b[:180] or "无输出"))
    lines.append("常见原因：当前不是管理员、BCD 存储损坏、引导文件缺失。")
    lines.append("处置建议：本工具只读不自动改。先用管理员重试；仍失败需进 WinRE 用 "
                 "bcdedit /enum 检查或 bootrec /rebuildbcd（高风险）。")
    return {"level": "warn", "title": "引导配置（BCD）读取失败", "lines": lines, "note": ""}


# --------------------------------------------------------------------- R36 ACL
_ACL_PS = r'''
$items=@();
foreach($p in @($env:USERPROFILE, ($env:SystemDrive + '\Windows\System32'), ($env:SystemDrive + '\'))){
  try {
    $it = Get-Item -LiteralPath $p -ErrorAction Stop;
    $acl = Get-Acl -LiteralPath $p -ErrorAction Stop;
    $items += [pscustomobject]@{path=$p; ok=$true; owner=[string]$acl.Owner;
      rules=@($acl.Access).Count;
      deny=@($acl.Access | Where-Object { $_.AccessControlType -eq 'Deny' }).Count; err=''};
  } catch {
    $items += [pscustomobject]@{path=$p; ok=$false; owner=''; rules=0; deny=0;
      err=[string]$_.Exception.Message};
  }
}
$desk = Join-Path $env:USERPROFILE 'Desktop';
$dok = $false;
try { $null = Get-ChildItem -LiteralPath $desk -ErrorAction Stop | Select-Object -First 1; $dok = $true } catch {}
[pscustomobject]@{items=@($items); desktop_ok=$dok; desktop=$desk} | ConvertTo-Json -Depth 5 -Compress
'''


def diag_acl_state():
    """R36 只读：读用户目录 / System32 / 系统盘根 ACL，检查桌面可列举、有无 Deny 项。"""
    obj, rc, out = _ps_obj(_ACL_PS, timeout=45)
    if obj is None:
        return {"level": "warn", "title": "权限（ACL）检测失败",
                "lines": ["PowerShell 无返回（rc=%s）：%s" % (rc, (out or "")[:120])],
                "note": ""}
    items = obj.get("items") or []
    if isinstance(items, dict):
        items = [items]
    lines = []
    bad = 0
    denies = 0
    for it in items:
        p = it.get("path") or ""
        if not it.get("ok"):
            bad += 1
            lines.append("读取失败：%s → %s" % (p, (it.get("err") or "")[:130]))
            continue
        d = int(it.get("deny") or 0)
        denies += d
        lines.append("可读：%s（所有者 %s，ACL %d 条%s）"
                     % (p, it.get("owner") or "-", int(it.get("rules") or 0),
                        ("，含 Deny %d 条" % d) if d else ""))
    if obj.get("desktop_ok"):
        lines.append("桌面目录可列举：%s" % (obj.get("desktop") or ""))
    else:
        bad += 1
        lines.append("桌面目录无法列出：%s" % (obj.get("desktop") or ""))
    level, title = "ok", "权限（ACL）检查通过"
    if bad:
        level, title = "warn", "部分目录权限异常"
    elif denies:
        level, title = "warn", "发现显式拒绝（Deny）ACL 项"
    if denies:
        lines.append("存在 %d 条 Deny 规则：可能被策略/清理工具改动过。" % denies)
    lines.append("处置建议：本工具只读不自动改 ACL（高风险）。异常时先建还原点，"
                 "用 icacls 对照正常机恢复，或新建用户配置 / 系统还原。")
    return {"level": level, "title": title, "lines": lines, "note": ""}


# ------------------------------------------------------------- R39 更新编排任务
_UPDTASK_PS = r'''
$o=[pscustomobject]@{ count=-1; names=@(); states=@(); svc_state=''; err='' };
if(Get-Command Get-ScheduledTask -ErrorAction SilentlyContinue){
  $t=@(Get-ScheduledTask -TaskPath '\Microsoft\Windows\UpdateOrchestrator\*' -ErrorAction SilentlyContinue);
  $o.count=$t.Count;
  $o.names=@($t | ForEach-Object { [string]$_.TaskName });
  $o.states=@($t | ForEach-Object { [string]$_.State });
} else {
  $o.err='当前 PowerShell 没有 ScheduledTasks 模块（Get-ScheduledTask 不可用）';
}
try { $o.svc_state=[string](Get-Service UsoSvc -ErrorAction Stop).Status } catch { $o.svc_state='NotFound' }
$o | ConvertTo-Json -Depth 4 -Compress
'''


def diag_update_tasks_state():
    """R39 只读：UpdateOrchestrator 计划任务是否缺失 + UsoSvc 服务状态。只报告不重建。"""
    obj, rc, out = _ps_obj(_UPDTASK_PS, timeout=45)
    if obj is None:
        return {"level": "warn", "title": "更新任务检测失败",
                "lines": ["PowerShell 无返回（rc=%s）：%s" % (rc, (out or "")[:120])],
                "note": ""}
    if obj.get("err"):
        return {"level": "warn", "title": "更新计划任务检测不可用",
                "lines": [str(obj.get("err"))[:180]], "note": ""}
    try:
        cnt = int(obj.get("count") or 0)
    except (TypeError, ValueError):
        cnt = 0
    names = obj.get("names") or []
    if isinstance(names, str):
        names = [names]
    svc = (obj.get("svc_state") or "未知")
    lines = ["UpdateOrchestrator 计划任务：%d 个" % cnt]
    if names:
        lines.append("任务：" + "、".join(str(x) for x in names[:8])
                     + (" …" if len(names) > 8 else ""))
    lines.append("Update Orchestrator 服务（UsoSvc）：%s" % svc)
    key = ("Schedule Scan", "Reboot_AC", "USO_UxBroker", "Schedule Scan Static Task",
           "Schedule Wake To Work")
    hit = [k for k in key if any(k.lower() in str(n).lower() for n in names)]
    if cnt == 0:
        lines.append("未找到任何 UpdateOrchestrator 任务 —— 可能是被清理工具删光，"
                     "Windows 更新扫描 / 重启安排会失效。")
        lines.append("处置建议：本工具只读不自动重建（任务 XML 含随机 GUID/ACL，硬写易错）。"
                     "请用同版本 Windows ISO 选「保留文件与应用」就地升级修复。")
        return {"level": "warn", "title": "更新编排任务缺失", "lines": lines, "note": ""}
    if not hit:
        lines.append("没有命中常见关键任务（%s），可能部分被删；更新可能仍能跑。"
                     % " / ".join(key[:3]))
        return {"level": "warn", "title": "更新编排任务疑似不完整（%d 个）" % cnt,
                "lines": lines, "note": ""}
    lines.append("命中关键任务：%s" % "、".join(hit))
    return {"level": "ok", "title": "更新编排任务正常（%d 个）" % cnt,
            "lines": lines, "note": ""}


def adv_diag_all():
    """只读综合检测（R34/R35/R36/R39）：返回 {ok, items:[{key,name,level,title,lines}], bad, note}。"""
    fns = (("wmi", "WMI 仓库", diag_wmi_state),
           ("bcd", "引导 BCD", diag_bcd_state),
           ("acl", "权限 ACL", diag_acl_state),
           ("tasks", "更新编排任务", diag_update_tasks_state))
    items = []
    for k, nm, fn in fns:
        try:
            r = fn()
        except Exception as e:               # noqa: BLE001
            r = {"level": "warn", "title": "检测异常", "lines": [str(e)[:140]], "note": ""}
        r = dict(r or {})
        r["key"], r["name"] = k, nm
        items.append(r)
    bad = sum(1 for x in items if x.get("level") != "ok")
    return {"ok": True, "items": items, "bad": bad,
            "note": ("%d 项正常，%d 项需注意" % (len(items) - bad, bad) if bad
                     else "4 项只读检测全部正常")}
