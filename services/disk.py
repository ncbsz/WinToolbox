# -*- coding: utf-8 -*-
"""disk 只读查询。
"""

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
"""
import concurrent.futures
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
    DATA_ROOT,
    DATA,
    DISK_HIST,
    _CHILD_SEM,
    log_write,
    run,
    _PS_PREFIX,
    ps,
    _k32,
    _SHQUERYRBINFO,
    _IOCTL_STORAGE_QUERY_PROPERTY,
    _INVALID_HANDLE,
    _STORAGE_PROTOCOL_SPECIFIC_DATA,
    _STORAGE_PROPERTY_QUERY_HDR,
    _IOCTL_ATA_PASS_THROUGH_DIRECT,
    _IOCTL_SCSI_PASS_THROUGH_DIRECT,
    _ATA_CMD_SMART,
    _ATA_SMART_READ_DATA,
    _ATA_SMART_LBA_MID,
    _ATA_SMART_LBA_HIGH,
    _ATA_FLAGS_DATA_IN,
    _ATA_FLAGS_DRDY_REQUIRED,
    _SCSI_IOCTL_DATA_IN,
    _ATA_SMART_TIMEOUT,
    _ATA_PASS_THROUGH_DIRECT,
    _SCSI_PASS_THROUGH_DIRECT,
    _ATA_ATTR_NAMES,
    _KNOWN_FOLDERS,
    _KNOWN_FOLDER_CACHE,
    _GUID,
    _guid_from_str,
    known_folder,
)

from services._pure import (
    _SYS_NAME_HINTS,
    _app_kind,
    _norm_path,
)

from services.software import (
    UNINSTALL_ROOTS,
    _SOFTWARE_CACHE,
    _KB_RE,
    _uninst_exe_missing,
    list_software,
    parse_uninstall_cmd,
)


def _in_use_dirs():
    """当前仍「已安装」的程序的安装目录（normcase + normpath）。

    用于删除前的**硬拦截**：这些目录里装的是正在用的软件，删了软件就废了。
    带 120 秒缓存 —— list_software() 要遍历注册表里 300+ 条目，每个残留项都调一次太慢。
    """
    now = time.time()
    if _IN_USE_CACHE["dirs"] and now - _IN_USE_CACHE["at"] < 120:
        return _IN_USE_CACHE["dirs"]
    out = set()
    try:
        for x in (list_software() or []):
            # ⚠️ 只读 location 是不够的：希沃白板 5 的 InstallLocation 是**空字符串**，
            # 但它的 uninstall / icon 都指向 C:\\Program Files (x86)\\Seewo\\EasiNote5\\...
            # 只靠 location 就保护不到它 —— 实测就是这样把整个 Seewo 目录判成残留的。
            for fld in ("location", "uninstall", "quiet", "icon"):
                raw = (x.get(fld) or "").strip()
                if not raw:
                    continue
                p = raw.split('",')[0].strip().strip('"').strip()
                if "," in p:                    # "C:/a/b.exe",0 / ,-12
                    p = p.rsplit(",", 1)[0].strip().strip('"')
                if not p or not os.path.isabs(p):
                    continue
                d = p if os.path.isdir(p) else os.path.dirname(p)
                if not d or not os.path.isdir(d):
                    continue
                _nd = os.path.normcase(os.path.normpath(d))
                out.add(_nd)
                # 再保护一层父目录：多产品共用厂商目录（...\\Seewo\\EasiNote5
                # → ...\\Seewo），否则扫到厂商目录时仍然不匹配。
                _par = os.path.dirname(_nd)
                if _par and len(_par) > 3 and os.path.isdir(_par):
                    out.add(_par)
    except Exception:                                        # noqa: BLE001
        pass
    _IN_USE_CACHE["dirs"] = out
    _IN_USE_CACHE["at"] = now
    return out


_IN_USE_CACHE = {"dirs": set(), "at": 0.0}


# 全机「卸载残留」扫描（孤儿项 / 残留检测）
#
# 与 residual_scan 的分工：那个是「卸载某个程序之后」针对它的复查；
# 本函数不需要任何选中项，直接找整机里**已经失去主人**的东西：
#   A 孤儿卸载项  —— ARP 里有条目，但它的卸载程序已经不存在了（最确定的残留）
#   B 孤儿启动项 / 孤儿服务 —— 指向的可执行文件已不存在
#   C 失效快捷方式 —— 桌面 / 开始菜单里指向不存在目标的 .lnk
#   D 疑似残留目录 —— 常见位置下没有任何已注册程序认领的目录（需人工确认，
#      默认不勾选）
# 结果结构与 residual_scan 一致，可直接交给同一个清理对话框（复用安全白名单）。
_IMMUNE_DIRS = {
    "windows", "windowsapps", "winsxs", "temp", "tmp", "cache", "drivers",
    # 容器型目录：它们只是"放东西的地方"，本身永远不是程序残留
    "programs", "program files", "packages", "downloads", "documents",
    "desktop", "appdata", "local", "roaming", "locallow", "public", "default",
    "common files", "internet explorer", "windows nt", "windows defender",
    "windows mail", "windows media player", "windows portable devices",
    "windows security", "windows photo viewer", "windows sidebar",
    "microsoft", "microsoft corporation", "microsoft office", "microsoft edge",
    "microsoft.net", "msbuild", "reference assemblies", "windows kits",
    "uninstall information", "installshield installation information",
    "package cache", "nvidia", "nvidia corporation", "intel", "amd", "realtek",
    "google", "mozilla", "apple", "adobe", "all users",
    "modifiablewindowsapps", "systemapps", "node_modules", "dotnet",
    "windows powershell", "crashdumps", "connecteddevicesplatform",
    # 盘根上的系统级目录 —— 漏在名单外过一次就会被当成"疑似残留"扫出来，
    # 而这几个一旦被删就是整机级灾难（用户目录 / 程序数据 / 回收站 / 恢复分区）。
    "users", "programdata", "perflogs", "recovery", "msocache",
    "documents and settings", "config.msi", "onedrivetemp",
    "system volume information", "$recycle.bin",
}


# 盘根直接子项里的硬保护名单：无论扫描端怎么给，清理端都拒绝
_DRIVE_ROOT_PROTECTED = {
    "users", "programdata", "perflogs", "recovery", "msocache", "config.msi",
    "documents and settings", "system volume information", "$recycle.bin",
    "onedrivetemp", "windows", "program files", "program files (x86)",
}


def _never_delete_paths():
    """「绝对不许删」的完整路径集合（规范化后精确比对）。
    """
    out = set()
    for k in ("USERPROFILE", "PUBLIC", "ProgramData", "ProgramFiles",
              "ProgramFiles(x86)", "LOCALAPPDATA", "APPDATA", "windir",
              "SystemRoot", "TEMP", "TMP", "OneDrive"):
        v = os.environ.get(k)
        if v:
            n = _norm_path(v)
            if n:
                out.add(n)
    up = os.environ.get("USERPROFILE") or ""
    pub = os.environ.get("PUBLIC") or r"C:\Users\Public"
    for base, subs in ((up, ("Desktop", "Documents", "Downloads",
                             r"AppData\LocalLow", r"AppData\Roaming",
                             r"AppData\Roaming\Microsoft\Windows\Start Menu")),
                       (pub, ("Desktop",))):
        if not base:
            continue
        for s in subs:
            n = _norm_path(os.path.join(base, s))
            if n:
                out.add(n)
    for d in ("C", "D", "E", "F", "G"):
        n = _norm_path(d + ":\\")
        if n:
            out.add(n)
    out.discard("")
    return out


_NEVER_DELETE = _never_delete_paths()


# 目录名以这些开头的一律保护。**不含 "."** —— `.vscode` / `.gradle` 这类
# 用户主目录点目录是合法的残留候选（residual_scan 专门扫它们），不能被误杀。
_PROTECT_PREFIXES = ("windows", "microsoft", "system32", "syswow64", "$")


def _is_protected_dir(path):
    """这个路径是否属于「系统 / 容器目录」—— 任何层级都判，不只看盘根一层。
    """
    np = _norm_path(path)
    if not np:
        return True
    if np in _NEVER_DELETE:
        return True
    base = os.path.basename(np)
    if not base:
        return True
    if base in _DRIVE_ROOT_PROTECTED or base in _IMMUNE_DIRS:
        return True
    if base.startswith(_PROTECT_PREFIXES):
        return True
    par = os.path.dirname(np)
    if not par or re.fullmatch(r"[a-z]:", par):
        return True                       # 盘根本身（或只剩盘符）
    if os.path.basename(par) == "users":
        return True                       # C:\Users\<任意> —— 用户配置根
    # ⚠️ 仍「已安装」的软件的安装目录 → 目录里是软件本体，绝不是残留。
    # 踩过：希沃白板 5 正常装着，扫描却把整个 C:\Program Files (x86)\Seewo
    # 列为待删（1.4 GB），点一下就把在用的软件删了。
    try:
        if np in _in_use_dirs():
            return True
    except Exception:                                        # noqa: BLE001
        pass
    return False


def _parse_nvme_smart(raw):
    """解析 NVMe SMART / Health Information Log（512 字节）。
    ⚠️ 这里踩过一个很实的坑（用户反馈"健康度数值根本不对"）：
       原实现把 96 当通电小时、把 144 当介质错误 —— 那两处其实是
       **控制器忙时（分钟）**和**不安全关机次数**。结果通电时间小得离谱，
       而"介质错误数"变成了关机次数（几十上百）→ 直接触发健康度降级判定。
       16 字节的计数器只取低 8 字节（高位实际用不到，2^64 小时不可能达到）。

    """
    if not raw or len(raw) < 192:
        return None
    # ⚠️ 全 0 = ioctl 报成功但驱动没真回填数据。此时 raw[5]=0 会被读成
    # 「磨损 0%」→ 界面显示「健康 100%」，把一块有磨损的盘说成全新 ——
    # 这是最坏的一种撒谎（和 ATA 那边 `if not any(b)` 同一道守卫）。
    if not any(raw[:192]):
        return None
    kelvin = raw[1] | (raw[2] << 8)
    temp = (round(kelvin - 273.15, 1) if kelvin else None)
    used = raw[5]
    hours = int.from_bytes(raw[128:136], "little")      # 128-143 的低 8 字节
    media_err = int.from_bytes(raw[160:168], "little")  # 160-175 的低 8 字节
    # NVMe 没有 ATA 的「读错误/写错误」计数器，只有「介质错误」。它真正对应的是
    # Data Units Read/Written（数据量，单位 512KB×1000）。AIDA64 对 NVMe 盘显示的
    # 就是这两个，而不是读/写错误数。
    data_read = int.from_bytes(raw[32:40], "little") * 512000   # 32-47 的低 8 字节
    data_write = int.from_bytes(raw[48:56], "little") * 512000  # 48-63 的低 8 字节
    power_cycles = int.from_bytes(raw[112:120], "little")       # 112-127 通电次数
    if not (0 <= power_cycles <= 10000000):
        power_cycles = None
    return {
        "nvme": True,
        "power_cycles": power_cycles,
        "temp": temp if (temp is not None and 0.0 < temp <= 110.0) else None,
        "hours": hours if 0 <= hours <= 200000 else None,
        "wear": used,                       # Percentage Used（0=全新，100=寿命耗尽）
        "spare": raw[3],                    # 可用备件百分比
        "crit": raw[0],                     # Critical Warning 位图
        "media_err": media_err,
        "data_read": data_read,             # 数据读取量（字节，Data Units Read × 512KB）
        "data_write": data_write,           # 数据写入量（字节）
        # 与 _disk_health_verdict 的口径对齐（<70% 才算不良），否则会出现
        # 「结论说警告、健康度却显示良好」的自相矛盾
        "health_ok": (raw[0] == 0 and used <= 90),   # 与 verdict 的"不良"线对齐
        # NVMe 没有 ATA 那种属性表，但详情页要统一展示 → 把关键字段做成同形状
        # （id/name/value/worst/raw/fail），UI 一套表格同时吃两种盘。
        "attrs": [
            {"id": 0x01, "name": "严重警告", "value": raw[0], "worst": None,
             "raw": raw[0], "raw_hex": "%02x" % raw[0], "fail": raw[0] != 0},
            {"id": 0x02, "name": "综合温度(K)", "value": None, "worst": None,
             "raw": kelvin, "raw_hex": "", "fail": False},
            {"id": 0x03, "name": "可用备用(%)", "value": raw[3], "worst": None,
             "raw": raw[3], "raw_hex": "", "fail": raw[3] < raw[4]},
            {"id": 0x04, "name": "备用阈值(%)", "value": raw[4], "worst": None,
             "raw": raw[4], "raw_hex": "", "fail": False},
            {"id": 0x05, "name": "已用寿命(%)", "value": used, "worst": None,
             "raw": used, "raw_hex": "", "fail": used > 90},
            {"id": 0x0C, "name": "通电小时", "value": None, "worst": None,
             "raw": hours, "raw_hex": "", "fail": False},
            {"id": 0x0D, "name": "通电次数", "value": None, "worst": None,
             "raw": power_cycles, "raw_hex": "", "fail": False},
            {"id": 0x0E, "name": "媒体错误数", "value": None, "worst": None,
             "raw": media_err, "raw_hex": "", "fail": media_err > 0},
        ],
    }


def _nvme_smart(disk_no):
    """读 NVMe SMART/Health 日志页，返回真实 磨损/温度/通电小时/剩余备件。

    成功 → `_parse_nvme_smart()` 的 dict（含 `nvme=True` 与 temp/hours/wear/...）。
    失败 → `{"ok": False, "reason": <分类>, "error": <可读原因>}`：
        open_failed   打不开盘句柄（占用/无权限）
        ioctl_failed  STORAGE_PROPERTY_QUERY 被驱动拒绝（驱动不支持 NVMe 日志页）
        all_zero      ioctl 报成功但驱动把前 192 字节回填成全 0（没真给数据）
        parse_failed  回填了数据但解析不出（异常日志页）
    这样 disk_smart 能区分「驱动不给」和「固件字段为 0」，而不是一律静默 None。
    """
    try:
        no = int(str(disk_no).strip())
    except (TypeError, ValueError):
        return {"ok": False, "reason": "bad_dev", "error": "盘号无效"}
    if no < 0 or no > 64:
        return {"ok": False, "reason": "bad_dev", "error": "盘号越界"}
    h = _k32.CreateFileW(r"\\.\PhysicalDrive%d" % no,
                         0x80000000 | 0x40000000,     # GENERIC_READ|WRITE
                         0x1 | 0x2,                   # FILE_SHARE_READ|WRITE
                         None, 3, 0, None)            # OPEN_EXISTING
    if not h or h == _INVALID_HANDLE:
        return {"ok": False, "reason": "open_failed",
                "error": "打不开盘句柄（可能被占用或无权限）"}
    try:
        psd_sz = ctypes.sizeof(_STORAGE_PROTOCOL_SPECIFIC_DATA)
        hdr_sz = ctypes.sizeof(_STORAGE_PROPERTY_QUERY_HDR)   # 8
        data_len = 512
        total = hdr_sz + psd_sz + data_len
        buf = ctypes.create_string_buffer(total)
        ctypes.memset(buf, 0, total)
        hdr = _STORAGE_PROPERTY_QUERY_HDR.from_buffer(buf, 0)
        hdr.PropertyId = 50          # StorageDeviceProtocolSpecificProperty（读设备，不是适配器/控制器）
        hdr.QueryType = 0            # PropertyStandardQuery
        psd = _STORAGE_PROTOCOL_SPECIFIC_DATA.from_buffer(buf, hdr_sz)
        psd.ProtocolType = 3         # ProtocolTypeNvme
        psd.DataType = 2             # NVMeDataTypeLogPage
        psd.ProtocolDataRequestValue = 2      # SMART / Health Information
        psd.ProtocolDataOffset = psd_sz
        psd.ProtocolDataLength = data_len
        ret = wt.DWORD(0)
        ok = _k32.DeviceIoControl(h, _IOCTL_STORAGE_QUERY_PROPERTY, buf, total,
                                  buf, total, ctypes.byref(ret), None)
        if not ok:
            return {"ok": False, "reason": "ioctl_failed",
                    "error": "STORAGE_PROPERTY_QUERY 失败（Win32 %d）"
                             % ctypes.get_last_error()}
        off = hdr_sz + psd.ProtocolDataOffset
        raw = bytes(buf[off:off + data_len])
        parsed = _parse_nvme_smart(raw)
        if parsed is None:
            if not any(raw[:192]):
                return {"ok": False, "reason": "all_zero",
                        "error": "驱动回填前 192 字节全 0（未真给 SMART 数据）"}
            return {"ok": False, "reason": "parse_failed", "error": "日志页解析失败"}
        return parsed
    except Exception as e:
        return {"ok": False, "reason": "exception", "error": str(e).strip()[:80]}
    finally:
        try:
            _k32.CloseHandle(h)
        except Exception:
            pass


def _ata_taskfile(subcmd=None):
    """返回 ATA **SMART READ DATA / READ THRESHOLDS**（命令 0xB0）要填的 8 字节任务文件。
    `subcmd` 默认 0xD0（READ DATA）；READ THRESHOLDS 传 0xD1，其余寄存器（含固定签名）相同。
    """
    return (_ATA_SMART_READ_DATA if subcmd is None else subcmd, 0x01,
            _ATA_SMART_LBA_HIGH, _ATA_SMART_LBA_MID, _ATA_SMART_LBA_HIGH,
            0x00, _ATA_CMD_SMART, 0x00)


def _ata_scsi_cdb(subcmd=None):
    """返回 **ATA PASS-THROUGH(16)**（opcode 0x85）的 16 字节 CDB。
    `subcmd` 默认 0xD0（READ DATA）；READ THRESHOLDS 传 0xD1（只换 FEATURES 字节）。
                   （bit0 = EXTEND，这里必须 0：不用 48 位扩展寄存器）
        [2]  0x2E  bit5 CK_COND | bit3 T_DIR(设备→主机) | bit2 BYT_BLOK |
                   T_LENGTH(bit1-0) = 2（长度放在 FEATURES 寄存器）
        [3]  0xD0  FEATURES        ← SMART READ DATA
        [4]  0x00  FEATURES(ext)   ← EXTEND=0，高字节必须为 0
        [5]  0x01  SECTOR COUNT
        [6]  0x00  SECTOR COUNT(ext)
        [7]  0xC2  LBA LOW         ┐
        [8]  0x00  LBA LOW(ext)    │
        [9]  0x4F  LBA MID         ├ 固定签名 C2 4F C2（低字节放奇数位）
        [10] 0x00  LBA MID(ext)    │
        [11] 0xC2  LBA HIGH        ┘
        [12] 0x00  LBA HIGH(ext)
        [13] 0x00  DEVICE
        [14] 0xB0  COMMAND         ← SMART
        [15] 0x00  CONTROL

    ⚠️ 两个高频错法（审计里的"非零项集合"断言专门抓它们）：
       · 把寄存器填到**偶数位**（那是 48 位 LBA 布局，桥接芯片会当另一条命令）；
       · 误设 EXTEND 位（bit0 of [1]）→ 让盘去看 [4]/[6]/[8]/[10]/[12] 的高字节。

    """
    _cdb = bytearray(16)
    for _i, _v in ((0, 0x85), (1, 0x08), (2, 0x2E),
                   (3, _ATA_SMART_READ_DATA if subcmd is None else subcmd), (5, 0x01),
                   (7, _ATA_SMART_LBA_HIGH), (9, _ATA_SMART_LBA_MID),
                   (11, _ATA_SMART_LBA_HIGH), (14, _ATA_CMD_SMART)):
        _cdb[_i] = _v
    return bytes(_cdb)


def _parse_ata_smart(raw):
    """解析 ATA **SMART READ DATA**（命令 0xB0/0xD0）返回的 512 字节。
    为什么只挑这几个属性（DiskInfo 判「注意/不良」看的就是它们）：

    ⚠️ 这两个属性的归一化 value 语义一致（100 = 全新），所以统一用 `100 - value`
       换算成 wear（已用 %），只是 0xE7 更通用、0xE9 只有部分老 Intel 盘报 ——
       所以 0xE7 优先、0xE9 兜底。别把 0xE9 的 value 当"已用 %"直接读，
       那样新盘会被算成磨损 0%、老盘算成磨损 100%，结论正好反了。

    """
    if not raw:
        return None
    try:
        b = bytes(raw)
    except (TypeError, ValueError):
        return None
    # 属性表最后一条的 raw 结束于 2 + 29*12 + 11 = 361，所以至少需要 362 字节
    if len(b) < 362:
        return None
    # 全 0 = 盘没吐数据（ioctl 报成功但缓冲区没被回填），此时返回一堆 0 会被
    # 上层当成「健康、零错误」—— 那是最坏的一种撒谎。
    if not any(b):
        return None
    attrs = {}
    table = []                            # 完整属性表（给「SMART 详情」弹窗用）
    _seen_tbl = set()
    for i in range(30):
        off = 2 + i * 12
        aid = b[off]
        if aid == 0:
            continue                      # 空槽
        if aid in attrs:
            continue                      # 同一属性重复出现时以第一条为准
        attrs[aid] = b[off + 5:off + 11]  # 只要 raw（6 字节），别的不参与计算
        if aid in _seen_tbl:
            continue
        _seen_tbl.add(aid)
        _flags = int.from_bytes(b[off + 1:off + 3], "little")
        _r6 = b[off + 5:off + 11]
        # 温度类属性的 raw 是「多字节含义不同」：0xC2/0xBE/0xEA 的 raw[0] 才是摄氏度，
        # 低 4 字节整数是垃圾值（温度 41℃ 的 raw 低 4 字节会变成 51241）。
        # 这里按属性号单独解释，详情弹窗直接显示 raw 字段即可。
        if aid in (0xC2, 0xBE, 0xEA):
            _raw_val = _r6[0]                       # 摄氏度（单字节）
        else:
            # 48 位完整值：计数类（0x05/0xC5/0xC6）值不大时高 2 字节是 0、结果不变；
            # 大数类（0xF1 总 LBA 写入 / 0xF2 总 LBA 读取）超过 4GB 用低 4 字节会截断。
            _raw_val = int.from_bytes(_r6, "little")
        table.append({"id": aid,
                      "name": _ATA_ATTR_NAMES.get(aid) or ("属性 0x%02X" % aid),
                      "value": b[off + 3],        # 归一化当前值（越大越好）
                      "worst": b[off + 4],        # 历史最差
                      "raw": _raw_val,
                      "raw_hex": _r6.hex(),
                      "fail": bool(_flags & 0x04)})   # 已跌破阈值
    table.sort(key=lambda x: x["id"])
    value_of = {}
    for i in range(30):
        off = 2 + i * 12
        aid = b[off]
        if aid and aid not in value_of:
            value_of[aid] = b[off + 3]    # 归一化当前值

    def _raw32(aid):
        """取属性 raw 的**低 4 字节**小端整数；属性不存在 → None。"""
        r6 = attrs.get(aid)
        if r6 is None or len(r6) < 4:
            return None
        return int.from_bytes(r6[:4], "little")

    # ---- 磨损（已用 %）：0xE7 优先，没有再看 0xE9 -------------------------
    wear = None
    for aid in (0xE7, 0xE9):
        v = value_of.get(aid)
        if v is None:
            continue
        if 0 <= v <= 100:                 # 0~100 之外的值不可信（老盘常见 200/253）
            wear = int(100 - v)
            break
    hours = _raw32(0x09)
    if hours is not None and not (0 <= hours <= 200000):
        hours = None                      # 明显离谱（盘没填 / 计数器回绕）→ 当读不到
    # ---- 通电次数（0x0D）与主机总读写量（0xF1 写入 / 0xF2 读取，LBA 数）--------
    power_cycles = _raw32(0x0D)
    if power_cycles is not None and not (0 <= power_cycles <= 10000000):
        power_cycles = None
    # 0xF1/0xF2 是 6 字节 LBA 计数（**不是**低 4 字节），按 512 字节/扇区换算。
    # 0 或缺失多为厂商没填 → 当读不到（显示 —，不报「0 字节」假数据）。
    def _total_bytes(aid):
        r6 = attrs.get(aid)
        if r6 is None or len(r6) < 6:
            return None
        n = int.from_bytes(r6[:6], "little")
        if not (0 < n < (1 << 40)):
            return None
        return n * 512

    data_write = _total_bytes(0xF1)
    data_read = _total_bytes(0xF2)
    media_err = _raw32(0x05)
    if media_err is not None and not (0 <= media_err <= 2 ** 31 - 1):
        media_err = None
    pending = _raw32(0xC5)
    if pending is not None and not (0 <= pending <= 2 ** 31 - 1):
        pending = None
    uncorr = _raw32(0xC6)
    if uncorr is not None and not (0 <= uncorr <= 2 ** 31 - 1):
        uncorr = None
    # ---- 温度：0xC2 的 raw[0]（摄氏度，单字节）---------------------------
    temp = None
    _r6 = attrs.get(0xC2)
    if _r6:
        _t = _r6[0]
        if 0 < _t <= 110:                 # 0 = 盘没填；>110 只可能是脏数据
            temp = _t
    return {
        "ata": True,
        "wear": wear,
        "hours": hours,
        "power_cycles": power_cycles,
        "data_read": data_read,
        "data_write": data_write,
        "media_err": media_err,
        "pending": pending,
        "uncorr": uncorr,
        "temp": temp,
        "spare": None,                    # ATA 没有「可用备件百分比」这个概念
        # 与 _disk_health_verdict 的口径对齐：只要出现重映射/待映射/不可校正
        # 扇区就**不**轻言健康（这三项都是 DiskInfo 判 Caution 的原始依据）。
        # ⚠️ 别漏掉 uncorr：uncorr>0 而 media_err/pending 为 0 的盘确实是坏的。
        # 只记录信号，供将来/外部消费；**降级判定走 _disk_health_verdict 的 errs**，
        # 别往这里加降级逻辑 —— 那会和 verdict 形成两套口径，早晚打架。
        "health_ok": ((media_err or 0) == 0 and (pending or 0) == 0
                      and (uncorr or 0) == 0),
        # 完整属性表（详情弹窗用）。注意这里**不是**为了改判定 —— 判定仍只用
        # 上面那几个字段；`attrs` 纯粹给用户看的原始数据。
        "attrs": table,
    }


def _ata_smart(disk_no):
    """读 ATA SMART 属性表（512 字节），返回 _parse_ata_smart 的结果或 None。
    """
    try:
        no = int(str(disk_no).strip())
    except (TypeError, ValueError):
        return None
    if no < 0 or no > 64:
        return None
    try:
        h = _k32.CreateFileW(r"\\.\PhysicalDrive%d" % no,
                             0x80000000 | 0x40000000,   # GENERIC_READ|WRITE
                             0x1 | 0x2,                 # FILE_SHARE_READ|WRITE
                             None, 3, 0, None)          # OPEN_EXISTING
    except Exception:
        return None
    if not h or h == _INVALID_HANDLE:
        return None
    try:
        res = _ata_smart_via_ata(h)
        if res:
            _apply_ata_thresholds(res, _ata_read_block(h, _ATA_SMART_READ_THRESHOLDS))
            return res
        res = _ata_smart_via_scsi(h)
        if res:
            _apply_ata_thresholds(res, _ata_read_block(h, _ATA_SMART_READ_THRESHOLDS, "scsi"))
        return res
    except Exception:
        return None                       # 刻意静默：读不到就当没发生
    finally:
        try:
            _k32.CloseHandle(h)
        except Exception:
            pass


def _ata_smart_via_ata(h):
    """第 1 层：IOCTL_ATA_PASS_THROUGH_DIRECT 直发 ATA SMART READ DATA。
    寄存器填法（ATA 规范要求 SMART 命令必须带这套签名，否则盘直接忽略）：

    ⚠️ AtaFlags 有两档：部分 SATA 控制器驱动（Intel RST 等）会校验设备 DRDY
       位，只给 ATA_FLAGS_DATA_IN(0x02) 会直接 ERROR_INVALID_PARAMETER；补上
       ATA_FLAGS_DRDY_REQUIRED(0x01) 才放行。所以这里两档各试一次 —— 每轮都必须
       重新 memset 结构体和数据缓冲区（上一轮已被驱动回填 CurrentTaskFile /
       DataTransferLength，不清零会污染下一轮判断）。

    """
    for _flags in (_ATA_FLAGS_DATA_IN,
                   _ATA_FLAGS_DATA_IN | _ATA_FLAGS_DRDY_REQUIRED):
        data = ctypes.create_string_buffer(512)
        ctypes.memset(data, 0, 512)
        req = _ATA_PASS_THROUGH_DIRECT()
        ctypes.memset(ctypes.byref(req), 0, ctypes.sizeof(req))
        req.Length = ctypes.sizeof(req)
        req.AtaFlags = _flags
        req.DataTransferLength = 512
        req.TimeOutValue = _ATA_SMART_TIMEOUT   # 秒；两层共用，见常量定义处的注释
        req.DataBuffer = ctypes.cast(data, ctypes.c_void_p)
        for _i, _v in enumerate(_ata_taskfile()):
            req.CurrentTaskFile[_i] = _v
        ret = wt.DWORD(0)
        _sz = ctypes.sizeof(req)
        ok = _k32.DeviceIoControl(h, _IOCTL_ATA_PASS_THROUGH_DIRECT,
                                  ctypes.byref(req), _sz,
                                  ctypes.byref(req), _sz,
                                  ctypes.byref(ret), None)
        if not ok:
            continue                      # 该档被驱动拒绝 → 换下一档
        # 状态寄存器 bit0 = ERR：命令被盘拒绝（比如这是块 NVMe/RAID 虚拟盘）
        if req.CurrentTaskFile[6] & 0x01:
            continue
        if not (0 < req.DataTransferLength <= 512):
            continue                      # 传输长度为 0 = 什么都没读到
        res = _parse_ata_smart(data.raw[:512])
        if res:
            return res
    return None


def _ata_smart_via_scsi(h):
    """第 2 层：SCSI_PASS_THROUGH_DIRECT + CDB ATA PASS-THROUGH(16)。
    """
    data = ctypes.create_string_buffer(512)
    ctypes.memset(data, 0, 512)
    req = _SCSI_PASS_THROUGH_DIRECT()
    ctypes.memset(ctypes.byref(req), 0, ctypes.sizeof(req))
    req.Length = ctypes.sizeof(req)
    req.CdbLength = 16
    req.SenseInfoLength = 0
    req.DataIn = _SCSI_IOCTL_DATA_IN
    req.DataTransferLength = 512
    req.TimeOutValue = _ATA_SMART_TIMEOUT   # 秒；与 ATA 层同一个常量
    req.DataBuffer = ctypes.cast(data, ctypes.c_void_p)
    for _i, _v in enumerate(_ata_scsi_cdb()):
        req.Cdb[_i] = _v
    ret = wt.DWORD(0)
    _sz = ctypes.sizeof(req)
    ok = _k32.DeviceIoControl(h, _IOCTL_SCSI_PASS_THROUGH_DIRECT,
                              ctypes.byref(req), _sz,
                              ctypes.byref(req), _sz,
                              ctypes.byref(ret), None)
    if not ok:
        return None
    if req.ScsiStatus != 0x00:            # 非 GOOD 一律当失败（sense 已放弃解析）
        return None
    if req.DataTransferLength <= 0:       # 有驱动回填 0 表示"一个字节都没读到"
        return None
    return _parse_ata_smart(data.raw[:512])


_ATA_SMART_READ_THRESHOLDS = 0xD1


def _parse_ata_thresholds(raw):
    """解析 SMART READ THRESHOLDS 512 字节：2 字节修订号后 30×12 字节，
    每条 byte0 = 属性 ID、byte1 = 阈值。全 0 / 长度不足 → {}。"""
    if not raw or len(raw) < 362:
        return {}
    if not any(raw):
        return {}
    out = {}
    for i in range(30):
        off = 2 + i * 12
        aid = raw[off]
        if aid:
            out[aid] = raw[off + 1]
    return out


def _ata_read_block(h, subcmd, via="ata"):
    """同句柄再读一个 512 字节 SMART 块（READ THRESHOLDS 0xD1）。
    失败静默返回 None（阈值只是辅助列，读不到时界面显示「—」）。"""
    for _flags in ((_ATA_FLAGS_DATA_IN, _ATA_FLAGS_DATA_IN | _ATA_FLAGS_DRDY_REQUIRED)
                   if via == "ata" else (None,)):
        data = ctypes.create_string_buffer(512)
        ctypes.memset(data, 0, 512)
        ret = wt.DWORD(0)
        if via == "ata":
            req = _ATA_PASS_THROUGH_DIRECT()
            ctypes.memset(ctypes.byref(req), 0, ctypes.sizeof(req))
            req.Length = ctypes.sizeof(req)
            req.AtaFlags = _flags
            req.DataTransferLength = 512
            req.TimeOutValue = _ATA_SMART_TIMEOUT
            req.DataBuffer = ctypes.cast(data, ctypes.c_void_p)
            for _i, _v in enumerate(_ata_taskfile(subcmd)):
                req.CurrentTaskFile[_i] = _v
            _sz = ctypes.sizeof(req)
            ok = _k32.DeviceIoControl(h, _IOCTL_ATA_PASS_THROUGH_DIRECT,
                                      ctypes.byref(req), _sz, ctypes.byref(req), _sz,
                                      ctypes.byref(ret), None)
            if not ok or (req.CurrentTaskFile[6] & 0x01):
                continue
            if not (0 < req.DataTransferLength <= 512):
                continue
        else:
            req = _SCSI_PASS_THROUGH_DIRECT()
            ctypes.memset(ctypes.byref(req), 0, ctypes.sizeof(req))
            req.Length = ctypes.sizeof(req)
            req.CdbLength = 16
            req.SenseInfoLength = 0
            req.DataIn = _SCSI_IOCTL_DATA_IN
            req.DataTransferLength = 512
            req.TimeOutValue = _ATA_SMART_TIMEOUT
            req.DataBuffer = ctypes.cast(data, ctypes.c_void_p)
            for _i, _v in enumerate(_ata_scsi_cdb(subcmd)):
                req.Cdb[_i] = _v
            _sz = ctypes.sizeof(req)
            ok = _k32.DeviceIoControl(h, _IOCTL_SCSI_PASS_THROUGH_DIRECT,
                                      ctypes.byref(req), _sz, ctypes.byref(req), _sz,
                                      ctypes.byref(ret), None)
            if (not ok) or req.ScsiStatus != 0x00 or req.DataTransferLength <= 0:
                continue
        raw = bytes(data.raw[:512])
        if any(raw):
            return raw
    return None


def _apply_ata_thresholds(res, raw):
    """把阈值表写进属性行（thresh 键）；读不到时不写。"""
    th = _parse_ata_thresholds(raw) if raw else {}
    for a in res.get("attrs") or []:
        a["thresh"] = th.get(a.get("id"))
    return res


_DISK_SMART = {"v": None, "t": 0.0, "err": ""}


def _disk_health_verdict(r):
    """按 CrystalDiskInfo 的口径给「健康度」。
    """
    wear = r.get("wear")
    if wear is None:
        # 读不到磨损时用 WMI 的 HealthStatus 兜底，但它是英文枚举（Healthy/
        # Warning/Unhealthy），必须转成中文 —— 界面上蹦个 "Healthy" 很突兀。
        raw = (r.get("health") or "").strip()
        _zh = {"healthy": "良好", "warning": "注意", "unhealthy": "不良",
               "unknown": "未知", "": ""}
        return (None, _zh.get(raw.lower()) or raw or "未知")
    pct = max(0, min(100, 100 - int(wear)))
    spare = r.get("spare")
    # pending/uncorr 是 ATA 的「待映射 / 不可校正扇区」—— 只要不是 0 就说明盘
    # 已经遇到读不稳的扇区，和 media_err（已重映射）同等严重，一起计入 errs。
    # 老调用方传的 dict 没这两个键 → r.get() 得 None → 按 0 计，不影响原判定。
    errs = sum(int(r.get(k) or 0)
               for k in ("media_err", "read_err", "write_err", "pending", "uncorr"))
    # ⚠️ WMI 的 HealthStatus 不只是"有没有 SMART"——它已经把
    # MSStorageDriver_FailurePredictStatus（预测失败）、重映射扇区超阈值这些
    # 综合进去了。所以哪怕寿命百分比还很漂亮，只要 WMI 说 Warning/Unhealthy
    # 就必须压过数字降级，否则会出现「盘快坏了但界面显示健康 97%」。
    _h = (r.get("health") or "").strip().lower()
    if _h == "unhealthy":
        return (pct, "不良")
    if _h == "warning":
        return (pct, "注意")
    # ⚠️ 阈值别学"90% 就注意"：健康 SSD 用两年普遍剩 85~95%，那样会把大量
    # 正常盘误标成「注意」（DiskInfo 本身也不这么判 —— 它的 Caution 看的是
    # 重映射/待映射扇区这类 SMART 关键属性，不是剩余寿命百分比）。
    # 寿命百分比只做粗档提示：<10% 才是真的要换，<20% 值得留意。
    if pct < 10 or (spare is not None and spare < 10):
        verdict = "不良"
    elif pct < 20 or errs > 0:
        verdict = "注意"          # 寿命见底，或出过介质错误 → 至少要让人看一眼
    else:
        verdict = "良好"
    return (pct, verdict)


def disk_health_history():
    """读磁盘健康历史：{dev: [{"t": 时间戳, "pct": 健康度|null, "temp": 温度|null}, ...]}。

    读不到/文件坏 → 返回空 dict（历史只是参考，坏了不该让界面报错）。
    """
    try:
        with open(DISK_HIST, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _disk_hist_append(rows):
    """把本次采样追加进历史，返回更新后的 dict。
    """
    hist = disk_health_history()
    now = int(time.time())
    changed = False
    for r in rows:
        dev = str(r.get("dev"))
        pct, temp = r.get("health_pct"), r.get("temp")
        verdict = r.get("verdict") or ""
        # 非管理员时 pct/temp 都读不到，但**档位**是有的（来自 WMI HealthStatus）——
        # 档位从「良好」掉到「注意」本身就是最有价值的信号，别把它跳过去。
        if pct is None and temp is None and not verdict:
            continue                      # 真的什么都没读到，不记空样本
        seq = hist.get(dev) or []
        last = seq[-1] if seq else None
        if (last is not None and last.get("pct") == pct
                and last.get("temp") == temp and last.get("v") == verdict):
            continue
        seq.append({"t": now, "pct": pct, "temp": temp, "v": verdict})
        hist[dev] = seq[-720:]
        changed = True
    if changed:
        try:
            tmp = DISK_HIST + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(hist, f, ensure_ascii=False)
            os.replace(tmp, DISK_HIST)
        except OSError:
            pass                          # 刻意静默：历史写入失败不该弹框打断刷新
    return hist


def _smart_hist_path():
    return os.path.join(DATA_ROOT, "smart_history.json")


def smart_history(append=None, keep=60, ts=None):
    """SMART 关键指标的历史（每块盘最近 N 次），用于看「坏道有没有在涨」。
    才是真正该预警的信号 —— 那必须有历史才看得出来。

    """
    path = _smart_hist_path()
    data = {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}                      # 刻意静默：历史坏了就当没有，不影响采样
    if append is not None:
        ts = ts or time.strftime("%m-%d %H:%M")
        for r in append or []:
            try:
                dev = int(r.get("dev"))
            except (TypeError, ValueError):
                continue
            rec = {"ts": ts, "temp": r.get("temp"), "hours": r.get("hours"),
                   "wear": r.get("wear"), "media_err": r.get("media_err"),
                   "pending": r.get("pending"), "uncorr": r.get("uncorr")}
            lst = data.get(str(dev)) or []
            if not isinstance(lst, list):
                lst = []
            # 同一分钟内重复采样只留最后一条（避免手动多刷把历史挤满）
            if lst and (lst[-1].get("ts") == ts):
                lst[-1] = rec
            else:
                lst.append(rec)
            data[str(dev)] = lst[-max(4, keep):]
        try:
            os.makedirs(DATA_ROOT, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(json.dumps(data, ensure_ascii=False))
        except OSError:
            pass                       # 写不进去也不该让检测失败
    return data


def smart_trend(dev, key="pending"):
    """某块盘某个指标的历史序列 → (值列表, 是否在增长)。"""
    lst = (smart_history().get(str(dev)) or [])
    vals = [x.get(key) for x in lst if isinstance(x.get(key), (int, float))]
    rising = len(vals) >= 2 and vals[-1] > vals[0]
    return vals, rising


def _is_nvme_bus(r):
    """Get-PhysicalDisk 的 BusType 是否 NVMe（大小写不敏感）。"""
    return "nvme" in str(r.get("bus") or "").lower()


_BUS_PREFIXES = ("NVMe ", "SATA ", "SCSI ", "USB ", "ATA ", "RAID ", "SAS ", "iSCSI ")


def _strip_bus_prefix(name):
    """去掉 Get-PhysicalDisk.FriendlyName 自带的「总线类型 」前缀（如
    「NVMe Fanxiang S500Pro 1TB」→「Fanxiang S500Pro 1TB」），因为 bus 字段已
    单独显示总线，名字里再带一遍既重复又和 AIDA64 显示型号的口径不一致。"""
    for p in _BUS_PREFIXES:
        if name.startswith(p):
            return name[len(p):]
    return name


def disk_smart_last_error():
    """最近一次 disk_smart 的错误说明（空串 = 没出错）。页面读它给出可读原因。"""
    return _DISK_SMART.get("err") or ""


_SMART_CACHE_TTL = 180


def _smart_direct_probe(r):
    """单块盘直读 NVMe 日志页 / ATA 属性表（只读；不修改 r，返回要合并到 row 的字段）。

    · NVMe 成功：真实 已用寿命/温度/通电小时/通电次数/主机读写量/属性表；
    · ATA 直读：归一化磨损/温度/通电小时/通电次数/重映射/待映射/不可校正/属性表
      （含阈值）/主机读写量；
    · 读不到：返回空（或清缺省键）—— 调用方并发调用，某块盘卡住不拖累别的盘。
    """
    out = {}
    dev = r.get("dev")
    _bn = ((r.get("bus") or "") + " " + (r.get("name") or "")).lower()
    nv = _nvme_smart(dev)
    if isinstance(nv, dict) and nv.get("ok") is False:
        # 直读失败：只对「确实是 NVMe、且温度有但通电时长/损耗都没有」的盘给一句提示
        if (_is_nvme_bus(r) and r.get("hours") is None and r.get("wear") is None
                and r.get("temp") is not None):
            out["sm_note"] = ("这块盘的固件/驱动不提供通电时长与损耗数据"
                              "（NVMe SMART 直读未成功：%s）"
                              % (nv.get("error") or "未知原因"))
    elif nv:
        out["nvme"] = True
        out["attrs"] = nv.get("attrs") or []
        out["spare"] = nv.get("spare")
        out["crit"] = nv.get("crit")
        out["media_err"] = nv.get("media_err")
        out["data_read"] = nv.get("data_read")
        out["data_write"] = nv.get("data_write")
        out["_drop_rw"] = True        # NVMe 没有 ATA 的读写错误计数
        if nv.get("temp") is not None:
            out["temp"] = nv["temp"]
        if nv.get("power_cycles") is not None:
            out["power_cycles"] = nv["power_cycles"]
        if nv.get("hours") is not None:
            out["hours"] = nv["hours"]
        if nv.get("wear") is not None:
            out["wear"] = nv["wear"]
            out["wear_src"] = "nvme"
        if not nv.get("health_ok", True):
            out["health"] = "警告"
        return out
    # ATA 主路径：NVMe 盘（含名字带 NVMe 的 USB 桥接盘）不走 ATA —— 发过去只会
    # 每档等 5s 超时（两档 ATA + 一层 SCSI 最坏 15s），而且 NVMe 盘本来就不认 ATA。
    if "nvme" in _bn:
        out["pending"] = None
        out["uncorr"] = None
        out["attrs"] = []
        if r.get("media_err") is None:
            out["media_err"] = None
        return out
    at = _ata_smart(dev)
    if not at:
        out["pending"] = None
        out["uncorr"] = None
        out["attrs"] = []
        if r.get("media_err") is None:
            out["media_err"] = None
        return out
    out["ata"] = True
    out["attrs"] = at.get("attrs") or []
    if at.get("wear") is not None:
        out["wear"] = at["wear"]
        out["wear_src"] = "ata"
    if at.get("hours") is not None:
        out["hours"] = at["hours"]
    if at.get("power_cycles") is not None:
        out["power_cycles"] = at["power_cycles"]
    if at.get("temp") is not None:
        out["temp"] = at["temp"]
    out["media_err"] = at.get("media_err")
    out["pending"] = at.get("pending")
    out["uncorr"] = at.get("uncorr")
    if at.get("data_read") is not None:
        out["data_read"] = at["data_read"]
    if at.get("data_write") is not None:
        out["data_write"] = at["data_write"]
    return out


def disk_smart(force=False):
    """物理磁盘健康 + SMART 计数器（Get-PhysicalDisk + Get-StorageReliabilityCounter）。

    返回 [{dev, name, media, bus, health, op, size, temp, hours, wear, read_err, write_err, ...}]
    · health/media/bus 任何权限可读；
    · temp/hours/wear 需要管理员，非管理员返回 None（三态，绝不假装 0）；
    · 会话内缓存 _SMART_CACHE_TTL 秒（切页签直接用缓存，点「刷新」才强制重读）；
    · 3 路并行 + 独立超时：基础枚举（快）/ 计数器（USB 盘不查，避免桥接芯片挂起）/
      每盘直读（NVMe 日志页 / ATA 属性表）。总耗时 ≈ 最慢的一路，不再相加。
    """
    now = time.monotonic()
    if (not force) and _DISK_SMART["v"] is not None and now - _DISK_SMART["t"] < _SMART_CACHE_TTL:
        return _DISK_SMART["v"]
    _DISK_SMART["err"] = ""

    base_script = (
        "$out=@();"
        "Get-PhysicalDisk | ForEach-Object {"
        " $dl=((Get-Partition -DiskNumber $_.DeviceId -ErrorAction SilentlyContinue | "
        "Where-Object { $_.DriveLetter } | ForEach-Object { ([string]$_.DriveLetter) + ':' }) "
        "-join ' ');"
        " $out += [pscustomobject]@{"
        "  dev=[int]$_.DeviceId; name=[string]$_.FriendlyName;"
        "  media=[string]$_.MediaType; bus=[string]$_.BusType;"
        "  health=[string]$_.HealthStatus; op=[string]$_.OperationalStatus;"
        "  size=[long]$_.Size; fw=[string]$_.FirmwareVersion;"
        "  serial=[string]$_.SerialNumber; letters=$dl"
        " } };"
        "$out | ConvertTo-Json -Compress"
    )
    # 计数器：排除 USB 盘（桥接芯片的 Get-StorageReliabilityCounter 可能挂起到超时；
    # 这些盘的温度/寿命走 NVMe 直读，直读不到就显示「—」）。
    extra_script = (
        "$pf=0;"
        "try{ if(Get-CimInstance -Namespace root\\wmi "
        "-ClassName MSStorageDriver_FailurePredictStatus -ErrorAction Stop | "
        "Where-Object { $_.PredictFailure -eq $true }){ $pf=1 } }catch{};"
        "$out=@();"
        "Get-PhysicalDisk | Where-Object { $_.BusType -ne 'USB' } | ForEach-Object {"
        " $r = Get-StorageReliabilityCounter -PhysicalDisk $_ -ErrorAction SilentlyContinue;"
        " $out += [pscustomobject]@{"
        "  dev=[int]$_.DeviceId; predict=$pf;"
        "  temp=$(if($r){$r.Temperature}else{$null});"
        "  hours=$(if($r){$r.PowerOnHours}else{$null});"
        "  wear=$(if($r){$r.Wear}else{$null});"
        "  read_err=$(if($r){$r.ReadErrorsTotal}else{$null});"
        "  write_err=$(if($r){$r.WriteErrorsTotal}else{$null})"
        " } };"
        "$out | ConvertTo-Json -Compress"
    )
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=6)
    try:
        fb = pool.submit(ps, base_script, 20)
        fe = pool.submit(ps, extra_script, 12)
        try:
            rc, out = fb.result(timeout=22)
        except Exception:
            rc, out = -1, "TIMEOUT"
        rows = []
        try:
            data = json.loads((out or "").strip() or "[]")
            if isinstance(data, dict):
                data = [data]
            for x in data or []:
                rows.append({
                    "dev": x.get("dev"), "name": _strip_bus_prefix(x.get("name") or ""),
                    "media": x.get("media") or "", "bus": x.get("bus") or "",
                    "health": x.get("health") or "", "op": x.get("op") or "",
                    "size": x.get("size") or 0,
                    "fw": (x.get("fw") or "").strip(),
                    "serial": (x.get("serial") or "").strip(),
                    "letters": (x.get("letters") or "").strip(),
                    "power_cycles": None,
                    "temp": None, "hours": None, "wear": None,
                    # 磨损值的来源：wmi(驱动) / nvme(直读) / ata(直读)。
                    "wear_src": None,
                    "read_err": None, "write_err": None,
                    "predict_fail": False,
                })
        except Exception:
            rows = []
        if not rows:
            _why = (("PowerShell 超时或执行失败（rc=%s）" % rc) if rc != 0
                    else "没有枚举到物理磁盘（Get-PhysicalDisk 无返回）")
            _DISK_SMART["err"] = _why
            try:
                log_write("operation", "磁盘健康：%s 输出=%r" % (_why, (out or "")[:200]))
            except Exception:
                pass
            return rows

        # 直读并发（和计数器同一时间跑）
        futs = [(r, pool.submit(_smart_direct_probe, r)) for r in rows]

        # 计数器结果（最多再等 ~13s；超时只丢附加字段）
        try:
            rc2, out2 = fe.result(timeout=13)
        except Exception:
            rc2, out2 = -1, "TIMEOUT"
        extra = {}
        try:
            data2 = json.loads((out2 or "").strip() or "[]")
            if isinstance(data2, dict):
                data2 = [data2]
            for x in data2 or []:
                try:
                    extra[int(x.get("dev"))] = x
                except (TypeError, ValueError):
                    pass
        except Exception:
            extra = {}
            try:
                log_write("operation", "磁盘健康：计数器读取失败 rc=%s 输出=%r"
                          % (rc2, (out2 or "")[:160]))
            except Exception:
                pass
        for r in rows:
            try:
                x = extra.get(int(r.get("dev"))) or {}
            except (TypeError, ValueError):
                x = {}
            _t = x.get("temp")
            try:
                _t = float(_t) if _t is not None else None
            except (TypeError, ValueError):
                _t = None
            if _t is not None and not (0.0 < _t <= 110.0):
                _t = None
            _h = x.get("hours")
            try:
                _h = int(_h) if _h is not None else None
            except (TypeError, ValueError, OverflowError):
                _h = None
            if _h is not None and not (0 <= _h <= 200000):
                _h = None
            _w = x.get("wear")
            try:
                _w = int(_w) if _w is not None else None
            except (TypeError, ValueError, OverflowError):
                _w = None
            if _w is not None and not (0 <= _w <= 100):
                _w = None
            r["temp"] = _t
            r["hours"] = _h
            r["wear"] = _w
            r["wear_src"] = ("wmi" if _w is not None else None)
            r["read_err"] = x.get("read_err")
            r["write_err"] = x.get("write_err")
            r["predict_fail"] = bool(x.get("predict"))

        # 合并每块盘的直读结果
        for r, f in futs:
            try:
                up = f.result(timeout=16)
            except Exception:
                up = {}
            if up.pop("_drop_rw", False):
                r.pop("read_err", None)
                r.pop("write_err", None)
            r.update(up)
    finally:
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except TypeError:
            pool.shutdown(wait=False)

    # ⚠️ 驱动给的 Wear=0 不可信（多数 NVMe 驱动恒填 0；只有直读来源的 0 才作真）
    for r in rows:
        if r.get("wear") == 0 and r.get("wear_src") == "wmi":
            r["wear"] = None
            r["wear_src"] = None
    # 健康度（DiskInfo 口径）：100 - 磨损，出现介质错误/备件不足时降级
    for r in rows:
        _pct, _verdict = _disk_health_verdict(r)
        r["health_pct"] = _pct
        r["verdict"] = _verdict
    # 历史趋势：记变化点，并给每行算「相对最早一条的变化」（负数 = 在变差）
    _hist = _disk_hist_append(rows)
    for r in rows:
        _seq = _hist.get(str(r.get("dev"))) or []
        _first = next((s for s in _seq if s.get("pct") is not None), None)
        _cur = r.get("health_pct")
        if _first is not None and _cur is not None and len(_seq) >= 2:
            r["hist_delta"] = int(_cur) - int(_first["pct"])
            r["hist_span_d"] = max(1, (_seq[-1]["t"] - _seq[0]["t"]) // 86400)
    _DISK_SMART["v"] = rows
    _DISK_SMART["t"] = now
    return rows

def _age_cutoff(min_age_hours):
    """把「最小年龄（小时）」转成 mtime 截止时间戳；0/无效 → None（不限制）。"""
    try:
        h = float(min_age_hours or 0)
    except (TypeError, ValueError):
        return None
    return (time.time() - h * 3600.0) if h > 0 else None


def dir_size(path, cap=200000, min_age_hours=0):
    """目录占用。`min_age_hours>0` 时只统计**够旧**的文件（与清理口径一致）。

    清理侧按文件年龄过滤，所以统计侧也必须过滤 —— 否则预览的体积与实际删掉的
    对不上，用户会以为工具算错了。

    ⚠️ 用 `os.scandir` 递归，**不**用 `os.walk` + `os.path.getsize`：Windows 的
    `DirEntry.stat()` 直接读目录项里已缓存的属性，不必为每个文件再单独走一次
    系统调用。实测 `wu_cache`（1.7 GB / 上万文件）：19.4s → 4s 左右。

    子目录多的大树（Windows 更新缓存实测 12.5 万文件 / 14.7 万目录）用线程池
    并行遍历：NTFS 目录枚举是 IO 等待，8 线程实测 34.6s → 21s；小目录仍走
    单线程（起线程池的固定开销不值）。
    """
    total = 0
    n = 0
    if not path or not os.path.isdir(path):
        return 0, 0
    cutoff = _age_cutoff(min_age_hours)

    def _scan_one(p, out):
        """扫单层：文件大小/数量累加进 out=[bytes, files]，返回子目录列表。"""
        t = cnt = 0
        subs = []
        try:
            with os.scandir(p) as it:
                for e in it:
                    if cnt > cap:
                        break
                    if e.name.startswith(".wtb-trash-"):
                        continue          # 清理 staging 目录（后台删除中）不计入垃圾体积
                    try:
                        if e.is_dir(follow_symlinks=False):
                            subs.append(e.path)
                            continue
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue        # 读不到就跳过（不猜大小）
                    if cutoff is not None and st.st_mtime > cutoff:
                        continue
                    t += st.st_size
                    cnt += 1
        except OSError:
            pass                        # 子目录无权限/已消失：跳过，不影响其它目录
        out[0] += t
        out[1] += cnt
        return subs

    _o = [0, 0]
    subs = _scan_one(path, _o)
    total += _o[0]
    n += _o[1]
    if not subs:
        return total, n

    if len(subs) < 4:
        stack = subs
        while stack and n <= cap:
            o = [0, 0]
            stack.extend(_scan_one(stack.pop(), o))
            total += o[0]
            n += o[1]
        return total, n

    # 大目录：线程池并行遍历（每个调用独立状态，线程安全）
    import threading
    from concurrent.futures import ThreadPoolExecutor
    lock = threading.Lock()
    state = {"bytes": 0, "files": 0, "pending": len(subs)}
    done = threading.Event()
    workers = min(8, max(2, os.cpu_count() or 4))
    ex = ThreadPoolExecutor(max_workers=workers)

    def _walk(p):
        o = [0, 0]
        kids = _scan_one(p, o)
        with lock:
            state["bytes"] += o[0]
            state["files"] += o[1]
            stop = state["files"] > cap
        if not stop:
            for k in kids:
                with lock:
                    state["pending"] += 1
                ex.submit(_walk, k)
        with lock:
            state["pending"] -= 1
            if state["pending"] <= 0:
                done.set()

    for s in subs:
        ex.submit(_walk, s)
    done.wait()
    try:
        ex.shutdown(wait=False, cancel_futures=True)
    except TypeError:
        ex.shutdown(wait=False)
    return total + state["bytes"], n + state["files"]


def recycle_bin_size():
    """回收站占用。

    ⚠️ 别再用 PowerShell + Shell.Application COM 求合（原实现）——实测这台机器
    回收站有 **1.8 万项**，COM 枚举要 **36~46 秒**，且随负载剧烈波动（15s→51s），
    是垃圾扫描里**唯一的瓶颈**（其余 19 项合计才 ~15s；它一项就把整轮扫描从
    7s 拖到 50s+，也让回归的 45s 等待偶发超时）。
    回收站本质就是 `X:\\$Recycle.Bin\\<SID>\\` 目录：`$R*` 是真实数据、
    `$I*` 是元数据（不占实际大小）。直接 `os.scandir` 求和实测 **0.5 秒**，
    数值与 Shell API 一致（实测差 <1KB）。查不到时退回 Shell API。
    """
    if os.name != "nt":
        return 0
    total, enumerated = 0, False
    try:
        for d in list_drives():
            bin_dir = os.path.join(d["root"], "$Recycle.Bin")
            if not os.path.isdir(bin_dir):
                continue
            try:
                sids = os.scandir(bin_dir)
            except OSError:
                continue
            with sids:
                enumerated = True
                for sid in sids:
                    if not sid.is_dir(follow_symlinks=False):
                        continue
                    try:
                        f = os.scandir(sid.path)
                    except OSError:
                        continue          # 别人 SID 读不到（非管理员）：跳过
                    with f:
                        for ent in f:
                            if not ent.name.startswith("$R"):
                                continue  # $I* 是元数据，不计
                            try:
                                if ent.is_dir(follow_symlinks=False):
                                    s, _m = dir_size(ent.path, min_age_hours=0)
                                    total += s
                                else:
                                    total += ent.stat(follow_symlinks=False).st_size
                            except OSError:
                                pass
    except Exception:
        enumerated = False
    if enumerated:
        return total
    # 退回 Shell API：SHQueryRecycleBinW(NULL) = 所有驱动器汇总
    try:
        info = _SHQUERYRBINFO()
        info.cbSize = ctypes.sizeof(_SHQUERYRBINFO)
        fn = ctypes.windll.shell32.SHQueryRecycleBinW
        fn.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(_SHQUERYRBINFO)]
        fn.restype = ctypes.c_long
        if fn(None, ctypes.byref(info)) == 0:
            return int(info.i64Size)
    except Exception:
        pass
    return 0


# 深度清理四件套（空文件夹清理 / 重复文件查找 / 文件夹占用分析 /
#                文件粉碎）—— 统一原则：扫描只读，删除先过确认与退路
DEFAULT_SCAN_ROOTS = ("Downloads", "Documents", "Desktop", "Pictures", "Videos", "Music")


# 已知文件夹名 → 用户目录下的子目录（不能靠环境变量，那几个不是环境变量）
# 已知文件夹的**标准名**（供 known_folder() 用；别和下面那个
# `_KNOWN_FOLDERS`（名字→GUID 映射表）重名 —— 同名会静默覆盖）
_KNOWN_FOLDER_NAMES = {"desktop": "Desktop", "documents": "Documents",
                       "downloads": "Downloads", "pictures": "Pictures",
                       "videos": "Videos", "music": "Music"}


# 盘根写法：`C:` / `C:\` / `d:/` 都算（下面 _scan_roots 会归一成 `C:\`）
_DRIVE_ROOT_RE = re.compile(r"^[A-Za-z]:[\\/]?$")


def _scan_roots(roots=None):
    """把用户给的路径 / 盘根 / 已知文件夹名 / 环境变量名解析成真实存在的目录。
    已知文件夹走 `known_folder()`（SHGetKnownFolderPath）——**必须走它**：
    很多机器的「下载 / 桌面 / 文档」被重定向到 D 盘，直接拼 %USERPROFILE%
    会得到一个不存在的路径（这台机器就是如此），扫描会静默扫 0 个。

    """
    out, seen = [], set()
    for r in (roots or DEFAULT_SCAN_ROOTS):
        r = str(r)
        std = _KNOWN_FOLDER_NAMES.get(r.lower())
        if std:
            p = known_folder(std) or os.path.join(
                os.environ.get("USERPROFILE", ""), std)
        elif _DRIVE_ROOT_RE.match(r):
            # 盘根（整盘扫描用）。⚠️ 必须排在 isupper() 之前：`"C:\\".isupper()`
            # 为真，会被当成环境变量名去 os.environ.get("C:\\") → 拿空串 →
            # 这个盘被**静默丢掉**（扫 0 个，还看不出哪儿错了）。
            p = r[:2].upper() + "\\"
        elif r.isupper() and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", r):
            # 只认纯变量名（PROGRAMFILES 之类）。中文/路径里的大写字母也会让
            # isupper() 为真（如 "D:\桌面\电脑调试软件"），不能当环境变量查。
            p = os.environ.get(r, "")
        else:
            p = os.path.expandvars(os.path.expanduser(r))
        p = os.path.abspath(p) if p else ""
        n = _norm_path(p)
        if p and os.path.isdir(p) and n not in seen:
            seen.add(n)
            out.append(p)
    return out


def file_hash(path, algo="sha256", limit=None):
    """文件哈希（重复文件查找 / 文件校验用）。失败返回 ""。"""
    try:
        import hashlib
        h = hashlib.new(algo)
        n = 0
        with open(path, "rb") as f:
            while True:
                b = f.read(1 << 20)
                if not b:
                    break
                h.update(b)
                n += len(b)
                if limit and n >= limit:
                    break
        return h.hexdigest()
    except (OSError, ValueError):
        return ""


def empty_dirs_scan(roots=None, cap=200, min_age_hours=24, max_depth=4,
                    max_visit=60000, should_stop=None):
    """扫描空文件夹。只读。
    ⚠️ 原实现有个致命逻辑错误：**只要当前目录"直接含文件"就 `continue`，跳过整棵
    子树**。于是 `D:\\桌面`、`D:\\文档` 这类第一层就有文件的目录被整体放弃，
    里面成千上万个空文件夹一个都报不出来 —— 本机实测只扫出 1 条、耗时 0.0 秒。
    正确做法：**不管自己有没有文件，子目录都要继续查**（自己不是空的不代表
    子目录不是空的）。max_visit 用于防御极端目录树（几万个目录）拖死扫描。

    """
    cand = {}
    sub_files = {}                          # normpath -> 该子树里是否有文件
    self_files = {}                         # normpath -> 自己**直接**是否有文件
    visited_n = 0
    for base in _scan_roots(roots):
        stack = [(base, 0, False)]
        while stack:
            if should_stop is not None and should_stop():
                break
            cur, depth, visited = stack.pop()
            if depth > max_depth:
                continue
            if not visited:
                visited_n += 1
                if visited_n > max_visit:
                    break
            try:
                entries = list(os.scandir(cur))
            except (OSError, PermissionError):
                # 读不到的目录：按「有文件」保守处理，避免把不可访问的当成空
                sub_files[_norm_path(cur)] = True
                self_files[_norm_path(cur)] = True
                continue
            k = _norm_path(cur)
            dirs = [e for e in entries if e.is_dir(follow_symlinks=False)]
            has_file = any(not e.is_dir(follow_symlinks=False) for e in entries)
            if not visited:
                if not dirs:
                    # 叶子目录：自己有没有文件就决定它空不空
                    sub_files[k] = has_file
                    self_files[k] = has_file
                    if not has_file:
                        cand[k] = (cur, depth)
                    continue
                # 有子目录 → 后序处理（先记录自己，再把子目录压栈）
                self_files[k] = has_file
                stack.append((cur, depth, True))
                for e in dirs:
                    stack.append((e.path, depth + 1, False))
            else:
                # 子目录都处理完了：自己没有文件 **且** 所有子目录子树都没文件 → 自己是空的
                ok = (not self_files.get(k, True)) and all(
                    not sub_files.get(_norm_path(e.path), True) for e in dirs)
                sub_files[k] = not ok
                if ok:
                    cand[k] = (cur, depth)
    out = []
    for k, (cur, depth) in cand.items():
        if _is_protected_dir(cur):
            continue
        par = _norm_path(os.path.dirname(cur))
        if par in cand:                      # 父目录也在候选里 → 只留顶层
            continue
        try:
            age_h = (time.time() - os.path.getmtime(cur)) / 3600.0
        except OSError:
            age_h = 0.0
        if age_h >= min_age_hours:
            out.append({"path": cur, "depth": depth, "age_hours": round(age_h, 1)})
    out.sort(key=lambda x: (-x["age_hours"], -x["depth"]))
    return out[:cap]


def duplicate_files_scan(roots=None, cap=60, min_size=10240, deep=True,
                         same_size_only=False, should_stop=None):
    """重复文件查找。只读。
    """
    by_size = {}
    for base in _scan_roots(roots):
        for root, dirs, files in os.walk(base):
            if should_stop is not None and should_stop():
                break          # 暂停：拿已收集的继续分组，能算多少算多少
            dirs[:] = [d for d in dirs if not _is_protected_dir(os.path.join(root, d))]
            for fn in files:
                fp = os.path.join(root, fn)
                try:
                    st = os.stat(fp)
                except OSError:
                    continue
                if st.st_size < min_size:
                    continue
                by_size.setdefault(st.st_size, []).append((fp, st.st_mtime))
    groups = []
    for size, items in by_size.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda x: x[0].lower())
        if same_size_only:
            groups.append({"size": size, "verified": False,
                           "files": [{"path": p, "mtime": m} for p, m in items],
                           "wasted": size * (len(items) - 1)})
            continue
        sig = {}
        for p, m in items:
            h = file_hash(p)
            if h:
                sig.setdefault(h, []).append((p, m))
        for h, lst in sig.items():
            if len(lst) < 2:
                continue
            groups.append({"size": size, "hash": h, "verified": True,
                           "files": [{"path": p, "mtime": m, "hash": h} for p, m in lst],
                           "wasted": size * (len(lst) - 1)})
    groups.sort(key=lambda g: -g["wasted"])
    return groups[:cap]


def folder_usage(roots=None, top=40, min_size=2 * 1024 * 1024, max_depth=3,
                 should_stop=None):
    """文件夹占用分析。只读。
    """
    acc = {}
    total = 0
    for base in _scan_roots(roots):
        base_n = _norm_path(base)
        for root, dirs, files in os.walk(base):
            if should_stop is not None and should_stop():
                break
            dirs[:] = [d for d in dirs if not _is_protected_dir(os.path.join(root, d))]
            try:
                acc.setdefault(_norm_path(root), {"bytes": 0, "files": 0})["files"] += len(files)
            except OSError:
                continue
            for fn in files:
                try:
                    sz = os.path.getsize(os.path.join(root, fn))
                except OSError:
                    continue
                total += sz
                cur = root
                for _d in range(max_depth + 1):
                    k = _norm_path(cur)
                    if k:
                        acc.setdefault(k, {"bytes": 0, "files": 0})["bytes"] += sz
                    nxt = os.path.dirname(cur)
                    if nxt == cur or _norm_path(nxt) == base_n:
                        break
                    cur = nxt
    rows = [{"path": k.replace("/", "\\"), "bytes": v["bytes"], "files": v["files"],
             "pct": round(v["bytes"] * 100.0 / total, 1) if total else 0.0}
            for k, v in acc.items() if v["bytes"] >= min_size]
    rows.sort(key=lambda x: -x["bytes"])
    return rows[:top], total


# --- 磁盘空间树图（B2）：squarified treemap 纯几何布局 + 多根目录树扫描 ---
def squarify_layout(items, x, y, w, h):
    """squarified treemap 布局（Bruls et al.）。纯几何、无 IO。

    items=[(key, value), ...]，value>0（内部会按 value 降序排）。
    返回 [{key, value, x, y, w, h}]，坐标为像素（调用方传入画布矩形），
    矩形面积正比于 value、且尽量接近正方形（最差纵横比最小）。
    """
    pairs = [(k, float(v)) for k, v in (items or []) if v and float(v) > 0]
    if not pairs or w <= 0 or h <= 0:
        return []
    pairs.sort(key=lambda kv: -kv[1])
    total = sum(v for _k, v in pairs)
    if total <= 0:
        return []
    # 归一成画布总面积，使矩形恰好铺满画布（原值留在返回里给 tooltip 用）
    area_scale = (float(w) * float(h)) / total
    vals = [v * area_scale for _k, v in pairs]

    def _layoutrow(sizes, x0, y0, dx, dy):
        covered = sum(sizes)
        width = covered / dy if dy else 0.0
        rects, yy = [], y0
        for s in sizes:
            hh = s / width if width else 0.0
            rects.append((x0, yy, width, hh))
            yy += hh
        return rects

    def _layoutcol(sizes, x0, y0, dx, dy):
        covered = sum(sizes)
        height = covered / dx if dx else 0.0
        rects, xx = [], x0
        for s in sizes:
            ww = s / height if height else 0.0
            rects.append((xx, y0, ww, height))
            xx += ww
        return rects

    def _layout(sizes, x0, y0, dx, dy):
        return (_layoutrow if dx >= dy else _layoutcol)(sizes, x0, y0, dx, dy)

    def _leftover(sizes, x0, y0, dx, dy):
        if dx >= dy:
            covered = sum(sizes)
            width = covered / dy if dy else 0.0
            return (x0 + width, y0, dx - width, dy)
        covered = sum(sizes)
        height = covered / dx if dx else 0.0
        return (x0, y0 + height, dx, dy - height)

    def _worst(sizes, x0, y0, dx, dy):
        ratios = []
        for (rx, ry, rw, rh) in _layout(sizes, x0, y0, dx, dy):
            if rw <= 0 or rh <= 0:
                ratios.append(float("inf"))
            else:
                ratios.append(max(rw / rh, rh / rw))
        return max(ratios) if ratios else float("inf")

    out = []

    def _squarify(sizes, x0, y0, dx, dy):
        if not sizes or dx <= 0 or dy <= 0:
            return
        if len(sizes) == 1:
            r = _layout(sizes, x0, y0, dx, dy)
            if r:
                out.append(r[0])
            return
        i = 1
        while i < len(sizes) and _worst(sizes[:i], x0, y0, dx, dy) >= \
                _worst(sizes[:i + 1], x0, y0, dx, dy):
            i += 1
        current, remaining = sizes[:i], sizes[i:]
        out.extend(_layout(current, x0, y0, dx, dy))
        lx, ly, ldx, ldy = _leftover(current, x0, y0, dx, dy)
        _squarify(remaining, lx, ly, ldx, ldy)

    _squarify(vals, float(x), float(y), float(w), float(h))
    return [{"key": pairs[i][0], "value": pairs[i][1],
             "x": r[0], "y": r[1], "w": r[2], "h": r[3]}
            for i, r in enumerate(out)]


def _default_tree_roots():
    """B2 树图默认扫描范围：桌面 / 下载 / 文档（走 known_folder 重定向）+ 两个
    Program Files。宁可只扫这些大户，也不整盘直扫几十万文件拖死首屏。"""
    out = []
    for name in ("desktop", "downloads", "documents"):
        p = known_folder(name)
        if p and os.path.isdir(p):
            out.append(p)
    for env in ("ProgramFiles", "ProgramFiles(x86)"):
        p = os.environ.get(env, "")
        if p and os.path.isdir(p):
            out.append(p)
    seen, uniq = set(), []
    for p in out:
        n = _norm_path(p)
        if n and n not in seen:
            seen.add(n)
            uniq.append(p)
    return uniq


def dir_tree_usage(roots=None, should_stop=None, on_tick=None):
    """多根目录树扫描（只读，os.scandir 迭代，沿祖先链累加）。

    roots=None → 默认大户（桌面/下载/文档 + Program Files，走 known_folder()）。
    返回 `{sizes: {norm_path: (bytes, files)}, total: int, roots: [str]}`。
    `sizes` 即下钻缓存：任何目录的子树总大小都能直接查到，切层不重扫。
    `on_tick(files, dirs, bytes)` 在**工作线程**里节流回报，只碰普通变量。
    """
    bases = _scan_roots(roots) if roots else _default_tree_roots()
    sizes = {}
    total = 0
    n_files = 0
    n_dirs = 0
    last_tick = 0.0
    for base in bases:
        base_n = _norm_path(base)
        for root, dirs, fnames in os.walk(base, topdown=True, followlinks=False):
            if should_stop is not None and should_stop():
                break
            try:
                dirs[:] = [d for d in dirs
                           if not _is_protected_dir(os.path.join(root, d))]
            except OSError:
                pass
            n_dirs += 1
            for fn in fnames:
                try:
                    sz = os.path.getsize(os.path.join(root, fn))
                except OSError:
                    continue
                total += sz
                n_files += 1
                cur = root
                while True:
                    k = _norm_path(cur)
                    if not k:
                        break
                    rec = sizes.get(k)
                    if rec is None:
                        sizes[k] = rec = [0, 0]
                    rec[0] += sz
                    rec[1] += 1
                    if k == base_n:
                        break
                    parent = os.path.dirname(cur)
                    if parent == cur:
                        break
                    cur = parent
            now = time.time()
            if on_tick is not None and now - last_tick >= 0.4:
                last_tick = now
                try:
                    on_tick(n_files, n_dirs, total)
                except Exception:
                    pass
    if on_tick is not None:
        try:
            on_tick(n_files, n_dirs, total)
        except Exception:
            pass
    return {"sizes": {k: (v[0], v[1]) for k, v in sizes.items()},
            "total": total, "roots": bases}


# --- 整盘占用扫描（用户先选盘、再扫；不走 Windows 索引，直接遍历目录）---
_DRIVE_FIXED = 3


def list_drives():
    """列出本机**固定**磁盘（过滤光驱/网络盘/可移动盘 —— 扫它们会卡住）。
    """
    out = []
    if os.name != "nt":
        return out
    try:
        mask = ctypes.windll.kernel32.GetLogicalDrives()
    except Exception:
        return out
    for i in range(26):
        if not (mask & (1 << i)):
            continue
        root = "%s:\\" % chr(ord("A") + i)
        try:
            if ctypes.windll.kernel32.GetDriveTypeW(root) != _DRIVE_FIXED:
                continue
        except Exception:
            continue
        free = total = 0
        try:
            free_b = ctypes.c_ulonglong(0)
            total_b = ctypes.c_ulonglong(0)
            ok = ctypes.windll.kernel32.GetDiskFreeSpaceExW(
                root, None, ctypes.byref(total_b), ctypes.byref(free_b))
            if ok:
                total, free = int(total_b.value), int(free_b.value)
        except Exception:
            pass
        label = ""
        try:
            buf = ctypes.create_unicode_buffer(261)
            ctypes.windll.kernel32.GetVolumeInformationW(
                root, buf, 260, None, None, None, None, 0)
            label = buf.value or ""
        except Exception:
            pass
        out.append({"root": root, "label": label, "total": total, "free": free,
                    "used": max(0, total - free)})
    return out


