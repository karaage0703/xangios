#include "tab5_keys.h"

#include "bsp/esp-bsp.h"
#include "driver/i2c_master.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

// M5Stack Tab5 Keyboard on ExtPort1. Register map from unit_Tab5Keyboard.hpp.
enum {
    KEYBOARD_ADDR = 0x6d,
    REG_PENDING = 0x02,
    REG_MODE = 0x10,
    REG_KEY = 0x30,
    IO_TIMEOUT_MS = 100,
    MAX_BATCH = 32,
};

static void (*notify_key)(bool, uint8_t, uint8_t);

static bool connect_keyboard(i2c_master_bus_handle_t bus, i2c_master_dev_handle_t device)
{
    const uint8_t hid_mode[] = {REG_MODE, 1};
    const uint8_t flush[] = {REG_PENDING, 0};
    return i2c_master_probe(bus, KEYBOARD_ADDR, IO_TIMEOUT_MS) == ESP_OK &&
           i2c_master_transmit(device, hid_mode, sizeof(hid_mode), IO_TIMEOUT_MS) == ESP_OK &&
           i2c_master_transmit(device, flush, sizeof(flush), IO_TIMEOUT_MS) == ESP_OK;
}

static bool read_batch(i2c_master_dev_handle_t device)
{
    const uint8_t pending = REG_PENDING;
    const uint8_t key = REG_KEY;
    uint8_t count;
    if (i2c_master_transmit_receive(device, &pending, 1, &count, 1, IO_TIMEOUT_MS) != ESP_OK) {
        return false;
    }

    for (unsigned i = 0; i < count && i < MAX_BATCH; ++i) {
        uint8_t data[2];
        if (i2c_master_transmit_receive(device, &key, 1, data, sizeof(data), IO_TIMEOUT_MS) != ESP_OK) {
            return false;
        }
        // Ignore releases and the empty FIFO sentinel.
        if (data[1] == 0 || (data[0] == 0xff && data[1] == 0xff)) {
            continue;
        }
        notify_key(true, data[0], data[1]);
    }
    return true;
}

static void keyboard_task(void *arg)
{
    const i2c_master_bus_config_t port = {
        .i2c_port = BSP_I2C_NUM == 0 ? 1 : 0,
        .sda_io_num = GPIO_NUM_0,
        .scl_io_num = GPIO_NUM_1,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    const i2c_device_config_t keyboard = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = KEYBOARD_ADDR,
        .scl_speed_hz = 100000,
    };
    i2c_master_bus_handle_t bus;
    i2c_master_dev_handle_t device;
    esp_err_t err = i2c_new_master_bus(&port, &bus);
    if (err == ESP_OK) {
        err = i2c_master_bus_add_device(bus, &keyboard, &device);
        if (err != ESP_OK) {
            i2c_del_master_bus(bus);
        }
    }
    if (err != ESP_OK) {
        ESP_LOGE("tab5_keys", "I2C setup failed (%d)", err);
        notify_key = NULL;
        vTaskDelete(NULL);
        return;
    }

    for (;;) {
        if (connect_keyboard(bus, device)) {
            notify_key(true, 0, 0);
            while (read_batch(device)) {
                vTaskDelay(pdMS_TO_TICKS(20));
            }
            notify_key(false, 0, 0);
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}

void tab5_keys_start(void (*callback)(bool online, uint8_t modifier, uint8_t hid))
{
    if (!callback || notify_key) {
        return;
    }
    notify_key = callback;
    if (xTaskCreate(keyboard_task, "tab5_keys", 4096, NULL, 3, NULL) != pdPASS) {
        notify_key = NULL;
        ESP_LOGE("tab5_keys", "Task creation failed");
    }
}
