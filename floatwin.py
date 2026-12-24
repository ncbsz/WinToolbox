# -*- coding: utf-8 -*-
"""桌面悬浮状态窗：CPU / 主频 / 内存 / GPU / 显存 / 磁盘 / 网络 / 功率 / 电压 / 风扇 / 运行时长 / 系统盘。

设计约束（用户明确要求：不接受为此多占系统资源）：
- **不新起采样线程**：数据全部来自 server 侧缓存函数
  （cpu_percent / cpu_freq_mhz / mem_status / perf_stats / gpu_nv_extra /
  cpu_voltage / net_info / disks / uptime_seconds），
  与主界面同一条节奏；
- **隐藏即停**：窗口不可见时 QTimer 停掉，不留常驻空转；
- 分层节奏：主指标 1s；网络 2s；显存/功耗走 server 侧 5s 缓存；电压 30s 缓存；
- 逐项独立 try：某一项读不到只影响自己（显示「—」），不影响其它行；
- 开关与位置存 `win.settings`（float_on / float_pos / float_mode /
  float_rows / float_opacity / float_bg（背景不透明度，0=纯透明挂件）/
  float_top / float_corner）。

口径参考 PerfOverlay（桌面性能检测）：读不到返回 None 而不是 0、单项失败不整体降级。
"""
import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QMenu, QSizePolicy, QVBoxLayout, QWidget)

import server as S
import theme as T
from ui_base import Tasks, settings_save
from ui_kit import style_menu

_GB = 1073741824.0
# 文字颜色预设（hex 大写 → 名称）；与页面「文字颜色」色块一致
_TEXT_COLORS = (("#FFFFFF", "白"), ("#111111", "黑"), ("#4ADE80", "绿"),
                ("#FACC15", "黄"), ("#FB923C", "橙"), ("#F87171", "红"),
                ("#60A5FA", "蓝"), ("#C084FC", "紫"))

# 每个逻辑核心一个独立参数（CPU 按核心分别读取）：核心 1 … 核心 N
# 数量取本机逻辑处理器数（os.cpu_count；上限 64 防超大服务器挤爆设置页）
_N_CORES = max(1, min(64, os.cpu_count() or 1))
_CORE_KEYS = tuple("cpu_core_%d" % (i + 1) for i in range(_N_CORES))
_CORE_PARAMS = tuple(("cpu_core_%d" % (i + 1), "核心 %d" % (i + 1),
                      "逻辑核心 %d 占用 / 频率（PDH 每核）" % (i + 1))
                     for i in range(_N_CORES))

# 每块物理磁盘一组（磁盘 1 / 磁盘 2 …）：温度 / 寿命 / 通电 / 健康 / 读写 / 活动独立显示
# 列表来自注册表 disk\Enum（免 PowerShell，<1ms）；index = 物理磁盘号（同 disk_smart().dev）
_DISKS = S.physical_disks() or [{"index": 0, "label": "磁盘 1", "model": ""}]
_DISK_GROUPS = []
_DISK_KEYS = []
_DISK_SMART_KEYS = []
_DISK_ACT_KEYS = []
for _dd in _DISKS:
    _di = int(_dd.get("index", 0))
    _gl = _dd.get("label") or ("磁盘 %d" % (_di + 1))
    _mdl = str(_dd.get("model") or "").strip()
    if _mdl:
        _gl = "%s · %s" % (_gl, _mdl)
    _ps = (("disk%d_temp" % (_di + 1), "温度",
            "物理磁盘 %d 温度（SMART，需管理员；读不到显示 —）" % (_di + 1)),
           ("disk%d_wear" % (_di + 1), "寿命",
            "物理磁盘 %d 剩余寿命 %%（SMART，需管理员）" % (_di + 1)),
           ("disk%d_hours" % (_di + 1), "通电",
            "物理磁盘 %d 通电时长（SMART，需管理员）" % (_di + 1)),
           ("disk%d_health" % (_di + 1), "健康",
            "物理磁盘 %d 健康状态（物理磁盘可靠性）" % (_di + 1)),
           ("disk%d_rw" % (_di + 1), "读写",
            "物理磁盘 %d 读写速率（读 x.xMB/s 写 x.xMB/s，按盘独立）" % (_di + 1)),
           ("disk%d_util" % (_di + 1), "活动",
            "物理磁盘 %d 活动 %%（PDH %% Disk Time，按盘独立）" % (_di + 1)))
    _DISK_GROUPS.append(("disk%d" % (_di + 1), _gl, _ps))
    for _pp in _ps:
        _DISK_KEYS.append(_pp[0])
        if _pp[0].endswith(("_rw", "_util")):
            _DISK_ACT_KEYS.append(_pp[0])
        else:
            _DISK_SMART_KEYS.append(_pp[0])
_DISK_GROUPS = tuple(_DISK_GROUPS)
_DISK_KEYS = tuple(_DISK_KEYS)
_DISK_SMART_KEYS = tuple(_DISK_SMART_KEYS)
_DISK_ACT_KEYS = tuple(_DISK_ACT_KEYS)


def _rel_luminance(hexv):
    """#RRGGBB → 相对亮度（WCAG）；非法值返回 0（按黑处理）。"""
    h = str(hexv or "").strip().lstrip("#")
    if len(h) == 8:
        h = h[2:]
    if len(h) != 6:
        return 0.0
    try:
        rgb = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    except ValueError:
        return 0.0
    lin = [(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
           for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast_ratio(fg_hex, bg_hex):
    """两色对比度（1.0 ~ 21.0）；用于判断自定义字色在实底卡片上是否读得清。"""
    l1, l2 = _rel_luminance(fg_hex), _rel_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _custom_color_ok(custom, bg_hex, mine=2.5):
    """自定义字色在给定底色上是否可读（白底白字 / 黑底黑字这类要拦下来）。"""
    try:
        return contrast_ratio(custom, bg_hex) >= mine
    except Exception:
        return True


class FloatMonitor(QWidget):
    """悬浮窗本体。主窗口持有唯一实例（win._float），不要重复 new。"""

    # 单项（组）→ ((参数 key, 参数名, tooltip), ...)
    # 每个单项在悬浮窗上占一行，行内显示该组勾选的参数（如 CPU：42% 62° 4.10GHz 1.10V）
    _GROUPS = (
        ("cpu", "CPU", (
            ("cpu", "占用", "CPU 占用率"),
            ("cpu_kernel", "内核", "CPU 内核态占用 %（PDH % Privileged Time，含中断/DPC）"),
            ("cpu_user", "用户", "CPU 用户态占用 %（PDH % User Time）"),
            ("cpu_temp", "温度", "CPU 温度"),
            ("mhz", "频率", "当前主频（标称频率 × 性能百分比）"),
            ("volt", "电压", "CPU 电压（WMI CurrentVoltage；不支持显示 —）"),
            ("cpu_cores", "每核", "各逻辑核占用 %（按核心顺序，斜杠分隔）"),
            ("cpu_cores_util", "每核占用", "各逻辑核占用 %（仅占用，斜杠分隔）"),
            ("cpu_cores_mhz", "每核频率", "各逻辑核实时频率 GHz（仅频率，斜杠分隔）"),
        ) + _CORE_PARAMS),
        ("gpu", "显卡", (
            ("gpu", "占用", "GPU 占用率"),
            ("gpu_temp", "温度", "GPU 温度（NVIDIA；Intel 核显看驱动是否上报 IGCL 温度；AMD 经 ADL，不支持显示 —）"),
            ("gpu_mhz", "频率", "显卡核心频率（NVIDIA clocks.current.graphics / Intel 核显 IGCL / AMD ADL）"),
            ("gpu_mem_mhz", "显存频率", "显存时钟频率（NVIDIA clocks.current.memory）"),
            ("vram", "显存", "显存已用 / 总量（NVIDIA；Intel 核显为共享内存占用 / 上限≈系统内存一半；AMD 为专用显存 / qwMemorySize）"),
            ("gpu_vram_free", "显存空闲", "显存空闲容量（NVIDIA memory.free；核显为共享内存剩余）"),
            ("gpu_vram_pct", "显存占比", "显存已用占比 %（NVIDIA used÷total；核显=共享内存÷上限）"),
            ("power", "功率", "显卡功耗（NVIDIA power.draw；Intel 核显=IGCL 能耗计数器差值）"),
            ("gpu_limit", "功率上限", "显卡功耗上限（NVIDIA power.limit，读不到用 power.default_limit；核显暂无）"),
            ("gpu_power_max", "最大功率", "显卡最大功耗上限（NVIDIA power.max_limit；核显暂无）"),
            ("gpu_volt", "电压", "显卡电压（Intel 核显 IGCL gpuVoltage；NVIDIA 驱动不报显示 —）"),
            ("gpu_energy", "能耗", "累计能耗计数（Intel 核显 IGCL gpuEnergyCounter；NVIDIA 不提供）"),
            ("fan", "风扇", "显卡风扇转速 %（NVIDIA fan.speed / Intel IGCL / AMD ADL；不支持显示 —）"),
            ("gpu_enc", "编码", "GPU 编码器占用 %（NVIDIA utilization.encoder；AMD/Intel 经 PDH 视频引擎）"),
            ("gpu_dec", "解码", "GPU 解码器占用 %（NVIDIA utilization.decoder；AMD/Intel 经 PDH 视频引擎）"),
            ("gpu_mem_util", "显存带宽", "显存控制器占用 %（NVIDIA utilization.memory；核显无独立显存控制器）"),
            ("gpu_pstate", "状态", "显卡性能状态（P0 满载性能 ~ P8 省电）"),
            ("gpu_max_mhz", "最大频率", "显卡最高核心频率（NVIDIA clocks.max.graphics；核显暂不支持）"),
            ("gpu_pcie", "PCIe", "PCIe 链路代数 × 通道数（NVIDIA pcie.link.*；核显不适用）"),
        )),
        ("mem", "内存", (
            ("mem", "占用", "内存占用 / 已用·总量"),
            ("mem_total", "总量", "物理内存总容量（mem_status ullTotalPhys）"),
            ("mem_mhz", "频率", "内存配置频率（WMI ConfiguredClockSpeed）"),
            ("mem_avail", "可用", "可用物理内存（GetPerformanceInfo）"),
            ("commit", "提交", "已提交 / 提交上限（含页面文件）"),
            ("cache", "缓存", "系统文件缓存（SystemCache）"),
            ("pool_paged", "分页池", "内核分页池大小（PSAPI KernelPaged）"),
            ("pool_nonpaged", "非分页池", "内核非分页池大小（PSAPI KernelNonpaged）"),
        )),
        ("disk", "磁盘", (
            ("disk", "读写", "全盘读 / 写 MB/s（或 GB/s）"),
            ("disk_util", "活动", "磁盘忙碌率 %（PDH % Disk Time）"),
            ("disk_temp", "温度", "磁盘温度（SMART，需管理员；多盘取最高，读不到显示 —）"),
            ("disk_wear", "寿命", "磁盘剩余寿命 %（SMART，需管理员；最差一块盘）"),
            ("disk_health", "健康", "磁盘健康状态（物理磁盘可靠性，多盘取最差）"),
            ("disk_hours", "通电", "通电时长（SMART，多盘取最长；需管理员）"),
        )),
    ) + _DISK_GROUPS + (
        ("net", "网络", (
            ("net", "上下行", "下行 / 上行 Mbps"),
            ("net_link", "链路", "当前主网卡协商链路速率 Mbps（net_info speed/link）"),
            ("wifi_signal", "WiFi信号", "当前 Wi-Fi 信号强度 %（WLAN API；未连接显示 —）"),
            ("wifi_rate", "WiFi速率", "当前 Wi-Fi 协商速率 Mbps（WLAN API ulRxRate）"),
            ("latency", "延迟", "最近一次网络质量采样的平均延迟 ms"),
            ("loss", "丢包", "最近一次网络质量采样的丢包 %"),
            ("jitter", "抖动", "最近一次网络质量采样的抖动 ms"),
        )),
        ("sys", "系统", (
            ("uptime", "运行时长", "系统已运行时间"),
            ("diskfree", "系统盘", "系统盘可用 / 总量"),
            ("battery", "电池", "电池电量 / 接电状态（GetSystemPowerStatus；台式机显示 —）"),
            ("procs", "进程", "进程数 / 线程数（GetPerformanceInfo）"),
            ("threads", "线程", "系统线程总数（GetPerformanceInfo）"),
            ("handles", "句柄", "内核对象句柄数（GetPerformanceInfo）"),
            ("cpu_queue", "队列", "处理器队列长度（等待调度的线程数，PDH）"),
        )),
    )
    _PARAMS = tuple((pk, pn, tp, gk) for gk, _gl, _ps in _GROUPS
                    for pk, pn, tp in _ps)
    _ALL_KEYS = tuple(pk for pk, _pn, _tp, _gk in _PARAMS)
    _GROUP_LABEL = {gk: gl for gk, gl, _ps in _GROUPS}
    # 参数 key → 需要的数据键（都没收到 = 这拍未取到 → 保持上次值/「…」）
    _PARAM_DATA = {
        "cpu": ("cpu",), "cpu_kernel": ("cpu_kernel",), "cpu_user": ("cpu_user",),
        "cpu_temp": ("cpu_temp",), "mhz": ("mhz",),
        "volt": ("cpu_volt",), "cpu_cores": ("cpu_cores",),
        "cpu_cores_util": ("cpu_core_util",), "cpu_cores_mhz": ("cpu_core_mhz",),
        "gpu_volt": ("gpu_volt",), "gpu_power_max": ("power_max_w",),
        "gpu_energy": ("gpu_energy_j",), "mem_total": ("mem_total_gb",),
        "disk_health": ("disk_health",), "disk_hours": ("disk_hours",),
        "net_link": ("net_link",), "wifi_signal": ("wifi_signal",),
        "wifi_rate": ("wifi_rate",), "threads": ("perf",),
        "gpu": ("gpu",), "gpu_temp": ("gpu_temp",), "gpu_mhz": ("gpu_mhz",),
        "gpu_mem_mhz": ("gpu_mem_mhz",), "vram": ("vram_used_mb", "vram_total_mb"),
        "gpu_vram_free": ("mem_free_mb",),
        "gpu_vram_pct": ("vram_used_mb", "vram_total_mb"),
        "power": ("power_w",), "gpu_limit": ("power_limit_w", "power_default_w"),
        "fan": ("fan_pct",), "gpu_enc": ("enc_pct",), "gpu_dec": ("dec_pct",),
        "gpu_mem_util": ("mem_util_pct",), "gpu_pstate": ("pstate",),
        "gpu_max_mhz": ("max_mhz",), "gpu_pcie": ("pcie_gen", "pcie_width"),
        "mem": ("mem",), "mem_mhz": ("mem_freq",),
        "mem_avail": ("perf",), "commit": ("perf",), "cache": ("perf",),
        "pool_paged": ("perf",), "pool_nonpaged": ("perf",),
        "disk": ("disk_r", "disk_w"), "disk_util": ("disk_util",),
        "disk_temp": ("disk_temp",), "disk_wear": ("disk_wear",),
        "net": ("net",), "latency": ("latency",), "loss": ("loss",),
        "jitter": ("jitter",),
        "uptime": ("uptime",), "diskfree": ("disk_free", "disk_total"),
        "battery": ("batt",), "procs": ("perf",), "handles": ("perf",),
        "cpu_queue": ("cpu_queue",),
    }
    # v8：每核各自的参数（核心 1…N）→ 数据来自 cpu_core_util / cpu_core_mhz 列表
    _PARAM_DATA.update({_k: ("cpu_core_util", "cpu_core_mhz") for _k in _CORE_KEYS})
    # v9：每块物理磁盘（磁盘 1/2…）的 温度/寿命/通电/健康 → disk_rows
    _PARAM_DATA.update({_k: ("disk_rows",) for _k in _DISK_SMART_KEYS})
    # v10：每盘读写/活动（disk{N}_rw / disk{N}_util）→ disk_act（perf_stats.disks）
    _PARAM_DATA.update({_k: ("disk_act",) for _k in _DISK_ACT_KEYS})
    # v3 新增的参数：老设置（float_rows 已保存过）迁移时自动补勾，让用户看得到新指标
    _NEW_V3 = ("gpu_mem_mhz", "gpu_limit", "gpu_enc", "gpu_dec",
               "mem_avail", "commit", "cache", "disk_util", "disk_temp",
               "latency", "battery", "procs")
    # float_rows 的「迁移版本」。⚠️ 所有写 float_rows 的地方都必须写这个当前值：
    # 曾经页面/右键写成 2 → 下次 normalize 又按 ver<3 把 12 个新参数全加回来，
    # 表现为「编码/解码勾不掉也点不上」（新参数被弹回全选）。
    _NEW_V4 = ("cpu_cores", "gpu_mem_util", "gpu_pstate", "gpu_max_mhz",
               "gpu_pcie", "pool_paged", "pool_nonpaged", "disk_wear",
               "loss", "jitter", "handles", "cpu_queue")
    # v5：CPU 内核态 / 用户态占用拆分（老设置迁移自动补勾）
    _NEW_V5 = ("cpu_kernel", "cpu_user")
    # v6：显存空闲（NVIDIA memory.free）
    _NEW_V6 = ("gpu_vram_free",)
    # v7：显存已用占比 %（used/total）
    _NEW_V7 = ("gpu_vram_pct",)
    # v8：把「能读到的全部」加进选项：CPU 每核、显卡电压/最大功率/能耗、内存总量、
    # 磁盘健康/通电、网络链路、系统线程。⚠️ 这些**不自动**帮老设置勾上（一次冒出
    # 十几行会把人吓到），只把版本号升到 8；需要时在设置页勾选或点「全部」。
    _ADDED_V8 = ("gpu_volt", "gpu_power_max", "gpu_energy", "mem_total",
                 "disk_health", "disk_hours", "net_link", "threads") + _CORE_KEYS
    # v9：每块物理磁盘单独一组（磁盘 1 / 磁盘 2 …：温度/寿命/通电/健康）。
    # ⚠️ 同样不自动补勾老设置（只把 float_rows_v 升到 9），需要时在设置页勾选。
    _ADDED_V9 = _DISK_SMART_KEYS
    # v10：每盘读写/活动拆分（disk{N}_rw / disk{N}_util）+ CPU 每核「仅占用 / 仅频率」
    # 拆分（cpu_cores_util / cpu_cores_mhz）。同样只入选项、不自动补勾老设置。
    _ADDED_V10 = _DISK_ACT_KEYS + ("cpu_cores_util", "cpu_cores_mhz")
    # v11：网络「无线」子类（WiFi 信号强度 / 协商速率，WLAN API）；同样只入选项、不自动勾
    _ADDED_V11 = ("wifi_signal", "wifi_rate")
    _ROWS_V = 11
    _N_CORES = _N_CORES
    _CORE_KEYS = _CORE_KEYS
    _DISK_GROUPS = _DISK_GROUPS
    _DISK_KEYS = _DISK_KEYS
    _DISK_SMART_KEYS = _DISK_SMART_KEYS
    _DISK_ACT_KEYS = _DISK_ACT_KEYS

    # ---- 布局框架（AIDA64 OSD 式：组标题 + 每参数一行「标签 | 右对齐数值」）----
    # v = 逐项明细·单列（默认；勾选 > _DETAIL_1COL_MAX 时自动转双列防超高）
    # h = 逐项明细·双列    c = 紧凑（旧版：每组一行拼接，省高度）
    _MODES = (("v", "逐项明细（单列）"), ("h", "逐项明细（双列）"),
              ("c", "紧凑（每组一行）"))
    _DETAIL_1COL_MAX = 26
    # 快速选择预设（防 44 项全堆上去又长又乱）
    _PRESET_BASIC = ("cpu", "cpu_temp", "mhz", "gpu", "gpu_temp", "vram",
                     "mem", "disk", "net")
    _PRESET_COMMON = _PRESET_BASIC + ("cpu_kernel", "cpu_user", "volt",
                                      "gpu_mhz", "gpu_vram_pct", "power",
                                      "mem_avail", "disk_util", "uptime",
                                      "diskfree")
    _PRESETS = (("basic", "精简"), ("common", "常用"), ("all", "全部"))
    # 文字大小（px）：设置页下拉 / 右键「文字大小」/ 直接写 float_fs（10~24 夹紧）
    _FONT_SIZES = ((11, "小 11px"), (13, "标准 13px"), (15, "中 15px"),
                   (17, "大 17px"), (20, "特大 20px"))
    _FONT_DEFAULT = 13
    # 组标题色（主题调色板 token；透明背景下自动改用深色盘亮色，读得清）
    _GROUP_COLOR = {"cpu": "ACCENT_CPU", "gpu": "ACCENT_GPU",
                    "mem": "ACCENT_MEM", "disk": "ACCENT_DISK",
                    "net": "ACCENT_NET", "sys": "BLUE"}
    _GROUP_COLOR.update({g[0]: "ACCENT_DISK" for g in _DISK_GROUPS})
    # 设置页「显示的信息参数」的子分类（组 key → ((子类名, 参数 key 元组), ...)）
    # 把一窝蜂的复选框按含义分行，看的时候能按需勾
    _SUBGROUPS = {
        # 每核相关参数统一归在「核心」子类：每核(汇总) / 每核占用 / 每核频率 / 核心 1…N
        "cpu": (("负载", ("cpu", "cpu_kernel", "cpu_user")),
                ("核心", ("cpu_cores", "cpu_cores_util", "cpu_cores_mhz")
                 + _CORE_KEYS),
                ("温度", ("cpu_temp",)),
                ("频率", ("mhz",)),
                ("电压", ("volt",))),
        "gpu": (("负载", ("gpu", "gpu_enc", "gpu_dec", "gpu_mem_util",
                         "gpu_pstate", "gpu_pcie")),
                ("温度", ("gpu_temp",)),
                ("频率", ("gpu_mhz", "gpu_mem_mhz", "gpu_max_mhz")),
                ("显存", ("vram", "gpu_vram_free", "gpu_vram_pct")),
                ("功耗", ("power", "gpu_limit", "gpu_power_max", "gpu_volt",
                         "gpu_energy", "fan"))),
        "mem": (("占用", ("mem", "mem_total", "mem_mhz")),
                ("可用", ("mem_avail", "commit", "cache")),
                ("系统池", ("pool_paged", "pool_nonpaged"))),
        "disk": (("读写", ("disk", "disk_util")),
                 ("健康", ("disk_temp", "disk_wear", "disk_health",
                           "disk_hours"))),
        "net": (("速率", ("net", "net_link")),
                ("无线", ("wifi_signal", "wifi_rate")),
                ("质量", ("latency", "loss", "jitter"))),
        "sys": (("系统", ("uptime", "diskfree", "battery")),
                ("进程", ("procs", "threads", "handles", "cpu_queue"))),
    }
    _SUBGROUPS.update({g[0]: (("健康", tuple(p[0] for p in g[2]
                                             if not p[0].endswith(("_rw", "_util")))),
                              ("读写", tuple(p[0] for p in g[2]
                                             if p[0].endswith(("_rw", "_util")))))
                       for g in _DISK_GROUPS})

    @classmethod
    def preset_keys(cls, name):
        """预设名 → 参数 key 元组（未知/全部 → 全部参数）。"""
        if name == "basic":
            return cls._PRESET_BASIC
        if name == "common":
            return cls._PRESET_COMMON
        return cls._ALL_KEYS

    @classmethod
    def normalize_rows(cls, st):
        """把 settings 的 float_rows 规范成参数 key 集合（兼版本迁移）。

        v1：cpu / gpu 是「占用+温度」合并行 → 补 cpu_temp / gpu_temp；
        v3：新增 12 个参数（显存频率·编码·解码·功率上限 / 内存可用·提交·缓存 /
        磁盘活动·温度 / 网络延迟 / 电池 / 进程）→ 老设置自动补勾并写回 v=3。
        v4：每核 / 显存带宽 / P 状态 / 最大频率 / PCIe / 分页池 / 寿命 / 丢包·抖动 / 句柄·队列。
        v5：CPU 内核态 / 用户态占用（cpu_kernel / cpu_user）。
        v6：显存空闲（gpu_vram_free，NVIDIA memory.free）。
        v7：显存已用占比（gpu_vram_pct，used/total）。
        v8：新增参数只入选项、不自动补勾（只把版本号升到 8）。
        v9：每块物理磁盘一组（温度/寿命/通电/健康），同样只入选项不自动勾。
        v10：每盘读写/活动 + CPU 每核占用/频率拆分，同样只入选项不自动勾。
        v11：Wi-Fi 信号 / 速率（WLAN API），同样只入选项不自动勾。
        """
        st = st if isinstance(st, dict) else {}
        rows = st.get("float_rows")
        keys = cls._ALL_KEYS
        try:
            ver = int(st.get("float_rows_v") or 0)
        except Exception:
            ver = 0
        if not rows:
            # 新装 / 没保存过：默认「常用」预设（逐项明细下不至于一上来就 44 行）
            return set(cls._PRESET_COMMON)
        on = set(rows) & set(keys)
        if ver < cls._ROWS_V:
            if ver < 2:
                if "cpu" in on:
                    on.add("cpu_temp")
                if "gpu" in on:
                    on.add("gpu_temp")
            if ver < 3:
                on |= set(cls._NEW_V3)
            if ver < 4:
                on |= set(cls._NEW_V4)
            if ver < 5:
                on |= set(cls._NEW_V5)
            if ver < 6:
                on |= set(cls._NEW_V6)
            if ver < 7:
                on |= set(cls._NEW_V7)
            st["float_rows_v"] = cls._ROWS_V
            st["float_rows"] = [k for k in keys if k in on]
        return on or {"cpu"}

    def __init__(self, win):
        st = win.settings or {}
        self._top = bool(st.get("float_top", True))     # 是否置顶（默认置顶）
        _c = st.get("float_corner") or ""
        self._corner = _c if _c in ("tl", "tr", "bl", "br") else ""
        _flags = Qt.FramelessWindowHint | Qt.Tool
        if self._top:
            _flags |= Qt.WindowStaysOnTopHint
        super().__init__(None, _flags)
        self.win = win
        self._drag = None
        self._busy = False
        self._tick_i = 0
        self._mode = st.get("float_mode") or "v"        # v=纵向 h=横向
        self._on = self.normalize_rows(st)              # 参数 key 集合（至少留一项）
        self._shown = {}
        self._last = {}

        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("悬浮监控")
        self.setToolTip("双击打开主界面 · Ctrl+滚轮调透明度 · 右键更多")

        self._body = QFrame(self)
        self._body.setObjectName("FloatBody")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._body)
        self._body_lay = QVBoxLayout(self._body)
        self._body_lay.setContentsMargins(12, 8, 12, 8)
        self._body_lay.setSpacing(3)

        self.vals = {}
        self.subs = {}
        self._panels = []
        self._row_meta = {}
        self._head_kind = {}
        self._panel_by_ik = {}
        self._rebuild()

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)

        self.apply_theme()
        try:
            op = float((win.settings or {}).get("float_opacity") or 0.96)
        except Exception:
            op = 0.96
        self.setWindowOpacity(max(0.4, min(1.0, op)))
        self._restore_pos()

    # ---------------------------------------------------------------- 布局
    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
                continue
            sub = it.layout()
            if sub is not None:
                self._clear_layout(sub)

    def _eff_cols(self):
        """明细模式实际列数：h 恒 2 列；v 在可见参数行数超过 _DETAIL_1COL_MAX 时自动双列。"""
        if self._mode == "h":
            return 2
        if self._mode == "v":
            panels = getattr(self, "_panels", None)
            n = (sum(len(p[4]) for p in panels) if panels is not None
                 else len(self._on))
            if n > self._DETAIL_1COL_MAX:
                return 2
        return 1

    @staticmethod
    def _int_list(v):
        if not isinstance(v, (list, tuple)):
            return []
        out = []
        for x in v:
            try:
                i = int(x)
            except (TypeError, ValueError):
                continue
            if i >= 0 and i not in out:
                out.append(i)
        return out

    def _selected(self, kind):
        """当前选中的设备实例序号列表（GPU: 统一设备序号 sidx（NVIDIA 先、核显后）；
        CPU: 插槽序号）。

        新装/未设置默认全选（多卡 + 核显 / 双路都自动显示，各占一组）；
        float_gpus / float_cpus 可多选或只留一张。
        """
        st = self.win.settings or {}
        raw = self._int_list(st.get("float_gpus" if kind == "gpu" else "float_cpus"))
        try:
            if kind == "gpu":
                devs = (S.gpu_devices() or {}).get("devices") or []
                avail = [int(g.get("sidx", i)) for i, g in enumerate(devs)]
            else:
                socks = S.cpu_sockets() or []
                avail = [int(x.get("index", i)) for i, x in enumerate(socks)]
        except Exception:
            avail = []
        if not avail:
            avail = [0]
        sel = [i for i in raw if i in avail]
        if not sel:
            sel = list(avail)
        return sel or [avail[0]]

    def _panel_specs(self):
        """按勾选参数 + 选中的硬件实例，展开成面板：
        (实例 key, 标题, 类别, 实例序号, [(参数key, 名, tip), ...])

        单实例（单卡/单路）实例 key 就是原组 key（cpu / gpu / ...）；
        多实例为 gpu#0 / gpu#1 / cpu#0 ...，标题「显卡 1」「CPU 2」。
        """
        gpus = self._selected("gpu")
        cpus = self._selected("cpu")
        devs = {}
        try:
            for i, d in enumerate((S.gpu_devices() or {}).get("devices") or []):
                devs[int(d.get("sidx", i))] = d
        except Exception:
            devs = {}
        # 显卡面板标题：同类只有一张叫「显卡 / 核显」，同类多张才编号（显卡 1 / 显卡 2）
        gpu_titles = {}
        totals = {}
        for i in gpus:
            sh = (devs.get(i) or {}).get("short") or "显卡"
            totals[sh] = totals.get(sh, 0) + 1
        counters = {}
        for i in gpus:
            sh = (devs.get(i) or {}).get("short") or "显卡"
            counters[sh] = counters.get(sh, 0) + 1
            gpu_titles[i] = sh if totals.get(sh, 1) <= 1 else "%s %d" % (sh, counters[sh])
        out = []
        for gk, gl, ps in self._GROUPS:
            on_ps = [p for p in ps if p[0] in self._on]
            if not on_ps:
                continue
            if gk == "gpu":
                if len(gpus) > 1:
                    for idx in gpus:
                        out.append(("gpu#%d" % idx, gpu_titles.get(idx, "显卡"), gk, idx, on_ps))
                else:
                    idx = gpus[0]
                    out.append((gk, gpu_titles.get(idx, gl), gk, idx, on_ps))
            elif gk == "cpu":
                if len(cpus) > 1:
                    for idx in cpus:
                        out.append(("cpu#%d" % idx, "CPU %d" % (idx + 1), gk, idx, on_ps))
                else:
                    idx = cpus[0]
                    out.append((gk, gl if idx == 0 else "CPU %d" % (idx + 1), gk, idx, on_ps))
            else:
                out.append((gk, gl, gk, 0, on_ps))
        return out

    def set_gpus(self, sel):
        """选择显示哪些显卡（NVIDIA 卡序号列表；至少留一张）。"""
        cur = self._int_list(sel)
        if not cur:
            return
        self.win.settings["float_gpus"] = sorted(set(cur))
        self._save_settings()
        self._rebuild()
        self.apply_theme()

    def set_cpus(self, sel):
        """选择显示哪些 CPU 插槽（序号列表；至少留一颗）。"""
        cur = self._int_list(sel)
        if not cur:
            return
        self.win.settings["float_cpus"] = sorted(set(cur))
        self._save_settings()
        self._rebuild()
        self.apply_theme()
    def _rebuild(self):
        """按当前布局模式重建内容区。

        v / h（逐项明细，AIDA64 式框架）：每个面板（单项；多卡/双路时每实例一个）一个
            着色标题，组内每个勾选参数独占一行「标签 …… 右对齐数值」；
            v 单列（>26 项自动双列）、h 恒双列。
        c（紧凑）：每单项一行，组名 + 整组拼接文字。
        """
        self._clear_layout(self._body_lay)
        self.vals, self.subs = {}, {}
        self._pvals, self._pkeys, self._heads = {}, {}, {}
        self._row_meta, self._head_kind, self._panel_by_ik = {}, {}, {}
        self._shown = {}
        self._color_cache = {}
        self._panels = self._panel_specs()
        for ik, _title, kind, idx, ps in self._panels:
            self._head_kind[ik] = kind
            self._panel_by_ik[ik] = (kind, idx, ps)
        if self._mode == "c":
            self._rebuild_compact(self._panels)
        else:
            self._rebuild_detail(self._panels, self._eff_cols())
        if self._last:
            self._render(self._last)
        self._fit_width()
        if getattr(self, "_corner", ""):
            self._snap_to_corner(self._corner)

    def _mk_sep(self):
        sep = QFrame()
        sep.setObjectName("FloatSep")
        sep.setFixedHeight(1)
        sep.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        return sep

    @staticmethod
    def _row_key(ik, kind, pk):
        return pk if ik == kind else "%s:%s" % (ik, pk)
    def _mk_head(self, gl, ps):
        lb = QLabel(gl)
        lb.setObjectName("FloatHead")
        lb.setToolTip(" · ".join("%s（%s）" % (pn, tp) for _pk, pn, tp in ps))
        return lb

    def _mk_prow(self, pk, pn, tp):
        rw = QWidget()
        h = QHBoxLayout(rw)
        h.setContentsMargins(0, 1, 0, 1)
        h.setSpacing(8)
        lb_k = QLabel(pn)
        lb_k.setObjectName("FloatKey")
        lb_k.setIndent(4)                 # 相对组标题缩进一档，有层次
        lb_k.setToolTip(tp)
        lb_v = QLabel("…")
        lb_v.setObjectName("FloatVal")
        lb_v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lb_v.setToolTip(tp)
        h.addWidget(lb_k)
        h.addStretch(1)
        h.addWidget(lb_v)
        self._pvals[pk] = lb_v
        self._pkeys[pk] = lb_k
        return rw
    def _rebuild_detail(self, panels, cols):
        """逐项明细布局：组标题（彩色）+ 每个参数一行（左标签 / 右对齐数值）。

        panels：(ik, 标题, 类别, 实例序号, 参数列表)；多卡/双路时每组一个面板。
        """
        if cols == 1:
            self._body_lay.setContentsMargins(14, 10, 14, 11)
            self._body_lay.setSpacing(7)
            for gi, (ik, gl, kind, idx, ps) in enumerate(panels):
                if gi:
                    self._body_lay.addWidget(self._mk_sep())
                box = QWidget()
                lv = QVBoxLayout(box)
                lv.setContentsMargins(0, 0, 0, 0)
                lv.setSpacing(2)
                lb_h = self._mk_head(gl, ps)
                lv.addWidget(lb_h)
                self._heads[ik] = lb_h
                for pk, pn, tp in ps:
                    rk = self._row_key(ik, kind, pk)
                    self._row_meta[rk] = (ik, kind, idx, pk)
                    lv.addWidget(self._mk_prow(rk, pn, tp))
                self._body_lay.addWidget(box)
            return
        self._body_lay.setContentsMargins(14, 10, 14, 11)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(2)
        r = 0
        for gi, (ik, gl, kind, idx, ps) in enumerate(panels):
            if gi:
                grid.setRowMinimumHeight(r, 8)        # 组间留空
                r += 1
            lb_h = self._mk_head(gl, ps)
            grid.addWidget(lb_h, r, 0, 1, 2)
            self._heads[ik] = lb_h
            r += 1
            for i, (pk, pn, tp) in enumerate(ps):
                rk = self._row_key(ik, kind, pk)
                self._row_meta[rk] = (ik, kind, idx, pk)
                grid.addWidget(self._mk_prow(rk, pn, tp), r + i // 2, i % 2)
            r += (len(ps) + 1) // 2
        self._body_lay.setSpacing(0)
        self._body_lay.addLayout(grid)
    def _rebuild_compact(self, panels):
        """紧凑布局（旧版）：每单项一行，组名 + 整组参数拼接。"""
        self._body_lay.setSpacing(4)
        self._body_lay.setContentsMargins(14, 9, 14, 9)
        for ik, gl, _kind, _idx, ps in panels:
            tip = " · ".join("%s（%s）" % (pn, tp) for pk, pn, tp in ps)
            row_w = QWidget()
            row = QHBoxLayout(row_w)
            row.setContentsMargins(0, 1, 0, 1)
            row.setSpacing(6)
            lb_k = QLabel(gl)
            lb_k.setObjectName("FloatKey")
            lb_k.setToolTip(tip)
            lb_v = QLabel("…")
            lb_v.setObjectName("FloatVal")
            lb_v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lb_v.setMinimumWidth(84)
            lb_v.setToolTip(tip)
            row.addWidget(lb_k)
            row.addStretch(1)
            row.addWidget(lb_v)
            self._body_lay.addWidget(row_w)
            self.vals[ik] = lb_v
            self.subs[ik] = lb_k
    def set_mode(self, mode):
        if mode not in ("v", "h", "c") or mode == self._mode:
            return
        self._mode = mode
        self.win.settings["float_mode"] = mode
        self._save_settings()
        self._rebuild()
        self.apply_theme()

    def _font_size(self):
        """当前字号 px（float_fs，10~24 夹紧；默认 13）。"""
        try:
            px = int((self.win.settings or {}).get("float_fs") or self._FONT_DEFAULT)
        except Exception:
            px = self._FONT_DEFAULT
        return max(10, min(24, px))

    def set_font_size(self, px):
        """文字大小（px，10~24 夹紧）；立即重排并保存（float_fs）。"""
        try:
            px = max(10, min(24, int(round(float(px)))))
        except Exception:
            px = self._FONT_DEFAULT
        self.win.settings["float_fs"] = px
        self._save_settings()
        self.apply_theme()

    def set_preset(self, name):
        """应用显示项预设（basic 精简 / common 常用 / all 全部）；写 float_rows 并重建。"""
        keys = self.preset_keys(name)
        on = set(k for k in self._ALL_KEYS if k in set(keys)) or {"cpu"}
        self._on = on
        self.win.settings["float_rows"] = [k for k in self._ALL_KEYS if k in on]
        self.win.settings["float_rows_v"] = self._ROWS_V
        self._save_settings()
        self._rebuild()
        self.apply_theme()

    def set_row_on(self, key, on):
        """开关某个参数（key 是参数 key，如 "mhz" / "power" / "fan"）。"""
        if key not in self._ALL_KEYS:
            return
        if on:
            self._on.add(key)
        else:
            if len(self._on) <= 1:
                return                                    # 至少留一项
            self._on.discard(key)
        self.win.settings["float_rows"] = [k for k in self._ALL_KEYS if k in self._on]
        self.win.settings["float_rows_v"] = self._ROWS_V
        self._save_settings()
        self._rebuild()
        self.apply_theme()

    def set_cores_on(self, on):
        """CPU「核心」组一键全选 / 清空（清空后一项不剩 → 回落到「CPU 占用」）。"""
        cores = set(self._CORE_KEYS)
        if on:
            self._on |= cores
        else:
            self._on -= cores
            if not self._on:
                self._on = {"cpu"}
        self._on = set(self._on) & set(self._ALL_KEYS)
        self.win.settings["float_rows"] = [k for k in self._ALL_KEYS if k in self._on]
        self.win.settings["float_rows_v"] = self._ROWS_V
        self._save_settings()
        self._rebuild()
        self.apply_theme()

    @classmethod
    def physical_core_indices(cls):
        """物理核心对应的逻辑核序号（0-based，即 cpu_core_N 的 N-1）。

        优先用 cpu_topology()（GetLogicalProcessorInformationEx：每个物理核的
        逻辑核掩码取第一个）；读不到回退「每对超线程取第一个」（偶数序号）。
        结果夹在 [0, _N_CORES) 内并去重排序。
        """
        n = cls._N_CORES
        idxs = []
        try:
            topo = S.cpu_topology() or {}
            for c in (topo.get("cores") or []):
                ls = c.get("logicals") or []
                if ls:
                    try:
                        idxs.append(int(ls[0]))
                    except (TypeError, ValueError):
                        pass
            if idxs:
                return sorted(i for i in set(idxs) if 0 <= i < n)
        except Exception:
            pass
        return list(range(0, n, 2))

    def set_cores_physical(self):
        """CPU「核心」组只勾物理核心（超线程机器每对逻辑核取第一个）。"""
        sel = set("cpu_core_%d" % (i + 1) for i in self.physical_core_indices())
        self._on = (set(self._on) - set(self._CORE_KEYS)) | sel
        if not self._on:
            self._on = {"cpu"}
        self._on = set(self._on) & set(self._ALL_KEYS)
        self.win.settings["float_rows"] = [k for k in self._ALL_KEYS if k in self._on]
        self.win.settings["float_rows_v"] = self._ROWS_V
        self._save_settings()
        self._rebuild()
        self.apply_theme()

    def set_opacity(self, v):
        v = max(0.4, min(1.0, float(v)))
        self.setWindowOpacity(v)
        self.win.settings["float_opacity"] = round(v, 2)
        self._save_settings()

    # ---------------------------------------------------------------- 外观
    def _bg_alpha(self):
        """背景不透明度（0~1）。0 = 纯透明（只剩描边白字，像桌面透明挂件）。"""
        try:
            pct = float((self.win.settings or {}).get("float_bg", 100))
        except Exception:
            pct = 100.0
        return max(0.0, min(100.0, pct)) / 100.0

    def set_bg(self, pct):
        """背景不透明度（0~100）。0 = 完全透明（只留文字：白字 + 黑投影）。"""
        try:
            pct = max(0.0, min(100.0, float(pct)))
        except Exception:
            pct = 100.0
        self.win.settings["float_bg"] = int(round(pct))
        self._save_settings()
        self.apply_theme()

    def set_text_color(self, color):
        """文字颜色（"#RRGGBB"）；空串 = 恢复默认（透明背景自动白字，实底跟随主题）。"""
        color = str(color or "").strip()
        if color and not (len(color) == 7 and color.startswith("#")):
            color = ""
        self.win.settings["float_text_color"] = color
        self._save_settings()
        self.apply_theme()

    @staticmethod
    def _color_icon(hexv):
        """菜单色块图标（小圆角方块，深浅主题下菜单都看得见）。"""
        try:
            from PySide6.QtGui import QColor, QIcon, QPixmap
            pm = QPixmap(12, 12)
            pm.fill(QColor(hexv))
            return QIcon(pm)
        except Exception:
            return None

    def _pick_text_color(self):
        """右键「自定义…」：系统调色板选文字颜色。"""
        try:
            from PySide6.QtGui import QColor
            from PySide6.QtWidgets import QColorDialog
            cur = str((self.win.settings or {}).get("float_text_color") or "") or "#FFFFFF"
            c = QColorDialog.getColor(QColor(cur), self, "选择悬浮窗文字颜色")
            if c.isValid():
                self.set_text_color(c.name().upper())
        except Exception:
            pass

    @staticmethod
    def _rgba(hexv, alpha):
        h = str(hexv or "").lstrip("#")
        if len(h) == 8:
            h = h[2:]
        if len(h) != 6:
            return "rgba(0,0,0,%d)" % int(round(alpha * 255))
        try:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            r, g, b = 0, 0, 0
        return "rgba(%d,%d,%d,%d)" % (r, g, b, int(round(alpha * 255)))

    def _apply_shadow(self, on):
        """透明背景时给文字加黑投影（描边感），保证在白/花壁纸上也读得清。"""
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        for lb in self._body.findChildren(QLabel):
            if on:
                if lb.graphicsEffect() is not None:
                    continue
                eff = QGraphicsDropShadowEffect(lb)
                eff.setBlurRadius(5)
                eff.setOffset(1, 1)
                eff.setColor(QColor(0, 0, 0, 200))
                lb.setGraphicsEffect(eff)
            else:
                if lb.graphicsEffect() is not None:
                    lb.setGraphicsEffect(None)

    def apply_theme(self):
        """主题切换 / 背景透明度 / 字号变化时调用（QSS 重画 + 重算宽度，不重建控件）。"""
        dark = bool(getattr(self.win, "dark", False))
        a = self._bg_alpha()
        if a <= 0.001:
            body = "background:transparent;border:none;"
        else:
            body = ("background:%s;border:1px solid %s;border-radius:12px;"
                    % (self._rgba(T.get_color("CARD", dark), a),
                       self._rgba(T.get_color("LINE2", dark), min(1.0, a + 0.1))))
        fs = self._font_size()
        # 基础字色（QSS 默认；具体每项颜色由 _paint_colors 内联覆盖）：
        # 半透明/透明背景用亮字（配黑投影），实底走主题文字色。
        if a < 0.5:
            tx, t3 = "#FFFFFF", "rgba(255,255,255,190)"
        else:
            tx, t3 = T.get_color("TEXT", dark), T.get_color("TEXT2", dark)
        sep = ("rgba(255,255,255,68)" if a < 0.5
               else self._rgba(T.get_color("LINE", dark), max(0.55, a)))
        self.setStyleSheet(
            "QFrame#FloatBody{%s}"
            "QLabel#FloatHead{font-size:%dpx;font-weight:700;padding:1px 0 2px 0;"
            "background:transparent;border:none;}"
            "QLabel#FloatKey{color:%s;font-size:%dpx;background:transparent;border:none;}"
            "QLabel#FloatVal{color:%s;font-size:%dpx;font-weight:600;"
            "font-family:\"Cascadia Mono\",\"Consolas\",\"Microsoft YaHei UI\";"
            "background:transparent;border:none;}"
            "QLabel#FloatSub{color:%s;font-size:%dpx;background:transparent;border:none;}"
            "QFrame#FloatSep{background:%s;border:none;max-height:1px;}"
            % (body, fs + 1, t3, fs, tx, fs, t3, max(10, fs - 1), sep))
        self._paint_colors(self._last)
        self._apply_shadow(a < 0.5)
        self._fit_width()
        QTimer.singleShot(0, self._fit_width)
    @staticmethod
    def _num(d, key):
        try:
            v = d.get(key)
            if v is None or isinstance(v, bool):
                return None
            return float(v)
        except (TypeError, ValueError, AttributeError):
            return None

    @staticmethod
    def _disk_row(d, dev):
        """取某物理磁盘（dev 号）在磁盘数据里的那一行；没采到/无该盘 → None。"""
        rows = d.get("disk_rows") if isinstance(d, dict) else None
        if not isinstance(rows, (list, tuple)):
            return None
        for r in rows:
            if not isinstance(r, dict):
                continue
            try:
                if int(r.get("dev")) == int(dev):
                    return r
            except (TypeError, ValueError):
                continue
        return None

    @staticmethod
    def _disk_act_row(d, dev):
        """取某物理磁盘（dev 号）在每盘读写/活动数据里的那一行；没采到 → None。"""
        rows = d.get("disk_act") if isinstance(d, dict) else None
        if not isinstance(rows, (list, tuple)):
            return None
        for r in rows:
            if not isinstance(r, dict):
                continue
            try:
                if int(r.get("dev")) == int(dev):
                    return r
            except (TypeError, ValueError):
                continue
        return None

    def _value_token(self, pk, d):
        """数值语义色（主题调色板 token）："" = 默认正文色。

        温度：<70 绿（OK）/ ≥70 橙（WARN）/ ≥85 红（ERR）；
        电压：青（TEMP，同 AIDA64 电压色）；磁盘寿命：≤20 橙 / ≤10 红；
        电池（未接电）：≤20% 红。其余走正文色。
        """
        if pk in ("cpu_temp", "gpu_temp", "disk_temp"):
            t = self._num(d, pk)
            if t is None:
                return ""
            return "ERR" if t >= 85 else ("WARN" if t >= 70 else "OK")
        if pk == "volt":
            return "TEMP" if self._num(d, "cpu_volt") is not None else ""
        if pk == "gpu_volt":
            return "TEMP" if self._num(d, "gpu_volt") is not None else ""
        if pk == "disk_health":
            h = d.get("disk_health")
            return "ERR" if h == "不良" else ("WARN" if h == "注意" else "")
        if pk == "disk_wear":
            w = self._num(d, "disk_wear")
            if w is None:
                return ""
            return "ERR" if w <= 10 else ("WARN" if w <= 20 else "")
        if pk.startswith("disk") and pk[4:5].isdigit():
            try:
                _dn, _fl = pk[4:].split("_", 1)
            except ValueError:
                return ""
            if _fl in ("rw", "util"):
                return ""
            _row = self._disk_row(d, int(_dn) - 1)
            if not _row:
                return ""
            if _fl == "temp":
                t = _row.get("temp")
                if not isinstance(t, (int, float)):
                    return ""
                return "ERR" if t >= 85 else ("WARN" if t >= 70 else "OK")
            if _fl == "wear":
                w = _row.get("wear")
                if not isinstance(w, (int, float)):
                    return ""
                return "ERR" if w <= 10 else ("WARN" if w <= 20 else "")
            if _fl == "health":
                h = _row.get("health")
                return "ERR" if h == "不良" else ("WARN" if h == "注意" else "")
            return ""
        if pk == "battery":
            b = d.get("batt")
            if isinstance(b, dict) and b.get("has_battery") and b.get("pct") is not None:
                try:
                    pct = float(b.get("pct"))
                except (TypeError, ValueError):
                    return ""
                if not b.get("ac") and pct <= 20:
                    return "ERR"
            return ""
        if pk == "wifi_signal":
            w = d.get("wifi_signal")
            if w is None:
                return ""
            try:
                fv = float(w)
            except (TypeError, ValueError):
                return ""
            return "ERR" if fv <= 20 else ("WARN" if fv < 40 else "OK")
        return ""

    def _paint_colors(self, d=None):
        """按语义给每个面板上色（只对颜色变化的控件 setStyleSheet，避免每拍重绘）。

        - 自定义文字颜色（float_text_color）且与当前实底卡片对比够 → 统一用它；
        - 否则：组标题按硬件分色（透明背景自动换亮色）；标签次级色；数值正文色，
          温度/电压/寿命/电池按 _value_token 语义变色；多实例面板按各自数据判定。
        """
        d = d if isinstance(d, dict) else (self._last or {})
        custom = str((self.win.settings or {}).get("float_text_color") or "").strip()
        has_custom = len(custom) == 7 and custom.startswith("#")
        a = self._bg_alpha()
        dark = bool(getattr(self.win, "dark", False))
        bright = dark or (a < 0.5)
        if has_custom and a >= 0.5:
            has_custom = _custom_color_ok(custom, T.get_color("CARD", dark))

        def _put(w, css):
            k = id(w)
            if self._color_cache.get(k) == css:
                return
            self._color_cache[k] = css
            try:
                w.setStyleSheet(css)
            except RuntimeError:
                pass

        if has_custom:
            key_c = val_def = custom
        else:
            key_c = ("rgba(255,255,255,190)" if a < 0.5
                     else T.get_color("TEXT2", dark))
            val_def = "#FFFFFF" if a < 0.5 else T.get_color("TEXT", dark)
        key_css = "color:%s;" % key_c
        val_def_css = "color:%s;" % val_def
        for ik, lb in self._heads.items():
            if has_custom:
                c = custom
            else:
                kind = self._head_kind.get(ik, ik)
                c = T.get_color(self._GROUP_COLOR.get(kind, "BLUE"), bright)
            _put(lb, "color:%s;" % c)
        for _rk, lb in self._pkeys.items():
            _put(lb, key_css)
        for rk, lb in self._pvals.items():
            css = val_def_css
            if not has_custom:
                meta = self._row_meta.get(rk)
                pk = meta[3] if meta else rk
                dd = (self._data_for(d, meta[1], meta[2]) if meta else d)
                tok = self._value_token(pk, dd)
                if tok:
                    css = "color:%s;" % T.get_color(tok, bright)
            _put(lb, css)
        if self._mode == "c":
            for _ik, lb in self.subs.items():
                _put(lb, key_css)
            for _ik, lb in self.vals.items():
                _put(lb, val_def_css)
    # ---------------------------------------------------------------- 位置
    def _flags(self):
        f = Qt.FramelessWindowHint | Qt.Tool
        if getattr(self, "_top", True):
            f |= Qt.WindowStaysOnTopHint
        return f

    def _avail_geo(self):
        try:
            scr = self.screen() or QApplication.primaryScreen()
            return scr.availableGeometry()
        except Exception:
            return None

    def _snap_to_corner(self, corner=None):
        """贴到屏幕可用区四角（tl / tr / bl / br），留 24px 边距。"""
        corner = corner or self._corner
        if corner not in ("tl", "tr", "bl", "br"):
            return
        geo = self._avail_geo()
        if geo is None:
            return
        self.adjustSize()
        m = 24
        x = (geo.left() + m) if corner in ("tl", "bl") \
            else (geo.right() - self.width() - m + 1)
        y = (geo.top() + m) if corner in ("tl", "tr") \
            else (geo.bottom() - self.height() - m + 1)
        self.move(max(geo.left(), x), max(geo.top(), y))

    def set_corner(self, corner):
        """贴到四角（tl/tr/bl/br）；空串 = 自由拖动（保留当前位置）。"""
        corner = corner if corner in ("tl", "tr", "bl", "br") else ""
        self._corner = corner
        self.win.settings["float_corner"] = corner
        if corner:
            self._snap_to_corner(corner)
            self.win.settings["float_pos"] = [self.x(), self.y()]
        self._save_settings()

    def set_top(self, on):
        """置顶开关（总在最前）。"""
        on = bool(on)
        if on == self._top:
            return
        self._top = on
        self.win.settings["float_top"] = on
        self._save_settings()
        was = self.isVisible()
        self.setWindowFlags(self._flags())
        if was:
            self.show()
            self.raise_()

    def _restore_pos(self):
        if self._corner:
            self._snap_to_corner(self._corner)
            return
        pos = (self.win.settings or {}).get("float_pos")
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            try:
                self.move(int(pos[0]), int(pos[1]))
                return
            except Exception:
                pass
        geo = self._avail_geo()
        if geo is None:
            return
        self.adjustSize()
        self.move(geo.right() - self.width() - 24,
                  geo.bottom() - self.height() - 24)

    def _save_pos(self):
        try:
            # 手动拖过 → 位置模式回到「自由拖动」
            self._corner = ""
            self.win.settings["float_corner"] = ""
            self.win.settings["float_pos"] = [self.x(), self.y()]
            self._save_settings()
        except Exception:
            pass

    def _save_settings(self):
        try:
            settings_save(self.win.settings)
        except Exception:
            pass

    # ---------------------------------------------------------------- 数据
    def refresh(self):
        """分两路并行取数：快数据（CPU/主频/内存）先上屏，慢数据
        （perf_stats 首次 PDH 冷启动可达 2~3s / 网络 1.2s / 显存）后台补齐。
        旧实现串行取 6 个源，首次打开要等 4~5 秒小窗才有数字。"""
        if not self.isVisible():
            return
        self._tick_i += 1
        slow = (self._tick_i % 2 == 1)          # 网络 2 秒一次

        def work_fast():
            out = {"cpu": None, "mhz": None, "mem": None,
                   "mem_used_gb": None, "mem_total_gb": None,
                   "cpu_kernel": None, "cpu_user": None}
            try:
                out["cpu"] = S.cpu_percent()
            except Exception:
                pass
            try:
                ku = S.cpu_ku_percent() or {}
                out["cpu_kernel"] = ku.get("kernel")
                out["cpu_user"] = ku.get("user")
            except Exception:
                pass
            try:
                out["mhz"] = S.cpu_freq_mhz()
            except Exception:
                pass
            try:
                m = S.mem_status()
                out["mem"] = int(m.dwMemoryLoad)
                out["mem_used_gb"] = (m.ullTotalPhys - m.ullAvailPhys) / _GB
                out["mem_total_gb"] = m.ullTotalPhys / _GB
            except Exception:
                pass
            # 多路 CPU：每插槽各自的占用/内核/用户/频率/每核/电压（单路返回 None 不做事）
            try:
                st = S.cpu_socket_stats()
                if st:
                    out["cpu_inst"] = [
                        {"index": x.get("index", i),
                         "cpu": x.get("load"), "cpu_kernel": x.get("kernel"),
                         "cpu_user": x.get("user"), "mhz": x.get("mhz"),
                         "cpu_cores": x.get("cores"),
                         "cpu_core_util": x.get("cores"),
                         "cpu_core_mhz": x.get("cores_mhz"),
                         "cpu_volt": x.get("volt")}
                        for i, x in enumerate(st)]
            except Exception:
                pass
            return out

        def work_slow():
            out = {"cpu_temp": None, "gpu": None, "gpu_temp": None,
                   "disk_r": None, "disk_w": None,
                   "disk_util": None, "disk_act": None,
                   "vram_used_mb": None, "vram_total_mb": None,
                   "mem_free_mb": None,
                   "power_w": None, "power_limit_w": None,
                   "power_default_w": None, "power_max_w": None,
                   "gpu_volt": None, "gpu_energy_j": None, "net_link": None,
                   "fan_pct": None, "gpu_mhz": None,
                   "gpu_mem_mhz": None, "enc_pct": None, "dec_pct": None,
                   "mem_util_pct": None, "pstate": None, "max_mhz": None,
                   "pcie_gen": None, "pcie_width": None,
                   "cpu_volt": None, "mem_freq": None, "uptime": None,
                   "disk_free": None, "disk_total": None,
                   "perf": None, "latency": None, "loss": None,
                   "jitter": None, "cpu_queue": None, "batt": None}
            try:
                p = S.perf_stats() or {}
                out["cpu_temp"] = p.get("cpu_temp")
                out["gpu"] = p.get("gpu")
                out["gpu_temp"] = p.get("gpu_temp")
                out["disk_util"] = p.get("disk")
                # 磁盘读写：disks 已在 perf_stats 缓存里，取它不额外开销 → 每拍都取
                disks = p.get("disks") or []
                if disks:
                    out["disk_r"] = sum((x.get("read_mbps") or 0.0) for x in disks)
                    out["disk_w"] = sum((x.get("write_mbps") or 0.0) for x in disks)
                    # 每盘读写/活动：PhysicalDisk 实例名形如 "0 C: D:"，首段数字 =
                    # 物理磁盘号（同 physical_disks().index / disk_smart().dev），
                    # 用它对到 disk{N} 组，避免多盘串盘。
                    _act = []
                    for x in disks:
                        try:
                            _dev = int(str(x.get("name") or "").split(" ", 1)[0])
                        except (TypeError, ValueError):
                            _dev = None
                        _act.append({"dev": _dev,
                                     "read_mbps": x.get("read_mbps"),
                                     "write_mbps": x.get("write_mbps"),
                                     "util": x.get("util")})
                    out["disk_act"] = _act
            except Exception:
                pass
            try:
                nv_rows = S.gpu_nv_all()
            except Exception:
                nv_rows = []
            if not nv_rows:
                try:
                    _one = S.gpu_nv_extra()
                    nv_rows = [_one] if _one else []
                except Exception:
                    nv_rows = []
            if nv_rows:
                nv = nv_rows[0]
                out["vram_used_mb"] = nv.get("mem_used_mb")
                out["vram_total_mb"] = nv.get("mem_total_mb")
                out["mem_free_mb"] = nv.get("mem_free_mb")
                out["power_w"] = nv.get("power_w")
                out["power_limit_w"] = nv.get("power_limit_w")
                out["power_default_w"] = nv.get("power_default_w")
                out["power_max_w"] = nv.get("power_max_w")
                out["fan_pct"] = nv.get("fan_pct")
                out["gpu_mhz"] = nv.get("gpu_mhz")
                out["gpu_mem_mhz"] = nv.get("mem_mhz")
                out["enc_pct"] = nv.get("enc_pct")
                out["dec_pct"] = nv.get("dec_pct")
                out["mem_util_pct"] = nv.get("mem_util_pct")
                out["pstate"] = nv.get("pstate")
                out["max_mhz"] = nv.get("max_mhz")
                out["pcie_gen"] = nv.get("pcie_gen")
                out["pcie_width"] = nv.get("pcie_width")
                # 每张卡各自的读数（多卡各占一组面板；单卡也走这份保持口径一致）
                out["gpu_inst"] = []
                for i, r in enumerate(nv_rows):
                    out["gpu_inst"].append({
                        "index": i,
                        "gpu": (r.get("util_gpu") if r.get("util_gpu") is not None
                                else out.get("gpu")),
                        "gpu_temp": (r.get("temp_gpu") if r.get("temp_gpu") is not None
                                     else out.get("gpu_temp")),
                        "gpu_mhz": r.get("gpu_mhz"),
                        "gpu_mem_mhz": r.get("mem_mhz"),
                        "vram_used_mb": r.get("mem_used_mb"),
                        "vram_total_mb": r.get("mem_total_mb"),
                        "mem_free_mb": r.get("mem_free_mb"),
                        "power_w": r.get("power_w"),
                        "power_limit_w": r.get("power_limit_w"),
                        "power_default_w": r.get("power_default_w"),
                        "power_max_w": r.get("power_max_w"),
                        "gpu_volt": r.get("gpu_volt"),
                        "gpu_energy_j": r.get("gpu_energy_j"),
                        "fan_pct": r.get("fan_pct"),
                        "enc_pct": r.get("enc_pct"),
                        "dec_pct": r.get("dec_pct"),
                        "mem_util_pct": r.get("mem_util_pct"),
                        "pstate": r.get("pstate"),
                        "max_mhz": r.get("max_mhz"),
                        "pcie_gen": r.get("pcie_gen"),
                        "pcie_width": r.get("pcie_width"),
                    })
            # 统一 GPU 遥测（gpu_telemetry_all：NVIDIA + Intel 核显，按 sidx 对齐）
            try:
                _trows = S.gpu_telemetry_all() or []
            except Exception:
                _trows = []
            if _trows:
                _inst = []
                for r in _trows:
                    _is_nv = (r.get("kind") == "nvidia")
                    _inst.append({
                        "index": r.get("index"),
                        "gpu": (r.get("gpu") if r.get("gpu") is not None
                                else (out.get("gpu") if _is_nv else None)),
                        "gpu_temp": (r.get("gpu_temp") if r.get("gpu_temp") is not None
                                     else (out.get("gpu_temp") if _is_nv else None)),
                        "gpu_mhz": r.get("gpu_mhz"),
                        "gpu_mem_mhz": r.get("gpu_mem_mhz"),
                        "vram_used_mb": r.get("vram_used_mb"),
                        "vram_total_mb": r.get("vram_total_mb"),
                        "mem_free_mb": r.get("mem_free_mb"),
                        "power_w": r.get("power_w"),
                        "power_limit_w": r.get("power_limit_w"),
                        "power_default_w": r.get("power_default_w"),
                        "power_max_w": r.get("power_max_w"),
                        "gpu_volt": r.get("gpu_volt"),
                        "gpu_energy_j": r.get("gpu_energy_j"),
                        "fan_pct": r.get("fan_pct"),
                        "enc_pct": r.get("enc_pct"),
                        "dec_pct": r.get("dec_pct"),
                        "mem_util_pct": r.get("mem_util_pct"),
                        "pstate": r.get("pstate"),
                        "max_mhz": r.get("max_mhz"),
                        "pcie_gen": r.get("pcie_gen"),
                        "pcie_width": r.get("pcie_width"),
                    })
                if _inst:
                    out["gpu_inst"] = _inst
            try:
                out["cpu_volt"] = S.cpu_voltage()
            except Exception:
                pass
            try:
                out["mem_freq"] = S.mem_freq_mhz()
            except Exception:
                pass
            try:
                out["perf"] = S.sys_perfinfo()
            except Exception:
                pass
            try:
                out["cpu_queue"] = S.sys_queue_len()
            except Exception:
                pass
            try:
                out["batt"] = S.battery_status()
            except Exception:
                pass
            try:
                out["uptime"] = S.uptime_seconds()
            except Exception:
                pass
            try:
                sysd = (os.environ.get("SystemDrive", "C:") + "\\").upper()
                sd = next((x for x in (S.disks() or [])
                           if str(x.get("drive", "")).upper() == sysd), None)
                if sd:
                    out["disk_free"] = sd.get("free")
                    out["disk_total"] = sd.get("total")
            except Exception:
                pass
            try:
                _nq = S.net_quality_summary() or {}
                _tail = _nq.get("tail") or []
                if _tail:
                    out["latency"] = _tail[-1].get("avg")
                    out["loss"] = _tail[-1].get("loss")
                    out["jitter"] = _tail[-1].get("jitter")
                else:
                    out["latency"] = _nq.get("avg_ms")
                    out["loss"] = _nq.get("avg_loss")
                    out["jitter"] = _nq.get("avg_jitter")
            except Exception:
                pass
            if slow:
                try:
                    ni = S.net_info() or {}
                    if ni.get("rx_mbps") is not None or ni.get("tx_mbps") is not None:
                        out["net"] = {"rx_mbps": ni.get("rx_mbps"),
                                      "tx_mbps": ni.get("tx_mbps")}
                    _nl = ni.get("speed_mbps")
                    if _nl is None:
                        _nl = (ni.get("primary") or {}).get("link_mbps")
                    out["net_link"] = _nl
                except Exception:
                    pass
                try:
                    _ws = S.wifi_status()
                    if _ws is not None:
                        out["wifi_signal"] = _ws.get("signal")
                        out["wifi_rate"] = (_ws.get("rx_mbps")
                                            if _ws.get("rx_mbps") is not None
                                            else _ws.get("tx_mbps"))
                    else:
                        out["wifi_signal"] = None
                        out["wifi_rate"] = None
                except Exception:
                    pass
            return out

        if not getattr(self, "_busy_fast", False):
            self._busy_fast = True
            Tasks.run(self, work_fast, self._part_got_fast,
                      on_fail=lambda _m: setattr(self, "_busy_fast", False))
        if not getattr(self, "_busy_slow", False):
            self._busy_slow = True
            Tasks.run(self, work_slow, self._part_got_slow,
                      on_fail=lambda _m: setattr(self, "_busy_slow", False))
        # 磁盘温度/寿命（SMART，3 路 PowerShell 约 5s / 内部 180s 缓存）单独任务：
        # 不塞进 work_slow，免得拖慢 GPU/网络/内存等其它慢指标上屏
        if (any(k in self._on for k in ("disk_temp", "disk_wear",
                                        "disk_health", "disk_hours"))
                or any(k in self._on for k in self._DISK_SMART_KEYS)) \
                and not getattr(self, "_dt_busy", False) \
                and time.time() - getattr(self, "_dt_t", 0.0) > 60:
            self._dt_busy = True
            self._dt_t = time.time()

            def _work_dt():
                try:
                    _sm = S.disk_smart() or []
                    _ts = [x.get("temp") for x in _sm
                           if isinstance(x.get("temp"), (int, float))]
                    _ws = [x.get("wear") for x in _sm
                           if isinstance(x.get("wear"), (int, float))]
                    _vs = [x.get("verdict") for x in _sm if x.get("verdict")]
                    _health = None
                    if _vs:
                        _ord = {"良好": 0, "注意": 1, "不良": 2}
                        _health = max(_vs, key=lambda x: _ord.get(x, 0))
                    _hs = [x.get("hours") for x in _sm
                           if isinstance(x.get("hours"), (int, float))]
                    _rows = []
                    for x in _sm:
                        try:
                            _dv = int(x.get("dev"))
                        except (TypeError, ValueError):
                            _dv = None
                        _tw, _wr, _hr = x.get("temp"), x.get("wear"), x.get("hours")
                        _rows.append({
                            "dev": _dv,
                            "temp": (float(_tw) if isinstance(_tw, (int, float)) else None),
                            "wear": (int(round(100 - float(_wr)))
                                     if isinstance(_wr, (int, float)) else None),
                            "hours": (int(_hr) if isinstance(_hr, (int, float)) else None),
                            "health": x.get("verdict") or None,
                        })
                    return {"temp": max(_ts) if _ts else None,
                            "wear": int(round(100 - max(_ws))) if _ws else None,
                            "health": _health,
                            "hours": max(_hs) if _hs else None,
                            "rows": _rows}
                except Exception:
                    return {"temp": None, "wear": None,
                            "health": None, "hours": None, "rows": []}

            Tasks.run(self, _work_dt, self._got_dt,
                      on_fail=lambda _m: setattr(self, "_dt_busy", False))
        # 每核占用/频率（PDH 首次建连接可能 ~0.5~5s）也独立任务，不拖慢其它指标
        _want_cores = ("cpu_cores" in self._on
                       or "cpu_cores_util" in self._on
                       or "cpu_cores_mhz" in self._on
                       or any(k in self._on for k in self._CORE_KEYS))
        if _want_cores and not getattr(self, "_cores_busy", False):
            self._cores_busy = True

            def _work_cores():
                try:
                    pc = S.cpu_per_core() or {}
                    cs = pc.get("cores") or []
                    if not cs:
                        return None
                    utils, mhzs = [], []
                    for c in cs:
                        u = c.get("util")
                        utils.append(None if u is None else
                                     max(0, min(100, int(round(float(u))))))
                        m = c.get("mhz")
                        mhzs.append(int(round(float(m))) if m else None)
                    if all(x is None for x in utils) and all(x is None for x in mhzs):
                        return None
                    return {"cpu_cores": utils, "cpu_core_util": utils,
                            "cpu_core_mhz": mhzs}
                except Exception:
                    return None

            Tasks.run(self, _work_cores, self._got_cores,
                      on_fail=lambda _m: setattr(self, "_cores_busy", False))

    def _got_dt(self, v):
        self._dt_busy = False
        try:
            if isinstance(v, dict):
                self._last["disk_temp"] = v.get("temp")
                self._last["disk_wear"] = v.get("wear")
                self._last["disk_health"] = v.get("health")
                self._last["disk_hours"] = v.get("hours")
                self._last["disk_rows"] = v.get("rows") or []
                self._render(self._last)
        except RuntimeError:
            pass

    def _got_cores(self, v):
        self._cores_busy = False
        try:
            if isinstance(v, dict):
                self._last.update(v)
            else:
                self._last["cpu_cores"] = v
            self._render(self._last)
        except RuntimeError:
            pass

    def _merge(self, d):
        if d:
            self._last.update(d)
        self._render(self._last)

    def _part_got_fast(self, d):
        self._busy_fast = False
        try:
            self._merge(d or {})
        except RuntimeError:
            pass

    def _part_got_slow(self, d):
        self._busy_slow = False
        try:
            self._merge(d or {})
        except RuntimeError:
            pass

    def _got(self, d):
        """兼容旧调用：整包数据回来（一次性合并并渲染）。"""
        self._last = d or {}
        self._render(self._last)
        self._busy_fast = self._busy_slow = False

    @staticmethod
    def _cap(b):
        """字节容量：<1G → MB，否则 GB。None → —。"""
        if b is None:
            return "—"
        if b >= _GB:
            return "%.1fG" % (b / _GB)
        return "%.0fM" % (b / 1048576.0)

    @staticmethod
    def _rate(v):
        """磁盘吞吐带单位：<1024 → MB/s，否则 GB/s。None → —。"""
        if v is None:
            return "—"
        if v >= 1024.0:
            return "%.1fGB/s" % (v / 1024.0)
        return "%.1fMB/s" % v

    def _data_for(self, d, kind, idx):
        """按实例（GPU 序号 / CPU 插槽序号）取该实例的数据视图。

        单实例旧路径（无 gpu_inst / cpu_inst）直接返回 d —— 与旧行为一致；
        多实例时用对应实例的字段覆盖，另一张卡/另一颗 CPU 的数据不会串。
        """
        d = d if isinstance(d, dict) else {}
        if kind == "gpu":
            keys = ("gpu", "gpu_temp", "gpu_mhz", "gpu_mem_mhz", "vram_used_mb",
                    "vram_total_mb", "mem_free_mb", "power_w", "power_limit_w",
                    "power_default_w", "power_max_w", "gpu_volt", "gpu_energy_j",
                    "fan_pct", "enc_pct", "dec_pct",
                    "mem_util_pct", "pstate", "max_mhz", "pcie_gen", "pcie_width")
            arr = d.get("gpu_inst")
            if isinstance(arr, (list, tuple)) and arr:
                pick = None
                for x in arr:
                    if isinstance(x, dict) and x.get("index") == idx:
                        pick = x
                        break
                if pick is None and 0 <= idx < len(arr):
                    pick = arr[idx]
                if isinstance(pick, dict):
                    dd = dict(d)
                    for k in keys:
                        if k in pick:
                            dd[k] = pick.get(k)
                    return dd
            if idx != 0:
                dd = dict(d)
                for k in keys:
                    dd.pop(k, None)
                return dd
            return d
        if kind == "cpu":
            keys = ("cpu", "cpu_kernel", "cpu_user", "mhz", "cpu_cores",
                    "cpu_core_util", "cpu_core_mhz", "cpu_volt")
            arr = d.get("cpu_inst")
            if isinstance(arr, (list, tuple)) and arr:
                pick = None
                for x in arr:
                    if isinstance(x, dict) and x.get("index") == idx:
                        pick = x
                        break
                if pick is None and 0 <= idx < len(arr):
                    pick = arr[idx]
                if isinstance(pick, dict):
                    dd = dict(d)
                    for k in keys:
                        if k in pick:
                            dd[k] = pick.get(k)
                    return dd
            if idx != 0:
                dd = dict(d)
                for k in keys:
                    dd.pop(k, None)
                return dd
            return d
        return d

    def _fmt_param(self, key, d):
        """单个参数的显示文本。None = 这拍数据还没到（保持上次显示/「…」）；
        字符串（含 "—" = 有响应但读不到）。"""
        dks = self._PARAM_DATA.get(key, ())
        if not any(k in d for k in dks):
            return None
        g = d.get
        if key.startswith("cpu_core_"):
            us = g("cpu_core_util")
            ms = g("cpu_core_mhz")
            try:
                ci = int(key.rsplit("_", 1)[-1]) - 1
            except (TypeError, ValueError):
                return "—"
            u = us[ci] if isinstance(us, (list, tuple)) and 0 <= ci < len(us) else None
            m = ms[ci] if isinstance(ms, (list, tuple)) and 0 <= ci < len(ms) else None
            if u is None and not m:
                return "—"
            parts = []
            if u is not None:
                parts.append("%d%%" % int(round(float(u))))
            if m:
                try:
                    parts.append("%.2fGHz" % (float(m) / 1000.0))
                except (TypeError, ValueError):
                    pass
            return " ".join(parts) if parts else "—"
        if key.startswith("disk") and key[4:5].isdigit():
            try:
                _dn, _fld = key[4:].split("_", 1)
                _di = int(_dn) - 1
            except ValueError:
                return "—"
            if _fld in ("rw", "util"):
                row = self._disk_act_row(d, _di)
                if row is None:
                    return "—"
                if _fld == "rw":
                    dr, dw = row.get("read_mbps"), row.get("write_mbps")
                    if dr is None and dw is None:
                        return "—"
                    return "读%s 写%s" % (self._rate(dr), self._rate(dw))
                u = row.get("util")
                return "—" if u is None else "%.0f%%" % u
            row = self._disk_row(d, _di)
            if row is None:
                return "—"
            v = row.get(_fld)
            if v is None:
                return "—"
            if _fld == "temp":
                return "%.0f°" % float(v)
            if _fld == "wear":
                return "%d%%" % int(v)
            if _fld == "hours":
                return "%d时" % int(v)
            if _fld == "health":
                return str(v) or "—"
            return "—"
        if key == "cpu":
            c = g("cpu")
            return "—" if c is None else "%.0f%%" % c
        if key == "cpu_kernel":
            v = g("cpu_kernel")
            return "—" if v is None else "%.0f%%" % v
        if key == "cpu_user":
            v = g("cpu_user")
            return "—" if v is None else "%.0f%%" % v
        if key == "cpu_temp":
            t = g("cpu_temp")
            return "—" if t is None else "%.0f°" % t
        if key == "mhz":
            m = g("mhz")
            return "—" if m is None else "%.2fGHz" % (m / 1000.0)
        if key == "volt":
            v = g("cpu_volt")
            return "—" if v is None else "%.2fV" % v
        if key == "gpu_volt":
            v = g("gpu_volt")
            return "—" if v is None else "%.2fV" % v
        if key == "gpu_power_max":
            w = g("power_max_w")
            return "—" if w is None else "%.0fW" % w
        if key == "gpu_energy":
            j = g("gpu_energy_j")
            if j is None:
                return "—"
            try:
                fj = float(j)
            except (TypeError, ValueError):
                return "—"
            return "%.1fkJ" % (fj / 1000.0) if fj >= 1000.0 else "%.0fJ" % fj
        if key == "gpu":
            u = g("gpu")
            return "—" if u is None else "%.0f%%" % u
        if key == "gpu_temp":
            t = g("gpu_temp")
            return "—" if t is None else "%.0f°" % t
        if key == "gpu_mhz":
            m = g("gpu_mhz")
            return "—" if m is None else "%.0fMHz" % m
        if key == "vram":
            vu, vt = g("vram_used_mb"), g("vram_total_mb")
            if vu is None or vt is None:
                return "—"
            return "%.1f/%.1fG" % (vu / 1024.0, vt / 1024.0)
        if key == "gpu_vram_free":
            v = g("mem_free_mb")
            return "—" if v is None else "%.1fG空闲" % (v / 1024.0)
        if key == "gpu_vram_pct":
            vu, vt = g("vram_used_mb"), g("vram_total_mb")
            if vu is None or vt is None or vt <= 0:
                return "—"
            return "%.0f%%" % max(0.0, min(100.0, vu * 100.0 / vt))
        if key == "power":
            w = g("power_w")
            return "—" if w is None else "%.1fW" % w
        if key == "fan":
            f = g("fan_pct")
            return "—" if f is None else "%.0f%%" % f
        if key == "mem":
            m = g("mem")
            if m is None:
                return "—"
            mu, mt = g("mem_used_gb"), g("mem_total_gb")
            if mu is None or mt is None:
                return "%.0f%%" % m
            return "%.0f%% %.0f/%.0fG" % (m, mu, mt)
        if key == "mem_total":
            t = g("mem_total_gb")
            return "—" if t is None else "%.1fG" % t
        if key == "mem_mhz":
            f = g("mem_freq")
            return "—" if f is None else "%dMHz" % int(f)
        if key == "disk":
            dr, dw = g("disk_r"), g("disk_w")
            if dr is None and dw is None:
                return "—"
            return "读%s 写%s" % (self._rate(dr), self._rate(dw))
        if key == "net":
            net = g("net")
            if net is None:
                return "—"
            rx, tx = net.get("rx_mbps"), net.get("tx_mbps")
            if rx is None and tx is None:
                return "—"
            return "↓%.1fMbps ↑%.1fMbps" % (rx or 0.0, tx or 0.0)
        if key == "net_link":
            v = g("net_link")
            if v is None:
                return "—"
            try:
                fv = float(v)
            except (TypeError, ValueError):
                return "—"
            return ("%dMbps" % int(round(fv)) if abs(fv - round(fv)) < 0.05
                    else "%.1fMbps" % fv)
        if key == "wifi_signal":
            v = g("wifi_signal")
            if v is None:
                return "—"
            try:
                return "%d%%" % int(round(float(v)))
            except (TypeError, ValueError):
                return "—"
        if key == "wifi_rate":
            v = g("wifi_rate")
            if v is None:
                return "—"
            try:
                fv = float(v)
            except (TypeError, ValueError):
                return "—"
            return ("%dMbps" % int(round(fv)) if abs(fv - round(fv)) < 0.05
                    else "%.1fMbps" % fv)
        if key == "gpu_mem_mhz":
            m = g("gpu_mem_mhz")
            return "—" if m is None else "%.0fMHz" % m
        if key == "gpu_limit":
            w = g("power_limit_w")
            if w is None:
                w = g("power_default_w")
            return "—" if w is None else "%.0fW" % w
        if key == "gpu_enc":
            v = g("enc_pct")
            return "—" if v is None else "%.0f%%" % v
        if key == "gpu_dec":
            v = g("dec_pct")
            return "—" if v is None else "%.0f%%" % v
        if key == "mem_avail":
            p = g("perf")
            if not isinstance(p, dict):
                return "—"
            a = p.get("avail_bytes")
            return "—" if a is None else "%.1fG可用" % (a / _GB)
        if key == "commit":
            p = g("perf")
            if not isinstance(p, dict):
                return "—"
            ct, cl = p.get("commit_bytes"), p.get("commit_limit_bytes")
            if ct is None or cl is None:
                return "—"
            return "%.1f/%.1fG" % (ct / _GB, cl / _GB)
        if key == "cache":
            p = g("perf")
            if not isinstance(p, dict):
                return "—"
            c = p.get("cache_bytes")
            return "—" if c is None else "%.1fG" % (c / _GB)
        if key == "disk_util":
            u = g("disk_util")
            return "—" if u is None else "%.0f%%" % u
        if key == "disk_temp":
            t = g("disk_temp")
            return "—" if t is None else "%.0f°" % t
        if key == "disk_health":
            h = g("disk_health")
            return h if h else "—"
        if key == "disk_hours":
            h = g("disk_hours")
            if h is None:
                return "—"
            try:
                return "%d时" % int(h)
            except (TypeError, ValueError):
                return "—"
        if key == "latency":
            m = g("latency")
            return "—" if m is None else "%.0fms" % m
        if key == "battery":
            b = g("batt")
            if not isinstance(b, dict) or not b.get("has_battery"):
                return "—"
            pct = b.get("pct")
            if pct is None:
                return "—"
            return "%d%% %s" % (int(pct), "接电" if b.get("ac") else "用电池")
        if key == "procs":
            p = g("perf")
            if not isinstance(p, dict):
                return "—"
            return "%d进程 %d线程" % (p.get("procs") or 0, p.get("threads") or 0)
        if key == "threads":
            p = g("perf")
            if not isinstance(p, dict):
                return "—"
            t = p.get("threads")
            return "—" if t is None else "%d" % int(t)
        if key == "cpu_cores":
            arr = g("cpu_cores")
            if not isinstance(arr, (list, tuple)) or not arr:
                return "—"
            return "/".join("%d" % int(x) for x in arr)
        if key == "cpu_cores_util":
            arr = g("cpu_core_util")
            if not isinstance(arr, (list, tuple)) or not arr:
                return "—"
            return "/".join(("—" if x is None else "%d%%" % int(round(float(x))))
                            for x in arr)
        if key == "cpu_cores_mhz":
            arr = g("cpu_core_mhz")
            if not isinstance(arr, (list, tuple)) or not arr:
                return "—"
            out = []
            for x in arr:
                if not x:
                    out.append("—")
                else:
                    try:
                        out.append("%.2fGHz" % (float(x) / 1000.0))
                    except (TypeError, ValueError):
                        out.append("—")
            return "/".join(out)
        if key == "gpu_mem_util":
            v = g("mem_util_pct")
            return "—" if v is None else "%.0f%%" % v
        if key == "gpu_pstate":
            p = g("pstate")
            return (str(p) if p else "—")
        if key == "gpu_max_mhz":
            m = g("max_mhz")
            return "—" if m is None else "%.0fMHz" % m
        if key == "gpu_pcie":
            gen, w = g("pcie_gen"), g("pcie_width")
            if gen is None or w is None:
                return "—"
            return "%d.0x%d" % (int(gen), int(w))
        if key == "pool_paged":
            p = g("perf")
            if not isinstance(p, dict):
                return "—"
            return self._cap(p.get("pool_paged_bytes"))
        if key == "pool_nonpaged":
            p = g("perf")
            if not isinstance(p, dict):
                return "—"
            return self._cap(p.get("pool_nonpaged_bytes"))
        if key == "disk_wear":
            w = g("disk_wear")
            return "—" if w is None else "%d%%" % int(w)
        if key == "loss":
            v = g("loss")
            return "—" if v is None else "%.1f%%" % v
        if key == "jitter":
            v = g("jitter")
            return "—" if v is None else "%.1fms" % v
        if key == "handles":
            p = g("perf")
            if not isinstance(p, dict):
                return "—"
            h = p.get("handles")
            return "—" if h is None else "%dk" % int(h // 1000)
        if key == "cpu_queue":
            v = g("cpu_queue")
            return "—" if v is None else "%.0f" % v
        if key == "uptime":
            sec = g("uptime")
            if sec is None:
                return "—"
            sec = int(sec or 0)
            d_, h = sec // 86400, (sec % 86400) // 3600
            m_ = (sec % 3600) // 60
            return ("%d天%d时" % (d_, h)) if d_ else ("%d时%d分" % (h, m_))
        if key == "diskfree":
            fr, tt = g("disk_free"), g("disk_total")
            if fr is None or tt is None:
                return "—"
            return "%.0fG/%.0fG" % (fr / _GB, tt / _GB)
        return None

    def _fmt_group(self, gk, d):
        """一个面板（单项）的显示文本：把该面板勾选的参数拼成一行（紧凑模式用）。"""
        meta = getattr(self, "_panel_by_ik", {}).get(gk)
        if not meta:
            return None
        kind, idx, params = meta
        dd = self._data_for(d, kind, idx)
        parts = []
        for pk, _pn, _tp in params:
            if pk not in self._on:
                continue
            v = self._fmt_param(pk, dd)
            if v is None:
                continue
            parts.append(v)
        return " ".join(parts) if parts else None
    def _render(self, d, raw=False):
        """把数据铺到当前布局。某拍没取到该项 → 保留上一次显示的值（不闪「—」）。"""
        d = d if isinstance(d, dict) else {}
        if self._mode == "c":
            for ik in list(self.vals):
                txt = self._fmt_group(ik, d)
                if txt is not None:
                    self._shown[ik] = txt
                self.vals[ik].setText(self._shown.get(ik, "…"))
        else:
            for rk, lb in list(self._pvals.items()):
                meta = self._row_meta.get(rk)
                if meta is None:
                    pk, dd = rk, d
                else:
                    _ik, kind, idx, pk = meta
                    dd = self._data_for(d, kind, idx)
                txt = self._fmt_param(pk, dd)
                if txt is not None:
                    self._shown[rk] = txt
                lb.setText(self._shown.get(rk, "…"))
        self._paint_colors(d)
        self._fit_width()
    def _measure_rows(self):
        """量当前布局所需宽度：返回 (最宽组标题 px, 最宽内容 px)。"""
        ml = mv = 0
        if self._mode == "c":
            for ik, lb_v in self.vals.items():
                lb_k = self.subs.get(ik)
                if lb_k is not None:
                    ml = max(ml, lb_k.fontMetrics().horizontalAdvance(lb_k.text() or ""))
                mv = max(mv, lb_v.fontMetrics().horizontalAdvance(lb_v.text() or ""))
            return ml, mv
        for _ik, lb in self._heads.items():
            try:
                ml = max(ml, lb.fontMetrics().horizontalAdvance(lb.text() or ""))
            except RuntimeError:
                pass
        for rk, lb_v in self._pvals.items():
            lb_k = self._pkeys.get(rk)
            try:
                wk = (lb_k.fontMetrics().horizontalAdvance(lb_k.text() or "") + 6
                      if lb_k is not None else 0)
                wv = lb_v.fontMetrics().horizontalAdvance(lb_v.text() or "")
            except RuntimeError:
                continue
            mv = max(mv, wk + 8 + wv)
        return ml, mv
    def _fit_width(self):
        """窗口宽高跟着内容自适应（旧版固定 226px → 文字被裁；逐项明细同样按内容算）。"""
        try:
            if not (self.vals or self._pvals):
                return
            self._body.ensurePolished()
            ml, mv = self._measure_rows()
            if self._mode == "c":
                need = 28 + ml + 6 + int(mv * 1.08) + 8
                min_w = 236
            else:
                cell = int(mv * 1.08) + 8
                cols = self._eff_cols()
                if cols == 1:
                    need = 28 + max(cell, ml) + 10
                    min_w = 236
                else:
                    colw = max(ml, cell)
                    need = 28 + colw * 2 + 16 + 10
                    min_w = 296
            w = max(min_w, min(900, int(need)))
            changed = False
            if self.minimumWidth() != w:
                self.setFixedWidth(w)
                changed = True
            # 高度（行数 / 字号变化后）由布局 sizeHint 推回窗口
            self.layout().activate()
            h = self.sizeHint().height()
            if h > 0 and self.height() != h:
                self.resize(self.width(), int(h))
                changed = True
            if changed:
                if getattr(self, "_corner", ""):
                    self._snap_to_corner(self._corner)
                elif self.isVisible():
                    geo = self._avail_geo()
                    if geo is not None and self.x() + self.width() > geo.right() + 1:
                        self.move(max(geo.left(), geo.right() - self.width() - 24),
                                  self.y())
        except Exception:
            pass

    # ---------------------------------------------------------------- 显隐
    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start()
        self.refresh()

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def show_monitor(self, remember=True):
        self.show()
        self.raise_()
        if remember:
            self.win.settings["float_on"] = True
            self._save_settings()
            sync = getattr(self.win, "_sync_float_act", None)
            if callable(sync):
                sync()

    def hide_monitor(self, remember=True):
        self.hide()
        if remember:
            self.win.settings["float_on"] = False
            self._save_settings()
            sync = getattr(self.win, "_sync_float_act", None)
            if callable(sync):
                sync()

    # ---------------------------------------------------------------- 交互
    def _open_main(self):
        win = self.win
        win.showNormal()
        win.raise_()
        win.activateWindow()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag is not None and (e.buttons() & Qt.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self._save_pos()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._open_main()
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def wheelEvent(self, e):
        # Ctrl + 滚轮 = 调透明度（不打字、不误触）
        if e.modifiers() & Qt.ControlModifier:
            step = 0.05 if e.angleDelta().y() > 0 else -0.05
            self.set_opacity(self.windowOpacity() + step)
            e.accept()
            return
        super().wheelEvent(e)

    def _build_menu(self):
        """构建右键菜单（独立出来便于测试/复用；不 exec）。"""
        m = QMenu(self)
        m.addAction("打开主界面", self._open_main)
        m.addAction("立即刷新", self.refresh)
        m.addSeparator()

        sub_lay = m.addMenu("布局")
        for mode, label in self._MODES:
            a = sub_lay.addAction(label)
            a.setCheckable(True)
            a.setChecked(self._mode == mode)
            a.triggered.connect(lambda _c=False, mm=mode: self.set_mode(mm))
        sub_lay.addSeparator()
        a_note = sub_lay.addAction("单列超过 %d 项自动转双列" % self._DETAIL_1COL_MAX)
        a_note.setEnabled(False)

        sub_fs = m.addMenu("文字大小")
        _fs_cur = self._font_size()
        for px, lab in self._FONT_SIZES:
            a_fs = sub_fs.addAction(lab)
            a_fs.setCheckable(True)
            a_fs.setChecked(px == _fs_cur)
            a_fs.triggered.connect(lambda _c=False, p=px: self.set_font_size(p))

        sub_pre = m.addMenu("显示预设")
        for nm, lab in self._PRESETS:
            a_pr = sub_pre.addAction("%s（%d 项）" % (lab, len(self.preset_keys(nm))))
            a_pr.triggered.connect(lambda _c=False, n=nm: self.set_preset(n))

        sub_row = m.addMenu("显示项")
        for gk, gl, params in self._GROUPS:
            gm = sub_row.addMenu(gl)
            for pkey, pname, _tip in params:
                a = gm.addAction(pname)
                a.setCheckable(True)
                a.setChecked(pkey in self._on)
                a.triggered.connect(lambda chk, kk=pkey: self.set_row_on(kk, bool(chk)))
            if gk == "cpu":
                gm.addSeparator()
                a_ca = gm.addAction("核心全选")
                a_ca.triggered.connect(lambda _c=False: self.set_cores_on(True))
                a_cn = gm.addAction("核心清空")
                a_cn.triggered.connect(lambda _c=False: self.set_cores_on(False))
                a_cp = gm.addAction("物理核心")
                a_cp.setToolTip("超线程机器每对逻辑核取第一个，只勾物理核")
                a_cp.triggered.connect(lambda _c=False: self.set_cores_physical())

        sub_op = m.addMenu("整体透明度")
        for pct in (100, 90, 80, 70, 55):
            sub_op.addAction("%d%%" % pct,
                             lambda _c=False, p=pct: self.set_opacity(p / 100.0))

        sub_bg = m.addMenu("背景（透明挂件）")
        for pct in (100, 85, 60, 30, 0):
            _lab = "纯透明（只剩文字）" if pct == 0 else "%d%%" % pct
            a_bg = sub_bg.addAction(_lab)
            a_bg.setCheckable(True)
            a_bg.setChecked(abs(self._bg_alpha() * 100 - pct) < 1)
            a_bg.triggered.connect(lambda _c=False, p=pct: self.set_bg(p))

        # 文字颜色：8 个预设色块 + 默认（跟随主题/透明自动白字）+ 自定义…
        _cur_tc = str((self.win.settings or {}).get("float_text_color") or "").strip().upper()
        sub_tc = m.addMenu("文字颜色")
        for _hx, _nm in _TEXT_COLORS:
            a_tc = sub_tc.addAction("%s（%s）" % (_nm, _hx))
            _ic = self._color_icon(_hx)
            if _ic is not None:
                a_tc.setIcon(_ic)
            a_tc.setCheckable(True)
            a_tc.setChecked(_cur_tc == _hx)
            a_tc.triggered.connect(lambda _c=False, h=_hx: self.set_text_color(h))
        sub_tc.addSeparator()
        a_tc_def = sub_tc.addAction("默认（跟随主题）")
        a_tc_def.setCheckable(True)
        a_tc_def.setChecked(not _cur_tc)
        a_tc_def.triggered.connect(lambda _c=False: self.set_text_color(""))
        sub_tc.addSeparator()
        # 已在用非预设色 → 显示当前自定义色（不可点，仅提示）
        if _cur_tc and _cur_tc not in [h for h, _n in _TEXT_COLORS]:
            a_tc_cur = sub_tc.addAction("当前自定义 %s" % _cur_tc)
            _ic2 = self._color_icon(_cur_tc)
            if _ic2 is not None:
                a_tc_cur.setIcon(_ic2)
            a_tc_cur.setEnabled(False)
        sub_tc.addAction("自定义…", self._pick_text_color)

        sub_pos = m.addMenu("位置")
        for ck, cl in (("tl", "左上角"), ("tr", "右上角"),
                       ("bl", "左下角"), ("br", "右下角")):
            a = sub_pos.addAction(cl)
            a.setCheckable(True)
            a.setChecked(self._corner == ck)
            a.triggered.connect(lambda _c=False, cc=ck: self.set_corner(cc))
        a_free = sub_pos.addAction("自由拖动（记住当前位置）")
        a_free.setCheckable(True)
        a_free.setChecked(not self._corner)
        a_free.triggered.connect(lambda _c=False: self.set_corner(""))

        a_top = m.addAction("窗口置顶（总在最前）")
        a_top.setCheckable(True)
        a_top.setChecked(bool(self._top))
        a_top.triggered.connect(lambda chk: self.set_top(bool(chk)))

        m.addSeparator()
        m.addAction("隐藏（托盘菜单可再打开）", self.hide_monitor)
        return m

    def contextMenuEvent(self, e):
        m = self._build_menu()
        try:
            style_menu(m, bool(getattr(self.win, "dark", False)))
            m.exec(e.globalPos())
        finally:
            m.deleteLater()
