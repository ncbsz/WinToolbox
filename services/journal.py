# -*- coding: utf-8 -*-
"""优化操作日志（可逆状态）。"""
import json
import time

from services._win import (
    JOURNAL,
    reg_read,
)



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


def journal_load():
    try:
        with open(JOURNAL, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def journal_save(items):
    with open(JOURNAL, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)


def snapshot_and_apply(rules, ids):
    """Backup the affected registry values, then apply the selected rules.

    1.6：**同时**往撤销中心记一个批次（R05）。两条轨道并存：
      · `journal.json` —— 老的、按值平铺的快照，`optimize.undo()` 还在用，**语义不改**；
      · `history.json` —— 新的批次索引，撤销中心按"一次应用 = 一个批次"展示。
    记账在 try/except 里：写历史失败绝不能把"应用优化"这条主流程搞断。
    """
    chosen = [r for r in rules if r["id"] in ids]
    journal = journal_load()
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "items": []}
    for r in chosen:
        for op in r.get("optimize", []):
            if op.get("op", "").startswith("reg") and op.get("key"):
                ex, typ, data = reg_read(op["key"], op.get("value", ""))
                entry["items"].append({"key": op["key"], "value": op.get("value", ""),
                                       "existed": ex,
                                       "type": {1: "REG_SZ", 2: "REG_EXPAND_SZ", 3: "REG_BINARY",
                                                4: "REG_DWORD", 7: "REG_MULTI_SZ"}.get(typ, "REG_SZ"),
                                       "data": data if not isinstance(data, bytes) else None})
    journal.insert(0, entry)
    journal_save(journal[:50])

    # ---- 撤销中心批次（R05）：与上面那份快照同源，一次应用 = 一个批次 ----
    bid = _history_open(chosen, entry)

    results = []
    for r in chosen:
        ok = True
        msg = ""
        for op in r.get("optimize", []):
            good, m = _srv().apply_op(op, reverse=False)
            ok = ok and good
            if m:
                msg = m.strip().splitlines()[0] if m.strip() else ""
        # 应用后复核：从系统重新读取，确认真的达到了 optimizedValue。
        # 这一步专门用来兜住"保存成功但系统没生效"的情况。
        verified = _srv().rule_state(r) if ok else None
        if ok and verified is False:
            ok = False
            msg = "已写入，但系统读回与目标不一致"
        results.append({"id": r["id"], "name": r["name"], "ok": ok, "msg": msg,
                        "verified": verified})
    _history_close(bid, results, entry)
    return results


def _history_open(chosen, entry):
    """给本次应用开一个撤销中心批次，返回 batch_id（失败返回 ""）。"""
    try:
        from services.history import batch_begin, batch_add
        title = "系统优化 · %d 项" % len(chosen)
        bid = batch_begin("optimize", title, "系统优化",
                          "、".join((r.get("name") or r["id"]) for r in chosen[:4])
                          + ("…" if len(chosen) > 4 else ""))
        if not bid:
            return ""
        # 标签要和 entry["items"] 一一对应（同一套遍历顺序），这样撤销中心里
        # 每条都写着"是哪条规则、改的是哪个值"，而不是一串裸注册表路径。
        labels = []
        for r in chosen:
            for op in r.get("optimize", []):
                if op.get("op", "").startswith("reg") and op.get("key"):
                    labels.append("%s（%s\\%s）" % (r.get("name") or r["id"],
                                                   op["key"], op.get("value", "")))
        from services.history import batch_add as _add
        for it, label in zip(entry.get("items") or [], labels):
            _add(bid, {"label": label,
                       "undo": {"type": "reg_snapshot",
                                "key": it.get("key") or "",
                                "value": it.get("value") or "",
                                "existed": bool(it.get("existed")),
                                "reg_type": it.get("type") or "REG_DWORD",
                                "data": it.get("data")}})
        return bid
    except Exception:
        return ""            # 刻意静默：记账失败不能拦住"应用优化"


def _history_close(bid, results, entry):
    """收尾：把 ok/failed 与 journal 的时间戳写进批次（失败静默）。"""
    if not bid:
        return
    try:
        from services.history import batch_commit
        ok = sum(1 for r in results if r.get("ok"))
        batch_commit(bid, ok=ok, failed=len(results) - ok,
                     journal_time=(entry or {}).get("time") or "")
    except Exception:
        pass                 # 刻意静默：记账失败不能拦住"应用优化"


def restore_rules(rules, ids):
    """The `restore` array describes the desired end state explicitly, so it is
    executed with reverse=False (e.g. {"op":"reg_del"} deletes a value)."""
    chosen = [r for r in rules if r["id"] in ids]
    results = []
    for r in chosen:
        ok = True
        msg = ""
        for op in r.get("restore", []):
            good, m = _srv().apply_op(op, reverse=False)
            ok = ok and good
            if m:
                msg = m.strip().splitlines()[0] if m.strip() else ""
        results.append({"id": r["id"], "name": r["name"], "ok": ok, "msg": msg})
    return results


