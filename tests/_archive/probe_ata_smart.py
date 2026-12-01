# -*- coding: utf-8 -*-
"""真机探针：ATA SMART 直读（SATA 机械盘 / SATA SSD / USB 桥接盘）。

跑法（管理员权限才有意义，普通权限打不开 \\\\.\\PhysicalDriveN）：
    <venv>/python.exe tests/probe_ata_smart.py

只做三件事：
  1. 遍历 \\\\.\\PhysicalDrive0..7，逐个调 server._ata_smart()，看三层回退到哪一层；
  2. 调一次 server.disk_smart()，把每块盘命中的 wear / hours / media_err /
     pending / uncorr / temp 打出来，验证「直读值真的接进了健康度体系」；
  3. 打印 _disk_health_verdict 的结论，确认「待映射扇区 > 0 → 注意」生效。

安全边界：**只读**。CreateFile + DeviceIoControl 读 SMART READ DATA，
不写任何 ATA SET 命令、不改注册表、不写用户配置、不落盘。
读不到（NVMe 盘 / RAID 虚拟盘 / 桥接芯片不认 ATA）是**正常结果**，如实打印，
绝不造数据把输出"做漂亮"。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server as S

# 本探测直接用到的三个结构体大小，顺便当一次 ABI 自检：
# x64 上 ATA_PASS_THROUGH_DIRECT 必须是 48、SCSI_PASS_THROUGH_DIRECT 必须是 56。
# 一旦有人给结构体加了 _pack_ = 1，这里立刻能看出来（ioctl 会报参数错误）。
EXPECT = {"ATA_PASS_THROUGH_DIRECT": 48, "SCSI_PASS_THROUGH_DIRECT": 56}


def _abi_check():
    """校验两个 ioctl 结构体的 sizeof —— 对齐错了 ioctl 一定失败。"""
    ok = True
    for name, want in EXPECT.items():
        sz = S.ctypes.sizeof(getattr(S, "_" + name))
        flag = "OK" if sz == want else "!! 期望 %d" % want
        print("  sizeof(%s) = %d  %s" % (name, sz, flag))
        if sz != want:
            ok = False
    return ok


def _diag(no):
    """给「读不到」补一句**真实原因**（不猜测）：CreateFileW 的 Win32 错误码。

    非管理员时 CreateFileW 会直接失败（错误 5 = 拒绝访问 / 2 = 找不到设备），
    这种情况在探针里必须和「盘真的不认 ATA」区分开，否则报告会误导人。
    """
    try:
        S.ctypes.set_last_error(0)
        h = S._k32.CreateFileW(r"\\.\PhysicalDrive%d" % no,
                               0x80000000 | 0x40000000, 0x1 | 0x2,
                               None, 3, 0, None)
        err = S.ctypes.get_last_error()
        if h and h != S._INVALID_HANDLE:
            S._k32.CloseHandle(h)
            return "句柄可打开 → 失败在 DeviceIoControl（非 ATA 盘 / 桥接不认 ATA）"
        _m = {2: "找不到设备（盘不存在/已拔出）", 5: "拒绝访问（需管理员）",
              32: "文件被占用（盘正忙）"}
        return "CreateFileW 失败 err=%d %s" % (err, _m.get(err, ""))
    except Exception as exc:
        return "诊断自身异常 %r" % (exc,)


def _probe_raw():
    """逐个物理盘直读，返回 {盘号: 解析结果|None}。"""
    out = {}
    for no in range(8):
        try:
            res = S._ata_smart(no)
        except Exception as exc:                      # 探针不该因为一块盘炸掉整轮
            print("  PhysicalDrive%d → 异常 %r（已按失败处理）" % (no, exc))
            res = None
        out[no] = res
        if not res:
            print("  PhysicalDrive%d → None ｜ %s" % (no, _diag(no)))
            continue
        print("  PhysicalDrive%d → 磨损 %s%% · 通电 %s h · 温度 %s · "
              "重映射 %s · 待映射 %s · 不可校正 %s · health_ok=%s"
              % (no, res.get("wear"), res.get("hours"), res.get("temp"),
                 res.get("media_err"), res.get("pending"), res.get("uncorr"),
                 res.get("health_ok")))
    return out


def _probe_disk_smart():
    """跑一次 disk_smart()，看直读值有没有真的落到行里。"""
    try:
        rows = S.disk_smart(force=True) or []
    except Exception as exc:
        print("  disk_smart() 抛异常：%r" % (exc,))
        return []
    if not rows:
        print("  disk_smart() 返回空列表（PowerShell 不可用？）")
        return []
    for r in rows:
        print("  [%s] %s (%s/%s)"
              % (r.get("dev"), r.get("name") or "?", r.get("bus") or "?",
                 r.get("media") or "?"))
        print("      nvme=%s ata=%s wear=%s hours=%s temp=%s"
              % (bool(r.get("nvme")), bool(r.get("ata")),
                 r.get("wear"), r.get("hours"), r.get("temp")))
        print("      media_err=%s pending=%s uncorr=%s"
              % (r.get("media_err"), r.get("pending"), r.get("uncorr")))
        print("      health_pct=%s verdict=%s health=%s"
              % (r.get("health_pct"), r.get("verdict"), r.get("health")))
    return rows


def main():
    print("=" * 62)
    print("ATA SMART 真机探针（只读，不改系统）")
    print("=" * 62)
    print("ioctl 常量：ATA_PASS_THROUGH_DIRECT=0x%08X  "
          "SCSI_PASS_THROUGH_DIRECT=0x%08X"
          % (S._IOCTL_ATA_PASS_THROUGH_DIRECT, S._IOCTL_SCSI_PASS_THROUGH_DIRECT))
    try:
        _adm = bool(S.ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        _adm = False
    print("管理员权限：%s%s" % (_adm, "" if _adm else "（直读必然读不到，属预期）"))
    print("结构体 ABI 自检：")
    abi_ok = _abi_check()

    print()
    print("-- 直读 PhysicalDrive0..7 --")
    raw = _probe_raw()
    hit = [no for no, v in raw.items() if v]
    print("  直读成功 %d / 8 块" % len(hit))

    print()
    print("-- disk_smart() 接入验证 --")
    rows = _probe_disk_smart()

    print()
    print("-- 健康度判定（含新增 pending/uncorr 口径）--")
    print("  纯函数自检 pending=2 → %r"
          % (S._disk_health_verdict({"wear": 13, "spare": 100, "pending": 2}),))
    print("  纯函数自检 uncorr=1  → %r"
          % (S._disk_health_verdict({"wear": 13, "spare": 100, "uncorr": 1}),))
    print("  纯函数自检 干净盘    → %r"
          % (S._disk_health_verdict({"wear": 13, "spare": 100}),))

    print()
    print("=" * 62)
    print("结论：结构体 ABI %s；直读命中 %d 块；disk_smart 行数 %d"
          % ("正常" if abi_ok else "异常（ioctl 必失败，先查对齐）", len(hit), len(rows)))
    if not hit:
        print("提示：本机没有可直读的 ATA 盘（全 NVMe / 或未以管理员运行），"
              "这是**预期结果**，不是故障。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
