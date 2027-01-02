#pragma once
#include "catalog.h"

void launcher_setup(void);
void launcher_mount(void);
// name carries a direct XO1 request from the shell or the menu.
package_t launcher_choose(const char *message, char *name,
                          bool *resume, char slug[NAME_BYTES]);
void launcher_progress(unsigned percent);
void launcher_hide(void);
