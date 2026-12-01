# -*- coding: utf-8 -*-
"""文件批量重命名：规则引擎 + 冲突检测 + 映射表撤销（纯 stdlib）。

规则按顺序叠加：
  序号 seq / 查找替换 replace / 正则替换 regex / 前后缀 affix / 日期 date /
  仅改扩展名 ext（只替换扩展名、主名原样保留）。

P1 增量（本版）：
  · **仅改扩展名**：`ext` 规则只动扩展名，主名（含其中的点）一字不改；
  · **目录重命名**：entries 项可带 `is_dir=True`，此时整名当一个主名处理
    （`v1.2` 不会被拆成 `v1` + `.2`），规则照旧叠加，映射表照样可撤销；
    目录重命名**只在「不递归子目录」时允许**（见 `dir_rename_allowed()`），
    因为递归时把父目录改名会让已枚举的子项路径全部失效。

执行前 `plan_conflicts()` 标红（重名 / 非法字符 / 超长路径 / 目标已存在），
执行后写映射表 `WinToolbox_Data\\state\\rename_map.json`，`undo_rename()` 逆序撤销、
失败逐条列出、不强行改。
"""

import json
import os
import re
import time

from services._win import DATA

RENAME_MAP = os.path.join(DATA, "rename_map.json")

_ILLEGAL_RE = re.compile(r'[<>:"/\\|?*]')

# 目录重命名在「递归子目录」下被禁止的理由（页面置灰时原样显示，不另写一份文案）
DIR_RENAME_RECURSIVE_BLOCK = (
    "已开启「递归子目录」：此时只重命名子项文件，目录本身不改名"
    "（先把父目录改名会让已枚举的子项路径全部失效）")


def _split_name(name):
    """拆「主名 + 扩展名」。`.gitignore` → ('.gitignore', '')。"""
    stem, ext = os.path.splitext(str(name or ""))
    return stem, ext


def _norm_ext(val):
    """规范化扩展名输入：`jpg` / `.jpg` / `.JPG` → `.jpg`；空串 → ''（清空扩展名）。"""
    txt = "" if val is None else str(val).strip()
    if not txt:
        return ""
    if not txt.startswith("."):
        txt = "." + txt
    return txt


def dir_entry(path, mtime=0, ctime=0):
    """单个目录 → entries 项（纯函数：只取 basename，不碰磁盘）。

    目录名整体当作「主名」，`ext` 恒为空 —— 否则 `v1.2` / `备份.2024` 这类
    带点的目录名会被 splitext 拆开，只改名字却把后半截当成扩展名丢掉。
    """
    p = "" if path is None else str(path)
    name = os.path.basename(p.rstrip("\\/")) if p else ""
    return {"path": p, "name": name, "stem": name, "ext": "",
            "is_dir": True, "mtime": mtime or 0, "ctime": ctime or 0}


def dir_rename_allowed(recursive):
    """目录重命名前置判断（纯函数）。返回 (allowed, reason)。

    递归枚举会把子项路径全部展开；此时再给父目录改名，那些已展开的路径
    就对不上了（execute_rename 会整批 os.rename 失败）。因此递归时禁用，
    并在界面上把理由说清楚，而不是「默默不生效」。
    """
    if recursive:
        return False, DIR_RENAME_RECURSIVE_BLOCK
    return True, ""


def apply_rules(entries, rules):
    """规则引擎（纯函数）。

    entries=[{path, name, stem, ext, mtime, ctime, is_dir?}, ...]；
    rules=[{type:'seq'|'replace'|'regex'|'affix'|'date'|'ext', ...}, ...]（顺序叠加）。
    返回 [{old_path, old_name, new_name, new_path, ok, error, is_dir}]。
    """
    out = []
    for idx, e in enumerate(entries or []):
        path = e.get("path") or ""
        name = e.get("name") or (os.path.basename(path) if path else "")
        is_dir = bool(e.get("is_dir"))
        if is_dir:
            # 目录：整名当主名（不做扩展名拆分），P1 目录重命名用这条分支
            stem, ext = name, ""
        else:
            stem, ext = _split_name(name)
        cur = stem
        cur_ext = ext
        error = ""
        for r in rules or []:
            t = (r or {}).get("type")
            try:
                if t == "seq":
                    pos = r.get("position") or "prefix"
                    num = str(int(r.get("start", 1))
                              + idx * int(r.get("step", 1))
                              ).zfill(int(r.get("width", 2)))
                    sep = r.get("sep") or "_"
                    cur = (num + sep + cur) if pos == "prefix" else (cur + sep + num)
                elif t == "replace":
                    cur = cur.replace(str(r.get("find", "")), str(r.get("repl", "")))
                elif t == "regex":
                    cur = re.sub(str(r.get("pattern", "")),
                                 str(r.get("repl", "")), cur)
                elif t == "affix":
                    cur = str(r.get("prefix", "")) + cur + str(r.get("suffix", ""))
                elif t == "ext":
                    # 仅改扩展名：主名 cur 不动，只换扩展名（空值 = 去掉扩展名）
                    if is_dir:
                        error = "目录不适用「仅改扩展名」规则"
                        break
                    val = r.get("ext")
                    if val is None:
                        val = r.get("new_ext")
                    cur_ext = _norm_ext(val)
                elif t == "date":
                    src = r.get("source") or "mtime"
                    ts = e.get(src)
                    if not ts:
                        ts = e.get("mtime") or e.get("ctime") or 0
                    dt = time.strftime(str(r.get("fmt", "%Y%m%d")),
                                       time.localtime(float(ts)))
                    pos = r.get("position") or "prefix"
                    sep = r.get("sep") or "_"
                    cur = (dt + sep + cur) if pos == "prefix" else (cur + sep + dt)
                else:
                    error = "未知规则：%s" % t
                    break
            except (re.error, ValueError, TypeError) as ex:
                error = "规则 %s 错误：%s" % (t, ex)
                break
        new_name = cur + cur_ext
        new_path = os.path.join(os.path.dirname(path), new_name) if path else new_name
        out.append({"old_path": path, "old_name": name, "new_name": new_name,
                    "new_path": new_path, "ok": not error, "error": error,
                    "is_dir": is_dir})
    return out


def plan_conflicts(planned):
    """标记冲突（纯函数）：重名 / 非法字符 / 超长路径 / 目标已存在。

    为 planned 每项加 `conflict: bool` 与 `reason: str`。
    目录项（`is_dir=True`）不检查扩展名相关内容，其余判据与文件一致；
    目录改名后与已有文件/目录同名同样算「目标已存在」。
    """
    seen = {}
    for it in planned or []:
        name = str(it.get("new_name") or "")
        path = str(it.get("new_path") or "")
        is_dir = bool(it.get("is_dir"))
        conflict, reason = False, ""
        if not name or name in (".", ".."):
            conflict, reason = True, ("空目录名" if is_dir else "空文件名")
        elif _ILLEGAL_RE.search(name):
            conflict, reason = True, "含非法字符 <>:\"/\\|?*"
        elif len(path) > 259:
            conflict, reason = True, "路径过长"
        key = os.path.normcase(path) if path else ""
        if not conflict and path:
            if key in seen:
                conflict, reason = True, "重名：与 %s 冲突" % os.path.basename(seen[key])
            else:
                seen[key] = path
        # 目标已存在且不是源本身 → 阻止覆盖
        if not conflict and path and os.path.exists(path):
            old_key = os.path.normcase(it.get("old_path") or "") if it.get("old_path") else None
            if old_key != key:
                conflict, reason = True, ("目标已存在（同名文件/目录）" if is_dir
                                          else "目标已存在")
        it["conflict"] = conflict
        it["reason"] = reason
    return planned



def write_map(entries, stamp=None):
    """映射表 JSON → `DATA\\rename_map.json`。entries=[{old,new}]。"""
    try:
        os.makedirs(DATA, exist_ok=True)
        data = {"stamp": stamp or time.strftime("%Y-%m-%d %H:%M:%S"),
                "entries": [{"old": e.get("old"), "new": e.get("new")}
                            for e in entries or []]}
        with open(RENAME_MAP, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


def load_map():
    """读最近一次映射表，返回 {stamp, entries} 或 None。"""
    if not os.path.isfile(RENAME_MAP):
        return None
    try:
        with open(RENAME_MAP, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("entries"), list):
            return {"stamp": d.get("stamp"), "entries": d["entries"]}
    except (OSError, ValueError):
        pass
    return None


def execute_rename(planned):
    """只执行 ok 且无 conflict 的项（os.rename），成功后写映射表。

    文件与目录走同一条 `os.rename` 路径（目录改名在映射表里同样可撤销）。
    返回 {ok, done:int, failed:[{old,new,reason}]}。
    """
    done, failed = [], []
    for it in planned or []:
        if not it.get("ok") or it.get("conflict"):
            failed.append({"old": it.get("old_path"), "new": it.get("new_path"),
                           "reason": it.get("error") or it.get("reason") or "未执行"})
            continue
        if not os.path.exists(it.get("old_path") or ""):
            # 预览到执行之间被外部挪走了 —— 如实报，不静默跳过
            failed.append({"old": it.get("old_path"), "new": it.get("new_path"),
                           "reason": "源已不存在（已被外部移动/删除）"})
            continue
        try:
            os.rename(it["old_path"], it["new_path"])
            done.append({"old": it["old_path"], "new": it["new_path"]})
        except OSError as e:
            failed.append({"old": it.get("old_path"), "new": it.get("new_path"),
                           "reason": str(e)})
    if done:
        write_map(done)
    return {"ok": not failed, "done": len(done), "failed": failed}


def undo_rename(entries):
    """按映射逆序改回（文件与目录同一套）。失败逐条列出、不强行改。

    返回 {ok, undone:int, failed:[{old,new,reason}]}。
    """
    undone, failed = [], []
    for e in reversed(list(entries or [])):
        old, new = e.get("old"), e.get("new")
        try:
            if os.path.exists(new):
                os.rename(new, old)
                undone.append(e)
            else:
                failed.append({"old": old, "new": new, "reason": "目标已被移动/删除"})
        except OSError as ex:
            failed.append({"old": old, "new": new, "reason": str(ex)})
    return {"ok": not failed, "undone": len(undone), "failed": failed}
