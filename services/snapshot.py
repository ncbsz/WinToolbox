# -*- coding: utf-8 -*-
"""系统快照：把「服务 / 启动项 / 计划任务 的禁用状态 + 当前电源计划」存成一个
时间点，之后可一键回滚到该时间点。

与撤销中心互补：撤销中心按「批次」撤（一次操作 = 一个批次），快照按「时间点」回
（捕获那一刻的完整禁用集合 + 电源计划，回滚时双向同步）。

第一版**明确不纳入**（如实说明，不假装能做）：
- 优化项：已有「撤销中心 + 配置档案」两套管理，快照不再重复；
- 注册表散值：撤销中心 / 各功能自身的备份还原已覆盖。

回滚语义（写进界面提示，别让用户误解）：
- 禁用集合**双向同步**：快照里禁用的 → 重新禁用；快照里没有但当前禁用的 → 恢复。
  服务恢复启动类型用「自动」（`auto`），个别原本是「手动」的服务会被设成自动，
  回滚报告里逐项列出、如实标注。
"""
import json
import os
import time

from services._win import DATA
from services.sysctl import set_service, set_task, set_startup_enabled, \
    disabled_records, _rec_save
from services.power import cpu_set_plan

SNAP_DIR = os.path.join(DATA, "snapshots")
_KINDS = (("service", "服务"), ("task", "计划任务"), ("startup", "启动项"))


def _ensure_dir():
    try:
        os.makedirs(SNAP_DIR, exist_ok=True)
    except OSError:
        pass


def _path(snap_id):
    return os.path.join(SNAP_DIR, "%s.json" % snap_id)


def _ident(kind, d):
    if kind == "startup":
        return "%s|%s|%s|%s" % (d.get("hive"), d.get("sub"), d.get("name"),
                                1 if d.get("folder") else 0)
    if kind == "service":
        return str(d.get("name") or "")
    return str(d.get("full") or "")


def _label(kind, d):
    if kind == "startup":
        return "%s（%s）" % (d.get("name"), d.get("hive"))
    if kind == "task":
        return str(d.get("full") or "").rsplit("\\", 1)[-1]
    return str(d.get("name") or "")


def _power_snapshot():
    try:
        import server
        return server.power_active_snapshot()
    except Exception:
        return {"guid": "", "name": "", "error": "读不到当前电源计划"}


def snapshot_capture(name=""):
    """捕获当前状态。返回 (ok, snap_id 或 None, 出错信息)。"""
    _ensure_dir()
    snap_id = time.strftime("%Y%m%d_%H%M%S")
    data = {
        "id": snap_id,
        "name": (name or "").strip() or ("快照 %s" % time.strftime("%m-%d %H:%M")),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "disabled": disabled_records(),
        "power": _power_snapshot(),
    }
    try:
        with open(_path(snap_id), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        return True, snap_id, ""
    except OSError as e:
        return False, None, "写入失败：%s" % e


def snapshot_list():
    """全部快照，按时间倒序（最新在前）。"""
    _ensure_dir()
    out = []
    try:
        for fn in os.listdir(SNAP_DIR):
            if not fn.endswith(".json"):
                continue
            p = os.path.join(SNAP_DIR, fn)
            try:
                with open(p, "r", encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and d.get("id"):
                out.append(d)
    except OSError:
        pass
    out.sort(key=lambda x: str(x.get("time") or ""), reverse=True)
    return out


def snapshot_delete(snap_id):
    try:
        os.remove(_path(snap_id))
        return True, ""
    except OSError as e:
        return False, "删除失败：%s" % e


def _apply_disable(kind, d):
    if kind == "service":
        return set_service(d.get("name"), "disable")
    if kind == "task":
        return set_task(d.get("full"), False)
    r = set_startup_enabled(d.get("hive"), d.get("sub"), d.get("name"),
                            bool(d.get("folder")), on=False)
    if isinstance(r, dict):
        return bool(r.get("ok")), r.get("msg") or ""
    return bool(r), ""


def _apply_enable(kind, d):
    if kind == "service":
        return set_service(d.get("name"), "auto")
    if kind == "task":
        return set_task(d.get("full"), True)
    r = set_startup_enabled(d.get("hive"), d.get("sub"), d.get("name"),
                            bool(d.get("folder")), on=True)
    if isinstance(r, dict):
        return bool(r.get("ok")), r.get("msg") or ""
    return bool(r), ""


def snapshot_restore(snap_id):
    """回滚到快照时间点。返回 {'ok', 'results', 'done', 'failed', 'msg'}。"""
    snap = _load(snap_id)
    if snap is None:
        return {"ok": False, "results": [], "done": 0, "failed": 1,
                "msg": "快照不存在或已损坏"}
    results = []
    done = failed = 0

    # 1) 三类禁用集合双向同步
    snap_dis = snap.get("disabled") or {}
    cur_dis = disabled_records()
    for kind, label in _KINDS:
        want = {_ident(kind, d): d for d in (snap_dis.get(kind) or [])}
        have = {_ident(kind, d): d for d in (cur_dis.get(kind) or [])}
        # 快照里禁用、当前没禁用 → 补禁用
        for k, d in want.items():
            if k not in have:
                ok, note = _apply_disable(kind, d)
                if ok:
                    done += 1
                else:
                    failed += 1
                results.append({"kind": kind, "name": _label(kind, d),
                                "action": "禁用", "ok": ok, "note": note})
        # 当前禁用、快照里没有 → 恢复
        for k, d in have.items():
            if k not in want:
                ok, note = _apply_enable(kind, d)
                if ok:
                    done += 1
                else:
                    failed += 1
                results.append({"kind": kind, "name": _label(kind, d),
                                "action": "恢复", "ok": ok, "note": note})

    # 2) 电源计划（有 guid 才动；读不到就跳过并如实说明）
    p = snap.get("power") or {}
    guid = p.get("guid")
    if guid:
        r = cpu_set_plan(guid)
        if r.get("ok"):
            done += 1
        else:
            failed += 1
        results.append({"kind": "power", "name": p.get("name") or "电源计划",
                        "action": "设为当前", "ok": bool(r.get("ok")),
                        "note": r.get("err") or ""})
    elif p.get("error"):
        results.append({"kind": "power", "name": "电源计划", "action": "跳过",
                        "ok": False, "note": p.get("error")})

    # 3) 回滚后把禁用记录重写成「快照集合」= 让记录与现实一致
    for kind, _label_ in _KINDS:
        items = [dict((kk, vv) for kk, vv in d.items() if kk != "kind")
                 for d in (snap_dis.get(kind) or [])]
        try:
            _rec_save(kind, items)
        except (OSError, TypeError, ValueError):
            pass

    return {"ok": failed == 0, "results": results, "done": done,
            "failed": failed,
            "msg": "回滚完成：成功 %d / 失败 %d" % (done, failed)}


def _load(snap_id):
    try:
        with open(_path(snap_id), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None
