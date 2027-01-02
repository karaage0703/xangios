#pragma once
#include "pages.h"

enum { ROWS = 6, NAME_BYTES = 32 + 4 + 1 };
typedef struct {
    char names[ROWS][NAME_BYTES];
    unsigned count;
    bool more;
} catalog_t;

// Fixed memory independent of the number of files. Names include the suffix.
bool catalog_page(const char *directory, unsigned skip, catalog_t *out);
package_t catalog_open(const char *directory, const char *name);
