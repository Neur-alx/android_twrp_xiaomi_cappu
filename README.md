# Xiaomi Mi Pad 3 (`cappu`) — TWRP 3.7 (`twrp-11`)

Dual-mode TWRP device tree for **Xiaomi Mi Pad 3** (`cappu`, MediaTek MT8176 / `mt8173` platform), designed to work out-of-the-box for both **Android 10+ (System-as-Root)** and **GPT-partitioned Linux** installations (such as Nura Linux / postmarketOS) on the `twrp-11` branch, built reproducibly via GitHub Actions.

- **Original device tree (`twrp-7.1`):** Goayandi (`Goayandi/android_twrp_xiaomi_cappu`)
- **TWRP 3.7 (`twrp-11`) modernization, dual-mode Linux support & USB-SSH:** `Neur-alx`

---

## Key Features (`r4`)

1. **Automatic Dual-Mode Storage Detection (Android vs. GPT Linux):**
   - Before TWRP starts (`on fs`), `setup-storage-mode.sh` inspects LBA 1 of `userdata` (`mmcblk0p31`) read-only for `EFI PART`:
     - **Android (no GPT):** 100% standard Android TWRP (`/data` = `mmcblk0p31`, `/data/media/0` = Internal Storage, `.twrps` in `/data/media/0/TWRP/.twrps`).
     - **Linux (GPT detected):** Dynamically reads partition 1 & 2 sector bounds via `sgdisk --info=1/2` (no hardcoded offsets), exposes `/dev/block/nura_boot` and `/dev/block/nura_root` via loop devices, activates `twrp.flags.linux`, and skips auto-mounting raw `/data` so **no** `Unable to mount storage` errors appear.
     - **`Linux Boot` (`/linux_boot`)** and **`Internal Storage (Linux)` (`/linux_root`)** are directly mountable, visible in File Manager / Install / **MTP** (`65537`), and selectable in **Backup & Restore** (with `<storage>/TWRP` excluded automatically to prevent recursive backups).
     - Note: When manually unmounting `/linux_boot` or `/linux_root` from a shell, pass `umount -D` so toybox `umount` does not clear the loop device. TWRP's own GUI/CLI (`twrp unmount`) preserves loop attachments automatically.
2. **Modern `ext4` Support & Offline Repair on Linux 3.18 (`e2fsprogs 1.47.4`):**
   - The `3.18.121-YAEL-kernel` rejects `ext4` filesystems created with `metadata_csum_seed` (`INCOMPAT 0x2000`).
   - Static `aarch64` `musl` **`fuse2fs`** (`libfuse2`) and **`e2fsck-147`** are built in CI from `e2fsprogs v1.47.4` (including upstream fixes `b9147012` for extent-tree corruption and `dde5994f` for `op_destroy()` races). `TWPartition::Mount()` automatically falls back to `fuse2fs` whenever a kernel `ext4` mount fails with `EINVAL`, enabling full RW access without modifying filesystem feature flags.
   - `TWPartition::UnMount()` waits cleanly for `fuse2fs` to exit (preventing `ro` → `rw` overlap races). Every TWRP reboot/poweroff path (`rb_system`, `rb_recovery`, `rb_bootloader`, `rb_fastboot`, `rb_download`, `rb_edl`, `rb_poweroff`, CLI/ORS) and `init`'s `on shutdown` trigger (covering `adb reboot`, SSH `reboot`, and `poweroff`) run `/system/bin/unmount-linux-storage.sh` (non-lazy `umount`, waiting for `fuse2fs` exit, `sync`, `losetup -d`) before shutdown so `EXT2_VALID_FS` is cleanly flushed.
   - **RTC Offset Fix:** `setup-storage-mode.sh` detects the MediaTek 3.18 RTC `+68`-year offset (e.g. `2094` → `2026`) before mounting filesystems or starting Dropbear and corrects the clock using toybox `date -u`.
3. **Persistent Settings in `/cache/TWRP/.twrps`:**
   - In Linux mode (or whenever Android `/data` cannot be mounted), `.twrps` is stored persistently in `/cache/TWRP/.twrps` (e.g., skipping the "Swipe to Allow Modifications" prompt across reboots), while keeping `tw_storage_path` on `/linux_root` (52 GiB) for backups and MTP. Android mode continues using `/data/media/0/TWRP/.twrps`.
4. **One-Tap Return to Android (`Format Data` Auto-GPT-Zap):**
   - `TWPartition::Wipe_Encryption()` automatically unmounts `/linux_boot` & `/linux_root`, detaches loop devices, checks for `EFI PART` on `userdata`, runs `sgdisk --zap-all` (clearing MBR, primary GPT, and backup GPT), and then formats clean `ext4` via `mke2fs`.
5. **Plug-and-Play Passwordless USB-SSH (`ssh root@172.16.42.1`):**
   - Legacy `android_usb` runs composite RNDIS with USB IAD (`bDeviceClass=239, bDeviceSubClass=2, bDeviceProtocol=1`):
     - `adb`: `rndis,adb` (`18D1:D004`)
     - `mtp,adb`: `rndis,mtp,adb` (`18D1:D003`)
     - `mtp`: `rndis,mtp` (`18D1:D005`)
     - `sideload`: `adb` (`18D1:D001`, plain ADB for clean sideloading)
   - `udhcpd` (minimal static BusyBox `1.37.0`) serves `172.16.42.2`–`172.16.42.10` (`255.255.255.0`) **without** `opt router` or DNS so the host keeps its internet route.
   - Static `musl` Dropbear (`2026.95`, multi-binary with `dropbear`, `dropbearkey`, `scp`) listens **exclusively** on `172.16.42.1:22` with a persistent Ed25519 hostkey in `/cache/TWRP/dropbear_ed25519_host_key` (fallback `/tmp/`).
6. **Synchronous FunctionFS `adbd` / `minadbd` Fix & MTP/OTG Fixes:**
   - [patches/adbd-sync-ffs.py](patches/adbd-sync-ffs.py) enables `UsbFfsSyncConnection` (`sys.usb.ffs.aio_compat=1`) to avoid AIO corruption/EOF on large `adb push`/`sideload` transfers on MT8176 `mu3d`/`f_fs`.
   - [patches/twrp-fixes.py](patches/twrp-fixes.py) fixes the legacy `/dev/mtp_usb` double-open bug, removes duplicate legacy `init.rc` USB triggers, adds `sgdisk` unconditionally, and implements dual-mode storage, `fuse2fs` fallback, `fuse2fs`-exit wait in `TWPartition::UnMount()`, pre-switch clean unmount in `TWFunc::tw_reboot()`, recursive backup exclusion, `/cache/TWRP/.twrps` persistence, and auto-GPT-zap in `Format Data`.
   - `/usb-otg` mounts `auto` without forced `fsflags="utf8"` (`cmode = 1` / `NORMAL`).
   - Includes static `aarch64` `musl` `zstd` (`v1.5.7`), `dropbear`/`dropbearkey`/`scp` (`2026.95`), `udhcpd` (`BusyBox 1.37.0`), `fuse2fs` + `e2fsck-147` (`e2fsprogs 1.47.4`), and `sgdisk`.

---

## Quick Usage (Linux Rescue via USB-SSH)

Connect the tablet in TWRP over USB and run:

```bash
ssh root@172.16.42.1
```

No password is required. `scp`, `zstd`, `sgdisk`, `fuse2fs`, `e2fsck-147`, `dd`, `tar`, and `mke2fs` are available in `PATH`.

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

## Building via GitHub Actions

Push to `twrp-11` or run **Actions → Build TWRP 3.7 (twrp-11) for Xiaomi Mi Pad 3 (cappu) → Run workflow** (`workflow_dispatch`).
- `build-tools` (`ubuntu-24.04-arm`, Alpine `3.21` `musl`): builds and SHA-256-verifies static `aarch64` `zstd`, `dropbearmulti`, `udhcpd`, `fuse2fs`, and `e2fsck-147`.
- `build-recovery` (`ubuntu-22.04`, `ccache`): syncs `platform_manifest_twrp_aosp` (`twrp-11`), applies patches, builds `twrp_cappu-eng`, verifies boot header/ramdisk/static binaries/scripts, and uploads `recovery.img` + `SHA256SUMS`.

---

## Credits

- **Goayandi** — original `cappu` TWRP device tree & `3.18.121-YAEL` kernel
- **TeamWin** — TWRP (`twrp-11`)
- **Abobo7** — Android 10 (`lineage-17.1`) partition & hardware reference for `cappu`
- **Neur-alx** — `twrp-11` (TWRP 3.7) modernization, dual-mode Linux/GPT support, `fuse2fs`, USB-SSH, `adbd` sync-FFS patch & GitHub Actions CI
- **Team M.A.D** & **rakomancha** — original MT817x bringup references
