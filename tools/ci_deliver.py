# -*- coding: utf-8 -*-
"""WinToolbox CI 一键交付脚本。

把「审计 → 回归 → 打包 → 分发 → md5 核验 → 同步源码包 → 打 zip → 摘要」固化成一条命令：

    <venv>/python.exe tools/ci_deliver.py                # 全流程
    <venv>/python.exe tools/ci_deliver.py --skip-tests   # 跳过审计 + 回归（显著标注）
    <venv>/python.exe tools/ci_deliver.py --preflight-only  # 只跑环境预检

铁律：
  * 任一步失败立即 sys.exit(1)，中文报错并指出失败在哪一步；
  * PyInstaller 必须 --distpath/--workpath 指向 %TEMP% 下的临时目录（项目 build 目录
    被安全中心保护，直接写入必失败）；
  * 覆盖已存在的 exe 前先 os.remove（避免「复制成功但实为旧文件」或占用导致的假成功）；
  * 六处分发位置的 md5 全部一致才算交付成功。
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

# ---- 固定常量（项目铁律：venv 解释器 / PyInstaller 路径写死）----
PY = r"C:\Users\29566\.workbuddy\binaries\python\envs\wintoolbox\Scripts\python.exe"
PYI = r"C:\Users\29566\.workbuddy\binaries\python\envs\wintoolbox\Scripts\pyinstaller.exe"

HERE = os.path.dirname(os.path.abspath(__file__))   # tools/
ROOT = os.path.dirname(HERE)                        # WinToolbox 项目根
BASE = os.path.dirname(ROOT)                        # D:\\桌面\\电脑调试软件

# 6 处分发位置（相对 BASE）。目录不存在时 preflight 直接失败，绝不静默 makedirs。
# ⚠️ 版本目录名从 version.py 动态取（2026-12-14 改造）—— 升版只改 version.py 一处，
#    不会再出现「升了版本号、TARGETS 还写死旧目录」把新 exe 覆盖进旧版本备份的事故。
#    （原实现硬编码 r"1.6\win系统工具箱.exe" 等 3 条，每次升版必须手改，漏改即事故。）

AUDIT_TIMEOUT = 900
REGRESS_TIMEOUT = 1800
SMOKE_BTN_TIMEOUT = 600
MULTICONFIG_TIMEOUT = 1800
BUILD_TIMEOUT = 1800
MAX_EXE_MB = 40

sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import build_exe  # noqa: E402  复用 ensure_upx() / app_version()

import make_zip              # noqa: E402  收尾链路：打 zip（同目录）
import sync_source_package   # noqa: E402  收尾链路：同步源码包（同目录）


def _resolve_version():
    """版本号：优先 build_exe.app_version()（读 version.py）；拆分后 APP_VER 已
    从 app.py 搬到 ui_base.py，1.6 收尾又收敛到零依赖的 version.py —— 兜底同样
    读 version.py，两条路同源，任何一条命中都返回同一版本号。"""
    v = build_exe.app_version()
    if v:
        return v
    p = os.path.join(ROOT, "version.py")
    if os.path.isfile(p):
        import re
        with open(p, encoding="utf-8") as f:
            m = re.search(r'^APP_VER\s*=\s*["\']([^"\']+)["\']', f.read(), re.M)
            if m:
                return m.group(1)
    return v


VERSION = _resolve_version()

# 版本目录名 / 绿色版目录名 / GitHub 上传目录名，全部由 VERSION 派生
_SLUG = "win系统工具箱%s" % VERSION
TARGETS = (
    r"WinToolbox\win系统工具箱.exe",
    r"WinToolbox\dist\win系统工具箱.exe",
    os.path.join(VERSION, "win系统工具箱.exe"),
    os.path.join(VERSION, _SLUG, "win系统工具箱.exe"),
    os.path.join(VERSION, "github上传%s" % VERSION, "win系统工具箱.exe"),
    r"win系统工具箱.exe",
)

_STEPS = []          # [(步骤名, 耗时秒, 备注)]


def _log(msg=""):
    print(msg, flush=True)


def _fail(where, why):
    print("[失败] 步骤「%s」：%s" % (where, why), flush=True)
    sys.exit(1)


def _step(name, fn):
    """跑一个步骤并计时；抛异常即终止。返回 fn 的返回值。"""
    t0 = time.time()
    _log("\n== %s ==" % name)
    try:
        note = fn()
    except Exception as e:                       # 任何一步失败 → 立即终止
        _STEPS.append((name, time.time() - t0, "失败"))
        _fail(name, "%s: %s" % (type(e).__name__, e))
    elapsed = time.time() - t0
    _STEPS.append((name, elapsed, note or ""))
    _log("完成 %s（%.1f 秒）" % (name, elapsed))
    return note


def preflight(targets=TARGETS):
    """环境预检：解释器 / PyInstaller / 入口 / 6 处分发目录缺一不可。"""
    errs = []
    if not os.path.isfile(PY):
        errs.append("找不到 venv 解释器：%s" % PY)
    if not os.path.isfile(PYI):
        errs.append("找不到 PyInstaller：%s" % PYI)
    if not os.path.isfile(os.path.join(ROOT, "portable.spec")):
        errs.append("找不到打包配置：portable.spec")
    if not os.path.isfile(os.path.join(ROOT, "app.py")):
        errs.append("找不到程序入口：app.py")
    for rel in targets:
        d = os.path.dirname(os.path.join(BASE, rel))
        if not os.path.isdir(d):
            errs.append("分发目录不存在：%s" % d)
    if errs:
        for e in errs:
            print("  [预检失败] " + e)
        raise RuntimeError("共 %d 项预检未通过" % len(errs))
    _log("  venv 解释器：OK")
    _log("  PyInstaller：OK")
    _log("  portable.spec / app.py：OK")
    _log("  6 处分发目录：OK")
    return VERSION


def _run_cmd(cmd, timeout, cwd=ROOT):
    """跑子进程，返回 (rc, 合并输出)。超时返回 rc=-1。"""
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return -1, "（子进程超时 %d 秒）" % timeout
    return r.returncode, (r.stdout or "") + "\n" + (r.stderr or "")


def run_audit():
    rc, out = _run_cmd([PY, "-u", os.path.join("tests", "audit_features.py")],
                       AUDIT_TIMEOUT)
    if rc != 0 or "[FAIL]" in out:
        _log("审计输出尾部：\n" + out[-1600:])
        raise RuntimeError("代码审计未通过（rc=%d）" % rc)
    _log("代码审计通过")
    return ""


def _run_regress_once():
    return _run_cmd([PY, "-u", os.path.join("tests", "regress_all.py")],
                    REGRESS_TIMEOUT)


def run_regress():
    rc, out = _run_regress_once()
    # regress_all.py 末尾恒 hard_exit(0)（TerminateProcess 强杀，退出码 0），靠输出里的
    # 「[FAIL]」标记判定（audit 的 chk 也用同一标记，两个步骤口径一致）。
    #
    # 段错误 flaky 自愈：长回归（10+ 分钟）期间环境偶发劣化，进程崩 0xC0000005
    # 却无任何 [FAIL] 断言 —— rc 非 0 且输出无 [FAIL] 即「崩溃」而非「逻辑失败」，
    # 此类失败与代码改动零交集、单独重跑即稳定，自动重试一次。
    # rc=-1 是超时（重试只会再超时），[FAIL] 是真失败（重试无用），两者都不重试。
    if rc not in (0, -1) and "[FAIL]" not in out:
        _log("⚠️ 回归进程异常退出（rc=%d）且无 [FAIL] 断言，疑似 flaky 段错误，自动重试一次..." % rc)
        rc2, out2 = _run_regress_once()
        if rc2 == 0 and "[FAIL]" not in out2:
            _log("重试通过（首次崩溃判定为 flaky）")
            return ""
        rc, out = rc2, out2
    if rc != 0 or "[FAIL]" in out:
        _log("回归输出尾部：\n" + out[-1600:])
        raise RuntimeError("回归测试未通过（rc=%d）" % rc)
    _log("回归测试通过")
    return ""


def run_smoke_buttons():
    """全功能穷举冒烟：遍历每页每个按钮 click 一遍，报错数必须为 0。

    与回归互补：回归验「关键路径有没有坏」，穷举验「每个按钮点了会不会炸」
    （缺属性 / None 解引用 / 参数错这类点击即抛的问题）。
    判据：输出含「报错 0」，且无 [FAIL]。
    """
    import re
    rc, out = _run_cmd([PY, "-u", os.path.join("tests", "smoke_all_buttons.py")],
                       SMOKE_BTN_TIMEOUT)
    m = re.search(r"报错 (\d+)", out)
    # 段错误 flaky 自愈：脚本末尾 hard_exit(0)，正常该 rc==0；rc≠0 且输出无 [FAIL]
    # → 判定为退出/中途的 Qt 清理崩溃（与代码改动零交集），自动重试一次。
    # 注意：**不要求**已出汇总（实测会崩在跑完之前的某页，日志停在 [PASS] 中间）。
    if rc not in (0, -1) and "[FAIL]" not in out:
        _log("⚠️ 穷举进程异常退出（rc=%d）且无 [FAIL]，疑似 flaky 段错误，重试一次..." % rc)
        rc, out = _run_cmd([PY, "-u", os.path.join("tests", "smoke_all_buttons.py")],
                           SMOKE_BTN_TIMEOUT)
        m = re.search(r"报错 (\d+)", out)
    bad = (rc != 0) or ("[FAIL]" in out) or (not m) or (int(m.group(1)) != 0)
    if bad:
        _log("按钮穷举输出尾部：\n" + out[-1600:])
        raise RuntimeError("按钮穷举冒烟未通过（rc=%d，%s）"
                           % (rc, m.group(0) if m else "未找到汇总行"))
    _log("按钮穷举冒烟通过（%s）" % m.group(0))
    return m.group(0)


def run_multiconfig():
    """多分辨率 × 深浅主题矩阵（#20）：1366×728 / 1600×860 / 1920×1000 / 1280×690 / 2560×1300 逐页加载检查。

    判据：rc==0，输出含「合计：N/M 通过，0 失败」，且无 [FAIL]。
    段错误 flaky 自愈（同 run_regress / run_smoke_buttons）：rc≠0 且无 [FAIL] → 自动重试一次。
    """
    def _run():
        rc, out = _run_cmd([PY, "-u", os.path.join("tests", "multiconfig_sim.py")],
                           MULTICONFIG_TIMEOUT)
        try:
            os.remove(os.path.join(ROOT, "tests", "_multiconfig_result.txt"))
        except OSError:
            pass
        return rc, out

    rc, out = _run()
    if rc not in (0, -1) and "[FAIL]" not in out:
        _log("⚠️ 多分辨率矩阵进程异常退出（rc=%d）且无 [FAIL]，疑似 flaky 段错误，重试一次..." % rc)
        rc, out = _run()
    m = re.search(r"合计：\d+/\d+ 通过，0 失败", out)
    if rc != 0 or "[FAIL]" in out or not m:
        _log("多分辨率矩阵输出尾部：\n" + out[-1600:])
        raise RuntimeError("多分辨率矩阵未通过（rc=%d）" % rc)
    _log("多分辨率矩阵通过（%s）" % m.group(0))
    return m.group(0)


def run_build(tmp):
    upx = build_exe.ensure_upx()
    _log("UPX：%s" % upx)
    dist = os.path.join(tmp, "dist")
    work = os.path.join(tmp, "build")
    r = subprocess.run([PYI, "--noconfirm", "--upx-dir", upx,
                        "--distpath", dist, "--workpath", work,
                        os.path.join(ROOT, "portable.spec")],
                       cwd=ROOT, capture_output=True, text=True,
                       errors="replace", timeout=BUILD_TIMEOUT)
    if r.returncode != 0:
        _log((r.stdout or "")[-2000:])
        _log((r.stderr or "")[-1500:])
        raise RuntimeError("PyInstaller 构建失败")
    exe = os.path.join(dist, "win系统工具箱.exe")
    if not os.path.isfile(exe):
        raise RuntimeError("构建产物缺失：%s" % exe)
    mb = os.path.getsize(exe) / 1048576.0
    if mb > MAX_EXE_MB:
        raise RuntimeError("exe 超过 %.0fMB 上限（实际 %.2fMB）"
                           % (MAX_EXE_MB, mb))
    _log("exe：%.2f MB" % mb)
    return exe


def _exe_in_use(path):
    """文件是否被占用（Windows 上运行中的 exe 无法以写模式打开）。"""
    try:
        with open(path, "rb+"):
            return False
    except (PermissionError, OSError):
        return True


def run_distribute(exe):
    for rel in TARGETS:
        dst = os.path.join(BASE, rel)
        if os.path.exists(dst):
            try:
                os.remove(dst)                 # 覆盖前先删，防占用/假成功
            except OSError as e:
                # 被占用 → 给明确指引（历史连续 3 次 trash-failed 都是根目录
                # exe 正在运行，笼统的"删除失败"让用户摸不着头脑）
                _hint = ("—— 该文件很可能正在运行，请先关闭 win系统工具箱.exe "
                         "再重试" if _exe_in_use(dst) else "")
                raise RuntimeError("覆盖前删除失败：%s（%s）%s" % (dst, e, _hint))
        shutil.copy2(exe, dst)
        _log("已分发：%s" % dst)
    return ""


def _md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def run_verify():
    hashes = []
    for rel in TARGETS:
        p = os.path.join(BASE, rel)
        if not os.path.isfile(p):
            raise RuntimeError("分发产物缺失：%s" % p)
        hashes.append(_md5(p))
    for rel, h in zip(TARGETS, hashes):
        _log("  %s  %s" % (h, rel))
    if len(set(hashes)) != 1:
        raise RuntimeError("六处分发位置的 md5 不一致")
    return hashes[0]


def _sync_pkg_step():
    """收尾：把源码同步进 1.6\\github上传1.6。返回摘要字符串供 _step 记录。"""
    total, mb = sync_source_package.sync_source_package()
    return "%d 文件 %.2f MB" % (total, mb)


def _zip_step():
    """收尾：把 win系统工具箱1.6\\ 打成 zip。返回 zip md5 供 _step 记录。"""
    md5sum, _mb = make_zip.make_zip()
    return "%s" % md5sum


def main():
    ap = argparse.ArgumentParser(description="WinToolbox 一键交付")
    ap.add_argument("--skip-tests", action="store_true",
                    help="跳过代码审计与回归测试（交付物未跑测试）")
    ap.add_argument("--preflight-only", action="store_true",
                    help="只跑环境预检，验证预检逻辑")
    args = ap.parse_args()

    _log("WinToolbox CI 交付（v%s）" % VERSION)
    _log("项目根：%s" % ROOT)
    _log("分发基目录：%s" % BASE)

    _step("环境预检", preflight)
    if args.preflight_only:
        _log("\n预检通过（--preflight-only，到此为止）")
        return

    if args.skip_tests:
        _log("\n⚠️  --skip-tests：跳过代码审计 / 回归 / 按钮穷举 / 多分辨率矩阵 —— 本交付物未跑测试！")
    else:
        _step("代码审计", run_audit)
        _step("回归测试", run_regress)
        _step("按钮穷举冒烟", run_smoke_buttons)
        _step("多分辨率矩阵", run_multiconfig)

    tmp = tempfile.mkdtemp(prefix="wtb_ci_")
    _log("临时构建目录：%s" % tmp)
    try:
        exe = _step("PyInstaller 打包", lambda: run_build(tmp))
        _step("分发到 6 处", lambda: run_distribute(exe))
        md5sum = _step("md5 六处核验", run_verify)
        _step("同步源码包", _sync_pkg_step)
        zip_md5 = _step("打包 zip", _zip_step)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)   # 失败也清，避免残留大文件

    main_exe = os.path.join(BASE, TARGETS[0])
    size_mb = os.path.getsize(main_exe) / 1048576.0

    _log("\n" + "=" * 60)
    _log("交付摘要")
    _log("  版本：%s" % VERSION)
    _log("  主产物：%s" % main_exe)
    _log("  md5：%s" % md5sum)
    _log("  zip md5：%s" % zip_md5)
    _log("  大小：%.2f MB" % size_mb)
    _log("  每步耗时：")
    for name, sec, note in _STEPS:
        _log("    %-12s %.1f 秒%s" % (name, sec, (" · " + note) if note else ""))
    _log("  六处核验：全部一致")
    if args.skip_tests:
        _log("  测试：已跳过（--skip-tests）")
    else:
        _log("  测试：审计 + 回归 + 按钮穷举 + 多分辨率矩阵 均已通过")
    _log("交付完成")


if __name__ == "__main__":
    main()
