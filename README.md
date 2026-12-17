# Xiaomi Mi Pad 3 (`cappu`) — TWRP 3.7 (`twrp-11`)

Modernized TWRP device tree for **Xiaomi Mi Pad 3** (`cappu`, MediaTek MT8176 / `mt8173` platform), updated for **Android 10+ (System-as-Root)** on the `twrp-11` branch and built reproducibly via GitHub Actions.

- **Original device tree (`twrp-7.1`):** Goayandi (`Goayandi/android_twrp_xiaomi_cappu`)
- **TWRP 3.7 (`twrp-11`) modernization & USB/SAR fixes:** `Neur-alx`

---

## Key Improvements over Legacy TWRP 3.2.3-0 (`twrp-7.1`)

1. **System-as-Root (SAR) & Modern Partitions:**
   - Supports Android 10+ System-as-Root (`/system_root` + `/system_image`), modern `ext4`/SELinux contexts, and canonical MediaTek eMMC paths (`/dev/block/platform/soc/11230000.mmc/by-name/*` plus legacy `mtk-msdc.0` symlink).
2. **Synchronous FunctionFS `adbd` / `minadbd` Fix (No AIO Corruption/EOF on Linux 3.18 `mu3d`):**
   - Android 10/11 `adbd` defaults to Linux AIO (`UsbFfsConnection`), which causes silent block corruption or `failed to read copy response: EOF` during large `adb push` / `adb sideload` transfers on the MT8176 `3.18` `mu3d`/`f_fs` USB gadget driver.
   - [patches/adbd-sync-ffs.py](patches/adbd-sync-ffs.py) patches `system/core/adb/daemon/usb.cpp` (affecting both `adbd` and `minadbd`) with `UsbFfsSyncConnection` (`BlockingConnectionAdapter`, `FUNCTIONFS_CLEAR_HALT` on `Close()`/`Reset()`), activated by `sys.usb.ffs.aio_compat=1`.
   - Verified with 1.17 GiB `adb push` transfers (both with and without `-Z`) at ~21–23 MB/s with bit-for-bit matching SHA-256 checksums.
3. **Clean Out-of-the-Box USB / MTP Lifecycle:**
   - Boots with `sys.usb.config=adb` (`18D1:D001`) so `TWPartitionManager::Enable_MTP()` manages `mtp,adb` (`18D1:D002`) strictly when `tw_mtp_enabled=1` (the TWRP default) and leaves `adb`-only active when MTP is disabled in TWRP settings (avoiding dead MTP interfaces and host USB reset loops).
   - Forces peripheral mode via `/sys/devices/platform/mt_usb/cmode = 1`.
4. **Working `/data` & Persistent Settings:**
   - Uses `TW_INCLUDE_CRYPTO := false` so `/data` and `/data/media/0/TWRP/.twrps` mount and persist across reboots cleanly on unencrypted `cappu` setups.
5. **Passwordless `adb root` & Reproducible CI:**
   - Configured with `ro.adb.secure=0`, `ro.secure=0`, `ro.debuggable=1`, `service.adb.root=1`.
   - Automated `.github/workflows/build-twrp.yml` (`ubuntu-22.04`) builds `twrp_cappu-eng` from `minimal-manifest-twrp/platform_manifest_twrp_aosp` (`twrp-11`) and validates boot header offsets, partition size (`<= 64 MiB`), ramdisk fstab/properties, and `UsbFfsSyncConnection` in both `adbd` and `minadbd`.

---

## Device Specifications

| Component | Specification |
|---|---|
| SoC / Platform | MediaTek MT8176 (Hexa-Core Cortex-A72 + Cortex-A53) / `mt8173` |
| Kernel | `3.18.121-YAEL-kernel` (prebuilt `Image.gz-dtb`) |
| GPU | PowerVR GX6250 |
| RAM / Storage | 4 GB RAM / 64 GB eMMC |
| Display | 7.9" 1536x2048 (`BGRA_8888` fbdev) |
| Boot / Recovery Partition | 64 MiB (`67108864` bytes), standard AOSP boot header (`pagesize=2048`, no MTK 512B header) |

---

## Installation (Unlocked Bootloader Required)

> **Note:** Stock `lk` bootloader on `cappu` does **not** support `fastboot boot` (`FAILED (remote: 'unknown command')`) and `fastboot reboot recovery` boots normal Android.

1. Verify checksum of the downloaded `recovery.img` against `SHA256SUMS`:
   ```bash
   sha256sum -c SHA256SUMS
   ```
2. Boot the tablet into fastboot mode (**Vol- + Power** or `adb reboot bootloader`) and flash recovery:
   ```bash
   fastboot flash recovery recovery.img
   fastboot reboot
   ```
3. Immediately hold **Vol+ + Power** during reboot to enter TWRP directly (or run `adb reboot recovery` from Android).

---

## Building via GitHub Actions (Recommended)

Push to `twrp-11` or run **Actions → Build TWRP 3.7 (twrp-11) for Xiaomi Mi Pad 3 (cappu) → Run workflow** (`workflow_dispatch`).
The workflow syncs `platform_manifest_twrp_aosp` (`twrp-11`) shallowly, applies `patches/adbd-sync-ffs.py`, builds `twrp_cappu-eng`, runs ramdisk/property/binary sanity checks, and uploads `recovery.img` + `SHA256SUMS` as an artifact.

## Manual Local Build

```bash
mkdir twrp && cd twrp
repo init --depth=1 --groups=all,-notdefault,-device,-darwin,-x86,-mips \
  -u https://github.com/minimal-manifest-twrp/platform_manifest_twrp_aosp.git -b twrp-11
repo sync -c --no-clone-bundle --no-tags --force-sync -j$(nproc --all)

git clone -b twrp-11 https://github.com/Neur-alx/android_twrp_xiaomi_cappu.git device/xiaomi/cappu
python3 device/xiaomi/cappu/patches/adbd-sync-ffs.py system/core/adb/daemon/usb.cpp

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
- **Neur-alx** — `twrp-11` (TWRP 3.7) modernization, SAR/fstab/MTP fixes, `adbd` sync-FFS patch & GitHub Actions CI
- **Team M.A.D** & **rakomancha** — original MT817x bringup references
