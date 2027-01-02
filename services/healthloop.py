# -*- coding: utf-8 -*-
"""体检闭环（H2）：修复前自动快照 → 一键修复 → 复检对比 → 可回滚 → 可导出报告。

一条记录长这样（存在 `WinToolbox_Data\\state\\health_loop.json`，最新在前）：
    {time, snap_id, before:{score,grade,issues}, after:{score,grade,issues},
     fixed:[{name,msg}], failed:[{name,msg}], skipped:[{name,why}]}
"""
import json
import os
import time

from services._win import DATA, log_write

LOOP_FILE = os.path.join(DATA, "health_loop.json")
MAX_RECORDS = 10


def _load():
    try:
        with open(LOOP_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _save(records):
    try:
        os.makedirs(DATA, exist_ok=True)
        tmp = LOOP_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(records[:MAX_RECORDS], f, ensure_ascii=False, indent=1)
        os.replace(tmp, LOOP_FILE)
        return True
    except OSError:
        return False


def health_loop_last():
    """最近一次闭环记录（没做过返回 None）。"""
    recs = _load()
    return recs[0] if recs else None


def health_loop_fix(weights=None, on_progress=None):
    """一键修复并复检：先拍快照，再修（只修可自动修复的项），最后重新体检对比。

    返回闭环记录 dict（含 ok：复检分数是否没变差 / 是否全修成）。
    """
    import server as S
    ok, snap_id, err = S.snapshot_capture("体检修复前自动快照")
    before = S.health_scan(weights=weights, on_progress=on_progress) or {}
    fixed, failed, skipped = [], [], []
    for it in before.get("issues") or []:
        fix = it.get("fix") or {}
        kind = fix.get("kind")
        if not kind:
            # 没有自动修复路径的问题也要进清单（以前会静默漏掉，前后问题数对不上）
            skipped.append({"name": it.get("name") or "", "why": "暂不支持自动修复"})
            continue
        if kind == "goto":
            skipped.append({"name": it.get("name") or "", "why": "需到对应页面处理"})
            continue
        try:
            r = S.health_fix(it) or {}
        except Exception as e:             # noqa: BLE001 单条失败不拦其余
            r = {"ok": False, "msg": str(e)[:120]}
        row = {"name": it.get("name") or "", "msg": str(r.get("msg") or "")[:160]}
        (fixed if r.get("ok") else failed).append(row)
    after = S.health_scan(weights=weights, on_progress=on_progress) or {}

    def _brief(x):
        return {"score": x.get("score"), "grade": x.get("grade") or "",
                "issues": len(x.get("issues") or [])}

    rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"),
           "snap_id": snap_id if ok else "", "snap_err": "" if ok else str(err or ""),
           "before": _brief(before), "after": _brief(after),
           "fixed": fixed, "failed": failed, "skipped": skipped}
    recs = _load()
    recs.insert(0, rec)
    _save(recs)
    log_write("operation", "体检闭环：%s → %s，修复 %d 项 / 失败 %d 项 / 需手工 %d 项（快照 %s）" % (
        rec["before"]["score"], rec["after"]["score"],
        len(fixed), len(failed), len(skipped), rec["snap_id"] or "未创建"))
    return rec


def health_loop_rollback(rec=None):
    """回滚到某次闭环的「修复前快照」。不传 rec 用最近一次。"""
    import server as S
    rec = rec or health_loop_last()
    if not rec:
        return {"ok": False, "msg": "还没有体检闭环记录"}
    sid = rec.get("snap_id") or ""
    if not sid:
        return {"ok": False, "msg": "这次修复前的快照没创建成功，无法回滚"}
    r = S.snapshot_restore(sid) or {}
    return {"ok": bool(r.get("ok")), "msg": r.get("msg") or ""}


def health_loop_report_md(rec=None):
    """把一次闭环记录写成 Markdown（修复前后 + 清单 + 快照）。"""
    rec = rec or health_loop_last()
    if not rec:
        return ""
    b, a = rec.get("before") or {}, rec.get("after") or {}

    def _line(x):
        return "得分 %s（%s），问题 %s 项" % (
            x.get("score", "--"), x.get("grade") or "--", x.get("issues", 0))

    L = ["# 体检修复闭环报告", "",
         "- 时间：%s" % rec.get("time", ""),
         "- 修复前：%s" % _line(b),
         "- 修复后：%s" % _line(a),
         "- 修复前快照：%s" % (rec.get("snap_id") or "（未创建：%s）" % rec.get("snap_err", "")),
         "", "## 已修复（%d）" % len(rec.get("fixed") or [])]
    for x in rec.get("fixed") or []:
        L.append("- %s：%s" % (x.get("name"), x.get("msg") or "已完成"))
    L += ["", "## 修复失败（%d）" % len(rec.get("failed") or [])]
    for x in rec.get("failed") or []:
        L.append("- %s：%s" % (x.get("name"), x.get("msg") or "失败"))
    L += ["", "## 需手工处理（%d）" % len(rec.get("skipped") or [])]
    for x in rec.get("skipped") or []:
        L.append("- %s：%s" % (x.get("name"), x.get("why") or ""))
    L.append("")
    return "\n".join(L)
