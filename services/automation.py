# -*- coding: utf-8 -*-
"""定时自动化（H4）：让 WinToolbox 常驻时按设定时间自动干活。

任务存 `WinToolbox_Data\\state\\automation.json`，形如：
    [{"kind": "junk_clean", "name": "清理垃圾", "enabled": false,
      "mode": "daily", "time": "03:00", "interval_min": 1440,
      "last_run": "", "last_ok": null, "last_msg": "", "armed_at": 0}]

调度语义（诚实说明边界）：
- **只在 WinToolbox 运行时生效**；关着软件不会「到点拉起」。
- 每日任务到点后 3 小时内（宽限期）只要软件在跑就补跑；错过超过 3 小时 → 记「已错过」不补。
- 间隔任务：距上次运行满 N 分钟即跑（每 60 秒检查一次，由主程序定时器驱动）。
"""
import json
import os
import time

from services._win import DATA, log_write

AUTO_FILE = os.path.join(DATA, "automation.json")
GRACE_SEC = 3 * 3600          # 每日任务补跑宽限期
MIN_INTERVAL = 15             # 间隔任务最小 15 分钟（防手滑填 1 分钟反复清理）
MAX_INTERVAL = 7 * 24 * 60    # 最大 7 天

DEFAULT_TASKS = [
    {"kind": "junk_clean", "name": "清理垃圾（推荐项）", "enabled": False,
     "mode": "daily", "time": "03:00", "interval_min": 1440},
    {"kind": "snapshot", "name": "创建系统快照", "enabled": False,
     "mode": "daily", "time": "03:30", "interval_min": 1440},
    {"kind": "health_check", "name": "体检打分", "enabled": False,
     "mode": "daily", "time": "09:00", "interval_min": 1440},
    {"kind": "restore_point", "name": "创建系统还原点", "enabled": False,
     "mode": "daily", "time": "04:00", "interval_min": 1440},
]

KIND_LABELS = {
    "junk_clean": "清理垃圾（推荐项）",
    "snapshot": "创建系统快照",
    "health_check": "体检打分",
    "restore_point": "创建系统还原点",
    "rules_update": "检查并应用规则库更新",
}


def _srv():
    import server
    return server


def _fmt_bytes(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return "%.1f %s" % (n, u) if u != "B" else "%d B" % n
        n /= 1024.0
    return "0 B"


def _defaults():
    out = []
    for t in DEFAULT_TASKS:
        d = dict(t)
        d.update({"last_run": "", "last_ok": None, "last_msg": "", "armed_at": 0})
        out.append(d)
    return out


def automation_tasks():
    """读任务列表；文件缺失/损坏用默认（未启用）任务。缺的 kind 自动补回。"""
    raw = None
    try:
        with open(AUTO_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = None
    tasks = raw if isinstance(raw, list) else []
    by_kind = {}
    for t in tasks:
        if isinstance(t, dict) and t.get("kind") in KIND_LABELS:
            by_kind[t["kind"]] = t
    out = []
    for k, name in KIND_LABELS.items():
        base = by_kind.get(k)
        if base is None:
            base = next((dict(x) for x in DEFAULT_TASKS if x["kind"] == k),
                        {"kind": k, "name": name, "enabled": False,
                         "mode": "daily", "time": "03:00", "interval_min": 1440})
            base.update({"last_run": "", "last_ok": None, "last_msg": "", "armed_at": 0})
        base["name"] = name
        base.setdefault("mode", "daily")
        base.setdefault("time", "03:00")
        base.setdefault("interval_min", 1440)
        base.setdefault("armed_at", 0)
        out.append(base)
    return out


def automation_save(tasks):
    try:
        os.makedirs(DATA, exist_ok=True)
        now = time.time()
        for t in (tasks or []):
            if t.get("enabled") and t.get("mode") == "interval" and not t.get("armed_at"):
                t["armed_at"] = now        # 启用时刻开始计间隔
        tmp = AUTO_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(list(tasks or []), f, ensure_ascii=False, indent=1)
        os.replace(tmp, AUTO_FILE)
        return True
    except OSError:
        return False


def _parse_hm(s):
    try:
        h, m = str(s or "").strip().split(":")
        h, m = int(h), int(m)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except (ValueError, AttributeError):
        pass
    return None


def next_run_text(task, now=None):
    """给人看的「下次运行」文案（只读）。"""
    now = now if now is not None else time.time()
    if not task.get("enabled"):
        return "未启用"
    if task.get("mode") == "interval":
        n = max(MIN_INTERVAL, int(task.get("interval_min") or 1440))
        base = float(task.get("armed_at") or 0)
        lr = task.get("last_run") or ""
        if lr:
            try:
                base = time.mktime(time.strptime(lr, "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                pass
        if base <= 0:
            return "待首次运行"
        t = max(now, base + n * 60)
        return time.strftime("%m-%d %H:%M", time.localtime(t))
    hm = _parse_hm(task.get("time"))
    if not hm:
        return "时间无效"
    lt = time.localtime(now)
    target = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hm[0], hm[1], 0, 0, 0, -1))
    if now >= target:
        target += 86400
    return time.strftime("%m-%d %H:%M", time.localtime(target))


def _due(task, now):
    """该不该跑。返回 (bool, skip_note)。"""
    if not task.get("enabled"):
        return False, ""
    if task.get("mode") == "interval":
        n = max(MIN_INTERVAL, int(task.get("interval_min") or 1440)) * 60
        base = float(task.get("armed_at") or 0)
        lr = task.get("last_run") or ""
        if lr:
            try:
                base = time.mktime(time.strptime(lr, "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                base = 0.0
        if base <= 0:
            return False, ""            # 等 armed_at 被写入（保存时）
        return (now - base >= n), ""
    hm = _parse_hm(task.get("time"))
    if not hm:
        return False, ""
    lt = time.localtime(now)
    target = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hm[0], hm[1], 0, 0, 0, -1))
    today = time.strftime("%Y-%m-%d", lt)
    if (task.get("last_run") or "").startswith(today):
        return False, ""
    if now < target:
        return False, ""
    if now - target > GRACE_SEC:
        return False, "missed"
    return True, ""


def _run_kind(kind):
    """真正执行一种任务，返回 (ok, msg)。所有异常都兜住如实回报。"""
    S = _srv()
    try:
        if kind == "junk_clean":
            ids = [t.get("id") for t in (S.junk_targets() or [])
                   if t.get("level") == "recommend"]
            if not ids:
                return True, "没有可清理项"
            res = S.clean_junk(ids, recycle=True) or []
            freed = sum(int(r.get("freed") or 0) for r in res)
            return True, "清理 %d 项，释放 %s" % (len(res), _fmt_bytes(freed))
        if kind == "health_check":
            r = S.health_scan() or {}
            return True, "得分 %s（%s），问题 %d 项" % (
                r.get("score"), r.get("grade") or "--", len(r.get("issues") or []))
        if kind == "snapshot":
            ok, sid, err = S.snapshot_capture("定时快照")
            return (True, "已创建快照 %s" % sid) if ok else (False, "快照失败：%s" % err)
        if kind == "restore_point":
            r = S.create_restore_point("WinToolbox 定时还原点") or {}
            return bool(r.get("ok")), (r.get("msg") or "还原点序号 %s" % r.get("seq"))
        if kind == "rules_update":
            r = S.rules_check_update() or {}
            if not r.get("ok"):
                return False, "检查失败：%s" % (r.get("err") or "")
            if not r.get("has_new"):
                return True, "已是最新 v%s" % (r.get("remote_version") or "?")
            a = S.rules_apply_update(r.get("data")) or {}
            return bool(a.get("ok")), a.get("msg") or ""
        return False, "未知任务类型：%s" % kind
    except Exception as e:                 # noqa: BLE001
        return False, "执行出错：%s" % str(e)[:140]


def automation_run_task(kind, force=False):
    """执行某个任务并记账（force=True 忽略时间条件）。返回 {ok, msg}。"""
    tasks = automation_tasks()
    task = next((t for t in tasks if t.get("kind") == kind), None)
    if not task:
        return {"ok": False, "msg": "没有这个任务"}
    ok, msg = _run_kind(kind)
    task["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
    task["last_ok"] = bool(ok)
    task["last_msg"] = msg
    automation_save(tasks)
    log_write("operation", "定时任务「%s」%s：%s" % (
        KIND_LABELS.get(kind, kind), "执行成功" if ok else "执行失败", msg))
    return {"ok": bool(ok), "msg": msg}


def automation_tick(now=None):
    """主程序定时器（约每 60 秒）调用：把到点的任务跑掉。返回本次执行结果列表。"""
    now = now if now is not None else time.time()
    tasks = automation_tasks()
    changed = False
    out = []
    for t in tasks:
        due, note = _due(t, now)
        if note == "missed":
            # 错过宽限期：记为今天已错过，不再补跑（避免开一次软件就清一次盘）
            t["last_run"] = time.strftime("%Y-%m-%d 00:00:00", time.localtime(now))
            t["last_ok"] = None
            t["last_msg"] = "已错过（当时软件未运行）"
            changed = True
            continue
        if not due:
            continue
        ok, msg = _run_kind(t.get("kind"))
        t["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
        t["last_ok"] = bool(ok)
        t["last_msg"] = msg
        changed = True
        out.append({"kind": t.get("kind"), "ok": bool(ok), "msg": msg})
        log_write("operation", "定时任务「%s」%s：%s" % (
            t.get("name") or KIND_LABELS.get(t.get("kind"), ""),
            "执行成功" if ok else "执行失败", msg))
    if changed:
        automation_save(tasks)
    return out


def automation_run_now(kind):
    """界面「立即运行」：不管时间条件直接跑一次。"""
    return automation_run_task(kind, force=True)


automation_next_run = next_run_text
