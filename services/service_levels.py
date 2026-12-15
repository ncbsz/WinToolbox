# -*- coding: utf-8 -*-
"""服务安全等级只读知识库（R08）。

只用于「启动与服务」页的等级标注：**不参与任何启停/禁用判定**
（禁用拦截是 `services/gpu.py::CRITICAL_SERVICES` 那套，独立于本表）。

等级：
  可关 —— 普通用户基本用不到，关掉不影响日常（游戏 / 办公 / 上网）
  慎关 —— 能关但有后果，关之前要知道会发生什么
  别碰 —— 系统关键：禁用会立刻出问题（桌面起不来 / 断网 / 无法登录）
不在库里的服务 → 界面显示「未知」（不猜，不乱标）。
"""

LEVEL_OK = "可关"
LEVEL_CARE = "慎关"
LEVEL_CRIT = "别碰"
LEVEL_UNKNOWN = "未知"

# 服务名（小写）→ (等级, 一句话后果)
LEVELS = {
    # ================= 别碰（系统关键） =================
    "rpcss": (LEVEL_CRIT, "COM 服务控制中心：禁用后桌面与大部分程序无法启动"),
    "dcomlaunch": (LEVEL_CRIT, "进程启动控制：禁用后很多服务起不来"),
    "rpceptmapper": (LEVEL_CRIT, "COM 接口映射：禁用后 COM 组件异常"),
    "lsm": (LEVEL_CRIT, "本地会话管理：禁用后无法登录"),
    "power": (LEVEL_CRIT, "电源策略管理：禁用后电源/睡眠/性能设置失效"),
    "plugplay": (LEVEL_CRIT, "即插即用设备管理：禁用后新设备无法识别"),
    "eventlog": (LEVEL_CRIT, "事件日志：大量服务依赖它，禁用后系统异常"),
    "winmgmt": (LEVEL_CRIT, "WMI 管理接口：本工具与许多系统功能依赖"),
    "schedule": (LEVEL_CRIT, "任务计划：禁用后计划任务全部失效"),
    "themes": (LEVEL_CRIT, "主题管理：禁用后界面变经典样式、窗口异常"),
    "samss": (LEVEL_CRIT, "安全账户管理：禁用后无法登录/权限异常"),
    "nsi": (LEVEL_CRIT, "网络存储接口：禁用后断网"),
    "profsvc": (LEVEL_CRIT, "用户配置文件：禁用后登录异常"),
    "brokerinfrastructure": (LEVEL_CRIT, "后台任务基础设施：禁用后 UWP/开始菜单异常"),
    "systemeventsbroker": (LEVEL_CRIT, "系统事件代理：禁用后大量功能失效"),
    "gpsvc": (LEVEL_CRIT, "组策略客户端：禁用后策略不生效"),
    "usermanager": (LEVEL_CRIT, "用户管理器：禁用后无法登录"),
    "audiosrv": (LEVEL_CRIT, "音频服务：禁用后没有声音"),
    "audioendpointbuilder": (LEVEL_CRIT, "音频端点生成：禁用后没有声音"),
    "cryptsvc": (LEVEL_CRIT, "加密服务：证书/更新/部分软件依赖"),
    "dhcp": (LEVEL_CRIT, "DHCP 客户端：禁用后拿不到 IP、断网"),
    "dnscache": (LEVEL_CRIT, "DNS 客户端缓存：禁用后域名解析异常"),
    "lanmanworkstation": (LEVEL_CRIT, "网络客户端：禁用后访问不了共享/网络资源"),
    "netman": (LEVEL_CRIT, "网络连接管理：禁用后网络面板/连接异常"),
    "wcmsvc": (LEVEL_CRIT, "Windows 连接管理器：禁用后网络感知异常"),
    "wlansvc": (LEVEL_CRIT, "WLAN 无线网络：禁用后连不上 WiFi"),
    "mpssvc": (LEVEL_CRIT, "Windows 防火墙：禁用后系统防火墙不起作用"),
    "policyagent": (LEVEL_CRIT, "IPsec 策略代理：禁用后安全策略异常"),
    "bfe": (LEVEL_CRIT, "基础筛选器引擎：防火墙依赖它"),
    "trustinstaller": (LEVEL_CRIT, "Windows 模块安装：禁用后更新装不上"),
    "windefend": (LEVEL_CRIT, "Microsoft Defender 防病毒：禁用后无实时防护"),
    "securityhealthservice": (LEVEL_CRIT, "安全中心：禁用后安全状态显示异常"),
    "wscsvc": (LEVEL_CRIT, "安全中心服务：禁用后安全中心不工作"),
    "waasmedicsvc": (LEVEL_CRIT, "Defender 修复服务：系统会把它改回来，别动"),
    "tcpip": (LEVEL_CRIT, "TCP/IP 协议驱动：禁用后直接断网"),
    "afd": (LEVEL_CRIT, "网络套接字驱动：禁用后所有联网程序失败"),
    "netbt": (LEVEL_CRIT, "NetBIOS：禁用后局域网老协议不可用"),
    "mup": (LEVEL_CRIT, "网络重定向器：禁用后访问不了网络路径"),
    "disk": (LEVEL_CRIT, "磁盘驱动：禁用后系统起不来"),
    "ntfs": (LEVEL_CRIT, "NTFS 文件系统驱动：禁用后系统起不来"),
    "partmgr": (LEVEL_CRIT, "分区管理：禁用后磁盘异常"),
    "volmgr": (LEVEL_CRIT, "卷管理：禁用后磁盘/启动异常"),

    # ================= 慎关（有后果） =================
    "wuauserv": (LEVEL_CARE, "Windows 更新：禁用后收不到安全更新"),
    "bits": (LEVEL_CARE, "后台传输：禁用后下载/更新传输受影响"),
    "spooler": (LEVEL_CARE, "打印后台：不用打印机可关，关了不能打印"),
    "wsearch": (LEVEL_CARE, "搜索索引：关后开始菜单/资源管理器搜索变慢"),
    "sysmain": (LEVEL_CARE, "超级预读：SSD 上收益有限，关了影响不大"),
    "tabletinputservice": (LEVEL_CARE, "触摸/手写笔：关了触摸与手写输入不可用"),
    "seclogon": (LEVEL_CARE, "二级登录：关了部分「以其他用户运行」会失败"),
    "sppsvc": (LEVEL_CARE, "软件保护：激活/许可证校验相关"),
    "lanmanserver": (LEVEL_CARE, "文件共享服务：关了别人访问不了你的共享"),
    "pcasvc": (LEVEL_CARE, "程序兼容性助手：关了兼容性提示与自动修复"),
    "wdiservicehost": (LEVEL_CARE, "Windows 诊断：关了部分疑难排查不可用"),
    "wdisystemhost": (LEVEL_CARE, "Windows 诊断：关了部分疑难排查不可用"),
    "winhttpautoproxysvc": (LEVEL_CARE, "自动代理发现（WPAD）：企业/校园网可能用到"),
    "w32time": (LEVEL_CARE, "时间同步：关了系统时间可能慢慢跑偏"),
    "swprv": (LEVEL_CARE, "卷影复制（系统还原/备份）：关了还原点功能受影响"),
    "vss": (LEVEL_CARE, "卷影复制：关了系统还原/备份快照失效"),
    "trkwks": (LEVEL_CARE, "链接跟踪：关了快捷方式移动后可能失效"),
    "umbus": (LEVEL_CARE, "用户模式总线：部分设备/外设依赖"),
    "diagtrack": (LEVEL_CARE, "遥测数据上传：关了不收集诊断数据，个别预览功能受影响"),
    "dmwappushservice": (LEVEL_CARE, "设备管理推送：关了对普通用户基本无影响"),

    # ================= 可关（普通用户基本用不到） =================
    "remoteregistry": (LEVEL_OK, "远程注册表：本机用不到，关了更安全"),
    "fax": (LEVEL_OK, "传真：没有传真机就用不到"),
    "wmpnetworksvc": (LEVEL_OK, "媒体共享：不用 WMP 共享可关"),
    "xblauthmanager": (LEVEL_OK, "Xbox 登录：不玩 Xbox 游戏可关"),
    "xblgamesave": (LEVEL_OK, "Xbox 云存档：不玩 Xbox 游戏可关"),
    "xboxgipsvc": (LEVEL_OK, "Xbox 手柄支持：不用 Xbox 手柄可关"),
    "xboxnetapisvc": (LEVEL_OK, "Xbox 网络：不玩 Xbox 游戏可关"),
    "retaildemo": (LEVEL_OK, "零售演示模式：只有商店样机用"),
    "mapsbroker": (LEVEL_OK, "离线地图：不用自带地图可关"),
    "lfsvc": (LEVEL_OK, "定位服务：不用定位可关"),
    "scardsvr": (LEVEL_OK, "智能卡：不用智能卡/读卡器可关"),
    "wpcmonSvc": (LEVEL_OK, "家庭安全：不用家长控制可关"),
    "wisvc": (LEVEL_OK, "Windows 预览体验：不参加 Insider 可关"),
    "ssdpsrv": (LEVEL_OK, "SSDP 发现：不用 DLNA 媒体共享可关"),
    "upnphost": (LEVEL_OK, "UPnP 设备主机：不用即插即用共享可关"),
    "fdrespub": (LEVEL_OK, "功能发现资源发布：不用网络发现可关"),
    "fdphost": (LEVEL_OK, "功能发现主机：不用网络发现可关"),
    "wcncsvc": (LEVEL_OK, "无线网络配置：不用 WPS 一键连可关"),
    "wwansvc": (LEVEL_OK, "移动宽带：不用 4G/5G 上网卡可关"),
    "cdpsvc": (LEVEL_OK, "连接设备平台：关了少量设备联动功能不可用"),
    "dusmsvc": (LEVEL_OK, "数据使用量统计：关了不影响上网"),
    "printnotify": (LEVEL_OK, "打印通知：不打印可关"),
    "edgeupdate": (LEVEL_OK, "Microsoft Edge 更新：不影响 Edge 使用"),
    "edgeupdatem": (LEVEL_OK, "Microsoft Edge 更新（机器级）：不影响 Edge 使用"),
    "gupdate": (LEVEL_OK, "Google 更新：不影响 Chrome 使用"),
    "gupdatem": (LEVEL_OK, "Google 更新（机器级）：不影响 Chrome 使用"),
    "werc-service": (LEVEL_OK, "错误报告补充：不影响系统使用"),
    "wersvc": (LEVEL_CARE, "Windows 错误报告：关了程序崩溃不上报（一般无影响）"),
    "sens": (LEVEL_CARE, "系统事件通知：关了部分通知/安全功能异常"),
    "shellhwdetection": (LEVEL_CARE, "硬件自动播放：关了插入设备不弹自动播放"),
    "websclient": (LEVEL_OK, "Web 客户端：不用 WebDAV 可关"),
}


def level_of(name):
    """查服务安全等级 → (等级, 一句话后果)。

    不在库里返回 ("未知", "")（不猜，不默认标成可关）。
    """
    key = (name or "").strip().lower()
    return LEVELS.get(key, (LEVEL_UNKNOWN, ""))


# ---------------- 启动项安全等级（R08 补） ----------------
# 启动项没有服务名，按 名称 / 发布者 关键词匹配（顺序匹配，先命中先得）。
# 只读，不参与任何启用 / 禁用判定。
_STARTUP_RULES = (
    # 别碰：安全 / 反作弊 / 驱动外设
    (("defender", "securityhealth", "antivirus", "火绒", "360安全", "360tray", "杀毒",
      "安全卫士", "vanguard", "easyanti", "anticheat", "反作弊"),
     LEVEL_CRIT, "安全 / 反作弊组件：关闭会影响防护或导致游戏无法启动"),
    (("realtek", "nvidia", "amd", "synaptics", "elan", "logitech", "razer",
      "steelseries", "hips", "驱动"),
     LEVEL_CRIT, "驱动 / 外设组件：关闭可能导致硬件功能失效"),
    # 慎关：系统 / 输入法 / 通讯办公 / 游戏平台 / 云盘
    (("windows", "microsoft", "onedrive"),
     LEVEL_CARE, "系统 / 微软组件：关之前确认用途"),
    (("输入法", "sogou", "qqpinyin", "ime", "weasel", "rime"),
     LEVEL_CARE, "输入法：关闭后需要手动启动才能打字"),
    (("wechat", "weixin", "微信", "qq", "钉钉", "dingtalk", "feishu", "lark",
      "wemeet", "腾讯会议"),
     LEVEL_CARE, "通讯 / 办公软件：关掉就不会开机自启"),
    (("steam", "epic", "wegame", "battle.net", "gog", "ubisoft", "origin"),
     LEVEL_CARE, "游戏平台：不常玩可关"),
    (("office", "wps", "acrobat", "adobe"),
     LEVEL_CARE, "办公 / 设计软件：关掉仅不自启"),
    (("cloud", "drive", "网盘", "baidunetdisk", "aliyundrive", "quark", "dropbox"),
     LEVEL_CARE, "云盘同步：关掉不会自动同步"),
    # 可关：更新器 / 助手 / 推广类
    (("update", "updater", "更新", "升级", "assistant", "助手", "helper"),
     LEVEL_OK, "更新 / 助手类：关掉通常只影响自动更新或检测"),
)


def startup_level(name, publisher=""):
    """启动项安全等级（R08 补）：按 名称 / 发布者 关键词匹配只读知识库。

    返回 (等级, 一句话后果)；不在库里的 → ("未知", "不在知识库（按用途自行判断）")。
    """
    s = ((name or "") + " " + (publisher or "")).lower()
    for words, lv, note in _STARTUP_RULES:
        if any(w in s for w in words):
            return lv, note
    return LEVEL_UNKNOWN, "不在知识库（按用途自行判断）"
