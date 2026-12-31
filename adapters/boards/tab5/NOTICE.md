# Tab5 panel data

The ST7121 initialization parameters in [panel_dsi.py](../../../tools/panel_dsi.py)
and [panel_data.bin](panel_data.bin) are adapted from
[Espressif m5stack_tab5 1.3.1, disp_init_data_st7121.h](https://github.com/espressif/esp-bsp/blob/73ee07b1ad56f865f13a2739be8bb6808c1da58a/bsp/m5stack_tab5/priv_include/disp_init_data_st7121.h).

Copyright 2026 Espressif Systems (Shanghai) CO LTD.
Licensed under the [Apache License, Version 2.0](LICENSE-esp.txt).

xangiOS repacks the vendor commands into DSI packets and register writes.
It supplies the reset and wake sequence, the RGB565 scanout and the DMA list.
The panel image does not link the BSP or ESP-IDF. The register definitions
used for development correspond to ESP-IDF 5.4.4, ESP32-P4 hw_ver1.
