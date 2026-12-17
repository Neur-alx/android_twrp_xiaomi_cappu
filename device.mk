LOCAL_PATH := device/xiaomi/cappu

# Prebuilt kernel (3.18.121-YAEL)
ifeq ($(TARGET_PREBUILT_KERNEL),)
LOCAL_KERNEL := $(LOCAL_PATH)/prebuilt/Image.gz-dtb
else
LOCAL_KERNEL := $(TARGET_PREBUILT_KERNEL)
endif

PRODUCT_COPY_FILES += \
    $(LOCAL_KERNEL):kernel

# Soong / product namespaces
PRODUCT_SOONG_NAMESPACES += \
    $(LOCAL_PATH)

# Shipping / platform properties
PRODUCT_PROPERTY_OVERRIDES += \
    ro.hardware=mt8173
