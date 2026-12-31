#pragma once

#include <stdbool.h>
#include <stdint.h>

// Start once. The callback runs on the polling task. A zero HID indicates
// a connection change. Other events carry the raw modifier and pressed key.
void tab5_keys_start(void (*callback)(bool online, uint8_t modifier, uint8_t hid));
