# -*- coding: utf-8 -*-
"""驱动包枚举（`pnputil /enum-drivers`，**只读**）。

为什么只读不做卸载：`pnputil /delete-driver ... /uninstall` 会把驱动包从系统里
移掉 —— 删到正在用的显卡/存储驱动就是直接黑屏或进不去系统，而收益只是"清掉几个
用不上的 oemXX.inf"。所以这里只负责**把话说清楚**，卸载请走设备管理器。

⚠️ `pnputil` 的输出是**系统 ANSI 代码页**（中文系统 = GBK），用 utf-8 解码会
全变乱码（实测 3465 行全是 `?????`）。必须 `encoding="mbcs"`。
"""
import re
import subprocess


def enum_drivers(timeout=60):
    """返回 `[{published, original, provider, class_name, class_guid, version,
    signer, attrs}]`（`class_guid` 缺省 ""）。

    失败返回 `[]`（调用方据此显示"读取失败"，不要静默当"没有驱动"）。
    """
    try:
        r = subprocess.run(
            ["pnputil", "/enum-drivers"],
            capture_output=True, text=True,
            encoding="mbcs", errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return []
    if r.returncode != 0:
        return []

    out, cur = [], None
    key_map = {
        "原始名称": "original",
        "提供程序名称": "provider",
        "类名": "class_name",
        "类GUID": "class_guid",
        "ClassGUID": "class_guid",
        "驱动程序版本": "version",
        "签名者姓名": "signer",
        "属性": "attrs",
    }
    # `pnputil` 中文输出是「类 GUID」（类 空格 GUID），英文是「Class GUID」；
    # 统一做「去空格 + 小写」归一化，别硬写「类GUID」无空格。
    key_lookup = {kk.replace(" ", "").lower(): vv for kk, vv in key_map.items()}
    for raw in r.stdout.splitlines():
        s = raw.strip()
        if not s or ("：" not in s and ":" not in s):
            continue
        k, v = (s.split("：", 1) if "：" in s else s.split(":", 1))
        k, v = k.strip(), v.strip()
        if k == "发布名称":
            if cur:
                out.append(cur)
            cur = {"published": v, "class_guid": ""}
        elif cur is not None:
            target = key_lookup.get(k.replace(" ", "").lower())
            if target:
                cur[target] = v
    if cur:
        out.append(cur)
    return out


def driver_summary(items=None):
    """按「类名」汇总条数，给界面做筛选下拉用：`[(类名, 条数)]`（按条数降序）。"""
    items = enum_drivers() if items is None else items
    cnt = {}
    for x in items:
        c = x.get("class_name") or "未知"
        cnt[c] = cnt.get(c, 0) + 1
    return sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))


def export_all(dest, timeout=300):
    """把所有第三方驱动包备份到 `dest`（`pnputil /export-driver *`）。

    ⚠️ 版本门槛：`/export-driver` 是 **Win10 1809 (build 17763)** 才有的开关，
    更早的系统会报"无效参数"。这里先判 build，再执行 —— 不要让用户看到
    pnputil 的原始英文报错。

    返回 `(ok: bool, msg: str, n_files: int)`；`n_files` 是导出后目录里的
    .inf 数量（用来确认真的写出来了，而不是只看 pnputil 的返回码）。
    """
    import os
    import sys
    try:
        dest = os.path.abspath(dest)
        os.makedirs(dest, exist_ok=True)
    except OSError as e:
        return False, "无法创建备份目录：%s" % e, 0
    try:
        build = sys.getwindowsversion().build
    except Exception:
        build = 0
    if build and build < 17763:
        return (False, "本机 Windows build %d 不支持 pnputil /export-driver"
                "（需要 Win10 1809 / build 17763 及以上）" % build, 0)
    try:
        r = subprocess.run(
            ["pnputil", "/export-driver", "*", dest],
            capture_output=True, text=True,
            encoding="mbcs", errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as e:
        return False, "调用 pnputil 失败：%s" % e, 0
    # 别只信返回码：数一下真的写出来几个 .inf
    # ⚠️ pnputil 是**每个驱动包建一个子目录**（不是全平铺到 dest 根下），
    #    只 os.listdir(dest) 会数到 0，误判成"导出失败"（踩过一次）。
    n = 0
    try:
        for _root, _dirs, _files in os.walk(dest):
            for name in _files:
                if name.lower().endswith(".inf"):
                    n += 1
    except OSError:
        n = 0
    if n == 0:
        tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        why = tail[-1][:120] if tail else "没有导出任何 .inf"
        return False, "导出未产生文件（%s）" % why, 0
    if r.returncode != 0:
        # 112 = 磁盘空间不足（导出 380+ 个驱动包能吃几个 GB）；也有个别包被占用。
        # 已经写出 n 个就属于**部分成功** —— 要说清楚，不能让用户以为全备好了。
        return (n > 0,
                "已导出 %d 个驱动包；pnputil 返回 %d（112 = 磁盘空间不足，"
                "也可能是个别驱动被占用），建议换个空间更大的目录重试"
                % (n, r.returncode), n)
    return True, "已备份 %d 个驱动包到 %s" % (n, dest), n


def driver_match(d, template):
    """判断驱动是否命中厂商模板（纯函数，不碰系统）。

    · `provider` 含任一 `driver.provider_kw`（如 "nvidia"）；
    · 或 `original` 前缀命中任一 `driver.original_prefix`（如 "nv"）。

    收件箱自带的 `nv_dispi.inf`（published 不是 oem*.inf）**不应**靠这里判
    成可卸载 —— 卸载判定在调用方还会额外卡 `oem*.inf` 这一关。
    """
    drv = (template or {}).get("driver") or {}
    provider = str((d or {}).get("provider") or "").lower()
    original = str((d or {}).get("original") or "").lower()
    for kw in drv.get("provider_kw") or ():
        kw = str(kw).lower()
        # 词边界匹配：`ati` 只命中独立 ATI（如 "ATI Technologies"），
        # 不命中 "Corporation"/"Information"（a-ti-on 里的 "ati"）。
        if kw and re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(kw), provider):
            return True
    for pre in drv.get("original_prefix") or ():
        if str(pre).lower() and original.startswith(str(pre).lower()):
            return True
    return False


def driver_class_match(d, class_guids):
    """判断驱动 `class_guid` 是否命中目标类 GUID 集合（纯函数）。

    `class_guids` 为空视为不限类（nvidia 保持现状）；否则做小写精确比对。
    AMD/Intel 的 provider 会命中大量 System / Extension 类 chipset 驱动，
    必须在这里只放显示类 `{4d36e968-...}` 通过。
    """
    if not class_guids:
        return True
    want = {str(g).lower() for g in class_guids}
    return str((d or {}).get("class_guid") or "").lower() in want


def filter_drivers(items, template):
    """把驱动列表按厂商模板拆成 `(命中列表, 未命中列表)`（纯函数）。"""
    hit, miss = [], []
    for d in (items or []):
        (hit if driver_match(d, template) else miss).append(d)
    return hit, miss
