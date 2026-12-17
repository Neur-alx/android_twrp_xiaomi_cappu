# Xiaomi Mi Pad 3 (`cappu`) — TWRP 3.7 (`twrp-11`)

Modernized TWRP device tree for **Xiaomi Mi Pad 3** (`cappu`, MediaTek MT8176 / `mt8173` platform), updated for **Android 10+ (System-as-Root)** on the `twrp-11` branch and built reproducibly via GitHub Actions.

- **Original device tree (`twrp-7.1`):** Goayandi (`Goayandi/android_twrp_xiaomi_cappu`)
- **TWRP 3.7 (`twrp-11`) modernization & CI pipeline:** `Neur-alx`

---

## Why Modernization from TWRP 3.2.3-0 (`twrp-7.1`) Was Necessary

The legacy TWRP `3.2.3-0` (Android 7.1.2 / `twrp-7.1` base) could no longer reliably service modern Android 10+ ROMs on `cappu`:

1. **System-as-Root (SAR) & Modern Filesystems / SELinux:**
   - Android 10+ ROMs (e.g. LineageOS 17.1) use System-as-Root (`/system_root`). Legacy `twrp-7.1` lacked `BOARD_BUILD_SYSTEM_ROOT_IMAGE` support, modern `ext4`/SELinux context tools, and `/system_root` + `/system_image` fstab/flags mappings.
2. **Lineage Recovery USB-EOF & AIO-Korruption vs. `3.18.121-YAEL` + Synchrones `adbd` (`f_fs`):**
   - Android 10/11 `adbd` nutzt standardmäßig Linux-AIO (`UsbFfsConnection` mit `kUsbReadQueueDepth = 8`), was auf dem MediaTek-MT8176-`mu3d`/`f_fs`-Treiber (Linux `3.18`) bei großen Transfers (`adb push`) zu stillem Datenverlust (`SHA-256`-Abweichungen) oder `failed to read copy response: EOF` (`offline`) führt.
   - Dieser Tree kombiniert TWRP 3.7 (`twrp-11`) mit dem bewährten `3.18.121-YAEL`-Kernel **und** einem gezielten Sync-FunctionFS-Patch ([patches/adbd-sync-ffs.py](patches/adbd-sync-ffs.py), aktiv über `sys.usb.ffs.aio_compat=1`), der `adbd` auf synchrones `BlockingConnection`-`read`/`write` ohne AIO umstellt, sowie `mt_usb/cmode=1` und `/dev/block/platform/soc/11230000.mmc/by-name/*`.
3. **Working `/data` & Settings Persistence (`/data/media/0/TWRP/.twrps`):**
   - Disabled broken legacy MTK FDE/Keymaster (`TW_INCLUDE_CRYPTO := false`) so `/data` mounts cleanly and TWRP settings persist across reboots.
4. **Passwordless `adb root` Out of the Box:**
   - Configured `twrp_cappu-eng` with explicit `ro.adb.secure=0`, `ro.secure=0`, `ro.debuggable=1`, `service.adb.root=1`, and `persist.sys.usb.config=mtp,adb` (no RSA authorization prompt in recovery).
5. **Reproducible Zero-Local-Storage CI Build:**
   - Migrated from the deprecated `twrp-7.1` Omni manifest to `minimal-manifest-twrp/platform_manifest_twrp_aosp` (`twrp-11`) with an automated `.github/workflows/build-twrp.yml` workflow (`ubuntu-22.04`) including post-build ramdisk & property sanity checks.

---

## Device Specifications

| Component | Specification |
|---|---|
| SoC / Platform | MediaTek MT8176 (Hexa-Core Cortex-A72 + Cortex-A53) / `mt8173` |
| GPU | PowerVR GX6250 |
| RAM / Storage | 4 GB RAM / 64 GB eMMC |
| Display | 7.9" 1536x2048 (`BGRA_8888` fbdev) |
| Shipped / Target OS | Shipped MIUI (Android 7.0) → Target Android 10 (SAR) |
| Boot / Recovery Size | 64 MB (`67108864` bytes), standard AOSP header (`pagesize=2048`, no MTK 512B header) |

---

## Building via GitHub Actions (Recommended)

Push to `twrp-11` or run **Actions → Build TWRP 3.7 (twrp-11) for Xiaomi Mi Pad 3 (cappu) → Run workflow** (`workflow_dispatch`).
The workflow syncs `platform_manifest_twrp_aosp` (`twrp-11`) shallowly, builds `twrp_cappu-eng`, verifies partition size, boot header offsets, fstab, and `adb root` properties inside the ramdisk, and uploads `recovery.img` + `SHA256SUMS` as an artifact.

## Manual Local Build

```bash
mkdir twrp && cd twrp
repo init --depth=1 --groups=all,-notdefault,-device,-darwin,-x86,-mips \
  -u https://github.com/minimal-manifest-twrp/platform_manifest_twrp_aosp.git -b twrp-11
repo sync -c --no-clone-bundle --no-tags --force-sync -j$(nproc --all)

git clone -b twrp-11 https://github.com/Neur-alx/android_twrp_xiaomi_cappu.git device/xiaomi/cappu

export ALLOW_MISSING_DEPENDENCIES=true
source build/envsetup.sh
lunch twrp_cappu-eng
mka recoveryimage -j$(nproc --all)
```

---

## Credits

- **Goayandi** — original `cappu` TWRP device tree & `3.18.121-YAEL` kernel
- **TeamWin** — TWRP (`twrp-11`)
- **Abobo7** — Android 10 (`lineage-17.1`) partition & hardware reference for `cappu`
- **Neur-alx** — `twrp-11` (TWRP 3.7) modernization, SAR/fstab/USB fixes & GitHub Actions CI
- **Team M.A.D** & **rakomancha** — original MT817x bringup references
