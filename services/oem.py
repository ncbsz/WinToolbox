# -*- coding: utf-8 -*-
"""OEM 信息写入。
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
    BK_OEM,
    OEM_LOGO_DIR,
    is_admin,
    DATA,
    _reg_backup,
    ps,
    reg_read,
    reg_write,
    run,
    _reg_backup_both,
)



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


# =====================================================================
# OEM 信息定制（功能 4）：写 HKLM OEMInformation + 备份 + 还原
# =====================================================================
OEM_SUB = r"SOFTWARE\Microsoft\Windows\CurrentVersion\OEMInformation"


OEM_PATH = "HKLM\\" + OEM_SUB


OEM_FIELDS = ("Manufacturer", "Model", "SupportURL",
              "SupportPhone", "SupportHours", "Logo")


OEM_FIELD_MAX = {"Manufacturer": 256, "Model": 256, "SupportURL": 2048,
                 "SupportPhone": 64, "SupportHours": 128, "Logo": 520}


OEM_JSON = os.path.join(BK_OEM, "oem_original.json")


def oem_apply(fields):
    """写 OEM 信息：校验 → 首次备份 → 写 6 值 → 逐处回读复核，一处没写成就回滚。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（UAC 提权被拒绝）", "values": {}}
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表", "values": {}}
    full = {}
    for name in OEM_FIELDS:
        full[name] = str((fields or {}).get(name, "") or "").strip()
    # 校验
    if not _srv()._oem_valid_url(full["SupportURL"]):
        return {"ok": False, "msg": "SupportURL 必须是合法的 http/https 地址", "values": {}}
    for name, limit in OEM_FIELD_MAX.items():
        if len(full[name]) > limit:
            return {"ok": False, "msg": "%s 过长（≤%d 字符）" % (name, limit), "values": {}}
    logo_src = full["Logo"]
    if logo_src:
        logo_src = os.path.expandvars(logo_src.strip().strip('"'))
        if not logo_src.lower().endswith(".bmp"):
            return {"ok": False, "msg": "Logo 必须是 .bmp 位图文件", "values": {}}
        if not os.path.isfile(logo_src):
            return {"ok": False, "msg": "Logo 文件不存在：%s" % logo_src, "values": {}}

    # 无备份先备份（.reg + JSON 值级快照），备份失败拒绝执行
    if not os.path.exists(OEM_JSON):
        stamp = time.strftime("%Y%m%d_%H%M%S")
        bk = _reg_backup_both("HKLM", OEM_SUB, stamp, json_path=OEM_JSON)
        if not bk.get("ok"):
            return {"ok": False, "msg": bk.get("msg") or "备份失败", "values": {}}

    # Logo 有值：先复制到稳定目录，再写稳定路径（避免原文件被移动/删除后失效）
    write = dict(full)
    if logo_src:
        try:
            os.makedirs(OEM_LOGO_DIR, exist_ok=True)
            dest = os.path.join(OEM_LOGO_DIR, "logo.bmp")
            shutil.copyfile(logo_src, dest)
            write["Logo"] = dest
        except OSError as e:
            return {"ok": False, "msg": "复制 Logo 失败：%s" % e, "values": {}}

    fails = []
    for name in OEM_FIELDS:
        try:
            reg_write(OEM_PATH, name, "REG_SZ", write[name])
            ex, _t, got = reg_read(OEM_PATH, name)
            if not ex or str(got) != str(write[name]):
                fails.append(name + "（回读不一致）")
        except OSError as e:
            fails.append("%s（%s）" % (name, e))
    if fails:
        # 一处没写成 → 回滚备份，不留下半改状态
        roll = _srv()._oem_restore_json()
        return {"ok": False,
                "msg": "以下字段写入未通过复核，已回滚到原值：%s%s"
                       % ("、".join(fails[:3]),
                          ("（回滚：%s）" % roll.get("msg")) if not roll.get("ok") else ""),
                "values": {}}
    return {"ok": True, "msg": "OEM 信息已写入并回读确认", "values": _srv().oem_info()["values"]}


