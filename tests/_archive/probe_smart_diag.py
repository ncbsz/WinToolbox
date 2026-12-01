"""诊断：为什么磁盘健康度显示 100% / tooltip 里没有 SMART 明细。

⚠️ **必须在管理员环境跑**，否则所有直读都是 None（那就是权限问题本身）：
    右键 PowerShell → 以管理员身份运行，然后：
    C:\\Users\\29566\\.workbuddy\\binaries\\python\\envs\\wintoolbox\\Scripts\\python.exe tests\\probe_smart_diag.py

只读：只用 IOCTL_STORAGE_QUERY_PROPERTY / ATA PASS-THROUGH 读 SMART，
不会改盘上任何东西，也不写注册表/配置。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as S                                    # noqa: E402


def main():
    print("=" * 70)
    print("管理员权限：%s" % S.is_admin())
    if not S.is_admin():
        print("⚠️ 非管理员 —— 下面的直读结果全为 None，先提权再跑才看得出真问题")
    print("=" * 70)

    # 1) 物理盘清单（先看 bus 类型，判断该走 NVMe 还是 ATA 通道）
    rc, out = S.ps("Get-PhysicalDisk | Select-Object DeviceId,FriendlyName,"
                   "MediaType,BusType,HealthStatus,OperationalStatus | "
                   "ConvertTo-Json -Compress", timeout=40)
    print("\n--- Get-PhysicalDisk ---")
    print((out or "").strip()[:1500] or "（读不到）")

    # 2) disk_smart 的最终结果（界面就是拿这个显示的）
    rows = S.disk_smart(force=True)
    print("\n--- disk_smart() 最终结果（界面数据源）---")
    for r in rows:
        dev = r.get("dev")
        print("\n磁盘 %s  %s" % (dev, r.get("name")))
        print("   bus=%s  media=%s  health=%s" % (r.get("bus"), r.get("media"),
                                                  r.get("health")))
        print("   wear=%r  hours=%r  temp=%r" % (r.get("wear"), r.get("hours"),
                                                 r.get("temp")))
        print("   media_err=%r  pending=%r  uncorr=%r  spare=%r"
              % (r.get("media_err"), r.get("pending"), r.get("uncorr"),
                 r.get("spare")))
        print("   >>> health_pct=%r  verdict=%r  predict_fail=%s  nvme=%s  ata=%s"
              % (r.get("health_pct"), r.get("verdict"),
                 r.get("predict_fail"), r.get("nvme"), r.get("ata")))

        # 3) 两条直读通道各自单跑一次（失败=None，能区分"哪条没通"）
        nv = S._nvme_smart(dev)
        at = S._ata_smart(dev)
        print("   NVMe 直读：%s" % ("None（失败）" if not nv else nv))
        print("   ATA  直读：%s" % ("None（失败/不适用）" if not at else at))

        # 4) CreateFileW 能否打开这块盘（区分"没权限"和"驱动不支持"）
        try:
            h = S._k32.CreateFileW(r"\\.\PhysicalDrive%s" % dev,
                                   0x80000000 | 0x40000000, 0x1 | 0x2,
                                   None, 3, 0, None)
            ok = bool(h) and h != S._INVALID_HANDLE
            print("   打开 \\\\.\\PhysicalDrive%s：%s"
                  % (dev, "可以" if ok else
                     "失败 err=%s" % S.ctypes.get_last_error()))
            if ok:
                S._k32.CloseHandle(h)
        except Exception as e:
            print("   打开设备异常：%r" % (e,))

    # 5) 驱动侧原始计数器（界面在直读失败时会退回它 —— Wear 常恒为 0）
    rc, out = S.ps(
        "Get-PhysicalDisk | ForEach-Object { $r = Get-StorageReliabilityCounter "
        "-PhysicalDisk $_ -ErrorAction SilentlyContinue; "
        "[pscustomobject]@{dev=[int]$_.DeviceId; wear=$(if($r){$r.Wear}else{$null}); "
        "hours=$(if($r){$r.PowerOnHours}else{$null}); "
        "temp=$(if($r){$r.Temperature}else{$null})} } | ConvertTo-Json -Compress",
        timeout=40)
    print("\n--- Get-StorageReliabilityCounter（回退数据源，Wear 常恒为 0）---")
    print((out or "").strip()[:800] or "（读不到）")

    print("\n" + "=" * 70)
    print("怎么读这份结果：")
    print("  · 某盘 nvme=True 且 wear 有值  → 直读通了，健康度可信")
    print("  · nvme=False 但 bus 是 NVMe   → NVMe 直读失败（看上面打开设备是否 err=5）")
    print("  · wear=0 且 nvme/ata 都是 False → 这个 0 来自驱动回退，**不可信**")
    print("    （就是「健康 100%」的来源，会把人骗过去）")
    print("=" * 70)


if __name__ == "__main__":
    main()
