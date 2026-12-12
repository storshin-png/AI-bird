idf_component_register(
    SRCS "main.c"
    INCLUDE_DIRS "."
    REQUIRES dsp nn1 driver fatfs sdmmc esp_timer esp_hw_support bootloader_support
)
