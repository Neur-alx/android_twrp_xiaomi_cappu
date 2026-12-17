LOCAL_PATH := device/xiaomi/cappu

# Soong / product namespaces
PRODUCT_SOONG_NAMESPACES += \
    $(LOCAL_PATH)

# Shipping / platform properties
PRODUCT_PROPERTY_OVERRIDES += \
    ro.hardware=mt8173
