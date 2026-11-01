# -*- coding: utf-8 -*-
"""逐项测量「垃圾清理」每个扫描项的耗时（**只读**，不删任何文件）。

只为定位「整轮 50 秒」是哪个项拖的。
注意：这是**串行**测，UI 里是 4 路并行，所以整轮耗时 ≈ 各项里最慢的那几个叠加，
不是简单求和。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import server as S                                                # noqa: E402


def _sz(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return ("%d B" % n) if u == "B" else ("%.1f %s" % (n, u))
        n /= 1024.0

rows = []
try:
    targets = S.junk_targets(1.0)
except Exception as e:
    print("junk_targets 失败:", e)
    sys.exit(1)

print("共 %d 项，串行逐项计时：" % len(targets))
print("%-34s %9s %12s" % ("项", "耗时", "大小"))
for t in targets:
    tid = t.get("id") or t.get("tid") or "?"
    t0 = time.time()
    try:
        r = S.junk_item_size(tid, 1.0) or {}
        sz = int(r.get("size") or 0)
        extra = ""
    except Exception as e:
        sz, extra = 0, "  ← 异常 %s" % type(e).__name__
    dt = time.time() - t0
    rows.append((dt, tid, sz))
    print("%-34s %8.2fs %12s%s" % (tid, dt, _sz(sz), extra))

rows.sort(reverse=True)
print()
print("总耗时（串行）: %.1fs" % sum(r[0] for r in rows))
print("最慢 5 项:")
for dt, tid, sz in rows[:5]:
    print("  %-34s %7.2fs  %s" % (tid, dt, _sz(sz)))
