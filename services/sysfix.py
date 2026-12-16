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
from services.service_levels import LEVELS, LEVEL_CRIT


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
    if isinstance(obj.get("prior"), dict):
        out["prior"] = obj.get("prior")
    return out


# 启动类型字符串 → 注册表 Services\<名>\Start 数值（2=自动 3=手动 4=禁用）
_START_NUM = {"boot": 0, "system": 1, "auto": 2, "automatic": 2,
              "manual": 3, "disabled": 4}


def _record_start_undo(title, prior, targets, detail=""):
    """R29：把「修复前的服务启动类型」记进撤销中心（只记真正被改过的服务）。

    prior = 修复前 PS 读到的 {服务名: StartMode 原值}；targets = {服务名: 修复后目标}。
    没有任何服务被改启动类型 → 返回 ""（撤销中心不写空批次）。
    """
    items = []
    for name, want in (targets or {}).items():
        before = str((prior or {}).get(name) or "").strip()
        bl = before.lower()
        if before and bl != str(want).lower() and bl in _START_NUM:
            items.append({"label": "服务 %s 启动类型恢复为 %s" % (name, before),
                          "undo": {"type": "service_start", "name": name,
                                   "start": _START_NUM[bl]}})
    if not items:
        return ""
    try:
        from services import history as _H
        b = _H.record("sysfix", title, source="系统修复", detail=detail,
                      items=items, ok=len(items),
                      note="撤销会恢复修复前的服务启动类型")
        return str((b or {}).get("id") or "")
    except Exception:
        return ""


# ---------------- R24 打印队列修复 ----------------
_PRINT_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=@{steps=@()}
function AddStep($n,$ok,$note){ $script:o.steps += @{name=$n;ok=[bool]$ok;note=[string]$note} }
$svc=Get-Service -Name Spooler -ErrorAction SilentlyContinue
if(-not $svc){ AddStep '打印服务存在' $false 'Spooler 服务不存在'; $o.ok=$false; $o.note='系统没有 Spooler 服务'; $o|ConvertTo-Json -Depth 5 -Compress; exit }
$mode=[string](Get-CimInstance Win32_Service -Filter "Name='Spooler'").StartMode
$o.prior=@{'Spooler'=$mode}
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
    if res.get("ok"):
        res["undo_id"] = _record_start_undo(
            "打印队列修复", res.get("prior"), {"Spooler": "manual"},
            "修复前的服务启动类型（Spooler）")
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
$priorMap=@{}
foreach($n in @('Audiosrv','AudioEndpointBuilder')){ $priorMap[$n]=[string](Get-CimInstance Win32_Service -Filter ("Name='" + $n + "'")).StartMode }
$o.prior=$priorMap
try { Stop-Service -Name Audiosrv -Force -ErrorAction Stop; AddStep '停止 Windows Audio' $true '已停止' } catch { AddStep '停止 Windows Audio' $true '原本未运行/已停止' }
try { Stop-Service -Name AudioEndpointBuilder -Force -ErrorAction Stop; AddStep '停止音频终结点生成器' $true '已停止' } catch { AddStep '停止音频终结点生成器' $true '原本未运行/已停止' }
$want=@{'Audiosrv'='Automatic';'AudioEndpointBuilder'='Automatic'}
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
    if res.get("ok"):
        res["undo_id"] = _record_start_undo(
            "音频服务修复", res.get("prior"),
            {"Audiosrv": "automatic", "AudioEndpointBuilder": "automatic"},
            "修复前的服务启动类型（音频服务）")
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
$o.prior=@{'w32time'=$cur}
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
    if res.get("ok"):
        res["undo_id"] = _record_start_undo(
            "系统时间校准", res.get("prior"), {"w32time": "manual"},
            "修复前的服务启动类型（w32time）")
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


# ---------------- R40 关键服务误禁修复 ----------------
# 「别碰」级服务里可确认 Windows 默认启动类型的用户态服务（内核驱动类不列入，避免误设）。
CRIT_DEFAULT_START = {
    "rpcss": "Automatic", "dcomlaunch": "Automatic", "rpceptmapper": "Automatic",
    "lsm": "Automatic", "power": "Automatic", "eventlog": "Automatic",
    "winmgmt": "Automatic", "schedule": "Automatic", "themes": "Automatic",
    "samss": "Automatic", "profsvc": "Automatic", "brokerinfrastructure": "Automatic",
    "systemeventsbroker": "Automatic", "gpsvc": "Automatic", "cryptsvc": "Automatic",
    "dhcp": "Automatic", "dnscache": "Automatic", "lanmanworkstation": "Automatic",
    "wcmsvc": "Automatic", "wlansvc": "Automatic", "mpssvc": "Automatic",
    "bfe": "Automatic", "nsi": "Automatic", "usermanager": "Automatic",
    "audiosrv": "Automatic", "audioendpointbuilder": "Automatic",
    "windefend": "Automatic", "wscsvc": "Automatic",
    "netman": "Manual", "policyagent": "Manual", "plugplay": "Manual",
    "securityhealthservice": "Manual", "waasmedicsvc": "Manual",
    "trustinstaller": "Manual",
}
_DEFAULT_NUM = {"automatic": 2, "manual": 3}
_START_NUMR = {0: "Boot", 1: "System", 2: "Auto", 3: "Manual", 4: "Disabled"}


def _reg_start_value(name):
    """读 HKLM\\SYSTEM\\CurrentControlSet\\Services\\<name> 的 Start；读不到 → None。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\%s" % name, 0,
                            winreg.KEY_READ) as k:
            return int(winreg.QueryValueEx(k, "Start")[0])
    except Exception:
        return None


def scan_critical_disabled():
    """R40（只读）：服务等级知识库里「别碰」级但目前被禁用的服务。"""
    items, extra = [], []
    for name, lv in LEVELS.items():
        if lv[0] != LEVEL_CRIT:
            continue
        st = _reg_start_value(name)
        if st != 4:
            continue
        d = CRIT_DEFAULT_START.get(name)
        row = {"name": name, "consequence": lv[1],
               "default": d or "", "fixable": bool(d)}
        if d:
            items.append(row)
        else:
            extra.append(row)
    items.sort(key=lambda x: x["name"])
    extra.sort(key=lambda x: x["name"])
    return {"ok": True, "items": items, "extra": extra,
            "note": "发现 %d 个关键服务被禁用；可自动恢复 %d 个（默认启动类型已知），"
                    "另有 %d 个（内核驱动/默认未知）请手动处理" % (
                        len(items) + len(extra), len(items), len(extra))}


_CRIT_START_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$names = %s
$res=@()
foreach($n in $names){
  $s=Get-Service -Name $n -ErrorAction SilentlyContinue
  if($s -and $s.Status -ne 'Running'){
    try { Start-Service -Name $n -ErrorAction Stop } catch {}
  }
  $s2=Get-Service -Name $n -ErrorAction SilentlyContinue
  $res += @{name=$n;state=$(if($s2){[string]$s2.Status}else{'missing'})}
}
$res | ConvertTo-Json -Depth 4 -Compress
"""


def fix_critical_services(names):
    """R40：把选中的「别碰」级被禁服务恢复为 Windows 默认启动类型并尝试启动。

    只接受 CRIT_DEFAULT_START 白名单；写注册表 Start 后回读校验；记入撤销中心。
    返回 {ok, note, steps, undo_id, changed}。
    """
    if not is_admin():
        return _fail("需要管理员权限")
    want = [str(n) for n in (names or []) if str(n) in CRIT_DEFAULT_START]
    if not want:
        return _fail("没有可恢复的服务（只支持白名单内的关键服务）")
    steps, undo_items, changed = [], [], []
    for n in want:
        before = _reg_start_value(n)
        if before is None:
            steps.append({"name": n, "ok": False, "note": "读不到该服务注册表项"})
            continue
        tgt_name = CRIT_DEFAULT_START[n]
        tgt = _DEFAULT_NUM[tgt_name]
        if before == tgt:
            steps.append({"name": n, "ok": True, "note": "启动类型已是 %s，无需改" % tgt_name})
            continue
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SYSTEM\CurrentControlSet\Services\%s" % n, 0,
                                winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "Start", 0, winreg.REG_DWORD, tgt)
        except Exception as e:
            steps.append({"name": n, "ok": False, "note": "写入失败：%s" % str(e)[:80]})
            continue
        after = _reg_start_value(n)
        ok = (after == tgt)
        steps.append({"name": n, "ok": ok,
                      "note": ("启动类型 %s → %s（回读 %s）"
                               % (_START_NUMR.get(before, str(before)), tgt_name,
                                  _START_NUMR.get(after, str(after)) if after is not None else "?"))
                              if ok else "回读不一致（写 %s，读 %s）" % (tgt, after)})
        if ok:
            changed.append(n)
            undo_items.append({"label": "服务 %s 恢复为禁用" % n,
                               "undo": {"type": "service_start", "name": n, "start": before}})

    # 尝试启动恢复后的服务并回读状态（取不到状态不算失败，仅在 note 里体现）
    if changed:
        arr = "@(" + ",".join("'%s'" % n.replace("'", "''") for n in changed) + ")"
        state_map = {}
        try:
            rc, txt = ps(_CRIT_START_PS % arr, timeout=90)
            s = (txt or "").strip()
            i, j = s.find("["), s.rfind("]")
            if i >= 0 and j > i:
                data = json.loads(s[i:j + 1])
            else:
                i, j = s.find("{"), s.rfind("}")
                data = json.loads(s[i:j + 1]) if i >= 0 and j > i else []
            if isinstance(data, dict):
                data = [data]
            for d in (data or []):
                if isinstance(d, dict) and d.get("name"):
                    state_map[d["name"]] = d.get("state") or ""
        except Exception:
            state_map = {}
        for stp in steps:
            nm = stp.get("name") or ""
            if nm in state_map and stp.get("ok"):
                stp["note"] += "；服务=%s" % state_map[nm]

    undo_id = ""
    if undo_items:
        try:
            from services import history as _H
            b = _H.record("sysfix", "关键服务误禁修复", source="系统修复",
                          detail="恢复 %d 个关键服务的默认启动类型" % len(changed),
                          items=undo_items, ok=len(changed),
                          note="撤销会把这些服务恢复为禁用")
            undo_id = str((b or {}).get("id") or "")
        except Exception:
            undo_id = ""
    ok = bool(steps) and all(s["ok"] for s in steps)
    bad_n = sum(1 for s in steps if not s["ok"])
    note = "已恢复 %d 个关键服务%s%s" % (
        len(changed), ("：" + "、".join(changed)) if changed else "",
        ("；失败 %d 个" % bad_n) if bad_n else "")
    _log("operation", "关键服务误禁修复 ok=%s changed=%s" % (ok, changed))
    return {"ok": ok, "note": note, "steps": steps, "undo_id": undo_id,
            "changed": changed}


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
    # 0x1000007e 这类带 1 前缀的「高位标志」刷屏码 → 0x0000007e
    if len(c) == 10 and c.startswith("0x1"):
        return "0x0" + c[3:]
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
