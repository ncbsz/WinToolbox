# -*- coding: utf-8 -*-
"""驱动卸载纯逻辑冒烟：monkeypatch subprocess.run / winreg / 底层 helper。

**绝不真删系统**：所有会碰系统的函数（_reg_backup / reg_delete_tree / _recycle_many /
_rp_run / service_exists / nv_companion_list / uninstall_software 等）全部打桩，
只验证「安全铁律」与函数行为是否成立。

覆盖：
  1. service_delete：CRITICAL_SERVICES 永不删、备份先于删除、备份失败跳过、
     删后回读失败给 manual_cmd；
  2. nv_services_list：只返回 nv* 前缀、排除 CRITICAL_SERVICES / blocklist；
  3. nv_reg_clean：删前备份、只删白名单子键、备份失败跳过；
  4. nv_filter_clean：UpperFilters/LowerFilters 只删 nv* 值、绝不删键；
  5. task_delete：Export 备份先于 Unregister、回读失败给 manual_cmd；
  6. nv_dirs_clean：只回收模板白名单目录；
  7. nv_companion_clean：quiet 优先 + should_stop 透传；
  8. nv_deepclean_run：六组编排顺序 + 步骤0 无条件备份；
  9. driver_match / filter_drivers 纯函数。
"""
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server as S                          # noqa: E402


def set_srv(name, value):
    """打桩：同时打到 server 与所有 services 模块。"""
    setattr(S, name, value)
    import sys as _sys
    for _mn, _m in list(_sys.modules.items()):
        if (_mn or "").startswith("services.") and hasattr(_m, name):
            setattr(_m, name, value)

from services import drivers as D           # noqa: E402
import services._pure as _P                 # noqa: E402


def _patch(obj, name, value):
    old = getattr(obj, name)
    setattr(obj, name, value)
    return old


def collect():
    """返回 [(label, bool)]。调用后会把打桩的 S 属性恢复原状。"""
    results = []
    saved = {}

    def save(obj, name):
        if name not in saved:
            saved[name] = getattr(obj, name)

    def chk(label, cond):
        results.append((label, bool(cond)))

    try:
        # ---- 9. 纯函数 ----
        tpl = S.VENDOR_TEMPLATES["nvidia"]
        chk("driver_match：provider 含 nvidia 命中", D.driver_match({"provider": "NVIDIA"}, tpl))
        chk("driver_match：original 前缀 nv 命中", D.driver_match({"original": "nvlddmkm.sys"}, tpl))
        chk("driver_match：Intel 不命中", not D.driver_match({"provider": "Intel", "original": "igfx"}, tpl))
        hit, miss = D.filter_drivers(
            [{"provider": "NVIDIA"}, {"provider": "Intel"}, {"original": "nvm.sys"}], tpl)
        chk("filter_drivers：命中 2 / 未命中 1", len(hit) == 2 and len(miss) == 1)

        # ---- 9b. driver_match 词边界（跨厂商防误删）----
        amd_tpl = S.VENDOR_TEMPLATES["amd"]
        chk("driver_match：Intel Corporation 不误判 AMD（Corporation 含 ati）",
            not D.driver_match({"provider": "Intel Corporation",
                                "original": "iigd_dch.inf"}, amd_tpl))
        chk("driver_match：...Information Technology 不误判 AMD（Information 含 ati）",
            not D.driver_match({"provider": "Shanghai Best Oray Information Technology",
                                "original": "orayidddriver.inf"}, amd_tpl))
        chk("driver_match：Advanced Micro Devices 命中 AMD",
            D.driver_match({"provider": "Advanced Micro Devices, Inc."}, amd_tpl))
        chk("driver_match：ATI Technologies 命中 AMD",
            D.driver_match({"provider": "ATI Technologies Inc.",
                            "original": "atikmdag.inf"}, amd_tpl))

        # ---- 2. nv_services_list 只返回 nv* ----
        save(S, "_subkeys")
        set_srv("_subkeys", lambda hive, sub: ["rpcss", "nvvad", "NvContainerLocalSystem",
                                        "winsys", "nvblocked"])
        save(S, "VENDOR_TEMPLATES")
        _tpl2 = dict(S.VENDOR_TEMPLATES)
        _tpl2["nvidia"] = dict(S.VENDOR_TEMPLATES["nvidia"])
        _tpl2["nvidia"]["blocklist_services"] = ("nvblocked",)
        S.VENDOR_TEMPLATES = _P.VENDOR_TEMPLATES = _tpl2
        svcs = S.nv_services_list()
        chk("nv_services_list 只返回 nv*（排除 rpcss/winsys/blocklist）",
            set(svcs) == {"nvvad", "NvContainerLocalSystem"})
        S.VENDOR_TEMPLATES = _P.VENDOR_TEMPLATES = saved["VENDOR_TEMPLATES"]

        # ---- 1. service_delete ----
        save(S, "is_admin")
        set_srv("is_admin", lambda: True)
        events = []

        def fake_run(cmd, timeout=25, shell=False):
            events.append(tuple(cmd))
            return 0, ""

        save(S, "run")
        set_srv("run", fake_run)
        save(S, "_key_exists")
        set_srv("_key_exists", lambda hive, sub: True)

        # 1a. CRITICAL_SERVICES 永不删
        events.clear()
        save(S, "_reg_backup")
        set_srv("_reg_backup", lambda hive, sub, stamp: (events.append(("backup", sub)), "/tmp/f.reg")[1])
        r = S.service_delete("rpcss")
        chk("service_delete：CRITICAL_SERVICES 拒绝（rpcss）",
            r.get("ok") is False and "关键" in r.get("note"))
        chk("service_delete：拒绝时未备份 / 未执行 sc", events == [])
        r = S.service_delete("Tcpip")
        chk("service_delete：CRITICAL_SERVICES 拒绝（Tcpip）",
            r.get("ok") is False and "关键" in r.get("note"))
        r = S.service_delete("Dhcp")
        chk("service_delete：CRITICAL_SERVICES 拒绝（Dhcp）",
            r.get("ok") is False and "关键" in r.get("note"))
        events.clear()
        r = S.service_delete("Spooler")
        chk("service_delete：非厂商模板服务拒绝（Spooler）",
            r.get("ok") is False and "非厂商模板服务" in r.get("note"))
        chk("service_delete：非厂商模板服务拒绝时未备份 / 未执行 sc", events == [])

        # 1b. 备份先于删除 + 删后回读
        events.clear()
        save(S, "service_exists")
        set_srv("service_exists", lambda name: (events.append(("exists", name)), False)[1])
        r = S.service_delete("nvvad")
        backup_i = next((i for i, e in enumerate(events) if e and e[0] == "backup"), -1)
        sc_i = next((i for i, e in enumerate(events) if e and tuple(e) == ("sc", "stop", "nvvad")), -1)
        chk("service_delete：备份先于 sc delete", backup_i != -1 and backup_i < sc_i)
        chk("service_delete：成功（回读 False → ok）", r.get("ok") is True)

        # 1c. 备份失败 → 跳过删除
        events.clear()
        set_srv("_reg_backup", lambda hive, sub, stamp: "")
        r = S.service_delete("nvvad")
        chk("service_delete：备份失败跳过删除（不执行 sc）",
            r.get("ok") is False and "备份失败" in r.get("note")
            and not any(e and e[0] == "sc" for e in events))

        # 1d. 回读失败给 manual_cmd
        events.clear()
        set_srv("_reg_backup", lambda hive, sub, stamp: "/tmp/f.reg")
        set_srv("service_exists", lambda name: True)
        r = S.service_delete("nvvad")
        chk("service_delete：回读仍存在 → manual_cmd sc delete",
            r.get("ok") is False and "sc delete nvvad" in r.get("manual_cmd", ""))

        # ---- 3. nv_reg_clean ----
        save(S, "nv_services_list")
        set_srv("nv_services_list", lambda vendor="nvidia": ["nvs1"])
        set_srv("_key_exists", lambda hive, sub: sub.endswith(("nvs1", "NVIDIA Corporation")))
        calls = []

        def fake_backup(hive, sub, stamp):
            calls.append(("backup", hive, sub))
            return "" if sub.endswith("nvs1") else "/tmp/f.reg"

        set_srv("_reg_backup", fake_backup)
        deleted = []
        save(S, "reg_delete_tree")
        set_srv("reg_delete_tree", lambda hive, sub: (deleted.append((hive, sub)), 1)[1])
        rr = S.nv_reg_clean()
        chk("nv_reg_clean：备份失败的子键不删除",
            ("HKLM", "SYSTEM\\CurrentControlSet\\Services\\nvs1") not in deleted)
        chk("nv_reg_clean：备份成功的子键删除",
            ("HKLM", "SOFTWARE\\NVIDIA Corporation") in deleted)
        chk("nv_reg_clean：只删服务子键 + 模板 SOFTWARE 键",
            all((h, s) in {("HKLM", "SYSTEM\\CurrentControlSet\\Services\\nvs1"),
                           ("HKLM", "SOFTWARE\\NVIDIA Corporation"),
                           ("HKCU", "Software\\NVIDIA Corporation")}
                for h, s in deleted))

        # ---- 4. nv_filter_clean：只删值不删键 ----
        save(S, "_reg_multi_read")
        read_map = {"UpperFilters": ["nvlddmkm", "kbdclass", "NvContainer"],
                    "LowerFilters": ["nvhda"]}
        set_srv("_reg_multi_read", lambda hive, sub, value: read_map.get(value, []))
        wrote = []
        save(S, "_reg_multi_write")
        set_srv("_reg_multi_write", lambda hive, sub, value, entries: (wrote.append((value, list(entries))), True)[1])
        save(S, "_reg_backup_values")
        set_srv("_reg_backup_values", lambda hive, sub, stamp, names: "/tmp/vals.reg")
        set_srv("reg_delete_tree", lambda hive, sub: (deleted.append(("KEY_DELETE", hive, sub)), 1)[1])
        fr = S.nv_filter_clean()
        upper_w = next((e for v, e in wrote if v == "UpperFilters"), None)
        chk("nv_filter_clean：UpperFilters 只删 nv* 值（保留 kbdclass）",
            upper_w == ["kbdclass"])
        chk("nv_filter_clean：LowerFilters nv* 值全删（写入空）",
            any(v == "LowerFilters" and e == [] for v, e in wrote))
        chk("nv_filter_clean：绝不删键（reg_delete_tree 未对 Class 键调用）",
            not any(isinstance(t, tuple) and len(t) == 3 and t[0] == "KEY_DELETE"
                    for t in deleted))

        # ---- 5. task_delete ----
        save(S, "_task_exists")
        _task_state = {"n": 0}

        def fake_task_exists(full):
            _task_state["n"] += 1
            return _task_state["n"] == 1      # 第一次存在，之后视为已删除

        set_srv("_task_exists", fake_task_exists)

        def fake_rp(script, timeout=180):
            m = re.search(r"Out-File -Encoding utf8 '([^']+)'", script)
            if m:
                p = m.group(1)
                try:
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    with open(p, "w", encoding="utf-8") as f:
                        f.write("<Task/>")
                except OSError:
                    pass
            return "ok", ""

        save(S, "_rp_run")
        set_srv("_rp_run", fake_rp)
        r = S.task_delete("\\nvidia\\updatus")
        chk("task_delete：备份成功 + 回读消失 → ok", r.get("ok") is True)
        _task_state["n"] = 0
        set_srv("_task_exists", lambda full: True)
        r2 = S.task_delete("\\nvidia\\updatus")
        chk("task_delete：回读仍存在 → manual_cmd Unregister",
            r2.get("ok") is False and "Unregister-ScheduledTask" in r2.get("manual_cmd", ""))

        # ---- 6. nv_dirs_clean：目录白名单 ----
        save(S, "_recycle_many")
        recycled = []
        set_srv("_recycle_many", lambda paths: (recycled.extend(paths), (0, 0))[1])
        tmpd = tempfile.mkdtemp(prefix="wtb_nv_dirs_")
        _tpl3 = dict(S.VENDOR_TEMPLATES)
        _tpl3["nvidia"] = dict(S.VENDOR_TEMPLATES["nvidia"])
        _tpl3["nvidia"]["dirs"] = [tmpd]
        S.VENDOR_TEMPLATES = _P.VENDOR_TEMPLATES = _tpl3
        S.nv_dirs_clean()
        chk("nv_dirs_clean：只回收白名单目录（绝不接收任意路径）",
            recycled and all(os.path.normcase(os.path.abspath(p)) ==
                             os.path.normcase(os.path.abspath(tmpd)) for p in recycled))
        S.VENDOR_TEMPLATES = _P.VENDOR_TEMPLATES = saved["VENDOR_TEMPLATES"]

        # ---- 7. nv_companion_clean ----
        save(S, "nv_companion_list")
        set_srv("nv_companion_list", lambda vendor="nvidia": [
            {"key": "HKLM\\X\\GeForce", "name": "GeForce Experience",
             "quiet": "setup.exe /s", "uninstall": "", "location": "C:\\NVIDIA"}])
        cap = []
        save(S, "uninstall_software")
        stop_fn = lambda: False

        def fake_uninstall(key_path, cmd, timeout=600, install_dirs=(), on_wait=None,
                           quiet=False, name="", should_stop=None):
            cap.append({"cmd": cmd, "quiet": quiet, "name": name,
                        "should_stop": should_stop})
            return {"ok": True, "msg": "", "left": False}

        set_srv("uninstall_software", fake_uninstall)
        cr = S.nv_companion_clean(should_stop=stop_fn)
        chk("nv_companion_clean：quiet 优先 + should_stop 透传",
            cap and cap[0]["quiet"] is True and cap[0]["should_stop"] is stop_fn
            and cap[0]["cmd"] == "setup.exe /s")
        chk("nv_companion_clean：返回成功",
            cr and cr[0].get("ok") is True)

        # ---- 7b. nv_services_list 多厂商 + _svc_allowed 双闸 ----
        save(S, "nv_services_list")
        set_srv("nv_services_list", saved["nv_services_list"])
        save(S, "_subkeys")
        set_srv("_subkeys", lambda hive, sub: ["rpcss", "igfxcuiservice1.0.0.0", "cplspcon",
                                         "ctachilddriver", "amdkmdag", "atikmdag",
                                         "amdwddmg", "nvlddmkm", "spooler"])
        svc_intel = set(S.nv_services_list("intel"))
        chk("nv_services_list(intel)：igfx 前缀 + cplspcon 等 names 命中",
            {"igfxcuiservice1.0.0.0", "cplspcon", "ctachilddriver"} <= svc_intel
            and "amdkmdag" not in svc_intel and "nvlddmkm" not in svc_intel)
        svc_amd = set(S.nv_services_list("amd"))
        chk("nv_services_list(amd)：显示名单命中",
            {"amdkmdag", "atikmdag", "amdwddmg"} <= svc_amd
            and "igfxcuiservice1.0.0.0" not in svc_amd)
        chk("_svc_allowed：非模板服务拒绝（rpcss）", S._svc_allowed("rpcss") is False)
        chk("_svc_allowed：非模板服务拒绝（spooler）", S._svc_allowed("spooler") is False)
        chk("_svc_allowed：intel 显式名单放行（cplspcon）", S._svc_allowed("cplspcon") is True)
        chk("_svc_allowed：amd 显式名单放行（atikmdag）", S._svc_allowed("atikmdag") is True)

        # ---- 7b2. AMD 服务白名单绝不包含存储/芯片组/电源服务 ----
        set_srv("_subkeys", lambda hive, sub: ["amdsata", "amdxata", "amdsbs", "amdk8",
                                         "amdppm", "amdgpio2", "amdi2c", "amdwps",
                                         "amdkmdag", "amdwddmg", "atikmdag", "amdfendr"])
        svc_amd2 = set(S.nv_services_list("amd"))
        chk("nv_services_list(amd)：显示服务命中（amdkmdag/amdwddmg/atikmdag/amdfendr）",
            {"amdkmdag", "amdwddmg", "atikmdag", "amdfendr"} <= svc_amd2)
        chk("nv_services_list(amd)：不含 amdsata/amdxata/amdsbs/amdk8/amdppm/amdgpio2/amdi2c/amdwps",
            not ({"amdsata", "amdxata", "amdsbs", "amdk8", "amdppm", "amdgpio2",
                  "amdi2c", "amdwps"} & svc_amd2))
        chk("_svc_allowed：AMD 存储服务拒绝（amdsata）", S._svc_allowed("amdsata") is False)
        chk("_svc_allowed：AMD 显示服务放行（amdkmdag）", S._svc_allowed("amdkmdag") is True)

        # ---- 7c. nv_tasks_list 词边界 + names 显式名单 + 排除 Microsoft ----
        save(S, "_task_list_raw")
        set_srv("_task_list_raw", lambda: [
            ("\\", "comparative"), ("\\", "native"), ("\\", "search"),
            ("\\", "intelligence"), ("\\", "AMD Link Driver"),
            ("\\", "startcn"), ("\\", "intel software asset manager"),
            ("\\Microsoft\\Windows\\", "intel ptt ek recertification"),
        ])
        chk("_nv_task_kw_hit：ati 不误伤 comparative/native",
            not S._nv_task_kw_hit("comparative", ("ati",))
            and not S._nv_task_kw_hit("native", ("ati",)))
        chk("_nv_task_kw_hit：arc 不误伤 search",
            not S._nv_task_kw_hit("search", ("arc",)))
        chk("_nv_task_kw_hit：intel 不误伤 intelligence",
            not S._nv_task_kw_hit("intelligence", ("intel",)))
        chk("_nv_task_kw_hit：正常词命中",
            S._nv_task_kw_hit("amd link driver", ("amd",))
            and S._nv_task_kw_hit("igfx service", ("igfx",)))
        tasks_amd = S.nv_tasks_list("amd")
        chk("nv_tasks_list(amd)：names 命中 + 不误伤 comparative/native",
            {"\\AMD Link Driver", "\\startcn"} <= set(tasks_amd)
            and not any("comparative" in t or "native" in t for t in tasks_amd))
        tasks_intel = S.nv_tasks_list("intel")
        chk("nv_tasks_list(intel)：names 命中 + 不误伤 search/intelligence + 排除 Microsoft",
            {"\\intel software asset manager"} <= set(tasks_intel)
            and not any("search" in t or "intelligence" in t for t in tasks_intel)
            and not any(t.startswith("\\microsoft\\") for t in tasks_intel))

        # ---- 7d. _nv_driver_items 显示类过滤 ----
        _orig_enum = D.enum_drivers
        try:
            D.enum_drivers = lambda: [
                {"published": "oem1.inf", "provider": "Intel", "original": "igfx.inf",
                 "class_guid": S.DISPLAY_CLASS_GUID},
                {"published": "oem2.inf", "provider": "Intel", "original": "igdlh64.inf",
                 "class_guid": "{4d36e97d-e325-11ce-bfc1-08002be10318}"},
                {"published": "oem3.inf", "provider": "Intel", "original": "iigd_dch.inf",
                 "class_guid": S.DISPLAY_CLASS_GUID},
                {"published": "oem4.inf", "provider": "Intel", "original": "intc.inf",
                 "class_guid": "{e2f84ce7-0000-0000-0000-000000000000}"},
                {"published": "nv_dispi.inf", "provider": "NVIDIA", "original": "nv_dispi.inf",
                 "class_guid": S.DISPLAY_CLASS_GUID},
            ]
            pubs = {d.get("published") for d in S._nv_driver_items("intel")}
            chk("_nv_driver_items(intel)：只返回显示类（System/Extension 被滤掉）",
                pubs == {"oem1.inf", "oem3.inf"})
        finally:
            D.enum_drivers = _orig_enum

        # ---- 7e. nv_companion_list 排除 / optional ----
        save(S, "nv_companion_list")
        set_srv("nv_companion_list", saved["nv_companion_list"])
        save(S, "list_software")
        set_srv("list_software", lambda force=False: [
            {"key": "HKLM\\X\\Chipset", "name": "AMD Chipset Software",
             "publisher": "Advanced Micro Devices, Inc.", "quiet": "x /s",
             "uninstall": "", "location": ""},
            {"key": "HKLM\\X\\Adrenalin", "name": "AMD Software: Adrenalin Edition",
             "publisher": "Advanced Micro Devices, Inc.", "quiet": "x /s",
             "uninstall": "", "location": ""},
            {"key": "HKLM\\X\\RyzenMaster", "name": "AMD Ryzen Master",
             "publisher": "Advanced Micro Devices, Inc.", "quiet": "x /s",
             "uninstall": "", "location": ""},
            {"key": "HKLM\\X\\Other", "name": "Some Other App", "publisher": "Other",
             "quiet": "x /s", "uninstall": "", "location": ""},
        ])
        comp_amd = S.nv_companion_list("amd")
        chk("nv_companion_list(amd)：exclude chipset 整项剔除",
            not any("chipset" in (c.get("name") or "").lower() for c in comp_amd))
        chk("nv_companion_list(amd)：Ryzen Master 标记 optional",
            any(c.get("name") == "AMD Ryzen Master" and c.get("optional") is True
                for c in comp_amd))
        chk("nv_companion_list(amd)：Adrenalin 命中且非 optional",
            any(c.get("name") == "AMD Software: Adrenalin Edition"
                and not c.get("optional") for c in comp_amd))

        # ---- 7e2. companion 不误判非显卡软件（本轮真机发现的 CUDA/蓝牙误删） ----
        # 背景：NVIDIA 曾用 publisher_kw=("NVIDIA",) 把整个 CUDA 开发环境（65 个）算进配套；
        # Intel 曾把「英特尔(R) 无线 Bluetooth(R)」算进显卡配套。已修：CUDA 工具改为
        # devtools 双条件（publisher 命中厂商 AND 名字命中开发工具关键词）→ optional。
        set_srv("list_software", lambda force=False: [
            {"key": "HKLM\\X\\CUBLAS", "name": "CUBLAS Runtime",
             "publisher": "NVIDIA Corporation", "quiet": "x /s", "uninstall": "", "location": ""},
            {"key": "HKLM\\X\\nvcc", "name": "nvcc",
             "publisher": "NVIDIA Corporation", "quiet": "x /s", "uninstall": "", "location": ""},
            {"key": "HKLM\\X\\NvApp", "name": "NVIDIA App",
             "publisher": "NVIDIA Corporation", "quiet": "x /s", "uninstall": "", "location": ""},
            {"key": "HKLM\\X\\IDA", "name": "IDA Disassembler",
             "publisher": "Hex-Rays", "quiet": "x /s", "uninstall": "", "location": ""},
            {"key": "HKLM\\X\\BT", "name": "英特尔(R) 无线 Bluetooth(R)",
             "publisher": "Intel Corporation", "quiet": "x /s", "uninstall": "", "location": ""},
            {"key": "HKLM\\X\\Gfx", "name": "Intel(R) Graphics Software",
             "publisher": "Intel Corporation", "quiet": "x /s", "uninstall": "", "location": ""},
            {"key": "HKLM\\X\\DSA", "name": "Intel Driver & Support Assistant",
             "publisher": "Intel Corporation", "quiet": "x /s", "uninstall": "", "location": ""},
        ])
        comp_nv = S.nv_companion_list("nvidia")
        chk("nv_companion_list(nvidia)：CUDA 工具标记 optional（默认不卸）",
            any(c.get("name") == "CUBLAS Runtime" and c.get("optional") is True
                for c in comp_nv)
            and any(c.get("name") == "nvcc" and c.get("optional") is True
                    for c in comp_nv))
        chk("nv_companion_list(nvidia)：NVIDIA App 非 optional（默认卸）",
            any(c.get("name") == "NVIDIA App" and not c.get("optional") for c in comp_nv))
        chk("nv_companion_list(nvidia)：非 NVIDIA 的 Disassembler 不误判（双条件）",
            not any(c.get("name") == "IDA Disassembler" for c in comp_nv))
        comp_intel = S.nv_companion_list("intel")
        intel_names = {c.get("name") for c in comp_intel}
        chk("nv_companion_list(intel)：不含无线蓝牙（非显卡）",
            not any("bluetooth" in (n or "").lower() for n in intel_names))
        chk("nv_companion_list(intel)：命中显卡软件 + DSA 标记 optional",
            "Intel(R) Graphics Software" in intel_names
            and any(c.get("name") == "Intel Driver & Support Assistant"
                    and c.get("optional") is True for c in comp_intel))

        # ---- 7f. nv_reg_values_clean 备份先于删除 ----
        save(S, "reg_read")
        save(S, "_reg_backup_values")
        save(S, "reg_delete")
        val_events = []
        _val_state = {"deleted": set()}

        def fake_reg_read(path, value):
            return ((path, value) not in _val_state["deleted"]), None, "x"

        def fake_backup_values(hive, sub, stamp, names):
            val_events.append(("backup", sub, names))
            return "/tmp/vals.reg"

        def fake_reg_delete(path, value):
            val_events.append(("delete", path, value))
            _val_state["deleted"].add((path, value))
            return True

        set_srv("reg_read", fake_reg_read)
        set_srv("_reg_backup_values", fake_backup_values)
        set_srv("reg_delete", fake_reg_delete)
        vr = S.nv_reg_values_clean("intel")
        chk("nv_reg_values_clean：备份先于删除",
            any(e[0] == "backup" for e in val_events)
            and next((i for i, e in enumerate(val_events) if e[0] == "backup"), -1)
            < next((i for i, e in enumerate(val_events) if e[0] == "delete"), -1))
        chk("nv_reg_values_clean：清理两个声明的 Run 值",
            len(vr) == 2 and all(r.get("ok") for r in vr))

        # ---- 7g. nv_deepclean_run 只卸勾选的 companion ----
        save(S, "nv_driver_backup")
        save(S, "nv_companion_clean")
        set_srv("nv_driver_backup", lambda vendor="nvidia", on_each=None: (
            {"ok": True, "msg": "x", "failed": []}))
        uninstalled = []

        def fake_comp_clean(vendor="nvidia", on_each=None, should_stop=None, only=None):
            uninstalled.append(("clean", vendor, list(only) if only is not None else None))
            return [{"name": "X", "ok": True, "note": "", "manual_cmd": ""}]

        set_srv("nv_companion_clean", fake_comp_clean)
        S.nv_deepclean_run(["companion"], vendor="amd",
                           companion_keys=["HKLM\\X\\A", "HKLM\\X\\B"])
        chk("nv_deepclean_run：companion_keys 透传给 only",
            uninstalled and uninstalled[0][0] == "clean"
            and uninstalled[0][1] == "amd"
            and uninstalled[0][2] == ["HKLM\\X\\A", "HKLM\\X\\B"])

        # ---- 8. nv_deepclean_run 编排顺序 ----
        order = []
        for _n in ("nv_driver_backup", "nv_services_list", "service_delete",
                   "_nv_driver_items", "driver_package_delete", "nv_reg_clean",
                   "nv_filter_clean", "nv_dirs_clean", "nv_tasks_list",
                   "task_delete", "nv_companion_clean"):
            save(S, _n)
        set_srv("nv_driver_backup", lambda vendor="nvidia", on_each=None: (
            order.append("nv_backup"), {"ok": True, "msg": "x"})[1])
        set_srv("nv_services_list", lambda vendor="nvidia": ["nvs"])
        set_srv("service_delete", lambda name: (order.append("service_delete"), {"ok": True, "name": name, "note": "", "manual_cmd": ""})[1])
        set_srv("_nv_driver_items", lambda vendor="nvidia": [{"published": "oem1.inf", "original": "nv"}])
        set_srv("driver_package_delete", lambda pn: (order.append("driver_package_delete"), {"ok": True, "manual_cmd": "", "msg": ""})[1])
        set_srv("nv_reg_clean", lambda vendor="nvidia", on_each=None: (order.append("nv_reg_clean"), [])[1])
        set_srv("nv_filter_clean", lambda vendor="nvidia", on_each=None: (order.append("nv_filter_clean"), [])[1])
        set_srv("nv_dirs_clean", lambda vendor="nvidia", on_each=None: (order.append("nv_dirs_clean"), [])[1])
        set_srv("nv_tasks_list", lambda vendor="nvidia": ["\\nv\\t"])
        set_srv("task_delete", lambda full: (order.append("task_delete"), {"ok": True, "name": full, "note": "", "manual_cmd": ""})[1])
        set_srv("nv_companion_clean", lambda vendor="nvidia", on_each=None, should_stop=None, only=None: (order.append("nv_companion_clean"), [])[1])
        S.nv_deepclean_run(["services", "drv_pkg", "registry", "dirs", "tasks", "companion"])
        expect = ["nv_backup", "service_delete", "driver_package_delete",
                  "nv_reg_clean", "nv_filter_clean", "nv_dirs_clean",
                  "task_delete", "nv_companion_clean"]
        chk("nv_deepclean_run：步骤0 无条件备份 + 六组顺序正确",
            order == expect)
        order.clear()
        S.nv_deepclean_run([])
        chk("nv_deepclean_run：空选择仍先备份（步骤0 无条件）",
            order == ["nv_backup"])

        # 步骤0 备份失败 → 步骤2 必须跳过该驱动（与通用路径 deepclean_run 一致）
        deleted_pkgs = []
        set_srv("nv_driver_backup", lambda vendor="nvidia", on_each=None: (
            order.append("nv_backup"), {"ok": False, "msg": "x", "failed": ["oem1.inf"]})[1])
        set_srv("_nv_driver_items", lambda vendor="nvidia": [{"published": "oem1.inf", "original": "nv"}])
        set_srv("driver_package_delete", lambda pn: (deleted_pkgs.append(pn),
                                               {"ok": True, "manual_cmd": "", "msg": ""})[1])
        S.nv_deepclean_run(["drv_pkg"])
        chk("nv_deepclean_run：步骤0 备份失败的驱动跳过删除",
            deleted_pkgs == [])
    finally:
        # 恢复打桩，避免影响后续测试（尤其 regress_all 末尾复用本模块）
        for name, val in saved.items():
            if hasattr(S, name):
                setattr(S, name, val)
            for _mn, _m in list(sys.modules.items()):
                if (_mn or "").startswith("services.") and hasattr(_m, name):
                    setattr(_m, name, val)
    return results


def main():
    fails = []
    for label, ok in collect():
        print(("  [OK]  " if ok else "  [FAIL] ") + label)
        if not ok:
            fails.append(label)
    print("结果：%s" % ("全部通过" if not fails else "失败 %d 项" % len(fails)))
    for f in fails:
        print("   -", f)
    sys.stdout.flush()
    from tests._hard_exit import hard_exit as _hard_exit
    _hard_exit(0 if not fails else 1)


if __name__ == "__main__":
    main()
