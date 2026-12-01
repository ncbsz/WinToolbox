# -*- coding: utf-8 -*-
"""驱动包备份 / 删除 / 恢复。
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
    BK_DRIVERS,
    is_admin,
    DATA,
    _HIVE_KEYS,
    _reg_backup,
    _reg_key_exists,
    _reg_values,
    _subkeys,
    ps,
    reg_delete,
    reg_read,
    reg_write,
    run,
)

from services._pure import (
    _nv_label,
    _nv_tmpl,
)



def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


def driver_package_backup(published_name):
    """用 `pnputil /export-driver <oemXX.inf>` 把单个驱动包备份到 BK_DRIVERS。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限"}
    name = str(published_name or "").strip()
    if not name or not name.lower().endswith(".inf"):
        return {"ok": False, "msg": "驱动包名不合法：%s" % name}
    dest = os.path.join(BK_DRIVERS, name.lower()[:-4])
    try:
        os.makedirs(dest, exist_ok=True)
    except OSError as e:
        return {"ok": False, "msg": "无法创建备份目录：%s" % e}
    try:
        r = subprocess.run(["pnputil", "/export-driver", name, dest],
                           capture_output=True, text=True,
                           encoding="mbcs", errors="replace",
                           timeout=180, creationflags=0x08000000)
    except Exception as e:
        return {"ok": False, "msg": "调用 pnputil 失败：%s" % e}
    n = 0
    try:
        for _r, _d, _f in os.walk(dest):
            n += sum(1 for x in _f if x.lower().endswith(".inf"))
    except OSError:
        n = 0
    tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
    if r.returncode != 0 or n == 0:
        return {"ok": False,
                "msg": "导出失败：%s" % (tail[-1][:120] if tail else "没有产生 .inf")}
    return {"ok": True, "msg": "已备份 %s（%d 个 .inf）" % (name, n)}


def driver_package_delete(published_name):
    """`pnputil /delete-driver <oemXX.inf>`（不加 /force）。失败返回 manual_cmd。"""
    if not is_admin():
        return {"ok": False, "manual_cmd": "", "msg": "需要管理员权限"}
    name = str(published_name or "").strip()
    manual = "pnputil /delete-driver %s" % name
    try:
        r = subprocess.run(["pnputil", "/delete-driver", name],
                           capture_output=True, text=True,
                           encoding="mbcs", errors="replace",
                           timeout=180, creationflags=0x08000000)
    except Exception as e:
        return {"ok": False, "manual_cmd": manual, "msg": "调用失败：%s" % e}
    txt = (r.stdout or "") + (r.stderr or "")
    ok = r.returncode == 0 and not _srv()._pnputil_failed(r.returncode, txt)
    if ok:
        return {"ok": True, "manual_cmd": "", "msg": "已删除 %s" % name}
    return {"ok": False, "manual_cmd": manual,
            "msg": "删除失败（可手动执行：%s）" % manual}


def driver_backup_selected(names, on_each=None):
    """备份所选驱动包（`pnputil /export-driver` 到 BK_DRIVERS），不删除。"""
    names = [n for n in (names or ()) if n]
    if not names:
        return {"ok": True, "done": 0, "failed": [], "msg": "没有要备份的驱动"}
    if not is_admin():
        return {"ok": False, "done": 0, "failed": names, "msg": "需要管理员权限"}
    done, failed = [], []
    for i, n in enumerate(names, 1):
        r = driver_package_backup(n)
        (done if r.get("ok") else failed).append(n)
        if on_each is not None:
            try:
                on_each(i, len(names), n, r)
            except Exception:
                pass
    return {"ok": not failed, "done": len(done), "failed": failed,
            "msg": "已备份 %d 个，失败 %d 个" % (len(done), len(failed))}


def driver_delete_selected(names, on_each=None):
    """备份 → 卸载所选驱动（`pnputil /delete-driver`，**绝不加 /force**）。

    备份失败则跳过该驱动的删除；删除失败返回 manual_cmd。
    """
    names = [n for n in (names or ()) if n]
    if not names:
        return {"ok": True, "done": 0, "failed": [], "msg": "没有要卸载的驱动"}
    if not is_admin():
        return {"ok": False, "done": 0, "failed": names, "msg": "需要管理员权限"}
    done, failed, manuals = [], [], []
    for i, n in enumerate(names, 1):
        bk = driver_package_backup(n)
        if not bk.get("ok"):
            failed.append(n)
            r = {"ok": False, "manual_cmd": "", "msg": "备份失败，未卸载：%s" % bk.get("msg")}
        else:
            r = driver_package_delete(n)
            (done if r.get("ok") else failed).append(n)
            if r.get("manual_cmd"):
                manuals.append(r.get("manual_cmd"))
        if on_each is not None:
            try:
                on_each(i, len(names), n, r)
            except Exception:
                pass
    return {"ok": not failed, "done": len(done), "failed": failed,
            "manual_cmd": "；".join(manuals[:5]),
            "msg": "已卸载 %d 个，失败 %d 个" % (len(done), len(failed))}


def driver_restore_from(dir_path, on_each=None):
    """从备份目录把驱动装回系统（薄封装 `driver_restore`，供页面调用）。"""
    return _srv().driver_restore(dir_path, on_each=on_each)


