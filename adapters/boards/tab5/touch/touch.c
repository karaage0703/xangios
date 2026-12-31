#include "touch.h"
#include "bsp/esp-bsp.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static void reset_panel(void)
{
    // BSP 1.3.1 probes touch to identify the panel. Release both resets
    // before that probe. GT911 samples INT at reset to select address 0x14.
    ESP_ERROR_CHECK(bsp_feature_enable(BSP_FEATURE_LCD, false));
    ESP_ERROR_CHECK(bsp_feature_enable(BSP_FEATURE_TOUCH, false));
    const gpio_config_t irq = {
        .pin_bit_mask = 1ULL << BSP_LCD_TOUCH_INT,
        .mode = GPIO_MODE_OUTPUT,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&irq));
    ESP_ERROR_CHECK(gpio_set_level(BSP_LCD_TOUCH_INT, 1));
    vTaskDelay(pdMS_TO_TICKS(20));
    ESP_ERROR_CHECK(bsp_feature_enable(BSP_FEATURE_LCD, true));
    ESP_ERROR_CHECK(bsp_feature_enable(BSP_FEATURE_TOUCH, true));
    vTaskDelay(pdMS_TO_TICKS(100));
    ESP_ERROR_CHECK(gpio_set_direction(BSP_LCD_TOUCH_INT, GPIO_MODE_INPUT));
}

void touch_start(void (*setup)(void))
{
    reset_panel();
    if (!bsp_display_start() || !bsp_display_get_input_dev() || !bsp_display_lock(0)) {
        ESP_ERROR_CHECK(ESP_FAIL);
        return;
    }
    setup();
    bsp_display_unlock();
    ESP_ERROR_CHECK(bsp_display_backlight_on());
    ESP_LOGI("xangiOS", "Tab5 display and touch ready");
}
