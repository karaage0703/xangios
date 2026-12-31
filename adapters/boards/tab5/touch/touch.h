#pragma once

/* Call the UI setup function while the display lock is held. */
void touch_start(void (*setup)(void));
