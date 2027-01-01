# -*- coding: utf-8 -*-
"""同步 GitHub Release 资产与说明（WinToolbox）。

本机没有 gh，全部走 GitHub REST API + 代理（默认 http://127.0.0.1:7897）。
Token 现取现用：`git credential fill` 拿，不落盘、不打印。

用法（在 WinToolbox 目录）：
    python tools/sync_release.py                 # 用 version.py 的版本号，默认代理 7897
    python tools/sync_release.py --version 1.8
    python tools/sync_release.py --proxy http://127.0.0.1:7897
    python tools/sync_release.py --dry-run       # 只读，打印现况不写
    python tools/sync_release.py --no-download   # 跳过最后一步「下载回读 md5」

流程：
  1. GET /repos/<repo>/releases        找 tag == 版本 的 Release（找不到就 POST 新建）
  2. DELETE 旧 assets（同名或全部）
  3. POST uploads.github.com 上传新 exe（WinToolbox-v<版本>.exe）
  4. PATCH body：替换旧 md5 行 + 追加本次更新一栏
  5. GET 回读资产 size/state + 下载回读 md5 与本地一致
"""
import argparse
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BASE = os.path.dirname(ROOT)
EXE = os.path.join(BASE, "win系统工具箱.exe")
REPO = "ncbsz/WinToolbox"
API = "https://api.github.com"
UPLOAD = "https://uploads.github.com"
DEFAULT_PROXY = "http://127.0.0.1:7897"

sys.path.insert(0, ROOT)
from version import APP_VER as _VER  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def md5_bytes(data):
    return hashlib.md5(data).hexdigest()


def gh_token():
    """从 git credential fill 取 token（不落盘、不打印）。"""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(["git", "credential", "fill"],
                           input="protocol=https\nhost=github.com\n\n",
                           capture_output=True, text=True, env=env, timeout=20)
    except Exception as e:
        raise RuntimeError("调用 git credential fill 失败：%r" % (e,))
    if r.returncode != 0:
        raise RuntimeError("git credential fill 返回 %d（没登录过 GitHub？）"
                           % r.returncode)
    kv = {}
    for line in (r.stdout or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k] = v
    tok = kv.get("password") or ""
    if not tok:
        raise RuntimeError("git credential fill 没有返回 password")
    return tok


def _proxy_alive(url, timeout=0.4):
    """TCP 探一下代理端口是否在监听（不在 → 直连，避免 WinError 10061）。"""
    try:
        u = urllib.parse.urlparse(url if "://" in url else "http://" + url)
        host = u.hostname or "127.0.0.1"
        port = u.port or (443 if u.scheme == "https" else 80)
        sk = socket.socket()
        sk.settimeout(timeout)
        try:
            sk.connect((host, port))
            return True
        finally:
            sk.close()
    except Exception:
        return False


def _opener(proxy):
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers)


def _req(opener, method, url, token=None, data=None, headers=None, timeout=60):
    h = {"User-Agent": "WinToolbox-release-sync", "Accept": "application/vnd.github+json"}
    if headers:
        h.update(headers)
    if token:
        h["Authorization"] = "Bearer " + token
    if isinstance(data, (dict, list)):
        data = json.dumps(data).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read()
            return r.status, body
    except urllib.error.HTTPError as e:
        body = b""
        try:
            body = e.read()
        except Exception:
            pass
        return e.code, body


def _json(status_body):
    st, body = status_body
    try:
        return st, json.loads(body.decode("utf-8"))
    except Exception:
        return st, None


def find_release(opener, token, ver, dry_run=False):
    """找 tag == ver 的 Release；没有就新建。返回 (release_dict, created_bool)。"""
    q = urllib.parse.quote("tags/%s" % ver, safe="")
    st, data = _json(_req(opener, "GET", "%s/repos/%s/releases/%s" % (API, REPO, q), token))
    if st == 200 and isinstance(data, dict):
        return data, False
    # 兜底按列表找（tags 接口对带点的 tag 偶有 404）
    st, arr = _json(_req(opener, "GET", "%s/repos/%s/releases?per_page=100" % (API, REPO), token))
    if st == 200 and isinstance(arr, list):
        for r in arr:
            tag = str(r.get("tag_name") or "").lstrip("vV")
            if tag == ver:
                return r, False
    if dry_run:
        print("[dry-run] 找不到 tag %s 的 Release（真实运行会新建）" % ver)
        return None, True
    name = "v%s" % ver
    st, data = _json(_req(opener, "POST", "%s/repos/%s/releases" % (API, REPO), token,
                          data={"tag_name": ver, "name": name,
                                "body": "win系统工具箱 v%s 更新。" % ver,
                                "draft": False, "prerelease": False}))
    if st not in (200, 201) or not isinstance(data, dict):
        raise RuntimeError("新建 Release 失败（HTTP %s）" % st)
    print("已新建 Release v%s（id %s）" % (ver, data.get("id")))
    return data, True


def delete_assets(opener, token, rel, dry_run=False):
    deleted = 0
    for a in rel.get("assets") or []:
        aid, an = a.get("id"), a.get("name")
        if dry_run:
            print("[dry-run] 会删除资产：%s（id %s）" % (an, aid))
            continue
        st, body = _req(opener, "DELETE", "%s/repos/%s/releases/assets/%s" % (API, REPO, aid), token)
        if st not in (200, 204):
            raise RuntimeError("删除旧资产失败：%s（HTTP %s）" % (an, st))
        deleted += 1
        print("已删除旧资产：%s" % an)
    return deleted


def upload_exe(opener, token, rel_id, ver, exe_path, dry_run=False):
    name = "WinToolbox-v%s.exe" % ver
    if dry_run:
        print("[dry-run] 会上传 %s（%.2f MB）为 %s"
              % (exe_path, os.path.getsize(exe_path) / 1048576.0, name))
        return None
    with open(exe_path, "rb") as f:
        data = f.read()
    url = "%s/repos/%s/releases/%s/assets?name=%s" % (
        UPLOAD, REPO, rel_id, urllib.parse.quote(name))
    st, body = _req(opener, "POST", url, token, data=data,
                    headers={"Content-Type": "application/octet-stream"}, timeout=600)
    if st not in (200, 201):
        raise RuntimeError("上传资产失败（HTTP %s）：%s"
                           % (st, body[:300].decode("utf-8", "replace")))
    print("已上传：%s" % name)
    return json.loads(body.decode("utf-8"))


def update_body(opener, token, rel, ver, new_md5, new_size, notes=None, dry_run=False):
    """替换 body 里的旧 md5 / 大小行；追加本次说明（若给了 notes）。"""
    body = str(rel.get("body") or "")
    new_size_mb = new_size / 1048576.0
    # 旧 md5 行模式：md5 `xxxxxxxx` / md5：xxx / md5 xxx
    old_md5s = re.findall(r"md5[`：:\s]+([0-9a-fA-F]{32})", body)
    lines = body.splitlines()
    replaced = False
    out = []
    for ln in lines:
        if not replaced and re.search(r"md5[`：:\s]+[0-9a-fA-F]{32}", ln):
            ln = re.sub(r"(md5[`：:\s]+)[0-9a-fA-F]{32}", r"\g<1>" + new_md5, ln)
            ln = re.sub(r"\d+(?:\.\d+)?\s*MB", "%.2f MB" % new_size_mb, ln, count=1)
            replaced = True
        out.append(ln)
    if not replaced:
        out.append("")
        out.append("下载：%s（%.2f MB，md5 %s）" % (("WinToolbox-v%s.exe" % ver), new_size_mb, new_md5))
    new_body = "\n".join(out).rstrip() + "\n"
    if notes:
        new_body += "\n" + notes.strip() + "\n"
    if new_body.rstrip() == body.rstrip():
        print("Release 说明无需改动（body 未变）")
        return
    if dry_run:
        print("[dry-run] body 将改动（旧 md5 %s -> 新 md5 %s）"
              % (old_md5s[:1] or ["（无）"], new_md5))
        return
    st, data = _json(_req(opener, "PATCH", "%s/repos/%s/releases/%s" % (API, REPO, rel["id"]),
                          token, data={"body": new_body}))
    if st != 200:
        raise RuntimeError("PATCH Release body 失败（HTTP %s）" % st)
    print("已更新 Release 说明")


def _find_release_ro(opener, token, ver):
    """只读查找（不创建）：先 tags 接口，404 再退回列表按 tag 匹配。"""
    q = urllib.parse.quote("tags/%s" % ver, safe="")
    st, data = _json(_req(opener, "GET", "%s/repos/%s/releases/%s" % (API, REPO, q), token))
    if st == 200 and isinstance(data, dict):
        return data
    st, arr = _json(_req(opener, "GET", "%s/repos/%s/releases?per_page=100" % (API, REPO), token))
    if st == 200 and isinstance(arr, list):
        for r in arr:
            if str(r.get("tag_name") or "").lstrip("vV") == ver:
                return r
    return None


def verify(opener, token, ver, new_md5, download=True, dry_run=False):
    rel = _find_release_ro(opener, token, ver)
    if not isinstance(rel, dict):
        raise RuntimeError("回读 Release 失败：找不到 tag %s" % ver)
    assets = rel.get("assets") or []
    print("回读 Release：tag %s · 资产 %d 个" % (rel.get("tag_name"), len(assets)))
    target = None
    for a in assets:
        print("  - %s  %s B  state=%s" % (a.get("name"), a.get("size"), a.get("state")))
        if a.get("name") == "WinToolbox-v%s.exe" % ver:
            target = a
    if download and target and not dry_run:
        url = target.get("browser_download_url")
        req = urllib.request.Request(url, headers={"User-Agent": "WinToolbox-release-sync"})
        with opener.open(req, timeout=600) as r:
            data = r.read()
        got = md5_bytes(data)
        print("下载回读：%s B · md5 %s · %s"
              % (len(data), got, "一致" if got == new_md5 else "不一致！"))
        if got != new_md5:
            raise RuntimeError("下载的资产 md5 与本地不一致")
    return rel


def main():
    ap = argparse.ArgumentParser(description="同步 GitHub Release 资产与说明")
    ap.add_argument("--version", default=_VER, help="版本号（默认 version.py）")
    ap.add_argument("--proxy", default=DEFAULT_PROXY, help="HTTP 代理（默认 %s）" % DEFAULT_PROXY)
    ap.add_argument("--no-proxy", action="store_true", help="不用代理")
    ap.add_argument("--exe", default=EXE, help="本地 exe（默认根目录 win系统工具箱.exe）")
    ap.add_argument("--notes", default="", help="追加到 Release 说明末尾的文字")
    ap.add_argument("--dry-run", action="store_true", help="只读，不写 GitHub")
    ap.add_argument("--no-download", action="store_true", help="跳过下载回读 md5")
    args = ap.parse_args()

    if not os.path.isfile(args.exe):
        raise SystemExit("找不到 exe：%s" % args.exe)
    proxy = None if args.no_proxy else args.proxy
    if proxy and not _proxy_alive(proxy):
        print("提示：代理 %s 连不上，改为直连（如直连 502，请把代理端口改对）" % proxy)
        proxy = None
    opener = _opener(proxy)
    token = gh_token()
    print("仓库：%s · 版本：%s · 代理：%s · 本地 exe：%.2f MB"
          % (REPO, args.version, proxy or "（无）", os.path.getsize(args.exe) / 1048576.0))

    rel, created = find_release(opener, token, args.version, dry_run=args.dry_run)
    if rel is None and args.dry_run:
        print("[dry-run] 到此为止")
        return
    if not created:
        delete_assets(opener, token, rel, dry_run=args.dry_run)
    exe_md5 = md5_file(args.exe)
    exe_size = os.path.getsize(args.exe)
    if args.dry_run:
        upload_exe(opener, token, rel.get("id"), args.version, args.exe, dry_run=True)
        update_body(opener, token, rel, args.version, exe_md5, exe_size,
                    notes=args.notes, dry_run=True)
        print("[dry-run] 完成（未改任何东西）")
        return
    asset = upload_exe(opener, token, rel.get("id"), args.version, args.exe)
    # 回读 body 前先刷新 rel（上传后 body 不变）
    update_body(opener, token, rel, args.version, exe_md5, exe_size, notes=args.notes)
    verify(opener, token, args.version, exe_md5, download=not args.no_download)
    print("Release 同步完成：v%s · md5 %s" % (args.version, exe_md5))


if __name__ == "__main__":
    main()
