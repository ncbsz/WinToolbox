# -*- coding: utf-8 -*-
"""更新检查（多通道 / 代理 / Gitee 镜像）。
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
    APP_DIR,
    CFG_DIR,
    LOG_DIR,
)

from services._pure import (
    _ver_tuple,
)


# ---- 检查更新（启动时静默调用；失败一律 ok=False，调用方安静跳过） ----
GITHUB_REPO = "ncbsz/WinToolbox"


GITHUB_RELEASES_URL = "https://github.com/ncbsz/WinToolbox/releases"


GH_API_PATH = "repos/%s/releases/latest" % GITHUB_REPO


GITHUB_API_LATEST = "https://api.github.com/" + GH_API_PATH


# ---- 多通道：国内访问 GitHub 的可用性很飘，单点必然时不时失败 ----------------
# 实测（2026-10 本机）：直连、gh-proxy、jsDelivr 可用；
# kkgithub / ghfast / gitmirror 当时不可用，但镜像站寿命短，仍留在后备位里。
GH_API_MIRRORS = [
    ("GitHub 直连", "https://api.github.com/" + GH_API_PATH),
    ("gh-proxy 镜像", "https://gh-proxy.com/https://api.github.com/" + GH_API_PATH),
    ("kkgithub 镜像", "https://api.kkgithub.com/" + GH_API_PATH),
    ("ghfast 镜像", "https://ghfast.top/https://api.github.com/" + GH_API_PATH),
    ("gitmirror 镜像", "https://hub.gitmirror.com/https://api.github.com/" + GH_API_PATH),
]


# 兜底通道：README 标题里就有 `## v1.4`，纯文本比 API 更容易被镜像覆盖到
GH_README_MIRRORS = [
    ("GitHub raw 直连",
     "https://raw.githubusercontent.com/%s/{br}/README.md" % GITHUB_REPO),
    ("gh-proxy raw",
     "https://gh-proxy.com/https://raw.githubusercontent.com/%s/{br}/README.md" % GITHUB_REPO),
    ("jsDelivr",
     "https://cdn.jsdelivr.net/gh/%s@{br}/README.md" % GITHUB_REPO),
]


GH_BRANCHES = ("main", "master")


# 只要在 Gitee 建一个同名仓库、把 README.md 同步过去，再把「用户名/仓库名」
# 填到设置文件 settings.json 的 "update_gitee_repo"（或下面的常量），
# 检查更新就会**优先走 Gitee 的纯国内线路** —— 不需要任何代理。
GITEE_REPO = ""


GITEE_BRANCH = "master"


GITEE_RAW = "https://gitee.com/%s/raw/%s/README.md"


GITEE_API = "https://gitee.com/api/v5/repos/%s/releases/latest"


def gitee_repo():
    """Gitee 镜像仓库名（settings.json 的 update_gitee_repo 优先于常量）。
    """
    for p in (os.path.join(CFG_DIR, "settings.json"),
              os.path.join(APP_DIR, "settings.json")):
        try:
            with open(p, "r", encoding="utf-8") as f:
                v = str(json.load(f).get("update_gitee_repo") or "").strip().strip("/")
            if v:
                return v
        except Exception:
            continue
    return GITEE_REPO.strip().strip("/")


# 本机常见代理端口。「浏览器能上 GitHub、本程序不能」绝大多数是代理只配给了浏览器，
# 或者只存在于某个终端的环境变量里 —— 双击启动的 exe 继承不到。
LOCAL_PROXY_PORTS = (7890, 7897, 1595, 10809, 10808, 1080, 8889, 2080,
                     33210, 8118, 7891, 20171, 12333, 2081)


_PROXY_CACHE = {"t": 0.0, "list": []}


_PROXY_LOCK = threading.Lock()


def _net_log(line):
    """检查更新的过程写进 WinToolbox_Data\\log\\update_check.log（只留最近 200 行）。
    """
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        p = os.path.join(LOG_DIR, "update_check.log")
        old = []
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                old = f.readlines()[-200:]
        old.append("%s  %s\n" % (time.strftime("%m-%d %H:%M:%S"), line))
        with open(p, "w", encoding="utf-8") as f:
            f.writelines(old[-200:])
    except Exception:
        pass


def local_proxies(force=False):
    """本机可用代理列表：先取系统/环境变量里的，再探常见端口（缓存 10 分钟）。"""
    now = time.time()
    with _PROXY_LOCK:
        if not force and _PROXY_CACHE["list"] and now - _PROXY_CACHE["t"] < 600:
            return list(_PROXY_CACHE["list"])
        found = []
        try:
            import urllib.request as _u
            for scheme, purl in (_u.getproxies() or {}).items():
                if scheme in ("http", "https") and purl and purl not in found:
                    found.append(purl)
        except Exception:
            pass
        for port in LOCAL_PROXY_PORTS:
            try:
                sk = socket.socket()
                sk.settimeout(0.25)
                sk.connect(("127.0.0.1", port))
                sk.close()
            except OSError:
                continue
            purl = "http://127.0.0.1:%d" % port
            if purl not in found:
                found.append(purl)
        _PROXY_CACHE["list"], _PROXY_CACHE["t"] = found, now
        _net_log("可用代理: %s" % (", ".join(found) or "（无）"))
        return list(found)


def _gh_get(url, timeout=6, proxy=None, accept="application/vnd.github+json"):
    """GET 一个 URL，返回 (ok, text, err)。proxy=None → 走默认 opener。"""
    import urllib.request
    import urllib.error
    import ssl
    hdr = {"User-Agent": "WinToolbox-Update-Check", "Accept": accept}
    try:
        if proxy:
            op = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy}),
                urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        else:
            op = urllib.request.build_opener()
        with op.open(urllib.request.Request(url, headers=hdr), timeout=timeout) as r:
            return True, r.read().decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as e:
        return False, "", "HTTP %s" % e.code
    except Exception as e:
        return False, "", "%s: %s" % (type(e).__name__, str(e)[:90])


def _ver_from_readme(text):
    """从 README 的 `## v1.2.3` 标题里取最大版本号（兜底通道用）。"""
    best = ""
    for m in re.finditer(r"^#{2,3}\s*v?(\d+(?:\.\d+)+)", text or "", re.M):
        if _ver_tuple(m.group(1)) > _ver_tuple(best or "0"):
            best = m.group(1)
    return best


def check_update(current="0", timeout=6, budget=22):
    """查最新版本：多通道依次尝试，成功即止。
    """
    deadline = time.time() + max(6, budget)
    tried = []
    _net_log("—— 检查更新（当前 v%s）——" % current)

    def hit_api(label, url, proxy=None):
        if time.time() > deadline:
            return None
        ok, body, err = _gh_get(url, timeout, proxy)
        if not ok:
            tried.append("%s → %s" % (label, err))
            _net_log("  [x] %-20s %s" % (label, err))
            return None
        try:
            data = json.loads(body)
        except Exception:
            tried.append("%s → 返回非 JSON（可能被劫持）" % label)
            _net_log("  [x] %-20s 非 JSON 响应" % label)
            return None
        tag = str(data.get("tag_name") or "").strip().lstrip("vV")
        if not tag:
            tried.append("%s → 无 tag_name（仓库还没发 Release）" % label)
            _net_log("  [x] %-20s 无 tag_name" % label)
            return None
        _net_log("  [v] %-20s 成功 → v%s" % (label, tag))
        return {"ok": True, "latest": tag,
                "has_new": _ver_tuple(tag) > _ver_tuple(current),
                "url": data.get("html_url") or GITHUB_RELEASES_URL,
                "notes": str(data.get("body") or "").strip()[:800],
                "via": label, "err": "", "tried": tried}

    # ① 国内直连源优先（配了 Gitee 就走它，不需要任何代理）
    gr = gitee_repo()
    if gr:
        r = hit_api("Gitee 镜像", GITEE_API % gr)
        if r:
            r["url"] = "https://gitee.com/%s/releases" % gr
            return r
        ok, body, err = _gh_get(GITEE_RAW % (gr, GITEE_BRANCH), timeout,
                                accept="text/plain")
        if not ok and GITEE_BRANCH != "master":
            ok, body, err = _gh_get(GITEE_RAW % (gr, "master"), timeout,
                                    accept="text/plain")
        if ok:
            v = _ver_from_readme(body)
            if v:
                _net_log("  [v] %-20s 成功 → v%s" % ("Gitee 镜像(README)", v))
                return {"ok": True, "latest": v,
                        "has_new": _ver_tuple(v) > _ver_tuple(current),
                        "url": "https://gitee.com/%s" % gr, "notes": "",
                        "via": "Gitee 镜像", "err": "", "tried": tried}
        else:
            tried.append("Gitee 镜像 → %s" % err)
            _net_log("  [x] %-20s %s" % ("Gitee 镜像", err))

    r = hit_api(GH_API_MIRRORS[0][0], GH_API_MIRRORS[0][1])
    if r:
        return r
    for purl in local_proxies()[:4]:
        r = hit_api("经 %s" % purl, GH_API_MIRRORS[0][1], proxy=purl)
        if r:
            return r
    for label, url in GH_API_MIRRORS[1:]:
        r = hit_api(label, url)
        if r:
            return r
    for label, tpl in GH_README_MIRRORS:
        for br in GH_BRANCHES:
            if time.time() > deadline:
                break
            ok, body, err = _gh_get(tpl.format(br=br), timeout, accept="text/plain")
            if not ok:
                tried.append("%s(%s) → %s" % (label, br, err))
                continue
            v = _ver_from_readme(body)
            if v:
                _net_log("  [v] %-20s README 兜底 → v%s" % (label, v))
                return {"ok": True, "latest": v,
                        "has_new": _ver_tuple(v) > _ver_tuple(current),
                        "url": GITHUB_RELEASES_URL, "notes": "",
                        "via": "%s（README）" % label, "err": "", "tried": tried}
    err = "；".join(tried[-3:]) if tried else "没有可用通道"
    _net_log("  [x] 全部通道失败：%s" % err)
    return {"ok": False, "latest": "", "has_new": False,
            "url": GITHUB_RELEASES_URL, "notes": "", "via": "",
            "err": err, "tried": tried}


