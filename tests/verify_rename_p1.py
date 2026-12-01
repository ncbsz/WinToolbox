"""D3 / P1 批量重命名增量验证：目录重命名 + 仅改扩展名（纯函数 + 真改临时目录）。

前半段全部是**纯函数**断言（不碰磁盘）：规则引擎、冲突检测、目录改名前置判断。
后半段在 `%TEMP%` 下建临时目录真跑 `execute_rename` / `undo_rename`，
验完即删 —— 绝不碰用户目录。

用法：
    "<venv>/python.exe" -u tests/verify_rename_p1.py
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
sys.path.insert(0, PROJ)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import services.rename as R

# 映射表重定向到临时文件：不能把用户真正的 WinToolbox_Data\state\rename_map.json 覆盖掉
_MAP_TMP = os.path.join(tempfile.gettempdir(), "wtb_rename_map_test.json")
R.RENAME_MAP = _MAP_TMP

FAILED = []


def chk(ok, msg):
    print(("  ✅ " if ok else "  ❌ ") + msg)
    if not ok:
        FAILED.append(msg)


def _file_entry(name, mtime=0.0):
    stem, ext = os.path.splitext(name)
    return {"path": os.path.join("C:\\tmp", name), "name": name,
            "stem": stem, "ext": ext, "is_dir": False, "mtime": mtime, "ctime": mtime}


print("=" * 62)
print("① 仅改扩展名（ext 规则）")
print("=" * 62)
_p = R.apply_rules([_file_entry("报告.v2.final.docx")], [{"type": "ext", "ext": "pdf"}])
chk(_p[0]["new_name"] == "报告.v2.final.pdf",
    "主名里的点不丢：报告.v2.final.docx → %s" % _p[0]["new_name"])
_p = R.apply_rules([_file_entry("a.txt")], [{"type": "ext", "ext": ".JPG"}])
chk(_p[0]["new_name"] == "a.JPG", "带点的扩展名原样规范化：%s" % _p[0]["new_name"])
_p = R.apply_rules([_file_entry("a.txt")], [{"type": "ext", "ext": ""}])
chk(_p[0]["new_name"] == "a", "留空 = 去掉扩展名：%s" % _p[0]["new_name"])
_p = R.apply_rules([_file_entry("无扩展名")], [{"type": "ext", "ext": "log"}])
chk(_p[0]["new_name"] == "无扩展名.log", "无扩展名文件补上：%s" % _p[0]["new_name"])
_p = R.apply_rules([_file_entry("a.txt")], [{"type": "ext", "new_ext": "md"}])
chk(_p[0]["new_name"] == "a.md", "new_ext 键名同样有效：%s" % _p[0]["new_name"])
# 叠加：先序号再改扩展名 —— 主名带序号、扩展名换掉
_p = R.apply_rules([_file_entry("a.txt")],
                   [{"type": "seq", "start": 1, "width": 2},
                    {"type": "ext", "ext": "jpg"}])
chk(_p[0]["new_name"] == "01_a.jpg", "规则叠加（序号 + 仅改扩展名）：%s" % _p[0]["new_name"])

print()
print("=" * 62)
print("② 目录重命名（is_dir）")
print("=" * 62)
_e = R.dir_entry("C:\\tmp\\v1.2")
chk(_e["is_dir"] and _e["name"] == "v1.2" and _e["ext"] == "",
    "dir_entry 整名当主名、扩展名为空")
_p = R.apply_rules([_e], [{"type": "affix", "prefix": "备份_"}])
chk(_p[0]["new_name"] == "备份_v1.2",
    "目录名里的点不被当扩展名切掉：%s" % _p[0]["new_name"])
_p = R.apply_rules([_e], [{"type": "replace", "find": "v1", "repl": "v2"}])
chk(_p[0]["new_name"] == "v2.2", "目录名照样能查找替换：%s" % _p[0]["new_name"])
_p = R.apply_rules([_e], [{"type": "ext", "ext": "txt"}])
chk(not _p[0]["ok"] and "目录" in _p[0]["error"],
    "目录套「仅改扩展名」规则 → 明确报错（%s）" % _p[0]["error"])
_ok, _why = R.dir_rename_allowed(False)
chk(_ok and _why == "", "未递归 → 允许目录改名")
_ok, _why = R.dir_rename_allowed(True)
chk(not _ok and "递归" in _why, "递归 → 禁止并给理由：%s" % _why)

print()
print("=" * 62)
print("③ 冲突检测覆盖目录")
print("=" * 62)
_plan = R.plan_conflicts(R.apply_rules(
    [R.dir_entry("C:\\tmp\\旧名")], [{"type": "affix", "prefix": "<bad>"}]))
chk(_plan[0]["conflict"], "目录新名含非法字符 → 冲突：%s" % _plan[0]["reason"])
_plan = R.plan_conflicts([{"old_path": "C:\\tmp\\a", "old_name": "a",
                           "new_name": "", "new_path": "", "ok": True,
                           "error": "", "is_dir": True}])
chk(_plan[0]["conflict"] and "空目录名" in _plan[0]["reason"],
    "空目录名 → 冲突：%s" % _plan[0]["reason"])

print()
print("=" * 62)
print("④ 真改临时目录：目录改名 → 撤销")
print("=" * 62)
_base = tempfile.mkdtemp(prefix="wtb_rename_")
try:
    _old = os.path.join(_base, "v1.2")
    os.makedirs(os.path.join(_old, "sub"))
    with open(os.path.join(_old, "sub", "keep.txt"), "w", encoding="utf-8") as _f:
        _f.write("x")
    _entries = [R.dir_entry(_old)]
    _planned = R.plan_conflicts(R.apply_rules(
        _entries, [{"type": "affix", "prefix": "备份_"}]))
    chk(not _planned[0]["conflict"], "临时目录改名无冲突")
    _r = R.execute_rename(_planned)
    _new = os.path.join(_base, "备份_v1.2")
    chk(_r["done"] == 1 and os.path.isdir(_new) and not os.path.isdir(_old),
        "目录真的改名成 %s" % os.path.basename(_new))
    chk(os.path.isfile(os.path.join(_new, "sub", "keep.txt")),
        "目录里的子项跟着父目录走（内容没丢）")
    _m = R.load_map()
    chk(bool(_m) and any(e.get("new") == _new for e in (_m or {}).get("entries", [])),
        "映射表记下了这次目录改名（可撤销）")
    _u = R.undo_rename((_m or {}).get("entries") or [])
    chk(_u["ok"] and os.path.isdir(_old) and not os.path.isdir(_new),
        "撤销把目录改回原名")
    # 目标已存在 → 冲突，且 execute 不硬改
    os.makedirs(os.path.join(_base, "占位"))
    _bad = R.plan_conflicts(R.apply_rules(
        [R.dir_entry(os.path.join(_base, "占位2"))], [{"type": "affix", "prefix": ""}]))
    os.makedirs(os.path.join(_base, "占位2"), exist_ok=True)
    _bad = R.plan_conflicts(R.apply_rules(
        [R.dir_entry(os.path.join(_base, "占位2"))],
        [{"type": "replace", "find": "占位2", "repl": "占位"}]))
    chk(_bad[0]["conflict"] and "已存在" in _bad[0]["reason"],
        "目录改名目标已存在 → 冲突：%s" % _bad[0]["reason"])
    _r2 = R.execute_rename(_bad)
    chk(_r2["done"] == 0 and os.path.isdir(os.path.join(_base, "占位2")),
        "冲突项不执行（源目录原地不动）")
finally:
    shutil.rmtree(_base, ignore_errors=True)

print()
print("=" * 62)
try:
    os.remove(_MAP_TMP)
except OSError:
    pass
if FAILED:
    print("❌ 失败 %d 条：" % len(FAILED))
    for _m in FAILED:
        print("   · " + _m)
    sys.exit(1)
print("✅ 全部通过（目录重命名 + 仅改扩展名）")
