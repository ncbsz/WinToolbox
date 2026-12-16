# -*- coding: utf-8 -*-
"""Windows 更新修复（基于实测排障参考手册：分阶段定位 → 证据 → 规则 → 修复）。

流程：EvidenceCollector（只读）→ StageClassifier（S0..S5）→ RuleEngine（错误码/日志关键词）
→ Probe（分区/版本/服务/策略/空间/残留/进程）→ FixPlanner（ESP 修复 / 清理残留 / 常规重置）。
只读诊断不写任何系统状态；写操作前一律备份原值并回读校验，身份未确认则拒绝修改。
"""

import json
import os
import re
import time

from services._win import DATA_ROOT, is_admin, log_write, ps, run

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

# 错误码 → (最低层语义, 软件应做的下一步)   —— 对照参考手册 §3
WU_CODES = {
    "0x80070002": ("文件不存在", "查包完整性/驱动包；可重试或忽略"),
    "0x80070003": ("路径不存在", "查系统分区/卷/路径解析 → ESP 类型、BCD、卷 GUID"),
    "0x80070005": ("拒绝访问", "权限 / 占用 / ACL"),
    "0x80070070": ("空间不足", "释放系统盘空间后重试"),
    "0x80070057": ("参数错误", "配置 / 结构不符"),
    "0x80073d02": ("包被占用", "关闭相关应用后重试"),
    "0x800f0922": ("更新安装失败（组件 / 引导相关）", "常见于系统分区 / 引导 / 组件存储异常"),
    "0x80073712": ("组件存储损坏", "先跑 DISM /RestoreHealth"),
    "0x800f081f": ("找不到源文件", "DISM 需要指定源或联网"),
    "0x80070652": ("已有更新正在安装", "等待当前更新完成或重启"),
    "0x80240017": ("没有适用的更新包", "一般无害，可忽略"),
    "0x8024402c": ("连不上更新服务器（代理 / DNS）", "查网络、代理、DNS"),
    "0xc1900101": ("驱动 / 回滚（S5 离线应用）", "查 setuperr.log 的 0x… 子码与出错设备"),
    "0xc1900200": ("硬件要求不满足", "检查 TPM / CPU / 内存等要求"),
    "0xc1900202": ("安装阶段空间不足", "释放系统盘空间"),
    "0xc1900204": ("迁移选项不可用", "读 MigChoice 与 HostIsNewer；版本不匹配则停止修复"),
    "0xc1900208": ("不兼容的应用 / 驱动", "列出阻塞项并卸载 / 更新后再试"),
}

_STAGE_LABELS = {
    "S0": "S0 策略与状态",
    "S1": "S1 检测",
    "S2": "S2 下载前兼容扫描（SetupHost /PreDownload）",
    "S3": "S3 内容下载（UUP 分片）",
    "S4": "S4 迁移选择与安装（SetupHost /Install）",
    "S5": "S5 离线应用 / 首次启动",
}

# 错误码 → 阶段（手册 §3 映射表）
_CODE_STAGE = {
    "0x80070003": "S2",
    "0x80070057": "S2",
    "0xc1900200": "S2",
    "0x80073d02": "S3",
    "0xc1900204": "S4",
    "0xc1900202": "S4",
    "0xc1900208": "S4",
    "0xc1900101": "S5",
}

# ReportingEvents.log 关键字 → 阶段语义（按行从后往前找最后一个）
_REPORT_KW = (
    ("AGENT_INSTALLING_FAILED", "S4"),
    ("INSTALLING_FAILED", "S4"),
    ("AGENT_INSTALLING_STARTED", "S4"),
    ("INSTALLING_STARTED", "S4"),
    ("AGENT_DOWNLOAD_SUCCEEDED", "S3_DONE"),
    ("DOWNLOAD_SUCCEEDED", "S3_DONE"),
    ("AGENT_DOWNLOAD_FAILED", "DOWNLOAD_FAILED"),
    ("DOWNLOAD_FAILED", "DOWNLOAD_FAILED"),
    ("AGENT_DOWNLOAD_PROGRESS", "S3"),
    ("DOWNLOAD_PROGRESS", "S3"),
    ("AGENT_DOWNLOAD_STARTED", "S3"),
    ("DOWNLOAD_STARTED", "S3"),
    ("AGENT_DETECTION_FINISHED", "S1"),
    ("DETECTION_FINISHED", "S1"),
)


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
        elif c.startswith("0x8024"):
            out.append((c, "WU 通信 / 下载错误", "查网络与 Windows 更新服务"))
    return out


def _norm_gpt(g):
    return (g or "").strip().strip("{}").lower()


def _ver_tuple(v):
    """'10.0.26200.9168' → (10, 0, 26200, 9168)；解析不了返回 None。"""
    parts = re.findall(r"\d+", v or "")
    if len(parts) < 3:
        return None
    try:
        return tuple(int(x) for x in parts[:4])
    except ValueError:
        return None


def parse_setupact(text):
    """从 Panther setupact.log 摘录里读版本匹配 / MigChoice 信息。"""
    text = text or ""
    host = target = ""
    m = re.search(r"Host OS version:\s*([0-9.]+)", text)
    if m:
        host = m.group(1).strip(".")
    m = re.search(r"Target OS version:\s*([0-9.]+)", text)
    if m:
        target = m.group(1).strip(".")
    ht, tt = _ver_tuple(host), _ver_tuple(target)
    target_lower = bool(ht and tt and tt < ht)
    host_newer = bool(re.search(r"HostIsNewer[^\n]*newer than target", text, re.I)
                      or re.search(r"HostIsNewerChecker[^\n]*HardBlock", text, re.I))
    hard_block = bool(host_newer or re.search(r"HardBlock", text))
    mb = re.search(r"MigChoice:\s*Before Filter\s*->\s*(.+)", text)
    ma = re.search(r"MigChoice:\s*After\s+Filter\s*->\s*(.+)", text)
    choice_unavail = bool(re.search(
        r"Selected install choice is not available|ExecuteMigChoiceScan\s*=\s*0xC1900204",
        text, re.I))
    return {"host": host, "target": target,
            "host_newer": host_newer, "hard_block": hard_block,
            "target_lower": target_lower,
            "mig_before": (mb.group(1).strip() if mb else ""),
            "mig_after": (ma.group(1).strip() if ma else ""),
            "choice_unavail": choice_unavail}


def classify_stage(report_text="", setupact="", cmdline="", bluebox="", code=""):
    """按参考手册 §1：最后事件 + SetupHost 命令行 + 日志关键词 → 阶段。

    返回 {stage, label, basis}；判不出时 stage=""。
    """
    code = (code or "").lower()
    sa = setupact or ""
    cmd = (cmdline or "").lower()
    rep = report_text or ""
    bb = bluebox or ""

    # 1) setupact 的迁移/版本行只出现在 /Install 阶段 → 最强证据
    if re.search(r"HostIsNewer|MigChoice|ExecuteMigChoiceScan", sa):
        return {"stage": "S4", "label": _STAGE_LABELS["S4"],
                "basis": "setupact.log 出现 HostIsNewer / MigChoice（安装阶段）"}
    # 2) 错误码 → 阶段（手册 §3；比「最后事件」稳：失败之后的检测事件会盖住它）
    if code in _CODE_STAGE:
        sk = _CODE_STAGE[code]
        return {"stage": sk, "label": _STAGE_LABELS[sk],
                "basis": "错误码 %s 属 %s" % (code, _STAGE_LABELS[sk])}
    if code.startswith("0x8024"):
        return {"stage": "S1", "label": _STAGE_LABELS["S1"],
                "basis": "错误码 %s 属 WU 通信 / 检测阶段" % code}
    # 3) SetupHost 命令行
    if "/predownload" in cmd:
        return {"stage": "S2", "label": _STAGE_LABELS["S2"],
                "basis": "SetupHost 命令行带 /PreDownload"}
    if "/install" in cmd:
        return {"stage": "S4", "label": _STAGE_LABELS["S4"],
                "basis": "SetupHost 命令行带 /Install"}

    # 4) ReportingEvents.log：先找最后一个「失败」事件，再退回最后一个事件
    events_in_report = []
    for line in rep.splitlines():
        low = line.lower()
        for kw, kind in _REPORT_KW:
            if kw.lower() in low:
                m = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", line)
                events_in_report.append((kind, m.group(1) if m else "", line.strip()))
                break
    last_kind = last_ts = last_line = ""
    for kind, ts, line in reversed(events_in_report):
        if kind in ("S4", "DOWNLOAD_FAILED"):
            last_kind, last_ts, last_line = kind, ts, line
            break
    if not last_kind and events_in_report:
        last_kind, last_ts, last_line = events_in_report[-1]
    if last_kind == "S4":
        return {"stage": "S4", "label": _STAGE_LABELS["S4"],
                "basis": "ReportingEvents 最后事件为安装阶段%s" % ((" @ " + last_ts) if last_ts else "")}
    if last_kind == "S3_DONE":
        return {"stage": "S4", "label": _STAGE_LABELS["S4"],
                "basis": "下载已完成（等待/进入安装）%s" % ((" @ " + last_ts) if last_ts else "")}
    if last_kind == "S3":
        return {"stage": "S3", "label": _STAGE_LABELS["S3"],
                "basis": "ReportingEvents 最后事件为下载%s" % ((" @ " + last_ts) if last_ts else "")}
    if last_kind == "S1":
        return {"stage": "S1", "label": _STAGE_LABELS["S1"],
                "basis": "ReportingEvents 最后事件为检测"}
    if last_kind == "DOWNLOAD_FAILED":
        low = (last_line + "\n" + sa).lower()
        if code == "0x80070003" or "system partition" in low or "systemvolumentpath" in low \
                or "executesysreqscan" in low or "scenario=0x6" in low:
            return {"stage": "S2", "label": _STAGE_LABELS["S2"],
                    "basis": "下载失败 + 0x80070003 / 系统分区解析（下载前兼容扫描）"}
        return {"stage": "S3", "label": _STAGE_LABELS["S3"],
                "basis": "ReportingEvents 最后事件为 AGENT_DOWNLOAD_FAILED"}
    if re.search(r"SetupHost\.exe\s+/install|exit code\s+0xC190", bb, re.I):
        return {"stage": "S4", "label": _STAGE_LABELS["S4"],
                "basis": "BlueBox.log 显示 SetupHost /Install 退出"}
    # 4) 兜底：给了一个错误码但没有其他证据
    if code in ("0xc1900204", "0xc1900101", "0xc1900208", "0xc1900202"):
        return {"stage": "S4", "label": _STAGE_LABELS["S4"],
                "basis": "错误码 %s 属安装阶段" % code}
    return {"stage": "", "label": "未能判定", "basis": "没有近期失败事件 / 日志"}


_DIAG_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{}
$sd=$env:SystemDrive+'\'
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
$o.pstate=@{}
$pst='HKLM:\SOFTWARE\Microsoft\WindowsUpdate\UpdatePolicy\PolicyState'
foreach($k in @('PausedFeatureStatus','PausedQualityStatus','DeferFeatureUpdatesPeriodInDays','DeferQualityUpdatesPeriodInDays')){
  $p=Get-ItemProperty -Path $pst -Name $k
  if($p -and $p.$k -ne $null){ $o.pstate[$k]=[string]$p.$k }
}
try { $o.free=[math]::Round((Get-PSDrive -Name ($env:SystemDrive.TrimEnd(':'))).Free/1GB,1) } catch {}
$parts=@()
try {
  foreach($p in Get-Partition){
    $gpt=''
    try { $gpt=[string]$p.GptType } catch {}
    $guid=''
    try { $guid=([string]$p.Guid) -replace '[{}]','' } catch {}
    $bcd=$false; $bx=$false
    if($guid){
      try { $bcd=[IO.File]::Exists('\\?\Volume{'+$guid+'}\EFI\Microsoft\Boot\BCD') } catch {}
      try { $bx=[IO.File]::Exists('\\?\Volume{'+$guid+'}\EFI\Boot\BOOTX64.EFI') } catch {}
    }
    $parts+=@{disk=[int]$p.DiskNumber;part=[int]$p.PartitionNumber;gpt=$gpt;size_mb=[math]::Round($p.Size/1MB);letter=[string]$p.DriveLetter;ptype=[string]$p.Type;sys=[bool]$p.IsSystem;guid=$guid;bcd=[bool]$bcd;bootx64=[bool]$bx}
  }
} catch { $o.parts_err=[string]$_.Exception.Message }
$o.parts=$parts
$vols=@()
try { foreach($v in Get-Volume){ $vols+=@{letter=[string]$v.DriveLetter;label=[string]$v.FileSystemLabel;fs=[string]$v.FileSystem;unique=[string]$v.UniqueId} } } catch {}
$o.vols=$vols
try { $o.tasks=@(Get-ScheduledTask -TaskPath '\Microsoft\Windows\UpdateOrchestrator\' -ErrorAction Stop).Count } catch { $o.tasks=-1 }
try { $o.re=(& reagentc /info 2>&1 | Out-String) } catch { $o.re='' }
$se=Join-Path $sd '$WINDOWS.~BT\Sources\Panther\setuperr.log'
try { if(Test-Path -LiteralPath $se){ $o.setuperr=(Get-Content -LiteralPath $se -Tail 40) -join "`n" } } catch {}
$sa=Join-Path $sd '$WINDOWS.~BT\Sources\Panther\setupact.log'
try {
  if(Test-Path -LiteralPath $sa){
    $o.setupact=@(Select-String -LiteralPath $sa -Pattern 'Host OS version|Target OS version|HostIsNewer|MigChoice|Selected install choice|ExecuteMigChoiceScan|Scenario' -ErrorAction SilentlyContinue | Select-Object -Last 40 | ForEach-Object { $_.Line }) -join "`n"
  }
} catch {}
$se2=Join-Path $env:SystemRoot 'Panther\setuperr.log'
try { if(Test-Path -LiteralPath $se2){ $o.panther_err=(Get-Content -LiteralPath $se2 -Tail 30) -join "`n" } } catch {}
$o.report=''
try {
  $rep=Join-Path $env:SystemRoot 'SoftwareDistribution\ReportingEvents.log'
  if(Test-Path -LiteralPath $rep){ $o.report=(Get-Content -LiteralPath $rep -Tail 30) -join "`n" }
} catch {}
$o.bluebox=''
try {
  $bb=Join-Path $env:SystemRoot 'Logs\MoSetup\BlueBox.log'
  if(Test-Path -LiteralPath $bb){ $o.bluebox=(Get-Content -LiteralPath $bb -Tail 30) -join "`n" }
} catch {}
$o.residue=@{}
try { $o.residue.bt=[bool](Test-Path -LiteralPath (Join-Path $sd '$WINDOWS.~BT')) } catch {}
try { $o.residue.ws=[bool](Test-Path -LiteralPath (Join-Path $sd '$WINDOWS.~WS')) } catch {}
try { $o.residue.newos=[bool](Test-Path -LiteralPath (Join-Path $env:SystemRoot 'Panther\NewOs')) } catch {}
$run=@()
try {
  foreach($pn in @('SetupHost','MoUsoCoreWorker','WindowsUpdateBox')){
    if(Get-Process -Name $pn -ErrorAction SilentlyContinue){ $run+=$pn }
  }
} catch {}
$o.running=$run
$o.setup_cmd=''
try {
  $sp=Get-CimInstance Win32_Process -Filter "Name='SetupHost.exe'" -ErrorAction SilentlyContinue | Select-Object -First 1
  if($sp){ $o.setup_cmd=[string]$sp.CommandLine }
} catch {}
$ev=@()
try {
  $evs=Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-WindowsUpdateClient';Level=2;StartTime=(Get-Date).AddDays(-14)} -MaxEvents 6 -ErrorAction Stop
  foreach($e in $evs){ $ev+=@{t=$e.TimeCreated.ToString('MM-dd HH:mm');id=[int]$e.Id;m=($e.Message -replace "\s+",' ')} }
} catch {}
$o.events=$ev
$o | ConvertTo-Json -Depth 6 -Compress
"""

_PART_PS = r"""
$ErrorActionPreference='Stop'
$p=Get-Partition -DiskNumber %d -PartitionNumber %d
$g=''
try { $g=([string]$p.Guid) -replace '[{}]','' } catch {}
$bcd=$false; $bx=$false
if($g){
  try { $bcd=[IO.File]::Exists('\\?\Volume{'+$g+'}\EFI\Microsoft\Boot\BCD') } catch {}
  try { $bx=[IO.File]::Exists('\\?\Volume{'+$g+'}\EFI\Boot\BOOTX64.EFI') } catch {}
}
@{gpt=[string]$p.GptType;ptype=[string]$p.Type;guid=$g;bcd=[bool]$bcd;bootx64=[bool]$bx} | ConvertTo-Json -Compress
"""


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


def _save_evidence(obj, result):
    """保留证据：最近一次诊断的原始日志尾段 + 分区快照（保留最近 10 份）。"""
    try:
        d = os.path.join(DATA_ROOT, "backup", "wupdate")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "diag_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
        slim = {"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "stage": result.get("stage"), "verdict": result.get("verdict"),
                "report": (obj.get("report") or "")[-4000:],
                "setuperr": (obj.get("setuperr") or "")[-2000:],
                "setupact": (obj.get("setupact") or "")[-2000:],
                "parts": obj.get("parts") or [],
                "vols": obj.get("vols") or [],
                "residue": obj.get("residue") or {},
                "running": obj.get("running") or []}
        with open(p, "w", encoding="utf-8") as f:
            json.dump(slim, f, ensure_ascii=False)
        olds = sorted(x for x in os.listdir(d) if x.startswith("diag_") and x.endswith(".json"))
        for x in olds[:-10]:
            try:
                os.remove(os.path.join(d, x))
            except OSError:
                pass
    except Exception:
        pass


def analyze_diag(obj):
    """纯分析：PS 采集对象 → 诊断结果（不跑命令；可注入模拟数据做多场景测试）。

    返回 {ok, checks:[{name,status,detail}], stage, version, verdict, advice,
          esp, residue, running, unfixable, bad, events}。
    esp 仅在「非标准类型 GUID 且身份验证通过（含 BCD + BOOTX64）」时给出。
    """
    obj = obj or {}
    checks = []
    bad = 0

    # ---- 0) 阶段判定 + 版本匹配 ----
    evs = obj.get("events") or []
    first_code = ""
    for e in evs:
        cs = re.findall(r"0x[0-9A-Fa-f]{8}", e.get("m") or "")
        if cs:
            first_code = cs[0].lower()
            break
    sa_txt = obj.get("setupact") or ""
    ver = parse_setupact(sa_txt)
    stage = classify_stage(obj.get("report") or "", sa_txt,
                           obj.get("setup_cmd") or "", obj.get("bluebox") or "",
                           first_code)
    checks.append({"name": "阶段判定", "status": "info",
                   "detail": ("%s（依据：%s）" % (stage["label"], stage["basis"]))
                             if stage.get("stage") else "未能判定（没有近期失败日志）"})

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
    pstate = obj.get("pstate") or {}
    p_msgs = []
    for k in ("PauseFeatureUpdatesStartTime", "PauseQualityUpdatesStartTime",
              "PauseUpdatesExpiryTime", "PauseFeatureUpdatesEndTime",
              "PauseQualityUpdatesEndTime"):
        if ux.get(k):
            p_msgs.append("%s=%s" % (k, ux.get(k)))
    for k in ("PausedFeatureStatus", "PausedQualityStatus"):
        v = str(pstate.get(k) or "").strip()
        if v and v != "0":
            p_msgs.append("%s=%s（暂停态）" % (k, v))
    p_marks = []
    if ux.get("FlightSettingsMaxPauseDays"):
        # 只算「被改过」痕迹（第三方优化工具常见），不等于当前被暂停
        p_marks.append("最大暂停天数=%s（曾被改动过）" % ux.get("FlightSettingsMaxPauseDays"))
    for k in ("DeferFeatureUpdatesPeriodInDays", "DeferQualityUpdatesPeriodInDays"):
        v = str(pstate.get(k) or "").strip()
        if v and v != "0":
            p_marks.append("延期 %s=%s 天" % (k.replace("Defer", "").replace("PeriodInDays", ""), v))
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

    # ---- 3) 系统盘空间（功能更新需 ~9.4GB 下载 + 展开 → 按 ≥25GB 提醒）----
    try:
        free = float(obj.get("free"))
    except (TypeError, ValueError):
        free = None
    if free is None:
        dstat, dtxt = "info", "读不到系统盘剩余空间"
    elif free < 15:
        dstat, dtxt = "bad", "系统盘仅剩 %.1f GB（功能更新需 ≥25 GB，空间明显不足）" % free
    elif free < 25:
        dstat, dtxt = "warn", "系统盘剩 %.1f GB（功能更新建议 ≥25 GB）" % free
    else:
        dstat, dtxt = "ok", "系统盘剩 %.1f GB" % free
    checks.append({"name": "系统盘空间", "status": dstat, "detail": dtxt})
    if dstat == "bad":
        bad += 1

    # ---- 4) 版本匹配（宿主 vs 目标：HostIsNewer HardBlock = 不可修复）----
    unfixable = False
    if ver.get("host") or ver.get("target"):
        if ver.get("host_newer") or ver.get("target_lower"):
            unfixable = True
            checks.append({
                "name": "版本匹配（宿主 vs 目标）", "status": "bad",
                "detail": "宿主 %s > 目标 %s —— HostIsNewer 硬拦：Setup 判定为降级，"
                          "只保留全新安装，更新装不上（不可修复）"
                          % (ver.get("host") or "?", ver.get("target") or "?")})
            bad += 1
        elif ver.get("host") and ver.get("target"):
            checks.append({"name": "版本匹配（宿主 vs 目标）", "status": "ok",
                           "detail": "宿主 %s / 目标 %s（目标不低于宿主）"
                                     % (ver.get("host"), ver.get("target"))})
        if ver.get("mig_before") or ver.get("mig_after"):
            checks[-1]["detail"] += ("；MigChoice 过滤：%s → %s"
                                     % (ver.get("mig_before") or "?",
                                        ver.get("mig_after") or "?"))
    else:
        checks.append({"name": "版本匹配（宿主 vs 目标）", "status": "info",
                       "detail": "没有 pending setupact.log（当前没有待安装的功能更新）"})

    # ---- 5) 系统分区（ESP）类型 GUID + 身份验证（P3：BCD + BOOTX64）----
    esp = None
    normal_esp = False
    esp_ok_ident = False
    parts = obj.get("parts") or []
    vols = obj.get("vols") or []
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
                if p.get("bcd") and p.get("bootx64"):
                    esp_ok_ident = True
            elif g not in KNOWN_GPT:
                abn.append(p)
        if abn:
            ident = next((p for p in abn if p.get("bcd") and p.get("bootx64")), None)
            cand = ident or next((p for p in abn if 50 <= (p.get("size_mb") or 0) <= 2048), abn[0])
            cg = _norm_gpt(cand.get("gpt"))
            has_ident = bool(cand.get("bcd") and cand.get("bootx64"))
            vol_vis = any(cand.get("guid") and cand.get("guid").lower() in (v.get("unique") or "").lower()
                          for v in vols)
            if has_ident:
                esp = {"disk": cand.get("disk"), "part": cand.get("part"),
                       "gpt": cg, "size_mb": cand.get("size_mb"),
                       "ident_ok": True, "bcd": True, "bootx64": True,
                       "vol_visible": vol_vis, "guid": cand.get("guid") or ""}
                checks.append({
                    "name": "系统分区（ESP）", "status": "bad",
                    "detail": "磁盘%s 分区%s（%s MB）类型 GUID=%s —— 非标准值，疑似被改写"
                              "（标准 ESP=%s）；身份验证：BCD ✓ BOOTX64 ✓%s"
                              % (esp["disk"], esp["part"], esp["size_mb"], cg, ESP_GPT,
                                 "；卷可见" if vol_vis else "；卷未出现在 Get-Volume（类型不被识别）")})
                bad += 1
            else:
                checks.append({
                    "name": "系统分区（ESP）", "status": "warn",
                    "detail": "磁盘%s 分区%s（%s MB）类型 GUID=%s 非标准，但未探测到"
                              " BCD / BOOTX64.EFI（BCD=%s BOOTX64=%s）—— 不能确认是 ESP，不要修改"
                              % (cand.get("disk"), cand.get("part"), cand.get("size_mb"), cg,
                                 "✓" if cand.get("bcd") else "✗",
                                 "✓" if cand.get("bootx64") else "✗")})
        elif normal_esp:
            checks.append({"name": "系统分区（ESP）", "status": "ok" if esp_ok_ident else "warn",
                           "detail": "ESP 类型 GUID 正常（标准值）"
                                     + ("；BCD ✓ BOOTX64 ✓" if esp_ok_ident
                                        else "；但未探测到 BCD / BOOTX64（可能读取受限）")})
        else:
            checks.append({"name": "系统分区（ESP）", "status": "warn",
                           "detail": "未发现标准 ESP 分区（可能是 Legacy 引导或读取受限）"})

    # ---- 6) Setup 权威日志（setuperr.log）----
    su = (obj.get("setuperr") or "") + "\n" + (obj.get("panther_err") or "")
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

    # ---- 7) 最近更新失败事件（驱动包缺失只告警）----
    driver_only = False
    if evs:
        tr = []
        all_driver = True
        for e in evs[:3]:
            msg = e.get("m") or ""
            codes = re.findall(r"0x[0-9A-Fa-f]{8}", msg)
            c0 = codes[0].lower() if codes else ""
            mean = WU_CODES.get(c0, (None, None))[0] if c0 else ""
            is_drv = c0 == "0x80070002" and bool(re.search(r"driver|驱动", msg, re.I))
            if not is_drv:
                all_driver = False
            tr.append("%s %s%s%s" % (e.get("t"), c0 or "(无码)",
                                     (" → " + mean) if mean else "",
                                     "（驱动包）" if is_drv else ""))
        driver_only = all_driver
        checks.append({"name": "最近更新失败事件", "status": "warn" if driver_only else "bad",
                       "detail": "；".join(tr)
                                 + ("　→ 驱动包载荷缺失，多为临时包问题，不建议第一时间大动干戈"
                                    if driver_only else "")})
        if not driver_only:
            bad += 1
    else:
        checks.append({"name": "最近更新失败事件", "status": "ok",
                       "detail": "近 14 天没有 WindowsUpdateClient 错误事件"})

    # ---- 8) 暂存残留（$WINDOWS.~BT / ~WS / Panther\NewOs）----
    residue = obj.get("residue") or {}
    res_hit = []
    if residue.get("bt"):
        res_hit.append(r"C:\$WINDOWS.~BT")
    if residue.get("ws"):
        res_hit.append(r"C:\$WINDOWS.~WS")
    if residue.get("newos"):
        res_hit.append(r"C:\Windows\Panther\NewOs")
    if res_hit:
        checks.append({"name": "暂存残留", "status": "warn",
                       "detail": "存在 %s —— Setup 可能复用旧 Panther 的 CompatScanCache，"
                                 "重放旧失败；可清理残留后再试" % "、".join(res_hit)})
    else:
        checks.append({"name": "暂存残留", "status": "ok", "detail": "无暂存残留"})

    # ---- 9) 更新是否正在运行（运行中只读不写）----
    running = obj.get("running") or []
    if running:
        checks.append({"name": "更新运行状态", "status": "warn",
                       "detail": "%s 正在运行 —— 更新进行中只读，修复类操作请等它结束"
                                 % " / ".join(running)})
    else:
        checks.append({"name": "更新运行状态", "status": "ok",
                       "detail": "没有更新进程在运行"})

    # ---- 10) 更新计划任务 ----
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

    # ---- 11) 恢复环境 WinRE ----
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

    # ---- 结论（按手册判定树：不可修是一等公民）----
    verdict, advice = "未发现明确异常", "若仍更新失败，建议先看 setuperr.log / 事件日志。"
    if unfixable:
        verdict = ("包与主机版本不匹配（目标 %s 低于主机 %s）—— 不可修复"
                   % (ver.get("target") or "?", ver.get("host") or "?"))
        advice = ("WU 下发的包版本低于当前系统，Setup 按降级硬拦（0xC1900204），重试无意义；"
                  "等微软推送匹配版本，或用与主机同版本 ISO 就地修复。所有修复类动作已停用。")
    elif ver.get("choice_unavail"):
        verdict = "迁移选项不可用（MigChoice 过滤后无可选项）"
        advice = ("读 setupact.log 的 MigChoice 行确认被过滤的选项；"
                  "常见为组件异常或版本不匹配，先看版本匹配一项。")
    elif "system partition" in sulow and esp:
        verdict = "定位到主因：系统分区（ESP）的 GPT 类型 GUID 被改写"
        advice = ("点「修复 ESP 分区类型」把 磁盘%s 分区%s 改回标准 ESP（写前备份原值，可回滚）；"
                  "然后去 设置→Windows 更新 点「检查更新」，确认出现新的下载事件再下结论。"
                  % (esp["disk"], esp["part"]))
    elif esp:
        verdict = "系统分区（ESP）类型 GUID 被改写（BCD/BOOTX64 验证通过）"
        advice = "如更新报 0x80070003 / 功能更新装不上，点「修复 ESP 分区类型」。"
    elif str(pol.get("NoAutoUpdate")) == "1" or str(pol.get("DisableWindowsUpdateAccess")) == "1":
        verdict = "自动更新被策略禁用（NoAutoUpdate / DisableWindowsUpdateAccess）"
        advice = "在 设置→Windows 更新 里恢复更新，或删除该策略后重试。"
    elif driver_only:
        verdict = "最近失败为驱动更新（0x80070002 包载荷缺失）—— 多为临时包问题"
        advice = "不建议大动干戈；等待自动重试（常次日自愈），或重建更新存储后再试。"
    elif evs:
        cdesc = ""
        if first_code:
            hit = WU_CODES.get(first_code)
            if hit:
                cdesc = " · %s %s" % (first_code, hit[0])
        verdict = "最近有 Windows 更新失败（%s%s）" % (
            stage.get("label") if stage.get("stage") else "阶段未能判定", cdesc)
        advice = "按错误码方向排查；若阶段为 S2 可先看 ESP/版本；否则可试「常规修复」。"
        if first_code == "0xc1900204":
            advice = ("读 setupact.log 的 HostIsNewer / MigChoice 行确认迁移选项被谁过滤；"
                      "若是版本不匹配则不可修复，只能等匹配包或用同版本 ISO。")
        elif first_code == "0x80070003":
            advice = "重点看「系统分区（ESP）」一行：类型 GUID 被改写需点「修复 ESP 分区类型」。"
        elif first_code == "0xc1900101":
            advice = "查 setuperr.log 里的 0x… 子码与出错设备/驱动。"
        elif first_code in ("0x80070070", "0xc1900202"):
            advice = "释放系统盘空间（功能更新建议 ≥25 GB）后重试。"
        elif first_code == "0xc1900200":
            advice = "检查 TPM / CPU / 内存等硬件要求。"
        elif first_code == "0xc1900208":
            advice = "看事件详情列出不兼容的应用/驱动，卸载或更新后再试。"
        elif first_code and WU_CODES.get(first_code):
            advice = WU_CODES[first_code][1]
    elif p_msgs:
        verdict = "更新被暂停：%s" % "；".join(p_msgs[:2])
        advice = "在 设置→Windows 更新 点「继续更新」解除暂停。"
    elif dstat == "bad":
        verdict = "系统盘空间不足：仅剩 %.1f GB" % free
        advice = "先释放系统盘空间（功能更新建议 ≥25 GB）再重试。"
    elif res_hit:
        verdict = "没有近期失败事件，但存在升级暂存残留（%s）" % "、".join(res_hit)
        advice = ("更新进程正在运行（%s），请等它结束再清理残留或执行修复。"
                  % " / ".join(running)) if running else "可点「清理失败残留」，然后重新检查更新。"
    elif probs:
        verdict = "更新相关服务异常：%s" % "；".join(probs)
        advice = "点「常规修复（重置更新组件）」会恢复服务并重置缓存。"

    return {"ok": True, "checks": checks, "stage": stage, "version": ver,
            "verdict": verdict, "advice": advice,
            "esp": esp, "residue": residue, "running": running,
            "unfixable": unfixable, "driver_only": driver_only,
            "bad": bad, "events": evs}


def wu_diag(save=False):
    """只读诊断：采集系统原始对象 → analyze_diag()（不写任何系统状态）。"""
    obj, raw = _ps_json(_DIAG_PS, timeout=150)
    if not isinstance(obj, dict):
        return {"ok": False, "checks": [], "stage": None, "version": None,
                "verdict": "诊断脚本没有返回可解析的结果",
                "advice": "可以点「常规修复（重置更新组件）」后再试；或查看事件日志。",
                "esp": None, "residue": {}, "running": [], "unfixable": False,
                "bad": 0, "events": [], "raw": (raw or "")[:400]}
    result = analyze_diag(obj)
    if save:
        _save_evidence(obj, result)
    return result


def _read_part(disk_i, part_i):
    """读分区 GptType/Type/Guid + 该卷上 BCD/BOOTX64 是否存在（只读）。"""
    try:
        obj, _raw = _ps_json(_PART_PS % (disk_i, part_i), timeout=60)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    return {"gpt": _norm_gpt(obj.get("gpt")), "ptype": obj.get("ptype") or "",
            "guid": obj.get("guid") or "",
            "bcd": bool(obj.get("bcd")), "bootx64": bool(obj.get("bootx64"))}


def _backup_gpt_head(disk_i, out_bin):
    """备份 GPT 前 34 扇区（按逻辑扇区大小）到文件；失败返回 False。"""
    script = (
        "$ErrorActionPreference='Stop';"
        "$ss=512; try { $ss=[int](Get-Disk -Number %d).LogicalSectorSize } catch {};"
        "if($ss -le 0){$ss=512}; $len=34*$ss;"
        "$fs=[IO.File]::Open('\\\\.\\PhysicalDrive%d','Open','Read','ReadWrite');"
        "$buf=New-Object byte[] $len; $rd=0;"
        "while($rd -lt $len){ $n=$fs.Read($buf,$rd,$len-$rd); if($n -le 0){break}; $rd+=$n };"
        "$fs.Close(); [IO.File]::WriteAllBytes('%s',$buf); Write-Output ('OK '+$rd)"
        % (disk_i, disk_i, out_bin.replace("'", "''")))
    try:
        _rc, _out = ps(script, timeout=60)
    except Exception:
        return False
    try:
        return os.path.exists(out_bin) and os.path.getsize(out_bin) > 0
    except OSError:
        return False


def _diskpart_set_esp(disk_i, part_i, out_txt):
    """降级方案：Set-Partition 失败时用 diskpart 脚本设置分区类型。"""
    try:
        with open(out_txt, "w", encoding="ascii", newline="") as f:
            f.write("select disk %d\r\nselect partition %d\r\nset id=%s\r\nexit\r\n"
                    % (disk_i, part_i, ESP_GPT))
        rc, txt = run(["diskpart", "/s", out_txt], timeout=60)
        # 退出码不作唯一判据：调用方 esp_fix 还会回读 GptType 复核
        low = (txt or "").lower()
        return rc == 0 and "error" not in low and "错误" not in (txt or "")
    except Exception:
        return False


def esp_fix(disk, part, before=""):
    """把指定分区的 GPT 类型改回标准 ESP（身份校验 → 备份 → 修复 → 回读 → 可回滚）。

    前置：该分区确有 BCD + BOOTX64.EFI（身份未确认则零修改）。
    返回 {ok, note, before, after, rollback, backup, gpt_backup, ptype, bcd}。
    """
    try:
        disk_i, part_i = int(disk), int(part)
    except (TypeError, ValueError):
        return {"ok": False, "note": "分区参数无效", "before": before,
                "after": "", "rollback": "", "backup": ""}
    if not is_admin():
        return {"ok": False, "note": "需要管理员权限", "before": before,
                "after": "", "rollback": "", "backup": ""}

    # 前置 gate：身份校验（P3），不通过 → 零修改
    pre = _read_part(disk_i, part_i)
    if pre is None:
        return {"ok": False, "note": "读不到该分区信息，未修改", "before": before,
                "after": "", "rollback": "", "backup": ""}
    if not (pre.get("bcd") and pre.get("bootx64")):
        return {"ok": False,
                "note": "身份校验未通过：该分区未探测到 BCD / BOOTX64.EFI"
                        "（BCD=%s BOOTX64=%s），拒绝修改（避免改错分区）"
                        % ("✓" if pre.get("bcd") else "✗", "✓" if pre.get("bootx64") else "✗"),
                "before": before, "after": pre.get("gpt") or "",
                "rollback": "", "backup": ""}
    if pre.get("gpt") == ESP_GPT:
        return {"ok": True, "note": "该分区已经是标准 ESP，无需修改",
                "before": ESP_GPT, "after": ESP_GPT, "rollback": "", "backup": ""}

    orig = _norm_gpt(before) or pre.get("gpt") or ""
    d = os.path.join(DATA_ROOT, "backup", "wupdate")
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup = ""
    gpt_bin = ""
    try:
        os.makedirs(d, exist_ok=True)
        backup = os.path.join(d, "esp_%s.json" % ts)
        gpt_bin_path = os.path.join(d, "gpt_%s_disk%d.bin" % (ts, disk_i))
        gpt_bin = gpt_bin_path if _backup_gpt_head(disk_i, gpt_bin_path) else ""
        with open(backup, "w", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "disk": disk_i, "part": part_i,
                                "before_gpt": orig, "after_gpt": ESP_GPT,
                                "guid": pre.get("guid") or "",
                                "bcd": pre.get("bcd"), "bootx64": pre.get("bootx64"),
                                "gpt_head_backup": gpt_bin},
                               ensure_ascii=False))
    except OSError as e:
        return {"ok": False, "note": "备份失败，未修改：%s" % e, "before": orig,
                "after": "", "rollback": "", "backup": ""}

    _rc, out = ps("Set-Partition -DiskNumber %d -PartitionNumber %d -GptType '%s'"
                  % (disk_i, part_i, ESP_GPT_BRACED), timeout=60)
    post = _read_part(disk_i, part_i) or {}
    method = "Set-Partition"
    if post.get("gpt") != ESP_GPT:
        # 降级：diskpart 脚本（仍失败才算修不成）
        dp_txt = os.path.join(d, "diskpart_%s.txt" % ts)
        if _diskpart_set_esp(disk_i, part_i, dp_txt):
            method = "diskpart"
            post = _read_part(disk_i, part_i) or {}
    after = post.get("gpt") or ""
    ok = (after == ESP_GPT)
    note = ("已把 磁盘%d 分区%d 的 GPT 类型改回标准 ESP（%s）；回读 Type=%s BCD=%s BOOTX64=%s"
            % (disk_i, part_i, method, post.get("ptype") or "?",
               "✓" if post.get("bcd") else "✗",
               "✓" if post.get("bootx64") else "✗")) if ok else \
           ("修改后回读不一致（当前=%s）：%s"
            % (after or "?", (out or "").strip()[:160]))
    rollback = ""
    if orig:
        rollback = ("Set-Partition -DiskNumber %d -PartitionNumber %d -GptType '{%s}'"
                    % (disk_i, part_i, orig.strip("{}")))
    try:
        log_write("operation", "ESP GptType 修复 disk=%s part=%s before=%s after=%s ok=%s"
                  % (disk_i, part_i, orig, after, ok))
    except Exception:
        pass
    return {"ok": ok, "note": note, "before": orig, "after": after,
            "rollback": rollback, "backup": backup, "gpt_backup": gpt_bin,
            "ptype": post.get("ptype") or "", "bcd": bool(post.get("bcd"))}


_RESIDUE_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{}
$run=@()
foreach($pn in @('SetupHost','MoUsoCoreWorker','WindowsUpdateBox')){ if(Get-Process -Name $pn -ErrorAction SilentlyContinue){ $run+=$pn } }
$o.running=$run
if($run.Count -gt 0){ $o | ConvertTo-Json -Compress; exit }
$stopped=@()
foreach($n in @('UsoSvc','wuauserv','bits','DoSvc')){
  try {
    $s=Get-Service -Name $n -ErrorAction Stop
    if($s -and $s.Status -ne 'Stopped'){ Stop-Service -Name $n -Force -ErrorAction Stop; $stopped+=$n }
  } catch {}
}
foreach($pn in @('MoUsoCoreWorker','SetupHost','WindowsUpdateBox')){ try { Get-Process -Name $pn -ErrorAction Stop | Stop-Process -Force -ErrorAction SilentlyContinue } catch {} }
$sd=$env:SystemDrive+'\'
$paths=@((Join-Path $sd '$WINDOWS.~BT'),(Join-Path $sd '$WINDOWS.~WS'),(Join-Path $env:SystemRoot 'Panther\NewOs'))
$removed=@(); $left=@()
foreach($p in $paths){
  if(Test-Path -LiteralPath $p){
    & takeown /f "$p" /r /d y *> $null
    & icacls "$p" /grant "*S-1-5-32-544:F" /t /c *> $null
    Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue
    if(Test-Path -LiteralPath $p){
      & cmd.exe /c ('rd /s /q "' + $p + '"') *> $null
    }
    if(Test-Path -LiteralPath $p){ $left+=$p } else { $removed+=$p }
  }
}
foreach($n in $stopped){ try { Start-Service -Name $n -ErrorAction SilentlyContinue } catch {} }
$o.removed=$removed; $o.left=$left
$o | ConvertTo-Json -Compress
"""


def residue_clean():
    """清理失败残留（R2）：停服务 → 删 $WINDOWS.~BT / ~WS / Panther\\NewOs → 验证不存在。

    更新进程正在运行（SetupHost/MoUsoCoreWorker/WindowsUpdateBox）时拒绝执行。
    """
    if not is_admin():
        return {"ok": False, "note": "需要管理员权限", "removed": [], "left": []}
    obj, raw = _ps_json(_RESIDUE_PS, timeout=120)
    if not isinstance(obj, dict):
        return {"ok": False, "note": "清理脚本没有返回结果：%s" % (raw or "")[:160],
                "removed": [], "left": []}
    runp = obj.get("running") or []
    if runp:
        return {"ok": False,
                "note": "更新正在运行（%s），请等它结束再清理" % " / ".join(runp),
                "removed": [], "left": []}
    removed = list(obj.get("removed") or [])
    left = list(obj.get("left") or [])
    ok = not left
    if ok and removed:
        note = "已清理 %d 个残留目录：%s" % (len(removed), "、".join(removed))
    elif ok:
        note = "没有需要清理的残留目录"
    else:
        note = "仍有残留未能删除（可能被占用/权限不足）：%s" % "、".join(left)
    try:
        log_write("operation", "清理更新残留 removed=%s left=%s" % (removed, left))
    except Exception:
        pass
    return {"ok": ok, "note": note, "removed": removed, "left": left}
