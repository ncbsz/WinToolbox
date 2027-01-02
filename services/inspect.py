# -*- coding: utf-8 -*-
"""验机报告（R03）：静态硬件核对 + 电池健康 + 三档结论 + HTML/MD 导出。

════════ 本模块只做四件事，全部复用既有函数 ════════
1. `collect()` —— 拼 `disk_smart` / `monitors` / `memory_modules` / `baseboard` /
   `sys_basic` / `cpu_topology` / `gpu_vram` / `net_adapters` 的返回，每块带 `errors`
   （读不到必写，绝不把"读失败"渲染成"正常"）。
2. `battery_info()` —— `powercfg /batteryreport /xml` 解析（R07 一并落进来）。
3. `judge(d)` —— 把 §1.4.2 的判定表实现成**纯函数**（输入 dict，输出 verdict，可单测）。
4. `report_html(d)` / `report_md(d)` —— 复用 `report._CSS/_render/_e`，不新写 300 行 CSS。

**明确砍掉**（用户拍板）：坏点轮播、104 键可视化。`judge()` 保留 `dead_pixel` /
`keys_missing` 两个输入位（将来若要接回来不用改判定），但本页**不采集**、恒传 None。

⚠️ 本模块不顶层 import server（会形成 services -> server 的加载环），
需要 hw/disk/gpu/net 的数据时走 `_srv()` 惰性取（与 journal.py / history.py 同款）。
"""
import json
import os
import tempfile
import time
import xml.etree.ElementTree as ET

from services._win import run, ps
from version import APP_VER

SCHEMA = "wtb.inspect/1"


def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


# ---------------------------------------------------------------- 采集
def _sect(data, errors=None):
    """一个报告分区的标准容器：数据 + 错误列表。"""
    return {"data": data, "errors": list(errors or [])}


def _gather(fn):
    """调一个采集函数 → 标准分区；异常进 errors（读失败必明说）。"""
    try:
        return _sect(fn(), [])
    except Exception as e:
        return _sect(None, [str(e).strip()[:90] or type(e).__name__])


def collect():
    """拼出完整验机报告（只读；`disk_smart` / `battery_info` 各一次真实往返）。"""
    srv = _srv()
    out = {
        "schema": SCHEMA,
        "app_ver": APP_VER,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "sections": {},
    }
    # 主板 / BIOS / 系统 / CPU —— 尽量并成一张「机器」表
    out["sections"]["机器"] = _gather(lambda: {
        "主板": (srv.baseboard() or {}).get("label") or "",
        "操作系统": _srv_os(srv),
        "CPU": (srv.sys_basic() or {}).get("cpu") or "",
        "核心 / 线程": _cpu_cores(srv),
    })
    out["sections"]["硬盘"] = _gather(lambda: _disks_verdict(srv))
    out["sections"]["显示器"] = _gather(lambda: srv.monitors())
    out["sections"]["内存"] = _gather(lambda: _memory_verdict(srv))
    out["sections"]["显卡"] = _gather(lambda: _gpu_verdict(srv))
    out["sections"]["网卡"] = _gather(lambda: srv.net_adapters())
    out["sections"]["电池"] = _gather(battery_info)
    return out


def _srv_os(srv):
    sb = srv.sys_basic() or {}
    rel = sb.get("release") or ""
    caption = sb.get("caption") or ""
    return ("%s %s" % (caption, rel)).strip() or caption or ""


def _cpu_cores(srv):
    sb = srv.sys_basic() or {}
    c, l = sb.get("cores"), sb.get("logical")
    if c is None or l is None:
        return ""
    return "%d 核 / %d 线程" % (c, l)


def _disks_verdict(srv):
    """disk_smart + 每盘一条中文健康结论（复用 _disk_health_verdict 的原句）。"""
    rows = srv.disk_smart(force=True) or []
    verdict = srv._disk_health_verdict
    for r in rows:
        try:
            r["_verdict"] = verdict(r) if callable(verdict) else ""
        except Exception:
            r["_verdict"] = ""
    return rows


def _memory_verdict(srv):
    mods = srv.memory_modules() or []
    total = sum(int(m.get("capacity") or 0) for m in mods)
    return {"modules": mods, "total_bytes": total,
            "total_gb": round(total / (1024 ** 3), 1) if total else 0}


def _gpu_verdict(srv):
    """gpu_vram 返回 {显卡名: 显存字节} → 转成 [{name, vram}]，便于统一文字化。

    原结构是「键 = 显卡名、值 = 字节」的 label→value dict，`localize_section` 只认
    字段名 key，会把它当字段名处理（显卡名倒是原样保留，但显存字节加不上 GB 单位）。
    转成字段 dict 后，`name`/`vram` 走同一套 _KEY_CN + 单位格式化。

    vram<=0（核显 / 虚拟显示适配器，注册表与 AdapterRAM 兜底后仍为 0）→ vram=None
    + 备注，**绝不显示「0 GB」**（AIDA64 对这类卡显示「共享系统内存」口径）。
    """
    g = srv.gpu_vram() or {}
    out = []
    for n, b in g.items():
        if not isinstance(n, str):
            continue
        try:
            v = int(b or 0)
        except (TypeError, ValueError):
            v = 0
        if v > 0:
            out.append({"name": n, "vram": v})
        else:
            out.append({"name": n, "vram": None,
                        "note": "无独立显存（共享系统内存）"})
    return out


# ---------------------------------------------------------------- 电池（R07）
def _battery_err_text(raw):
    """把 powercfg / WMI 的原始报错归一成一句，并给 0x422 加可操作提示。

    0x422 = 1066 = ERROR_SERVICE_DISABLED：powercfg 内部要经 WMI（Winmgmt），
    服务被禁用时这里和 WMI 回退会一起失败。别只丢个十六进制码给用户。
    """
    raw = (raw or "").strip()
    head = raw[:120] or "无输出"
    hint = ""
    low = raw.lower()
    if ("0x422" in raw or "服务被禁用" in raw or "无法启动服务" in raw
            or "1066" in raw or ("service" in low and "disabled" in low)):
        hint = "；WMI 服务（Winmgmt）可能被禁用，可在「启动与服务」页启用后重试"
    return "powercfg /batteryreport 失败（%s）%s" % (head, hint)


def _battery_wmi():
    """WMI 回退（powercfg 失败时的第二路）：root\\WMI 的 ACPI 电池类 + Win32_Battery。

    多数笔记本的 Win32_Battery（root\\CIMV2）只给 Name、不给容量；设计容量 / 满充 /
    循环次数要从 root\\WMI 命名空间的 MSBatteryClass 拿（AIDA64 同款数据源）：
      - BatteryStaticData           → DesignedCapacity（设计容量 mWh）+ ManufactureName
      - BatteryFullChargedCapacity  → FullChargedCapacity（满充 mWh）
      - BatteryCycleCount           → CycleCount（循环次数）
    ⚠️ BatteryStaticData 只能用 Get-WmiObject 读（Get-CimInstance 会读不到），
    powershell.exe(5.1) 原生支持 Get-WmiObject，故这里 OK。
    """
    script = (
        "$n=(Get-CimInstance -ClassName Win32_Battery -ErrorAction SilentlyContinue "
        "| Select-Object -First 1).Name;"
        "$sd=Get-WmiObject -Namespace 'root\\wmi' -Class BatteryStaticData "
        "-ErrorAction SilentlyContinue | Select-Object -First 1;"
        "$fc=(Get-CimInstance -Namespace 'root\\wmi' -Class BatteryFullChargedCapacity "
        "-ErrorAction SilentlyContinue | Select-Object -First 1).FullChargedCapacity;"
        "$cc=(Get-CimInstance -Namespace 'root\\wmi' -Class BatteryCycleCount "
        "-ErrorAction SilentlyContinue | Select-Object -First 1).CycleCount;"
        "[pscustomobject]@{Name=$n;DesignedCapacity=$sd.DesignedCapacity;"
        "ManufactureName=$sd.ManufactureName;FullChargedCapacity=$fc;CycleCount=$cc}"
        "| ConvertTo-Json -Compress"
    )
    rc, out = ps(script, timeout=40)
    if rc != 0 or not (out or "").strip():
        return {"has_battery": None, "error": _battery_err_text(out)}
    try:
        data = json.loads((out or "").strip() or "[]")
    except (ValueError, TypeError):
        return {"has_battery": None, "error": "WMI 电池查询结果解析失败"}
    if isinstance(data, dict):
        data = [data]
    bats = [x for x in (data or []) if isinstance(x, dict)]
    if not bats:
        return {"has_battery": False, "batteries": []}

    def _num(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    out = []
    for b in bats:
        design = _num(b.get("DesignedCapacity"))
        full = _num(b.get("FullChargedCapacity"))
        # 0 或 None 都当「没读到」（电池容量不可能是 0 mWh），显示 —，别拿 0 误导
        if design is not None and design <= 0:
            design = None
        if full is not None and full <= 0:
            full = None
        wear = round((design - full) * 100.0 / design, 1) if design else None
        if wear is not None and wear < 0:   # 满充>设计（新电池）→ 损耗按 0，不给负值
            wear = 0.0
        _mfr = str(b.get("ManufactureName") or "").strip()
        out.append({
            "name": str(b.get("Name") or "").strip(),
            "design_capacity": design,           # mWh
            "full_charge_capacity": full,        # mWh
            "cycle_count": _num(b.get("CycleCount")),
            "manufacturer": _mfr or None,
            "wear_pct": wear,
        })
    return {"has_battery": True, "batteries": out}


def battery_info():
    """电池健康三要素：`powercfg /batteryreport /xml` → WMI 回退。

    无 `<Battery>` → `has_battery=False`（台式机显示"本机无电池"，不是一张空表）。
    powercfg 未被安全策略拦，可直接 `run(["powercfg", ...])`；**必须用 /xml**：
    HTML 版是 mso 表格，解析脆，XML 才有 DesignCapacity / FullChargeCapacity /
    CycleCount 这几个结构化字段。
    用户机上 powercfg 报 0x422（WMI/Winmgmt 被禁用）时，改走 Win32_Battery 回退；
    WMI 也读不到才返回 error，且 error 里带可操作提示。

    读成功（has_battery=True）时会顺手记一条损耗历史（与 disk 的 SMART 历史同款
    采样行为）；读失败绝不写历史。
    """
    tmp = os.path.join(tempfile.gettempdir(), "wtb_battery_%d.xml" % os.getpid())
    res = None
    try:
        rc, _out = run(["powercfg", "/batteryreport", "/output", tmp, "/xml"],
                       timeout=40)
        if rc != 0 or not os.path.isfile(tmp):
            # powercfg 失败（常见 0x422）→ 先试 WMI，读不到再报错
            wmi = _battery_wmi()
            if wmi.get("has_battery") is not None:
                res = wmi
            else:
                res = {"has_battery": None, "error": _battery_err_text(_out)}
        else:
            root = ET.parse(tmp).getroot()
            bats = root.findall(".//Battery")
            if not bats:
                res = {"has_battery": False, "batteries": []}
            else:
                out = []
                for b in bats:
                    def _num(tag):
                        try:
                            return int(b.findtext(tag) or 0)
                        except (TypeError, ValueError):
                            return 0
                    design, full = _num("DesignCapacity"), _num("FullChargeCapacity")
                    wear = round((design - full) * 100.0 / design, 1) if design else None
                    if wear is not None and wear < 0:   # 满充>设计（新电池）→ 损耗按 0，不给负值
                        wear = 0.0
                    out.append({
                        "name": (b.findtext("Id") or "").strip(),
                        "design_capacity": design,           # mWh
                        "full_charge_capacity": full,        # mWh
                        "cycle_count": _num("CycleCount"),
                        "wear_pct": wear,
                    })
                res = {"has_battery": True, "batteries": out}
    except Exception as e:
        # powercfg 解析异常也兜一次 WMI（个别 OEM 的 XML 结构怪异）
        wmi = _battery_wmi()
        if wmi.get("has_battery") is not None:
            res = wmi
        else:
            res = {"has_battery": None, "error": str(e).strip()[:90] or "解析失败"}
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass                         # 临时文件删不掉不影响结果
    _battery_sample_history(res)
    return res


def _battery_hist_path():
    """电池损耗历史文件路径（与 SMART 历史同放在 DATA_ROOT 下）。"""
    return os.path.join(_srv().DATA_ROOT, "battery_history.json")


def battery_history(append=None, keep=60, ts=None):
    """电池损耗历史（最近 N 次采样）：[{"ts", "design_capacity",
    "full_charge_capacity", "cycle_count", "wear_pct"}, ...]。

    读历史绝不报错（文件坏/缺就当没有），写入失败也静默；`append` 传入本次采到的
    电池记录，同一分钟重复采样只保留最后一条（避免手动多刷把历史挤满）。
    """
    path = _battery_hist_path()
    data = []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            data = []
    except (OSError, ValueError):
        data = []                      # 刻意静默：历史坏了就当没有
    if append is not None:
        ts = ts or time.strftime("%m-%d %H:%M")
        for b in append or []:
            if not isinstance(b, dict):
                continue
            rec = {"ts": ts,
                   "design_capacity": b.get("design_capacity"),
                   "full_charge_capacity": b.get("full_charge_capacity"),
                   "cycle_count": b.get("cycle_count"),
                   "wear_pct": b.get("wear_pct")}
            # 同一分钟内重复采样只留最后一条
            if data and data[-1].get("ts") == ts:
                data[-1] = rec
            else:
                data.append(rec)
        data = data[-max(4, keep):]
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(data, ensure_ascii=False))
            os.replace(tmp, path)      # 原子写：先写临时文件再替换
        except OSError:
            pass                       # 写不进去也不该让检测失败
    return data


def _battery_sample_history(res):
    """只有真读到电池（has_battery=True 且有数据）才记一条历史 —— 读失败绝不写。"""
    try:
        bats = (res or {}).get("batteries") or []
        if (res or {}).get("has_battery") is True and bats:
            battery_history(append=[bats[0]])
    except Exception:
        pass                           # 历史只是采样参考，任何异常都不该影响读取结果


# ---------------------------------------------------------------- 分档判定
def judge(d):
    """三档结论：`正常 / 注意 / 建议退换`。输入 dict，输出 `{level, reasons, level_color}`。

    判定表（写死、可查、可测；**每个档位必须带依据，不许只给颜色**）：
      电池损耗 > 30% → 建议退换；20~30% → 注意
      SMART 健康结论 ∉ {良好, 未知} → 建议退换
      SMART 待映射/不可校正扇区 > 0 → 建议退换
      通电小时超过"卖家声称成色"阈值 → 注意
      容量 ≠ 标称 → 建议退换
      屏幕亮点 > 0 → 注意（交互测试已砍，本版恒 None）
      键盘有键未触达 → 注意（交互测试已砍，本版恒 None）
      都不满足 → 正常

    任何"读不到"都不触发退换（读不到 ≠ 有问题），只在 reasons 里如实说明"该项未读到"。
    """
    reasons = []
    severity = 1                       # 1=正常 2=注意 3=建议退换（取最高）
    _GOOD = {"", "良好", "未知", "OK", "Healthy", "正常"}

    def add(sev, text):
        nonlocal severity
        reasons.append(text)
        severity = max(severity, sev)

    # 电池损耗
    wear = d.get("battery_wear_pct")
    if wear is not None:
        if wear > 30:
            add(3, "电池损耗 %d%%（设计容量 %s Wh / 满充 %s Wh），建议退换"
                % (round(wear), d.get("battery_design") or "?",
                   d.get("battery_full") or "?"))
        elif wear >= 20:
            add(2, "电池损耗 %d%%（20%%~30%% 区间），注意" % round(wear))
    # SMART
    health = d.get("smart_health")
    if isinstance(health, (tuple, list)):
        health = health[1] if len(health) > 1 else (health[0] if health else "")
    if health is not None and str(health) not in _GOOD:
        add(3, "磁盘健康结论：%s（SMART 判定非良好，建议备份并送修）" % health)
    pend = d.get("pending_sectors")
    if pend:
        add(3, "磁盘存在 %d 个待映射/不可校正扇区（数据可能读不出，建议备份后送修）" % pend)
    # 通电小时
    hours = d.get("power_on_hours")
    claim_hours = d.get("claimed_hours")
    if hours is not None and claim_hours:
        if hours > claim_hours:
            add(2, "通电 %d 小时（约 %d 天），超过卖家声称成色对应 %d 小时"
                % (hours, round(hours / 24), claim_hours))
    # 容量 ≠ 标称
    if d.get("capacity_mismatch"):
        add(3, "标称容量与实际不符：%s" % (d.get("capacity_mismatch") or ""))
    # 交互（已砍，恒 None）
    if d.get("dead_pixel"):
        add(2, "白屏下测到 %d 个亮点" % int(d["dead_pixel"]))
    if d.get("keys_missing"):
        add(2, "键盘有 %d 个键未触达：%s"
             % (len(d["keys_missing"]), "、".join(d["keys_missing"])))
    # 读不到项如实写进依据（不触发退换）
    for k, label in (("smart_health", "磁盘健康"), ("battery_wear_pct", "电池损耗")):
        if d.get(k) is None and d.get(k + "_err"):
            reasons.append("%s未读到：%s" % (label, d[k + "_err"]))

    level = {1: "正常", 2: "注意", 3: "建议退换"}[severity]
    ret = {"level": level, "reasons": reasons,
           "level_color": {"正常": "OK", "注意": "WARN", "建议退换": "ERR"}[level]}
    return ret


def capacity_mismatch_text(nominal_gb, rows):
    """标称容量（GB，十进制）vs 实际物理盘总容量 → 不符文案；未填/读不到 → ""。

    磁盘标称容量用十进制（1TB=1000GB），而系统读到的物理盘字节数（Get-PhysicalDisk
    Size）本身比标称略低（换算成 GiB 后的那点差）。所以只在**短 5% 以上**时才判
    「不符」，避免把正常的进制换算误报成假盘/扩容盘。
    """
    try:
        nominal = float(nominal_gb)
    except (TypeError, ValueError):
        return ""
    if nominal <= 0:
        return ""
    total = sum(int(r.get("size") or 0) for r in (rows or []))
    if total <= 0:
        return ""
    actual_gb = total / 1e9
    if actual_gb >= nominal * 0.95:
        return ""
    return "标称 %g GB，实际约 %.0f GB" % (nominal, actual_gb)


# ---------------------------------------------------------------- 字段中文映射 / 过滤
# 硬盘（disk_smart 返回）与电池（battery_info 返回）的英文 key → 中文 label。
# 页面（pages/inspect.py）与导出（report_html / report_md）**共用**这一套，
# 避免「页面是中文、导出又是英文」的割裂。未列出的 key 原样保留（其它分区走 fallback）。
_KEY_CN = {
    # 硬盘（disk_smart）
    "name": "名称",
    "media": "介质",
    "bus": "总线",
    "health": "健康状态",
    "op": "运行状态",
    "size": "容量",
    "temp": "温度",
    "hours": "通电时长",
    "wear": "已用寿命",
    "read_err": "读错误",
    "write_err": "写错误",
    "data_read": "数据读取",
    "data_write": "数据写入",
    "spare": "可用备用",
    "crit": "严重警告",
    "media_err": "介质错误",
    "pending": "待映射扇区",
    "uncorr": "不可校正扇区",
    "health_pct": "健康度",
    "verdict": "健康结论",
    "hist_delta": "健康度变化",
    "hist_span_d": "历史跨度",
    "sm_note": "提示",
    # 电池（battery_info）
    "has_battery": "有无电池",
    "batteries": "电池列表",
    "design_capacity": "设计容量",
    "full_charge_capacity": "满充容量",
    "cycle_count": "循环次数",
    "wear_pct": "损耗",
    "error": "错误",
    # 内存（_memory_verdict / memory_modules）
    "modules": "内存条",
    "total_bytes": "总容量",
    "manufacturer": "厂商",
    "capacity": "容量",
    "speed": "频率",
    "part": "型号",
    "type": "类型",
    # 显示器（monitors）
    "vendor": "厂商",
    "pnp": "PNP 码",
    "inch": "尺寸",
    # 显卡（_gpu_verdict 转出的 {name, vram, note}）
    "vram": "显存",
    "note": "备注",
    # 网卡（net_adapters）
    "kind": "类型",
    "link_mbps": "协商速率",
    "desc": "描述",
    "status": "状态",
    # 机器（collect() 手工拼的标签；「CPU」是纯 ASCII，必须显式登记，否则会被下面
    # localize_section 的「未映射英文 key 丢弃」兜底误伤）
    "CPU": "CPU",
}

# 纯内部实现细节：不给用户看。attrs = 原始 SMART 属性表、wear_src = 数据来源标记、
# nvme / ata / dev = 走哪条解析路径的标记、predict_fail = 全局预测失败位图；
# total_gb 与 total_bytes 是同一容量的两种表示（只留 total_bytes → GB）；
# up 是「是否在线」布尔标志（net_adapters 已只返回在线卡，恒 True）。
# 另外 `_` 开头的键（_verdict 等）也一律隐藏。
_HIDDEN_KEYS = frozenset({
    "dev", "attrs", "nvme", "ata", "wear_src", "predict_fail",
    "total_gb", "up",
})


def _is_hidden(k):
    return str(k).startswith("_") or k in _HIDDEN_KEYS


def _bytes_gb(v):
    """字节 → GB（内存/显存按 1024 进制；整 GB 不带小数）。"""
    try:
        g = float(v) / (1024 ** 3)
    except (TypeError, ValueError):
        return str(v)
    return ("%d GB" % round(g)) if abs(g - round(g)) < 0.05 else ("%.1f GB" % g)


def fmt_disk_size(v):
    """磁盘容量显示口径：二进制 GB（÷1024³，对齐资源管理器 / AIDA64 的 931.5 GB），
    括号内补十进制标称容量（如 1TB 盘 → "931.5 GB（标称 1.0 TB）"）。

    标称取整：≥0.95 TB 显示 "%.1f TB"，否则 "%.0f GB"（十进制）。
    底层 disk_smart 的 size 仍是原始字节，本函数只管显示。
    """
    try:
        n = float(v)
    except (TypeError, ValueError):
        return str(v)
    if n <= 0:
        return "—"
    gib = n / (1024.0 ** 3)
    tb = n / 1e12
    nominal = ("%.1f TB" % tb) if tb >= 0.95 else ("%.0f GB" % (n / 1e9))
    return "%.1f GB（标称 %s）" % (gib, nominal)


def _fmt_data_amount(v):
    """NVMe 数据读取/写入量：字节 → 按十进制自适应 TB/GB/MB（对齐 AIDA64 的
    Data Units Read/Written 显示口径）。"""
    try:
        n = float(v)
    except (TypeError, ValueError):
        return str(v)
    if n <= 0:
        return "—"
    tb = n / 1e12
    if tb >= 1:
        return "%.2f TB" % tb
    gb = n / 1e9
    if gb >= 1:
        return "%.1f GB" % gb
    return "%.0f MB" % (n / 1e6)


def _fmt_speed(nominal, run=None):
    """内存频率显示口径（对齐 AIDA64）：主标称频率；当前运行频率不同才附注。

    标称 3200 / 当前 2933 → "3200 MHz（当前 2933）"；两者相同 → "3200 MHz"。
    """
    if not nominal:
        return nominal
    base = "%s MHz" % nominal
    try:
        if run and int(float(run)) != int(float(nominal)):
            base += "（当前 %d）" % int(float(run))
    except (TypeError, ValueError):
        pass
    return base


def _fmt_scalar(k, v):
    """给特殊键的标量值加单位（容量/温度/时长/百分比/速率/尺寸…）。"""
    if v is None or v == "":
        return v                      # 空值保持原样，交给渲染层显示空态（—）
    if k == "has_battery":
        return {True: "有", False: "无"}.get(v, v)   # None 已在上方 return，无 None 分支
    try:
        if k == "size":
            return fmt_disk_size(v)   # 二进制 GB + 十进制标称（对齐资源管理器/AIDA64）
        if k in ("design_capacity", "full_charge_capacity"):
            # mWh → Wh，与 pages/power.py 的 _wh() 同口径；0 = 没读到，显示 —
            return ("%.1f Wh" % (float(v) / 1000.0)) if v else "—"
        if k in ("total_bytes", "capacity"):
            return _bytes_gb(v)
        if k == "vram":
            return "共享内存" if not v else _bytes_gb(v)  # 核显绝不显示「0 GB」
        if k == "temp":
            return "%s ℃" % v
        if k == "hours":
            return "%s 小时" % v
        if k in ("data_read", "data_write"):
            return _fmt_data_amount(v)   # NVMe 数据读取/写入量（TB/GB/MB）
        if k == "speed":
            return "%s MHz" % v
        if k == "inch":
            return "%s 英寸" % v
        if k == "link_mbps":
            try:
                mbps = int(v)
            except (TypeError, ValueError):
                return str(v)
            return ("%.1f Gbps" % (mbps / 1000.0)) if mbps >= 1000 else ("%d Mbps" % mbps)
        if k in ("wear", "spare", "health_pct", "wear_pct"):
            return "%d%%" % round(float(v))   # AIDA64 口径：整数百分比
        if k == "status":
            return {"up": "在线", "down": "离线"}.get(str(v).strip().lower(), v)
        if k == "health":
            return {"Healthy": "健康", "Warning": "警告",
                    "Unhealthy": "不良"}.get(str(v).strip(), v)
        if k == "op":
            return {"OK": "正常", "Degraded": "降级", "Error": "错误",
                    "Stale": "过时", "No Contact": "无响应",
                    "Starting": "启动中", "Stopping": "停止中"}.get(str(v).strip(), v)
    except (TypeError, ValueError):
        return v
    return v


def localize_section(v):
    """递归把分区数据本地化：过滤内部字段、英文键→中文、特殊值加单位。

    返回**新**结构，不原地改传入数据（页面 / 导出各自持有，互不污染）。
    """
    if isinstance(v, dict):
        out = {}
        # 内存条：频率主显示标称（AIDA64 口径），当前运行频率不同才附注
        # 「（当前 xxxx）」。speed_run 是纯显示附注字段，折叠进「频率」后不单列
        # （下方未映射 ASCII 兜底也会丢弃它）。
        _run = v.get("speed_run")
        for k, x in v.items():
            if _is_hidden(k):
                continue
            # 防御性兜底：未映射的纯英文 key 直接丢弃（不裸奔）；中文 key（如「机器」
            # 分区的「主板/操作系统/CPU/核心 线程」）非 ASCII，仍原样透传，不误伤。
            if k not in _KEY_CN and str(k).isascii():
                continue
            nk = _KEY_CN.get(k, k)
            if isinstance(x, (dict, list, tuple)):
                out[nk] = localize_section(x)
            elif k == "speed":
                out[nk] = _fmt_speed(x, _run)
            else:
                out[nk] = _fmt_scalar(k, x)
        return out
    if isinstance(v, (list, tuple)):
        return [localize_section(x) for x in v]
    return v


def _txt(v, indent):
    """把（已本地化的）数据摊成多行缩进文本，None/"" → "—"。"""
    pad = "  " * indent
    if isinstance(v, dict):
        if not v:
            return pad + "（无）"
        return "\n".join("%s%s：%s" % (pad, k, _txt(x, indent + 1).lstrip())
                         for k, x in v.items())
    if isinstance(v, (list, tuple)):
        if not v:
            return pad + "（无）"
        return "\n".join("%s· %s" % (pad, _txt(x, indent + 1).lstrip()) for x in v)
    if v is None or v == "":
        return pad + "—"
    return pad + str(v)


def fmt_text(v):
    """分区数据 → 多行中文文本（页面与 Markdown 导出共用）。

    内部：先 `localize_section()`（过滤 + 中文键 + 单位），再摊成缩进文本。
    """
    return _txt(localize_section(v), 0)


# ---------------------------------------------------------------- 渲染
def _verdict_from_collect(sections):
    """从 collect() 的 sections 里抽 judge() 需要的字段（页面 / 导出共用）。"""
    d = {"battery_wear_pct": None, "battery_design": None, "battery_full": None,
         "smart_health": None, "pending_sectors": None, "power_on_hours": None,
         "claimed_hours": None, "capacity_mismatch": None,
         "dead_pixel": None, "keys_missing": None,
         "smart_health_err": "", "battery_wear_pct_err": ""}
    bat = (sections.get("电池") or {}).get("data") or {}
    if isinstance(bat, dict) and bat.get("has_battery") and bat.get("batteries"):
        b0 = bat["batteries"][0]
        d["battery_wear_pct"] = b0.get("wear_pct")
        d["battery_design"] = round((b0.get("design_capacity") or 0) / 1000.0, 1)
        d["battery_full"] = round((b0.get("full_charge_capacity") or 0) / 1000.0, 1)
    elif isinstance(bat, dict) and bat.get("has_battery") is None and bat.get("error"):
        d["battery_wear_pct_err"] = bat["error"]
    disks = (sections.get("硬盘") or {}).get("data") or []
    for r in (disks if isinstance(disks, list) else []):
        _v = r.get("_verdict")
        # `_disk_health_verdict` 返回 (err, 结论) 二元组，也可能直接是字符串 —— 都归一成文本
        if isinstance(_v, (tuple, list)):
            _v = _v[1] if len(_v) > 1 else (_v[0] if _v else "")
        d["smart_health"] = _v or r.get("health") or ""
        d["power_on_hours"] = r.get("hours")
        # 待映射/不可校正扇区：NVMe 用 media_err（介质与数据完整性错误），
        # ATA 用属性 197(0xC5 待映射) + 198(0xC6 不可校正)。
        # ⚠️ 旧代码引用 "realloc" 这个 key —— 但 disk_smart 从不产出它（恒 0），
        # 结果 ATA 盘真实的待映射/不可校正扇区永远进不了判定依据，还把
        # media_err(0x05 重映射) 误当成「待映射/不可校正」写进依据文案。
        if r.get("nvme"):
            d["pending_sectors"] = r.get("media_err") or 0
        else:
            d["pending_sectors"] = (r.get("pending") or 0) + (r.get("uncorr") or 0)
        break
    return d


def report_html(d):
    """单文件 HTML（复用 report._CSS/_render/_e，双击可看、可打印 PDF）。"""
    from services import report as R
    v = d.get("verdict") or {}
    secs = d.get("sections") or {}
    parts = ["<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">",
             "<title>win系统工具箱 验机报告</title><style>%s</style></head><body>" % R._CSS,
             "<div class=\"wrap\"><h1>验机报告</h1>",
             "<div class=\"sub\">%s · 结论：<b>%s</b> · 全部为只读探测，未改动系统"
             "</div>" % (R._e(d.get("ts")), R._e(v.get("level") or "未知"))]
    if v.get("reasons"):
        parts.append("<h2>结论依据</h2><ul>%s</ul>" % "".join(
            "<li>%s</li>" % R._e(x) for x in v["reasons"]))
    for name, sect in secs.items():
        data = localize_section((sect or {}).get("data"))
        errs = (sect or {}).get("errors") or []
        head = "<h2>%s</h2>" % R._e(name)
        if errs:
            head += "<p><i>读取失败：%s</i></p>" % R._e("；".join(errs))
        parts.append(head + R._render(data))
    parts.append("</div></body></html>")
    return "".join(parts)


def report_md(d):
    """Markdown（贴聊天 / 文档里都行）。"""
    v = d.get("verdict") or {}
    secs = d.get("sections") or {}
    lines = ["# 验机报告", "", "- 时间：%s" % (d.get("ts") or ""),
             "- 结论：**%s**" % (v.get("level") or "未知"), ""]
    if v.get("reasons"):
        lines += ["## 结论依据"] + ["- " + x for x in v["reasons"]] + [""]
    for name, sect in secs.items():
        data = (sect or {}).get("data")
        errs = (sect or {}).get("errors") or []
        lines.append("## %s" % name)
        if errs:
            lines.append("_读取失败：%s_" % "；".join(errs))
        lines.append("```")
        lines.append(fmt_text(data))
        lines.append("```")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- 检测历史 + 两次对比（#9）
def _inspect_hist_path():
    """验机历史文件：WinToolbox_Data/state/inspect_history.json（最近 10 次）。"""
    return os.path.join(_srv().DATA_ROOT, "state", "inspect_history.json")


def inspect_history(append=None, keep=10):
    """读/追加验机历史：[{"ts", "sections"}, ...]。

    读坏了当没有（刻意静默）；写不进去也静默（历史只是对比参考，
    任何异常都不该让检测本身失败）。同一 ts 重复检测只留最后一条。
    """
    path = _inspect_hist_path()
    data = []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            data = []
    except (OSError, ValueError):
        data = []                      # 刻意静默：历史坏了就当没有
    if append is not None:
        ts = append.get("ts") or time.strftime("%Y-%m-%d %H:%M:%S")
        rec = {"ts": ts, "sections": append.get("sections") or {}}
        if data and isinstance(data[-1], dict) and data[-1].get("ts") == ts:
            data[-1] = rec             # 同一秒重复检测只留最后一条
        else:
            data.append(rec)
        data = data[-max(2, int(keep)):]
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, path)      # 原子写
        except OSError:
            pass                       # 写不进去也不该让检测失败
    return data


def _flat_leaves(obj, prefix, out):
    """把（已本地化的）分区数据摊平成 {路径: 叶子值}，列表用 [i]、字典用 . 连接。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            _flat_leaves(v, ("%s.%s" % (prefix, k)) if prefix else str(k), out)
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _flat_leaves(v, "%s[%d]" % (prefix, i), out)
    else:
        out[prefix] = obj


def _cmp_disp(v):
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "是" if v else "否"
    return str(v)


def inspect_compare(prev_sections, cur_sections):
    """对比两次 collect() 的分区数据 → 差异行 [{"path","old","new","kind"}]。

    kind = changed / added / removed。先 localize_section()：隐藏字段不参与、
    值带中文单位（与页面/导出口径一致）。空值统一显示「—」。任何异常吞掉返回 []
    （对比失败不能影响检测本身）。
    """
    try:
        a, b = {}, {}
        for name, sect in (prev_sections or {}).items():
            _flat_leaves(localize_section((sect or {}).get("data")), str(name), a)
        for name, sect in (cur_sections or {}).items():
            _flat_leaves(localize_section((sect or {}).get("data")), str(name), b)
        rows = []
        for k in sorted(set(a) | set(b)):
            if k not in a:
                rows.append({"path": k, "old": "—", "new": _cmp_disp(b.get(k)), "kind": "added"})
            elif k not in b:
                rows.append({"path": k, "old": _cmp_disp(a.get(k)), "new": "—", "kind": "removed"})
            else:
                oa, ob = _cmp_disp(a.get(k)), _cmp_disp(b.get(k))
                if oa != ob:
                    rows.append({"path": k, "old": oa, "new": ob, "kind": "changed"})
        return rows
    except Exception:
        return []
