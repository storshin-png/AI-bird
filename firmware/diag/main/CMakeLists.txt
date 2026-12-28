idf_component_register(
    SRCS "main.c" "diag_lines.c" "diag_sd.c" "diag_mic.c"
    INCLUDE_DIRS "."
    REQUIRES driver fatfs sdmmc vfs esp_timer esp_psram spi_flash
)
