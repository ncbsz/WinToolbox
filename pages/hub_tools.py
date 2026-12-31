# -*- coding: utf-8 -*-
"""工具中心 7 格的纯数据表（**零 import**，故意的）。

为什么要单独一个文件：`app.py` 建标题栏搜索索引时要拿到 `TOOLS`
（`search.build_index(NAV, TOOLS, SEARCH_EXTRA)`），而拿到它的老办法是
`import pages.hub` —— 那会连带 `pages.dialogs`（12.8ms）整条链在启动期跑掉。
把纯数据搬到本模块后，启动只需要读一个"只有一个字面量"的文件。

**本文件不许出现任何 import 语句**（审计盯着：`pages/hub_tools.py` 顶层
AST 里不允许有 Import 节点）。也不是"能 import 小东西" —— 一旦这里 import 了
什么，它就又变成了启动路径上的依赖，搬出来就白搬了。

`pages/hub.py::ToolHubPage` 通过 `from pages.hub_tools import TOOLS` 保留
`ToolHubPage.TOOLS` 这个类属性（审计有三条断言读它，不能断）。
"""

# (页 key, 图标, 名称, 一句话说明, 底部统计行) —— 顺序即格子顺序，一行三个
TOOLS = (
    ("cleanup", "cleanup", "垃圾清理",
     "临时文件、浏览器缓存、系统缓存、回收站、更新残留",
     "44 类扫描目标 · 先备份后清理"),
    ("regtool", "regtool", "注册表清理",
     "无效项清理、右键菜单管理、备份与还原",
     "删除前自动导出 .reg 备份"),
    ("systool", "systool", "系统组件",
     "程序组件、浏览器扩展、文件签名校验",
     "备份进影子区 · 可随时还原"),
    ("policies", "policies", "策略诊断",
     "组策略 / 注册表策略体检",
     "只报告 · 不改任何设置"),
    ("bsod", "bsod", "蓝屏分析",
     "蓝屏停止码与异常关机记录",
     "事件日志 1001 / 41 + Minidump"),
    ("evtlog", "evtlog", "事件日志",
     "按类型 / 级别 / 关键词查事件日志",
     "只读 · 双击复制一行"),
    ("unlock", "unlock", "文件解锁",
     "查出哪个进程占着文件，可结束它",
     "Restart Manager · 纯只读查询"),
    # 2026-12-31 方案 B：把原来散在侧栏「维护与修复」组的 3 项并进这一摞
    ("deepclean", "cleanup", "深度清理",
     "WinSxS 组件存储清理与旧驱动删除",
     "不可逆项先建还原点 · 旧驱动先备份"),
    ("contextmenu", "regtool", "右键菜单",
     "禁用 / 删除右键菜单项，可还原",
     "走影子区备份 · 可一键还原"),
    ("driveruninstall", "gpu", "驱动卸载",
     "卸载显卡等驱动（含备份与还原点）",
     "卸载前强制还原点 + 驱动包备份"),
)
