#!/system/bin/sh
# Detect Android vs GPT-partitioned Nura Linux layout on userdata (mmcblk0p31)
# before TWRP recovery starts. Read-only probe; never modifies userdata.

PATH=/system/bin:/sbin:/bin
export PATH

BY_NAME=/dev/block/platform/soc/11230000.mmc/by-name
UD="$BY_NAME/userdata"
CACHE="$BY_NAME/cache"

# Mount /cache early so persistent .twrps and Dropbear hostkey live there.
mkdir -p /cache
if [ -e "$CACHE" ] && ! grep -q " /cache " /proc/mounts 2>/dev/null; then
    mount -t ext4 -o rw,nosuid,nodev,noatime "$CACHE" /cache 2>/dev/null || true
fi
mkdir -p /cache/TWRP 2>/dev/null || true

if [ ! -e "$UD" ]; then
    setprop ro.cappu.storage_mode android
    exit 0
fi

LDEV=$(readlink -f "$UD")
MAGIC=$(dd if="$LDEV" bs=512 skip=1 count=1 2>/dev/null | dd bs=1 count=8 2>/dev/null)

if [ "$MAGIC" != "EFI PART" ]; then
    setprop ro.cappu.storage_mode android
    exit 0
fi

# GPT detected -> Nura Linux dual-mode storage setup.
setprop ro.cappu.storage_mode linux

get_part_range() {
    sgdisk --info="$1" "$LDEV" 2>/dev/null | awk '
        /^First sector:/ { s = $3 }
        /^Last sector:/  { e = $3 }
        END { if (s != "" && e != "" && e >= s) print s, e }
    '
}

P1=$(get_part_range 1)
P2=$(get_part_range 2)
if [ -z "$P1" ] || [ -z "$P2" ]; then
    echo "setup-storage-mode: failed to parse GPT partitions 1/2 on $LDEV" > /dev/kmsg 2>/dev/null || true
    exit 0
fi

set -- $P1
S1=$1
E1=$2
OFF1=$((S1 * 512))
SZ1=$(((E1 - S1 + 1) * 512))

set -- $P2
S2=$1
E2=$2
OFF2=$((S2 * 512))
SZ2=$(((E2 - S2 + 1) * 512))

LO1=$(losetup -f -s -o "$OFF1" -S "$SZ1" "$LDEV" 2>/dev/null)
LO2=$(losetup -f -s -o "$OFF2" -S "$SZ2" "$LDEV" 2>/dev/null)

if [ ! -b "$LO1" ] || [ ! -b "$LO2" ]; then
    echo "setup-storage-mode: losetup failed (LO1=$LO1 LO2=$LO2)" > /dev/kmsg 2>/dev/null || true
    [ -b "$LO1" ] && losetup -d "$LO1" 2>/dev/null || true
    [ -b "$LO2" ] && losetup -d "$LO2" 2>/dev/null || true
    exit 0
fi

rm -f /dev/block/nura_boot /dev/block/nura_root
ln -sf "$LO1" /dev/block/nura_boot
ln -sf "$LO2" /dev/block/nura_root
mkdir -p /linux_boot /linux_root

# Write Linux-mode twrp.flags (/etc -> /system/etc symlink in SAR ramdisk).
cat > /system/etc/twrp.flags <<'EOF'
# TWRP Flags for Xiaomi Mi Pad 3 (cappu / mt8173) - Nura Linux GPT mode
# Mount point    FS      Block device                                                        Flags
/system_root     ext4    /dev/block/platform/soc/11230000.mmc/by-name/system                 flags=display="System";backup=0;wipeingui
/system_image    emmc    /dev/block/platform/soc/11230000.mmc/by-name/system                 flags=display="System Image";backup=1;flashimg=1
/data            ext4    /dev/block/platform/soc/11230000.mmc/by-name/userdata               flags=display="Userdata (Format Data resets to Android)";backup=0;wipeingui
/linux_boot      ext4    /dev/block/nura_boot                                                flags=display="Linux Boot";backup=1
/linux_root      ext4    /dev/block/nura_root                                                flags=display="Internal Storage (Linux)";storagename="Internal Storage (Linux)";backup=1;storage
/cache           ext4    /dev/block/platform/soc/11230000.mmc/by-name/cache                  flags=display="Cache";wipeingui
/cust            ext4    /dev/block/platform/soc/11230000.mmc/by-name/cust                   flags=display="Cust";backup=1;wipeingui
/nvdata          ext4    /dev/block/platform/soc/11230000.mmc/by-name/nvdata                 flags=display="NVDATA";backup=1
/persist         ext4    /dev/block/platform/soc/11230000.mmc/by-name/persist                flags=display="Persist";backup=1
/protect_f       ext4    /dev/block/platform/soc/11230000.mmc/by-name/protect1               flags=display="Protect_F";backup=1
/protect_s       ext4    /dev/block/platform/soc/11230000.mmc/by-name/protect2               flags=display="Protect_S";backup=1
/boot            emmc    /dev/block/platform/soc/11230000.mmc/by-name/boot                   flags=display="Boot";backup=1;flashimg=1
/recovery        emmc    /dev/block/platform/soc/11230000.mmc/by-name/recovery               flags=display="Recovery";backup=1;flashimg=1
/nvram           emmc    /dev/block/platform/soc/11230000.mmc/by-name/nvram                  flags=display="NVRAM";backup=1;flashimg=1
/misc            emmc    /dev/block/platform/soc/11230000.mmc/by-name/para                   flags=display="Misc"
/tee1            emmc    /dev/block/platform/soc/11230000.mmc/by-name/tee1                   flags=display="TEE1";backup=1
/tee2            emmc    /dev/block/platform/soc/11230000.mmc/by-name/tee2                   flags=display="TEE2";backup=1
/usb-otg         auto    /dev/block/sda1 /dev/block/sda                                      flags=display="USB-OTG";storage;wipeingui;removable
EOF

if [ ! -L /etc ]; then
    cp -f /system/etc/twrp.flags /etc/twrp.flags
fi

echo "setup-storage-mode: linux mode active (boot=$LO1@${S1}-${E1}, root=$LO2@${S2}-${E2})" > /dev/kmsg 2>/dev/null || true
exit 0
