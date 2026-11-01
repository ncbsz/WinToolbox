"""PowerShell 单引号插值检测器 —— **自测 + 全库扫描**。

背景：`ForEach-Object { '$($_.Name)|...' }` 里的单引号不插值，界面上「网卡状态」
的详情永远打印表达式本身（1.5 修的就是这个）。审计 ㊺ 组用同一套规则防回归，
这里额外做**负向自测**：喂已知坏样本必须报警、喂合法写法必须不报 —— 否则守卫
本身失效了都看不出来。
"""
import ast
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "server.py")

PAIR = re.compile(r"'([^']*)'")
PS_FUNCS = {"ps", "_mp_run", "_rp_run"}
BAD_MARKERS = ("$(", "$_", "$env:")


def scan(script):
    """返回疑似「假插值」的片段列表。"""
    hits = []
    for m in PAIR.finditer(script):
        inner = m.group(1)
        if any(k in inner for k in BAD_MARKERS):
            tail = script[m.end():m.end() + 30]
            if "-f" in tail:          # '{0}|||{1}' -f $_.Name → 合法格式化
                continue
            hits.append(m.group(0))
    return hits


bad = []
print("① 负向自测（坏样本必须报警）")
HURTS = [
    "Get-NetAdapter | ForEach-Object { '$($_.Name)|$($_.LinkSpeed)' }",
    "ForEach-Object { 'X=$_.Name' }",
    "ForEach-Object { 'P=$env:USERPROFILE' }",
]
for s in HURTS:
    if not scan(s):
        bad.append("漏报：%s" % s)
    print("   %s  %s" % ("OK " if scan(s) else "!!!", s[:60]))

print("② 负向自测（合法写法不许误报）")
OKS = [
    "Get-CimInstance Win32_DiskDrive | ForEach-Object { 'DD|' + $_.Model + '|' + $_.Size }",
    "Get-ScheduledTask | ForEach-Object { '{0}|||{1}' -f $_.TaskPath, $_.TaskName }",
    "Where-Object Status -eq 'Up'",
    "Get-NetAdapter | ForEach-Object { \"$($_.Name)|$($_.LinkSpeed)\" }",
    "$\"abc\"; -join '; '",
]
for s in OKS:
    if scan(s):
        bad.append("误报：%s -> %s" % (s, scan(s)))
    print("   %s  %s" % ("OK " if not scan(s) else "!!!", s[:60]))

print()
print("③ 全库扫描（应为 0）")
src = io.open(SRC, encoding="utf-8").read()
tree = ast.parse(src)
found = []
for n in ast.walk(tree):
    if not isinstance(n, ast.Call):
        continue
    f = n.func
    name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
    if name not in PS_FUNCS or not n.args:
        continue
    for sub in ast.walk(n.args[0]):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            for h in scan(sub.value):
                found.append((sub.lineno, name, h[:50]))
print("   命中 %d 处 %s" % (len(found), found[:3]))
if found:
    bad.append("全库仍有 %d 处假插值" % len(found))

print()
print("结果：%s" % ("全过" if not bad else "失败 -> %s" % bad))
sys.exit(1 if bad else 0)
