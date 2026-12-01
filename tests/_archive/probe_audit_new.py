"""快速演练 audit_features.py 里 ㊹/㊺ 两组的断言逻辑（不跑完整审计，先抓名字/语法错）。

做法：从审计源码里**原样截取**这两段，注入最小前置后 exec —— 演练的就是真代码，
不会出现「演练通过、审计报错」的两套逻辑。
"""
import ast
import io
import os
import re
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
_root = os.path.dirname(HERE)
sys.path.insert(0, _root)

import server as S          # noqa: E402
import app as A             # noqa: E402

_au = io.open(os.path.join(HERE, "audit_features.py"), encoding="utf-8").read()
_i = _au.index("# ---- ㊹ 运行时数据统一收进")
_j = _au.index('print("=" * 62)', _i)
_seg = _au[_i:_j]

FAIL = []


def chk(cond, label):
    if not cond:
        FAIL.append(label)
        print("   FAIL  %s" % label)


ns = {
    "os": os, "io": io, "ast": ast, "re": re, "sys": sys,
    "_root": _root, "S": S, "A": A, "FAIL": FAIL, "chk": chk,
    "_sv_src": io.open(S.__file__, encoding="utf-8").read(),
    "_app_src": io.open(A.__file__, encoding="utf-8").read(),
}
exec(compile(_seg, "audit(tail)", "exec"), ns)

print()
print("演练结果（㊹㊺㊻㊼）：%s" % ("全过" if not FAIL else "失败 %d 项" % len(FAIL)))
sys.exit(1 if FAIL else 0)
