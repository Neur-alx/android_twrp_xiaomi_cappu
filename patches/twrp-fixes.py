#!/usr/bin/env python3
"""Apply minimal TWRP-11 source fixes for Xiaomi Mi Pad 3 (cappu):
1. Fix legacy /dev/mtp_usb double-open (EBUSY -> "Failed to start usb driver!").
2. Remove duplicate legacy sys.usb.configfs=0 triggers from recovery init.rc so
   init.recovery.usb.rc owns android_usb state transitions cleanly.
3. Include sgdisk in TWRP_REQUIRED_MODULES even when BOARD_HAS_NO_REAL_SDCARD=true.
"""
import os
import sys

root = sys.argv[1]


def patch_file(rel_path, replacements):
    path = os.path.join(root, rel_path)
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    changed = False
    for old, new in replacements:
        if new in src and old not in src:
            print(f"Already patched ({rel_path})")
            continue
        assert old in src, f"Target not found in {path}:\n{old}"
        assert src.count(old) == 1, f"Target matched multiple times in {path}:\n{old}"
        src = src.replace(old, new, 1)
        changed = True
    if changed:
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
        print(f"Patched {path}")


# 1a. Open /dev/mtp_usb with O_RDWR once in twmtp_MtpServer::start()
patch_file(
    "bootable/recovery/mtp/ffs/mtp_MtpServer.cpp",
    [
        (
            "\t\tcontrolFd = open(mtp_device, O_WRONLY);\n",
            "\t\tcontrolFd = open(mtp_device, O_RDWR);\n",
        ),
    ],
)

# 1b. Reuse already-open mFd in MtpDevHandle::start() instead of reopening
#     /dev/mtp_usb before closing the existing exclusive fd (which fails EBUSY).
patch_file(
    "bootable/recovery/mtp/ffs/MtpDevHandle.cpp",
    [
        (
            "int MtpDevHandle::start(bool /* ptp */) {\n"
            "\tmFd.reset(TEMP_FAILURE_RETRY(open(mtp_dev_path, O_RDWR)));\n"
            "\tif (mFd == -1) return -1;\n"
            "\treturn 0;\n"
            "}\n",
            "int MtpDevHandle::start(bool /* ptp */) {\n"
            "\tif (mFd.get() >= 0) return 0;\n"
            "\tmFd.reset(TEMP_FAILURE_RETRY(open(mtp_dev_path, O_RDWR)));\n"
            "\tif (mFd == -1) return -1;\n"
            "\treturn 0;\n"
            "}\n",
        ),
    ],
)

# 2. Drop duplicate legacy android_usb triggers for none/adb/sideload from
#    bootable/recovery/etc/init.rc (keep fastboot intact).
patch_file(
    "bootable/recovery/etc/init.rc",
    [
        (
            "on property:sys.usb.config=none && property:sys.usb.configfs=0\n"
            "    stop adbd\n"
            "    stop fastbootd\n"
            "    write /sys/class/android_usb/android0/enable 0\n"
            "    setprop sys.usb.state ${sys.usb.config}\n\n"
            "on property:sys.usb.config=adb && property:sys.usb.configfs=0\n"
            "    write /sys/class/android_usb/android0/idProduct D001\n"
            "    write /sys/class/android_usb/android0/functions adb\n"
            "    write /sys/class/android_usb/android0/enable 1\n"
            "    setprop sys.usb.state ${sys.usb.config}\n\n"
            "on property:sys.usb.config=sideload && property:sys.usb.configfs=0\n"
            "    write /sys/class/android_usb/android0/idProduct D001\n"
            "    write /sys/class/android_usb/android0/functions adb\n"
            "    write /sys/class/android_usb/android0/enable 1\n"
            "    setprop sys.usb.state ${sys.usb.config}\n\n",
            "# none/adb/sideload android_usb transitions are handled by init.recovery.usb.rc\n\n",
        ),
    ],
)

# 3. Include sgdisk unconditionally in recovery image (build + relink).
patch_file(
    "bootable/recovery/Android.mk",
    [
        (
            "ifeq ($(BOARD_HAS_NO_REAL_SDCARD),)\n"
            "    TWRP_REQUIRED_MODULES += sgdisk\n"
            "endif\n",
            "TWRP_REQUIRED_MODULES += sgdisk\n",
        ),
    ],
)
patch_file(
    "bootable/recovery/prebuilt/Android.mk",
    [
        (
            "ifeq ($(BOARD_HAS_NO_REAL_SDCARD),)\n"
            "    RECOVERY_BINARY_SOURCE_FILES += $(TARGET_OUT_EXECUTABLES)/sgdisk\n"
            "endif\n",
            "RECOVERY_BINARY_SOURCE_FILES += $(TARGET_OUT_EXECUTABLES)/sgdisk\n",
        ),
    ],
)
