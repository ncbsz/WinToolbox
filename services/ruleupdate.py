# -*- coding: utf-8 -*-
"""规则库在线更新（H1）。

把仓库里的 `rules.json` 拉下来和本地比对版本，用户确认后才替换本地文件；
替换前先把旧规则库备份到 `WinToolbox_Data\\backup\\rules\\`，校验不过绝不落地。

约定：
- 只读远端（GET），应用更新是一次显式写操作（由界面确认后调用）。
- 远端内容必须过 `validate_rules()`：结构不对 / 规则为空 / id 重复 → 拒绝。
"""
import json
import os
import shutil
import time

from services._win import RULES_FILE, BACKUP, DATA, log_write

RULES_BACKUP_DIR = os.path.join(BACKUP, "rules")
RULES_STATE = os.path.join(DATA, "rules_update.json")

# 与 services/update.py 同款多通道：直连 → 代理 → 镜像
_URL_TPLS = [
    ("GitHub raw 直连",
     "https://raw.githubusercontent.com/ncbsz/WinToolbox/{br}/rules.json"),
    ("gh-proxy 镜像",
     "https://gh-proxy.com/https://raw.githubusercontent.com/ncbsz/WinToolbox/{br}/rules.json"),
    ("jsDelivr 镜像",
     "https://cdn.jsdelivr.net/gh/ncbsz/WinToolbox@{br}/rules.json"),
]
_BRANCHES = ("main", "master")


def _ver_tuple(v):
    out = []
    for part in str(v or "").strip().lstrip("vV").split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out) or (0,)


def local_rules_info():
    """本地规则库：版本 / 条数 / 路径。读不到返回 version=''。"""
    try:
        with open(RULES_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return {"version": str(d.get("version") or ""),
                "count": len(d.get("rules") or []),
                "path": RULES_FILE, "ok": True}
    except (OSError, ValueError, TypeError) as e:
        return {"version": "", "count": 0, "path": RULES_FILE,
                "ok": False, "err": str(e)[:80]}


def validate_rules(data):
    """校验一份 rules.json 结构。返回 (ok, msg, stats)。"""
    if not isinstance(data, dict):
        return False, "不是有效的规则库（顶层不是对象）", {}
    rules = data.get("rules")
    if not isinstance(rules, list) or not rules:
        return False, "规则库为空或缺少 rules 列表", {}
    seen = set()
    bad = 0
    for r in rules:
        if not isinstance(r, dict) or not str(r.get("id") or "").strip():
            bad += 1
            continue
        rid = str(r["id"]).strip()
        if rid in seen:
            return False, "规则 id 重复：%s" % rid, {}
        seen.add(rid)
        if not isinstance(r.get("optimize", []), list) or not isinstance(r.get("restore", []), list):
            return False, "规则 %s 的 optimize / restore 不是列表" % rid, {}
    if bad:
        return False, "有 %d 条规则缺少 id" % bad, {}
    ver = str(data.get("version") or "").strip()
    if not ver:
        return False, "规则库缺少 version 字段", {}
    return True, "", {"version": ver, "count": len(rules)}


def _get(url, timeout=6, proxy=None):
    try:
        from services.update import _gh_get
    except Exception:
        return False, "", "更新模块不可用"
    return _gh_get(url, timeout, proxy, accept="application/json")


def check_rules_update(timeout=6, budget=20):
    """查远端规则库是否有更新。返回 {ok, local_version, remote_version, ...}。

    只读：不改任何文件。有更新时把校验通过的 data 放在返回值 `data` 里，
    由调用方确认后再交给 apply_rules_update()。
    """
    loc = local_rules_info()
    deadline = time.time() + max(6, budget)
    tried = []

    def _try(label, url, proxy=None):
        if time.time() > deadline:
            return None
        ok, body, err = _get(url, timeout, proxy)
        if not ok:
            tried.append("%s → %s" % (label, err))
            return None
        try:
            data = json.loads(body)
        except ValueError:
            tried.append("%s → 返回非 JSON（可能被劫持）" % label)
            return None
        good, msg, stats = validate_rules(data)
        if not good:
            tried.append("%s → %s" % (label, msg))
            return None
        cur = str(loc.get("version") or "0")
        return {"ok": True, "local_version": loc.get("version") or "",
                "local_count": loc.get("count") or 0,
                "remote_version": stats["version"],
                "remote_count": stats["count"],
                "has_new": _ver_tuple(stats["version"]) > _ver_tuple(cur),
                "via": label, "err": "", "tried": tried, "data": data}

    for label, tpl in _URL_TPLS:
        for br in _BRANCHES:
            r = _try("%s（%s）" % (label, br), tpl.format(br=br))
            if r:
                _save_check(r)
                return r
    try:
        from services.update import local_proxies
        for purl in local_proxies()[:4]:
            for label, tpl in _URL_TPLS[:1]:
                for br in _BRANCHES:
                    r = _try("%s 经 %s" % (label, purl), tpl.format(br=br), proxy=purl)
                    if r:
                        _save_check(r)
                        return r
    except Exception:
        pass
    err = "；".join(tried[-3:]) if tried else "没有可用通道"
    return {"ok": False, "local_version": loc.get("version") or "",
            "local_count": loc.get("count") or 0,
            "remote_version": "", "remote_count": 0, "has_new": False,
            "via": "", "err": err, "tried": tried}


def _save_check(r):
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(RULES_STATE, "w", encoding="utf-8") as f:
            json.dump({"checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "local_version": r.get("local_version"),
                       "remote_version": r.get("remote_version"),
                       "has_new": bool(r.get("has_new"))},
                      f, ensure_ascii=False)
    except OSError:
        pass                 # 刻意静默：只是记一下上次检查结果


def apply_rules_update(data):
    """把校验通过的新规则库写回本地（先备份旧文件，再原子替换）。"""
    good, msg, stats = validate_rules(data)
    if not good:
        return {"ok": False, "msg": msg}
    old = local_rules_info()
    try:
        os.makedirs(RULES_BACKUP_DIR, exist_ok=True)
        bak = os.path.join(RULES_BACKUP_DIR, "rules-v%s-%s.json" % (
            old.get("version") or "unknown", time.strftime("%Y%m%d_%H%M%S")))
        if os.path.isfile(RULES_FILE):
            shutil.copy2(RULES_FILE, bak)
        else:
            bak = ""
    except OSError as e:
        return {"ok": False, "msg": "备份旧规则库失败，已中止：%s" % e}
    tmp = RULES_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, RULES_FILE)
    except OSError as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return {"ok": False, "msg": "写入新规则库失败：%s" % e}
    new = local_rules_info()
    log_write("operation", "规则库在线更新：v%s（%d 条）→ v%s（%d 条），旧文件备份 %s" % (
        old.get("version") or "?", old.get("count") or 0,
        new.get("version") or "?", new.get("count") or 0, os.path.basename(bak or "-")))
    return {"ok": True, "from": old.get("version") or "",
            "to": new.get("version") or "", "count": new.get("count") or 0,
            "backup": bak,
            "msg": "规则库已更新：v%s → v%s（%d 条规则）" % (
                old.get("version") or "?", new.get("version") or "?", new.get("count") or 0)}
