# -*- coding: utf-8 -*-
"""系统快照：把「服务 / 启动项 / 计划任务 的禁用状态 + 当前电源计划」存成一个
时间点，之后可回滚到该时间点。

与撤销中心互补：撤销中心按「批次」撤（一次操作 = 一个批次），快照按「时间点」回
（捕获那一刻的完整禁用集合 + 电源计划，回滚时双向同步）。

第一版**明确不纳入**（如实说明，不假装能做）：
- 优化项：已有「撤销中心 + 配置档案」两套管理，快照不再重复；
  → **2026-12-31 起已改为纳入**（`optimize` 字段记录全部优化规则涉及的注册表当前值，
     回滚时逐项写回；个别受系统保护的值写不进 → 归「跳过」不报失败）；
- 注册表散值：撤销中心 / 各功能自身的备份还原已覆盖。

回滚语义（写进界面提示，别让用户误解）：
- 禁用集合**双向同步**：快照里禁用的 → 重新禁用；快照里没有但当前禁用的 → 恢复。
  服务恢复启动类型用「自动」（`auto`），个别原本是「手动」的服务会被设成自动，
  回滚报告里逐项列出、如实标注。
"""
import json
import os
import time

from services._win import DATA, reg_read, reg_write, reg_delete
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


def _optimize_snapshot():
    """读所有优化规则涉及注册表键的**当前值**（快照时间点，只读）。

    与撤销中心 / journal 同构的 `{key, value, existed, type, data}` 列表，去重。
    让「系统快照」也能回滚优化页改过的注册表项（解决「回滚没效果」）。
    读失败的单键跳过（不谎报、也不阻断快照）。
    """
    try:
        import server as _srv
        rules = _srv.load_rules()
    except Exception:
        return []
    seen = set()
    items = []
    _type_cn = {1: "REG_SZ", 2: "REG_EXPAND_SZ", 3: "REG_BINARY",
                4: "REG_DWORD", 7: "REG_MULTI_SZ"}
    for r in rules:
        for op in r.get("optimize", []):
            if not op.get("op", "").startswith("reg") or not op.get("key"):
                continue
            key = op.get("key")
            val = op.get("value", "")
            k = (key, val)
            if k in seen:
                continue
            seen.add(k)
            try:
                ex, typ, data = reg_read(key, val)
            except Exception:
                continue
            items.append({"key": key, "value": val, "existed": ex,
                          "type": _type_cn.get(typ, "REG_SZ"),
                          "data": data if not isinstance(data, bytes) else None})
    return items


def snapshot_capture(name=""):
    """捕获当前状态。返回 (ok, snap_id 或 None, 出错信息)。"""
    _ensure_dir()
    base_id = snap_id = time.strftime("%Y%m%d_%H%M%S")
    # 同秒内连拍两次（场景套用后马上体检闭环等）会撞名覆盖旧快照 → 撞了就加 _2/_3 后缀
    _n = 2
    while os.path.exists(_path(snap_id)):
        snap_id = "%s_%d" % (base_id, _n)
        _n += 1
    data = {
        "id": snap_id,
        "name": (name or "").strip() or ("快照 %s" % time.strftime("%m-%d %H:%M")),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "disabled": disabled_records(),
        "power": _power_snapshot(),
        "optimize": _optimize_snapshot(),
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
    done = failed = skipped = 0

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

    # 2.5) 优化项注册表值：写回快照时刻的值（存在的写回原值，不存在的删掉）。
    #      解决「快照回滚不包含优化页改动」的问题。
    for it in (snap.get("optimize") or []):
        key = it.get("key")
        val = it.get("value")
        if not key:
            continue
        name = "%s\\%s" % (key, val)
        note = ""
        ok = False
        protected = False
        try:
            if it.get("existed"):
                reg_write(key, val, it.get("type") or "REG_DWORD", it.get("data"))
                ex, _t, got = reg_read(key, val)
                ok = ex and str(got) == str(it.get("data"))
                if not ok:
                    note = "回读不一致"
            else:
                reg_delete(key, val)
                ex, _t, _g = reg_read(key, val)
                ok = not ex
                if not ok:
                    note = "删除后仍存在"
        except PermissionError:
            # 2027-01-01 实机验收发现：Windows 11 个别值（TaskbarDa /
            # SearchboxTaskbarMode 等）受系统保护，管理员账户也写不进（WinError 5）。
            # 这是系统限制、不是回滚失败 → 归「跳过」，不再让整次回滚报失败。
            protected = True
            note = "受系统保护（Windows 不允许修改），已跳过"
        except Exception as e:
            ok = False
            note = str(e).strip()[:60]
        if protected:
            skipped += 1
            results.append({"kind": "optimize", "name": name, "action": "跳过",
                            "ok": False, "skipped": True, "note": note})
            continue
        if ok:
            done += 1
        else:
            failed += 1
        results.append({"kind": "optimize", "name": name, "action": "恢复",
                        "ok": ok, "note": note})

    # 3) 回滚后把禁用记录重写成「快照集合」= 让记录与现实一致
    for kind, _label_ in _KINDS:
        items = [dict((kk, vv) for kk, vv in d.items() if kk != "kind")
                 for d in (snap_dis.get(kind) or [])]
        try:
            _rec_save(kind, items)
        except (OSError, TypeError, ValueError):
            pass

    msg = "回滚完成：成功 %d / 失败 %d" % (done, failed)
    if skipped:
        msg += "（另有 %d 项受系统保护已跳过）" % skipped
    return {"ok": failed == 0, "results": results, "done": done,
            "failed": failed, "skipped": skipped, "msg": msg}


def _load(snap_id):
    try:
        with open(_path(snap_id), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None
