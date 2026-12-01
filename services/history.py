# -*- coding: utf-8 -*-
"""撤销中心的批次索引（R05）。

════════ 改这个文件之前先读这四条 ════════
1. **不新建第二套还原逻辑**。这里只在"记账 + 分发"，真正的还原全部转发到既有、
   已经带回读复核的函数（`reg_backup_restore` / `gpu_alias_restore` /
   `context_menu_enable` / `set_startup_enabled` / `oem_restore` /
   `driver_restore_from` / 注册表原语）。写回逻辑只出现一次，就在原处。

2. **记账失败绝不能打断业务**。`batch_*` 全部 try/except，失败返回 ""/False/dict()。
   宁可少记一条批次，也不能让"用户点应用"因为写日志失败而失败。

3. **`journal.json` 是只读投影源**。1.5 只往 `state/journal.json` 记优化快照，
   那批撤销量不能丢 —— `history_list()` 把它投影成 `legacy:<time>` 批次，
   零迁移、不改 journal 的写入语义（`optimize.undo` 还在用它）。

4. **本模块不许顶层 `import server`**（会形成 services -> server 的加载环），
   需要 server 侧函数时一律 `_srv()` 惰性取，与 `journal.py` 同款。

存储：`WinToolbox_Data/state/history.json`（一个 JSON 数组，cap 200 条，超出裁尾）。
`WinToolbox_Data/state/history_undone.json`（被还原过的 legacy 批次 id ——
legacy 条目本身在 journal.json 里改不了，只能在这边记"已经撤过了"）。
"""
import json
import os
import threading
import time

from services._win import (DATA, reg_read, reg_write, reg_delete, _snap_value,
                           log_write)

HISTORY = os.path.join(DATA, "history.json")
UNDONE = os.path.join(DATA, "history_undone.json")

CAP = 200                 # 批次上限：超出裁最旧的（撤销中心不是审计日志，留 200 条够用）
_LOCK = threading.RLock()  # 可重入：batch_commit 内部会调 history_list
_PENDING = {}             # batch_id -> 正在累积的批次（commit 前只存在内存里）


def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _new_id():
    """批次 id：`20261103-214512-3f2a`（时间可读 + 4 位随机防同秒撞车）。"""
    try:
        rnd = os.urandom(2).hex()
    except Exception:
        rnd = "%04x" % (int(time.time() * 1000) & 0xFFFF)
    return "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), rnd)


# ---------------------------------------------------------------- 文件读写
def _probe(path, expect):
    """只读探测一个 JSON 记录文件 → `(state, data, err)`。

    `state` 三态（必须分开，否则「读不到」会被说成「没有记录」）：
      · "missing" —— 文件确实不存在 = 还没有记录；
      · "ok"      —— 读到且类型正确；
      · "bad"     —— 文件**在**但读不出来 / 解析失败 = 读取失败。

    优先复用 server 的同名实现（`server._feature_json_probe`，同一套语义），
    但 server 尚未加载完时不能依赖它 —— 所以带一份等价的最小实现兜底。
    """
    srv = None
    try:
        srv = _srv()
    except Exception:
        srv = None
    fn = getattr(srv, "_feature_json_probe", None)
    if callable(fn):
        try:
            return fn(path, expect)
        except Exception:
            pass                        # 刻意静默：退回本地实现，效果等价
    try:
        os.stat(path)
    except FileNotFoundError:
        return "missing", None, ""
    except OSError as e:
        return "bad", None, (str(e).strip()[:90] or "无法访问该文件")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return "bad", None, (str(e).strip()[:90] or "解析失败")
    if not isinstance(data, expect):
        return "bad", None, "记录格式不正确"
    return "ok", data, ""


def _read_list(path):
    """读一个 JSON 数组；读不出来 → []（调用方另外用 `_probe` 区分坏/空）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_list(path, items):
    """原子写 JSON 数组（tmp + os.replace，半截文件不会留在盘上）。

    ⚠️ 刻意不 fsync：这是"操作历史"不是账本，掉电丢最后一条可以接受；
    而 fsync 在 Windows 上一次 10~20ms，会拖慢用户点"应用"的手感。
    """
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- undo 适配器
# `undo.type` 是唯一的分发键。每个适配器：`(undo_dict) -> (ok: bool, msg: str)`
def _undo_reg_snapshot(u):
    """把一个注册表值还原到快照里的样子（原本不存在 → 删掉）。"""
    key = str(u.get("key") or "")
    val = str(u.get("value") or "")
    if not key:
        return False, "快照里没有注册表路径"
    try:
        if u.get("existed"):
            typ = str(u.get("reg_type") or "REG_DWORD")
            data = u.get("data")
            reg_write(key, val, typ, data)
            # ⚠️ 回读复核：`SetValueEx` 不抛异常 ≠ 系统接受了（类型/权限都可能静默失败）
            ex, _t, got = reg_read(key, val)
            if not ex:
                return False, "写完回读不到"
            if str(got) != str(data):
                return False, "回读值不一致（写 %r，读到 %r）" % (data, got)
            return True, "已恢复原值"
        reg_delete(key, val)
        ex, _t, _got = reg_read(key, val)
        if ex:
            return False, "删除后该值仍然存在"
        return True, "原值本就不存在，已删除"
    except Exception as e:
        return False, str(e).strip()[:80] or "写入失败"


def _undo_reg_file(u):
    """回写一份 .reg 备份（函数内部已逐值回读复核）。"""
    path = str(u.get("path") or "")
    if not path:
        return False, "没有备份文件路径"
    try:
        r = _srv().reg_backup_restore(path) or {}
        return bool(r.get("ok")), str(r.get("msg") or "")[:120]
    except Exception as e:
        return False, str(e).strip()[:80] or "还原失败"


def _undo_gpu_alias(u):
    """显卡伪装：把备份里的原始设备名写回所有位置。"""
    try:
        r = _srv().gpu_alias_restore(u.get("index")) or {}
        return bool(r.get("ok")), str(r.get("msg") or "")[:120]
    except Exception as e:
        return False, str(e).strip()[:80] or "还原失败"


def _undo_contextmenu(u):
    """右键菜单：把影子区里的键搬回 HKCR。"""
    names = u.get("names") or []
    if not names:
        return False, "没有要还原的菜单项"
    try:
        res = _srv().context_menu_enable(list(names)) or []
        bad = [x for x in res if not (isinstance(x, dict) and x.get("ok"))]
        if not res:
            return False, "还原没有返回任何结果"
        if bad:
            return False, "%d/%d 项还原失败：%s" % (
                len(bad), len(res), (bad[0].get("note") or "")[:60])
        return True, "已还原 %d 项" % len(res)
    except Exception as e:
        return False, str(e).strip()[:80] or "还原失败"


def _undo_startup_flag(u):
    """启动项启用/禁用：只写回 StartupApproved 标志。"""
    name = str(u.get("name") or "")
    if not name:
        return False, "缺少启动项名称"
    try:
        r = _srv().set_startup_enabled(
            str(u.get("hive") or "HKCU"), str(u.get("sub") or ""), name,
            folder=bool(u.get("folder")), on=bool(u.get("on", True))) or {}
        return bool(r.get("ok")), str(r.get("msg") or "")[:120]
    except Exception as e:
        return False, str(e).strip()[:80] or "写入失败"


def _undo_service_start(u):
    """服务启动类型：直接写 `Services\\<名>\\Start` 并回读。"""
    name = str(u.get("name") or "")
    if not name:
        return False, "缺少服务名"
    want = u.get("start")
    try:
        want = int(want)
    except (TypeError, ValueError):
        return False, "启动类型不是数字"
    key = "HKLM\\SYSTEM\\CurrentControlSet\\Services\\%s" % name
    try:
        reg_write(key, "Start", "REG_DWORD", want)
        ex, _t, got = reg_read(key, "Start")
        if not ex or str(got) != str(want):
            return False, "回读启动类型不一致（写 %r，读到 %r）" % (want, got)
        return True, "启动类型已恢复为 %d" % want
    except Exception as e:
        return False, str(e).strip()[:80] or "写入失败"


def _undo_oem_fields(u):
    """OEM 信息：走 `oem_restore()`（值级快照优先、.reg 兜底，函数内已有复核）。"""
    try:
        r = _srv().oem_restore() or {}
        return bool(r.get("ok")), str(r.get("msg") or "")[:120]
    except Exception as e:
        return False, str(e).strip()[:80] or "还原失败"


def _undo_power_plan(u):
    """电源计划：把原来生效的那个计划切回去（`powercfg /setactive`）。"""
    guid = str(u.get("guid") or "")
    if not guid:
        return False, "缺少电源计划 GUID"
    try:
        r = _srv().cpu_set_plan(guid) or {}
        if r.get("ok"):
            return True, "已切回该电源计划"
        return False, str(r.get("err") or "切换失败")[:120]
    except Exception as e:
        return False, str(e).strip()[:80] or "切换失败"


def _undo_driver_db(u):
    """驱动备份重装（重、慢、可能要重启 —— 所以 `bulk_ok=False`）。"""
    d = str(u.get("dir") or "")
    if not d:
        return False, "没有备份目录"
    try:
        r = _srv().driver_restore_from(d) or {}
        if isinstance(r, dict):
            return bool(r.get("ok")), str(r.get("msg") or "")[:120]
        return bool(r), ""
    except Exception as e:
        return False, str(e).strip()[:80] or "还原失败"


def _undo_reg_multi(u):
    """多值注册表「值级快照」：`entries=[{hive,key,value,existed,type,raw}]`，逐条还原。

    与 `_undo_reg_snapshot` 同款「直接用快照写回 + 回读复核」，只是支持多值 ——
    覆盖 GPU 开关 / 时间片 / CPU 缓解 / MMCSS / 音频唤醒等写多个注册表值的开关。
    不依赖各开关自己的独立备份文件，所以支持「跨多次操作」的历史批次还原。
    """
    entries = u.get("entries") or []
    if not entries:
        return False, "没有要还原的注册表项"
    ok = failed = 0
    for e in entries:
        if not isinstance(e, dict):
            failed += 1
            continue
        hive, key, value = e.get("hive"), e.get("key"), e.get("value")
        if not hive or not key or not value:
            failed += 1
            continue
        try:
            if e.get("existed"):
                raw = _snap_value(e.get("raw"))
                reg_write("%s\\%s" % (hive, key), value,
                          e.get("type") or "REG_DWORD", raw)
                ex, _t, got = reg_read("%s\\%s" % (hive, key), value)
                if not ex or str(_snap_value(got)) != str(raw):
                    failed += 1
                else:
                    ok += 1
            else:
                reg_delete("%s\\%s" % (hive, key), value)
                ex, _t, _g = reg_read("%s\\%s" % (hive, key), value)
                if ex:
                    failed += 1
                else:
                    ok += 1
        except Exception:
            failed += 1
    if failed:
        return False, "%d/%d 项还原失败" % (failed, ok + failed)
    return True, "已还原 %d 项" % ok


_POWERCFG_RESTORE = {
    "core_parking": "core_parking_restore",
    "cpu_idle": "cpu_idle_restore",
    "cpu_boost": "cpu_boost_restore",
    "cpu_idle_threshold": "cpu_idle_threshold_restore",
    "disk_idle": "disk_idle_restore",
    "sleep_timeout": "sleep_timeout_restore",
}


def _undo_powercfg(u):
    """电源设置：转发到各开关自己的 restore（已带回读复核）。"""
    kind = str(u.get("kind") or "")
    fn = _POWERCFG_RESTORE.get(kind)
    if not fn:
        return False, "未知的电源设置：%s" % (kind or "空")
    try:
        r = getattr(_srv(), fn)() or {}
        return bool(r.get("ok")), str(r.get("msg") or "")[:120]
    except Exception as e:
        return False, str(e).strip()[:80] or "还原失败"


def _undo_netsh(u):
    """网络设置：转发到 TCP 自动调优 / DNS 的 restore。"""
    kind = str(u.get("kind") or "")
    if kind == "tcp_autotuning":
        try:
            r = _srv().tcp_autotuning_restore() or {}
            return bool(r.get("ok")), str(r.get("msg") or "")[:120]
        except Exception as e:
            return False, str(e).strip()[:80] or "还原失败"
    if kind == "dns":
        adapter = str(u.get("adapter") or "")
        if not adapter:
            return False, "缺少网卡名"
        try:
            r = _srv().dns_restore(adapter) or {}
            return bool(r.get("ok")), str(r.get("msg") or "")[:120]
        except Exception as e:
            return False, str(e).strip()[:80] or "还原失败"
    return False, "未知的网络设置：%s" % (kind or "空")


# 适配器表：type -> {fn, bulk_ok, label}
# `bulk_ok=False` 的项**不参与「全部还原」**（驱动重装可能跑几分钟、还要重启，
# 混进批量按钮里等于给用户挖坑），页面上单独引导回原页面操作。
_ADAPTERS = {
    "reg_snapshot": {"fn": _undo_reg_snapshot, "bulk_ok": True,
                     "label": "注册表原值"},
    "reg_file": {"fn": _undo_reg_file, "bulk_ok": True,
                 "label": "注册表 .reg 备份"},
    "gpu_alias": {"fn": _undo_gpu_alias, "bulk_ok": True,
                  "label": "显卡名还原"},
    "contextmenu": {"fn": _undo_contextmenu, "bulk_ok": True,
                    "label": "右键菜单还原"},
    "startup_flag": {"fn": _undo_startup_flag, "bulk_ok": True,
                     "label": "启动项标志"},
    "service_start": {"fn": _undo_service_start, "bulk_ok": True,
                      "label": "服务启动类型"},
    "oem_fields": {"fn": _undo_oem_fields, "bulk_ok": True,
                   "label": "OEM 信息"},
    "power_plan": {"fn": _undo_power_plan, "bulk_ok": True,
                   "label": "电源计划"},
    "driver_db": {"fn": _undo_driver_db, "bulk_ok": False,
                  "label": "驱动重装"},
    "reg_multi": {"fn": _undo_reg_multi, "bulk_ok": True,
                  "label": "注册表多项原值"},
    "powercfg": {"fn": _undo_powercfg, "bulk_ok": True,
                 "label": "电源设置"},
    "netsh": {"fn": _undo_netsh, "bulk_ok": True,
              "label": "网络设置"},
}


def adapter_types():
    """适配器清单（审计用来核对"每个 type 都有实现"）。"""
    return sorted(_ADAPTERS.keys())


def _run_undo(undo):
    """分发到适配器。任何异常都变成 (False, 原因)，绝不让一个坏条目中断整批。"""
    if not isinstance(undo, dict):
        return False, "还原信息格式不正确"
    ent = _ADAPTERS.get(str(undo.get("type") or ""))
    if ent is None:
        return False, "不认识的还原类型：%s" % (undo.get("type"),)
    try:
        return ent["fn"](undo)
    except Exception as e:                       # 适配器自己也不该抛，双保险
        return False, str(e).strip()[:80] or "还原失败"


def _check_undo(undo):
    """判断一条 undo 现在还能不能用 → `(ok, why)`。用于 `undoable` 置灰判定。"""
    if not isinstance(undo, dict):
        return False, "还原信息格式不正确"
    t = str(undo.get("type") or "")
    if t == "reg_snapshot":
        return (True, "") if undo.get("key") else (False, "缺少注册表路径")
    if t == "reg_file":
        p = str(undo.get("path") or "")
        if not p:
            return False, "没有备份路径"
        if not os.path.isfile(p):
            return False, "备份文件已不存在"
        return True, ""
    if t == "gpu_alias":
        return (True, "") if undo.get("index") is not None else (False, "缺少适配器序号")
    if t == "contextmenu":
        return (True, "") if undo.get("names") else (False, "没有要还原的菜单项")
    if t == "startup_flag":
        return (True, "") if undo.get("name") else (False, "缺少启动项名称")
    if t == "service_start":
        return (True, "") if undo.get("name") else (False, "缺少服务名")
    if t == "oem_fields":
        return True, ""
    if t == "power_plan":
        return (True, "") if undo.get("guid") else (False, "缺少电源计划 GUID")
    if t == "driver_db":
        d = str(undo.get("dir") or "")
        if not d or not os.path.isdir(d):
            return False, "驱动备份目录已不存在"
        return True, ""
    if t == "reg_multi":
        return (True, "") if undo.get("entries") else (False, "没有要还原的注册表项")
    if t == "powercfg":
        return (True, "") if undo.get("kind") in _POWERCFG_RESTORE else (False, "未知的电源设置")
    if t == "netsh":
        if undo.get("kind") == "tcp_autotuning":
            return True, ""
        if undo.get("kind") == "dns":
            return (True, "") if undo.get("adapter") else (False, "缺少网卡名")
        return False, "未知的网络设置"
    return False, "不认识的还原类型：%s" % (t or "空")


def _finalize(b):
    """算出 undoable / why / bad / bulk_ok（批次写盘前必过一次）。"""
    items = b.get("items") or []
    bad = []
    bulk = False
    for it in items:
        u = it.get("undo") or {}
        ok, why = _check_undo(u)
        it["bad"] = not ok
        if not ok:
            bad.append(it.get("label") or u.get("type") or "—")
        if _ADAPTERS.get(str(u.get("type") or ""), {}).get("bulk_ok", True):
            bulk = True
    n = len(items)
    b["bad"] = len(bad)
    b["bulk_ok"] = bulk
    if n == 0:
        b["undoable"] = False
        b["why"] = "这一批没有可还原的条目"
    elif len(bad) >= n:
        b["undoable"] = False
        b["why"] = "备份不完整，无法还原"
    else:
        b["undoable"] = True
        b["why"] = ("%d 项备份不完整，还原时会跳过" % len(bad)) if bad else ""
    return b


# ---------------------------------------------------------------- 批次 API
def batch_begin(kind, title, source="", detail=""):
    """开一个批次，返回 batch_id；失败返回 ""（**绝不抛**，不阻断业务）。"""
    try:
        bid = _new_id()
        with _LOCK:
            _PENDING[bid] = {
                "id": bid,
                "ts": _now(),
                "kind": str(kind or "misc"),
                "title": str(title or kind or "操作"),
                "source": str(source or title or kind or ""),
                "detail": str(detail or "")[:300],
                "impact": 0, "ok": 0, "failed": 0, "bad": 0,
                "undoable": False, "why": "", "bulk_ok": False,
                "undone": None,
                "note": "",
                "journal_time": "",      # 与 journal.json 里那条记录的 time 对齐用
                "items": [],
            }
        return bid
    except Exception:
        return ""                    # 刻意静默：记账失败不能拦住用户的写操作


def batch_add(batch_id, item):
    """往批次里加一条可还原项：`{"label": str, "undo": {...}}`。

    没有 `undo.type` 的条目**直接拒收** —— 记一条"不可还原"的项只会让
    撤销中心骗人（用户以为能撤，点了报错）。
    """
    try:
        if not batch_id or not isinstance(item, dict):
            return False
        undo = item.get("undo") or {}
        if not isinstance(undo, dict) or not str(undo.get("type") or ""):
            return False
        with _LOCK:
            b = _PENDING.get(batch_id)
            if b is None:
                return False            # 已被 commit / 超时丢弃
            b["items"].append({
                "label": str(item.get("label") or "")[:200],
                "undo": undo,
            })
        return True
    except Exception:
        return False


def batch_commit(batch_id, ok=0, failed=0, note="", journal_time=""):
    """收尾：算 undoable、写进 history.json，返回批次 dict（失败返回 {}）。"""
    try:
        with _LOCK:
            b = _PENDING.pop(batch_id, None)
            if b is None:
                return {}
            try:
                b["ok"] = int(ok or 0)
            except (TypeError, ValueError):
                b["ok"] = 0
            try:
                b["failed"] = int(failed or 0)
            except (TypeError, ValueError):
                b["failed"] = 0
            b["impact"] = max(len(b["items"]), b["ok"] + b["failed"])
            b["note"] = str(note or "")[:300]
            if journal_time:
                b["journal_time"] = str(journal_time)
            _finalize(b)
            items = _read_list(HISTORY)
            items.insert(0, b)
            _write_list(HISTORY, items[:CAP])
            return dict(b)
    except Exception:
        return {}                    # 刻意静默：记账失败不能拦住用户的写操作


def batch_discard(batch_id):
    """丢弃一个没 commit 的批次（执行体抛异常时用，避免内存里堆残留）。"""
    try:
        with _LOCK:
            _PENDING.pop(batch_id, None)
        return True
    except Exception:
        return False


def record(kind, title, source="", detail="", items=None, ok=0, failed=0,
           note="", journal_time=""):
    """一步到位：开批次 → 逐条加 → 收尾。**页面接入统一用这个**。

    为什么要这个便捷函数：`batch_begin/add/commit` 三连在页面里写出来是
    十几行样板，7 个页面各抄一遍必然抄错（漏 commit 就永远不落盘）。
    这里把三步包在一起，页面里只剩 1~3 行。

    返回写进 history.json 的批次 dict；任何失败都返回 `{}`（绝不抛）。
    """
    bid = ""
    try:
        bid = batch_begin(kind, title, source, detail)
        if not bid:
            return {}
        for it in (items or []):
            batch_add(bid, it)
        return batch_commit(bid, ok=ok, failed=failed, note=note,
                            journal_time=journal_time)
    except Exception:
        if bid:
            batch_discard(bid)
        return {}                    # 刻意静默：记账失败不能拦住用户的写操作


_UNDO_KIND = {"reg_multi": "switch", "powercfg": "power", "netsh": "network"}


def record_undo(title, undo_type, undo_dict, source="", detail=""):
    """写操作成功后记一条可还原记录。返回写进 history.json 的批次 dict（失败 {}）。

    这是新功能（GPU 开关 / 时间片 / 电源 / 网络等）接入撤销中心的统一入口：
    各写操作在「写成功 + 回读复核通过」后调它，把原值快照记成一条 undo，
    撤销中心就能统一列出并回退，不用各开关自己再写一套历史。
    """
    log_write("operation", "%s：%s%s" % (source or title, title,
                                          ("（%s）" % detail) if detail else ""))
    return record(_UNDO_KIND.get(undo_type, "misc"), title, source or title, detail,
                  items=[{"label": title, "undo": {"type": undo_type, **undo_dict}}],
                  ok=1)


# ---------------------------------------------------------------- 旧 journal 投影
def _legacy_batches():
    """把 `journal.json` 投影成批次列表（只读，不改 journal 一个字）。

    条目形态（1.5 写的）：`{"time": "...", "items": [{key,value,existed,type,data}]}`
    → 投影成 `kind="optimize"`、`id="legacy:<time>"`。

    ⚠️ 同一个 time 可能出现两条（同一秒内点了两次应用）→ id 加 `#2` 后缀去重，
    否则撤销中心里两条会共用一个 id，点哪个都还原第一条（设计风险点 ③）。
    """
    out = []
    done = set(x for x in _read_list(UNDONE) if isinstance(x, str))
    type_cn = {1: "REG_SZ", 2: "REG_EXPAND_SZ", 3: "REG_BINARY",
               4: "REG_DWORD", 7: "REG_MULTI_SZ"}
    used = set()
    try:
        from services.journal import journal_load
        entries = journal_load() or []
    except Exception:
        entries = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        items_raw = [it for it in (e.get("items") or []) if isinstance(it, dict)]
        # 空 items 的 journal 条目**不投影**：它们没有可还原内容（1.5 里有些操作
        # 只写了一条无 items 的记录，撤销中心自己也写"还原回执"），投影出来只会是
        # 一堆「0 项」的假批次，把真正能撤的记录挤下去。
        if not items_raw:
            continue
        t = str(e.get("time") or "")
        bid = "legacy:" + (t or "?")
        if bid in used:
            i = 2
            while "%s#%d" % (bid, i) in used:
                i += 1
            bid = "%s#%d" % (bid, i)
        used.add(bid)
        items = []
        for it in items_raw:
            if not isinstance(it, dict):
                continue
            items.append({
                "label": "%s%s" % (it.get("key") or "",
                                   ("\\" + it["value"]) if it.get("value") else ""),
                "undo": {
                    "type": "reg_snapshot",
                    "key": it.get("key") or "",
                    "value": it.get("value") or "",
                    "existed": bool(it.get("existed")),
                    "reg_type": it.get("type") or type_cn.get(4, "REG_DWORD"),
                    "data": it.get("data"),
                },
            })
        b = {
            "id": bid, "ts": t, "kind": "optimize",
            "title": "系统优化 · %d 项（旧记录）" % len(items),
            "source": "系统优化",
            "detail": "来自 1.5 的 journal.json，已只读投影到撤销中心",
            "impact": len(items), "ok": len(items), "failed": 0,
            "undone": t if bid in done else None,
            "note": "", "journal_time": t, "items": items,
        }
        out.append(_finalize(b))
    return out


def history_list(limit=50):
    """撤销中心的列表数据：新批次 + 旧 journal 投影，ts 倒序。

    读失败时返回**空列表**，调用方必须先用 `history_probe()` 区分"读失败"和
    "没有记录"（项目铁律：读不到 ≠ 没有）。
    """
    try:
        state, data, _err = _probe(HISTORY, list)
        batches = [b for b in (data or []) if isinstance(b, dict)] if state == "ok" else []
    except Exception:
        batches = []
    try:
        batches = batches + _legacy_batches()
    except Exception:
        pass
    # 同 id 去重（理论上不会重复，但历史文件被手改过就可能）
    seen, uniq = set(), []
    for b in batches:
        if b.get("id") in seen:
            continue
        seen.add(b.get("id"))
        uniq.append(b)
    uniq.sort(key=lambda x: str(x.get("ts") or ""), reverse=True)
    try:
        limit = max(1, int(limit))
    except (TypeError, ValueError):
        limit = 50
    return uniq[:limit]


def history_probe():
    """三态探测：`{"state": "ok|empty|bad", "count": int, "err": str}`。

    `bad` 时界面必须显示「读取失败：…」，**不能**显示「还没有记录」。
    """
    try:
        state, data, err = _probe(HISTORY, list)
        try:
            from services.journal import journal_load
            n_legacy = len([e for e in (journal_load() or [])
                            if isinstance(e, dict) and (e.get("items") or [])])
        except Exception:
            n_legacy = 0
        if state == "bad":
            return {"state": "bad", "count": 0, "err": err or "记录文件读不出来"}
        n = len(data or []) if state == "ok" else 0
        total = n + n_legacy
        return {"state": "ok" if total else "empty", "count": total, "err": ""}
    except Exception as e:
        return {"state": "bad", "count": 0, "err": str(e).strip()[:90] or "探测失败"}


# ---------------------------------------------------------------- 还原
def _find_batch(batch_id):
    for b in history_list(limit=CAP):
        if b.get("id") == batch_id:
            return b
    return None


def _mark_undone(batch_id):
    """把批次标成"已还原"（新批次改 history.json，legacy 记到 UNDONE）。"""
    ts = _now()
    try:
        if str(batch_id).startswith("legacy:"):
            done = _read_list(UNDONE)
            if batch_id not in done:
                done.insert(0, batch_id)
                _write_list(UNDONE, done[:CAP * 2])
            return True
        with _LOCK:
            items = _read_list(HISTORY)
            hit = False
            for b in items:
                if isinstance(b, dict) and b.get("id") == batch_id:
                    b["undone"] = ts
                    hit = True
                    break
            if hit:
                _write_list(HISTORY, items)
            return hit
    except Exception:
        return False


def _receipt(ok, failed, what):
    """写一条 journal 回执：让"撤销"这件事本身也可追溯（PRD 要求）。

    只往 journal 里插一条**没有任何 items** 的记录 —— `optimize.undo()` 只认
    items，空 items 不会让它误操作。写失败静默（回执不是功能本体）。
    """
    try:
        from services.journal import journal_load, journal_save
        j = journal_load() or []
        j.insert(0, {"time": _now(), "items": [],
                     "note": "已还原 %d 项%s（撤销中心 · %s）"
                             % (ok, ("，%d 项失败" % failed) if failed else "", what)})
        journal_save(j[:50])
    except Exception:
        pass                     # 刻意静默：回执写不进去不影响已经完成的还原


def batch_undo(batch_id):
    """还原一个批次 → `{"ok", "failed", "skipped", "msg"}`。**永不抛**。"""
    out = {"ok": 0, "failed": 0, "skipped": [], "msg": ""}
    try:
        b = _find_batch(batch_id)
        if b is None:
            out["msg"] = "找不到这个批次（可能已被清理）"
            return out
        if not b.get("undoable"):
            out["msg"] = str(b.get("why") or "备份不完整，无法还原")
            return out
        for it in (b.get("items") or []):
            label = str(it.get("label") or (it.get("undo") or {}).get("type") or "—")
            if it.get("bad"):
                out["skipped"].append("%s（备份缺失）" % label)
                continue
            good, why = _run_undo(it.get("undo") or {})
            if good:
                out["ok"] += 1
            else:
                out["failed"] += 1
                out["skipped"].append("%s：%s" % (label, why))
        if out["ok"]:
            if out["failed"] == 0:
                # 只有全部成功才标记「已还原」；部分成功时**不**标记，让失败项
                # 下次还能重试（各适配器还原均幂等，成功项重复还原无害）。
                _mark_undone(batch_id)
            _receipt(out["ok"], out["failed"], str(b.get("source") or b.get("title") or ""))
        parts = ["已还原 %d 项" % out["ok"]]
        if out["failed"]:
            parts.append("%d 项失败" % out["failed"])
        if out["skipped"] and not out["failed"]:
            parts.append("%d 项跳过" % len(out["skipped"]))
        out["msg"] = "，".join(parts)
        if not out["ok"]:
            out["msg"] = "一项都没还原成功"
    except Exception as e:
        out["msg"] = "还原过程出错：%s" % (str(e).strip()[:80] or type(e).__name__)
    return out


def undo_all(ids=None):
    """批量还原 → `{"ok","failed","batches","msg","skipped"}`。**永不抛**。

    三道闸在页面上（二次确认 / 置灰 / 回执），这里守两条：
      · `undoable=False` 的批次**不进批量**（否则会报"成功"但什么都没还原）；
      · `bulk_ok=False`（全是驱动重装）的批次**也不进批量**，如实报告"请到原页面操作"。
    """
    out = {"ok": 0, "failed": 0, "batches": 0, "msg": "", "skipped": []}
    try:
        want = set(ids) if ids else None
        for b in history_list(limit=CAP):
            bid = b.get("id")
            if want is not None and bid not in want:
                continue
            if b.get("undone"):
                out["skipped"].append("%s（已还原过）" % (b.get("title") or bid))
                continue
            if not b.get("undoable"):
                out["skipped"].append("%s（%s）"
                                      % (b.get("title") or bid,
                                         b.get("why") or "备份不完整"))
                continue
            if not b.get("bulk_ok"):
                out["skipped"].append("%s（驱动还原请到「驱动卸载」页操作）"
                                      % (b.get("title") or bid))
                continue
            r = batch_undo(bid)
            out["ok"] += int(r.get("ok") or 0)
            out["failed"] += int(r.get("failed") or 0)
            out["batches"] += 1
            for s in (r.get("skipped") or []):
                out["skipped"].append(s)
        out["msg"] = ("已还原 %d 项（%d 个批次）" % (out["ok"], out["batches"])
                      + ("，%d 项失败" % out["failed"] if out["failed"] else ""))
        if not out["batches"]:
            out["msg"] = "没有可批量还原的批次"
    except Exception as e:
        out["msg"] = "批量还原出错：%s" % (str(e).strip()[:80] or type(e).__name__)
    return out


# ---- 兼容别名：设计文档 §3.1 用的是短名（batch_begin…），页面调用用长名。
#      两套都成立，谁都不用改。
history_batch_begin = batch_begin
history_batch_add = batch_add
history_batch_commit = batch_commit
history_batch_discard = batch_discard
history_record = record
