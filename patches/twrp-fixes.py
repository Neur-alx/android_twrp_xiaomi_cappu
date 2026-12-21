#!/usr/bin/env python3
"""Apply minimal TWRP-11 source fixes for Xiaomi Mi Pad 3 (cappu):
1. Fix legacy /dev/mtp_usb double-open (EBUSY -> "Failed to start usb driver!").
2. Remove duplicate legacy sys.usb.configfs=0 triggers from recovery init.rc so
   init.recovery.usb.rc owns android_usb state transitions cleanly.
3. Include sgdisk in TWRP_REQUIRED_MODULES even when BOARD_HAS_NO_REAL_SDCARD=true.
4. Dual-mode (Android / Nura Linux GPT) support:
   - Pre-check /linux_boot (ext2) and fallback ext4/ext2 mounts with
     /system/bin/e2fsck-147 -p before /system/bin/fuse2fs when kernel mount
     fails (e.g. metadata_csum_seed / orphan_file / needs_recovery on Linux
     3.18), with a read-only norecovery fuse2fs emergency fallback.
   - Skip /data auto-mount and data/media emulation when ro.cappu.storage_mode=linux
     while keeping /data reachable for Format Data.
   - Exclude <storage>/TWRP when backing up non-data/media storage partitions
     to prevent recursive self-backup.
   - Persist .twrps in /cache/TWRP/.twrps when in Linux mode or when /data is
     not mountable; leave /data/media/0/TWRP/.twrps unchanged on Android.
   - Automatically unmount/detach Nura loop devices and run sgdisk --zap-all
     on /data in Format Data when a GPT header ("EFI PART") is present.
   - Wait for fuse2fs exit inside TWPartition::UnMount() so ro->rw transitions
     never overlap, and run clean unmount-linux-storage.sh before switch(command)
     in TWFunc::tw_reboot() for all reboot/poweroff paths.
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

# 4. bootable/recovery/partition.cpp:
#    - Linux GPT mode: keep /data unmounted on boot (available for Format Data),
#      exclude <Mount_Point>/TWRP from non-data/media storage backups.
#    - Mount(): preen-check /linux_boot (ext2) when writable, and fall back to
#      e2fsck-147 -p + /system/bin/fuse2fs (with ro,norecovery emergency
#      fallback) when kernel ext4/ext2 mount fails (EINVAL/EIO/EROFS).
#    - Wipe_Encryption(): auto-detach Nura loop devices and sgdisk --zap-all
#      when GPT ("EFI PART") is present on /data before running mke2fs.
patch_file(
    "bootable/recovery/partition.cpp",
    [
        (
            "#include <sys/vfs.h>\n"
            "#include <unistd.h>\n",
            "#include <sys/vfs.h>\n"
            "#include <sys/wait.h>\n"
            "#include <unistd.h>\n",
        ),
        (
            "void TWPartition::Partition_Post_Processing(bool Display_Error) {\n"
            "\tif (Mount_Point == \"/data\")\n"
            "\t\tSetup_Data_Partition(Display_Error);\n"
            "\telse if (Mount_Point == \"/cache\")\n"
            "\t\tSetup_Cache_Partition(Display_Error);\n"
            "}\n",
            "void TWPartition::Partition_Post_Processing(bool Display_Error) {\n"
            "\tif (Is_Storage && !Has_Data_Media && !Mount_Point.empty())\n"
            "\t\tbackup_exclusions.add_absolute_dir(Mount_Point + \"/TWRP\");\n"
            "\tif (Mount_Point == \"/data\")\n"
            "\t\tSetup_Data_Partition(Display_Error);\n"
            "\telse if (Mount_Point == \"/cache\")\n"
            "\t\tSetup_Cache_Partition(Display_Error);\n"
            "}\n",
        ),
        (
            "void TWPartition::Setup_Data_Partition(bool Display_Error) {\n"
            "\tif (Mount_Point != \"/data\")\n"
            "\t\treturn;\n",
            "void TWPartition::Setup_Data_Partition(bool Display_Error) {\n"
            "\tif (Mount_Point != \"/data\")\n"
            "\t\treturn;\n"
            "\tif (android::base::GetProperty(\"ro.cappu.storage_mode\", \"\") == \"linux\") {\n"
            "\t\tLOGINFO(\"Linux GPT mode: skipping auto-mount and data/media on /data.\\n\");\n"
            "\t\tCan_Be_Mounted = false;\n"
            "\t\tIs_Storage = false;\n"
            "\t\tIs_Settings_Storage = false;\n"
            "\t\tHas_Data_Media = false;\n"
            "\t\treturn;\n"
            "\t}\n",
        ),
        (
            "\tif (!exfat_mounted &&\n"
            "\t\tmount(Actual_Block_Device.c_str(), Mount_Point.c_str(), mount_fs.c_str(), flags, Mount_Options.c_str()) != 0 &&\n"
            "\t\tmount(Actual_Block_Device.c_str(), Mount_Point.c_str(), mount_fs.c_str(), flags, NULL) != 0) {\n",
            "\tbool fsck_done = false;\n"
            "\tbool fsck_ok = false;\n"
            "\tif (!exfat_mounted && !Mount_Read_Only && Mount_Point == \"/linux_boot\" &&\n"
            "\t\tCurrent_File_System == \"ext2\" && TWFunc::Path_Exists(\"/system/bin/e2fsck-147\")) {\n"
            "\t\tstring fsck_cmd = \"/system/bin/e2fsck-147 -p \" + Actual_Block_Device;\n"
            "\t\tstring fsck_res;\n"
            "\t\tint fsck_status = TWFunc::Exec_Cmd(fsck_cmd, fsck_res, true);\n"
            "\t\tint fsck_rc = (fsck_status >= 0 && WIFEXITED(fsck_status)) ? WEXITSTATUS(fsck_status) : -1;\n"
            "\t\tfsck_done = true;\n"
            "\t\tfsck_ok = (fsck_rc == 0 || fsck_rc == 1);\n"
            "\t\tif (fsck_ok)\n"
            "\t\t\tLOGINFO(\"e2fsck-147 -p on %s finished (rc=%d)\\n\", Actual_Block_Device.c_str(), fsck_rc);\n"
            "\t\telse\n"
            "\t\t\tLOGERR(\"e2fsck-147 -p failed on %s (rc=%d): %s\\n\", Actual_Block_Device.c_str(), fsck_rc, fsck_res.c_str());\n"
            "\t}\n"
            "\tif (!exfat_mounted &&\n"
            "\t\tmount(Actual_Block_Device.c_str(), Mount_Point.c_str(), mount_fs.c_str(), flags, Mount_Options.c_str()) != 0 &&\n"
            "\t\tmount(Actual_Block_Device.c_str(), Mount_Point.c_str(), mount_fs.c_str(), flags, NULL) != 0) {\n"
            "\t\tint mount_errno = errno;\n"
            "\t\tbool is_ext_fs = (Current_File_System == \"ext4\" || Current_File_System == \"ext2\");\n"
            "\t\tbool retry_fuse2fs = (mount_errno == EINVAL || mount_errno == EIO || mount_errno == EROFS);\n"
            "\t\tif (is_ext_fs && retry_fuse2fs && TWFunc::Path_Exists(\"/system/bin/fuse2fs\")) {\n"
            "\t\t\tstring f2fs_res;\n"
            "\t\t\tif (!Mount_Read_Only && !fsck_done && TWFunc::Path_Exists(\"/system/bin/e2fsck-147\")) {\n"
            "\t\t\t\tstring fsck_cmd = \"/system/bin/e2fsck-147 -p \" + Actual_Block_Device;\n"
            "\t\t\t\tstring fsck_res;\n"
            "\t\t\t\tLOGINFO(\"Kernel %s mount failed (errno=%d), running preen check: %s\\n\",\n"
            "\t\t\t\t\tCurrent_File_System.c_str(), mount_errno, fsck_cmd.c_str());\n"
            "\t\t\t\tint fsck_status = TWFunc::Exec_Cmd(fsck_cmd, fsck_res, true);\n"
            "\t\t\t\tint fsck_rc = (fsck_status >= 0 && WIFEXITED(fsck_status)) ? WEXITSTATUS(fsck_status) : -1;\n"
            "\t\t\t\tfsck_done = true;\n"
            "\t\t\t\tfsck_ok = (fsck_rc == 0 || fsck_rc == 1);\n"
            "\t\t\t\tif (fsck_ok)\n"
            "\t\t\t\t\tLOGINFO(\"e2fsck-147 -p succeeded on %s (rc=%d)\\n\", Actual_Block_Device.c_str(), fsck_rc);\n"
            "\t\t\t\telse\n"
            "\t\t\t\t\tLOGERR(\"e2fsck-147 -p failed on %s (rc=%d): %s\\n\", Actual_Block_Device.c_str(), fsck_rc, fsck_res.c_str());\n"
            "\t\t\t}\n"
            "\t\t\tbool allow_rw = !Mount_Read_Only && (!fsck_done || fsck_ok);\n"
            "\t\t\tbool fuse_mounted = false;\n"
            "\t\t\tif (allow_rw) {\n"
            "\t\t\t\tstring f2fs_cmd = \"/system/bin/fuse2fs -o rw,allow_other \" + Actual_Block_Device + \" \" + Mount_Point;\n"
            "\t\t\t\tLOGINFO(\"Kernel %s mount failed (errno=%d), trying fuse2fs: %s\\n\",\n"
            "\t\t\t\t\tCurrent_File_System.c_str(), mount_errno, f2fs_cmd.c_str());\n"
            "\t\t\t\tif (TWFunc::Exec_Cmd(f2fs_cmd, f2fs_res, true) == 0)\n"
            "\t\t\t\t\tfuse_mounted = true;\n"
            "\t\t\t\telse\n"
            "\t\t\t\t\tLOGERR(\"fuse2fs rw failed on %s: %s\\n\", Actual_Block_Device.c_str(), f2fs_res.c_str());\n"
            "\t\t\t} else if (Mount_Read_Only) {\n"
            "\t\t\t\tstring f2fs_cmd = \"/system/bin/fuse2fs -o ro,allow_other \" + Actual_Block_Device + \" \" + Mount_Point;\n"
            "\t\t\t\tLOGINFO(\"Kernel %s RO mount failed (errno=%d), trying fuse2fs: %s\\n\",\n"
            "\t\t\t\t\tCurrent_File_System.c_str(), mount_errno, f2fs_cmd.c_str());\n"
            "\t\t\t\tif (TWFunc::Exec_Cmd(f2fs_cmd, f2fs_res, true) == 0)\n"
            "\t\t\t\t\tfuse_mounted = true;\n"
            "\t\t\t\telse\n"
            "\t\t\t\t\tLOGERR(\"fuse2fs ro failed on %s: %s\\n\", Actual_Block_Device.c_str(), f2fs_res.c_str());\n"
            "\t\t\t}\n"
            "\t\t\tif (!fuse_mounted) {\n"
            "\t\t\t\tstring ro_cmd = \"/system/bin/fuse2fs -o ro,norecovery,allow_other \" + Actual_Block_Device + \" \" + Mount_Point;\n"
            "\t\t\t\tstring ro_res;\n"
            "\t\t\t\tLOGERR(\"Falling back to read-only norecovery fuse2fs: %s\\n\", ro_cmd.c_str());\n"
            "\t\t\t\tif (TWFunc::Exec_Cmd(ro_cmd, ro_res, true) == 0) {\n"
            "\t\t\t\t\tLOGERR(\"WARNING: %s mounted READ-ONLY via fuse2fs -o ro,norecovery,allow_other\\n\", Mount_Point.c_str());\n"
            "\t\t\t\t\tfuse_mounted = true;\n"
            "\t\t\t\t} else {\n"
            "\t\t\t\t\tLOGERR(\"fuse2fs ro,norecovery fallback failed on %s: %s\\n\", Actual_Block_Device.c_str(), ro_res.c_str());\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t\tif (fuse_mounted) {\n"
            "\t\t\t\tif (Removable)\n"
            "\t\t\t\t\tUpdate_Size(Display_Error);\n"
            "\t\t\t\tif (!Symlink_Mount_Point.empty() && !Bind_Mount(false))\n"
            "\t\t\t\t\treturn false;\n"
            "\t\t\t\treturn true;\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t\terrno = mount_errno;\n",
        ),
        (
            "\tHas_Data_Media = false;\n"
            "\tDecrypted_Block_Device = \"\";\n"
            "\tIs_Decrypted = false;\n"
            "\tIs_Encrypted = false;\n"
            "\tif (Wipe(Fstab_File_System)) {\n",
            "\tHas_Data_Media = false;\n"
            "\tDecrypted_Block_Device = \"\";\n"
            "\tIs_Decrypted = false;\n"
            "\tIs_Encrypted = false;\n"
            "\tif (Mount_Point == \"/data\") {\n"
            "\t\tTWPartition* lb = PartitionManager.Find_Partition_By_Path(\"/linux_boot\");\n"
            "\t\tif (lb && lb->Is_Mounted()) lb->UnMount(false);\n"
            "\t\tTWPartition* lr = PartitionManager.Find_Partition_By_Path(\"/linux_root\");\n"
            "\t\tif (lr && lr->Is_Mounted()) lr->UnMount(false);\n"
            "\t\tTWFunc::Exec_Cmd(\"umount /linux_boot 2>/dev/null || true\");\n"
            "\t\tTWFunc::Exec_Cmd(\"umount /linux_root 2>/dev/null || true\");\n"
            "\t\tTWFunc::Exec_Cmd(\"for d in /dev/block/nura_boot /dev/block/nura_root; do [ -e \\\"$d\\\" ] && losetup -d \\\"$(readlink -f \\\"$d\\\")\\\" 2>/dev/null || true; rm -f \\\"$d\\\"; done\");\n"
            "\t\tif (TWFunc::Path_Exists(\"/system/bin/sgdisk\")) {\n"
            "\t\t\tstring magic_check;\n"
            "\t\t\tTWFunc::Exec_Cmd(\"dd if=\" + Actual_Block_Device + \" bs=512 skip=1 count=1 2>/dev/null | dd bs=1 count=8 2>/dev/null\", magic_check, false);\n"
            "\t\t\tif (magic_check.find(\"EFI PART\") == 0) {\n"
            "\t\t\t\tLOGINFO(\"Format Data: GPT detected on %s, running sgdisk --zap-all\\n\", Actual_Block_Device.c_str());\n"
            "\t\t\t\tif (TWFunc::Exec_Cmd(\"/system/bin/sgdisk --zap-all \" + Actual_Block_Device) != 0) {\n"
            "\t\t\t\t\tLOGERR(\"sgdisk --zap-all failed on %s\\n\", Actual_Block_Device.c_str());\n"
            "\t\t\t\t\tgoto exit;\n"
            "\t\t\t\t}\n"
            "\t\t\t\tTWFunc::Exec_Cmd(\"sync\");\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t\tCan_Be_Mounted = true;\n"
            "\t}\n"
            "\tif (Wipe(Fstab_File_System)) {\n",
        ),
        (
            "\tif (Has_Data_Media)\n"
            "\t\tgui_msg(Msg(msg::kWarning, \"backup_storage_warning=Backups of {1} do not include any files in internal storage such as pictures or downloads.\")(Display_Name));\n",
            "\tif (Is_Storage && !Has_Data_Media && !Mount_Point.empty())\n"
            "\t\tbackup_exclusions.add_absolute_dir(Mount_Point + \"/TWRP\");\n"
            "\tif (Has_Data_Media)\n"
            "\t\tgui_msg(Msg(msg::kWarning, \"backup_storage_warning=Backups of {1} do not include any files in internal storage such as pictures or downloads.\")(Display_Name));\n",
        ),
        (
            "\t\tumount(Mount_Point.c_str());\n"
            "\t\tif (Is_Mounted()) {\n",
            "\t\tumount(Mount_Point.c_str());\n"
            "\t\tif ((Current_File_System == \"ext4\" || Current_File_System == \"ext2\") && !Mount_Point.empty() && !Is_Mounted()) {\n"
            "\t\t\tfor (int attempt = 0; attempt < 50; ++attempt) {\n"
            "\t\t\t\tbool fuse_running = false;\n"
            "\t\t\t\tDIR* proc = opendir(\"/proc\");\n"
            "\t\t\t\tif (proc != NULL) {\n"
            "\t\t\t\t\tstruct dirent* ent;\n"
            "\t\t\t\t\twhile ((ent = readdir(proc)) != NULL) {\n"
            "\t\t\t\t\t\tif (ent->d_name[0] < '0' || ent->d_name[0] > '9')\n"
            "\t\t\t\t\t\t\tcontinue;\n"
            "\t\t\t\t\t\tstring comm_path = string(\"/proc/\") + ent->d_name + \"/comm\";\n"
            "\t\t\t\t\t\tstring cmdline_path = string(\"/proc/\") + ent->d_name + \"/cmdline\";\n"
            "\t\t\t\t\t\tchar comm[64];\n"
            "\t\t\t\t\t\tbool is_fuse2fs = false;\n"
            "\t\t\t\t\t\tint mfd = open(comm_path.c_str(), O_RDONLY);\n"
            "\t\t\t\t\t\tif (mfd >= 0) {\n"
            "\t\t\t\t\t\t\tssize_t mn = read(mfd, comm, sizeof(comm) - 1);\n"
            "\t\t\t\t\t\t\tclose(mfd);\n"
            "\t\t\t\t\t\t\tif (mn > 0) {\n"
            "\t\t\t\t\t\t\t\tcomm[mn] = '\\0';\n"
            "\t\t\t\t\t\t\t\tif (strncmp(comm, \"fuse2fs\", 7) == 0)\n"
            "\t\t\t\t\t\t\t\t\tis_fuse2fs = true;\n"
            "\t\t\t\t\t\t\t}\n"
            "\t\t\t\t\t\t}\n"
            "\t\t\t\t\t\tint cfd = open(cmdline_path.c_str(), O_RDONLY);\n"
            "\t\t\t\t\t\tif (cfd < 0)\n"
            "\t\t\t\t\t\t\tcontinue;\n"
            "\t\t\t\t\t\tchar buf[512];\n"
            "\t\t\t\t\t\tssize_t n = read(cfd, buf, sizeof(buf) - 1);\n"
            "\t\t\t\t\t\tclose(cfd);\n"
            "\t\t\t\t\t\tif (n <= 0)\n"
            "\t\t\t\t\t\t\tcontinue;\n"
            "\t\t\t\t\t\tbuf[n] = '\\0';\n"
            "\t\t\t\t\t\tbool is_target = false;\n"
            "\t\t\t\t\t\tfor (ssize_t i = 0; i < n; ) {\n"
            "\t\t\t\t\t\t\tconst char* arg = buf + i;\n"
            "\t\t\t\t\t\t\tsize_t len = strlen(arg);\n"
            "\t\t\t\t\t\t\tif (strstr(arg, \"fuse2fs\") != NULL)\n"
            "\t\t\t\t\t\t\t\tis_fuse2fs = true;\n"
            "\t\t\t\t\t\t\tif (Mount_Point == arg)\n"
            "\t\t\t\t\t\t\t\tis_target = true;\n"
            "\t\t\t\t\t\t\ti += len + 1;\n"
            "\t\t\t\t\t\t}\n"
            "\t\t\t\t\t\tif (is_fuse2fs && is_target) {\n"
            "\t\t\t\t\t\t\tfuse_running = true;\n"
            "\t\t\t\t\t\t\tbreak;\n"
            "\t\t\t\t\t\t}\n"
            "\t\t\t\t\t}\n"
            "\t\t\t\t\tclosedir(proc);\n"
            "\t\t\t\t}\n"
            "\t\t\t\tif (!fuse_running)\n"
            "\t\t\t\t\tbreak;\n"
            "\t\t\t\tusleep(100000);\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t\tif (Is_Mounted()) {\n",
        ),
    ],
)

# 7. bootable/recovery/twrp-functions.cpp:
#    - Cleanly unmount /linux_root and /linux_boot and run unmount-linux-storage.sh
#      before switch(command) in tw_reboot() so every reboot/poweroff path
#      (system, recovery, bootloader, poweroff, download, edl, fastboot, CLI/ORS)
#      flushes fuse2fs cleanly before ANDROID_RB_PROPERTY triggers init shutdown.
patch_file(
    "bootable/recovery/twrp-functions.cpp",
    [
        (
            "int TWFunc::tw_reboot(RebootCommand command)\n"
            "{\n"
            "\tDataManager::Flush();\n"
            "\tUpdate_Log_File();\n"
            "\n"
            "\t// Always force a sync before we reboot\n"
            "\tsync();\n"
            "\n"
            "\tswitch (command) {\n",
            "int TWFunc::tw_reboot(RebootCommand command)\n"
            "{\n"
            "\tDataManager::Flush();\n"
            "\tUpdate_Log_File();\n"
            "\n"
            "\t// Cleanly unmount Linux FUSE/ext4 storage and detach loop devices\n"
            "\t// before any reboot/poweroff target triggers init shutdown.\n"
            "\tPartitionManager.UnMount_By_Path(\"/linux_root\", false);\n"
            "\tPartitionManager.UnMount_By_Path(\"/linux_boot\", false);\n"
            "\tif (TWFunc::Path_Exists(\"/system/bin/unmount-linux-storage.sh\"))\n"
            "\t\tTWFunc::Exec_Cmd(\"/system/bin/sh /system/bin/unmount-linux-storage.sh\");\n"
            "\n"
            "\t// Always force a sync before we reboot\n"
            "\tsync();\n"
            "\n"
            "\tswitch (command) {\n",
        ),
    ],
)

# 5. bootable/recovery/partitionmanager.cpp:
#    - Do not auto-enable data/media on /data in Linux GPT mode.
#    - Keep tw_storage_path on /linux_root while storing .twrps on /cache.
patch_file(
    "bootable/recovery/partitionmanager.cpp",
    [
        (
            "\t\tif (!datamedia && !settings_partition && Find_Partition_By_Path(\"/sdcard\") == NULL && Find_Partition_By_Path(\"/internal_sd\") == NULL && Find_Partition_By_Path(\"/internal_sdcard\") == NULL && Find_Partition_By_Path(\"/emmc\") == NULL) {\n",
            "\t\tif (android::base::GetProperty(\"ro.cappu.storage_mode\", \"\") != \"linux\" && !datamedia && !settings_partition && Find_Partition_By_Path(\"/sdcard\") == NULL && Find_Partition_By_Path(\"/internal_sd\") == NULL && Find_Partition_By_Path(\"/internal_sdcard\") == NULL && Find_Partition_By_Path(\"/emmc\") == NULL) {\n",
        ),
        (
            "void TWPartitionManager::Setup_Settings_Storage_Partition(TWPartition* Part) {\n"
            "\tDataManager::SetValue(\"tw_settings_path\", Part->Storage_Path);\n"
            "\tDataManager::SetValue(\"tw_storage_path\", Part->Storage_Path);\n"
            "\tLOGINFO(\"Settings storage is '%s'\\n\", Part->Storage_Path.c_str());\n"
            "}\n",
            "void TWPartitionManager::Setup_Settings_Storage_Partition(TWPartition* Part) {\n"
            "\tif (android::base::GetProperty(\"ro.cappu.storage_mode\", \"\") == \"linux\") {\n"
            "\t\tDataManager::SetValue(\"tw_settings_path\", \"/cache\");\n"
            "\t\tDataManager::SetValue(\"tw_storage_path\", Part->Storage_Path);\n"
            "\t\tLOGINFO(\"Linux GPT mode: settings='/cache', storage='%s'\\n\", Part->Storage_Path.c_str());\n"
            "\t\treturn;\n"
            "\t}\n"
            "\tDataManager::SetValue(\"tw_settings_path\", Part->Storage_Path);\n"
            "\tDataManager::SetValue(\"tw_storage_path\", Part->Storage_Path);\n"
            "\tLOGINFO(\"Settings storage is '%s'\\n\", Part->Storage_Path.c_str());\n"
            "}\n",
        ),
    ],
)

# 6. bootable/recovery/data.cpp:
#    - Keep SaveValues()/LoadTWRPFolderInfo() bound to GetSettingsStoragePath()
#      and fall back to /cache/TWRP/.twrps when primary settings storage cannot
#      be mounted (Android mode stays on /data/media/0/TWRP/.twrps).
patch_file(
    "bootable/recovery/data.cpp",
    [
        (
            "\tstring mount_path = GetSettingsStoragePath();\n"
            "\tPartitionManager.Mount_By_Path(mount_path.c_str(), 1);\n"
            "\n"
            "\tmPersist.SetFile(mBackingFile);\n",
            "\tstring mount_path = GetSettingsStoragePath();\n"
            "\tif (!PartitionManager.Mount_By_Path(mount_path.c_str(), 0) && mount_path != \"/cache\") {\n"
            "\t\tif (PartitionManager.Mount_By_Path(\"/cache\", 0)) {\n"
            "\t\t\tmount_path = \"/cache\";\n"
            "\t\t\tSetValue(\"tw_settings_path\", mount_path);\n"
            "\t\t\tmBackingFile = mount_path + GetStrValue(TW_RECOVERY_FOLDER_VAR) + '/' + TW_SETTINGS_FILE;\n"
            "\t\t}\n"
            "\t}\n"
            "\tstring save_dir = mount_path + GetStrValue(TW_RECOVERY_FOLDER_VAR);\n"
            "\tmkdir(save_dir.c_str(), 0777);\n"
            "\n"
            "\tmPersist.SetFile(mBackingFile);\n",
        ),
        (
            "\tif (!PartitionManager.Mount_Settings_Storage(false))\n"
            "\t{\n"
            "\t\tusleep(500000);\n"
            "\t\tif (!PartitionManager.Mount_Settings_Storage(false))\n"
            "\t\t\tgui_msg(Msg(msg::kError, \"unable_to_mount=Unable to mount {1}\")(settings_file));\n"
            "\t}\n",
            "\tif (!PartitionManager.Mount_Settings_Storage(false))\n"
            "\t{\n"
            "\t\tusleep(500000);\n"
            "\t\tif (!PartitionManager.Mount_Settings_Storage(false)) {\n"
            "\t\t\tif (PartitionManager.Mount_By_Path(\"/cache\", false)) {\n"
            "\t\t\t\tSetValue(\"tw_settings_path\", \"/cache\");\n"
            "\t\t\t\tmemset(mkdir_path, 0, sizeof(mkdir_path));\n"
            "\t\t\t\tmemset(settings_file, 0, sizeof(settings_file));\n"
            "\t\t\t\tsprintf(mkdir_path, \"/cache%s\", GetStrValue(TW_RECOVERY_FOLDER_VAR).c_str());\n"
            "\t\t\t\tsprintf(settings_file, \"%s/%s\", mkdir_path, TW_SETTINGS_FILE);\n"
            "\t\t\t\tLOGINFO(\"Falling back to persistent settings at '%s'\\n\", settings_file);\n"
            "\t\t\t} else {\n"
            "\t\t\t\tgui_msg(Msg(msg::kError, \"unable_to_mount=Unable to mount {1}\")(settings_file));\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n",
        ),
        (
            "void DataManager::LoadTWRPFolderInfo(void)\n"
            "{\n"
            "\tstring mainPath = GetCurrentStoragePath();\n"
            "\tSetValue(TW_RECOVERY_FOLDER_VAR, TWFunc::Check_For_TwrpFolder());\n"
            "\tmBackingFile = mainPath + GetStrValue(TW_RECOVERY_FOLDER_VAR) + '/' + TW_SETTINGS_FILE;\n"
            "}\n",
            "void DataManager::LoadTWRPFolderInfo(void)\n"
            "{\n"
            "\tstring settingsPath = GetSettingsStoragePath();\n"
            "\tif (settingsPath.empty())\n"
            "\t\tsettingsPath = GetCurrentStoragePath();\n"
            "\tSetValue(TW_RECOVERY_FOLDER_VAR, TWFunc::Check_For_TwrpFolder());\n"
            "\tmBackingFile = settingsPath + GetStrValue(TW_RECOVERY_FOLDER_VAR) + '/' + TW_SETTINGS_FILE;\n"
            "}\n",
        ),
    ],
)
