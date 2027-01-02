# -*- coding: utf-8 -*-
"""net 只读查询。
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
    DATA_ROOT,
    _CHILD_SEM,
    run,
    _PS_PREFIX,
    ps,
    PDH_FMT_COUNTERVALUE,
    _PDH_FMT_DOUBLE,
    _pdh,
)


_NET_ADAPTERS_FAIL_TTL = 5.0     # 网卡信息查询失败后的退避时间


DNS_SERVERS = {
    # 数据源：用户提供的 DnsList.json（DnsTools），已按运营商/厂商分类
    "domestic": [
        {"name": "114 DNS", "ip": "114.114.114.114"},
        {"name": "114 DNS", "ip": "114.114.115.115"},
        {"name": "阿里 AliDNS", "ip": "223.5.5.5"},
        {"name": "阿里 AliDNS", "ip": "223.6.6.6"},
        {"name": "百度 BaiduDNS", "ip": "180.76.76.76"},
        {"name": "DNSPod DNS+", "ip": "119.29.29.29"},
        {"name": "DNSPod DNS+", "ip": "182.254.116.116"},
        {"name": "CNNIC SDNS", "ip": "1.2.4.8"},
        {"name": "CNNIC SDNS", "ip": "210.2.4.8"},
        {"name": "oneDNS", "ip": "117.50.11.11"},
        {"name": "oneDNS", "ip": "117.50.22.22"},
        {"name": "DNS派 电信/移动/铁通", "ip": "101.226.4.6"},
        {"name": "DNS派 电信/移动/铁通", "ip": "218.30.118.6"},
        {"name": "DNS派 联通", "ip": "123.125.81.6"},
        {"name": "DNS派 联通", "ip": "140.207.198.6"},
        {"name": "安徽电信 DNS", "ip": "61.132.163.68"},
        {"name": "安徽电信 DNS", "ip": "202.102.213.68"},
        {"name": "北京电信 DNS", "ip": "219.141.136.10"},
        {"name": "北京电信 DNS", "ip": "219.141.140.10"},
        {"name": "重庆电信 DNS", "ip": "61.128.192.68"},
        {"name": "重庆电信 DNS", "ip": "61.128.128.68"},
        {"name": "福建电信 DNS", "ip": "218.85.152.99"},
        {"name": "福建电信 DNS", "ip": "218.85.157.99"},
        {"name": "甘肃电信 DNS", "ip": "202.100.64.68"},
        {"name": "甘肃电信 DNS", "ip": "61.178.0.93"},
        {"name": "广东电信 DNS", "ip": "202.96.128.86"},
        {"name": "广东电信 DNS", "ip": "202.96.128.166"},
        {"name": "广东电信 DNS", "ip": "202.96.134.33"},
        {"name": "广东电信 DNS", "ip": "202.96.128.68"},
        {"name": "广西电信 DNS", "ip": "202.103.225.68"},
        {"name": "广西电信 DNS", "ip": "202.103.224.68"},
        {"name": "贵州电信 DNS", "ip": "202.98.192.67"},
        {"name": "贵州电信 DNS", "ip": "202.98.198.167"},
        {"name": "河南电信 DNS", "ip": "222.88.88.88"},
        {"name": "河南电信 DNS", "ip": "222.85.85.85"},
        {"name": "黑龙江电信 DNS", "ip": "219.147.198.230"},
        {"name": "黑龙江电信 DNS", "ip": "219.147.198.242"},
        {"name": "湖北电信 DNS", "ip": "202.103.24.68"},
        {"name": "湖北电信 DNS", "ip": "202.103.0.68"},
        {"name": "湖南电信 DNS", "ip": "222.246.129.80"},
        {"name": "湖南电信 DNS", "ip": "59.51.78.211"},
        {"name": "江苏电信 DNS", "ip": "218.2.2.2"},
        {"name": "江苏电信 DNS", "ip": "218.4.4.4"},
        {"name": "江苏电信 DNS", "ip": "61.147.37.1"},
        {"name": "江苏电信 DNS", "ip": "218.2.135.1"},
        {"name": "江西电信 DNS", "ip": "202.101.224.69"},
        {"name": "江西电信 DNS", "ip": "202.101.226.68"},
        {"name": "内蒙古电信 DNS", "ip": "219.148.162.31"},
        {"name": "内蒙古电信 DNS", "ip": "222.74.39.50"},
        {"name": "山东电信 DNS", "ip": "219.146.1.66"},
        {"name": "山东电信 DNS", "ip": "219.147.1.66"},
        {"name": "陕西电信 DNS", "ip": "218.30.19.40"},
        {"name": "陕西电信 DNS", "ip": "61.134.1.4"},
        {"name": "上海电信 DNS", "ip": "202.96.209.133"},
        {"name": "上海电信 DNS", "ip": "116.228.111.118"},
        {"name": "上海电信 DNS", "ip": "202.96.209.5"},
        {"name": "上海电信 DNS", "ip": "108.168.255.118"},
        {"name": "四川电信 DNS", "ip": "61.139.2.69"},
        {"name": "四川电信 DNS", "ip": "218.6.200.139"},
        {"name": "天津电信 DNS", "ip": "219.150.32.132"},
        {"name": "天津电信 DNS", "ip": "219.146.0.132"},
        {"name": "云南电信 DNS", "ip": "222.172.200.68"},
        {"name": "云南电信 DNS", "ip": "61.166.150.123"},
        {"name": "浙江电信 DNS", "ip": "202.101.172.35"},
        {"name": "浙江电信 DNS", "ip": "61.153.177.196"},
        {"name": "浙江电信 DNS", "ip": "61.153.81.75"},
        {"name": "浙江电信 DNS", "ip": "60.191.244.5"},
        {"name": "北京联通 DNS", "ip": "123.123.123.123"},
        {"name": "北京联通 DNS", "ip": "123.123.123.124"},
        {"name": "北京联通 DNS", "ip": "202.106.0.20"},
        {"name": "北京联通 DNS", "ip": "202.106.195.68"},
        {"name": "重庆联通 DNS", "ip": "221.5.203.98"},
        {"name": "重庆联通 DNS", "ip": "221.7.92.98"},
        {"name": "广东联通 DNS", "ip": "210.21.196.6"},
        {"name": "广东联通 DNS", "ip": "221.5.88.88"},
        {"name": "河北联通 DNS", "ip": "202.99.160.68"},
        {"name": "河北联通 DNS", "ip": "202.99.166.4"},
        {"name": "河南联通 DNS", "ip": "202.102.224.68"},
        {"name": "河南联通 DNS", "ip": "202.102.227.68"},
        {"name": "黑龙江联通 DNS", "ip": "202.97.224.69"},
        {"name": "黑龙江联通 DNS", "ip": "202.97.224.68"},
        {"name": "吉林联通 DNS", "ip": "202.98.0.68"},
        {"name": "吉林联通 DNS", "ip": "202.98.5.68"},
        {"name": "江苏联通 DNS", "ip": "221.6.4.66"},
        {"name": "江苏联通 DNS", "ip": "221.6.4.67"},
        {"name": "内蒙古联通 DNS", "ip": "202.99.224.68"},
        {"name": "内蒙古联通 DNS", "ip": "202.99.224.8"},
        {"name": "山东联通 DNS", "ip": "202.102.128.68"},
        {"name": "山东联通 DNS", "ip": "202.102.152.3"},
        {"name": "山东联通 DNS", "ip": "202.102.134.68"},
        {"name": "山东联通 DNS", "ip": "202.102.154.3"},
        {"name": "山西联通 DNS", "ip": "202.99.192.66"},
        {"name": "山西联通 DNS", "ip": "202.99.192.68"},
        {"name": "陕西联通 DNS", "ip": "221.11.1.67"},
        {"name": "陕西联通 DNS", "ip": "221.11.1.68"},
        {"name": "上海联通 DNS", "ip": "210.22.70.3"},
        {"name": "四川联通 DNS", "ip": "119.6.6.6"},
        {"name": "四川联通 DNS", "ip": "124.161.87.155"},
        {"name": "天津联通 DNS", "ip": "202.99.104.68"},
        {"name": "天津联通 DNS", "ip": "202.99.96.68"},
        {"name": "浙江联通 DNS", "ip": "221.12.1.227"},
        {"name": "浙江联通 DNS", "ip": "221.12.33.227"},
        {"name": "辽宁联通 DNS", "ip": "202.96.69.38"},
        {"name": "辽宁联通 DNS", "ip": "202.96.64.68"},
        {"name": "江苏移动 DNS", "ip": "221.131.143.69"},
        {"name": "江苏移动 DNS", "ip": "112.4.0.55"},
        {"name": "安徽移动 DNS", "ip": "211.138.180.2"},
        {"name": "安徽移动 DNS", "ip": "211.138.180.3"},
        {"name": "山东移动 DNS", "ip": "218.201.96.130"},
        {"name": "山东移动 DNS", "ip": "211.137.191.26"},
        {"name": "广东移动 DNS", "ip": "221.179.38.7"},
        {"name": "广东移动 DNS", "ip": "120.196.165.7"},
        {"name": "广东移动 DNS", "ip": "211.136.192.6"},
        {"name": "广东移动 DNS", "ip": "120.196.165.24"},
    ],
    "foreign": [
        {"name": "Google DNS", "ip": "8.8.8.8"},
        {"name": "Google DNS", "ip": "8.8.4.4"},
        {"name": "IBM Quad9", "ip": "9.9.9.9"},
        {"name": "OpenDNS", "ip": "208.67.222.222"},
        {"name": "OpenDNS", "ip": "208.67.220.220"},
        {"name": "V2EX DNS", "ip": "199.91.73.222"},
        {"name": "V2EX DNS", "ip": "178.79.131.110"},
    ],
}


DNS_V6_SERVERS = [
    {"name": "阿里 IPv6 DNS", "ip": "2400:3200::1"},
    {"name": "阿里 IPv6 DNS", "ip": "2400:3200:baba::1"},
    {"name": "腾讯 DNSPod IPv6", "ip": "2402:4e00::"},
    {"name": "百度 IPv6 DNS", "ip": "2400:da00::6666"},
    {"name": "中国电信 IPv6 DNS", "ip": "240e:4c:4008::1"},
    {"name": "中国电信 IPv6 DNS", "ip": "240e:4c:4808::1"},
    {"name": "中国联通 IPv6 DNS", "ip": "2408:8899::8"},
    {"name": "中国联通 IPv6 DNS", "ip": "2408:8888::8"},
    {"name": "中国移动 IPv6 DNS", "ip": "2409:8088::a"},
    {"name": "下一代互联网 CNGI", "ip": "240C::6666"},
    {"name": "下一代互联网 CNGI", "ip": "240C::6644"},
    {"name": "CNNIC IPv6 DNS", "ip": "2001:dc7:1000::1"},
    {"name": "Google IPv6 DNS", "ip": "2001:4860:4860::8888"},
    {"name": "Cloudflare IPv6 DNS", "ip": "2606:4700:4700::1111"},
    {"name": "OpenDNS IPv6", "ip": "2620:0:ccc::2"},
    {"name": "Quad9 IPv6 DNS", "ip": "2620:fe::fe"},
]


# ICMP ping —— 与 DnsTools 一致的测速口径
#
# 而不是起 `ping.exe` 进程：对上百台服务器测速时，进程创建开销会让整体慢到不可用
# （每台 0.5~2s）。原生 ICMP 单次往返只需毫秒级，普通用户即可发送，无需管理员。
_ICMP = {"ready": False}


def _icmp_init():
    """惰性初始化 ctypes 签名。不设 argtypes 在 64 位下会指针截断而崩溃。"""
    if _ICMP.get("ready"):
        return _ICMP
    try:
        import ctypes
        import ctypes.wintypes as wt

        class IPO(ctypes.Structure):
            _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte),
                        ("Flags", ctypes.c_ubyte), ("OptionsSize", ctypes.c_ubyte),
                        ("OptionsData", ctypes.c_void_p)]

        class REPLY(ctypes.Structure):
            _fields_ = [("Address", wt.ULONG), ("Status", wt.ULONG),
                        ("RoundTripTime", wt.ULONG), ("DataSize", wt.USHORT),
                        ("Reserved", wt.USHORT), ("Data", ctypes.c_void_p),
                        ("Options", IPO)]

        ip = ctypes.windll.iphlpapi
        ip.IcmpCreateFile.restype = ctypes.c_void_p
        ip.IcmpSendEcho.argtypes = [ctypes.c_void_p, wt.ULONG, ctypes.c_void_p,
                                    wt.USHORT, ctypes.c_void_p, ctypes.c_void_p,
                                    wt.DWORD, wt.DWORD]
        ip.IcmpSendEcho.restype = wt.DWORD
        ip.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
        ws = ctypes.windll.ws2_32
        ws.inet_addr.argtypes = [ctypes.c_char_p]
        ws.inet_addr.restype = wt.ULONG
        _ICMP.update(ready=True, ctypes=ctypes, ip=ip, ws=ws, REPLY=REPLY)
    except Exception:
        _ICMP["ready"] = False
    return _ICMP


def _icmp_ping_v4(ip_str, timeout_ms=1000, tries=2):
    """IPv4 ICMP Echo，返回最小往返毫秒（int）；不通返回 None。"""
    st = _icmp_init()
    if not st.get("ready"):
        return None
    try:
        ctypes = st["ctypes"]
        dst = st["ws"].inet_addr(ip_str.encode("ascii"))
        if dst == 0xFFFFFFFF:                 # INADDR_NONE：不是合法 IPv4
            return None
        h = st["ip"].IcmpCreateFile()
        if not h or h == ctypes.c_void_p(-1).value:
            return None
        try:
            payload = b"WinToolboxPing01" * 3             # 45 字节
            rsz = ctypes.sizeof(st["REPLY"]) + len(payload) + 8
            buf = ctypes.create_string_buffer(rsz)
            best = None
            for _ in range(max(1, tries)):
                n = st["ip"].IcmpSendEcho(h, dst, payload, len(payload), None,
                                          buf, rsz, timeout_ms)
                if not n:
                    break                     # 超时：本次无应答
                rep = ctypes.cast(buf, ctypes.POINTER(st["REPLY"])).contents
                if rep.Status == 0:           # IP_SUCCESS
                    ms = float(rep.RoundTripTime)
                    if best is None or ms < best:
                        best = ms
            return int(round(best)) if best is not None else None
        finally:
            st["ip"].IcmpCloseHandle(h)
    except Exception:
        return None


def ping_ms(ip_str, timeout_ms=1000, tries=2):
    """DNS 测速的延迟口径：IPv4 走原生 ICMP；IPv6 退回系统 `ping -6` 一次。"""
    ip_str = (ip_str or "").strip()
    if not ip_str:
        return None
    if ":" in ip_str:                          # IPv6：原生路径不支持，退回 ping.exe
        try:
            r = ping_host(ip_str, count=1)
            return int(r["avg"]) if r.get("ok") and r.get("avg") is not None else None
        except Exception:
            return None
    return _icmp_ping_v4(ip_str, timeout_ms, tries)


def _icmp_ping_series(ip_str, count=12, timeout_ms=800, interval_ms=25):
    """连续 ICMP 采样，返回每次往返毫秒（丢包位置为 None）。
    """
    st = _icmp_init()
    if not st.get("ready"):
        return []
    out = []
    try:
        ctypes = st["ctypes"]
        dst = st["ws"].inet_addr(ip_str.encode("ascii"))
        if dst == 0xFFFFFFFF:                     # INADDR_NONE：不是合法 IPv4
            return []
        h = st["ip"].IcmpCreateFile()
        if not h or h == ctypes.c_void_p(-1).value:
            return []
        try:
            payload = b"WinToolboxQuality" * 2    # 34 字节，够大不被当异常小包
            rsz = ctypes.sizeof(st["REPLY"]) + len(payload) + 8
            buf = ctypes.create_string_buffer(rsz)
            for i in range(max(1, count)):
                if i and interval_ms:
                    time.sleep(interval_ms / 1000.0)
                n = st["ip"].IcmpSendEcho(h, dst, payload, len(payload), None,
                                          buf, rsz, timeout_ms)
                if not n:
                    out.append(None)              # 超时 = 丢包
                    continue
                rep = ctypes.cast(buf, ctypes.POINTER(st["REPLY"])).contents
                out.append(float(rep.RoundTripTime) if rep.Status == 0 else None)
        finally:
            st["ip"].IcmpCloseHandle(h)
    except Exception:
        return out
    return out


def _quality_stat(rtts):
    """把采样序列算成 sent/recv/loss/min/avg/max/jitter/grade。"""
    sent = len(rtts)
    got = [x for x in rtts if x is not None]
    recv = len(got)
    d = {"sent": sent, "recv": recv,
         "loss": (round((sent - recv) * 100.0 / sent, 1) if sent else None),
         "min": None, "avg": None, "max": None, "jitter": None, "grade": "无数据"}
    if got:
        d["min"] = round(min(got), 1)
        d["avg"] = round(sum(got) / len(got), 1)
        d["max"] = round(max(got), 1)
        if len(got) >= 2:
            d["jitter"] = round(sum(abs(got[i] - got[i - 1])
                                    for i in range(1, len(got))) / (len(got) - 1), 1)
    loss, jit, avg = d["loss"], d["jitter"], d["avg"]
    if loss is None:
        d["grade"] = "无数据"
    elif loss >= 20:
        d["grade"] = "差"
    elif loss > 0:
        d["grade"] = "一般"          # 只要丢包就上不了「良好」，哪怕只丢 1 个
    elif jit is not None and jit > 50:
        d["grade"] = "一般"          # 不丢包但抖得厉害：语音/网游会顿
    elif avg is not None and avg > 100:
        d["grade"] = "一般"
    elif avg is not None and avg <= 50 and (jit is None or jit <= 10):
        d["grade"] = "优秀"
    else:
        d["grade"] = "良好"
    return d


def net_gateway():
    """默认网关 IPv4（0.0.0.0/0 的下一跳）。读不到返回 ""。"""
    try:
        rc, out = ps("Get-NetRoute -DestinationPrefix '0.0.0.0/0' "
                     "-ErrorAction SilentlyContinue | "
                     "Sort-Object RouteMetric | "
                     "Select-Object -First 1 -ExpandProperty NextHop", timeout=15)
        for line in (out or "").splitlines():
            s = line.strip()
            if s and s[0].isdigit() and s.count(".") == 3:
                return s
    except Exception:
        pass
    try:
        rc, out = run(["route", "print", "-4"], timeout=10)
        for line in (out or "").splitlines():
            p = line.split()
            if len(p) >= 3 and p[0] == "0.0.0.0" and p[1] == "0.0.0.0":
                return p[2]
    except Exception:
        pass
    return ""


# 质量检测目标：网关（看本地这一段）+ 两个公共 DNS（看外网这一段）。
# 故意不用「ping 网站域名」——那要先解析，会把 DNS 问题混进延迟里。
QUALITY_TARGETS = (("gateway", "本机网关", ""),
                   ("ali", "阿里 DNS 223.5.5.5", "223.5.5.5"),
                   ("cn", "114 DNS 114.114.114.114", "114.114.114.114"))


def net_quality(count=12, timeout_ms=800, on_each=None):
    """丢包 / 延迟 / 抖动分段测量：网关 vs 公网，判断问题出在哪一段。
    """
    gw = net_gateway()
    rows = []
    for key, name, ip in QUALITY_TARGETS:
        host = ip or gw
        st = {"sent": 0, "recv": 0, "loss": None, "min": None, "avg": None,
              "max": None, "jitter": None, "grade": "无数据"}
        if host:
            st = _quality_stat(_icmp_ping_series(host, count, timeout_ms))
        st["key"], st["name"], st["host"] = key, name, host
        rows.append(st)
        if on_each is not None:
            try:
                on_each(st)
            except Exception:
                pass                  # 回调只是画进度，炸了不该影响测量
    g = next((r for r in rows if r["key"] == "gateway"), None)
    pubs = [r for r in rows if r["key"] != "gateway" and r["recv"]]
    best = min(pubs, key=lambda r: (r["loss"] or 0, r["avg"] or 999)) if pubs else None
    if g is None or not g.get("host"):
        verdict = "读不到默认网关"
        advice = "可能当前没有联网；先确认网络已连接再测。"
    elif not g["recv"]:
        verdict = "本机连网关都不通"
        advice = "先查网线/WiFi 是否连上、路由器是否正常 —— 这一段不通，外网必然也不通。"
    elif (g["loss"] or 0) > 2:
        verdict = "本机到路由器就在丢包（%.1f%%）" % g["loss"]
        advice = ("问题在本地这一段：WiFi 信号弱/干扰、网线接触不良，或路由器负载过高。"
                  "建议靠近路由器、改用网线，或重启路由器后再测。")
    elif best is not None and (best["loss"] or 0) > 2:
        verdict = "路由器正常，外网有丢包（%.1f%%）" % best["loss"]
        advice = ("本地网络没问题，是运营商链路或上游节点抖动。"
                  "换个时间再测；若长期如此，联系宽带客服。")
    elif best is not None and (best["jitter"] or 0) > 50:
        verdict = "不丢包但抖动大（%.0f ms）" % best["jitter"]
        advice = "下载/看视频影响不大，但语音、网游会顿；多为无线干扰或链路拥塞。"
    elif best is not None and (best["avg"] or 0) > 100:
        verdict = "延迟偏高（平均 %.0f ms）" % best["avg"]
        advice = "不丢包但链路绕远/拥塞，对实时性要求高的应用会感觉到卡。"
    elif best is not None:
        verdict = "网络质量良好（平均 %.0f ms，抖动 %.0f ms）" % (
            best["avg"] or 0, best["jitter"] or 0)
        advice = "丢包 0%，延迟稳定，无需处理。"
    else:
        verdict = "外网目标全部不通"
        advice = "网关通但公网不通：可能是 DNS/防火墙/代理设置问题，先试「刷新 DNS 缓存」。"
    return {"gateway": gw, "rows": rows, "verdict": verdict, "advice": advice,
            "count": count}


def _nq_path():
    return os.path.join(DATA_ROOT, "net_quality.json")


def net_quality_history(append=None, keep=288):
    """网络质量历史：最近 24 小时（10 分钟一条 = 144 条，留一倍余量）。
    """
    path = _nq_path()
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
        if not isinstance(rows, list):
            rows = []
    except (OSError, ValueError):
        rows = []                     # 刻意静默：历史坏了就当没有，不影响采样
    rows = [r for r in rows if isinstance(r, dict)]
    if append:
        rows.append(append)
        rows = rows[-keep:]
        try:
            os.makedirs(DATA_ROOT, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(json.dumps(rows, ensure_ascii=False))
        except OSError:
            pass                      # 写不进去也不该让采样任务崩
    return rows


def net_quality_sample(count=6, timeout_ms=600):
    """采一次样并入库，返回这条记录（给后台定时任务和「立即记录」按钮用）。
    """
    q = net_quality(count=count, timeout_ms=timeout_ms)
    pubs = [r for r in q["rows"] if r["key"] != "gateway" and r["recv"]]
    best = min(pubs, key=lambda r: (r["loss"] or 0, r["avg"] or 999)) if pubs else None
    gw = next((r for r in q["rows"] if r["key"] == "gateway"), None)
    rec = {"ts": time.strftime("%Y-%m-%d %H:%M"),
           "loss": (best or {}).get("loss"),
           "avg": (best or {}).get("avg"),
           "jitter": (best or {}).get("jitter"),
           "grade": (best or {}).get("grade") or "无数据",
           "gw_loss": (gw or {}).get("loss")}
    net_quality_history(append=rec)
    return rec


def net_quality_summary(rows=None, last=12):
    """历史摘要：最近 N 条 + 24 小时聚合（给界面直接显示）。"""
    rows = net_quality_history() if rows is None else rows
    tail = rows[-max(1, last):]
    losses = [r.get("loss") for r in rows if isinstance(r.get("loss"), (int, float))]
    avgs = [r.get("avg") for r in rows if isinstance(r.get("avg"), (int, float))]
    jits = [r.get("jitter") for r in rows if isinstance(r.get("jitter"), (int, float))]
    bad = [r for r in tail if isinstance(r.get("loss"), (int, float)) and r["loss"] > 2]
    return {"tail": tail, "n": len(rows),
            "avg_loss": (round(sum(losses) / len(losses), 1) if losses else None),
            "worst_loss": (max(losses) if losses else None),
            "avg_ms": (round(sum(avgs) / len(avgs), 1) if avgs else None),
            "avg_jitter": (round(sum(jits) / len(jits), 1) if jits else None),
            "bad_n": len(bad),
            "verdict": ("最近 %d 次里 %d 次丢包 >2%% —— 网络不稳" % (len(tail), len(bad))
                        if bad else
                        ("最近 %d 次都没丢包，链路稳定" % len(tail) if tail
                         else "还没有记录（后台每 10 分钟自动采样一次）"))}


def net_longtest_stats(samples):
    """网络长测统计：samples = [ms | None, ...]（None = 丢包）。
    复用 _quality_stat（丢包 / 平均 / 最大 / 抖动 / 评级）+ 补 P95 + 中文结论。"""
    rtts = list(samples or [])
    st = _quality_stat(rtts)
    ok = sorted(x for x in rtts if x is not None)
    st["p95"] = (round(ok[min(len(ok) - 1, int(len(ok) * 0.95))], 1)
                 if ok else None)
    loss, jit, avg, p95 = st["loss"], st["jitter"], st["avg"], st["p95"]
    if loss is None:
        verdict, advice = "还没开始", "点「开始长测」后每秒记录一次，跑满时长出结论。"
    elif st["recv"] == 0:
        verdict = "全程丢包（%d 次都没回来）" % st["sent"]
        advice = "目标不可达或本机没联网；先确认能上网再测。"
    elif loss > 5:
        verdict = "丢包 %.1f%% —— 链路不稳定" % loss
        advice = "丢包超过 5%：先查本地 WiFi / 网线，再联系宽带；网游 / 语音会明显卡。"
    elif loss > 0:
        verdict = "轻微丢包 %.1f%%" % loss
        advice = "偶尔丢包：多为 WiFi 干扰或路由拥塞；对实时应用有影响但可接受。"
    elif jit is not None and jit > 50:
        verdict = "不丢包但抖动偏大（%.0f ms）" % jit
        advice = "延迟忽高忽低：下载 / 视频没问题，实时游戏会顿。"
    elif avg is not None and avg > 100:
        verdict = "延迟偏高（平均 %.0f ms）" % avg
        advice = "链路绕远或拥塞；对实时性要求高的应用会感觉到卡。"
    else:
        verdict = ("网络稳定（平均 %.0f ms，P95 %.0f ms，抖动 %.0f ms）"
                   % (avg or 0, p95 or 0, jit or 0))
        advice = "丢包低、延迟稳定，无需处理。"
    st["verdict"], st["advice"] = verdict, advice
    return st


def _proc_names():
    """PID → 进程名（一次 tasklist 拿全，别一条连接查一次）。"""
    out = {}
    try:
        rc, txt = run(["tasklist", "/FO", "CSV", "/NH"], timeout=25)
        for line in (txt or "").splitlines():
            parts = [x.strip('"') for x in line.split('","')]
            if len(parts) < 2:
                continue
            pid = parts[1].strip('"').strip()
            if pid.isdigit():
                out[int(pid)] = parts[0].strip('"').strip()
    except Exception:
        pass                      # 刻意静默：拿不到进程名就只显示 PID
    return out


def net_connections():
    """当前 TCP/UDP 连接与端口占用（`netstat -ano` + `tasklist` 反查进程名）。
    """
    rows = []
    try:
        rc, txt = run(["netstat", "-ano"], timeout=30)
    except Exception as e:
        return {"rows": [], "error": "netstat 执行失败：%s" % (str(e)[:80] or "未知")}
    names = None                     # 懒加载：只有真的有连接才去查进程名
    for line in (txt or "").splitlines():
        s = line.strip()
        if not s or s[0] not in "TU":
            continue
        p = s.split()
        if len(p) < 4:
            continue
        proto = p[0]
        if proto not in ("TCP", "UDP"):
            continue
        loc, rem = p[1], p[2]
        if proto == "TCP" and len(p) >= 5:
            state, pid_s = p[3], p[4]
        else:                        # UDP 没有状态列
            state, pid_s = "—", p[3]
        if not pid_s.isdigit():
            continue

        def _split(addr):
            # IPv6 形如 [::1]:135 或 [::]:135
            if addr.startswith("["):
                h, _, pt = addr.rpartition("]:")
                return h.lstrip("["), pt
            h, _, pt = addr.rpartition(":")
            return h, pt

        lh, lp = _split(loc)
        rh, rp = _split(rem)
        if names is None:
            names = _proc_names()     # 第一次命中才查，省一次子进程
        rows.append({"proto": proto, "lhost": lh, "lport": lp,
                     "rhost": rh, "rport": rp, "state": state,
                     "pid": int(pid_s), "proc": names.get(int(pid_s), "")})
    # 监听态在前（用户多数是来找「谁占着这个端口」），同状态按端口号排
    rows.sort(key=lambda x: (0 if x["state"] == "LISTENING" else 1,
                             int(x["lport"]) if x["lport"].isdigit() else 0,
                             x["proc"].lower()))
    return {"rows": rows, "error": ""}


def net_port_owner(port):
    """谁占着这个端口（TCP+UDP 都查）。没有则返回空列表。"""
    p = str(port or "").strip()
    if not p.isdigit():
        return []
    return [r for r in net_connections().get("rows") or [] if r.get("lport") == p]


def _dns_probe(ip, domain, timeout=1.5, measured=3, comm=False):
    """单个 DNS 的延迟探测（参照 DnsTools / trust-dns-resolver 的做法）。
      任何真实解析器都必须向上游递归，拿到的才是该服务器与根/权威链路的真实耗时；取最小。

    """
    fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
    try:
        sock = socket.socket(fam, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        sock.connect((ip, 53))
    except Exception:
        return {"ok": False, "ms": None, "answer": None}

    import time as _t

    def q(name):
        """发一次查询，返回 (data, ms)；失败返回 (None, None)。"""
        try:
            qname = b"".join(bytes([len(label)]) + label.encode("utf-8")
                             for label in name.split(".")) + b"\x00"
            req = struct.pack(">HHHHHH", random.randint(0, 0xFFFF), 0x0100,
                              1, 0, 0, 0) + qname + struct.pack(">HH", 1, 1)
            t0 = _t.perf_counter()
            sock.send(req)
            data, _ = sock.recvfrom(512)
            return data, (_t.perf_counter() - t0) * 1000.0
        except Exception:
            return None, None

    def parse(data):
        try:
            flags = struct.unpack_from(">H", data, 2)[0]
            ancount = struct.unpack_from(">H", data, 6)[0]
            if (flags & 0x0F) == 0 and ancount > 0:
                return _dns_parse_answer(data, domain)
        except Exception:
            pass
        return None

    answer = None
    # 1) 普通域名查询：验证可用 + 解析结果；comm 模式下它本身就是最终结果
    comm_best = None
    rounds = max(1, measured) if comm else 1
    for _ in range(rounds):
        data, ms = q(domain)
        if data is not None:
            if answer is None:
                answer = parse(data)
            if ms is not None and (comm_best is None or ms < comm_best):
                comm_best = ms
    if comm:
        try:
            sock.close()
        except Exception:
            pass
        return {"ok": comm_best is not None,
                "ms": int(round(comm_best)) if comm_best is not None else None,
                "answer": answer}

    # 2) 随机子域名强制递归，测真实解析往返
    best = None
    last = None
    for _ in range(measured):
        rnd = "%012x.%s" % (random.getrandbits(48), domain)
        data, ms = q(rnd)
        last = data
        if data is not None and ms is not None and (best is None or ms < best):
            best = ms
    try:
        sock.close()
    except Exception:
        pass
    return {"ok": last is not None,
            "ms": int(round(best)) if best is not None else None,
            "answer": answer}


def _dns_parse_answer(data, domain):
    """从 DNS 响应里解析第一条 A 记录 IP（仅用于展示解析结果）。"""
    try:
        qdcount = struct.unpack_from(">H", data, 4)[0]
        ancount = struct.unpack_from(">H", data, 6)[0]
        idx = 12
        for _ in range(qdcount):
            while True:
                length = data[idx]
                if length & 0xC0 == 0xC0:
                    idx += 2
                    break
                idx += 1
                if length == 0:
                    break
                idx += length
            idx += 4
        for _ in range(ancount):
            if idx + 1 >= len(data):
                break
            while True:
                length = data[idx]
                if length & 0xC0 == 0xC0:
                    idx += 2
                    break
                idx += 1
                if length == 0:
                    break
                idx += length
            if idx + 10 > len(data):
                break
            typ, cls, ttl, rdlen = struct.unpack_from(">HHIH", data, idx)
            idx += 10
            if typ == 1 and rdlen == 4 and idx + 4 <= len(data):
                return ".".join(str(b) for b in data[idx:idx + 4])
            idx += rdlen
    except Exception:
        pass
    return None


def local_dns_servers():
    """枚举本机当前生效的 DNS 服务器（取自已启用网卡的配置），用于「本机 DNS 测速」。
    """
    import subprocess
    import re
    try:
        out = subprocess.run(
            ["ipconfig", "/all"],
            capture_output=True, text=True,
            encoding="gbk", errors="ignore",
            creationflags=0x08000000,   # CREATE_NO_WINDOW：隐藏黑窗口
        ).stdout
    except Exception:
        return []
    if not out:
        return []

    ip_re = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b")
    servers = []
    seen = set()
    cur_name = None
    cur_active = True
    in_dns = False

    def add(ip):
        if not cur_active or ip in seen:
            return
        seen.add(ip)
        label = "本机 · " + (cur_name or "未知网卡")
        servers.append({"name": label, "ip": ip})

    for raw in out.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        indented = line[:1] in (" ", "\t")
        stripped = line.strip()
        low = stripped.lower()
        # 适配器标题（行首无缩进、含「适配器」/「adapter」、以冒号结尾）
        if (not indented) and ("适配器" in stripped or "adapter" in low) and stripped.endswith(":"):
            cur_name = stripped[:-1].strip()
            cur_active = True
            in_dns = False
            continue
        # 媒体已断开 → 该适配器视为未启用
        if "媒体已断开" in stripped or "media disconnected" in low:
            cur_active = False
        # DNS 服务器行（带标签的那一行，可能本身已含 1 个 IP）
        if ("DNS 服务器" in stripped) or ("DNS Servers" in stripped):
            in_dns = True
            for ip in ip_re.findall(stripped):
                add(ip)
            continue
        # DNS 多行延续（缩进、无冒号标签、含 IP）—— ipconfig 会把多个 DNS 折行列出
        if in_dns and indented and (":" not in stripped):
            ips = ip_re.findall(stripped)
            if ips:
                for ip in ips:
                    add(ip)
            else:
                in_dns = False
            continue
        # 遇到下一个带冒号的属性，结束 DNS 延续区
        if in_dns and (":" in stripped):
            in_dns = False
    return servers


def dns_test(mode="mixed", domain="www.baidu.com", on_each=None):
    """mode: domestic / foreign / mixed / ipv6 / local.
    供界面边测边显示，不必等全部跑完。注意：回调在**线程池的工作线程**里触发，
    实现必须是线程安全的（通常只是往 queue.Queue 里 put），不要直接碰 Qt 控件。
    回调抛异常会被忽略，不影响整体结果。

    """
    if mode == "domestic":
        src = [(s, "国内") for s in DNS_SERVERS["domestic"]]
    elif mode == "foreign":
        src = [(s, "国外") for s in DNS_SERVERS["foreign"]]
    elif mode == "ipv6":
        src = [(s, "IPv6") for s in DNS_V6_SERVERS]
    elif mode == "local":
        # 本机 DNS 测速 = 本机 ↔ 各 DNS 服务器的「通信延迟」。
        # 对象：本机网卡当前配置的 DNS（标「本机在用」，便于对比"现在用的排第几"）
        #       + 内置公共 DNS（国内 / 国外）。度量走 comm=True（不含向上游递归）。
        src = [(s, "本机在用") for s in local_dns_servers()] + \
              [(s, "国内") for s in DNS_SERVERS["domestic"]] + \
              [(s, "国外") for s in DNS_SERVERS["foreign"]]
    else:
        src = [(s, "国内") for s in DNS_SERVERS["domestic"]] + \
              [(s, "国外") for s in DNS_SERVERS["foreign"]]
    out = [None] * len(src)
    # 统一成 (序号, 服务器, 分类) 三元组：并行与串行兜底共用同一入参形态，
    # 避免「嵌套拆包」写错导致并行分支静默退化为串行。
    jobs = [(i, s, cat) for i, (s, cat) in enumerate(src)]

    def work(job):
        i, s, cat = job
        ip = s["ip"]
        # 延迟口径 = **ICMP ping**（对齐 DnsTools）；同时做一次 DNS 查询拿解析结果，
        # 于是「禁 ping 但能解析」的服务器（如 114）也能被正确标注，不会被误判为不可用。
        ms = ping_ms(ip)
        d = _dns_probe(ip, domain, comm=True)
        r = {"name": s["name"], "ip": ip, "cat": cat,
             "ok": ms is not None, "ms": ms,
             "answer": d.get("answer"), "dns_ok": bool(d.get("ok"))}
        if on_each is not None:
            try:
                on_each(r)
            except Exception:
                pass          # 推送失败（如界面已关闭）不影响测试本身
        return i, r

    # 并行探测：114 个国内 DNS 串行要跑几十秒到几分钟（大量服务器不可达时每次
    # 都要等满超时）。单次探测是「独立 UDP socket + 阻塞收发」，无线程共享状态、
    # 纯 IO 等待 —— 提高并发只增加文件描述符占用，无数据竞争。
    try:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=32) as ex:
            for i, r in ex.map(work, jobs):
                out[i] = r
    except (ValueError, TypeError, AttributeError):
        # 这几类是**代码 bug**（拆包形态不匹配、字段缺失…），不是环境问题。
        # 一律上抛：绝不静默降级成串行掩盖过去 —— 旧实现就是在这里无声退化成
        # 串行，让「并行从未生效」被当成「只是有点慢」藏了很久。
        raise
    except Exception:
        # 仅环境类问题（线程/句柄不足等）才退化为串行，且入参形态与并行一致
        out = [work(j)[1] for j in jobs]
    out = [r for r in out if r]
    out.sort(key=lambda x: (not x["ok"], x["ms"] if x["ms"] is not None else 9999))
    return out


def ping_host(host, count=4):
    """ICMP ping a host, parse Windows `ping` output (Chinese/English locale aware).
    """
    host = (host or "").strip() or "www.baidu.com"
    rc, out = run(["ping", "-n", str(count), "-w", "1500", host], timeout=30)
    ok = "TTL" in out.upper()

    ip = None
    m = re.search(r"\[(\d{1,3}(?:\.\d{1,3}){3})\]", out)
    if m:
        ip = m.group(1)
    else:
        m = re.search(r"(?:来自|from)\s+(\d{1,3}(?:\.\d{1,3}){3})", out, re.I)
        if m:
            ip = m.group(1)

    sent = recv = loss = avg = None
    m = re.search(r"(?:已发送|Sent)\s*=\s*(\d+)", out, re.I)
    if m:
        sent = int(m.group(1))
    m = re.search(r"(?:已接收|Received)\s*=\s*(\d+)", out, re.I)
    if m:
        recv = int(m.group(1))
    m = re.search(r"(\d+)%\s*(?:丢失|loss)", out, re.I)
    if m:
        loss = int(m.group(1))
    m = re.search(r"(?:平均|Average)\s*=\s*(\d+)ms", out, re.I)
    if m:
        avg = int(m.group(1))
    else:
        times = re.findall(r"(?:时间|time)\s*[=<>]\s*(\d+)ms", out, re.I)
        if times:
            avg = int(sum(int(t) for t in times) / len(times))

    return {"host": host, "ip": ip, "ok": ok, "sent": sent, "recv": recv,
            "loss": loss, "avg": avg}


def ping_once(host, timeout=1500):
    """Single ICMP ping via Windows `ping -n 1`, return {host, ip, ok, ms}."""
    rc, out = run(["ping", "-n", "1", "-w", str(timeout), host], timeout=10)
    ok = "TTL" in out.upper()
    ip = None
    m = re.search(r"\[(\d{1,3}(?:\.\d{1,3}){3})\]", out)
    if m:
        ip = m.group(1)
    else:
        m = re.search(r"(?:来自|from)\s+(\d{1,3}(?:\.\d{1,3}){3})", out, re.I)
        if m:
            ip = m.group(1)
    ms = None
    m = re.search(r"(?:时间|time)\s*[=<>]\s*(\d+)ms", out, re.I)
    if m:
        ms = int(m.group(1))
    return {"host": host, "ip": ip, "ok": ok, "ms": ms}


def _net_split_ep(s):
    """拆分 netstat 的 `地址:端口`，兼容 IPv6 的 `[::]:80`。"""
    s = (s or "").strip()
    if s.startswith("["):
        i = s.find("]")
        if i < 0:
            return s, 0
        host = s[1:i]
        rest = s[i + 1:]
        port = rest[1:] if rest.startswith(":") else rest
    else:
        host, sep, port = s.rpartition(":")
        if not sep:
            return s, 0
    try:
        return host, int(port)
    except (TypeError, ValueError):
        return host, 0


def _net_ports_via_netstat(only_listen=False):
    """Win7 回退：解析 `netstat -ano`（没有 NetTCPIP 模块时的唯一办法）。

    ⚠️ 必须在 PowerShell 的 `Get-NetTCPConnection` 不可用时才走这里 ——
    文本解析天然比结构化字段脆（本地化、IPv6 格式都可能变），所以只当备胎。
    netstat 列：协议 本地地址 外部地址 状态 PID（UDP 没有状态列）。
    返回结构与 net_ports() 完全一致，另带 `_via="netstat"` 便于排查。
    """
    rc, out = run(["netstat", "-ano"], timeout=30)
    if rc != 0 and not out:
        return []
    # PID→进程名：tasklist 一次拿全（失败也不影响端口列表本身）
    procs = {}
    try:
        rc2, out2 = run(["tasklist", "/fo", "csv", "/nh"], timeout=20)
        if rc2 == 0:
            for line in (out2 or "").splitlines():
                cols = [c.strip().strip('"') for c in line.split('","')]
                if len(cols) < 2:
                    continue
                try:
                    procs[int(cols[1])] = cols[0].rsplit(".exe", 1)[0]
                except (TypeError, ValueError):
                    continue
    except Exception:
        procs = {}
    rows = []
    for line in (out or "").splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        proto = parts[0].upper()
        if proto not in ("TCP", "UDP"):
            continue
        try:
            local, port = _net_split_ep(parts[1])
            if proto == "TCP" and len(parts) >= 5:
                remote, rport = _net_split_ep(parts[2])
                state, pid_s = parts[3], parts[4]
            elif proto == "UDP":
                # UDP 没有「状态」，netstat 的外部地址固定是 *:*（对排障没意义）
                remote, rport, state, pid_s = "", 0, "Listen", parts[3]
            else:
                continue
            pid = int(pid_s)
        except (TypeError, ValueError):
            continue
        listen = state.lower() in ("listen", "bound") or proto == "UDP"
        if only_listen and not listen:
            continue
        rows.append({"proto": proto, "local": local, "port": port,
                     "remote": remote, "rport": rport, "state": state or "—",
                     "pid": pid, "proc": procs.get(pid, ""),
                     "listening": listen, "_via": "netstat"})
    rows.sort(key=lambda r: (0 if r["listening"] else 1, r["port"], r["proc"].lower()))
    return rows


def net_ports(only_listen=False):
    """本机端口与连接快照（TCP + UDP），带进程名。
    """
    script = (
        "$procs=@{}; $paths=@{}; Get-Process -ErrorAction SilentlyContinue | ForEach-Object {"
        " $procs[[int]$_.Id] = [string]$_.ProcessName;"
        " try{$paths[[int]$_.Id]=[string]$_.Path}catch{} };"
        "$out=@();"
        "Get-NetTCPConnection -ErrorAction SilentlyContinue | ForEach-Object {"
        " $out += [pscustomobject]@{proto='TCP'; local=[string]$_.LocalAddress;"
        "  port=[int]$_.LocalPort; remote=[string]$_.RemoteAddress; rport=[int]$_.RemotePort;"
        "  state=[string]$_.State; pid=[int]$_.OwningProcess; proc=[string]$procs[[int]$_.OwningProcess]; path=[string]$paths[[int]$_.OwningProcess]}"
        "};"
        "Get-NetUDPEndpoint -ErrorAction SilentlyContinue | ForEach-Object {"
        " $out += [pscustomobject]@{proto='UDP'; local=[string]$_.LocalAddress;"
        "  port=[int]$_.LocalPort; remote=''; rport=0;"
        "  state='Listen'; pid=[int]$_.OwningProcess; proc=[string]$procs[[int]$_.OwningProcess]; path=[string]$paths[[int]$_.OwningProcess]}"
        "};"
        "$out | ConvertTo-Json -Compress -Depth 3"
    )
    try:
        rc, out = ps(script, timeout=30)
    except Exception:
        # ps() 正常不会抛（run() 已兜底），但打桩/未来换实现时要能回退 netstat
        rc, out = -1, ""
    rows = []
    try:
        data = json.loads((out or "").strip() or "[]")
        if isinstance(data, dict):
            data = [data]
    except Exception:
        data = []
    for x in data or []:
        try:
            _st = (x.get("state") or "").strip()
            _port = int(x.get("port") or 0)
            _listen = _st.lower() in ("listen", "bound")
            if only_listen and not _listen:
                continue
            rows.append({
                "proto": (x.get("proto") or "").upper(),
                "local": x.get("local") or "",
                "port": _port,
                "remote": x.get("remote") or "",
                "rport": int(x.get("rport") or 0),
                "state": _st or "—",
                "pid": int(x.get("pid") or 0),
                "proc": x.get("proc") or "",
                "path": x.get("path") or "",
                "listening": _listen,
            })
        except (TypeError, ValueError):
            continue
    # 监听在前（排障最常见），再按端口升序，最后按进程名
    rows.sort(key=lambda r: (0 if r["listening"] else 1, r["port"], r["proc"].lower()))
    if not rows:
        # PowerShell 拿不到（Win7 无 cmdlet / 模块被裁 / 被安全软件拦）→ netstat 回退。
        # 返回空表比返回错数据好：两条路都失败就让它空着，由界面提示「读取失败」。
        return _net_ports_via_netstat(only_listen)
    return rows


# PDH（性能计数器）**全局**不是线程安全的：即便两个查询是不同句柄，
# 并发 `PdhCollectQueryData` / `PdhGetFormattedCounterValue` 也可能
# access violation（实测：温度线程的 GPU 引擎采集 与 网络线程的网卡采集撞车）。
# 所有 PDH 操作共用这一把锁，串行执行。
_PDH_LOCK = threading.Lock()


class _PdhQuery:
    """一组性能计数器的常驻查询句柄。

    ⚠️ **PDH 不是线程安全的**（见 `_PDH_LOCK` 注释）：所有读写都串行。
    """

    def __init__(self, paths):
        self.paths = list(paths)
        self.q = None
        self.handles = []       # [(path, handle)]
        self.ready = False

    def open(self):
        if _pdh is None:
            return False
        with _PDH_LOCK:
            try:
                q = ctypes.c_void_p()
                if _pdh.PdhOpenQueryW(None, None, ctypes.byref(q)) != 0:
                    return False
                self.q = q
                hs = []
                for p in self.paths:
                    h = ctypes.c_void_p()
                    if _pdh.PdhAddEnglishCounterW(q, p, None, ctypes.byref(h)) == 0:
                        hs.append((p, h))
                self.handles = hs
                # 首个样本无效（无基线），先 collect 一次预热
                _pdh.PdhCollectQueryData(q)
                return len(hs) > 0
            except Exception:
                # 已在 _PDH_LOCK 内，不能调 self.close()（不可重入会死锁）→ 就地关句柄
                try:
                    if self.q is not None:
                        _pdh.PdhCloseQuery(self.q)
                except Exception:
                    pass
                self.q = None
                self.handles = []
                return False

    def collect_and_read(self):
        """collect 一次并返回 {path: value}（无效项为 None）。**全局串行**（见 _PDH_LOCK）。"""
        if _pdh is None or self.q is None:
            return {}
        with _PDH_LOCK:
            try:
                _pdh.PdhCollectQueryData(self.q)
                out = {}
                for p, h in self.handles:
                    typ = wt.DWORD(0)
                    cv = PDH_FMT_COUNTERVALUE()
                    rc = _pdh.PdhGetFormattedCounterValue(
                        h, _PDH_FMT_DOUBLE, ctypes.byref(typ), ctypes.byref(cv))
                    # CStatus: 0 = VALID_DATA, 1 = NEW_DATA，其余视为无效
                    out[p] = cv.doubleValue if (rc == 0 and cv.CStatus <= 1) else None
                return out
            except Exception:
                return {}

    def close(self):
        with _PDH_LOCK:
            try:
                if _pdh is not None and self.q is not None:
                    _pdh.PdhCloseQuery(self.q)
            except Exception:
                pass
            self.q = None
            self.handles = []


def pdh_instances(obj):
    """用 PowerShell 枚举性能对象实例名（PDH 的 EnumObjectItems 在本机返回空，
    """
    script = (
        "try{(Get-Counter -ListSet '%s' -ErrorAction Stop).PathsWithInstances"
        "|ForEach-Object{'I|'+$_}}catch{}" % obj)
    rc, out = ps(script, timeout=20)
    seen = []
    for line in (out or "").splitlines():
        line = line.strip()
        if not line.startswith("I|"):
            continue
        path = line[2:]
        # \PhysicalDisk(0 C: D:)\Disk Read Bytes/sec -> 取括号里的实例名
        if "(" not in path or ")" not in path:
            continue
        inst = path[path.index("(") + 1:path.index(")")]
        if inst not in seen:
            seen.append(inst)
    return seen


# 磁盘/网络的主路径缓存
_perf_conn = {"t": 0.0, "disk_q": None, "net_q": None,
              "disk_inst": [], "net_inst": [], "units": {}}


_PERF_CONN_TTL = 120.0


_perf_conn_lock = threading.Lock()


def _perf_conn_get():
    """惰性建立 PDH 查询（含实例名发现），120 秒后重建以适应网卡插拔。"""
    now = time.time()
    with _perf_conn_lock:
        need = (now - _perf_conn["t"] > _PERF_CONN_TTL or
                _perf_conn["disk_q"] is None)
        if not need:
            return _perf_conn
        # 拆掉旧的
        for k in ("disk_q", "net_q"):
            if _perf_conn.get(k):
                _perf_conn[k].close()
        disk_inst = pdh_instances("PhysicalDisk")
        net_inst = pdh_instances("Network Interface")
        # _Total 放最前，用于聚合值
        disk_inst = ["_Total"] + [i for i in disk_inst if i != "_Total"]

        dq_paths = []
        for inst in disk_inst:
            base = "\\PhysicalDisk(%s)" % inst
            dq_paths += [base + "\\Disk Read Bytes/sec",
                         base + "\\Disk Write Bytes/sec",
                         base + "\\% Disk Time",
                         base + "\\% Idle Time"]
        dq = _PdhQuery(dq_paths)
        dq.open()

        nq_paths = []
        for inst in net_inst:
            base = "\\Network Interface(%s)" % inst
            nq_paths += [base + "\\Bytes Received/sec",
                         base + "\\Bytes Sent/sec",
                         base + "\\Current Bandwidth"]
        nq = _PdhQuery(nq_paths)
        nq.open() if nq_paths else None

        _perf_conn.update(t=now, disk_q=dq if dq.handles else None,
                          net_q=nq if nq.handles else None,
                          disk_inst=disk_inst, net_inst=net_inst)
        return _perf_conn


# 网络实时速率：常驻后台采样
_net_lock = threading.Lock()


_net_state = {
    "t": 0.0,          # 上次采样时间戳（time.monotonic）
    "last_read": 0.0,  # 上次有人调用 net_info() 的时间（空闲降频用）
    "spans": {},       # 实例名 -> {"rx": Mbps, "tx": Mbps, "bw": 协商带宽bps}
    "err": None,
    "stop": False,
    "thread": None,
    "warming": False,  # 首轮建立 PDH 查询中（此时尚无样本，属正常）
}


# 监测暂停开关
#
# 窗口被最小化 / 收进系统托盘时，UI 侧所有 1 秒轮询都会被 page_active() 拦掉，
# 这两个常驻采样线程也就再没人来取数 —— 与其「降频空转」，不如直接停：由 UI 在
# 窗口状态变化时置位、恢复窗口时清零。暂停期间不 collect PDH、不喂 nvidia-smi、
# 不读热区，整机彻底安静。
#
# 「核心调度」这类功能都是即写即生效的注册表 / 电源计划写入（进程亲和性、
# 内存·IO 优先级、电源计划切换…），不依赖后台线程，所以停掉采样不影响它们。
_MON_PAUSED = threading.Event()


def _net_loop():
    """常驻线程：每秒 collect 一次 PDH 网络计数器。
    """
    prev = 0.0
    first = True
    skip = 0                 # >0：这一帧只把 PDH 基准挪到「现在」，数值不写进状态
    while not _net_state["stop"]:
        if _MON_PAUSED.is_set():
            # 窗口不可见 → 彻底停采。顺手清掉速率并标「准备中」，免得 UI 显示
            # 暂停前的旧值；恢复后的第一帧差值是跨暂停算出来的（只是平均值），
            # 所以也一并丢掉，否则恢复瞬间会闪一个偏低的速率。
            if not skip:
                skip = 1
            with _net_lock:
                _net_state["warming"] = True
                _net_state["spans"] = {}
            time.sleep(0.5)
            continue
        try:
            if first:
                # 如实告知调用方「正在准备」，避免它误判为「无数据」
                with _net_lock:
                    _net_state["warming"] = True
            conn = _perf_conn_get()
            nq = conn.get("net_q")
            if nq is not None:
                vals = nq.collect_and_read()
                if skip:
                    skip -= 1                 # 基线帧：只把 PDH 基准挪到「现在」
                else:
                    spans = {}
                    for inst in conn.get("net_inst") or []:
                        base = "\\Network Interface(%s)" % inst
                        rx = vals.get(base + "\\Bytes Received/sec")
                        tx = vals.get(base + "\\Bytes Sent/sec")
                        bw = vals.get(base + "\\Current Bandwidth")
                        if rx is None and tx is None:
                            continue
                        spans[inst] = {
                            "rx": max(0.0, (rx or 0.0) * 8.0 / 1e6),   # B/s -> Mbps
                            "tx": max(0.0, (tx or 0.0) * 8.0 / 1e6),
                            "bw": bw,
                        }
                    with _net_lock:
                        _net_state["spans"] = spans
                        _net_state["t"] = time.monotonic()
                        _net_state["err"] = None
                        _net_state["warming"] = False
            else:
                _net_loop_fallback()
        except Exception as e:
            with _net_lock:
                _net_state["err"] = "%s: %s" % (type(e).__name__, e)
        finally:
            if first:
                first = False
        # 最近 20 秒没人读（停在别的页面）就降到 5 秒一次；
        # 一旦有人读立刻恢复 1 秒节奏
        with _net_lock:
            last_read = float(_net_state.get("last_read") or 0.0)
        idle = (time.monotonic() - last_read) > 20
        time.sleep(5.0 if idle else max(0.05, 1.0 - (time.monotonic() - prev)))
        prev = time.monotonic()


_NET_SAMPLE_SCRIPT = (
    "$sw=[System.Diagnostics.Stopwatch]::StartNew();"
    "try{foreach($x in Get-NetAdapterStatistics -ErrorAction SilentlyContinue){"
    "$n=[string]$x.Name;"
    "'NS|'+$n+'|'+[string]$x.ReceivedBytes+'|'+[string]$x.SentBytes}}catch{};"
    "'T|'+[string][int]$sw.ElapsedMilliseconds;"
)


def _net_sample_once():
    """PDH 不可用时的回退：单次采集所有网卡的累计收发字节。"""
    rc, out = ps(_NET_SAMPLE_SCRIPT, timeout=15)
    elapsed = 0
    res = {}
    for line in (out or "").splitlines():
        line = line.strip()
        if line.startswith("NS|"):
            p = line.split("|")
            if len(p) >= 4:
                try:
                    res[p[1]] = (int(float(p[2])), int(float(p[3])))
                except Exception:
                    pass
        elif line.startswith("T|"):
            try:
                elapsed = int(float(line.split("|", 1)[1]))
            except Exception:
                elapsed = 0
    return time.monotonic() - elapsed / 1000.0, res


_net_fb_prev = {"t": 0.0, "data": {}}


def _net_loop_fallback():
    """回退路径：两次 Get-NetAdapterStatistics 差值。"""
    now, cur = _net_sample_once()
    prev = _net_fb_prev
    spans = {}
    if prev["data"] and prev["t"]:
        dt = now - prev["t"]
        if dt > 0.05:
            for name, (rx, tx) in cur.items():
                if name in prev["data"]:
                    p0 = prev["data"][name]
                    spans[name] = {
                        "rx": max(0.0, (rx - p0[0]) * 8.0 / dt / 1e6),
                        "tx": max(0.0, (tx - p0[1]) * 8.0 / dt / 1e6),
                        "bw": None,
                    }
    _net_fb_prev.update(t=now, data=cur)
    with _net_lock:
        _net_state["spans"] = spans
        _net_state["t"] = now
        # 回退路径也要清「准备中」——否则 PDH 不可用的机器上界面永远显示准备中
        _net_state["warming"] = False
        _net_state["err"] = "PDH 网络计数器不可用，已回退 Get-NetAdapterStatistics"


def net_sampler_start():
    """幂等启动后台采样线程。"""
    with _net_lock:
        th = _net_state.get("thread")
        if th is not None and th.is_alive():
            return
        _net_state["stop"] = False
        th = threading.Thread(target=_net_loop, name="netsampler", daemon=True)
        _net_state["thread"] = th
    th.start()


def net_sampler_stop(wait=6.0):
    """让网络采样线程真正退出（daemon 线程在 os._exit 时硬杀会 access violation）。"""
    with _net_lock:
        _net_state["stop"] = True
        th = _net_state.get("thread")
    if th is not None and th.is_alive():
        try:
            th.join(timeout=wait)
        except RuntimeError:
            pass
    with _net_lock:
        if th is None or not th.is_alive():
            _net_state["thread"] = None


def _net_ensure_async():
    """把「PDH 首次建立」丢到后台，绝不阻塞请求线程。
    """
    net_sampler_start()


def _parse_linkspeed(s):
    """'1 Gbps' / '100 Mbps' / '2.5 Gbps' -> 数值 Mbps（int）。"""
    s = (s or "").strip().lower()
    if not s:
        return 0
    m = re.search(r"([\d.]+)", s)
    if not m:
        return 0
    try:
        v = float(m.group(1))
    except Exception:
        return 0
    if "gbps" in s or "gbit" in s or "g/" in s:
        v *= 1000.0
    elif "kbps" in s or "kbit" in s:
        v /= 1000.0
    return int(round(v))


_NET_META_SCRIPT = (
    "$a=@();"
    "try{$a=@(Get-NetAdapter -ErrorAction SilentlyContinue)}catch{};"
    "foreach($x in $a){$ls='';try{$ls=[string]$x.LinkSpeed}catch{};"
    "$mt='';try{$mt=[string]$x.MediaType}catch{};"
    "$ni='';try{$ni=[string]$x.InterfaceDescription}catch{};"
    "$sp='';try{$sp=[string]$x.Speed}catch{};"
    "$st='';try{$st=[string]$x.Status}catch{};"
    "'NET|'+$x.Name+'|'+$mt+'|'+$ls+'|'+$ni+'|'+$sp+'|'+$st}"
)


_net_adapters_cache = {"t": 0.0, "data": None}


                                 # 之后每秒轮询不再起 PowerShell（要更新用 force=True）
_net_adapters_lock = threading.Lock()


def net_adapters_all(force=False):
    """全部网卡（含未连接）的静态信息：名称/介质/类型/协商速率/描述/是否在线。
    """
    now = time.monotonic()
    with _net_adapters_lock:
        cur = _net_adapters_cache.get("all")
        if not force and cur is not None:
            return [dict(a) for a in cur]
        # 上一次查询刚失败过就退避：否则「查不到 → 不写缓存 → 下一秒再查」会死循环，
        # 退化成每秒起一个 PowerShell（拿不到网卡信息的老机器就是这么被吃满 CPU 的）
        if not force and (now - float(_net_adapters_cache.get("fail_t") or 0.0)
                          < _NET_ADAPTERS_FAIL_TTL):
            return [dict(a) for a in cur] if cur else []

    rc, out = ps(_NET_META_SCRIPT, timeout=15)
    items = []
    for line in (out or "").splitlines():
        line = line.strip()
        if not line.startswith("NET|"):
            continue
        p = line.split("|")
        if len(p) < 5:
            continue
        ls = _parse_linkspeed(p[3])
        if ls <= 0 and len(p) >= 6:
            # LinkSpeed 缺失时退回 Speed（bps 数值）
            try:
                ls = int(round(float(p[5]) / 1e6))
            except Exception:
                ls = 0
        mt = p[2].lower()
        kind = "WiFi" if ("wireless" in mt or "802.11" in mt or "wlan" in mt) else "以太网"
        status = p[6].strip() if len(p) >= 7 else ""
        items.append({"name": p[1], "media": p[2], "kind": kind, "link_mbps": ls,
                      "desc": p[4], "status": status,
                      "up": status.lower() == "up"})

    # 只有拿到结果才写「成功缓存」（避免一次失败把空列表固化）；失败记时间戳配合退避
    if items:
        with _net_adapters_lock:
            _net_adapters_cache["all"] = [dict(a) for a in items]
            _net_adapters_cache["t"] = time.monotonic()
            _net_adapters_cache["fail_t"] = 0.0
        return items
    with _net_adapters_lock:
        _net_adapters_cache["fail_t"] = time.monotonic()
    if cur is not None:
        return [dict(a) for a in cur]
    return items


def net_adapters(force=False):
    """**在线**网卡（Status=Up）—— 保持原语义，供 _pick_primary 选主网卡用。"""
    return [a for a in net_adapters_all(force) if a.get("up")]


_NET_VIRTUAL_KEYS = ("virtual", "vmware", "hyper-v", "loopback", "bluetooth",
                     "tap", "vpn", "wintun", "radmin", "meta tunnel",
                     "wireguard", "zerotier", "tailscale", "parsec",
                     "todesk", "sunlogin", "oray", "sangfor", "easyconnect",
                     "teredo", "isatap", "npcap", "pseudo", "loopback",
                     "anyconnect", "fortinet", "clash", "mihomo", "sing-box",
                     "tap-windows", "openvpn", "softether", "nordlynx")


def _net_is_virtual(a):
    """虚拟/隧道网卡（VMware、VPN、蓝牙 PAN、加速器 TAP…）不该出现在网卡选择里。"""
    d = ((a or {}).get("desc") or "").lower()
    if any(k in d for k in _NET_VIRTUAL_KEYS):
        return True
    # 名字里带 VPN/虚拟的也算（如「Radmin VPN」「Meta Tunnel」）
    nm = ((a or {}).get("name") or "").lower()
    return any(k in nm for k in ("vpn", "meta", "virtual", "tunnel"))


def _pick_primary(adapters):
    """选主网卡：优先非虚拟且协商速率最高的那张。"""
    best = None
    for a in adapters:
        if _net_is_virtual(a):
            continue
        if best is None or (a["link_mbps"] or 0) > (best["link_mbps"] or 0):
            best = a
    if best is None and adapters:
        best = adapters[0]
    return best


def _net_norm(s):
    """网卡描述 / PDH 实例名归一化。
    """
    t = (s or "").lower()
    for _ch in "()[]":
        t = t.replace(_ch, "")
    t = re.sub(r"[\s_#\-]*\d+$", "", t)      # 去掉尾部 #3 / _3 / 3
    return " ".join(t.split())


def _net_span_of(adapter, spans):
    """把某张网卡对到 PDH 实例的实时速率。

    实例名可能是「驱动描述」（通常）也可能是「连接名」—— 两种都试，
    否则 items 里的每张网卡 rx/tx 全是 None（悬浮窗曾经因此网络上下行显示 —）。
    """
    if not spans:
        return None
    keys = [(adapter or {}).get("desc") or "", (adapter or {}).get("name") or ""]
    for raw in keys:
        raw = (raw or "").strip()
        if not raw:
            continue
        if raw in spans:
            return spans[raw]
        nd = _net_norm(raw)
        if not nd:
            continue
        for k, v in spans.items():            # ① 归一化后完全相等
            if _net_norm(k) == nd:
                return v
        for k, v in spans.items():            # ② 前缀 / 包含
            nk = _net_norm(k)
            if nk.startswith(nd) or nd.startswith(nk):
                return v
    return None


def _match_net_instance(primary, spans, net_inst):
    """把 PDH 的 Network Interface 实例对到主网卡上。
    """
    if not spans:
        return None
    desc = (primary or {}).get("desc") or ""
    if desc:
        # 优先精确
        if desc in spans:
            return spans[desc]
        # 再归一化比较（括号风格 / #N 后缀 / 大小写）
        nd = _net_norm(desc)
        for k, v in spans.items():
            if _net_norm(k) == nd:
                return v
        for k, v in spans.items():
            nk = _net_norm(k)
            if nd and (nk.startswith(nd) or nd.startswith(nk)):
                return v
    # 兜底：取流量最大的那个
    return max(spans.values(), key=lambda v: (v.get("rx") or 0) + (v.get("tx") or 0))


def net_info():
    """当前活跃网卡的：名称 / 类型(WiFi|以太网) / 协商速率 / 实时收发速率。
    """
    net_sampler_start()
    adapters = net_adapters()
    primary = _pick_primary(adapters)

    with _net_lock:
        _net_state["last_read"] = time.monotonic()     # 告诉采样线程"有人在看"
        spans = dict(_net_state.get("spans") or {})
        seen = float(_net_state.get("t") or 0.0)
        err = _net_state.get("err")
        warming = bool(_net_state.get("warming"))

    rx = tx = bw = None
    hit = _net_span_of(primary, spans)
    # 主网卡（按协商速率选的那张）没流量/对不上实例时，改取所有物理在线网卡里
    # 真正有流量的那张 —— 虚拟网卡（代理 TUN、VPN）已被过滤，不会被选中。
    if hit is None or ((hit.get("rx") or 0.0) + (hit.get("tx") or 0.0) <= 0.0):
        best_a = best_h = None
        best_v = 0.0
        for a in adapters:
            if _net_is_virtual(a):
                continue
            h = _net_span_of(a, spans)
            if h is None:
                continue
            v = (h.get("rx") or 0.0) + (h.get("tx") or 0.0)
            if best_h is None or v > best_v:
                best_a, best_h, best_v = a, h, v
        if best_h is not None:
            primary, hit = best_a, best_h
    if hit:
        rx = round(hit.get("rx") or 0.0, 3)
        tx = round(hit.get("tx") or 0.0, 3)
        if hit.get("bw"):
            try:
                bw = int(round(float(hit["bw"]) / 1e6))     # bps -> Mbps
            except Exception:
                bw = None

    # 采样线程刚起步、还没有样本时：**不能在这里同步等待**。
    # PDH 首次建立要枚举实例（PowerShell 往返约 5~8s），若在此 sleep，
    # UI 每秒一次的轮询会连续堆积，表现为「网络监测没反应」。
    # 正确做法：让后台线程去准备，本次请求先如实返回 rx=None，下一拍就有数。
    if rx is None and primary and not spans:
        _net_ensure_async()

    # 每张网卡各自的实时速率（供概览页「网络」卡切换网卡用）。
    # 用全量列表：未连接的也列出来（否则本机只连一张时下拉里就只有一个选项）；
    # 在线的排前面，未连接的速率留空、界面标「未连接」。
    alist = net_adapters_all()
    real = [a for a in alist if not _net_is_virtual(a)] or alist
    items = []
    for a in (sorted(real, key=lambda x: (not x.get("up"), -(x.get("link_mbps") or 0)))
              or adapters):
        hit = _net_span_of(a, spans)
        items.append({"name": a.get("name"), "kind": a.get("kind"),
                      "desc": a.get("desc"), "link_mbps": a.get("link_mbps"),
                      "up": bool(a.get("up")),
                      "rx_mbps": (round(hit.get("rx") or 0.0, 3) if hit else None),
                      "tx_mbps": (round(hit.get("tx") or 0.0, 3) if hit else None)})

    age = round(max(0.0, time.monotonic() - seen), 1) if seen else None
    return {"adapters": adapters, "primary": primary, "items": items,
            "rx_mbps": rx, "tx_mbps": tx, "speed_mbps": bw,
            "sample_age": age, "error": err, "warming": warming}


# ---------------- Wi-Fi 信号 / 链路速率（WLAN API；无子进程） ----------------
# 系统自带 wlanapi.dll：WlanOpenHandle → WlanEnumInterfaces → WlanQueryInterface
# (wlan_intf_opcode_current_connection=4) 读 WLAN_CONNECTION_ATTRIBUTES：
#   wlanAssociationAttributes.wlanSignalQuality 0~100 / ulRxRate / ulTxRate (kbps)
# 没有 WLAN 接口 / API 不可用 / 读失败 → None（UI 显示「—」）；2.5s 缓存。
_WIFI_STATUS = {"t": 0.0, "v": None}
_WIFI_STATUS_TTL = 2.5
_WIFI_STATUS_LOCK = threading.Lock()
_WLAN_API = {"probe": False, "api": None}


def _wlan_api():
    """惰性加载 wlanapi.dll + ctypes 结构（失败缓存 None，不反复重试）。"""
    if _WLAN_API["probe"]:
        return _WLAN_API["api"]
    _WLAN_API["probe"] = True
    try:
        wlan = ctypes.WinDLL("wlanapi", use_last_error=True)
        wtd = ctypes.wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [("Data1", wtd.DWORD), ("Data2", wtd.WORD),
                        ("Data3", wtd.WORD), ("Data4", ctypes.c_ubyte * 8)]

        class _IF_INFO(ctypes.Structure):
            _fields_ = [("InterfaceGuid", _GUID),
                        ("strInterfaceDescription", ctypes.c_wchar * 256),
                        ("isState", ctypes.c_int)]

        class _IF_LIST(ctypes.Structure):
            _fields_ = [("dwNumberOfItems", wtd.DWORD), ("dwIndex", wtd.DWORD),
                        ("InterfaceInfo", _IF_INFO * 1)]

        class _ASSOC(ctypes.Structure):
            _fields_ = [
                ("uSSIDLength", wtd.ULONG), ("ucSSID", ctypes.c_ubyte * 32),
                ("dot11BssType", ctypes.c_int),
                ("dot11Bssid", ctypes.c_ubyte * 6),
                ("dot11PhyType", ctypes.c_int),
                ("uDot11PhyIndex", wtd.ULONG),
                ("wlanSignalQuality", wtd.ULONG),
                ("ulRxRate", wtd.ULONG), ("ulTxRate", wtd.ULONG)]

        class _SEC(ctypes.Structure):
            _fields_ = [("bSecurityEnabled", ctypes.c_int),
                        ("bOneXEnabled", ctypes.c_int),
                        ("dot11AuthAlgorithm", ctypes.c_int),
                        ("dot11CipherAlgorithm", ctypes.c_int)]

        class _CONN(ctypes.Structure):
            _fields_ = [("wlanConnectionMode", ctypes.c_int),
                        ("strProfileName", ctypes.c_wchar * 256),
                        ("wlanAssociationAttributes", _ASSOC),
                        ("wlanSecurityAttributes", _SEC)]

        wlan.WlanOpenHandle.argtypes = [wtd.DWORD, ctypes.c_void_p,
                                        ctypes.POINTER(wtd.DWORD),
                                        ctypes.POINTER(wtd.HANDLE)]
        wlan.WlanOpenHandle.restype = wtd.DWORD
        wlan.WlanEnumInterfaces.argtypes = [
            wtd.HANDLE, ctypes.c_void_p,
            ctypes.POINTER(ctypes.POINTER(_IF_LIST))]
        wlan.WlanEnumInterfaces.restype = wtd.DWORD
        wlan.WlanQueryInterface.argtypes = [
            wtd.HANDLE, ctypes.POINTER(_GUID), ctypes.c_int, ctypes.c_void_p,
            ctypes.POINTER(wtd.DWORD), ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wtd.DWORD)]
        wlan.WlanQueryInterface.restype = wtd.DWORD
        wlan.WlanFreeMemory.argtypes = [ctypes.c_void_p]
        wlan.WlanCloseHandle.argtypes = [wtd.HANDLE, ctypes.c_void_p]
        wlan.WlanCloseHandle.restype = wtd.DWORD
        _WLAN_API["api"] = {"wlan": wlan, "IF_INFO": _IF_INFO,
                            "IF_LIST": _IF_LIST, "CONN": _CONN}
    except Exception:
        _WLAN_API["api"] = None
    return _WLAN_API["api"]


def _wifi_probe(api):
    """调 WLAN API 读当前连接（调用方负责缓存/异常）。→ dict 或 None。"""
    wlan = api["wlan"]
    wtd = ctypes.wintypes
    ver = wtd.DWORD()
    h = wtd.HANDLE()
    if wlan.WlanOpenHandle(2, None, ctypes.byref(ver), ctypes.byref(h)) != 0:
        return None
    try:
        pl = ctypes.POINTER(api["IF_LIST"])()
        if wlan.WlanEnumInterfaces(h, None, ctypes.byref(pl)) != 0 or not pl:
            return None
        try:
            n = int(pl.contents.dwNumberOfItems)
            base = ctypes.addressof(pl.contents.InterfaceInfo)
            sz = ctypes.sizeof(api["IF_INFO"])
            first_down = None
            for i in range(n):
                it = api["IF_INFO"].from_address(base + i * sz)
                desc = str(it.strInterfaceDescription or "")
                st = int(it.isState)
                state = {0: "未就绪", 1: "已连接", 2: "Ad-hoc", 3: "断开中",
                         4: "未连接", 5: "关联中", 6: "扫描中",
                         7: "认证中"}.get(st, "未知")
                if st == 1:
                    psize, vtype = wtd.DWORD(), wtd.DWORD()
                    pdata = ctypes.c_void_p()
                    rc = wlan.WlanQueryInterface(
                        h, ctypes.byref(it.InterfaceGuid), 4, None,
                        ctypes.byref(psize), ctypes.byref(pdata),
                        ctypes.byref(vtype))
                    if rc == 0 and pdata.value:
                        try:
                            ca = ctypes.cast(pdata,
                                             ctypes.POINTER(api["CONN"])).contents
                            aa = ca.wlanAssociationAttributes
                            ssid = bytes(aa.ucSSID[:int(aa.uSSIDLength)]
                                         ).decode("utf-8", "replace")
                            return {
                                "connected": True, "ssid": ssid,
                                "signal": int(aa.wlanSignalQuality),
                                "rx_mbps": round(float(aa.ulRxRate) / 1000.0, 1),
                                "tx_mbps": round(float(aa.ulTxRate) / 1000.0, 1),
                                "desc": desc, "state": state}
                        finally:
                            wlan.WlanFreeMemory(pdata)
                elif first_down is None:
                    first_down = {"connected": False, "ssid": "",
                                  "signal": None, "rx_mbps": None,
                                  "tx_mbps": None, "desc": desc, "state": state}
            return first_down
        finally:
            wlan.WlanFreeMemory(pl)
    finally:
        wlan.WlanCloseHandle(h, None)


def wifi_status():
    """Wi-Fi 当前连接状态（WLAN API，2.5s 缓存）。

    返回 {"connected", "ssid", "signal"(0~100), "rx_mbps", "tx_mbps",
          "desc", "state"}；无 WLAN 接口 / API 不可用 / 查询失败 → None。
    """
    now = time.monotonic()
    with _WIFI_STATUS_LOCK:
        if (now - _WIFI_STATUS["t"] < _WIFI_STATUS_TTL
                and _WIFI_STATUS["v"] is not None):
            return dict(_WIFI_STATUS["v"])
        api = _wlan_api()
        out = None
        if api is not None:
            try:
                out = _wifi_probe(api)
            except Exception:
                out = None
        _WIFI_STATUS.update(t=now, v=out)
        return dict(out) if out else None


# ---------------- Hosts 编辑器（R09） ----------------
# 按 `# ==== 分组名 ====` 注释块把 hosts 条目聚合成可开关的组。
# 写回前先备份到 WinToolbox_Data\backup\hosts\（.bak + 时间戳），写后回读比对。
# 条目行 = "IP 域名 [其余]"；行首被 `# ` 注释掉的视为「已禁用」。

_HOSTS_BK_DIR = os.path.join(DATA_ROOT, "backup", "hosts")
_HOSTS_GROUP_RE = re.compile(r"^\s*#\s*=+\s*(.+?)\s*=+\s*$")
# IPv4 或 IPv6（必须带冒号）。旧写法 `[0-9a-fA-F:]{2,}` 会把纯数字的 "22" 当成 IP，
# 于是 Steam++ 的备份注释 `#22 127.0.0.1 domain` 被误解析成 ip=22 / domain=127.0.0.1。
_HOSTS_IP_RE = re.compile(
    r"^(?:\d{1,3}(?:\.\d{1,3}){3}|(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4})$")


def hosts_file():
    """hosts 文件路径（%SystemRoot%\\System32\\drivers\\etc\\hosts）。"""
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.join(root, "System32", "drivers", "etc", "hosts")


def hosts_read():
    """读 hosts 原文；不存在 / 读失败返回 None（失败 ≠ 空文件）。"""
    try:
        with open(hosts_file(), "r", encoding="utf-8-sig", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def hosts_default_text():
    """Windows 默认 hosts 注释头（恢复默认用，不包含任何自定义条目）。"""
    return (
        "# Copyright (c) 1993-2009 Microsoft Corp.\n"
        "#\n"
        "# This is a sample HOSTS file used by Microsoft TCP/IP for Windows.\n"
        "#\n"
        "# This file contains the mappings of IP addresses to host names. Each\n"
        "# entry should be kept on an individual line. The IP address should\n"
        "# be placed in the first column followed by the corresponding host name.\n"
        "# The IP address and the host name should be separated by at least one\n"
        "# space.\n"
        "#\n"
        "# Additionally, comments (such as these) may be inserted on individual\n"
        "# lines or following the machine name denoted by a '#' symbol.\n"
        "#\n"
        "# For example:\n"
        "#\n"
        "#      102.54.94.97     rhino.acme.com          # source server\n"
        "#       38.25.63.10     x.acme.com              # x client host\n"
        "\n"
        "# localhost name resolution is handled within DNS itself.\n"
        "#\t127.0.0.1       localhost\n"
        "#\t::1             localhost\n"
    )


def _hosts_entry(ln):
    """解析一行 → dict(ip, domain, comment, enabled, prefix, raw) 或 None（不是条目行）。

    prefix = 禁用该行时的注释前缀：普通 `# IP 域名` → "# "；带编号的注释
    （Steam++ 写的 `#22 127.0.0.1 domain`）→ "#22 "，写回时原样保留。
    """
    s = ln.strip()
    if not s:
        return None
    disabled = False
    prefix = ""
    body = s
    if body.startswith("#"):
        disabled = True
        after = body[1:]
        m = re.match(r"^\s*\d+\s+(.+)$", after)
        if m:
            _tok = m.group(1).split(None, 1)[0]
            if _HOSTS_IP_RE.match(_tok):
                prefix = "#" + after[:after.find(m.group(1))]
                body = m.group(1).strip()
            else:
                prefix = "# " if after[:1].isspace() else "#"
                body = after.strip()
        else:
            prefix = "# " if after[:1].isspace() else "#"
            body = after.strip()
        if not body:
            return None
    parts = body.split(None, 2)          # ip, domain, 其余
    if len(parts) < 2:
        return None
    ip, domain, rest = parts[0], parts[1], (parts[2] if len(parts) > 2 else "")
    if not _HOSTS_IP_RE.match(ip):
        return None                      # 普通注释（不是 `# IP 域名` 形态）
    comment = ""
    if rest.startswith("#"):
        comment = rest.lstrip("#").strip()
    elif rest:
        comment = rest.strip()
    return {"ip": ip, "domain": domain, "comment": comment,
            "enabled": not disabled, "prefix": prefix, "raw": ln}


def hosts_parse(text):
    """解析 hosts 文本 → (header_lines, groups)。
    groups = [{"name": 组名, "entries": [{ip, domain, comment, enabled, raw}]}]。
    `# ==== 组名 ====` 开组；无标记条目归入「自定义条目」组。
    ⚠️ 头部注释块（第一个「未注释条目 / 分组标记」之前）里的 `# 127.0.0.1 localhost`
    示例行**不算条目**，原样留在 header —— 否则 Windows 默认 hosts 会被当成一堆
    「已禁用条目」。"""
    header, groups, cur = [], [], None
    in_entries = False
    raw = text or ""
    # 带 Windows 默认注释头的 hosts：头里那些 `# 127.0.0.1 localhost` /
    # 示例行（`# 102.54.94.97 rhino.acme.com`）不是条目，要留在 header。
    # 头区边界 = 「localhost name resolution…」标记之后的第一个空行。
    win_header = "localhost name resolution is handled within DNS itself" in raw
    seen_footer = False
    footer_done = False
    pending = []                # 条目区里先出现的注释/空行（如 "# Steam++ Start"）

    def _new_group(name):
        nonlocal pending
        g = {"name": name, "entries": [], "flow": [{"_note": _x} for _x in pending]}
        pending = []
        groups.append(g)
        return g

    for ln in raw.splitlines():
        m = _HOSTS_GROUP_RE.match(ln)
        if m:
            in_entries = True
            cur = _new_group(m.group(1).strip())
            continue
        e = _hosts_entry(ln)
        if e is not None:
            # 还没出 Windows 头区：被注释的示例/本机行留在 header；启用的行直接开条目区
            if (not in_entries) and win_header and not footer_done and (not e.get("enabled")):
                header.append(ln)
                continue
            in_entries = True
            if cur is None:
                cur = _new_group("自定义条目")
            cur["entries"].append(e)
            cur["flow"].append(e)
            continue
        if not in_entries:
            if win_header:
                if "localhost name resolution is handled within DNS itself" in ln:
                    seen_footer = True
                if seen_footer and not ln.strip():
                    footer_done = True
                    in_entries = True
                    continue
            header.append(ln)
        else:
            # 条目区里的普通注释 / 空行原样保留（Steam++ 的 Start/End 标记靠这个
            # 不被 hosts_render 吃掉；否则用户一点「应用更改」就会丢标记）
            if cur is None:
                pending.append(ln)
            else:
                cur["flow"].append({"_note": ln})
    return header, groups


def hosts_render(header, groups):
    """把 (header, groups) 渲染回 hosts 文本。"""
    out = list(header or [])
    if out and out[-1].strip():
        out.append("")
    for g in groups:
        # 「自定义条目」是无标记条目归出来的隐含组，写回时不额外插分组标记
        # （real hosts 里这类条目直接跟在注释标记后面，插一行会导致「没改也变」）
        if g.get("name") != "自定义条目":
            out.append("# ==== %s ====" % g["name"])
        for e in (g.get("flow") or g["entries"]):
            if "_note" in e:
                out.append(e.get("_note") or "")
                continue
            line = "%s %s" % (e["ip"], e["domain"])
            if e.get("comment"):
                line += "  # %s" % e["comment"]
            if not e.get("enabled", True):
                line = (e.get("prefix") or "# ") + line
            out.append(line)
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def hosts_status():
    """只读状态：读 hosts 并解析 → {"ok": bool, "path": ..., "header": [...], "groups": [...]}。
    读取失败时 ok=False（不把读失败当成空 hosts）。"""
    text = hosts_read()
    if text is None:
        return {"ok": False, "path": hosts_file(), "header": [], "groups": []}
    header, groups = hosts_parse(text)
    return {"ok": True, "path": hosts_file(), "header": header, "groups": groups}


def _hosts_backup(text):
    """写前备份：固定名 hosts.bak + 时间戳副本。返回备份目录（失败返回 ''）。"""
    try:
        os.makedirs(_HOSTS_BK_DIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        with open(os.path.join(_HOSTS_BK_DIR, "hosts-%s.bak" % stamp), "w",
                  encoding="utf-8", newline="") as f:
            f.write(text or "")
        with open(os.path.join(_HOSTS_BK_DIR, "hosts.bak"), "w",
                  encoding="utf-8", newline="") as f:
            f.write(text or "")
        return _HOSTS_BK_DIR
    except OSError:
        return ""


def hosts_write(text):
    """写 hosts：先备份（失败不写）→ 写 → 回读比对。
    返回 {"ok": bool, "msg": str, "backup": str}。"""
    path = hosts_file()
    old = hosts_read()
    if old is None:
        return {"ok": False, "msg": "读不到 hosts 文件：%s" % path, "backup": ""}
    bk = _hosts_backup(old)
    if not bk:
        return {"ok": False, "msg": "备份失败，未写入（备份目录不可写）", "backup": ""}
    try:
        with open(path, "w", encoding="utf-8", newline="\r\n") as f:
            f.write(text)
    except OSError as e:
        return {"ok": False, "msg": "写入失败：%s" % e, "backup": bk}
    back = hosts_read()
    if back is None or back.replace("\r\n", "\n").strip() != text.replace("\r\n", "\n").strip():
        return {"ok": False, "msg": "写入后回读不一致，请检查 hosts", "backup": bk}
    return {"ok": True, "msg": "已写入 hosts（备份：%s）" % bk, "backup": bk}


def hosts_apply_toggle(text, enabled_map):
    """按 {组名: bool} 统一组内条目的启用状态，返回新文本（纯函数，不落盘）。"""
    header, groups = hosts_parse(text)
    for g in groups:
        if g["name"] in enabled_map:
            for e in g["entries"]:
                e["enabled"] = bool(enabled_map[g["name"]])
    return hosts_render(header, groups)


def hosts_add_group(text, name, entry_lines):
    """添加（或覆盖同名）分组。entry_lines = ["0.0.0.0 a.com", ...]。
    返回 (新文本, 错误信息)；错误信息非空表示输入无效。"""
    name = (name or "").strip()
    if not name:
        return text, "分组名不能为空"
    if "=" in name or len(name) > 40:
        return text, "分组名不能含等号且不超过 40 字"
    entries = []
    for ln in (entry_lines or "").splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split(None, 1)
        if len(parts) == 1 and "." in parts[0]:
            s = "0.0.0.0 " + parts[0]        # 只填域名 → 默认禁到 0.0.0.0
        e = _hosts_entry(s)
        if e is not None:
            entries.append(e)
    if not entries:
        return text, "没有有效条目（每行：IP 域名，如 0.0.0.0 example.com）"
    header, groups = hosts_parse(text)
    groups = [g for g in groups if g["name"] != name]
    groups.append({"name": name, "entries": entries})
    return hosts_render(header, groups), ""


def hosts_restore_default():
    """恢复为 Windows 默认 hosts（备份后写入并回读校验）。"""
    return hosts_write(hosts_default_text())


