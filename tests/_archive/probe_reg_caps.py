"""诊断：找出注册表扫描里所有「cap 小于真实数量」的位置（会触顶漏读）。

用法（在工作区根目录）：
    python tests/probe_reg_caps.py

原理：临时包装 server._subkeys / server._reg_values，记录每次调用的
      (键, cap, 真实数量)，再跑一次全量扫描，最后汇总所有 n > cap 的位置。
      这样能自动覆盖全部调用点，不用手工维护键清单。

只读：只调 winreg 的 QueryInfoKey（读元数据），不改任何东西。
⚠️ 本脚本不会被 regress_all 自动收集（probe_* 一律手动跑）——
   它只是诊断工具，不是常驻护栏；要长期生效的检查应写进 audit_features.py。
"""
import os
import sys
import winreg

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as S                                    # noqa: E402

log = []
_orig_sub, _orig_val = S._subkeys, S._reg_values


def _count(hive, sub, idx):
    """打开键读子键数(0)/值数(1)；打不开返回 -1（区别于"真的有 0 个"）。"""
    root = S._HIVE_KEYS.get(hive)
    if root is None or not sub:
        return -1
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
            return winreg.QueryInfoKey(k)[idx]
    except OSError:
        return -1                                   # 无权限 / 键不存在


def wrap_sub(hive, sub, cap=5000):
    log.append(("子键", hive, sub, cap, _count(hive, sub, 0), None))
    return _orig_sub(hive, sub, cap)


def wrap_val(hive, sub, cap=2000, only_default=False):
    # only_default=True 不枚举、不受 cap 限制 → 记成无害（horizon 标记）
    log.append(("值", hive, sub, cap, _count(hive, sub, 1),
                "only_default" if only_default else None))
    return _orig_val(hive, sub, cap, only_default)


S._subkeys, S._reg_values = wrap_sub, wrap_val
try:
    st = {}
    rows = S.registry_issues_scan(kinds=None, per_cat=0, cap=0, stats=st)
finally:
    S._subkeys, S._reg_values = _orig_sub, _orig_val   # ⚠️ 必须恢复

# --- 汇总 ---
print("=" * 74)
print("调用 %d 次，扫出 %d 项；enum_trunc=%d"
      % (len(log), st.get("total"), len(st.get("enum_trunc") or [])))
print("=" * 74)

hit = {}
harmless = {}
for kind, hive, sub, cap, n, why in log:
    if n < 0 or n <= cap:
        continue
    k = (kind, hive, sub, cap)
    tgt = harmless if why == "only_default" else hit
    tgt[k] = max(tgt.get(k, 0), n)

if hit:
    print("\n【真触顶，会漏读】按漏读量排序")
    for (kind, hive, sub, cap), n in sorted(hit.items(), key=lambda x: -(x[1] - x[0][3])):
        print("  %s %s\\%s" % (kind, hive, sub))
        print("      cap=%d  实际=%d  漏读=%d" % (cap, n, n - cap))
else:
    print("\n【真触顶】无 —— 现有 cap 都够用")

if harmless:
    print("\n【无害】以下位置 cap 虽小，但只读默认值（不受 cap 影响）：%d 处"
          % len(harmless))

# HKCR 根（_hkcr_root_names 自己枚举，不走 _subkeys）
_n = _count("HKCR", "", 0)
print("\nHKCR 根子键数 = %d（_hkcr_root_names 默认 cap=8000）%s"
      % (_n, "  ⚠️ 触顶" if _n > 8000 else "  OK"))
