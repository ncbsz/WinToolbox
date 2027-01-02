# -*- coding: utf-8 -*-
"""场景模式（H3）：一键套用「一组优化规则 + 电源计划」，可一键退出还原。

- 每个场景 = 若干已存在的规则 id（来自 rules.json）+ 可选电源计划类型。
- 套用前自动拍一张系统快照（`snapshot_capture`），退出时用 `snapshot_restore`
  把优化项 / 电源计划 / 服务禁用状态一起拉回套用前的样子。
- 同一时间只允许一个场景生效；场景状态存 `WinToolbox_Data\\state\\scene_active.json`。
"""
import json
import os
import time

from services._win import DATA, log_write

SCENE_STATE = os.path.join(DATA, "scene_active.json")

# power：None / "high" / "saver" / "balanced"（按计划名关键词匹配本机电源计划）
SCENES = [
    {"id": "game", "name": "游戏模式", "icon": "游戏",
     "desc": "游戏规则 + 性能优先（关录制/弹窗，前台优先，SysMain 停用）",
     "rules": ["gamemode", "gamebar_pop", "gamedvr", "perf_foreground",
               "perf_menudelay", "perf_sysmain"],
     "power": "high"},
    {"id": "office", "name": "办公清爽", "icon": "办公",
     "desc": "资源管理器顺手化（扩展名 / 此电脑 / 不记最近 / 经典右键）",
     "rules": ["exp_ext", "exp_thispc", "exp_recent", "exp_autoplay",
               "exp_quickaccess", "exp_classic_menu", "sys_showerrors"],
     "power": "balanced"},
    {"id": "privacy", "name": "隐私防护", "icon": "隐私",
     "desc": "关广告 ID / 活动历史 / 建议推广 / 诊断数据 / 反馈请求",
     "rules": ["priv_adid", "priv_activity", "priv_suggestions", "priv_lockscreen",
               "priv_tracking", "priv_tel", "priv_timeline", "priv_feedback",
               "priv_ink", "priv_bing", "priv_cortana"],
     "power": None},
    {"id": "saver", "name": "省电降温", "icon": "省电",
     "desc": "节能电源计划 + 关遥测 / 错误报告 / Edge 后台 / 传递优化上传",
     "rules": ["priv_telemetry", "sys_errrep", "edge_bg", "upd_dod", "per_searchhl"],
     "power": "saver"},
]

_POWER_KW = {
    # 兼容 OEM 机型的英文计划名（本机就是 Performance / Silent / Turbo 这种）
    "high": ("高性能", "high performance", "performance", "ultimate", "卓越性能"),
    "saver": ("节能", "power saver", "省电", "saver"),
    "balanced": ("平衡", "balanced"),
}


def _srv():
    import server
    return server


def scene_list():
    """场景定义 + 每个场景能命中多少条本机规则（只读）。"""
    try:
        rules = {r.get("id") for r in _srv().load_rules()}
    except Exception:
        rules = set()
    out = []
    for sc in SCENES:
        ids = [i for i in sc["rules"] if i in rules]
        out.append({"id": sc["id"], "name": sc["name"], "icon": sc["icon"],
                    "desc": sc["desc"], "power": sc["power"],
                    "rule_count": len(ids),
                    "missing": [i for i in sc["rules"] if i not in rules]})
    return out


def scene_active():
    """当前生效的场景（没有返回 None）。"""
    try:
        with open(SCENE_STATE, "r", encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) and st.get("id") else None
    except (OSError, ValueError):
        return None


def _pick_plan(kind):
    """按关键词在本机电源计划里找一个，返回 {guid,name} 或 None。"""
    if not kind:
        return None
    kws = _POWER_KW.get(kind) or ()
    try:
        plans = _srv().cpu_plans() or []
    except Exception:
        plans = []
    for p in plans:
        nm = (p.get("name") or "").lower()
        if any(k.lower() in nm for k in kws):
            return p
    return None


def scene_apply(scene_id):
    """套用场景：先快照，再写规则，再切电源计划。返回 {ok, msg, ...}。"""
    sc = next((s for s in SCENES if s["id"] == scene_id), None)
    if not sc:
        return {"ok": False, "msg": "没有这个场景"}
    cur = scene_active()
    if cur:
        return {"ok": False, "msg": "已有场景生效中（%s），请先退出" % (cur.get("name") or cur.get("id"))}
    S = _srv()
    ok, snap_id, err = S.snapshot_capture("场景套用前：%s" % sc["name"])
    if not ok:
        return {"ok": False, "msg": "创建快照失败，已中止：%s" % (err or "")}
    rules = S.load_rules()
    have = {r.get("id") for r in rules}
    ids = [i for i in sc["rules"] if i in have]
    try:
        _old_ids = {b.get("id") for b in (S.history_list() or [])}
    except Exception:
        _old_ids = set()
    results = S.snapshot_and_apply(rules, ids) if ids else []
    try:
        _new_ids = [b.get("id") for b in (S.history_list() or [])
                    if b.get("id") not in _old_ids]
        _bid = _new_ids[0] if _new_ids else ""
    except Exception:
        _bid = ""
    ok_rules = [r for r in results if r.get("ok")]
    bad_rules = [r for r in results if not r.get("ok")]
    pnote = ""
    plan = _pick_plan(sc.get("power"))
    if plan:
        try:
            pr = S.cpu_set_plan(plan.get("guid")) or {}
        except Exception as e:              # noqa: BLE001
            pr = {"ok": False, "err": str(e)[:80]}
        pnote = "电源计划 → %s（%s）" % (plan.get("name") or "?", "成功" if pr.get("ok") else "失败")
    elif sc.get("power"):
        pnote = "本机没找到对应的电源计划，未切换"
    st = {"id": sc["id"], "name": sc["name"], "since": time.strftime("%Y-%m-%d %H:%M:%S"),
          "snap_id": snap_id, "batch_id": _bid, "rules_ok": len(ok_rules),
          "rules_failed": [r.get("name") or r.get("id") for r in bad_rules],
          "power": pnote, "ok_rules": len(ok_rules)}
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(SCENE_STATE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except OSError:
        pass                 # 状态存不下也不影响已写入的设置
    log_write("operation", "场景模式「%s」：规则成功 %d / 失败 %d；%s（快照 %s）" % (
        sc["name"], len(ok_rules), len(bad_rules), pnote or "未切电源计划", snap_id))
    msg = "已套用「%s」：%d 条规则生效" % (sc["name"], len(ok_rules))
    if bad_rules:
        msg += "，%d 条失败" % len(bad_rules)
    if pnote:
        msg += "；" + pnote
    return {"ok": not bad_rules, "msg": msg, "snap_id": snap_id,
            "rules_ok": len(ok_rules), "rules_failed": len(bad_rules), "power": pnote}


def scene_exit():
    """退出当前场景：回滚到套用前快照。"""
    st = scene_active()
    if not st:
        return {"ok": False, "msg": "当前没有生效中的场景"}
    sid = st.get("snap_id") or ""
    if not sid:
        return {"ok": False, "msg": "场景套用前的快照缺失，无法自动回滚"}
    S = _srv()
    r = S.snapshot_restore(sid) or {}
    ok = bool(r.get("ok"))
    if ok:
        # 套用时写进撤销中心的批次已被快照回滚抵消 → 标成「已还原」，别在撤销中心留一条可点的旧账
        try:
            _bid = st.get("batch_id") or ""
            if _bid:
                from services.history import _mark_undone
                _mark_undone(_bid)
        except Exception:
            pass             # 刻意静默：标记失败不影响退出场景
        try:
            os.remove(SCENE_STATE)
        except OSError:
            pass
    log_write("operation", "退出场景「%s」：%s" % (st.get("name") or st.get("id"), r.get("msg") or ""))
    return {"ok": ok, "msg": "已退出「%s」：%s" % (st.get("name") or "", r.get("msg") or "")}
