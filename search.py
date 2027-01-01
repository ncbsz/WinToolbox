# -*- coding: utf-8 -*-
"""全局搜索：静态索引 + 标题栏搜索框（下拉列表直达）。

索引在启动时一次性构建（纯内存，无 IO），来源三处：
  1. MainWindow.NAV —— 每页一条，说明取自 PAGE_HINT；
  2. ToolHubPage.TOOLS —— 7 个工具格；
  3. SEARCH_EXTRA —— 人工梳理的各页功能点（卡片标题 / 主要按钮文案）。

本文件**不 import pages**（零循环依赖）：索引数据由 app.py 构建好传入 SearchBox。
"""
from collections import namedtuple

from PySide6.QtCore import Qt, QTimer, QEvent
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QApplication)

Entry = namedtuple("Entry", "key title page desc py")

# GB2312 一级汉字按拼音排序，用区段首字码位判断声母（零依赖，覆盖 3500 常用字）。
# 多音字按 GB2312 排序归到固定一个音，搜索场景可接受（另一个音用中文照搜）。
_GB_PY_BOUNDS = (
    (0xB0A1, 'a'), (0xB0C5, 'b'), (0xB2C1, 'c'), (0xB4EE, 'd'),
    (0xB6EA, 'e'), (0xB7A2, 'f'), (0xB8C1, 'g'), (0xB9FE, 'h'),
    (0xBBF7, 'j'), (0xBFA6, 'k'), (0xC0AC, 'l'), (0xC2E8, 'm'),
    (0xC4C3, 'n'), (0xC5B6, 'o'), (0xC5BE, 'p'), (0xC6DA, 'q'),
    (0xC8BB, 'r'), (0xC8F6, 's'), (0xCBFA, 't'), (0xCDDA, 'w'),
    (0xCEF4, 'x'), (0xD1B9, 'y'), (0xD4D1, 'z'),
)


def pinyin_initials(text):
    """标题 → 拼音首字母串（如「电源管理」→「dygl」）。汉字转声母、ASCII 字母
    保留小写，其余字符（数字 / 符号 / 空格）丢弃，方便纯字母前缀匹配。"""
    out = []
    for ch in (text or ""):
        o = ord(ch)
        if 0x4E00 <= o <= 0x9FFF:
            try:
                gb = ch.encode('gbk')
                if len(gb) == 2:
                    idx = (gb[0] << 8) | gb[1]
                    c = ''
                    for _b, _l in _GB_PY_BOUNDS:
                        if idx >= _b:
                            c = _l
                    out.append(c)
            except Exception:
                pass
        elif ch.isascii() and ch.isalpha():
            out.append(ch.lower())
    return ''.join(out)

# 每个 NAV 页的一句话说明（NAV 只带名字，这里补说明给搜索结果用）。
PAGE_HINT = {
    "overview": "系统概览：CPU / 内存 / 显卡 / 磁盘 / 网络实时指标与硬件信息",
    "hardhub": "硬件与性能：CPU 调试 / 电源管理 / 显卡伪装 / 内存与性能 / 一键验机 / OEM 信息 / 桌面悬浮窗",
    "nethub": "网络：网络修复 / 网络信息 / DNS 检测 / 端口与连接",
    "safehub": "系统与安全：反作弊 / 剪贴板历史 / 磁盘工具 / 功能自检",
    "apphub": "软件与启动：软件管理 / 启动与服务",
    "syshub": "系统调试：系统优化 / 系统快照 / 撤销中心 / 系统修复 / 一键体检 一页入口",
    "optimize": "系统优化：关闭遥测、广告、冗余功能，提升流畅度",
    "cputune": "CPU 调试：大小核调度、进程亲和与优先级",
    "power": "电源管理：电源计划切换、处理器状态与 .pow 导入",
    "gpu": "显卡伪装：修改显卡显示名称与重启显卡",
    "software": "软件管理：卸载软件、预装应用、安装监视与残留清理",
    "startup": "启动与服务：管理开机自启、Windows 服务与计划任务",
    "anticheat": "反作弊：关闭 / 恢复 EAC、BattlEye、Vanguard、腾讯 ACE、完美平台等反作弊服务与内核驱动（可逆）",
    "performance": "内存与性能：进程列表实时刷新与内存整理",
    "network": "网络修复：诊断与修复网络问题",
    "dns": "DNS 检测：对比 DNS 服务器延迟与可用性",
    "ports": "端口与连接：查看监听端口与占用进程",
    "cleanup": "垃圾清理：清理临时文件、缓存、回收站等",
    "tools": "磁盘工具：空文件夹、重复文件、磁盘占用与文件粉碎",
    "hub": "清理与诊断：垃圾清理 / 注册表 / 系统组件 / 策略 / 文件解锁入口",
    "regtool": "注册表清理：无效项、右键菜单、备份还原、快捷方式修复",
    "systool": "系统组件：程序组件、浏览器扩展、文件校验",
    "policies": "策略诊断：检查并清除组策略残留",
    "probe": "功能自检：探测每项功能在本机是否可用",
    "settings": "设置：备份恢复、主题、开机自启等偏好",
    "float": "桌面悬浮窗：位置（四角/自由拖动）、置顶、透明度、显示项",
    "unlock": "文件解锁：查询并结束占用文件的进程",
    "clipboard": "剪贴板历史：记录工具运行期间复制的文本，可搜索、固定、回填与清空",
    "netinfo": "网络信息：网卡 IP / 网关 / DNS、路由表与收发统计",
    "healthcheck": "一键体检：系统健康检查与修复（防火墙 / 更新 / DNS 等）",
    "contextmenu": "右键菜单：禁用 / 删除右键菜单项，可还原",
    "deepclean": "深度清理：WinSxS 组件存储与旧驱动深度清理",
    "driveruninstall": "驱动卸载：卸载显卡等驱动（含备份与还原点）",
    "oem": "OEM 信息：修改系统属性里的制造商 / 型号等信息",
    "inspect": "一键验机：硬件核对 + 电池健康 + 三档结论报告",
    "undocenter": "撤销中心：把做过的改动按批次退回原值",
    "snapshot": "系统快照：把服务 / 启动项 / 计划任务禁用状态和电源计划存成时间点，可一键回滚",
    "sysrepair": "系统修复：更新修复（分阶段/ESP/残留）/ 打印·音频·时间·图标·字体缓存 / 文件关联·PATH / DISM→SFC·chkdsk / 关键服务 / WinRE / 蓝屏诊断 / 运行环境检测（DirectX·VC++·.NET·Java·Vulkan）",
}

# 各页功能点补充索引：{页 key: ((功能名, 一句话说明), ...)}。
# 新页面 → NAV 自动进索引；新功能卡片 → 在这里给对应页加一条（开发约定）。
SEARCH_EXTRA = {
    "overview": (
        ("系统信息", "查看系统、处理器、主板、内存、显示器、磁盘、声卡、网卡等硬件信息"),
        ("一键整理内存", "对所有占用较大的进程释放工作集"),
        ("网络质量", "连续记录网络延迟与丢包，抓间歇性卡顿"),
        ("GPU 频率", "实时显示显卡核心 / 显存频率与走势"),
        ("热节流提醒", "检测到 CPU 热节流降频时在概览页提醒"),
    ),
    "optimize": (
        ("游戏模式", "一键应用一组高性能设置（Boost/时间片/核心停泊等）"),
        ("一键高性能", "进入游戏模式，退出时自动还原"),
        ("关闭遥测", "关闭 Windows 遥测、广告、诊断数据收集"),
        ("关闭广告", "关闭锁屏建议、开始菜单广告等推广内容"),
        ("CPU 缓解", "开关 Spectre/Meltdown CPU 软件缓解（关闭可小幅提升性能）"),
        ("VBS", "关闭/开启基于虚拟化的安全性（关闭可释放约 5-10% 性能）"),
        ("低延迟音频", "MMCSS 多媒体调度设低延迟，降低音频延迟"),
        ("MMCSS", "开启多媒体类调度服务低延迟（降低游戏/专业音频延迟）"),
        ("最后访问", "禁用 NTFS 最后访问更新，减少磁盘写入"),
        ("8.3 短文件名", "禁用 8.3 短文件名，减少 NTFS 目录开销"),
        ("短文件名", "禁用 DOS 8.3 短文件名兼容格式"),
        ("音频唤醒", "保持音频设备唤醒，减少笔记本电池模式爆音"),
        ("效率模式", "关闭 Windows 11 效率模式（EcoQoS），解除对进程的降频限速"),
        ("错误报告", "关闭 Windows 错误报告（WER）弹窗与收集"),
        ("WER", "关闭 Windows 错误报告（崩溃不再弹查找解决方案）"),
        ("传递优化", "关闭 Windows 更新 P2P 上传下载，节省带宽"),
        ("缩略图缓存", "禁用缩略图缓存，不再生成 thumbs.db"),
        ("资讯和兴趣", "关闭任务栏「资讯和兴趣」资讯流"),
        ("自动维护", "禁止 Windows 空闲自动维护"),
        ("快速启动", "关闭快速启动（可修复关机/休眠问题，会删 hiberfil.sys）"),
        ("蓝屏转储", "关闭蓝屏转储，蓝屏不再写 dump 文件，省 C 盘空间"),
        ("启动延迟", "关闭开机启动延迟，加快进入桌面"),
        ("MPO", "关闭 MPO 多平面覆盖，修复游戏黑屏 / 花屏 / 闪烁"),
        ("锁屏", "禁用锁屏，待机唤醒后直接进桌面"),
    ),
    "cputune": (
        ("大小核调度", "把进程绑定到 P 核 / E 核 / 全核"),
        ("绑定 P 核", "把选中进程只跑在性能核上"),
        ("绑定 E 核", "把选中进程只跑在能效核上"),
        ("进程优先级", "调整内存 / IO / CPU 优先级"),
        ("前台时间片", "调整前台/后台进程 CPU 时间片比例（Win32PrioritySeparation）"),
        ("渲染线程", "检测进程最忙线程（通常是渲染线程）并单独绑核"),
        ("物理核", "绑核时只绑物理核、避开 SMT 超线程兄弟核"),
        ("SMT", "绑定进程时避开超线程兄弟逻辑核"),
        ("CCD", "检测 AMD CCD 分组，绑定到同一 CCD 避免跨 CCD 延迟"),
    ),
    "power": (
        ("电源计划", "高性能 / 节能 / 平衡 三种计划切换"),
        ("高性能", "切换到高性能电源计划"),
        ("节能", "切换到节能电源计划"),
        ("处理器最小最大状态", "调整处理器最小 / 最大性能百分比"),
        ("导入电源方案", "从 .pow 文件导入第三方电源方案"),
        ("EPP 能效偏好", "调整 Intel EPP 能效偏好"),
        ("定时关机", "倒计时 / 指定时刻执行关机、重启或睡眠"),
        ("进程退出后关机", "绑定一个进程，它退出后自动关机 / 重启 / 睡眠（任务完成后关机）"),
        ("核心停泊", "调整核心停泊最小核心数（AC/DC 分离，100 = 完全不停泊）"),
        ("硬盘电源", "设置机械硬盘空闲多久自动停转（0 = 从不）"),
        ("硬盘停转", "关闭/延长硬盘空闲自动停转时间"),
        ("AC/DC", "分别设置插电与电池下的核心停泊参数"),
        ("C-State", "禁用 CPU 空闲状态（C-State），降低突发卡顿"),
        ("处理器空闲", "禁用处理器空闲省电状态（性能优先，更耗电）"),
        ("Boost", "调整处理器性能提升模式（禁用/启用/激进睿频）"),
        ("性能提升", "调整 CPU 睿频加速的激进程度"),
        ("睿频", "调整处理器 Boost 性能提升模式"),
        ("空闲阈值", "调整 CPU 进入深空闲的难易（提升/降级阈值）"),
        ("防睡眠", "把系统睡眠超时设为从不（保持唤醒）"),
        ("保持唤醒", "下载/渲染/挂机时不被系统睡眠打断"),
    ),
    "gpu": (
        ("显卡改名", "修改设备管理器里显示的显卡名称"),
        ("重启显卡", "重启显卡驱动以应用更改"),
        ("硬件加速", "硬件加速 GPU 调度（HAGS）开关"),
        ("HAGS", "硬件加速 GPU 调度（HAGS）开关"),
        ("全屏优化", "禁用全屏优化以强制独占全屏、降低游戏延迟"),
        ("GPU 偏好", "按程序指定显卡（高性能独显 / 节能核显 / 自动）"),
        ("指定显卡", "给程序绑定独立显卡或集成显卡"),
        ("Resizable BAR", "检测 ReBAR（AMD SAM）是否开启"),
        ("ReBAR", "检测 Resizable BAR 是否开启（BIOS 层 PCIe 功能）"),
        ("VRR", "检测显示器可变刷新率（FreeSync / G-SYNC）支持"),
        ("可变刷新率", "检测显示器 VRR 是否支持"),
        ("NVIDIA 低延迟", "开启 NVIDIA 最低延迟模式（禁用驱动帧队列）"),
        ("低延迟模式", "NVIDIA 显卡最低延迟模式开关"),
        ("GPU 锁频", "锁定显卡核心频率到指定值（临时，重启失效）"),
        ("锁定频率", "锁定 GPU 核心频率减少游戏波动"),
        ("最大性能", "禁用 NVIDIA 降频，让显卡保持最高性能态"),
        ("NVIDIA 性能", "禁用 PowerMizer 动态降频（最大性能偏好）"),
        ("MPO", "检测多平面覆盖（MPO）是否被禁用（黑屏/花屏排查）"),
        ("多平面覆盖", "检测 MPO 状态"),
        ("BypassIO", "检测 DirectStorage 直通 IO 是否可用（Win11 游戏加载加速）"),
        ("DirectStorage", "检测 BypassIO 直通 IO 状态"),
    ),
    "software": (
        ("卸载软件", "列出已安装软件并可卸载"),
        ("预装应用", "卸载 Windows 预装的 UWP 应用"),
        ("安装监视", "记录一次安装到底写了哪些文件和注册表"),
        ("残留清理", "卸载后清理残留文件与注册表项"),
    ),
    "startup": (
        ("启动项", "管理开机自启的程序"),
        ("服务管理", "启用 / 禁用 Windows 服务"),
        ("计划任务", "管理 Windows 计划任务"),
    ),
    "anticheat": (
        ("反作弊服务", "扫描本机反作弊组件（23 项名单：EAC / BattlEye / Vanguard / ACE / 完美世界 / FACEIT / mhyprot / GameGuard / XignCode / PunkBuster）"),
        ("关闭所选（停止+禁用）", "停止并禁止所选反作弊服务 / 驱动开机自启（需管理员，先记录原始状态，可还原）"),
        ("恢复所选", "按停用前的快照还原启动类型与运行状态"),
        ("身份核验", "镜像文件 + 数字签名 + 签名者匹配厂商才允许停用；可同时结束关联用户态进程"),
        ("彻底卸载", "按厂商族删服务注册表键（.reg 备份）+ 驱动/文件/专属目录移入隔离区，可手工移回；右键行可定位文件夹/复制路径"),
    ),
    "performance": (
        ("进程列表", "查看所有进程的 CPU / 内存 / GPU 占用"),
        ("整理内存", "释放进程工作集，降低内存占用"),
        ("泄漏监控", "按需采样内存 / 句柄 / 线程趋势，超阈值告警"),
        ("多进程对比", "同时监控 2~3 个进程，内存 / 句柄 / 线程各一组曲线分别给结论"),
        ("内存清理", "清空工作集 / 刷写修改列表 / 清理待机列表释放物理内存"),
        ("待机列表", "清理系统待机内存列表，释放被缓存占用的内存"),
        ("计时器精度", "查询系统计时器分辨率，一键提升到 1ms / 恢复默认"),
        ("计时器", "提升系统计时器分辨率以降低输入与渲染延迟"),
        ("文件缓存", "调整系统文件缓存（NTFS 缓存池）工作集大小"),
        ("NTFS 缓存池", "扩大系统文件缓存工作集以提升磁盘密集型应用缓存命中"),
    ),
    "network": (
        ("网络诊断", "诊断网络连通性、DNS、网关"),
        ("修复网络", "重置网络栈、刷新 DNS、重建 TCP/IP"),
        ("重置 DNS 缓存", "刷新 DNS 解析缓存"),
        ("网络 QoS", "禁用 Nagle 算法、释放 QoS 保留带宽以降低游戏延迟"),
        ("Nagle", "禁用 Nagle 算法降低小包延迟"),
        ("低延迟网络", "网络 QoS 优化（Nagle / 带宽释放）"),
        ("TCP 自动调优", "调整 TCP 接收窗口自动调优级别（禁用/受限/默认）"),
    ),
    "dns": (
        ("DNS 检测", "对比多个 DNS 服务器的延迟与可用性"),
        ("DoH 探测", "探测 DNS over HTTPS 服务器"),
        ("持续 Ping", "持续 ping 某个主机观察丢包"),
        ("一键切换 DNS", "一键切换公共 DNS（Cloudflare/Google/阿里/DNSPod）"),
        ("切换 DNS", "给网卡设置公共 DNS，可一键还原"),
    ),
    "ports": (
        ("端口与连接", "查看监听端口与活动连接"),
        ("占用端口", "找出占用某个端口的进程"),
        ("结束占用进程", "结束占用端口的进程"),
    ),
    "cleanup": (
        ("垃圾清理", "清理临时文件、缓存、回收站、更新残留"),
        ("浏览器缓存", "清理浏览器缓存"),
        ("回收站", "清空回收站"),
        ("着色器缓存", "清理 NVIDIA / AMD / DirectX 显卡着色器缓存"),
    ),
    "tools": (
        ("空文件夹", "扫描并删除空文件夹"),
        ("重复文件", "查找重复文件"),
        ("磁盘占用", "分析目录占用空间"),
        ("文件粉碎", "不可恢复地粉碎文件"),
        ("空间树图", "矩形树图可视化目录占用，点击下钻定位大文件"),
        ("批量重命名", "按序号/查找替换/正则/前后缀/日期规则批量重命名文件"),
        ("目录重命名", "给文件夹本身改名（不递归时可用），映射表可撤销"),
        ("仅改扩展名", "只替换文件扩展名、保留主名，如 .docx → .pdf"),
    ),
    "regtool": (
        ("注册表清理", "扫描无效注册表项"),
        ("右键菜单", "管理右键菜单项"),
        ("备份与还原", "导出 / 还原注册表备份"),
        ("快捷方式修复", "修复失效的快捷方式"),
    ),
    "systool": (
        ("系统组件", "管理程序组件、浏览器扩展、文件校验"),
        ("浏览器扩展", "查看和管理浏览器扩展"),
        ("文件校验", "校验文件签名与哈希"),
        ("Windows 功能", "枚举可选组件并启用/禁用（Hyper-V、WSL、Telnet 等）"),
        ("功能中文说明", "每个 Windows 功能配一句中文说明，按中文也能搜到（如「沙盒」）"),
    ),
    "policies": (
        ("策略诊断", "检查组策略残留"),
        ("由你的组织管理", "清除导致“由你的组织管理”的策略残留"),
    ),
    "probe": (
        ("功能自检", "探测每项功能在本机是否可用"),
    ),
    "float": (
        ("桌面悬浮窗", "在桌面显示小窗：CPU / 内存 / 网络 / 温度 / 显存 / 磁盘"),
        ("贴到角落", "悬浮窗贴到屏幕左上/右上/左下/右下角，或自由拖动"),
        ("窗口置顶", "悬浮窗总在最前（可关闭）"),
        ("透明度", "调悬浮窗透明度 40% ~ 100%"),
        ("显示的信息参数", "勾选悬浮窗显示哪些指标（CPU/主频/内存/GPU/显存/磁盘/网络）"),
    ),
    "settings": (
        ("备份与恢复", "备份 / 恢复软件配置"),
        ("导入导出", "导入 / 导出设置"),
        ("主题", "切换浅色 / 深色与强调色"),
        ("开机自启", "设置软件开机自启"),
        ("显示器残留", "清理显示器枚举残留实例"),
        ("导出日志", "汇总日志目录下的文件供排障"),
        ("日志", "导出操作 / 启动诊断日志"),
    ),
    "unlock": (
        ("文件解锁", "查询占用文件的进程并结束"),
        ("占用进程", "查出哪些进程占用了指定文件"),
    ),
    "clipboard": (
        ("剪贴板历史", "记录工具运行期间复制的文本，可搜索、固定、回填与清空"),
    ),
    # 1.6 / R05：撤销中心。搜索"还原/撤销/退回"都该命中，所以多给几条同义词
    "undocenter": (
        ("撤销中心", "把做过的改动按批次退回原值"),
        ("还原上次改动", "用当时的备份把系统设置写回去"),
        ("撤销", "查看可还原的操作批次"),
        ("退回干净状态", "批量还原全部可还原的批次"),
    ),
    # 1.7 系统修复：Windows 更新修复（0x80070003 playbook）
    "sysrepair": (
        ("Windows 更新修复", "分阶段诊断：服务 / 策略 / ESP 分区 / setuperr 日志 / 事件"),
        ("更新失败", "0x80070003 等错误码翻译与排查方向"),
        ("ESP 分区", "系统分区 GPT 类型被改写 → 一键改回标准值（备份可回滚）"),
        ("0x80070003", "路径不存在：系统分区或 ESP 类型异常常见"),
        ("重置更新组件", "重置 Windows 更新服务 / 缓存 / 代理 / DLL"),
        ("清理失败残留", "清 $WINDOWS.~BT / ~WS / Panther\\NewOs 升级暂存残留"),
        ("打印队列修复", "打印卡住/无响应/队列删不掉：重启 Spooler + 清空 PRINTERS"),
        ("打印机", "打印队列修复（Spooler 服务与卡住的队列文件）"),
        ("音频服务修复", "没声音/设备消失：重启 Audiosrv + AudioEndpointBuilder"),
        ("没声音", "音频服务修复：重启 Windows Audio 相关服务"),
        ("系统时间校准", "时间不对/证书报错：重启 w32time + w32tm /resync 强制对时"),
        ("时间同步", "系统时间校准（w32time 强制重新对时并显示状态）"),
        ("图标缓存重建", "图标变白/缩略图错乱：停 explorer → 删 iconcache/thumbcache → 重启"),
        ("图标变白", "重建图标 / 缩略图缓存"),
        ("字体缓存重建", "中文显示残缺/字体错乱：停 FontCache → 清字体缓存 → 重启"),
        ("关键服务误禁修复", "按「别碰」知识库反查被禁用关键服务 → 恢复默认启动类型"),
        ("文件关联修复", "双击打不开/打开方式错乱：修 .exe/.lnk 默认关联与失效 UserChoice"),
        ("默认程序", "文件关联修复：恢复 .exe/.lnk 与常见扩展的默认打开方式"),
        ("PATH 环境变量体检", "清理 PATH 里空项/重复项/失效路径（写前备份可撤销）"),
        ("环境变量", "PATH 体检与清理（用户 / 系统）"),
        ("磁盘错误只读检查", "chkdsk /scan 只读扫描坏扇区/文件系统问题（不写盘不修）"),
        ("chkdsk", "磁盘错误只读检查（/scan，不带 /f）"),
        ("WinRE 恢复环境", "检测 Winre.wim/reagentc，未启用时 reagentc /enable"),
        ("恢复环境", "WinRE 恢复环境检测与重新启用"),
        ("DISM→SFC 联合修复", "一键先 DISM /RestoreHealth 再 sfc /scannow，中文解读结果"),
        ("DISM", "系统文件修复：DISM /RestoreHealth 修复组件存储"),
        ("SFC", "系统文件修复：sfc /scannow 扫描并修复系统文件"),
        ("蓝屏诊断", "读 Minidump/MEMORY.DMP + 事件 41/1001/6008 给中文排查方向"),
        ("蓝屏", "蓝屏 / 意外重启只读诊断"),
        ("修复历史", "修复前记原状态，可在撤销中心回滚服务启动类型"),
        ("WMI 仓库", "只读检测：winmgmt 服务状态 + 仓库一致性校验（不改仓库）"),
        ("WMI 检测", "只读诊断：WMI 服务 / 仓库是否正常"),
        ("引导 BCD", "只读检测：固件类型 / bcdedit 可读性 / ESP 是否存在"),
        ("BCD", "引导配置（BCD）只读检测（不改 BCD）"),
        ("权限 ACL", "只读检测：用户目录 / System32 ACL、桌面可列举、Deny 项"),
        ("ACL 权限", "ACL 只读体检（icacls / Get-Acl 口径）"),
        ("更新编排任务", "只读检测 UpdateOrchestrator 计划任务是否缺失（不自动重建）"),
        ("UpdateOrchestrator", "Windows 更新编排计划任务缺失检测"),
        ("高级诊断", "系统修复 → 高级诊断（只读：WMI / BCD / ACL / 更新任务）"),
        ("运行环境检测", "只读检测 DirectX / VC++ 运行库 / .NET / Java / Vulkan / MSXML / VB6 是否装全"),
        ("DirectX", "DirectX 核心运行时（D3D12/11/9、DXGI）与 DX9 扩展库（d3dx9_43 等）"),
        ("VC++ 运行库", "VC++ 2005–2022 可再发行组件包（x64 / x86）安装情况"),
        ("C++ 运行库", "VC++ 可再发行组件（vc_redist）逐年份 / 架构检测"),
        ("运行库", "DirectX / VC++ / .NET / Java 等运行环境是否齐全"),
        (".NET", ".NET Framework 4.x / 3.5 与 .NET Core 运行时装没装"),
        ("Java 运行时", "JRE / JDK 是否安装（JavaSoft 注册表 + 卸载项）"),
        ("Vulkan", "Vulkan 运行库（vulkan-1.dll，随显卡驱动安装）"),
        ("MSXML", "MSXML 6.0 / 4.0 XML 解析器"),
        ("VB6 运行库", "Visual Basic 6.0 运行库（msvbvm60.dll）"),
    ),
    # 1.7 系统快照：搜索"快照/回滚/时间点/还原系统状态"都命中
    "snapshot": (
        ("系统快照", "把服务 / 启动项 / 计划任务禁用状态和电源计划存成时间点"),
        ("回滚", "把系统恢复到某个快照时刻"),
        ("时间点还原", "一键回到之前保存的系统状态"),
        ("快照", "新建 / 回滚 / 删除系统状态快照"),
    ),
    # 1.6 / R03：一键验机
    "inspect": (
        ("一键验机", "核对硬件与电池健康，出三档结论报告"),
        ("电池健康", "读取电池损耗、满充容量、循环次数"),
        ("验机报告", "导出 HTML / Markdown 硬件核对报告"),
        ("硬盘健康", "SMART 健康结论与通电时长"),
    ),
    # 深度体检（热节流 / 内存特性，只读）
    "healthcheck": (
        ("热节流", "检测近 7 天 CPU 热节流事件（Event ID 37）"),
        ("内存压缩", "检测系统内存压缩是否启用"),
        ("页面合并", "检测内存页面合并是否启用"),
        ("深度体检", "热节流事件 + 内存压缩 + 页面合并只读探测"),
    ),
    # 1.6 补齐：以下 6 页此前漏登记，搜不到功能点
    "netinfo": (
        ("网卡信息", "查看全部网卡及其 IP / 网关 / DNS"),
        ("路由表", "查看系统路由表"),
        ("收发统计", "查看网卡收发统计与代理设置"),
    ),
    "hub": (
        ("清理与诊断", "垃圾清理 / 深度清理 / 注册表 / 右键菜单 / 系统组件 / 策略 / 驱动卸载 / 文件解锁入口"),
        ("垃圾清理", "清理临时文件、缓存、回收站"),
        ("深度清理", "清理 WinSxS 组件存储与旧驱动"),
        ("注册表", "清理无效注册表项、右键菜单、备份还原"),
        ("右键菜单", "禁用 / 删除右键菜单项，可还原"),
        ("系统组件", "程序组件、浏览器扩展、文件校验"),
        ("驱动卸载", "卸载显卡等驱动，含备份与还原点"),
        ("文件解锁", "查询并结束占用文件的进程"),
    ),
    "hardhub": (
        ("硬件与性能", "CPU / 电源 / 显卡 / 内存 / 验机 / OEM / 悬浮窗 一页入口"),
        ("CPU 调试", "大小核调度、进程亲和与优先级"),
        ("电源管理", "电源计划切换、处理器状态与 .pow 导入"),
        ("显卡伪装", "修改显卡显示名称并重启显卡"),
        ("内存与性能", "进程列表实时刷新与内存整理"),
        ("一键验机", "硬件核对 + 电池健康 + 三档结论报告"),
        ("OEM 信息", "修改系统属性里的制造商 / 型号 / Logo"),
        ("桌面悬浮窗", "悬浮窗位置、置顶、透明度与显示项"),
    ),
    "nethub": (
        ("网络", "网络修复 / 网络信息 / DNS 检测 / 端口与连接 一页入口"),
        ("网络修复", "网卡 / DNS / 路由 / 代理 诊断与修复"),
        ("网络信息", "网卡 IP / 网关 / DNS、路由表与收发统计"),
        ("DNS 检测", "对比 DNS 服务器延迟与可用性"),
        ("端口与连接", "查看监听端口与占用进程"),
    ),
    "safehub": (
        ("系统与安全", "反作弊 / 剪贴板历史 / 磁盘工具 / 功能自检 一页入口"),
        ("反作弊", "关闭 / 恢复 / 彻底卸载各类反作弊服务与驱动"),
        ("剪贴板历史", "记录复制过的文本，可搜索、固定、回填"),
        ("磁盘工具", "空文件夹 / 重复文件 / 磁盘占用 / 文件粉碎"),
        ("功能自检", "探测每项功能在本机是否可用"),
    ),
    "apphub": (
        ("软件与启动", "软件管理 / 启动与服务 一页入口"),
        ("软件管理", "卸载软件、预装应用、安装监视与残留清理"),
        ("启动与服务", "管理开机自启、Windows 服务与计划任务"),
    ),
    "contextmenu": (
        ("右键菜单", "禁用 / 删除右键菜单项，可还原"),
        ("禁用右键项", "禁用 shell 动词 / shellex 扩展，走影子区可还原"),
    ),
    "deepclean": (
        ("深度清理", "WinSxS 组件存储清理与旧驱动删除"),
        ("WinSxS", "清理 Windows 组件存储（DISM）"),
        ("旧驱动", "删除旧版驱动包，先备份可还原"),
    ),
    "driveruninstall": (
        ("驱动卸载", "卸载显卡等驱动，含备份与还原点"),
        ("卸载显卡驱动", "深度卸载 NVIDIA 显卡驱动"),
        ("还原点", "卸载前自动创建系统还原点"),
    ),
    "oem": (
        ("OEM 信息", "修改系统属性里的制造商 / 型号等"),
        ("制造商", "自定义系统属性「关于」里的制造商与型号"),
    ),
    # 2026-12-31 系统调试大类：搜「系统调试 / 调系统 / 快照 / 优化」都落到这一页
    "syshub": (
        ("系统调试", "系统优化 / 系统快照 / 撤销中心 / 系统修复 / 一键体检 一页入口"),
        ("系统优化", "按大类勾选应用优化项，应用前自动还原点"),
        ("系统快照", "保存 / 回滚 / 删除服务·启动项·计划任务禁用状态 + 电源计划"),
        ("撤销中心", "按批次回退历史写操作"),
        ("系统修复", "更新 / 系统文件 / 打印·音频·网络·字体·文件关联 修复"),
        ("一键体检", "系统健康度评分与问题清单"),
    ),
}


def build_index(nav, tools, extra=None):
    """构建静态索引。nav=[(key,name,cls)]，tools=ToolHubPage.TOOLS，
    extra=SEARCH_EXTRA。返回 list[Entry]。"""
    extra = extra or {}
    idx = []
    nav_keys = {k for k, _n, _c in nav}
    name_by_key = {k: n for k, n, _c in nav}
    for key, name, _cls in nav:
        idx.append(Entry(key, name, name, PAGE_HINT.get(key, ""),
                         pinyin_initials(name)))
    for tool in tools:
        tkey, _icon, tname, tdesc, _foot = tool
        # bsod / evtlog 是弹窗不是页，点击落到它们所属的「清理与诊断」大类
        nav_key = tkey if tkey in nav_keys else "hub"
        idx.append(Entry(nav_key, tname, name_by_key.get("hub", "清理与诊断"),
                         tdesc, pinyin_initials(tname)))
    for key, items in extra.items():
        page_name = name_by_key.get(key, key)
        for title, desc in items:
            idx.append(Entry(key, title, page_name, desc, pinyin_initials(title)))
    return idx


# 6 个「一摞」大类（2026-12-31 方案 B）：搜功能词时大类的快捷入口排在同权重子页前面
# （搜「快照」→ 第一行是 系统调试 大类里的「系统快照」，直接进大类；子页 snapshot 仍保留在后面）。
HUB_KEYS = ("hardhub", "syshub", "hub", "nethub", "safehub", "apphub")


def match(index, query, limit=12):
    """小写包含匹配 + 拼音首字母前缀匹配。
    权重：功能名 < 所在页 < 说明；**同权重时大类入口（HUB_KEYS）排在子页前面**；
    再同权重按索引原序。"""
    q = (query or "").strip().lower()
    if not q:
        return []
    scored = []
    for i, e in enumerate(index):
        if q in e.title.lower() or (e.py and q in e.py):
            w = 0
        elif q in e.page.lower():
            w = 1
        elif q in e.desc.lower():
            w = 2
        else:
            continue
        scored.append((w, 0 if e.key in HUB_KEYS else 1, i, e))
    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    # 同一个大类只保留**一条**快捷入口（否则搜「性能」会出现 3 行 hardhub，刷屏）
    out, seen_hub = [], set()
    for _w, _h, _i, e in scored:
        if _h == 0:
            if e.key in seen_hub:
                continue
            seen_hub.add(e.key)
        out.append(e)
        if len(out) >= limit:
            break
    return out


class SearchBox(QWidget):
    """标题栏搜索框：输入 → 防抖匹配 → 下拉列表 → 点击直达页面。"""

    def __init__(self, win, index):
        super().__init__(win)
        self.win = win
        self.index = index
        self._gen = 0
        self.setObjectName("SearchBox")          # 拖动排除 / QSS 都认这个名
        self.setFixedWidth(200)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.ed = QLineEdit()
        self.ed.setObjectName("SearchBox")          # 复用既有 QLineEdit#SearchBox QSS
        self.ed.setPlaceholderText("搜索功能…")
        self.ed.setClearButtonEnabled(True)
        self.ed.textChanged.connect(self._on_text)
        self.ed.returnPressed.connect(self._activate_current)
        self.ed.installEventFilter(self)
        lay.addWidget(self.ed)

        # 弹层是 MainWindow 子控件（不用 Qt.Popup），可越出标题栏向下铺开
        self.popup = QListWidget(win)
        self.popup.setObjectName("SearchPopup")
        self.popup.setFocusPolicy(Qt.NoFocus)
        self.popup.hide()
        self.popup.itemClicked.connect(self._on_clicked)

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)         # 点击空白处关闭（app 级过滤）

    # ---------- 输入与匹配 ----------
    def _on_text(self, text):
        self._gen += 1
        gen = self._gen
        q = (text or "").strip()
        if not q:
            self._close()
            return
        # 防抖：一次性定时器 + 代数计数器，空闲即销毁，不常驻
        QTimer.singleShot(250, lambda: self._do_search(q, gen))

    def _do_search(self, q, gen):
        if gen != self._gen:
            return
        self._show_popup(match(self.index, q, limit=12))

    # ---------- 弹层 ----------
    def _show_popup(self, entries):
        self.popup.clear()
        if not entries:
            it = QListWidgetItem("未找到相关功能")
            it.setFlags(Qt.NoItemFlags)          # 空态不可点
            self.popup.addItem(it)
        else:
            for e in entries:
                it = QListWidgetItem("%s  ——  %s" % (e.title, e.page))
                it.setToolTip(e.desc)
                it.setData(Qt.UserRole, e.key)
                it.setData(Qt.UserRole + 1, e.title)     # 供点进页面后定位页签
                self.popup.addItem(it)
            self.popup.setCurrentRow(0)
        w = max(280, self.width())
        row_h = self.popup.sizeHintForRow(0) or 24
        h = min(row_h * self.popup.count() + 2 * self.popup.frameWidth() + 6, 320)
        p = self.mapTo(self.win, self.rect().bottomLeft())
        self.popup.setGeometry(p.x(), p.y() + 2, w, h)
        self.popup.raise_()
        self.popup.show()

    def _close(self):
        self._gen += 1                          # 作废在途的防抖回调
        self.popup.hide()

    def _activate_current(self):
        row = self.popup.currentRow()
        if row >= 0:
            it = self.popup.item(row)
            key = it.data(Qt.UserRole)
            if key:
                self._commit(key, it.data(Qt.UserRole + 1))

    def _on_clicked(self, item):
        key = item.data(Qt.UserRole)
        if key:
            self._commit(key, item.data(Qt.UserRole + 1))

    def _commit(self, key, title=None):
        self._close()
        self.ed.clear()
        self.win.goto(key)
        fn = getattr(self.win, "_search_focus_tab", None)
        if callable(fn):
            fn(key, title)                   # 定位到功能所在页签（如 蓝屏 → 蓝屏诊断）
        self.win.setFocus()                      # 焦点交还主窗口

    def _move(self, d):
        n = self.popup.count()
        if n <= 1:
            return
        cur = self.popup.currentRow()
        if cur < 0:
            cur = 0
        self.popup.setCurrentRow(max(0, min(n - 1, cur + d)))

    # ---------- 窄窗口 / 空白点击 ----------
    def fit_width(self, win_w):
        self.setVisible(win_w >= 1100)

    def eventFilter(self, obj, ev):
        if obj is self.ed:
            if ev.type() == QEvent.KeyPress:
                k = ev.key()
                if k == Qt.Key_Down:
                    self._move(1)
                    return True
                if k == Qt.Key_Up:
                    self._move(-1)
                    return True
                if k == Qt.Key_Escape:
                    self._close()
                    return True
            return False
        if ev.type() == QEvent.MouseButtonPress and self.popup.isVisible():
            gp = ev.globalPosition().toPoint()
            w = QApplication.widgetAt(gp)
            inside = False
            x = w
            while x is not None:
                if x is self.ed or x is self.popup:
                    inside = True
                    break
                x = x.parentWidget()
            if not inside:
                self._close()
        return False
