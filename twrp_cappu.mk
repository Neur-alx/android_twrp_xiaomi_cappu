$(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/aosp_base.mk)
$(call inherit-product, device/xiaomi/cappu/device.mk)
$(call inherit-product, vendor/twrp/config/common.mk)

PRODUCT_DEVICE := cappu
PRODUCT_NAME := twrp_cappu
PRODUCT_BRAND := Xiaomi
PRODUCT_MODEL := Mi Pad 3
PRODUCT_MANUFACTURER := Xiaomi

PRODUCT_PROPERTY_OVERRIDES += \
    ro.adb.secure=0 \
    ro.secure=0 \
    ro.debuggable=1 \
    service.adb.root=1 \
    persist.service.adb.enable=1 \
    persist.service.debuggable=1 \
    persist.sys.usb.config=adb \
    usb.vendor=18D1 \
    usb.product.adb=D001 \
    usb.product.mtpadb=D002 \
    ro.adb.nonblocking_ffs=0 \
    sys.usb.ffs.aio_compat=1

PRODUCT_SYSTEM_DEFAULT_PROPERTIES += \
    ro.adb.secure=0 \
    ro.secure=0 \
    ro.debuggable=1 \
    service.adb.root=1 \
    persist.service.adb.enable=1 \
    persist.service.debuggable=1 \
    persist.sys.usb.config=adb \
    usb.vendor=18D1 \
    usb.product.adb=D001 \
    usb.product.mtpadb=D002 \
    ro.adb.nonblocking_ffs=0 \
    sys.usb.ffs.aio_compat=1
