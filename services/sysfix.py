# -*- coding: utf-8 -*-
"""系统修复：打印队列 / 音频服务 / 时间同步 / 图标缩略图缓存 / 字体缓存 /
DISM→SFC 联合修复 / 蓝屏与意外重启诊断（R24–R28 / R37 / R41）。

写操作前一律检查管理员权限；改前记录/改后回读；全部结果返回
{ok, note, steps:[{name, ok, note}]}，由 UI 统一展示。
"""

import json
import os
import re
import subprocess
import time

from services._win import is_admin, log_write, ps


def _log(cat, text):
    try:
        log_write(cat, text)
    except Exception:
        pass


def _ps_json(script, timeout=120):
    rc, txt = ps(script, timeout=timeout)
    s = (txt or "").strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j <= i:
        return None, s
    try:
        return json.loads(s[i:j + 1]), s
    except ValueError:
        return None, s


def _fail(note):
    return {"ok": False, "note": note, "steps": []}


def _shape(obj, raw, fallback_ok=False):
    """把 PS 返回的 JSON 规整成统一结构。"""
    if not isinstance(obj, dict):
        return {"ok": False, "note": "脚本没有返回可解析结果：%s" % (raw or "")[:160],
                "steps": []}
    steps = []
    for s in (obj.get("steps") or []):
        if isinstance(s, dict):
            steps.append({"name": s.get("name") or "", "ok": bool(s.get("ok")),
                          "note": s.get("note") or ""})
    out = {"ok": bool(obj.get("ok", fallback_ok)), "note": obj.get("note") or "",
           "steps": steps}
    if obj.get("status"):
        out["status"] = obj.get("status")
    return out


# ---------------- R24 打印队列修复 ----------------
_PRINT_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{steps=@()}
function AddStep($n,$ok,$note){ $script:o.steps += @{name=$n;ok=[bool]$ok;note=[string]$note} }
$svc=Get-Service -Name Spooler -ErrorAction SilentlyContinue
if(-not $svc){ AddStep '打印服务存在' $false 'Spooler 服务不存在'; $o.ok=$false; $o.note='系统没有 Spooler 服务'; $o|ConvertTo-Json -Depth 5 -Compress; exit }
$mode=[string](Get-CimInstance Win32_Service -Filter "Name='Spooler'").StartMode
if($svc.Status -eq 'Running'){
  try { Stop-Service -Name Spooler -Force -ErrorAction Stop; AddStep '停止打印服务' $true '已停止' } catch { AddStep '停止打印服务' $false $_.Exception.Message }
} else { AddStep '停止打印服务' $true ('原本未运行（' + [string]$svc.Status + '）') }
$dir=Join-Path $env:SystemRoot 'System32\spool\PRINTERS'
$removed=0; $failed=@()
if(Test-Path -LiteralPath $dir){
  Get-ChildItem -LiteralPath $dir -Force -ErrorAction SilentlyContinue | ForEach-Object {
    try { Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop; $removed++ } catch { $failed += $_.Name }
  }
}
AddStep '清空打印队列' ($failed.Count -eq 0) ("清理 " + $removed + " 个文件" + $(if($failed.Count -gt 0){'；失败：' + ($failed -join '、')}else{''}))
try {
  $cur=[string](Get-CimInstance Win32_Service -Filter "Name='Spooler'").StartMode
  if($cur -ne 'Manual'){ Set-Service -Name Spooler -StartupType Manual -ErrorAction Stop; AddStep '启动类型设为手动' $true ("原为 " + $cur + " → Manual") }
  else { AddStep '启动类型设为手动' $true '原本就是 Manual' }
} catch { AddStep '启动类型设为手动' $false $_.Exception.Message }
try { Start-Service -Name Spooler -ErrorAction Stop; AddStep '启动打印服务' $true '已启动' } catch { AddStep '启动打印服务' $false $_.Exception.Message }
$s2=Get-Service -Name Spooler
$left=0; try { $left=@(Get-ChildItem -LiteralPath $dir -Force -ErrorAction SilentlyContinue).Count } catch {}
$o.ok = ($s2.Status -eq 'Running' -and $failed.Count -eq 0)
$o.note = "打印服务=" + [string]$s2.Status + "；队列剩余 " + $left + " 项"
$o | ConvertTo-Json -Depth 5 -Compress
"""


def fix_print_queue():
    """R24：重启 Spooler、清空打印队列、启动类型修回手动，回读状态。"""
    if not is_admin():
        return _fail("需要管理员权限")
    obj, raw = _ps_json(_PRINT_PS, timeout=90)
    res = _shape(obj, raw)
    _log("operation", "打印队列修复 ok=%s note=%s" % (res.get("ok"), res.get("note")))
    return res


# ---------------- R25 音频服务修复 ----------------
_AUDIO_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{steps=@()}
function AddStep($n,$ok,$note){ $script:o.steps += @{name=$n;ok=[bool]$ok;note=[string]$note} }
$names=@('AudioEndpointBuilder','Audiosrv')
$missing=@(); foreach($n in $names){ if(-not (Get-Service -Name $n -ErrorAction SilentlyContinue)){ $missing+=$n } }
if($missing.Count -gt 0){ AddStep '音频服务存在' $false ('缺失：' + ($missing -join '、')); $o.ok=$false; $o.note='音频服务缺失'; $o|ConvertTo-Json -Depth 5 -Compress; exit }
try { Stop-Service -Name Audiosrv -Force -ErrorAction Stop; AddStep '停止 Windows Audio' $true '已停止' } catch { AddStep '停止 Windows Audio' $true '原本未运行/已停止' }
try { Stop-Service -Name AudioEndpointBuilder -Force -ErrorAction Stop; AddStep '停止音频终结点生成器' $true '已停止' } catch { AddStep '停止音频终结点生成器' $true '原本未运行/已停止' }
$want=@{'Audiosrv'='Manual';'AudioEndpointBuilder'='Automatic'}
foreach($n in @('Audiosrv','AudioEndpointBuilder')){
  $cur=[string](Get-CimInstance Win32_Service -Filter ("Name='" + $n + "'")).StartMode
  if($cur -eq 'Disabled'){
    try { Set-Service -Name $n -StartupType $want[$n] -ErrorAction Stop; AddStep ('恢复启动类型 ' + $n) $true ('Disabled → ' + $want[$n]) } catch { AddStep ('恢复启动类型 ' + $n) $false $_.Exception.Message }
  }
}
try { Start-Service -Name AudioEndpointBuilder -ErrorAction Stop; AddStep '启动音频终结点生成器' $true '已启动' } catch { AddStep '启动音频终结点生成器' $false $_.Exception.Message }
try { Start-Service -Name Audiosrv -ErrorAction Stop; AddStep '启动 Windows Audio' $true '已启动' } catch { AddStep '启动 Windows Audio' $false $_.Exception.Message }
$a=Get-Service -Name Audiosrv; $b=Get-Service -Name AudioEndpointBuilder
$o.ok = ($a.Status -eq 'Running' -and $b.Status -eq 'Running')
$o.note = "Audiosrv=" + [string]$a.Status + "；AudioEndpointBuilder=" + [string]$b.Status
$o | ConvertTo-Json -Depth 5 -Compress
"""


def fix_audio_service():
    """R25：重启 Audiosrv / AudioEndpointBuilder（被禁用的恢复默认启动类型）。"""
    if not is_admin():
        return _fail("需要管理员权限")
    obj, raw = _ps_json(_AUDIO_PS, timeout=90)
    res = _shape(obj, raw)
    _log("operation", "音频服务修复 ok=%s note=%s" % (res.get("ok"), res.get("note")))
    return res


# ---------------- R26 系统时间校准 ----------------
_TIME_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{steps=@()}
function AddStep($n,$ok,$note){ $script:o.steps += @{name=$n;ok=[bool]$ok;note=[string]$note} }
$s=Get-Service -Name w32time -ErrorAction SilentlyContinue
if(-not $s){ AddStep '时间服务存在' $false 'w32time 服务不存在'; $o.ok=$false; $o.note='系统没有 w32time 服务'; $o|ConvertTo-Json -Depth 5 -Compress; exit }
$cur=[string](Get-CimInstance Win32_Service -Filter "Name='w32time'").StartMode
if($cur -eq 'Disabled'){
  try { Set-Service -Name w32time -StartupType Manual -ErrorAction Stop; AddStep '恢复启动类型 w32time' $true 'Disabled → Manual' } catch { AddStep '恢复启动类型 w32time' $false $_.Exception.Message }
}
if($s.Status -ne 'Running'){
  try { Start-Service -Name w32time -ErrorAction Stop; AddStep '启动 w32time 服务' $true '已启动' } catch { AddStep '启动 w32time 服务' $false $_.Exception.Message }
} else { AddStep '启动 w32time 服务' $true '原本就在运行' }
$out1 = (& w32tm /resync /force 2>&1 | Out-String).Trim()
$rc1 = $LASTEXITCODE
if($rc1 -eq 0){ AddStep '立即同步时间' $true ('w32tm /resync 成功：' + (($out1 -replace '\s+',' ').Trim())) }
else { AddStep '立即同步时间' $false ('w32tm /resync 返回 ' + $rc1 + '：' + (($out1 -replace '\s+',' ').Trim())) }
$st = (& w32tm /query /status 2>&1 | Out-String).Trim()
$lines = @($st -split "`n" | Select-Object -First 14)
$o.status = ($lines -join "`n")
$s2=Get-Service -Name w32time
$o.ok = ($s2.Status -eq 'Running' -and $rc1 -eq 0)
$o.note = "w32time=" + [string]$s2.Status + "；" + $(if($rc1 -eq 0){'时间已同步'}else{'同步未成功（见步骤输出）'})
$o | ConvertTo-Json -Depth 5 -Compress
"""


def fix_time_sync():
    """R26：启动/恢复 w32time → w32tm /resync /force → 读回状态。"""
    if not is_admin():
        return _fail("需要管理员权限")
    obj, raw = _ps_json(_TIME_PS, timeout=120)
    res = _shape(obj, raw)
    _log("operation", "时间同步修复 ok=%s note=%s" % (res.get("ok"), res.get("note")))
    return res


# ---------------- R27 图标 / 缩略图缓存重建 ----------------
_ICON_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{steps=@()}
function AddStep($n,$ok,$note){ $script:o.steps += @{name=$n;ok=[bool]$ok;note=[string]$note} }
$ex=Join-Path $env:LOCALAPPDATA 'Microsoft\Windows\Explorer'
$roots=@($ex, $env:LOCALAPPDATA)
$targets=@()
foreach($r in $roots){
  if(Test-Path -LiteralPath $r){
    $targets += @(Get-ChildItem -LiteralPath $r -File -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -like 'iconcache*.db' -or $_.Name -like 'thumbcache*.db' -or $_.Name -eq 'IconCache.db' })
  }
}
AddStep '发现图标/缩略图缓存' $true ("共 " + $targets.Count + " 个文件")
$had=@(Get-Process -Name explorer -ErrorAction SilentlyContinue).Count
if($had -gt 0){
  try { Get-Process -Name explorer -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction Stop; AddStep '停止资源管理器' $true '已停止' } catch { AddStep '停止资源管理器' $false $_.Exception.Message }
  Start-Sleep -Milliseconds 900
} else { AddStep '停止资源管理器' $true '原本未运行' }
$removed=0; $failed=@()
foreach($f in $targets){
  try { Remove-Item -LiteralPath $f.FullName -Force -ErrorAction Stop; $removed++ } catch { $failed += $f.Name }
}
AddStep '删除缓存文件' ($failed.Count -eq 0) ("已删 " + $removed + " 个" + $(if($failed.Count -gt 0){'；失败：' + ($failed -join '、')}else{''}))
try { Start-Process -FilePath (Join-Path $env:SystemRoot 'explorer.exe'); AddStep '重启资源管理器' $true '已启动' } catch { AddStep '重启资源管理器' $false $_.Exception.Message }
Start-Sleep -Milliseconds 700
$left=@()
foreach($r in $roots){
  if(Test-Path -LiteralPath $r){
    $left += @(Get-ChildItem -LiteralPath $r -File -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -like 'iconcache*.db' -or $_.Name -like 'thumbcache*.db' })
  }
}
$exOk = (@(Get-Process -Name explorer -ErrorAction SilentlyContinue).Count -gt 0)
$o.ok = ($failed.Count -eq 0 -and $exOk)
$o.note = "已删 " + $removed + " 个缓存文件；剩余 " + $left.Count + " 个；资源管理器=" + $(if($exOk){'运行中'}else{'未启动'})
$o | ConvertTo-Json -Depth 5 -Compress
"""


def fix_icon_cache():
    """R27：停 explorer → 删 iconcache/thumbcache → 重启 explorer，回读剩余与进程。"""
    if not is_admin():
        return _fail("需要管理员权限")
    obj, raw = _ps_json(_ICON_PS, timeout=120)
    res = _shape(obj, raw)
    _log("operation", "图标/缩略图缓存重建 ok=%s note=%s" % (res.get("ok"), res.get("note")))
    return res


# ---------------- R28 字体缓存重建 ----------------
_FONT_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{steps=@()}
function AddStep($n,$ok,$note){ $script:o.steps += @{name=$n;ok=[bool]$ok;note=[string]$note} }
$svc=Get-Service -Name FontCache -ErrorAction SilentlyContinue
if($svc -and $svc.Status -eq 'Running'){
  try { Stop-Service -Name FontCache -Force -ErrorAction Stop; AddStep '停止字体缓存服务' $true '已停止' } catch { AddStep '停止字体缓存服务' $false $_.Exception.Message }
} else { AddStep '停止字体缓存服务' $true '原本未运行' }
Start-Sleep -Milliseconds 500
$dirs=@((Join-Path $env:SystemRoot 'ServiceProfiles\LocalService\AppData\Local\FontCache'))
$removed=0; $failed=@()
foreach($d in $dirs){
  if(Test-Path -LiteralPath $d){
    Get-ChildItem -LiteralPath $d -Force -ErrorAction SilentlyContinue | ForEach-Object {
      if($_.PSIsContainer){
        try { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction Stop } catch { $failed += $_.Name }
      } else {
        try { Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop; $removed++ } catch { $failed += $_.Name }
      }
    }
  }
}
AddStep '清空字体缓存文件' ($failed.Count -eq 0) ("已删 " + $removed + " 个文件" + $(if($failed.Count -gt 0){'；失败：' + ($failed -join '、')}else{''}))
if($svc){
  try { Start-Service -Name FontCache -ErrorAction Stop; AddStep '启动字体缓存服务' $true '已启动' } catch { AddStep '启动字体缓存服务' $false $_.Exception.Message }
} else { AddStep '启动字体缓存服务' $true '系统没有 FontCache 服务（跳过）' }
$left=0; foreach($d in $dirs){ if(Test-Path -LiteralPath $d){ $left += @(Get-ChildItem -LiteralPath $d -Force -ErrorAction SilentlyContinue).Count } }
$s2=Get-Service -Name FontCache -ErrorAction SilentlyContinue
$okStatus = (-not $s2) -or ($s2.Status -eq 'Running')
$o.ok = ($failed.Count -eq 0 -and $okStatus)
$o.note = "已删 " + $removed + " 个缓存文件；剩余 " + $left + " 个；字体缓存服务=" + $(if($s2){[string]$s2.Status}else{'不存在'})
$o | ConvertTo-Json -Depth 5 -Compress
"""


def fix_font_cache():
    """R28：停 FontCache 服务 → 清 ServiceProfiles 下字体缓存 → 启动服务并回读。"""
    if not is_admin():
        return _fail("需要管理员权限")
    obj, raw = _ps_json(_FONT_PS, timeout=120)
    res = _shape(obj, raw)
    _log("operation", "字体缓存重建 ok=%s note=%s" % (res.get("ok"), res.get("note")))
    return res


# ---------------- R37 DISM → SFC 联合修复向导 ----------------
def _run_long(cmd, timeout=3600):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="mbcs",
                           errors="replace", timeout=timeout,
                           creationflags=0x08000000)
        return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()
    except subprocess.TimeoutExpired:
        return -1, "超时（超过 %d 秒）" % timeout
    except Exception as e:
        return -2, str(e)


def _dism_note(rc, txt):
    low = (txt or "").lower()
    if rc == 0:
        return ("DISM 组件存储修复完成" if ("completed successfully" in low
                                       or "操作成功完成" in txt or "成功" in txt)
                else "DISM 执行完成（返回码 0）")
    if rc == 3010:
        return "DISM 修复成功，需重启生效（返回码 3010）"
    if rc == -1:
        return "DISM 超时（组件损坏严重或网络慢时常见，可重试）"
    if rc == -2:
        return "DISM 执行失败：%s" % (txt or "")[:160]
    return "DISM 返回码 %d" % rc


def _sfc_note(rc, txt):
    t = txt or ""
    if "未找到任何完整性冲突" in t or "did not find any integrity violations" in t.lower():
        return "未发现系统文件完整性问题"
    if "成功修复" in t or "successfully repaired" in t.lower():
        return "发现损坏并已成功修复系统文件"
    if "无法修复" in t or "unable to fix" in t.lower():
        return "发现损坏文件但存在无法修复项，建议查看 CBS.log"
    if rc == 0:
        return "SFC 扫描完成（返回码 0）"
    if rc == -1:
        return "SFC 超时（可重启后再单独跑一次）"
    if rc == -2:
        return "SFC 执行失败：%s" % t[:160]
    return "SFC 返回码 %d" % rc


def fix_dism_sfc_wizard():
    """R37：先 DISM /RestoreHealth 再 sfc /scannow，逐步报告并中文解读退出码。"""
    if not is_admin():
        return _fail("需要管理员权限")
    steps = []
    rc_d, out_d = _run_long(["Dism", "/Online", "/Cleanup-Image", "/RestoreHealth"])
    d_ok = rc_d in (0, 3010)
    steps.append({"name": "1/2 DISM 修复组件存储", "ok": d_ok,
                  "note": _dism_note(rc_d, out_d), "tail": out_d[-900:]})
    rc_s, out_s = _run_long(["sfc", "/scannow"])
    s_text = _sfc_note(rc_s, out_s)
    s_ok = (rc_s == 0) and ("无法修复" not in out_s) and ("unable to fix" not in out_s.lower())
    steps.append({"name": "2/2 SFC 扫描系统文件", "ok": s_ok,
                  "note": s_text, "tail": out_s[-900:]})
    ok = d_ok and s_ok
    note = "DISM：%s ｜ SFC：%s" % (steps[0]["note"], steps[1]["note"])
    _log("operation", "DISM→SFC 联合修复 ok=%s rc_d=%s rc_s=%s" % (ok, rc_d, rc_s))
    return {"ok": ok, "note": note, "steps": steps,
            "dism_rc": rc_d, "sfc_rc": rc_s}


# ---------------- R41 蓝屏 / 意外重启诊断（只读） ----------------
_CRASH_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{}
$dumps=@()
try {
  $dd=Join-Path $env:SystemRoot 'Minidump'
  if(Test-Path -LiteralPath $dd){
    Get-ChildItem -LiteralPath $dd -Filter *.dmp -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 10 | ForEach-Object { $dumps += @{name=$_.Name;t=$_.LastWriteTime.ToString('yyyy-MM-dd HH:mm');size=$_.Length} }
  }
} catch {}
$o.dumps=$dumps
$o.mem=@{exists=$false;t='';size=0}
try {
  $m=Join-Path $env:SystemRoot 'MEMORY.DMP'
  if(Test-Path -LiteralPath $m){ $fi=Get-Item -LiteralPath $m; $o.mem=@{exists=$true;t=$fi.LastWriteTime.ToString('yyyy-MM-dd HH:mm');size=$fi.Length} }
} catch {}
$ev=@()
try {
  $from=(Get-Date).AddDays(-30)
  $list=Get-WinEvent -FilterHashtable @{LogName='System';Id=41,1001,6008;StartTime=$from} -MaxEvents 20 -ErrorAction Stop
  foreach($e in $list){
    $src=''; try { $src=[string]$e.ProviderName } catch {}
    $mm=($e.Message -replace "\s+",' ')
    if($mm.Length -gt 400){ $mm=$mm.Substring(0,400) }
    $ev += @{t=$e.TimeCreated.ToString('yyyy-MM-dd HH:mm');id=[int]$e.Id;src=$src;m=$mm}
  }
} catch {}
$o.events=$ev
$o | ConvertTo-Json -Depth 6 -Compress
"""

# 常见蓝屏错误码 → (名称, 中文排查方向)
BUGCHECK_HINTS = {
    "0x0000007e": ("SYSTEM_THREAD_EXCEPTION_NOT_HANDLED", "常见于驱动冲突/损坏；回想最近更新的驱动或设备"),
    "0x0000001e": ("KMODE_EXCEPTION_NOT_HANDLED", "驱动或内核异常；查最近安装的驱动"),
    "0x00000050": ("PAGE_FAULT_IN_NONPAGED_AREA", "内存或驱动问题；先测内存、更新驱动"),
    "0x0000000a": ("IRQL_NOT_LESS_OR_EQUAL", "驱动访问非法内存；更新/回滚驱动"),
    "0x000000d1": ("DRIVER_IRQL_NOT_LESS_OR_EQUAL", "网卡/显卡等驱动问题"),
    "0x00000116": ("VIDEO_TDR_FAILURE", "显卡驱动超时；更新/重装显卡驱动"),
    "0x00000124": ("WHEA_UNCORRECTABLE_ERROR", "硬件错误（CPU/内存/主板/电源）"),
    "0x00000101": ("CLOCK_WATCHDOG_TIMEOUT", "CPU 超频/供电/驱动"),
    "0x000000ef": ("CRITICAL_PROCESS_DIED", "关键系统进程终止；查系统文件/驱动"),
    "0x0000003b": ("SYSTEM_SERVICE_EXCEPTION", "驱动/系统服务异常"),
    "0x0000007b": ("INACCESSIBLE_BOOT_DEVICE", "存储驱动/BIOS SATA 模式"),
}


def _norm_code(c):
    c = (c or "").lower()
    # 0x1000007e 之类的高位标志 → 取低 32 位
    if len(c) > 10 and c.startswith("0x1"):
        return "0x" + c[-8:]
    return c


def diag_crash_reboot():
    """R41（只读）：Minidump / MEMORY.DMP + 事件 41/1001/6008 → 中文结论。"""
    obj, raw = _ps_json(_CRASH_PS, timeout=120)
    if not isinstance(obj, dict):
        return {"ok": False, "note": "读取蓝屏/重启记录失败：%s" % (raw or "")[:160],
                "dumps": [], "events": [], "handlers": [], "verdict": "", "advice": ""}
    dumps = [d for d in (obj.get("dumps") or []) if isinstance(d, dict)]
    mem = obj.get("mem") or {}
    events = [e for e in (obj.get("events") or []) if isinstance(e, dict)]
    bug = [e for e in events if int(e.get("id") or 0) == 1001]
    kp = [e for e in events if int(e.get("id") or 0) == 41]
    unx = [e for e in events if int(e.get("id") or 0) == 6008]

    # 从 1001 事件里抠蓝屏错误码
    codes, seen = [], set()
    for e in bug:
        for m in re.findall(r"0x[0-9A-Fa-f]{6,12}", e.get("m") or ""):
            nc = _norm_code(m)
            if nc not in seen:
                seen.add(nc)
                codes.append(nc)
    handlers = []
    for c in codes[:3]:
        hit = BUGCHECK_HINTS.get(c)
        if hit:
            handlers.append("%s（%s）→ %s" % (c, hit[0], hit[1]))
        elif c not in ("0x0", "0x00000000"):
            handlers.append("%s → 常见于驱动/硬件问题，可用 WinDbg 分析 dump" % c)

    verdict, advice = "近 30 天未发现蓝屏或异常重启记录", "系统在这段时间没有蓝屏记录。"
    if bug:
        code_txt = ("；错误码：" + "、".join(handlers)) if handlers else ""
        verdict = "发现 %d 次蓝屏（BugCheck 1001），最近 %s%s" % (
            len(bug), bug[0].get("t") or "?", code_txt)
        if handlers:
            advice = "优先按错误码方向排查：" + handlers[0].split("→")[-1].strip()
        else:
            advice = "查看 Minidump（%s）可用 WinDbg/BlueScreenView 定位驱动。" % (
                dumps[0].get("name") if dumps else "无 dump 文件；可先开启小内存转储")
    elif kp or unx:
        n = len(kp) + len(unx)
        verdict = "近 30 天有 %d 次异常重启/断电（Kernel-Power 41 ×%d / 6008 ×%d），未见蓝屏记录" % (
            n, len(kp), len(unx))
        advice = ("多为断电、死机后强制关机或电源/内存不稳；确保供电稳定并跑一次内存诊断，"
                  "偶发一次可忽略。")
    elif dumps:
        verdict = "没有近期蓝屏事件，但存在历史 dump 文件（最新 %s）" % (
            dumps[0].get("t") or dumps[0].get("name"))
        advice = "可用 WinDbg / BlueScreenView 打开最新 dump 查看历史原因。"
    note = "dump %d 个；蓝屏事件 %d 条；异常重启 %d 条" % (len(dumps), len(bug), len(kp) + len(unx))
    return {"ok": True, "note": note, "dumps": dumps, "mem": mem, "events": events[:30],
            "handlers": handlers, "verdict": verdict, "advice": advice,
            "counts": {"bugcheck": len(bug), "kernel_power": len(kp), "unexpected": len(unx)}}
