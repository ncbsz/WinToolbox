# -*- coding: utf-8 -*-
"""驱动包枚举（`pnputil /enum-drivers`，**只读**）。

为什么只读不做卸载：`pnputil /delete-driver ... /uninstall` 会把驱动包从系统里
移掉 —— 删到正在用的显卡/存储驱动就是直接黑屏或进不去系统，而收益只是"清掉几个
用不上的 oemXX.inf"。所以这里只负责**把话说清楚**，卸载请走设备管理器。

⚠️ `pnputil` 的输出是**系统 ANSI 代码页**（中文系统 = GBK），用 utf-8 解码会
全变乱码（实测 3465 行全是 `?????`）。必须 `encoding="mbcs"`。
"""
import subprocess


def enum_drivers(timeout=60):
    """返回 `[{published, original, provider, class_name, version, signer, attrs}]`。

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
        "驱动程序版本": "version",
        "签名者姓名": "signer",
        "属性": "attrs",
    }
    for raw in r.stdout.splitlines():
        s = raw.strip()
        if not s or ("：" not in s and ":" not in s):
            continue
        k, v = (s.split("：", 1) if "：" in s else s.split(":", 1))
        k, v = k.strip(), v.strip()
        if k == "发布名称":
            if cur:
                out.append(cur)
            cur = {"published": v}
        elif cur is not None and k in key_map:
            cur[key_map[k]] = v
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
