# -*- coding: utf-8 -*-
"""硬件 / 系统历史趋势（H5）：每分钟记一条 CPU / 内存 / 系统盘占用，供「历史趋势」窗口画曲线。

存 `WinToolbox_Data\\state\\trend.jsonl`（每行一个 JSON 对象，追加写）：
    {"t": 1798900000, "cpu": 12.3, "mem": 63.4, "disk": 71.0}

- 只保留最近 14 天（超过 3 MB 或采样时发现过期就重写裁剪一次）。
- 采样本身绝不抛异常（失败返回 None，静默跳过这一拍）。
"""
import json
import os
import time

from services._win import DATA

TREND_FILE = os.path.join(DATA, "trend.jsonl")
KEEP_DAYS = 14
MAX_BYTES = 3 * 1024 * 1024


def trend_sample():
    """采一拍并追加落盘。返回记录 dict；失败返回 None（不抛异常）。"""
    try:
        import server as S
        t = int(time.time())
        cpu = round(float(S.cpu_percent() or 0.0), 1)
        m = S.mem_status()
        tot = int(m.ullTotalPhys or 0)
        avail = int(m.ullAvailPhys or 0)
        mem = round((tot - avail) * 100.0 / tot, 1) if tot else 0.0
        disk = 0.0
        sysd = ((os.environ.get("SystemDrive") or "C:").rstrip("\\") + "\\").upper()
        for d in (S.disks() or []):
            if str(d.get("drive") or "").upper() == sysd:
                disk = round(float(d.get("percent") or 0.0), 1)
                break
        rec = {"t": t, "cpu": max(0.0, min(100.0, cpu)),
               "mem": max(0.0, min(100.0, mem)),
               "disk": max(0.0, min(100.0, disk))}
        _append(rec)
        return rec
    except Exception:                      # noqa: BLE001 采样失败不能影响界面
        return None


def _append(rec):
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(TREND_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if os.path.getsize(TREND_FILE) > MAX_BYTES:
            _prune()
    except OSError:
        pass                               # 刻意静默：写盘失败只当这拍没采到


def _prune(now=None):
    now = now if now is not None else time.time()
    cut = now - KEEP_DAYS * 86400
    try:
        with open(TREND_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()
        keep = []
        for ln in lines:
            try:
                if float(json.loads(ln).get("t") or 0) >= cut:
                    keep.append(ln if ln.endswith("\n") else ln + "\n")
            except ValueError:
                continue
        tmp = TREND_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.writelines(keep)
        os.replace(tmp, TREND_FILE)
    except OSError:
        pass


def trend_read(hours=24, now=None):
    """取最近 N 小时的采样点（按时间升序）。读不到返回 []。"""
    now = now if now is not None else time.time()
    cut = now - float(hours) * 3600
    out = []
    try:
        with open(TREND_FILE, "r", encoding="utf-8") as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                    if float(d.get("t") or 0) >= cut:
                        out.append(d)
                except ValueError:
                    continue
    except OSError:
        return []
    out.sort(key=lambda d: d.get("t") or 0)
    return out


def _stat(vals):
    vals = [float(v) for v in vals if isinstance(v, (int, float))]
    if not vals:
        return None
    return {"min": round(min(vals), 1), "avg": round(sum(vals) / len(vals), 1),
            "max": round(max(vals), 1), "last": round(vals[-1], 1)}


def trend_summary(hours=24, now=None):
    """各指标统计：{n, t0, t1, cpu:{min,avg,max,last}, mem:{...}, disk:{...}}。"""
    rows = trend_read(hours, now=now)
    if not rows:
        return {"n": 0, "t0": None, "t1": None, "cpu": None, "mem": None, "disk": None}
    return {"n": len(rows), "t0": rows[0].get("t"), "t1": rows[-1].get("t"),
            "cpu": _stat([r.get("cpu") for r in rows]),
            "mem": _stat([r.get("mem") for r in rows]),
            "disk": _stat([r.get("disk") for r in rows])}
