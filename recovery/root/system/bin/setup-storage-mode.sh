#!/system/bin/sh
# Detect Android vs GPT-partitioned Nura Linux layout on userdata (mmcblk0p31)
# before TWRP recovery starts. Read-only probe; never modifies userdata.

PATH=/system/bin:/sbin:/bin
TMPDIR=/tmp
export PATH TMPDIR

# Work around MediaTek 3.18 RTC +68-year offset (e.g. 2094 -> 2026) before
# mounting any filesystem or starting Dropbear. Toybox date takes POSIX
# MMDDhhmmCCYY.ss without -s.
YEAR=$(date -u +%Y 2>/dev/null)
case "$YEAR" in
    [0-9][0-9][0-9][0-9])
        if [ "$YEAR" -ge 2068 ]; then
            NEW_YEAR=$((YEAR - 68))
            MDHM=$(date -u +%m%d%H%M 2>/dev/null)
            SEC=$(date -u +%S 2>/dev/null)
            if [ -n "$MDHM" ] && [ -n "$SEC" ]; then
                date -u "${MDHM}${NEW_YEAR}.${SEC}" >/dev/null 2>&1 || true
            fi
        fi
        ;;
esac

BY_NAME=/dev/block/platform/soc/11230000.mmc/by-name
UD="$BY_NAME/userdata"
CACHE="$BY_NAME/cache"

# Mount /cache early so persistent .twrps and Dropbear hostkey live there.
mkdir -p /cache /tmp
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

# Note: toybox losetup -S truncates sizelimit to 32-bit, so omit -S for the
# large root partition (p2 extends to the end of userdata).
LO1=$(losetup -f -s -o "$OFF1" -S "$SZ1" "$LDEV" 2>/dev/null)
LO2=$(losetup -f -s -o "$OFF2" "$LDEV" 2>/dev/null)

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

# Activate prebuilt Linux-mode twrp.flags (avoids mksh heredoc TMPDIR issue).
if [ -s /system/etc/twrp.flags.linux ]; then
    cp -f /system/etc/twrp.flags.linux /system/etc/twrp.flags
    if [ ! -L /etc ]; then
        cp -f /system/etc/twrp.flags.linux /etc/twrp.flags
    fi
fi

echo "setup-storage-mode: linux mode active (boot=$LO1@${S1}-${E1}, root=$LO2@${S2}-${E2})" > /dev/kmsg 2>/dev/null || true
exit 0
