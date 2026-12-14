# -*- coding: utf-8 -*-
"""FPS / 1%Low 监测：捆绑 PresentMon（Intel 开源，MIT），读 stdout 实时算帧统计。

PresentMon 需要管理员（或 Performance Log Users 组）才能开 ETW session；
打包版启动即提权（uac_admin=True），真机可用；沙箱里只能打桩验证解析逻辑。
CSV 列名用表头**动态定位**（`MsBetweenPresents`），不硬编码列索引。
"""
import os
import sys
import time
import threading

_PROC = None
_READER = None
_STATE = {}                 # 共享状态（_LOCK 保护）
_LOCK = threading.Lock()

_FRAME_CAP = 300            # 滑动窗口帧数


def presentmon_path():
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "vendor", "PresentMon.exe")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "vendor", "PresentMon.exe")


def fps_available():
    return os.path.isfile(presentmon_path())


def fps_start(process_name):
    global _PROC, _READER
    if not fps_available():
        return False, "找不到 PresentMon（vendor/PresentMon.exe 缺失）"
    process_name = (process_name or "").strip().rstrip(".exe")
    if not process_name:
        return False, "请输入进程名（如 game.exe）"
    fps_stop()                            # 先停旧的
    import subprocess
    flags = 0x08000000 if os.name == "nt" else 0      # CREATE_NO_WINDOW
    try:
        p = subprocess.Popen(
            [presentmon_path(), "--process_name", process_name,
             "--output_stdout", "--no_console_stats",
             "--terminate_on_proc_exit"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=flags, text=True, encoding="utf-8",
            errors="replace", bufsize=1)
    except OSError as e:
        return False, "启动失败：%s" % e
    with _LOCK:
        _STATE.clear()
        _STATE.update(running=True, process=process_name, started=time.time(),
                      frames=0, ms=[], ms_total=0.0, fps=0.0, avg=0.0,
                      p1=0.0, p01=0.0, err="")
        _PROC = p
    _READER = threading.Thread(target=_read_loop, args=(p,),
                               name="wtb-fps-reader", daemon=True)
    _READER.start()
    return True, "已开始监测 %s" % process_name


def fps_stop():
    global _PROC
    with _LOCK:
        p = _PROC
        _STATE["running"] = False
    if p is not None:
        try:
            p.terminate()
        except Exception:
            pass
        try:
            p.wait(timeout=3)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    _PROC = None


def fps_snapshot():
    with _LOCK:
        return dict(_STATE)


def _read_loop(p):
    col = None
    header = False
    while True:
        try:
            line = p.stdout.readline()
        except Exception:
            break
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        if not header:
            cols = line.split(",")
            header = True
            for i, c in enumerate(cols):
                if c.strip().lower() == "msbetweenpresents":
                    col = i
                    break
            continue
        if col is None:
            continue
        parts = line.split(",")
        if col >= len(parts):
            continue
        try:
            ms = float(parts[col])
        except (ValueError, IndexError):
            continue
        if ms <= 0:
            continue
        _accumulate(ms)


def _accumulate(ms):
    with _LOCK:
        st = _STATE
        st["frames"] += 1
        st["ms"].append(ms)
        if len(st["ms"]) > _FRAME_CAP:
            st["ms"].pop(0)
        window = st["ms"]
        n = len(window)
        if n >= 2:
            recent = window[-30:] if n >= 30 else window
            st["fps"] = 1000.0 * len(recent) / sum(recent)
            st["avg"] = 1000.0 * n / sum(window)
        if n >= 10:
            s = sorted(window)
            k1 = max(1, int(n * 0.01))
            st["p1"] = 1000.0 / (sum(s[-k1:]) / k1)
            k01 = max(1, int(n * 0.001))
            st["p01"] = 1000.0 / (sum(s[-k01:]) / k01)
