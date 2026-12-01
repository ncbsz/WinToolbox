# -*- coding: utf-8 -*-
"""电源计划 / CPU 调试 / 进程优先级与亲和性。
"""

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
"""
import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from urllib.parse import urlparse, parse_qs, unquote

try:
    import winreg
except ImportError:
    winreg = None

from services._win import (
    APP_DIR,
    BACKUP,
    CFG_DIR,
    DATA,
    DATA_ROOT,
    _HIVE_KEYS,
    _k32,
    _reg_backup,
    _reg_key_exists,
    _reg_values,
    _subkeys,
    is_admin,
    known_folder,
    ps,
    reg_delete,
    reg_read,
    reg_write,
    run,
    _PROCESS_QUERY_INFORMATION,
    _PROCESS_SET_QUOTA,
    _RM_CRITICAL,
    _THREAD_QUERY_INFORMATION,
    _THREAD_SET_INFORMATION,
)

from services._pure import (
    _guid_from_str,
    _is_guid,
    _ver_tuple,
    cores_to_mask,
)
from services.guard import is_protected
from services.sysctl import _open_process



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


def cpu_set_plan(guid):
    rc, out = run(["powercfg", "/setactive", guid], timeout=30)
    return {"ok": rc == 0, "err": (out or "").strip()[:120]}


# 电源计划：内置模板 / 本机 .pow 扫描 / 导入并回读验证
#
# 对标 LaoYing Toolkit 的电源计划面板，但只做「启用 + 导入 + 回读验证」：
#   * 内置模板 —— 高性能直接启用；卓越性能在多数机器上是隐藏模板，
#     先 `-duplicatescheme` 复制一份再启用（Windows 官方模板，非第三方文件）。
#   * .pow 导入 —— 交给 Windows 自己 `-import`，随后**回读**计划列表，
#     确认新 GUID 真的被系统列出，避免"命令返回 0 但其实没导入"。
POWER_TEMPLATES = {
    "high":     ("高性能",   "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"),
    "ultimate": ("卓越性能", "e9a42b02-d5df-448d-aa00-03f14749eb61"),
    "balanced": ("平衡",     "381b4222-f694-41f0-9685-ff5bb260df2e"),
    "saver":    ("节能",     "a1841308-3541-4fab-bc81-f71556f20b4a"),
}


_GUID_RE = re.compile(r"([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})")


def power_plan_activate_template(kind="high"):
    """启用内置电源模板（high / ultimate / balanced / saver）。返回 {ok,msg,guid,name}。
    """
    tpl = POWER_TEMPLATES.get(kind)
    if not tpl:
        return {"ok": False, "msg": "未知的电源计划模板：%s" % kind}
    label, guid = tpl
    for p in _srv().cpu_plans():                       # 1) 同名计划已存在（可能是之前复制出来的）
        if (p.get("name") or "").strip() == label:
            r = cpu_set_plan(p["guid"])
            return {"ok": bool(r.get("ok")), "guid": p["guid"],
                    "name": p.get("name") or label,
                    "msg": ("已启用「%s」。" % (p.get("name") or label)) if r.get("ok")
                           else "启用失败：%s" % r.get("err")}
    rc, out = run(["powercfg", "/setactive", guid], timeout=30)
    if rc == 0:                                 # 2) 系统直接认得该模板
        return {"ok": True, "guid": guid, "name": label,
                "msg": "已启用「%s」。" % label}
    rc2, out2 = run(["powercfg", "-duplicatescheme", guid], timeout=30)
    m = _GUID_RE.search(out2 or "")
    if rc2 != 0 or not m:                       # 3) 隐藏模板：复制后再启用
        return {"ok": False, "msg": "系统未提供该电源模板，无法启用：%s"
                % ((out2 or out or "").strip()[:140] or "powercfg 无输出")}
    new_guid = m.group(1)
    r = cpu_set_plan(new_guid)
    return {"ok": bool(r.get("ok")), "guid": new_guid, "name": label,
            "msg": ("已创建并启用「%s」。" % label) if r.get("ok")
                   else "已复制该模板但启用失败：%s" % r.get("err")}


def power_plan_delete(guid):
    """删除一个电源计划（当前正在使用的不能删）。"""
    if not _is_guid(guid):
        return {"ok": False, "msg": "无效的电源计划 ID"}
    act = next((p for p in _srv().cpu_plans() if p.get("active")), None)
    if act and act["guid"].lower() == guid.lower():
        return {"ok": False, "msg": "不能删除当前正在使用的电源计划"}
    rc, out = run(["powercfg", "-delete", guid], timeout=30)
    return {"ok": rc == 0,
            "msg": "已删除该电源计划" if rc == 0 else
                   "删除失败：%s" % ((out or "").strip()[:140] or "未知原因")}


def power_plans_states(guids=None):
    """批量读各电源计划保存的处理器参数 —— 供「参数对比」表用。
    """
    out = []
    for p in _srv().cpu_plans():
        if guids and p.get("guid") not in guids:
            continue
        st = _srv().cpu_proc_states(p.get("guid"))
        out.append({"guid": p.get("guid"), "name": p.get("name"),
                    "active": bool(p.get("active")),
                    "min": st.get("min"), "max": st.get("max"), "epp": st.get("epp")})
    return out


def reset_power_defaults():
    """恢复默认电源计划：切到「平衡」，并把它的处理器参数改回 Windows 默认值。

    只动这一个计划 —— 不会像 `powercfg -restoredefaultschemes` 那样把用户自建的
    全部计划一并抹掉（那是不可逆的，删了找不回来）。
    """
    label, guid = POWER_TEMPLATES["balanced"]
    r = power_plan_activate_template("balanced")
    if not r.get("ok"):
        return r
    results = [cpu_set_state(k, v, guid)
               for k, v in (("min", 5), ("max", 100), ("epp", 50))]
    bad = [x.get("err") for x in results if not x.get("ok")]
    if bad:
        return {"ok": False, "guid": guid, "name": label,
                "msg": "已切回「%s」，但部分参数没写进去：%s" % (label, "; ".join(bad))}
    return {"ok": True, "guid": guid, "name": label,
            "msg": "已切回「%s」，处理器参数恢复为默认值"
                   "（最小 5%% / 最大 100%% / EPP 50）。" % label}


_POW_MAX_FILES = 400


_POW_MAX_DEPTH = 2          # 每个扫描根最多下探两层，避免全盘遍历拖慢界面


def power_plan_scan_dirs():
    """本机常见的 .pow 存放位置（存在才返回，去重）。"""
    home = os.path.expanduser("~")
    cands = []
    for nm in ("Desktop", "Downloads", "Documents"):
        p = known_folder(nm)
        if p:
            cands.append(p)
        cands.append(os.path.join(home, nm))          # 未重定向时的常规位置
    cands += [APP_DIR, os.path.join(APP_DIR, "tools"),
              os.path.join(APP_DIR, "assets"), DATA_ROOT]
    out = []
    for c in cands:
        if not c:
            continue
        try:
            c = os.path.abspath(c)
        except Exception:
            continue
        if os.path.isdir(c) and c not in out:
            out.append(c)
    return out


def power_plan_scan_pow(extra_dirs=None):
    """扫描本机 .pow 文件 → [{name,file,path,dir,size,mtime}]（按修改时间降序）。"""
    roots = []
    for d in list(extra_dirs or []) + power_plan_scan_dirs():
        if d and os.path.isdir(d) and d not in roots:
            roots.append(d)
    seen, out = set(), []
    for root in roots:
        base_depth = os.path.abspath(root).rstrip("\\/").count(os.sep)
        for dp, dns, fns in os.walk(root):
            if dp.rstrip("\\/").count(os.sep) - base_depth >= _POW_MAX_DEPTH:
                dns[:] = []
            else:
                dns[:] = [d for d in dns if not d.startswith(".")]
            for f in fns:
                if not f.lower().endswith(".pow"):
                    continue
                p = os.path.join(dp, f)
                k = p.lower()
                if k in seen:
                    continue
                seen.add(k)
                try:
                    st = os.stat(p)
                    size, mt = st.st_size, st.st_mtime
                except OSError:
                    size, mt = 0, 0.0
                out.append({"name": os.path.splitext(f)[0], "file": f,
                            "path": p, "dir": dp, "size": size, "mtime": mt})
                if len(out) >= _POW_MAX_FILES:
                    break
            if len(out) >= _POW_MAX_FILES:
                break
    out.sort(key=lambda x: (-(x["mtime"] or 0), x["name"].lower()))
    return out


def power_plan_candidates(extra_dirs=None):
    """候选清单 = 已安装计划 + 本机 .pow 文件。
    """
    items = []
    plans = _srv().cpu_plans()
    for p in plans:
        items.append({"kind": "plan", "name": p.get("name") or p.get("guid"),
                      "source": "已安装", "guid": p.get("guid") or "",
                      "path": "", "active": bool(p.get("active"))})
    files = power_plan_scan_pow(extra_dirs)
    for f in files:
        items.append({"kind": "pow", "name": f["name"], "source": "本机文件",
                      "guid": "", "path": f["path"], "active": False})
    return {"items": items, "files": files,
            "pow_count": len(files), "plan_count": len(plans)}


def power_plan_import_pow(path, activate=True):
    """导入 .pow 电源计划：Windows 导入 → 回读验证 → 可选立即启用。

    回读验证：导入后重新枚举计划列表，必须能读回同一个 GUID，
    否则视为失败（命令行返回 0 但实际未导入的情况会被这一步拦住）。
    """
    p = (path or "").strip().strip('"')
    if not p:
        return {"ok": False, "msg": "请先选择一个 .pow 文件"}
    if os.path.splitext(p)[1].lower() != ".pow":
        return {"ok": False, "msg": "只支持 .pow 电源计划文件"}
    if not os.path.isfile(p):
        return {"ok": False, "msg": "文件不存在：%s" % p}
    # 预检：.pow 里带的 GUID 是否已在系统里 —— Windows **不允许同一个 GUID 导入两次**，
    # 而这种情况最常见的表现就是"一直导入失败"却看不出原因（必须先删掉再导）。
    _fake_guid = None
    try:
        with open(p, "rb") as f:
            _head = f.read(8192).decode("latin-1", "replace")
        _m0 = _GUID_RE.search(_head)
        if _m0:
            _g0 = _m0.group(1)
            # ⚠️ 第三方"调机器包"里的 .pow 常被人改过：计划 GUID 填成
            # 非法 GUID，表现是 powercfg 报"已成功导入"但 -list 里永远查不到 ——
            # 用户只会看到"一直导入失败"，根本猜不到是文件被改过。
            if len(set(_g0.replace("-", "").lower())) <= 2:
                _fake_guid = _g0
            else:
                _exist = next((x for x in _srv().cpu_plans()
                               if (x.get("guid") or "").lower() == _g0.lower()), None)
                if _exist is not None:
                    return {"ok": False, "guid": _g0,
                            "msg": "这个 .pow 里的计划已经在系统里了（「%s」）。"
                                   "Windows 不允许同一个计划导入两次 —— "
                                   "想重新导入，先在列表里删掉它。"
                                   % (_exist.get("name") or _g0)}
    except Exception:
        pass
    # 伪 GUID 自动修复：换成随机 UUID 写一份临时副本（**原文件不碰**）再导入
    _tmp_pow = None
    if _fake_guid:
        try:
            _new = str(uuid.uuid4())
            _tmp_pow = os.path.join(tempfile.gettempdir(),
                                    "wtb_powfix_%s.pow" % _new[:8])
            with open(p, "rb") as _fi:
                _data = _fi.read()
            with open(_tmp_pow, "wb") as _fo:
                _fo.write(_data.replace(_fake_guid.encode("ascii"),
                                        _new.encode("ascii")))
            p = _tmp_pow
        except Exception:
            return {"ok": False,
                    "msg": "这个 .pow 的计划 ID 是占位符（%s），Windows 不接受；"
                           "自动修复失败：%s" % (_fake_guid, "写入临时文件出错")}
    rc, out = run(["powercfg", "-import", p], timeout=60)
    if _tmp_pow:
        try:
            os.remove(_tmp_pow)
        except Exception:
            pass
    m = _GUID_RE.search(out or "")
    if rc != 0 or not m:
        _err = (out or "").strip()
        low = _err.lower()
        # 把 powercfg 的原始错误翻译成"该怎么办"，否则用户只看到一句 0x522 无从下手
        if "0x522" in _err or "特权" in _err or "privilege" in low:
            _hint = ("权限不足（0x522）：导入 .pow 必须管理员权限。"
                     "请右键程序 →「以管理员身份运行」后重试。")
        elif "已存在" in _err or "already exist" in low:
            _hint = "该计划已存在（同一 GUID 不能导入两次），先在列表里删掉再导入。"
        elif "格式" in _err or "invalid" in low or "损坏" in _err:
            _hint = "文件不是有效的 .pow 电源计划（可能已损坏或不是 powercfg 导出的）。"
        else:
            _hint = _err[:160] or "powercfg 没有返回方案 GUID（导入未生效）"
        return {"ok": False, "guid": "", "msg": "导入失败：%s" % _hint}
    guid = m.group(1)
    # 回读验证：`powercfg -import` 返回后，系统写列表、厂商控制中心同步都可能慢半拍 ——
    # **必须重试**。只读一次就判失败会出现"明明导入成功却报失败"的假阴性。
    rec = None
    for _i in range(6):
        rec = next((x for x in _srv().cpu_plans()
                    if (x.get("guid") or "").lower() == guid.lower()), None)
        if rec is not None:
            break
        time.sleep(0.4)
    if rec is None:
        if not is_admin():
            # 非管理员下 `powercfg -import` 会"谎报成功"：rc=0 还打印 GUID，但列表里没有
            _why = ("当前不是管理员 —— powercfg 会谎报成功（返回 0 并打印 GUID，实际没导入）。"
                    "请右键程序「以管理员身份运行」后重试。")
        else:
            _names = "、".join((p.get("name") or p.get("guid")) for p in _srv().cpu_plans()[:12])
            _why = ("已重试 6 次仍未出现在列表里（当前系统计划：%s）。\n\n"
                    "常见原因：\n"
                    "① 厂商控制中心（Armoury Crate / MyASUS / 游戏加加等）接管了电源计划，"
                    "导入后立刻被改回去；\n"
                    "② 这个 .pow 的 GUID 与已有计划冲突 —— Windows 不新增、只报成功。\n\n"
                    "建议：先退出厂商控制中心再导入；仍失败就先删掉同名计划。\n\n"
                    "powercfg 原始输出：%s" % (_names, (out or "").strip()[:220]))
        return {"ok": False, "guid": guid,
                "msg": "导入后回读验证失败：%s" % _why}
    name = rec.get("name") or guid
    res = {"ok": True, "guid": guid, "name": name, "active": False,
           "msg": "已导入并回读验证：%s" % name}
    if activate:
        r = cpu_set_plan(guid)
        if r.get("ok"):
            res["active"] = True
            res["msg"] = "已导入并启用：%s" % name
        else:
            res["msg"] = "已导入（回读验证通过），但启用失败：%s" % r.get("err")
    return res


# 隐藏的 Speed Shift EPP 阈值（0=最高性能，100=最高能效）
_EPP_GUID = "36687f9e-e3a5-4dbf-b1dc-15eb381c6863"


_PROC_SUB = "SUB_PROCESSOR"


_PROC_GUIDS = {
    "min": "893dee8e-2bef-41e0-89c6-b55d0929964c",   # 处理器最小状态 %
    "max": "bc5038f7-23e0-4960-96da-33abaf5935ec",   # 处理器最大状态 %
    "epp": _EPP_GUID,                                 # EPP 能效偏好
}

# 核心停泊最小核心数（CPMINCORES）：0=允许全部停泊（最省电），100=完全不停泊。
_CPMINCORES_GUID = "0cc5b647-c1df-4637-891a-dec35c318583"

# 处理器空闲禁用（IDLEDISABLE，隐藏设置）：1=禁空闲（禁 C-State，性能优先），
# 0=允许空闲（默认省电）。GUID 见 MSDN IDLEDISABLE 文档。
_IDLEDISABLE_GUID = "5d76a2ca-e8c0-402f-a133-2158492d58ad"

# 处理器性能提升模式（PERFBOOSTMODE，隐藏设置）：控制睿频/加速激进程度。
# 0=禁用 1=启用 2=激进 3=高效启用 4=高效激进。GUID 见 MSDN PERFBOOSTMODE。
_BOOST_GUID = "be337238-0d82-4146-a960-4f3749d470c7"
_BOOST_LABELS = {0: "禁用", 1: "启用", 2: "激进", 3: "高效启用", 4: "高效激进"}

# 处理器空闲提升/降级阈值（IDLEPROMOTE / IDLEDEMOTE，隐藏设置，0-100%）。
# 调高阈值 = 更难进入深空闲（C-State）= 更快响应、更耗电（Pavise 的"更高空闲阈值"档）。
_IDLEPROMOTE_GUID = "7b224883-b3cc-4d79-819f-8374152cbe7c"
_IDLEDEMOTE_GUID = "4b92d758-5a24-4851-a470-815d78aee119"


def cpu_set_state(kind, value, guid=None):
    """设置处理器最小/最大状态(0-100)或 EPP(0-100)。

    guid 为空或为当前生效计划时：写入并立即生效（setactive 应用）；
    指定其他计划时：只写入该计划，等它被激活时才生效。
    """
    g = _PROC_GUIDS.get(kind)
    if not g:
        return {"ok": False, "err": "未知参数"}
    # ⚠️ 这里原来会先调 `_powercfg_set_hidden()` 把 EPP 从「隐藏」改成「显示」。
    #    已删除：`powercfg -setacvalueindex` 对隐藏设置照样写得进去，
    #    「隐藏」只影响经典电源对话框里的可见性，跟能不能设置无关。
    #    而那个副作用会**改到用户的生效计划**（哪怕只是想改另一个计划也会先动当前计划），
    #    用户已经因此发现「打开软件被改了电源计划」。
    #    要真正让用户能看见 EPP，应由用户自己在电源选项里勾「显示隐藏的设置」。
    scheme = guid if _is_guid(guid) else "scheme_current"
    rc1, o1 = run(["powercfg", "-setacvalueindex", scheme, _PROC_SUB,
                   g, str(int(value))], timeout=30)
    # 仅当目标是当前计划才需要 setactive 让参数立即生效；
    # 对其它计划 setactive 会把它切为当前计划，必须避免
    if scheme == "scheme_current":
        rc2, o2 = run(["powercfg", "-setactive", "scheme_current"], timeout=30)
    else:
        rc2, o2 = 0, ""
    ok = rc1 == 0 and rc2 == 0
    return {"ok": ok, "err": "" if ok else ((o1 or o2 or "").strip()[:120])}


def _acdc_parse(out, guid):
    """解析 `powercfg -q ... SUB_PROCESSOR <guid>` 输出里指定设置的 AC/DC 索引值。

    Returns:
        (ac, dc)：各为十六进制索引转成的整数；读不到为 None。
    """
    cur = None
    ac = dc = None
    for line in (out or "").splitlines():
        m = _GUID_RE.search(line)
        if m:
            cur = m.group(1).lower()
            continue
        if cur != guid:
            continue
        m2 = re.search(
            r"(?:当前交流电源设置索引|Current AC Power Setting Index)\s*:\s*(0x[0-9a-fA-F]+)",
            line)
        if m2:
            ac = int(m2.group(1), 16)
            continue
        m3 = re.search(
            r"(?:当前直流电源设置索引|Current DC Power Setting Index)\s*:\s*(0x[0-9a-fA-F]+)",
            line)
        if m3:
            dc = int(m3.group(1), 16)
    return ac, dc


def _core_parking_parse(out):
    """解析 CPMINCORES 的 AC/DC 值（薄封装，兼容旧调用）。"""
    return _acdc_parse(out, _CPMINCORES_GUID)


def core_parking_get(guid=None):
    """读取当前电源计划的核心停泊最小核心数 CPMINCORES（AC / DC 两路）。

    powercfg -q <scheme> SUB_PROCESSOR 输出里，CPMINCORES 的
    「当前交流电源设置索引 / 当前直流电源设置索引」分别对应插电与电池值。
    100 = 完全不停泊；0 = 允许系统按负载停泊核心（最省电）。
    """
    scheme = guid if _is_guid(guid) else "scheme_current"
    rc, out = run(["powercfg", "-q", scheme, _PROC_SUB], timeout=60)
    ac, dc = _core_parking_parse(out)
    if rc != 0:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "powercfg 查询失败：%s"
                       % ((out or "").strip()[:160] or "未知原因")}
    if ac is None and dc is None:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "本机未读到核心停泊设置（CPMINCORES），可能被系统隐藏"}
    return {"ok": True, "ac": ac, "dc": dc, "msg": ""}


_POWERCFG_LABELS = {
    "core_parking": "核心停泊",
    "cpu_idle": "处理器空闲（C-State）",
    "cpu_boost": "处理器加速模式",
    "cpu_idle_threshold": "处理器空闲阈值",
    "disk_idle": "硬盘空闲时间",
    "sleep_timeout": "睡眠超时（防睡眠）",
}


def _record_powercfg_undo(kind):
    """电源写操作成功后记进撤销中心（失败静默，不阻断写操作）。"""
    try:
        from services.history import record_undo
        record_undo(_POWERCFG_LABELS.get(kind, kind), "powercfg", {"kind": kind},
                    source="电源设置", detail="还原到本次修改前的值")
    except Exception:
        pass                        # 刻意静默：记账失败不阻断写操作


def core_parking_set(ac=None, dc=None):
    """写核心停泊最小核心数 CPMINCORES（0-100，100=完全不停泊）。

    Args:
        ac: 插电值（0-100）；None 表示不写这一路。
        dc: 电池值（0-100）；None 表示不写这一路。

    Returns:
        dict: ``{"ok", "ac", "dc", "backup", "msg"}``。写前把原值备份到
        ``WinToolbox_Data\\state\\core_parking_backup.json``；写后回读复核。
        ⚠️ 非管理员下 `-setacvalueindex` 可能**静默失败**（命令返回 0 但没写进去），
        所以必须回读复核，不符即判失败。
    """
    def _norm(v):
        if v is None:
            return None
        try:
            return max(0, min(100, int(v)))
        except (TypeError, ValueError):
            return None

    ac = _norm(ac)
    dc = _norm(dc)
    if ac is None and dc is None:
        return {"ok": False, "ac": None, "dc": None, "backup": "",
                "msg": "请至少填写 AC 或 DC 中的一个值（0-100）"}

    before = core_parking_get()
    backup_path = os.path.join(DATA, "core_parking_backup.json")
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(backup_path, "w", encoding="utf-8") as f:
            json.dump({"ac": before.get("ac"), "dc": before.get("dc"),
                       "ts": time.time()}, f, ensure_ascii=False)
    except OSError as e:
        return {"ok": False, "ac": before.get("ac"), "dc": before.get("dc"),
                "backup": "", "msg": "备份原值失败：%s" % e}

    errs = []
    if ac is not None:
        rc1, o1 = run(["powercfg", "-setacvalueindex", "scheme_current",
                       _PROC_SUB, _CPMINCORES_GUID, str(ac)], timeout=30)
        if rc1 != 0:
            errs.append("写 AC 失败：%s" % ((o1 or "").strip()[:120] or "powercfg 无输出"))
    if dc is not None:
        rc2, o2 = run(["powercfg", "-setdcvalueindex", "scheme_current",
                       _PROC_SUB, _CPMINCORES_GUID, str(dc)], timeout=30)
        if rc2 != 0:
            errs.append("写 DC 失败：%s" % ((o2 or "").strip()[:120] or "powercfg 无输出"))
    # 改完必须 -setactive 让参数立即生效
    rc3, o3 = run(["powercfg", "-setactive", "scheme_current"], timeout=30)
    if rc3 != 0:
        errs.append("应用计划失败：%s" % ((o3 or "").strip()[:120] or "powercfg 无输出"))

    # 回读复核：powercfg 可能「谎报成功」，只信重新读一遍的值（带少量重试）
    after = None
    for _ in range(3):
        after = core_parking_get()
        if after.get("ok"):
            break
        time.sleep(0.3)
    after = after or core_parking_get()

    def _match(want, got):
        return True if want is None else (got == want)

    if not _match(ac, after.get("ac")) or not _match(dc, after.get("dc")):
        errs.append("回读复核未通过（期望 AC %s / DC %s，实际 AC %s / DC %s）"
                    % (ac, dc, after.get("ac"), after.get("dc")))
    ok = not errs
    if ok:
        _record_powercfg_undo("core_parking")
    return {"ok": ok, "ac": after.get("ac"), "dc": after.get("dc"),
            "backup": backup_path,
            "msg": "" if ok else "；".join(errs)}


def core_parking_restore():
    """还原核心停泊参数到上次写入前的值（读 core_parking_backup.json）。

    只还原备份里有的值；原来没读到（None）则提示改用「恢复默认电源计划」。
    还原成功即清掉备份记录，避免重复还原到旧值。
    """
    backup_path = os.path.join(DATA, "core_parking_backup.json")
    if not os.path.isfile(backup_path):
        return {"ok": False, "msg": "没有核心停泊备份记录（可能从未修改过）。"}
    try:
        with open(backup_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
        ac, dc = rec.get("ac"), rec.get("dc")
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "读取备份失败：%s" % e}
    if ac is None and dc is None:
        return {"ok": False, "msg": "备份里没有可还原的值（原来未设置 CPMINCORES）。"}

    errs = []
    if ac is not None:
        rc, o = run(["powercfg", "-setacvalueindex", "scheme_current",
                     _PROC_SUB, _CPMINCORES_GUID, str(ac)], timeout=30)
        if rc != 0:
            errs.append("还原 AC 失败：%s" % ((o or "").strip()[:120] or "powercfg 无输出"))
    if dc is not None:
        rc, o = run(["powercfg", "-setdcvalueindex", "scheme_current",
                     _PROC_SUB, _CPMINCORES_GUID, str(dc)], timeout=30)
        if rc != 0:
            errs.append("还原 DC 失败：%s" % ((o or "").strip()[:120] or "powercfg 无输出"))
    run(["powercfg", "-setactive", "scheme_current"], timeout=30)

    # 回读复核：powercfg 可能谎报成功
    after = core_parking_get()

    def _match(want, got):
        return True if want is None else (got == want)

    if not _match(ac, after.get("ac")) or not _match(dc, after.get("dc")):
        errs.append("还原回读复核未通过（期望 AC %s / DC %s，实际 AC %s / DC %s）"
                    % (ac, dc, after.get("ac"), after.get("dc")))
    ok = not errs
    if ok:
        try:
            os.remove(backup_path)          # 还原成功清备份，避免下次又还原旧值
        except OSError:
            pass
    return {"ok": ok, "ac": after.get("ac"), "dc": after.get("dc"),
            "msg": "" if ok else "；".join(errs)}


def _idle_parse(out):
    """解析 IDLEDISABLE 的 AC/DC 值（薄封装，兼容旧调用）。"""
    return _acdc_parse(out, _IDLEDISABLE_GUID)


def cpu_idle_get():
    """读取当前计划「处理器空闲禁用」（IDLEDISABLE）AC/DC 两路。

    1 = 已禁空闲（禁 C-State，性能优先，更耗电）；0 = 允许空闲（默认省电）。
    IDLEDISABLE 是隐藏设置，`powercfg -q` 需指定 GUID 才显示。
    """
    rc, out = run(["powercfg", "-q", "scheme_current", _PROC_SUB,
                   _IDLEDISABLE_GUID], timeout=60)
    ac, dc = _idle_parse(out)
    if rc != 0:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "powercfg 查询失败：%s"
                       % ((out or "").strip()[:160] or "未知原因")}
    if ac is None and dc is None:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "本机未读到处理器空闲设置（IDLEDISABLE），可能被系统隐藏"}
    return {"ok": True, "ac": ac, "dc": dc, "msg": ""}


def cpu_idle_set(disable):
    """写处理器空闲 IDLEDISABLE（disable=True 禁空闲=禁 C-State）。

    写前备份原值到 ``WinToolbox_Data\\state\\cpu_idle_backup.json``，写后回读复核。
    非管理员下 `-setacvalueindex` 可能静默失败，必须回读复核。
    """
    target = 1 if disable else 0
    before = cpu_idle_get()
    backup_path = os.path.join(DATA, "cpu_idle_backup.json")
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(backup_path, "w", encoding="utf-8") as f:
            json.dump({"ac": before.get("ac"), "dc": before.get("dc"),
                       "ts": time.time()}, f, ensure_ascii=False)
    except OSError as e:
        return {"ok": False, "ac": before.get("ac"), "dc": before.get("dc"),
                "backup": "", "msg": "备份原值失败：%s" % e}

    errs = []
    rc1, o1 = run(["powercfg", "-setacvalueindex", "scheme_current",
                   _PROC_SUB, _IDLEDISABLE_GUID, str(target)], timeout=30)
    if rc1 != 0:
        errs.append("写 AC 失败：%s" % ((o1 or "").strip()[:120] or "powercfg 无输出"))
    rc2, o2 = run(["powercfg", "-setdcvalueindex", "scheme_current",
                   _PROC_SUB, _IDLEDISABLE_GUID, str(target)], timeout=30)
    if rc2 != 0:
        errs.append("写 DC 失败：%s" % ((o2 or "").strip()[:120] or "powercfg 无输出"))
    run(["powercfg", "-setactive", "scheme_current"], timeout=30)

    after = None
    for _ in range(3):
        after = cpu_idle_get()
        if after.get("ok"):
            break
        time.sleep(0.3)
    after = after or cpu_idle_get()

    def _match(want, got):
        return True if want is None else (got == want)
    if not _match(target, after.get("ac")) or not _match(target, after.get("dc")):
        errs.append("回读复核未通过（期望 AC/DC %s，实际 AC %s / DC %s）"
                    % (target, after.get("ac"), after.get("dc")))
    ok = not errs
    if ok:
        _record_powercfg_undo("cpu_idle")
    return {"ok": ok, "ac": after.get("ac"), "dc": after.get("dc"),
            "backup": backup_path, "msg": "" if ok else "；".join(errs)}


def cpu_idle_restore():
    """还原处理器空闲到上次写入前的值（读 cpu_idle_backup.json）。"""
    backup_path = os.path.join(DATA, "cpu_idle_backup.json")
    if not os.path.isfile(backup_path):
        return {"ok": False, "msg": "没有处理器空闲备份记录（可能从未修改过）。"}
    try:
        with open(backup_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
        ac, dc = rec.get("ac"), rec.get("dc")
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "读取备份失败：%s" % e}
    if ac is None and dc is None:
        return {"ok": False, "msg": "备份里没有可还原的值（原来未设置 IDLEDISABLE）。"}

    errs = []
    if ac is not None:
        rc, o = run(["powercfg", "-setacvalueindex", "scheme_current",
                     _PROC_SUB, _IDLEDISABLE_GUID, str(ac)], timeout=30)
        if rc != 0:
            errs.append("还原 AC 失败：%s" % ((o or "").strip()[:120] or "powercfg 无输出"))
    if dc is not None:
        rc, o = run(["powercfg", "-setdcvalueindex", "scheme_current",
                     _PROC_SUB, _IDLEDISABLE_GUID, str(dc)], timeout=30)
        if rc != 0:
            errs.append("还原 DC 失败：%s" % ((o or "").strip()[:120] or "powercfg 无输出"))
    run(["powercfg", "-setactive", "scheme_current"], timeout=30)

    after = cpu_idle_get()

    def _match(want, got):
        return True if want is None else (got == want)
    if not _match(ac, after.get("ac")) or not _match(dc, after.get("dc")):
        errs.append("还原回读复核未通过（期望 AC %s / DC %s，实际 AC %s / DC %s）"
                    % (ac, dc, after.get("ac"), after.get("dc")))
    ok = not errs
    if ok:
        try:
            os.remove(backup_path)
        except OSError:
            pass
    return {"ok": ok, "ac": after.get("ac"), "dc": after.get("dc"),
            "msg": "" if ok else "；".join(errs)}


def cpu_boost_get():
    """读处理器性能提升模式（PERFBOOSTMODE）AC/DC。0=禁用 1=启用 2=激进 3=高效启用 4=高效激进。"""
    rc, out = run(["powercfg", "-q", "scheme_current", _PROC_SUB,
                   _BOOST_GUID], timeout=60)
    ac, dc = _acdc_parse(out, _BOOST_GUID)
    if rc != 0:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "powercfg 查询失败：%s" % ((out or "").strip()[:160] or "未知原因")}
    if ac is None and dc is None:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "本机未读到性能提升模式（PERFBOOSTMODE），可能被系统隐藏"}
    return {"ok": True, "ac": ac, "dc": dc,
            "ac_label": _BOOST_LABELS.get(ac, "自定义 %d" % ac),
            "dc_label": _BOOST_LABELS.get(dc, "自定义 %d" % dc),
            "msg": ""}


def cpu_boost_set(ac=None, dc=None):
    """写处理器性能提升模式（0-4）。写前备份、写后回读复核、可还原。"""
    def _norm(v):
        if v is None:
            return None
        try:
            return max(0, min(4, int(v)))
        except (TypeError, ValueError):
            return None
    ac = _norm(ac)
    dc = _norm(dc)
    if ac is None and dc is None:
        return {"ok": False, "ac": None, "dc": None, "backup": "",
                "msg": "请至少选择 AC 或 DC 中的一个档位（0-4）"}
    before = cpu_boost_get()
    backup_path = os.path.join(DATA, "cpu_boost_backup.json")
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(backup_path, "w", encoding="utf-8") as f:
            json.dump({"ac": before.get("ac"), "dc": before.get("dc"),
                       "ts": time.time()}, f, ensure_ascii=False)
    except OSError as e:
        return {"ok": False, "ac": before.get("ac"), "dc": before.get("dc"),
                "backup": "", "msg": "备份原值失败：%s" % e}
    errs = []
    if ac is not None:
        rc, o = run(["powercfg", "-setacvalueindex", "scheme_current",
                     _PROC_SUB, _BOOST_GUID, str(ac)], timeout=30)
        if rc != 0:
            errs.append("写 AC 失败：%s" % ((o or "").strip()[:120] or "powercfg 无输出"))
    if dc is not None:
        rc, o = run(["powercfg", "-setdcvalueindex", "scheme_current",
                     _PROC_SUB, _BOOST_GUID, str(dc)], timeout=30)
        if rc != 0:
            errs.append("写 DC 失败：%s" % ((o or "").strip()[:120] or "powercfg 无输出"))
    run(["powercfg", "-setactive", "scheme_current"], timeout=30)
    after = cpu_boost_get()
    if ac is not None and after.get("ac") != ac:
        errs.append("回读复核未通过（期望 AC %s，实际 %s）" % (ac, after.get("ac")))
    if dc is not None and after.get("dc") != dc:
        errs.append("回读复核未通过（期望 DC %s，实际 %s）" % (dc, after.get("dc")))
    ok = not errs
    if ok:
        _record_powercfg_undo("cpu_boost")
    return {"ok": ok, "ac": after.get("ac"), "dc": after.get("dc"),
            "backup": backup_path, "msg": "" if ok else "；".join(errs)}


def cpu_boost_restore():
    """还原处理器性能提升模式到写入前的值。"""
    backup_path = os.path.join(DATA, "cpu_boost_backup.json")
    if not os.path.isfile(backup_path):
        return {"ok": False, "msg": "没有性能提升模式备份记录（可能从未修改过）。"}
    try:
        with open(backup_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
        ac, dc = rec.get("ac"), rec.get("dc")
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "读取备份失败：%s" % e}
    if ac is None and dc is None:
        return {"ok": False, "msg": "备份里没有可还原的值（原来未设置 PERFBOOSTMODE）。"}
    errs = []
    if ac is not None:
        rc, o = run(["powercfg", "-setacvalueindex", "scheme_current",
                     _PROC_SUB, _BOOST_GUID, str(ac)], timeout=30)
        if rc != 0:
            errs.append("还原 AC 失败：%s" % ((o or "").strip()[:120] or "powercfg 无输出"))
    if dc is not None:
        rc, o = run(["powercfg", "-setdcvalueindex", "scheme_current",
                     _PROC_SUB, _BOOST_GUID, str(dc)], timeout=30)
        if rc != 0:
            errs.append("还原 DC 失败：%s" % ((o or "").strip()[:120] or "powercfg 无输出"))
    run(["powercfg", "-setactive", "scheme_current"], timeout=30)
    after = cpu_boost_get()
    if (ac is not None and after.get("ac") != ac) or \
            (dc is not None and after.get("dc") != dc):
        errs.append("还原回读复核未通过")
    ok = not errs
    if ok:
        try:
            os.remove(backup_path)
        except OSError:
            pass
    return {"ok": ok, "ac": after.get("ac"), "dc": after.get("dc"),
            "msg": "" if ok else "；".join(errs)}


def cpu_idle_threshold_get():
    """读处理器空闲提升/降级阈值（IDLEPROMOTE / IDLEDEMOTE，0-100%）。

    Returns: {"ok", "promote", "demote"}（各为 AC 值；DC 通常同源，这里只取 AC 作展示）。
    """
    rc, out = run(["powercfg", "-q", "scheme_current", _PROC_SUB,
                   _IDLEPROMOTE_GUID], timeout=60)
    promote_ac, _ = _acdc_parse(out, _IDLEPROMOTE_GUID)
    rc2, out2 = run(["powercfg", "-q", "scheme_current", _PROC_SUB,
                     _IDLEDEMOTE_GUID], timeout=60)
    demote_ac, _ = _acdc_parse(out2, _IDLEDEMOTE_GUID)
    if rc != 0 or rc2 != 0:
        return {"ok": False, "promote": None, "demote": None,
                "msg": "powercfg 查询失败"}
    if promote_ac is None and demote_ac is None:
        return {"ok": False, "promote": None, "demote": None,
                "msg": "本机未读到空闲阈值（IDLEPROMOTE/IDLEDEMOTE），可能被系统隐藏"}
    return {"ok": True, "promote": promote_ac, "demote": demote_ac, "msg": ""}


def cpu_idle_threshold_set(promote=None, demote=None):
    """写处理器空闲提升/降级阈值（0-100%）。写前备份、回读复核、可还原。

    调高 promote/demote = 更难进入深空闲 = 更快响应、更耗电（"更高空闲阈值"档）。
    """
    def _norm(v):
        if v is None:
            return None
        try:
            return max(0, min(100, int(v)))
        except (TypeError, ValueError):
            return None
    promote = _norm(promote)
    demote = _norm(demote)
    if promote is None and demote is None:
        return {"ok": False, "msg": "请至少提供一个阈值（0-100）"}
    before = cpu_idle_threshold_get()
    backup_path = os.path.join(DATA, "cpu_idle_threshold_backup.json")
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(backup_path, "w", encoding="utf-8") as f:
            json.dump({"promote": before.get("promote"), "demote": before.get("demote"),
                       "ts": time.time()}, f, ensure_ascii=False)
    except OSError as e:
        return {"ok": False, "msg": "备份原值失败：%s" % e}
    errs = []
    for guid, val in ((_IDLEPROMOTE_GUID, promote), (_IDLEDEMOTE_GUID, demote)):
        if val is None:
            continue
        rc, o = run(["powercfg", "-setacvalueindex", "scheme_current",
                     _PROC_SUB, guid, str(val)], timeout=30)
        if rc != 0:
            errs.append("写 %s 失败：%s" % (guid[:8], (o or "").strip()[:120] or "无输出"))
        rc, o = run(["powercfg", "-setdcvalueindex", "scheme_current",
                     _PROC_SUB, guid, str(val)], timeout=30)
        if rc != 0:
            errs.append("写 %s(DC) 失败：%s" % (guid[:8], (o or "").strip()[:120] or "无输出"))
    run(["powercfg", "-setactive", "scheme_current"], timeout=30)
    after = cpu_idle_threshold_get()
    if promote is not None and after.get("promote") != promote:
        errs.append("回读复核未通过（期望 promote %s，实际 %s）" % (promote, after.get("promote")))
    if demote is not None and after.get("demote") != demote:
        errs.append("回读复核未通过（期望 demote %s，实际 %s）" % (demote, after.get("demote")))
    ok = not errs
    if ok:
        _record_powercfg_undo("cpu_idle_threshold")
    return {"ok": ok, "promote": after.get("promote"), "demote": after.get("demote"),
            "msg": "" if ok else "；".join(errs)}


def cpu_idle_threshold_restore():
    """还原处理器空闲阈值到写入前的值。"""
    backup_path = os.path.join(DATA, "cpu_idle_threshold_backup.json")
    if not os.path.isfile(backup_path):
        return {"ok": False, "msg": "没有空闲阈值备份记录（可能从未修改过）。"}
    try:
        with open(backup_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
        promote, demote = rec.get("promote"), rec.get("demote")
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "读取备份失败：%s" % e}
    if promote is None and demote is None:
        return {"ok": False, "msg": "备份里没有可还原的值（原来未设置空闲阈值）。"}
    errs = []
    for guid, val in ((_IDLEPROMOTE_GUID, promote), (_IDLEDEMOTE_GUID, demote)):
        if val is None:
            continue
        rc, o = run(["powercfg", "-setacvalueindex", "scheme_current",
                     _PROC_SUB, guid, str(val)], timeout=30)
        if rc != 0:
            errs.append("还原 %s 失败：%s" % (guid[:8], (o or "").strip()[:120] or "无输出"))
        rc, o = run(["powercfg", "-setdcvalueindex", "scheme_current",
                     _PROC_SUB, guid, str(val)], timeout=30)
        if rc != 0:
            errs.append("还原 %s(DC) 失败：%s" % (guid[:8], (o or "").strip()[:120] or "无输出"))
    run(["powercfg", "-setactive", "scheme_current"], timeout=30)
    ok = not errs
    if ok:
        try:
            os.remove(backup_path)
        except OSError:
            pass
    return {"ok": ok, "promote": promote, "demote": demote, "msg": "" if ok else "；".join(errs)}


# ---- 硬盘空闲超时（SUB_DISK DISKIDLE）----
_DISK_SUB = "SUB_DISK"
_DISKIDLE_GUID = "6738e2c4-e8a5-4a42-b16a-e040e769756e"


def _disk_idle_parse(out):
    """解析 powercfg -q scheme SUB_DISK 里的 DISKIDLE AC/DC 值（秒）。"""
    cur = None
    ac = dc = None
    for line in (out or "").splitlines():
        m = _GUID_RE.search(line)
        if m:
            cur = m.group(1).lower()
            continue
        if cur != _DISKIDLE_GUID:
            continue
        m2 = re.search(r"(?:当前交流电源设置索引|Current AC Power Setting Index)"
                       r"\s*:\s*(0x[0-9a-fA-F]+)", line)
        if m2:
            ac = int(m2.group(1), 16)
            continue
        m3 = re.search(r"(?:当前直流电源设置索引|Current DC Power Setting Index)"
                       r"\s*:\s*(0x[0-9a-fA-F]+)", line)
        if m3:
            dc = int(m3.group(1), 16)
    return ac, dc


def disk_idle_get():
    """读硬盘空闲超时 DISKIDLE（AC/DC，秒，0=从不关闭）。"""
    rc, out = run(["powercfg", "-q", "scheme_current", _DISK_SUB], timeout=60)
    ac, dc = _disk_idle_parse(out)
    if rc != 0:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "powercfg 查询失败：%s" % ((out or "").strip()[:160] or "未知")}
    if ac is None and dc is None:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "本机未读到硬盘空闲设置（DISKIDLE），可能被系统隐藏"}
    return {"ok": True, "ac": ac, "dc": dc, "msg": ""}


def disk_idle_set(ac_sec=None, dc_sec=None):
    """写硬盘空闲超时 DISKIDLE（秒，0=从不）。写前备份 + 回读复核。"""
    def _norm(v):
        if v is None:
            return None
        try:
            return max(0, int(v))
        except (TypeError, ValueError):
            return None
    ac = _norm(ac_sec)
    dc = _norm(dc_sec)
    if ac is None and dc is None:
        return {"ok": False, "msg": "请至少提供一个值（秒，0=从不）"}
    before = disk_idle_get()
    backup_path = os.path.join(DATA, "disk_idle_backup.json")
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(backup_path, "w", encoding="utf-8") as f:
            json.dump({"ac": before.get("ac"), "dc": before.get("dc"),
                       "ts": time.time()}, f, ensure_ascii=False)
    except OSError as e:
        return {"ok": False, "msg": "备份原值失败：%s" % e}
    errs = []
    if ac is not None:
        rc, o = run(["powercfg", "-setacvalueindex", "scheme_current",
                     _DISK_SUB, _DISKIDLE_GUID, str(ac)], timeout=30)
        if rc != 0:
            errs.append("写 AC 失败：%s" % ((o or "").strip()[:120] or "无输出"))
    if dc is not None:
        rc, o = run(["powercfg", "-setdcvalueindex", "scheme_current",
                     _DISK_SUB, _DISKIDLE_GUID, str(dc)], timeout=30)
        if rc != 0:
            errs.append("写 DC 失败：%s" % ((o or "").strip()[:120] or "无输出"))
    run(["powercfg", "-setactive", "scheme_current"], timeout=30)
    after = disk_idle_get()

    def _match(want, got):
        return True if want is None else (got == want)

    if not _match(ac, after.get("ac")) or not _match(dc, after.get("dc")):
        errs.append("回读复核未通过（期望 AC %s / DC %s，实际 AC %s / DC %s）"
                    % (ac, dc, after.get("ac"), after.get("dc")))
    ok = not errs
    if ok:
        _record_powercfg_undo("disk_idle")
    return {"ok": ok, "ac": after.get("ac"), "dc": after.get("dc"),
            "msg": "" if ok else "；".join(errs)}


def disk_idle_restore():
    """还原硬盘空闲超时到上次写入前的值。"""
    backup_path = os.path.join(DATA, "disk_idle_backup.json")
    if not os.path.isfile(backup_path):
        return {"ok": False, "msg": "没有硬盘空闲备份记录（可能从未修改过）。"}
    try:
        with open(backup_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
        ac, dc = rec.get("ac"), rec.get("dc")
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "读取备份失败：%s" % e}
    if ac is None and dc is None:
        return {"ok": False, "msg": "备份里没有可还原的值。"}
    errs = []
    if ac is not None:
        rc, o = run(["powercfg", "-setacvalueindex", "scheme_current",
                     _DISK_SUB, _DISKIDLE_GUID, str(ac)], timeout=30)
        if rc != 0:
            errs.append("还原 AC 失败：%s" % ((o or "").strip()[:120] or "无输出"))
    if dc is not None:
        rc, o = run(["powercfg", "-setdcvalueindex", "scheme_current",
                     _DISK_SUB, _DISKIDLE_GUID, str(dc)], timeout=30)
        if rc != 0:
            errs.append("还原 DC 失败：%s" % ((o or "").strip()[:120] or "无输出"))
    run(["powercfg", "-setactive", "scheme_current"], timeout=30)
    after = disk_idle_get()

    def _match(want, got):
        return True if want is None else (got == want)

    if not _match(ac, after.get("ac")) or not _match(dc, after.get("dc")):
        errs.append("还原回读复核未通过")
    ok = not errs
    if ok:
        try:
            os.remove(backup_path)
        except OSError:
            pass
    return {"ok": ok, "ac": after.get("ac"), "dc": after.get("dc"),
            "msg": "" if ok else "；".join(errs)}


_SLEEP_SUB = "SUB_SLEEP"
_STANDBYIDLE_GUID = "29f6c1db-86da-48c5-9fdb-f2b67b1f44da"


def sleep_timeout_get():
    """读当前计划的睡眠超时（STANDBYIDLE）AC/DC，单位秒（0=从不）。"""
    rc, out = run(["powercfg", "-q", "scheme_current", _SLEEP_SUB,
                   _STANDBYIDLE_GUID], timeout=60)
    ac, dc = _acdc_parse(out, _STANDBYIDLE_GUID)
    if rc != 0:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "powercfg 查询失败：%s"
                       % ((out or "").strip()[:160] or "未知原因")}
    if ac is None and dc is None:
        return {"ok": False, "ac": None, "dc": None,
                "msg": "本机未读到睡眠超时设置（STANDBYIDLE）"}
    return {"ok": True, "ac": ac, "dc": dc, "msg": ""}


def sleep_timeout_set(ac_minutes=0, dc_minutes=0):
    """写睡眠超时（分钟，0=从不）。写前备份、回读复核、可还原。

    ⚠️ `powercfg -change -standby-timeout-*` 的单位是**分钟**，而 `-q` 读出来是
    **秒**，回读复核要换算（写 0 分钟 = 读 0 秒 = 从不睡眠）。
    """
    try:
        ac_minutes = int(ac_minutes)
        dc_minutes = int(dc_minutes)
    except (TypeError, ValueError):
        return {"ok": False, "msg": "睡眠超时值非法"}
    if ac_minutes < 0 or dc_minutes < 0:
        return {"ok": False, "msg": "睡眠超时不能为负"}
    before = sleep_timeout_get()
    backup_path = os.path.join(DATA, "sleep_timeout_backup.json")
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(backup_path, "w", encoding="utf-8") as f:
            json.dump({"ac": before.get("ac"), "dc": before.get("dc"),
                       "ts": time.time()}, f, ensure_ascii=False)
    except OSError as e:
        return {"ok": False, "msg": "备份原值失败：%s" % e}
    errs = []
    rc1, o1 = run(["powercfg", "-change", "-standby-timeout-ac",
                   str(ac_minutes)], timeout=30)
    if rc1 != 0:
        errs.append("写 AC 失败：%s" % ((o1 or "").strip()[:120] or "无输出"))
    rc2, o2 = run(["powercfg", "-change", "-standby-timeout-dc",
                   str(dc_minutes)], timeout=30)
    if rc2 != 0:
        errs.append("写 DC 失败：%s" % ((o2 or "").strip()[:120] or "无输出"))
    after = sleep_timeout_get()
    want_ac, want_dc = ac_minutes * 60, dc_minutes * 60
    if after.get("ac") != want_ac:
        errs.append("回读复核未通过（期望 AC %s 秒，实际 %s）" % (want_ac, after.get("ac")))
    if after.get("dc") != want_dc:
        errs.append("回读复核未通过（期望 DC %s 秒，实际 %s）" % (want_dc, after.get("dc")))
    ok = not errs
    if ok:
        _record_powercfg_undo("sleep_timeout")
    return {"ok": ok, "ac": after.get("ac"), "dc": after.get("dc"),
            "backup": backup_path, "msg": "" if ok else "；".join(errs)}


def sleep_timeout_restore():
    """还原睡眠超时到写入前的值。"""
    backup_path = os.path.join(DATA, "sleep_timeout_backup.json")
    if not os.path.isfile(backup_path):
        return {"ok": False, "msg": "没有睡眠超时备份记录（可能从未修改过）。"}
    try:
        with open(backup_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
        ac, dc = rec.get("ac"), rec.get("dc")
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "读取备份失败：%s" % e}
    if ac is None and dc is None:
        return {"ok": False, "msg": "备份里没有可还原的值。"}
    errs = []
    if ac is not None:
        rc, o = run(["powercfg", "-change", "-standby-timeout-ac",
                     str(int(round(ac / 60.0)))], timeout=30)
        if rc != 0:
            errs.append("还原 AC 失败：%s" % ((o or "").strip()[:120] or "无输出"))
    if dc is not None:
        rc, o = run(["powercfg", "-change", "-standby-timeout-dc",
                     str(int(round(dc / 60.0)))], timeout=30)
        if rc != 0:
            errs.append("还原 DC 失败：%s" % ((o or "").strip()[:120] or "无输出"))
    ok = not errs
    if ok:
        try:
            os.remove(backup_path)
        except OSError:
            pass
    return {"ok": ok, "ac": ac, "dc": dc, "msg": "" if ok else "；".join(errs)}


def set_process_affinity(pid, target):
    """把进程绑定到 P 核 / E 核 / 全部核心 / 仅物理核。target: 'P' | 'E' | 'ALL' | 'PHYS'。

    ⚠️ 非混合架构（AMD 全大核、老 Intel）上 P 核与 E 核没有区分：
    旧版按「P」会报"该组核心为空"，而按「E」会拿到**全部核心** ——
    用户以为限定在小核，其实一点没限。所以这里先判架构，分不清就直接拒绝。

    'PHYS' = 仅物理核：每个物理核只绑第一个逻辑核，避开 SMT 超线程兄弟核
    （很多游戏绑满 SMT 兄弟反而更慢，只绑物理核更稳）。
    """
    topo = _srv().cpu_topology()
    if not topo:
        return {"ok": False, "err": "无法读取 CPU 拓扑"}
    mixed = bool(topo.get("p_logicals")) and bool(topo.get("e_logicals"))
    if target in ("P", "E") and not mixed:
        return {"ok": False,
                "err": "本机不是大小核混合架构（没有 P/E 核之分），请改用「全核」。"}
    if target == "P":
        logicals = topo["p_logicals"]
    elif target == "E":
        logicals = topo["e_logicals"]
    elif target == "PHYS":
        logicals = [c["logicals"][0] for c in topo.get("cores", [])
                    if c.get("logicals")]
    elif target == "CCD0":
        ccds = _srv().cpu_ccds()
        if len(ccds) < 2:
            return {"ok": False,
                    "err": "本机只有一个 CCD（无跨 CCD 延迟问题），无需绑定。"}
        logicals = ccds[0]["logicals"]
    else:
        logicals = list(range(topo["logical"]))
    if not logicals:
        return {"ok": False, "err": "该组核心为空（本机可能没有大小核）"}
    mask = cores_to_mask(logicals)          # 复用：自动丢弃 ≥64 的核
    if not mask:
        return {"ok": False, "err": "亲和掩码为空（逻辑核编号都 ≥64，暂不支持）"}
    # 统一走 _open_process（内部会启用 SeDebugPrivilege 重试）——
    # 就地 WinDLL() 会让 64 位句柄被截断，别在这里重开。
    k32, h = _open_process(pid)
    if not h:
        return {"ok": False,
                "err": "无法打开该进程（受系统保护或已退出）。"
                       "系统服务 / 驱动宿主进程无法绑定，请选择普通应用进程。"}
    try:
        if not k32.SetProcessAffinityMask(ctypes.c_void_p(h),
                                          ctypes.c_size_t(mask)):
            return {"ok": False, "err": "SetProcessAffinityMask 失败"}
        return {"ok": True, "mask": mask}
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


def set_process_affinity_cores(pid, cores, strong=False):
    """把进程绑定到**指定核心集合**（逻辑核号从 0 起）。
    """
    mask = cores_to_mask(cores)
    if mask == 0:
        return {"ok": False, "err": "请至少选择一个核心"}
    k32, h = _open_process(pid)
    if not h:
        return {"ok": False,
                "err": "无法打开该进程（受系统保护或已退出）。"
                       "系统服务 / 驱动宿主进程无法绑定，请选择普通应用进程。"}
    try:
        if not k32.SetProcessAffinityMask(ctypes.c_void_p(h), ctypes.c_size_t(mask)):
            return {"ok": False, "err": "SetProcessAffinityMask 失败"}
        threads = failed = 0
        if strong:
            for tid in _srv()._thread_ids(pid):
                th = k32.OpenThread(_THREAD_SET_INFORMATION | _THREAD_QUERY_INFORMATION,
                                    False, tid)
                if not th:
                    failed += 1
                    continue
                try:
                    if k32.SetThreadAffinityMask(ctypes.c_void_p(th),
                                                 ctypes.c_size_t(mask)):
                        threads += 1
                    else:
                        failed += 1
                finally:
                    k32.CloseHandle(ctypes.c_void_p(th))
        return {"ok": True, "mask": mask,
                "cores": sorted({int(c) for c in cores}),
                "threads": threads, "failed": failed}
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


def restore_process_affinity(pid):
    """恢复进程到全部逻辑核心（清掉自定义亲和）。"""
    n = int((_srv().cpu_topology() or {}).get("logical") or 1)
    return set_process_affinity_cores(pid, list(range(min(n, 64))))


def detect_busy_thread(pid, sample_ms=500):
    """检测进程中最忙的线程（两次采样 GetThreadTimes，找 CPU 占用最高者）。

    游戏进程里 CPU 占用最高的线程通常是渲染线程。返回
    ``{"ok", "tid", "busy_pct", "threads"}``。只读检测，不做任何修改。
    """
    k32, _h = _open_process(pid)
    tids = _srv()._thread_ids(pid)
    if not tids:
        return {"ok": False, "err": "该进程没有可枚举的线程"}
    k32.GetThreadTimes.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.FILETIME),
                                   ctypes.POINTER(wt.FILETIME),
                                   ctypes.POINTER(wt.FILETIME),
                                   ctypes.POINTER(wt.FILETIME)]
    k32.GetThreadTimes.restype = wt.BOOL
    k32.OpenThread.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.OpenThread.restype = ctypes.c_void_p

    def _sample():
        out = {}
        for tid in tids:
            th = k32.OpenThread(_THREAD_QUERY_INFORMATION, False, int(tid))
            if not th:
                continue
            try:
                cr = wt.FILETIME(); ex = wt.FILETIME()
                kt = wt.FILETIME(); ut = wt.FILETIME()
                if k32.GetThreadTimes(ctypes.c_void_p(th), ctypes.byref(cr),
                                      ctypes.byref(ex), ctypes.byref(kt),
                                      ctypes.byref(ut)):
                    k = (kt.dwHighDateTime << 32) | kt.dwLowDateTime
                    u = (ut.dwHighDateTime << 32) | ut.dwLowDateTime
                    out[int(tid)] = k + u
            except Exception:
                pass
            finally:
                k32.CloseHandle(ctypes.c_void_p(th))
        return out

    a = _sample()
    time.sleep(max(0.1, sample_ms / 1000.0))
    b = _sample()
    best_tid, best_pct = None, 0.0
    for tid in tids:
        delta = b.get(tid, 0) - a.get(tid, 0)
        # 100ns 单位：1ms = 10000 个 100ns；pct = delta / (sample_ms*10000) * 100
        pct = delta / float(sample_ms * 10000) * 100.0
        if pct > best_pct:
            best_tid, best_pct = tid, pct
    if best_tid is None:
        return {"ok": False, "err": "读不到线程 CPU 时间（线程可能已退出）"}
    return {"ok": True, "tid": best_tid, "busy_pct": round(best_pct, 1),
            "threads": len(tids)}


def set_thread_affinity(tid, cores):
    """把单个线程绑定到指定核心集合（逻辑核号从 0 起）。"""
    mask = cores_to_mask(cores)
    if mask == 0:
        return {"ok": False, "err": "请至少选择一个核心"}
    k32, _h = _open_process(0)
    k32.OpenThread.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.OpenThread.restype = ctypes.c_void_p
    k32.SetThreadAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    k32.SetThreadAffinityMask.restype = ctypes.c_size_t
    th = k32.OpenThread(_THREAD_SET_INFORMATION | _THREAD_QUERY_INFORMATION,
                        False, int(tid))
    if not th:
        return {"ok": False, "err": "OpenThread 失败（线程可能已退出或权限不足）"}
    try:
        if not k32.SetThreadAffinityMask(ctypes.c_void_p(th), ctypes.c_size_t(mask)):
            return {"ok": False, "err": "SetThreadAffinityMask 失败"}
        return {"ok": True, "tid": int(tid),
                "cores": sorted({int(c) for c in cores})}
    finally:
        k32.CloseHandle(ctypes.c_void_p(th))


def set_process_memory_priority(pid, level):
    """设置进程内存优先级（0..5，Win8+ 的 SetProcessInformation）。"""
    try:
        level = max(0, min(5, int(level)))
    except Exception:
        return {"ok": False, "err": "优先级取值 0..5"}

    class MEMORY_PRIORITY_INFORMATION(ctypes.Structure):
        _fields_ = [("MemoryPriority", wt.ULONG)]

    k32, h = _open_process(pid)
    if not h:
        return {"ok": False,
                "err": "无法打开该进程（受系统保护或已退出），请选择普通应用进程。"}
    try:
        info = MEMORY_PRIORITY_INFORMATION(level)
        r = k32.SetProcessInformation(ctypes.c_void_p(h), 0,
                                      ctypes.byref(info), ctypes.sizeof(info))
        return {"ok": bool(r), "level": level,
                "err": "" if r else "SetProcessInformation 失败"}
    except Exception as e:
        return {"ok": False, "err": str(e)}
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


def set_process_io_priority(pid, level):
    """设置进程 IO 优先级（0..4，NtSetInformationProcess 的 ProcessIoPriority=33）。"""
    try:
        level = max(0, min(4, int(level)))
    except Exception:
        return {"ok": False, "err": "优先级取值 0..4"}
    try:
        ntdll = ctypes.WinDLL("ntdll")
        k32, h = _open_process(pid)
        if not h:
            return {"ok": False,
                    "err": "无法打开该进程（受系统保护或已退出），请选择普通应用进程。"}
        try:
            prio = wt.ULONG(level)
            st = ntdll.NtSetInformationProcess(ctypes.c_void_p(h), 33,
                                               ctypes.byref(prio),
                                               ctypes.sizeof(prio))
            return {"ok": st == 0, "level": level,
                    "err": "" if st == 0 else "NtSetInformationProcess 0x%x"
                    % (st & 0xFFFFFFFF)}
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    except Exception as e:
        return {"ok": False, "err": str(e)}


def release_working_set(pid=None):
    """释放进程工作集（pid=None → 当前进程）。等价于 LaoYing 的 ReleaseHiddenWorkingSet。"""
    try:
        psapi = ctypes.WinDLL("psapi")
        psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
        psapi.EmptyWorkingSet.restype = wt.BOOL
        if pid is None:
            h = _k32.GetCurrentProcess()
            close = False
            k32 = _k32
        else:
            k32, h = _open_process(pid, _PROCESS_QUERY_INFORMATION | _PROCESS_SET_QUOTA)
            close = True
        if not h:
            return {"ok": False,
                    "err": "无法打开该进程（受系统保护或已退出），请选择普通应用进程。"}
        try:
            r = psapi.EmptyWorkingSet(h)
            return {"ok": bool(r), "err": "" if r else "EmptyWorkingSet 失败"}
        finally:
            if close:
                k32.CloseHandle(h)
    except Exception as e:
        return {"ok": False, "err": str(e)}


def release_working_set_all(limit=4000, protect=True):
    """释放所有可访问进程的工作集。

    保护（protect=True 默认开，保证"正在用的东西不受影响"）—— 以下进程只跳过、不报错：
      · 本程序自身：释放自己会让界面卡一下
      · 前台窗口进程：用户正在打字/操作的那个
      · 系统关键进程（_RM_CRITICAL）：smss/csrss/wininit/winlogon/services/lsass/svchost/dwm
      · 占用 < 8MB 的小进程：省不出内存，纯增加一次读盘
    这些计入 protected，不计入 skipped（skipped 只表示"想释放但权限不够"）。
    """
    me = os.getpid()
    fg = _srv()._foreground_pid() if protect else 0
    done = skipped = protected = 0
    for p in _srv().list_processes(limit=limit):
        pid = p.get("pid")
        if not pid:
            continue
        if protect:
            if pid == me:
                protected += 1
                continue
            if fg and pid == fg:
                protected += 1
                continue
            if is_protected(p.get("name")) or (p.get("name") or "").lower() in _RM_CRITICAL:
                protected += 1
                continue
            if (p.get("mem") or 0) < 8 * 1024 * 1024:
                protected += 1
                continue
        if release_working_set(pid).get("ok"):
            done += 1
        else:
            skipped += 1
    return {"ok": True, "done": done, "skipped": skipped,
            "protected": protected}


def power_action(action):
    """定时关机/重启/睡眠的动作触发。

    action in {'shutdown','restart','sleep'}：
    shutdown → `shutdown /s /t 0`；restart → `shutdown /r /t 0`；
    sleep → 直接 ctypes 调 `powrprof.SetSuspendState(FALSE,FALSE,FALSE)`（强制睡眠）。

    ⚠️ 睡眠必须用 SetSuspendState 且第一参数 Hibernate=FALSE：
    `rundll32 powrprof.dll,SetSuspendState` 在系统启用了休眠时（笔记本默认常开）
    会**休眠优先**，用户点「睡眠」实际变成「休眠」，醒来慢且写盘。返回 {ok, msg}。
    """
    try:
        if action == "shutdown":
            rc, out = run(["shutdown", "/s", "/t", "0"], timeout=15)
            return {"ok": rc == 0,
                    "msg": "已触发" if rc == 0
                    else "执行失败：%s" % (out or "").strip()[:160]}
        if action == "restart":
            rc, out = run(["shutdown", "/r", "/t", "0"], timeout=15)
            return {"ok": rc == 0,
                    "msg": "已触发" if rc == 0
                    else "执行失败：%s" % (out or "").strip()[:160]}
        if action == "sleep":
            # SetSuspendState(Hibernate, ForceCritical, DisableWakeEvent)
            # Hibernate=FALSE → 挂起到内存（睡眠）；ForceCritical=FALSE 允许应用否决。
            _powrprof = ctypes.WinDLL("powrprof.dll")
            _powrprof.SetSuspendState.restype = wt.BOOL
            _powrprof.SetSuspendState.argtypes = [wt.BOOL, wt.BOOL, wt.BOOL]
            ok = bool(_powrprof.SetSuspendState(False, False, False))
            return {"ok": ok, "msg": "已触发" if ok else "SetSuspendState 调用失败"}
        return {"ok": False, "msg": "未知动作：%s" % action}
    except Exception as e:
        return {"ok": False, "msg": "%s: %s" % (type(e).__name__, e)}


def power_cancel():
    """`shutdown /a` 中止关机/重启（幂等兜底）。返回 {ok, msg}。

    睡眠/休眠无系统级取消，只能靠程序在触发前拦截不真正调用 —— 该语义由页面写清。
    """
    try:
        rc, out = run(["shutdown", "/a"], timeout=15)
        # 没有挂起的关机时 /a 返回非 0，属正常幂等；命令本身没抛异常即可。
        return {"ok": True, "msg": "已发送取消指令（若系统里有其它挂起的关机也会一并中止）"}
    except Exception as e:
        return {"ok": False, "msg": "%s: %s" % (type(e).__name__, e)}


