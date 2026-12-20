#!/system/bin/sh
# Cleanly unmount Nura Linux FUSE/ext4 mounts before reboot or poweroff.
# Avoids lazy unmount (-l) so fuse2fs executes op_destroy(), flushes dirty
# buffers, and clears the dirty flag (EXT2_VALID_FS) before losetup -d.

PATH=/system/bin:/sbin:/bin
export PATH

has_fuse2fs() {
    for p in /proc/[0-9]*; do
        [ -r "$p/comm" ] || continue
        read -r comm < "$p/comm" 2>/dev/null || continue
        case "$comm" in
            fuse2fs*) return 0 ;;
        esac
    done
    return 1
}

# 1. Cleanly unmount /linux_root and /linux_boot (no -l).
#    Pass -D so toybox umount leaves loop devices attached until sync completes.
for mp in /linux_root /linux_boot; do
    i=0
    while grep -q " ${mp} " /proc/mounts 2>/dev/null && [ "$i" -lt 20 ]; do
        umount -D "$mp" 2>/dev/null || umount "$mp" 2>/dev/null || true
        if grep -q " ${mp} " /proc/mounts 2>/dev/null; then
            sleep 0.1
        fi
        i=$((i + 1))
    done
done

# 2. Wait up to 5s (50 x 100ms) for all fuse2fs processes to exit cleanly.
i=0
while has_fuse2fs && [ "$i" -lt 50 ]; do
    sleep 0.1
    i=$((i + 1))
done

# 3. Flush buffers before detaching loop devices.
sync

for d in /dev/block/nura_boot /dev/block/nura_root; do
    if [ -e "$d" ]; then
        LDEV=$(readlink -f "$d" 2>/dev/null)
        [ -b "$LDEV" ] && losetup -d "$LDEV" 2>/dev/null || true
        rm -f "$d"
    fi
done

sync
exit 0
