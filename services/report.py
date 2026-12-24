# -*- coding: utf-8 -*-
"""系统报告：把只读探测结果整理成 HTML / Markdown，方便留存或发给别人。

设计约束：
  * **全部只读** —— 不写注册表、不停服务、不删文件。
  * **单项失败不影响整份报告** —— 每块独立 try，失败写「读取失败」而不是留空白，
    否则看报告的人会以为「本机没有这项」。
  * **渲染不依赖具体键名** —— 通用递归渲染 dict / list of dict / 标量，
    server 那边的字段以后增删都不用改这里。
"""
import html
import re
import time
import i18n

# 显存/内存容量的「整 GB」口径（与 services/inspect.py 的 _bytes_gb 同源，
# 避免报告写 4096 MB、验机页写 4 GB 这种互相打架的显示）。
# inspect.py 对 report 只有函数内惰性引用，这里顶层 import 不成环。
from services.inspect import _bytes_gb, _fmt_speed

# 某些探测结果（磁盘序列号 / EDID 字符串）会带不可见控制字符，
# 不清掉会让 Markdown 被当二进制、HTML 里出现乱码方块。
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _safe(fn, default=None):
    """单项探测失败不影响整份报告。"""
    try:
        return fn()
    except Exception:
        return default


def _gb(n):
    """字节 → 人类可读（报告里不该出现 328353394688 这种数字）。"""
    try:
        v = float(n)
    except Exception:
        return str(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if v < 1024 or unit == "TB":
            return ("%d %s" % (v, unit)) if unit == "B" else ("%.1f %s" % (v, unit))
        v /= 1024.0


def _mem_rows(mods):
    """内存条明细 → 报告行：容量/频率与验机页同口径（16 GB / 3200 MHz（当前 2933））。

    memory_modules() 的 speed_run 是纯显示附注字段，单独成列只会给报告添噪音，
    这里折叠进 speed 后丢弃。
    """
    rows = []
    for m in mods or []:
        if not isinstance(m, dict):
            continue
        r = dict(m)
        run = r.pop("speed_run", 0)
        if r.get("speed"):
            r["speed"] = _fmt_speed(r["speed"], run)
        if r.get("capacity"):
            r["capacity"] = _bytes_gb(r["capacity"])
        rows.append(r)
    return rows


def report_data():
    """收集报告数据（只读，秒级；首次会起一次 PowerShell，之后走 server 缓存）。"""
    import server as S

    d = {"生成时间": time.strftime("%Y-%m-%d %H:%M:%S")}
    # os_release() 返回的是 (版本, 构建号) 这样的**无标签序列**，直接渲染会变成
    # 两个裸值（"- 25H2 / - 26200.9168"），这里补上标签。
    _osr = _safe(S.os_release, None)
    if isinstance(_osr, dict):
        d["操作系统"] = _osr
    elif isinstance(_osr, (list, tuple)) and len(_osr) >= 2:
        d["操作系统"] = {"版本": _osr[0], "构建号": _osr[1]}
    else:
        d["操作系统"] = {"原始值": _osr}
    d["硬件概要"] = _safe(S.sys_basic, {}) or {}
    d["主板"] = _safe(S.baseboard, {}) or {}
    # 拓扑只出摘要：把 16 个逻辑核逐个列出来会占掉报告一大半篇幅
    _tp = _safe(S.cpu_topology, {}) or {}
    d["CPU 拓扑"] = {"逻辑核": _tp.get("logical"),
                     "P 核数": len(_tp.get("p_logicals") or []),
                     "E 核数": len(_tp.get("e_logicals") or [])}
    d["内存条"] = _mem_rows(_safe(S.memory_modules, []) or [])
    # 显存：server 给的是**字节数**，报告里要人话（0 表示集成显卡/虚拟适配器共享内存）
    _gpu = _safe(S.gpu_vram, {}) or {}
    if isinstance(_gpu, dict):
        d["显卡"] = {}
        for _n, _b in _gpu.items():
            try:
                _v = int(_b or 0)
            except (TypeError, ValueError):
                _v = 0
            # 显存按 1024 进制 GB（4 GB，不是 4096 MB）；0 → 共享内存，绝不显示 0 GB
            d["显卡"][_n] = _bytes_gb(_v) if _v > 0 else "（集成/共享内存）"
    else:
        d["显卡"] = _gpu
    d["显示器"] = _safe(S.monitors, []) or []
    # 磁盘：同样把字节换成 GB，并给出使用率
    _disks = _safe(S.disks, []) or []
    d["磁盘"] = [{"盘符": x.get("drive"),
                  "总量": _gb(x.get("total")), "已用": _gb(x.get("used")),
                  "可用": _gb(x.get("free")),
                  "使用率": ("%s%%" % x.get("percent")) if x.get("percent") is not None else "-"}
                 for x in _disks]
    # 启动项：只留看得懂的列（hive/path/exe/kind/folder 是给界面用的，报告里是噪音）
    _st = _safe(S.list_startup, []) or []
    d["启动项"] = [{"名称": x.get("name"),
                    "状态": "已启用" if x.get("enabled") else "已禁用",
                    "可启停": "是" if x.get("managed") else "否（RunOnce）",
                    "发布者": x.get("publisher") or "-",
                    "命令": x.get("cmd")}
                   for x in _st]
    d["Windows 更新"] = _safe(S.update_status, {}) or {}
    d["Defender"] = _safe(S.defender_status, {}) or {}
    _rules = _safe(S.load_rules_with_state, []) or []
    d["系统优化状态"] = {
        "规则总数": len(_rules),
        "已处于优化目标状态": sum(1 for r in _rules if r.get("state") is True),
        "说明": "「已处于优化目标状态」只统计只读检测结果，不代表本工具改动过系统",
    }
    return d


# ---------------------------------------------------------------- 渲染
def _e(s):
    return html.escape(_CTRL.sub("", "" if s is None else str(s)))


def _render(v):
    """通用渲染：dict → 两列表；list[dict] → 表格；list → 列表；其它 → 文本。"""
    if isinstance(v, dict):
        if not v:
            return "<i>无</i>"
        return "<table>" + "".join(
            "<tr><th>%s</th><td>%s</td></tr>" % (_e(k), _render(x))
            for k, x in v.items()) + "</table>"
    if isinstance(v, (list, tuple)):
        if not v:
            return "<i>无</i>"
        if all(isinstance(x, dict) for x in v):
            keys = []
            for x in v:                      # 取并集，避免某条多一个字段就丢列
                for k in x:
                    if k not in keys:
                        keys.append(k)
            head = "".join("<th>%s</th>" % _e(k) for k in keys)
            body = "".join(
                "<tr>" + "".join("<td>%s</td>" % _render(x.get(k)) for k in keys)
                + "</tr>" for x in v)
            return "<table><tr>%s</tr>%s</table>" % (head, body)
        return "<ul>" + "".join("<li>%s</li>" % _render(x) for x in v) + "</ul>"
    if v is None or v == "":
        return "<i>读取失败或无</i>"
    return _e(v)


_CSS = """
body{font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
     color:#1c2028;background:#f6f7f9;margin:0;padding:28px}
.wrap{max-width:980px;margin:0 auto;background:#fff;border:1px solid #e3e6ea;
      border-radius:10px;padding:26px 30px}
h1{font-size:21px;margin:0 0 4px}
.sub{color:#68707c;font-size:12px;margin-bottom:20px}
h2{font-size:15px;margin:22px 0 8px;padding-bottom:6px;border-bottom:1px solid #eceef1}
table{border-collapse:collapse;width:100%;margin:2px 0 4px}
th,td{border:1px solid #e6e9ed;padding:5px 9px;text-align:left;vertical-align:top}
th{background:#f7f8fa;font-weight:600;color:#3a4150;white-space:nowrap}
td table{margin:0}
i{color:#9aa1ad}
ul{margin:4px 0 4px 18px;padding:0}
@media print{body{background:#fff;padding:0}.wrap{border:0;border-radius:0}}
"""


def report_html(d=None):
    """生成单文件 HTML（内联样式，双击可看、可直接打印成 PDF）。"""
    d = d or report_data()
    parts = ["<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">",
             "<title>win系统工具箱 系统报告</title><style>%s</style></head><body>" % _CSS,
             "<div class=\"wrap\"><h1>系统报告</h1>",
             "<div class=\"sub\">由 win系统工具箱 生成 · %s · 全部为只读探测，未改动系统"
             "</div>" % _e(d.get("生成时间"))]
    for k, v in d.items():
        if k == "生成时间":
            continue
        parts.append("<h2>%s</h2>%s" % (_e(k), _render(v)))
    parts.append("</div></body></html>")
    out = "".join(parts)
    if i18n.is_en():
        out = out.replace('lang="zh-CN"', 'lang="en"')
        out = i18n.localize_text(out)
    return out


def report_md(d=None):
    """生成 Markdown（贴到聊天/文档里都行）。"""
    d = d or report_data()

    def md(v, indent=""):
        if isinstance(v, dict):
            if not v:
                return ["%s_无_" % indent]
            out = []
            for k, x in v.items():
                if isinstance(x, (dict, list, tuple)) and x:
                    out.append("%s- **%s**：" % (indent, k))
                    out += md(x, indent + "  ")
                else:
                    out.append("%s- **%s**：%s" % (indent, k, _flat(x)))
            return out
        if isinstance(v, (list, tuple)):
            if not v:
                return ["%s_无_" % indent]
            if all(isinstance(x, dict) for x in v):
                keys = []
                for x in v:
                    for k in x:
                        if k not in keys:
                            keys.append(k)
                lines = ["%s| %s |" % (indent, " | ".join(str(k) for k in keys)),
                         "%s|%s" % (indent, "|".join(["---"] * len(keys)))]
                for x in v:
                    lines.append("%s| %s |" % (
                        indent, " | ".join(_flat(x.get(k)) for k in keys)))
                return lines
            return ["%s- %s" % (indent, _flat(x)) for x in v]
        return ["%s%s" % (indent, _flat(v))]

    def _flat(x):
        if x is None or x == "":
            return "_读取失败或无_"
        if isinstance(x, bool):
            return "是" if x else "否"
        return _CTRL.sub("", str(x)).replace("|", "/").replace("\n", " ")

    lines = ["# 系统报告", "",
             "- 生成时间：%s" % d.get("生成时间"),
             "- 全部为只读探测，未改动系统", ""]
    for k, v in d.items():
        if k == "生成时间":
            continue
        lines += ["## %s" % k, ""] + md(v) + [""]
    out = "\n".join(lines)
    if i18n.is_en():
        out = i18n.localize_text(out)
    return out
