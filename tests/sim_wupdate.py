# -*- coding: utf-8 -*-
"""Windows 更新修复 · 多场景模拟测试（不触碰真实系统；全部注入模拟数据）。

用法：python tests/sim_wupdate.py
覆盖：
  1) 诊断分析（analyze_diag）在 12+ 种「非本机」系统状态下的结论/门控
  2) esp_fix 模拟：身份校验 / 备份 / Set-Partition / diskpart 降级 / 回读 / 拒绝条件
  3) residue_clean 模拟：运行中拒绝 / 清理成功 / 残留删不掉 / 无需清理
  4) wu_diag 包装：失败兜底 / 证据 JSON 落盘
  5) 系统修复页按钮门控（离屏 Qt）
"""

import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ["WTB_NO_BROWSER"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import services.wupdate as W

FAIL = []
PASS = [0]


def chk(cond, label):
    if cond:
        PASS[0] += 1
        print("  PASS  " + label)
    else:
        FAIL.append(label)
        print("  FAIL  " + label)


def section(title):
    print()
    print("=" * 64)
    print(title)
    print("=" * 64)


# ---------------- 模拟对象构造 ----------------
ESP_GPT_B = "{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}"
MSR_GPT_B = "{e3c9e316-0b5c-4db8-817d-f92df00215ae}"
BASIC_GPT_B = "{ebd0a0a2-b9e5-4433-87c0-68b6b72699c7}"
BAD_GPT_B = "{3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b}"
ESP_GUID = "11111111-1111-1111-1111-111111111111"
C_GUID = "22222222-2222-2222-2222-222222222222"
BAD_GUID = "aaaa1111-2222-3333-4444-555566667777"


def part(disk=0, pno=1, gpt="", size=260, letter="", ptype="", sysflag=False,
         guid="", bcd=False, bootx64=False):
    return {"disk": disk, "part": pno, "gpt": gpt, "size_mb": size, "letter": letter,
            "ptype": ptype, "sys": sysflag, "guid": guid, "bcd": bcd, "bootx64": bootx64}


P_ESP = part(0, 1, ESP_GPT_B, 260, "", "System", True, ESP_GUID, True, True)
P_MSR = part(0, 2, MSR_GPT_B, 16, "", "Reserved")
P_C = part(0, 3, BASIC_GPT_B, 476000, "C", "Basic", False, C_GUID)
P_BAD = part(0, 1, BAD_GPT_B, 260, "", "Unknown", False, BAD_GUID, True, True)
P_BAD_NOIDENT = part(0, 1, BAD_GPT_B, 260, "", "Unknown", False, BAD_GUID, False, False)


def mk_obj(**over):
    o = {
        "svc": [{"n": n, "state": "Running", "start": "Manual"}
                for n in ("wuauserv", "bits", "cryptsvc", "UsoSvc", "TrustedInstaller",
                          "DoSvc", "AppReadiness")],
        "ux": {}, "pol": {},
        "pstate": {"PausedFeatureStatus": "0", "PausedQualityStatus": "0",
                   "DeferFeatureUpdatesPeriodInDays": "0", "DeferQualityUpdatesPeriodInDays": "0"},
        "free": 32.0,
        "parts": [P_ESP, P_MSR, P_C],
        "vols": [{"letter": "C", "label": "OS", "fs": "NTFS",
                  "unique": "\\\\?\\Volume{" + C_GUID + "}\\"}],
        "tasks": 24,
        "re": "Windows Recovery Environment (WinRE) is enabled.",
        "setuperr": "", "setupact": "", "panther_err": "", "report": "", "bluebox": "",
        "residue": {"bt": False, "ws": False, "newos": False},
        "running": [], "setup_cmd": "", "events": [],
    }
    o.update(over)
    return o


def row(res, name):
    for c in res.get("checks") or []:
        if c.get("name") == name:
            return c
    return {}


def names(res):
    return [c.get("name") for c in (res.get("checks") or [])]


# ---------------- 场景定义（每个返回 (obj, 断言函数)） ----------------
SETUPACT_B = ("Host OS version:  10.0.26200.0\n"
              "Target OS version: 10.0.26100.10251\n"
              "HostIsNewer: Host is newer than target.  ->  CHostIsNewerChecker: found HardBlock\n"
              "MigChoice: Before Filter -> [CleanInstall | DataOnly | FullUpgrade]\n"
              "MigChoice: After  Filter -> [CleanInstall]\n"
              "Selected install choice is not available -> ExecuteMigChoiceScan = 0xC1900204")
SETUPACT_B2 = ("Host OS version:  10.0.26200.1000\n"
               "Target OS version: 10.0.26200.9168\n"
               "MigChoice: Before Filter -> [CleanInstall | DataOnly | FullUpgrade]\n"
               "MigChoice: After  Filter -> [CleanInstall]\n"
               "Selected install choice is not available -> ExecuteMigChoiceScan = 0xC1900204")


def sc_a():
    return mk_obj(
        parts=[P_BAD, P_MSR, P_C],
        setuperr=("HostIsUEFIDiskLayout: Failed to retrieve system partition NT path. [gle=0x1]\n"
                  "CSystemAbstraction::GetSystemVolumeNtPath: Failed to retrieve system partition NT path.\n"
                  "CDlpActionCompat::ExecuteSysReqScan(945): Result = 0x80070003"),
        report="{g} 2026-12-11 18:13:00:000+0800 1 183 101 {g} 200 0 x AGENT_DOWNLOAD_FAILED 0x80070003 Download failed",
        events=[{"t": "12-11 18:13", "id": 20, "m": "Windows 更新失败 0x80070003"}],
    )


def sc_a_volvis():
    o = sc_a()
    o["vols"] = o["vols"] + [{"letter": "", "label": "SYSTEM", "fs": "FAT32",
                              "unique": "\\\\?\\Volume{" + BAD_GUID + "}\\"}]
    return o


def sc_a_noident():
    return mk_obj(
        parts=[P_BAD_NOIDENT, P_MSR, P_C],
        setuperr="HostIsUEFIDiskLayout: Failed to retrieve system partition NT path.",
        report="{g} 2026-12-11 18:13:00:000+0800 1 183 101 {g} 200 0 x AGENT_DOWNLOAD_FAILED 0x80070003",
        events=[{"t": "12-11 18:13", "id": 20, "m": "Windows 更新失败 0x80070003"}],
    )


def sc_b():
    return mk_obj(
        setupact=SETUPACT_B,
        report="{g} 2026-12-11 18:30:00:000+0800 1 183 101 {g} 200 0 x AGENT_INSTALLING_FAILED 0xC1900204",
        bluebox="SetupHost.exe /Install exit code 0xC1900204",
        events=[{"t": "12-15 23:48", "id": 20, "m": "安装错误 - 0xC1900204"}],
    )


def sc_b2():
    return mk_obj(
        setupact=SETUPACT_B2,
        events=[{"t": "12-15 23:48", "id": 20, "m": "安装错误 - 0xC1900204"}],
    )


def sc_c():
    return mk_obj(events=[{"t": "12-11 21:44", "id": 20,
                           "m": "Microsoft Corporation AudioProcessingObject Driver Update - 0x80070002 文件不存在"}])


def sc_d():
    return mk_obj(pol={"NoAutoUpdate": "1"})


def sc_e():
    return mk_obj(pstate={"PausedFeatureStatus": "1", "PausedQualityStatus": "0"})


def sc_f():
    return mk_obj(free=12.3)


def sc_g():
    o = mk_obj()
    for s in o["svc"]:
        if s["n"] == "wuauserv":
            s["start"] = "Disabled"
    return o


def sc_h():
    return mk_obj(residue={"bt": True, "ws": False, "newos": False})


def sc_i():
    return mk_obj(residue={"bt": True, "ws": False, "newos": False}, running=["SetupHost"])


def sc_j():
    return mk_obj()


def sc_k():
    # 有标准 ESP，同时另有一块非标准类型但不含 BCD 的分区 → 只警告、不改
    extra = part(0, 4, BAD_GPT_B, 300, "", "Unknown", False, BAD_GUID, False, False)
    return mk_obj(parts=[P_ESP, P_MSR, P_C, extra])


def sc_l():
    return mk_obj(events=[{"t": "12-12 08:00", "id": 20, "m": "Windows 更新失败 0x80070070"}],
                  report="{g} 2026-12-12 08:00:00:000+0800 1 183 101 {g} 200 0 x AGENT_DOWNLOAD_FAILED 0x80070070")


def sc_m():
    return mk_obj(events=[{"t": "12-10 08:00", "id": 20, "m": "安装错误 0xC1900101"}])


SCENARIOS = [
    ("A · 0x80070003 + ESP 类型被改写（手册案例 A）", sc_a, "A"),
    ("A+ · 同上但 SYSTEM 卷可见（vols 有匹配 GUID）", sc_a_volvis, "A_VOL"),
    ("A- · 非标准类型分区但缺 BCD/BOOTX64（防改错分区）", sc_a_noident, "A_NOIDENT"),
    ("B · 0xC1900204 + HostIsNewer HardBlock（手册案例 B，不可修）", sc_b, "B"),
    ("B2 · 0xC1900204 仅 MigChoice 不可用（非版本不匹配）", sc_b2, "B2"),
    ("C · 驱动更新 0x80070002（只告警）", sc_c, "C"),
    ("D · 策略禁用 NoAutoUpdate=1", sc_d, "D"),
    ("E · PolicyState 暂停（PausedFeatureStatus=1）", sc_e, "E"),
    ("F · 系统盘空间不足（12.3 GB）", sc_f, "F"),
    ("G · wuauserv 服务被禁用", sc_g, "G"),
    ("H · 存在暂存残留（$WINDOWS.~BT）无失败事件", sc_h, "H"),
    ("I · 更新进程运行中 + 有残留（只读）", sc_i, "I"),
    ("J · 健康机器（无异常）", sc_j, "J"),
    ("K · 标准 ESP + 另一非标准分区无身份（只警告）", sc_k, "K"),
    ("L · 0x80070070 空间不足事件 → S3", sc_l, "L"),
    ("M · 0xC1900101 → S5", sc_m, "M"),
]


def run_diag_scenarios():
    section("1. 诊断分析模拟（analyze_diag，全部注入对象）")
    R = {}
    for title, fn, key in SCENARIOS:
        res = W.analyze_diag(fn())
        R[key] = res
        print("  [%s] stage=%s | bad=%s | unfixable=%s | verdict=%s"
              % (key, (res.get("stage") or {}).get("stage"), res.get("bad"),
                 res.get("unfixable"), (res.get("verdict") or "")[:60]))

    r = R["A"]
    row_esp = row(r, "系统分区（ESP）")
    chk(len(names(r)) == 12, "A：诊断固定 12 项检查（实际 %d 项）" % len(names(r)))
    chk((r["stage"] or {}).get("stage") == "S2", "A：阶段判 S2")
    chk(r["bad"] == 3, "A：bad=3（ESP / setuperr / 失败事件）实际 %s" % r["bad"])
    chk(r["esp"] and r["esp"]["disk"] == 0 and r["esp"]["part"] == 1
        and r["esp"]["gpt"] == "3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b"
        and r["esp"]["ident_ok"],
        "A：esp 候选 = 磁盘0 分区1 且身份验证通过")
    chk("被改写" in r["verdict"] and "ESP" in r["verdict"] and "修复 ESP" in r["advice"],
        "A：结论定位 ESP 被改写 + 建议修复 ESP")
    chk(row_esp.get("status") == "bad" and "卷未出现在 Get-Volume" in row_esp.get("detail", ""),
        "A：ESP 行异常状态 + 卷不可见提示")
    chk(r["unfixable"] is False, "A：可修复（unfixable=False）")
    chk(row(r, "暂存残留").get("status") == "ok", "A：残留行正常")

    r = R["A_VOL"]
    chk("卷可见" in row(r, "系统分区（ESP）").get("detail", ""),
        "A+：匹配到卷 UniqueId 时 ESP 详情显示「卷可见」")

    r = R["A_NOIDENT"]
    chk(r["esp"] is None, "A-：身份未通过 → esp=None（不给修复入口）")
    chk(row(r, "系统分区（ESP）").get("status") == "warn"
        and "不要修改" in row(r, "系统分区（ESP）").get("detail", ""),
        "A-：ESP 行只警告并提示不要修改")
    chk("定位到主因" not in r["verdict"], "A-：结论不能判定成 ESP 主因")

    r = R["B"]
    chk((r["stage"] or {}).get("stage") == "S4", "B：阶段判 S4（setupact HostIsNewer/MigChoice）")
    chk(r["version"]["host_newer"] and r["version"]["hard_block"]
        and r["version"]["target_lower"] and r["version"]["choice_unavail"],
        "B：setupact 解析出 HostIsNewer/HardBlock/target_lower/choice_unavail")
    chk(r["unfixable"] is True and r["bad"] == 2,
        "B：unfixable=True 且 bad=2（版本不匹配 + 失败事件）实际 %s" % r["bad"])
    chk("不可修复" in r["verdict"] and "版本不匹配" in r["verdict"],
        "B：结论明确「不可修复（版本不匹配）」")
    chk("ISO" in r["advice"] and "重试无意义" in r["advice"],
        "B：建议给出正确处理（等匹配包 / 同版本 ISO 就地修复）")
    chk(row(r, "版本匹配（宿主 vs 目标）").get("status") == "bad"
        and "10.0.26100.10251" in row(r, "版本匹配（宿主 vs 目标）").get("detail", ""),
        "B：版本匹配行 bad 且带目标版本号")

    r = R["B2"]
    chk(r["unfixable"] is False and "迁移选项不可用" in r["verdict"],
        "B2：非版本不匹配的 0xC1900204 → 报迁移选项不可用但不标记不可修")
    chk((r["stage"] or {}).get("stage") == "S4", "B2：阶段仍判 S4")

    r = R["C"]
    chk(r["driver_only"] is True and r["bad"] == 0 and "驱动" in r["verdict"],
        "C：驱动 0x80070002 只告警（bad=0，结论指向驱动临时包）")
    chk(row(r, "最近更新失败事件").get("status") == "warn"
        and "驱动包" in row(r, "最近更新失败事件").get("detail", ""),
        "C：失败事件行状态 warn + 标注驱动包")

    r = R["D"]
    chk(row(r, "策略 / 暂停").get("status") == "bad" and "策略禁用" in r["verdict"],
        "D：NoAutoUpdate=1 → 策略行 bad + 结论策略禁用")

    r = R["E"]
    chk(row(r, "策略 / 暂停").get("status") == "warn"
        and "被暂停" in r["verdict"] and r["bad"] == 0,
        "E：PolicyState 暂停 → 警告 + 结论被暂停（不计 bad）")

    r = R["F"]
    chk(row(r, "系统盘空间").get("status") == "bad"
        and "空间不足" in r["verdict"] and r["bad"] == 1,
        "F：剩 12.3 GB → 空间行 bad + 结论空间不足")

    r = R["G"]
    chk(row(r, "更新相关服务").get("status") == "bad"
        and "wuauserv 被禁用" in r["verdict"] and r["bad"] == 1,
        "G：wuauserv 禁用 → 服务行 bad + 结论服务异常")

    r = R["H"]
    chk(row(r, "暂存残留").get("status") == "warn" and "暂存残留" in r["verdict"]
        and "清理失败残留" in r["advice"] and r["bad"] == 0,
        "H：仅残留 → warn + 结论残留 + 建议清理")
    chk(r["residue"].get("bt") is True, "H：residue.bt=True 透传给 UI 门控")

    r = R["I"]
    chk(row(r, "更新运行状态").get("status") == "warn"
        and "SetupHost" in row(r, "更新运行状态").get("detail", ""),
        "I：运行中 → 运行状态行 warn 且点名 SetupHost")
    chk("更新进程正在运行" in r["advice"], "I：建议提示等更新结束再操作")
    chk(r["running"] == ["SetupHost"], "I：running 透传")

    r = R["J"]
    chk(r["bad"] == 0 and r["verdict"] == "未发现明确异常" and r["esp"] is None,
        "J：健康机器 → bad=0 / 未发现明确异常 / esp=None")
    chk((r["stage"] or {}).get("label") == "未能判定", "J：无失败日志 → 阶段未能判定")

    r = R["K"]
    chk(r["esp"] is None and r["bad"] == 0
        and row(r, "系统分区（ESP）").get("status") == "warn",
        "K：标准 ESP + 另一未知类型分区（无 BCD）→ 只警告、esp=None、bad=0")

    r = R["L"]
    chk((r["stage"] or {}).get("stage") == "S3", "L：0x80070070 下载失败 → S3")
    chk("0x80070070" in r["verdict"] and "空间不足" in r["verdict"]
        and "释放" in r["advice"],
        "L：结论带 0x80070070 语义 + 建议释放空间")

    r = R["M"]
    chk((r["stage"] or {}).get("stage") == "S5", "M：0xC1900101 → S5 离线应用/回滚")
    chk("setuperr" in r["advice"], "M：建议查 setuperr 子码与设备")
    return R


# ---------------- esp_fix 模拟 ----------------
def _snap_globals(keys):
    return {k: getattr(W, k) for k in keys}


def _restore(d):
    for k, v in d.items():
        setattr(W, k, v)


def run_esp_sim(tmp):
    section("2. esp_fix 模拟（身份校验 / 备份 / 写入 / diskpart 降级 / 回读 / 拒绝）")
    keys = ("is_admin", "DATA_ROOT", "_read_part", "ps", "run", "_backup_gpt_head", "log_write", "_ps_json")
    orig = _snap_globals(keys)
    try:
        W.DATA_ROOT = tmp
        W.log_write = lambda *a, **k: None

        W.is_admin = lambda: False
        r = W.esp_fix(0, 1, "3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b")
        chk(not r["ok"] and "管理员" in r["note"], "非管理员 → 拒绝")

        W.is_admin = lambda: True
        calls = []
        W.ps = lambda s, timeout=60: (calls.append(s), (0, ""))[1]
        W._read_part = lambda d, p: {"gpt": "3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b",
                                     "ptype": "Unknown", "guid": "g", "bcd": False, "bootx64": True}
        r = W.esp_fix(0, 1, "3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b")
        chk(not r["ok"] and "身份校验未通过" in r["note"] and not calls
            and not os.path.exists(os.path.join(tmp, "backup")),
            "身份校验失败（缺 BCD）→ 拒绝且零写入、不建备份")

        # 已经是标准 ESP → 直接成功、不写
        calls = []
        W._read_part = lambda d, p: {"gpt": W.ESP_GPT, "ptype": "System", "guid": "g",
                                     "bcd": True, "bootx64": True}
        r = W.esp_fix(0, 1, W.ESP_GPT)
        chk(r["ok"] and "无需修改" in r["note"] and not calls,
            "已是标准 ESP → 成功返回「无需修改」且零写入")

        # 正常路径：Set-Partition 成功 + 回读一致
        pre = {"gpt": "3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b", "ptype": "Unknown",
               "guid": "g", "bcd": True, "bootx64": True}
        post = {"gpt": W.ESP_GPT, "ptype": "System", "guid": "g", "bcd": True, "bootx64": True}
        seq = [pre, post]
        W._read_part = lambda d, p: seq.pop(0)
        calls = []
        W.ps = lambda s, timeout=60: (calls.append(s), (0, ""))[1]

        def fake_backup(disk_i, out_bin):
            with open(out_bin, "wb") as f:
                f.write(b"\0" * 64)
            return True
        W._backup_gpt_head = fake_backup
        r = W.esp_fix(0, 1, "3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b")
        chk(r["ok"] and "Set-Partition" in r["note"] and r["ptype"] == "System" and r["bcd"],
            "正常路径：Set-Partition 成功 + 回读 Type=System/BCD ✓")
        chk(any("GptType '{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}'" in c for c in calls),
            "Set-Partition 传参 GptType 带大括号（防 41010）")
        chk(r["rollback"] == "Set-Partition -DiskNumber 0 -PartitionNumber 1 "
                             "-GptType '{3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b}'",
            "回滚命令带原 GUID")
        chk(bool(r["backup"]) and os.path.exists(r["backup"])
            and json.load(open(r["backup"], encoding="utf-8"))["before_gpt"]
            == "3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b",
            "原值 JSON 备份存在且 before_gpt 正确")
        chk(bool(r["gpt_backup"]) and os.path.exists(r["gpt_backup"]),
            "GPT 扇区备份文件存在")

        # diskpart 降级：Set-Partition 回读仍异常 → diskpart → 再回读正常
        seq = [pre, pre, post]
        W._read_part = lambda d, p: seq.pop(0)
        runs = []
        W.run = lambda cmd, timeout=60: (runs.append(cmd), (0, ""))[1]
        r = W.esp_fix(0, 1, "3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b")
        chk(r["ok"] and "diskpart" in r["note"], "Set-Partition 回读不一致 → diskpart 降级成功")
        chk(bool(runs) and runs[0][0] == "diskpart" and "/s" in runs[0]
            and "set id=" + W.ESP_GPT in open(runs[0][2], encoding="ascii").read()
            and "\r\n" in open(runs[0][2], encoding="ascii", newline="").read(),
            "diskpart 脚本含 set id=标准 GUID 且 CRLF 换行")

        # 两种方式都失败
        seq = [pre, pre, pre]
        W._read_part = lambda d, p: seq.pop(0)
        W.run = lambda cmd, timeout=60: (0, "")
        r = W.esp_fix(0, 1, "3ed58cd7-f81f-11d2-ba4b-00a0c93ec93b")
        chk(not r["ok"] and "回读不一致" in r["note"]
            and "Set-Partition -DiskNumber 0" in r["rollback"],
            "双方式都失败 → 如实报回读不一致，仍给回滚命令")

        # _backup_gpt_head 脚本格式（假 ps 按脚本里的输出路径落盘）
        W._backup_gpt_head = orig["_backup_gpt_head"]
        scripts = []

        def fake_ps_script(s, timeout=60):
            scripts.append(s)
            mm = re.search(r"WriteAllBytes\('([^']+)'", s)
            if mm:
                with open(mm.group(1), "wb") as f:
                    f.write(b"X" * 128)
            return 0, "OK 128"
        W.ps = fake_ps_script
        out_bin = os.path.join(tmp, "gpt_probe.bin")
        okb = W._backup_gpt_head(2, out_bin)
        chk(okb and os.path.exists(out_bin) and "PhysicalDrive2" in scripts[-1]
            and "\\\\.\\PhysicalDrive2" in scripts[-1]
            and "LogicalSectorSize" in scripts[-1],
            "_backup_gpt_head 脚本：PhysicalDriveN 路径 + 按逻辑扇区读 34 扇区")
    finally:
        _restore(orig)


# ---------------- residue_clean 模拟 ----------------
def run_residue_sim(tmp):
    section("3. residue_clean 模拟（R2 清理失败残留）")
    keys = ("is_admin", "_ps_json", "log_write")
    orig = _snap_globals(keys)
    try:
        W.log_write = lambda *a, **k: None
        W.is_admin = lambda: False
        r = W.residue_clean()
        chk(not r["ok"] and "管理员" in r["note"], "非管理员 → 拒绝")

        W.is_admin = lambda: True
        W._ps_json = lambda script, timeout=120: (
            {"running": ["SetupHost"], "removed": [], "left": []}, "x")
        r = W.residue_clean()
        chk(not r["ok"] and "更新正在运行" in r["note"], "更新运行中 → 拒绝清理")

        W._ps_json = lambda script, timeout=120: (
            {"running": [], "removed": ["C:\\$WINDOWS.~BT"], "left": []}, "x")
        r = W.residue_clean()
        chk(r["ok"] and "已清理 1 个" in r["note"] and r["removed"],
            "清理成功 → ok + 列出清理目录")

        W._ps_json = lambda script, timeout=120: (
            {"running": [], "removed": [], "left": ["C:\\$WINDOWS.~BT"]}, "x")
        r = W.residue_clean()
        chk(not r["ok"] and "未能删除" in r["note"], "删不掉 → 如实报失败并列出残留")

        W._ps_json = lambda script, timeout=120: (
            {"running": [], "removed": [], "left": []}, "x")
        r = W.residue_clean()
        chk(r["ok"] and "没有需要清理" in r["note"], "无残留 → ok（无需清理）")

        W._ps_json = lambda script, timeout=120: (None, "garbage")
        r = W.residue_clean()
        chk(not r["ok"] and "没有返回结果" in r["note"], "PS 无输出 → 如实报失败")
    finally:
        _restore(orig)


# ---------------- wu_diag 包装 + 证据落盘 ----------------
def run_wrapper_sim(tmp):
    section("4. wu_diag 包装模拟（失败兜底 / 证据 JSON）")
    keys = ("_ps_json", "DATA_ROOT")
    orig = _snap_globals(keys)
    try:
        W.DATA_ROOT = tmp
        W._ps_json = lambda script, timeout=150: (None, "not json at all")
        r = W.wu_diag(save=False)
        chk(not r["ok"] and "没有返回可解析" in r["verdict"] and len(r["checks"]) == 0,
            "采集失败 → ok=False 兜底结论（不抛异常）")

        obj = sc_a()
        W._ps_json = lambda script, timeout=150: (obj, json.dumps(obj, ensure_ascii=False))
        r = W.wu_diag(save=True)
        d = os.path.join(tmp, "backup", "wupdate")
        files = sorted(f for f in os.listdir(d) if f.startswith("diag_") and f.endswith(".json"))
        chk(r["ok"] and len(files) == 1, "wu_diag(save=True) 落一份证据 JSON（实际 %d）" % len(files))
        ev = json.load(open(os.path.join(d, files[0]), encoding="utf-8"))
        chk((ev.get("stage") or {}).get("stage") == "S2" and "ESP" in (ev.get("verdict") or "")
            and "parts" in ev and "vols" in ev,
            "证据 JSON 含 stage / verdict / parts / vols 快照")
    finally:
        _restore(orig)


# ---------------- 页面门控模拟（离屏 Qt） ----------------
def run_ui_sim(R):
    section("5. 系统修复页按钮门控模拟（离屏 Qt，不弹窗不写配置）")
    import app as A
    import server as S_
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    # 不写用户配置：桩掉 settings_save（与其它测试 harness 一致）
    _saved = {"a": A.settings_save, "s": getattr(S_, "settings_save", None),
              "ai": getattr(A, "info", None), "aw": getattr(A, "warn", None),
              "ac": getattr(A, "confirm", None)}
    A.settings_save = lambda *a, **k: None
    if hasattr(S_, "settings_save"):
        S_.settings_save = lambda *a, **k: None
    A.info = lambda *a, **k: None
    A.warn = lambda *a, **k: None
    A.confirm = lambda *a, **k: False

    qapp = QApplication.instance() or QApplication([])
    win = A.MainWindow(settings={}, admin_mode=True, dark=False,
                       sysinfo=A.probe_system_info(qapp))
    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.resize(1180, 760)
    win.show()
    win.goto("sysrepair")
    qapp.processEvents()
    pg = win.pages.get("sysrepair")
    chk(pg is not None and hasattr(pg, "_got_diag"), "系统修复页可实例化")

    def apply(res):
        pg._got_diag(res)
        qapp.processEvents()
        return pg.btn_esp.isEnabled(), pg.btn_residue.isEnabled(), pg.btn_repair.isEnabled(), pg.pill.text()

    e, rs, rp, pl = apply(R["A"])
    chk(e is True and rs is False and rp is True and "异常" in pl,
        "A（ESP 异常可修）→ ESP 可点 / 残留灰 / 常规可点")

    e, rs, rp, pl = apply(R["B"])
    chk(e is False and rs is False and rp is False and "不可修复" in pl,
        "B（版本不匹配不可修）→ 三个修复按钮全禁 + pill 不可修复")

    e, rs, rp, pl = apply(R["A_NOIDENT"])
    chk(e is False, "A-（身份未通过）→ ESP 修复不可点")

    e, rs, rp, pl = apply(R["H"])
    chk(e is False and rs is True and rp is True, "H（仅残留）→ 仅「清理失败残留」可点")

    e, rs, rp, pl = apply(R["I"])
    chk(e is False and rs is False and rp is False and "只读" in pl,
        "I（更新运行中）→ 三个修复按钮全禁 + pill 只读")

    e, rs, rp, pl = apply(R["J"])
    chk(e is False and rs is False and rp is True and "未发现异常" in pl,
        "J（健康）→ ESP/残留灰，常规修复仍可手动点 + pill 未发现异常")

    e, rs, rp, pl = apply(R["B2"])
    chk(rp is True and e is False and rs is False,
        "B2（非版本不匹配的迁移选项不可用）→ 常规修复仍可点")

    # 输出区应带阶段/版本/结论
    pg._got_diag(R["B"])
    txt = pg.out.toPlainText()
    chk("阶段：S4" in txt and "版本：宿主 10.0.26200.0" in txt and "不可修复" in txt,
        "输出区显示阶段 / 宿主与目标版本 / 结论")

    win.hide()
    win.deleteLater()
    qapp.processEvents()
    A.settings_save = _saved["a"]
    if _saved["s"] is not None:
        S_.settings_save = _saved["s"]
    if _saved["ai"] is not None:
        A.info = _saved["ai"]
    if _saved["aw"] is not None:
        A.warn = _saved["aw"]
    if _saved["ac"] is not None:
        A.confirm = _saved["ac"]


def cleanup(tmp):
    try:
        shutil.rmtree(tmp, ignore_errors=True)
    except Exception:
        pass


def main():
    tmp = os.path.join(ROOT, ".workbuddy", "tmp", "sim_wu_%d" % os.getpid())
    os.makedirs(tmp, exist_ok=True)
    try:
        R = run_diag_scenarios()
        run_esp_sim(tmp)
        run_residue_sim(os.path.join(tmp, "residue"))
        run_wrapper_sim(os.path.join(tmp, "wrap"))
        run_ui_sim(R)
    finally:
        cleanup(tmp)
    print()
    print("=" * 64)
    print("模拟结果：通过 %d 项，失败 %d 项" % (PASS[0], len(FAIL)))
    if FAIL:
        for f in FAIL:
            print("  - 失败：" + f)
    try:
        import server as _sv
        _sv.stop_samplers(3.0)
    except Exception:
        pass
    sys.stdout.flush()
    from tests._hard_exit import hard_exit as _hard_exit
    _hard_exit(0 if not FAIL else 1)


if __name__ == "__main__":
    main()
