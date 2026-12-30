# -*- coding: utf-8 -*-
"""反作弊组件（游戏反作弊服务 / 内核驱动）的查看、停用与还原。

设计思路参考（只借鉴公开思路，未复制代码）：
  * littlewod/anticheat-switchboard（MIT）：只用 Windows SCM 标准接口
    （sc stop / sc config），不删文件、不碰驱动、不绕过自保护；改动前把原始
    启动类型、延迟自动启动、运行状态、显示名与镜像路径记入自有记录，还原时
    按记录恢复并回读确认；引导 / 系统启动组件（Start 0/1）只读展示；服务被
    卸载或镜像路径变化时拒绝套用旧记录。
  * lsxll666/AntiCheatToggle、Vudgekek/NoMoreVanguard 等：服务 / 驱动名单核对
    （ACE / 完美世界 / EAC / BattlEye / Vanguard / FACEIT 等）。
  * FeiLingshu/TX-AntiCheatEngine-LimitTool（BSD-3-Clause）提醒：对反作弊
    「限速 / 改优先级」会被腾讯 ACE 判为修改客户端并触发封禁 —— 所以本模块
    不做降权 / 限速 / 注入，只做标准的「停止 + 禁止启动」并可逆。

不做：不删服务、不删文件、不改驱动、不注入、不绕过自保护；也不改
Hyper-V / VBS / 安全启动 / 驱动签名策略。
"""
import json
import os
import re
import time

try:
    import winreg
except ImportError:
    winreg = None

from services._win import DATA, is_admin, run
from services.software import service_state
from services.sysctl import disabled_record_add, disabled_record_del


SNAP_FILE = os.path.join(DATA, "anticheat_snapshot.json")

# 身份核验：厂商 → 预期签名者关键字（小写子串匹配，宽松覆盖各家证书 CN 写法）。
# 名字可以撞，签名者撞不了 —— 只有「文件存在 + 有效签名 + 签名者匹配」才允许
# 一键停用；其余标「身份未核验」仅查看（思路来自 anticheat-switchboard）。
VENDOR_SIGNERS = {
    "腾讯 ACE": ("tencent", "腾讯", "anticheatexpert", "aceville"),
    "完美世界": ("perfect world", "perfectworld", "wanmei", "wmgp",
                "完美世界", "征奇"),
    "Easy Anti-Cheat": ("epic games", "easy anti-cheat", "easyanticheat"),
    "BattlEye": ("battleye", "bastian heppe"),
    "Riot Vanguard": ("riot games",),
    "FACEIT": ("faceit", "turtle entertainment", "esl gaming"),
    "miHoYo": ("mihoyo", "cognosphere", "米哈游"),
    "nProtect": ("inca internet", "nprotect", "ahnlab"),
    "XignCode": ("wellbia",),
    "PunkBuster": ("even balance", "punkbuster"),
}

# 与组件配套的常驻用户态进程（停用后可选一并结束；按进程名精确匹配）
EXTRA_PROCS = {
    "腾讯 ACE": ("SGuard64.exe", "SGuardSvc64.exe"),
    "Riot Vanguard": ("vgtray.exe",),
    "完美世界": ("WmgpOptimizer.exe",),
}

# 内置名单：按精确服务名识别（大小写不敏感），扫不到的项不显示。
# kind 由注册表 Type / Start 动态判定；desc 是给用户看的一句话。
CATALOG = (
    # ---- 腾讯 ACE（AntiCheatExpert）----
    {"name": "AntiCheatExpert Service", "vendor": "腾讯 ACE",
     "desc": "ACE 用户态服务（SGuardSvc64.exe 的控制服务）"},
    {"name": "AntiCheatExpert Protection", "vendor": "腾讯 ACE",
     "desc": "ACE 用户态反作弊组件"},
    {"name": "ACE-BASE", "vendor": "腾讯 ACE", "desc": "ACE 内核驱动（基础）"},
    {"name": "ACE-GAME", "vendor": "腾讯 ACE", "desc": "ACE 内核驱动（游戏内）"},
    {"name": "ACE-BOOT", "vendor": "腾讯 ACE", "desc": "ACE 引导驱动（开机最先加载）"},
    {"name": "ACE-ADVT", "vendor": "腾讯 ACE", "desc": "ACE 相关组件"},
    # ---- 完美世界竞技平台（PAC）----
    {"name": "MessageTransfer", "vendor": "完美世界", "desc": "完美平台反作弊文件过滤驱动（会拦 VirtualBox 等虚拟机）"},
    {"name": "PWAService", "vendor": "完美世界", "desc": "完美世界竞技平台服务"},
    {"name": "PerfectWorldAntiCheat", "vendor": "完美世界", "desc": "完美世界反作弊组件"},
    {"name": "PAC", "vendor": "完美世界", "desc": "完美世界竞技平台反作弊组件"},
    # ---- Easy Anti-Cheat（Epic）----
    {"name": "EasyAntiCheat", "vendor": "Easy Anti-Cheat", "desc": "EAC 反作弊服务"},
    {"name": "EasyAntiCheat_EOS", "vendor": "Easy Anti-Cheat", "desc": "EAC 服务（Epic Online Services 版）"},
    # ---- BattlEye ----
    {"name": "BEService", "vendor": "BattlEye", "desc": "BattlEye 用户态服务"},
    {"name": "BEDaisy", "vendor": "BattlEye", "desc": "BattlEye 内核驱动"},
    # ---- Riot Vanguard ----
    {"name": "vgc", "vendor": "Riot Vanguard", "desc": "Vanguard 用户态服务"},
    {"name": "vgk", "vendor": "Riot Vanguard", "desc": "Vanguard 内核驱动（开机加载）"},
    # ---- FACEIT ----
    {"name": "FACEITService", "vendor": "FACEIT", "desc": "FACEIT 反作弊服务"},
    {"name": "FACEIT", "vendor": "FACEIT", "desc": "FACEIT 反作弊组件"},
    # ---- 米哈游 mhyprot ----
    {"name": "mhyprot2", "vendor": "miHoYo", "desc": "米哈游反作弊服务/驱动（原神等，退出游戏后常驻）"},
    # ---- nProtect GameGuard ----
    {"name": "npggsvc", "vendor": "nProtect", "desc": "GameGuard 反作弊服务"},
    # ---- XignCode3（Wellbia）----
    {"name": "xhunter1", "vendor": "XignCode", "desc": "XignCode3 内核驱动"},
    # ---- PunkBuster ----
    {"name": "PnkBstrA", "vendor": "PunkBuster", "desc": "PunkBuster 服务 A"},
    {"name": "PnkBstrB", "vendor": "PunkBuster", "desc": "PunkBuster 服务 B"},
)

_BY_LOW = {c["name"].lower(): c for c in CATALOG}
ANTICHEAT_CATALOG = CATALOG          # 公开别名（server 再导出给界面/测试用）

_START_TEXT = {0: "引导启动", 1: "系统启动", 2: "自动", 3: "手动", 4: "已禁用"}
_SC_START_ARG = {0: "boot", 1: "system", 2: "auto", 3: "demand", 4: "disabled"}
_STATE_TEXT = {1: "已停止", 2: "正在启动", 3: "正在停止", 4: "运行中",
               5: "正在继续", 6: "正在暂停", 7: "已暂停"}


def _read_service(name):
    """读注册表里的服务/驱动项：{start, type, display, img, delayed}；不存在 None。"""
    if winreg is None or not name:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\%s" % name) as k:
            def _v(field):
                try:
                    return winreg.QueryValueEx(k, field)[0]
                except OSError:
                    return None
            start = _v("Start")
            if start is None:
                return None
            typ = _v("Type")
            return {"name": name, "start": int(start), "type": int(typ or 0),
                    "display": str(_v("DisplayName") or ""),
                    "img": str(_v("ImagePath") or ""),
                    "delayed": bool(_v("DelayedAutoStart") or 0)}
    except (OSError, ValueError, TypeError):
        return None


def _kind_text(start, typ):
    if int(typ or 0) & 0x30:
        return "服务"
    if int(start) in (0, 1):
        return "引导驱动" if int(start) == 0 else "系统驱动"
    return "内核驱动"


def _snap_load():
    try:
        with open(SNAP_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _snap_save(d):
    try:
        os.makedirs(os.path.dirname(SNAP_FILE), exist_ok=True)
        tmp = SNAP_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, SNAP_FILE)
        return True
    except OSError:
        return False


def _norm_img(img):
    """镜像路径归一化（比较身份用）：去引号、统一小写与斜杠。"""
    s = str(img or "").strip().strip('"').replace("/", "\\").lower()
    return s


def _snap_clear():
    """清空记录（仅供测试/重置用）。"""
    try:
        os.remove(SNAP_FILE)
    except OSError:
        pass


def _resolve_image(img):
    """把服务 ImagePath 解析成可校验的磁盘路径。

    处理：引号包裹、尾部参数（`...\\eac.exe -service`）、`\\??\\` / `\\\\?\\` 前缀、
    `\\SystemRoot\\`、相对 `System32\\`、环境变量。
    """
    s = str(img or "").strip()
    if not s:
        return ""
    if s.startswith('"'):
        end = s.find('"', 1)
        s = s[1:end] if end > 0 else s.strip('"')
    else:
        m = re.match(r"^(.*?\.(?:exe|sys|dll))(?=\s|$)", s, re.I)
        if m:
            s = m.group(1)
    s = s.strip().strip('"')
    low = s.lower()
    if low.startswith("\\??\\") or low.startswith("\\\\?\\"):
        s = s[4:]
    low = s.lower()
    win = os.environ.get("SystemRoot", r"C:\Windows")
    if low.startswith("\\systemroot\\"):
        s = os.path.join(win, s[len("\\systemroot\\"):])
    elif low.startswith("system32\\"):
        s = os.path.join(win, s)
    s = os.path.expandvars(s)
    try:
        return os.path.normpath(s) if s else ""
    except Exception:
        return s


def _file_identity(cat, img, sigmap=None):
    """身份核验：镜像路径 + 数字签名 + 签名者是否匹配预期厂商（只读）。"""
    vendor = str((cat or {}).get("vendor") or "")
    path = _resolve_image(img)
    out = {"image_path": path, "file_exists": False, "signed": False,
           "signer": "", "identity_ok": False,
           "identity_text": "未核验", "identity_note": ""}
    if not path:
        out["identity_text"] = "无镜像路径"
        out["identity_note"] = "服务没有 ImagePath"
        return out
    exists = os.path.isfile(path)
    out["file_exists"] = exists
    if not exists:
        out["identity_text"] = "镜像不存在"
        out["identity_note"] = "镜像文件不存在（可能已卸载或路径失效）"
        return out
    label, signer, ok = "", "", False
    if isinstance(sigmap, dict):
        v = sigmap.get(os.path.normcase(path))
        if v is not None:
            label, signer, ok = v
    if not label:
        # 单文件兜底：复用病毒排查的批量验签口径（Get-AuthenticodeSignature）
        try:
            from services.virusscan import _sig_batch as _vb
            _m = _vb([path]) or {}
            v = _m.get(os.path.normcase(path))
            if v:
                label, signer, ok = v
        except Exception:
            pass
    if not label:
        try:
            import server as _S
            st, pub = _S.file_signature(path)
            label, signer, ok = st, pub, (st == "已签名")
        except Exception:
            label, signer, ok = "校验失败", "", False
    # 签名者可能有多个来源：PowerShell Get-AuthenticodeSignature 给主签名（部分
    # WHQL 驱动显示为 Microsoft 硬件兼容性发布者）；WinVerifyTrust 给另一个
    # （内嵌厂商签名，如 ANTICHEATEXPERT.COM / PerfectWorld Ltd.）。两路都算。
    signers = []
    if ok and signer:
        signers.append(str(signer))
    try:
        import server as _S
        st2, pub2 = _S.file_signature(path)
        if st2 == "已签名" and pub2:
            if str(pub2) not in signers:
                signers.append(str(pub2))
            ok = True
    except Exception:
        pass
    out["signer"] = " / ".join(signers[:3])
    out["signed"] = bool(ok)
    if not ok:
        out["identity_text"] = label or "未签名"
        out["identity_note"] = "数字签名校验未通过（%s）" % (label or "未签名")
        return out
    keys = VENDOR_SIGNERS.get(vendor)
    low_signers = [x.lower() for x in (signers or [out["signer"]])]
    match = (any(any(k in sl for k in keys) for sl in low_signers)
             if keys else True)
    if not match:
        out["identity_text"] = "签名者不符"
        out["identity_note"] = ("签名者不是预期厂商（%s；实际：%s）"
                                % (" / ".join(keys or ()),
                                   out["signer"] or "未知"))
        return out
    out["identity_ok"] = True
    out["identity_text"] = "✓ 已核验"
    out["identity_note"] = "签名者：%s" % (out["signer"] or "有效签名")
    return out


def _procs_for(cat, img):
    """该组件关联的用户态进程名列表（镜像 exe 名 + 已知配套进程），去重保序。"""
    out = []
    path = _resolve_image(img)
    base = os.path.basename(path) if path else ""
    if base.lower().endswith(".exe") and base.lower() not in ("svchost.exe", "services.exe"):
        out.append(base)
    for nm in EXTRA_PROCS.get(str((cat or {}).get("vendor") or ""), ()):
        if nm not in out:
            out.append(nm)
    return out


def _proc_pids_for(names):
    """按 exe 名查当前运行的 PID（排除本进程）。"""
    try:
        from services.virusscan import _proc_map
        m = _proc_map() or {}
    except Exception:
        return []
    me = os.getpid()
    out = []
    for nm in names or []:
        for p in m.get(str(nm).lower(), []) or []:
            try:
                p = int(p)
            except (TypeError, ValueError):
                continue
            if p != me and p not in out:
                out.append(p)
    return out


def _kill_pids(pids):
    try:
        from services.sysctl import kill_processes
        return kill_processes(pids)
    except Exception as e:
        return {"ok": [], "fail": [(p, str(e)) for p in pids], "protected": []}


def anticheat_scan():
    """扫描本机已安装名单内的反作弊组件（只读）。

    返回列表（名单顺序），每项：
      {name, vendor, desc, kind, display, img, image_path, file_exists, signed,
       signer, identity_ok, identity_text, identity_note, procs, start,
       start_text, state, state_text, running, recorded, orig_start_text,
       orig_running, readonly, can_disable, can_restore}
    身份核验（镜像文件存在 + 有效签名 + 签名者匹配厂商）未通过时只读，不允许停用。
    """
    snap = _snap_load()
    present = []
    paths = []
    for c in CATALOG:
        info = _read_service(c["name"])
        if info is None:
            continue
        present.append((c, info))
        p = _resolve_image(info.get("img"))
        if p and os.path.isfile(p):
            paths.append(p)
    sigmap = {}
    if paths:
        try:
            from services.virusscan import _sig_batch as _vb
            sigmap = _vb(paths) or {}
        except Exception:
            sigmap = {}
    out = []
    for c, info in present:
        low = c["name"].lower()
        rec = snap.get(low)
        st = service_state(c["name"])
        start = int(info["start"])
        boot = start in (0, 1)
        ident = _file_identity(c, info.get("img"), sigmap)
        ident_ok = bool(ident.get("identity_ok"))
        out.append({
            "name": c["name"], "vendor": c["vendor"], "desc": c["desc"],
            "kind": _kind_text(start, info["type"]),
            "display": info["display"] or c["name"], "img": info["img"],
            "image_path": ident["image_path"], "file_exists": ident["file_exists"],
            "signed": ident["signed"], "signer": ident["signer"],
            "identity_ok": ident_ok, "identity_text": ident["identity_text"],
            "identity_note": ident["identity_note"],
            "procs": _procs_for(c, info.get("img")),
            "start": start, "start_text": _START_TEXT.get(start, str(start)),
            "state": st,
            "state_text": _STATE_TEXT.get(st, "未知") if st is not None else "未知",
            "running": st == 4,
            "recorded": bool(rec),
            "orig_start": (rec or {}).get("start"),
            "orig_start_text": _START_TEXT.get((rec or {}).get("start"),
                                               str((rec or {}).get("start"))) if rec else "",
            "orig_running": bool((rec or {}).get("running")) if rec else False,
            # 引导 / 系统启动组件没有本页记录时只读；身份核验未通过也一律只读
            "readonly": (boot and not rec) or (not ident_ok and not rec),
            "can_disable": ident_ok and (not boot or bool(rec)) and start != 4,
            "can_restore": bool(rec),
        })
    return out


def _cfg_start(name, start, delayed=False):
    """经 SCM 改启动类型并回读确认。返回 (ok, why)。"""
    val = int(start)
    arg = _SC_START_ARG.get(val, "demand")
    if val == 2 and delayed:
        arg = "delayed-auto"
    rc, o = run(["sc", "config", name, "start=", arg], timeout=30)
    info = _read_service(name)
    got = None if info is None else int(info["start"])
    if rc == 0 and got == val:
        return True, ""
    if rc != 0:
        why = " ".join(str(o or "").split())[:140] or ("sc 退出码 %d" % rc)
        return False, why
    return False, ("命令返回成功，但启动类型没变（当前 %s，目标 %s；"
                   "可能被安全软件 / 自保护拦截）"
                   % (_START_TEXT.get(got, str(got)), _START_TEXT.get(val, str(val))))


def _stop(name):
    """停止服务 / 驱动并回读。返回 (ok, why)。"""
    st0 = service_state(name)
    if st0 == 1:
        return True, ""
    rc, o = run(["sc", "stop", name], timeout=45)
    st = service_state(name)
    if st in (1, 3) or (st is None and rc == 0):
        return True, ""
    why = " ".join(str(o or "").split())[:140] or ("当前状态：%s" % _STATE_TEXT.get(st, "未知"))
    return False, why


def _start(name):
    """启动服务 / 驱动并回读。返回 (ok, why)。"""
    st0 = service_state(name)
    if st0 in (2, 4):
        return True, ""
    rc, o = run(["sc", "start", name], timeout=45)
    st = service_state(name)
    if st in (2, 4) or (st is None and rc == 0):
        return True, ""
    why = " ".join(str(o or "").split())[:140] or ("当前状态：%s" % _STATE_TEXT.get(st, "未知"))
    return False, why


def anticheat_disable(name, kill_procs=False):
    """停止并禁止所选反作弊组件开机自启。返回 {ok, msg}。

    流程：校验管理员 → 读当前状态 → 身份核验（镜像 + 签名者）→ 写原始状态记录
    （已有记录不覆盖）→ sc config start= disabled（回读确认）→ sc stop（回读）→
    可选结束关联用户态进程（kill_procs=True）→ 记入通用禁用记录。
    """
    c = _BY_LOW.get(str(name or "").lower())
    if c is None:
        return {"ok": False, "msg": "未知组件（不在反作弊名单内）"}
    name = c["name"]
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（修改服务 / 驱动启动类型）"}
    info = _read_service(name)
    if info is None:
        return {"ok": False, "msg": "服务不存在（未安装或已卸载）"}
    start = int(info["start"])
    low = name.lower()
    snap = _snap_load()
    rec = snap.get(low)
    if start in (0, 1) and not rec:
        return {"ok": False, "msg": "引导 / 系统启动组件仅查看，不提供一键停用（请用官方退出 / 卸载流程）"}
    if start == 4 and rec:
        return {"ok": True, "msg": "已经是禁用状态（原始状态已记录，可点「恢复所选」还原）"}
    ident = _file_identity(c, info.get("img"), None)
    if not ident.get("identity_ok"):
        return {"ok": False,
                "msg": "身份核验未通过（%s）：已拒绝停用，请先核对官方安装包或走官方卸载 / 修复流程"
                       % (ident.get("identity_text") or "未通过")}
    newly = rec is None
    if newly:
        # 写记录失败就拒绝继续：没有原始状态将来无法还原
        rec = {"name": name, "display": info["display"], "img": info["img"],
               "start": start, "delayed": bool(info["delayed"]),
               "running": service_state(name) == 4,
               "at": time.strftime("%Y-%m-%d %H:%M:%S")}
        snap[low] = rec
        if not _snap_save(snap):
            return {"ok": False, "msg": "原始状态记录写入失败（为安全起见不执行改动）"}
    ok, why = _cfg_start(name, 4)
    if not ok:
        if newly:
            snap.pop(low, None)
            _snap_save(snap)
        return {"ok": False, "msg": "禁用启动失败：%s" % why}
    ok_stop, why_stop = _stop(name)
    try:
        disabled_record_add("service", name=name)
    except Exception:
        pass                                # 刻意静默：附加记录失败不影响主结果
    msg = "已停止并禁用启动（原：%s）" % _START_TEXT.get(int(rec.get("start", 3)),
                                                      str(rec.get("start")))
    if not ok_stop:
        msg = "已禁用启动，但停止未成功（%s；重启后不再加载）" % why_stop
    if kill_procs:
        procs = _procs_for(c, info.get("img"))
        pids = _proc_pids_for(procs)
        if not procs:
            msg += "；该组件没有可结束的用户态进程"
        elif not pids:
            msg += "；未发现运行中的关联进程（%s）" % " / ".join(procs)
        else:
            kr = _kill_pids(pids) or {}
            k_ok = len(kr.get("ok") or [])
            k_fail = len(kr.get("fail") or [])
            k_prot = len(kr.get("protected") or [])
            msg += "；已结束关联进程 %d 个" % k_ok
            if k_fail or k_prot:
                msg += "（%d 个未结束%s）" % (
                    k_fail + k_prot,
                    "，%d 个受保护跳过" % k_prot if k_prot else "")
    return {"ok": True, "msg": msg}


def anticheat_restore(name):
    """按记录把组件还原到停用前的启动类型（原来在运行的会尝试重新启动）。"""
    c = _BY_LOW.get(str(name or "").lower())
    if c is None:
        return {"ok": False, "msg": "未知组件（不在反作弊名单内）"}
    name = c["name"]
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（修改服务 / 驱动启动类型）"}
    snap = _snap_load()
    low = name.lower()
    rec = snap.get(low)
    if not rec:
        return {"ok": False, "msg": "没有原始状态记录（不是在本页停用的，或记录已丢失）；"
                                    "可到「系统服务」页手动改回启动类型"}
    info = _read_service(name)
    if info is None:
        return {"ok": False, "msg": "服务已不存在（可能已被卸载 / 更新），不套用旧记录"}
    old_img = _norm_img(rec.get("img"))
    cur_img = _norm_img(info.get("img"))
    if old_img and cur_img and old_img != cur_img:
        return {"ok": False, "msg": "服务镜像路径已变化（组件被更新 / 替换），不套用旧记录；"
                                    "请用游戏平台官方修复"}
    want = int(rec.get("start", 3))
    ok, why = _cfg_start(name, want, delayed=bool(rec.get("delayed")))
    if not ok:
        return {"ok": False, "msg": "恢复启动类型失败：%s" % why}
    note = "已恢复为「%s」" % _START_TEXT.get(want, str(want))
    if rec.get("running") and want != 4 and service_state(name) != 4:
        ok_s, why_s = _start(name)
        if ok_s:
            note += "并重新启动"
        else:
            note += "（服务启动未成功：%s；可能需要重启或由游戏平台拉起）" % why_s
    snap.pop(low, None)
    if not _snap_save(snap):
        # 状态已恢复但记录没删掉：保留文件让用户可重试，只如实提示
        return {"ok": True, "msg": note + "（记录清理失败，可稍后再点一次恢复）"}
    try:
        disabled_record_del("service", name=name)
    except Exception:
        pass                                # 刻意静默：附加记录失败不影响主结果
    return {"ok": True, "msg": note}
