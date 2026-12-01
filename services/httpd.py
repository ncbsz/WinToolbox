# -*- coding: utf-8 -*-
"""HTTP 服务层（只读 API + 静态页 + 启动入口）。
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

try:
    import winreg
except ImportError:
    winreg = None


from services._win import (
    ROOT,
    is_admin,
    run,
    reg_write,
    reg_delete,
)

from services.hw import (
    sys_basic,
    mem_status,
    disks,
    uptime_seconds,
    cpu_percent,
)

from services.net import (
    net_info,
    dns_test,
    ping_host,
)

from services.software import (
    list_software,
    list_startup,
    list_services,
)

from services.journal import (
    journal_load,
    journal_save,
    snapshot_and_apply,
    restore_rules,
)


def _srv():
    """惰性取 server 模块（避免 services -> server 的模块加载环）。"""
    import server
    return server


WEB = os.path.join(ROOT, "web")

HOST, PORT = "127.0.0.1", 8760


if not os.path.isdir(WEB):
    os.makedirs(WEB, exist_ok=True)


MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
        ".woff2": "font/woff2"}



class Handler(BaseHTTPRequestHandler):
    server_version = "WinToolbox/1.0"

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path

        if p.startswith("/api/"):
            try:
                return self.api_get(p, q)
            except Exception as e:
                return self._json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)

        rel = p.lstrip("/") or "index.html"
        full = os.path.normpath(os.path.join(WEB, rel))
        if not full.startswith(WEB) or not os.path.isfile(full):
            return self._json({"ok": False, "error": "not found"}, 404)
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(os.path.splitext(full)[1].lower(),
                                                  "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._json({"ok": False, "error": "not found"}, 404)
        try:
            return self.api_post(u.path, self._body())
        except Exception as e:
            return self._json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)

    # ---------------- GET ----------------
    def api_get(self, p, q):
        if p == "/api/health":
            return self._json({"ok": True, "data": {"admin": is_admin(), "python": sys.version.split()[0]}})

        if p == "/api/sysinfo":
            b = sys_basic()
            m = mem_status()
            return self._json({"ok": True, "data": {
                "os": {"caption": b["caption"], "version": b["version"], "arch": b["arch"]},
                "cpu": b["cpu"], "cores": b["cores"], "logical": b["logical"],
                "mem": {"total": m.ullTotalPhys, "avail": m.ullAvailPhys},
                "disks": disks(), "uptime": uptime_seconds(), "admin": is_admin(),
                "host": socket.gethostname(), "user": os.environ.get("USERNAME", ""),
            }})

        if p == "/api/metrics":
            m = mem_status()
            return self._json({"ok": True, "data": {
                "cpu": round(cpu_percent(), 1),
                "mem": round((m.ullTotalPhys - m.ullAvailPhys) * 100.0 / m.ullTotalPhys, 1),
                "mem_total": m.ullTotalPhys, "mem_used": m.ullTotalPhys - m.ullAvailPhys,
            }})

        if p == "/api/perf":
            return self._json({"ok": True, "data": _srv().perf_stats()})

        if p == "/api/netinfo":
            return self._json({"ok": True, "data": net_info()})

        if p == "/api/processes":
            limit = int(q.get("limit", ["50"])[0])
            return self._json({"ok": True, "data": _srv().list_processes(limit)})

        if p == "/api/rules":
            return self._json({"ok": True, "data": _srv().load_rules_with_state()})

        if p == "/api/software":
            return self._json({"ok": True, "data": list_software()})

        if p == "/api/startup":
            return self._json({"ok": True, "data": list_startup()})

        if p == "/api/services":
            return self._json({"ok": True, "data": list_services()})

        if p == "/api/network/diagnose":
            return self._json({"ok": True, "data": _srv().net_diagnose()})

        if p == "/api/cleanup/scan":
            return self._json({"ok": True, "data": _srv().scan_junk()})

        if p == "/api/policies/scan":
            return self._json({"ok": True, "data": _srv().policies_scan()})

        if p == "/api/network/dns":
            return self._json({"ok": True, "data": dns_test(q.get("mode", ["mixed"])[0])})

        if p == "/api/network/ping":
            return self._json({"ok": True, "data": ping_host(q.get("host", ["www.baidu.com"])[0])})

        return self._json({"ok": False, "error": "unknown endpoint " + p}, 404)

    # ---------------- POST ----------------
    def api_post(self, p, body):
        if p == "/api/memory/trim":
            mode = body.get("mode", "all")
            if mode == "all":
                ok, total = _srv().trim_all()
                return self._json({"ok": True, "data": {"trimmed": ok, "total": total}})
            pid = int(body.get("pid", 0))
            ok = _srv().trim_process(pid)
            return self._json({"ok": True, "data": {"pid": pid, "ok": ok}})

        if p == "/api/optimize/apply":
            rules = _srv().load_rules()
            return self._json({"ok": True, "data": snapshot_and_apply(rules, body.get("ids", []))})

        if p == "/api/optimize/restore":
            rules = _srv().load_rules()
            return self._json({"ok": True, "data": restore_rules(rules, body.get("ids", []))})

        if p == "/api/optimize/undo":
            j = journal_load()
            if not j:
                return self._json({"ok": False, "error": "没有可撤销的记录"}, 400)
            entry = j.pop(0)
            journal_save(j)
            fixed = 0
            for it in entry["items"]:
                try:
                    if it["existed"]:
                        reg_write(it["key"], it["value"], it["type"], it["data"])
                    else:
                        reg_delete(it["key"], it["value"])
                    fixed += 1
                except Exception:
                    pass
            return self._json({"ok": True, "data": {"time": entry["time"], "restored": fixed}})

        if p == "/api/soft/uninstall":
            cmd = body.get("cmd") or ""
            if not cmd:
                return self._json({"ok": False, "error": "缺少卸载命令"}, 400)
            if cmd.lower().startswith("msiexec"):
                rc, out = run(["cmd", "/c", cmd + " /qn /norestart"], timeout=300)
            else:
                rc, out = run(["cmd", "/c", "start", "", cmd], timeout=60)
            return self._json({"ok": True, "data": {"rc": rc, "note": out.strip()[:300]}})

        if p == "/api/startup/toggle":
            hive, sub, name = body["hive"], body["path"], body["name"]
            enable = bool(body.get("enable"))
            # 与桌面端一致：只改 StartupApproved 标志，不删 Run 值（删了就再也列不出来）
            r = _srv().set_startup_enabled(hive, sub, name,
                                    folder=bool(body.get("folder")), on=enable)
            if not r.get("ok"):
                return self._json({"ok": False, "error": r.get("msg") or "操作失败"}, 400)
            return self._json({"ok": True, "data": {"enable": enable}})

        if p == "/api/service":
            ok, note = _srv().set_service(body["name"], body["action"])
            return self._json({"ok": True, "data": {"ok": ok, "note": note}})

        if p == "/api/network/repair":
            return self._json({"ok": True, "data": _srv().net_repair(body.get("steps", []))})

        if p == "/api/cleanup/clean":
            return self._json({"ok": True, "data": _srv().clean_junk(body.get("ids", []))})

        if p == "/api/policies/fix":
            return self._json({"ok": True, "data": _srv().policies_fix(body.get("paths", []))})

        if p == "/api/win/restart":
            rc, _ = run(["shutdown", "/r", "/t", "30"])
            return self._json({"ok": True, "data": {"scheduled": rc == 0}})

        return self._json({"ok": False, "error": "unknown endpoint " + p}, 404)



def main():
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    url = "http://%s:%d/" % (HOST, PORT)
    print("=" * 62)
    print(" win系统工具箱  ->  %s" % url)
    print(" admin        : %s" % ("yes" if is_admin() else "NO  (run as admin for registry/service changes)"))
    print(" python       : %s" % sys.version.split()[0])
    print(" Ctrl+C to stop")
    print("=" * 62)
    threading.Timer(0.8, lambda: webbrowser.open(url)).start() if not os.environ.get("WTB_NO_BROWSER") else None
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
        srv.shutdown()


if __name__ == "__main__":
    main()
