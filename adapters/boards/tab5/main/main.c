#include "ports.h"
#include "esp_err.h"

void app_main(void)
{
    ESP_ERROR_CHECK(xos_start() ? ESP_FAIL : ESP_OK);
#ifdef XOS_AI
    extern int ai_start(void);
    ESP_ERROR_CHECK(ai_start() ? ESP_FAIL : ESP_OK);
#elif defined(XOS_SHELL)
    extern void shell_start(void);
    shell_start();
#elif defined(XOS_ARCADE)
    extern void arcade_start(void);
    arcade_start();
#endif
}
