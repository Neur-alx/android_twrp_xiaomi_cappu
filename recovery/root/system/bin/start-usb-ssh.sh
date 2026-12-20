#!/system/bin/sh
# Configure USB RNDIS networking (172.16.42.1/24), local DHCP without default
# route (keeps host PC internet intact), and passwordless Dropbear SSH bound
# strictly to 172.16.42.1:22.

PATH=/system/bin:/sbin:/bin
TMPDIR=/tmp
export PATH TMPDIR

IFACE=rndis0
IP=172.16.42.1
NETMASK=255.255.255.0
DHCP_CONF=/tmp/udhcpd.conf
DHCP_LEASES=/tmp/udhcpd.leases
DHCP_PID=/tmp/udhcpd.pid
HOSTKEY=/cache/TWRP/dropbear_ed25519_host_key
FALLBACK_KEY=/tmp/dropbear_ed25519_host_key

# Ensure devpts and /var directories exist for Dropbear PTY allocation.
mkdir -p /dev/pts /tmp /var/log
if ! grep -q " /dev/pts " /proc/mounts 2>/dev/null; then
    mount -t devpts -o mode=600 devpts /dev/pts 2>/dev/null || true
fi

# Wait up to 5s for rndis0 created by android_usb.
i=0
while [ ! -d "/sys/class/net/$IFACE" ] && [ "$i" -lt 25 ]; do
    sleep 0.2
    i=$((i + 1))
done
if [ ! -d "/sys/class/net/$IFACE" ]; then
    echo "start-usb-ssh: $IFACE not present, exiting" > /dev/kmsg 2>/dev/null || true
    exit 0
fi

# Stop any prior udhcpd instance before rebinding.
if [ -f "$DHCP_PID" ]; then
    OLD_PID=$(cat "$DHCP_PID" 2>/dev/null)
    [ -n "$OLD_PID" ] && kill "$OLD_PID" 2>/dev/null || true
    rm -f "$DHCP_PID"
fi
killall udhcpd 2>/dev/null || true

ifconfig "$IFACE" "$IP" netmask "$NETMASK" up

# Persistent Ed25519 hostkey in /cache/TWRP (fallback to /tmp if unwritable).
if ! grep -q " /cache " /proc/mounts 2>/dev/null; then
    mkdir -p /cache
    mount -t ext4 -o rw,nosuid,nodev,noatime /dev/block/platform/soc/11230000.mmc/by-name/cache /cache 2>/dev/null || true
fi
mkdir -p /cache/TWRP 2>/dev/null || true
if [ ! -w /cache/TWRP ]; then
    HOSTKEY="$FALLBACK_KEY"
fi
if [ ! -s "$HOSTKEY" ] && [ -x /system/bin/dropbearkey ]; then
    /system/bin/dropbearkey -t ed25519 -f "$HOSTKEY" >/dev/null 2>&1 || true
    chmod 600 "$HOSTKEY" 2>/dev/null || true
fi

# Minimal DHCP server on rndis0 ONLY; intentionally NO opt router / opt dns.
# Uses printf instead of a heredoc because /data/local/tmp is absent in TWRP.
if [ -x /system/bin/udhcpd ]; then
    printf "%s\n" \
        "start           172.16.42.2" \
        "end             172.16.42.10" \
        "max_leases      9" \
        "interface       $IFACE" \
        "lease_file      $DHCP_LEASES" \
        "pidfile         $DHCP_PID" \
        "opt subnet      $NETMASK" \
        "opt lease       3600" \
        > "$DHCP_CONF"
    : > "$DHCP_LEASES"
    /system/bin/udhcpd -f "$DHCP_CONF" >/dev/null 2>&1 &
    UDHCPD_BG=$!
    trap 'kill "$UDHCPD_BG" 2>/dev/null || true; rm -f "$DHCP_PID"' EXIT TERM INT
fi

if [ ! -x /system/bin/dropbear ] || [ ! -s "$HOSTKEY" ]; then
    echo "start-usb-ssh: dropbear or hostkey missing" > /dev/kmsg 2>/dev/null || true
    exit 1
fi

echo "start-usb-ssh: listening on ${IP}:22 (${HOSTKEY})" > /dev/kmsg 2>/dev/null || true
exec /system/bin/dropbear -F -B -E -p "${IP}:22" -r "$HOSTKEY"
